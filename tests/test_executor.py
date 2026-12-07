# SPDX-License-Identifier: MIT
"""Host tests for ASMP transactional executor (dry-run, mocked apply, safety guards)."""

from pathlib import Path
import sys
import unittest

from asmp.allocator import GB
from asmp.discover import DiskSummary, Partition
from asmp.executor import ExecutionError, execute_plan

GHIDORA_ROOT = Path("/Volumes/Storage/evox/repos/ghidora")
if GHIDORA_ROOT.is_dir():
    sys.path.insert(0, str(GHIDORA_ROOT))
    from tools.ghidora_validate import validate_registry
else:
    validate_registry = None


def _base_partitions():
    return [
        Partition("disk0s1", "Apple_APFS_ISC", 524_288_000, "B1FD9CA3-ECBC-49CA-829C-89BEB0CFF7B5", True),
        Partition("disk0s2", "Apple_APFS", 185_000_000_000, "01B3714D-BFFE-4506-AE53-E41782F3574A", True),
        Partition("disk0s9", "Apple_APFS_Recovery", 5_368_664_064, "198BC8E0-7429-4F13-B643-5E4CD06F8D8F", True),
    ]


class TestExecutor(unittest.TestCase):
    def test_dry_run_makes_zero_mutations(self):
        calls = []
        summary = DiskSummary("disk0", 251 * GB, tuple(_base_partitions()), 60_100_000_000)
        res = execute_plan(
            apply=False,
            discover_fn=lambda _: summary,
            run_fn=lambda cmd: calls.append(cmd),
            sleep_fn=lambda _: None,
        )
        self.assertEqual(res["mode"], "dry-run")
        self.assertEqual(calls, [])
        self.assertEqual(len(res["steps"]), 4)
        # First step must create+format APFS stub atomically (never %noformat%)
        self.assertEqual(res["steps"][0]["role"], "ghidora-stub")
        self.assertIn("apfs", res["steps"][0]["cmd"])

    def test_apply_tracks_renumbered_uuids_and_emits_valid_registry(self):
        parts = _base_partitions()
        free_bytes = [60_100_000_000]
        calls = []
        new_uuids = [
            ("Apple_APFS", "11111111-1111-1111-1111-111111111111", False),
            ("Microsoft Basic Data", "22222222-2222-2222-2222-222222222222", False),
            ("Linux Filesystem", "33333333-3333-3333-3333-333333333333", True),
            ("Linux Filesystem", "44444444-4444-4444-4444-444444444444", True),
        ]

        def fake_discover(_):
            return DiskSummary("disk0", 251 * GB, tuple(parts), free_bytes[0])

        def fake_run(cmd):
            calls.append(list(cmd))
            content, uuid, add_companion = new_uuids.pop(0)
            size = int(cmd[-1])
            free_bytes[0] -= size
            # Simulate GPT index renumbering on every step
            idx = len(parts) + 10
            parts.append(Partition(f"disk0s{idx}", content, size, uuid, False))
            if add_companion:
                parts.append(
                    Partition(
                        f"disk0s{idx + 1}",
                        "Apple_Boot",
                        134_217_728,
                        f"AAAA0000-0000-0000-0000-0000000000{idx}",
                        False,
                    )
                )

        reg = execute_plan(
            apply=True,
            discover_fn=fake_discover,
            run_fn=fake_run,
            sleep_fn=lambda _: None,
        )
        self.assertEqual(len(calls), 4)
        self.assertEqual(reg["esp"]["partuuid"], "22222222-2222-2222-2222-222222222222")
        self.assertEqual(reg["environments"][0]["partitions"][0]["partuuid"], "33333333-3333-3333-3333-333333333333")
        self.assertEqual(reg["environments"][0]["partitions"][1]["partuuid"], "44444444-4444-4444-4444-444444444444")
        if validate_registry is not None:
            validate_registry(reg)

    def test_aborts_if_protected_partition_changes(self):
        parts = _base_partitions()

        def fake_discover(_):
            return DiskSummary("disk0", 251 * GB, tuple(parts), 60_100_000_000)

        def corrupting_run(_cmd):
            # Simulate macOS partition size unexpectedly changing
            parts[1] = Partition("disk0s2", "Apple_APFS", 180_000_000_000, parts[1].uuid, True)

        with self.assertRaises(ExecutionError):
            execute_plan(
                apply=True,
                discover_fn=fake_discover,
                run_fn=corrupting_run,
                sleep_fn=lambda _: None,
            )


if __name__ == "__main__":
    unittest.main()
