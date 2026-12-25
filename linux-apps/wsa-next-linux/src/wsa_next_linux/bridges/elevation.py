"""WSEV Root Elevation bridge ('0', 'su', Magisk, KernelSU-Next) on Linux."""

from __future__ import annotations

import socket
import struct
from typing import Callable

from ..protocols import (
    ELEV_CFG_KERNELSU,
    ELEV_CFG_KNOWS_KERNELSU,
    ELEV_CFG_KNOWS_MAGISK,
    ELEV_CFG_MAGISK,
    ELEV_CFG_SU,
    ELEV_HEADER_STRUCT,
    BioStatus,
    ElevOp,
    ElevRequest,
    ElevStatus,
    pack_elev_frame,
    unpack_elev_header,
    unpack_elev_request,
)
from .biometrics import LinuxAuthenticator
from .transport import LogFn, recv_exact

ApprovalCallback = Callable[[ElevRequest], bool]


def build_config_flags(
    *,
    su_enabled: bool = False,
    magisk_enabled: bool = False,
    kernelsu_enabled: bool = False,
) -> int:
    flags = ELEV_CFG_KNOWS_MAGISK | ELEV_CFG_KNOWS_KERNELSU
    if su_enabled:
        flags |= ELEV_CFG_SU
    if magisk_enabled:
        flags |= ELEV_CFG_MAGISK
    if kernelsu_enabled:
        flags |= ELEV_CFG_KERNELSU
    return flags


def serve_elevation_client(
    conn: socket.socket,
    auth: LinuxAuthenticator,
    *,
    su_enabled: bool = False,
    magisk_enabled: bool = False,
    kernelsu_enabled: bool = False,
    approval_callback: ApprovalCallback | None = None,
    log: LogFn | None = None,
) -> None:
    """Serve one WSEV guest connection."""
    cfg_flags = build_config_flags(
        su_enabled=su_enabled,
        magisk_enabled=magisk_enabled,
        kernelsu_enabled=kernelsu_enabled,
    )
    conn.sendall(pack_elev_frame(ElevOp.CONFIG, cfg_flags))

    while True:
        header = recv_exact(conn, ELEV_HEADER_STRUCT.size)
        if not header:
            return
        try:
            op, status, length = unpack_elev_header(header)
        except ValueError as exc:
            if log:
                log(f"WSEV protocol error: {exc}")
            return
        payload = recv_exact(conn, length) if length else b""
        if length and payload is None:
            return

        if op == ElevOp.REQUEST:
            try:
                req = unpack_elev_request(payload)
            except ValueError as exc:
                if log:
                    log(f"WSEV bad request: {exc}")
                continue
            if log:
                log(f"WSEV Root request #{req.request_id}: uid={req.uid} pkg={req.packages} cmd={req.command!r}")

            if approval_callback is not None:
                answer = ElevStatus.GRANTED if approval_callback(req) else ElevStatus.DENIED
            elif not auth.is_available():
                answer = ElevStatus.NOT_AVAILABLE
            else:
                prompt = f"Allow root for {req.packages or f'uid {req.uid}'}: {req.command or 'interactive shell'}"
                bio = auth.verify(prompt)
                if bio == BioStatus.VERIFIED:
                    answer = ElevStatus.GRANTED
                elif bio == BioStatus.NOT_AVAILABLE:
                    answer = ElevStatus.NOT_AVAILABLE
                else:
                    answer = ElevStatus.DENIED

            conn.sendall(pack_elev_frame(ElevOp.ANSWER, answer, struct.pack("<I", req.request_id)))

        elif op == ElevOp.CANCEL:
            if log:
                log("WSEV Cancel received")

        elif op == ElevOp.CONFIG:
            if log:
                log(f"WSEV Guest config ack: 0x{status:02x}")
