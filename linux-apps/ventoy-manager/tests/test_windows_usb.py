"""Tests for standalone Windows-only bootable USB argument building and threshold checks."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ventoy_manager.config import AppSettings
from ventoy_manager.usb import PartitionInfo, UsbDrive
from ventoy_manager.ventoy import ThresholdViolationError
from ventoy_manager.windows_usb import (
    build_windows_usb_helper_args,
    run_windows_usb_operation,
    sanitize_fat32_label,
)


def _make_drive(size_bytes: int) -> UsbDrive:
    p1 = PartitionInfo(
        name="sdb1",
        path="/dev/sdb1",
        size_bytes=size_bytes,
        fstype="vfat",
        label="WININSTALL",
        mountpoint=None,
    )
    return UsbDrive(
        name="sdb",
        path="/dev/sdb",
        size_bytes=size_bytes,
        model="TestUSB",
        vendor="Generic",
        serial="002",
        tran="usb",
        removable=True,
        hotplug=True,
        read_only=False,
        partitions=[p1],
    )


class WindowsUsbTests(unittest.TestCase):
    def test_sanitize_fat32_label(self) -> None:
        self.assertEqual(sanitize_fat32_label("Windows 11 USB!"), "WINDOWS11US")
        self.assertEqual(sanitize_fat32_label("   "), "WININSTALL")
        self.assertEqual(sanitize_fat32_label("win_10"), "WIN_10")

    def test_build_windows_usb_helper_args(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            iso = Path(tmp) / "Win11.iso"
            iso.write_bytes(b"ISO")
            args = build_windows_usb_helper_args(
                iso_path=iso,
                device_path="/dev/sdb",
                partition_style="GPT",
                label="win11 setup",
                max_bytes=64_000_000_000,
            )
            self.assertIn("--iso", args)
            self.assertIn(str(iso.resolve()), args)
            self.assertIn("--device", args)
            self.assertIn("/dev/sdb", args)
            self.assertIn("--style", args)
            self.assertIn("GPT", args)
            self.assertIn("--label", args)
            self.assertIn("WIN11SETUP", args)
            self.assertIn("--max-bytes", args)
            self.assertIn("64000000000", args)

            # Reject unsafe device path
            with self.assertRaises(ValueError):
                build_windows_usb_helper_args(iso, "/dev/nvme0n1")

            # Reject unsupported partition style
            with self.assertRaises(ValueError):
                build_windows_usb_helper_args(iso, "/dev/sdb", partition_style="EXT4")

            # Reject non-ISO file
            bad = Path(tmp) / "win.zip"
            bad.write_bytes(b"ZIP")
            with self.assertRaises(ValueError):
                build_windows_usb_helper_args(bad, "/dev/sdb")

    def test_threshold_blocks_windows_usb(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            iso = Path(tmp) / "Win11.iso"
            iso.write_bytes(b"ISO")
            big_drive = _make_drive(size_bytes=128_000_000_000)
            settings = AppSettings(storage_threshold_gb=64)
            with self.assertRaises(ThresholdViolationError):
                run_windows_usb_operation(iso, big_drive, settings)


if __name__ == "__main__":
    unittest.main()
