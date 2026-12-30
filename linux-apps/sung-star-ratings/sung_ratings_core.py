#!/usr/bin/env python3
"""Core Star Ratings engine for Sung, modeled on brimell/spicetify-star-ratings.

Features:
- 0.0 to 5.0 star scale in 0.5-star increments (half-stars toggleable)
- Creates and manages a Sung folder named "Rating" containing all rated playlists
  ("0", "0.5", "1", "1.5", "2", "2.5", "3", "3.5", "4", "4.5", "5") with star cover art
- Exact 5-minute safeguard window from spicetify-star-ratings:
  * Re-rating the same value within 5 minutes removes the previous rating
  * Re-rating a different value within 5 minutes replaces the previous rating
  * Re-rating after 5 minutes appends to history and uses time-weighted averaging
- Syncs integer rounded stars (1-5) into Sung's native `stars` table too
- Linear / exponential weighted random playlist generator
- Bi-directional timestamped merge helper for Sung+ Android sync
"""

from __future__ import annotations

import json
import math
import os
import random
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

FIVE_MIN_MS = 5 * 60 * 1000
ALL_TIERS = [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0]
WHOLE_TIERS = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]

HOME = Path.home()
DATA_DIR = Path(os.environ.get("XDG_DATA_HOME") or (HOME / ".local/share")) / "sung-star-ratings"
STORE_PATH = DATA_DIR / "ratings.json"
USER_COVERS_DIR = DATA_DIR / "covers"
SYSTEM_COVERS_DIR = Path("/usr/share/sung-star-ratings/covers")
PROJECT_COVERS_DIR = Path(__file__).resolve().parent / "assets" / "covers"
SUNG_DB_PATH = Path(os.environ.get("XDG_DATA_HOME") or (HOME / ".local/share")) / "sung-next" / "library.db"


def tier_label(rating: float) -> str:
    val = round(float(rating) * 2.0) / 2.0
    if val == int(val):
        return str(int(val))
    return f"{val:.1f}"


def playlist_id_for_tier(rating: float) -> str:
    label = tier_label(rating).replace(".", "_")
    return f"rating_{label}"


def cover_path_for_tier(rating: float) -> str:
    fname = f"{tier_label(rating)}star.jpg"
    for base in (USER_COVERS_DIR, SYSTEM_COVERS_DIR, PROJECT_COVERS_DIR):
        p = base / fname
        if p.is_file():
            return str(p)
    return ""


def ensure_local_covers() -> None:
    USER_COVERS_DIR.mkdir(parents=True, exist_ok=True)
    for src_base in (SYSTEM_COVERS_DIR, PROJECT_COVERS_DIR):
        if src_base.is_dir():
            for rating in ALL_TIERS:
                fname = f"{tier_label(rating)}star.jpg"
                src = src_base / fname
                dst = USER_COVERS_DIR / fname
                if src.is_file() and not dst.is_file():
                    shutil.copy2(src, dst)
            break


