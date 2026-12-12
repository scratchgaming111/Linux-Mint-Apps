"""Background tracker daemon runner and process status check for TimeStats."""

from __future__ import annotations

import fcntl
import os
import signal
import sys
import time
from typing import Callable

from .config import get_lock_path, get_log_path
from .db import Database
from .tracker_engine import ActiveFocusState, TrackerEngine
from .x11_tracker import X11Tracker

__all__ = ["ActiveFocusState", "TrackerEngine", "is_daemon_running", "run_daemon"]


def is_daemon_running(db: Database | None = None) -> tuple[bool, int | None, dict | None]:
    """Check if daemon lock is held or heartbeat is fresh."""
    lock_path = get_lock_path()
    pid: int | None = None
    running = False
    if lock_path.exists():
        try:
            with open(lock_path, "r+", encoding="utf-8") as f:
                try:
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
                except BlockingIOError:
                    running = True
                    f.seek(0)
                    txt = f.read().strip()
                    if txt.isdigit():
                        pid = int(txt)
        except Exception:
            pass
    hb = (db or Database()).get_heartbeat()
    if not running and hb and hb.get("status") in ("running", "paused", "locked"):
        last_beat = float(hb.get("last_beat_ts") or 0.0)
        if (time.time() - last_beat) <= 12.0 and hb.get("pid"):
            hb_pid = int(hb["pid"])
            if os.path.exists(f"/proc/{hb_pid}"):
                running = True
                pid = hb_pid
    return running, pid, hb


def run_daemon(stop_hook: Callable[[], bool] | None = None) -> int:
    """Run the TimeStats background polling loop with exclusive flock."""
    lock_path = get_lock_path()
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_file = open(lock_path, "a+", encoding="utf-8")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("TimeStats daemon is already running.", file=sys.stderr)
        return 0

    lock_file.seek(0)
    lock_file.truncate()
    lock_file.write(str(os.getpid()))
    lock_file.flush()

    db = Database()
    db.close_stale_open_intervals()
    x11 = X11Tracker()
    engine = TrackerEngine(db=db)

    stop_requested = False

    def _handle_sig(_signum, _frame):
        nonlocal stop_requested
        stop_requested = True

    signal.signal(signal.SIGTERM, _handle_sig)
    signal.signal(signal.SIGINT, _handle_sig)

    log_path = get_log_path()
    try:
        while not stop_requested:
            if stop_hook and stop_hook():
                break
            now_ts = time.time()
            try:
                snap = x11.poll(now_ts, include_open_windows=engine.track_open_windows)
                engine.step(snap)
            except Exception as exc:
                try:
                    with open(log_path, "a", encoding="utf-8") as lf:
                        lf.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] loop error: {exc}\n")
                except Exception:
                    pass
            time.sleep(engine.poll_interval_sec)
    finally:
        engine.shutdown(time.time())
        x11.close()
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            lock_file.close()
        except Exception:
            pass
    return 0
