"""WSKM Keymapper touch & relative mouse bridge (matching src/keymap/TouchProtocol.h)."""

from __future__ import annotations

import socket

from ..protocols import (
    KM_FRAME_STRUCT,
    KM_HELLO_STRUCT,
    KM_SLOTS,
    KM_VERSION,
    KmOp,
    TouchContact,
    pack_km_contacts,
    pack_km_frame,
    pack_km_mouse,
    unpack_km_header,
)
from .transport import LogFn, recv_exact


def serve_keymap_server_mock(conn: socket.socket, *, log: LogFn | None = None) -> dict[str, int]:
    """Reference WSKM guest-side responder (used for testing & loopback verification)."""
    stats = {"hello": 0, "contacts": 0, "mouse": 0, "release": 0}
    while True:
        header = recv_exact(conn, KM_FRAME_STRUCT.size)
        if not header:
            return stats
        try:
            op, count, length = unpack_km_header(header)
        except ValueError as exc:
            if log:
                log(f"WSKM error: {exc}")
            return stats
        if length and recv_exact(conn, length) is None:
            return stats

        if op == KmOp.HELLO:
            stats["hello"] += 1
            conn.sendall(
                pack_km_frame(KmOp.HELLO, payload=KM_HELLO_STRUCT.pack(KM_VERSION, KM_SLOTS, b"\x00\x00\x00"))
            )
        elif op == KmOp.CONTACTS:
            stats["contacts"] += count
        elif op == KmOp.MOUSE:
            stats["mouse"] += 1
        elif op == KmOp.RELEASE:
            stats["release"] += 1


class KeymapClientSession:
    """Host-side WSKM protocol client that sends multi-touch and mouse reports."""

    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock

    def hello(self) -> tuple[int, int]:
        import struct

        self.sock.sendall(pack_km_frame(KmOp.HELLO, payload=struct.pack("<I", KM_VERSION)))
        header = recv_exact(self.sock, KM_FRAME_STRUCT.size)
        if not header:
            raise ConnectionError("WSKM closed during hello")
        op, _count, length = unpack_km_header(header)
        payload = recv_exact(self.sock, length) if length else b""
        if op != KmOp.HELLO or not payload or len(payload) < KM_HELLO_STRUCT.size:
            raise ValueError("Invalid WSKM hello reply")
        ver, slots, _res = KM_HELLO_STRUCT.unpack(payload[: KM_HELLO_STRUCT.size])
        return ver, slots

    def send_contacts(self, contacts: list[TouchContact]) -> None:
        self.sock.sendall(pack_km_contacts(contacts))

    def send_mouse(self, dx: int = 0, dy: int = 0, wheel: int = 0, hwheel: int = 0, buttons: int = 0) -> None:
        self.sock.sendall(pack_km_mouse(dx=dx, dy=dy, wheel=wheel, hwheel=hwheel, buttons=buttons))

    def release_all(self) -> None:
        self.sock.sendall(pack_km_frame(KmOp.RELEASE))
