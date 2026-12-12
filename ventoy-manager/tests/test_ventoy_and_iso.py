"""Tests for Ventoy command generation, threshold blocking, and ISO file operations."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ventoy_manager.config import AppSettings
from ventoy_manager.usb import PartitionInfo, UsbDrive
from ventoy_manager.ventoy import (
    ThresholdViolationError,
    build_ventoy_helper_args,
    copy_isos_to_drive,
    delete_iso_from_drive,
    list_installed_isos,
    parse_ventoy_list_output,
    run_ventoy_operation,
)


def _make_drive(size_bytes: int, mountpoint: str | None = None, has_ventoy: bool = True) -> UsbDrive:
    p1 = PartitionInfo(
        name="sda1",
        path="/dev/sda1",
        size_bytes=max(0, size_bytes - 33_554_432),
        fstype="exfat",
        label="Ventoy",
        mountpoint=mountpoint,
    )
    p2 = PartitionInfo(
        name="sda2",
        path="/dev/sda2",
        size_bytes=33_554_432,
        fstype="vfat",
        label="VTOYEFI",
        mountpoint=None,
    )
    parts = [p1, p2] if has_ventoy else [p1]
    return UsbDrive(
        name="sda",
        path="/dev/sda",
        size_bytes=size_bytes,
        model="TestUSB",
        vendor="Generic",
        serial="001",
        tran="usb",
        removable=True,
        hotplug=True,
        read_only=False,
        partitions=parts,
        has_ventoy=has_ventoy,
        ventoy_data_part=p1 if has_ventoy else None,
        ventoy_efi_part=p2 if has_ventoy else None,
    )


class VentoyAndIsoTests(unittest.TestCase):
    def test_helper_args_and_device_validation(self) -> None:
        args = build_ventoy_helper_args(
            mode="install",
            device_path="/dev/sdb",
            partition_style="GPT",
            secure_boot=False,
            label="MyVentoy",
            force=True,
        )
        self.assertIn("--mode", args)
        self.assertIn("force-install", args)
        self.assertIn("--gpt", args)
        self.assertIn("--no-secure-boot", args)
        self.assertEqual(args[-1], "/dev/sdb")

        with self.assertRaises(ValueError):
            build_ventoy_helper_args(mode="install", device_path="/dev/nvme0n1")

    def test_threshold_blocks_ventoy_and_iso_copy(self) -> None:
        big_drive = _make_drive(size_bytes=256_000_000_000)
        settings = AppSettings(storage_threshold_gb=64)

        with self.assertRaises(ThresholdViolationError):
            run_ventoy_operation("install", big_drive, settings)

        with tempfile.TemporaryDirectory() as tmp:
            iso = Path(tmp) / "ubuntu.iso"
            iso.write_bytes(b"ISO9660")
            with self.assertRaises(ThresholdViolationError):
                copy_isos_to_drive(big_drive, [iso], settings, mountpoint_override=tmp)

    def test_copy_list_and_delete_isos_within_threshold(self) -> None:
        with tempfile.TemporaryDirectory() as src_dir, tempfile.TemporaryDirectory() as usb_dir:
            iso1 = Path(src_dir) / "linuxmint.iso"
            iso2 = Path(src_dir) / "rescue.img"
            bad = Path(src_dir) / "notes.txt"
            iso1.write_bytes(b"MINT-ISO-DATA" * 100)
            iso2.write_bytes(b"IMG-DATA" * 50)
            bad.write_text("not an iso", encoding="utf-8")

            drive = _make_drive(size_bytes=32_000_000_000, mountpoint=usb_dir, has_ventoy=True)
            settings = AppSettings(storage_threshold_gb=64)

            summary = copy_isos_to_drive(
                drive=drive,
                iso_paths=[iso1, iso2],
                settings=settings,
                mountpoint_override=usb_dir,
            )
            self.assertEqual(summary.copied, ["linuxmint.iso", "rescue.img"])
            self.assertEqual(summary.errors, [])

            installed = list_installed_isos(usb_dir)
            self.assertEqual([i.name for i in installed], ["linuxmint.iso", "rescue.img"])

            # Delete one ISO
            delete_iso_from_drive(drive, Path(usb_dir) / "rescue.img", settings, mountpoint_override=usb_dir)
            installed_after = list_installed_isos(usb_dir)
            self.assertEqual([i.name for i in installed_after], ["linuxmint.iso"])

            # Reject unsupported file extension
            with self.assertRaises(ValueError):
                copy_isos_to_drive(drive, [bad], settings, mountpoint_override=usb_dir)

    def test_parse_ventoy_list_output(self) -> None:
        sample = """
Ventoy Version in Disk: 1.1.19
Disk Partition Style  : GPT
Secure Boot Support   : YES
"""
        info = parse_ventoy_list_output(sample)
        self.assertTrue(info.installed)
        self.assertEqual(info.version, "1.1.19")
        self.assertEqual(info.partition_style, "GPT")
        self.assertTrue(info.secure_boot)


if __name__ == "__main__":
    unittest.main()
