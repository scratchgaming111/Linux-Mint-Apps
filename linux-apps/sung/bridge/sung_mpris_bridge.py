#!/usr/bin/env python3
"""Zero-dependency Linux Mint MPRIS -> HTTP LAN bridge for Sung Watch.

Exposes the currently playing song (preferring `sung-next` / `sung`, falling back
to any active MPRIS player) so Pixel Watch 5 can display and control Linux Mint
playback alongside Sung Android.

Endpoints:
  GET  /api/now-playing
  GET  /api/art
  POST /api/control?action=play_pause|next|previous
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

_ART_CACHE: dict[str, bytes] = {"key": "", "data": b""}


def _run(cmd: list[str], timeout: float = 2.0) -> str:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return res.stdout if res.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _list_mpris_players() -> list[str]:
    out = _run([
        "gdbus", "call", "--session",
        "--dest", "org.freedesktop.DBus",
        "--object-path", "/org/freedesktop/DBus",
        "--method", "org.freedesktop.DBus.ListNames",
    ])
    names = re.findall(r"org\.mpris\.MediaPlayer2\.[A-Za-z0-9_.\-]+", out)
    # Prefer sung-next / sung players first
    names.sort(key=lambda n: (0 if "sung" in n.lower() else 1, n))
    return names


def _gdbus_get(bus_name: str, prop: str) -> str:
    return _run([
        "gdbus", "call", "--session",
        "--dest", bus_name,
        "--object-path", "/org/mpris/MediaPlayer2",
        "--method", "org.freedesktop.DBus.Properties.Get",
        "org.mpris.MediaPlayer2.Player", prop,
    ])


def _extract_str(raw: str, key: str) -> str:
    # Matches gdbus GVariant output like: 'xesam:title': <'Song Name'>
    m = re.search(rf"'{re.escape(key)}'\s*:\s*<(?:\[)?'([^']*)'", raw)
    return m.group(1) if m else ""


def _extract_int(raw: str, key: str) -> int:
    m = re.search(rf"'{re.escape(key)}'\s*:\s*<(?:int64 |uint64 )?(\d+)>", raw)
    return int(m.group(1)) if m else 0


def _read_player(bus_name: str) -> dict[str, Any]:
    status_raw = _gdbus_get(bus_name, "PlaybackStatus")
    is_playing = "'Playing'" in status_raw
    meta_raw = _gdbus_get(bus_name, "Metadata")
    title = _extract_str(meta_raw, "xesam:title")
    artist = _extract_str(meta_raw, "xesam:artist")
    album = _extract_str(meta_raw, "xesam:album")
    art_url = _extract_str(meta_raw, "mpris:artUrl")
    length_us = _extract_int(meta_raw, "mpris:length")
    pos_raw = _gdbus_get(bus_name, "Position")
    pm = re.search(r"(?:int64 |uint64 )?(\d+)", pos_raw)
    pos_us = int(pm.group(1)) if pm else 0
    art_key = hashlib.sha1(art_url.encode("utf-8")).hexdigest()[:12] if art_url else ""
    return {
        "player": bus_name.removeprefix("org.mpris.MediaPlayer2."),
        "title": title,
        "artist": artist,
        "album": album,
        "is_playing": is_playing,
        "position_ms": pos_us // 1000,
        "duration_ms": length_us // 1000,
        "art_url": art_url,
        "art_key": art_key,
        "source": "linux_mint" if title else "none",
    }


def _pick_active_player() -> dict[str, Any]:
    players = _list_mpris_players()
    fallback: dict[str, Any] | None = None
    for bus in players:
        info = _read_player(bus)
        if info["is_playing"] and info["title"]:
            return info
        if fallback is None and info["title"]:
            fallback = info
    if fallback is not None:
        return fallback
    return {
        "player": "",
        "title": "",
        "artist": "",
        "album": "",
        "is_playing": False,
        "position_ms": 0,
        "duration_ms": 0,
        "art_url": "",
        "art_key": "",
        "source": "none",
    }


def _fetch_art_bytes(art_url: str, art_key: str) -> bytes:
    if not art_url:
        return b""
    if _ART_CACHE["key"] == art_key and _ART_CACHE["data"]:
        return _ART_CACHE["data"]
    data = b""
    try:
        if art_url.startswith("file://"):
            path = Path(urllib.parse.unquote(urllib.parse.urlparse(art_url).path))
            if path.is_file():
                data = path.read_bytes()
        elif art_url.startswith(("http://", "https://")):
            with urllib.request.urlopen(art_url, timeout=4) as resp:
                data = resp.read(2 * 1024 * 1024)
    except Exception:
        data = b""
    if data:
        _ART_CACHE["key"] = art_key
        _ART_CACHE["data"] = data
    return data


def _send_control(action: str) -> bool:
    method = {"play_pause": "PlayPause", "next": "Next", "previous": "Previous"}.get(action)
    if not method:
        return False
    players = _list_mpris_players()
    if not players:
        return False
    active = _pick_active_player()
    target = f"org.mpris.MediaPlayer2.{active['player']}" if active["player"] else players[0]
    res = subprocess.run(
        [
            "gdbus", "call", "--session",
            "--dest", target,
            "--object-path", "/org/mpris/MediaPlayer2",
            "--method", f"org.mpris.MediaPlayer2.Player.{method}",
        ],
        capture_output=True,
        text=True,
        timeout=2.0,
        check=False,
    )
    return res.returncode == 0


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
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/now-playing":
            info = _pick_active_player()
            info.pop("art_url", None)
            self._send_json(200, info)
            return
        if parsed.path == "/api/art":
            info = _pick_active_player()
            data = _fetch_art_bytes(info["art_url"], info["art_key"])
            if not data:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if parsed.path == "/api/control":
            qs = urllib.parse.parse_qs(parsed.query)
            action = (qs.get("action") or [""])[0]
            ok = _send_control(action)
            self._send_json(200 if ok else 404, {"ok": ok, "action": action})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        self.do_GET()


def main() -> int:
    parser = argparse.ArgumentParser(description="Sung MPRIS -> HTTP LAN bridge for Pixel Watch")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Sung MPRIS bridge listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
