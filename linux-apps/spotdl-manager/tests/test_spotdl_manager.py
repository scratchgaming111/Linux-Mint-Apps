"""Unit tests for SpotDL Manager config, runner, sync, preview, and two-phase retry logic."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from spotdl_manager import __version__  # noqa: E402
from spotdl_manager.__main__ import main as cli_main  # noqa: E402
from spotdl_manager.ai_picker import (  # noqa: E402
    AIPick,
    AIPickResult,
    ask_ai_for_songs,
    build_ai_song_prompt,
    detect_ai_backend,
    parse_ai_picks_response,
    parse_ai_song_count,
)
from spotdl_manager.config import (  # noqa: E402
    DEFAULT_DESTINATION,
    AppConfig,
    DownloadHistoryEntry,
    PlaylistProfile,
    QueueItem,
    append_history,
    clear_history,
    find_playlist_profile,
    list_destination_presets,
    load_config,
    load_history,
    load_playlists,
    load_queue_items,
    remove_playlist_profile,
    resolve_default_destination,
    sample_library_tracks,
    save_config,
    save_playlists,
    save_queue_items,
    scan_music_library,
    sync_to_spotdl_config,
    upsert_playlist_profile,
    validate_destination_path,
)
from spotdl_manager.runner import (  # noqa: E402
    FailedTrack,
    SpotDLRunner,
    build_spotdl_command,
    build_youtube_search_url,
    classify_query,
    extract_spotify_url,
    format_duration,
    index_songs_from_spotdl,
    load_failed_queue,
    merge_failed_tracks,
    normalize_spotify_url,
    parse_errors_file,
    parse_queries,
    parse_spotdl_preview_file,
    prune_failed_tracks,
    prune_old_sessions,
    save_failed_queue,
)


class ConfigTests(unittest.TestCase):
    def test_version_and_defaults(self) -> None:
        self.assertEqual(__version__, "1.3.1")
        cfg = AppConfig()
        self.assertEqual(cfg.destination_dir, DEFAULT_DESTINATION)
        self.assertEqual(cfg.destination_dir, "/media/linux/A8C09A88C09A5BFE/Music")
        self.assertEqual(cfg.audio_format, "mp3")
        self.assertEqual(cfg.organization_preset, "artist_year_album")
        self.assertEqual(cfg.ai_count, "auto")
        self.assertTrue(cfg.auto_retry_failed)
        self.assertIn("{artist}/{year} - {album}/", cfg.build_output_pattern())

    def test_smart_destination_fallback_when_unconfigured(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing_cfg = Path(tmp) / "nonexistent_config.json"
            with mock.patch("spotdl_manager.config.DEFAULT_DESTINATION", str(Path(tmp) / "MissingDrive" / "Music")):
                resolved = resolve_default_destination()
                self.assertEqual(resolved, str(Path.home() / "Music"))
                loaded = load_config(path=missing_cfg)
                self.assertEqual(loaded.destination_dir, str(Path.home() / "Music"))

    def test_list_destination_presets_includes_home_and_mounted_media(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            media_root = Path(tmp) / "media"
            fake_user_media = media_root / "alice"
            drive1 = fake_user_media / "USB_DRIVE"
            (drive1 / "Music").mkdir(parents=True)
            drive2 = fake_user_media / "BACKUP"
            drive2.mkdir(parents=True)

            home_music = str(Path.home() / "Music")
            with mock.patch.dict(os.environ, {"USER": "alice"}):
                presets = list_destination_presets(media_root=media_root)

            paths = [p[1] for p in presets]
            self.assertEqual(paths[0], home_music)
            self.assertIn(str(drive1 / "Music"), paths)
            self.assertIn(str(drive2), paths)

    def test_save_and_load_config_and_spotdl_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg_file = tmp_path / "config.json"
            spotdl_cfg = tmp_path / "spotdl_config.json"

            cfg = AppConfig(
                destination_dir=str(tmp_path / "Music"),
                audio_format="flac",
                bitrate="320k",
                organization_preset="year_artist",
                ai_count="12",
            )
            save_config(cfg, path=cfg_file, sync_spotdl=False)
            sync_to_spotdl_config(cfg, spotdl_cfg_path=spotdl_cfg)

            loaded = load_config(path=cfg_file)
            self.assertEqual(loaded.audio_format, "flac")
            self.assertEqual(loaded.organization_preset, "year_artist")
            self.assertEqual(loaded.ai_count, "12")
            self.assertEqual(
                loaded.build_output_pattern(),
                f"{tmp_path / 'Music'}/{{year}}/{{artist}}/{{title}}.{{output-ext}}",
            )

            spotdl_data = json.loads(spotdl_cfg.read_text(encoding="utf-8"))
            self.assertEqual(spotdl_data["format"], "flac")
            self.assertEqual(spotdl_data["bitrate"], "320k")
            self.assertEqual(spotdl_data["audio_providers"], ["youtube-music", "youtube"])

    def test_validate_destination_protects_unmounted_media(self) -> None:
        ok, msg = validate_destination_path("/media/linux/UNMOUNTED_FAKE_DRIVE_999/Music")
        self.assertFalse(ok)
        self.assertIn("not mounted", msg)

        with tempfile.TemporaryDirectory() as tmp:
            ok2, _ = validate_destination_path(str(Path(tmp) / "SubMusic"))
            self.assertTrue(ok2)

    def test_playlist_profiles_persistence_and_crud(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pl_file = Path(tmp) / "playlists.json"
            p1 = PlaylistProfile(
                name="Gym Mix",
                url="https://open.spotify.com/playlist/111",
                preset="playlist_numbered",
                destination=str(Path(tmp) / "Music"),
            )
            p2 = PlaylistProfile(
                name="Chill",
                url="https://open.spotify.com/playlist/222",
            )
            profiles = upsert_playlist_profile([], p1)
            profiles = upsert_playlist_profile(profiles, p2)
            save_playlists(profiles, path=pl_file)

            loaded = load_playlists(path=pl_file)
            self.assertEqual(len(loaded), 2)
            found = find_playlist_profile(loaded, "gym mix")
            self.assertIsNotNone(found)
            assert found is not None
            self.assertEqual(found.preset, "playlist_numbered")

            # Rename / update
            p1_renamed = PlaylistProfile(
                name="Workout Mix",
                url="https://open.spotify.com/playlist/111",
                preset="artist_flat",
                last_synced="2026-12-12 01:00:00",
            )
            updated = upsert_playlist_profile(loaded, p1_renamed, original_name="Gym Mix")
            self.assertEqual(len(updated), 2)
            self.assertIsNone(find_playlist_profile(updated, "Gym Mix"))
            self.assertIsNotNone(find_playlist_profile(updated, "Workout Mix"))

            after_remove = remove_playlist_profile(updated, "Chill")
            self.assertEqual(len(after_remove), 1)
            self.assertEqual(after_remove[0].name, "Workout Mix")

    def test_queue_items_and_history_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            q_file = tmp_path / "queue.json"
            h_file = tmp_path / "history.json"

            items = [
                QueueItem(query="https://open.spotify.com/track/111", enabled=True),
                QueueItem(query="The Weeknd - Blinding Lights", enabled=False),
            ]
            save_queue_items(items, path=q_file)
            loaded_q = load_queue_items(path=q_file)
            self.assertEqual(len(loaded_q), 2)
            self.assertTrue(loaded_q[0].enabled)
            self.assertFalse(loaded_q[1].enabled)

            append_history(
                DownloadHistoryEntry(
                    timestamp="2026-12-14 17:00:00",
                    action="Download",
                    queries=["https://open.spotify.com/track/111"],
                    destination=str(tmp_path / "Music"),
                    succeeded_count=1,
                ),
                path=h_file,
            )
            hist = load_history(path=h_file)
            self.assertEqual(len(hist), 1)
            self.assertEqual(hist[0].succeeded_count, 1)
            clear_history(path=h_file)
            self.assertEqual(load_history(path=h_file), [])

    def test_classify_query_and_advanced_command_flags(self) -> None:
        self.assertEqual(classify_query("")[0], "empty")
        self.assertEqual(
            classify_query("https://open.spotify.com/intl-en/playlist/123")[0],
            "playlist",
        )
        self.assertEqual(
            classify_query("https://open.spotify.com/album/123")[0], "album"
        )
        self.assertEqual(
            classify_query("https://open.spotify.com/track/123")[0], "track"
        )
        self.assertEqual(
            classify_query("https://open.spotify.com/artist/123")[0], "artist"
        )
        self.assertEqual(
            classify_query("https://youtu.be/abc|https://open.spotify.com/track/1")[0],
            "pair",
        )
        self.assertEqual(
            classify_query("https://www.youtube.com/watch?v=abc")[0], "youtube"
        )
        self.assertEqual(classify_query("/tmp/batch.spotdl")[0], "file")
        self.assertEqual(classify_query("saved")[0], "library")
        self.assertEqual(classify_query("Daft Punk - Get Lucky")[0], "search")
        self.assertEqual(
            extract_spotify_url("https://youtu.be/abc|https://open.spotify.com/track/1"),
            "https://open.spotify.com/track/1",
        )
        self.assertEqual(
            normalize_spotify_url("https://open.spotify.com/intl-es/track/123?si=xyz"),
            "https://open.spotify.com/track/123",
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cookies = tmp_path / "cookies.txt"
            cookies.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
            cfg = AppConfig(
                destination_dir=str(tmp_path / "Music"),
                audio_providers_mode="ytm_yt_sc",
                max_retries=4,
                generate_lrc=True,
                sponsor_block=True,
                skip_explicit=True,
                use_archive=True,
                generate_m3u=True,
                scan_for_songs=True,
                cookie_file=str(cookies),
            )
            with mock.patch("spotdl_manager.runner.ARCHIVE_FILE", tmp_path / "archive.txt"):
                cmd = build_spotdl_command(
                    spotdl_bin=Path("/usr/bin/spotdl"),
                    queries=["https://open.spotify.com/track/123"],
                    cfg=cfg,
                    save_file=tmp_path / "save.spotdl",
                    errors_file=tmp_path / "errors.txt",
                )
            self.assertIn("--sponsor-block", cmd)
            self.assertIn("--skip-explicit", cmd)
            self.assertIn("--archive", cmd)
            self.assertIn("--m3u", cmd)
            self.assertIn("--scan-for-songs", cmd)
            self.assertIn("--cookie-file", cmd)
            self.assertIn("synced", cmd)
            self.assertIn("soundcloud", cmd)


class QueryAndErrorParsingTests(unittest.TestCase):
    def test_normalize_spotify_url_preserves_youtube_v_and_pairs(self) -> None:
        self.assertEqual(
            normalize_spotify_url(
                "https://open.spotify.com/track/123?si=abc&utm_source=copy&nd=1&pt=2&context=3"
            ),
            "https://open.spotify.com/track/123",
        )
        self.assertEqual(
            normalize_spotify_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ&si=xyz"),
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        )
        self.assertEqual(
            normalize_spotify_url(
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ|https://open.spotify.com/track/333?si=999&utm_medium=share"
            ),
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ|https://open.spotify.com/track/333",
        )
        self.assertEqual(
            normalize_spotify_url("The Weeknd - Blinding Lights?"),
            "The Weeknd - Blinding Lights?",
        )

    def test_parse_queries(self) -> None:
        raw = """
        # My playlist
        https://open.spotify.com/playlist/37i9dQZF1E8UXBoz02kGID?si=abc
        https://open.spotify.com/track/111, https://open.spotify.com/track/222
        The Weeknd - Blinding Lights
        https://www.youtube.com/watch?v=123|https://open.spotify.com/track/333
        https://open.spotify.com/track/111
        """
        parsed = parse_queries(raw)
        self.assertEqual(
            parsed,
            [
                "https://open.spotify.com/playlist/37i9dQZF1E8UXBoz02kGID?si=abc",
                "https://open.spotify.com/track/111",
                "https://open.spotify.com/track/222",
                "The Weeknd - Blinding Lights",
                "https://www.youtube.com/watch?v=123|https://open.spotify.com/track/333",
            ],
        )

    def test_parse_errors_filters_bogus_diagnostic_noise_and_enriches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            save_file = tmp_path / "pass1.spotdl"
            errors_file = tmp_path / "errors.txt"

            save_file.write_text(
                json.dumps(
                    [
                        {
                            "name": "Blinding Lights",
                            "artists": ["The Weeknd"],
                            "artist": "The Weeknd",
                            "album_name": "After Hours",
                            "year": 2020,
                            "url": "https://open.spotify.com/track/0VjIjW4GlUZAMYd2vXMi3b",
                        }
                    ]
                ),
                encoding="utf-8",
            )
            errors_file.write_text(
                "2026-12-10-23-10-00\n"
                "Traceback (most recent call last):\n"
                '  File "/opt/spotdl/downloader.py", line 42, in download\n'
                "    raise AudioProviderError('Rate limited')\n"
                "spotdl.providers.audio.base.AudioProviderError: Rate limited\n"
                "[ERROR] Skipping failed item\n"
                "WARNING: Retrying request\n"
                "----------------------------------------\n"
                "https://open.spotify.com/track/0VjIjW4GlUZAMYd2vXMi3b?si=999 - AudioProviderError: Rate limited\n",
                encoding="utf-8",
            )

            idx = index_songs_from_spotdl(save_file)
            failed = parse_errors_file(errors_file, songs_by_url=idx)
            self.assertEqual(len(failed), 1)
            self.assertEqual(failed[0].title, "Blinding Lights")
            self.assertEqual(failed[0].artist, "The Weeknd")
            self.assertEqual(failed[0].year, "2020")
            self.assertIn("AudioProviderError", failed[0].error)

    def test_prune_failed_tracks(self) -> None:
        t1 = FailedTrack(
            query="https://open.spotify.com/track/1?si=a",
            title="Track 1",
            artist="Artist 1",
        )
        t2 = FailedTrack(
            query="https://www.youtube.com/watch?v=abc|https://open.spotify.com/track/2",
            title="Track 2",
            artist="Artist 2",
        )
        t3 = FailedTrack(
            query="https://open.spotify.com/track/3",
            title="Track 3",
            artist="Artist 3",
        )
        remaining = prune_failed_tracks(
            [t1, t2, t3],
            succeeded_keys=["https://open.spotify.com/track/1?si=b"],
            succeeded_labels=["Artist 2 - Track 2"],
        )
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0].title, "Track 3")

    def test_failed_queue_destination_export_and_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            q_json = tmp_path / "failed_queue.json"
            q_txt = tmp_path / "failed.txt"
            dest = tmp_path / "Music"
            dest.mkdir()

            track = FailedTrack(
                query="https://open.spotify.com/track/abc",
                title="Test Song",
                artist="Test Artist",
                year="2024",
                error="LookupError: No results",
                song_json={
                    "name": "Test Song",
                    "artists": ["Test Artist"],
                    "url": "https://open.spotify.com/track/abc",
                },
            )
            save_failed_queue(
                [track],
                path=q_json,
                txt_path=q_txt,
                destination_dir=str(dest),
                save_to_destination=True,
            )
            self.assertTrue((dest / "_Failed_Downloads" / "failed_downloads.txt").exists())
            self.assertTrue((dest / "_Failed_Downloads" / "failed_tracks.spotdl").exists())
            loaded = load_failed_queue(q_json)
            self.assertEqual(len(loaded), 1)

            save_failed_queue(
                [],
                path=q_json,
                txt_path=q_txt,
                destination_dir=str(dest),
                save_to_destination=True,
            )
            self.assertFalse((dest / "_Failed_Downloads").exists())

    def test_merge_failed_tracks_deduplicates_and_increments_attempts(self) -> None:
        t1 = FailedTrack(query="https://open.spotify.com/track/1?si=a", title="One", attempts=1)
        t2 = FailedTrack(query="https://open.spotify.com/track/1?si=b", title="One", attempts=1)
        merged = merge_failed_tracks([t1], [t2])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].attempts, 2)

    def test_prune_old_sessions_keeps_latest_20(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sessions = Path(tmp)
            for i in range(25):
                prefix = "run_" if i % 2 == 0 else "retry_"
                d = sessions / f"{prefix}20261212_{i:02d}"
                d.mkdir()
                mtime = 1700000000 + i * 10
                os.utime(d, (mtime, mtime))

            keep_other = sessions / "unrelated_dir"
            keep_other.mkdir()

            removed = prune_old_sessions(sessions, keep=20)
            self.assertEqual(removed, 5)
            remaining = [
                p.name
                for p in sessions.iterdir()
                if p.is_dir() and (p.name.startswith("run_") or p.name.startswith("retry_"))
            ]
            self.assertEqual(len(remaining), 20)
            self.assertTrue(keep_other.exists())
            # Oldest 0..4 should be removed; newest 5..24 kept
            self.assertFalse((sessions / "run_20261212_00").exists())
            self.assertTrue((sessions / "run_20261212_24").exists())

    def test_preview_parsing_and_duration_format(self) -> None:
        self.assertEqual(format_duration(200), "3:20")
        self.assertEqual(format_duration(3665), "1:01:05")
        self.assertEqual(format_duration(None), "")

        with tempfile.TemporaryDirectory() as tmp:
            save_file = Path(tmp) / "preview.spotdl"
            save_file.write_text(
                json.dumps(
                    [
                        {
                            "name": "Blinding Lights",
                            "artists": ["The Weeknd"],
                            "album_name": "After Hours",
                            "duration": 200.4,
                            "year": 2020,
                            "url": "https://open.spotify.com/track/123",
                        }
                    ]
                ),
                encoding="utf-8",
            )
            tracks = parse_spotdl_preview_file(save_file)
            self.assertEqual(len(tracks), 1)
            self.assertEqual(tracks[0].title, "Blinding Lights")
            self.assertEqual(tracks[0].artist, "The Weeknd")
            self.assertEqual(tracks[0].album, "After Hours")
            self.assertEqual(tracks[0].duration_text, "3:20")
            self.assertEqual(tracks[0].year, "2020")


class RunnerTwoPhaseAndSyncTests(unittest.TestCase):
    def test_two_phase_download_sets_aside_and_retries_failed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dest = tmp_path / "Music"
            dest.mkdir()
            sessions = tmp_path / "sessions"
            sessions.mkdir()

            fake_spotdl = tmp_path / "spotdl"
            fake_spotdl.write_text(
                """#!/usr/bin/env python3
