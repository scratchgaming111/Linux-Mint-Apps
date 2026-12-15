"""X11 global hotkey listener (Ins / Fn+Del) and Cinnamon/X11 window-stacking helpers for Age of History II."""
from __future__ import annotations

import ctypes
import ctypes.util
import subprocess
import threading
import time
from typing import Optional

from PyQt6.QtCore import QObject, pyqtSignal

XK_Insert = 0xFF63
XK_KP_Insert = 0xFF9E
XA_STRING = 31
XA_WINDOW = 33
AnyPropertyType = 0


def _is_aoh2_window_text(text: str) -> bool:
    low = text.lower()
    return (
        "age of civilizations" in low
        or "age of history" in low
        or "aoc2" in low
        or "aoc 2" in low
        or "steam_app_603850" in low
    )


class X11HotkeyListener(QObject):
    triggered = pyqtSignal()

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._stop = False
        self._thread: Optional[threading.Thread] = None
        self.only_when_game_or_menu = True
        self.menu_win_id: Optional[int] = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop = False
        self._thread = threading.Thread(target=self._run, name="AoH2-Ins-Hotkey", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop = True

    def _run(self) -> None:
        x11_path = ctypes.util.find_library("X11")
        if not x11_path:
            return
        x11 = ctypes.cdll.LoadLibrary(x11_path)
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x11.XKeysymToKeycode.restype = ctypes.c_ubyte
        x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_char * 32]
        x11.XInternAtom.restype = ctypes.c_ulong
        x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x11.XGetWindowProperty.restype = ctypes.c_int
        x11.XGetWindowProperty.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_long,
            ctypes.c_long,
            ctypes.c_int,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        x11.XFetchName.restype = ctypes.c_int
        x11.XFetchName.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_char_p)]
        x11.XFree.argtypes = [ctypes.c_void_p]
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]

        dpy = x11.XOpenDisplay(None)
        if not dpy:
            return
        try:
            root = x11.XDefaultRootWindow(dpy)
            net_active_atom = x11.XInternAtom(dpy, b"_NET_ACTIVE_WINDOW", 0)
            net_wm_name_atom = x11.XInternAtom(dpy, b"_NET_WM_NAME", 0)
            wm_class_atom = x11.XInternAtom(dpy, b"WM_CLASS", 0)
            utf8_atom = x11.XInternAtom(dpy, b"UTF8_STRING", 0)
            keycodes: list[int] = []
            for keysym in (XK_Insert, XK_KP_Insert):
                kc = int(x11.XKeysymToKeycode(dpy, keysym))
                if kc and kc not in keycodes:
                    keycodes.append(kc)
            if not keycodes:
                return
            key_checks = [(kc // 8, 1 << (kc % 8)) for kc in keycodes]
            keys = (ctypes.c_char * 32)()
            was_down = False

            def read_text_prop(win_id: int, prop_atom: int, req_type: int) -> str:
                actual_type = ctypes.c_ulong()
                actual_format = ctypes.c_int()
                nitems = ctypes.c_ulong()
                bytes_after = ctypes.c_ulong()
                prop = ctypes.c_void_p()
                rc = x11.XGetWindowProperty(
                    dpy,
                    win_id,
                    prop_atom,
                    0,
                    256,
                    0,
                    req_type,
                    ctypes.byref(actual_type),
                    ctypes.byref(actual_format),
                    ctypes.byref(nitems),
                    ctypes.byref(bytes_after),
                    ctypes.byref(prop),
                )
                val = ""
                if rc == 0 and prop.value and nitems.value > 0:
                    raw = ctypes.string_at(prop.value, nitems.value)
                    val = raw.replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
                if prop.value:
                    x11.XFree(prop)
                return val

            def get_active_window_info() -> tuple[int, str]:
                actual_type = ctypes.c_ulong()
                actual_format = ctypes.c_int()
                nitems = ctypes.c_ulong()
                bytes_after = ctypes.c_ulong()
                prop = ctypes.c_void_p()
                rc = x11.XGetWindowProperty(
                    dpy,
                    root,
                    net_active_atom,
                    0,
                    1,
                    0,
                    XA_WINDOW,
                    ctypes.byref(actual_type),
                    ctypes.byref(actual_format),
                    ctypes.byref(nitems),
                    ctypes.byref(bytes_after),
                    ctypes.byref(prop),
                )
                win_id = 0
                parts: list[str] = []
                if rc == 0 and prop.value and nitems.value >= 1:
                    win_id = ctypes.cast(prop.value, ctypes.POINTER(ctypes.c_ulong)).contents.value
                    x11.XFree(prop)
                    if win_id:
                        net_title = read_text_prop(win_id, net_wm_name_atom, utf8_atom)
                        if net_title:
                            parts.append(net_title)
                        name_ptr = ctypes.c_char_p()
                        if x11.XFetchName(dpy, win_id, ctypes.byref(name_ptr)) and name_ptr.value:
                            parts.append(name_ptr.value.decode("utf-8", errors="replace"))
                            x11.XFree(name_ptr)
                        wm_cls = read_text_prop(win_id, wm_class_atom, XA_STRING)
                        if wm_cls:
                            parts.append(wm_cls)
                elif prop.value:
                    x11.XFree(prop)
                return win_id, " ".join(parts)

            while not self._stop:
                x11.XQueryKeymap(dpy, keys)
                is_down = any(bool(keys[byte_idx][0] & bit_mask) for byte_idx, bit_mask in key_checks)
                if is_down and not was_down:
                    should_emit = True
                    if self.only_when_game_or_menu:
                        win_id, title = get_active_window_info()
                        tl = title.lower()
                        is_game = _is_aoh2_window_text(tl)
                        is_menu = (self.menu_win_id is not None and win_id == self.menu_win_id) or (
                            "aoh2 ai mod menu" in tl
                        )
                        should_emit = is_game or is_menu
                    if should_emit:
                        self.triggered.emit()
                was_down = is_down
                time.sleep(0.02)
        finally:
            x11.XCloseDisplay(dpy)


def find_aoh2_window_id() -> Optional[str]:
    """Return the X11 hex window ID for Age of History II if open."""
    try:
        out = subprocess.check_output(["wmctrl", "-lx"], text=True, timeout=1.0)
        for line in out.splitlines():
            if _is_aoh2_window_text(line):
                return line.split()[0]
    except Exception:
        pass
    return None


def ensure_aoh2_not_fullscreen() -> bool:
    """
    In Cinnamon (Muffin), an X11 window with _NET_WM_STATE_FULLSCREEN stays above
    _NET_WM_STATE_ABOVE overlays whenever clicked. Strip fullscreen and maximize
    it cleanly so the Mod Menu always remains on top while clicking the game.
    """
    wid = find_aoh2_window_id()
    if not wid:
        return False
    try:
        props = subprocess.check_output(["xprop", "-id", wid, "_NET_WM_STATE"], text=True, timeout=1.0)
        if "_NET_WM_STATE_FULLSCREEN" in props:
            subprocess.run(["wmctrl", "-i", "-r", wid, "-b", "remove,fullscreen"], capture_output=True, timeout=1.0)
            subprocess.run(
                ["wmctrl", "-i", "-r", wid, "-b", "add,maximized_vert,maximized_horz"],
                capture_output=True,
                timeout=1.0,
            )
            return True
    except Exception:
        pass
    return False


def set_window_always_on_top(win_id: int) -> None:
    """Ensure the Mod Menu X11 window has _NET_WM_STATE_ABOVE in Cinnamon."""
    wid = hex(win_id)
    try:
        subprocess.run(["wmctrl", "-i", "-r", wid, "-b", "add,above"], capture_output=True, timeout=1.0)
    except Exception:
        pass


def activate_window(win_id: int) -> None:
    """Bring the Mod Menu window above other windows and give it keyboard focus."""
    wid = hex(win_id)
    try:
        subprocess.run(["wmctrl", "-i", "-r", wid, "-b", "add,above"], capture_output=True, timeout=1.0)
        subprocess.run(["wmctrl", "-i", "-a", wid], capture_output=True, timeout=1.0)
    except Exception:
        pass


def focus_aoh2_window() -> None:
    """Return focus to the Age of History II window if running."""
    wid = find_aoh2_window_id()
    if wid:
        try:
            subprocess.run(["wmctrl", "-i", "-a", wid], capture_output=True, timeout=1.0)
            return
        except Exception:
            pass
    for title in ("Age of Civilizations II", "Age of History II"):
        try:
            res = subprocess.run(["wmctrl", "-a", title], capture_output=True, timeout=1.0)
            if res.returncode == 0:
                return
        except Exception:
            pass
