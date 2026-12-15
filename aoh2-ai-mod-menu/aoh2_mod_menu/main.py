#!/usr/bin/env python3
"""Entry point for the Age of History II AI Mod Menu."""
from __future__ import annotations

import argparse
import os
import signal
import sys
import time
from pathlib import Path

from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication

from .ui import ModMenuWindow

INSTANCE_SOCKET = "aoh2_ai_mod_menu_single_instance"


def _stop_existing_instances() -> None:
    """Ask any running Mod Menu instance to quit, falling back to SIGTERM for older instances."""
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_SOCKET)
    if sock.waitForConnected(250):
        sock.write(b"QUIT\n")
        sock.flush()
        sock.waitForBytesWritten(250)
        sock.waitForDisconnected(400)
        sock.close()

    my_pid = os.getpid()
    proc_root = Path("/proc")
    if proc_root.is_dir():
        victims: list[int] = []
        for entry in proc_root.iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            if pid == my_pid:
                continue
            try:
                cmdline = (entry / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="replace")
            except OSError:
                continue
            if "aoh2_mod_menu.main" in cmdline:
                victims.append(pid)

        for pid in victims:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass

        deadline = time.monotonic() + 1.5
        while victims and time.monotonic() < deadline:
            alive = []
            for pid in victims:
                if (proc_root / str(pid)).exists():
                    alive.append(pid)
            victims = alive
            if victims:
                time.sleep(0.05)


def main() -> int:
    parser = argparse.ArgumentParser(description="Age of History II AI Mod Menu")
    parser.add_argument("--hidden", action="store_true", help="Start minimized to tray waiting for Ins (Fn+Del)")
    parser.add_argument("--replace", action="store_true", help="Replace any already-running Mod Menu instance")
    args = parser.parse_args()

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    if args.replace:
        _stop_existing_instances()
    else:
        # Check if already running; if so, ask existing instance to show
        sock = QLocalSocket()
        sock.connectToServer(INSTANCE_SOCKET)
        if sock.waitForConnected(250):
            sock.write(b"SHOW\n")
            sock.flush()
            sock.waitForBytesWritten(250)
            sock.disconnectFromServer()
            return 0

    QLocalServer.removeServer(INSTANCE_SOCKET)
    server = QLocalServer()
    server.listen(INSTANCE_SOCKET)

    win = ModMenuWindow(start_hidden=args.hidden)

    def on_new_conn() -> None:
        conn = server.nextPendingConnection()
        if not conn:
            return

        def handle_ready() -> None:
            cmd = bytes(conn.readAll()).decode("utf-8", errors="ignore").strip().upper()
            conn.close()
            if cmd == "QUIT":
                QApplication.quit()
            else:
                win.show_centered()

        conn.readyRead.connect(handle_ready)

    server.newConnection.connect(on_new_conn)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
