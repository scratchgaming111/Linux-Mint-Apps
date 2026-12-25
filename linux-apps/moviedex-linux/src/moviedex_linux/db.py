"""Local SQLite storage for MovieDex Linux (no cloud account, no localhost server)."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from .config import db_path


class Database:
    """Thread-safe SQLite database for cache, watchlist, history, library, streams, and settings."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA foreign_keys=ON;")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS api_cache (
                    cache_key TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    expires_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS my_list (
                    media_type TEXT NOT NULL,
                    tmdb_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    poster_url TEXT DEFAULT '',
                    backdrop_url TEXT DEFAULT '',
                    overview TEXT DEFAULT '',
                    rating REAL DEFAULT 0.0,
                    release_date TEXT DEFAULT '',
                    genres TEXT DEFAULT '[]',
                    added_at REAL NOT NULL,
                    PRIMARY KEY (media_type, tmdb_id)
                );

                CREATE TABLE IF NOT EXISTS watch_history (
                    item_key TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    tmdb_id INTEGER,
                    season INTEGER,
                    episode INTEGER,
                    source_uri TEXT NOT NULL,
                    poster_url TEXT DEFAULT '',
                    position_sec REAL DEFAULT 0.0,
                    duration_sec REAL DEFAULT 0.0,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS local_library (
                    file_path TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    year TEXT DEFAULT '',
                    media_type TEXT DEFAULT 'movie',
                    season INTEGER,
                    episode INTEGER,
                    size_bytes INTEGER DEFAULT 0,
                    mtime REAL DEFAULT 0.0,
                    subtitle_path TEXT DEFAULT '',
                    tmdb_id INTEGER,
                    poster_url TEXT DEFAULT '',
                    added_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS custom_streams (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    url TEXT NOT NULL,
                    category TEXT DEFAULT 'General',
                    subtitle_url TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    created_at REAL NOT NULL
                );
                """
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # --- Settings ---

    def get_setting(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    def get_all_settings(self) -> dict[str, str]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM settings").fetchall()
            return {str(r["key"]): str(r["value"]) for r in rows}

    # --- API Cache ---

    def cache_get(self, key: str, allow_expired: bool = False) -> Any | None:
        now = time.time()
        with self._lock:
            row = self._conn.execute(
                "SELECT payload, expires_at FROM api_cache WHERE cache_key = ?", (key,)
            ).fetchone()
            if not row:
                return None
            if not allow_expired and float(row["expires_at"]) < now:
                return None
            try:
                return json.loads(row["payload"])
            except json.JSONDecodeError:
                return None

    def cache_set(self, key: str, payload: Any, ttl_seconds: int = 3600 * 6) -> None:
        expires_at = time.time() + ttl_seconds
        blob = json.dumps(payload)
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO api_cache (cache_key, payload, expires_at) VALUES (?, ?, ?) "
                "ON CONFLICT(cache_key) DO UPDATE SET payload = excluded.payload, expires_at = excluded.expires_at",
                (key, blob, expires_at),
            )

    def clear_cache(self) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM api_cache")
            return cur.rowcount

    # --- My List / Watchlist ---

    def add_to_list(self, item: dict[str, Any]) -> None:
        genres = item.get("genres") or []
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO my_list (
                    media_type, tmdb_id, title, poster_url, backdrop_url,
                    overview, rating, release_date, genres, added_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(media_type, tmdb_id) DO UPDATE SET
                    title = excluded.title,
                    poster_url = excluded.poster_url,
                    backdrop_url = excluded.backdrop_url,
                    overview = excluded.overview,
                    rating = excluded.rating,
                    release_date = excluded.release_date,
                    genres = excluded.genres
                """,
                (
                    str(item.get("type", "movie")),
                    int(item["id"]),
                    str(item.get("title", "Untitled")),
                    str(item.get("poster", "")),
                    str(item.get("backdrop", "")),
                    str(item.get("description", "")),
                    float(item.get("rating") or 0.0),
                    str(item.get("release_date", "")),
                    json.dumps(genres),
                    time.time(),
                ),
            )

    def remove_from_list(self, media_type: str, tmdb_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "DELETE FROM my_list WHERE media_type = ? AND tmdb_id = ?",
                (str(media_type), int(tmdb_id)),
            )

    def is_in_list(self, media_type: str, tmdb_id: int) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM my_list WHERE media_type = ? AND tmdb_id = ?",
                (str(media_type), int(tmdb_id)),
            ).fetchone()
            return row is not None

    def get_my_list(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM my_list ORDER BY added_at DESC").fetchall()
        results: list[dict[str, Any]] = []
        for r in rows:
            try:
                genres = json.loads(r["genres"] or "[]")
            except json.JSONDecodeError:
                genres = []
            results.append(
                {
                    "id": int(r["tmdb_id"]),
                    "type": str(r["media_type"]),
                    "title": str(r["title"]),
                    "poster": str(r["poster_url"] or ""),
                    "backdrop": str(r["backdrop_url"] or ""),
                    "description": str(r["overview"] or ""),
                    "rating": float(r["rating"] or 0.0),
                    "release_date": str(r["release_date"] or ""),
                    "genres": genres,
                }
            )
        return results

    # --- Watch History & Resume Position ---

    def save_progress(
        self,
        *,
        item_key: str,
        title: str,
        media_type: str,
        source_uri: str,
        position_sec: float,
        duration_sec: float,
        tmdb_id: int | None = None,
        season: int | None = None,
        episode: int | None = None,
        poster_url: str = "",
    ) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO watch_history (
                    item_key, title, media_type, tmdb_id, season, episode,
                    source_uri, poster_url, position_sec, duration_sec, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(item_key) DO UPDATE SET
                    title = excluded.title,
                    source_uri = excluded.source_uri,
                    poster_url = CASE WHEN excluded.poster_url != '' THEN excluded.poster_url ELSE watch_history.poster_url END,
                    position_sec = excluded.position_sec,
                    duration_sec = excluded.duration_sec,
                    updated_at = excluded.updated_at
                """,
                (
                    item_key,
                    title,
                    media_type,
                    tmdb_id,
                    season,
                    episode,
                    source_uri,
                    poster_url,
                    max(0.0, float(position_sec)),
                    max(0.0, float(duration_sec)),
                    time.time(),
                ),
            )

    def get_resume_position(self, item_key: str) -> float:
        with self._lock:
            row = self._conn.execute(
                "SELECT position_sec, duration_sec FROM watch_history WHERE item_key = ?",
                (item_key,),
            ).fetchone()
            if not row:
                return 0.0
            pos = float(row["position_sec"] or 0.0)
            dur = float(row["duration_sec"] or 0.0)
            if dur > 0 and pos / dur >= 0.96:
                return 0.0
            return pos if pos >= 5.0 else 0.0

    def get_history(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM watch_history ORDER BY updated_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]

    def remove_history_item(self, item_key: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM watch_history WHERE item_key = ?", (item_key,))

    def clear_history(self) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM watch_history")
            return cur.rowcount

    # --- Local Library ---

    def upsert_local_file(self, entry: dict[str, Any]) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO local_library (
                    file_path, title, year, media_type, season, episode,
                    size_bytes, mtime, subtitle_path, tmdb_id, poster_url, added_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_path) DO UPDATE SET
                    title = excluded.title,
                    year = excluded.year,
                    media_type = excluded.media_type,
                    season = excluded.season,
                    episode = excluded.episode,
                    size_bytes = excluded.size_bytes,
                    mtime = excluded.mtime,
                    subtitle_path = CASE WHEN excluded.subtitle_path != '' THEN excluded.subtitle_path ELSE local_library.subtitle_path END,
                    tmdb_id = COALESCE(excluded.tmdb_id, local_library.tmdb_id),
                    poster_url = CASE WHEN excluded.poster_url != '' THEN excluded.poster_url ELSE local_library.poster_url END
                """,
                (
                    str(entry["file_path"]),
                    str(entry["title"]),
                    str(entry.get("year", "")),
                    str(entry.get("media_type", "movie")),
                    entry.get("season"),
                    entry.get("episode"),
                    int(entry.get("size_bytes", 0)),
                    float(entry.get("mtime", 0.0)),
                    str(entry.get("subtitle_path", "")),
                    entry.get("tmdb_id"),
                    str(entry.get("poster_url", "")),
                    time.time(),
                ),
            )

    def get_local_library(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM local_library ORDER BY title COLLATE NOCASE ASC, season ASC, episode ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def remove_local_file(self, file_path: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM local_library WHERE file_path = ?", (file_path,))

    def link_local_file_to_tmdb(
        self, media_type: str, tmdb_id: int, file_path: str, title: str, poster_url: str = ""
    ) -> None:
        self.set_setting(f"linked_file:{media_type}:{tmdb_id}", file_path)
        if Path(file_path).is_file():
            st = Path(file_path).stat()
            self.upsert_local_file(
                {
                    "file_path": file_path,
                    "title": title,
                    "media_type": media_type,
                    "size_bytes": st.st_size,
                    "mtime": st.st_mtime,
                    "tmdb_id": tmdb_id,
                    "poster_url": poster_url,
                }
            )

    def get_linked_file(self, media_type: str, tmdb_id: int) -> str:
        path = self.get_setting(f"linked_file:{media_type}:{tmdb_id}", "")
        if path and Path(path).is_file():
            return path
        return ""

    # --- Custom Streams (User-supplied HLS/HTTP/self-hosted URLs) ---

    def add_stream(
        self, name: str, url: str, category: str = "General", subtitle_url: str = "", notes: str = ""
    ) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO custom_streams (name, url, category, subtitle_url, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (name.strip(), url.strip(), category.strip() or "General", subtitle_url.strip(), notes.strip(), time.time()),
            )
            return int(cur.lastrowid)

    def get_streams(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM custom_streams ORDER BY category COLLATE NOCASE ASC, name COLLATE NOCASE ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def remove_stream(self, stream_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM custom_streams WHERE id = ?", (int(stream_id),))

    # --- Stats ---

    def stats(self) -> dict[str, int]:
        with self._lock:
            def _cnt(tbl: str) -> int:
                return int(self._conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])

            return {
                "my_list": _cnt("my_list"),
                "history": _cnt("watch_history"),
                "local_files": _cnt("local_library"),
                "streams": _cnt("custom_streams"),
                "cache_entries": _cnt("api_cache"),
            }
