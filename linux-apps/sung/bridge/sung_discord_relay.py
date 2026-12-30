#!/usr/bin/env python3
"""LAN HTTP -> Discord IPC relay + Star Ratings sync bridge for Sung+ Android.

Endpoints:
  GET  /api/health
  POST /api/presence
  POST /api/clear
  GET  /api/ratings
  POST /api/ratings/sync
  POST /api/ratings/rate
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

RATINGS_DIR = SCRIPT_DIR.parent.parent / "sung-star-ratings"
for cand in (RATINGS_DIR, Path("/usr/lib/sung-star-ratings")):
    if cand.is_dir() and str(cand) not in sys.path:
        sys.path.insert(0, str(cand))

import sung_discord_rpc as rpc  # noqa: E402

try:
    import sung_ratings_core as ratings_core  # noqa: E402
except ImportError:
    ratings_core = None  # type: ignore[assignment]


class RelayState:
    def __init__(self, default_client_id: str = "") -> None:
        self.lock = threading.Lock()
        self.default_client_id = default_client_id.strip()
        self.ipc: rpc.DiscordIpcClient | None = None
        self.active_client_id: str = ""
        self.last_update_mono: float = 0.0
        self.last_track: str = ""
        self.art_cache = rpc.ArtworkCache()

    def _effective_client_id(self, requested: str) -> str:
        req = requested.strip()
        if rpc.is_valid_client_id(req):
            return req
        if rpc.is_valid_client_id(self.default_client_id):
            return self.default_client_id
        cfg = rpc.load_config()
        if rpc.is_valid_client_id(cfg.client_id):
            return cfg.client_id
        return ""

    def _ensure_ipc(self, client_id: str) -> rpc.DiscordIpcClient:
        if self.ipc is not None and self.active_client_id == client_id and self.ipc.connected:
            return self.ipc
        if self.ipc is not None:
            self.ipc.close()
        client = rpc.DiscordIpcClient(client_id)
        client.connect()
        self.ipc = client
        self.active_client_id = client_id
        return client

    def update(self, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        title = str(payload.get("title") or "").strip()
        artist = str(payload.get("artist") or "").strip()
        album = str(payload.get("album") or "").strip()
        art_url = str(payload.get("art_url") or "").strip()
        video_id = str(payload.get("video_id") or "").strip()
        is_playing = bool(payload.get("is_playing", False))
        status = str(payload.get("status") or ("Playing" if is_playing else "Paused"))
        position_s = max(0.0, float(payload.get("position_ms") or 0) / 1000.0)
        duration_s = max(0.0, float(payload.get("duration_ms") or 0) / 1000.0)

        cfg = rpc.load_config()
        display = str(payload.get("display_style") or cfg.status_display).strip().lower()
        if display in rpc.STATUS_DISPLAY_TYPES:
            cfg.status_display = display
        if "show_timestamps" in payload:
            cfg.show_timestamps = bool(payload["show_timestamps"])
        if "show_artwork" in payload:
            cfg.fetch_artwork = bool(payload["show_artwork"])
        cfg.show_when_paused = True if status == "Paused" else cfg.show_when_paused

        client_id = self._effective_client_id(str(payload.get("client_id") or ""))
        if not client_id:
            return 400, {
                "ok": False,
                "error": "No Discord Application ID configured. Run: sung-discord-rpc --setup <APP_ID>",
            }

        state = rpc.TrackState(
            bus_name="sung-plus-android",
            status=status,
            title=title,
            artist=artist,
            album=album,
            art_url=art_url,
            track_id=video_id or "/android",
            duration_s=duration_s,
            position_s=position_s,
        )

        resolved_art = art_url if art_url.startswith("https://") else ""
        if not resolved_art and cfg.fetch_artwork and title:
            resolved_art = self.art_cache.get(artist, title, album) or ""

        activity = rpc.build_activity(state, cfg, resolved_art)
        with self.lock:
            try:
                ipc = self._ensure_ipc(client_id)
                if activity is None:
                    ipc.clear_activity()
                    self.last_track = ""
                else:
                    ipc.set_activity(activity)
                    self.last_track = f"{title} — {artist}" if artist else title
                self.last_update_mono = time.monotonic()
                return 200, {"ok": True, "track": self.last_track, "art": bool(resolved_art)}
            except (rpc.DiscordIpcError, OSError) as exc:
                if self.ipc is not None:
                    self.ipc.close()
                    self.ipc = None
                return 503, {"ok": False, "error": f"Discord IPC unavailable: {exc}"}

    def clear(self) -> tuple[int, dict[str, Any]]:
        with self.lock:
            if self.ipc is not None and self.ipc.connected:
                try:
                    self.ipc.clear_activity()
                except (rpc.DiscordIpcError, OSError):
                    self.ipc.close()
                    self.ipc = None
            self.last_track = ""
            return 200, {"ok": True, "cleared": True}


def make_handler(relay: RelayState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path == "/api/health":
                sockets = rpc.find_discord_ipc_sockets()
                cfg = rpc.load_config()
                has_id = bool(relay._effective_client_id(""))
                self._send_json(200, {
                    "ok": True,
                    "discord_ipc_found": bool(sockets),
                    "client_id_configured": has_id,
                    "last_track": relay.last_track,
                    "display_style": cfg.status_display,
                    "ratings_sync_available": ratings_core is not None,
                })
                return
            if path == "/api/ratings":
                if ratings_core is None:
                    self._send_json(501, {"ok": False, "error": "sung-star-ratings not installed"})
                    return
                data = ratings_core.load_store()
                self._send_json(200, {"ok": True, **data})
                return
            self._send_json(404, {"ok": False, "error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            try:
                length = min(int(self.headers.get("Content-Length") or "0"), 4 * 1024 * 1024)
                raw = self.rfile.read(length) if length > 0 else b"{}"
                payload = json.loads(raw.decode("utf-8") or "{}")
            except Exception:
                self._send_json(400, {"ok": False, "error": "invalid json"})
                return

            if path == "/api/presence":
                code, body = relay.update(payload)
                self._send_json(code, body)
                return
            if path == "/api/clear":
                code, body = relay.clear()
                self._send_json(code, body)
                return
            if path == "/api/ratings/sync":
                if ratings_core is None:
                    self._send_json(501, {"ok": False, "error": "sung-star-ratings not installed"})
                    return
                res = ratings_core.merge_remote_ratings(payload.get("tracks") or {}, sync_db=True)
                self._send_json(200, res)
                return
            if path == "/api/ratings/rate":
                if ratings_core is None:
                    self._send_json(501, {"ok": False, "error": "sung-star-ratings not installed"})
                    return
                track = payload.get("track") or {}
                rating = float(payload.get("rating", 0.0))
                res = ratings_core.rate_track(track, rating, time_ms=payload.get("time_ms"))
                self._send_json(200 if res.get("ok") else 400, res)
                return
            self._send_json(404, {"ok": False, "error": "not found"})

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description="Sung+ Android -> Discord IPC relay & Star Ratings sync bridge")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--client-id", default="", help="Fallback Discord Application ID")
    args = parser.parse_args()

    relay = RelayState(default_client_id=args.client_id)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(relay))
    print(f"Sung+ Discord Relay & Ratings Sync listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        relay.clear()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
