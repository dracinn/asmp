#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Transactional partition executor for ASMP.

Safety invariants:
  1. Dry-run by default; requires explicit `--apply` to mutate disk0.
  2. Snapshots protected Apple partition UUIDs before starting and re-verifies
     they are untouched after every single step.
  3. Always creates + formats the APFS stub atomically into genuine free space
     (never `%noformat%` Apple_APFS) to avoid macOS APFS type-binding deadlocks.
  4. Re-probes live GPT PARTUUIDs after every step (immune to GPT renumbering).
  5. Emits a validated Shared Environment Registry v1 JSON file.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Callable, Sequence

from asmp.allocator import AllocationPlan, GB, build_registry_v1, plan_allocation
from asmp.discover import DiskSummary, Partition, discover_disk

GPT_TYPE_EFI = "C12A7328-F81F-11D2-BA4B-00A0C93EC93B"
GPT_TYPE_LINUX = "0FC63DAF-8483-4772-8E79-3D69D8477DE4"


class ExecutionError(RuntimeError):
    """Raised when a partition step fails or a safety invariant is violated."""


@dataclass(frozen=True)
class CarveStep:
    role: str
    anchor_role: str
    fs_spec: str
    label: str
    size_bytes: int


def build_carve_steps(plan: AllocationPlan, stub_label: str = "ghidora") -> list[CarveStep]:
    """Translate an AllocationPlan into ordered diskutil addPartition steps."""
    steps: list[CarveStep] = []
    prev_role = "macos"
    for p in plan.partitions:
        if p.role == "ghidora-stub":
            steps.append(CarveStep(p.role, prev_role, "apfs", stub_label, p.request_bytes))
        elif p.role == "esp":
            steps.append(CarveStep(p.role, prev_role, "FAT32", "GHIDORA", p.request_bytes))
        elif p.role == "android-boot":
            steps.append(CarveStep(p.role, prev_role, f"%{GPT_TYPE_LINUX}%", "%noformat%", p.request_bytes))
        elif p.role == "android-root":
            steps.append(CarveStep(p.role, prev_role, f"%{GPT_TYPE_LINUX}%", "%noformat%", p.request_bytes))
        else:
            raise ExecutionError(f"unsupported partition role: {p.role!r}")
        prev_role = p.role
    return steps


def _protected_map(summary: DiskSummary) -> dict[str, tuple[str, int]]:
    return {p.uuid: (p.content, p.size_bytes) for p in summary.partitions if p.protected}


def _find_anchor_dev(summary: DiskSummary, role_to_uuid: dict[str, str], anchor_role: str) -> str:
    if anchor_role == "macos":
        for p in summary.partitions:
            if p.protected and p.content == "Apple_APFS":
                return p.dev
        raise ExecutionError("could not locate protected macOS Apple_APFS anchor")
    target_uuid = role_to_uuid.get(anchor_role)
    if not target_uuid:
        raise ExecutionError(f"missing recorded UUID for anchor role {anchor_role!r}")
    for p in summary.partitions:
        if p.uuid == target_uuid:
            return p.dev
    raise ExecutionError(f"anchor partition for {anchor_role!r} ({target_uuid}) disappeared")


def execute_plan(
    *,
    disk_id: str = "disk0",
    windows_reserve_bytes: int = 20 * GB,
    apply: bool = False,
    model: str = "MacBookAir10,1",
    board: str = "j313",
    soc: str = "t8103",
    discover_fn: Callable[[str], DiskSummary] = discover_disk,
    run_fn: Callable[[Sequence[str]], None] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict:
    """Plan and optionally execute the clean-slate carve, returning registry v1 or dry-run report."""
    if apply and os.geteuid() != 0 and run_fn is None:
        raise ExecutionError("--apply requires root privileges (run with sudo)")

    def _default_run(cmd: Sequence[str]) -> None:
        subprocess.run(list(cmd), check=True)

    runner = run_fn or _default_run
    initial = discover_fn(disk_id)
    protected_before = _protected_map(initial)
    if len(protected_before) < 3:
        raise ExecutionError(
            f"expected at least 3 protected Apple partitions (ISC, macOS, Recovery), found {len(protected_before)}"
        )

    plan = plan_allocation(initial.free_space_bytes, windows_reserve_bytes=windows_reserve_bytes)
    steps = build_carve_steps(plan)

    if not apply:
        return {
            "mode": "dry-run",
            "disk": disk_id,
            "free_space_bytes": initial.free_space_bytes,
            "reserved_free_bytes": plan.reserved_free_bytes,
            "estimated_android_userdata_bytes": plan.estimated_android_userdata_bytes,
            "protected_uuids": sorted(protected_before),
            "steps": [
                {
                    "role": s.role,
                    "anchor_role": s.anchor_role,
                    "cmd": ["diskutil", "addPartition", f"<dev:{s.anchor_role}>", s.fs_spec, s.label, str(s.size_bytes)],
                }
                for s in steps
            ],
        }

    role_to_uuid: dict[str, str] = {}
    current = initial

    for step in steps:
        anchor_dev = _find_anchor_dev(current, role_to_uuid, step.anchor_role)
        before_uuids = {p.uuid for p in current.partitions}
        cmd = [
            "diskutil",
            "addPartition",
            f"/dev/{anchor_dev}",
            step.fs_spec,
            step.label,
            str(step.size_bytes),
        ]
        runner(cmd)
        sleep_fn(1.0)

        after = discover_fn(disk_id)
        if _protected_map(after) != protected_before:
            raise ExecutionError(f"SAFETY ABORT: protected Apple partitions changed during step {step.role!r}")

        new_parts = [p for p in after.partitions if p.uuid and p.uuid not in before_uuids]
        # Filter out auto-created Apple_Boot companions when identifying the primary new partition
        primary_new = [p for p in new_parts if p.content != "Apple_Boot"]
        if len(primary_new) != 1:
            raise ExecutionError(
                f"expected 1 primary new partition after {step.role!r}, found {len(primary_new)}: {primary_new}"
            )
        role_to_uuid[step.role] = primary_new[0].uuid
        current = after

    return build_registry_v1(
        plan,
        model=model,
        board=board,
        soc=soc,
        esp_partuuid=role_to_uuid["esp"],
        boot_partuuid=role_to_uuid["android-boot"],
        root_partuuid=role_to_uuid["android-root"],
        android_state="staged",
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="ASMP transactional partition executor")
    ap.add_argument("--disk", default="disk0")
    ap.add_argument("--windows-reserve-gb", type=float, default=20.0)
    ap.add_argument("--apply", action="store_true", help="Execute real diskutil mutations (requires sudo)")
    ap.add_argument("--out-registry", type=Path, default=None, help="Write resulting registry v1 JSON to file")
    args = ap.parse_args(argv)

    result = execute_plan(
        disk_id=args.disk,
        windows_reserve_bytes=int(args.windows_reserve_gb * GB),
        apply=args.apply,
    )
    text = json.dumps(result, indent=2)
    if args.out_registry is not None:
        args.out_registry.write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
