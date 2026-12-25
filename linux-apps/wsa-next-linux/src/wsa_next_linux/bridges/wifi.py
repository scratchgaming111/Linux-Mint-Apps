"""WSWF Wi-Fi status & DNS bridge reading Linux host network state."""

from __future__ import annotations

import shutil
import socket
import struct
import subprocess
from pathlib import Path

from ..protocols import (
    WIFI_HEADER_STRUCT,
    WIFI_MAX_NAMESERVERS,
    WifiType,
    pack_wifi_connection,
    pack_wifi_frame,
    unpack_wifi_header,
)
from .transport import LogFn, recv_exact


def read_linux_wifi_status() -> dict[str, int | str] | None:
    """Query active Wi-Fi connection on Linux via nmcli (if present) or /proc/net/wireless."""
    nmcli = shutil.which("nmcli")
    if nmcli:
        try:
            proc = subprocess.run(
                [nmcli, "-t", "-f", "ACTIVE,SSID,SIGNAL,FREQ,RATE", "dev", "wifi"],
                capture_output=True,
                text=True,
                timeout=3.0,
            )
            for line in proc.stdout.splitlines():
                if line.startswith("yes:"):
                    parts = line.split(":")
                    if len(parts) >= 5:
                        ssid = parts[1]
                        signal = int(parts[2]) if parts[2].isdigit() else 70
                        rssi = int((signal / 2) - 100)
                        freq_tok = parts[3].split()[0] if parts[3] else "5180"
                        freq = int(freq_tok) if freq_tok.isdigit() else 5180
                        rate_tok = parts[4].split()[0] if parts[4] else "433"
                        rate = int(float(rate_tok)) if rate_tok.replace(".", "", 1).isdigit() else 433
                        standard = 6 if freq >= 5000 and rate >= 600 else 5 if freq >= 5000 else 4
                        return {
                            "ssid": ssid or "LinuxWiFi",
                            "rssi": rssi,
                            "frequency": freq,
                            "link_mbps": rate,
                            "standard": standard,
                        }
        except (OSError, ValueError, subprocess.SubprocessError):
            pass

    wireless = Path("/proc/net/wireless")
    if wireless.is_file():
        lines = wireless.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in lines[2:]:
            parts = line.split()
            if len(parts) >= 4:
                level_raw = parts[3].rstrip(".")
                try:
                    rssi = int(float(level_raw))
                except ValueError:
                    rssi = -55
                return {
                    "ssid": "LinuxWiFi",
                    "rssi": rssi if rssi < 0 else rssi - 100,
                    "frequency": 5180,
                    "link_mbps": 866,
                    "standard": 6,
                }
    return None


def read_linux_nameservers(limit: int = WIFI_MAX_NAMESERVERS) -> list[str]:
    resolv = Path("/etc/resolv.conf")
    servers: list[str] = []
    if resolv.is_file():
        for line in resolv.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("nameserver "):
                addr = line.split()[1].strip()
                if addr and addr not in servers:
                    servers.append(addr)
                if len(servers) >= limit:
                    break
    return servers


def pack_nameservers_frame(servers: list[str]) -> bytes:
    encoded = [s.encode("ascii", errors="ignore")[:63] for s in servers[:WIFI_MAX_NAMESERVERS]]
    payload = bytearray([len(encoded)])
    for item in encoded:
        payload.append(len(item))
        payload.extend(item)
    return pack_wifi_frame(WifiType.NAME_SERVERS, bytes(payload))


def serve_wifi_client(conn: socket.socket, *, log: LogFn | None = None) -> None:
    """Serve one WSWF guest connection."""
    conn.sendall(pack_wifi_frame(WifiType.NETWORK_READY))
    status = read_linux_wifi_status()
    if status:
        conn.sendall(
            pack_wifi_connection(
                ssid=str(status["ssid"]),
                rssi=int(status["rssi"]),
                frequency_mhz=int(status["frequency"]),
                link_mbps=int(status["link_mbps"]),
                standard=int(status["standard"]),
            )
        )
    dns = read_linux_nameservers()
    if dns:
        conn.sendall(pack_nameservers_frame(dns))

    while True:
        header = recv_exact(conn, WIFI_HEADER_STRUCT.size)
        if not header:
            return
        try:
            msg_type, _version, length = unpack_wifi_header(header)
        except ValueError as exc:
            if log:
                log(f"WSWF protocol error: {exc}")
            return
        if length and recv_exact(conn, length) is None:
            return

        if msg_type == WifiType.SCAN_REQUEST:
            if log:
                log("WSWF ScanRequest received")
            status = read_linux_wifi_status()
            if status:
                conn.sendall(
                    pack_wifi_connection(
                        ssid=str(status["ssid"]),
                        rssi=int(status["rssi"]),
                        frequency_mhz=int(status["frequency"]),
                        link_mbps=int(status["link_mbps"]),
                        standard=int(status["standard"]),
                    )
                )
            else:
                conn.sendall(pack_wifi_frame(WifiType.SCAN_FAILED, struct.pack("<I", 0)))
