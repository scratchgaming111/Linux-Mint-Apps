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
QUEUE_FILE = CONFIG_DIR / "queue.json"
HISTORY_FILE = CONFIG_DIR / "history.json"
ARCHIVE_FILE = CONFIG_DIR / "archive.txt"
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

AUDIO_PROVIDER_OPTIONS: List[Tuple[str, str, List[str]]] = [
    ("ytm_yt", "YouTube Music + YouTube fallback (Recommended)", ["youtube-music", "youtube"]),
    ("ytm_only", "YouTube Music only", ["youtube-music"]),
    ("ytm_yt_sc", "YouTube Music + YouTube + SoundCloud", ["youtube-music", "youtube", "soundcloud"]),
    ("all", "All providers (YTM, YT, SoundCloud, Bandcamp, Piped)", ["youtube-music", "youtube", "soundcloud", "bandcamp", "piped"]),
]

AUDIO_PROVIDERS_BY_MODE: Dict[str, List[str]] = {
    mode: providers for mode, _label, providers in AUDIO_PROVIDER_OPTIONS
}

AI_BACKENDS: List[Tuple[str, str]] = [
    ("auto", "Auto (Antigravity agy / Local Ollama / API)"),
    ("agy", "Antigravity AI CLI (agy)"),
    ("ollama", "Local Ollama Server"),
    ("openai", "OpenAI-compatible / Gemini REST API"),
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
    max_retries: int = 3
    auto_retry_failed: bool = True
    save_failed_to_destination: bool = True
    generate_lrc: bool = False
    playlist_numbering: bool = False
    extra_audio_fallback: bool = True
    audio_providers_mode: str = "ytm_yt"
    sponsor_block: bool = False
    skip_explicit: bool = False
    use_archive: bool = False
    generate_m3u: bool = False
    scan_for_songs: bool = False
    cookie_file: str = ""
    ytm_data: bool = False
    playlist_retain_track_cover: bool = False
    preload_urls: bool = False
    proxy: str = ""
    yt_dlp_args: str = ""
    max_filename_length: int = 0
    ai_backend: str = "auto"
    ai_model: str = ""
    ai_base_url: str = "http://127.0.0.1:11434"
    ai_api_key: str = ""
    ai_avoid_existing: bool = True
    ai_match_library: bool = False
    ai_count: str = "auto"

    def effective_audio_providers(self) -> List[str]:
        """Return ordered audio providers matching current fallback/provider settings."""
        if not self.extra_audio_fallback and self.audio_providers_mode == "ytm_yt":
            return ["youtube-music"]
        return list(
            AUDIO_PROVIDERS_BY_MODE.get(
                self.audio_providers_mode, ["youtube-music", "youtube"]
            )
        )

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


@dataclass
class QueueItem:
    """Represents a single editable queue box item in the downloader."""

    query: str = ""
    enabled: bool = True
    note: str = ""


@dataclass
class DownloadHistoryEntry:
    """Persistent summary of a past download, retry, or playlist sync run."""

    timestamp: str
    action: str
    queries: List[str]
    destination: str
    succeeded_count: int = 0
    skipped_count: int = 0
    recovered_count: int = 0
    failed_count: int = 0
    cancelled: bool = False
    sample_tracks: List[str] = field(default_factory=list)


@dataclass
class LibraryStats:
    """Summary of downloaded audio files inside a destination folder."""

    exists: bool = False
    total_files: int = 0
    total_bytes: int = 0
    total_folders: int = 0
    lrc_count: int = 0
    by_format: Dict[str, int] = field(default_factory=dict)

    def formatted_size(self) -> str:
        """Return a human-readable size string (KB/MB/GB)."""
        size = float(self.total_bytes)
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if size < 1024.0 or unit == "TB":
                if unit in ("B", "KB"):
                    return f"{int(round(size))} {unit}"
                return f"{size:.2f} {unit}"
            size /= 1024.0
        return "0 B"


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
    if "audio_providers_mode" not in raw and not merged.get("extra_audio_fallback", True):
        merged["audio_providers_mode"] = "ytm_only"
    if merged["audio_providers_mode"] not in AUDIO_PROVIDERS_BY_MODE:
        merged["audio_providers_mode"] = "ytm_yt"
    try:
        merged["threads"] = max(1, min(16, int(merged["threads"])))
    except (TypeError, ValueError):
        merged["threads"] = 4
    try:
        merged["max_retries"] = max(0, min(10, int(merged["max_retries"])))
    except (TypeError, ValueError):
        merged["max_retries"] = 3
    try:
        merged["max_filename_length"] = max(
            0, min(255, int(merged.get("max_filename_length", 0) or 0))
        )
    except (TypeError, ValueError):
        merged["max_filename_length"] = 0
    merged["cookie_file"] = str(merged.get("cookie_file") or "").strip()
    merged["proxy"] = str(merged.get("proxy") or "").strip()
    merged["yt_dlp_args"] = str(merged.get("yt_dlp_args") or "").strip()
    if merged.get("ai_backend") not in {b for b, _ in AI_BACKENDS}:
        merged["ai_backend"] = "auto"
    merged["ai_model"] = str(merged.get("ai_model") or "").strip()
    merged["ai_base_url"] = (
        str(merged.get("ai_base_url") or "").strip() or "http://127.0.0.1:11434"
    )
    merged["ai_api_key"] = str(merged.get("ai_api_key") or "").strip()
    raw_ai_count = str(merged.get("ai_count") or "").strip().lower()
    if raw_ai_count in ("", "auto"):
        merged["ai_count"] = "auto"
    else:
        try:
            parsed_count = int(raw_ai_count)
            merged["ai_count"] = str(parsed_count) if 1 <= parsed_count <= 100 else "auto"
        except ValueError:
            merged["ai_count"] = "auto"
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
    data["max_retries"] = cfg.max_retries
    data["restrict"] = None if cfg.restrict_mode == "none" else cfg.restrict_mode
    data["generate_lrc"] = cfg.generate_lrc
    if cfg.generate_lrc:
        data["lyrics_providers"] = ["synced", "genius", "musixmatch", "azlyrics"]
    data["playlist_numbering"] = cfg.playlist_numbering
    data["playlist_retain_track_cover"] = cfg.playlist_retain_track_cover
    data["preload"] = cfg.preload_urls
    data["ytm_data"] = cfg.ytm_data
    data["sponsor_block"] = cfg.sponsor_block
    data["skip_explicit"] = cfg.skip_explicit
    data["scan_for_songs"] = cfg.scan_for_songs
    data["cookie_file"] = cfg.cookie_file or None
    data["proxy"] = cfg.proxy
    data["yt_dlp_args"] = cfg.yt_dlp_args or None
    data["max_filename_length"] = cfg.max_filename_length or None
    data["audio_providers"] = cfg.effective_audio_providers()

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


def find_deno_binary() -> Optional[Path]:
    """Find deno in PATH or spotDL/deno binary directories."""
    which_deno = shutil.which("deno")
    if which_deno:
        return Path(which_deno)
    for p in [
        Path.home() / ".config" / "spotdl" / "deno",
        Path.home() / ".spotdl" / "deno",
        Path.home() / ".deno" / "bin" / "deno",
    ]:
        if p.is_file() and os.access(p, os.X_OK):
            return p
    return None


def find_agy_binary() -> Optional[Path]:
    """Find the Antigravity `agy` CLI binary."""
    env_bin = os.environ.get("AGY_BIN")
    candidates: List[Path] = []
    if env_bin:
        candidates.append(Path(env_bin))
    which_agy = shutil.which("agy")
    if which_agy:
        candidates.append(Path(which_agy))
    candidates.extend(
        [
            Path.home() / ".local" / "bin" / "agy",
            Path("/usr/local/bin/agy"),
            Path("/usr/bin/agy"),
        ]
    )
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def sample_library_tracks(dest_dir: str, limit: int = 40) -> List[str]:
    """Sample existing audio track labels ('Artist - Title' / stems) in destination."""
    root = Path(dest_dir.strip() or DEFAULT_DESTINATION)
    if not root.is_dir():
        return []

    samples: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames if not d.startswith(".") and d != "_Failed_Downloads"
        )
        for fname in sorted(filenames):
            ext = os.path.splitext(fname)[1].lower()
            if ext not in _AUDIO_EXTS:
                continue
            stem = os.path.splitext(fname)[0].strip()
            # Strip leading track numbers like "09 - "
            if len(stem) > 5 and stem[:2].isdigit() and stem[2:5] == " - ":
                stem = stem[5:].strip()
            rel_parent = Path(dirpath).relative_to(root)
            artist_hint = rel_parent.parts[0] if rel_parent.parts else ""
            label = (
                f"{artist_hint} - {stem}"
                if artist_hint and " - " not in stem
                else stem
            )
            if label:
                samples.append(label)
            if len(samples) >= limit:
                return samples
    return samples


