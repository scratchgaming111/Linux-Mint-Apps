"""Configuration defaults and path resolution for TimeStats."""

from __future__ import annotations

import os
from pathlib import Path

APP_ID = "timestats"
APP_NAME = "TimeStats"
APP_VERSION = "1.1.0"

DEFAULT_POLL_INTERVAL_SEC = 1.0
DEFAULT_IDLE_THRESHOLD_SEC = 120.0
DEFAULT_FLUSH_INTERVAL_SEC = 5.0
DEFAULT_GAP_SPLIT_SEC = 10.0  # Split session if system slept / daemon paused > 10s

DEFAULT_CATEGORIES = [
    "Academic & Stats",
    "Coding & Dev",
    "Research & Docs",
    "Productivity",
    "Communication",
    "Media & Video",
    "Social & Forums",
    "System & Utilities",
    "Other",
]

# Ordered by priority (lower number = higher priority)
DEFAULT_CATEGORY_RULES: list[tuple[int, str, str, str]] = [
    # Academic & Stats
    (10, "app", "rstudio", "Academic & Stats"),
    (10, "app", "jupyter", "Academic & Stats"),
    (10, "app", "zotero", "Academic & Stats"),
    (10, "app", "stata", "Academic & Stats"),
    (10, "app", "spss", "Academic & Stats"),
    (10, "app", "matlab", "Academic & Stats"),
    (10, "app", "octave", "Academic & Stats"),
    (15, "domain", "r-project.org", "Academic & Stats"),
    (15, "domain", "cran.r-project", "Academic & Stats"),
    (15, "domain", "tidyverse.org", "Academic & Stats"),
    (15, "domain", "posit.co", "Academic & Stats"),
    (15, "domain", "stats.stackexchange.com", "Academic & Stats"),
    (15, "domain", "crossvalidated", "Academic & Stats"),
    (15, "domain", "arxiv.org", "Academic & Stats"),
    (15, "domain", "scholar.google", "Academic & Stats"),
    (15, "domain", "jstor.org", "Academic & Stats"),
    (15, "domain", "kaggle.com", "Academic & Stats"),
    (15, "domain", "desmos.com", "Academic & Stats"),
    (15, "domain", "wolframalpha.com", "Academic & Stats"),
    (15, "domain", "overleaf.com", "Academic & Stats"),
    (15, "domain", "canvas", "Academic & Stats"),
    (15, "domain", "blackboard", "Academic & Stats"),
    (15, "domain", "coursera.org", "Academic & Stats"),
    (15, "domain", "edx.org", "Academic & Stats"),
    (15, "domain", "khanacademy.org", "Academic & Stats"),
    (15, "domain", "wikipedia.org", "Research & Docs"),
    # Coding & Dev
    (20, "app", "code", "Coding & Dev"),
    (20, "app", "vscodium", "Coding & Dev"),
    (20, "app", "pycharm", "Coding & Dev"),
    (20, "app", "jetbrains", "Coding & Dev"),
    (20, "app", "neovim", "Coding & Dev"),
    (20, "app", "nvim", "Coding & Dev"),
    (20, "app", "sublime", "Coding & Dev"),
    (20, "app", "gnome-terminal", "Coding & Dev"),
    (20, "app", "konsole", "Coding & Dev"),
    (20, "app", "alacritty", "Coding & Dev"),
    (20, "app", "kitty", "Coding & Dev"),
    (20, "app", "wezterm", "Coding & Dev"),
    (20, "app", "terminator", "Coding & Dev"),
    (20, "app", "tilix", "Coding & Dev"),
    (20, "app", "xterm", "Coding & Dev"),
    (22, "domain", "github.com", "Coding & Dev"),
    (22, "domain", "gitlab.com", "Coding & Dev"),
    (22, "domain", "stackoverflow.com", "Coding & Dev"),
    (22, "domain", "docs.python.org", "Coding & Dev"),
    (22, "domain", "scipy.org", "Academic & Stats"),
    (22, "domain", "numpy.org", "Academic & Stats"),
    (22, "domain", "pandas.pydata.org", "Academic & Stats"),
    (22, "domain", "scikit-learn.org", "Academic & Stats"),
    (22, "domain", "pytorch.org", "Academic & Stats"),
    (22, "domain", "huggingface.co", "Academic & Stats"),
    (25, "domain", "readthedocs", "Research & Docs"),
    (25, "domain", "developer.mozilla.org", "Research & Docs"),
    (25, "domain", "claude.ai", "Research & Docs"),
    (25, "domain", "chatgpt.com", "Research & Docs"),
    (25, "domain", "gemini.google.com", "Research & Docs"),
    (25, "domain", "perplexity.ai", "Research & Docs"),
    # Media & Video
    (30, "domain", "youtube.com", "Media & Video"),
    (30, "domain", "youtu.be", "Media & Video"),
    (30, "domain", "twitch.tv", "Media & Video"),
    (30, "domain", "netflix.com", "Media & Video"),
    (30, "domain", "spotify.com", "Media & Video"),
    (30, "app", "vlc", "Media & Video"),
    (30, "app", "mpv", "Media & Video"),
    (30, "app", "spotify", "Media & Video"),
    # Social & Forums
    (35, "domain", "reddit.com", "Social & Forums"),
    (35, "domain", "x.com", "Social & Forums"),
    (35, "domain", "twitter.com", "Social & Forums"),
    (35, "domain", "instagram.com", "Social & Forums"),
    (35, "domain", "tiktok.com", "Social & Forums"),
    (35, "domain", "news.ycombinator.com", "Social & Forums"),
    # Communication
    (40, "domain", "mail.google.com", "Communication"),
    (40, "domain", "outlook", "Communication"),
    (40, "domain", "discord.com", "Communication"),
    (40, "domain", "slack.com", "Communication"),
    (40, "app", "discord", "Communication"),
    (40, "app", "slack", "Communication"),
    (40, "app", "thunderbird", "Communication"),
    (40, "app", "telegram", "Communication"),
    (40, "app", "signal", "Communication"),
    (40, "app", "zoom", "Communication"),
    # Productivity
    (45, "app", "libreoffice", "Productivity"),
    (45, "app", "evince", "Productivity"),
    (45, "app", "okular", "Productivity"),
    (45, "app", "obsidian", "Productivity"),
    (45, "app", "notion", "Productivity"),
    (45, "domain", "docs.google.com", "Productivity"),
    (45, "domain", "sheets.google.com", "Productivity"),
    (45, "domain", "drive.google.com", "Productivity"),
    (45, "domain", "notion.so", "Productivity"),
    # System & Utilities
    (50, "app", "nemo", "System & Utilities"),
    (50, "app", "nautilus", "System & Utilities"),
    (50, "app", "thunar", "System & Utilities"),
    (50, "app", "gnome-system-monitor", "System & Utilities"),
    (50, "app", "cinnamon-settings", "System & Utilities"),
    (50, "app", "deb-manager", "System & Utilities"),
    (50, "app", "timestats", "System & Utilities"),
    (50, "app", "chronostat", "System & Utilities"),
]