def normalize_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Exact port of brimell/spicetify-star-ratings normalizeTrackRatings()."""
    if not entries:
        return []
    ordered = sorted(entries, key=lambda e: int(e.get("time_ms", 0)))
    out: list[dict[str, Any]] = []
    for entry in ordered:
        r = round(max(0.0, min(5.0, float(entry["rating"]))) * 2.0) / 2.0
        t = int(entry["time_ms"])
        clean = {"rating": r, "time_ms": t}
        if not out:
            out.append(clean)
            continue
        prev = out[-1]
        if (t - prev["time_ms"]) <= FIVE_MIN_MS:
            if r == prev["rating"]:
                out.pop()
            else:
                out[-1] = clean
            continue
        out.append(clean)
    return sorted(out, key=lambda e: e["time_ms"], reverse=True)


def canonical_rating(entries: list[dict[str, Any]], use_averaging: bool = True) -> float | None:
    """Compute canonical rating (nearest 0.5) using time-weighted average when enabled."""
    norm = normalize_entries(entries)
    if not norm:
        return None
    if not use_averaging or len(norm) == 1:
        return float(norm[0]["rating"])

    # Newer ratings receive higher weight using a gentle 180-day half-life.
    now_ms = int(time.time() * 1000)
    half_life_ms = 180 * 24 * 60 * 60 * 1000
    weighted_sum = 0.0
    total_weight = 0.0
    for entry in norm:
        age = max(0, now_ms - entry["time_ms"])
        weight = math.pow(0.5, age / half_life_ms)
        weighted_sum += entry["rating"] * weight
        total_weight += weight
    if total_weight <= 0:
        return float(norm[0]["rating"])
    avg = weighted_sum / total_weight
    return round(max(0.0, min(5.0, avg)) * 2.0) / 2.0


def load_store() -> dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not STORE_PATH.is_file():
        return {
            "settings": {
                "half_stars": True,
                "use_averaging": True,
                "folder_name": "Rating",
                "weighting_mode": "exponential",
            },
            "tracks": {},
        }
    try:
        data = json.loads(STORE_PATH.read_text(encoding="utf-8"))
        data.setdefault("settings", {})
        data["settings"].setdefault("half_stars", True)
        data["settings"].setdefault("use_averaging", True)
        data["settings"].setdefault("folder_name", "Rating")
        data["settings"].setdefault("weighting_mode", "exponential")
        data.setdefault("tracks", {})
        return data
    except (OSError, json.JSONDecodeError):
        return {
            "settings": {
                "half_stars": True,
                "use_averaging": True,
                "folder_name": "Rating",
                "weighting_mode": "exponential",
            },
            "tracks": {},
        }


def save_store(data: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STORE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STORE_PATH)


def _track_key(track: dict[str, Any]) -> str:
    tid = str(track.get("id") or track.get("video_id") or "").strip()
    if tid:
        return tid
    title = str(track.get("title") or "").strip().lower()
    artist = str(track.get("artist") or "").strip().lower()
    return f"local:{artist}|{title}"


def _build_sung_track_json(track_id: str, track: dict[str, Any]) -> str:
    artist_name = str(track.get("artist") or "").strip()
    album_title = str(track.get("album") or "").strip()
    dur_s = float(track.get("duration_s") or (track.get("duration_ms") or 0) / 1000.0 or 0.0)
    art_url = str(track.get("art_url") or track.get("art") or "").strip() or None
    obj = {
        "id": track_id,
        "source": "YouTube",
        "remote": track_id if not track_id.startswith("local:") else None,
        "title": str(track.get("title") or "Unknown Track"),
        "artists": [{"name": artist_name, "id": None}] if artist_name else [],
        "album": {"title": album_title, "id": None} if album_title else None,
        "duration": {"secs": int(dur_s), "nanos": 0} if dur_s > 0 else None,
        "art": art_url,
        "explicit": False,
    }
    return json.dumps(obj, ensure_ascii=False)


def sync_to_sung_db(data: dict[str, Any] | None = None, db_path: Path = SUNG_DB_PATH) -> dict[str, Any]:
    """Ensure the 'Rating' folder and all rated playlists exist and match ratings.json."""
    if data is None:
        data = load_store()
    ensure_local_covers()

    settings = data.get("settings", {})
    half_stars = bool(settings.get("half_stars", True))
    use_averaging = bool(settings.get("use_averaging", True))
    folder_name = str(settings.get("folder_name") or "Rating").strip() or "Rating"
    tiers = ALL_TIERS if half_stars else WHOLE_TIERS

    if not db_path.parent.is_dir():
        return {"ok": False, "error": f"Sung data directory not found: {db_path.parent}"}
    if not db_path.is_file():
        return {"ok": False, "error": f"Sung library.db not found at {db_path}. Launch Sung once first."}

    now_ms = int(time.time() * 1000)

    # Bucket tracks by canonical rating tier.
    buckets: dict[float, list[tuple[str, dict[str, Any], int]]] = {t: [] for t in ALL_TIERS}
    star_rows: list[tuple[str, int | None]] = []

    for key, rec in data.get("tracks", {}).items():
        entries = normalize_entries(rec.get("history", []))
        canon = canonical_rating(entries, use_averaging=use_averaging)
        if canon is None:
            star_rows.append((key, None))
            continue
        if not half_stars:
            canon = float(round(canon))
        canon = max(0.0, min(5.0, canon))
        last_time = entries[0]["time_ms"] if entries else 0
        buckets[canon].append((key, rec, last_time))
        native_stars = int(round(canon))
        star_rows.append((key, native_stars if native_stars >= 1 else None))

    for t in buckets:
        buckets[t].sort(key=lambda item: item[2], reverse=True)

    rating_playlist_ids = [playlist_id_for_tier(t) for t in tiers]

    con = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        with con:
            # 1) Create/update all star-rating playlists.
            for t in ALL_TIERS:
                pid = playlist_id_for_tier(t)
                title = tier_label(t)
                art = cover_path_for_tier(t) or None
                deleted = 0 if (t in tiers) else 1
                con.execute(
                    """
                    INSERT INTO playlist (id, title, art, changed, deleted)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        title = excluded.title,
                        art = COALESCE(excluded.art, playlist.art),
                        changed = excluded.changed,
                        deleted = excluded.deleted
                    """,
                    (pid, title, art, now_ms, deleted),
                )

                # Clear and rebuild playlist_item order for this tier.
                con.execute("DELETE FROM playlist_item WHERE playlist_id = ?", (pid,))
                for rank, (tid, rec, _ts) in enumerate(buckets.get(t, [])):
                    exists = con.execute("SELECT 1 FROM track WHERE id = ?", (tid,)).fetchone()
                    if not exists:
                        con.execute(
                            "INSERT OR IGNORE INTO track (id, body) VALUES (?, ?)",
                            (tid, _build_sung_track_json(tid, rec)),
                        )
                    con.execute(
                        "INSERT INTO playlist_item (playlist_id, rank, track_id) VALUES (?, ?, ?)",
                        (pid, rank, tid),
                    )

            # 2) Mirror rounded stars (1..5) to Sung's native `stars` table.
            for tid, stars_val in star_rows:
                if stars_val is None:
                    con.execute("DELETE FROM stars WHERE track_id = ?", (tid,))
                else:
                    con.execute(
                        "INSERT OR REPLACE INTO stars (track_id, stars) VALUES (?, ?)",
                        (tid, min(5, max(1, stars_val))),
                    )

            # 3) Create/update the "Rating" folder in note.folders.
            row = con.execute("SELECT value FROM note WHERE name = 'folders'").fetchone()
            folders: list[dict[str, Any]] = []
            if row and row[0]:
                try:
                    parsed = json.loads(row[0])
                    if isinstance(parsed, list):
                        folders = parsed
                except json.JSONDecodeError:
                    folders = []

            target = None
            for f in folders:
                if str(f.get("name", "")).strip().lower() == folder_name.lower():
                    target = f
                    break

            if target is None:
                next_id = max((int(f.get("id", 0)) for f in folders), default=0) + 1
                target = {
                    "id": next_id,
                    "name": folder_name,
                    "open": True,
                    "lists": rating_playlist_ids,
                }
                folders.append(target)
            else:
                # Preserve any non-rating playlists the user manually dragged in, keep rating playlists ordered.
                extras = [lid for lid in target.get("lists", []) if not str(lid).startswith("rating_")]
                target["name"] = folder_name
                target["open"] = True
                target["lists"] = rating_playlist_ids + extras

            con.execute(
                "INSERT OR REPLACE INTO note (name, value) VALUES ('folders', ?)",
                (json.dumps(folders, ensure_ascii=False),),
            )
    finally:
        con.close()

    return {
        "ok": True,
        "folder": folder_name,
        "playlists": len(rating_playlist_ids),
        "rated_tracks": sum(len(buckets[t]) for t in tiers),
        "tiers": {tier_label(t): len(buckets[t]) for t in tiers},
    }


def resolve_track_id_in_sung(track: dict[str, Any], db_path: Path = SUNG_DB_PATH) -> str:
    """Match a playing MPRIS track back to Sung's track ID in library.db when possible."""
    explicit = str(track.get("id") or track.get("video_id") or "").strip()
    if explicit:
        return explicit
    title = str(track.get("title") or "").strip().lower()
    artist = str(track.get("artist") or "").strip().lower()
    if db_path.is_file() and title:
        try:
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
            try:
                for (tid, body) in con.execute("SELECT id, body FROM track"):
                    try:
                        obj = json.loads(body)
                    except json.JSONDecodeError:
                        continue
                    t_title = str(obj.get("title") or "").strip().lower()
                    t_artists = ", ".join(str(a.get("name") or "") for a in obj.get("artists") or []).lower()
                    if t_title == title and (not artist or artist in t_artists or t_artists in artist):
                        return str(tid)
            finally:
                con.close()
        except sqlite3.Error:
            pass
    return _track_key(track)


