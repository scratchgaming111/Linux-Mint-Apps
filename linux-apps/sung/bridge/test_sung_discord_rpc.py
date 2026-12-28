#!/usr/bin/env python3
"""Unit and mock-IPC tests for sung_discord_rpc.py."""

from __future__ import annotations

import json
import os
import socket
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sung_discord_rpc as rpc  # noqa: E402


class ConfigTests(unittest.TestCase):
    def test_roundtrip_and_escaping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "discord.toml"
            cfg = rpc.Config(
                enabled=True,
                client_id="123456789012345678",
                status_display="artist",
                show_timestamps=True,
                show_when_paused=False,
                fetch_artwork=True,
                fallback_image='sung "logo" \\ alt',
                playing_small_image="play",
                paused_small_image="pause",
                player_match="sung",
                poll_interval=1.5,
            )
            rpc.save_config(cfg, path)
            loaded = rpc.load_config(path)
            self.assertEqual(loaded, cfg)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_invalid_values_clamped(self) -> None:
        cfg = rpc.Config.from_dict({"status_display": "bogus", "poll_interval": 0.01})
        self.assertEqual(cfg.status_display, "app")
        self.assertEqual(cfg.poll_interval, 0.5)

    def test_client_id_validation(self) -> None:
        self.assertTrue(rpc.is_valid_client_id("123456789012345678"))
        self.assertFalse(rpc.is_valid_client_id("abc"))
        self.assertFalse(rpc.is_valid_client_id("12345"))


class ActivityTests(unittest.TestCase):
    def test_playing_activity_with_timestamps_and_art(self) -> None:
        state = rpc.TrackState(
            bus_name="org.mpris.MediaPlayer2.sung-next",
            status="Playing",
            title="Midnight City",
            artist="M83",
            album="Hurry Up, We're Dreaming",
            art_url="file:///home/linux/.cache/sung-next/cover.jpg",
            track_id="/track/1",
            duration_s=243.0,
            position_s=43.0,
        )
        cfg = rpc.Config(status_display="title", show_timestamps=True)
        art = "https://is1-ssl.mzstatic.com/image/thumb/cover/512x512bb.jpg"
        act = rpc.build_activity(state, cfg, art, now_s=1_700_000_100.0)
        assert act is not None
        self.assertEqual(act["type"], 2)
        self.assertEqual(act["status_display_type"], 2)
        self.assertEqual(act["details"], "Midnight City")
        self.assertEqual(act["state"], "M83")
        self.assertEqual(act["assets"]["large_image"], art)
        self.assertEqual(act["assets"]["large_text"], "Hurry Up, We're Dreaming")
        self.assertEqual(act["timestamps"], {"start": 1_700_000_057, "end": 1_700_000_300})

    def test_never_sends_file_url_as_large_image(self) -> None:
        state = rpc.TrackState(
            bus_name="org.mpris.MediaPlayer2.sung-next",
            status="Playing",
            title="Local Song",
            artist="Local Artist",
            album="",
            art_url="file:///tmp/cover.png",
            track_id="/track/2",
            duration_s=120.0,
            position_s=0.0,
        )
        act = rpc.build_activity(state, rpc.Config(), "file:///tmp/cover.png", now_s=1000.0)
        assert act is not None
        self.assertNotIn("large_image", act.get("assets", {}))

    def test_unknown_duration_sends_start_only(self) -> None:
        state = rpc.TrackState(
            bus_name="org.mpris.MediaPlayer2.sung-next",
            status="Playing",
            title="Live Stream",
            artist="Radio",
            album="",
            art_url="",
            track_id="/track/3",
            duration_s=0.0,
            position_s=30.0,
        )
        act = rpc.build_activity(state, rpc.Config(), "", now_s=1000.0)
        assert act is not None
        self.assertEqual(act["timestamps"], {"start": 970})

    def test_paused_and_stopped_behavior(self) -> None:
        paused = rpc.TrackState(
            bus_name="org.mpris.MediaPlayer2.sung-next",
            status="Paused",
            title="Calm Song",
            artist="Artist",
            album="Quiet Album",
            art_url="",
            track_id="/track/4",
            duration_s=200.0,
            position_s=50.0,
        )
        act = rpc.build_activity(paused, rpc.Config(show_when_paused=True), "")
        assert act is not None
        self.assertNotIn("timestamps", act)
        self.assertEqual(act["assets"]["large_text"], "Quiet Album (Paused)")
        self.assertIsNone(rpc.build_activity(paused, rpc.Config(show_when_paused=False), ""))

        stopped = rpc.TrackState(**{**paused.__dict__, "status": "Stopped"})
        self.assertIsNone(rpc.build_activity(stopped, rpc.Config(), ""))

    def test_text_bounds(self) -> None:
        state = rpc.TrackState(
            bus_name="org.mpris.MediaPlayer2.sung-next",
            status="Playing",
            title="X",
            artist="A" * 200,
            album="",
            art_url="",
            track_id="/track/5",
            duration_s=60.0,
            position_s=0.0,
        )
        act = rpc.build_activity(state, rpc.Config(), "")
        assert act is not None
        self.assertGreaterEqual(len(act["details"]), 2)
        self.assertEqual(len(act["state"]), rpc.MAX_TEXT_LEN)
        self.assertTrue(act["state"].endswith("…"))


