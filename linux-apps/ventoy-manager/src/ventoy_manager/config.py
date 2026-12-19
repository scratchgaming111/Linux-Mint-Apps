"""Configuration and storage threshold presets for Ventoy Manager."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

CONFIG_DIR = Path.home() / ".config" / "ventoy-manager"
CONFIG_FILE = CONFIG_DIR / "settings.json"

# 5 most common USB flash drive capacities (in decimal GB)
COMMON_THRESHOLDS_GB: Tuple[int, ...] = (16, 32, 64, 128, 256)
RECOMMENDED_THRESHOLD_GB: int = 64

THRESHOLD_DESCRIPTIONS: Dict[int, str] = {
    16: "Single Linux live ISO or lightweight recovery tool",
    32: "2–4 ISOs (Ubuntu, Linux Mint, Windows installer)",
    64: "Recommended — fits real 64 GB flash drives (~60 GiB); ignores 128 GB+ drives & HDDs",
    128: "Large multi-OS collection (Linux + Windows + utilities)",
    256: "High-capacity flash drives; ignores 500 GB / 1 TB+ external drives",
}


@dataclass
class AppSettings:
    """Persisted user settings for Ventoy Manager."""

    storage_threshold_gb: int = RECOMMENDED_THRESHOLD_GB
    strict_smaller_than: bool = False
    show_blocked_drives: bool = False
    auto_refresh_drives: bool = True
    organize_by_os: bool = True
    default_partition_style: str = "MBR"  # "MBR" or "GPT"
    default_secure_boot: bool = True
    default_label: str = "Ventoy"
    last_iso_dir: str = str(Path.home())

    def sanitized(self) -> "AppSettings":
        """Clamp and normalize settings values."""
        threshold = int(self.storage_threshold_gb)
        if threshold < 1:
            threshold = 1
        elif threshold > 4096:
            threshold = 4096

        style = str(self.default_partition_style).upper()
        if style not in ("MBR", "GPT"):
            style = "MBR"

        label = str(self.default_label).strip() or "Ventoy"
        # exFAT volume label max 11-15 chars; keep safe <= 11 ASCII-friendly chars
        label = label[:11]

        return AppSettings(
            storage_threshold_gb=threshold,
            strict_smaller_than=bool(self.strict_smaller_than),
            show_blocked_drives=bool(self.show_blocked_drives),
            auto_refresh_drives=bool(self.auto_refresh_drives),
            organize_by_os=bool(self.organize_by_os),
            default_partition_style=style,
            default_secure_boot=bool(self.default_secure_boot),
            default_label=label,
            last_iso_dir=str(self.last_iso_dir or Path.home()),
        )


def load_settings(path: Path = CONFIG_FILE) -> AppSettings:
    """Load settings from JSON, falling back to recommended defaults."""
    if not path.exists():
        return AppSettings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return AppSettings()
        defaults = asdict(AppSettings())
        merged = {k: raw.get(k, v) for k, v in defaults.items()}
        return AppSettings(**merged).sanitized()
    except (OSError, ValueError, TypeError):
        return AppSettings()


def save_settings(settings: AppSettings, path: Path = CONFIG_FILE) -> AppSettings:
    """Persist sanitized settings to disk."""
    clean = settings.sanitized()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(clean), indent=2) + "\n", encoding="utf-8")
    return clean