import json, sys
from pathlib import Path

args = sys.argv[1:]
save_file = Path(args[args.index("--save-file") + 1])
err_file = Path(args[args.index("--save-errors") + 1])
query_arg = args[1]

if query_arg.endswith(".spotdl"):
    songs = json.loads(Path(query_arg).read_text())
    print('Downloaded "Artist 2 - Track 2": https://open.spotify.com/track/2')
    save_file.write_text(json.dumps(songs))
    err_file.write_text(
        "2026-12-10-23-15-00\\n"
        "https://open.spotify.com/track/3 - AudioProviderError: Still unavailable\\n"
    )
else:
    print("Found 3 songs in Test Playlist (Playlist)")
    print('Downloaded "Artist 1 - Track 1": https://open.spotify.com/track/1')
    songs = [
        {"name": "Track 1", "artists": ["Artist 1"], "artist": "Artist 1", "album_name": "Alb", "year": 2022, "url": "https://open.spotify.com/track/1"},
        {"name": "Track 2", "artists": ["Artist 2"], "artist": "Artist 2", "album_name": "Alb", "year": 2022, "url": "https://open.spotify.com/track/2"},
        {"name": "Track 3", "artists": ["Artist 3"], "artist": "Artist 3", "album_name": "Alb", "year": 2022, "url": "https://open.spotify.com/track/3"},
    ]
    save_file.write_text(json.dumps(songs))
    err_file.write_text(
        "2026-12-10-23-14-00\\n"
        "https://open.spotify.com/track/2 - AudioProviderError: Timeout\\n"
        "https://open.spotify.com/track/3 - AudioProviderError: Still unavailable\\n"
    )
