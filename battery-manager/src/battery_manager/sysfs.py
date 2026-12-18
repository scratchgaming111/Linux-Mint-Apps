"""Linux sysfs power supply discovery and battery telemetry reader."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_POWER_SUPPLY_PATH = Path("/sys/class/power_supply")


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _read_int(path: Path) -> int | None:
    text = _read_text(path)
    if text is None or text == "":
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _find_hwmon_temp_c(supply_dir: Path) -> float | None:
    """Read battery temperature in Celsius from linked hwmon/temp*_input if available."""
    for candidate in sorted(supply_dir.glob("hwmon*/temp*_input")):
        milli_c = _read_int(candidate)
        if milli_c is not None and -40_000 <= milli_c <= 150_000:
            return round(milli_c / 1000.0, 1)
    temp_tenths = _read_int(supply_dir / "temp")
    if temp_tenths is not None and -400 <= temp_tenths <= 1500:
        return round(temp_tenths / 10.0, 1)
    return None


@dataclass
class BatteryInfo:
    """Telemetry and health metrics for a single system battery."""

    name: str
    path: str
    present: bool
    status: str
    capacity_percent: int
    capacity_level: str | None
    manufacturer: str | None
    model_name: str | None
    serial_number: str | None
    technology: str | None
    cycle_count: int | None
    energy_full_design_wh: float | None
    energy_full_wh: float | None
    energy_now_wh: float | None
    power_watts: float | None
    voltage_volts: float | None
    voltage_min_design_volts: float | None
    health_percent: float | None
    wear_percent: float | None
    charge_end_threshold: int | None
    charge_start_threshold: int | None
    threshold_supported: bool
    threshold_writable_by_user: bool
    temperature_c: float | None
    eta_minutes: int | None
    raw_attributes: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PeripheralBattery:
    """Telemetry for a peripheral/HID device battery (mouse, stylus, touchscreen, etc.)."""

    name: str
    model_name: str | None
    capacity_percent: int | None
    status: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PowerSnapshot:
    """Complete system power snapshot at a point in time."""

    timestamp: str
    ac_online: bool | None
    ac_adapters: list[str]
    batteries: list[BatteryInfo]
    peripherals: list[PeripheralBattery]
    primary_battery: BatteryInfo | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "ac_online": self.ac_online,
            "ac_adapters": list(self.ac_adapters),
            "batteries": [b.to_dict() for b in self.batteries],
            "peripherals": [p.to_dict() for p in self.peripherals],
            "primary_battery": self.primary_battery.to_dict() if self.primary_battery else None,
        }


def _compute_energy_wh(supply_dir: Path, voltage_v: float | None) -> tuple[float | None, float | None, float | None]:
    """Return (design_wh, full_wh, now_wh) supporting energy_* (µWh) and charge_* (µAh)."""
    e_design = _read_int(supply_dir / "energy_full_design")
    e_full = _read_int(supply_dir / "energy_full")
    e_now = _read_int(supply_dir / "energy_now")

    if any(v is not None for v in (e_design, e_full, e_now)):
        return (
            round(e_design / 1_000_000.0, 3) if e_design is not None else None,
            round(e_full / 1_000_000.0, 3) if e_full is not None else None,
            round(e_now / 1_000_000.0, 3) if e_now is not None else None,
        )

    c_design = _read_int(supply_dir / "charge_full_design")
    c_full = _read_int(supply_dir / "charge_full")
    c_now = _read_int(supply_dir / "charge_now")
    if voltage_v and voltage_v > 0 and any(v is not None for v in (c_design, c_full, c_now)):
        return (
            round((c_design / 1_000_000.0) * voltage_v, 3) if c_design is not None else None,
            round((c_full / 1_000_000.0) * voltage_v, 3) if c_full is not None else None,
            round((c_now / 1_000_000.0) * voltage_v, 3) if c_now is not None else None,
        )
    return (None, None, None)


def _compute_power_watts(supply_dir: Path, voltage_v: float | None) -> float | None:
    """Return instantaneous power draw/charge in Watts."""
    p_uw = _read_int(supply_dir / "power_now")
    if p_uw is not None:
        return round(abs(p_uw) / 1_000_000.0, 2)
    c_ua = _read_int(supply_dir / "current_now")
    if c_ua is not None and voltage_v is not None:
        return round(abs(c_ua) / 1_000_000.0 * voltage_v, 2)
    return None


def _compute_eta_minutes(
    status: str,
    energy_now_wh: float | None,
    energy_full_wh: float | None,
    power_watts: float | None,
    end_threshold: int | None,
) -> int | None:
    """Estimate minutes to empty or target charge."""
    if power_watts is None or power_watts < 0.2 or energy_now_wh is None:
        return None
    normalized = status.lower()
    if normalized == "discharging":
        hours = energy_now_wh / power_watts
        return max(0, int(round(hours * 60)))
    if normalized == "charging" and energy_full_wh is not None:
        target_ratio = (end_threshold / 100.0) if end_threshold is not None else 1.0
        target_wh = energy_full_wh * target_ratio
        remaining_wh = max(0.0, target_wh - energy_now_wh)
        hours = remaining_wh / power_watts
        return max(0, int(round(hours * 60)))
    return None


def _is_peripheral_battery(supply_dir: Path) -> bool:
    name = supply_dir.name.lower()
    scope = (_read_text(supply_dir / "scope") or "").lower()
    if scope == "device" or name.startswith("hid-"):
        return True
    return False


def _read_uevent_map(supply_dir: Path) -> dict[str, str]:
    text = _read_text(supply_dir / "uevent")
    if not text:
        return {}
    result: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            result[k.strip()] = v.strip()
    return result


def read_battery(supply_dir: Path) -> BatteryInfo:
    """Read detailed telemetry from a single battery sysfs directory."""
    v_now_uv = _read_int(supply_dir / "voltage_now")
    v_min_uv = _read_int(supply_dir / "voltage_min_design")
    voltage_v = round(v_now_uv / 1_000_000.0, 3) if v_now_uv is not None else None
    v_min_v = round(v_min_uv / 1_000_000.0, 3) if v_min_uv is not None else None
    ref_voltage = v_min_v or voltage_v

    design_wh, full_wh, now_wh = _compute_energy_wh(supply_dir, ref_voltage)
    power_w = _compute_power_watts(supply_dir, voltage_v or ref_voltage)

    health_pct: float | None = None
    wear_pct: float | None = None
    if design_wh and full_wh and design_wh > 0:
        health_pct = round(min(100.0, (full_wh / design_wh) * 100.0), 1)
        wear_pct = round(max(0.0, 100.0 - health_pct), 1)

    end_thresh_path = supply_dir / "charge_control_end_threshold"
    start_thresh_path = supply_dir / "charge_control_start_threshold"
    end_thresh = _read_int(end_thresh_path) if end_thresh_path.exists() else None
    start_thresh = _read_int(start_thresh_path) if start_thresh_path.exists() else None
    thresh_supported = end_thresh_path.exists()
    thresh_writable = thresh_supported and os.access(end_thresh_path, os.W_OK)

    status = _read_text(supply_dir / "status") or "Unknown"
    capacity = _read_int(supply_dir / "capacity")
    if capacity is None and full_wh and now_wh is not None and full_wh > 0:
        capacity = int(round(max(0.0, min(100.0, (now_wh / full_wh) * 100.0))))
    capacity = max(0, min(100, capacity if capacity is not None else 0))

    eta = _compute_eta_minutes(status, now_wh, full_wh, power_w, end_thresh)

    return BatteryInfo(
        name=supply_dir.name,
        path=str(supply_dir),
        present=(_read_int(supply_dir / "present") != 0),
        status=status,
        capacity_percent=capacity,
        capacity_level=_read_text(supply_dir / "capacity_level"),
        manufacturer=_read_text(supply_dir / "manufacturer"),
        model_name=_read_text(supply_dir / "model_name"),
        serial_number=_read_text(supply_dir / "serial_number"),
        technology=_read_text(supply_dir / "technology"),
        cycle_count=_read_int(supply_dir / "cycle_count"),
        energy_full_design_wh=design_wh,
        energy_full_wh=full_wh,
        energy_now_wh=now_wh,
        power_watts=power_w,
        voltage_volts=voltage_v,
        voltage_min_design_volts=v_min_v,
        health_percent=health_pct,
        wear_percent=wear_pct,
        charge_end_threshold=end_thresh,
        charge_start_threshold=start_thresh,
        threshold_supported=thresh_supported,
        threshold_writable_by_user=thresh_writable,
        temperature_c=_find_hwmon_temp_c(supply_dir),
        eta_minutes=eta,
        raw_attributes=_read_uevent_map(supply_dir),
    )


def read_power_snapshot(
    power_supply_root: Path = DEFAULT_POWER_SUPPLY_PATH,
    preferred_battery: str = "",
) -> PowerSnapshot:
    """Inspect all power supplies under sysfs and return a structured PowerSnapshot."""
    batteries: list[BatteryInfo] = []
    peripherals: list[PeripheralBattery] = []
    ac_adapters: list[str] = []
    ac_online_values: list[bool] = []

    if power_supply_root.exists():
        for entry in sorted(power_supply_root.iterdir(), key=lambda p: p.name):
            if not entry.is_dir():
                continue
            supply_type = (_read_text(entry / "type") or "").lower()
            if supply_type == "mains":
                ac_adapters.append(entry.name)
                online = _read_int(entry / "online")
                if online is not None:
                    ac_online_values.append(online == 1)
            elif supply_type == "battery":
                if _is_peripheral_battery(entry):
                    peripherals.append(
                        PeripheralBattery(
                            name=entry.name,
                            model_name=_read_text(entry / "model_name"),
                            capacity_percent=_read_int(entry / "capacity"),
                            status=_read_text(entry / "status") or "Unknown",
                        )
                    )
                else:
                    batteries.append(read_battery(entry))

    primary: BatteryInfo | None = None
    if batteries:
        if preferred_battery:
            for bat in batteries:
                if bat.name == preferred_battery:
                    primary = bat
                    break
        if primary is None:
            primary = next((b for b in batteries if b.name == "BAT0"), batteries[0])

    ac_online: bool | None = any(ac_online_values) if ac_online_values else None
    timestamp = datetime.now(timezone.utc).isoformat()
    return PowerSnapshot(
        timestamp=timestamp,
        ac_online=ac_online,
        ac_adapters=ac_adapters,
        batteries=batteries,
        peripherals=peripherals,
        primary_battery=primary,
    )
