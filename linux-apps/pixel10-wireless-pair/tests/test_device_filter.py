"""Unit tests for Pixel 10-only device filtering."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from pixel10_wireless_pair.device_filter import (
    evaluate_endpoint_against_services,
    evaluate_mdns_service,
    evaluate_model_props,
    is_pixel10_model_name,
)


class DeviceFilterTests(unittest.TestCase):
    def test_exact_pixel10_model_names(self) -> None:
        self.assertTrue(is_pixel10_model_name("Pixel 10"))
        self.assertTrue(is_pixel10_model_name("Google Pixel 10"))
        self.assertTrue(is_pixel10_model_name("Pixel_10"))
        self.assertTrue(is_pixel10_model_name("pixel 10"))

    def test_rejects_other_models_and_variants(self) -> None:
        for other in (
            "Pixel Watch 5",
            "Google Pixel Watch 3",
            "Pixel 10 Pro",
            "Pixel 10 Pro XL",
            "Pixel 10 Pro Fold",
            "Pixel 10a",
            "Pixel 9",
            "Galaxy S25",
            "",
        ):
            self.assertFalse(is_pixel10_model_name(other), f"Should reject: {other!r}")

    def test_evaluate_model_props(self) -> None:
        self.assertEqual(evaluate_model_props("Google", "Pixel 10").status, "allow")
        self.assertEqual(evaluate_model_props("Google", "Pixel Watch 5").status, "reject")
        self.assertEqual(evaluate_model_props("Google", "Pixel 10 Pro").status, "reject")
        self.assertEqual(evaluate_model_props("Samsung", "Pixel 10").status, "reject")
        self.assertEqual(evaluate_model_props("Google", "").status, "unknown")

    def test_mdns_cross_references_peer_connect_record(self) -> None:
        watch_peer = SimpleNamespace(
            hostname="Android_1ME5AXEE.local",
            address="192.168.0.153",
            txt={"name": "Pixel Watch 5", "given_name": "Pixel Watch 5"},
        )
        phone_peer = SimpleNamespace(
            hostname="Android_8Y5S1W6P.local",
            address="192.168.0.102",
            txt={"name": "Pixel 10", "given_name": "Pixel 10"},
        )
        watch_decision = evaluate_mdns_service(
            hostname="Android_1ME5AXEE.local",
            address="192.168.0.153",
            txt={},
            expected_hostname="Android_8Y5S1W6P.local",
            peer_services=[watch_peer, phone_peer],
        )
        self.assertEqual(watch_decision.status, "reject")

        phone_decision = evaluate_mdns_service(
            hostname="Android_8Y5S1W6P.local",
            address="192.168.0.102",
            txt={},
            expected_hostname="Android_8Y5S1W6P.local",
            peer_services=[watch_peer, phone_peer],
        )
        self.assertEqual(phone_decision.status, "allow")

    def test_mdns_hostname_fallback_when_no_txt(self) -> None:
        decision = evaluate_mdns_service(
            hostname="Android_8Y5S1W6P.local",
            address="192.168.0.199",
            txt={},
            expected_hostname="Android_8Y5S1W6P.local",
        )
        self.assertEqual(decision.status, "allow")

    def test_endpoint_check_blocks_watch_ip(self) -> None:
        watch = SimpleNamespace(
            hostname="Android_1ME5AXEE.local",
            address="192.168.0.153",
            txt={"name": "Pixel Watch 5"},
        )
        res = evaluate_endpoint_against_services(
            host="192.168.0.153",
            expected_hostname="Android_8Y5S1W6P.local",
            services=[watch],
        )
        self.assertEqual(res.status, "reject")


if __name__ == "__main__":
    unittest.main()
