"""Managed spotDL runner with folder organization, failed-track isolation, and auto-retry."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit

from .config import (
    ARCHIVE_FILE,
    CONFIG_DIR,
    FAILED_QUEUE_FILE,
    FAILED_TXT_FILE,
    HISTORY_FILE,
    SESSIONS_DIR,
    SYNC_CACHE_DIR,
    AppConfig,
    DownloadHistoryEntry,
    PlaylistProfile,
    append_history,
    ensure_dirs,
    find_ffmpeg_binary,
    find_spotdl_binary,
    validate_destination_path,
)

TIMESTAMP_LINE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2}$")
URL_RE = re.compile(r"https?://\S+")
DOWNLOADED_RE = re.compile(r'^Downloaded\s+"([^"]+)":\s*(\S+)')
SKIPPING_RE = re.compile(r"^Skipping\s+(.+?)(?:\s+\(file already exists\))?$")
FOUND_SONGS_RE = re.compile(r"Found\s+(\d+)\s+songs?\s+in\s+(.+)")
ERROR_URL_RE = re.compile(r"^(https?://\S+)\s+-\s+(.+)$")
RATE_LIMIT_RE = re.compile(r"\b429\b|rate[\s_-]*limit|too many requests", re.IGNORECASE)

_TRACKING_QUERY_PARAMS = frozenset({"si", "nd", "pt", "context"})
_LOG_PREFIX_RE = re.compile(
    r"^(?:\[?(?:DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL|FATAL)\]?[:\s-]|(?:DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL|FATAL):)",
    re.IGNORECASE,
)
_BARE_EXCEPTION_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Warning)\s*:"
)
_DECORATIVE_LINE_RE = re.compile(r"^[-=_*~]{3,}$")
_TRAILING_ERROR_RE = re.compile(r"\b[A-Za-z0-9_.]*(?:Error|Exception)\s*:")
_SPOTIFY_INTL_RE = re.compile(r"^/intl-[a-zA-Z-]+(/.*)$")
_SPOTIFY_EMBED_RE = re.compile(r"^/embed(/.*)$")
_SPOTIFY_LIBRARY_KEYWORDS = frozenset(
    {
        "saved",
        "all-user-playlists",
        "all-saved-playlists",
        "all-user-followed-artists",
        "all-user-saved-albums",
    }
)


@dataclass
class FailedTrack:
    """Represents a track or query that failed to download and was set aside."""

    query: str
    title: str = ""
    artist: str = ""
    album: str = ""
    year: str = ""
    error: str = "Download failed"
    attempts: int = 1
    last_attempt: str = ""
    song_json: Optional[Dict[str, Any]] = None

    def display_label(self) -> str:
        """Human-readable label for UI tables and reports."""
        if self.artist and self.title:
            suffix = f" ({self.year})" if self.year else ""
            return f"{self.artist} - {self.title}{suffix}"
        if self.title:
            return self.title
        return self.query


@dataclass
class PreviewTrack:
    """Represents a track inspected during pre-flight preview."""

    title: str
    artist: str = ""
    album: str = ""
    duration_sec: int = 0
    duration_text: str = ""
    year: str = ""
    url: str = ""
    song_json: Optional[Dict[str, Any]] = None


@dataclass
class PreviewResult:
    """Outcome of a pre-flight metadata preview."""

    tracks: List[PreviewTrack] = field(default_factory=list)
    error_message: str = ""
    cancelled: bool = False
    rate_limited: bool = False


@dataclass
class DownloadSummary:
    """Result summary for a managed download, retry, or sync run."""

    total_found: int = 0
    succeeded_count: int = 0
    skipped_count: int = 0
    initial_failed_count: int = 0
    recovered_on_retry_count: int = 0
    remaining_failed: List[FailedTrack] = field(default_factory=list)
    succeeded_items: List[str] = field(default_factory=list)
    succeeded_urls: List[str] = field(default_factory=list)
    cancelled: bool = False
    rate_limited: bool = False
    error_message: str = ""


@dataclass
class _SubprocessRunResult:
    """Internal result from a single spotDL subprocess invocation."""

    returncode: int
    downloaded_items: List[str]
    skipped_count: int
    total_found: int
    processed_count: int
    succeeded_urls: List[str]
    succeeded_labels: List[str]
    rate_limited: bool


def _is_tracking_param(key: str) -> bool:
    low = key.lower()
    return low in _TRACKING_QUERY_PARAMS or low.startswith("utm_")


def _normalize_single_url(raw: str) -> str:
    s = raw.strip()
    if not s:
        return s
    parts = urlsplit(s)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return s
    path = parts.path
    if parts.netloc.lower() == "open.spotify.com":
        m_intl = _SPOTIFY_INTL_RE.match(path)
        if m_intl:
            path = m_intl.group(1)
        m_embed = _SPOTIFY_EMBED_RE.match(path)
        if m_embed:
            path = m_embed.group(1)
    kept_params = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not _is_tracking_param(k)
    ]
    clean_query = urlencode(kept_params, doseq=True)
    return urlunsplit((parts.scheme, parts.netloc, path, clean_query, ""))


def normalize_spotify_url(url: str) -> str:
    """Strip tracking query params (si, utm_*, nd, pt, context) while keeping YouTube ?v= and pairs."""
    s = url.strip()
    if "|" in s and "http" in s:
        return "|".join(_normalize_single_url(part) for part in s.split("|"))
    return _normalize_single_url(s)


def classify_query(query: str) -> Tuple[str, str]:
    """Classify a queue box query into (kind_key, human_badge_label)."""
    q = query.strip()
    if not q:
        return ("empty", "Empty")

    low = q.lower()
    if low.endswith(".spotdl"):
        return ("file", "Batch File")
    if "|" in q and "http" in low:
        return ("pair", "YT | Spotify")
    if low in _SPOTIFY_LIBRARY_KEYWORDS:
        return ("library", "Library")

    if "open.spotify.com/" in low or low.startswith("spotify:"):
        if "/playlist/" in low or low.startswith("spotify:playlist:"):
            return ("playlist", "Playlist")
        if "/album/" in low or low.startswith("spotify:album:"):
            return ("album", "Album")
        if "/track/" in low or low.startswith("spotify:track:"):
            return ("track", "Track")
        if "/artist/" in low or low.startswith("spotify:artist:"):
            return ("artist", "Artist")

    if low.startswith("playlist:"):
        return ("playlist", "Playlist")
    if low.startswith("album:"):
        return ("album", "Album")
    if low.startswith("track:"):
        return ("track", "Track")
    if low.startswith("artist:"):
        return ("artist", "Artist")

    if any(host in low for host in ("youtube.com/", "youtu.be/", "music.youtube.com/")):
        return ("youtube", "YouTube")

    return ("search", "Song Search")


def extract_spotify_url(query: str) -> str:
    """Return the Spotify URL from a direct link or YouTube|Spotify pair, if present."""
    q = query.strip()
    if "|" in q:
        for part in q.split("|"):
            p = part.strip()
            if "spotify.com" in p.lower() or p.lower().startswith("spotify:"):
                return p
    if "spotify.com" in q.lower() or q.lower().startswith("spotify:"):
        return q
    return ""


def build_youtube_search_url(query_text: str) -> str:
    """Build a YouTube search URL for finding a manual audio match."""
    return f"https://www.youtube.com/results?search_query={quote_plus(query_text.strip())}"


def format_duration(seconds: Any) -> str:
    """Format duration in seconds into M:SS or H:MM:SS."""
    try:
        total = int(round(float(seconds)))
    except (TypeError, ValueError):
        return ""
    if total <= 0:
        return ""
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def parse_queries(raw_text: str) -> List[str]:
    """Parse pasted playlist/track URLs or search queries into a deduplicated list."""
    queries: List[str] = []
    seen = set()

    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        # Preserve combined YouTubeURL|SpotifyURL syntax as a single query
        if "|" in line and "http" in line:
            candidates = [line]
        else:
            urls = URL_RE.findall(line)
            if len(urls) >= 2:
                candidates = [u.rstrip(",;") for u in urls]
            elif len(urls) == 1 and line.startswith("http"):
                candidates = [urls[0].rstrip(",;")]
            else:
                candidates = [line]

        for item in candidates:
            if item and item not in seen:
                seen.add(item)
                queries.append(item)

    return queries


def load_failed_queue(path: Path = FAILED_QUEUE_FILE) -> List[FailedTrack]:
    """Load persisted failed tracks from disk."""
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    items: List[FailedTrack] = []
    if not isinstance(raw, list):
        return items
    for entry in raw:
        if not isinstance(entry, dict) or not entry.get("query"):
            continue
        items.append(
            FailedTrack(
                query=str(entry.get("query", "")),
                title=str(entry.get("title", "")),
                artist=str(entry.get("artist", "")),
                album=str(entry.get("album", "")),
                year=str(entry.get("year", "")),
                error=str(entry.get("error", "Download failed")),
                attempts=int(entry.get("attempts", 1) or 1),
                last_attempt=str(entry.get("last_attempt", "")),
                song_json=entry.get("song_json")
                if isinstance(entry.get("song_json"), dict)
                else None,
            )
        )
    return items


def save_failed_queue(
    tracks: List[FailedTrack],
    path: Path = FAILED_QUEUE_FILE,
    txt_path: Path = FAILED_TXT_FILE,
    destination_dir: Optional[str] = None,
    save_to_destination: bool = False,
) -> None:
    """Persist failed tracks to JSON and readable text report."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps([asdict(t) for t in tracks], indent=2) + "\n", encoding="utf-8"
    )
    write_failed_report(tracks, txt_path)

    if save_to_destination and destination_dir:
        ok, _ = validate_destination_path(destination_dir)
        if ok:
            failed_dir = Path(destination_dir) / "_Failed_Downloads"
            if tracks:
                failed_dir.mkdir(parents=True, exist_ok=True)
                write_failed_report(tracks, failed_dir / "failed_downloads.txt")
                spotdl_items = [t.song_json for t in tracks if t.song_json]
                if spotdl_items:
                    (failed_dir / "failed_tracks.spotdl").write_text(
                        json.dumps(spotdl_items, indent=2) + "\n", encoding="utf-8"
                    )
                elif (failed_dir / "failed_tracks.spotdl").exists():
                    (failed_dir / "failed_tracks.spotdl").unlink()
            elif failed_dir.exists():
                for fname in ("failed_downloads.txt", "failed_tracks.spotdl"):
                    fpath = failed_dir / fname
                    if fpath.exists():
                        fpath.unlink()
                try:
                    failed_dir.rmdir()
                except OSError:
                    pass


