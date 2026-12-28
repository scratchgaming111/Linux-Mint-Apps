"""Unit tests for endpoint and pairing code parsing."""

from __future__ import annotations

import unittest

from pixel_watch_connect.parser import normalize_pairing_code, parse_endpoint


class TestParser(unittest.TestCase):
    def test_mdns_with_port(self) -> None:
        ep = parse_endpoint("Android_1ME5AXEE.local:4304", require_port=True)
        self.assertEqual(ep.host, "Android_1ME5AXEE.local")
        self.assertEqual(ep.port, 4304)
        self.assertTrue(ep.is_mdns)
        self.assertFalse(ep.is_ip)
        self.assertEqual(ep.format(), "Android_1ME5AXEE.local:4304")
        self.assertEqual(ep.format(override_host="192.168.0.165"), "192.168.0.165:4304")

    def test_ipv4_with_port(self) -> None:
        ep = parse_endpoint("192.168.0.165:43047", require_port=True)
        self.assertEqual(ep.host, "192.168.0.165")
        self.assertEqual(ep.port, 43047)
        self.assertTrue(ep.is_ip)
        self.assertFalse(ep.is_mdns)
        self.assertEqual(ep.format(), "192.168.0.165:43047")

    def test_pixel10_mdns_and_ipv4(self) -> None:
        ep_mdns = parse_endpoint("Android_8Y5S1W6P.local:37625", require_port=True)
        self.assertEqual(ep_mdns.host, "Android_8Y5S1W6P.local")
        self.assertEqual(ep_mdns.port, 37625)
        self.assertTrue(ep_mdns.is_mdns)
        ep_ip = parse_endpoint("192.168.0.102:37625", require_port=True)
        self.assertEqual(ep_ip.host, "192.168.0.102")
        self.assertEqual(ep_ip.port, 37625)
        self.assertTrue(ep_ip.is_ip)

    def test_strips_adb_prefix_and_quotes(self) -> None:
        ep = parse_endpoint("  adb connect 'Android_1ME5AXEE.local:4304'  ", require_port=True)
        self.assertEqual(ep.format(), "Android_1ME5AXEE.local:4304")

    def test_bare_hostname_appends_local(self) -> None:
        ep = parse_endpoint("Android_1ME5AXEE:4304", require_port=True, append_local_if_bare=True)
        self.assertEqual(ep.host, "Android_1ME5AXEE.local")
        self.assertEqual(ep.port, 4304)

    def test_bracketed_ipv6(self) -> None:
        ep = parse_endpoint("[fe80::1]:5555", require_port=True)
        self.assertEqual(ep.host, "fe80::1")
        self.assertEqual(ep.port, 5555)
        self.assertTrue(ep.is_ipv6)
        self.assertEqual(ep.format(), "[fe80::1]:5555")

    def test_missing_port_rejected_when_required(self) -> None:
        with self.assertRaises(ValueError):
            parse_endpoint("Android_1ME5AXEE.local", require_port=True)

    def test_invalid_ports_rejected(self) -> None:
        for bad in ("192.168.0.165:0", "192.168.0.165:70000", "192.168.0.165:abc"):
            with self.assertRaises(ValueError):
                parse_endpoint(bad, require_port=True)

    def test_pairing_code_normalization(self) -> None:
        self.assertEqual(normalize_pairing_code("123 456"), "123456")
        self.assertEqual(normalize_pairing_code("123-456"), "123456")
        for bad in ("", "12345", "1234567", "12ab56"):
            with self.assertRaises(ValueError):
                normalize_pairing_code(bad)


if __name__ == "__main__":
    unittest.main()
