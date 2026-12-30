"""Parsing utilities for endpoints, 6-digit pairing codes, and pasted ADB commands."""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import re


_PORT_RE = re.compile(r"^\d+$")
_HOSTNAME_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9])?$")
_ADB_PAIR_CMD_RE = re.compile(
    r"^\s*adb\s+pair\s+(?P<addr>\S+)(?:\s+(?P<code>[\d\s-]{6,}))?\s*$",
    re.IGNORECASE,
)
_ADB_PREFIX_RE = re.compile(r"^\s*adb\s+(?:connect|pair)\s+", re.IGNORECASE)
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")


@dataclass(frozen=True)
class Endpoint:
    """A parsed host and optional port endpoint."""

    host: str
    port: int | None
    raw: str

    @property
    def is_ip(self) -> bool:
        return is_ip_address(self.host)

    @property
    def is_ipv6(self) -> bool:
        try:
            return isinstance(ipaddress.ip_address(self.host), ipaddress.IPv6Address)
        except ValueError:
            return False

    @property
    def is_mdns(self) -> bool:
        return self.host.lower().endswith(".local")

    def format(self, override_host: str | None = None, override_port: int | None = None) -> str:
        """Format as host:port (bracketing IPv6 literals)."""
        host = override_host if override_host is not None else self.host
        port = override_port if override_port is not None else self.port
        try:
            is_v6 = isinstance(ipaddress.ip_address(host), ipaddress.IPv6Address)
        except ValueError:
            is_v6 = False
        host_str = f"[{host}]" if is_v6 else host
        if port is None:
            return host_str
        return f"{host_str}:{port}"


def is_ip_address(host: str) -> bool:
    """Return True if host is a valid IPv4 or IPv6 literal."""
    cleaned = host.strip().strip("[]")
    try:
        ipaddress.ip_address(cleaned)
        return True
    except ValueError:
        return False


def is_valid_hostname(host: str) -> bool:
    """Return True if host looks like a valid DNS or mDNS hostname."""
    if not host or len(host) > 253:
        return False
    host = host.rstrip(".")
    if not host:
        return False
    return all(bool(_HOSTNAME_LABEL_RE.match(label)) for label in host.split("."))


def _strip_wrapping_quotes(text: str) -> str:
    while len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        text = text[1:-1].strip()
    return text


def split_pasted_adb_pair(raw: str) -> tuple[str, str | None]:
    """If the user pasted 'adb pair 192.168.0.102:37123 123456', split into (addr, code)."""
    cleaned = _strip_wrapping_quotes(raw.strip())
    match = _ADB_PAIR_CMD_RE.match(cleaned)
    if not match:
        return cleaned, None
    addr = _strip_wrapping_quotes(match.group("addr"))
    code = match.group("code")
    if code:
        digits = re.sub(r"[\s-]+", "", code)
        if re.fullmatch(r"\d{6}", digits):
            return addr, digits
    return addr, None


def normalize_input(raw: str) -> str:
    """Strip quotes, whitespace, leading 'adb connect/pair', and URL schemes."""
    text = _strip_wrapping_quotes(raw.strip())
    text = _ADB_PREFIX_RE.sub("", text).strip()
    text = _strip_wrapping_quotes(text)
    text = _SCHEME_RE.sub("", text).strip()
    if "/" in text:
        text = text.split("/", 1)[0].strip()
    return _strip_wrapping_quotes(text)


def _parse_port(port_str: str) -> int:
    if not _PORT_RE.match(port_str):
        raise ValueError(f"Invalid port '{port_str}'. Port must be 1–65535.")
    port = int(port_str)
    if port < 1 or port > 65535:
        raise ValueError(f"Port {port} is out of range (must be 1–65535).")
    return port


def parse_endpoint(
    raw: str,
    *,
    require_port: bool = False,
) -> Endpoint:
    """Parse an endpoint like '192.168.0.102:37123', 'Android_8Y5S1W6P.local:37123', or '[::1]:5555'."""
    addr_only, _ = split_pasted_adb_pair(raw)
    cleaned = normalize_input(addr_only)
    if not cleaned:
        raise ValueError("Please enter the pairing IP:port or mDNS address from your Google Pixel 10.")

    host = ""
    port: int | None = None

    if cleaned.startswith("["):
        end_bracket = cleaned.find("]")
        if end_bracket == -1:
            raise ValueError("Unclosed '[' in IPv6 address.")
        host = cleaned[1:end_bracket].strip()
        rest = cleaned[end_bracket + 1 :].strip()
        if not is_ip_address(host):
            raise ValueError(f"Invalid IPv6 address '{host}'.")
        if rest:
            if not rest.startswith(":"):
                raise ValueError(f"Unexpected characters after IPv6 address: '{rest}'.")
            port = _parse_port(rest[1:].strip())
    elif cleaned.count(":") > 1:
        if not is_ip_address(cleaned):
            raise ValueError(f"Invalid IPv6 address '{cleaned}'. Use [addr]:port to specify a port.")
        host = cleaned
    elif ":" in cleaned:
        host_part, port_part = cleaned.rsplit(":", 1)
        host = host_part.strip()
        port_part = port_part.strip()
        if not host:
            raise ValueError("Missing hostname or IP address before ':'.")
        if port_part:
            port = _parse_port(port_part)
    else:
        host = cleaned

    if not is_ip_address(host):
        host = host.rstrip(".")
        if not is_valid_hostname(host):
            raise ValueError(f"Invalid hostname or IP address: '{host}'.")

    if require_port and port is None:
        raise ValueError(f"Port is required for '{host}'. Example: {host}:37123")

    return Endpoint(host=host, port=port, raw=cleaned)


def normalize_pairing_code(raw: str) -> str:
    """Normalize and validate a 6-digit Android wireless debugging pairing code."""
    digits = re.sub(r"[\s-]+", "", raw.strip())
    if not digits:
        raise ValueError("Please enter the 6-digit pairing code shown on your Google Pixel 10.")
    if not re.fullmatch(r"\d{6}", digits):
        raise ValueError("Pairing code must be exactly 6 digits (e.g. 123456).")
    return digits


def format_pairing_code_display(digits: str) -> str:
    """Format '123456' as '123 456' for readability."""
    clean = re.sub(r"\D+", "", digits)
    if len(clean) == 6:
        return f"{clean[:3]} {clean[3:]}"
    return clean
