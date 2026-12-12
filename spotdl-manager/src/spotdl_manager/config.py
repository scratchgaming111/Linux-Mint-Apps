"""Configuration, presets, and environment discovery for SpotDL Manager."""

from __future__ import annotations

import getpass
import json
import os
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

APP_NAME = "SpotDL Manager"
APP_ID = "spotdl-manager"
DEFAULT_DESTINATION = "/media/linux/A8C09A88C09A5BFE/Music"

CONFIG_DIR = Path.home() / ".config" / "spotdl-manager"
CONFIG_FILE = CONFIG_DIR / "config.json"
FAILED_QUEUE_FILE = CONFIG_DIR / "failed_queue.json"
FAILED_TXT_FILE = CONFIG_DIR / "failed_downloads.txt"
PLAYLISTS_FILE = CONFIG_DIR / "playlists.json"
SESSIONS_DIR = CONFIG_DIR / "sessions"
SYNC_CACHE_DIR = CONFIG_DIR / "sync_cache"

AUDIO_FORMATS: List[Tuple[str, str]] = [
    ("mp3", "MP3 (Recommended — Best compatibility)"),
    ("m4a", "M4A / AAC (High quality, smaller size)"),
    ("opus", "OPUS (Modern, high efficiency)"),
    ("flac", "FLAC (Lossless audio, large files)"),
    ("ogg", "OGG Vorbis"),
    ("wav", "WAV (Uncompressed audio)"),
]

BITRATE_OPTIONS: List[Tuple[str, str]] = [
    ("auto", "Auto (Recommended)"),
    ("320k", "320 kbps (Highest MP3)"),
    ("256k", "256 kbps"),
    ("192k", "192 kbps"),
    ("128k", "128 kbps"),
    ("disable", "Disable conversion (Raw M4A/OPUS)"),
]

OVERWRITE_OPTIONS: List[Tuple[str, str]] = [
    ("skip", "Skip existing files (Recommended)"),
    ("metadata", "Update metadata on existing files"),
    ("force", "Force overwrite existing files"),
]

RESTRICT_OPTIONS: List[Tuple[str, str]] = [
    ("none", "Standard UTF-8 (NTFS/Windows-safe)"),
    ("strict", "Strict filesystem-safe filenames"),
    ("ascii", "ASCII characters only"),
]

ORGANIZATION_PRESETS: List[Dict[str, str]] = [
    {
        "key": "artist_year_album",
        "label": "Artist / Year - Album / Track (Recommended)",
        "template": "{artist}/{year} - {album}/{track-number} - {title}.{output-ext}",
        "example": "The Weeknd/2020 - After Hours/09 - Blinding Lights.mp3",
    },
    {
        "key": "artist_album",
        "label": "Artist / Album / Track",
        "template": "{artist}/{album}/{track-number} - {title}.{output-ext}",
        "example": "The Weeknd/After Hours/09 - Blinding Lights.mp3",
    },
    {
        "key": "artist_flat",
        "label": "Artist / Title (One folder per artist)",
        "template": "{artist}/{title}.{output-ext}",
        "example": "The Weeknd/Blinding Lights.mp3",
    },
    {
        "key": "year_artist",
        "label": "Year / Artist / Title",
        "template": "{year}/{artist}/{title}.{output-ext}",
        "example": "2020/The Weeknd/Blinding Lights.mp3",
    },
    {
        "key": "year_artist_album",
        "label": "Year / Artist / Album / Track",
        "template": "{year}/{artist}/{album}/{track-number} - {title}.{output-ext}",
        "example": "2020/The Weeknd/After Hours/09 - Blinding Lights.mp3",
    },
    {
        "key": "date_artist",
        "label": "Release Date / Artist / Title",
        "template": "{original-date}/{artist}/{title}.{output-ext}",
        "example": "2020-03-20/The Weeknd/Blinding Lights.mp3",
    },
    {
        "key": "playlist_artist",
        "label": "Playlist / Artist / Title",
        "template": "{list-name}/{artist}/{title}.{output-ext}",
        "example": "Road Trip/The Weeknd/Blinding Lights.mp3",
    },
    {
        "key": "playlist_numbered",
        "label": "Playlist / # - Artists - Title",
        "template": "{list-name}/{list-position} - {artists} - {title}.{output-ext}",
        "example": "Road Trip/01 - The Weeknd - Blinding Lights.mp3",
    },
    {
        "key": "custom",
        "label": "Custom template...",
        "template": "{artist}/{year} - {album}/{track-number} - {title}.{output-ext}",
        "example": "Custom spotDL variables: {artist}, {album}, {year}, {original-date}, {title}",
    },
]