class ArtworkTests(unittest.TestCase):
    def test_pick_best_itunes_result_and_upgrade_resolution(self) -> None:
        results = [
            {
                "trackName": "Midnight City (Acoustic Cover)",
                "artistName": "Someone Else",
                "collectionName": "Covers",
                "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/a/100x100bb.jpg",
            },
            {
                "trackName": "Midnight City",
                "artistName": "M83",
                "collectionName": "Hurry Up, We're Dreaming",
                "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/b/100x100bb.jpg",
            },
        ]
        url = rpc._pick_itunes_result(results, "M83", "Midnight City", "Hurry Up, We're Dreaming")
        self.assertEqual(url, "https://is1-ssl.mzstatic.com/image/thumb/b/512x512bb.jpg")

    def test_rejects_unrelated_match(self) -> None:
        results = [
            {
                "trackName": "Completely Different",
                "artistName": "Other Band",
                "collectionName": "Other Album",
                "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/x/100x100bb.jpg",
            }
        ]
        self.assertEqual(rpc._pick_itunes_result(results, "M83", "Midnight City", ""), "")

    def test_cache_persists_hits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / "discord-art.json"
            cache = rpc.ArtworkCache(cache_file)
            key = rpc._art_cache_key("M83", "Midnight City", "HUWD")
            url = "https://is1-ssl.mzstatic.com/image/thumb/b/512x512bb.jpg"
            with cache._lock:
                cache._ensure_loaded_locked()
                cache._hits[key] = url
                cache._persist_locked()
            reloaded = rpc.ArtworkCache(cache_file)
            self.assertEqual(reloaded.get_cached("M83", "Midnight City", "HUWD"), url)


class GVariantTests(unittest.TestCase):
    def test_apostrophes_and_artist_list(self) -> None:
        raw = (
            "(<{'xesam:title': <\"Don't\">, 'xesam:artist': <['Journey', 'Steve Perry']>, "
            "'mpris:length': <int64 250000000>, 'xesam:album': <'Escape'>}>,)"
        )
        self.assertEqual(rpc._parse_gvariant_str_list(raw, "xesam:artist"), ["Journey", "Steve Perry"])
        self.assertEqual(rpc._parse_gvariant_int(raw, "mpris:length"), 250_000_000)
        self.assertEqual(rpc._parse_gvariant_str(raw, "xesam:album"), "Escape")

        escaped = "({'xesam:title': <'Don\\'t Stop Believin\\''>},)"
        self.assertEqual(rpc._parse_gvariant_str(escaped, "xesam:title"), "Don't Stop Believin'")


