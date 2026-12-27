import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from win_usb_flasher.flasher import (
    build_helper_args,
    generate_win11_bypass_xml,
    parse_helper_line,
    sanitize_fat32_label,
    suggest_label_from_iso,
)


class TestFlasher(unittest.TestCase):
    def test_label_sanitization_and_suggestion(self) -> None:
        self.assertEqual(sanitize_fat32_label("win 11 setup!! long"), "WIN11SETUPL")
        self.assertEqual(sanitize_fat32_label("   "), "WININSTALL")
        self.assertEqual(suggest_label_from_iso(Path("Win11_24H2_English_x64.iso")), "WIN11SETUP")
        self.assertEqual(suggest_label_from_iso(Path("Windows_10_x64.iso")), "WIN10SETUP")
        self.assertEqual(suggest_label_from_iso(Path("Windows_Server_2025.iso")), "WINSERVER")
        self.assertEqual(suggest_label_from_iso(Path("custom.iso")), "WININSTALL")

    def test_build_helper_args_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            iso = Path(tmp) / "win11.iso"
            iso.write_bytes(b"iso")

            args = build_helper_args(
                iso_path=iso,
                device_path="/dev/sdb",
                partition_style="gpt",
                label="win11 setup",
                bypass_win11_reqs=True,
            )
            self.assertIn("--iso", args)
            self.assertIn("--device", args)
            self.assertIn("/dev/sdb", args)
            self.assertIn("GPT", args)
            self.assertIn("WIN11SETUP", args)
            self.assertIn("--bypass-win11-reqs", args)

            for bad_dev in ("/dev/nvme0n1", "/dev/sdb1", "/dev/loop0", "/dev/sda;rm"):
                with self.assertRaises(ValueError):
                    build_helper_args(iso, bad_dev)

            with self.assertRaises(ValueError):
                build_helper_args(iso, "/dev/sdb", partition_style="INVALID")

            not_iso = Path(tmp) / "file.img"
            not_iso.write_bytes(b"x")
            with self.assertRaises(ValueError):
                build_helper_args(not_iso, "/dev/sdb")

    def test_parse_helper_events(self) -> None:
        e1 = parse_helper_line("[STEP] Formatting USB...")
        self.assertEqual(e1.kind, "step")
        self.assertEqual(e1.text, "Formatting USB...")

        e2 = parse_helper_line("[PROGRESS] 42")
        self.assertEqual(e2.kind, "progress")
        self.assertEqual(e2.percent, 42)

        e3 = parse_helper_line("[PROGRESS] 999")
        self.assertEqual(e3.percent, 100)

        e4 = parse_helper_line("[DONE] All set")
        self.assertEqual(e4.kind, "done")
        self.assertEqual(e4.percent, 100)

        e5 = parse_helper_line("[ERROR] Boom")
        self.assertEqual(e5.kind, "error")
        self.assertEqual(e5.text, "Boom")

        e6 = parse_helper_line("Splitting WIM: 63% complete")
        self.assertEqual(e6.kind, "progress")
        self.assertEqual(e6.percent, 63)

    def test_bypass_xml_is_valid_and_matches_helper(self) -> None:
        xml_text = generate_win11_bypass_xml()
        root = ET.fromstring(xml_text)
        self.assertTrue(root.tag.endswith("unattend"))
        for key in (
            "BypassTPMCheck",
            "BypassSecureBootCheck",
            "BypassRAMCheck",
            "BypassCPUCheck",
            "BypassStorageCheck",
        ):
            self.assertIn(key, xml_text)

        helper_text = (
            Path(__file__).resolve().parents[1] / "packaging" / "lib" / "win-usb-helper"
        ).read_text(encoding="utf-8")
        self.assertIn(xml_text.strip(), helper_text)


if __name__ == "__main__":
    unittest.main()
