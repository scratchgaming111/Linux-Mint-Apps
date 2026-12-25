"""WSFP Biometrics bridge for Linux (replaces Windows Hello with fprintd / Polkit / prompt)."""

from __future__ import annotations

import shutil
import socket
import subprocess
import time

from ..protocols import (
    BIO_HEADER_STRUCT,
    BioOp,
    BioStatus,
    pack_bio_frame,
    unpack_bio_header,
)
from .transport import LogFn, recv_exact


class LinuxAuthenticator:
    """Authenticates biometric/root requests using Linux native tools."""

    def __init__(self, backend: str = "auto", remember_mode: str = "off") -> None:
        self.backend = backend
        self.remember_mode = remember_mode
        self._remember_until = 0.0

    def is_available(self) -> bool:
        if self.backend == "deny":
            return False
        if self.backend == "fprintd":
            return bool(shutil.which("fprintd-verify"))
        if self.backend == "pkexec":
            return bool(shutil.which("pkexec"))
        if self.backend == "prompt":
            return True
        return bool(shutil.which("fprintd-verify") or shutil.which("pkexec") or shutil.which("zenity"))

    def verify(self, prompt: str) -> BioStatus:
        if self.backend == "deny":
            return BioStatus.CANCELED
        if self.remember_mode in ("5", "30") and time.monotonic() < self._remember_until:
            return BioStatus.VERIFIED

        result = self._run_verify(prompt)
        if result == BioStatus.VERIFIED and self.remember_mode in ("5", "30"):
            minutes = int(self.remember_mode)
            self._remember_until = time.monotonic() + minutes * 60
        return result

    def clear_remembered(self) -> None:
        self._remember_until = 0.0

    def _run_verify(self, prompt: str) -> BioStatus:
        # Try fprintd-verify if explicitly requested or auto-available with fingerprint reader
        if self.backend == "fprintd" or (self.backend == "auto" and shutil.which("fprintd-verify")):
            try:
                proc = subprocess.run(
                    ["fprintd-verify"],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                if proc.returncode == 0:
                    return BioStatus.VERIFIED
                if self.backend == "fprintd":
                    return BioStatus.CANCELED
            except (OSError, subprocess.SubprocessError):
                if self.backend == "fprintd":
                    return BioStatus.FAILED

        # Try graphical confirmation via zenity if requested
        if self.backend == "prompt" and shutil.which("zenity"):
            proc = subprocess.run(
                ["zenity", "--question", "--title=WSA-Next Linux Auth", f"--text={prompt}"],
                capture_output=True,
            )
            return BioStatus.VERIFIED if proc.returncode == 0 else BioStatus.CANCELED

        # Polkit confirmation (pkexec)
        if self.backend in ("auto", "pkexec") and shutil.which("pkexec"):
            try:
                proc = subprocess.run(
                    ["pkexec", "/bin/true"],
                    capture_output=True,
                    timeout=60,
                )
                return BioStatus.VERIFIED if proc.returncode == 0 else BioStatus.CANCELED
            except (OSError, subprocess.SubprocessError):
                return BioStatus.CANCELED

        return BioStatus.NOT_AVAILABLE


def serve_biometrics_client(
    conn: socket.socket,
    auth: LinuxAuthenticator,
    *,
    session_locked: bool = False,
    log: LogFn | None = None,
) -> None:
    """Serve one WSFP guest connection."""
    avail_status = BioStatus.OK if auth.is_available() else BioStatus.NOT_AVAILABLE
    conn.sendall(pack_bio_frame(BioOp.AVAILABILITY, avail_status))
    conn.sendall(pack_bio_frame(BioOp.SESSION, 1 if session_locked else 0))

    while True:
        header = recv_exact(conn, BIO_HEADER_STRUCT.size)
        if not header:
            return
        try:
            op, _status, length = unpack_bio_header(header)
        except ValueError as exc:
            if log:
                log(f"WSFP protocol error: {exc}")
            return
        payload = recv_exact(conn, length) if length else b""
        if length and payload is None:
            return

        if op == BioOp.AUTHENTICATE:
            prompt = payload.decode("utf-8", errors="replace") if payload else "Verify your identity"
            if log:
                log(f"WSFP Authenticate request: {prompt}")
            status = auth.verify(prompt)
            conn.sendall(pack_bio_frame(BioOp.AUTHENTICATE, status))
        elif op == BioOp.CANCEL:
            if log:
                log("WSFP Cancel received")
            conn.sendall(pack_bio_frame(BioOp.AUTHENTICATE, BioStatus.CANCELED))
