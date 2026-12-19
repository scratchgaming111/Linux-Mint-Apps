"""Tests for daemon automation rules, alerts, and state transitions."""

import tempfile
import unittest
from pathlib import Path

from battery_manager.config import AppConfig
from battery_manager.daemon import BatteryDaemon
from battery_manager.storage import BatteryStorage


def _write_power_supply(root: Path, ac_online: str, status: str, capacity: str, power_uw: str = "10000000") -> None:
    ac = root / "AC0"
    ac.mkdir(parents=True, exist_ok=True)
    (ac / "type").write_text("Mains\n", encoding="utf-8")
    (ac / "online").write_text(f"{ac_online}\n", encoding="utf-8")

    bat = root / "BAT0"
    bat.mkdir(parents=True, exist_ok=True)
    for k, v in {
        "type": "Battery",
        "present": "1",
        "status": status,
        "capacity": capacity,
        "energy_full_design": "70000000",
        "energy_full": "61000000",
        "energy_now": "30500000",
        "power_now": power_uw,
        "charge_control_end_threshold": "100",
    }.items():
        (bat / k).write_text(f"{v}\n", encoding="utf-8")


class TestDaemon(unittest.TestCase):
    def test_ac_transition_auto_profile_and_low_battery_alert(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ps_root = tmp_path / "power_supply"
            cfg_path = tmp_path / "config.json"
            db_path = tmp_path / "history.db"

            AppConfig(
                auto_switch_power_profile=True,
                ac_power_profile="balanced",
                battery_power_profile="power-saver",
                notify_low_battery=True,
                low_battery_percent=20,
                notify_charge_target=True,
                charge_target_notify_percent=85,
            ).save(cfg_path)

            notifications: list[tuple[str, str, str]] = []
            profiles_set: list[str] = []

            daemon = BatteryDaemon(
                storage=BatteryStorage(db_path),
                config_path=cfg_path,
                power_supply_root=ps_root,
                notifier=lambda t, b, u: notifications.append((t, b, u)),
                profile_setter=lambda p: profiles_set.append(p),
            )

            # Tick 1: On AC at 90% -> triggers charge target notification once
            _write_power_supply(ps_root, "1", "Charging", "90")
            daemon.step_once()
            self.assertEqual(len(notifications), 1)
            self.assertIn("Charge Target", notifications[0][0])

            # Tick 2: Still on AC at 92% -> should not spam
            _write_power_supply(ps_root, "1", "Charging", "92")
            daemon.step_once()
            self.assertEqual(len(notifications), 1)

            # Tick 3: Unplugged and dropped to 15% -> switches profile + triggers low battery alert
            _write_power_supply(ps_root, "0", "Discharging", "15")
            daemon.step_once()
            self.assertEqual(profiles_set, ["power-saver"])
            self.assertEqual(len(notifications), 2)
            self.assertIn("Low Battery", notifications[1][0])

            events = daemon.storage.query_events(limit=20)
            event_types = {e.event_type for e in events}
            self.assertIn("ac_transition", event_types)
            self.assertIn("profile_switch", event_types)
            self.assertIn("alert_low_battery", event_types)


if __name__ == "__main__":
    unittest.main()