def rate_track(
    track: dict[str, Any],
    rating: float,
    time_ms: int | None = None,
    sync_db: bool = True,
) -> dict[str, Any]:
    data = load_store()
    if not data["settings"].get("half_stars", True):
        rating = float(round(rating))
    rating = round(max(0.0, min(5.0, float(rating))) * 2.0) / 2.0
    ts = int(time_ms if time_ms is not None else time.time() * 1000)

    tid = resolve_track_id_in_sung(track)
    rec = data["tracks"].setdefault(
        tid,
        {
            "id": tid,
            "title": str(track.get("title") or "Unknown Track"),
            "artist": str(track.get("artist") or ""),
            "album": str(track.get("album") or ""),
            "art_url": str(track.get("art_url") or track.get("art") or ""),
            "duration_s": float(track.get("duration_s") or 0.0),
            "history": [],
        },
    )
    # Keep metadata fresh.
    for field in ("title", "artist", "album", "art_url"):
        val = str(track.get(field) or "").strip()
        if val:
            rec[field] = val
    if track.get("duration_s"):
        rec["duration_s"] = float(track["duration_s"])

    raw_hist = list(rec.get("history", []))
    raw_hist.append({"rating": rating, "time_ms": ts})
    norm = normalize_entries(raw_hist)
    rec["history"] = norm
    canon = canonical_rating(norm, use_averaging=bool(data["settings"].get("use_averaging", True)))
    rec["canonical"] = canon

    save_store(data)
    sync_res = sync_to_sung_db(data) if sync_db else {"ok": True}
    return {
        "ok": True,
        "track_id": tid,
        "rating": canon,
        "history_count": len(norm),
        "removed": canon is None,
        "sync": sync_res,
    }


