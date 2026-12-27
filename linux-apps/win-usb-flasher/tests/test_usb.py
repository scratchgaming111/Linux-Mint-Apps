import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from win_usb_flasher.usb import format_size, format_size_gib, parse_lsblk_json


class TestUsbDetection(unittest.TestCase):
    def test_filters_only_safe_usb_disks(self) -> None:
        sample = {
            "blockdevices": [
                {
                    "name": "nvme0n1",
                    "path": "/dev/nvme0n1",
                    "size": 1000204886016,
                    "model": "Internal SSD",
                    "tran": "nvme",
                    "rm": False,
                    "hotplug": False,
                    "ro": False,
                    "type": "disk",
                    "children": [
                        {
                            "name": "nvme0n1p1",
                            "path": "/dev/nvme0n1p1",
                            "size": 537919488,
                            "mountpoint": "/boot/efi",
                            "type": "part",
                        },
                        {
                            "name": "nvme0n1p2",
                            "path": "/dev/nvme0n1p2",
                            "size": 999000000000,
                            "mountpoint": "/",
                            "type": "part",
                        },
                    ],
                },
                {
                    "name": "sda",
                    "path": "/dev/sda",
                    "size": 500000000000,
                    "model": "Internal HDD",
                    "tran": "sata",
                    "rm": False,
                    "hotplug": False,
                    "ro": False,
                    "type": "disk",
                    "children": [],
                },
                {
                    "name": "sdb",
                    "path": "/dev/sdb",
                    "size": 31457280000,
                    "vendor": "SanDisk",
                    "model": "Ultra Fit",
                    "serial": "ABC123",
                    "tran": "usb",
                    "rm": True,
                    "hotplug": True,
                    "ro": False,
                    "type": "disk",
                    "children": [
                        {
                            "name": "sdb1",
                            "path": "/dev/sdb1",
                            "size": 31456231424,
                            "fstype": "vfat",
                            "label": "USB",
                            "mountpoint": "/media/linux/USB",
                            "type": "part",
                        }
                    ],
                },
                {
                    "name": "sdc",
                    "path": "/dev/sdc",
                    "size": 64000000000,
                    "vendor": "Fake",
                    "model": "RootOnUsb",
                    "tran": "usb",
                    "rm": True,
                    "hotplug": True,
                    "ro": False,
                    "type": "disk",
                    "children": [
                        {
                            "name": "sdc1",
                            "path": "/dev/sdc1",
                            "size": 64000000000,
                            "mountpoints": ["/home"],
                            "type": "part",
                        }
                    ],
                },
                {
                    "name": "loop0",
                    "path": "/dev/loop0",
                    "size": 100000000,
                    "tran": None,
                    "rm": True,
                    "hotplug": True,
                    "type": "disk",
                },
            ]
        }

        drives = parse_lsblk_json(json.dumps(sample))
        self.assertEqual(len(drives), 1)
        drv = drives[0]
        self.assertEqual(drv.path, "/dev/sdb")
        self.assertEqual(drv.label_text, "SanDisk Ultra Fit")
        self.assertEqual(drv.mounted_labels, ["/media/linux/USB"])

    def test_size_formatting(self) -> None:
        self.assertEqual(format_size(16_000_000_000), "16.0 GB")
        self.assertEqual(format_size_gib(1024 ** 3), "1.00 GiB")


if __name__ == "__main__":
    unittest.main()