""",
                encoding="utf-8",
            )
            fake_spotdl.chmod(fake_spotdl.stat().st_mode | stat.S_IEXEC)

            cfg = AppConfig(destination_dir=str(dest), audio_format="mp3", auto_retry_failed=True)
            runner = SpotDLRunner()

            with mock.patch("spotdl_manager.runner.find_spotdl_binary", return_value=fake_spotdl), \
                 mock.patch("spotdl_manager.runner.find_ffmpeg_binary", return_value=None), \
                 mock.patch("spotdl_manager.runner.SESSIONS_DIR", sessions), \
                 mock.patch("spotdl_manager.runner.ensure_dirs"):
                summary = runner.run_download(
                    ["https://open.spotify.com/playlist/test123"], cfg
                )

            self.assertEqual(summary.total_found, 3)
            self.assertEqual(summary.initial_failed_count, 2)
            self.assertEqual(summary.recovered_on_retry_count, 1)
            self.assertEqual(summary.succeeded_count, 2)
            self.assertEqual(len(summary.remaining_failed), 1)
            self.assertEqual(summary.remaining_failed[0].title, "Track 3")
            self.assertEqual(summary.remaining_failed[0].attempts, 2)
            self.assertIn("https://open.spotify.com/track/1", summary.succeeded_urls)
            self.assertIn("https://open.spotify.com/track/2", summary.succeeded_urls)

    def test_partial_cancel_recovery_drops_succeeded_tracks_and_detects_rate_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dest = tmp_path / "Music"
            dest.mkdir()
            sessions = tmp_path / "sessions"
            sessions.mkdir()

            fake_spotdl = tmp_path / "spotdl"
            fake_spotdl.write_text(
                """#!/usr/bin/env python3
