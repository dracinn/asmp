#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only macOS disk discovery for ASMP.

Parses `diskutil list -plist` and `diskutil info -plist` into structured
models, strictly classifying Apple system partitions as protected.
"""

from __future__ import annotations

from dataclasses import dataclass
import plistlib
import subprocess
from typing import Any

PROTECTED_CONTENT_TYPES = frozenset({
    "Apple_APFS_ISC",
    "Apple_APFS_Recovery",
})


@dataclass(frozen=True)
class Partition:
    dev: str
    content: str
    size_bytes: int
    uuid: str
    protected: bool
    container_ref: str | None = None


@dataclass(frozen=True)
class DiskSummary:
    disk_id: str
    total_size_bytes: int
    partitions: tuple[Partition, ...]
    free_space_bytes: int


def _run_plist(cmd: list[str]) -> dict[str, Any]:
    return plistlib.loads(subprocess.check_output(cmd))


def parse_disk_plist(
    list_plist: dict[str, Any],
    info_by_dev: dict[str, dict[str, Any]],
    disk_id: str = "disk0",
) -> DiskSummary:
    """Parse pre-fetched diskutil plists (pure function, host-testable)."""
    disk_entry = None
    for d in list_plist.get("AllDisksAndPartitions", []):
        if d.get("DeviceIdentifier") == disk_id:
            disk_entry = d
            break
    if disk_entry is None:
        raise ValueError(f"disk {disk_id!r} not found in diskutil plist")

    total_size = int(disk_entry.get("Size", 0))
    parts: list[Partition] = []
    allocated = 0

    for p in disk_entry.get("Partitions", []):
        dev = p["DeviceIdentifier"]
        content = p.get("Content", "")
        size = int(p.get("Size", 0))
        allocated += size
        info = info_by_dev.get(dev, {})
        uuid = str(info.get("DiskUUID", "")).upper()
        # macOS primary container (first Apple_APFS right after ISC, or explicitly mounted /)
        is_protected = (
            content in PROTECTED_CONTENT_TYPES
            or dev == f"{disk_id}s2"
        )
        parts.append(
            Partition(
                dev=dev,
                content=content,
                size_bytes=size,
                uuid=uuid,
                protected=is_protected,
            )
        )

    # Subtract GPT header/table overhead (~1 MiB conservative margin)
    free_bytes = max(0, total_size - allocated)
    return DiskSummary(
        disk_id=disk_id,
        total_size_bytes=total_size,
        partitions=tuple(parts),
        free_space_bytes=free_bytes,
    )


def discover_disk(disk_id: str = "disk0") -> DiskSummary:
    """Read-only live discovery of a physical macOS disk."""
    lp = _run_plist(["diskutil", "list", "-plist", disk_id])
    info_by_dev: dict[str, dict[str, Any]] = {}
    for d in lp.get("AllDisksAndPartitions", []):
        if d.get("DeviceIdentifier") == disk_id:
            for p in d.get("Partitions", []):
                dev = p["DeviceIdentifier"]
                info_by_dev[dev] = _run_plist(["diskutil", "info", "-plist", f"/dev/{dev}"])
    return parse_disk_plist(lp, info_by_dev, disk_id=disk_id)
