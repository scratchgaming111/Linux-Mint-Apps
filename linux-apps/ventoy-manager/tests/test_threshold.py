"""Tests for storage threshold evaluation and settings persistence."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ventoy_manager.config import (
    COMMON_THRESHOLDS_GB,
    RECOMMENDED_THRESHOLD_GB,
    AppSettings,
    load_settings,
    save_settings,
)
from ventoy_manager.threshold import evaluate_drive_threshold, format_capacity


class ThresholdTests(unittest.TestCase):
    def test_common_presets_and_recommendation(self) -> None:
        self.assertEqual(COMMON_THRESHOLDS_GB, (16, 32, 64, 128, 256))
        self.assertEqual(len(COMMON_THRESHOLDS_GB), 5)
        self.assertEqual(RECOMMENDED_THRESHOLD_GB, 64)
        defaults = AppSettings()
        self.assertFalse(defaults.show_blocked_drives)
        self.assertTrue(defaults.organize_by_os)

    def test_60gb_manual_threshold_vs_64gb_recommended(self) -> None:
        real_64gb_stick = 62_914_560_000  # ~62.9 GB decimal (~58.6 GiB)
        # Strict 60 GB decimal blocks a real 64 GB flash drive
        settings_60 = AppSettings(storage_threshold_gb=60)
        self.assertFalse(evaluate_drive_threshold(real_64gb_stick, settings_60, "Flash").allowed)
        # Recommended 64 GB decimal allows it while still blocking 128 GB+
        settings_64 = AppSettings(storage_threshold_gb=64)
        self.assertTrue(evaluate_drive_threshold(real_64gb_stick, settings_64, "Flash").allowed)
        self.assertFalse(evaluate_drive_threshold(125_000_000_000, settings_64, "BigFlash").allowed)

    def test_64gb_threshold_allows_64gb_flash_and_blocks_larger(self) -> None:
        settings = AppSettings(storage_threshold_gb=64)
        # Commercial 64 GB flash (~62.9 GB)
        ok = evaluate_drive_threshold(62_914_560_000, settings, "Flash (/dev/sda)")
        self.assertTrue(ok.allowed)

        # Commercial 128 GB flash (~125 GB)
        blocked = evaluate_drive_threshold(125_000_000_000, settings, "BigDrive (/dev/sdb)")
        self.assertFalse(blocked.allowed)
        self.assertIn("64 GB", blocked.headline)
        self.assertIn("large storage", blocked.message.lower())
        self.assertIn("smaller", blocked.message.lower())

    def test_32gb_threshold_blocks_64gb_drive(self) -> None:
        settings = AppSettings(storage_threshold_gb=32)
        res = evaluate_drive_threshold(62_914_560_000, settings, "Flash (/dev/sda)")
        self.assertFalse(res.allowed)
        self.assertIn("32 GB", res.message)

    def test_strict_smaller_than_blocks_exact_threshold(self) -> None:
        settings = AppSettings(storage_threshold_gb=64, strict_smaller_than=True)
        exact = evaluate_drive_threshold(64_000_000_000, settings, "Exact (/dev/sdc)")
        self.assertFalse(exact.allowed)
        smaller = evaluate_drive_threshold(62_914_560_000, settings, "Smaller (/dev/sda)")
        self.assertTrue(smaller.allowed)

    def test_settings_roundtrip_and_sanitization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "settings.json"
            saved = save_settings(
                AppSettings(
                    storage_threshold_gb=96,
                    strict_smaller_than=True,
                    default_partition_style="GPT",
                    default_label="MY_VENTOY_LONG_LABEL",
                ),
                cfg_path,
            )
            self.assertEqual(saved.storage_threshold_gb, 96)
            self.assertEqual(saved.default_label, "MY_VENTOY_L")
            loaded = load_settings(cfg_path)
            self.assertEqual(loaded.storage_threshold_gb, 96)
            self.assertTrue(loaded.strict_smaller_than)
            self.assertEqual(loaded.default_partition_style, "GPT")

    def test_format_capacity(self) -> None:
        self.assertIn("62.9 GB", format_capacity(62_914_560_000))
        self.assertIn("1.00 TB", format_capacity(1_000_000_000_000))


if __name__ == "__main__":
    unittest.main()