def clear_track_rating(track_id: str, sync_db: bool = True) -> dict[str, Any]:
    data = load_store()
    if track_id in data["tracks"]:
        data["tracks"][track_id]["history"] = []
        data["tracks"][track_id]["canonical"] = None
        save_store(data)
    sync_res = sync_to_sung_db(data) if sync_db else {"ok": True}
    return {"ok": True, "track_id": track_id, "removed": True, "sync": sync_res}


def merge_remote_ratings(remote_tracks: dict[str, Any], sync_db: bool = True) -> dict[str, Any]:
    """Merge timestamped ratings payload from Sung+ Android."""
    data = load_store()
    merged_count = 0
    for tid, r_rec in (remote_tracks or {}).items():
        if not isinstance(r_rec, dict):
            continue
        local = data["tracks"].setdefault(
            tid,
            {
                "id": tid,
                "title": str(r_rec.get("title") or "Unknown Track"),
                "artist": str(r_rec.get("artist") or ""),
                "album": str(r_rec.get("album") or ""),
                "art_url": str(r_rec.get("art_url") or ""),
                "duration_s": float(r_rec.get("duration_s") or 0.0),
                "history": [],
            },
        )
        for field in ("title", "artist", "album", "art_url"):
            val = str(r_rec.get(field) or "").strip()
            if val and not local.get(field):
                local[field] = val

        seen = {(int(e["time_ms"]), float(e["rating"])) for e in local.get("history", [])}
        combined = list(local.get("history", []))
        changed = False
        for e in r_rec.get("history", []):
            key = (int(e["time_ms"]), round(float(e["rating"]) * 2.0) / 2.0)
            if key not in seen:
                seen.add(key)
                combined.append({"rating": key[1], "time_ms": key[0]})
                changed = True
        if changed:
            norm = normalize_entries(combined)
            local["history"] = norm
            local["canonical"] = canonical_rating(
                norm,
                use_averaging=bool(data["settings"].get("use_averaging", True)),
            )
            merged_count += 1

    save_store(data)
    if sync_db:
        sync_to_sung_db(data)
    return {
        "ok": True,
        "merged_tracks": merged_count,
        "tracks": data["tracks"],
        "settings": data["settings"],
    }


