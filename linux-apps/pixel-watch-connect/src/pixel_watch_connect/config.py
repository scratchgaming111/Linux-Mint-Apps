"""Persistent configuration, saved device profiles, and recent connection history."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import re
import time


DEFAULT_CONFIG_DIR = Path.home() / ".config" / "pixel-watch-connect"
DEFAULT_CONFIG_FILE = DEFAULT_CONFIG_DIR / "config.json"
MAX_HISTORY_ITEMS = 16


@dataclass
class DeviceProfile:
    """A named Android / Wear OS device preset."""

    name: str
    mdns: str = ""
    ip: str = ""
    pair_addr: str = ""


DEFAULT_PROFILES: tuple[DeviceProfile, ...] = (
    DeviceProfile(
        name="Google Pixel Watch 5",
        mdns="Android_1ME5AXEE.local:4304",
        ip="192.168.0.165:43047",
    ),
    DeviceProfile(
        name="Google Pixel 10",
        mdns="Android_8Y5S1W6P.local:37625",
        ip="192.168.0.102:37625",
    ),
)


def _normalize_profile_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def default_profiles() -> list[DeviceProfile]:
    """Return fresh copies of built-in device profiles."""
    return [DeviceProfile(name=p.name, mdns=p.mdns, ip=p.ip, pair_addr=p.pair_addr) for p in DEFAULT_PROFILES]


@dataclass
class HistoryEntry:
    """A recently used wireless debugging endpoint."""

    address: str
    kind: str  # "mdns" or "ip"
    resolved_ip: str = ""
    device_name: str = ""
    last_used: float = 0.0


@dataclass
class AppConfig:
    """Application settings stored as JSON."""

    last_mdns: str = ""
    last_ip: str = ""
    last_pair_addr: str = ""
    active_profile: str = "Google Pixel Watch 5"
    auto_resolve_mdns: bool = True
    profiles: list[DeviceProfile] = field(default_factory=default_profiles)
    history: list[HistoryEntry] = field(default_factory=list)

    def get_profile(self, name: str) -> DeviceProfile | None:
        """Find a profile by exact name (case-insensitive)."""
        low = name.strip().lower()
        for prof in self.profiles:
            if prof.name.lower() == low:
                return prof
        return None

    def match_profile(self, query: str) -> DeviceProfile | None:
        """Find a profile by exact, normalized, or substring match (e.g. 'pixel10', 'watch')."""
        exact = self.get_profile(query)
        if exact is not None:
            return exact
        qkey = _normalize_profile_key(query)
        if not qkey:
            return None
        for prof in self.profiles:
            if _normalize_profile_key(prof.name) == qkey:
                return prof
        matches = [prof for prof in self.profiles if qkey in _normalize_profile_key(prof.name)]
        if len(matches) == 1:
            return matches[0]
        return None

    def upsert_profile(
        self,
        name: str,
        *,
        mdns: str | None = None,
        ip: str | None = None,
        pair_addr: str | None = None,
    ) -> DeviceProfile:
        """Update an existing profile or add a new one."""
        cleaned_name = name.strip()
        if not cleaned_name:
            raise ValueError("Device name cannot be empty.")
        existing = self.get_profile(cleaned_name)
        if existing is not None:
            existing.name = cleaned_name
            if mdns is not None:
                existing.mdns = mdns.strip()
            if ip is not None:
                existing.ip = ip.strip()
            if pair_addr is not None:
                existing.pair_addr = pair_addr.strip()
            self.active_profile = existing.name
            return existing

        prof = DeviceProfile(
            name=cleaned_name,
            mdns=(mdns or "").strip(),
            ip=(ip or "").strip(),
            pair_addr=(pair_addr or "").strip(),
        )
        self.profiles.append(prof)
        self.active_profile = prof.name
        return prof

    def remove_profile(self, name: str) -> bool:
        """Remove a profile by name. Returns True if removed."""
        low = name.strip().lower()
        before = len(self.profiles)
        self.profiles = [p for p in self.profiles if p.name.lower() != low]
        removed = len(self.profiles) < before
        if removed and self.active_profile.lower() == low:
            self.active_profile = self.profiles[0].name if self.profiles else ""
        return removed

    def record(
        self,
        address: str,
        kind: str,
        resolved_ip: str = "",
        device_name: str = "",
    ) -> None:
        """Record an endpoint as most recently used and sync active profile."""
        addr = address.strip()
        if not addr:
            return
        if kind == "mdns":
            self.last_mdns = addr
        elif kind == "ip":
            self.last_ip = addr

        # Keep active profile updated when user connects with a new port/address
        prof = self.get_profile(device_name) if device_name else self.get_profile(self.active_profile)
        if prof is not None:
            if kind == "mdns":
                prof.mdns = addr
            elif kind == "ip":
                prof.ip = addr

        now = time.time()
        self.history = [item for item in self.history if item.address.lower() != addr.lower()]
        self.history.insert(
            0,
            HistoryEntry(
                address=addr,
                kind=kind,
                resolved_ip=resolved_ip,
                device_name=device_name or (prof.name if prof else ""),
                last_used=now,
            ),
        )
        self.history = self.history[:MAX_HISTORY_ITEMS]

    def remove_history(self, address: str) -> None:
        self.history = [item for item in self.history if item.address.lower() != address.lower()]


def load_config(path: Path | None = None) -> AppConfig:
    """Load config from disk, returning defaults if missing or invalid."""
    cfg_path = path or DEFAULT_CONFIG_FILE
    if not cfg_path.exists():
        return AppConfig()
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return AppConfig()
    except (OSError, json.JSONDecodeError):
        return AppConfig()

    # Load saved device profiles; seed defaults when upgrading from v1.0.0
    if "profiles" in raw and isinstance(raw["profiles"], list):
        profiles: list[DeviceProfile] = []
        for item in raw["profiles"]:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip()
            if not name:
                continue
            profiles.append(
                DeviceProfile(
                    name=name,
                    mdns=str(item.get("mdns", "")).strip(),
                    ip=str(item.get("ip", "")).strip(),
                    pair_addr=str(item.get("pair_addr", "")).strip(),
                )
            )
    else:
        profiles = default_profiles()

    history_items: list[HistoryEntry] = []
    raw_history = raw.get("history", [])
    if isinstance(raw_history, list):
        for item in raw_history[:MAX_HISTORY_ITEMS]:
            if not isinstance(item, dict):
                continue
            address = str(item.get("address", "")).strip()
            if not address:
                continue
            kind = str(item.get("kind", "ip"))
            if kind not in {"mdns", "ip"}:
                kind = "mdns" if ".local" in address.lower() else "ip"
            resolved_ip = str(item.get("resolved_ip", "")).strip()
            device_name = str(item.get("device_name", "")).strip()
            try:
                last_used = float(item.get("last_used", 0.0))
            except (TypeError, ValueError):
                last_used = 0.0
            history_items.append(
                HistoryEntry(
                    address=address,
                    kind=kind,
                    resolved_ip=resolved_ip,
                    device_name=device_name,
                    last_used=last_used,
                )
            )

    active_profile = str(raw.get("active_profile", "")).strip()
    if not active_profile and profiles:
        active_profile = profiles[0].name

    return AppConfig(
        last_mdns=str(raw.get("last_mdns", "")).strip(),
        last_ip=str(raw.get("last_ip", "")).strip(),
        last_pair_addr=str(raw.get("last_pair_addr", "")).strip(),
        active_profile=active_profile,
        auto_resolve_mdns=bool(raw.get("auto_resolve_mdns", True)),
        profiles=profiles,
        history=history_items,
    )


def save_config(cfg: AppConfig, path: Path | None = None) -> None:
    """Persist config atomically to disk."""
    cfg_path = path or DEFAULT_CONFIG_FILE
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(cfg)
    tmp_path = cfg_path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(cfg_path)
