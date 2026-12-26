"""X11 global hotkey listener (Ins / Fn+Del + Ctrl+Shift+M + custom key) and window helpers for HOI4."""
from __future__ import annotations

import ctypes
import ctypes.util
import select
import subprocess
import threading
import time
from typing import Optional

from PyQt6.QtCore import QObject, pyqtSignal

XK_Insert = 0xFF63
XK_KP_Insert = 0xFF9E
XK_m = 0x006D
XK_M = 0x004D
XK_Control_L = 0xFFE3
XK_Control_R = 0xFFE4
XK_Shift_L = 0xFFE1
XK_Shift_R = 0xFFE2

XA_STRING = 31
XA_WINDOW = 33

XIAllMasterDevices = 1
XI_RawKeyPress = 13
XI_RawKeyRelease = 14
GenericEvent = 35

_MODIFIER_KEYSYMS = {
    0xFFE1, 0xFFE2, 0xFFE3, 0xFFE4, 0xFFE5, 0xFFE6,
    0xFFE7, 0xFFE8, 0xFFE9, 0xFFEA, 0xFFEB, 0xFFEC,
    0xFFED, 0xFFEE, 0xFF7F, 0xFE03,
}


class _XIEventMask(ctypes.Structure):
    _fields_ = [
        ("deviceid", ctypes.c_int),
        ("mask_len", ctypes.c_int),
        ("mask", ctypes.POINTER(ctypes.c_ubyte)),
    ]


class _XGenericEventCookie(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("extension", ctypes.c_int),
        ("evtype", ctypes.c_int),
        ("cookie", ctypes.c_uint),
        ("data", ctypes.c_void_p),
    ]


class _XEvent(ctypes.Union):
    _fields_ = [
        ("type", ctypes.c_int),
        ("xcookie", _XGenericEventCookie),
        ("pad", ctypes.c_long * 24),
    ]


class _XIRawEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("extension", ctypes.c_int),
        ("evtype", ctypes.c_int),
        ("time", ctypes.c_ulong),
        ("deviceid", ctypes.c_int),
        ("sourceid", ctypes.c_int),
        ("detail", ctypes.c_int),
    ]


_ERROR_HANDLER_TYPE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)


@_ERROR_HANDLER_TYPE
def _ignore_x11_error(_dpy: int, _err: int) -> int:
    return 0


def _is_hoi4_window_text(text: str) -> bool:
    low = text.lower()
    if "hoi4 ai mod menu" in low:
        return False
    return (
        "hearts of iron iv" in low
        or "hearts of iron" in low
        or "hoi4.hoi4" in low
        or "steam_app_394360" in low
    )