def generate_weighted_playlist(
    title: str = "Weighted Mix",
    count: int = 25,
    mode: str = "exponential",
    min_rating: float = 0.0,
    db_path: Path = SUNG_DB_PATH,
) -> dict[str, Any]:
    """Create a weighted random playlist in Sung's library.db from rated tracks."""
    data = load_store()
    use_avg = bool(data["settings"].get("use_averaging", True))
    pool: list[tuple[str, dict[str, Any], float]] = []
    for tid, rec in data.get("tracks", {}).items():
        canon = canonical_rating(rec.get("history", []), use_averaging=use_avg)
        if canon is None or canon < min_rating:
            continue
        weight = (2.0 ** canon) if mode == "exponential" else (canon + 0.5)
        pool.append((tid, rec, weight))

    if not pool:
        return {"ok": False, "error": "No rated songs match that minimum rating."}

    chosen: list[tuple[str, dict[str, Any]]] = []
    remaining = list(pool)
    limit = min(max(1, count), len(remaining))
    for _ in range(limit):
        weights = [w for _, _, w in remaining]
        idx = random.choices(range(len(remaining)), weights=weights, k=1)[0]
        tid, rec, _ = remaining.pop(idx)
        chosen.append((tid, rec))

    if not db_path.is_file():
        return {"ok": False, "error": f"Sung library.db not found at {db_path}"}

    now_ms = int(time.time() * 1000)
    pid = "rating_weighted_mix"
    con = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        with con:
            con.execute(
                """
                INSERT INTO playlist (id, title, art, changed, deleted)
                VALUES (?, ?, ?, ?, 0)
                ON CONFLICT(id) DO UPDATE SET
                    title = excluded.title,
                    changed = excluded.changed,
                    deleted = 0
                """,
                (pid, title.strip() or "Weighted Mix", cover_path_for_tier(5.0) or None, now_ms),
            )
            con.execute("DELETE FROM playlist_item WHERE playlist_id = ?", (pid,))
            for rank, (tid, rec) in enumerate(chosen):
                if not con.execute("SELECT 1 FROM track WHERE id = ?", (tid,)).fetchone():
                    con.execute(
                        "INSERT OR IGNORE INTO track (id, body) VALUES (?, ?)",
                        (tid, _build_sung_track_json(tid, rec)),
                    )
                con.execute(
                    "INSERT INTO playlist_item (playlist_id, rank, track_id) VALUES (?, ?, ?)",
                    (pid, rank, tid),
                )
            # Ensure weighted mix is also inside the Rating folder!
            row = con.execute("SELECT value FROM note WHERE name = 'folders'").fetchone()
            folders = json.loads(row[0]) if (row and row[0]) else []
            folder_name = str(data["settings"].get("folder_name") or "Rating")
            for f in folders:
                if str(f.get("name", "")).strip().lower() == folder_name.lower():
                    if pid not in f.get("lists", []):
                        f.setdefault("lists", []).append(pid)
                    break
            con.execute(
                "INSERT OR REPLACE INTO note (name, value) VALUES ('folders', ?)",
                (json.dumps(folders, ensure_ascii=False),),
            )
    finally:
        con.close()

    return {"ok": True, "playlist_id": pid, "title": title, "count": len(chosen), "mode": mode}


def get_folder_summary(data: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    if data is None:
        data = load_store()
    half_stars = bool(data["settings"].get("half_stars", True))
    use_avg = bool(data["settings"].get("use_averaging", True))
    tiers = ALL_TIERS if half_stars else WHOLE_TIERS
    buckets: dict[float, list[dict[str, Any]]] = {t: [] for t in tiers}
    for tid, rec in data.get("tracks", {}).items():
        norm = normalize_entries(rec.get("history", []))
        canon = canonical_rating(norm, use_averaging=use_avg)
        if canon is None:
            continue
        if not half_stars:
            canon = float(round(canon))
        if canon in buckets:
            buckets[canon].append({
                "id": tid,
                "title": rec.get("title", "Unknown Track"),
                "artist": rec.get("artist", ""),
                "album": rec.get("album", ""),
                "rating": canon,
                "history_count": len(norm),
                "last_rated_ms": norm[0]["time_ms"] if norm else 0,
            })
    summary = []
    for t in reversed(tiers):
        items = sorted(buckets[t], key=lambda x: x["last_rated_ms"], reverse=True)
        summary.append({
            "rating": t,
            "label": tier_label(t),
            "playlist_id": playlist_id_for_tier(t),
            "cover": cover_path_for_tier(t),
            "tracks": items,
        })
    return summary
