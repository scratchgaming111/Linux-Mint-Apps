"""SQLite time-series storage and analytics for battery telemetry."""

from __future__ import annotations

import csv
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .config import get_data_dir
from .sysfs import BatteryInfo, PowerSnapshot


@dataclass
class SampleRecord:
    ts_utc: str
    battery_name: str
    capacity_percent: int
    status: str
    ac_online: bool | None
    power_watts: float | None
    voltage_volts: float | None
    energy_now_wh: float | None
    energy_full_wh: float | None
    energy_full_design_wh: float | None
    health_percent: float | None
    cycle_count: int | None
    charge_end_threshold: int | None
    temperature_c: float | None


@dataclass
class EventRecord:
    ts_utc: str
    event_type: str
    summary: str
    details: dict[str, Any]


@dataclass
class HistorySummary:
    sample_count: int
    avg_power_watts: float | None
    peak_power_watts: float | None
    min_capacity: int | None
    max_capacity: int | None
    latest_health_percent: float | None
    health_delta_percent: float | None
    ac_connected_ratio: float | None


class BatteryStorage:
    """Thread-safe SQLite logger and query engine for battery history."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (get_data_dir() / "history.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS samples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_utc TEXT NOT NULL,
                    battery_name TEXT NOT NULL,
                    capacity_percent INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    ac_online INTEGER,
                    power_watts REAL,
                    voltage_volts REAL,
                    energy_now_wh REAL,
                    energy_full_wh REAL,
                    energy_full_design_wh REAL,
                    health_percent REAL,
                    cycle_count INTEGER,
                    charge_end_threshold INTEGER,
                    temperature_c REAL
                );
                CREATE INDEX IF NOT EXISTS idx_samples_ts ON samples(ts_utc);
                CREATE INDEX IF NOT EXISTS idx_samples_bat_ts ON samples(battery_name, ts_utc);

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_utc TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    details_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts_utc);
                """
            )

    def record_snapshot(self, snapshot: PowerSnapshot) -> bool:
        """Persist the primary battery reading from a PowerSnapshot."""
        bat: BatteryInfo | None = snapshot.primary_battery
        if bat is None:
            return False
        ac_val = None if snapshot.ac_online is None else (1 if snapshot.ac_online else 0)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO samples (
                    ts_utc, battery_name, capacity_percent, status, ac_online,
                    power_watts, voltage_volts, energy_now_wh, energy_full_wh,
                    energy_full_design_wh, health_percent, cycle_count,
                    charge_end_threshold, temperature_c
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot.timestamp,
                    bat.name,
                    bat.capacity_percent,
                    bat.status,
                    ac_val,
                    bat.power_watts,
                    bat.voltage_volts,
                    bat.energy_now_wh,
                    bat.energy_full_wh,
                    bat.energy_full_design_wh,
                    bat.health_percent,
                    bat.cycle_count,
                    bat.charge_end_threshold,
                    bat.temperature_c,
                ),
            )
        return True

    def record_event(
        self,
        event_type: str,
        summary: str,
        details: dict[str, Any] | None = None,
        ts_utc: str | None = None,
    ) -> None:
        """Insert a discrete event (threshold change, power transition, alert)."""
        timestamp = ts_utc or datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO events (ts_utc, event_type, summary, details_json) VALUES (?, ?, ?, ?)",
                (timestamp, event_type, summary, json.dumps(details or {})),
            )

    def query_samples(self, hours: int | None = 24, battery_name: str | None = None) -> list[SampleRecord]:
        """Return chronological samples within the requested lookback window."""
        clauses: list[str] = []
        params: list[Any] = []
        if hours is not None and hours > 0:
            cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
            clauses.append("ts_utc >= ?")
            params.append(cutoff)
        if battery_name:
            clauses.append("battery_name = ?")
            params.append(battery_name)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM samples {where} ORDER BY ts_utc ASC"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        return [
            SampleRecord(
                ts_utc=row["ts_utc"],
                battery_name=row["battery_name"],
                capacity_percent=row["capacity_percent"],
                status=row["status"],
                ac_online=None if row["ac_online"] is None else bool(row["ac_online"]),
                power_watts=row["power_watts"],
                voltage_volts=row["voltage_volts"],
                energy_now_wh=row["energy_now_wh"],
                energy_full_wh=row["energy_full_wh"],
                energy_full_design_wh=row["energy_full_design_wh"],
                health_percent=row["health_percent"],
                cycle_count=row["cycle_count"],
                charge_end_threshold=row["charge_end_threshold"],
                temperature_c=row["temperature_c"],
            )
            for row in rows
        ]

    def query_events(self, limit: int = 50) -> list[EventRecord]:
        """Return recent events in reverse chronological order."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT ts_utc, event_type, summary, details_json FROM events ORDER BY ts_utc DESC LIMIT ?",
                (limit,),
            ).fetchall()
        results: list[EventRecord] = []
        for row in rows:
            try:
                details = json.loads(row["details_json"])
            except json.JSONDecodeError:
                details = {}
            results.append(
                EventRecord(
                    ts_utc=row["ts_utc"],
                    event_type=row["event_type"],
                    summary=row["summary"],
                    details=details,
                )
            )
        return results

    def compute_summary(self, hours: int | None = 24, battery_name: str | None = None) -> HistorySummary:
        """Compute aggregate statistics over the specified timeframe."""
        samples = self.query_samples(hours=hours, battery_name=battery_name)
        if not samples:
            return HistorySummary(
                sample_count=0,
                avg_power_watts=None,
                peak_power_watts=None,
                min_capacity=None,
                max_capacity=None,
                latest_health_percent=None,
                health_delta_percent=None,
                ac_connected_ratio=None,
            )

        powers = [s.power_watts for s in samples if s.power_watts is not None and s.power_watts > 0]
        caps = [s.capacity_percent for s in samples]
        healths = [s.health_percent for s in samples if s.health_percent is not None]
        ac_vals = [s.ac_online for s in samples if s.ac_online is not None]

        health_delta: float | None = None
        if len(healths) >= 2:
            health_delta = round(healths[-1] - healths[0], 2)

        return HistorySummary(
            sample_count=len(samples),
            avg_power_watts=round(sum(powers) / len(powers), 2) if powers else None,
            peak_power_watts=round(max(powers), 2) if powers else None,
            min_capacity=min(caps) if caps else None,
            max_capacity=max(caps) if caps else None,
            latest_health_percent=healths[-1] if healths else None,
            health_delta_percent=health_delta,
            ac_connected_ratio=round((sum(1 for a in ac_vals if a) / len(ac_vals)) * 100.0, 1) if ac_vals else None,
        )

    def prune_old_samples(self, retention_days: int) -> int:
        """Delete samples older than retention_days and return rows removed."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=retention_days)).isoformat()
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM samples WHERE ts_utc < ?", (cutoff,))
            conn.execute("DELETE FROM events WHERE ts_utc < ?", (cutoff,))
            return cur.rowcount

    def export_csv(self, destination: Path, hours: int | None = None) -> int:
        """Export recorded samples to a CSV file."""
        samples = self.query_samples(hours=hours)
        destination.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "ts_utc",
            "battery_name",
            "capacity_percent",
            "status",
            "ac_online",
            "power_watts",
            "voltage_volts",
            "energy_now_wh",
            "energy_full_wh",
            "energy_full_design_wh",
            "health_percent",
            "cycle_count",
            "charge_end_threshold",
            "temperature_c",
        ]
        with destination.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            for sample in samples:
                writer.writerow(sample.__dict__)
        return len(samples)

    def export_json(self, destination: Path, hours: int | None = None) -> int:
        """Export recorded samples and recent events to a JSON file."""
        samples = self.query_samples(hours=hours)
        events = self.query_events(limit=200)
        destination.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "sample_count": len(samples),
            "samples": [s.__dict__ for s in samples],
            "events": [e.__dict__ for e in events],
        }
        destination.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return len(samples)
