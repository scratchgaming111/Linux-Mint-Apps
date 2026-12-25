"""WSPX HTTP Proxy bridge reading Linux environment / GNOME proxy settings."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess

from ..protocols import (
    PROXY_HEADER_STRUCT,
    pack_proxy_config,
    unpack_proxy_header,
)
from .transport import LogFn, recv_exact


def detect_linux_proxy() -> str | None:
    """Return active host HTTP proxy URL from environment or GNOME settings."""
    for var in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        val = os.environ.get(var, "").strip()
        if val:
            return val

    gsettings = shutil.which("gsettings")
    if gsettings:
        try:
            mode = subprocess.run(
                [gsettings, "get", "org.gnome.system.proxy", "mode"],
                capture_output=True,
                text=True,
                timeout=2.0,
            ).stdout.strip().strip("'")
            if mode == "manual":
                host = subprocess.run(
                    [gsettings, "get", "org.gnome.system.proxy.http", "host"],
                    capture_output=True,
                    text=True,
                    timeout=2.0,
                ).stdout.strip().strip("'")
                port = subprocess.run(
                    [gsettings, "get", "org.gnome.system.proxy.http", "port"],
                    capture_output=True,
                    text=True,
                    timeout=2.0,
                ).stdout.strip()
                if host and port.isdigit() and int(port) > 0:
                    return f"http://{host}:{port}"
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def serve_proxy_client(conn: socket.socket, *, enabled: bool = False, log: LogFn | None = None) -> None:
    """Serve one WSPX control connection."""
    proxy = detect_linux_proxy() if enabled else None
    conn.sendall(pack_proxy_config(bool(proxy)))
    if log:
        log(f"WSPX proxy config sent: {'enabled -> ' + proxy if proxy else 'disabled'}")

    while True:
        header = recv_exact(conn, PROXY_HEADER_STRUCT.size)
        if not header:
            return
        try:
            msg_type, _ver, length = unpack_proxy_header(header)
        except ValueError as exc:
            if log:
                log(f"WSPX protocol error: {exc}")
            return
        if length and recv_exact(conn, length) is None:
            return
        if log:
            log(f"WSPX message type={msg_type} len={length}")
