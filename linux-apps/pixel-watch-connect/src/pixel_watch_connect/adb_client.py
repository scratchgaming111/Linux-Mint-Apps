"""ADB and mDNS (Avahi) discovery, resolution, pairing, and connection helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import shutil
import socket
import subprocess
from typing import Sequence

from .parser import Endpoint, is_ip_address, normalize_pairing_code


DEFAULT_TIMEOUT = 15


@dataclass(frozen=True)
class CommandResult:
    """Outcome of a shell command."""

    command: list[str]
    returncode: int
    stdout: str
    stderr: str

    @property
    def combined_output(self) -> str:
        parts = [p.strip() for p in (self.stdout, self.stderr) if p.strip()]
        return "\n".join(parts)

    @property
    def command_display(self) -> str:
        return " ".join(self.command)


@dataclass(frozen=True)
class ActionResult:
    """High-level result for UI display."""

    ok: bool
    message: str
    resolved_ip: str = ""
    target_used: str = ""
    logs: list[str] = field(default_factory=list)
    hint: str = ""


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
class DiscoveredService:
    """An mDNS wireless debugging service reported by avahi-browse."""

    service_type: str  # "_adb-tls-connect._tcp" or "_adb-tls-pairing._tcp"
    instance_name: str
    hostname: str
    address: str
    port: int
    protocol: str  # "IPv4" or "IPv6"

    @property
    def is_pairing(self) -> bool:
        return "pairing" in self.service_type

    @property
    def mdns_endpoint(self) -> str:
        return f"{self.hostname}:{self.port}" if self.hostname else ""

    @property
    def ip_endpoint(self) -> str:
        if not self.address:
            return ""
        if ":" in self.address:
            return f"[{self.address}]:{self.port}"
        return f"{self.address}:{self.port}"


def find_adb() -> str | None:
    """Locate the `adb` binary across PATH and common Android SDK locations."""
    found = shutil.which("adb")
    if found:
        return found

    candidates: list[Path] = []
    for env_key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        val = os.environ.get(env_key, "").strip()
        if val:
            candidates.append(Path(val) / "platform-tools" / "adb")
    candidates.extend(
        [
            Path.home() / "Android" / "Sdk" / "platform-tools" / "adb",
            Path("/usr/lib/android-sdk/platform-tools/adb"),
            Path("/usr/bin/adb"),
            Path("/usr/local/bin/adb"),
        ]
    )
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def find_avahi_tool(name: str) -> str | None:
    return shutil.which(name)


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
    except subprocess.TimeoutExpired:
        return CommandResult(
            command=list(cmd),
            returncode=124,
            stdout="",
            stderr=f"Timed out after {timeout}s.",
        )


def parse_avahi_resolve_output(stdout: str) -> str | None:
    """Extract the IP address from `avahi-resolve -n` output."""
    for line in stdout.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and is_ip_address(parts[-1]):
            return parts[-1]
    return None


def parse_getent_output(stdout: str) -> str | None:
    """Extract the first IP address from `getent ahostsv4` output."""
    for line in stdout.splitlines():
        parts = line.strip().split()
        if parts and is_ip_address(parts[0]):
            return parts[0]
    return None


def resolve_mdns(hostname: str, timeout: int = 6) -> tuple[str | None, list[str]]:
    """Resolve an mDNS hostname like 'Android_1ME5AXEE.local' to an IP address.

    Tries `avahi-resolve -4 -n`, `avahi-resolve -n`, `getent ahostsv4`, and
    Python's `socket.getaddrinfo` in order.
    """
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
                ip = parse_avahi_resolve_output(res.stdout)
                if ip:
                    return ip, logs

    getent = shutil.which("getent")
    if getent:
        res = run_command([getent, "ahostsv4", target], timeout=timeout)
        logs.append(f"$ {res.command_display}")
        if res.combined_output:
            logs.append(res.combined_output)
        if res.returncode == 0:
            ip = parse_getent_output(res.stdout)
            if ip:
                return ip, logs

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


def parse_avahi_browse_parseable(stdout: str, default_service_type: str = "") -> list[DiscoveredService]:
    """Parse `avahi-browse -rpt` semicolon-delimited output into DiscoveredService entries.

    Resolved lines have the format:
      =;iface;protocol;name;type;domain;hostname;address;port;txt
    """
    results: list[DiscoveredService] = []
    seen: set[tuple[str, str, int, str]] = set()
    for line in stdout.splitlines():
        if not line.startswith("=;"):
            continue
        parts = line.split(";")
        if len(parts) < 9:
            continue
        protocol = parts[2].strip()
        instance_name = parts[3].strip().replace("\\032", " ")
        service_type = parts[4].strip() or default_service_type
        hostname = parts[6].strip().rstrip(".")
        address = parts[7].strip()
        port_raw = parts[8].strip()
        if not port_raw.isdigit():
            continue
        port = int(port_raw)
        if port < 1 or port > 65535:
            continue

        dedupe_key = (service_type, address or hostname, port, protocol)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        results.append(
            DiscoveredService(
                service_type=service_type,
                instance_name=instance_name,
                hostname=hostname,
                address=address,
                port=port,
                protocol=protocol,
            )
        )

    # Prefer IPv4 entries first, then connect before pairing
    results.sort(
        key=lambda s: (
            1 if s.is_pairing else 0,
            0 if s.protocol == "IPv4" else 1,
            s.hostname.lower(),
            s.port,
        )
    )
    return results


def discover_services(timeout: int = 6) -> tuple[list[DiscoveredService], list[str], str]:
    """Scan local network for `_adb-tls-connect._tcp` and `_adb-tls-pairing._tcp`."""
    logs: list[str] = []
    avahi_browse = find_avahi_tool("avahi-browse")
    if not avahi_browse:
        return (
            [],
            ["avahi-browse not found."],
            "Install Avahi utilities: sudo apt install avahi-utils libnss-mdns",
        )

    services: list[DiscoveredService] = []
    error_hint = ""
    for stype in ("_adb-tls-connect._tcp", "_adb-tls-pairing._tcp"):
        res = run_command([avahi_browse, "-rpt", stype], timeout=timeout)
        logs.append(f"$ {res.command_display}")
        if res.stderr.strip():
            logs.append(res.stderr.strip())
            if "Daemon not running" in res.stderr:
                error_hint = "Avahi daemon is not running. Start it with: sudo systemctl start avahi-daemon"
        found = parse_avahi_browse_parseable(res.stdout, default_service_type=stype)
        if found:
            logs.append(f"Found {len(found)} {stype} record(s).")
        services.extend(found)

    # Deduplicate across loops while preserving IPv4 preference
    deduped: list[DiscoveredService] = []
    seen: set[tuple[str, str, int, str]] = set()
    for svc in sorted(
        services,
        key=lambda s: (
            1 if s.is_pairing else 0,
            0 if s.protocol == "IPv4" else 1,
            s.hostname.lower(),
            s.port,
        ),
    ):
        key = (svc.service_type, svc.address or svc.hostname, svc.port, svc.protocol)
        if key not in seen:
            seen.add(key)
            deduped.append(svc)

    return deduped, logs, error_hint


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


def troubleshoot_hint(output: str) -> str:
    """Return a concise, actionable troubleshooting hint based on ADB error text."""
    low = output.lower()
    if "command not found" in low or "adb not found" in low:
        return "Install ADB with: sudo apt install adb  (or add Android/Sdk/platform-tools to PATH)."
    if "failed to resolve" in low or "name or service not known" in low or "unknown host" in low:
        return (
            "mDNS hostname could not be resolved. Make sure the watch and PC are on the same Wi-Fi, "
            "avahi-daemon is running, and the watch screen is awake with Wireless debugging ON."
        )
    if "connection refused" in low:
        return (
            "Connection refused. Android changes the Wireless debugging port whenever it restarts. "
            "Check the current IP & Port on your Pixel Watch 5 (Developer options → Wireless debugging)."
        )
    if "failed to connect" in low or "cannot connect" in low:
        return (
            "If this is the first time connecting from this PC, pair first using "
            "'Pair device with pairing code' on the watch. Also verify both devices share the same Wi-Fi "
            "(no guest/client isolation or active VPN)."
        )
    if "unauthorized" in low:
        return "Check your Pixel Watch 5 screen and tap 'Allow' on the wireless debugging prompt."
    if "protocol fault" in low or "wrong password" in low or "failed: wrong" in low:
        return (
            "Pairing failed. Re-open 'Pair device with pairing code' on the watch and make sure "
            "both the pairing port and the 6-digit code are fresh (they expire quickly)."
        )
    if "no route to host" in low or "network is unreachable" in low:
        return "No route to watch. Confirm your PC and Pixel Watch 5 are on the same local network subnet."
    if "timed out" in low:
        return "Timed out reaching the watch. Wake the watch screen and verify the port in Wireless debugging."
    return ""


def _output_indicates_adb_success(output: str, action: str) -> bool:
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


def _prepare_target(
    endpoint: Endpoint,
    *,
    auto_resolve_mdns: bool,
    logs: list[str],
) -> tuple[str, str]:
    """Return (target_to_use, resolved_ip)."""
    if endpoint.is_ip:
        return endpoint.format(), endpoint.host

    if not auto_resolve_mdns:
        return endpoint.format(), ""

    resolved_ip, resolve_logs = resolve_mdns(endpoint.host)
    logs.extend(resolve_logs)
    if resolved_ip:
        logs.append(f"Resolved {endpoint.host} → {resolved_ip}")
        return endpoint.format(override_host=resolved_ip), resolved_ip

    logs.append(f"Could not pre-resolve {endpoint.host}; trying direct ADB hostname connection...")
    return endpoint.format(), ""


def connect_target(
    endpoint: Endpoint,
    *,
    auto_resolve_mdns: bool = True,
    adb_path: str | None = None,
) -> ActionResult:
    """Connect to an ADB wireless debugging endpoint (mDNS hostname or IP)."""
    adb = adb_path or find_adb()
    if not adb:
        return ActionResult(
            ok=False,
            message="ADB binary not found.",
            logs=["ERROR: Could not find 'adb' in PATH or ~/Android/Sdk/platform-tools."],
            hint=troubleshoot_hint("adb not found"),
        )

    if endpoint.port is None:
        return ActionResult(
            ok=False,
            message="Port is required to connect (e.g. :4304 or :43047).",
            hint="Enter the port shown next to the IP address in Wireless debugging on your watch.",
        )

    logs: list[str] = []
    target, resolved_ip = _prepare_target(endpoint, auto_resolve_mdns=auto_resolve_mdns, logs=logs)
    res = run_command([adb, "connect", target], timeout=15)
    logs.append(f"$ {res.command_display}")
    out = res.combined_output
    if out:
        logs.append(out)

    ok = res.returncode == 0 and _output_indicates_adb_success(out, "connect")

    # If user disabled pre-resolve and direct mDNS connect failed, try resolving once as fallback.
    if not ok and not endpoint.is_ip and not auto_resolve_mdns:
        fallback_ip, resolve_logs = resolve_mdns(endpoint.host)
        logs.extend(resolve_logs)
        if fallback_ip:
            resolved_ip = fallback_ip
            target = endpoint.format(override_host=fallback_ip)
            logs.append(f"Fallback: retrying with resolved IP {target}...")
            res2 = run_command([adb, "connect", target], timeout=15)
            logs.append(f"$ {res2.command_display}")
            out2 = res2.combined_output
            if out2:
                logs.append(out2)
            ok = res2.returncode == 0 and _output_indicates_adb_success(out2, "connect")
            out = out2 or out

    # Conversely, if pre-resolved IP failed (rare stale Avahi cache), retry original hostname once.
    if not ok and not endpoint.is_ip and resolved_ip and auto_resolve_mdns:
        orig_target = endpoint.format()
        logs.append(f"Fallback: retrying directly with {orig_target}...")
        res2 = run_command([adb, "connect", orig_target], timeout=15)
        logs.append(f"$ {res2.command_display}")
        out2 = res2.combined_output
        if out2:
            logs.append(out2)
        if res2.returncode == 0 and _output_indicates_adb_success(out2, "connect"):
            ok = True
            target = orig_target
            out = out2

    if ok:
        return ActionResult(
            ok=True,
            message=f"Connected to {target}" + (f" ({endpoint.host})" if resolved_ip and not endpoint.is_ip else ""),
            resolved_ip=resolved_ip,
            target_used=target,
            logs=logs,
        )

    return ActionResult(
        ok=False,
        message=out or f"Failed to connect to {target}.",
        resolved_ip=resolved_ip,
        target_used=target,
        logs=logs,
        hint=troubleshoot_hint(out),
    )


def pair_target(
    endpoint: Endpoint,
    pairing_code: str,
    *,
    auto_resolve_mdns: bool = True,
    adb_path: str | None = None,
) -> ActionResult:
    """Pair with an Android/Wear OS device using Wireless Debugging pairing code."""
    adb = adb_path or find_adb()
    if not adb:
        return ActionResult(
            ok=False,
            message="ADB binary not found.",
            logs=["ERROR: Could not find 'adb' in PATH or ~/Android/Sdk/platform-tools."],
            hint=troubleshoot_hint("adb not found"),
        )

    if endpoint.port is None:
        return ActionResult(
            ok=False,
            message="Pairing port is required (note: pairing port is different from the connect port).",
            hint="Open Developer options → Wireless debugging → Pair device with pairing code.",
        )

    try:
        code = normalize_pairing_code(pairing_code)
    except ValueError as exc:
        return ActionResult(ok=False, message=str(exc))

    logs: list[str] = []
    target, resolved_ip = _prepare_target(endpoint, auto_resolve_mdns=auto_resolve_mdns, logs=logs)
    res = run_command([adb, "pair", target, code], timeout=20)
    logs.append(f"$ {adb} pair {target} {code}")
    out = res.combined_output
    if out:
        logs.append(out)

    ok = res.returncode == 0 and _output_indicates_adb_success(out, "pair")
    if ok:
        return ActionResult(
            ok=True,
            message=f"Paired with {target}. Now connect using the main Wireless debugging IP & port.",
            resolved_ip=resolved_ip,
            target_used=target,
            logs=logs,
        )

    return ActionResult(
        ok=False,
        message=out or f"Failed to pair with {target}.",
        resolved_ip=resolved_ip,
        target_used=target,
        logs=logs,
        hint=troubleshoot_hint(out),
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


def disconnect_target(serial: str | None = None, adb_path: str | None = None) -> ActionResult:
    """Disconnect a specific serial, or all wireless devices if serial is None."""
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
    return ActionResult(
        ok=ok,
        message=out or ("Disconnected." if ok else "Failed to disconnect."),
        logs=logs,
        hint="" if ok else troubleshoot_hint(out),
    )


def restart_server(adb_path: str | None = None) -> ActionResult:
    """Restart the local ADB daemon."""
    adb = adb_path or find_adb()
    if not adb:
        return ActionResult(ok=False, message="ADB binary not found.", hint=troubleshoot_hint("adb not found"))
    logs: list[str] = []
    kill_res = run_command([adb, "kill-server"], timeout=10)
    logs.append(f"$ {kill_res.command_display}")
    if kill_res.combined_output:
        logs.append(kill_res.combined_output)
    start_res = run_command([adb, "start-server"], timeout=15)
    logs.append(f"$ {start_res.command_display}")
    if start_res.combined_output:
        logs.append(start_res.combined_output)
    ok = start_res.returncode == 0
    return ActionResult(
        ok=ok,
        message="ADB server restarted." if ok else (start_res.combined_output or "Failed to restart ADB server."),
        logs=logs,
    )


def enable_tcpip_5555(serial: str, adb_path: str | None = None) -> ActionResult:
    """Switch a connected device to classic TCP/IP port 5555 (resets on watch reboot)."""
    adb = adb_path or find_adb()
    if not adb:
        return ActionResult(ok=False, message="ADB binary not found.", hint=troubleshoot_hint("adb not found"))
    res = run_command([adb, "-s", serial, "tcpip", "5555"], timeout=10)
    logs = [f"$ {res.command_display}"]
    out = res.combined_output
    if out:
        logs.append(out)
    ok = res.returncode == 0 and "restarting in tcp mode" in out.lower()
    return ActionResult(
        ok=ok,
        message=out or ("Switched to TCP/IP port 5555." if ok else "Failed to enable TCP/IP 5555."),
        logs=logs,
        hint="" if ok else troubleshoot_hint(out),
    )
