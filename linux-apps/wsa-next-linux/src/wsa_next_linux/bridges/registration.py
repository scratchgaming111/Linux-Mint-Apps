"""WSRG Google Play GSF registration ID bridge (matches src/host/Registration.cpp)."""

from __future__ import annotations

import hashlib
import socket
from typing import Callable

from .. import GOOGLE_UNCERTIFIED_URL
from ..desktop_integration import copy_to_clipboard, open_url, send_notification
from ..protocols import (
    REG_MAGIC,
    REG_MAX_ID_LEN,
    REG_REPLY_DONE_BEFORE,
    REG_REPLY_NO_UI,
    REG_REPLY_SHOWN,
)
from .transport import LogFn, recv_exact


def digest_gsf_id(android_id: str) -> str:
    return hashlib.sha256(android_id.strip().encode("ascii")).hexdigest()


def serve_registration_client(
    conn: socket.socket,
    known_digests: set[str],
    *,
    auto_open_browser: bool = False,
    on_id: Callable[[str], None] | None = None,
    log: LogFn | None = None,
) -> None:
    """Serve one WSRG guest connection: 'RGID' + len(1) + decimal_id -> 'S'|'O'|'N'."""
    while True:
        magic = recv_exact(conn, 4)
        if not magic:
            return
        if magic != REG_MAGIC:
            if log:
                log(f"WSRG bad magic: {magic!r}")
            return
        length_b = recv_exact(conn, 1)
        if not length_b:
            return
        length = length_b[0]
        if length == 0 or length > REG_MAX_ID_LEN:
            if log:
                log(f"WSRG invalid ID length: {length}")
            return
        id_bytes = recv_exact(conn, length)
        if not id_bytes:
            return
        android_id = id_bytes.decode("ascii", errors="ignore")
        if not android_id.isdigit():
            return

        if on_id:
            on_id(android_id)
        digest = digest_gsf_id(android_id)
        if digest in known_digests:
            if log:
                log("WSRG GSF ID already registered previously")
            conn.sendall(REG_REPLY_DONE_BEFORE)
            continue

        if log:
            log(f"WSRG received new Google Play GSF ID ({len(android_id)} digits)")
        copied = copy_to_clipboard(android_id)
        notified = send_notification(
            "Register this PC with Google Play",
            f"Device ID {'copied to clipboard' if copied else 'ready'}. Open {GOOGLE_UNCERTIFIED_URL}",
        )
        if auto_open_browser:
            open_url(GOOGLE_UNCERTIFIED_URL)
        if notified or copied or auto_open_browser:
            conn.sendall(REG_REPLY_SHOWN)
        else:
            conn.sendall(REG_REPLY_NO_UI)
