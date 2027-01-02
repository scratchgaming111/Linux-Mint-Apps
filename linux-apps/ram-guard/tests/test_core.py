"""Unit tests for RAM Guard core modules."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from ram_guard.metrics import ProcessEntry, format_kb, group_processes, parse_meminfo
from ram_guard.prompts import BUILTIN_PROMPTS, build_prompt


SAMPLE_MEMINFO = """MemTotal:       15828632 kB
MemFree:         3526488 kB
MemAvailable:    5926312 kB
Buffers:          268328 kB
Cached:          2092184 kB
SReclaimable:     406356 kB
Shmem:            102616 kB
SwapTotal:             0 kB
SwapFree:              0 kB
AnonPages:       2837096 kB
Slab:             614732 kB
GPUActive:        667460 kB
GPUReclaim:      6004340 kB
"""


class TestRamGuardCore(unittest.TestCase):
    def test_parse_meminfo(self) -> None:
        snap = parse_meminfo(SAMPLE_MEMINFO)
        self.assertEqual(snap.total_kb, 15828632)
        self.assertEqual(snap.used_kb, 15828632 - 5926312)
        self.assertEqual(snap.gpu_reclaim_kb, 6004340)
        self.assertEqual(snap.swap_used_kb, 0)
        self.assertGreater(snap.used_pct, 60.0)
        self.assertGreater(snap.apps_est_kb, 0)

    def test_format_kb(self) -> None:
        self.assertEqual(format_kb(512), "512 KiB")
        self.assertEqual(format_kb(2048), "2.0 MiB")
        self.assertEqual(format_kb(1024 * 1024 * 3), "3.0 GiB")

    def test_group_processes(self) -> None:
        procs = [
            ProcessEntry(100, "firefox-bin", "linux", 500000, "/usr/lib/firefox/firefox", mem_pct=3.0),
            ProcessEntry(101, "Isolated Web Co", "linux", 300000, "/usr/lib/firefox/firefox-bin -contentproc", mem_pct=1.8),
            ProcessEntry(200, "cinnamon", "linux", 200000, "cinnamon --replace", mem_pct=1.2, protected=True),
        ]
        grouped = group_processes(procs, total_kb=16000000)
        self.assertEqual(len(grouped), 2)
        self.assertEqual(grouped[0].name, "firefox")
        self.assertEqual(grouped[0].count, 2)
        self.assertEqual(grouped[0].rss_kb, 800000)
        self.assertEqual(grouped[1].name, "cinnamon")
        self.assertTrue(grouped[1].protected)

    def test_build_prompt_contains_snapshot(self) -> None:
        self.assertGreaterEqual(len(BUILTIN_PROMPTS), 5)
        prompt = build_prompt("gpu")
        self.assertIn("GPUActive", prompt)
        self.assertIn("LIVE SYSTEM RAM SNAPSHOT", prompt)
        custom = build_prompt("custom", "Why is my browser using so much RAM?")
        self.assertIn("Why is my browser using so much RAM?", custom)
        self.assertIn("LIVE SYSTEM RAM SNAPSHOT", custom)


if __name__ == "__main__":
    unittest.main()