FIREFOX_FAMILY_KEYWORDS = (
    "firefox",
    "librewolf",
    "waterfox",
    "floorp",
    "zen",
)

ALL_BROWSER_KEYWORDS = FIREFOX_FAMILY_KEYWORDS + (
    "chrome",
    "chromium",
    "brave",
    "vivaldi",
    "edge",
    "opera",
)

BROWSER_APP_NAMES = {
    "firefox",
    "firefox-esr",
    "firefox-developer-edition",
    "librewolf",
    "waterfox",
    "floorp",
    "zen",
    "google-chrome",
    "chromium",
    "chromium-browser",
    "brave-browser",
    "microsoft-edge",
    "vivaldi-stable",
    "opera",
}

APP_DISPLAY_OVERRIDES = {
    "firefox": "Firefox",
    "firefox-esr": "Firefox ESR",
    "librewolf": "LibreWolf",
    "waterfox": "Waterfox",
    "floorp": "Floorp",
    "zen": "Zen Browser",
    "google-chrome": "Google Chrome",
    "chromium": "Chromium",
    "chromium-browser": "Chromium",
    "brave-browser": "Brave",
    "code": "VS Code",
    "vscodium": "VSCodium",
    "gnome-terminal": "Terminal",
    "gnome-terminal-server": "Terminal",
    "kitty": "Kitty",
    "alacritty": "Alacritty",
    "nemo": "Nemo Files",
    "nautilus": "Files",
    "timestats": "TimeStats",
    "chronostat": "TimeStats",
    "rstudio": "RStudio",
    "libreoffice-calc": "LibreOffice Calc",
    "libreoffice-writer": "LibreOffice Writer",
    "soffice.bin": "LibreOffice",
}


