"""CLI and GUI entry point for TimeStats."""

from __future__ import annotations

import argparse
import sys

from .autostart import (
    is_autostart_enabled,
    set_autostart_enabled,
    start_daemon_background,
    stop_daemon_background,
)
from .config import APP_NAME, APP_VERSION
from .daemon import is_daemon_running, run_daemon
from .db import Database
from .stats_engine import compute_descriptive, format_duration


def _print_summary(db: Database) -> int:
    sessions = db.query_focus_sessions(exclude_idle=True)
    open_ivs = db.query_app_open_intervals()
    durs = [float(s["active_sec"]) for s in sessions if float(s["active_sec"]) > 0]
    desc = compute_descriptive(durs, bootstrap_reps=0)
    print(f"{APP_NAME} v{APP_VERSION} Summary")
    print(f"  Database:         {db.db_path}")
    print(f"  Focus Sessions:   {desc.n}")
    print(f"  Total Active:     {format_duration(desc.total)}")
    print(f"  Mean / Median:    {format_duration(desc.mean)} / {format_duration(desc.median)}")
    print(f"  App Open Epochs:  {len(open_ivs)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="timestats",
        description="TimeStats: Statistical Timeframe & Firefox/App Activity Tracker",
    )
    parser.add_argument("--daemon", action="store_true", help="Run background tracker daemon in foreground")
    parser.add_argument("--start-daemon", action="store_true", help="Launch background tracker daemon")
    parser.add_argument("--stop-daemon", action="store_true", help="Stop background tracker daemon")
    parser.add_argument("--status", action="store_true", help="Show daemon & startup autorun status")
    parser.add_argument("--enable-autostart", action="store_true", help="Enable XDG startup autorun")
    parser.add_argument("--disable-autostart", action="store_true", help="Disable XDG startup autorun")
    parser.add_argument("--summary", action="store_true", help="Print CLI statistical summary")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {APP_VERSION}")

    args = parser.parse_args(argv)

    if args.daemon:
        return run_daemon()
    if args.start_daemon:
        ok, msg = start_daemon_background()
        print(msg)
        return 0 if ok else 1
    if args.stop_daemon:
        ok, msg = stop_daemon_background()
        print(msg)
        return 0 if ok else 1
    if args.enable_autostart:
        p = set_autostart_enabled(True)
        print(f"Enabled startup autorun: {p}")
        return 0
    if args.disable_autostart:
        p = set_autostart_enabled(False)
        print(f"Disabled startup autorun: {p}")
        return 0
    if args.status:
        running, pid, hb = is_daemon_running()
        auto = is_autostart_enabled()
        print(f"Daemon running: {running} (PID={pid})")
        print(f"Startup autorun: {'ON' if auto else 'OFF'}")
        if hb:
            print(f"Last activity: {hb.get('current_app')} | {hb.get('current_domain') or '-'}")
        return 0
    if args.summary:
        return _print_summary(Database())

    # Launch PyQt6 Desktop GUI
    from PyQt6.QtWidgets import QApplication
    from .ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
