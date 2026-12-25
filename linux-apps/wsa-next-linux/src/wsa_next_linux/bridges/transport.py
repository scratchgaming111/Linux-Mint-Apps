"""Cross-platform stream transport (Linux AF_VSOCK, Unix domain sockets, TCP loopback)."""

from __future__ import annotations

import socket
from pathlib import Path
from typing import Callable


def recv_exact(sock: socket.socket, n: int) -> bytes | None:
    """Receive exactly n bytes from a stream socket, or None on EOF."""
    buf = bytearray()
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except OSError:
            return None
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def create_server_socket(
    transport: str,
    port: int,
    *,
    socket_dir: Path | None = None,
    name: str = "",
    tcp_base_port: int = 24000,
) -> tuple[socket.socket, str]:
    """Create a listening socket for AF_VSOCK, Unix domain socket, or TCP loopback."""
    mode = transport.lower()
    if mode == "vsock":
        if not hasattr(socket, "AF_VSOCK"):
            raise RuntimeError("Python build does not expose AF_VSOCK")
        sock = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        cid_any = getattr(socket, "VMADDR_CID_ANY", 0xFFFFFFFF)
        sock.bind((cid_any, port))
        sock.listen(4)
        return sock, f"vsock://any:0x{port:08x}"

    if mode == "unix":
        base = socket_dir or Path("/tmp/wsa-next-linux")
        base.mkdir(parents=True, exist_ok=True)
        path = base / f"{name or f'port-{port:x}'}.sock"
        path.unlink(missing_ok=True)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(str(path))
        sock.listen(4)
        return sock, f"unix://{path}"

    if mode == "tcp":
        tcp_port = tcp_base_port + (port & 0x0FFF)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", tcp_port))
        sock.listen(4)
        host, bound_port = sock.getsockname()[:2]
        return sock, f"tcp://{host}:{bound_port}"

    raise ValueError(f"Unknown transport: {transport!r}")


def connect_guest_socket(
    transport: str,
    port: int,
    *,
    cid: int = 3,
    socket_dir: Path | None = None,
    name: str = "",
    tcp_base_port: int = 24000,
    timeout: float = 5.0,
) -> socket.socket:
    mode = transport.lower()
    if mode == "vsock":
        sock = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect((cid, port))
        return sock
    if mode == "unix":
        base = socket_dir or Path("/tmp/wsa-next-linux")
        path = base / f"{name or f'port-{port:x}'}.sock"
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect(str(path))
        return sock
    if mode == "tcp":
        tcp_port = tcp_base_port + (port & 0x0FFF)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect(("127.0.0.1", tcp_port))
        return sock
    raise ValueError(f"Unknown transport: {transport!r}")


LogFn = Callable[[str], None]
