"""SQLite persistence layer with WAL concurrency for TimeStats."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from .config import (
    DEFAULT_CATEGORY_RULES,
    DEFAULT_GAP_SPLIT_SEC,
    DEFAULT_IDLE_THRESHOLD_SEC,
    DEFAULT_POLL_INTERVAL_SEC,
    get_db_path,
    is_browser_app,
)

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS focus_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    start_ts REAL NOT NULL,
    end_ts REAL NOT NULL,
    duration_sec REAL NOT NULL,
    active_sec REAL NOT NULL,
    idle_sec REAL NOT NULL,
    app_name TEXT NOT NULL,
    app_display TEXT NOT NULL,
    window_title TEXT NOT NULL,
    is_browser INTEGER NOT NULL DEFAULT 0,
    site_domain TEXT,
    site_url TEXT,
    page_title TEXT,
    category TEXT NOT NULL DEFAULT 'Other',
    was_idle INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_focus_start_end ON focus_sessions(start_ts, end_ts);
CREATE INDEX IF NOT EXISTS idx_focus_app ON focus_sessions(app_name);
CREATE INDEX IF NOT EXISTS idx_focus_domain ON focus_sessions(site_domain);
CREATE INDEX IF NOT EXISTS idx_focus_cat ON focus_sessions(category);

CREATE TABLE IF NOT EXISTS app_open_intervals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_name TEXT NOT NULL,
    app_display TEXT NOT NULL,
    start_ts REAL NOT NULL,
    end_ts REAL NOT NULL,
    duration_sec REAL NOT NULL,
    max_windows INTEGER NOT NULL DEFAULT 1,
    category TEXT NOT NULL DEFAULT 'Other',
    is_open INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_app_open_ts ON app_open_intervals(start_ts, end_ts);
CREATE INDEX IF NOT EXISTS idx_app_open_name ON app_open_intervals(app_name);
CREATE INDEX IF NOT EXISTS idx_app_open_flag ON app_open_intervals(is_open);

CREATE TABLE IF NOT EXISTS site_open_intervals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site_domain TEXT NOT NULL,
    site_url TEXT,
    page_title TEXT,
    browser TEXT NOT NULL DEFAULT 'firefox',
    start_ts REAL NOT NULL,
    end_ts REAL NOT NULL,
    duration_sec REAL NOT NULL,
    is_open INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_site_open_ts ON site_open_intervals(start_ts, end_ts);
CREATE INDEX IF NOT EXISTS idx_site_open_domain ON site_open_intervals(site_domain);
CREATE INDEX IF NOT EXISTS idx_site_open_flag ON site_open_intervals(is_open);

CREATE TABLE IF NOT EXISTS category_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    priority INTEGER NOT NULL DEFAULT 100,
    match_field TEXT NOT NULL,
    pattern TEXT NOT NULL,
    category TEXT NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daemon_heartbeat (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    pid INTEGER,
    started_ts REAL,
    last_beat_ts REAL,
    status TEXT,
    current_app TEXT,
    current_domain TEXT,
    current_title TEXT
);

CREATE TABLE IF NOT EXISTS category_goals (
    category TEXT PRIMARY KEY,
    goal_type TEXT NOT NULL CHECK(goal_type IN ('min', 'max')),
    target_minutes REAL NOT NULL
);
"""

DEFAULT_SETTINGS = {
    "poll_interval_sec": str(DEFAULT_POLL_INTERVAL_SEC),
    "idle_threshold_sec": str(DEFAULT_IDLE_THRESHOLD_SEC),
    "gap_split_sec": str(DEFAULT_GAP_SPLIT_SEC),
    "deduct_idle_threshold": "true",
    "tracking_paused": "false",
    "track_open_windows": "true",
    "track_browser_urls": "true",
    "track_open_tabs": "true",
    "ignored_apps": json.dumps([]),
    "ignored_domains": json.dumps([]),
    "autorun_desired": "true",
}


@dataclass
class CategoryRule:
    id: int
    priority: int
    match_field: str
    pattern: str
    category: str
    is_default: bool


@dataclass
class CategoryGoal:
    category: str
    goal_type: str  # 'min' or 'max'
    target_minutes: float