PRESET_BY_KEY: Dict[str, Dict[str, str]] = {p["key"]: p for p in ORGANIZATION_PRESETS}


@dataclass
class AppConfig:
    """Persistent user preferences for SpotDL Manager."""

    destination_dir: str = DEFAULT_DESTINATION
    audio_format: str = "mp3"
    bitrate: str = "auto"
    organization_preset: str = "artist_year_album"
    custom_template: str = "{artist}/{year} - {album}/{track-number} - {title}.{output-ext}"
    overwrite_mode: str = "skip"
    restrict_mode: str = "none"
    threads: int = 4
    auto_retry_failed: bool = True
    save_failed_to_destination: bool = True
    generate_lrc: bool = False
    playlist_numbering: bool = False
    extra_audio_fallback: bool = True

    def active_template(self) -> str:
        """Return the relative spotDL output template for the active preset."""
        if self.organization_preset == "custom":
            tpl = self.custom_template.strip()
            return tpl or PRESET_BY_KEY["artist_year_album"]["template"]
        preset = PRESET_BY_KEY.get(self.organization_preset)
        if preset:
            return preset["template"]
        return PRESET_BY_KEY["artist_year_album"]["template"]

    def build_output_pattern(self) -> str:
        """Build the full spotDL --output path template."""
        base = Path(self.destination_dir.strip() or DEFAULT_DESTINATION)
        template = self.active_template().lstrip("/")
        return str(base / template)

    def preview_path(self) -> str:
        """Return a human-readable example output path for the current settings."""
        base = Path(self.destination_dir.strip() or DEFAULT_DESTINATION)
        tpl = self.active_template()
        sample = (
            tpl.replace("{artist}", "The Weeknd")
            .replace("{artists}", "The Weeknd")
            .replace("{album-artist}", "The Weeknd")
            .replace("{year}", "2020")
            .replace("{original-date}", "2020-03-20")
            .replace("{album}", "After Hours")
            .replace("{track-number}", "09")
            .replace("{title}", "Blinding Lights")
            .replace("{list-name}", "My Playlist")
            .replace("{list-position}", "01")
            .replace("{output-ext}", self.audio_format)
        )
        return str(base / sample)


@dataclass
class PlaylistProfile:
    """Persistent named playlist sync profile."""

    name: str
    url: str
    preset: str = "artist_year_album"
    destination: str = ""
    last_synced: str = ""


def resolve_default_destination() -> str:
    """Return DEFAULT_DESTINATION if present, otherwise fall back to ~/Music."""
    if Path(DEFAULT_DESTINATION).exists():
        return DEFAULT_DESTINATION
    return str(Path.home() / "Music")


