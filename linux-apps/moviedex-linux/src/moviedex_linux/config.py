"""Configuration paths and TMDB API key resolution (zero cloud, zero localhost)."""

from __future__ import annotations

import os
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


def load_tmdb_api_key(db_value: str = "") -> str:
    """Resolve TMDB API key from DB settings, environment, or local .env files.

    Order:
    1. Explicit database setting (Settings page)
    2. TMDB_API_KEY / TMDB_READ_ACCESS_TOKEN env var
    3. ~/.config/moviedex-linux/.env
    4. Project-local .env (when running from source tree)
    """
    if db_value and db_value.strip():
        return db_value.strip()

    for env_name in ("TMDB_API_KEY", "MOVIEDEX_TMDB_API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val

    candidates = [
        config_dir() / ".env",
        Path.cwd() / ".env",
        Path(__file__).resolve().parents[2] / ".env",
    ]
    for path in candidates:
        for key in ("TMDB_API_KEY", "MOVIEDEX_TMDB_API_KEY"):
            val = _parse_dotenv_key(path, key)
            if val:
                return val

    return ""


def default_videos_dir() -> Path:
    videos = Path.home() / "Videos"
    if videos.is_dir():
        return videos
    return Path.home()
