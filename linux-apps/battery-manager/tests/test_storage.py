"""Tests for SQLite telemetry storage, queries, pruning, and export."""

import csv
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from battery_manager.storage import BatteryStorage
from battery_manager.sysfs import BatteryInfo, PowerSnapshot


def _make_snapshot(ts: str, cap: int, power: float, health: float, ac: bool) -> PowerSnapshot:
    bat = BatteryInfo(
        name="BAT0",
        path="/sys/class/power_supply/BAT0",
        present=True,
        status="Charging" if ac else "Discharging",
        capacity_percent=cap,
        capacity_level="Normal",
        manufacturer="OEM",
        model_name="X160745",
        serial_number="123",
        technology="Li-ion",
        cycle_count=72,
        energy_full_design_wh=70.0,
        energy_full_wh=round(70.0 * (health / 100.0), 2),
        energy_now_wh=round(70.0 * (cap / 100.0), 2),
        power_watts=power,
        voltage_volts=16.5,
        voltage_min_design_volts=15.8,
        health_percent=health,
        wear_percent=round(100.0 - health, 1),
        charge_end_threshold=80,
        charge_start_threshold=None,
        threshold_supported=True,
        threshold_writable_by_user=False,
        temperature_c=30.0,
        eta_minutes=90,
    )
    return PowerSnapshot(
        timestamp=ts,
        ac_online=ac,
        ac_adapters=["AC0"],
        batteries=[bat],
        peripherals=[],
        primary_battery=bat,
    )


class TestStorage(unittest.TestCase):
    def test_record_query_summary_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "history.db"
            store = BatteryStorage(db_path)

            now = datetime.now(timezone.utc)
            store.record_snapshot(_make_snapshot((now - timedelta(minutes=20)).isoformat(), 40, 10.0, 88.0, False))
            store.record_snapshot(_make_snapshot((now - timedelta(minutes=10)).isoformat(), 60, 20.0, 87.5, True))
            store.record_event("threshold_change", "Set to 80%", {"threshold": 80})

            samples = store.query_samples(hours=24)
            self.assertEqual(len(samples), 2)

            summary = store.compute_summary(hours=24)
            self.assertEqual(summary.sample_count, 2)
            self.assertEqual(summary.avg_power_watts, 15.0)
            self.assertEqual(summary.peak_power_watts, 20.0)
            self.assertEqual(summary.min_capacity, 40)
            self.assertEqual(summary.max_capacity, 60)
            self.assertEqual(summary.health_delta_percent, -0.5)
            self.assertEqual(summary.ac_connected_ratio, 50.0)

            csv_path = Path(tmp) / "out.csv"
            json_path = Path(tmp) / "out.json"
            self.assertEqual(store.export_csv(csv_path), 2)
            self.assertEqual(store.export_json(json_path), 2)

            with csv_path.open(encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
                self.assertEqual(len(rows), 2)

            payload = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["sample_count"], 2)
            self.assertEqual(len(payload["events"]), 1)

    def test_prune_old_samples(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = BatteryStorage(Path(tmp) / "history.db")
            now = datetime.now(timezone.utc)
            old_ts = (now - timedelta(days=200)).isoformat()
            new_ts = now.isoformat()
            store.record_snapshot(_make_snapshot(old_ts, 50, 12.0, 90.0, True))
            store.record_snapshot(_make_snapshot(new_ts, 80, 8.0, 87.0, True))

            removed = store.prune_old_samples(180)
            self.assertEqual(removed, 1)
            self.assertEqual(len(store.query_samples(hours=None)), 1)


if __name__ == "__main__":
    unittest.main()
