"""Configuration management and charge threshold presets."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

THRESHOLD_PRESETS: dict[str, dict[str, Any]] = {
    "lifespan": {
        "label": "Maximum Lifespan",
        "threshold": 60,
        "description": "Best for laptops mostly plugged in at a desk; minimizes high-voltage cell stress.",
    },
    "balanced": {
        "label": "Balanced Care",
        "threshold": 80,
        "description": "Recommended daily balance between battery longevity and portable runtime.",
    },
    "travel": {
        "label": "Full Charge (Travel)",
        "threshold": 100,
        "description": "Charges to 100% for maximum unplugged runtime when traveling.",
    },
}

DEFAULT_MIN_THRESHOLD = 40
DEFAULT_MAX_THRESHOLD = 100


def get_config_dir() -> Path:
    """Return the XDG config directory for battery-manager."""
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config) if xdg_config else Path.home() / ".config"
    return base / "battery-manager"


def get_data_dir() -> Path:
    """Return the XDG data directory for battery-manager."""
    xdg_data = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
    return base / "battery-manager"


def clamp_threshold(value: int, minimum: int = DEFAULT_MIN_THRESHOLD, maximum: int = DEFAULT_MAX_THRESHOLD) -> int:
    """Clamp a charge threshold percentage to safe bounds."""
    return max(minimum, min(maximum, int(value)))


@dataclass
class AppConfig:
    """Persistent user preferences for Battery Health Manager."""

    target_threshold: int = 80
    preset: str = "balanced"
    persist_threshold_on_boot: bool = True
    poll_interval_seconds: int = 60
    retention_days: int = 180
    notify_low_battery: bool = True
    low_battery_percent: int = 20
    notify_charge_target: bool = True
    charge_target_notify_percent: int = 85
    notify_high_power: bool = False
    high_power_watts: float = 45.0
    auto_switch_power_profile: bool = False
    ac_power_profile: str = "balanced"
    battery_power_profile: str = "power-saver"
    preferred_battery: str = ""
    minimize_to_tray: bool = True
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, config_path: Path | None = None) -> AppConfig:
        """Load configuration from disk, falling back to defaults on missing or invalid JSON."""
        path = config_path or (get_config_dir() / "config.json")
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        if not isinstance(raw, dict):
            return cls()

        defaults = cls()
        known_fields = set(cls.__dataclass_fields__.keys()) - {"extra"}
        kwargs: dict[str, Any] = {}
        extra: dict[str, Any] = {}
        for key, value in raw.items():
            if key in known_fields:
                kwargs[key] = value
            elif key != "extra":
                extra[key] = value

        cfg = cls(**{**asdict(defaults), **kwargs, "extra": extra})
        cfg.target_threshold = clamp_threshold(cfg.target_threshold)
        cfg.poll_interval_seconds = max(10, min(3600, int(cfg.poll_interval_seconds)))
        cfg.retention_days = max(7, min(3650, int(cfg.retention_days)))
        cfg.low_battery_percent = clamp_threshold(cfg.low_battery_percent, 5, 50)
        cfg.charge_target_notify_percent = clamp_threshold(cfg.charge_target_notify_percent, 50, 100)
        cfg.high_power_watts = max(5.0, min(300.0, float(cfg.high_power_watts)))
        return cfg

    def save(self, config_path: Path | None = None) -> Path:
        """Persist configuration atomically to disk."""
        path = config_path or (get_config_dir() / "config.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = asdict(self)
        extra = payload.pop("extra", {})
        if isinstance(extra, dict):
            payload.update(extra)
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        tmp_path.replace(path)
        return path
