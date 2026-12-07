# SPDX-License-Identifier: MIT
"""Host unit tests for ASMP discovery, dynamic allocator, and registry v1 output."""

from pathlib import Path
import sys
import unittest

from asmp.allocator import AllocationError, GB, build_registry_v1, plan_allocation
from asmp.discover import parse_disk_plist

# Cross-repo contract verification against Ghidora's validator
GHIDORA_ROOT = Path("/Volumes/Storage/evox/repos/ghidora")
if GHIDORA_ROOT.is_dir():
    sys.path.insert(0, str(GHIDORA_ROOT))
    from tools.ghidora_validate import validate_registry
else:
    validate_registry = None


class TestDiscovery(unittest.TestCase):
    def test_parses_clean_60gb_free_layout(self):
        lp = {
            "AllDisksAndPartitions": [
                {
                    "DeviceIdentifier": "disk0",
                    "Size": 251_000_000_000,
                    "Partitions": [
                        {"DeviceIdentifier": "disk0s1", "Content": "Apple_APFS_ISC", "Size": 524_288_000},
                        {"DeviceIdentifier": "disk0s2", "Content": "Apple_APFS", "Size": 185_000_000_000},
                        {"DeviceIdentifier": "disk0s9", "Content": "Apple_APFS_Recovery", "Size": 5_368_664_064},
                    ],
                }
            ]
        }
        info = {
            "disk0s1": {"DiskUUID": "b1fd9ca3-ecbc-49ca-829c-89beb0cff7b5"},
            "disk0s2": {"DiskUUID": "01b3714d-bffe-4506-ae53-e41782f3574a"},
            "disk0s9": {"DiskUUID": "198bc8e0-7429-4f13-b643-5e4cd06f8d8f"},
        }
        summary = parse_disk_plist(lp, info, "disk0")
        self.assertEqual(len(summary.partitions), 3)
        self.assertTrue(all(p.protected for p in summary.partitions))
        self.assertGreater(summary.free_space_bytes, 60 * GB)


class TestAllocator(unittest.TestCase):
    def test_dynamic_allocation_60gb_free(self):
        plan = plan_allocation(60_100_000_000, windows_reserve_bytes=20 * GB)
        by_role = {p.role: p for p in plan.partitions}
        # 60.1 - (2.5 + 0.5 + 2.0 + 20.0) = 35.1 GB request -> ~34.97 GB usable root
        self.assertAlmostEqual(by_role["android-root"].request_bytes / GB, 35.1, places=1)
        self.assertGreater(plan.estimated_android_userdata_bytes, 30 * GB)

    def test_rejects_insufficient_space(self):
        with self.assertRaises(AllocationError):
            plan_allocation(15 * GB, windows_reserve_bytes=5 * GB)

    def test_registry_v1_validates_with_ghidora(self):
        plan = plan_allocation(60_100_000_000, windows_reserve_bytes=20 * GB)
        reg = build_registry_v1(
            plan,
            model="MacBookAir10,1",
            board="j313",
            soc="t8103",
            esp_partuuid="73C6E1CE-C727-4373-A9BC-48842A6DD3A8",
            boot_partuuid="12EE79CD-3A83-4E82-9D0E-25B26AED4738",
            root_partuuid="B039AAAA-426B-49CC-9A15-342623A947EC",
        )
        self.assertEqual(reg["schema_version"], 1)
        self.assertTrue(reg["environments"][0]["dynamic_allocation"])
        if validate_registry is not None:
            validate_registry(reg)


if __name__ == "__main__":
    unittest.main()
