"""Browser URL & tab resolution (Firefox jsonlz4 + places.sqlite + Chromium fallback)."""

from __future__ import annotations

import configparser
import json
import os
import shutil
import sqlite3
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from .config import is_firefox_family_app


@dataclass
class BrowserTabInfo:
    browser: str
    url: str
    domain: str
    page_title: str
    is_selected: bool = False


FIREFOX_SUFFIXES = (
    " — Mozilla Firefox",
    " - Mozilla Firefox",
    " — Firefox Developer Edition",
    " - Firefox Developer Edition",
    " — LibreWolf",
    " - LibreWolf",
    " — Waterfox",
    " - Waterfox",
    " — Floorp",
    " - Floorp",
    " — Zen Browser",
    " - Zen Browser",
)

CHROMIUM_SUFFIXES = (
    " - Google Chrome",
    " - Chromium",
    " - Brave",
    " - Microsoft Edge",
    " - Vivaldi",
    " - Opera",
)

TITLE_DOMAIN_HINTS: list[tuple[str, str]] = [
    (" - YouTube", "youtube.com"),
    (" — YouTube", "youtube.com"),
    (" | GitHub", "github.com"),
    (" · GitHub", "github.com"),
    (" - Stack Overflow", "stackoverflow.com"),
    (" - Cross Validated", "stats.stackexchange.com"),
    (" - Google Search", "google.com"),
    (" - Wikipedia", "wikipedia.org"),
    (" - Reddit", "reddit.com"),
    (" / X", "x.com"),
    (" | Kaggle", "kaggle.com"),
    (" - ChatGPT", "chatgpt.com"),
    (" - Claude", "claude.ai"),
    (" - Gemini", "gemini.google.com"),
    (" - Google Docs", "docs.google.com"),
    (" - Google Sheets", "sheets.google.com"),
    (" - Twitch", "twitch.tv"),
    (" - Overleaf", "overleaf.com"),
]


def decompress_mozlz4(data: bytes) -> bytes:
    """Decompress Mozilla's mozLz40 format (`mozLz40\\0` + uint32 LE + raw LZ4 block)."""
    if len(data) < 12 or data[:8] != b"mozLz40\x00":
        raise ValueError("Invalid mozLz40 header")
    expected_len = struct.unpack("<I", data[8:12])[0]
    src = data[12:]
    out = bytearray()
    i = 0
    n = len(src)
    while i < n:
        token = src[i]
        i += 1
        lit_len = token >> 4
        if lit_len == 15:
            while i < n:
                b = src[i]
                i += 1
                lit_len += b
                if b != 255:
                    break
        if lit_len:
            out.extend(src[i : i + lit_len])
            i += lit_len
        if i >= n:
            break
        if i + 2 > n:
            break
        offset = src[i] | (src[i + 1] << 8)
        i += 2
        if offset == 0 or offset > len(out):
            break
        match_len = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while i < n:
                b = src[i]
                i += 1
                match_len += b
                if b != 255:
                    break
        start = len(out) - offset
        for k in range(match_len):
            out.append(out[start + k])
    if expected_len and len(out) != expected_len:
        # Return what was decoded if partial; usually exact match
        return bytes(out[:expected_len]) if len(out) > expected_len else bytes(out)
    return bytes(out)


def extract_domain(url: str | None) -> str | None:
    if not url:
        return None
    u = url.strip()
    if not u:
        return None
    if u.startswith(("about:", "chrome:", "moz-extension:", "chrome-extension:", "edge:")):
        scheme = u.split(":", 1)[0]
        target = u.split(":", 1)[1].split("?")[0].split("#")[0].strip("/")
        return f"{scheme}:{target}" if target else scheme
    if u.startswith("file://"):
        return "local-file"
    try:
        parsed = urlparse(u)
        host = (parsed.hostname or "").lower()
        if not host:
            return None
        if host.startswith("www.") and len(host) > 4:
            host = host[4:]
        return host
    except Exception:
        return None


