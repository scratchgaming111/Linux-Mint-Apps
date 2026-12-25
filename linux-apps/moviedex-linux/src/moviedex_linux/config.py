"""Configuration paths and TMDB API key resolution (zero cloud, zero localhost)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_ID


def config_dir() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    d = base / APP_ID
    d.mkdir(parents=True, exist_ok=True)
    return d


def data_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    d = base / APP_ID
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_dir() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    d = base / APP_ID
    d.mkdir(parents=True, exist_ok=True)
    return d


def image_cache_dir() -> Path:
    d = cache_dir() / "images"
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path() -> Path:
    return data_dir() / "moviedex.db"


def _parse_dotenv_key(path: Path, key_name: str) -> str:
    if not path.is_file():
        return ""
    try:
        for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == key_name:
                return v.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _lookup_env_manager(key_names: tuple[str, ...]) -> tuple[str, str]:
    """Safely query Env Manager's global vault if installed, without duplicating secrets."""
    em_lib = "/usr/lib/env-manager"
    added = False
    try:
        if os.path.isdir(em_lib) and em_lib not in sys.path:
            sys.path.insert(0, em_lib)
            added = True
        import env_manager  # type: ignore[import-not-found]

        for name in key_names:
            val = (env_manager.get_key(name, default="") or "").strip()
            if val:
                return val, f"Env Manager ({name})"
    except Exception:
        pass
    finally:
        if added and em_lib in sys.path:
            sys.path.remove(em_lib)
    return "", ""


def resolve_tmdb_api_key(db_value: str = "") -> tuple[str, str]:
    """Resolve TMDB API key and return (value, human_readable_source).

    Order:
    1. Explicit database setting (Settings page)
    2. TMDB_API_KEY / MOVIEDEX_TMDB_API_KEY env var
    3. Env Manager global vault (if installed)
    4. ~/.config/moviedex-linux/.env
    5. Project-local .env (when running from source tree)
    """
    if db_value and db_value.strip():
        return db_value.strip(), "Settings"

    key_names = ("TMDB_API_KEY", "MOVIEDEX_TMDB_API_KEY")
    for env_name in key_names:
        val = os.environ.get(env_name, "").strip()
        if val:
            return val, f"Environment ({env_name})"

    em_val, em_src = _lookup_env_manager(key_names)
    if em_val:
        return em_val, em_src

    candidates = [
        config_dir() / ".env",
        Path.cwd() / ".env",
        Path(__file__).resolve().parents[2] / ".env",
    ]
    for path in candidates:
        for key in key_names:
            val = _parse_dotenv_key(path, key)
            if val:
                return val, f".env ({path})"

    return "", "not set"


def load_tmdb_api_key(db_value: str = "") -> str:
    """Resolve TMDB API key string from DB settings, env, Env Manager, or local .env files."""
    val, _ = resolve_tmdb_api_key(db_value)
    return val


def default_videos_dir() -> Path:
    videos = Path.home() / "Videos"
    if videos.is_dir():
        return videos
    return Path.home()
