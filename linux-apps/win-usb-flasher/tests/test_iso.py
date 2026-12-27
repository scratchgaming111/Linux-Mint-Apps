import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from win_usb_flasher.iso import FAT32_MAX_FILE_BYTES, parse_7z_slt_listing


class TestIsoInspection(unittest.TestCase):
    def test_win11_large_wim_triggers_split(self) -> None:
        large_wim = FAT32_MAX_FILE_BYTES + 800_000_000
        sample = f"""
7-Zip 26.00 (x64)
Listing archive: Win11.iso
----------
Path = bootmgr
Folder = -
Size = 420000

Path = setup.exe
Folder = -
Size = 80000

Path = efi/boot/bootx64.efi
Folder = -
Size = 1500000

Path = sources/boot.wim
Folder = -
Size = 550000000

Path = sources/install.wim
Folder = -
Size = {large_wim}
"""
        info = parse_7z_slt_listing(Path("/tmp/Win11.iso"), large_wim + 600_000_000, sample)
        self.assertTrue(info.is_windows_iso)
        self.assertTrue(info.has_efi_boot)
        self.assertTrue(info.has_bootmgr)
        self.assertTrue(info.has_boot_wim)
        self.assertEqual(info.image_kind, "wim")
        self.assertTrue(info.needs_wim_split)
        self.assertFalse(info.unsupported_large_non_wim)

    def test_uppercase_esd_no_split(self) -> None:
        sample = """
----------
Path = BOOTMGR
Folder = -
Size = 410000

Path = EFI/BOOT/BOOTX64.EFI
Folder = -
Size = 1500000

Path = SOURCES/BOOT.WIM
Folder = -
Size = 400000000

Path = SOURCES/INSTALL.ESD
Folder = -
Size = 3500000000
"""
        info = parse_7z_slt_listing(Path("/tmp/Win10.iso"), 4_000_000_000, sample)
        self.assertTrue(info.is_windows_iso)
        self.assertEqual(info.image_kind, "esd")
        self.assertFalse(info.needs_wim_split)
        self.assertFalse(info.unsupported_large_non_wim)

    def test_non_windows_iso_rejected(self) -> None:
        sample = """
----------
Path = casper/filesystem.squashfs
Folder = -
Size = 2500000000

Path = EFI/boot/bootx64.efi
Folder = -
Size = 1200000
"""
        info = parse_7z_slt_listing(Path("/tmp/ubuntu.iso"), 2_600_000_000, sample)
        self.assertFalse(info.is_windows_iso)
        self.assertIsNone(info.image_rel_path)

    def test_large_non_wim_file_flagged(self) -> None:
        big = FAT32_MAX_FILE_BYTES + 100
        sample = f"""
----------
Path = setup.exe
Folder = -
Size = 100000

Path = sources/install.esd
Folder = -
Size = {big}
"""
        info = parse_7z_slt_listing(Path("/tmp/bad.iso"), big + 100_000, sample)
        self.assertTrue(info.unsupported_large_non_wim)


if __name__ == "__main__":
    unittest.main()
