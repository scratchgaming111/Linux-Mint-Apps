"""Unit tests for MovieDex Linux core modules."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from moviedex_linux.config import load_tmdb_api_key
from moviedex_linux.db import Database
from moviedex_linux.library import find_sidecar_subtitle, format_size, parse_media_filename, scan_folder
from moviedex_linux.mpv_player import is_libmpv_available
from moviedex_linux.player_page import fmt_time
from moviedex_linux.theme import PALETTE, TOKYO_NIGHT_QSS
from moviedex_linux.tmdb import DEMO_ITEMS, TMDBClient, normalize_item


class TestDatabase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "test.db")

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_settings_and_cache(self) -> None:
        self.db.set_setting("tmdb_region", "CA")
        self.assertEqual(self.db.get_setting("tmdb_region"), "CA")
        self.db.cache_set("k1", {"ok": True}, ttl_seconds=60)
        self.assertEqual(self.db.cache_get("k1"), {"ok": True})
        self.assertEqual(self.db.clear_cache(), 1)
        self.assertIsNone(self.db.cache_get("k1"))

    def test_my_list_and_history_resume(self) -> None:
        item = {"id": 42, "type": "movie", "title": "Test Film", "rating": 8.5, "genres": ["Sci-Fi"]}
        self.db.add_to_list(item)
        self.assertTrue(self.db.is_in_list("movie", 42))
        self.assertEqual(len(self.db.get_my_list()), 1)
        self.db.remove_from_list("movie", 42)
        self.assertFalse(self.db.is_in_list("movie", 42))

        self.db.save_progress(
            item_key="file:/tmp/a.mp4",
            title="A",
            media_type="movie",
            source_uri="/tmp/a.mp4",
            position_sec=120.0,
            duration_sec=1000.0,
        )
        self.assertAlmostEqual(self.db.get_resume_position("file:/tmp/a.mp4"), 120.0)
        # Near end (>=96%) resets resume to 0
        self.db.save_progress(
            item_key="file:/tmp/a.mp4",
            title="A",
            media_type="movie",
            source_uri="/tmp/a.mp4",
            position_sec=980.0,
            duration_sec=1000.0,
        )
        self.assertEqual(self.db.get_resume_position("file:/tmp/a.mp4"), 0.0)

    def test_streams_and_stats(self) -> None:
        sid = self.db.add_stream("Blender Stream", "https://example.com/a.m3u8", "Open")
        streams = self.db.get_streams()
        self.assertEqual(len(streams), 1)
        self.assertEqual(streams[0]["id"], sid)
        self.assertEqual(self.db.stats()["streams"], 1)
        self.db.remove_stream(sid)
        self.assertEqual(self.db.stats()["streams"], 0)


class TestLibraryScanner(unittest.TestCase):
    def test_filename_parsing(self) -> None:
        m = parse_media_filename(Path("Inception.2010.1080p.BluRay.x264.mkv"))
        self.assertEqual(m["title"], "Inception")
        self.assertEqual(m["year"], "2010")
        self.assertEqual(m["media_type"], "movie")

        tv = parse_media_filename(Path("Severance.S01E04.1080p.WEB-DL.mp4"))
        self.assertEqual(tv["title"], "Severance")
        self.assertEqual(tv["media_type"], "tv")
        self.assertEqual(tv["season"], 1)
        self.assertEqual(tv["episode"], 4)

    def test_scan_and_sidecar_subtitle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            vid = root / "Dune.2021.1080p.mp4"
            sub = root / "Dune.2021.1080p.en.srt"
            txt = root / "notes.txt"
            vid.write_bytes(b"video")
            sub.write_text("1\n00:00:01,000 --> 00:00:02,000\nHi\n", encoding="utf-8")
            txt.write_text("ignore me", encoding="utf-8")

            self.assertEqual(find_sidecar_subtitle(vid), str(sub))
            results = scan_folder(root)
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0]["title"], "Dune")
            self.assertEqual(results[0]["subtitle_path"], str(sub))

    def test_format_helpers(self) -> None:
        self.assertEqual(format_size(512), "512 B")
        self.assertEqual(format_size(1024 * 1024), "1.0 MB")
        self.assertEqual(fmt_time(65), "01:05")
        self.assertEqual(fmt_time(3665), "1:01:05")


class TestTMDBAndTheme(unittest.TestCase):
    def test_demo_fallback_without_key(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Database(Path(td) / "t.db")
            client = TMDBClient(db, api_key="")
            self.assertFalse(client.has_key)
            self.assertEqual(len(client.get_trending("movie")), len(DEMO_ITEMS))
            self.assertEqual(client.get_trending("tv"), [])
            self.assertEqual(len(client.search_multi("Bunny")), 1)
            db.close()

    def test_normalize_item(self) -> None:
        item = normalize_item(
            {
                "id": 100,
                "title": "Sample",
                "overview": "Desc",
                "poster_path": "/p.jpg",
                "backdrop_path": "/b.jpg",
                "vote_average": 7.84,
                "release_date": "2024-05-01",
                "genres": [{"id": 28, "name": "Action"}],
            },
            "movie",
        )
        self.assertEqual(item["rating"], 7.8)
        self.assertEqual(item["genres"], ["Action"])
        self.assertTrue(item["poster"].startswith("https://image.tmdb.org/t/p/w342/"))

    def test_dark_theme_and_env_resolution(self) -> None:
        self.assertEqual(PALETTE["bg_base"], "#161822")
        self.assertIn("#161822", TOKYO_NIGHT_QSS)
        self.assertIn("#7dcfff", TOKYO_NIGHT_QSS)
        self.assertEqual(load_tmdb_api_key("explicit-key"), "explicit-key")
        os.environ["TMDB_API_KEY"] = "env-key-test"
        try:
            self.assertEqual(load_tmdb_api_key(""), "env-key-test")
        finally:
            os.environ.pop("TMDB_API_KEY", None)

    def test_env_manager_source_label(self) -> None:
        from unittest.mock import patch

        from moviedex_linux.config import resolve_tmdb_api_key

        with patch("moviedex_linux.config._lookup_env_manager", return_value=("fake-em-key", "Env Manager (TMDB_API_KEY)")):
            val, src = resolve_tmdb_api_key("")
            self.assertEqual(val, "fake-em-key")
            self.assertEqual(src, "Env Manager (TMDB_API_KEY)")

    def test_libmpv_probe(self) -> None:
        self.assertIsInstance(is_libmpv_available(), bool)


if __name__ == "__main__":
    unittest.main()
