"""Unit tests for config persistence, device profiles, and history."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from pixel_watch_connect.config import AppConfig, load_config, save_config


class TestConfig(unittest.TestCase):
    def test_default_profiles_include_watch_and_pixel10(self) -> None:
        cfg = AppConfig()
        watch = cfg.match_profile("watch")
        pixel10 = cfg.match_profile("pixel10")
        self.assertIsNotNone(watch)
        self.assertEqual(watch.mdns, "Android_1ME5AXEE.local:4304")
        self.assertEqual(watch.ip, "192.168.0.165:43047")
        self.assertIsNotNone(pixel10)
        self.assertEqual(pixel10.name, "Google Pixel 10")
        self.assertEqual(pixel10.mdns, "Android_8Y5S1W6P.local:37625")
        self.assertEqual(pixel10.ip, "192.168.0.102:37625")

    def test_save_and_load_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg = AppConfig()
            cfg.upsert_profile("Google Pixel 10", mdns="Android_8Y5S1W6P.local:37625", ip="192.168.0.102:37625")
            cfg.record("Android_1ME5AXEE.local:4304", "mdns", resolved_ip="192.168.0.165", device_name="Google Pixel Watch 5")
            cfg.record("192.168.0.102:37625", "ip", resolved_ip="192.168.0.102", device_name="Google Pixel 10")
            cfg.record("android_1me5axee.local:4304", "mdns", resolved_ip="192.168.0.165", device_name="Google Pixel Watch 5")
            save_config(cfg, cfg_path)

            loaded = load_config(cfg_path)
            self.assertEqual(loaded.active_profile, "Google Pixel 10")
            self.assertEqual(loaded.last_ip, "192.168.0.102:37625")
            self.assertEqual(loaded.last_mdns, "android_1me5axee.local:4304")
            self.assertEqual(len(loaded.history), 2)
            self.assertEqual(loaded.history[0].kind, "mdns")
            self.assertEqual(loaded.history[0].device_name, "Google Pixel Watch 5")
            self.assertEqual(loaded.history[1].device_name, "Google Pixel 10")

    def test_upgrade_from_v1_config_seeds_default_profiles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(json.dumps({"last_mdns": "Android_1ME5AXEE.local:4304", "history": []}), encoding="utf-8")
            loaded = load_config(cfg_path)
            self.assertEqual(len(loaded.profiles), 2)
            self.assertIsNotNone(loaded.match_profile("pixel 10"))
            self.assertIsNotNone(loaded.match_profile("watch 5"))

    def test_remove_profile_updates_active(self) -> None:
        cfg = AppConfig()
        cfg.active_profile = "Google Pixel 10"
        self.assertTrue(cfg.remove_profile("Google Pixel 10"))
        self.assertEqual(cfg.active_profile, "Google Pixel Watch 5")
        self.assertFalse(cfg.remove_profile("Nonexistent Device"))


if __name__ == "__main__":
    unittest.main()
