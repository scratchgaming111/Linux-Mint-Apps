#!/usr/bin/env python3
"""Automatic bidirectional ADB Wireless Debugging sync daemon for Sung & Sung+.

Whenever your Google Pixel 10 is paired & connected over ADB wireless debugging
(e.g., 192.168.x.x:port), this daemon watches BOTH sides every few seconds:
  - Linux Mint: ~/.local/share/sung-next/library.db + ~/.local/share/sung-star-ratings/ratings.json
  - Pixel 10:   com.sung.player.plus files/sung_sync_snapshot.json (via non-root `run-as`)

When new data appears on EITHER device, it performs a clean conflict-free union merge across:
  1. Star Ratings & timestamped history (spicetify-star-ratings 5-min safeguard + Rating folder)
  2. Liked songs (`likes` <-> `liked`)
  3. Custom playlists & tracks (`playlists` <-> `playlist`, skipping `rating_*`)
  4. Listening history (`history` <-> `play`)
  5. Search history (`search_history` <-> `search`)

No root required on Pixel 10.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

RATINGS_DIR = Path("/home/linux/Project/linux-apps/sung-star-ratings")
for cand in (RATINGS_DIR, Path("/usr/lib/sung-star-ratings")):
    if cand.is_dir() and str(cand) not in sys.path:
        sys.path.insert(0, str(cand))

import sung_ratings_core as ratings_core  # noqa: E402

PKG_NAME = "com.sung.player.plus"
SNAP_REMOTE = "files/sung_sync_snapshot.json"
INCOMING_REMOTE = "files/sung_sync_incoming.json"
INCOMING_TMP_REMOTE = "files/sung_sync_incoming.tmp"

HOME = Path.home()
SUNG_DB_PATH = Path(os.environ.get("XDG_DATA_HOME") or (HOME / ".local/share")) / "sung-next" / "library.db"
SYNC_STATE_DIR = Path(os.environ.get("XDG_DATA_HOME") or (HOME / ".local/share")) / "sung-star-ratings"
STATUS_PATH = SYNC_STATE_DIR / "sync-status.json"


def _adb_cmd(args: list[str], timeout: float = 10.0, input_bytes: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["adb", *args],
        input=input_bytes,
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def find_connected_phone() -> tuple[str | None, str]:
    """Return (serial, model) for a connected Android phone with Sung+ installed."""
    res = _adb_cmd(["devices", "-l"], timeout=5.0)
    if res.returncode != 0:
        return None, ""
    lines = res.stdout.decode("utf-8", errors="replace").splitlines()[1:]
    for line in lines:
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2 or parts[1] != "device":
            continue
        serial = parts[0]
        low = line.lower()
        if any(tok in low for tok in ("watch", "wisteria", "aurora", "r11", "selene")):
            continue
        pkg = _adb_cmd(["-s", serial, "shell", "pm", "path", PKG_NAME], timeout=4.0)
        if pkg.returncode == 0 and b"package:" in pkg.stdout:
            m = re.search(r"model:(\S+)", line)
            return serial, (m.group(1) if m else "Android")
    return None, ""


def _parse_sung_track(tid: str, body: str) -> dict[str, Any]:
    try:
        obj = json.loads(body)
    except json.JSONDecodeError:
        return {"video_id": tid, "title": tid, "artist": "", "album": "", "art_url": "", "duration_s": 0.0}
    artists = [str(a.get("name") or "") for a in (obj.get("artists") or []) if a.get("name")]
    album_obj = obj.get("album") or {}
    dur_obj = obj.get("duration") or {}
    dur_s = float(dur_obj.get("secs") or 0) if isinstance(dur_obj, dict) else 0.0
    return {
        "video_id": str(obj.get("id") or tid),
        "title": str(obj.get("title") or tid),
        "artist": ", ".join(artists),
        "artist_id": str((obj.get("artists") or [{}])[0].get("id") or "") if obj.get("artists") else "",
        "album": str(album_obj.get("title") or "") if isinstance(album_obj, dict) else "",
        "album_id": str(album_obj.get("id") or "") if isinstance(album_obj, dict) else "",
        "duration_s": dur_s,
        "art_url": str(obj.get("art") or ""),
        "is_video": False,
    }


def _to_sung_track_json(track: dict[str, Any]) -> str:
    vid = str(track.get("video_id") or track.get("id") or "")
    artist_str = str(track.get("artist") or "").strip()
    artists = (
        [{"name": a.strip(), "id": track.get("artist_id") or None} for a in artist_str.split(",") if a.strip()]
        if artist_str else []
    )
    album_title = str(track.get("album") or "").strip()
    dur_s = float(track.get("duration_s") or 0.0)
    art_url = str(track.get("art_url") or "").strip() or None
    obj = {
        "id": vid,
        "source": "YouTube",
        "remote": vid if not vid.startswith("local:") else None,
        "title": str(track.get("title") or "Unknown Track"),
        "artists": artists,
        "album": {"title": album_title, "id": track.get("album_id") or None} if album_title else None,
        "duration": {"secs": int(dur_s), "nanos": 0} if dur_s > 0 else None,
        "art": art_url,
        "explicit": False,
    }
    return json.dumps(obj, ensure_ascii=False)


def export_pc_snapshot(db_path: Path = SUNG_DB_PATH) -> dict[str, Any]:
    r_data = ratings_core.load_store()
    snap: dict[str, Any] = {
        "version": 1,
        "source": "linux_mint",
        "updated_at": int(time.time() * 1000),
        "ratings": r_data.get("tracks") or {},
        "likes": [],
        "playlists": [],
        "history": [],
        "search_history": [],
    }
    if not db_path.is_file():
        return snap

    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    try:
        # Likes
        for tid, at in con.execute("SELECT track_id, at FROM liked ORDER BY at DESC"):
            row = con.execute("SELECT body FROM track WHERE id = ?", (tid,)).fetchone()
            if row:
                snap["likes"].append({"video_id": tid, "liked_at": int(at), "track": _parse_sung_track(tid, row[0])})

        # Custom playlists (exclude rating_* managed by star-ratings)
        for pid, title, changed in con.execute(
            "SELECT id, title, changed FROM playlist WHERE deleted = 0 AND id NOT LIKE 'rating_%' ORDER BY changed DESC"
        ):
            tracks = []
            for (tid,) in con.execute(
                "SELECT track_id FROM playlist_item WHERE playlist_id = ? ORDER BY rank ASC",
                (pid,),
            ):
                row = con.execute("SELECT body FROM track WHERE id = ?", (tid,)).fetchone()
                if row:
                    tracks.append(_parse_sung_track(tid, row[0]))
            snap["playlists"].append({"name": title, "created_at": int(changed), "tracks": tracks})

        # History
        for tid, at in con.execute("SELECT track_id, at FROM play ORDER BY at DESC LIMIT 500"):
            row = con.execute("SELECT body FROM track WHERE id = ?", (tid,)).fetchone()
            if row:
                snap["history"].append({"video_id": tid, "played_at": int(at), "track": _parse_sung_track(tid, row[0])})

        # Search history
        for q, at in con.execute("SELECT query, at FROM search ORDER BY at DESC LIMIT 30"):
            snap["search_history"].append({"query": q, "searched_at": int(at)})
    finally:
        con.close()
    return snap


def _digest_payload(snap: dict[str, Any]) -> str:
    # Hash semantic content (ignore updated_at) so unchanged snapshots don't trigger re-sync loops.
    clean = {
        "ratings": snap.get("ratings") or {},
        "likes": sorted(
            [(x.get("video_id"), x.get("liked_at")) for x in (snap.get("likes") or [])],
            key=lambda z: str(z[0]),
        ),
        "playlists": sorted(
            [
                (p.get("name", "").lower(), [t.get("video_id") for t in (p.get("tracks") or [])])
                for p in (snap.get("playlists") or [])
            ],
            key=lambda z: z[0],
        ),
        "history": sorted(
            [(x.get("video_id"), x.get("played_at")) for x in (snap.get("history") or [])],
            key=lambda z: (str(z[0]), int(z[1] or 0)),
        ),
        "search_history": sorted(
            [str(x.get("query", "")).lower() for x in (snap.get("search_history") or [])]
        ),
    }
    return hashlib.sha256(json.dumps(clean, sort_keys=True).encode("utf-8")).hexdigest()


def pull_phone_snapshot(serial: str) -> dict[str, Any] | None:
    res = _adb_cmd(["-s", serial, "exec-out", "run-as", PKG_NAME, "cat", SNAP_REMOTE], timeout=12.0)
    if res.returncode != 0 or not res.stdout.strip():
        return None
    try:
        return json.loads(res.stdout.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def push_phone_incoming(serial: str, payload: dict[str, Any]) -> bool:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    cmd = f"run-as {PKG_NAME} sh -c 'cat > {INCOMING_TMP_REMOTE} && mv {INCOMING_TMP_REMOTE} {INCOMING_REMOTE}'"
    res = _adb_cmd(["-s", serial, "shell", cmd], timeout=15.0, input_bytes=raw)
    return res.returncode == 0


def merge_into_pc(phone: dict[str, Any], db_path: Path = SUNG_DB_PATH) -> dict[str, int]:
    """Merge new data from Pixel 10 into Linux Mint Sung DB & ratings.json."""
    stats = {"ratings": 0, "likes": 0, "playlists": 0, "history": 0, "searches": 0}

    # 1) Ratings (merges into ratings.json AND syncs Rating folder playlists + stars table)
    r_res = ratings_core.merge_remote_ratings(phone.get("ratings") or {}, sync_db=True)
    stats["ratings"] = int(r_res.get("merged_tracks", 0))

    if not db_path.is_file():
        return stats

    con = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        with con:
            def ensure_track(track: dict[str, Any]) -> str | None:
                vid = str(track.get("video_id") or track.get("id") or "").strip()
                if not vid:
                    return None
                if not con.execute("SELECT 1 FROM track WHERE id = ?", (vid,)).fetchone():
                    con.execute(
                        "INSERT OR IGNORE INTO track (id, body) VALUES (?, ?)",
                        (vid, _to_sung_track_json(track)),
                    )
                return vid

            # 2) Likes
            for item in phone.get("likes") or []:
                track = item.get("track") or {}
                vid = ensure_track(track)
                if not vid:
                    continue
                if not con.execute("SELECT 1 FROM liked WHERE track_id = ?", (vid,)).fetchone():
                    at = int(item.get("liked_at") or time.time() * 1000)
                    con.execute("INSERT OR IGNORE INTO liked (track_id, at) VALUES (?, ?)", (vid, at))
                    stats["likes"] += 1

            # 3) Custom playlists (union by case-insensitive title)
            existing_pls = {
                title.strip().lower(): pid
                for (pid, title) in con.execute(
                    "SELECT id, title FROM playlist WHERE deleted = 0 AND id NOT LIKE 'rating_%'"
                )
            }
            for pl in phone.get("playlists") or []:
                name = str(pl.get("name") or "").strip()
                if not name:
                    continue
                key = name.lower()
                pid = existing_pls.get(key)
                if pid is None:
                    pid = "sync_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
                    con.execute(
                        "INSERT OR REPLACE INTO playlist (id, title, art, changed, deleted) VALUES (?, ?, NULL, ?, 0)",
                        (pid, name, int(pl.get("created_at") or time.time() * 1000)),
                    )
                    existing_pls[key] = pid
                    stats["playlists"] += 1
                existing_tids = {
                    tid for (tid,) in con.execute("SELECT track_id FROM playlist_item WHERE playlist_id = ?", (pid,))
                }
                next_rank = int(
                    con.execute("SELECT coalesce(max(rank) + 1, 0) FROM playlist_item WHERE playlist_id = ?", (pid,)).fetchone()[0]
                )
                for track in pl.get("tracks") or []:
                    vid = ensure_track(track)
                    if not vid or vid in existing_tids:
                        continue
                    con.execute(
                        "INSERT INTO playlist_item (playlist_id, rank, track_id) VALUES (?, ?, ?)",
                        (pid, next_rank, vid),
                    )
                    existing_tids.add(vid)
                    next_rank += 1
                    stats["playlists"] += 1

            # 4) Listening history
            for item in phone.get("history") or []:
                track = item.get("track") or {}
                vid = ensure_track(track)
                played_at = int(item.get("played_at") or 0)
                if not vid or played_at <= 0:
                    continue
                if not con.execute("SELECT 1 FROM play WHERE track_id = ? AND at = ?", (vid, played_at)).fetchone():
                    dur_ms = int(float(track.get("duration_s") or 0) * 1000)
                    con.execute(
                        "INSERT OR IGNORE INTO play (track_id, at, listened, finished, estimated) VALUES (?, ?, ?, 1, 0)",
                        (vid, played_at, max(0, dur_ms)),
                    )
                    stats["history"] += 1

            # 5) Search history
            for item in phone.get("search_history") or []:
                q = str(item.get("query") or "").strip()
                if not q:
                    continue
                if not con.execute("SELECT 1 FROM search WHERE query = ?", (q,)).fetchone():
                    at = int(item.get("searched_at") or time.time() * 1000)
                    con.execute("INSERT OR IGNORE INTO search (query, at) VALUES (?, ?)", (q, at))
                    stats["searches"] += 1
    finally:
        con.close()

    return stats


def write_status(status: dict[str, Any]) -> None:
    SYNC_STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATUS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(status, indent=2), encoding="utf-8")
    tmp.replace(STATUS_PATH)


def sync_once(last_pc_hash: str = "", last_phone_hash: str = "", force: bool = False) -> tuple[dict[str, Any], str, str]:
    serial, model = find_connected_phone()
    if not serial:
        status = {
            "connected": False,
            "device": "",
            "model": "",
            "message": "No Pixel / Android phone with Sung+ connected via wireless ADB",
            "updated_at": int(time.time() * 1000),
        }
        write_status(status)
        return status, last_pc_hash, last_phone_hash

    pc_snap = export_pc_snapshot()
    pc_hash = _digest_payload(pc_snap)
    phone_snap = pull_phone_snapshot(serial)
    phone_hash = _digest_payload(phone_snap) if phone_snap is not None else ""

    if not force and pc_hash == last_pc_hash and phone_hash == last_phone_hash:
        status = {
            "connected": True,
            "device": serial,
            "model": model,
            "message": "In sync (no new changes)",
            "updated_at": int(time.time() * 1000),
            "last_synced_at": int(time.time() * 1000),
            "pc_hash": pc_hash[:12],
            "phone_hash": phone_hash[:12],
        }
        write_status(status)
        return status, pc_hash, phone_hash

    added_on_pc = {"ratings": 0, "likes": 0, "playlists": 0, "history": 0, "searches": 0}
    if phone_snap is not None:
        added_on_pc = merge_into_pc(phone_snap)

    merged_snap = export_pc_snapshot()
    merged_hash = _digest_payload(merged_snap)
    pushed = False
    if force or phone_snap is None or merged_hash != phone_hash:
        pushed = push_phone_incoming(serial, merged_snap)

    total_new_pc = sum(added_on_pc.values())
    status = {
        "connected": True,
        "device": serial,
        "model": model,
        "pushed_to_phone": pushed,
        "added_on_pc": added_on_pc,
        "total_new_on_pc": total_new_pc,
        "message": (
            f"Synced with {model} ({serial}) — {total_new_pc} new item(s) added to PC"
            + (" • pushed updates to phone" if pushed else "")
        ),
        "updated_at": int(time.time() * 1000),
        "last_synced_at": int(time.time() * 1000),
        "pc_hash": merged_hash[:12],
        "phone_hash": merged_hash[:12],
    }
    write_status(status)
    return status, merged_hash, merged_hash


def main() -> int:
    parser = argparse.ArgumentParser(description="Bidirectional ADB Wireless Debugging sync for Sung & Sung+")
    parser.add_argument("--once", action="store_true", help="Run one sync pass and exit")
    parser.add_argument("--interval", type=float, default=5.0, help="Poll interval in seconds (default: 5)")
    parser.add_argument("--force", action="store_true", help="Force push/pull regardless of hash")
    args = parser.parse_args()

    if args.once:
        status, _, _ = sync_once(force=args.force)
        print(json.dumps(status, indent=2))
        return 0 if status.get("connected") else 1

    print(f"Sung ADB Wireless Sync daemon started (interval: {args.interval}s)...", flush=True)
    last_pc = ""
    last_phone = ""
    while True:
        try:
            status, last_pc, last_phone = sync_once(last_pc, last_phone, force=False)
            if status.get("pushed_to_phone") or status.get("total_new_on_pc", 0) > 0:
                print(status["message"], flush=True)
        except Exception as exc:
            print(f"Sync error: {exc}", file=sys.stderr, flush=True)
        time.sleep(max(2.0, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
