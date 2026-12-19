"""Tests for lsblk JSON parsing and USB drive safety filtering."""

from __future__ import annotations

import json
import unittest

from ventoy_manager.usb import parse_lsblk_json


class UsbDetectionTests(unittest.TestCase):
    def test_filters_internal_nvme_and_detects_usb_and_ventoy(self) -> None:
        sample = {
            "blockdevices": [
                {
                    "name": "nvme0n1",
                    "path": "/dev/nvme0n1",
                    "size": 1024209543168,
                    "model": "WD SN5000S",
                    "vendor": None,
                    "serial": "NV1",
                    "tran": "nvme",
                    "rm": False,
                    "hotplug": False,
                    "ro": False,
                    "mountpoint": None,
                    "type": "disk",
                    "children": [
                        {
                            "name": "nvme0n1p1",
                            "path": "/dev/nvme0n1p1",
                            "size": 536870912,
                            "mountpoint": "/boot/efi",
                            "fstype": "vfat",
                            "label": None,
                            "type": "part",
                        },
                        {
                            "name": "nvme0n1p2",
                            "path": "/dev/nvme0n1p2",
                            "size": 1023671271424,
                            "mountpoint": "/",
                            "fstype": "ext4",
                            "label": None,
                            "type": "part",
                        },
                    ],
                },
                {
                    "name": "sda",
                    "path": "/dev/sda",
                    "size": 62914560000,
                    "model": "Ultra USB",
                    "vendor": "SanDisk",
                    "serial": "1234",
                    "tran": "usb",
                    "rm": True,
                    "hotplug": True,
                    "ro": False,
                    "mountpoint": None,
                    "type": "disk",
                    "children": [
                        {
                            "name": "sda1",
                            "path": "/dev/sda1",
                            "size": 62880000000,
                            "mountpoint": "/media/linux/Ventoy",
                            "fstype": "exfat",
                            "label": "Ventoy",
                            "type": "part",
                        },
                        {
                            "name": "sda2",
                            "path": "/dev/sda2",
                            "size": 33554432,
                            "mountpoint": None,
                            "fstype": "vfat",
                            "label": "VTOYEFI",
                            "type": "part",
                        },
                    ],
                },
                {
                    "name": "sdb",
                    "path": "/dev/sdb",
                    "size": 1000204886016,
                    "model": "External SSD",
                    "vendor": "Samsung",
                    "serial": "5678",
                    "tran": "usb",
                    "rm": False,
                    "hotplug": True,
                    "ro": False,
                    "mountpoint": None,
                    "type": "disk",
                    "children": [],
                },
            ]
        }

        drives = parse_lsblk_json(json.dumps(sample))
        self.assertEqual([d.path for d in drives], ["/dev/sda", "/dev/sdb"])
        self.assertTrue(drives[0].has_ventoy)
        self.assertEqual(drives[0].ventoy_data_part.path, "/dev/sda1")
        self.assertEqual(drives[0].primary_mountpoint, "/media/linux/Ventoy")
        self.assertFalse(drives[1].has_ventoy)

    def test_excludes_usb_disk_containing_root_mountpoint(self) -> None:
        sample = {
            "blockdevices": [
                {
                    "name": "sdc",
                    "path": "/dev/sdc",
                    "size": 64000000000,
                    "model": "LiveOS",
                    "tran": "usb",
                    "rm": True,
                    "hotplug": True,
                    "type": "disk",
                    "children": [
                        {
                            "name": "sdc1",
                            "path": "/dev/sdc1",
                            "size": 64000000000,
                            "mountpoint": "/",
                            "fstype": "ext4",
                            "type": "part",
                        }
                    ],
                }
            ]
        }
        self.assertEqual(parse_lsblk_json(json.dumps(sample)), [])


if __name__ == "__main__":
    unittest.main()
