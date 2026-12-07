#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Dynamic storage allocator for ASMP (decision D3).

Computes Android userdata/root sizing dynamically from remaining approved
storage after fixed floors, macOS Apple_Boot companion carve-outs, and
the unallocated Windows reserve. Never hardcodes userdata size.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import sys
from typing import Any

GIB = 1024 * 1024 * 1024
MIB = 1024 * 1024
GB = 1_000_000_000
MB = 1_000_000

# Fixed infrastructure floors
STUB_BYTES = 2_500_000_000        # 2.5 GB APFS Ghidora enrollment stub
ESP_BYTES = 500_000_000           # 500 MB FAT32 EFI System Partition
BOOT_REQUEST_BYTES = 2_000_000_000  # 2.0 GB request -> ~1.87 GB usable + 128 MiB companion
APPLE_BOOT_COMPANION_BYTES = 128 * MIB  # macOS auto-carves 128 MiB per foreign partition
MIN_ANDROID_ROOT_BYTES = 16 * GB  # minimum viable Android root (system + vendor + userdata)
ANDROID_SYSTEM_VENDOR_OVERHEAD_BYTES = 4_600_000_000  # ~3.5 GB ROM + ~1.0 GB vendor + ~0.1 GB metadata
ALIGN_BYTES = 4096


class AllocationError(ValueError):
    """Raised when available storage cannot satisfy minimum layout floors."""


@dataclass(frozen=True)
class PlannedPartition:
    role: str
    fs: str
    request_bytes: int
    usable_bytes: int
    companion_bytes: int = 0


@dataclass(frozen=True)
class AllocationPlan:
    available_free_bytes: int
    reserved_free_bytes: int
    partitions: tuple[PlannedPartition, ...]
    estimated_android_userdata_bytes: int


def _align_down(n: int, align: int = ALIGN_BYTES) -> int:
    return (n // align) * align


def plan_allocation(
    available_free_bytes: int,
    windows_reserve_bytes: int = 20 * GB,
    include_stub: bool = True,
) -> AllocationPlan:
    """Compute a dynamic allocation plan from available contiguous free space."""
    if available_free_bytes < 0 or windows_reserve_bytes < 0:
        raise AllocationError("byte counts must be non-negative")

    stub = STUB_BYTES if include_stub else 0
    fixed_total = stub + ESP_BYTES + BOOT_REQUEST_BYTES + windows_reserve_bytes
    remaining_for_root = _align_down(available_free_bytes - fixed_total)

    # macOS carves 128 MiB companion out of the foreign Linux Root request
    usable_root = remaining_for_root - APPLE_BOOT_COMPANION_BYTES
    if usable_root < MIN_ANDROID_ROOT_BYTES:
        raise AllocationError(
            f"insufficient free space: usable Android root {usable_root / GB:.2f} GB "
            f"< minimum {MIN_ANDROID_ROOT_BYTES / GB:.2f} GB "
            f"(available={available_free_bytes / GB:.2f} GB, reserve={windows_reserve_bytes / GB:.2f} GB)"
        )

    parts: list[PlannedPartition] = []
    if include_stub:
        parts.append(PlannedPartition("ghidora-stub", "apfs", STUB_BYTES, STUB_BYTES))
    parts.append(PlannedPartition("esp", "fat32", ESP_BYTES, ESP_BYTES))
    parts.append(
        PlannedPartition(
            "android-boot",
            "ext4",
            BOOT_REQUEST_BYTES,
            BOOT_REQUEST_BYTES - APPLE_BOOT_COMPANION_BYTES,
            APPLE_BOOT_COMPANION_BYTES,
        )
    )
    parts.append(
        PlannedPartition(
            "android-root",
            "ext4",
            remaining_for_root,
            usable_root,
            APPLE_BOOT_COMPANION_BYTES,
        )
    )

    est_userdata = max(0, usable_root - ANDROID_SYSTEM_VENDOR_OVERHEAD_BYTES)
    return AllocationPlan(
        available_free_bytes=available_free_bytes,
        reserved_free_bytes=windows_reserve_bytes,
        partitions=tuple(parts),
        estimated_android_userdata_bytes=est_userdata,
    )


def build_registry_v1(
    plan: AllocationPlan,
    *,
    model: str,
    board: str,
    soc: str,
    esp_partuuid: str,
    boot_partuuid: str,
    root_partuuid: str,
    android_state: str = "staged",
) -> dict[str, Any]:
    """Emit a Shared Environment Registry v1 dict matching registry.v1.schema.json."""
    by_role = {p.role: p for p in plan.partitions}
    return {
        "schema_version": 1,
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "device": {"model": model, "board": board, "soc": soc},
        "esp": {
            "partuuid": esp_partuuid.upper(),
            "size_bytes": by_role["esp"].usable_bytes,
        },
        "reserved_free_bytes": plan.reserved_free_bytes,
        "environments": [
            {
                "id": "android-evox",
                "os_family": "android",
                "label": "Evolution X",
                "state": android_state,
                "dynamic_allocation": True,
                "partitions": [
                    {
                        "role": "boot",
                        "partuuid": boot_partuuid.upper(),
                        "fs": by_role["android-boot"].fs,
                        "size_bytes": by_role["android-boot"].usable_bytes,
                    },
                    {
                        "role": "root",
                        "partuuid": root_partuuid.upper(),
                        "fs": by_role["android-root"].fs,
                        "size_bytes": by_role["android-root"].usable_bytes,
                    },
                ],
            }
        ],
    }


def main() -> int:
    from asmp.discover import discover_disk

    summary = discover_disk("disk0")
    plan = plan_allocation(summary.free_space_bytes, windows_reserve_bytes=20 * GB)
    out = {
        "disk": summary.disk_id,
        "free_space_gb": round(summary.free_space_bytes / GB, 2),
        "windows_reserve_gb": round(plan.reserved_free_bytes / GB, 2),
        "estimated_android_userdata_gb": round(plan.estimated_android_userdata_bytes / GB, 2),
        "partitions": [asdict(p) for p in plan.partitions],
    }
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
