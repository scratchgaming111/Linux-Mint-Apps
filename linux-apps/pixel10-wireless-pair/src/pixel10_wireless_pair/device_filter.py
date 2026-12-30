"""Strict Google Pixel 10 device identification and filtering."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable, Mapping


# Matches exact "Pixel 10" or "Google Pixel 10" (NOT Pixel 10 Pro / XL / Fold / a, NOT Pixel Watch).
_PIXEL10_EXACT_RE = re.compile(r"^(?:google[\s_-]*)?pixel[\s_-]*10$", re.IGNORECASE)
_PIXEL10_VARIANT_RE = re.compile(
    r"(?:google[\s_-]*)?pixel[\s_-]*10[\s_-]*(?:pro|xl|fold|a)\b",
    re.IGNORECASE,
)
_WATCH_RE = re.compile(r"\bwatch\b|wear[\s_-]*os", re.IGNORECASE)


@dataclass(frozen=True)
class FilterDecision:
    """Result of checking whether a device/service is a Google Pixel 10."""

    status: str  # "allow", "reject", "unknown"
    reason: str
    detected_name: str = ""

    @property
    def is_allowed(self) -> bool:
        return self.status == "allow"

    @property
    def is_rejected(self) -> bool:
        return self.status == "reject"


def is_pixel10_model_name(name: str) -> bool:
    """Return True only if name identifies a Google Pixel 10 phone."""
    cleaned = name.strip().replace("_", " ")
    if not cleaned:
        return False
    if _WATCH_RE.search(cleaned):
        return False
    if _PIXEL10_VARIANT_RE.search(cleaned):
        return False
    return bool(_PIXEL10_EXACT_RE.fullmatch(cleaned))


def is_non_pixel10_model_name(name: str) -> bool:
    """Return True if name is non-empty and definitely NOT a Google Pixel 10."""
    cleaned = name.strip()
    if not cleaned:
        return False
    return not is_pixel10_model_name(cleaned)


def evaluate_model_props(manufacturer: str, model: str) -> FilterDecision:
    """Evaluate `ro.product.manufacturer` and `ro.product.model` from ADB getprop."""
    mfg = manufacturer.strip()
    mdl = model.strip()
    label = f"{mfg} {mdl}".strip() if mfg and mfg.lower() not in mdl.lower() else mdl
    if not mdl:
        return FilterDecision(
            status="unknown",
            reason="Could not read device model property (ro.product.model).",
            detected_name=label,
        )
    if mfg and "google" not in mfg.lower():
        return FilterDecision(
            status="reject",
            reason=f"Blocked: manufacturer is '{mfg}' (expected Google Pixel 10).",
            detected_name=label,
        )
    if is_pixel10_model_name(mdl):
        return FilterDecision(
            status="allow",
            reason=f"Verified {label}.",
            detected_name=label or "Google Pixel 10",
        )
    return FilterDecision(
        status="reject",
        reason=f"Blocked: detected '{label or mdl}', but this app only pairs Google Pixel 10.",
        detected_name=label or mdl,
    )


def _extract_names_from_txt(txt: Mapping[str, str]) -> list[str]:
    names: list[str] = []
    for key in ("name", "given_name", "model", "product"):
        val = txt.get(key, "").strip()
        if val and val not in names:
            names.append(val)
    return names


def _norm_host(host: str) -> str:
    return host.strip().rstrip(".").lower()


def evaluate_mdns_service(
    *,
    hostname: str,
    address: str,
    txt: Mapping[str, str],
    expected_hostname: str = "",
    known_serial: str = "",
    peer_services: Iterable[object] = (),
) -> FilterDecision:
    """Classify an mDNS wireless debugging service as allow / reject / unknown for Pixel 10.

    Checks in priority order:
      1. Explicit TXT metadata on the service itself (`name`, `given_name`, `model`).
      2. TXT metadata on any matching `_adb-tls-connect._tcp` peer sharing hostname or IP.
      3. Serial match against previously verified Pixel 10 serial.
      4. Hostname match against configured expected Pixel 10 hostname.
    """
    own_names = _extract_names_from_txt(txt)
    for name in own_names:
        if is_pixel10_model_name(name):
            return FilterDecision(
                status="allow",
                reason=f"Matched Pixel 10 mDNS name '{name}'.",
                detected_name=name,
            )
    if own_names:
        first = own_names[0]
        return FilterDecision(
            status="reject",
            reason=f"Blocked: mDNS reports '{first}', not Google Pixel 10.",
            detected_name=first,
        )

    own_serial = txt.get("serial", "").strip()
    if known_serial and own_serial and own_serial.lower() == known_serial.strip().lower():
        return FilterDecision(
            status="allow",
            reason=f"Matched saved Pixel 10 serial ({own_serial}).",
            detected_name="Google Pixel 10",
        )

    norm_host = _norm_host(hostname)
    clean_addr = address.strip().strip("[]").lower()
    exp_host = _norm_host(expected_hostname)

    # Cross-reference live connect records sharing the same hostname or IP address.
    for peer in peer_services:
        peer_host = _norm_host(getattr(peer, "hostname", ""))
        peer_addr = str(getattr(peer, "address", "")).strip().strip("[]").lower()
        same_host = bool(norm_host and peer_host and norm_host == peer_host)
        same_addr = bool(clean_addr and peer_addr and clean_addr == peer_addr)
        if not (same_host or same_addr):
            continue
        peer_txt = getattr(peer, "txt", {}) or {}
        peer_names = _extract_names_from_txt(peer_txt)
        for pname in peer_names:
            if is_pixel10_model_name(pname):
                return FilterDecision(
                    status="allow",
                    reason=f"Matched Pixel 10 via mDNS connect record ('{pname}').",
                    detected_name=pname,
                )
        if peer_names:
            first = peer_names[0]
            return FilterDecision(
                status="reject",
                reason=f"Blocked: host/IP belongs to '{first}', not Google Pixel 10.",
                detected_name=first,
            )

    if exp_host and norm_host and norm_host == exp_host:
        return FilterDecision(
            status="allow",
            reason=f"Matched configured Pixel 10 hostname ({hostname}).",
            detected_name="Google Pixel 10",
        )

    return FilterDecision(
        status="unknown",
        reason="Device identity not yet advertised via mDNS TXT; will verify model after connect.",
        detected_name="",
    )


def evaluate_endpoint_against_services(
    *,
    host: str,
    expected_hostname: str,
    services: Iterable[object],
) -> FilterDecision:
    """Check a manually entered IP or mDNS hostname against known Pixel 10 rules and live mDNS."""
    norm_host = _norm_host(host)
    exp_host = _norm_host(expected_hostname)

    matching = []
    for svc in services:
        shost = _norm_host(getattr(svc, "hostname", ""))
        saddr = str(getattr(svc, "address", "")).strip().strip("[]").lower()
        if norm_host and (norm_host == shost or norm_host == saddr):
            matching.append(svc)

    # Reject immediately if any matching service explicitly belongs to another device.
    for svc in matching:
        names = _extract_names_from_txt(getattr(svc, "txt", {}) or {})
        for name in names:
            if is_non_pixel10_model_name(name):
                return FilterDecision(
                    status="reject",
                    reason=f"Blocked: {host} belongs to '{name}', not Google Pixel 10.",
                    detected_name=name,
                )

    for svc in matching:
        names = _extract_names_from_txt(getattr(svc, "txt", {}) or {})
        for name in names:
            if is_pixel10_model_name(name):
                return FilterDecision(
                    status="allow",
                    reason=f"Matched Pixel 10 ({name}).",
                    detected_name=name,
                )

    if exp_host and norm_host == exp_host:
        return FilterDecision(
            status="allow",
            reason=f"Matched configured Pixel 10 hostname ({expected_hostname}).",
            detected_name="Google Pixel 10",
        )

    return FilterDecision(
        status="unknown",
        reason="No mDNS identity found for this address yet; model will be verified after connecting.",
        detected_name="",
    )
