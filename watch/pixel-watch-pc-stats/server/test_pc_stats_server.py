#!/usr/bin/env python3
"""Unit and HTTP integration tests for pc_stats_server v3."""

from __future__ import annotations

import json
import sys
import threading
import time
import unittest
from pathlib import Path
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pc_stats_server as srv  # noqa: E402


class TestPcStatsServer(unittest.TestCase):
    def test_parse_iw_link(self) -> None:
        sample = """Connected to ec:08:6b:71:ee:ac (on wlo1)
        SSID: TP-LINK_EEAC_5G_1
        signal: -40 dBm
        rx bitrate: 866.7 MBit/s VHT-MCS 9 80MHz short GI VHT-NSS 2
        tx bitrate: 780.0 MBit/s
"""
        sig, rate = srv.parse_iw_link(sample)
        self.assertEqual(sig, -40)
        self.assertEqual(rate, 866.7)
        self.assertEqual(srv.parse_iw_link("Not connected."), (None, None))

    def test_collector_snapshot_and_history(self) -> None:
        collector = srv.StatsCollector(interval=0.5, enable_wifi_link=True)
        snap = collector.get()
        self.assertEqual(snap["version"], 3)
        for key in (
            "hostname",
            "ip",
            "cpu_percent",
            "cpu_per_core",
            "ram_percent",
            "disk_free_gb",
            "net_rx_bps",
            "net_tx_bps",
            "battery_health_pct",
            "battery_cycles",
            "battery_charge_limit",
            "gpu_freq_mhz",
            "gpu_max_freq_mhz",
            "wifi_temp_c",
            "wifi_signal_dbm",
            "top_cpu",
            "top_mem",
        ):
            self.assertIn(key, snap, f"missing key {key}")
        for proc in snap["top_cpu"] + snap["top_mem"]:
            self.assertIn("mem_mb", proc)

        hist = collector.get_history()
        self.assertEqual(len(hist["cpu_history"]), 1)
        self.assertEqual(len(hist["ram_history"]), 1)

    def test_http_endpoints(self) -> None:
        collector = srv.StatsCollector(interval=0.5, enable_wifi_link=False)
        server = srv.ReusableHTTPServer(("127.0.0.1", 0), srv.make_handler(collector))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            time.sleep(0.05)
            with urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as r:
                self.assertEqual(r.status, 200)
                health = json.loads(r.read())
                self.assertTrue(health["ok"])
                self.assertEqual(health["version"], 3)

            with urlopen(f"http://127.0.0.1:{port}/stats", timeout=2) as r:
                stats = json.loads(r.read())
                self.assertNotIn("cpu_history", stats)
                self.assertEqual(stats["version"], 3)

            with urlopen(f"http://127.0.0.1:{port}/stats?history=1", timeout=2) as r:
                stats_h = json.loads(r.read())
                self.assertIn("cpu_history", stats_h)
                self.assertGreaterEqual(len(stats_h["cpu_history"]), 1)

            with urlopen(f"http://127.0.0.1:{port}/history", timeout=2) as r:
                hist = json.loads(r.read())
                self.assertIn("net_rx_history", hist)
                self.assertIn("net_tx_history", hist)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