class SocketDiscoveryAndIpcTests(unittest.TestCase):
    def test_finds_flatpak_discord_socket(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            flatpak_dir = Path(tmp) / "app" / "com.discordapp.Discord"
            flatpak_dir.mkdir(parents=True)
            sock_path = flatpak_dir / "discord-ipc-0"
            sock_path.touch()
            old_env = os.environ.copy()
            try:
                os.environ["XDG_RUNTIME_DIR"] = tmp
                os.environ.pop("SUNG_DISCORD_IPC", None)
                found = rpc.find_discord_ipc_sockets()
                self.assertIn(sock_path, found)
            finally:
                os.environ.clear()
                os.environ.update(old_env)

    def test_ipc_handshake_ping_pong_fallback_and_clear(self) -> None:
        received_frames: list[tuple[int, dict[str, object]]] = []
        ready = threading.Event()

        with tempfile.TemporaryDirectory() as tmp:
            sock_path = Path(tmp) / "discord-ipc-0"
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server.bind(str(sock_path))
            server.listen(1)

            def recv_frame(conn: socket.socket) -> tuple[int, dict[str, object]]:
                hdr = conn.recv(8)
                op, length = struct.unpack("<II", hdr)
                body = b""
                while len(body) < length:
                    body += conn.recv(length - len(body))
                return op, json.loads(body.decode("utf-8"))

            def send_frame(conn: socket.socket, op: int, payload: dict[str, object]) -> None:
                raw = json.dumps(payload).encode("utf-8")
                conn.sendall(struct.pack("<II", op, len(raw)) + raw)

            def serve() -> None:
                ready.set()
                conn, _ = server.accept()
                try:
                    # 1. Handshake
                    op, msg = recv_frame(conn)
                    received_frames.append((op, msg))
                    send_frame(conn, rpc.OP_FRAME, {"cmd": "DISPATCH", "evt": "READY", "data": {}})

                    # 2. SET_ACTIVITY -> send PING first, verify PONG, then reject status_display_type
                    op, msg = recv_frame(conn)
                    received_frames.append((op, msg))
                    nonce = msg["nonce"]
                    send_frame(conn, rpc.OP_PING, {"ping": 1})
                    pong_op, pong_msg = recv_frame(conn)
                    received_frames.append((pong_op, pong_msg))
                    send_frame(
                        conn,
                        rpc.OP_FRAME,
                        {
                            "cmd": "SET_ACTIVITY",
                            "evt": "ERROR",
                            "nonce": nonce,
                            "data": {"message": "Unknown field status_display_type"},
                        },
                    )

                    # 3. Retry without status_display_type succeeds
                    op, msg = recv_frame(conn)
                    received_frames.append((op, msg))
                    send_frame(conn, rpc.OP_FRAME, {"cmd": "SET_ACTIVITY", "evt": None, "nonce": msg["nonce"], "data": {}})

                    # 4. Clear activity
                    op, msg = recv_frame(conn)
                    received_frames.append((op, msg))
                    send_frame(conn, rpc.OP_FRAME, {"cmd": "SET_ACTIVITY", "evt": None, "nonce": msg["nonce"], "data": {}})
                finally:
                    conn.close()
                    server.close()

            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            ready.wait(timeout=2.0)

            old_env = os.environ.get("SUNG_DISCORD_IPC")
            os.environ["SUNG_DISCORD_IPC"] = str(sock_path)
            try:
                client = rpc.DiscordIpcClient("123456789012345678")
                client.connect()
                client.set_activity(
                    {
                        "type": 2,
                        "status_display_type": 2,
                        "details": "Midnight City",
                        "state": "M83",
                    }
                )
                client.clear_activity()
                client.close()
            finally:
                if old_env is None:
                    os.environ.pop("SUNG_DISCORD_IPC", None)
                else:
                    os.environ["SUNG_DISCORD_IPC"] = old_env

            thread.join(timeout=3.0)
            self.assertEqual(received_frames[0][0], rpc.OP_HANDSHAKE)
            self.assertEqual(received_frames[0][1]["client_id"], "123456789012345678")
            self.assertEqual(received_frames[2][0], rpc.OP_PONG)
            retry_act = received_frames[3][1]["args"]["activity"]  # type: ignore[index]
            self.assertNotIn("status_display_type", retry_act)
            self.assertEqual(retry_act["type"], 2)
            self.assertEqual(retry_act["details"], "Midnight City")
            clear_act = received_frames[4][1]["args"]["activity"]  # type: ignore[index]
            self.assertIsNone(clear_act)


if __name__ == "__main__":
    unittest.main()