def strip_browser_suffix(window_title: str) -> str:
    t = (window_title or "").strip()
    for suf in FIREFOX_SUFFIXES + CHROMIUM_SUFFIXES:
        if t.endswith(suf):
            return t[: -len(suf)].strip()
    return t


def _normalize_title(t: str) -> str:
    return " ".join((t or "").strip().lower().split())


class BrowserTracker:
    """Resolves active browser window titles to exact URLs/domains & tracks open tabs."""

    def __init__(self) -> None:
        self._ff_cache_mtime: dict[Path, float] = {}
        self._ff_cache_tabs: dict[Path, list[BrowserTabInfo]] = {}
        self._places_cache: dict[str, tuple[str, str]] = {}  # norm_title -> (url, raw_title)

    def _find_firefox_profile_dirs(self) -> list[tuple[str, Path]]:
        """Discover Firefox, LibreWolf, Waterfox, Floorp, and Zen profile directories."""
        bases: list[tuple[str, Path]] = [
            ("firefox", Path.home() / ".mozilla" / "firefox"),
            ("firefox", Path.home() / "snap" / "firefox" / "common" / ".mozilla" / "firefox"),
            ("firefox", Path.home() / ".var" / "app" / "org.mozilla.firefox" / ".mozilla" / "firefox"),
            ("librewolf", Path.home() / ".librewolf"),
            ("librewolf", Path.home() / ".var" / "app" / "io.gitlab.librewolf-community" / ".librewolf"),
            ("waterfox", Path.home() / ".waterfox"),
            ("floorp", Path.home() / ".floorp"),
            ("floorp", Path.home() / ".var" / "app" / "one.ablaze.floorp" / ".floorp"),
            ("zen", Path.home() / ".zen"),
            ("zen", Path.home() / ".var" / "app" / "io.github.zen_browser.zen" / ".zen"),
        ]
        profiles: list[tuple[str, Path]] = []
        seen: set[Path] = set()
        for browser_name, base in bases:
            if not base.exists():
                continue
            ini = base / "profiles.ini"
            if ini.exists():
                cp = configparser.ConfigParser()
                try:
                    cp.read(ini, encoding="utf-8")
                    for sec in cp.sections():
                        if sec.startswith("Profile") and cp.has_option(sec, "Path"):
                            raw_p = cp.get(sec, "Path")
                            is_rel = cp.getboolean(sec, "IsRelative", fallback=True)
                            p = (base / raw_p) if is_rel else Path(raw_p)
                            if p.is_dir() and p not in seen:
                                seen.add(p)
                                profiles.append((browser_name, p))
                except Exception:
                    pass
            for child in base.iterdir():
                if child.is_dir() and (
                    (child / "sessionstore-backups" / "recovery.jsonlz4").exists()
                    or (child / "places.sqlite").exists()
                ):
                    if child not in seen:
                        seen.add(child)
                        profiles.append((browser_name, child))
        return profiles

    def _load_firefox_recovery(self, recovery_path: Path, browser_name: str = "firefox") -> list[BrowserTabInfo]:
        try:
            st = recovery_path.stat()
        except OSError:
            return []
        mtime = st.st_mtime
        if self._ff_cache_mtime.get(recovery_path) == mtime:
            return self._ff_cache_tabs.get(recovery_path, [])

        try:
            raw = decompress_mozlz4(recovery_path.read_bytes())
            doc = json.loads(raw.decode("utf-8", errors="replace"))
        except Exception:
            return self._ff_cache_tabs.get(recovery_path, [])

        tabs_out: list[BrowserTabInfo] = []
        for win in doc.get("windows", []):
            sel_idx = int(win.get("selected", 1))
            for idx, tab in enumerate(win.get("tabs", []), start=1):
                entries = tab.get("entries", [])
                if not entries:
                    continue
                ent_idx = int(tab.get("index", len(entries)))
                ent_idx = max(1, min(ent_idx, len(entries)))
                ent = entries[ent_idx - 1]
                url = str(ent.get("url") or "")
                title = str(ent.get("title") or "")
                dom = extract_domain(url)
                if not dom:
                    continue
                tabs_out.append(
                    BrowserTabInfo(
                        browser=browser_name,
                        url=url,
                        domain=dom,
                        page_title=title,
                        is_selected=(idx == sel_idx),
                    )
                )

        self._ff_cache_mtime[recovery_path] = mtime
        self._ff_cache_tabs[recovery_path] = tabs_out
        return tabs_out

    def get_open_firefox_tabs(self) -> list[BrowserTabInfo]:
        tabs: list[BrowserTabInfo] = []
        for browser_name, prof in self._find_firefox_profile_dirs():
            rec = prof / "sessionstore-backups" / "recovery.jsonlz4"
            if rec.exists():
                tabs.extend(self._load_firefox_recovery(rec, browser_name=browser_name))
        return tabs

    def _query_firefox_places_by_title(self, page_title: str) -> tuple[str, str] | None:
        norm = _normalize_title(page_title)
        if not norm:
            return None
        for _, prof in self._find_firefox_profile_dirs():
            places = prof / "places.sqlite"
            if not places.exists():
                continue
            # Query immutable read-only first; if locked or stale, copy to temp file
            for attempt in range(2):
                tmp_path: Path | None = None
                try:
                    if attempt == 0:
                        conn = sqlite3.connect(f"file:{places}?mode=ro&nolock=1", uri=True, timeout=0.5)
                    else:
                        fd, tmp_name = tempfile.mkstemp(prefix="timestats_places_", suffix=".sqlite")
                        os.close(fd)
                        tmp_path = Path(tmp_name)
                        shutil.copy2(places, tmp_path)
                        conn = sqlite3.connect(str(tmp_path), timeout=0.5)
                    try:
                        cur = conn.execute(
                            "SELECT url, title FROM moz_places "
                            "WHERE title IS NOT NULL AND LOWER(TRIM(title)) = ? "
                            "ORDER BY COALESCE(last_visit_date, 0) DESC LIMIT 1",
                            (norm,),
                        )
                        row = cur.fetchone()
                        if row and row[0]:
                            return str(row[0]), str(row[1] or page_title)
                        # Fallback prefix match for truncated titles
                        if len(norm) >= 12:
                            cur = conn.execute(
                                "SELECT url, title FROM moz_places "
                                "WHERE title IS NOT NULL AND LOWER(title) LIKE ? "
                                "ORDER BY COALESCE(last_visit_date, 0) DESC LIMIT 1",
                                (f"{norm[:40]}%",),
                            )
                            row = cur.fetchone()
                            if row and row[0]:
                                return str(row[0]), str(row[1] or page_title)
                    finally:
                        conn.close()
                    break
                except Exception:
                    continue
                finally:
                    if tmp_path and tmp_path.exists():
                        tmp_path.unlink(missing_ok=True)
        return None

    def _find_chromium_history_files(self) -> list[Path]:
        """Discover History SQLite files across Default and all 'Profile *' directories."""
        cfg = Path.home() / ".config"
        bases = [
            cfg / "google-chrome",
            cfg / "chromium",
            cfg / "BraveSoftware" / "Brave-Browser",
            cfg / "microsoft-edge",
            cfg / "vivaldi",
            cfg / "opera",
        ]
        hist_files: list[Path] = []
        for base in bases:
            if not base.is_dir():
                continue
            candidates = [base / "Default" / "History", base / "History"]
            candidates.extend(sorted(base.glob("Profile */History")))
            for h in candidates:
                if h.is_file() and h not in hist_files:
                    hist_files.append(h)
        return hist_files

    def _query_chromium_history_by_title(self, page_title: str) -> tuple[str, str] | None:
        norm = _normalize_title(page_title)
        if not norm:
            return None
        for hist in self._find_chromium_history_files():
            if not hist.exists():
                continue
            tmp_path: Path | None = None
            try:
                fd, tmp_name = tempfile.mkstemp(prefix="timestats_chrom_", suffix=".sqlite")
                os.close(fd)
                tmp_path = Path(tmp_name)
                shutil.copy2(hist, tmp_path)
                conn = sqlite3.connect(str(tmp_path), timeout=0.5)
                try:
                    cur = conn.execute(
                        "SELECT url, title FROM urls "
                        "WHERE title IS NOT NULL AND LOWER(TRIM(title)) = ? "
                        "ORDER BY last_visit_time DESC LIMIT 1",
                        (norm,),
                    )
                    row = cur.fetchone()
                    if row and row[0]:
                        return str(row[0]), str(row[1] or page_title)
                finally:
                    conn.close()
            except Exception:
                continue
            finally:
                if tmp_path and tmp_path.exists():
                    tmp_path.unlink(missing_ok=True)
        return None

    def resolve_active_browser_page(
        self, app_name: str, window_title: str
    ) -> tuple[str | None, str | None, str]:
        """Return (site_domain, site_url, clean_page_title) for a browser window."""
        clean_title = strip_browser_suffix(window_title)
        norm_title = _normalize_title(clean_title)

        if not norm_title or norm_title in ("mozilla firefox", "new tab", "home", "start page"):
            return ("about:newtab" if "new tab" in norm_title else None), None, clean_title

        is_ff_family = is_firefox_family_app(app_name)

        if is_ff_family:
            tabs = self.get_open_firefox_tabs()
            # 1. Exact title match among selected tabs first, then all tabs
            for selected_only in (True, False):
                for tab in tabs:
                    if selected_only and not tab.is_selected:
                        continue
                    if _normalize_title(tab.page_title) == norm_title:
                        return tab.domain, tab.url, clean_title

            # 2. Substring/prefix match if title was truncated or decorated (e.g., "(2) YouTube")
            stripped_notif = norm_title.lstrip("0123456789() ").strip()
            for tab in tabs:
                t_norm = _normalize_title(tab.page_title)
                if t_norm and (
                    t_norm == stripped_notif
                    or (len(norm_title) >= 12 and (norm_title in t_norm or t_norm in norm_title))
                ):
                    return tab.domain, tab.url, clean_title

            # 3. Live places.sqlite lookup (catches newly navigated pages before 15s recovery flush)
            places_hit = self._query_firefox_places_by_title(clean_title)
            if places_hit:
                url, _ = places_hit
                dom = extract_domain(url)
                if dom:
                    return dom, url, clean_title

            # 4. If Firefox only has 1 selected tab and window title is non-empty, avoid false mismatch
            selected_tabs = [t for t in tabs if t.is_selected]
            if len(selected_tabs) == 1 and not selected_tabs[0].page_title:
                return selected_tabs[0].domain, selected_tabs[0].url, clean_title
        else:
            # Chromium / Chrome / Brave
            chrom_hit = self._query_chromium_history_by_title(clean_title)
            if chrom_hit:
                url, _ = chrom_hit
                dom = extract_domain(url)
                if dom:
                    return dom, url, clean_title

        # 5. Window title domain hints fallback
        for suffix, dom in TITLE_DOMAIN_HINTS:
            if suffix.lower() in clean_title.lower():
                return dom, None, clean_title

        # Check if clean_title itself contains a domain like "example.com"
        for token in clean_title.replace("—", " ").replace("|", " ").split():
            if "." in token and not token.startswith(".") and not token.endswith("."):
                cand = token.strip("()[]{}<>.,:;\"'").lower()
                if 3 <= len(cand) <= 64 and all(c.isalnum() or c in ".-" for c in cand):
                    tld = cand.rsplit(".", 1)[-1]
                    if tld in {"com", "org", "edu", "gov", "net", "io", "ai", "dev", "co", "uk"}:
                        if cand.startswith("www."):
                            cand = cand[4:]
                        return cand, None, clean_title

        return None, None, clean_title
