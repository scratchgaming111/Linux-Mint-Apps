"""Persistent configuration for Pixel 10 Wireless Pair."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path


DEFAULT_CONFIG_DIR = Path.home() / ".config" / "pixel10-wireless-pair"
DEFAULT_CONFIG_FILE = DEFAULT_CONFIG_DIR / "config.json"

# Pre-seeded from the known local Google Pixel 10 profile (editable in Settings).
DEFAULT_PIXEL10_HOSTNAME = "Android_8Y5S1W6P.local"
DEFAULT_PIXEL10_IP = "192.168.0.102"


@dataclass
class AppConfig:
    """User preferences and last-seen Pixel 10 identifiers."""

    expected_hostname: str = DEFAULT_PIXEL10_HOSTNAME
    last_ip: str = DEFAULT_PIXEL10_IP
    last_connect_port: int = 0
    last_serial: str = ""
    auto_connect_after_pair: bool = True
    strict_pixel10_only: bool = True
    auto_disconnect_non_pixel10: bool = True
    auto_resolve_mdns: bool = True

    def normalized_hostname(self) -> str:
        return self.expected_hostname.strip().rstrip(".").lower()

    def record_verified_pixel10(
        self,
        *,
        hostname: str = "",
        ip: str = "",
        connect_port: int = 0,
        serial: str = "",
    ) -> None:
        """Persist details from a verified Google Pixel 10 device."""
        clean_host = hostname.strip().rstrip(".")
        if clean_host:
            self.expected_hostname = clean_host
        clean_ip = ip.strip()
        if clean_ip:
            self.last_ip = clean_ip
        if connect_port and 1 <= connect_port <= 65535:
            self.last_connect_port = connect_port
        clean_serial = serial.strip()
        if clean_serial:
            self.last_serial = clean_serial


def load_config(path: Path | None = None) -> AppConfig:
    """Load configuration from JSON, falling back to safe defaults."""
    cfg_path = path or DEFAULT_CONFIG_FILE
    if not cfg_path.exists():
        return AppConfig()
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return AppConfig()
    except (OSError, json.JSONDecodeError):
        return AppConfig()

    try:
        connect_port = int(raw.get("last_connect_port", 0) or 0)
    except (TypeError, ValueError):
        connect_port = 0
    if not (0 <= connect_port <= 65535):
        connect_port = 0

    return AppConfig(
        expected_hostname=str(raw.get("expected_hostname", DEFAULT_PIXEL10_HOSTNAME)).strip(),
        last_ip=str(raw.get("last_ip", DEFAULT_PIXEL10_IP)).strip(),
        last_connect_port=connect_port,
        last_serial=str(raw.get("last_serial", "")).strip(),
        auto_connect_after_pair=bool(raw.get("auto_connect_after_pair", True)),
        strict_pixel10_only=bool(raw.get("strict_pixel10_only", True)),
        auto_disconnect_non_pixel10=bool(raw.get("auto_disconnect_non_pixel10", True)),
        auto_resolve_mdns=bool(raw.get("auto_resolve_mdns", True)),
    )


def save_config(cfg: AppConfig, path: Path | None = None) -> None:
    """Save configuration atomically to disk."""
    cfg_path = path or DEFAULT_CONFIG_FILE
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cfg_path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(asdict(cfg), indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(cfg_path)