def write_failed_report(tracks: List[FailedTrack], report_path: Path) -> None:
    """Write a clean human-readable report of failed tracks set aside."""
    report_path.parent.mkdir(parents=True, exist_ok=True)
    if not tracks:
        if report_path.exists():
            report_path.unlink()
        return

    lines = [
        f"# SpotDL Manager — Failed Downloads ({len(tracks)} remaining)",
        f"# Updated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "# You can retry these inside SpotDL Manager or copy URLs below.",
        "",
    ]
    for idx, t in enumerate(tracks, start=1):
        lines.append(f"{idx}. {t.display_label()}")
        lines.append(f"   URL/Query : {t.query}")
        lines.append(f"   Error     : {t.error}")
        lines.append(f"   Attempts  : {t.attempts}")
        lines.append("")
    report_path.write_text("\n".join(lines), encoding="utf-8")


def merge_failed_tracks(
    existing: List[FailedTrack], new_items: List[FailedTrack]
) -> List[FailedTrack]:
    """Merge newly failed tracks into the existing queue without duplicates."""
    by_key: Dict[str, FailedTrack] = {}
    order: List[str] = []

    for item in existing:
        key = normalize_spotify_url(item.query)
        by_key[key] = item
        order.append(key)

    for item in new_items:
        key = normalize_spotify_url(item.query)
        if key in by_key:
            prev = by_key[key]
            item.attempts = max(item.attempts, prev.attempts + 1)
            if not item.song_json and prev.song_json:
                item.song_json = prev.song_json
            if not item.title and prev.title:
                item.title = prev.title
                item.artist = prev.artist
                item.album = prev.album
                item.year = prev.year
            by_key[key] = item
        else:
            by_key[key] = item
            order.append(key)

    return [by_key[k] for k in order]