import sys, time
print('Downloaded "Artist 1 - Track 1": https://open.spotify.com/track/1', flush=True)
print('HTTP 429 Too Many Requests - rate limit hit', flush=True)
time.sleep(5)
""",
                encoding="utf-8",
            )
            fake_spotdl.chmod(fake_spotdl.stat().st_mode | stat.S_IEXEC)

            tracks = [
                FailedTrack(
                    query="https://open.spotify.com/track/1",
                    title="Track 1",
                    artist="Artist 1",
                ),
                FailedTrack(
                    query="https://open.spotify.com/track/2",
                    title="Track 2",
                    artist="Artist 2",
                ),
            ]
            cfg = AppConfig(destination_dir=str(dest))
            rate_limit_hits = []
            runner = SpotDLRunner(on_rate_limit=rate_limit_hits.append)

            def trigger_cancel_on_rate_limit(_line: str) -> None:
                rate_limit_hits.append(_line)
                runner.cancel(grace_seconds=0.2)

            runner.on_rate_limit = trigger_cancel_on_rate_limit

            with mock.patch("spotdl_manager.runner.find_spotdl_binary", return_value=fake_spotdl), \
                 mock.patch("spotdl_manager.runner.find_ffmpeg_binary", return_value=None), \
                 mock.patch("spotdl_manager.runner.SESSIONS_DIR", sessions), \
                 mock.patch("spotdl_manager.runner.ensure_dirs"):
                summary = runner.retry_failed_tracks(tracks, cfg)

            self.assertTrue(summary.cancelled)
            self.assertTrue(summary.rate_limited)
            self.assertEqual(len(rate_limit_hits), 1)
            self.assertEqual(summary.recovered_on_retry_count, 1)
            self.assertEqual(len(summary.remaining_failed), 1)
            self.assertEqual(summary.remaining_failed[0].title, "Track 2")

    def test_cancel_escalates_sigterm_to_sigkill(self) -> None:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import signal, sys, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('ready', flush=True); time.sleep(10)",
            ],
            stdout=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        assert proc.stdout is not None
        self.assertEqual(proc.stdout.readline().strip(), "ready")
        proc.stdout.close()

        runner = SpotDLRunner()
        runner._active_proc = proc
        runner.cancel(grace_seconds=0.15)
        rc = proc.wait(timeout=3.0)
        self.assertEqual(rc, -9)

    def test_preview_queries_and_incremental_playlist_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dest = tmp_path / "Music"
            dest.mkdir()
            sessions = tmp_path / "sessions"
            sessions.mkdir()
            sync_cache = tmp_path / "sync_cache"
            sync_cache.mkdir()
            state_file = tmp_path / "playlist_count.txt"
            state_file.write_text("1", encoding="utf-8")

            fake_spotdl = tmp_path / "spotdl"
            fake_spotdl.write_text(
                f"""#!/usr/bin/env python3
