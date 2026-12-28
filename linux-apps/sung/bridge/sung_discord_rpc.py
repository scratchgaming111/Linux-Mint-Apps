#!/usr/bin/env python3
"""Discord Rich Presence bridge for Sung music player (MPRIS -> Discord IPC).

Monitors Sung via MPRIS on the session D-Bus and updates Discord's local IPC
socket using a Spotify-style "Listening to" activity (type 2), with album art
and live progress timestamps.

Works with native Discord, Flatpak Discord (com.discordapp.Discord), Snap
Discord, Vesktop, Canary, and PTB. Uses only the Python standard library plus
optional system python3-dbus (with gdbus fallback).
"""

from __future__ import annotations

import argparse
import dataclasses
import errno
import fcntl
import json
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

# Discord IPC opcodes
OP_HANDSHAKE = 0
OP_FRAME = 1
OP_CLOSE = 2
OP_PING = 3
OP_PONG = 4

# Discord Activity types & StatusDisplayTypes
ACTIVITY_LISTENING = 2
STATUS_DISPLAY_TYPES = {
    "app": 0,     # Listening to <Discord Application Name>
    "artist": 1,  # Listening to <Artist>
    "title": 2,   # Listening to <Song Title>
}

# Bounds & timing
MAX_IPC_FRAME_BYTES = 1024 * 1024
IPC_SOCKET_TIMEOUT_S = 3.0
IPC_RECONNECT_INTERVAL_S = 5.0
POSITION_DRIFT_THRESHOLD_S = 3.0
MIN_UPDATE_INTERVAL_S = 1.0
MAX_TEXT_LEN = 128
MAX_URL_LEN = 256
MAX_DISK_ART_CACHE = 512
MAX_MISS_CACHE = 256
ART_FETCH_TIMEOUT_S = 4.0

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "sung-next"
CONFIG_PATH = CONFIG_DIR / "discord.toml"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")) / "sung-next"
ART_CACHE_PATH = CACHE_DIR / "discord-art.json"

MPRIS_PREFIX = "org.mpris.MediaPlayer2."
MPRIS_PATH = "/org/mpris/MediaPlayer2"
MPRIS_PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
PROPS_IFACE = "org.freedesktop.DBus.Properties"
DBUS_SERVICE = "org.freedesktop.DBus"
DBUS_PATH = "/org/freedesktop/DBus"


@dataclasses.dataclass
class Config:
    enabled: bool = True
    client_id: str = ""
    status_display: str = "app"
    show_timestamps: bool = True
    show_when_paused: bool = True
    fetch_artwork: bool = True
    fallback_image: str = ""
    playing_small_image: str = ""
    paused_small_image: str = ""
    player_match: str = "sung"
    poll_interval: float = 2.0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Config:
        display = str(data.get("status_display", "app")).strip().lower()
        if display not in STATUS_DISPLAY_TYPES:
            display = "app"
        try:
            poll = float(data.get("poll_interval", 2.0))
        except (TypeError, ValueError):
            poll = 2.0
        poll = max(0.5, min(30.0, poll))

        return cls(
            enabled=bool(data.get("enabled", True)),
            client_id=str(data.get("client_id", "")).strip(),
            status_display=display,
            show_timestamps=bool(data.get("show_timestamps", True)),
            show_when_paused=bool(data.get("show_when_paused", True)),
            fetch_artwork=bool(data.get("fetch_artwork", True)),
            fallback_image=str(data.get("fallback_image", "")).strip(),
            playing_small_image=str(data.get("playing_small_image", "")).strip(),
            paused_small_image=str(data.get("paused_small_image", "")).strip(),
            player_match=str(data.get("player_match", "sung")).strip().lower(),
            poll_interval=poll,
        )


def _toml_str(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "")
    return f'"{escaped}"'


def render_config(cfg: Config) -> str:
    return (
        "# Sung Discord Rich Presence configuration\n"
        f"enabled = {'true' if cfg.enabled else 'false'}\n"
        "\n"
        "# Your Discord Application Client ID from https://discord.com/developers/applications\n"
        "# The Application's name appears in Discord (for example: \"Sung\").\n"
        f"client_id = {_toml_str(cfg.client_id)}\n"
        "\n"
        "# What appears in Discord's member list (\"Listening to ...\"):\n"
        "#   \"app\"    -> Listening to <Discord App Name>  (classic Spotify style)\n"
        "#   \"artist\" -> Listening to <Artist>\n"
        "#   \"title\"  -> Listening to <Song Title>\n"
        f"status_display = {_toml_str(cfg.status_display)}\n"
        "\n"
        "# Show live elapsed/remaining progress bar while playing\n"
        f"show_timestamps = {'true' if cfg.show_timestamps else 'false'}\n"
        "\n"
        "# Keep showing the song when paused (freezes progress bar)\n"
        f"show_when_paused = {'true' if cfg.show_when_paused else 'false'}\n"
        "\n"
        "# Look up HTTPS album cover art when Sung exposes a local file:// cover\n"
        "# (uses public iTunes Search API with local caching; no API key required)\n"
        f"fetch_artwork = {'true' if cfg.fetch_artwork else 'false'}\n"
        "\n"
        "# Optional Discord Developer Portal asset keys\n"
        f"fallback_image = {_toml_str(cfg.fallback_image)}\n"
        f"playing_small_image = {_toml_str(cfg.playing_small_image)}\n"
        f"paused_small_image = {_toml_str(cfg.paused_small_image)}\n"
        "\n"
        "# MPRIS bus name substring to match (default: \"sung\")\n"
        f"player_match = {_toml_str(cfg.player_match)}\n"
        "\n"
        "# Fallback poll interval in seconds (also checks for seeks/position drift)\n"
        f"poll_interval = {cfg.poll_interval:.1f}\n"
    )