class Database:
    """Thread-safe SQLite helper for TimeStats daemon and UI."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else get_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def connect(self, read_only: bool = False) -> Iterator[sqlite3.Connection]:
        if read_only and self.db_path.exists():
            uri = f"file:{self.db_path}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=10.0)
        else:
            conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000;")
        try:
            yield conn
            if not read_only:
                conn.commit()
        except Exception:
            if not read_only:
                conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            for k, v in DEFAULT_SETTINGS.items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                    (k, v),
                )
            cur = conn.execute("SELECT COUNT(*) FROM category_rules")
            if cur.fetchone()[0] == 0:
                conn.executemany(
                    "INSERT INTO category_rules (priority, match_field, pattern, category, is_default) "
                    "VALUES (?, ?, ?, ?, 1)",
                    DEFAULT_CATEGORY_RULES,
                )

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    def get_settings(self) -> dict[str, str]:
        with self.connect(read_only=True) as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        out = dict(DEFAULT_SETTINGS)
        for r in rows:
            out[r["key"]] = r["value"]
        return out

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self.connect(read_only=True) as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is not None:
            return str(row["value"])
        return DEFAULT_SETTINGS.get(key, default)

    def set_setting(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    # ------------------------------------------------------------------
    # Category Rules
    # ------------------------------------------------------------------
    def get_category_rules(self) -> list[CategoryRule]:
        with self.connect(read_only=True) as conn:
            rows = conn.execute(
                "SELECT id, priority, match_field, pattern, category, is_default "
                "FROM category_rules ORDER BY priority ASC, id ASC"
            ).fetchall()
        return [
            CategoryRule(
                id=int(r["id"]),
                priority=int(r["priority"]),
                match_field=str(r["match_field"]),
                pattern=str(r["pattern"]),
                category=str(r["category"]),
                is_default=bool(r["is_default"]),
            )
            for r in rows
        ]

    def add_category_rule(self, priority: int, match_field: str, pattern: str, category: str) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO category_rules (priority, match_field, pattern, category, is_default) "
                "VALUES (?, ?, ?, ?, 0)",
                (priority, match_field, pattern, category),
            )
            return int(cur.lastrowid)

    def delete_category_rule(self, rule_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM category_rules WHERE id = ?", (rule_id,))

    @staticmethod
    def match_category(
        rules: list[CategoryRule],
        app_name: str,
        site_domain: str | None,
        window_title: str,
    ) -> str:
        app_l = (app_name or "").lower()
        dom_l = (site_domain or "").lower()
        title_l = (window_title or "").lower()
        for rule in rules:
            target = ""
            if rule.match_field == "domain":
                target = dom_l
            elif rule.match_field == "app":
                target = app_l
            elif rule.match_field == "title":
                target = title_l
            if not target:
                continue
            pat = rule.pattern.strip()
            if pat.startswith("re:"):
                try:
                    if re.search(pat[3:], target, re.IGNORECASE):
                        return rule.category
                except re.error:
                    continue
            else:
                if pat.lower() in target:
                    return rule.category
        return "Research & Docs" if dom_l else "Other"

    def recategorize_all(self) -> int:
        rules = self.get_category_rules()
        updated = 0
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id, app_name, site_domain, window_title, category FROM focus_sessions"
            ).fetchall()
            updates: list[tuple[str, int]] = []
            for r in rows:
                new_cat = self.match_category(rules, r["app_name"], r["site_domain"], r["window_title"])
                if new_cat != r["category"]:
                    updates.append((new_cat, int(r["id"])))
            if updates:
                conn.executemany("UPDATE focus_sessions SET category = ? WHERE id = ?", updates)
                updated += len(updates)

            app_rows = conn.execute("SELECT id, app_name, category FROM app_open_intervals").fetchall()
            app_updates: list[tuple[str, int]] = []
            for r in app_rows:
                new_cat = self.match_category(rules, r["app_name"], None, "")
                if new_cat != r["category"]:
                    app_updates.append((new_cat, int(r["id"])))
            if app_updates:
                conn.executemany("UPDATE app_open_intervals SET category = ? WHERE id = ?", app_updates)
        return updated

    # ------------------------------------------------------------------
    # Daemon Write Operations
    # ------------------------------------------------------------------
    def close_stale_open_intervals(self, fallback_ts: float | None = None) -> None:
        now = fallback_ts or time.time()
        with self.connect() as conn:
            beat = conn.execute("SELECT last_beat_ts FROM daemon_heartbeat WHERE id = 1").fetchone()
            close_ts = float(beat["last_beat_ts"]) if beat and beat["last_beat_ts"] else now
            conn.execute(
                "UPDATE app_open_intervals "
                "SET is_open = 0, "
                "    end_ts = CASE WHEN end_ts > start_ts THEN end_ts ELSE ? END, "
                "    duration_sec = MAX(0.0, (CASE WHEN end_ts > start_ts THEN end_ts ELSE ? END) - start_ts) "
                "WHERE is_open = 1",
                (close_ts, close_ts),
            )
            conn.execute(
                "UPDATE site_open_intervals "
                "SET is_open = 0, "
                "    end_ts = CASE WHEN end_ts > start_ts THEN end_ts ELSE ? END, "
                "    duration_sec = MAX(0.0, (CASE WHEN end_ts > start_ts THEN end_ts ELSE ? END) - start_ts) "
                "WHERE is_open = 1",
                (close_ts, close_ts),
            )

    def insert_focus_session(
        self,
        *,
        start_ts: float,
        end_ts: float,
        active_sec: float,
        idle_sec: float,
        app_name: str,
        app_display: str,
        window_title: str,
        is_browser: bool,
        site_domain: str | None,
        site_url: str | None,
        page_title: str | None,
        category: str,
        was_idle: bool = False,
    ) -> int:
        dur = max(0.0, end_ts - start_ts)
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO focus_sessions (
                    start_ts, end_ts, duration_sec, active_sec, idle_sec,
                    app_name, app_display, window_title, is_browser,
                    site_domain, site_url, page_title, category, was_idle
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    start_ts,
                    end_ts,
                    dur,
                    min(dur, max(0.0, active_sec)),
                    min(dur, max(0.0, idle_sec)),
                    app_name,
                    app_display,
                    window_title,
                    1 if is_browser else 0,
                    site_domain,
                    site_url,
                    page_title,
                    category,
                    1 if was_idle else 0,
                ),
            )
            return int(cur.lastrowid)

    def update_focus_session(
        self,
        session_id: int,
        *,
        end_ts: float,
        active_sec: float,
        idle_sec: float,
        site_domain: str | None = None,
        site_url: str | None = None,
        page_title: str | None = None,
        category: str | None = None,
    ) -> None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT start_ts, site_domain, site_url, page_title, category FROM focus_sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
            if not row:
                return
            dur = max(0.0, end_ts - float(row["start_ts"]))
            new_dom = site_domain if site_domain is not None else row["site_domain"]
            new_url = site_url if site_url is not None else row["site_url"]
            new_pt = page_title if page_title is not None else row["page_title"]
            new_cat = category if category is not None else row["category"]
            conn.execute(
                """
                UPDATE focus_sessions
                SET end_ts = ?, duration_sec = ?, active_sec = ?, idle_sec = ?,
                    site_domain = ?, site_url = ?, page_title = ?, category = ?
                WHERE id = ?
                """,
                (
                    end_ts,
                    dur,
                    min(dur, max(0.0, active_sec)),
                    min(dur, max(0.0, idle_sec)),
                    new_dom,
                    new_url,
                    new_pt,
                    new_cat,
                    session_id,
                ),
            )

    def open_app_interval(
        self, *, app_name: str, app_display: str, start_ts: float, max_windows: int, category: str
    ) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO app_open_intervals (
                    app_name, app_display, start_ts, end_ts, duration_sec, max_windows, category, is_open
                ) VALUES (?, ?, ?, ?, 0.0, ?, ?, 1)
                """,
                (app_name, app_display, start_ts, start_ts, max_windows, category),
            )
            return int(cur.lastrowid)

    def touch_app_interval(self, interval_id: int, end_ts: float, win_count: int, close: bool = False) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE app_open_intervals
                SET end_ts = ?,
                    duration_sec = MAX(0.0, ? - start_ts),
                    max_windows = MAX(max_windows, ?),
                    is_open = ?
                WHERE id = ?
                """,
                (end_ts, end_ts, win_count, 0 if close else 1, interval_id),
            )

    def open_site_interval(
        self, *, site_domain: str, site_url: str | None, page_title: str | None, browser: str, start_ts: float
    ) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO site_open_intervals (
                    site_domain, site_url, page_title, browser, start_ts, end_ts, duration_sec, is_open
                ) VALUES (?, ?, ?, ?, ?, ?, 0.0, 1)
                """,
                (site_domain, site_url, page_title, browser, start_ts, start_ts),
            )
            return int(cur.lastrowid)

    def touch_site_interval(self, interval_id: int, end_ts: float, close: bool = False) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE site_open_intervals
                SET end_ts = ?,
                    duration_sec = MAX(0.0, ? - start_ts),
                    is_open = ?
                WHERE id = ?
                """,
                (end_ts, end_ts, 0 if close else 1, interval_id),
            )

    def update_heartbeat(
        self,
        *,
        pid: int,
        started_ts: float,
        last_beat_ts: float,
        status: str,
        current_app: str | None = None,
        current_domain: str | None = None,
        current_title: str | None = None,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO daemon_heartbeat (
                    id, pid, started_ts, last_beat_ts, status, current_app, current_domain, current_title
                ) VALUES (1, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    pid = excluded.pid,
                    started_ts = excluded.started_ts,
                    last_beat_ts = excluded.last_beat_ts,
                    status = excluded.status,
                    current_app = excluded.current_app,
                    current_domain = excluded.current_domain,
                    current_title = excluded.current_title
                """,
                (pid, started_ts, last_beat_ts, status, current_app, current_domain, current_title),
            )

    # ------------------------------------------------------------------
    # Read / Query Operations for Analytics & UI
    # ------------------------------------------------------------------
    def get_heartbeat(self) -> dict[str, Any] | None:
        if not self.db_path.exists():
            return None
        with self.connect(read_only=True) as conn:
            row = conn.execute("SELECT * FROM daemon_heartbeat WHERE id = 1").fetchone()
        return dict(row) if row else None

    def query_focus_sessions(
        self,
        *,
        start_ts: float | None = None,
        end_ts: float | None = None,
        only_browsers: bool | None = None,
        exclude_idle: bool = True,
        app_filter: str | None = None,
        domain_filter: str | None = None,
        category_filter: str | None = None,
        search_text: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        params: list[Any] = []
        if start_ts is not None:
            clauses.append("end_ts >= ?")
            params.append(start_ts)
        if end_ts is not None:
            clauses.append("start_ts <= ?")
            params.append(end_ts)
        if exclude_idle:
            clauses.append("was_idle = 0")
            clauses.append("active_sec > 0.0")
        if only_browsers is True:
            clauses.append("is_browser = 1")
        elif only_browsers is False:
            clauses.append("is_browser = 0")
        if app_filter:
            clauses.append("app_name = ?")
            params.append(app_filter)
        if domain_filter:
            clauses.append("site_domain = ?")
            params.append(domain_filter)
        if category_filter:
            clauses.append("category = ?")
            params.append(category_filter)
        if search_text:
            like = f"%{search_text.lower()}%"
            clauses.append(
                "(LOWER(app_name) LIKE ? OR LOWER(app_display) LIKE ? "
                "OR LOWER(COALESCE(site_domain, '')) LIKE ? "
                "OR LOWER(COALESCE(window_title, '')) LIKE ? "
                "OR LOWER(COALESCE(site_url, '')) LIKE ?)"
            )
            params.extend([like, like, like, like, like])

        sql = f"""
            SELECT id, start_ts, end_ts, duration_sec, active_sec, idle_sec,
                   app_name, app_display, window_title, is_browser,
                   site_domain, site_url, page_title, category, was_idle
            FROM focus_sessions
            WHERE {' AND '.join(clauses)}
            ORDER BY start_ts ASC
        """
        with self.connect(read_only=True) as conn:
            rows = conn.execute(sql, params).fetchall()

        results: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            # Clip session boundaries to requested [start_ts, end_ts] window proportionally
            s_ts = float(d["start_ts"])
            e_ts = float(d["end_ts"])
            orig_dur = max(0.0, e_ts - s_ts)
            clipped_s = max(s_ts, start_ts) if start_ts is not None else s_ts
            clipped_e = min(e_ts, end_ts) if end_ts is not None else e_ts
            clipped_dur = max(0.0, clipped_e - clipped_s)
            if orig_dur > 0 and clipped_dur < orig_dur:
                ratio = clipped_dur / orig_dur
                d["start_ts"] = clipped_s
                d["end_ts"] = clipped_e
                d["duration_sec"] = clipped_dur
                d["active_sec"] = float(d["active_sec"]) * ratio
                d["idle_sec"] = float(d["idle_sec"]) * ratio
            if d["duration_sec"] > 0:
                results.append(d)
        return results

    @staticmethod
    def _clip_open_interval(
        d: dict[str, Any], start_ts: float | None, end_ts: float | None
    ) -> dict[str, Any] | None:
        s_ts = float(d["start_ts"])
        e_ts = float(d["end_ts"])
        cs = max(s_ts, start_ts) if start_ts is not None else s_ts
        ce = min(e_ts, end_ts) if end_ts is not None else e_ts
        dur = max(0.0, ce - cs)
        if dur > 0 or d["is_open"]:
            d["start_ts"] = cs
            d["end_ts"] = ce
            d["duration_sec"] = dur
            return d
        return None

    def query_app_open_intervals(
        self,
        *,
        start_ts: float | None = None,
        end_ts: float | None = None,
        app_filter: str | None = None,
        category_filter: str | None = None,
        only_browsers: bool | None = None,
    ) -> list[dict[str, Any]]:
        """Query app open intervals clipped to [start_ts, end_ts] with category/scope filters."""
        clauses = ["1=1"]
        params: list[Any] = []
        if start_ts is not None:
            clauses.append("end_ts >= ?")
            params.append(start_ts)
        if end_ts is not None:
            clauses.append("start_ts <= ?")
            params.append(end_ts)
        if app_filter:
            clauses.append("app_name = ?")
            params.append(app_filter)
        if category_filter:
            clauses.append("category = ?")
            params.append(category_filter)

        sql = f"""
            SELECT id, app_name, app_display, start_ts, end_ts, duration_sec, max_windows, category, is_open
            FROM app_open_intervals
            WHERE {' AND '.join(clauses)}
            ORDER BY start_ts ASC
        """
        with self.connect(read_only=True) as conn:
            rows = conn.execute(sql, params).fetchall()

        results: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            if only_browsers is True and not is_browser_app(d.get("app_name")):
                continue
            if only_browsers is False and is_browser_app(d.get("app_name")):
                continue
            clipped = self._clip_open_interval(d, start_ts, end_ts)
            if clipped is not None:
                results.append(clipped)
        return results

    def query_site_open_intervals(
        self,
        *,
        start_ts: float | None = None,
        end_ts: float | None = None,
        domain_filter: str | None = None,
        category_filter: str | None = None,
        only_browsers: bool | None = None,
    ) -> list[dict[str, Any]]:
        """Query site open intervals clipped to [start_ts, end_ts], resolving domain categories."""
        if only_browsers is False:
            return []

        clauses = ["1=1"]
        params: list[Any] = []
        if start_ts is not None:
            clauses.append("end_ts >= ?")
            params.append(start_ts)
        if end_ts is not None:
            clauses.append("start_ts <= ?")
            params.append(end_ts)
        if domain_filter:
            clauses.append("site_domain = ?")
            params.append(domain_filter)

        sql = f"""
            SELECT id, site_domain, site_url, page_title, browser, start_ts, end_ts, duration_sec, is_open
            FROM site_open_intervals
            WHERE {' AND '.join(clauses)}
            ORDER BY start_ts ASC
        """
        with self.connect(read_only=True) as conn:
            rows = conn.execute(sql, params).fetchall()

        rules = self.get_category_rules()
        results: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            cat = self.match_category(
                rules,
                str(d.get("browser") or "firefox"),
                d.get("site_domain"),
                str(d.get("page_title") or ""),
            )
            d["category"] = cat
            if category_filter and cat != category_filter:
                continue
            clipped = self._clip_open_interval(d, start_ts, end_ts)
            if clipped is not None:
                results.append(clipped)
        return results

    def get_earliest_timestamp(self) -> float | None:
        if not self.db_path.exists():
            return None
        with self.connect(read_only=True) as conn:
            r1 = conn.execute("SELECT MIN(start_ts) AS ts FROM focus_sessions").fetchone()
            r2 = conn.execute("SELECT MIN(start_ts) AS ts FROM app_open_intervals").fetchone()
        vals = [float(r["ts"]) for r in (r1, r2) if r and r["ts"] is not None]
        return min(vals) if vals else None

    # ------------------------------------------------------------------
    # Daily Category Goals & Caps
    # ------------------------------------------------------------------
    def get_category_goals(self) -> list[CategoryGoal]:
        """Return all configured daily category goals/caps sorted by category."""
        with self.connect(read_only=True) as conn:
            rows = conn.execute(
                "SELECT category, goal_type, target_minutes FROM category_goals ORDER BY category ASC"
            ).fetchall()
        return [
            CategoryGoal(
                category=str(r["category"]),
                goal_type=str(r["goal_type"]),
                target_minutes=float(r["target_minutes"]),
            )
            for r in rows
        ]

    def set_category_goal(self, category: str, goal_type: str, target_minutes: float) -> None:
        """Create or update a daily goal ('min') or cap ('max') for a category."""
        if goal_type not in ("min", "max"):
            raise ValueError(f"Invalid goal_type: {goal_type}")
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO category_goals (category, goal_type, target_minutes)
                VALUES (?, ?, ?)
                ON CONFLICT(category) DO UPDATE SET
                    goal_type = excluded.goal_type,
                    target_minutes = excluded.target_minutes
                """,
                (category, goal_type, max(1.0, float(target_minutes))),
            )

    def delete_category_goal(self, category: str) -> None:
        """Remove a configured category goal."""
        with self.connect() as conn:
            conn.execute("DELETE FROM category_goals WHERE category = ?", (category,))

    # ------------------------------------------------------------------
    # Ignore List & Database Maintenance
    # ------------------------------------------------------------------
    def add_ignored_item(self, kind: str, value: str) -> bool:
        """Add an app_name or domain to ignored_apps / ignored_domains. Returns True if newly added."""
        key = "ignored_apps" if kind == "app" else "ignored_domains"
        item = value.strip().lower()
        if not item:
            return False
        try:
            items = json.loads(self.get_setting(key, "[]") or "[]")
            cleaned = [str(x).strip().lower() for x in items if str(x).strip()]
        except Exception:
            cleaned = []
        if item in cleaned:
            return False
        cleaned.append(item)
        self.set_setting(key, json.dumps(cleaned))
        return True

    def check_integrity(self) -> tuple[bool, str]:
        """Run SQLite PRAGMA integrity_check."""
        with self.connect(read_only=True) as conn:
            rows = conn.execute("PRAGMA integrity_check;").fetchall()
        msgs = [str(r[0]) for r in rows]
        ok = len(msgs) == 1 and msgs[0].lower() == "ok"
        return ok, "; ".join(msgs)

    def vacuum(self) -> tuple[int, int]:
        """Compact the database with VACUUM and return (bytes_before, bytes_after)."""
        before = self.db_path.stat().st_size if self.db_path.exists() else 0
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        try:
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute("VACUUM;")
            conn.commit()
        finally:
            conn.close()
        after = self.db_path.stat().st_size if self.db_path.exists() else 0
        return before, after

    def backup_to(self, dest_path: Path | str) -> Path:
        """Create a consistent WAL-safe SQLite backup at dest_path."""
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self.connect(read_only=True) as src_conn:
            dst_conn = sqlite3.connect(str(dest), timeout=10.0)
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
        return dest

    def purge_ignored(self) -> dict[str, int]:
        """Delete stored rows matching ignored_apps or ignored_domains across all tables."""
        try:
            apps = [str(x).strip().lower() for x in json.loads(self.get_setting("ignored_apps", "[]") or "[]") if str(x).strip()]
        except Exception:
            apps = []
        try:
            doms = [str(x).strip().lower() for x in json.loads(self.get_setting("ignored_domains", "[]") or "[]") if str(x).strip()]
        except Exception:
            doms = []

        counts = {"focus_sessions": 0, "app_open_intervals": 0, "site_open_intervals": 0}
        if not apps and not doms:
            return counts

        with self.connect() as conn:
            if apps:
                ph = ",".join("?" for _ in apps)
                c1 = conn.execute(f"DELETE FROM focus_sessions WHERE LOWER(app_name) IN ({ph})", apps)
                c2 = conn.execute(f"DELETE FROM app_open_intervals WHERE LOWER(app_name) IN ({ph})", apps)
                counts["focus_sessions"] += c1.rowcount
                counts["app_open_intervals"] += c2.rowcount
            if doms:
                ph = ",".join("?" for _ in doms)
                c3 = conn.execute(f"DELETE FROM focus_sessions WHERE LOWER(COALESCE(site_domain, '')) IN ({ph})", doms)
                c4 = conn.execute(f"DELETE FROM site_open_intervals WHERE LOWER(site_domain) IN ({ph})", doms)
                counts["focus_sessions"] += c3.rowcount
                counts["site_open_intervals"] += c4.rowcount
        return counts
