"""Configuration management for Deb Manager."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List

APP_NAME = "Deb Manager"
APP_ID = "org.local.deb_manager"
DEFAULT_PROJECTS_DIR = "/home/linux/Project"
DEFAULT_INBOX_DIR = "/home/linux/Project/_added_debs"
LEGACY_PROJECTS_DIR = "/home/linux/Projects"
LEGACY_INBOX_DIR = "/home/linux/Projects/_added_debs"

CONFIG_DIR = Path.home() / ".config" / "deb-manager"
CONFIG_FILE = CONFIG_DIR / "config.json"


@dataclass
class TrackedUrl:
    """Saved remote .deb URL for downloading and checking updates."""

    url: str
    filename: str = ""
    package: str = ""
    etag: str = ""
    last_modified: str = ""
    last_checked: str = ""

    def to_dict(self) -> Dict[str, str]:
        """Serialize tracked URL metadata to a JSON-friendly dictionary."""
        return {
            "url": self.url,
            "filename": self.filename,
            "package": self.package,
            "etag": self.etag,
            "last_modified": self.last_modified,
            "last_checked": self.last_checked,
        }


@dataclass
class AppConfig:
    """Persistent user configuration for Deb Manager."""

    watched_folders: List[str] = field(default_factory=lambda: [DEFAULT_PROJECTS_DIR])
    tracked_files: List[str] = field(default_factory=list)
    tracked_urls: List[Dict[str, str]] = field(default_factory=list)
    inbox_dir: str = DEFAULT_INBOX_DIR
    copy_dropped_to_inbox: bool = True
    show_older_versions: bool = False
    ignore_build_staging: bool = True
    elevation_mode: str = "password_prompt"

    def normalized_folders(self) -> List[Path]:
        """Return deduplicated watched folder Paths, always falling back to Project."""
        seen = set()
        result: List[Path] = []
        for raw in self.watched_folders or [DEFAULT_PROJECTS_DIR]:
            s = str(raw).strip()
            if not s:
                continue
            p = Path(s).expanduser()
            key = str(p)
            if key not in seen:
                seen.add(key)
                result.append(p)
        if not result:
            result.append(Path(DEFAULT_PROJECTS_DIR))
        return result


def ensure_dirs() -> None:
    """Ensure configuration directory exists."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)


def load_config(path: Path = CONFIG_FILE) -> AppConfig:
    """Load configuration from disk, returning sensible defaults on first run."""
    if not path.exists():
        return AppConfig()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return AppConfig()

    if not isinstance(raw, dict):
        return AppConfig()

    folders = raw.get("watched_folders")
    if not isinstance(folders, list) or not folders:
        folders = [DEFAULT_PROJECTS_DIR]
    else:
        folders = [str(f).strip() for f in folders if str(f).strip()]
        if not folders:
            folders = [DEFAULT_PROJECTS_DIR]

    # Migrate stale legacy default (/home/linux/Projects) when it does not exist
    # and the canonical /home/linux/Project directory does.
    legacy_dir = Path(LEGACY_PROJECTS_DIR)
    default_dir = Path(DEFAULT_PROJECTS_DIR)
    if not legacy_dir.exists() and default_dir.is_dir():
        migrated_folders: List[str] = []
        seen_folders = set()
        for f in folders:
            candidate = DEFAULT_PROJECTS_DIR if f.rstrip("/") == LEGACY_PROJECTS_DIR else f
            if candidate not in seen_folders:
                seen_folders.add(candidate)
                migrated_folders.append(candidate)
        folders = migrated_folders or [DEFAULT_PROJECTS_DIR]

    files = raw.get("tracked_files")
    if not isinstance(files, list):
        files = []
    else:
        files = [str(f).strip() for f in files if str(f).strip()]

    urls = raw.get("tracked_urls")
    clean_urls: List[Dict[str, str]] = []
    if isinstance(urls, list):
        for entry in urls:
            if isinstance(entry, dict) and entry.get("url"):
                clean_urls.append(
                    TrackedUrl(
                        url=str(entry["url"]).strip(),
                        filename=str(entry.get("filename", "")).strip(),
                        package=str(entry.get("package", "")).strip(),
                        etag=str(entry.get("etag", "")).strip(),
                        last_modified=str(entry.get("last_modified", "")).strip(),
                        last_checked=str(entry.get("last_checked", "")).strip(),
                    ).to_dict()
                )

    inbox = str(raw.get("inbox_dir") or DEFAULT_INBOX_DIR).strip() or DEFAULT_INBOX_DIR
    if (
        inbox.rstrip("/") == LEGACY_INBOX_DIR
        and not legacy_dir.exists()
        and default_dir.is_dir()
    ):
        inbox = DEFAULT_INBOX_DIR
    elev_mode = str(raw.get("elevation_mode") or "password_prompt").strip()
    if elev_mode not in ("password_prompt", "pkexec"):
        elev_mode = "password_prompt"

    return AppConfig(
        watched_folders=folders,
        tracked_files=files,
        tracked_urls=clean_urls,
        inbox_dir=inbox,
        copy_dropped_to_inbox=bool(raw.get("copy_dropped_to_inbox", True)),
        show_older_versions=bool(raw.get("show_older_versions", False)),
        ignore_build_staging=bool(raw.get("ignore_build_staging", True)),
        elevation_mode=elev_mode,
    )


def save_config(cfg: AppConfig, path: Path = CONFIG_FILE) -> None:
    """Persist configuration to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(cfg), indent=2) + "\n", encoding="utf-8")


def _normalized_path_key(raw: str) -> str:
    """Normalize a folder path string for consistent comparison."""
    p = Path(str(raw).strip()).expanduser()
    try:
        return str(p.resolve())
    except OSError:
        return str(p)


def remove_watched_folder(cfg: AppConfig, target: str) -> bool:
    """Remove a watched folder matching `target` by normalized path.

    Restores DEFAULT_PROJECTS_DIR if the watched list becomes empty.
    Returns True if a matching folder was removed.
    """
    target_exp = str(Path(target.strip()).expanduser())
    target_res = _normalized_path_key(target)

    remaining: List[str] = []
    removed = False
    for raw in cfg.watched_folders:
        raw_exp = str(Path(str(raw).strip()).expanduser())
        raw_res = _normalized_path_key(raw)
        if raw_exp == target_exp or raw_res == target_res:
            removed = True
            continue
        remaining.append(raw)

    if not removed:
        return False

    cfg.watched_folders = remaining if remaining else [DEFAULT_PROJECTS_DIR]
    return True
