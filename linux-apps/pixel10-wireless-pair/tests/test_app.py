"""Unit tests for parser, QR pairing, config, and ADB/Avahi helpers."""

from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from pixel10_wireless_pair.adb_client import (
    CommandResult,
    DiscoveredService,
    discover_services,
    find_adb,
    pair_and_verify,
    parse_adb_devices,
    parse_avahi_browse_output,
    parse_avahi_txt,
    run_command,
    troubleshoot_hint,
)
from pixel10_wireless_pair.config import AppConfig, load_config, save_config
from pixel10_wireless_pair.parser import (
    normalize_pairing_code,
    parse_endpoint,
    split_pasted_adb_pair,
)
from pixel10_wireless_pair.qr_pairing import (
    format_qr_ascii,
    generate_pairing_session,
    render_qr_png_bytes,
)


class ParserAndQrTests(unittest.TestCase):
    def test_parse_endpoint_variants(self) -> None:
        ep = parse_endpoint("192.168.0.102:37123", require_port=True)
        self.assertEqual(ep.host, "192.168.0.102")
        self.assertEqual(ep.port, 37123)
        self.assertTrue(ep.is_ip)

        ep2 = parse_endpoint("Android_8Y5S1W6P.local:37625", require_port=True)
        self.assertEqual(ep2.host, "Android_8Y5S1W6P.local")
        self.assertTrue(ep2.is_mdns)

        ep3 = parse_endpoint("[::1]:5555", require_port=True)
        self.assertEqual(ep3.format(), "[::1]:5555")

        with self.assertRaises(ValueError):
            parse_endpoint("192.168.0.102", require_port=True)

    def test_split_pasted_adb_pair(self) -> None:
        addr, code = split_pasted_adb_pair("adb pair 192.168.0.102:37123 482910")
        self.assertEqual(addr, "192.168.0.102:37123")
        self.assertEqual(code, "482910")

    def test_normalize_pairing_code(self) -> None:
        self.assertEqual(normalize_pairing_code("123 456"), "123456")
        self.assertEqual(normalize_pairing_code("123-456"), "123456")
        with self.assertRaises(ValueError):
            normalize_pairing_code("12345")
        with self.assertRaises(ValueError):
            normalize_pairing_code("abcdef")

    def test_qr_session_and_rendering(self) -> None:
        session = generate_pairing_session()
        self.assertTrue(session.service_name.startswith("studio-"))
        self.assertTrue(session.password.isalnum())
        self.assertEqual(
            session.payload,
            f"WIFI:T:ADB;S:{session.service_name};P:{session.password};;",
        )
        png = render_qr_png_bytes(session.payload)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        ascii_qr = format_qr_ascii(session.payload)
        self.assertIn("\n", ascii_qr)


