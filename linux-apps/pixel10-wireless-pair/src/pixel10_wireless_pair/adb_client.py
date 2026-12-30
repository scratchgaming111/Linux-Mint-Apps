"""ADB and Avahi mDNS helpers for Google Pixel 10 wireless pairing and verification."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import pwd
import re
import shlex
import shutil
import socket
import subprocess
import threading
import time
from typing import Callable, Sequence

from .config import AppConfig
from .device_filter import (
    FilterDecision,
    evaluate_endpoint_against_services,
    evaluate_mdns_service,
    evaluate_model_props,
)
from .parser import Endpoint, is_ip_address, normalize_pairing_code


DEFAULT_TIMEOUT = 15
PAIRING_SERVICE_TYPE = "_adb-tls-pairing._tcp"
CONNECT_SERVICE_TYPE = "_adb-tls-connect._tcp"


@dataclass(frozen=True)
class CommandResult:
    """Outcome of a subprocess command."""

    command: list[str]
    returncode: int
    stdout: str
    stderr: str

    @property
    def combined_output(self) -> str:
        return "\n".join(p.strip() for p in (self.stdout, self.stderr) if p.strip())

    @property
    def command_display(self) -> str:
        return " ".join(self.command)


@dataclass(frozen=True)
class DiscoveredService:
    """An mDNS wireless debugging service reported by avahi-browse."""

    service_type: str
    instance_name: str
    hostname: str
    address: str
    port: int
    protocol: str
    txt: dict[str, str] = field(default_factory=dict)

    @property
    def is_pairing(self) -> bool:
        return "pairing" in self.service_type

    @property
    def display_name(self) -> str:
        return (
            self.txt.get("given_name")
            or self.txt.get("name")
            or self.hostname
            or self.instance_name
        )

    @property
    def ip_endpoint(self) -> str:
        if not self.address:
            return ""
        if ":" in self.address:
            return f"[{self.address}]:{self.port}"
        return f"{self.address}:{self.port}"

    @property
    def mdns_endpoint(self) -> str:
        return f"{self.hostname}:{self.port}" if self.hostname else ""


@dataclass(frozen=True)
class AdbDevice:
    """An entry from `adb devices -l`."""

    serial: str
    state: str
    model: str = ""
    product: str = ""
    device: str = ""
    transport_id: str = ""
    details: str = ""


@dataclass(frozen=True)
class ActionResult:
    """High-level result for pairing/connection operations."""

    ok: bool
    message: str
    resolved_ip: str = ""
    target_used: str = ""
    connected_serial: str = ""
    hostname: str = ""
    connect_port: int = 0
    device_serial_id: str = ""
    device_name: str = ""
    blocked: bool = False
    logs: list[str] = field(default_factory=list)
    hint: str = ""


_ADB_VERSION_CACHE: dict[tuple[str, int], tuple[str, tuple[int, ...]]] = {}
_ADB_VERSION_RE = re.compile(r"^\s*Version\s+([^\s]+)", re.MULTILINE)


def _coerce_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _parse_adb_version_tuple(version_str: str) -> tuple[int, ...]:
    """Parse a version string like '37.0.3-16887417' or '34.0.5-debian' into ints."""
    match = re.match(r"(\d+(?:\.\d+)*)", version_str.strip())
    if not match:
        return ()
    return tuple(int(part) for part in match.group(1).split("."))


def _probe_adb_version(adb_path: str) -> tuple[str, tuple[int, ...]]:
    """Return (version_string, version_tuple) for an adb binary, cached by realpath/mtime."""
    try:
        real = os.path.realpath(adb_path)
        mtime_ns = os.stat(real).st_mtime_ns
    except OSError:
        real = adb_path
        mtime_ns = 0

    cache_key = (real, mtime_ns)
    cached = _ADB_VERSION_CACHE.get(cache_key)
    if cached is not None:
        return cached

    res = run_command([adb_path, "--version"], timeout=4)
    ver_str = ""
    if res.returncode == 0:
        match = _ADB_VERSION_RE.search(res.stdout)
        if match:
            ver_str = match.group(1).strip()
    info = (ver_str, _parse_adb_version_tuple(ver_str))
    _ADB_VERSION_CACHE[cache_key] = info
    return info


def get_adb_version(adb_path: str) -> str:
    """Return the version string reported by `adb --version`, or empty string."""
    return _probe_adb_version(adb_path)[0]


def _candidate_adb_paths() -> list[Path]:
    """Collect unique executable adb candidates across SDK installs and PATH."""
    raw: list[Path] = []
    for env_key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        val = os.environ.get(env_key, "").strip()
        if val:
            raw.append(Path(val) / "platform-tools" / "adb")
    raw.append(Path.home() / "Android" / "Sdk" / "platform-tools" / "adb")

    sudo_user = os.environ.get("SUDO_USER", "").strip()
    if sudo_user:
        try:
            raw.append(Path(pwd.getpwnam(sudo_user).pw_dir) / "Android" / "Sdk" / "platform-tools" / "adb")
        except KeyError:
            pass

    found = shutil.which("adb")
    if found:
        raw.append(Path(found))

    raw.extend(
        [
            Path("/usr/local/bin/adb"),
            Path("/usr/lib/android-sdk/platform-tools/adb"),
            Path("/usr/bin/adb"),
        ]
    )

    unique: list[Path] = []
    seen_real: set[str] = set()
    for candidate in raw:
        if not (candidate.is_file() and os.access(candidate, os.X_OK)):
            continue
        real = os.path.realpath(str(candidate))
        if real in seen_real:
            continue
        seen_real.add(real)
        unique.append(candidate)
    return unique


def find_adb() -> str | None:
    """Locate the newest `adb` binary across Android SDK locations and PATH.

    Prefers newer Google platform-tools (e.g. 37.x) over older distro packages
    (e.g. 34.0.5-debian), which can crash with `protocol fault` when pairing
    with newer Android devices such as Google Pixel 10.
    """
    candidates = _candidate_adb_paths()
    if not candidates:
        return None
    if len(candidates) == 1:
        return str(candidates[0])

    def _score(path: Path) -> tuple[tuple[int, ...], int]:
        ver_str, ver_tuple = _probe_adb_version(str(path))
        non_debian = 0 if "debian" in ver_str.lower() else 1
        return (ver_tuple, non_debian)

    best = max(candidates, key=_score)
    return str(best)


def find_avahi_tool(name: str) -> str | None:
    return shutil.which(name)


def is_avahi_daemon_active() -> bool:
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return True
    res = run_command([systemctl, "is-active", "avahi-daemon"], timeout=4)
    return res.returncode == 0 and res.stdout.strip() == "active"


def run_command(cmd: Sequence[str], timeout: int = DEFAULT_TIMEOUT) -> CommandResult:
    """Run a subprocess command cleanly with timeout and captured text output."""
    try:
        proc = subprocess.run(
            list(cmd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return CommandResult(
            command=list(cmd),
            returncode=proc.returncode,
            stdout=proc.stdout or "",
            stderr=proc.stderr or "",
        )
    except FileNotFoundError:
        return CommandResult(
            command=list(cmd),
            returncode=127,
            stdout="",
            stderr=f"Command not found: {cmd[0]}",
        )
    except subprocess.TimeoutExpired as exc:
        out = _coerce_text(exc.stdout)
        err = _coerce_text(exc.stderr)
        timeout_note = f"Timed out after {timeout}s."
        combined_err = f"{err.rstrip()}\n{timeout_note}" if err.strip() else timeout_note
        return CommandResult(
            command=list(cmd),
            returncode=124,
            stdout=out,
            stderr=combined_err,
        )


def unescape_avahi_field(text: str) -> str:
    """Decode Avahi decimal escape sequences such as \\032 -> space."""
    return re.sub(r"\\(\d{3})", lambda m: chr(int(m.group(1))), text)


def parse_avahi_txt(raw_txt: str) -> dict[str, str]:
    """Parse Avahi TXT field like '\"name=Pixel 10\" \"v=2.2\"' into a dict."""
    cleaned = raw_txt.strip()
    if not cleaned:
        return {}
    try:
        tokens = shlex.split(cleaned)
    except ValueError:
        tokens = re.findall(r'"([^"]*)"', cleaned)
    result: dict[str, str] = {}
    for token in tokens:
        if "=" in token:
            k, v = token.split("=", 1)
            key = k.strip().lower()
            if key:
                result[key] = unescape_avahi_field(v.strip())
    return result


def parse_avahi_resolved_line(line: str, default_service_type: str = "") -> DiscoveredService | None:
    """Parse a single `avahi-browse -rp` resolved ('=;') line."""
    if not line.startswith("=;"):
        return None
    parts = line.split(";", 9)
    if len(parts) < 9:
        return None
    protocol = parts[2].strip()
    instance_name = unescape_avahi_field(parts[3].strip())
    service_type = parts[4].strip() or default_service_type
    hostname = parts[6].strip().rstrip(".")
    address = parts[7].strip()
    port_raw = parts[8].strip()
    if not port_raw.isdigit():
        return None
    port = int(port_raw)
    if not (1 <= port <= 65535):
        return None
    txt = parse_avahi_txt(parts[9]) if len(parts) >= 10 else {}
    return DiscoveredService(
        service_type=service_type,
        instance_name=instance_name,
        hostname=hostname,
        address=address,
        port=port,
        protocol=protocol,
        txt=txt,
    )


def parse_avahi_browse_output(stdout: str, default_service_type: str = "") -> list[DiscoveredService]:
    """Parse `avahi-browse -rpt` stdout into sorted, deduplicated DiscoveredService records."""
    services: list[DiscoveredService] = []
    seen: set[tuple[str, str, int, str]] = set()
    for line in stdout.splitlines():
        svc = parse_avahi_resolved_line(line, default_service_type=default_service_type)
        if svc is None:
            continue
        key = (svc.service_type, svc.address or svc.hostname, svc.port, svc.protocol)
        if key in seen:
            continue
        seen.add(key)
        services.append(svc)
    services.sort(
        key=lambda s: (
            0 if s.protocol == "IPv4" else 1,
            0 if s.is_pairing else 1,
            s.hostname.lower(),
            s.port,
        )
    )
    return services


def discover_services(timeout: int = 5) -> tuple[list[DiscoveredService], list[str], str]:
    """Scan local network for `_adb-tls-pairing._tcp` and `_adb-tls-connect._tcp`."""
    logs: list[str] = []
    avahi_browse = find_avahi_tool("avahi-browse")
    if not avahi_browse:
        return (
            [],
            ["avahi-browse not found."],
            "Install Avahi utilities: sudo apt install avahi-utils libnss-mdns",
        )

    services: list[DiscoveredService] = []
    hint = ""
    for stype in (PAIRING_SERVICE_TYPE, CONNECT_SERVICE_TYPE):
        res = run_command([avahi_browse, "-rpt", stype], timeout=timeout)
        logs.append(f"$ {res.command_display}")
        found = parse_avahi_browse_output(res.stdout, default_service_type=stype)
        if res.returncode == 124 and found:
            logs.append(
                f"avahi-browse timed out waiting on stale record(s); kept {len(found)} resolved service(s)."
            )
        elif res.stderr.strip():
            logs.append(res.stderr.strip())
            if "Daemon not running" in res.stderr:
                hint = "Avahi daemon is not running. Start it with: sudo systemctl start avahi-daemon"
        services.extend(found)

    deduped: list[DiscoveredService] = []
    seen: set[tuple[str, str, int]] = set()
    for svc in sorted(
        services,
        key=lambda s: (
            0 if s.protocol == "IPv4" else 1,
            0 if s.is_pairing else 1,
            s.hostname.lower(),
            s.port,
        ),
    ):
        key = (svc.service_type, svc.address or svc.hostname, svc.port)
        if key not in seen:
            seen.add(key)
            deduped.append(svc)
    return deduped, logs, hint


def resolve_mdns(hostname: str, timeout: int = 5) -> tuple[str | None, list[str]]:
    """Resolve an mDNS hostname like 'Android_8Y5S1W6P.local' to an IPv4 address."""
    logs: list[str] = []
    target = hostname.strip().rstrip(".")
    if is_ip_address(target):
        return target, logs

    avahi_resolve = find_avahi_tool("avahi-resolve")
    if avahi_resolve:
        for flags in (["-4", "-n"], ["-n"]):
            res = run_command([avahi_resolve, *flags, target], timeout=timeout)
            logs.append(f"$ {res.command_display}")
            if res.combined_output:
                logs.append(res.combined_output)
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    parts = line.strip().split()
                    if len(parts) >= 2 and is_ip_address(parts[-1]):
                        return parts[-1], logs

    try:
        infos = socket.getaddrinfo(target, None, family=socket.AF_INET, type=socket.SOCK_STREAM)
        if infos:
            ip = str(infos[0][4][0])
            if is_ip_address(ip):
                logs.append(f"$ socket.getaddrinfo({target}) -> {ip}")
                return ip, logs
    except OSError as exc:
        logs.append(f"socket.getaddrinfo({target}) failed: {exc}")

    return None, logs


def parse_adb_devices(stdout: str) -> list[AdbDevice]:
    """Parse `adb devices -l` output into structured AdbDevice objects."""
    devices: list[AdbDevice] = []
    for line in stdout.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("List of devices attached") or stripped.startswith("*"):
            continue
        parts = stripped.split()
        if len(parts) < 2:
            continue
        serial = parts[0]
        state = parts[1]
        kv: dict[str, str] = {}
        extra: list[str] = []
        for token in parts[2:]:
            if ":" in token:
                k, v = token.split(":", 1)
                kv[k] = v
            else:
                extra.append(token)
        devices.append(
            AdbDevice(
                serial=serial,
                state=state,
                model=kv.get("model", "").replace("_", " "),
                product=kv.get("product", ""),
                device=kv.get("device", ""),
                transport_id=kv.get("transport_id", ""),
                details=" ".join(extra),
            )
        )
    return devices


def get_device_identity(serial: str, adb_path: str | None = None) -> tuple[str, str, str]:
    """Query (manufacturer, model, hardware_serial) via `adb -s <serial> shell getprop`."""
    adb = adb_path or find_adb()
    if not adb:
        return "", "", ""

    def _prop(key: str) -> str:
        res = run_command([adb, "-s", serial, "shell", "getprop", key], timeout=6)
        return res.stdout.strip() if res.returncode == 0 else ""

    return (
        _prop("ro.product.manufacturer"),
        _prop("ro.product.model"),
        _prop("ro.serialno"),
    )


def _output_indicates_success(output: str, action: str) -> bool:
    low = output.lower()
    if action == "connect":
        if "failed" in low or "unable to connect" in low or "cannot connect" in low:
            return False
        return "connected to" in low or "already connected to" in low
    if action == "pair":
        if "failed" in low or "error" in low:
            return False
        return "successfully paired" in low
    return False


def _is_adb_daemon_fault(output: str) -> bool:
    """Return True if ADB failed because the server daemon crashed or dropped the socket."""
    low = output.lower()
    return any(
        needle in low
        for needle in (
            "protocol fault",
            "couldn't read status length",
            "cannot connect to daemon",
            "daemon still not running",
            "error: closed",
            "doesn't match this client",
            "connection reset by peer",
        )
    )


def _find_service_ip(services: Sequence[DiscoveredService], hostname: str) -> str:
    """Look up an IP address for hostname from discovered mDNS services (IPv4 preferred)."""
    target = hostname.strip().rstrip(".").lower()
    if not target:
        return ""
    ipv6_fallback = ""
    for svc in services:
        if svc.hostname.strip().rstrip(".").lower() != target:
            continue
        addr = svc.address.strip().strip("[]")
        if not addr or not is_ip_address(addr):
            continue
        if ":" not in addr:
            return addr
        if not ipv6_fallback:
            ipv6_fallback = addr
    return ipv6_fallback


def troubleshoot_hint(output: str) -> str:
    """Return concise, actionable guidance for common wireless debugging errors."""
    low = output.lower()
    if "command not found" in low or "adb not found" in low:
        return "Install ADB: sudo apt install adb"
    if "daemon not running" in low and "adb" not in low:
        return "Start Avahi: sudo systemctl start avahi-daemon"
    if _is_adb_daemon_fault(output):
        return (
            "ADB server crashed or dropped the connection (common with older Debian adb 34.x). "
            "Click 'Restart ADB' and retry, or install Android SDK platform-tools."
        )
    if (
        "wrong password" in low
        or "failed: wrong" in low
        or "incorrect password" in low
        or "unable to start pairing client" in low
    ):
        return "Pairing code or QR session expired. Generate a fresh code/QR on your Pixel 10 and try again."
    if "connection refused" in low:
        return "Port changed or closed. Re-open Wireless debugging on your Google Pixel 10 and check the current port."
    if "no route to host" in low or "network is unreachable" in low:
        return "Ensure your Linux PC and Google Pixel 10 are connected to the same Wi-Fi network."
    if "failed to resolve" in low or "name or service not known" in low:
        return "Could not resolve mDNS hostname. Use the IP:port shown on your Pixel 10 or check avahi-daemon."
    if "timed out" in low:
        return "Timed out reaching your Pixel 10. Keep the phone screen awake with Wireless debugging enabled."
    if "failed to connect" in low or "cannot connect" in low:
        return "Confirm Wireless debugging is ON and both devices are on the same Wi-Fi (no VPN/client isolation)."
    return ""


def _find_matching_connect_service(
    services: Sequence[DiscoveredService],
    *,
    hostname: str = "",
    address: str = "",
    expected_hostname: str = "",
    known_serial: str = "",
) -> DiscoveredService | None:
    norm_host = hostname.strip().rstrip(".").lower()
    clean_addr = address.strip().strip("[]").lower()
    exp_host = expected_hostname.strip().rstrip(".").lower()

    candidates = [s for s in services if not s.is_pairing]
    # Prefer exact hostname or IP match (IPv4 first).
    for svc in candidates:
        shost = svc.hostname.strip().rstrip(".").lower()
        saddr = svc.address.strip().strip("[]").lower()
        if norm_host and shost == norm_host:
            return svc
        if clean_addr and saddr == clean_addr:
            return svc
    # Fallback to configured Pixel 10 hostname / serial / TXT name.
    for svc in candidates:
        decision = evaluate_mdns_service(
            hostname=svc.hostname,
            address=svc.address,
            txt=svc.txt,
            expected_hostname=exp_host,
            known_serial=known_serial,
        )
        if decision.is_allowed:
            return svc
    return None


def _connect_and_verify_pixel10(
    target_endpoint: str,
    *,
    adb: str,
    cfg: AppConfig,
    hostname: str = "",
    resolved_ip: str = "",
    connect_port: int = 0,
    logs: list[str],
) -> ActionResult:
    """Connect to target_endpoint and verify it is a Google Pixel 10."""
    res = run_command([adb, "connect", target_endpoint], timeout=15)
    logs.append(f"$ {res.command_display}")
    out = res.combined_output
    if out:
        logs.append(out)

    if not (res.returncode == 0 and _output_indicates_success(out, "connect")) and _is_adb_daemon_fault(out):
        logs.append("Detected ADB daemon/protocol fault; restarting ADB server and retrying connect once...")
        restart_res = restart_adb_server(adb_path=adb)
        logs.extend(restart_res.logs)
        res = run_command([adb, "connect", target_endpoint], timeout=15)
        logs.append(f"$ {res.command_display}")
        out = res.combined_output
        if out:
            logs.append(out)

    if not (res.returncode == 0 and _output_indicates_success(out, "connect")):
        return ActionResult(
            ok=False,
            message=out or f"Paired, but failed to connect to {target_endpoint}.",
            resolved_ip=resolved_ip,
            target_used=target_endpoint,
            hostname=hostname,
            connect_port=connect_port,
            logs=logs,
            hint=troubleshoot_hint(out),
        )

    mfg, model, hw_serial = get_device_identity(target_endpoint, adb_path=adb)
    if model or mfg:
        logs.append(f"Device identity: manufacturer='{mfg}', model='{model}', serial='{hw_serial}'")
    decision = evaluate_model_props(mfg, model)
    logs.append(f"Pixel 10 verification: [{decision.status}] {decision.reason}")

    if decision.is_rejected and cfg.strict_pixel10_only:
        if cfg.auto_disconnect_non_pixel10:
            disc = run_command([adb, "disconnect", target_endpoint], timeout=8)
            logs.append(f"$ {disc.command_display}")
            if disc.combined_output:
                logs.append(disc.combined_output)
        return ActionResult(
            ok=False,
            blocked=True,
            message=decision.reason,
            resolved_ip=resolved_ip,
            target_used=target_endpoint,
            device_name=decision.detected_name,
            logs=logs,
            hint="This app only allows Google Pixel 10. Non-Pixel-10 devices are disconnected automatically.",
        )

    return ActionResult(
        ok=True,
        message=f"Paired & connected to {decision.detected_name or 'Google Pixel 10'} ({target_endpoint})",
        resolved_ip=resolved_ip,
        target_used=target_endpoint,
        connected_serial=target_endpoint,
        hostname=hostname,
        connect_port=connect_port,
        device_serial_id=hw_serial,
        device_name=decision.detected_name or "Google Pixel 10",
        logs=logs,
    )


def pair_and_verify(
    *,
    target_host: str,
    port: int,
    pairing_code: str,
    cfg: AppConfig,
    is_qr_password: bool = False,
    hostname: str = "",
    txt: dict[str, str] | None = None,
    peer_services: Sequence[DiscoveredService] | None = None,
    adb_path: str | None = None,
) -> ActionResult:
    """Pair with a Google Pixel 10 via QR password or 6-digit code, then verify model."""
    adb = adb_path or find_adb()
    if not adb:
        return ActionResult(
            ok=False,
            message="ADB binary not found.",
            logs=["ERROR: Could not locate 'adb'."],
            hint=troubleshoot_hint("adb not found"),
        )

    logs: list[str] = []
    if is_qr_password:
        secret = pairing_code.strip()
        if not secret:
            return ActionResult(ok=False, message="QR pairing password is empty.", logs=logs)
    else:
        try:
            secret = normalize_pairing_code(pairing_code)
        except ValueError as exc:
            return ActionResult(ok=False, message=str(exc), logs=logs)

    services = list(peer_services) if peer_services is not None else []
    if not services and find_avahi_tool("avahi-browse"):
        services, scan_logs, _ = discover_services(timeout=3)
        logs.extend(scan_logs)

    # Pre-pair Pixel 10 filter
    if txt is not None or hostname:
        decision = evaluate_mdns_service(
            hostname=hostname or (target_host if not is_ip_address(target_host) else ""),
            address=target_host if is_ip_address(target_host) else "",
            txt=txt or {},
            expected_hostname=cfg.expected_hostname,
            known_serial=cfg.last_serial,
            peer_services=services,
        )
    else:
        decision = evaluate_endpoint_against_services(
            host=target_host,
            expected_hostname=cfg.expected_hostname,
            services=services,
        )

    logs.append(f"Pre-pair Pixel 10 check: [{decision.status}] {decision.reason}")
    if cfg.strict_pixel10_only and decision.is_rejected:
        return ActionResult(
            ok=False,
            blocked=True,
            message=decision.reason,
            device_name=decision.detected_name,
            hostname=hostname,
            logs=logs,
            hint="Only Google Pixel 10 devices are permitted to pair with this app.",
        )

    resolved_ip = target_host if is_ip_address(target_host) else ""
    pair_host = target_host
    if not resolved_ip and cfg.auto_resolve_mdns:
        found_ip, resolve_logs = resolve_mdns(target_host)
        logs.extend(resolve_logs)
        if found_ip:
            resolved_ip = found_ip
            pair_host = found_ip
        else:
            svc_ip = _find_service_ip(services, target_host)
            if svc_ip:
                resolved_ip = svc_ip
                pair_host = svc_ip
                logs.append(f"Resolved {target_host} from mDNS discovery -> {svc_ip}")

    pair_endpoint = Endpoint(host=pair_host, port=port, raw=f"{target_host}:{port}").format()
    display_secret = "<qr-password>" if is_qr_password else secret
    res = run_command([adb, "pair", pair_endpoint, secret], timeout=20)
    logs.append(f"$ {adb} pair {pair_endpoint} {display_secret}")
    out = res.combined_output
    if out:
        logs.append(out)

    if not (res.returncode == 0 and _output_indicates_success(out, "pair")) and _is_adb_daemon_fault(out):
        logs.append("Detected ADB daemon/protocol fault; restarting ADB server and retrying pair once...")
        restart_res = restart_adb_server(adb_path=adb)
        logs.extend(restart_res.logs)
        res = run_command([adb, "pair", pair_endpoint, secret], timeout=20)
        logs.append(f"$ {adb} pair {pair_endpoint} {display_secret}")
        out = res.combined_output
        if out:
            logs.append(out)

    if not (res.returncode == 0 and _output_indicates_success(out, "pair")):
        return ActionResult(
            ok=False,
            message=out or f"Failed to pair with {pair_endpoint}.",
            resolved_ip=resolved_ip,
            target_used=pair_endpoint,
            hostname=hostname,
            logs=logs,
            hint=troubleshoot_hint(out),
        )

    if not cfg.auto_connect_after_pair:
        return ActionResult(
            ok=True,
            message=f"Paired with {pair_endpoint}. Auto-connect is disabled.",
            resolved_ip=resolved_ip,
            target_used=pair_endpoint,
            hostname=hostname,
            device_name=decision.detected_name or "Google Pixel 10",
            logs=logs,
        )

    # Locate the matching _adb-tls-connect._tcp port to connect & verify model.
    connect_svc: DiscoveredService | None = None
    for attempt in range(3):
        fresh_services, scan_logs, _ = discover_services(timeout=3)
        logs.extend(scan_logs)
        connect_svc = _find_matching_connect_service(
            fresh_services,
            hostname=hostname or (target_host if not is_ip_address(target_host) else ""),
            address=resolved_ip,
            expected_hostname=cfg.expected_hostname,
            known_serial=cfg.last_serial,
        )
        if connect_svc is not None:
            break
        if attempt < 2:
            time.sleep(1.0)

    if connect_svc is None:
        return ActionResult(
            ok=True,
            message=(
                f"Paired with {pair_endpoint}, but the Wireless debugging connect port "
                "was not discovered yet. Click 'Connect Pixel 10' once Wireless debugging shows an IP & port."
            ),
            resolved_ip=resolved_ip,
            target_used=pair_endpoint,
            hostname=hostname,
            device_name=decision.detected_name or "Google Pixel 10",
            logs=logs,
        )

    conn_host = connect_svc.address or connect_svc.hostname
    conn_target = Endpoint(host=conn_host, port=connect_svc.port, raw=conn_svc_label(connect_svc)).format()
    return _connect_and_verify_pixel10(
        conn_target,
        adb=adb,
        cfg=cfg,
        hostname=connect_svc.hostname or hostname,
        resolved_ip=connect_svc.address or resolved_ip,
        connect_port=connect_svc.port,
        logs=logs,
    )


def conn_svc_label(svc: DiscoveredService) -> str:
    return svc.ip_endpoint or svc.mdns_endpoint


def connect_pixel10(cfg: AppConfig, adb_path: str | None = None) -> ActionResult:
    """Auto-discover and connect to the Google Pixel 10 over Wireless debugging."""
    adb = adb_path or find_adb()
    if not adb:
        return ActionResult(
            ok=False,
            message="ADB binary not found.",
            logs=["ERROR: Could not locate 'adb'."],
            hint=troubleshoot_hint("adb not found"),
        )

    logs: list[str] = []
    services, scan_logs, hint = discover_services(timeout=5)
    logs.extend(scan_logs)

    connect_svc = _find_matching_connect_service(
        services,
        expected_hostname=cfg.expected_hostname,
        known_serial=cfg.last_serial,
    )

    if connect_svc is not None:
        host = connect_svc.address or connect_svc.hostname
        target = Endpoint(host=host, port=connect_svc.port, raw=conn_svc_label(connect_svc)).format()
        logs.append(f"Found Pixel 10 connect endpoint via mDNS: {target} ({connect_svc.hostname})")
        return _connect_and_verify_pixel10(
            target,
            adb=adb,
            cfg=cfg,
            hostname=connect_svc.hostname,
            resolved_ip=connect_svc.address,
            connect_port=connect_svc.port,
            logs=logs,
        )

    # Fallback: try last known IP + port if saved.
    if cfg.last_ip and cfg.last_connect_port:
        target = Endpoint(host=cfg.last_ip, port=cfg.last_connect_port, raw="").format()
        logs.append(f"mDNS did not find Pixel 10; trying saved endpoint {target}...")
        return _connect_and_verify_pixel10(
            target,
            adb=adb,
            cfg=cfg,
            hostname=cfg.expected_hostname,
            resolved_ip=cfg.last_ip,
            connect_port=cfg.last_connect_port,
            logs=logs,
        )

    return ActionResult(
        ok=False,
        message="Google Pixel 10 not found on Wireless debugging.",
        logs=logs,
        hint=hint or "Turn ON Wireless debugging on your Google Pixel 10 on the same Wi-Fi network, or pair first.",
    )


def list_devices(adb_path: str | None = None) -> tuple[list[AdbDevice], list[str], str]:
    """Return currently attached ADB devices."""
    adb = adb_path or find_adb()
    if not adb:
        return [], ["ADB not found."], troubleshoot_hint("adb not found")
    res = run_command([adb, "devices", "-l"], timeout=10)
    logs = [f"$ {res.command_display}"]
    if res.combined_output:
        logs.append(res.combined_output)
    return parse_adb_devices(res.stdout), logs, troubleshoot_hint(res.stderr)


def disconnect_device(serial: str | None = None, adb_path: str | None = None) -> ActionResult:
    """Disconnect a specific serial or all wireless ADB devices."""
    adb = adb_path or find_adb()
    if not adb:
        return ActionResult(ok=False, message="ADB binary not found.", hint=troubleshoot_hint("adb not found"))
    cmd = [adb, "disconnect"]
    if serial:
        cmd.append(serial)
    res = run_command(cmd, timeout=10)
    logs = [f"$ {res.command_display}"]
    out = res.combined_output
    if out:
        logs.append(out)
    ok = res.returncode == 0
    return ActionResult(ok=ok, message=out or ("Disconnected." if ok else "Disconnect failed."), logs=logs)


def restart_adb_server(adb_path: str | None = None) -> ActionResult:
    """Restart the local ADB daemon."""
    adb = adb_path or find_adb()
    if not adb:
        return ActionResult(ok=False, message="ADB binary not found.", hint=troubleshoot_hint("adb not found"))
    logs: list[str] = []
    for sub in ("kill-server", "start-server"):
        res = run_command([adb, sub], timeout=15)
        logs.append(f"$ {res.command_display}")
        if res.combined_output:
            logs.append(res.combined_output)
        if sub == "start-server" and res.returncode != 0:
            return ActionResult(ok=False, message=res.combined_output or "Failed to start ADB.", logs=logs)
    return ActionResult(ok=True, message="ADB server restarted.", logs=logs)


class QrMdnsWatcher:
    """Watches `avahi-browse -rp _adb-tls-pairing._tcp` for a specific QR service name."""

    def __init__(
        self,
        *,
        service_name: str,
        on_match: Callable[[DiscoveredService], None],
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.service_name = service_name
        self._on_match = on_match
        self._on_error = on_error
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        self._ipv6_timer: threading.Timer | None = None
        self._matched = False

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        with self._lock:
            self._matched = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            if self._ipv6_timer is not None:
                self._ipv6_timer.cancel()
                self._ipv6_timer = None
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                except OSError:
                    pass
        self._proc = None

    def _mark_matched(self) -> bool:
        with self._lock:
            if self._matched or self._stop_event.is_set():
                return False
            self._matched = True
            if self._ipv6_timer is not None:
                self._ipv6_timer.cancel()
                self._ipv6_timer = None
            return True

    def _run(self) -> None:
        avahi_browse = find_avahi_tool("avahi-browse")
        if not avahi_browse:
            if self._on_error:
                self._on_error("avahi-browse not found. Install avahi-utils.")
            return
        try:
            proc = subprocess.Popen(
                [avahi_browse, "-rp", PAIRING_SERVICE_TYPE],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
            self._proc = proc
        except OSError as exc:
            if self._on_error:
                self._on_error(f"Could not start avahi-browse: {exc}")
            return

        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                with self._lock:
                    done = self._stop_event.is_set() or self._matched
                if done:
                    break
                svc = parse_avahi_resolved_line(line, default_service_type=PAIRING_SERVICE_TYPE)
                if svc is None:
                    continue
                if svc.instance_name != self.service_name:
                    continue
                # Prefer IPv4; if IPv6 arrives first, wait briefly in case IPv4 follows.
                if svc.protocol == "IPv4":
                    if self._mark_matched():
                        self._on_match(svc)
                    break
                with self._lock:
                    if self._ipv6_timer is None and not self._matched and not self._stop_event.is_set():
                        timer = threading.Timer(0.35, self._emit_fallback_ipv6, args=(svc,))
                        timer.daemon = True
                        self._ipv6_timer = timer
                        timer.start()
        finally:
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=1.0)
                except (OSError, subprocess.TimeoutExpired):
                    try:
                        proc.kill()
                    except OSError:
                        pass
            if not self._stop_event.is_set() and not self._matched and proc.returncode not in (0, None, -15):
                err = ""
                if proc.stderr is not None:
                    err = proc.stderr.read().strip()
                if err and self._on_error:
                    self._on_error(err)

    def _emit_fallback_ipv6(self, svc: DiscoveredService) -> None:
        if not self._mark_matched():
            return
        self._on_match(svc)
        self.stop()
