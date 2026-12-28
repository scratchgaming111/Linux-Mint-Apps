"""Unit tests for ADB/Avahi parsing and connection logic."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from pixel_watch_connect.adb_client import (
    CommandResult,
    connect_target,
    pair_target,
    parse_adb_devices,
    parse_avahi_browse_parseable,
    parse_avahi_resolve_output,
    parse_getent_output,
    troubleshoot_hint,
)
from pixel_watch_connect.parser import parse_endpoint


class TestAdbClient(unittest.TestCase):
    def test_parse_avahi_resolve_output(self) -> None:
        out = "Android_1ME5AXEE.local\t192.168.0.165\n"
        self.assertEqual(parse_avahi_resolve_output(out), "192.168.0.165")

    def test_parse_getent_output(self) -> None:
        out = "192.168.0.165   STREAM Android_1ME5AXEE.local\n192.168.0.165   DGRAM\n"
        self.assertEqual(parse_getent_output(out), "192.168.0.165")

    def test_parse_avahi_browse_parseable(self) -> None:
        sample = "\n".join(
            [
                "+;wlan0;IPv4;adb-1ME5AXEE-abc;_adb-tls-connect._tcp;local",
                "=;wlan0;IPv6;adb-1ME5AXEE-abc;_adb-tls-connect._tcp;local;Android_1ME5AXEE.local;fe80::1;43047;",
                "=;wlan0;IPv4;adb-1ME5AXEE-abc;_adb-tls-connect._tcp;local;Android_1ME5AXEE.local;192.168.0.165;43047;",
                "=;wlan0;IPv4;adb-1ME5AXEE-pair;_adb-tls-pairing._tcp;local;Android_1ME5AXEE.local;192.168.0.165;37123;",
            ]
        )
        services = parse_avahi_browse_parseable(sample)
        self.assertEqual(len(services), 3)
        # First entry should be IPv4 connect service
        self.assertFalse(services[0].is_pairing)
        self.assertEqual(services[0].protocol, "IPv4")
        self.assertEqual(services[0].mdns_endpoint, "Android_1ME5AXEE.local:43047")
        self.assertEqual(services[0].ip_endpoint, "192.168.0.165:43047")
        # Last entry should be pairing
        self.assertTrue(services[-1].is_pairing)
        self.assertEqual(services[-1].port, 37123)

    def test_parse_adb_devices(self) -> None:
        out = "\n".join(
            [
                "List of devices attached",
                "192.168.0.165:43047    device product:seluna model:Pixel_Watch_5 device:seluna transport_id:2",
                "adb-1ME5AXEE-xyz._adb-tls-connect._tcp offline transport_id:3",
            ]
        )
        devices = parse_adb_devices(out)
        self.assertEqual(len(devices), 2)
        self.assertEqual(devices[0].serial, "192.168.0.165:43047")
        self.assertEqual(devices[0].state, "device")
        self.assertEqual(devices[0].model, "Pixel Watch 5")
        self.assertEqual(devices[0].transport_id, "2")
        self.assertEqual(devices[1].state, "offline")

    def test_connect_mdns_auto_resolves_to_ipv4(self) -> None:
        ep = parse_endpoint("Android_1ME5AXEE.local:4304", require_port=True)
        with patch("pixel_watch_connect.adb_client.resolve_mdns", return_value=("192.168.0.165", ["$ avahi-resolve"])), patch(
            "pixel_watch_connect.adb_client.run_command",
            return_value=CommandResult(["adb", "connect", "192.168.0.165:4304"], 0, "connected to 192.168.0.165:4304\n", ""),
        ) as mock_run:
            res = connect_target(ep, auto_resolve_mdns=True, adb_path="/usr/bin/adb")
        self.assertTrue(res.ok)
        self.assertEqual(res.resolved_ip, "192.168.0.165")
        self.assertEqual(res.target_used, "192.168.0.165:4304")
        mock_run.assert_called_once_with(["/usr/bin/adb", "connect", "192.168.0.165:4304"], timeout=15)

    def test_connect_mdns_falls_back_to_original_hostname(self) -> None:
        ep = parse_endpoint("Android_1ME5AXEE.local:4304", require_port=True)
        side_effects = [
            CommandResult(["/usr/bin/adb", "connect", "192.168.0.99:4304"], 0, "failed to connect to 192.168.0.99:4304\n", ""),
            CommandResult(["/usr/bin/adb", "connect", "Android_1ME5AXEE.local:4304"], 0, "connected to Android_1ME5AXEE.local:4304\n", ""),
        ]
        with patch("pixel_watch_connect.adb_client.resolve_mdns", return_value=("192.168.0.99", [])), patch(
            "pixel_watch_connect.adb_client.run_command",
            side_effect=side_effects,
        ):
            res = connect_target(ep, auto_resolve_mdns=True, adb_path="/usr/bin/adb")
        self.assertTrue(res.ok)
        self.assertEqual(res.target_used, "Android_1ME5AXEE.local:4304")

    def test_connect_ip_direct(self) -> None:
        ep = parse_endpoint("192.168.0.165:43047", require_port=True)
        with patch(
            "pixel_watch_connect.adb_client.run_command",
            return_value=CommandResult(["/usr/bin/adb", "connect", "192.168.0.165:43047"], 0, "connected to 192.168.0.165:43047\n", ""),
        ) as mock_run:
            res = connect_target(ep, auto_resolve_mdns=True, adb_path="/usr/bin/adb")
        self.assertTrue(res.ok)
        self.assertEqual(res.target_used, "192.168.0.165:43047")
        mock_run.assert_called_once()

    def test_pair_target_success(self) -> None:
        ep = parse_endpoint("Android_1ME5AXEE.local:37123", require_port=True)
        with patch("pixel_watch_connect.adb_client.resolve_mdns", return_value=("192.168.0.165", [])), patch(
            "pixel_watch_connect.adb_client.run_command",
            return_value=CommandResult(["/usr/bin/adb", "pair", "192.168.0.165:37123", "123456"], 0, "Successfully paired to 192.168.0.165:37123\n", ""),
        ):
            res = pair_target(ep, "123 456", auto_resolve_mdns=True, adb_path="/usr/bin/adb")
        self.assertTrue(res.ok)
        self.assertEqual(res.target_used, "192.168.0.165:37123")

    def test_troubleshoot_hint(self) -> None:
        self.assertIn("changes the Wireless debugging port", troubleshoot_hint("Connection refused"))
        self.assertIn("Pair device", troubleshoot_hint("failed to connect to 192.168.0.165:43047"))


if __name__ == "__main__":
    unittest.main()
