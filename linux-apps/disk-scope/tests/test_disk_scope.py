"""Unit tests for disk-scope scanner engine."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from disk_scope.scanner import (
    classify_extension,
    clear_cache_target,
    discover_cache_targets,
    find_duplicates,
    human_size,
    scan_directory,
)


class DiskScopeTests(unittest.TestCase):
    def test_human_size_and_categories(self) -> None:
        self.assertEqual(human_size(512), "512 B")
        self.assertEqual(human_size(2048), "2.0 KB")
        self.assertEqual(classify_extension(Path("movie.mkv")), "Video")
        self.assertEqual(classify_extension(Path("backup.tar.gz")), "Archives")
        self.assertEqual(classify_extension(Path("notes.xyz")), "Other")

    def test_scan_and_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "a").mkdir()
            (root / "b").mkdir()
            payload = b"hello world " * 500
            (root / "a" / "dup1.bin").write_bytes(payload)
            (root / "b" / "dup2.bin").write_bytes(payload)
            (root / "unique.mp4").write_bytes(b"v" * 9000)

            res = scan_directory(root)
            self.assertEqual(res.total_files, 3)
            self.assertEqual(res.total_bytes, len(payload) * 2 + 9000)
            self.assertIn("Video", res.categories)

            dupes = find_duplicates(root, min_size=1024)
            self.assertEqual(len(dupes), 1)
            self.assertEqual(len(dupes[0].paths), 2)
            self.assertEqual(dupes[0].wasted_bytes, len(payload))

    def test_cache_discovery_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            thumb = home / ".cache" / "thumbnails"
            thumb.mkdir(parents=True)
            (thumb / "preview.png").write_bytes(b"x" * 2048)

            targets = discover_cache_targets(home=home)
            self.assertEqual(len(targets), 1)
            self.assertEqual(targets[0].name, "Thumbnail Cache")
            freed = clear_cache_target(targets[0])
            self.assertEqual(freed, 2048)
            self.assertTrue(thumb.exists())
            self.assertEqual(list(thumb.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