class AdbAndConfigTests(unittest.TestCase):
    def test_parse_real_avahi_line(self) -> None:
        sample = (
            '+;wlo1;IPv4;adb-68231WRDTW61DQ-VEcp7J;_adb-tls-connect._tcp;local\n'
            '=;wlo1;IPv4;adb-68231WRDTW61DQ-VEcp7J;_adb-tls-connect._tcp;local;'
            'Android_1ME5AXEE.local;192.168.0.153;45039;'
            '"name=Pixel Watch 5" "api=37.2" "v=2.2" "serial=68231WRDTW61DQ" "given_name=Pixel Watch 5"\n'
        )
        svcs = parse_avahi_browse_output(sample)
        self.assertEqual(len(svcs), 1)
        self.assertEqual(svcs[0].hostname, "Android_1ME5AXEE.local")
        self.assertEqual(svcs[0].address, "192.168.0.153")
        self.assertEqual(svcs[0].port, 45039)
        self.assertEqual(svcs[0].txt["name"], "Pixel Watch 5")
        self.assertEqual(parse_avahi_txt('"name=Pixel\\03210"'), {"name": "Pixel 10"})

    def test_parse_adb_devices(self) -> None:
        out = (
            "List of devices attached\n"
            "192.168.0.102:37625 device product:frankel model:Pixel_10 device:frankel transport_id:2\n"
        )
        devs = parse_adb_devices(out)
        self.assertEqual(len(devs), 1)
        self.assertEqual(devs[0].model, "Pixel 10")

    def test_pair_blocks_watch_before_calling_adb_pair(self) -> None:
        cfg = AppConfig(expected_hostname="Android_8Y5S1W6P.local")
        watch = DiscoveredService(
            service_type="_adb-tls-connect._tcp",
            instance_name="adb-watch",
            hostname="Android_1ME5AXEE.local",
            address="192.168.0.153",
            port=45039,
            protocol="IPv4",
            txt={"name": "Pixel Watch 5"},
        )
        with patch("pixel10_wireless_pair.adb_client.run_command") as mock_run:
            res = pair_and_verify(
                target_host="192.168.0.153",
                port=44444,
                pairing_code="123456",
                cfg=cfg,
                peer_services=[watch],
                adb_path="/usr/bin/adb",
            )
        self.assertFalse(res.ok)
        self.assertTrue(res.blocked)
        mock_run.assert_not_called()

    def test_pair_disconnects_non_pixel10_after_connect(self) -> None:
        cfg = AppConfig(expected_hostname="Android_8Y5S1W6P.local")
        connect_svc = DiscoveredService(
            service_type="_adb-tls-connect._tcp",
            instance_name="adb-other",
            hostname="Android_OTHER.local",
            address="192.168.0.210",
            port=38888,
            protocol="IPv4",
            txt={},
        )

        def fake_run(cmd, timeout=15):
            if cmd[1] == "pair":
                return CommandResult(cmd, 0, "Successfully paired to 192.168.0.210:37777", "")
            if cmd[1] == "connect":
                return CommandResult(cmd, 0, "connected to 192.168.0.210:38888", "")
            if "getprop" in cmd and cmd[-1] == "ro.product.manufacturer":
                return CommandResult(cmd, 0, "Google\n", "")
            if "getprop" in cmd and cmd[-1] == "ro.product.model":
                return CommandResult(cmd, 0, "Pixel 9\n", "")
            if "getprop" in cmd and cmd[-1] == "ro.serialno":
                return CommandResult(cmd, 0, "ABC123\n", "")
            if cmd[1] == "disconnect":
                return CommandResult(cmd, 0, "disconnected 192.168.0.210:38888", "")
            return CommandResult(cmd, 0, "", "")

        with (
            patch("pixel10_wireless_pair.adb_client.discover_services", return_value=([connect_svc], [], "")),
            patch("pixel10_wireless_pair.adb_client.run_command", side_effect=fake_run) as mock_run,
        ):
            res = pair_and_verify(
                target_host="192.168.0.210",
                port=37777,
                pairing_code="secretpass",
                cfg=cfg,
                is_qr_password=True,
                hostname="Android_OTHER.local",
                txt={},
                peer_services=[connect_svc],
                adb_path="/usr/bin/adb",
            )
        self.assertFalse(res.ok)
        self.assertTrue(res.blocked)
        self.assertTrue(any(c.args[0][1] == "disconnect" for c in mock_run.call_args_list))

    def test_config_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            cfg = AppConfig()
            cfg.record_verified_pixel10(
                hostname="Android_8Y5S1W6P.local",
                ip="192.168.0.105",
                connect_port=40123,
                serial="SERIAL123",
            )
            save_config(cfg, path)
            loaded = load_config(path)
            self.assertEqual(loaded.last_ip, "192.168.0.105")
            self.assertEqual(loaded.last_connect_port, 40123)
            self.assertEqual(loaded.last_serial, "SERIAL123")

    def test_run_command_preserves_partial_output_on_timeout(self) -> None:
        sample_bytes = (
            b'=;wlo1;IPv4;adb-61270DLCR005Q1-ltly5A;_adb-tls-pairing._tcp;local;'
            b'Android_8Y5S1W6P.local;192.168.0.102;41999;"name=Pixel 10"\n'
        )
        timeout_exc = subprocess.TimeoutExpired(
            cmd=["avahi-browse", "-rpt", "_adb-tls-pairing._tcp"],
            timeout=3,
            output=sample_bytes,
            stderr=b"Timeout waiting on stale record",
        )
        with patch("pixel10_wireless_pair.adb_client.subprocess.run", side_effect=timeout_exc):
            res = run_command(["avahi-browse", "-rpt", "_adb-tls-pairing._tcp"], timeout=3)
        self.assertEqual(res.returncode, 124)
        self.assertIn("Android_8Y5S1W6P.local", res.stdout)
        self.assertIn("Timed out after 3s.", res.stderr)

    def test_discover_services_keeps_resolved_entries_when_avahi_times_out(self) -> None:
        partial = (
            '=;wlo1;IPv4;adb-61270DLCR005Q1-ltly5A;_adb-tls-pairing._tcp;local;'
            'Android_8Y5S1W6P.local;192.168.0.102;41999;'
            '"name=Pixel 10" "given_name=Pixel 10"\n'
        )

        def fake_run(cmd, timeout=5):
            if "_adb-tls-pairing._tcp" in cmd:
                return CommandResult(cmd, 124, partial, "Timed out after 5s.")
            return CommandResult(cmd, 0, "", "")

        with (
            patch("pixel10_wireless_pair.adb_client.find_avahi_tool", return_value="/usr/bin/avahi-browse"),
            patch("pixel10_wireless_pair.adb_client.run_command", side_effect=fake_run),
        ):
            svcs, logs, hint = discover_services(timeout=5)
        self.assertEqual(len(svcs), 1)
        self.assertEqual(svcs[0].ip_endpoint, "192.168.0.102:41999")
        self.assertEqual(hint, "")
        self.assertTrue(any("kept 1 resolved service" in line for line in logs))

    def test_find_adb_prefers_newer_sdk_over_debian(self) -> None:
        sdk = Path("/fake/sdk/adb")
        deb = Path("/usr/bin/adb")

        def fake_probe(path: str):
            if path == str(sdk):
                return ("37.0.3-16887417", (37, 0, 3))
            return ("34.0.5-debian", (34, 0, 5))

        with (
            patch("pixel10_wireless_pair.adb_client._candidate_adb_paths", return_value=[deb, sdk]),
            patch("pixel10_wireless_pair.adb_client._probe_adb_version", side_effect=fake_probe),
        ):
            self.assertEqual(find_adb(), str(sdk))

    def test_pair_restarts_adb_and_retries_on_protocol_fault(self) -> None:
        cfg = AppConfig(expected_hostname="Android_8Y5S1W6P.local", auto_connect_after_pair=False)
        pairing_svc = DiscoveredService(
            service_type="_adb-tls-pairing._tcp",
            instance_name="adb-61270DLCR005Q1-ltly5A",
            hostname="Android_8Y5S1W6P.local",
            address="192.168.0.102",
            port=41999,
            protocol="IPv4",
            txt={"name": "Pixel 10"},
        )
        pair_calls = 0

        def fake_run(cmd, timeout=15):
            nonlocal pair_calls
            if cmd[1] == "pair":
                pair_calls += 1
                if pair_calls == 1:
                    return CommandResult(cmd, 1, "", "error: protocol fault (couldn't read status length): Success")
                return CommandResult(cmd, 0, "Successfully paired to 192.168.0.102:41999", "")
            if cmd[1] in ("kill-server", "start-server"):
                return CommandResult(cmd, 0, "", "")
            return CommandResult(cmd, 0, "", "")

        with (
            patch("pixel10_wireless_pair.adb_client.resolve_mdns", return_value=(None, [])),
            patch("pixel10_wireless_pair.adb_client.run_command", side_effect=fake_run) as mock_run,
        ):
            res = pair_and_verify(
                target_host="Android_8Y5S1w6P.local",
                port=41999,
                pairing_code="523575",
                cfg=cfg,
                hostname="Android_8Y5S1w6P.local",
                peer_services=[pairing_svc],
                adb_path="/home/linux/Android/Sdk/platform-tools/adb",
            )
        self.assertTrue(res.ok)
        self.assertEqual(res.target_used, "192.168.0.102:41999")
        self.assertEqual(pair_calls, 2)
        cmds = [c.args[0][1] for c in mock_run.call_args_list]
        self.assertEqual(cmds, ["pair", "kill-server", "start-server", "pair"])

    def test_troubleshoot_hint_distinguishes_protocol_fault(self) -> None:
        fault_hint = troubleshoot_hint("error: protocol fault (couldn't read status length): Success")
        self.assertIn("ADB server crashed", fault_hint)
        pw_hint = troubleshoot_hint("Failed: Wrong password or connection was dropped.")
        self.assertIn("Pairing code or QR session expired", pw_hint)


if __name__ == "__main__":
    unittest.main()