def load_config(path: Path = CONFIG_PATH) -> Config:
    data: dict[str, Any] = {}
    if path.is_file():
        try:
            with path.open("rb") as fh:
                parsed = tomllib.load(fh)
            if isinstance(parsed, dict):
                data = parsed
        except (OSError, tomllib.TOMLDecodeError) as exc:
            _log(f"Warning: could not read {path}: {exc}", error=True)
    cfg = Config.from_dict(data)
    env_id = os.environ.get("SUNG_DISCORD_CLIENT_ID", "").strip()
    if env_id:
        cfg.client_id = env_id
    return cfg


def save_config(cfg: Config, path: Path = CONFIG_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = render_config(cfg)
    fd, tmp_name = tempfile.mkstemp(prefix=".discord-", suffix=".toml.tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def is_valid_client_id(value: str) -> bool:
    return bool(re.fullmatch(r"\d{17,22}", value.strip()))


def _log(msg: str, *, quiet: bool = False, error: bool = False) -> None:
    if quiet and not error:
        return
    stream = sys.stderr if error else sys.stdout
    print(f"[sung-discord-rpc] {msg}", file=stream, flush=True)


def _clamp_text(value: str, fallback: str = "") -> str:
    text = " ".join(value.split()).strip()
    if not text:
        text = fallback
    if not text:
        return ""
    if len(text) > MAX_TEXT_LEN:
        text = text[: MAX_TEXT_LEN - 1].rstrip() + "…"
    # Discord requires Rich Presence strings to be at least 2 characters long.
    if len(text) == 1:
        text = f"{text} "
    return text


def _is_remote_art_url(url: str) -> bool:
    return bool(url) and len(url) <= MAX_URL_LEN and url.startswith(("https://", "http://"))


def _art_cache_key(artist: str, title: str, album: str) -> str:
    parts = [p.strip().lower() for p in (artist, title, album)]
    return "|".join(parts)


class ArtworkCache:
    """Thread-safe, bounded HTTPS album art lookup backed by iTunes Search API."""

    def __init__(self, cache_path: Path = ART_CACHE_PATH) -> None:
        self._cache_path = cache_path
        self._lock = threading.Lock()
        self._hits: OrderedDict[str, str] = OrderedDict()
        self._misses: OrderedDict[str, float] = OrderedDict()
        self._pending: set[str] = set()
        self._loaded = False

    def _ensure_loaded_locked(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if not self._cache_path.is_file():
            return
        try:
            raw = json.loads(self._cache_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if isinstance(k, str) and isinstance(v, str) and _is_remote_art_url(v):
                        self._hits[k] = v
                while len(self._hits) > MAX_DISK_ART_CACHE:
                    self._hits.popitem(last=False)
        except (OSError, json.JSONDecodeError):
            pass

    def _persist_locked(self) -> None:
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(
                prefix=".discord-art-", suffix=".json.tmp", dir=str(self._cache_path.parent)
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(dict(self._hits), fh, ensure_ascii=False)
                    fh.flush()
                os.replace(tmp_name, self._cache_path)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
        except OSError:
            pass

    def get_cached(self, artist: str, title: str, album: str) -> str | None:
        key = _art_cache_key(artist, title, album)
        if not title:
            return ""
        with self._lock:
            self._ensure_loaded_locked()
            if key in self._hits:
                self._hits.move_to_end(key)
                return self._hits[key]
            miss_at = self._misses.get(key)
            if miss_at is not None and (time.monotonic() - miss_at) < 3600.0:
                return ""
        return None

    def fetch_async(
        self,
        artist: str,
        title: str,
        album: str,
        on_done: Callable[[], None],
    ) -> None:
        key = _art_cache_key(artist, title, album)
        if not title:
            return
        with self._lock:
            self._ensure_loaded_locked()
            if key in self._hits or key in self._pending:
                return
            miss_at = self._misses.get(key)
            if miss_at is not None and (time.monotonic() - miss_at) < 3600.0:
                return
            self._pending.add(key)

        def worker() -> None:
            url = _lookup_itunes_artwork(artist, title, album)
            changed = False
            with self._lock:
                self._pending.discard(key)
                if url and _is_remote_art_url(url):
                    self._hits[key] = url
                    self._hits.move_to_end(key)
                    while len(self._hits) > MAX_DISK_ART_CACHE:
                        self._hits.popitem(last=False)
                    self._misses.pop(key, None)
                    self._persist_locked()
                    changed = True
                else:
                    self._misses[key] = time.monotonic()
                    self._misses.move_to_end(key)
                    while len(self._misses) > MAX_MISS_CACHE:
                        self._misses.popitem(last=False)
            if changed:
                on_done()

        threading.Thread(target=worker, name="sung-discord-art", daemon=True).start()


def _normalize_match(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _pick_itunes_result(results: list[dict[str, Any]], artist: str, title: str, album: str) -> str:
    want_title = _normalize_match(title)
    want_artist = _normalize_match(artist.split(",")[0] if artist else "")
    want_album = _normalize_match(album)

    best_score = -1
    best_url = ""
    for item in results:
        if not isinstance(item, dict):
            continue
        raw_url = str(item.get("artworkUrl100", ""))
        if not raw_url.startswith(("https://", "http://")):
            continue
        # Upgrade Apple Music CDN thumbnail to 512x512 square cover.
        url = re.sub(r"/\d+x\d+bb\.(jpg|png|webp)$", r"/512x512bb.\1", raw_url)
        if not url.startswith("https://"):
            url = "https://" + url.removeprefix("http://")
        if not _is_remote_art_url(url):
            continue

        got_title = _normalize_match(str(item.get("trackName", "")))
        got_artist = _normalize_match(str(item.get("artistName", "")))
        got_album = _normalize_match(str(item.get("collectionName", "")))

        score = 0
        if want_title:
            if got_title == want_title:
                score += 6
            elif want_title in got_title or got_title in want_title:
                score += 3
        if want_artist:
            if got_artist == want_artist:
                score += 6
            elif want_artist in got_artist or got_artist in want_artist:
                score += 3
        if want_album and got_album:
            if got_album == want_album:
                score += 3
            elif want_album in got_album or got_album in want_album:
                score += 1

        if score > best_score:
            best_score = score
            best_url = url

    # Require at least a weak match if we searched with artist+title.
    if want_artist and want_title and best_score < 3:
        return ""
    return best_url


def _lookup_itunes_artwork(artist: str, title: str, album: str) -> str:
    query = " ".join(part for part in (artist.split(",")[0] if artist else "", title) if part.strip()).strip()
    if not query:
        return ""
    params = urllib.parse.urlencode({"term": query, "entity": "song", "limit": 5})
    req = urllib.request.Request(
        f"https://itunes.apple.com/search?{params}",
        headers={"User-Agent": "sung-discord-rpc/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=ART_FETCH_TIMEOUT_S) as resp:
            body = resp.read(256 * 1024)
        payload = json.loads(body.decode("utf-8", errors="replace"))
        results = payload.get("results")
        if isinstance(results, list):
            return _pick_itunes_result(results, artist, title, album)
    except (OSError, urllib.error.URLError, json.JSONDecodeError, ValueError):
        pass
    return ""


@dataclasses.dataclass(frozen=True)
class TrackState:
    bus_name: str
    status: str  # "Playing", "Paused", "Stopped"
    title: str
    artist: str
    album: str
    art_url: str
    track_id: str
    duration_s: float  # 0.0 when unknown
    position_s: float

    @property
    def identity_key(self) -> tuple[str, str, str, str, str, str, int]:
        return (
            self.status,
            self.title,
            self.artist,
            self.album,
            self.art_url,
            self.track_id,
            int(round(self.duration_s)),
        )


def _format_artists(raw: Any) -> str:
    if isinstance(raw, (list, tuple)):
        names = [str(item).strip() for item in raw if str(item).strip()]
        return ", ".join(names)
    return str(raw).strip() if raw is not None else ""


def _parse_dbus_state(bus_name: str, status: str, meta: dict[str, Any], pos_us: int) -> TrackState:
    title = str(meta.get("xesam:title", "")).strip()
    artist = _format_artists(meta.get("xesam:artist", []))
    album = str(meta.get("xesam:album", "")).strip()
    art_url = str(meta.get("mpris:artUrl", "")).strip()
    track_id = str(meta.get("mpris:trackid", "")).strip()
    try:
        length_us = int(meta.get("mpris:length", 0))
    except (TypeError, ValueError):
        length_us = 0
    duration_s = max(0.0, length_us / 1_000_000.0)
    position_s = max(0.0, pos_us / 1_000_000.0)
    if duration_s > 0.0:
        position_s = min(position_s, duration_s)
    return TrackState(
        bus_name=bus_name,
        status=status,
        title=title,
        artist=artist,
        album=album,
        art_url=art_url,
        track_id=track_id,
        duration_s=duration_s,
        position_s=position_s,
    )


def _gvariant_unescape(text: str) -> str:
    return text.replace("\\'", "'").replace("\\\\", "\\")


def _parse_gvariant_str(raw: str, key: str) -> str:
    pattern = rf"'{re.escape(key)}'\s*:\s*<(?:\[)?'((?:\\.|[^'\\])*)'"
    m = re.search(pattern, raw)
    return _gvariant_unescape(m.group(1)) if m else ""


def _parse_gvariant_str_list(raw: str, key: str) -> list[str]:
    m = re.search(rf"'{re.escape(key)}'\s*:\s*<\[(.*?)\]>", raw)
    if not m:
        single = _parse_gvariant_str(raw, key)
        return [single] if single else []
    return [_gvariant_unescape(s) for s in re.findall(r"'((?:\\.|[^'\\])*)'", m.group(1))]


def _parse_gvariant_int(raw: str, key: str) -> int:
    m = re.search(rf"'{re.escape(key)}'\s*:\s*<(?:int64 |uint64 )?(-?\d+)>", raw)
    return int(m.group(1)) if m else 0


class MprisReader:
    """Reads Sung playback state from MPRIS via python3-dbus, falling back to gdbus."""

    def __init__(self, player_match: str = "sung") -> None:
        self._player_match = player_match.strip().lower() or "sung"
        self._dbus: Any = None
        self._bus: Any = None
        self._tried_dbus = False

    def _get_bus(self) -> Any:
        if not self._tried_dbus:
            self._tried_dbus = True
            try:
                import dbus  # type: ignore[import-not-found]
                self._dbus = dbus
            except ImportError:
                self._dbus = None
        if self._dbus is None:
            return None
        if self._bus is None:
            try:
                self._bus = self._dbus.SessionBus()
            except self._dbus.DBusException:
                self._bus = None
        return self._bus

    def read(self) -> TrackState | None:
        bus = self._get_bus()
        if bus is not None:
            try:
                return self._read_dbus(bus)
            except self._dbus.DBusException:
                self._bus = None
                return None
        return self._read_gdbus()

    def _matches(self, name: str) -> bool:
        if not name.startswith(MPRIS_PREFIX):
            return False
        short = name.removeprefix(MPRIS_PREFIX).lower()
        return self._player_match in short

    def _read_dbus(self, bus: Any) -> TrackState | None:
        dbus_obj = bus.get_object(DBUS_SERVICE, DBUS_PATH)
        names = dbus_obj.ListNames(dbus_interface=DBUS_SERVICE)
        candidates = sorted(
            (str(n) for n in names if self._matches(str(n))),
            key=lambda n: (0 if "sung-next" in n.lower() else 1, n),
        )
        fallback: TrackState | None = None
        for name in candidates:
            try:
                obj = bus.get_object(name, MPRIS_PATH)
                props = self._dbus.Interface(obj, PROPS_IFACE)
                status = str(props.Get(MPRIS_PLAYER_IFACE, "PlaybackStatus"))
                raw_meta = props.Get(MPRIS_PLAYER_IFACE, "Metadata")
                meta = {str(k): v for k, v in raw_meta.items()}
                try:
                    pos_us = int(props.Get(MPRIS_PLAYER_IFACE, "Position"))
                except self._dbus.DBusException:
                    pos_us = 0
                state = _parse_dbus_state(name, status, meta, pos_us)
            except self._dbus.DBusException:
                continue
            if state.status == "Playing" and state.title:
                return state
            if fallback is None and state.title:
                fallback = state
        return fallback

    def _gdbus_call(self, args: list[str]) -> str:
        try:
            res = subprocess.run(
                ["gdbus", "call", "--session", *args],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            return res.stdout if res.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            return ""

    def _read_gdbus(self) -> TrackState | None:
        out = self._gdbus_call([
            "--dest", DBUS_SERVICE,
            "--object-path", DBUS_PATH,
            "--method", f"{DBUS_SERVICE}.ListNames",
        ])
        all_names = re.findall(r"org\.mpris\.MediaPlayer2\.[A-Za-z0-9_.\-]+", out)
        candidates = sorted(
            (n for n in all_names if self._matches(n)),
            key=lambda n: (0 if "sung-next" in n.lower() else 1, n),
        )
        fallback: TrackState | None = None
        for name in candidates:
            status_raw = self._gdbus_call([
                "--dest", name,
                "--object-path", MPRIS_PATH,
                "--method", f"{PROPS_IFACE}.Get",
                MPRIS_PLAYER_IFACE, "PlaybackStatus",
            ])
            if "'Playing'" in status_raw:
                status = "Playing"
            elif "'Paused'" in status_raw:
                status = "Paused"
            else:
                status = "Stopped"
            meta_raw = self._gdbus_call([
                "--dest", name,
                "--object-path", MPRIS_PATH,
                "--method", f"{PROPS_IFACE}.Get",
                MPRIS_PLAYER_IFACE, "Metadata",
            ])
            pos_raw = self._gdbus_call([
                "--dest", name,
                "--object-path", MPRIS_PATH,
                "--method", f"{PROPS_IFACE}.Get",
                MPRIS_PLAYER_IFACE, "Position",
            ])
            pm = re.search(r"(?:int64 |uint64 )?(-?\d+)", pos_raw)
            meta = {
                "xesam:title": _parse_gvariant_str(meta_raw, "xesam:title"),
                "xesam:artist": _parse_gvariant_str_list(meta_raw, "xesam:artist"),
                "xesam:album": _parse_gvariant_str(meta_raw, "xesam:album"),
                "mpris:artUrl": _parse_gvariant_str(meta_raw, "mpris:artUrl"),
                "mpris:trackid": _parse_gvariant_str(meta_raw, "mpris:trackid"),
                "mpris:length": _parse_gvariant_int(meta_raw, "mpris:length"),
            }
            state = _parse_dbus_state(name, status, meta, int(pm.group(1)) if pm else 0)
            if state.status == "Playing" and state.title:
                return state
            if fallback is None and state.title:
                fallback = state
        return fallback


def find_discord_ipc_sockets() -> list[Path]:
    """Return existing Discord IPC Unix domain sockets (native, Flatpak, Snap, Vesktop)."""
    explicit = os.environ.get("SUNG_DISCORD_IPC", "").strip()
    if explicit:
        path = Path(explicit)
        return [path] if path.exists() else []

    roots: list[Path] = []
    for var in ("XDG_RUNTIME_DIR", "TMPDIR", "TMP", "TEMP"):
        val = os.environ.get(var, "").strip()
        if val:
            roots.append(Path(val))
    roots.append(Path("/tmp"))

    # Deduplicate while preserving priority order.
    unique_roots: list[Path] = []
    seen_roots: set[str] = set()
    for root in roots:
        key = str(root)
        if key not in seen_roots:
            seen_roots.add(key)
            unique_roots.append(root)

    subdirs = (
        "",
        "app/com.discordapp.Discord",
        "app/dev.vencord.Vesktop",
        "app/com.discordapp.DiscordCanary",
        "app/com.discordapp.DiscordPTB",
        "snap.discord",
    )

    found: list[Path] = []
    seen_paths: set[str] = set()
    for root in unique_roots:
        for sub in subdirs:
            base = root / sub if sub else root
            for idx in range(10):
                candidate = base / f"discord-ipc-{idx}"
                ckey = str(candidate)
                if ckey in seen_paths:
                    continue
                if candidate.exists():
                    seen_paths.add(ckey)
                    found.append(candidate)
    return found


class DiscordIpcError(Exception):
    """Raised when Discord IPC handshake or RPC frame fails."""


class DiscordIpcClient:
    """Minimal, zero-dependency Discord local Unix socket IPC client."""

    def __init__(self, client_id: str) -> None:
        self.client_id = client_id
        self.socket_path: Path | None = None
        self._sock: socket.socket | None = None
        self.supports_status_display_type = True

    @property
    def connected(self) -> bool:
        return self._sock is not None

    def connect(self) -> None:
        self.close()
        sockets = find_discord_ipc_sockets()
        if not sockets:
            raise DiscordIpcError("Discord IPC socket not found (is Discord running?)")

        last_err: Exception | None = None
        for path in sockets:
            sock: socket.socket | None = None
            try:
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.settimeout(IPC_SOCKET_TIMEOUT_S)
                sock.connect(str(path))
                self._sock = sock
                self.socket_path = path
                self._send_frame(OP_HANDSHAKE, {"v": 1, "client_id": self.client_id})
                op, data = self._recv_frame()
                if op == OP_CLOSE:
                    msg = str(data.get("message", "connection closed by Discord"))
                    raise DiscordIpcError(f"Discord rejected handshake: {msg}")
                if data.get("evt") == "ERROR":
                    err = data.get("data", {})
                    msg = err.get("message", err) if isinstance(err, dict) else err
                    raise DiscordIpcError(f"Discord error: {msg}")
                return
            except (OSError, DiscordIpcError, ValueError) as exc:
                last_err = exc
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
                self._sock = None
                self.socket_path = None
        raise DiscordIpcError(str(last_err) if last_err else "Could not connect to Discord")

    def close(self) -> None:
        sock = self._sock
        self._sock = None
        self.socket_path = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _send_frame(self, opcode: int, payload: dict[str, Any]) -> None:
        if self._sock is None:
            raise DiscordIpcError("Not connected")
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        header = struct.pack("<II", opcode, len(raw))
        self._sock.sendall(header + raw)

    def _recv_exact(self, count: int) -> bytes:
        if self._sock is None:
            raise DiscordIpcError("Not connected")
        buf = bytearray()
        while len(buf) < count:
            chunk = self._sock.recv(count - len(buf))
            if not chunk:
                raise DiscordIpcError("Discord closed IPC connection")
            buf.extend(chunk)
        return bytes(buf)

    def _recv_frame(self) -> tuple[int, dict[str, Any]]:
        for _ in range(8):
            header = self._recv_exact(8)
            opcode, length = struct.unpack("<II", header)
            if length > MAX_IPC_FRAME_BYTES:
                raise DiscordIpcError(f"Discord IPC frame too large ({length} bytes)")
            body = self._recv_exact(length) if length > 0 else b"{}"
            data = json.loads(body.decode("utf-8", errors="replace"))
            if not isinstance(data, dict):
                data = {}
            if opcode == OP_PING:
                self._send_frame(OP_PONG, data)
                continue
            if opcode == OP_PONG:
                continue
            return opcode, data
        raise DiscordIpcError("Too many control frames received from Discord")

    def set_activity(self, activity: dict[str, Any] | None) -> dict[str, Any]:
        payload_activity = dict(activity) if activity is not None else None
        if payload_activity is not None and not self.supports_status_display_type:
            payload_activity.pop("status_display_type", None)

        nonce = str(uuid.uuid4())
        self._send_frame(
            OP_FRAME,
            {
                "cmd": "SET_ACTIVITY",
                "args": {
                    "pid": os.getpid(),
                    "activity": payload_activity,
                },
                "nonce": nonce,
            },
        )
        # Read until matching nonce response.
        for _ in range(8):
            op, data = self._recv_frame()
            if op == OP_CLOSE:
                raise DiscordIpcError(str(data.get("message", "Discord closed IPC connection")))
            if data.get("nonce") not in (None, nonce):
                continue
            if data.get("evt") == "ERROR":
                err = data.get("data", {})
                msg = str(err.get("message", err) if isinstance(err, dict) else err)
                if (
                    payload_activity is not None
                    and "status_display_type" in payload_activity
                    and "status_display_type" in msg
                ):
                    self.supports_status_display_type = False
                    return self.set_activity(activity)
                raise DiscordIpcError(f"SET_ACTIVITY failed: {msg}")
            return data
        raise DiscordIpcError("Did not receive SET_ACTIVITY response from Discord")

    def clear_activity(self) -> None:
        if self.connected:
            self.set_activity(None)


def build_activity(
    state: TrackState,
    cfg: Config,
    art_url: str,
    now_s: float | None = None,
) -> dict[str, Any] | None:
    """Build a Discord Listening (type 2) Rich Presence activity dict."""
    if not state.title:
        return None
    if state.status == "Stopped":
        return None
    if state.status == "Paused" and not cfg.show_when_paused:
        return None

    now = time.time() if now_s is None else now_s
    is_playing = state.status == "Playing"

    activity: dict[str, Any] = {
        "type": ACTIVITY_LISTENING,
        "status_display_type": STATUS_DISPLAY_TYPES.get(cfg.status_display, 0),
        "details": _clamp_text(state.title, "Unknown track"),
    }

    if state.artist:
        activity["state"] = _clamp_text(state.artist)

    assets: dict[str, str] = {}
    if _is_remote_art_url(art_url):
        assets["large_image"] = art_url
    elif cfg.fallback_image:
        assets["large_image"] = cfg.fallback_image

    if is_playing:
        large_text = _clamp_text(state.album, "Sung")
        if large_text:
            assets["large_text"] = large_text
        if cfg.playing_small_image:
            assets["small_image"] = cfg.playing_small_image
            assets["small_text"] = "Playing"
    else:
        album_label = f"{state.album} (Paused)" if state.album else "Paused"
        assets["large_text"] = _clamp_text(album_label, "Paused")
        if cfg.paused_small_image:
            assets["small_image"] = cfg.paused_small_image
            assets["small_text"] = "Paused"
        elif not state.artist:
            activity["state"] = "Paused"

    if assets:
        activity["assets"] = assets

    if is_playing and cfg.show_timestamps:
        start_s = int(round(now - max(0.0, state.position_s)))
        timestamps: dict[str, int] = {"start": start_s}
        if state.duration_s > 0.0:
            end_s = int(round(start_s + state.duration_s))
            if end_s > start_s:
                timestamps["end"] = end_s
        activity["timestamps"] = timestamps

    return activity


def _lock_path() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if runtime:
        return Path(runtime) / "sung-discord-rpc.lock"
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return CACHE_DIR / "discord-rpc.lock"


def _acquire_single_instance_lock() -> Any | None:
    path = _lock_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fh = path.open("a+", encoding="utf-8")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        fh.seek(0)
        fh.truncate()
        fh.write(f"{os.getpid()}\n")
        fh.flush()
        return fh
    except BlockingIOError:
        return None
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EAGAIN):
            return None
        return None


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _resolve_art_url(
    state: TrackState,
    cfg: Config,
    art_cache: ArtworkCache,
    wake: threading.Event,
) -> str:
    if _is_remote_art_url(state.art_url):
        return state.art_url
    if not cfg.fetch_artwork or not state.title:
        return ""
    cached = art_cache.get_cached(state.artist, state.title, state.album)
    if cached is not None:
        return cached
    art_cache.fetch_async(state.artist, state.title, state.album, wake.set)
    return ""


def _print_setup_help(quiet: bool = False) -> None:
    if quiet:
        return
    print(
        "Discord Rich Presence is not configured with a Client ID yet.\n"
        "\n"
        "One-time setup (~60 seconds):\n"
        "  1. Open https://discord.com/developers/applications\n"
        "  2. Click 'New Application' and name it 'Sung' (or 'Sung Music').\n"
        "  3. Copy the 'Application ID' from General Information.\n"
        "  4. Run:\n"
        "       sung-discord-rpc --setup <APPLICATION_ID>\n"
        "\n"
        "After that, Discord status updates automatically whenever you launch Sung.\n"
        f"Config file: {CONFIG_PATH}"
    )


def run_daemon(
    *,
    watch_pid: int | None = None,
    quiet: bool = False,
) -> int:
    cfg = load_config()
    if not cfg.enabled:
        _log("Disabled in config; exiting.", quiet=quiet)
        return 0
    if not cfg.client_id:
        _print_setup_help(quiet=quiet)
        return 0 if quiet else 2
    if not is_valid_client_id(cfg.client_id):
        _log(f"Invalid client_id in {CONFIG_PATH}; expected 17-22 digits.", error=True)
        return 2

    lock_fh = _acquire_single_instance_lock()
    if lock_fh is None:
        _log("Another sung-discord-rpc instance is already running.", quiet=quiet)
        return 0

    stop_event = threading.Event()
    wake_event = threading.Event()

    def handle_signal(_signum: int, _frame: Any) -> None:
        stop_event.set()
        wake_event.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    reader = MprisReader(cfg.player_match)
    ipc = DiscordIpcClient(cfg.client_id)
    art_cache = ArtworkCache()

    last_identity: tuple[Any, ...] | None = None
    last_art_sent: str = ""
    last_start_epoch: float | None = None
    last_sent_at: float = 0.0
    last_connect_attempt: float = 0.0
    last_error_msg: str = ""
    config_mtime = CONFIG_PATH.stat().st_mtime if CONFIG_PATH.is_file() else 0.0

    _log(f"Watching MPRIS player matching '{cfg.player_match}'...", quiet=quiet)

    try:
        while not stop_event.is_set():
            if watch_pid is not None and not _pid_alive(watch_pid):
                break

            # Hot-reload config when modified on disk.
            try:
                cur_mtime = CONFIG_PATH.stat().st_mtime if CONFIG_PATH.is_file() else 0.0
            except OSError:
                cur_mtime = 0.0
            if cur_mtime != config_mtime:
                config_mtime = cur_mtime
                new_cfg = load_config()
                if not new_cfg.enabled or not is_valid_client_id(new_cfg.client_id):
                    _log("Config disabled or client_id cleared; exiting.", quiet=quiet)
                    break
                if new_cfg.client_id != cfg.client_id:
                    ipc.close()
                    ipc = DiscordIpcClient(new_cfg.client_id)
                if new_cfg.player_match != cfg.player_match:
                    reader = MprisReader(new_cfg.player_match)
                cfg = new_cfg
                last_identity = None

            state = reader.read()
            now_mono = time.monotonic()
            now_epoch = time.time()

            # Ensure Discord connection when we have something to show.
            want_activity = (
                state is not None
                and bool(state.title)
                and state.status != "Stopped"
                and (state.status == "Playing" or cfg.show_when_paused)
            )

            if want_activity and not ipc.connected:
                if (now_mono - last_connect_attempt) >= IPC_RECONNECT_INTERVAL_S:
                    last_connect_attempt = now_mono
                    try:
                        ipc.connect()
                        last_error_msg = ""
                        last_identity = None
                        _log(f"Connected to Discord IPC at {ipc.socket_path}", quiet=quiet)
                    except DiscordIpcError as exc:
                        msg = str(exc)
                        if msg != last_error_msg:
                            _log(f"Waiting for Discord: {msg}", quiet=quiet)
                            last_error_msg = msg

            if ipc.connected:
                if not want_activity:
                    if last_identity is not None:
                        try:
                            ipc.clear_activity()
                            last_identity = None
                            last_art_sent = ""
                            last_start_epoch = None
                            last_sent_at = now_mono
                            _log("Cleared Discord activity.", quiet=quiet)
                        except (DiscordIpcError, OSError) as exc:
                            _log(f"Discord disconnected: {exc}", quiet=quiet)
                            ipc.close()
                else:
                    assert state is not None
                    art_url = _resolve_art_url(state, cfg, art_cache, wake_event)
                    identity = state.identity_key
                    need_update = (identity != last_identity) or (art_url != last_art_sent)

                    if not need_update and state.status == "Playing" and cfg.show_timestamps and last_start_epoch is not None:
                        expected_pos = now_epoch - last_start_epoch
                        if abs(expected_pos - state.position_s) >= POSITION_DRIFT_THRESHOLD_S:
                            need_update = True

                    if need_update and (now_mono - last_sent_at) >= MIN_UPDATE_INTERVAL_S:
                        activity = build_activity(state, cfg, art_url, now_s=now_epoch)
                        try:
                            ipc.set_activity(activity)
                            last_identity = identity
                            last_art_sent = art_url
                            last_sent_at = now_mono
                            if activity and "timestamps" in activity:
                                last_start_epoch = float(activity["timestamps"]["start"])
                            else:
                                last_start_epoch = None
                            _log(
                                f"{state.status}: {state.title}"
                                + (f" — {state.artist}" if state.artist else ""),
                                quiet=quiet,
                            )
                        except (DiscordIpcError, OSError) as exc:
                            _log(f"Discord disconnected: {exc}", quiet=quiet)
                            ipc.close()
                            last_identity = None
                            last_connect_attempt = now_mono

            wait_s = cfg.poll_interval
            if watch_pid is not None:
                wait_s = min(wait_s, 0.5)
            wake_event.wait(timeout=wait_s)
            wake_event.clear()
    finally:
        if ipc.connected:
            try:
                ipc.clear_activity()
            except (DiscordIpcError, OSError):
                pass
            ipc.close()
        try:
            lock_fh.close()
        except OSError:
            pass
    return 0


def cmd_status() -> int:
    cfg = load_config()
    sockets = find_discord_ipc_sockets()
    state = MprisReader(cfg.player_match).read()

    print(f"Config:         {CONFIG_PATH} ({'exists' if CONFIG_PATH.is_file() else 'not created yet'})")
    print(f"Enabled:        {cfg.enabled}")
    print(f"Client ID:      {cfg.client_id or '(not set)'}")
    print(f"Status display: {cfg.status_display}")
    print(f"Timestamps:     {cfg.show_timestamps}")
    print(f"Show paused:    {cfg.show_when_paused}")
    print(f"Fetch artwork:  {cfg.fetch_artwork}")
    if sockets:
        print(f"Discord IPC:    found ({sockets[0]})")
    else:
        print("Discord IPC:    not found (start Discord desktop app or Flatpak Discord)")
    if state:
        extra = f" — {state.artist}" if state.artist else ""
        print(f"Sung MPRIS:     {state.status}: {state.title}{extra} [{state.bus_name}]")
    else:
        print("Sung MPRIS:     no matching player active")
    return 0


def cmd_test() -> int:
    cfg = load_config()
    if not is_valid_client_id(cfg.client_id):
        _print_setup_help(quiet=False)
        return 2
    ipc = DiscordIpcClient(cfg.client_id)
    try:
        ipc.connect()
        print(f"Connected to Discord IPC: {ipc.socket_path}")
        state = MprisReader(cfg.player_match).read()
        if state and state.title and state.status != "Stopped":
            art_url = state.art_url if _is_remote_art_url(state.art_url) else ""
            if not art_url and cfg.fetch_artwork:
                art_url = _lookup_itunes_artwork(state.artist, state.title, state.album)
            activity = build_activity(state, cfg, art_url)
        else:
            sample = TrackState(
                bus_name="test",
                status="Playing",
                title="Sung Discord Test",
                artist="Sung Music Player",
                album="Rich Presence Connected",
                art_url="",
                track_id="/test",
                duration_s=180.0,
                position_s=12.0,
            )
            activity = build_activity(sample, cfg, "")
        ipc.set_activity(activity)
        print("Sent test activity! Check your Discord profile (will clear in 15 seconds, Ctrl+C to stop early).")
        try:
            time.sleep(15)
        except KeyboardInterrupt:
            pass
        ipc.clear_activity()
        print("Cleared test activity.")
        return 0
    except DiscordIpcError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        ipc.close()


def _parse_bool_toggle(value: str) -> bool:
    norm = value.strip().lower()
    if norm in ("on", "true", "1", "yes"):
        return True
    if norm in ("off", "false", "0", "no"):
        return False
    raise argparse.ArgumentTypeError("expected 'on' or 'off'")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sung-discord-rpc",
        description="Discord Rich Presence ('Listening to') bridge for Sung music player",
    )
    parser.add_argument("--watch-pid", type=int, default=None, help="Exit when the given PID exits")
    parser.add_argument("--quiet", action="store_true", help="Suppress routine status logs")
    parser.add_argument("--status", action="store_true", help="Show config, Discord IPC, and MPRIS status")
    parser.add_argument("--config", action="store_true", help="Print the current configuration")
    parser.add_argument("--test", action="store_true", help="Send a 15-second test presence to Discord")
    parser.add_argument("--setup", metavar="CLIENT_ID", help="Save your Discord Application ID and enable integration")
    parser.add_argument("--enable", action="store_true", help="Enable Discord Rich Presence")
    parser.add_argument("--disable", action="store_true", help="Disable Discord Rich Presence")
    parser.add_argument("--display", choices=tuple(STATUS_DISPLAY_TYPES), help="Member list text: app, artist, or title")
    parser.add_argument("--artwork", type=_parse_bool_toggle, metavar="on|off", help="Enable or disable HTTPS cover art lookup")
    parser.add_argument("--timestamps", type=_parse_bool_toggle, metavar="on|off", help="Enable or disable live progress bar")
    parser.add_argument("--paused", type=_parse_bool_toggle, metavar="on|off", help="Show or hide status when paused")
    args = parser.parse_args(argv)

    updated = False
    cfg = load_config()
    if args.setup is not None:
        cid = args.setup.strip()
        if not is_valid_client_id(cid):
            print("Error: CLIENT_ID must be a numeric Discord Application ID (17-22 digits).", file=sys.stderr)
            return 2
        cfg.client_id = cid
        cfg.enabled = True
        updated = True
    if args.enable:
        cfg.enabled = True
        updated = True
    if args.disable:
        cfg.enabled = False
        updated = True
    if args.display is not None:
        cfg.status_display = args.display
        updated = True
    if args.artwork is not None:
        cfg.fetch_artwork = args.artwork
        updated = True
    if args.timestamps is not None:
        cfg.show_timestamps = args.timestamps
        updated = True
    if args.paused is not None:
        cfg.show_when_paused = args.paused
        updated = True

    if updated:
        save_config(cfg)
        print(f"Saved Discord settings to {CONFIG_PATH}")
        if args.setup is not None:
            print("Discord Rich Presence is enabled! Launch Sung (or run `sung-discord-rpc --test` to verify).")
        return 0

    if args.config:
        print(f"# {CONFIG_PATH}")
        print(render_config(cfg), end="")
        return 0
    if args.status:
        return cmd_status()
    if args.test:
        return cmd_test()

    return run_daemon(watch_pid=args.watch_pid, quiet=args.quiet)


if __name__ == "__main__":
    raise SystemExit(main())