import json, sys
from pathlib import Path

args = sys.argv[1:]
op = args[0]
save_file = Path(args[args.index("--save-file") + 1])
count = int(Path("{state_file}").read_text().strip())
all_songs = [
    {{"name": "Song One", "artists": ["Artist A"], "artist": "Artist A", "album_name": "Alb", "duration": 180, "year": 2023, "url": "https://open.spotify.com/track/1"}},
    {{"name": "Song Two", "artists": ["Artist B"], "artist": "Artist B", "album_name": "Alb", "duration": 210, "year": 2024, "url": "https://open.spotify.com/track/2"}},
][:count]

if op == "save":
    save_file.write_text(json.dumps(all_songs))
elif op == "download":
    err_file = Path(args[args.index("--save-errors") + 1])
    query_arg = args[1]
    songs = json.loads(Path(query_arg).read_text())
    for s in songs:
        print(f'Downloaded "{{s["artist"]}} - {{s["name"]}}": {{s["url"]}}')
    save_file.write_text(json.dumps(songs))
    err_file.write_text("")
""",
                encoding="utf-8",
            )
            fake_spotdl.chmod(fake_spotdl.stat().st_mode | stat.S_IEXEC)

            cfg = AppConfig(destination_dir=str(dest))
            profile = PlaylistProfile(
                name="My Favs",
                url="https://open.spotify.com/playlist/xyz",
                preset="artist_year_album",
                destination=str(dest),
            )
            runner = SpotDLRunner()

            with mock.patch("spotdl_manager.runner.find_spotdl_binary", return_value=fake_spotdl), \
                 mock.patch("spotdl_manager.runner.find_ffmpeg_binary", return_value=None), \
                 mock.patch("spotdl_manager.runner.SESSIONS_DIR", sessions), \
                 mock.patch("spotdl_manager.runner.ensure_dirs"):
                pv = runner.preview_queries([profile.url], cfg=cfg)
                self.assertEqual(len(pv.tracks), 1)
                self.assertEqual(pv.tracks[0].duration_text, "3:00")

                # Sync 1: downloads 1 track
                s1 = runner.sync_playlist(profile, cfg, sync_cache_dir=sync_cache)
                self.assertEqual(s1.succeeded_count, 1)

                # Sync 2 (no new tracks): skips all without invoking download
                s2 = runner.sync_playlist(profile, cfg, sync_cache_dir=sync_cache)
                self.assertEqual(s2.succeeded_count, 0)
                self.assertEqual(s2.skipped_count, 1)

                # Playlist gains Song Two -> Sync 3 downloads only Song Two
                state_file.write_text("2", encoding="utf-8")
                s3 = runner.sync_playlist(profile, cfg, sync_cache_dir=sync_cache)
                self.assertEqual(s3.succeeded_count, 1)
                self.assertEqual(s3.succeeded_items, ["Artist B - Song Two"])

    def test_cli_playlists_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pl_file = Path(tmp) / "playlists.json"
            with mock.patch("spotdl_manager.config.PLAYLISTS_FILE", pl_file), \
                 mock.patch("spotdl_manager.__main__.load_playlists", side_effect=lambda: load_playlists(pl_file)), \
                 mock.patch("spotdl_manager.__main__.save_playlists", side_effect=lambda p: save_playlists(p, pl_file)), \
                 mock.patch("spotdl_manager.__main__.ensure_dirs"):
                rc = cli_main(
                    [
                        "playlists",
                        "--add",
                        "Roadtrip",
                        "https://open.spotify.com/playlist/road",
                        "--preset",
                        "playlist_artist",
                    ]
                )
                self.assertEqual(rc, 0)
                loaded = load_playlists(pl_file)
                self.assertEqual(len(loaded), 1)
                self.assertEqual(loaded[0].name, "Roadtrip")

                rc2 = cli_main(["playlists", "--remove", "Roadtrip"])
                self.assertEqual(rc2, 0)
                self.assertEqual(load_playlists(pl_file), [])

    def test_cli_queue_and_history_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            q_file = tmp_path / "queue.json"
            h_file = tmp_path / "history.json"
            with mock.patch("spotdl_manager.__main__.load_queue_items", side_effect=lambda: load_queue_items(q_file)), \
                 mock.patch("spotdl_manager.__main__.save_queue_items", side_effect=lambda items: save_queue_items(items, q_file)), \
                 mock.patch("spotdl_manager.__main__.load_history", side_effect=lambda: load_history(h_file)), \
                 mock.patch("spotdl_manager.__main__.clear_history", side_effect=lambda: clear_history(h_file)), \
                 mock.patch("spotdl_manager.__main__.ensure_dirs"):
                rc = cli_main(["queue", "--add", "https://open.spotify.com/track/1", "Artist - Song"])
                self.assertEqual(rc, 0)
                self.assertEqual(len(load_queue_items(q_file)), 2)

                rc_rm = cli_main(["queue", "--remove", "https://open.spotify.com/track/1?si=abc"])
                self.assertEqual(rc_rm, 0)
                self.assertEqual(len(load_queue_items(q_file)), 1)

                rc_clr = cli_main(["queue", "--clear"])
                self.assertEqual(rc_clr, 0)
                self.assertEqual(load_queue_items(q_file), [])

                rc_hist = cli_main(["history", "--clear"])
                self.assertEqual(rc_hist, 0)

    def test_library_scanner_new_command_flags_and_youtube_search_url(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            music = tmp_path / "Music"
            (music / "Artist").mkdir(parents=True)
            (music / "Artist" / "song1.mp3").write_bytes(b"a" * 2048)
            (music / "Artist" / "song2.flac").write_bytes(b"b" * 4096)
            (music / "Artist" / "song1.lrc").write_text("[00:01.00] Hi\n", encoding="utf-8")
            (music / "_Failed_Downloads").mkdir()
            (music / "_Failed_Downloads" / "ignored.mp3").write_bytes(b"c" * 1024)

            stats = scan_music_library(str(music))
            self.assertTrue(stats.exists)
            self.assertEqual(stats.total_files, 2)
            self.assertEqual(stats.total_bytes, 6144)
            self.assertEqual(stats.lrc_count, 1)
            self.assertEqual(stats.by_format, {"mp3": 1, "flac": 1})
            self.assertEqual(stats.formatted_size(), "6 KB")

            self.assertEqual(cli_main(["library", "--dest", str(music)]), 0)
            self.assertEqual(
                normalize_spotify_url("https://open.spotify.com/embed/track/999?si=abc"),
                "https://open.spotify.com/track/999",
            )
            self.assertIn(
                "search_query=The+Weeknd+-+Blinding+Lights",
                build_youtube_search_url("The Weeknd - Blinding Lights"),
            )

            cfg = AppConfig(
                destination_dir=str(music),
                ytm_data=True,
                playlist_retain_track_cover=True,
                preload_urls=True,
                proxy="http://127.0.0.1:8888",
                yt_dlp_args="--geo-bypass",
                max_filename_length=120,
            )
            cmd = build_spotdl_command(
                spotdl_bin=Path("/usr/bin/spotdl"),
                queries=["https://open.spotify.com/track/999"],
                cfg=cfg,
                save_file=tmp_path / "s.spotdl",
                errors_file=tmp_path / "e.txt",
            )
            self.assertIn("--ytm-data", cmd)
            self.assertIn("--playlist-retain-track-cover", cmd)
            self.assertIn("--preload", cmd)
            self.assertIn("--proxy", cmd)
            self.assertIn("--yt-dlp-args", cmd)
            self.assertIn("--max-filename-length", cmd)

    def test_ai_picker_parsing_prompt_and_cli_integration(self) -> None:
        self.assertEqual(parse_ai_song_count(""), (None, ""))
        self.assertEqual(parse_ai_song_count("Auto"), (None, ""))
        self.assertEqual(parse_ai_song_count("7"), (7, ""))
        self.assertEqual(parse_ai_song_count("12 songs"), (12, ""))
        self.assertTrue(parse_ai_song_count("0")[1])
        self.assertTrue(parse_ai_song_count("-3")[1])
        self.assertTrue(parse_ai_song_count("101")[1])
        self.assertTrue(parse_ai_song_count("abc")[1])

        raw_fenced = """Here are my picks:
