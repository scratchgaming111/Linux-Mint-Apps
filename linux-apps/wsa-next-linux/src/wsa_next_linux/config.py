"""Persistent paths and settings store for WSA-Next Linux."""

from __future__ import annotations

import json
import os
import platform
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import GITHUB_MANIFEST_ARM64, GITHUB_MANIFEST_X64, MIRROR_MANIFEST_ARM64, MIRROR_MANIFEST_X64


def detect_host_arch() -> str:
    machine = platform.machine().lower()
    if machine in ("aarch64", "arm64"):
        return "arm64"
    return "x64"


def default_config_dir() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "wsa-next-linux"


def default_data_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "wsa-next-linux"


def default_cache_dir() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "wsa-next-linux"


def default_applications_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "applications"


def default_icons_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "icons" / "hicolor" / "256x256" / "apps"


def default_manifest_sources(arch: str | None = None) -> dict[str, str]:
    arch = arch or detect_host_arch()
    if arch == "arm64":
        return {
            "github": GITHUB_MANIFEST_ARM64,
            "mirror": MIRROR_MANIFEST_ARM64,
            "local": "http://localhost/wsa-next-arm64/manifest.json",
        }
    return {
        "github": GITHUB_MANIFEST_X64,
        "mirror": MIRROR_MANIFEST_X64,
        "local": "http://localhost/wsa-next/manifest.json",
    }


@dataclass
class Settings:
    """User configuration persisted in ~/.config/wsa-next-linux/settings.json."""

    backend: str = "auto"  # auto | qemu-kvm | waydroid | adb
    source: str = "github"  # github | mirror | local | custom
    custom_manifest_url: str = ""
    variant: str = "google-play"  # google-play | nogapps
    install_dir: str = field(default_factory=lambda: str(default_data_dir() / "android"))
    backup_dir: str = field(default_factory=lambda: str(default_data_dir() / "backups"))
    shared_folder: str = field(default_factory=lambda: str(Path.home() / "AndroidShared"))
    share_folders_enabled: bool = False

    # VM / QEMU parameters
    vm_memory_mb: int = 4096
    vm_cpus: int = 4
    vm_cid: int = 3
    vm_disk_size_gb: int = 32
    vm_display_backend: str = "auto"  # auto | gtk | sdl | egl-headless | none
    vm_gpu_mode: str = "virgl"  # virgl | swangle | std
    adb_target: str = "127.0.0.1:5555"

    # Security / Root / Biometrics
    biometrics_enabled: bool = True
    biometrics_backend: str = "auto"  # auto | pkexec | fprintd | prompt | deny
    elevation_enabled: bool = False
    elevation_su_enabled: bool = False
    magisk_enabled: bool = False
    kernelsu_enabled: bool = False
    remember_auth_mode: str = "off"  # off | 5 | 30 | lock

    # Bridges
    bridge_transport: str = "vsock"  # vsock | unix | tcp
    bridge_socket_dir: str = field(default_factory=lambda: str(default_cache_dir() / "sockets"))
    bridge_wifi_enabled: bool = True
    bridge_proxy_enabled: bool = False
    bridge_registration_enabled: bool = True
    bridge_keymap_enabled: bool = False
    keymap_profile: str = "fps-wasd"

    # Google Play registration state (stores SHA-256 digest only, matching upstream)
    registered_gsf_digests: list[str] = field(default_factory=list)

    # Desktop integration
    desktop_shortcuts_enabled: bool = True
    auto_create_shortcut_on_install: bool = True

    def manifest_url(self, arch: str | None = None) -> str:
        if self.source == "custom" and self.custom_manifest_url.strip():
            return self.custom_manifest_url.strip()
        sources = default_manifest_sources(arch)
        return sources.get(self.source, sources["github"])

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def settings_path() -> Path:
    return default_config_dir() / "settings.json"


def load_settings(path: Path | None = None) -> Settings:
    target = path or settings_path()
    if not target.is_file():
        return Settings()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return Settings()
    except (OSError, json.JSONDecodeError):
        return Settings()

    valid = {f.name for f in Settings.__dataclass_fields__.values()}
    filtered = {k: v for k, v in raw.items() if k in valid}
    return Settings(**filtered)


def save_settings(settings: Settings, path: Path | None = None) -> Path:
    target = path or settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(settings.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(target)
    return target