_AUDIO_EXTS = frozenset({".mp3", ".m4a", ".opus", ".flac", ".ogg", ".wav"})


def scan_music_library(dest_dir: str) -> LibraryStats:
    """Scan a destination directory and return audio file counts and total size."""
    root = Path(dest_dir.strip() or DEFAULT_DESTINATION)
    if not root.is_dir():
        return LibraryStats(exists=False)

    stats = LibraryStats(exists=True)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d != "_Failed_Downloads"]
        if Path(dirpath) != root:
            stats.total_folders += 1
        for fname in filenames:
            ext = os.path.splitext(fname)[1].lower()
            if ext == ".lrc":
                stats.lrc_count += 1
                continue
            if ext not in _AUDIO_EXTS:
                continue
            fpath = Path(dirpath) / fname
            try:
                fsize = fpath.stat().st_size
            except OSError:
                fsize = 0
            stats.total_files += 1
            stats.total_bytes += fsize
            fmt_key = ext.lstrip(".")
            stats.by_format[fmt_key] = stats.by_format.get(fmt_key, 0) + 1
    return stats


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


def load_queue_items(path: Path = QUEUE_FILE) -> List[QueueItem]:
    """Load saved queue box items from disk."""
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, list):
        return []

    items: List[QueueItem] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        items.append(
            QueueItem(
                query=str(entry.get("query") or ""),
                enabled=bool(entry.get("enabled", True)),
                note=str(entry.get("note") or ""),
            )
        )
    return items


