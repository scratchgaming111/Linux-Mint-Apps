"""Configuration and Face ID profile persistence with safe permission checks."""

from __future__ import annotations

import getpass
import json
import os
import pwd
import stat
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import (
    DEFAULT_HFOV_DEG,
    DEFAULT_MAX_DISTANCE_CM,
    DEFAULT_MIN_DISTANCE_CM,
    DEFAULT_THRESHOLD,
    MAX_DISTANCE_BOUND_CM,
    MAX_THRESHOLD,
    MIN_DISTANCE_BOUND_CM,
    MIN_THRESHOLD,
)

DEFAULT_SERVICES = {
    "login": True,
    "screensaver": True,
    "sudo": True,
    "polkit": True,
}


def resolve_user_info(username: str | None = None) -> tuple[str, int, int, Path]:
    """Return (username, uid, gid, home_path) for the target user."""
    target = username or os.environ.get("SUDO_USER") or getpass.getuser()
    pw = pwd.getpwnam(target)
    return pw.pw_name, pw.pw_uid, pw.pw_gid, Path(pw.pw_dir)


def get_user_data_dir(username: str | None = None, base_dir: Path | None = None) -> Path:
    """Return ~/.local/share/face-id-login (or overridden base_dir for tests)."""
    if base_dir is not None:
        return Path(base_dir)
    _, _, _, home = resolve_user_info(username)
    return home / ".local" / "share" / "face-id-login"


def _is_safe_path(path: Path, expected_uid: int) -> bool:
    """Verify path is not a symlink and not writable by group/others."""
    if path.is_symlink():
        return False
    if not path.exists():
        return True
    st = path.lstat()
    if stat.S_ISLNK(st.st_mode):
        return False
    if st.st_uid not in (expected_uid, 0):
        return False
    if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        return False
    return True