def list_destination_presets(media_root: Path = Path("/media")) -> List[Tuple[str, str]]:
    """List ~/Music and currently mounted /media/$USER/* destination presets."""
    presets: List[Tuple[str, str]] = []
    seen = set()

    home_music = str(Path.home() / "Music")
    presets.append((f"Home Music ({home_music})", home_music))
    seen.add(home_music)

    user = os.environ.get("USER") or getpass.getuser()
    media_user_dir = media_root / user
    if media_user_dir.is_dir():
        try:
            mounts = sorted(media_user_dir.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            mounts = []
        for mount in mounts:
            if not mount.is_dir() or mount.name.startswith("."):
                continue
            music_sub = mount / "Music"
            target = str(music_sub if music_sub.is_dir() else mount)
            if target not in seen:
                seen.add(target)
                presets.append((f"{mount.name} ({target})", target))

    return presets


def ensure_dirs() -> None:
    """Create configuration and session directories if missing."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    SYNC_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def load_config(path: Path = CONFIG_FILE) -> AppConfig:
    """Load configuration from disk, falling back to sensible defaults."""
    if not path.exists():
        return AppConfig(destination_dir=resolve_default_destination())
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return AppConfig()

    defaults = asdict(AppConfig())
    merged = {k: raw.get(k, v) for k, v in defaults.items()}
    if merged["audio_format"] not in {fmt for fmt, _ in AUDIO_FORMATS}:
        merged["audio_format"] = "mp3"
    if merged["bitrate"] not in {br for br, _ in BITRATE_OPTIONS}:
        merged["bitrate"] = "auto"
    if merged["organization_preset"] not in PRESET_BY_KEY:
        merged["organization_preset"] = "artist_year_album"
    if merged["overwrite_mode"] not in {m for m, _ in OVERWRITE_OPTIONS}:
        merged["overwrite_mode"] = "skip"
    if merged["restrict_mode"] not in {r for r, _ in RESTRICT_OPTIONS}:
        merged["restrict_mode"] = "none"
    try:
        merged["threads"] = max(1, min(16, int(merged["threads"])))
    except (TypeError, ValueError):
        merged["threads"] = 4
    return AppConfig(**merged)


def save_config(cfg: AppConfig, path: Path = CONFIG_FILE, sync_spotdl: bool = True) -> None:
    """Persist configuration and optionally sync defaults to spotdl's own config."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(cfg), indent=2) + "\n", encoding="utf-8")
    if sync_spotdl:
        sync_to_spotdl_config(cfg)


def get_spotdl_config_path() -> Path:
    """Locate spotDL's config.json path matching spotDL's XDG logic."""
    xdg_dir = Path.home() / ".config" / "spotdl"
    old_dir = Path.home() / ".spotdl"
    if xdg_dir.exists():
        return xdg_dir / "config.json"
    if old_dir.exists():
        return old_dir / "config.json"
    xdg_dir.mkdir(parents=True, exist_ok=True)
    return xdg_dir / "config.json"


def sync_to_spotdl_config(cfg: AppConfig, spotdl_cfg_path: Optional[Path] = None) -> None:
    """Update spotDL's config.json defaults so CLI `spotdl --config` matches GUI settings."""
    target = spotdl_cfg_path or get_spotdl_config_path()
    data: Dict[str, object] = {}
    if target.exists():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}

    data["format"] = cfg.audio_format
    data["bitrate"] = cfg.bitrate
    data["output"] = cfg.build_output_pattern()
    data["overwrite"] = cfg.overwrite_mode
    data["threads"] = cfg.threads
    data["restrict"] = None if cfg.restrict_mode == "none" else cfg.restrict_mode
    data["generate_lrc"] = cfg.generate_lrc
    data["playlist_numbering"] = cfg.playlist_numbering
    if cfg.extra_audio_fallback:
        data["audio_providers"] = ["youtube-music", "youtube"]
    else:
        data["audio_providers"] = ["youtube-music"]

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=4) + "\n", encoding="utf-8")


