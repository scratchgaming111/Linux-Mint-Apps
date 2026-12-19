"""Unit tests for Firefox jsonlz4 decompression, places.sqlite, and domain extraction."""

from __future__ import annotations

import json
import os
import sqlite3
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from timestats.browser_tracker import (
    BrowserTracker,
    decompress_mozlz4,
    extract_domain,
    strip_browser_suffix,
)


def _encode_mozlz4_literals(payload: bytes) -> bytes:
    """Encode raw bytes as valid uncompressed-literal LZ4 block wrapped in mozLz40."""
    n = len(payload)
    out = bytearray(b"mozLz40\x00")
    out.extend(struct.pack("<I", n))
    if n < 15:
        out.append(n << 4)
    else:
        out.append(0xF0)
        rem = n - 15
        while rem >= 255:
            out.append(255)
            rem -= 255
        out.append(rem)
    out.extend(payload)
    return bytes(out)


class TestBrowserTracker(unittest.TestCase):
    def test_domain_and_title_helpers(self) -> None:
        self.assertEqual(extract_domain("https://www.youtube.com/watch?v=123"), "youtube.com")
        self.assertEqual(extract_domain("https://stats.stackexchange.com/questions/1"), "stats.stackexchange.com")
        self.assertEqual(extract_domain("about:preferences"), "about:preferences")
        self.assertEqual(strip_browser_suffix("R Project Home — Mozilla Firefox"), "R Project Home")
        self.assertEqual(strip_browser_suffix("GitHub - Google Chrome"), "GitHub")

    def test_mozlz4_and_firefox_resolution(self) -> None:
        doc = {
            "windows": [
                {
                    "selected": 1,
                    "tabs": [
                        {
                            "index": 1,
                            "entries": [
                                {"url": "https://www.arxiv.org/abs/2401.00001", "title": "Bayesian Time Series"}
                            ],
                        },
                        {
                            "index": 1,
                            "entries": [
                                {"url": "https://www.r-project.org/", "title": "The R Project for Statistical Computing"}
                            ],
                        },
                    ],
                }
            ]
        }
        raw_json = json.dumps(doc).encode("utf-8")
        blob = _encode_mozlz4_literals(raw_json)
        self.assertEqual(decompress_mozlz4(blob), raw_json)

        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            prof = tmp_path / ".mozilla" / "firefox" / "test.default-release"
            rec_dir = prof / "sessionstore-backups"
            rec_dir.mkdir(parents=True)
            (rec_dir / "recovery.jsonlz4").write_bytes(blob)

            places = prof / "places.sqlite"
            conn = sqlite3.connect(str(places))
            conn.execute(
                "CREATE TABLE moz_places (id INTEGER PRIMARY KEY, url TEXT, title TEXT, last_visit_date INTEGER)"
            )
            conn.execute(
                "INSERT INTO moz_places (url, title, last_visit_date) VALUES (?, ?, ?)",
                ("https://cran.r-project.org/web/packages/", "CRAN Packages", 9999999),
            )
            conn.commit()
            conn.close()

            old_home = os.environ.get("HOME")
            os.environ["HOME"] = str(tmp_path)
            try:
                bt = BrowserTracker()
                tabs = bt.get_open_firefox_tabs()
                self.assertEqual(len(tabs), 2)

                dom, url, title = bt.resolve_active_browser_page(
                    "firefox", "Bayesian Time Series — Mozilla Firefox"
                )
                self.assertEqual(dom, "arxiv.org")
                self.assertEqual(url, "https://www.arxiv.org/abs/2401.00001")
                self.assertEqual(title, "Bayesian Time Series")

                dom2, url2, _ = bt.resolve_active_browser_page(
                    "firefox", "CRAN Packages — Mozilla Firefox"
                )
                self.assertEqual(dom2, "cran.r-project.org")
                self.assertEqual(url2, "https://cran.r-project.org/web/packages/")

                # Waterfox profile discovery
                wf_prof = tmp_path / ".waterfox" / "wf.default" / "sessionstore-backups"
                wf_prof.mkdir(parents=True)
                (wf_prof / "recovery.jsonlz4").write_bytes(blob)
                wf_tabs = bt.get_open_firefox_tabs()
                self.assertTrue(any(t.browser == "waterfox" for t in wf_tabs))

                # Chromium Profile 2 History resolution
                chrom_hist = tmp_path / ".config" / "google-chrome" / "Profile 2" / "History"
                chrom_hist.parent.mkdir(parents=True)
                cc = sqlite3.connect(str(chrom_hist))
                cc.execute("CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT, last_visit_time INTEGER)")
                cc.execute(
                    "INSERT INTO urls (url, title, last_visit_time) VALUES (?, ?, ?)",
                    ("https://scipy.org/doc/", "SciPy Documentation", 888888),
                )
                cc.commit()
                cc.close()
                cdom, curl, _ = bt.resolve_active_browser_page(
                    "google-chrome", "SciPy Documentation - Google Chrome"
                )
                self.assertEqual(cdom, "scipy.org")
                self.assertEqual(curl, "https://scipy.org/doc/")
            finally:
                if old_home is not None:
                    os.environ["HOME"] = old_home


if __name__ == "__main__":
    unittest.main()