def get_data_dir() -> Path:
    env_dir = os.environ.get("TIMESTATS_DATA_DIR") or os.environ.get("CHRONOSTAT_DATA_DIR")
    if env_dir:
        p = Path(env_dir).expanduser()
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"
        p = base / APP_ID
    p.mkdir(parents=True, exist_ok=True)
    return p


def migrate_legacy_db_if_needed(target_db: Path) -> None:
    """Safely migrate legacy ~/.local/share/chronostat/chronostat.db on first run."""
    if target_db.exists():
        return
    if os.environ.get("TIMESTATS_DATA_DIR") or os.environ.get("CHRONOSTAT_DATA_DIR"):
        return
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"
    legacy_db = base / "chronostat" / "chronostat.db"
    if not legacy_db.exists():
        return
    try:
        import sqlite3

        target_db.parent.mkdir(parents=True, exist_ok=True)
        src = sqlite3.connect(f"file:{legacy_db}?mode=ro", uri=True, timeout=5.0)
        dst = sqlite3.connect(str(target_db), timeout=5.0)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    except Exception:
        pass


def get_db_path() -> Path:
    db_path = get_data_dir() / "timestats.db"
    migrate_legacy_db_if_needed(db_path)
    return db_path


def get_lock_path() -> Path:
    return get_data_dir() / "daemon.lock"


def get_log_path() -> Path:
    return get_data_dir() / "daemon.log"


def normalize_app_name(raw_wm_class: str | None, proc_name: str | None = None) -> str:
    candidate = (raw_wm_class or proc_name or "unknown").strip().lower()
    # Clean common suffixes or desktop wrappers
    if "." in candidate and candidate.startswith(("org.", "com.", "io.", "net.")):
        candidate = candidate.split(".")[-1]
    if candidate in ("navigator", "firefox_firefox"):
        candidate = "firefox"
    if candidate in ("gnome-terminal-server",):
        candidate = "gnome-terminal"
    return candidate or "unknown"


def friendly_app_name(app_name: str) -> str:
    if app_name in APP_DISPLAY_OVERRIDES:
        return APP_DISPLAY_OVERRIDES[app_name]
    return app_name.replace("-", " ").replace("_", " ").title()


def is_browser_app(app_name: str | None) -> bool:
    """Return True if normalized app_name belongs to a known web browser."""
    name = (app_name or "").strip().lower()
    if not name:
        return False
    return name in BROWSER_APP_NAMES or any(k in name for k in ALL_BROWSER_KEYWORDS)


def is_firefox_family_app(app_name: str | None) -> bool:
    """Return True if app_name belongs to Firefox or a Gecko fork (LibreWolf/Waterfox/Floorp/Zen)."""
    name = (app_name or "").strip().lower()
    return any(k in name for k in FIREFOX_FAMILY_KEYWORDS)
