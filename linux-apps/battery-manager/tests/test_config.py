"""Tests for configuration loading, clamping, and saving."""

import tempfile
import unittest
from pathlib import Path

from battery_manager.config import AppConfig, clamp_threshold


class TestConfig(unittest.TestCase):
    def test_clamp_threshold(self) -> None:
        self.assertEqual(clamp_threshold(20), 40)
        self.assertEqual(clamp_threshold(80), 80)
        self.assertEqual(clamp_threshold(120), 100)

    def test_load_missing_returns_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = AppConfig.load(Path(tmp) / "missing.json")
            self.assertEqual(cfg.target_threshold, 80)
            self.assertEqual(cfg.preset, "balanced")
            self.assertTrue(cfg.persist_threshold_on_boot)

    def test_save_and_reload_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            cfg = AppConfig(target_threshold=60, preset="lifespan", auto_switch_power_profile=True)
            cfg.save(path)

            reloaded = AppConfig.load(path)
            self.assertEqual(reloaded.target_threshold, 60)
            self.assertEqual(reloaded.preset, "lifespan")
            self.assertTrue(reloaded.auto_switch_power_profile)

    def test_invalid_json_falls_back_to_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text("{not valid json", encoding="utf-8")
            cfg = AppConfig.load(path)
            self.assertEqual(cfg.target_threshold, 80)


if __name__ == "__main__":
    unittest.main()