```json
[
  {"artist": "Kavinsky", "title": "Nightcall", "reason": "Iconic dark synthwave drive track"},
  {"artist": "The Midnight", "title": "Sunset", "reason": "Warm nostalgic synth atmosphere"}
]
```"""
        picks = parse_ai_picks_response(raw_fenced)
        self.assertEqual(len(picks), 2)
        self.assertEqual(picks[0].query, "Kavinsky - Nightcall")
        self.assertIn("synthwave", picks[0].reason)

        plain_lines = "1. Daft Punk - Veridis Quo — Smooth late night groove\n2. M83 - Midnight City"
        picks2 = parse_ai_picks_response(plain_lines)
        self.assertEqual(len(picks2), 2)
        self.assertEqual(picks2[1].query, "M83 - Midnight City")

        prompt = build_ai_song_prompt(
            "Pick 1 chill song",
            count=1,
            avoid_tracks=["Artist X - Old Song"],
            match_tracks=["Kavinsky - Nightcall"],
        )
        self.assertIn("Pick exactly 1 song(s).", prompt)
        self.assertIn("Artist X - Old Song", prompt)
        self.assertIn("Kavinsky - Nightcall", prompt)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            music = tmp_path / "Music"
            (music / "The Weeknd").mkdir(parents=True)
            (music / "The Weeknd" / "09 - Blinding Lights.mp3").write_bytes(b"mp3")
            sampled = sample_library_tracks(str(music))
            self.assertEqual(sampled, ["The Weeknd - Blinding Lights"])

            fake_agy = tmp_path / "agy"
            fake_agy.write_text(
                '#!/usr/bin/env python3\nimport json\nprint(json.dumps([{"artist": "Tycho", "title": "Awake", "reason": "Chill atmospheric pick"}]))\n',
                encoding="utf-8",
            )
            fake_agy.chmod(fake_agy.stat().st_mode | stat.S_IEXEC)

            cfg = AppConfig(destination_dir=str(music), ai_backend="agy")
            with mock.patch("spotdl_manager.ai_picker.find_agy_binary", return_value=fake_agy), \
                 mock.patch("spotdl_manager.config.find_agy_binary", return_value=fake_agy):
                bkey, _ = detect_ai_backend(cfg)
                self.assertEqual(bkey, "agy")
                res = ask_ai_for_songs("Pick a chill song", cfg, count=1)
                self.assertEqual(res.error_message, "")
                self.assertEqual(len(res.picks), 1)
                self.assertEqual(res.picks[0].query, "Tycho - Awake")

                bad_count = ask_ai_for_songs("Pick chill songs", cfg, count=0)
                self.assertIn("between 1 and 100", bad_count.error_message)

            q_file = tmp_path / "queue.json"
            with mock.patch("spotdl_manager.__main__.ask_ai_for_songs", return_value=res), \
                 mock.patch("spotdl_manager.__main__.load_queue_items", side_effect=lambda: load_queue_items(q_file)), \
                 mock.patch("spotdl_manager.__main__.save_queue_items", side_effect=lambda items: save_queue_items(items, q_file)), \
                 mock.patch("spotdl_manager.__main__.ensure_dirs"):
                rc = cli_main(["ai", "Pick a chill song", "--add-boxes"])
                self.assertEqual(rc, 0)
                self.assertEqual([i.query for i in load_queue_items(q_file)], ["Tycho - Awake"])


class GuiVisibilityTests(unittest.TestCase):
    def test_activate_shows_window_and_queue_box_add_delete(self) -> None:
        try:
            import gi

            gi.require_version("Gtk", "3.0")
            from gi.repository import Gio, GLib, Gtk
        except (ImportError, ValueError) as exc:
            self.skipTest(f"GTK 3 unavailable: {exc}")

        ok, _ = Gtk.init_check(None)
        if not ok:
            self.skipTest("No graphical display available for GTK 3 test")

        from spotdl_manager.gui import SpotDLManagerApp

        with tempfile.TemporaryDirectory() as tmp:
            q_file = Path(tmp) / "queue.json"
            with mock.patch("spotdl_manager.gui.load_queue_items", side_effect=lambda: load_queue_items(q_file)), \
                 mock.patch("spotdl_manager.gui.save_queue_items", side_effect=lambda items: save_queue_items(items, q_file)):
                app = SpotDLManagerApp()
                app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
                state = {
                    "win_visible": False,
                    "child_visible": False,
                    "notebook_visible": False,
                    "added_count": 0,
                    "after_delete_count": 0,
                    "after_dedupe_count": 0,
                    "moved_first": "",
                    "session_count": 0,
                    "ai_picks_count": 0,
                    "ai_store_rows": 0,
                    "ai_tab_active": False,
                    "ai_dl_queries": [],
                    "ai_unchecked_error": "",
                    "ai_fallback_dl_queries": [],
                    "ai_custom_count_cfg": "",
                    "ai_worker_count": None,
                    "ai_invalid_error": "",
                    "active_queries": [],
                }

                def check_and_quit() -> bool:
                    win = app.props.active_window
                    if win is not None:
                        state["win_visible"] = win.get_visible()
                        child = win.get_child()
                        state["child_visible"] = bool(child and child.get_visible())
                        state["notebook_visible"] = win.notebook.get_visible()

                        win._on_clear_input_clicked(win.clear_input_btn)
                        row1 = win._add_queue_box(
                            QueueItem(query="https://open.spotify.com/track/111", enabled=True),
                            focus=False,
                        )
                        row2 = win._add_queue_box(
                            QueueItem(query="The Weeknd - Blinding Lights", enabled=True),
                            focus=False,
                        )
                        win._add_queue_box(
                            QueueItem(query="https://open.spotify.com/track/111?si=dup", enabled=True),
                            focus=False,
                        )
                        state["added_count"] = len(win.queue_rows)
                        win._on_deduplicate_boxes_clicked(win.dedupe_boxes_btn)
                        state["after_dedupe_count"] = len(win.queue_rows)
                        win._on_box_move(row2, -1)
                        state["moved_first"] = win.queue_rows[0].get_query()
                        row1.check.set_active(False)
                        state["active_queries"] = win._get_input_queries() or []
                        win._on_box_delete(row1)
                        state["after_delete_count"] = len(win.queue_rows)
                        win._on_track_event("downloaded", "The Weeknd - Blinding Lights", "https://open.spotify.com/track/111")
                        state["session_count"] = win._session_tracks_count

                        win._on_ai_pick_finished(
                            AIPickResult(
                                picks=[
                                    AIPick(artist="Kavinsky", title="Nightcall", reason="Synthwave"),
                                    AIPick(artist="Tycho", title="Awake", reason="Ambient"),
                                ],
                                backend_used="agy",
                                model_used="gemini-4-hydrogen-low",
                            ),
                            win.config,
                            auto_download=False,
                        )
                        state["ai_picks_count"] = len(win.ai_picks)
                        state["ai_store_rows"] = len(win.ai_store)
                        state["ai_tab_active"] = (
                            win.notebook.get_nth_page(win.notebook.get_current_page())
                            is win.ai_page
                        )

                        dl_calls = []
                        with mock.patch.object(
                            win,
                            "_start_download",
                            side_effect=lambda q, _cfg, active_rows=None: dl_calls.append(list(q)),
                        ):
                            win._on_download_clicked(win.download_btn)
                        state["ai_dl_queries"] = dl_calls[0] if dl_calls else []

                        win._set_all_ai_picks_checked(False)
                        unchecked_errors = []
                        with mock.patch.object(
                            win,
                            "_show_error",
                            side_effect=lambda t, m: unchecked_errors.append((t, m)),
                        ):
                            win._on_download_clicked(win.download_btn)
                        state["ai_unchecked_error"] = (
                            unchecked_errors[0][0] if unchecked_errors else ""
                        )

                        win._set_all_ai_picks_checked(True)
                        win._on_clear_input_clicked(win.clear_input_btn)
                        win.notebook.set_current_page(0)
                        fallback_calls = []
                        with mock.patch.object(
                            win,
                            "_start_download",
                            side_effect=lambda q, _cfg, active_rows=None: fallback_calls.append(list(q)),
                        ):
                            win._on_download_clicked(win.download_btn)
                        state["ai_fallback_dl_queries"] = (
                            fallback_calls[0] if fallback_calls else []
                        )

                        win._on_ai_add_to_boxes_clicked(win.ai_add_boxes_btn)

                        win.ai_prompt_entry.set_text("late night synthwave")
                        win.ai_count_entry.set_text("12")
                        state["ai_custom_count_cfg"] = win._read_widgets_into_config().ai_count
                        captured_counts = []
                        with mock.patch.object(
                            win,
                            "_ai_pick_worker",
                            side_effect=lambda _p, c, _cfg, _auto: captured_counts.append(c),
                        ), mock.patch("spotdl_manager.gui.save_config"):
                            win._start_ai_pick(auto_download=True)
                        state["ai_worker_count"] = captured_counts[0] if captured_counts else None
                        win._set_running_state(False)

                        win.ai_count_entry.set_text("0")
                        errors = []
                        with mock.patch.object(
                            win, "_show_error", side_effect=lambda t, m: errors.append((t, m))
                        ):
                            win._start_ai_pick(auto_download=False)
                        state["ai_invalid_error"] = errors[0][0] if errors else ""
                    app.quit()
                    return False

                GLib.timeout_add(100, check_and_quit)
                app.run(None)

        self.assertTrue(state["win_visible"])
        self.assertTrue(state["child_visible"])
        self.assertTrue(state["notebook_visible"])
        self.assertEqual(state["added_count"], 3)
        self.assertEqual(state["after_dedupe_count"], 2)
        self.assertEqual(state["moved_first"], "The Weeknd - Blinding Lights")
        self.assertEqual(state["active_queries"], ["The Weeknd - Blinding Lights"])
        self.assertEqual(state["after_delete_count"], 1)
        self.assertEqual(state["session_count"], 1)
        self.assertEqual(state["ai_picks_count"], 2)
        self.assertEqual(state["ai_store_rows"], 2)
        self.assertTrue(state["ai_tab_active"])
        self.assertEqual(
            state["ai_dl_queries"], ["Kavinsky - Nightcall", "Tycho - Awake"]
        )
        self.assertEqual(state["ai_unchecked_error"], "No Picked Songs Checked")
        self.assertEqual(
            state["ai_fallback_dl_queries"], ["Kavinsky - Nightcall", "Tycho - Awake"]
        )
        self.assertEqual(state["ai_custom_count_cfg"], "12")
        self.assertEqual(state["ai_worker_count"], 12)
        self.assertEqual(state["ai_invalid_error"], "Invalid Song Count")


if __name__ == "__main__":
    unittest.main()
