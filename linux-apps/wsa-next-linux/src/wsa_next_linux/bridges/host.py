"""Unified multi-threaded host daemon managing all WSA-Next Linux bridges."""

from __future__ import annotations

import socket
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..config import Settings
from ..protocols import (
    PORT_ELEVATION,
    PORT_FINGERPRINT,
    PORT_PROXY_CTRL,
    PORT_REGISTRATION,
    PORT_WIFI,
)
from .biometrics import LinuxAuthenticator, serve_biometrics_client
from .elevation import serve_elevation_client
from .proxy import serve_proxy_client
from .registration import serve_registration_client
from .transport import LogFn, create_server_socket
from .wifi import serve_wifi_client


@dataclass
class BridgeEndpoint:
    code: str
    port: int
    address: str
    running: bool = False
    connections: int = 0
    last_error: str = ""
    _sock: socket.socket | None = field(default=None, repr=False)
    _thread: threading.Thread | None = field(default=None, repr=False)


class BridgeHost:
    """Runs WSFP, WSEV, WSRG, WSWF, and WSPX bridge listeners concurrently."""

    def __init__(self, settings: Settings, *, log: LogFn | None = None) -> None:
        self.settings = settings
        self.log = log or (lambda _msg: None)
        self._stop_event = threading.Event()
        self.endpoints: dict[str, BridgeEndpoint] = {}
        self.auth = LinuxAuthenticator(
            backend=settings.biometrics_backend,
            remember_mode=settings.remember_auth_mode,
        )
        self.known_gsf_digests: set[str] = set(settings.registered_gsf_digests)

    def start(self, enabled: set[str] | None = None) -> list[BridgeEndpoint]:
        self._stop_event.clear()
        socket_dir = Path(self.settings.bridge_socket_dir)

        specs: list[tuple[str, int, Callable[[socket.socket], None]]] = []
        if self.settings.biometrics_enabled and (enabled is None or "WSFP" in enabled):
            specs.append(
                ("WSFP", PORT_FINGERPRINT, lambda c: serve_biometrics_client(c, self.auth, log=self.log))
            )
        if self.settings.elevation_enabled and (enabled is None or "WSEV" in enabled):
            specs.append(
                (
                    "WSEV",
                    PORT_ELEVATION,
                    lambda c: serve_elevation_client(
                        c,
                        self.auth,
                        su_enabled=self.settings.elevation_su_enabled,
                        magisk_enabled=self.settings.magisk_enabled,
                        kernelsu_enabled=self.settings.kernelsu_enabled,
                        log=self.log,
                    ),
                )
            )
        if self.settings.bridge_registration_enabled and (enabled is None or "WSRG" in enabled):
            specs.append(
                (
                    "WSRG",
                    PORT_REGISTRATION,
                    lambda c: serve_registration_client(
                        c, self.known_gsf_digests, log=self.log
                    ),
                )
            )
        if self.settings.bridge_wifi_enabled and (enabled is None or "WSWF" in enabled):
            specs.append(("WSWF", PORT_WIFI, lambda c: serve_wifi_client(c, log=self.log)))
        if self.settings.bridge_proxy_enabled and (enabled is None or "WSPX" in enabled):
            specs.append(
                (
                    "WSPX",
                    PORT_PROXY_CTRL,
                    lambda c: serve_proxy_client(
                        c, enabled=self.settings.bridge_proxy_enabled, log=self.log
                    ),
                )
            )

        started: list[BridgeEndpoint] = []
        for code, port, handler in specs:
            try:
                sock, addr = create_server_socket(
                    self.settings.bridge_transport,
                    port,
                    socket_dir=socket_dir,
                    name=code.lower(),
                )
                sock.settimeout(0.5)
                ep = BridgeEndpoint(code=code, port=port, address=addr, running=True, _sock=sock)
                thread = threading.Thread(
                    target=self._accept_loop,
                    args=(ep, handler),
                    name=f"bridge-{code}",
                    daemon=True,
                )
                ep._thread = thread
                self.endpoints[code] = ep
                thread.start()
                self.log(f"[{code}] listening on {addr}")
                started.append(ep)
            except OSError as exc:
                ep = BridgeEndpoint(code=code, port=port, address="", running=False, last_error=str(exc))
                self.endpoints[code] = ep
                self.log(f"[{code}] failed to bind ({self.settings.bridge_transport}): {exc}")
        return started

    def _accept_loop(self, ep: BridgeEndpoint, handler: Callable[[socket.socket], None]) -> None:
        assert ep._sock is not None
        while not self._stop_event.is_set():
            try:
                conn, _addr = ep._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            ep.connections += 1
            worker = threading.Thread(
                target=self._run_client,
                args=(ep.code, conn, handler),
                daemon=True,
            )
            worker.start()
        ep.running = False

    def _run_client(
        self,
        code: str,
        conn: socket.socket,
        handler: Callable[[socket.socket], None],
    ) -> None:
        try:
            with conn:
                handler(conn)
        except OSError as exc:
            self.log(f"[{code}] client error: {exc}")

    def stop(self) -> None:
        self._stop_event.set()
        for ep in self.endpoints.values():
            ep.running = False
            if ep._sock is not None:
                try:
                    ep._sock.close()
                except OSError:
                    pass
                ep._sock = None
        for ep in self.endpoints.values():
            if ep._thread is not None and ep._thread.is_alive():
                ep._thread.join(timeout=1.5)
        self.log("Bridge host stopped.")

    def is_running(self) -> bool:
        return any(ep.running for ep in self.endpoints.values())
