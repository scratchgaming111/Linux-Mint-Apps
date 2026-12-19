"""Tests for hardware controller, helper persistence, and recommendations."""

import tempfile
import threading
import time
import unittest
from pathlib import Path

from battery_manager.controller import (
    evaluate_health_recommendations,
    is_boot_persistence_configured,
    is_gui_autostart_enabled,
    set_charge_threshold,
    set_gui_autostart_enabled,
)
from battery_manager.helper import apply_threshold_sysfs, restore_saved_threshold
from battery_manager.sysfs import read_power_snapshot


class TestController(unittest.TestCase):
    def test_apply_and_restore_threshold_in_mock_sysfs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "power_supply"
            bat_dir = root / "BAT0"
            bat_dir.mkdir(parents=True)
            (bat_dir / "type").write_text("Battery\n", encoding="utf-8")
            (bat_dir / "charge_control_end_threshold").write_text("100\n", encoding="utf-8")
            etc_conf = Path(tmp) / "etc" / "threshold.conf"

            apply_threshold_sysfs("BAT0", 80, persist=True, sysfs_root=root, etc_config_path=etc_conf)
            self.assertEqual((bat_dir / "charge_control_end_threshold").read_text(encoding="utf-8").strip(), "80")

            persisted, val = is_boot_persistence_configured(etc_conf)
            self.assertTrue(persisted)
            self.assertEqual(val, 80)

            # Simulate reboot resetting sysfs back to 100
            (bat_dir / "charge_control_end_threshold").write_text("100\n", encoding="utf-8")
            self.assertTrue(restore_saved_threshold(sysfs_root=root, etc_config_path=etc_conf))
            self.assertEqual((bat_dir / "charge_control_end_threshold").read_text(encoding="utf-8").strip(), "80")

    def test_set_charge_threshold_direct_when_writable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "power_supply"
            bat_dir = root / "BAT0"
            bat_dir.mkdir(parents=True)
            (bat_dir / "charge_control_end_threshold").write_text("100\n", encoding="utf-8")
            etc_dir = Path(tmp) / "etc"
            etc_dir.mkdir()
            etc_conf = etc_dir / "threshold.conf"

            res = set_charge_threshold("BAT0", 60, persist=True, sysfs_root=root, etc_config_path=etc_conf)
            self.assertTrue(res.ok)
            self.assertEqual((bat_dir / "charge_control_end_threshold").read_text(encoding="utf-8").strip(), "60")

    def test_invalid_battery_name_rejected(self) -> None:
        with self.assertRaises(ValueError):
            apply_threshold_sysfs("../etc", 80)

    def test_recommendations_for_100_limit_and_moderate_wear(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bat = root / "BAT0"
            bat.mkdir()
            for k, v in {
                "type": "Battery",
                "present": "1",
                "status": "Full",
                "capacity": "100",
                "energy_full_design": "70000000",
                "energy_full": "59500000",
                "energy_now": "59500000",
                "charge_control_end_threshold": "100",
                "cycle_count": "75",
            }.items():
                (bat / k).write_text(f"{v}\n", encoding="utf-8")

            snap = read_power_snapshot(root)
            recs = evaluate_health_recommendations(snap.primary_battery, True)
            titles = [r.title for r in recs]
            self.assertTrue(any("80%" in t for t in titles))
            self.assertTrue(any("85.0%" in t for t in titles))

    def test_restore_waits_for_delayed_sysfs_threshold(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "power_supply"
            bat_dir = root / "BAT0"
            bat_dir.mkdir(parents=True)
            etc_conf = Path(tmp) / "etc" / "threshold.conf"
            etc_conf.parent.mkdir(parents=True)
            etc_conf.write_text('{"battery": "BAT0", "threshold": 60}\n', encoding="utf-8")

            def _create_delayed_sysfs() -> None:
                time.sleep(0.15)
                (bat_dir / "charge_control_end_threshold").write_text("100\n", encoding="utf-8")

            thread = threading.Thread(target=_create_delayed_sysfs, daemon=True)
            thread.start()
            ok = restore_saved_threshold(
                sysfs_root=root,
                etc_config_path=etc_conf,
                wait_seconds=2.0,
                poll_interval=0.05,
            )
            thread.join(timeout=2.0)
            self.assertTrue(ok)
            self.assertEqual((bat_dir / "charge_control_end_threshold").read_text(encoding="utf-8").strip(), "60")

    def test_gui_autostart_toggle_with_system_desktop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sys_desktop = tmp_path / "etc_xdg_autostart" / "battery-manager.desktop"
            sys_desktop.parent.mkdir(parents=True)
            sys_desktop.write_text("[Desktop Entry]\nExec=/usr/bin/battery-manager --tray\n", encoding="utf-8")
            user_dir = tmp_path / "user_autostart"

            self.assertTrue(is_gui_autostart_enabled(user_autostart_dir=user_dir, system_desktop_path=sys_desktop))

            set_gui_autostart_enabled(False, user_autostart_dir=user_dir, system_desktop_path=sys_desktop)
            self.assertFalse(is_gui_autostart_enabled(user_autostart_dir=user_dir, system_desktop_path=sys_desktop))
            self.assertTrue((user_dir / "battery-manager.desktop").exists())

            set_gui_autostart_enabled(True, user_autostart_dir=user_dir, system_desktop_path=sys_desktop)
            self.assertTrue(is_gui_autostart_enabled(user_autostart_dir=user_dir, system_desktop_path=sys_desktop))
            self.assertFalse((user_dir / "battery-manager.desktop").exists())

    def test_gui_autostart_toggle_without_system_desktop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sys_desktop = tmp_path / "missing.desktop"
            user_dir = tmp_path / "user_autostart"

            self.assertFalse(is_gui_autostart_enabled(user_autostart_dir=user_dir, system_desktop_path=sys_desktop))

            created = set_gui_autostart_enabled(True, user_autostart_dir=user_dir, system_desktop_path=sys_desktop)
            self.assertIsNotNone(created)
            self.assertTrue(is_gui_autostart_enabled(user_autostart_dir=user_dir, system_desktop_path=sys_desktop))
            self.assertIn("--tray", (user_dir / "battery-manager.desktop").read_text(encoding="utf-8"))

            set_gui_autostart_enabled(False, user_autostart_dir=user_dir, system_desktop_path=sys_desktop)
            self.assertFalse(is_gui_autostart_enabled(user_autostart_dir=user_dir, system_desktop_path=sys_desktop))


if __name__ == "__main__":
    unittest.main()