class X11HotkeyListener(QObject):
    triggered = pyqtSignal()
    key_captured = pyqtSignal(int, str)

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._stop = False
        self._thread: Optional[threading.Thread] = None
        self.only_when_game_or_menu = False
        self.menu_win_id: Optional[int] = None
        self.custom_keycode: int = 0
        self.capturing_next_key: bool = False

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop = False
        self._thread = threading.Thread(target=self._run, name="HOI4-Ins-Hotkey", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop = True

    def _run(self) -> None:
        x11_path = ctypes.util.find_library("X11")
        if not x11_path:
            return
        x11 = ctypes.cdll.LoadLibrary(x11_path)
        x11.XSetErrorHandler.restype = ctypes.c_void_p
        x11.XSetErrorHandler.argtypes = [_ERROR_HANDLER_TYPE]
        x11.XSetErrorHandler(_ignore_x11_error)

        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x11.XKeysymToKeycode.restype = ctypes.c_ubyte
        x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XkbKeycodeToKeysym.restype = ctypes.c_ulong
        x11.XkbKeycodeToKeysym.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_uint, ctypes.c_uint]
        x11.XKeysymToString.restype = ctypes.c_char_p
        x11.XKeysymToString.argtypes = [ctypes.c_ulong]
        x11.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_char * 32]
        x11.XInternAtom.restype = ctypes.c_ulong
        x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x11.XGetWindowProperty.restype = ctypes.c_int
        x11.XGetWindowProperty.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long,
            ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_void_p),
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

            insert_keycodes = {
                int(x11.XKeysymToKeycode(dpy, ks))
                for ks in (XK_Insert, XK_KP_Insert)
                if x11.XKeysymToKeycode(dpy, ks)
            }
            m_keycodes = {
                int(x11.XKeysymToKeycode(dpy, ks))
                for ks in (XK_m, XK_M)
                if x11.XKeysymToKeycode(dpy, ks)
            }
            ctrl_keycodes = {
                int(x11.XKeysymToKeycode(dpy, ks))
                for ks in (XK_Control_L, XK_Control_R)
                if x11.XKeysymToKeycode(dpy, ks)
            }
            shift_keycodes = {
                int(x11.XKeysymToKeycode(dpy, ks))
                for ks in (XK_Shift_L, XK_Shift_R)
                if x11.XKeysymToKeycode(dpy, ks)
            }

            keys = (ctypes.c_char * 32)()

            def is_kc_down(kc: int) -> bool:
                return bool(kc and (keys[kc // 8][0] & (1 << (kc % 8))))

            def is_ctrl_shift_m_down(pressed: set[int]) -> bool:
                return bool(
                    m_keycodes and ctrl_keycodes and shift_keycodes
                    and (pressed & m_keycodes)
                    and (pressed & ctrl_keycodes)
                    and (pressed & shift_keycodes)
                )

            def is_ctrl_shift_held_keymap() -> bool:
                if not ctrl_keycodes or not shift_keycodes:
                    return False
                x11.XQueryKeymap(dpy, keys)
                return bool(
                    any(is_kc_down(c) for c in ctrl_keycodes)
                    and any(is_kc_down(s) for s in shift_keycodes)
                )

            def read_text_prop(win_id: int, prop_atom: int, req_type: int) -> str:
                at = ctypes.c_ulong()
                af = ctypes.c_int()
                ni = ctypes.c_ulong()
                ba = ctypes.c_ulong()
                prop = ctypes.c_void_p()
                rc = x11.XGetWindowProperty(
                    dpy, win_id, prop_atom, 0, 256, 0, req_type,
                    ctypes.byref(at), ctypes.byref(af), ctypes.byref(ni),
                    ctypes.byref(ba), ctypes.byref(prop),
                )
                val = ""
                if rc == 0 and prop.value and ni.value > 0:
                    val = ctypes.string_at(prop.value, ni.value).replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
                if prop.value:
                    x11.XFree(prop)
                return val

            def get_active_window_info() -> tuple[int, str]:
                at = ctypes.c_ulong()
                af = ctypes.c_int()
                ni = ctypes.c_ulong()
                ba = ctypes.c_ulong()
                prop = ctypes.c_void_p()
                rc = x11.XGetWindowProperty(
                    dpy, root, net_active_atom, 0, 1, 0, XA_WINDOW,
                    ctypes.byref(at), ctypes.byref(af), ctypes.byref(ni),
                    ctypes.byref(ba), ctypes.byref(prop),
                )
                win_id = 0
                parts: list[str] = []
                if rc == 0 and prop.value and ni.value >= 1:
                    win_id = ctypes.cast(prop.value, ctypes.POINTER(ctypes.c_ulong)).contents.value
                    x11.XFree(prop)
                    if win_id:
                        t = read_text_prop(win_id, net_wm_name_atom, utf8_atom)
                        if t:
                            parts.append(t)
                        np = ctypes.c_char_p()
                        if x11.XFetchName(dpy, win_id, ctypes.byref(np)) and np.value:
                            parts.append(np.value.decode("utf-8", errors="replace"))
                            x11.XFree(np)
                        wc = read_text_prop(win_id, wm_class_atom, XA_STRING)
                        if wc:
                            parts.append(wc)
                elif prop.value:
                    x11.XFree(prop)
                return win_id, " ".join(parts)

            def should_emit_now() -> bool:
                if not self.only_when_game_or_menu:
                    return True
                win_id, title = get_active_window_info()
                tl = title.lower()
                is_game = _is_hoi4_window_text(tl)
                is_menu = (self.menu_win_id is not None and win_id == self.menu_win_id) or (
                    "hoi4 ai mod menu" in tl
                )
                return is_game or is_menu

            def describe_keycode(kc: int) -> tuple[int, str]:
                sym = int(x11.XkbKeycodeToKeysym(dpy, kc, 0, 0))
                nb = x11.XKeysymToString(sym) if sym else None
                return sym, (nb.decode("utf-8", errors="replace") if nb else f"Keycode_{kc}")

            xi_opcode = self._setup_xinput2(x11, dpy, root)
            if xi_opcode is not None:
                self._run_xinput2_loop(
                    x11, dpy, xi_opcode, insert_keycodes, m_keycodes,
                    is_ctrl_shift_m_down, is_ctrl_shift_held_keymap,
                    should_emit_now, describe_keycode,
                )
                return

            was_down = False
            while not self._stop:
                x11.XQueryKeymap(dpy, keys)
                target_codes = set(insert_keycodes)
                if self.custom_keycode:
                    target_codes.add(self.custom_keycode)
                ctrl_shift_m = (
                    any(is_kc_down(kc) for kc in m_keycodes)
                    and any(is_kc_down(kc) for kc in ctrl_keycodes)
                    and any(is_kc_down(kc) for kc in shift_keycodes)
                )
                is_down = any(is_kc_down(kc) for kc in target_codes) or ctrl_shift_m
                if is_down and not was_down and should_emit_now():
                    self.triggered.emit()
                was_down = is_down
                time.sleep(0.01)
        finally:
            x11.XCloseDisplay(dpy)

    def _setup_xinput2(self, x11, dpy: int, root: int) -> Optional[int]:
        xi_path = ctypes.util.find_library("Xi")
        if not xi_path:
            return None
        try:
            xi = ctypes.cdll.LoadLibrary(xi_path)
            x11.XQueryExtension.restype = ctypes.c_int
            x11.XQueryExtension.argtypes = [
                ctypes.c_void_p, ctypes.c_char_p,
                ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
            ]
            x11.XConnectionNumber.restype = ctypes.c_int
            x11.XConnectionNumber.argtypes = [ctypes.c_void_p]
            x11.XPending.restype = ctypes.c_int
            x11.XPending.argtypes = [ctypes.c_void_p]
            x11.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.POINTER(_XEvent)]
            x11.XGetEventData.restype = ctypes.c_int
            x11.XGetEventData.argtypes = [ctypes.c_void_p, ctypes.POINTER(_XGenericEventCookie)]
            x11.XFreeEventData.argtypes = [ctypes.c_void_p, ctypes.POINTER(_XGenericEventCookie)]
            x11.XFlush.argtypes = [ctypes.c_void_p]

            xi.XIQueryVersion.restype = ctypes.c_int
            xi.XIQueryVersion.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
            xi.XISelectEvents.restype = ctypes.c_int
            xi.XISelectEvents.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_XIEventMask), ctypes.c_int]

            opcode, ev_base, err_base = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
            if not x11.XQueryExtension(
                dpy, b"XInputExtension", ctypes.byref(opcode), ctypes.byref(ev_base), ctypes.byref(err_base)
            ):
                return None
            major, minor = ctypes.c_int(2), ctypes.c_int(0)
            if xi.XIQueryVersion(dpy, ctypes.byref(major), ctypes.byref(minor)) != 0 or major.value < 2:
                return None

            mask_arr = (ctypes.c_ubyte * 4)(0, 0, 0, 0)
            mask_arr[XI_RawKeyPress // 8] |= 1 << (XI_RawKeyPress % 8)
            mask_arr[XI_RawKeyRelease // 8] |= 1 << (XI_RawKeyRelease % 8)
            em = _XIEventMask(XIAllMasterDevices, 4, mask_arr)
            if xi.XISelectEvents(dpy, root, ctypes.byref(em), 1) != 0:
                return None
            x11.XFlush(dpy)
            return int(opcode.value)
        except Exception:
            return None

    def _run_xinput2_loop(
        self, x11, dpy: int, xi_opcode: int,
        insert_keycodes: set[int], m_keycodes: set[int],
        is_ctrl_shift_m_down, is_ctrl_shift_held_keymap,
        should_emit_now, describe_keycode,
    ) -> None:
        fd = x11.XConnectionNumber(dpy)
        ev = _XEvent()
        pressed: set[int] = set()
        while not self._stop:
            if not x11.XPending(dpy):
                readable, _, _ = select.select([fd], [], [], 0.1)
                if not readable:
                    continue
            while not self._stop and x11.XPending(dpy):
                x11.XNextEvent(dpy, ctypes.byref(ev))
                if ev.type != GenericEvent or ev.xcookie.extension != xi_opcode:
                    continue
                if not x11.XGetEventData(dpy, ctypes.byref(ev.xcookie)):
                    continue
                try:
                    evtype = ev.xcookie.evtype
                    if not ev.xcookie.data:
                        continue
                    raw = ctypes.cast(ev.xcookie.data, ctypes.POINTER(_XIRawEvent)).contents
                    kc = int(raw.detail)
                    if evtype == XI_RawKeyRelease:
                        pressed.discard(kc)
                        continue
                    if evtype != XI_RawKeyPress or kc in pressed:
                        continue
                    pressed.add(kc)

                    if self.capturing_next_key:
                        sym, name = describe_keycode(kc)
                        if sym not in _MODIFIER_KEYSYMS:
                            self.capturing_next_key = False
                            self.key_captured.emit(kc, name)
                        continue

                    matched = kc in insert_keycodes or (self.custom_keycode and kc == self.custom_keycode)
                    if not matched and kc in m_keycodes:
                        matched = is_ctrl_shift_m_down(pressed) or is_ctrl_shift_held_keymap()

                    if matched and should_emit_now():
                        self.triggered.emit()
                finally:
                    x11.XFreeEventData(dpy, ctypes.byref(ev.xcookie))


def find_hoi4_window_id() -> Optional[str]:
    try:
        out = subprocess.check_output(["wmctrl", "-lx"], text=True, timeout=1.0)
        for line in out.splitlines():
            if _is_hoi4_window_text(line):
                return line.split()[0]
    except Exception:
        pass
    return None


def ensure_hoi4_not_fullscreen() -> bool:
    wid = find_hoi4_window_id()
    if not wid:
        return False
    try:
        props = subprocess.check_output(["xprop", "-id", wid, "_NET_WM_STATE"], text=True, timeout=1.0)
        if "_NET_WM_STATE_FULLSCREEN" in props:
            subprocess.run(["wmctrl", "-i", "-r", wid, "-b", "remove,fullscreen"], capture_output=True, timeout=1.0)
            subprocess.run(
                ["wmctrl", "-i", "-r", wid, "-b", "add,maximized_vert,maximized_horz"],
                capture_output=True, timeout=1.0,
            )
            return True
    except Exception:
        pass
    return False


def is_window_active(win_id: int) -> bool:
    try:
        out = subprocess.check_output(["xprop", "-root", "_NET_ACTIVE_WINDOW"], text=True, timeout=0.6)
        if "#" in out:
            active_hex = out.rsplit("#", 1)[-1].strip().split()[0]
            return int(active_hex, 16) == win_id
    except Exception:
        pass
    return False


def activate_window(win_id: int) -> None:
    wid = hex(win_id)
    try:
        subprocess.run(["wmctrl", "-i", "-r", wid, "-b", "add,above"], capture_output=True, timeout=1.0)
        subprocess.run(["wmctrl", "-i", "-a", wid], capture_output=True, timeout=1.0)
    except Exception:
        pass


def focus_hoi4_window() -> None:
    wid = find_hoi4_window_id()
    if wid:
        try:
            subprocess.run(["wmctrl", "-i", "-a", wid], capture_output=True, timeout=1.0)
            return
        except Exception:
            pass
    try:
        subprocess.run(["wmctrl", "-a", "Hearts of Iron IV"], capture_output=True, timeout=1.0)
    except Exception:
        pass