def ensure_secure_dir(path: Path, uid: int | None = None, gid: int | None = None) -> Path:
    """Create directory with 0700 permissions if missing, ensuring it is not a symlink."""
    if path.is_symlink():
        raise PermissionError(f"Refusing symlink data directory: {path}")
    path.mkdir(parents=True, exist_ok=True)
    if os.geteuid() == 0 and uid is not None and uid != 0:
        try:
            os.chown(path, uid, gid if gid is not None else -1)
        except OSError:
            pass
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def _atomic_write_json(
    path: Path,
    payload: Any,
    uid: int | None = None,
    gid: int | None = None,
) -> None:
    """Write JSON atomically with 0600 permissions (and target user ownership when run as root)."""
    ensure_secure_dir(path.parent, uid=uid, gid=gid)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        os.chmod(tmp_name, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
        if os.geteuid() == 0 and uid is not None and uid != 0:
            try:
                os.chown(tmp_name, uid, gid if gid is not None else -1)
            except OSError:
                pass
        os.replace(tmp_name, path)
        os.chmod(path, 0o600)
        if os.geteuid() == 0 and uid is not None and uid != 0:
            try:
                os.chown(path, uid, gid if gid is not None else -1)
            except OSError:
                pass
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


@dataclass
class AppConfig:
    """User settings controlling Face ID matching, distance gating, camera, and PAM services."""

    enabled: bool = True
    threshold: float = DEFAULT_THRESHOLD
    threshold_preset: str = "recommended"
    distance_enabled: bool = True
    min_distance_cm: float = DEFAULT_MIN_DISTANCE_CM
    max_distance_cm: float = DEFAULT_MAX_DISTANCE_CM
    camera_hfov_deg: float = DEFAULT_HFOV_DEG
    focal_scale: float = 1.0
    camera_device: str = "auto"
    low_light_boost: bool = True
    auth_timeout_sec: float = 4.0
    required_matches: int = 2
    services: dict[str, bool] = field(default_factory=lambda: dict(DEFAULT_SERVICES))

    def sanitized(self) -> "AppConfig":
        """Clamp numeric fields to safe bounds."""
        threshold = round(max(min(float(self.threshold), MAX_THRESHOLD), MIN_THRESHOLD), 3)
        min_d = round(max(min(float(self.min_distance_cm), MAX_DISTANCE_BOUND_CM), MIN_DISTANCE_BOUND_CM), 1)
        max_d = round(max(min(float(self.max_distance_cm), MAX_DISTANCE_BOUND_CM), MIN_DISTANCE_BOUND_CM), 1)
        if min_d > max_d:
            min_d, max_d = max_d, min_d
        timeout = round(max(min(float(self.auth_timeout_sec), 15.0), 1.0), 1)
        req_matches = max(min(int(self.required_matches), 10), 1)
        hfov = round(max(min(float(self.camera_hfov_deg), 140.0), 25.0), 1)
        f_scale = round(max(min(float(self.focal_scale), 5.0), 0.2), 4)
        merged_services = dict(DEFAULT_SERVICES)
        if isinstance(self.services, dict):
            for key in DEFAULT_SERVICES:
                if key in self.services:
                    merged_services[key] = bool(self.services[key])
        preset = str(self.threshold_preset or "custom")
        if preset not in ("lenient", "recommended", "strict", "custom"):
            preset = "custom"
        return AppConfig(
            enabled=bool(self.enabled),
            threshold=threshold,
            threshold_preset=preset,
            distance_enabled=bool(self.distance_enabled),
            min_distance_cm=min_d,
            max_distance_cm=max_d,
            camera_hfov_deg=hfov,
            focal_scale=f_scale,
            camera_device=str(self.camera_device or "auto"),
            low_light_boost=bool(self.low_light_boost),
            auth_timeout_sec=timeout,
            required_matches=req_matches,
            services=merged_services,
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppConfig":
        defaults = asdict(cls())
        merged = {**defaults, **(data or {})}
        return cls(**{k: merged[k] for k in defaults}).sanitized()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self.sanitized())


@dataclass
class FaceProfile:
    """Enrolled Face ID profile storing 128-D normalized SFace embeddings."""

    id: str
    name: str
    created_at: str
    embeddings: list[list[float]]
    enabled: bool = True
    avg_distance_cm: float = 0.0
    camera_device: str = "auto"

    @property
    def sample_count(self) -> int:
        return len(self.embeddings)

    @classmethod
    def create(
        cls,
        name: str,
        embeddings: list[list[float]],
        avg_distance_cm: float = 0.0,
        camera_device: str = "auto",
    ) -> "FaceProfile":
        clean_name = (name or "My Face ID").strip() or "My Face ID"
        return cls(
            id=uuid.uuid4().hex[:12],
            name=clean_name,
            created_at=datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M"),
            embeddings=[[float(v) for v in emb] for emb in embeddings],
            enabled=True,
            avg_distance_cm=round(float(avg_distance_cm), 1),
            camera_device=str(camera_device or "auto"),
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FaceProfile":
        return cls(
            id=str(data["id"]),
            name=str(data.get("name", "Face ID")),
            created_at=str(data.get("created_at", "")),
            embeddings=[[float(v) for v in emb] for emb in data.get("embeddings", [])],
            enabled=bool(data.get("enabled", True)),
            avg_distance_cm=float(data.get("avg_distance_cm", 0.0)),
            camera_device=str(data.get("camera_device", "auto")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "created_at": self.created_at,
            "enabled": self.enabled,
            "avg_distance_cm": self.avg_distance_cm,
            "camera_device": self.camera_device,
            "embeddings": self.embeddings,
        }


class UserStore:
    """Loads and saves config and Face ID profiles for a user."""

    def __init__(self, username: str | None = None, base_dir: Path | None = None) -> None:
        if base_dir is not None:
            self.username = username or getpass.getuser()
            self.uid = os.getuid()
            self.gid = os.getgid()
            self.data_dir = Path(base_dir)
        else:
            self.username, self.uid, self.gid, _ = resolve_user_info(username)
            self.data_dir = get_user_data_dir(self.username)
        self.config_path = self.data_dir / "config.json"
        self.profiles_path = self.data_dir / "profiles.json"

    def is_safe_for_pam(self) -> bool:
        """Validate data directory and JSON files are not symlinked or world/group-writable."""
        if not self.data_dir.exists():
            return False
        for target in (self.data_dir, self.config_path, self.profiles_path):
            if target.exists() and not _is_safe_path(target, self.uid):
                return False
        return True

    def load_config(self) -> AppConfig:
        if not self.config_path.exists():
            return AppConfig()
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            return AppConfig.from_dict(data)
        except Exception:
            return AppConfig()

    def save_config(self, config: AppConfig) -> AppConfig:
        clean = config.sanitized()
        _atomic_write_json(self.config_path, clean.to_dict(), uid=self.uid, gid=self.gid)
        return clean

    def load_profiles(self) -> list[FaceProfile]:
        if not self.profiles_path.exists():
            return []
        try:
            raw = json.loads(self.profiles_path.read_text(encoding="utf-8"))
            items = raw.get("profiles", []) if isinstance(raw, dict) else []
            return [FaceProfile.from_dict(item) for item in items if item.get("embeddings")]
        except Exception:
            return []

    def save_profiles(self, profiles: list[FaceProfile]) -> None:
        payload = {"version": 1, "profiles": [p.to_dict() for p in profiles]}
        _atomic_write_json(self.profiles_path, payload, uid=self.uid, gid=self.gid)

    def add_profile(self, profile: FaceProfile) -> list[FaceProfile]:
        profiles = self.load_profiles()
        profiles.append(profile)
        self.save_profiles(profiles)
        return profiles

    def delete_profile(self, profile_id: str) -> list[FaceProfile]:
        profiles = [p for p in self.load_profiles() if p.id != profile_id]
        self.save_profiles(profiles)
        return profiles

    def set_profile_enabled(self, profile_id: str, enabled: bool) -> list[FaceProfile]:
        profiles = self.load_profiles()
        for prof in profiles:
            if prof.id == profile_id:
                prof.enabled = bool(enabled)
        self.save_profiles(profiles)
        return profiles
