"""Pure ctypes libmpv2 embedded video player (X11 wid embedding, zero localhost)."""

from __future__ import annotations

import ctypes
import ctypes.util
import json
import locale
import shutil
import subprocess
from typing import Any

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QWidget


class MpvError(RuntimeError):
    """Raised when libmpv cannot be loaded or reports an error."""


def _load_libmpv() -> ctypes.CDLL | None:
    for candidate in ("libmpv.so.2", ctypes.util.find_library("mpv"), "libmpv.so"):
        if not candidate:
            continue
        try:
            lib = ctypes.CDLL(candidate)
            break
        except OSError:
            continue
    else:
        return None

    lib.mpv_create.restype = ctypes.c_void_p
    lib.mpv_create.argtypes = []

    lib.mpv_initialize.restype = ctypes.c_int
    lib.mpv_initialize.argtypes = [ctypes.c_void_p]

    lib.mpv_terminate_destroy.restype = None
    lib.mpv_terminate_destroy.argtypes = [ctypes.c_void_p]

    lib.mpv_set_option_string.restype = ctypes.c_int
    lib.mpv_set_option_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]

    lib.mpv_set_property_string.restype = ctypes.c_int
    lib.mpv_set_property_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]

    lib.mpv_get_property_string.restype = ctypes.c_void_p
    lib.mpv_get_property_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p]

    lib.mpv_free.restype = None
    lib.mpv_free.argtypes = [ctypes.c_void_p]

    lib.mpv_command.restype = ctypes.c_int
    lib.mpv_command.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)]

    return lib


def is_libmpv_available() -> bool:
    return _load_libmpv() is not None