def _track_matches_succeeded(
    track: FailedTrack, key_set: set[str], label_set: set[str]
) -> bool:
    """Return True if a FailedTrack matches any succeeded URL/query or display label."""
    norm_q = normalize_spotify_url(track.query)
    if norm_q in key_set:
        return True
    if "|" in norm_q:
        for part in norm_q.split("|"):
            part_clean = part.strip()
            if part_clean and part_clean in key_set:
                return True
    if track.song_json:
        song_url = normalize_spotify_url(str(track.song_json.get("url") or ""))
        if song_url and song_url in key_set:
            return True

    if track.title and track.title != "Unresolved Query / Metadata Error":
        candidates = [track.display_label(), track.title]
        if track.artist:
            candidates.append(f"{track.artist} - {track.title}")
        for cand in candidates:
            if cand.strip().lower() in label_set:
                return True
    return False


def prune_failed_tracks(
    existing: List[FailedTrack],
    succeeded_keys: Iterable[str],
    succeeded_labels: Iterable[str] = (),
) -> List[FailedTrack]:
    """Remove failed tracks whose query, URL, or artist-title label succeeded."""
    key_set: set[str] = set()
    for raw_key in succeeded_keys:
        norm = normalize_spotify_url(raw_key)
        if not norm:
            continue
        key_set.add(norm)
        if "|" in norm:
            for part in norm.split("|"):
                part_clean = part.strip()
                if part_clean:
                    key_set.add(part_clean)

    label_set = {lbl.strip().lower() for lbl in succeeded_labels if lbl and lbl.strip()}
    if not key_set and not label_set:
        return list(existing)

    return [
        t for t in existing if not _track_matches_succeeded(t, key_set, label_set)
    ]