def save_queue_items(items: List[QueueItem], path: Path = QUEUE_FILE) -> None:
    """Persist queue box items to JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps([asdict(item) for item in items], indent=2) + "\n",
        encoding="utf-8",
    )


def load_history(path: Path = HISTORY_FILE) -> List[DownloadHistoryEntry]:
    """Load persisted download history entries (newest first)."""
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, list):
        return []

    entries: List[DownloadHistoryEntry] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        entries.append(
            DownloadHistoryEntry(
                timestamp=str(item.get("timestamp") or ""),
                action=str(item.get("action") or "download"),
                queries=[str(q) for q in (item.get("queries") or []) if str(q).strip()],
                destination=str(item.get("destination") or ""),
                succeeded_count=int(item.get("succeeded_count", 0) or 0),
                skipped_count=int(item.get("skipped_count", 0) or 0),
                recovered_count=int(item.get("recovered_count", 0) or 0),
                failed_count=int(item.get("failed_count", 0) or 0),
                cancelled=bool(item.get("cancelled", False)),
                sample_tracks=[str(t) for t in (item.get("sample_tracks") or []) if str(t).strip()],
            )
        )
    return entries


def append_history(
    entry: DownloadHistoryEntry,
    path: Path = HISTORY_FILE,
    max_entries: int = 100,
) -> List[DownloadHistoryEntry]:
    """Prepend a download history entry and persist up to max_entries records."""
    entries = load_history(path)
    entries.insert(0, entry)
    trimmed = entries[:max_entries]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps([asdict(e) for e in trimmed], indent=2) + "\n",
        encoding="utf-8",
    )
    return trimmed


def clear_history(path: Path = HISTORY_FILE) -> None:
    """Clear all saved download history entries."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[]\n", encoding="utf-8")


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