class EmbeddedMpvWidget(QWidget):
    """Native video surface embedding libmpv directly inside an X11 Qt widget."""

    state_changed = pyqtSignal(dict)
    playback_ended = pyqtSignal()
    error_occurred = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setStyleSheet("background-color: #000000;")

        self._lib: ctypes.CDLL | None = None
        self._ctx: ctypes.c_void_p | None = None
        self._init_error: str = ""
        self._current_source: str = ""
        self._was_eof: bool = False
        self._last_duration: float = 0.0
        self._last_pos: float = 0.0

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(250)
        self._poll_timer.timeout.connect(self._poll_state)

    @property
    def available(self) -> bool:
        return self._ctx is not None

    @property
    def init_error(self) -> str:
        return self._init_error

    @property
    def last_position(self) -> float:
        return self._last_pos

    @property
    def last_duration(self) -> float:
        return self._last_duration

    def ensure_initialized(self) -> bool:
        if self._ctx is not None:
            return True
        try:
            locale.setlocale(locale.LC_NUMERIC, "C")
        except locale.Error:
            pass

        lib = _load_libmpv()
        if lib is None:
            self._init_error = "libmpv2 is not installed. Install with: sudo apt install libmpv2"
            return False

        ctx = lib.mpv_create()
        if not ctx:
            self._init_error = "Failed to create libmpv instance."
            return False

        self._lib = lib
        self._ctx = ctx

        # Must obtain native window handle before binding wid
        wid = str(int(self.winId()))
        options = {
            "wid": wid,
            "vo": "gpu,x11",
            "hwdec": "auto-safe",
            "keep-open": "yes",
            "idle": "yes",
            "osc": "no",
            "osd-level": "1",
            "input-default-bindings": "no",
            "input-vo-keyboard": "no",
            "ytdl": "yes",
            "ytdl-format": "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
            "audio-display": "no",
            "sub-auto": "fuzzy",
            "sub-font-size": "40",
            "sub-color": "#F8FAFC",
            "sub-border-color": "#000000",
            "sub-border-size": "2",
            "volume": "85",
            "volume-max": "150",
            "msg-level": "all=warn",
        }
        for key, val in options.items():
            lib.mpv_set_option_string(ctx, key.encode("utf-8"), str(val).encode("utf-8"))

        rc = lib.mpv_initialize(ctx)
        if rc < 0:
            lib.mpv_terminate_destroy(ctx)
            self._ctx = None
            self._init_error = f"mpv_initialize failed with error code {rc}"
            return False

        self._init_error = ""
        return True

    def _cmd(self, *args: str) -> int:
        if not self._lib or not self._ctx:
            return -1
        encoded = [a.encode("utf-8") for a in args]
        arr_type = ctypes.c_char_p * (len(encoded) + 1)
        arr = arr_type(*encoded, None)
        return int(self._lib.mpv_command(self._ctx, arr))

    def _get_prop(self, name: str) -> str | None:
        if not self._lib or not self._ctx:
            return None
        ptr = self._lib.mpv_get_property_string(self._ctx, name.encode("utf-8"))
        if not ptr:
            return None
        try:
            return ctypes.string_at(ptr).decode("utf-8", errors="replace")
        finally:
            self._lib.mpv_free(ptr)

    def _set_prop(self, name: str, value: str) -> int:
        if not self._lib or not self._ctx:
            return -1
        return int(
            self._lib.mpv_set_property_string(
                self._ctx, name.encode("utf-8"), str(value).encode("utf-8")
            )
        )

    def load(
        self,
        source: str,
        *,
        start_sec: float = 0.0,
        subtitle_path: str = "",
        title: str = "",
    ) -> bool:
        if not self.ensure_initialized():
            self.error_occurred.emit(self._init_error or "Embedded player unavailable.")
            return False

        self._current_source = source
        self._was_eof = False
        self._last_pos = max(0.0, start_sec)
        self._last_duration = 0.0

        # Ensure mpv starts fresh with optional start offset & title
        self._set_prop("start", f"{start_sec:.2f}" if start_sec >= 5.0 else "none")
        if title:
            self._set_prop("force-media-title", title)
        self._set_prop("pause", "no")

        rc = self._cmd("loadfile", source, "replace")
        if rc < 0:
            self.error_occurred.emit(f"Could not open media source (mpv error {rc}).")
            return False

        if subtitle_path:
            QTimer.singleShot(800, lambda s=subtitle_path: self.add_subtitle(s))

        self._poll_timer.start()
        return True

    def stop(self) -> None:
        self._poll_timer.stop()
        if self._ctx:
            self._cmd("stop")
        self._current_source = ""
        self._was_eof = False

    def toggle_pause(self) -> None:
        self._cmd("cycle", "pause")
        self._poll_state()

    def set_paused(self, paused: bool) -> None:
        self._set_prop("pause", "yes" if paused else "no")
        self._poll_state()

    def seek_relative(self, seconds: float) -> None:
        self._cmd("seek", f"{seconds:.2f}", "relative")
        self._poll_state()

    def seek_absolute(self, seconds: float) -> None:
        self._cmd("seek", f"{max(0.0, seconds):.2f}", "absolute")
        self._poll_state()

    def set_volume(self, value: int) -> None:
        self._set_prop("volume", str(max(0, min(150, int(value)))))

    def toggle_mute(self) -> None:
        self._cmd("cycle", "mute")
        self._poll_state()

    def set_speed(self, speed: float) -> None:
        self._set_prop("speed", f"{speed:.2f}")

    def add_subtitle(self, path_or_url: str) -> None:
        if path_or_url and self._ctx:
            self._cmd("sub-add", path_or_url, "select")

    def set_subtitle_track(self, track_id: str) -> None:
        self._set_prop("sid", str(track_id))

    def set_audio_track(self, track_id: str) -> None:
        self._set_prop("aid", str(track_id))

    def get_tracks(self) -> dict[str, list[dict[str, Any]]]:
        raw = self._get_prop("track-list")
        if not raw:
            return {"audio": [], "sub": []}
        try:
            tracks = json.loads(raw)
        except json.JSONDecodeError:
            return {"audio": [], "sub": []}
        audio: list[dict[str, Any]] = []
        subs: list[dict[str, Any]] = []
        for t in tracks:
            tt = t.get("type")
            entry = {
                "id": str(t.get("id", "")),
                "lang": t.get("lang") or "",
                "title": t.get("title") or "",
                "selected": bool(t.get("selected")),
            }
            if tt == "audio":
                audio.append(entry)
            elif tt == "sub":
                subs.append(entry)
        return {"audio": audio, "sub": subs}

    def show_osd(self, text: str, duration_ms: int = 1800) -> None:
        if self._ctx:
            self._cmd("show-text", text, str(duration_ms))

    def _poll_state(self) -> None:
        if not self._ctx:
            return
        pos_s = self._get_prop("time-pos")
        dur_s = self._get_prop("duration")
        pause_s = self._get_prop("pause")
        mute_s = self._get_prop("mute")
        vol_s = self._get_prop("volume")
        eof_s = self._get_prop("eof-reached")
        buffering_s = self._get_prop("paused-for-cache")
        idle_s = self._get_prop("idle-active")

        pos = float(pos_s) if pos_s not in (None, "") else self._last_pos
        dur = float(dur_s) if dur_s not in (None, "") else self._last_duration
        self._last_pos = pos
        self._last_duration = dur

        eof = eof_s == "yes"
        state = {
            "position": pos,
            "duration": dur,
            "paused": pause_s == "yes",
            "muted": mute_s == "yes",
            "volume": int(float(vol_s)) if vol_s not in (None, "") else 85,
            "buffering": buffering_s == "yes",
            "eof": eof,
            "idle": idle_s == "yes",
        }
        self.state_changed.emit(state)
        if eof and not self._was_eof:
            self._was_eof = True
            self.playback_ended.emit()
        elif not eof:
            self._was_eof = False

    def shutdown(self) -> None:
        self._poll_timer.stop()
        if self._lib and self._ctx:
            try:
                self._lib.mpv_terminate_destroy(self._ctx)
            except Exception:
                pass
            self._ctx = None

    def closeEvent(self, event) -> None:  # noqa: N802
        self.shutdown()
        super().closeEvent(event)


def open_in_external_player(source: str, title: str = "", subtitle_path: str = "") -> bool:
    """Fallback launcher for mpv/celluloid/vlc if requested or libmpv is absent."""
    for player in ("mpv", "celluloid", "vlc"):
        exe = shutil.which(player)
        if not exe:
            continue
        cmd = [exe]
        if player == "mpv":
            if title:
                cmd.append(f"--force-media-title={title}")
            if subtitle_path:
                cmd.append(f"--sub-file={subtitle_path}")
        elif player == "vlc" and subtitle_path:
            cmd.append(f"--sub-file={subtitle_path}")
        cmd.append(source)
        subprocess.Popen(cmd, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    return False