def index_songs_from_spotdl(save_file: Path) -> Dict[str, Dict[str, Any]]:
    """Index song dictionaries from a .spotdl JSON file by normalized URL."""
    index: Dict[str, Dict[str, Any]] = {}
    if not save_file.exists():
        return index
    try:
        data = json.loads(save_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return index

    if not isinstance(data, list):
        return index

    for song in data:
        if not isinstance(song, dict):
            continue
        url = str(song.get("url") or "").strip()
        if url:
            index[normalize_spotify_url(url)] = song
    return index


def _extract_artist(song: Dict[str, Any]) -> str:
    artists = song.get("artists") or []
    if song.get("artist"):
        return str(song["artist"])
    if isinstance(artists, list) and artists:
        return ", ".join(str(a) for a in artists if a)
    return ""


def parse_spotdl_preview_file(save_file: Path) -> List[PreviewTrack]:
    """Parse a .spotdl JSON file into structured PreviewTrack entries."""
    if not save_file.exists():
        return []
    try:
        data = json.loads(save_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []

    tracks: List[PreviewTrack] = []
    for song in data:
        if not isinstance(song, dict):
            continue
        raw_dur = song.get("duration")
        try:
            dur_sec = int(round(float(raw_dur))) if raw_dur is not None else 0
        except (TypeError, ValueError):
            dur_sec = 0
        year_val = song.get("year")
        tracks.append(
            PreviewTrack(
                title=str(song.get("name") or song.get("title") or "Unknown Track"),
                artist=_extract_artist(song),
                album=str(song.get("album_name") or ""),
                duration_sec=max(0, dur_sec),
                duration_text=format_duration(dur_sec),
                year=str(year_val) if year_val else "",
                url=str(song.get("url") or ""),
                song_json=song,
            )
        )
    return tracks


def track_from_song_json(
    song: Dict[str, Any], error: str, attempts: int = 1
) -> FailedTrack:
    """Create a FailedTrack populated from spotDL's JSON metadata."""
    artists = song.get("artists") or []
    artist = str(song.get("artist") or (artists[0] if artists else "") or "")
    year_val = song.get("year")
    return FailedTrack(
        query=str(song.get("url") or ""),
        title=str(song.get("name") or ""),
        artist=artist,
        album=str(song.get("album_name") or ""),
        year=str(year_val) if year_val else "",
        error=error,
        attempts=attempts,
        last_attempt=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        song_json=song,
    )


def _is_diagnostic_noise_line(raw_line: str) -> bool:
    """Return True if an errors-file line is traceback, log, or diagnostic noise."""
    line = raw_line.strip()
    if not line or TIMESTAMP_LINE_RE.match(line):
        return True
    # Indented lines belong to Python tracebacks or wrapped log payloads
    if raw_line != raw_line.lstrip():
        return True
    if line.startswith(
        (
            "Traceback ",
            'File "',
            "During handling of the above exception",
            "The above exception was the direct cause",
            "^^^",
            "~~~",
            "HTTP/",
            "Status code",
            "Caused by:",
        )
    ):
        return True
    if _LOG_PREFIX_RE.match(line) or _BARE_EXCEPTION_RE.match(line):
        return True
    if _DECORATIVE_LINE_RE.match(line):
        return True
    return False


def parse_errors_file(
    errors_file: Path,
    songs_by_url: Optional[Dict[str, Dict[str, Any]]] = None,
    attempt_num: int = 1,
) -> List[FailedTrack]:
    """Parse spotDL's --save-errors file into structured FailedTrack objects."""
    if not errors_file.exists():
        return []

    songs_by_url = songs_by_url or {}
    failed: List[FailedTrack] = []
    seen_keys = set()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    for raw_line in errors_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or TIMESTAMP_LINE_RE.match(line):
            continue

        m = ERROR_URL_RE.match(line)
        if m:
            url = m.group(1).strip()
            err_msg = m.group(2).strip()
            norm = normalize_spotify_url(url)
            if norm in seen_keys:
                continue
            seen_keys.add(norm)
            song = songs_by_url.get(norm)
            if song:
                failed.append(track_from_song_json(song, err_msg, attempts=attempt_num))
            else:
                failed.append(
                    FailedTrack(
                        query=url,
                        error=err_msg,
                        attempts=attempt_num,
                        last_attempt=now_str,
                    )
                )
            continue

        if _is_diagnostic_noise_line(raw_line):
            continue

        query_text = line
        err_text = line
        if " - " in line:
            left, right = line.rsplit(" - ", 1)
            if _TRAILING_ERROR_RE.search(right):
                query_text = left.strip()
                err_text = right.strip()

        norm_q = normalize_spotify_url(query_text)
        if norm_q and norm_q not in seen_keys:
            seen_keys.add(norm_q)
            failed.append(
                FailedTrack(
                    query=query_text,
                    title="Unresolved Query / Metadata Error",
                    error=err_text,
                    attempts=attempt_num,
                    last_attempt=now_str,
                )
            )

    return failed


def prune_old_sessions(sessions_dir: Path = SESSIONS_DIR, keep: int = 20) -> int:
    """Keep only the latest `keep` run_* and retry_* directories under sessions_dir."""
    if not sessions_dir.is_dir() or keep < 0:
        return 0

    candidates: List[Tuple[float, str, Path]] = []
    try:
        entries = list(sessions_dir.iterdir())
    except OSError:
        return 0

    for entry in entries:
        if not entry.is_dir():
            continue
        if not (entry.name.startswith("run_") or entry.name.startswith("retry_")):
            continue
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            mtime = 0.0
        candidates.append((mtime, entry.name, entry))

    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    removed = 0
    for _, _, old_dir in candidates[keep:]:
        shutil.rmtree(old_dir, ignore_errors=True)
        if not old_dir.exists():
            removed += 1
    return removed


def build_spotdl_command(
    spotdl_bin: Path,
    queries: List[str],
    cfg: AppConfig,
    save_file: Path,
    errors_file: Path,
    ffmpeg_bin: Optional[Path] = None,
    retry_mode: bool = False,
) -> List[str]:
    """Construct the spotdl CLI command for either main or retry pass."""
    cmd: List[str] = [
        str(spotdl_bin),
        "download",
        *queries,
        "--format",
        cfg.audio_format,
        "--bitrate",
        cfg.bitrate,
        "--output",
        cfg.build_output_pattern(),
        "--overwrite",
        cfg.overwrite_mode,
        "--threads",
        "1" if retry_mode else str(cfg.threads),
        "--save-file",
        str(save_file),
        "--save-errors",
        str(errors_file),
        "--print-errors",
        "--simple-tui",
    ]

    if cfg.restrict_mode != "none":
        cmd.extend(["--restrict", cfg.restrict_mode])

    if retry_mode:
        retry_providers = ["youtube-music", "youtube"]
        for p in cfg.effective_audio_providers():
            if p not in retry_providers:
                retry_providers.append(p)
        cmd.extend(["--audio", *retry_providers, "--max-retries", "5"])
    else:
        providers = cfg.effective_audio_providers()
        cmd.extend(["--audio", *providers, "--max-retries", str(cfg.max_retries)])

    if cfg.generate_lrc:
        cmd.extend(
            [
                "--generate-lrc",
                "--lyrics",
                "synced",
                "genius",
                "musixmatch",
                "azlyrics",
            ]
        )

    if cfg.playlist_numbering:
        cmd.append("--playlist-numbering")

    if cfg.playlist_retain_track_cover:
        cmd.append("--playlist-retain-track-cover")

    if cfg.preload_urls and not retry_mode:
        cmd.append("--preload")

    if cfg.ytm_data:
        cmd.append("--ytm-data")

    if cfg.sponsor_block:
        cmd.append("--sponsor-block")

    if cfg.skip_explicit:
        cmd.append("--skip-explicit")

    if cfg.scan_for_songs:
        cmd.append("--scan-for-songs")

    if cfg.use_archive:
        ARCHIVE_FILE.parent.mkdir(parents=True, exist_ok=True)
        cmd.extend(["--archive", str(ARCHIVE_FILE)])

    if cfg.generate_m3u and not retry_mode:
        cmd.append("--m3u")

    if cfg.cookie_file and Path(cfg.cookie_file).is_file():
        cmd.extend(["--cookie-file", cfg.cookie_file])

    if cfg.proxy.strip():
        cmd.extend(["--proxy", cfg.proxy.strip()])

    if cfg.yt_dlp_args.strip():
        cmd.extend(["--yt-dlp-args", cfg.yt_dlp_args.strip()])

    if cfg.max_filename_length > 0:
        cmd.extend(["--max-filename-length", str(cfg.max_filename_length)])

    if ffmpeg_bin is not None:
        cmd.extend(["--ffmpeg", str(ffmpeg_bin)])

    return cmd


def build_spotdl_save_command(
    spotdl_bin: Path,
    queries: List[str],
    save_file: Path,
    cfg: Optional[AppConfig] = None,
    preload: bool = False,
) -> List[str]:
    """Construct the spotdl save command for pre-flight track inspection."""
    cmd: List[str] = [
        str(spotdl_bin),
        "save",
        *queries,
        "--save-file",
        str(save_file),
        "--simple-tui",
    ]
    if preload:
        cmd.append("--preload")
    if cfg is not None:
        cmd.extend(["--threads", str(cfg.threads)])
    return cmd


class SpotDLRunner:
    """Executes spotDL downloads, previews, and playlist syncs with two-phase retry."""

    def __init__(
        self,
        on_log: Optional[Callable[[str], None]] = None,
        on_status: Optional[Callable[[str], None]] = None,
        on_progress: Optional[Callable[[int, int, str], None]] = None,
        on_rate_limit: Optional[Callable[[str], None]] = None,
        on_track_event: Optional[Callable[[str, str, str], None]] = None,
    ) -> None:
        self.on_log = on_log or (lambda _msg: None)
        self.on_status = on_status or (lambda _msg: None)
        self.on_progress = on_progress or (lambda _done, _total, _label: None)
        self.on_rate_limit = on_rate_limit or (lambda _line: None)
        self.on_track_event = on_track_event or (lambda _kind, _label, _url: None)
        self._lock = threading.Lock()
        self._active_proc: Optional[subprocess.Popen[str]] = None
        self._cancelled = False

    def cancel(self, grace_seconds: float = 3.0) -> None:
        """Cancel the active spotDL subprocess, escalating SIGTERM to SIGKILL after grace_seconds."""
        self._cancelled = True
        with self._lock:
            proc = self._active_proc
        if proc and proc.poll() is None:
            self.on_log("[SpotDL Manager] Cancelling download...")
            self._terminate_process_group(proc, signal.SIGTERM)
            if grace_seconds >= 0:
                threading.Thread(
                    target=self._escalate_kill_after_grace,
                    args=(proc, grace_seconds),
                    daemon=True,
                ).start()

    @staticmethod
    def _terminate_process_group(proc: subprocess.Popen[str], sig: int) -> None:
        try:
            os.killpg(os.getpgid(proc.pid), sig)
        except OSError:
            try:
                if sig == signal.SIGKILL:
                    proc.kill()
                else:
                    proc.terminate()
            except OSError:
                pass

    def _escalate_kill_after_grace(
        self, proc: subprocess.Popen[str], grace_seconds: float
    ) -> None:
        try:
            proc.wait(timeout=grace_seconds)
        except subprocess.TimeoutExpired:
            if proc.poll() is None:
                self.on_log(
                    "[SpotDL Manager] Process did not exit after SIGTERM; sending SIGKILL."
                )
                self._terminate_process_group(proc, signal.SIGKILL)

    def _run_spotdl_subprocess(
        self,
        cmd: List[str],
        cwd: Path,
        phase_label: str,
        expected_total: int = 0,
    ) -> _SubprocessRunResult:
        """Run spotdl subprocess, streaming output lines and tracking counts."""
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        spotdl_cfg_dir = Path.home() / ".config" / "spotdl"
        if spotdl_cfg_dir.exists():
            env["PATH"] = f"{spotdl_cfg_dir}{os.pathsep}{env.get('PATH', '')}"

        downloaded_items: List[str] = []
        succeeded_urls: List[str] = []
        succeeded_labels: List[str] = []
        skipped_count = 0
        total_found = expected_total
        processed_count = 0
        rate_limited = False
        rate_limit_notified = False

        self.on_log(f"[{phase_label}] Running: {' '.join(cmd)}")
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
            start_new_session=True,
        )
        with self._lock:
            self._active_proc = proc

        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.rstrip("\r\n")
                stripped = line.strip()
                if not stripped:
                    continue
                self.on_log(line)

                if RATE_LIMIT_RE.search(line):
                    rate_limited = True
                    if not rate_limit_notified:
                        rate_limit_notified = True
                        self.on_rate_limit(line)

                m_found = FOUND_SONGS_RE.search(line)
                if m_found:
                    total_found += int(m_found.group(1))
                    self.on_progress(processed_count, total_found, phase_label)
                    continue

                m_dl = DOWNLOADED_RE.match(stripped)
                if m_dl:
                    track_label = m_dl.group(1).strip()
                    track_url = m_dl.group(2).strip()
                    downloaded_items.append(track_label)
                    succeeded_labels.append(track_label)
                    if track_url:
                        succeeded_urls.append(track_url)
                    processed_count += 1
                    self.on_track_event("downloaded", track_label, track_url)
                    self.on_status(f"{phase_label}: {track_label}")
                    self.on_progress(
                        processed_count,
                        total_found,
                        f"{phase_label} — {track_label}",
                    )
                    continue

                m_skip = SKIPPING_RE.match(stripped)
                if m_skip:
                    skip_target = m_skip.group(1).strip()
                    skipped_count += 1
                    processed_count += 1
                    if skip_target.startswith("http"):
                        succeeded_urls.append(skip_target)
                        self.on_track_event("skipped", skip_target, skip_target)
                    else:
                        succeeded_labels.append(skip_target)
                        self.on_track_event("skipped", skip_target, "")
                    self.on_status(f"{phase_label}: Skipping {skip_target}")
                    self.on_progress(
                        processed_count,
                        total_found,
                        f"{phase_label} — {skip_target}",
                    )
                    continue
        finally:
            if proc.stdout is not None:
                proc.stdout.close()
            returncode = proc.wait()
            with self._lock:
                self._active_proc = None

        return _SubprocessRunResult(
            returncode=returncode,
            downloaded_items=downloaded_items,
            skipped_count=skipped_count,
            total_found=total_found,
            processed_count=processed_count,
            succeeded_urls=succeeded_urls,
            succeeded_labels=succeeded_labels,
            rate_limited=rate_limited,
        )

    def preview_queries(
        self,
        queries: List[str],
        cfg: Optional[AppConfig] = None,
        preload: bool = False,
    ) -> PreviewResult:
        """Inspect tracks for queries using `spotdl save --save-file` before downloading."""
        self._cancelled = False
        ensure_dirs()
        result = PreviewResult()

        spotdl_bin = find_spotdl_binary()
        if spotdl_bin is None:
            result.error_message = (
                "spotdl executable was not found. Reinstall SpotDL Manager or check PATH."
            )
            return result

        with tempfile.TemporaryDirectory(prefix="preview_", dir=SESSIONS_DIR) as tmp_dir:
            tmp_path = Path(tmp_dir)
            save_file = tmp_path / "preview.spotdl"
            cmd = build_spotdl_save_command(
                spotdl_bin=spotdl_bin,
                queries=queries,
                save_file=save_file,
                cfg=cfg,
                preload=preload,
            )
            self.on_status("Fetching track list for preview...")
            run_res = self._run_spotdl_subprocess(cmd, tmp_path, "Preview")
            result.rate_limited = run_res.rate_limited
            if self._cancelled:
                result.cancelled = True
                self.on_status("Preview cancelled by user.")
                return result

            result.tracks = parse_spotdl_preview_file(save_file)
            if run_res.returncode != 0 and not result.tracks:
                result.error_message = (
                    f"spotdl save exited with code {run_res.returncode} without returning tracks."
                )
        return result

    def run_download(self, queries: List[str], cfg: AppConfig) -> DownloadSummary:
        """Run main download pass, isolate failed songs, and auto-retry them."""
        self._cancelled = False
        ensure_dirs()
        prune_old_sessions(SESSIONS_DIR, keep=20)
        summary = DownloadSummary()

        spotdl_bin = find_spotdl_binary()
        if spotdl_bin is None:
            summary.error_message = (
                "spotdl executable was not found. Reinstall SpotDL Manager or check PATH."
            )
            return summary

        ok_dest, dest_msg = validate_destination_path(cfg.destination_dir)
        if not ok_dest:
            summary.error_message = dest_msg
            return summary

        dest_path = Path(dest_msg)
        dest_path.mkdir(parents=True, exist_ok=True)
        ffmpeg_bin = find_ffmpeg_binary()

        session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        session_dir = Path(tempfile.mkdtemp(prefix=f"run_{session_id}_", dir=SESSIONS_DIR))
        save_file_p1 = session_dir / "pass1.spotdl"
        errors_file_p1 = session_dir / "pass1_errors.txt"

        self.on_status("Downloading playlist / songs (Phase 1: Main download)...")
        cmd_p1 = build_spotdl_command(
            spotdl_bin=spotdl_bin,
            queries=queries,
            cfg=cfg,
            save_file=save_file_p1,
            errors_file=errors_file_p1,
            ffmpeg_bin=ffmpeg_bin,
            retry_mode=False,
        )

        res1 = self._run_spotdl_subprocess(cmd_p1, dest_path, "Phase 1")
        summary.total_found = res1.total_found
        summary.succeeded_items.extend(res1.downloaded_items)
        summary.succeeded_urls.extend(res1.succeeded_urls)
        summary.succeeded_count = len(res1.downloaded_items)
        summary.skipped_count = res1.skipped_count
        summary.rate_limited = res1.rate_limited

        if self._cancelled:
            summary.cancelled = True
            self.on_status("Download cancelled by user.")
            return summary

        songs_by_url = index_songs_from_spotdl(save_file_p1)
        failed_p1 = parse_errors_file(
            errors_file_p1, songs_by_url=songs_by_url, attempt_num=1
        )

        # Fallback if spotdl exited non-zero without producing an errors file
        if (
            res1.returncode != 0
            and not failed_p1
            and not res1.downloaded_items
            and not res1.skipped_count
        ):
            failed_p1 = [
                FailedTrack(
                    query=q,
                    error=f"spotdl exited with code {res1.returncode} before completing",
                    attempts=1,
                    last_attempt=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                )
                for q in queries
            ]

        failed_p1_keys = {normalize_spotify_url(f.query) for f in failed_p1}
        for norm_url in songs_by_url:
            if norm_url not in failed_p1_keys:
                summary.succeeded_urls.append(norm_url)

        summary.initial_failed_count = len(failed_p1)

        if not failed_p1:
            summary.succeeded_urls.extend(queries)
            self.on_status(
                f"Complete! Downloaded {summary.succeeded_count} song(s)"
                + (
                    f", skipped {summary.skipped_count} existing"
                    if summary.skipped_count
                    else ""
                )
                + ". 0 failures."
            )
            return summary

        self.on_log(
            f"\n[SpotDL Manager] Phase 1 finished: {summary.succeeded_count} downloaded, "
            f"{summary.skipped_count} skipped, {len(failed_p1)} failed (set aside)."
        )

        if not cfg.auto_retry_failed:
            summary.remaining_failed = failed_p1
            for f_item in failed_p1:
                self.on_track_event("failed", f_item.display_label(), f_item.query)
            self.on_status(
                f"Done with {len(failed_p1)} failed song(s) set aside for manual retry."
            )
            return summary

        # Phase 2: Retry set-aside failed downloads separately
        self.on_status(
            f"Main download done ({summary.succeeded_count} OK). "
            f"Retrying {len(failed_p1)} failed download(s) separately..."
        )
        time.sleep(1.0)

        remaining = self._retry_tracks(
            tracks=failed_p1,
            spotdl_bin=spotdl_bin,
            ffmpeg_bin=ffmpeg_bin,
            cfg=cfg,
            dest_path=dest_path,
            session_dir=session_dir,
            summary=summary,
        )
        summary.remaining_failed = remaining
        summary.recovered_on_retry_count = len(failed_p1) - len(remaining)

        remaining_keys = {normalize_spotify_url(f.query) for f in remaining}
        for orig_failed in failed_p1:
            nk = normalize_spotify_url(orig_failed.query)
            if nk not in remaining_keys:
                summary.succeeded_urls.append(orig_failed.query)

        if self._cancelled:
            summary.cancelled = True
            self.on_status("Retry phase cancelled by user.")
        elif remaining:
            for f_item in remaining:
                self.on_track_event("failed", f_item.display_label(), f_item.query)
            self.on_status(
                f"Finished: {summary.succeeded_count} downloaded "
                f"({summary.recovered_on_retry_count} recovered on retry), "
                f"{len(remaining)} still failed and set aside."
            )
        else:
            self.on_status(
                f"Finished! All {summary.recovered_on_retry_count} failed download(s) recovered on retry."
            )

        return summary

    def retry_failed_tracks(
        self, tracks: List[FailedTrack], cfg: AppConfig
    ) -> DownloadSummary:
        """Retry a list of previously set-aside failed tracks."""
        self._cancelled = False
        ensure_dirs()
        prune_old_sessions(SESSIONS_DIR, keep=20)
        summary = DownloadSummary(
            initial_failed_count=len(tracks), total_found=len(tracks)
        )

        if not tracks:
            return summary

        spotdl_bin = find_spotdl_binary()
        if spotdl_bin is None:
            summary.error_message = "spotdl executable was not found."
            summary.remaining_failed = tracks
            return summary

        ok_dest, dest_msg = validate_destination_path(cfg.destination_dir)
        if not ok_dest:
            summary.error_message = dest_msg
            summary.remaining_failed = tracks
            return summary

        dest_path = Path(dest_msg)
        dest_path.mkdir(parents=True, exist_ok=True)
        ffmpeg_bin = find_ffmpeg_binary()

        session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        session_dir = Path(
            tempfile.mkdtemp(prefix=f"retry_{session_id}_", dir=SESSIONS_DIR)
        )

        self.on_status(f"Retrying {len(tracks)} failed download(s)...")
        remaining = self._retry_tracks(
            tracks=tracks,
            spotdl_bin=spotdl_bin,
            ffmpeg_bin=ffmpeg_bin,
            cfg=cfg,
            dest_path=dest_path,
            session_dir=session_dir,
            summary=summary,
        )
        summary.remaining_failed = remaining
        summary.recovered_on_retry_count = len(tracks) - len(remaining)
        if self._cancelled:
            summary.cancelled = True
            self.on_status("Retry cancelled by user.")
        elif remaining:
            for f_item in remaining:
                self.on_track_event("failed", f_item.display_label(), f_item.query)
            self.on_status(
                f"Retry finished: {summary.recovered_on_retry_count} recovered, "
                f"{len(remaining)} still failed."
            )
        else:
            self.on_status(f"All {summary.recovered_on_retry_count} track(s) succeeded!")
        return summary

    def _retry_tracks(
        self,
        tracks: List[FailedTrack],
        spotdl_bin: Path,
        ffmpeg_bin: Optional[Path],
        cfg: AppConfig,
        dest_path: Path,
        session_dir: Path,
        summary: DownloadSummary,
    ) -> List[FailedTrack]:
        """Execute Phase 2 retry pass on failed tracks and return those still failing."""
        retry_spotdl_items: List[Dict[str, Any]] = []
        plain_queries: List[str] = []
        for t in tracks:
            song_url = (
                normalize_spotify_url(str(t.song_json.get("url") or ""))
                if t.song_json
                else ""
            )
            # Only use cached song_json if user hasn't edited query to a custom search or YT|Spotify pair
            if t.song_json and song_url and normalize_spotify_url(t.query) == song_url:
                retry_spotdl_items.append(t.song_json)
            else:
                plain_queries.append(t.query)

        retry_queries: List[str] = []
        retry_input_file = session_dir / "retry_input.spotdl"
        if retry_spotdl_items:
            retry_input_file.write_text(
                json.dumps(retry_spotdl_items, indent=2) + "\n", encoding="utf-8"
            )
            retry_queries.append(str(retry_input_file))
        retry_queries.extend(plain_queries)

        save_file_p2 = session_dir / "pass2.spotdl"
        errors_file_p2 = session_dir / "pass2_errors.txt"

        cmd_p2 = build_spotdl_command(
            spotdl_bin=spotdl_bin,
            queries=retry_queries,
            cfg=cfg,
            save_file=save_file_p2,
            errors_file=errors_file_p2,
            ffmpeg_bin=ffmpeg_bin,
            retry_mode=True,
        )

        res2 = self._run_spotdl_subprocess(
            cmd_p2, dest_path, "Phase 2 (Retry)", expected_total=len(tracks)
        )
        summary.succeeded_items.extend(res2.downloaded_items)
        summary.succeeded_urls.extend(res2.succeeded_urls)
        summary.succeeded_count += len(res2.downloaded_items)
        summary.skipped_count += res2.skipped_count
        if res2.rate_limited:
            summary.rate_limited = True

        if self._cancelled:
            # Preserve partial recovery: drop tracks that already succeeded before cancel
            return prune_failed_tracks(
                tracks, res2.succeeded_urls, res2.succeeded_labels
            )

        songs_by_url = index_songs_from_spotdl(save_file_p2)
        for t in tracks:
            if t.song_json and t.query:
                songs_by_url.setdefault(normalize_spotify_url(t.query), t.song_json)

        prev_by_key: Dict[str, FailedTrack] = {}
        for t in tracks:
            prev_by_key[normalize_spotify_url(t.query)] = t
            sp_url = extract_spotify_url(t.query)
            if sp_url:
                prev_by_key.setdefault(normalize_spotify_url(sp_url), t)

        failed_p2 = parse_errors_file(
            errors_file_p2, songs_by_url=songs_by_url, attempt_num=2
        )

        if (
            res2.returncode != 0
            and not failed_p2
            and not res2.downloaded_items
            and not res2.skipped_count
        ):
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            return [
                FailedTrack(
                    query=t.query,
                    title=t.title,
                    artist=t.artist,
                    album=t.album,
                    year=t.year,
                    error=f"Retry exited with code {res2.returncode}",
                    attempts=t.attempts + 1,
                    last_attempt=now_str,
                    song_json=t.song_json,
                )
                for t in tracks
            ]

        for item in failed_p2:
            key = normalize_spotify_url(item.query)
            prev = prev_by_key.get(key)
            if prev is None:
                sp = extract_spotify_url(item.query)
                if sp:
                    prev = prev_by_key.get(normalize_spotify_url(sp))
            if prev is not None:
                item.attempts = prev.attempts + 1
                # Preserve paired YouTubeURL|SpotifyURL query if spotdl logged only Spotify URL
                if "|" in prev.query and "|" not in item.query:
                    item.query = prev.query
                if not item.title and prev.title:
                    item.title = prev.title
                    item.artist = prev.artist
                    item.album = prev.album
                    item.year = prev.year

        return failed_p2

    def sync_playlist(
        self,
        profile: PlaylistProfile,
        base_cfg: AppConfig,
        sync_cache_dir: Path = SYNC_CACHE_DIR,
    ) -> DownloadSummary:
        """Sync a named playlist profile using managed save + incremental download."""
        self._cancelled = False
        ensure_dirs()
        sync_cache_dir.mkdir(parents=True, exist_ok=True)

        effective_cfg = AppConfig(
            destination_dir=profile.destination or base_cfg.destination_dir,
            audio_format=base_cfg.audio_format,
            bitrate=base_cfg.bitrate,
            organization_preset=profile.preset or base_cfg.organization_preset,
            custom_template=base_cfg.custom_template,
            overwrite_mode="skip",
            restrict_mode=base_cfg.restrict_mode,
            threads=base_cfg.threads,
            max_retries=base_cfg.max_retries,
            auto_retry_failed=base_cfg.auto_retry_failed,
            save_failed_to_destination=base_cfg.save_failed_to_destination,
            generate_lrc=base_cfg.generate_lrc,
            playlist_numbering=base_cfg.playlist_numbering,
            extra_audio_fallback=base_cfg.extra_audio_fallback,
            audio_providers_mode=base_cfg.audio_providers_mode,
            sponsor_block=base_cfg.sponsor_block,
            skip_explicit=base_cfg.skip_explicit,
            use_archive=base_cfg.use_archive,
            generate_m3u=base_cfg.generate_m3u,
            scan_for_songs=base_cfg.scan_for_songs,
            cookie_file=base_cfg.cookie_file,
            ytm_data=base_cfg.ytm_data,
            playlist_retain_track_cover=base_cfg.playlist_retain_track_cover,
            preload_urls=base_cfg.preload_urls,
            proxy=base_cfg.proxy,
            yt_dlp_args=base_cfg.yt_dlp_args,
            max_filename_length=base_cfg.max_filename_length,
        )

        ok_dest, dest_msg = validate_destination_path(effective_cfg.destination_dir)
        if not ok_dest:
            return DownloadSummary(error_message=dest_msg)

        self.on_status(f"Checking playlist '{profile.name}' for new tracks...")
        preview = self.preview_queries([profile.url], effective_cfg, preload=False)
        if preview.cancelled:
            return DownloadSummary(cancelled=True, rate_limited=preview.rate_limited)
        if preview.error_message:
            return DownloadSummary(
                error_message=preview.error_message, rate_limited=preview.rate_limited
            )

        slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", profile.name).strip("_") or "playlist"
        url_hash = hashlib.sha256(
            normalize_spotify_url(profile.url).encode("utf-8")
        ).hexdigest()[:10]
        cache_file = sync_cache_dir / f"{slug}_{url_hash}.spotdl"
        cached_by_url = index_songs_from_spotdl(cache_file)

        current_songs = [t.song_json for t in preview.tracks if t.song_json]
        if current_songs:
            new_songs = [
                s
                for s in current_songs
                if normalize_spotify_url(str(s.get("url") or "")) not in cached_by_url
            ]
            if not new_songs:
                self.on_status(
                    f"Playlist '{profile.name}' is already up to date ({len(current_songs)} track(s))."
                )
                return DownloadSummary(
                    total_found=len(current_songs),
                    skipped_count=len(current_songs),
                    rate_limited=preview.rate_limited,
                )

            with tempfile.TemporaryDirectory(
                prefix="sync_", dir=SESSIONS_DIR
            ) as tmp_dir:
                batch_file = Path(tmp_dir) / "new_tracks.spotdl"
                batch_file.write_text(
                    json.dumps(new_songs, indent=2) + "\n", encoding="utf-8"
                )
                summary = self.run_download([str(batch_file)], effective_cfg)
        else:
            summary = self.run_download([profile.url], effective_cfg)

        if preview.rate_limited:
            summary.rate_limited = True

        if current_songs and not summary.cancelled and not summary.error_message:
            failed_keys = {
                normalize_spotify_url(f.query) for f in summary.remaining_failed
            }
            synced_songs = dict(cached_by_url)
            for s in current_songs:
                norm_u = normalize_spotify_url(str(s.get("url") or ""))
                if norm_u and norm_u not in failed_keys:
                    synced_songs[norm_u] = s
            cache_file.write_text(
                json.dumps(list(synced_songs.values()), indent=2) + "\n",
                encoding="utf-8",
            )

        return summary
