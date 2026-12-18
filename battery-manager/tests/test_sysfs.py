"""Tests for sysfs power supply parsing."""

import tempfile
import unittest
from pathlib import Path

from battery_manager.sysfs import read_power_snapshot


def _write_attrs(folder: Path, attrs: dict[str, str]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for k, v in attrs.items():
        (folder / k).write_text(f"{v}\n", encoding="utf-8")


class TestSysfsReader(unittest.TestCase):
    def test_energy_battery_and_hid_separation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_attrs(root / "AC0", {"type": "Mains", "online": "1"})
            _write_attrs(
                root / "BAT0",
                {
                    "type": "Battery",
                    "present": "1",
                    "status": "Discharging",
                    "capacity": "50",
                    "energy_full_design": "80000000",
                    "energy_full": "72000000",
                    "energy_now": "36000000",
                    "power_now": "12000000",
                    "voltage_now": "15400000",
                    "voltage_min_design": "15200000",
                    "cycle_count": "45",
                    "charge_control_end_threshold": "80",
                    "manufacturer": "ASUS",
                    "model_name": "B41N1911",
                },
            )
            _write_attrs(
                root / "BAT0" / "hwmon3",
                {"temp1_input": "31500"},
            )
            _write_attrs(
                root / "hid-1234-battery",
                {"type": "Battery", "scope": "Device", "capacity": "90", "status": "Discharging", "model_name": "Mouse"},
            )

            snap = read_power_snapshot(root)
            self.assertTrue(snap.ac_online)
            self.assertEqual(len(snap.batteries), 1)
            self.assertEqual(len(snap.peripherals), 1)

            bat = snap.primary_battery
            self.assertIsNotNone(bat)
            assert bat is not None
            self.assertEqual(bat.name, "BAT0")
            self.assertEqual(bat.health_percent, 90.0)
            self.assertEqual(bat.wear_percent, 10.0)
            self.assertEqual(bat.power_watts, 12.0)
            self.assertEqual(bat.eta_minutes, 180)
            self.assertEqual(bat.temperature_c, 31.5)
            self.assertTrue(bat.threshold_supported)
            self.assertEqual(bat.charge_end_threshold, 80)

    def test_charge_uah_battery_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_attrs(root / "ADP1", {"type": "Mains", "online": "0"})
            _write_attrs(
                root / "BAT1",
                {
                    "type": "Battery",
                    "present": "1",
                    "status": "Charging",
                    "capacity": "60",
                    "charge_full_design": "5000000",
                    "charge_full": "4500000",
                    "charge_now": "2700000",
                    "current_now": "1500000",
                    "voltage_now": "12000000",
                    "voltage_min_design": "10000000",
                },
            )

            snap = read_power_snapshot(root)
            self.assertFalse(snap.ac_online)
            bat = snap.primary_battery
            assert bat is not None
            self.assertEqual(bat.energy_full_design_wh, 50.0)
            self.assertEqual(bat.energy_full_wh, 45.0)
            self.assertEqual(bat.health_percent, 90.0)
            self.assertEqual(bat.power_watts, 18.0)
            self.assertFalse(bat.threshold_supported)


if __name__ == "__main__":
    unittest.main()
