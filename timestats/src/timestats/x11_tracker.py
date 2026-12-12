"""X11 & Wayland-aware active window, open client windows, idle time, and screen-lock tracker."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass

import psutil
from Xlib import X, display
from Xlib.error import XError
from Xlib.ext import screensaver

from .config import friendly_app_name, is_browser_app, normalize_app_name


@dataclass
class WindowSnapshot:
    win_id: int
    app_name: str
    app_display: str
    window_title: str
    pid: int | None
    is_browser: bool


@dataclass
class SystemActivitySnapshot:
    timestamp: float
    idle_seconds: float
    active_window: WindowSnapshot | None
    open_apps: dict[str, tuple[str, int]]  # app_name -> (app_display, window_count)
    is_locked: bool = False


def detect_session_type() -> str:
    """Detect display session type ('wayland' or 'x11') from environment."""
    stype = os.environ.get("XDG_SESSION_TYPE", "").strip().lower()
    if stype in ("wayland", "x11"):
        return stype
    if os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY"):
        return "wayland"
    return "x11"


def _run_probe(cmd: list[str], timeout: float = 0.6) -> str | None:
    """Run a quick external desktop probe command without raising on failure."""
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return None


def check_screen_locked() -> bool:
    """Return True if the desktop session is locked via logind LockedHint or xdg-screensaver."""
    if shutil.which("loginctl"):
        sess_id = os.environ.get("XDG_SESSION_ID", "").strip() or "auto"
        out = _run_probe(["loginctl", "show-session", sess_id, "-p", "LockedHint", "--value"])
        if out is not None:
            return out.strip().lower() == "yes"
    if shutil.which("xdg-screensaver"):
        out = _run_probe(["xdg-screensaver", "status"])
        if out is not None:
            return out.strip().lower() == "enabled"
    return False


class X11Tracker:
    """Queries X11 (and Wayland compositors with XWayland fallback) for active windows, idle, and lock state."""

    def __init__(self, lock_check_interval: float = 5.0) -> None:
        self._display: display.Display | None = None
        self._root = None
        self._has_screensaver = False
        self._atoms: dict[str, int] = {}
        self._pid_name_cache: dict[int, str] = {}
        self.session_type = detect_session_type()
        self.desktop_env = os.environ.get("XDG_CURRENT_DESKTOP", "").strip().lower()
        self._lock_check_interval = lock_check_interval
        self._last_lock_check_ts: float = -1e9
        self._cached_locked: bool = False

    def _ensure_display(self) -> bool:
        if self._display is not None:
            return True
        try:
            d = display.Display()
            self._display = d
            self._root = d.screen().root
            self._has_screensaver = bool(d.has_extension("MIT-SCREEN-SAVER"))
            for name in (
                "_NET_ACTIVE_WINDOW",
                "_NET_CLIENT_LIST",
                "_NET_WM_NAME",
                "_NET_WM_PID",
                "UTF8_STRING",
                "_NET_WM_WINDOW_TYPE",
                "_NET_WM_WINDOW_TYPE_NORMAL",
                "_NET_WM_WINDOW_TYPE_DIALOG",
                "_NET_WM_WINDOW_TYPE_DESKTOP",
                "_NET_WM_WINDOW_TYPE_DOCK",
            ):
                self._atoms[name] = d.intern_atom(name)
            return True
        except Exception:
            self._display = None
            self._root = None
            return False

    def close(self) -> None:
        if self._display is not None:
            try:
                self._display.close()
            except Exception:
                pass
            self._display = None
            self._root = None

    def _get_proc_name(self, pid: int | None) -> str | None:
        if not pid or pid <= 0:
            return None
        cached = self._pid_name_cache.get(pid)
        if cached is not None:
            return cached
        try:
            name = psutil.Process(pid).name()
            if len(self._pid_name_cache) > 512:
                self._pid_name_cache.clear()
            self._pid_name_cache[pid] = name
            return name
        except Exception:
            return None

    def _read_window_title(self, win) -> str:
        assert self._display is not None
        try:
            prop = win.get_full_property(self._atoms["_NET_WM_NAME"], self._atoms["UTF8_STRING"])
            if prop and prop.value:
                val = prop.value
                if isinstance(val, bytes):
                    return val.decode("utf-8", errors="replace").strip()
                return str(val).strip()
        except Exception:
            pass
        try:
            name = win.get_wm_name()
            if isinstance(name, bytes):
                return name.decode("utf-8", errors="replace").strip()
            if name:
                return str(name).strip()
        except Exception:
            pass
        return ""

    def _read_window_pid(self, win) -> int | None:
        try:
            prop = win.get_full_property(self._atoms["_NET_WM_PID"], X.AnyPropertyType)
            if prop and prop.value:
                return int(prop.value[0])
        except Exception:
            pass
        return None

    def _read_wm_class(self, win) -> str | None:
        try:
            cls = win.get_wm_class()
            if cls and len(cls) >= 2:
                return str(cls[1] or cls[0])
            if cls:
                return str(cls[0])
        except Exception:
            pass
        return None

    def _is_desktop_or_dock(self, win) -> bool:
        try:
            prop = win.get_full_property(self._atoms["_NET_WM_WINDOW_TYPE"], X.AnyPropertyType)
            if prop and prop.value:
                desktop = self._atoms["_NET_WM_WINDOW_TYPE_DESKTOP"]
                dock = self._atoms["_NET_WM_WINDOW_TYPE_DOCK"]
                if any(a in (desktop, dock) for a in prop.value):
                    return True
        except Exception:
            pass
        return False

    def _inspect_window(self, win_id: int) -> WindowSnapshot | None:
        if not self._display or win_id <= 0:
            return None
        try:
            win = self._display.create_resource_object("window", win_id)
            if self._is_desktop_or_dock(win):
                return None
            wm_class = self._read_wm_class(win)
            pid = self._read_window_pid(win)
            proc_name = self._get_proc_name(pid)
            title = self._read_window_title(win)
            app_name = normalize_app_name(wm_class, proc_name)
            if app_name in ("cinnamon", "gnome-shell", "xfdesktop", "desktop_window", "unknown"):
                if not title:
                    return None
            app_display = friendly_app_name(app_name)
            is_browser = is_browser_app(app_name)
            return WindowSnapshot(
                win_id=win_id,
                app_name=app_name,
                app_display=app_display,
                window_title=title or app_display,
                pid=pid,
                is_browser=is_browser,
            )
        except XError:
            return None
        except Exception:
            return None

    def is_screen_locked(self, now_ts: float) -> bool:
        """Throttled screen-lock check to avoid spawning probes every poll tick."""
        if (now_ts - self._last_lock_check_ts) >= self._lock_check_interval:
            self._last_lock_check_ts = now_ts
            self._cached_locked = check_screen_locked()
        return self._cached_locked

    def _wayland_idle_seconds(self) -> float | None:
        """Probe GNOME Mutter IdleMonitor or KDE ScreenSaver on Wayland."""
        if "gnome" in self.desktop_env and shutil.which("gdbus"):
            out = _run_probe([
                "gdbus", "call", "--session",
                "--dest", "org.gnome.Mutter.IdleMonitor",
                "--object-path", "/org/gnome/Mutter/IdleMonitor/Core",
                "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime",
            ])
            if out:
                m = re.search(r"(\d+)", out)
                if m:
                    return max(0.0, int(m.group(1)) / 1000.0)
        if "kde" in self.desktop_env and shutil.which("gdbus"):
            out = _run_probe([
                "gdbus", "call", "--session",
                "--dest", "org.freedesktop.ScreenSaver",
                "--object-path", "/ScreenSaver",
                "--method", "org.freedesktop.ScreenSaver.GetSessionIdleTime",
            ])
            if out:
                m = re.search(r"(\d+)", out)
                if m:
                    return max(0.0, float(m.group(1)))
        return None

    def _poll_sway(self, now_ts: float, include_open_windows: bool, is_locked: bool) -> SystemActivitySnapshot | None:
        """Probe Sway/i3 IPC tree via swaymsg on Wayland."""
        if not os.environ.get("SWAYSOCK") or not shutil.which("swaymsg"):
            return None
        raw = _run_probe(["swaymsg", "-t", "get_tree"])
        if not raw:
            return None
        try:
            tree = json.loads(raw)
        except Exception:
            return None

        active_snap: WindowSnapshot | None = None
        open_apps: dict[str, tuple[str, int]] = {}

        def walk(node: dict) -> None:
            nonlocal active_snap
            nodes = node.get("nodes", []) + node.get("floating_nodes", [])
            if not nodes and node.get("pid"):
                raw_cls = node.get("app_id") or (node.get("window_properties") or {}).get("class")
                pid = int(node["pid"]) if node.get("pid") else None
                proc_name = self._get_proc_name(pid)
                app_name = normalize_app_name(raw_cls, proc_name)
                app_display = friendly_app_name(app_name)
                title = str(node.get("name") or app_display)
                snap = WindowSnapshot(
                    win_id=int(node.get("id") or 0),
                    app_name=app_name,
                    app_display=app_display,
                    window_title=title,
                    pid=pid,
                    is_browser=is_browser_app(app_name),
                )
                if node.get("focused"):
                    active_snap = snap
                if include_open_windows:
                    prev = open_apps.get(app_name)
                    open_apps[app_name] = (app_display, 1) if prev is None else (prev[0], prev[1] + 1)
            for child in nodes:
                walk(child)

        walk(tree)
        idle_sec = self._wayland_idle_seconds()
        if idle_sec is None:
            idle_sec = self.get_idle_seconds()
        return SystemActivitySnapshot(
            timestamp=now_ts,
            idle_seconds=idle_sec,
            active_window=active_snap,
            open_apps=open_apps,
            is_locked=is_locked,
        )

    def get_idle_seconds(self) -> float:
        if self.session_type == "wayland":
            wl_idle = self._wayland_idle_seconds()
            if wl_idle is not None:
                return wl_idle
        if not self._ensure_display() or not self._has_screensaver:
            return 0.0
        try:
            info = screensaver.query_info(self._root)
            return max(0.0, float(info.idle) / 1000.0)
        except Exception:
            return 0.0

    def poll(self, now_ts: float, include_open_windows: bool = True) -> SystemActivitySnapshot:
        is_locked = self.is_screen_locked(now_ts)
        if self.session_type == "wayland":
            sway_snap = self._poll_sway(now_ts, include_open_windows, is_locked)
            if sway_snap is not None:
                return sway_snap

        if not self._ensure_display():
            wl_idle = self._wayland_idle_seconds() if self.session_type == "wayland" else None
            return SystemActivitySnapshot(
                timestamp=now_ts,
                idle_seconds=wl_idle or 0.0,
                active_window=None,
                open_apps={},
                is_locked=is_locked,
            )

        try:
            idle_sec = self.get_idle_seconds()
            active_snap: WindowSnapshot | None = None
            prop_aw = self._root.get_full_property(
                self._atoms["_NET_ACTIVE_WINDOW"], X.AnyPropertyType
            )
            if prop_aw and prop_aw.value and int(prop_aw.value[0]) > 0:
                active_snap = self._inspect_window(int(prop_aw.value[0]))

            open_apps: dict[str, tuple[str, int]] = {}
            if include_open_windows:
                prop_cl = self._root.get_full_property(
                    self._atoms["_NET_CLIENT_LIST"], X.AnyPropertyType
                )
                if prop_cl and prop_cl.value:
                    for wid in prop_cl.value:
                        snap = self._inspect_window(int(wid))
                        if not snap:
                            continue
                        prev = open_apps.get(snap.app_name)
                        if prev is None:
                            open_apps[snap.app_name] = (snap.app_display, 1)
                        else:
                            open_apps[snap.app_name] = (prev[0], prev[1] + 1)

            return SystemActivitySnapshot(
                timestamp=now_ts,
                idle_seconds=idle_sec,
                active_window=active_snap,
                open_apps=open_apps,
                is_locked=is_locked,
            )
        except Exception:
            self.close()
            return SystemActivitySnapshot(
                timestamp=now_ts,
                idle_seconds=0.0,
                active_window=None,
                open_apps={},
                is_locked=is_locked,
            )