def find_spotdl_binary() -> Optional[Path]:
    """Find the spotdl executable in bundled, installed, or PATH locations."""
    env_bin = os.environ.get("SPOTDL_BIN")
    candidates: List[Path] = []
    if env_bin:
        candidates.append(Path(env_bin))
    candidates.extend(
        [
            Path("/opt/spotdl-manager/bin/spotdl"),
            Path(__file__).resolve().parents[2] / "vendor" / "spotdl",
            Path.home() / ".local" / "bin" / "spotdl",
        ]
    )
    which_path = shutil.which("spotdl")
    if which_path:
        candidates.append(Path(which_path))

    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def find_ffmpeg_binary() -> Optional[Path]:
    """Find ffmpeg in PATH or spotDL's downloaded binary directories."""
    which_ffmpeg = shutil.which("ffmpeg")
    if which_ffmpeg:
        return Path(which_ffmpeg)
    for p in [
        Path.home() / ".config" / "spotdl" / "ffmpeg",
        Path.home() / ".spotdl" / "ffmpeg",
    ]:
        if p.is_file() and os.access(p, os.X_OK):
            return p
    return None


def load_playlists(path: Path = PLAYLISTS_FILE) -> List[PlaylistProfile]:
    """Load saved playlist sync profiles from disk."""
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, list):
        return []

    profiles: List[PlaylistProfile] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        url = str(entry.get("url") or "").strip()
        if not name or not url:
            continue
        preset = str(entry.get("preset") or "artist_year_album").strip()
        if preset not in PRESET_BY_KEY:
            preset = "artist_year_album"
        profiles.append(
            PlaylistProfile(
                name=name,
                url=url,
                preset=preset,
                destination=str(entry.get("destination") or "").strip(),
                last_synced=str(entry.get("last_synced") or "").strip(),
            )
        )
    return profiles


def save_playlists(profiles: List[PlaylistProfile], path: Path = PLAYLISTS_FILE) -> None:
    """Persist playlist sync profiles to JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps([asdict(p) for p in profiles], indent=2) + "\n",
        encoding="utf-8",
    )


def find_playlist_profile(
    profiles: List[PlaylistProfile], name: str
) -> Optional[PlaylistProfile]:
    """Find a playlist profile by case-insensitive name."""
    target = name.strip().lower()
    for profile in profiles:
        if profile.name.strip().lower() == target:
            return profile
    return None


def upsert_playlist_profile(
    profiles: List[PlaylistProfile],
    profile: PlaylistProfile,
    original_name: Optional[str] = None,
) -> List[PlaylistProfile]:
    """Add or update a playlist profile by name (or original_name when renaming)."""
    match_key = (original_name or profile.name).strip().lower()
    updated: List[PlaylistProfile] = []
    replaced = False
    for existing in profiles:
        if existing.name.strip().lower() == match_key:
            if not replaced:
                updated.append(profile)
                replaced = True
        elif existing.name.strip().lower() != profile.name.strip().lower():
            updated.append(existing)
    if not replaced:
        updated.append(profile)
    return updated


def remove_playlist_profile(
    profiles: List[PlaylistProfile], name: str
) -> List[PlaylistProfile]:
    """Remove any playlist profile matching name (case-insensitive)."""
    target = name.strip().lower()
    return [p for p in profiles if p.name.strip().lower() != target]


def validate_destination_path(dest: str) -> Tuple[bool, str]:
    """Check whether destination directory exists or can be created safely.

    Protects external mount points under /media/<user>/<drive> when unmounted.
    """
    raw = dest.strip()
    if not raw:
        return False, "Destination folder cannot be empty."

    path = Path(raw)
    parts = path.parts
    # If path is under /media/<user>/<mountpoint>, verify the mountpoint itself exists
    if len(parts) >= 4 and parts[1] == "media":
        mount_root = Path(*parts[:4])
        if not mount_root.exists():
            return (
                False,
                f"Drive {mount_root} is not mounted. Connect/mount the drive or choose another destination folder.",
            )

    if path.exists():
        if not path.is_dir():
            return False, f"Destination exists and is not a folder: {path}"
        if not os.access(path, os.W_OK):
            return False, f"Destination folder is not writable: {path}"
        return True, str(path)

    # Check nearest existing parent is writable
    parent = path.parent
    while parent != parent.parent and not parent.exists():
        parent = parent.parent
    if not parent.exists() or not os.access(parent, os.W_OK):
        return False, f"Cannot create destination folder under {parent} (not writable)."
    return True, str(path)
