#!/usr/bin/env python3
"""LAN HTTP bridge for Sung+ Android: Star Ratings sync & spotDL dispatch.

Endpoints:
  GET  /api/health
  GET  /api/ratings
  POST /api/ratings/sync
  POST /api/ratings/rate
  POST /api/spotdl/start
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
RATINGS_DIR = SCRIPT_DIR.parent.parent / "sung-star-ratings"
for cand in (RATINGS_DIR, Path("/usr/lib/sung-star-ratings")):
    if cand.is_dir() and str(cand) not in sys.path:
        sys.path.insert(0, str(cand))

try:
    import sung_ratings_core as ratings_core  # noqa: E402
except ImportError:
    ratings_core = None  # type: ignore[assignment]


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
            self._send_json(200, {
                "ok": True,
                "ratings_sync_available": ratings_core is not None,
                "spotdl_available": shutil.which("spotdl") is not None,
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
        if path == "/api/spotdl/start":
            url = str(payload.get("url") or "").strip()
            fmt = str(payload.get("format") or "mp3").strip().lower()
            if fmt not in ("mp3", "m4a", "opus", "flac", "ogg", "wav"):
                fmt = "mp3"
            if not url:
                self._send_json(400, {"ok": False, "error": "Missing URL"})
                return
            spotdl_bin = shutil.which("spotdl")
            if not spotdl_bin:
                self._send_json(501, {"ok": False, "error": "spotdl binary not installed on PC"})
                return
            music_dir = Path.home() / "Music"
            music_dir.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(
                [spotdl_bin, url, "--format", fmt, "--output", str(music_dir)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self._send_json(200, {"ok": True, "title": url, "message": f"Started spotdl ({fmt}) -> ~/Music"})
            return
        self._send_json(404, {"ok": False, "error": "not found"})


def main() -> int:
    parser = argparse.ArgumentParser(description="Sung+ Android Star Ratings sync & spotDL LAN bridge")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Sung+ Sync Server listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
