"""Local media file scanner, filename parser, and sidecar subtitle matcher."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".ts", ".flv", ".wmv"}
SUBTITLE_EXTENSIONS = {".srt", ".vtt", ".ass", ".ssa", ".sub"}

_SEASON_EP_RE = re.compile(r"(?i)\bS(\d{1,2})[\s._-]*E(\d{1,3})\b|\b(\d{1,2})x(\d{2,3})\b")
_YEAR_RE = re.compile(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)")
_NOISE_RE = re.compile(
    r"(?i)\b(2160p|1080p|720p|480p|4k|uhd|hdr10?|bluray|brrip|bdrip|web-?dl|webrip|hdtv|dvdrip|"
    r"x264|x265|h\.?264|h\.?265|hevc|av1|aac|ac3|dts|atmos|truehd|remux|proper|repack|extended|"
    r"directors?\.cut|yify|yts|rarbg|10bit|8bit|mp4|mkv)\b"
)


def parse_media_filename(path: Path) -> dict[str, Any]:
    """Parse a clean human-readable title, year, and optional season/episode from a filename."""
    stem = path.stem
    cleaned = re.sub(r"[._]+", " ", stem).strip()

    season: int | None = None
    episode: int | None = None
    media_type = "movie"

    ep_match = _SEASON_EP_RE.search(cleaned)
    if ep_match:
        media_type = "tv"
        season = int(ep_match.group(1) or ep_match.group(3))
        episode = int(ep_match.group(2) or ep_match.group(4))
        cleaned = cleaned[: ep_match.start()].strip()

    year = ""
    year_match = _YEAR_RE.search(cleaned)
    if year_match:
        year = year_match.group(1)
        before_year = cleaned[: year_match.start()].strip(" -([")
        if before_year:
            cleaned = before_year

    noise_match = _NOISE_RE.search(cleaned)
    if noise_match and noise_match.start() > 0:
        cleaned = cleaned[: noise_match.start()].strip()

    cleaned = re.sub(r"[\[\]()]+", " ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" -_.")
    title = cleaned or path.stem

    return {
        "title": title,
        "year": year,
        "media_type": media_type,
        "season": season,
        "episode": episode,
    }


def find_sidecar_subtitle(video_path: Path) -> str:
    """Locate a matching .srt/.vtt/.ass subtitle next to a video file."""
    parent = video_path.parent
    stem_lower = video_path.stem.lower()
    exact_candidates: list[Path] = []
    fuzzy_candidates: list[Path] = []
    try:
        for entry in parent.iterdir():
            if not entry.is_file() or entry.suffix.lower() not in SUBTITLE_EXTENSIONS:
                continue
            es = entry.stem.lower()
            if es == stem_lower:
                exact_candidates.append(entry)
            elif es.startswith(stem_lower + "."):
                fuzzy_candidates.append(entry)
    except OSError:
        return ""

    if exact_candidates:
        return str(exact_candidates[0])
    if fuzzy_candidates:
        for cand in fuzzy_candidates:
            if ".en." in cand.name.lower() or cand.name.lower().endswith(".en" + cand.suffix.lower()):
                return str(cand)
        return str(fuzzy_candidates[0])
    return ""


def scan_folder(folder: Path, max_files: int = 2000) -> list[dict[str, Any]]:
    """Recursively scan a folder for supported video files."""
    if not folder.is_dir():
        return []

    found: list[dict[str, Any]] = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in sorted(dirs) if not d.startswith(".")]
        for fname in sorted(files):
            if fname.startswith("."):
                continue
            fpath = Path(root) / fname
            if fpath.suffix.lower() not in VIDEO_EXTENSIONS:
                continue
            try:
                st = fpath.stat()
            except OSError:
                continue
            meta = parse_media_filename(fpath)
            sub = find_sidecar_subtitle(fpath)
            found.append(
                {
                    "file_path": str(fpath),
                    "title": meta["title"],
                    "year": meta["year"],
                    "media_type": meta["media_type"],
                    "season": meta["season"],
                    "episode": meta["episode"],
                    "size_bytes": st.st_size,
                    "mtime": st.st_mtime,
                    "subtitle_path": sub,
                }
            )
            if len(found) >= max_files:
                return found
    return found


def format_size(num_bytes: int) -> str:
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{size:.1f} TB"
