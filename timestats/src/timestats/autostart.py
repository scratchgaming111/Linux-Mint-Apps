"""Startup autorun and daemon process lifecycle management for TimeStats."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from .config import get_log_path
from .daemon import is_daemon_running
from .db import Database

SYSTEM_AUTOSTART_PATH = Path("/etc/xdg/autostart/timestats-daemon.desktop")


def get_user_autostart_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "autostart" / "timestats-daemon.desktop"


def resolve_daemon_command() -> list[str]:
    installed_bin = Path("/usr/bin/timestats-daemon")
    if installed_bin.exists():
        return [str(installed_bin)]
    installed_cli = Path("/usr/bin/timestats")
    if installed_cli.exists():
        return [str(installed_cli), "--daemon"]
    return [sys.executable, "-m", "timestats", "--daemon"]


def is_autostart_enabled() -> bool:
    user_file = get_user_autostart_path()
    if user_file.exists():
        try:
            txt = user_file.read_text(encoding="utf-8", errors="replace")
            for line in txt.splitlines():
                stripped = line.strip().lower()
                if stripped.startswith("hidden=") and stripped.split("=", 1)[1].strip() == "true":
                    return False
                if stripped.startswith("x-gnome-autostart-enabled=") and stripped.split("=", 1)[1].strip() == "false":
                    return False
            return True
        except Exception:
            return False
    return SYSTEM_AUTOSTART_PATH.exists()


def set_autostart_enabled(enabled: bool) -> Path:
    user_file = get_user_autostart_path()
    user_file.parent.mkdir(parents=True, exist_ok=True)
    cmd = " ".join(resolve_daemon_command())
    if enabled:
        content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=TimeStats Tracker Daemon\n"
            "Comment=Background activity, app open time, and Firefox site tracker\n"
            f"Exec={cmd}\n"
            "Icon=timestats\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n"
            "StartupNotify=false\n"
        )
        user_file.write_text(content, encoding="utf-8")
        Database().set_setting("autorun_desired", "true")
    else:
        if SYSTEM_AUTOSTART_PATH.exists():
            content = (
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Name=TimeStats Tracker Daemon\n"
                "Hidden=true\n"
                "X-GNOME-Autostart-enabled=false\n"
            )
            user_file.write_text(content, encoding="utf-8")
        elif user_file.exists():
            user_file.unlink()
        Database().set_setting("autorun_desired", "false")
    return user_file


def start_daemon_background() -> tuple[bool, str]:
    running, pid, _ = is_daemon_running()
    if running:
        return True, f"Daemon already running (PID {pid})"

    cmd = resolve_daemon_command()
    log_path = get_log_path()
    env = os.environ.copy()
    src_root = str(Path(__file__).resolve().parent.parent)
    if "/usr/lib/timestats" not in src_root:
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{src_root}:{existing_pp}" if existing_pp else src_root

    try:
        with open(log_path, "a", encoding="utf-8") as log_f:
            proc = subprocess.Popen(
                cmd,
                stdout=log_f,
                stderr=log_f,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                env=env,
            )
        # Wait briefly to verify startup
        for _ in range(10):
            time.sleep(0.15)
            r, p, _ = is_daemon_running()
            if r:
                return True, f"Daemon started (PID {p or proc.pid})"
        if proc.poll() is None:
            return True, f"Daemon launched (PID {proc.pid})"
        return False, f"Daemon exited immediately with code {proc.returncode}"
    except Exception as exc:
        return False, f"Failed to start daemon: {exc}"


def stop_daemon_background() -> tuple[bool, str]:
    running, pid, _ = is_daemon_running()
    if not running or not pid:
        return True, "Daemon is not running"
    try:
        os.kill(pid, signal.SIGTERM)
        for _ in range(20):
            time.sleep(0.1)
            r, _, _ = is_daemon_running()
            if not r:
                return True, f"Daemon stopped (PID {pid})"
        return False, f"Sent SIGTERM to PID {pid}, still shutting down"
    except ProcessLookupError:
        return True, "Daemon process already exited"
    except Exception as exc:
        return False, f"Failed to stop daemon: {exc}"
