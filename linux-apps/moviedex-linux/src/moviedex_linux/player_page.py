"""Full-window native embedded libmpv2 player page (no localhost server, no browser)."""

from __future__ import annotations

import time
from typing import Any

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .db import Database
from .mpv_player import EmbeddedMpvWidget, open_in_external_player
from .theme import PALETTE


def fmt_time(seconds: float) -> str:
    sec = max(0, int(seconds))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


class TrackDialog(QDialog):
    """Audio & subtitle track selector dialog for the embedded player."""

    def __init__(self, tracks: dict[str, list[dict[str, Any]]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tracks & Subtitles")
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.audio_combo = QComboBox()
        self.audio_combo.addItem("Default", "auto")
        for t in tracks.get("audio", []):
            label = f"#{t['id']} — {t['lang'] or 'und'} {t['title']}".strip()
            self.audio_combo.addItem(label, t["id"])
            if t["selected"]:
                self.audio_combo.setCurrentIndex(self.audio_combo.count() - 1)
        form.addRow("Audio Track:", self.audio_combo)

        self.sub_combo = QComboBox()
        self.sub_combo.addItem("Off", "no")
        for t in tracks.get("sub", []):
            label = f"#{t['id']} — {t['lang'] or 'und'} {t['title']}".strip()
            self.sub_combo.addItem(label, t["id"])
            if t["selected"]:
                self.sub_combo.setCurrentIndex(self.sub_combo.count() - 1)
        form.addRow("Subtitle Track:", self.sub_combo)

        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class PlayerPage(QWidget):
    """Dedicated native player view with TokyoNight controls and resume-position persistence."""

    back_requested = pyqtSignal()
    fullscreen_toggled = pyqtSignal(bool)

    def __init__(self, db: Database, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.db = db
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._meta: dict[str, Any] = {}
        self._seeking = False
        self._last_save_ts = 0.0
        self._is_fullscreen = False
        self._duration = 0.0

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Top header overlay bar
        self.top_bar = QFrame()
        self.top_bar.setStyleSheet(
            f"background-color: {PALETTE['bg_sidebar']}; border-bottom: 1px solid {PALETTE['border_card']};"
        )
        top_row = QHBoxLayout(self.top_bar)
        top_row.setContentsMargins(14, 10, 14, 10)
        top_row.setSpacing(12)

        back_btn = QPushButton("←  Back")
        back_btn.clicked.connect(self._on_back)
        top_row.addWidget(back_btn)

        self.title_lbl = QLabel("Nothing playing")
        self.title_lbl.setStyleSheet(f"color: {PALETTE['text_heading']}; font-size: 16px; font-weight: 700;")
        top_row.addWidget(self.title_lbl, 1)

        self.status_badge = QLabel("READY")
        self.status_badge.setObjectName("BadgeInfo")
        top_row.addWidget(self.status_badge)

        sub_btn = QPushButton("Load Subtitle…")
        sub_btn.clicked.connect(self._load_subtitle_dialog)
        top_row.addWidget(sub_btn)

        track_btn = QPushButton("Tracks")
        track_btn.clicked.connect(self._open_tracks_dialog)
        top_row.addWidget(track_btn)

        ext_btn = QPushButton("External Player")
        ext_btn.setToolTip("Open current media in system mpv / celluloid / vlc")
        ext_btn.clicked.connect(self._open_external)
        top_row.addWidget(ext_btn)

        self.fs_btn = QPushButton("⛶")
        self.fs_btn.setFixedWidth(38)
        self.fs_btn.setToolTip("Toggle Fullscreen (F)")
        self.fs_btn.clicked.connect(self.toggle_fullscreen)
        top_row.addWidget(self.fs_btn)
        root.addWidget(self.top_bar)

        # Native libmpv X11 canvas
        self.mpv = EmbeddedMpvWidget()
        self.mpv.state_changed.connect(self._on_state_changed)
        self.mpv.playback_ended.connect(self._on_ended)
        self.mpv.error_occurred.connect(self._on_error)
        root.addWidget(self.mpv, 1)

        # Bottom transport bar
        self.controls = QFrame()
        self.controls.setStyleSheet(
            f"background-color: {PALETTE['bg_sidebar']}; border-top: 1px solid {PALETTE['border_card']};"
        )
        ctrl_v = QVBoxLayout(self.controls)
        ctrl_v.setContentsMargins(16, 8, 16, 12)
        ctrl_v.setSpacing(6)

        seek_row = QHBoxLayout()
        self.pos_lbl = QLabel("00:00")
        self.pos_lbl.setStyleSheet(f"color: {PALETTE['text_muted']}; font-variant-numeric: tabular-nums;")
        self.pos_lbl.setMinimumWidth(52)
        seek_row.addWidget(self.pos_lbl)

        self.seek_slider = QSlider(Qt.Orientation.Horizontal)
        self.seek_slider.setRange(0, 1000)
        self.seek_slider.sliderPressed.connect(lambda: setattr(self, "_seeking", True))
        self.seek_slider.sliderReleased.connect(self._on_seek_release)
        seek_row.addWidget(self.seek_slider, 1)

        self.dur_lbl = QLabel("00:00")
        self.dur_lbl.setStyleSheet(f"color: {PALETTE['text_muted']}; font-variant-numeric: tabular-nums;")
        self.dur_lbl.setMinimumWidth(52)
        self.dur_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        seek_row.addWidget(self.dur_lbl)
        ctrl_v.addLayout(seek_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self.rew_btn = QPushButton("↺ 10s")
        self.rew_btn.clicked.connect(lambda: self.mpv.seek_relative(-10))
        btn_row.addWidget(self.rew_btn)

        self.play_btn = QPushButton("⏸  Pause")
        self.play_btn.setObjectName("PrimaryButton")
        self.play_btn.setMinimumWidth(112)
        self.play_btn.clicked.connect(self.mpv.toggle_pause)
        btn_row.addWidget(self.play_btn)

        self.fwd_btn = QPushButton("15s ↻")
        self.fwd_btn.clicked.connect(lambda: self.mpv.seek_relative(15))
        btn_row.addWidget(self.fwd_btn)

        btn_row.addSpacing(12)
        self.mute_btn = QPushButton("🔊")
        self.mute_btn.setFixedWidth(40)
        self.mute_btn.clicked.connect(self.mpv.toggle_mute)
        btn_row.addWidget(self.mute_btn)

        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 150)
        self.vol_slider.setValue(85)
        self.vol_slider.setFixedWidth(120)
        self.vol_slider.valueChanged.connect(self.mpv.set_volume)
        btn_row.addWidget(self.vol_slider)

        btn_row.addStretch()

        speed_lbl = QLabel("Speed:")
        speed_lbl.setObjectName("MutedText")
        btn_row.addWidget(speed_lbl)
        self.speed_combo = QComboBox()
        for sp in ("0.5x", "0.75x", "1.0x", "1.25x", "1.5x", "2.0x"):
            self.speed_combo.addItem(sp, float(sp[:-1]))
        self.speed_combo.setCurrentIndex(2)
        self.speed_combo.currentIndexChanged.connect(
            lambda: self.mpv.set_speed(float(self.speed_combo.currentData()))
        )
        btn_row.addWidget(self.speed_combo)

        hint_lbl = QLabel("Space: Play/Pause · ←/→: Seek · M: Mute · F: Fullscreen")
        hint_lbl.setObjectName("MutedText")
        btn_row.addWidget(hint_lbl)
        ctrl_v.addLayout(btn_row)
        root.addWidget(self.controls)

    def play_media(
        self,
        *,
        source: str,
        title: str,
        media_type: str = "file",
        tmdb_id: int | None = None,
        season: int | None = None,
        episode: int | None = None,
        poster_url: str = "",
        subtitle_path: str = "",
        item_key: str = "",
        force_restart: bool = False,
    ) -> None:
        key = item_key or f"{media_type}:{source}"
        resume = 0.0 if force_restart else self.db.get_resume_position(key)
        self._meta = {
            "item_key": key,
            "source": source,
            "title": title,
            "media_type": media_type,
            "tmdb_id": tmdb_id,
            "season": season,
            "episode": episode,
            "poster_url": poster_url,
            "subtitle_path": subtitle_path,
        }
        self.title_lbl.setText(title)
        self.status_badge.setObjectName("BadgeInfo")
        self.status_badge.setText("LOADING")
        self.status_badge.style().unpolish(self.status_badge)
        self.status_badge.style().polish(self.status_badge)
        self.seek_slider.setValue(0)
        self.pos_lbl.setText(fmt_time(resume))
        self.dur_lbl.setText("--:--")
        self._duration = 0.0
        self.setFocus()

        # Delay slightly so the widget is mapped on X11 before attaching mpv wid
        QTimer.singleShot(
            60,
            lambda: self.mpv.load(
                source,
                start_sec=resume,
                subtitle_path=subtitle_path,
                title=title,
            ),
        )
        if resume >= 5.0:
            QTimer.singleShot(900, lambda: self.mpv.show_osd(f"Resumed at {fmt_time(resume)}"))

    def _on_state_changed(self, state: dict[str, Any]) -> None:
        pos = float(state.get("position", 0.0))
        dur = float(state.get("duration", 0.0))
        paused = bool(state.get("paused"))
        muted = bool(state.get("muted"))
        buffering = bool(state.get("buffering"))

        self._duration = dur
        self.pos_lbl.setText(fmt_time(pos))
        self.dur_lbl.setText(fmt_time(dur) if dur > 0 else "--:--")
        if not self._seeking and dur > 0:
            self.seek_slider.setValue(int(max(0, min(1000, (pos / dur) * 1000))))

        self.play_btn.setText("▶  Play" if paused else "⏸  Pause")
        self.mute_btn.setText("🔇" if muted else "🔊")

        if buffering:
            self._set_badge("BUFFERING", "BadgeWarn")
        elif paused:
            self._set_badge("PAUSED", "BadgeWarn")
        elif dur > 0 or pos > 0:
            self._set_badge("PLAYING (LIBMPV)", "BadgeOk")

        # Persist resume position every 5 seconds
        now = time.time()
        if self._meta and pos >= 3.0 and now - self._last_save_ts >= 5.0:
            self._save_progress(pos, dur)
            self._last_save_ts = now

    def _set_badge(self, text: str, obj_name: str) -> None:
        if self.status_badge.text() == text and self.status_badge.objectName() == obj_name:
            return
        self.status_badge.setText(text)
        self.status_badge.setObjectName(obj_name)
        self.status_badge.style().unpolish(self.status_badge)
        self.status_badge.style().polish(self.status_badge)

    def _save_progress(self, pos: float, dur: float) -> None:
        if not self._meta:
            return
        self.db.save_progress(
            item_key=self._meta["item_key"],
            title=self._meta["title"],
            media_type=self._meta["media_type"],
            source_uri=self._meta["source"],
            position_sec=pos,
            duration_sec=dur,
            tmdb_id=self._meta.get("tmdb_id"),
            season=self._meta.get("season"),
            episode=self._meta.get("episode"),
            poster_url=self._meta.get("poster_url", ""),
        )

    def _on_seek_release(self) -> None:
        self._seeking = False
        if self._duration > 0:
            target = (self.seek_slider.value() / 1000.0) * self._duration
            self.mpv.seek_absolute(target)

    def _on_ended(self) -> None:
        self._set_badge("FINISHED", "BadgeInfo")
        if self._meta:
            self._save_progress(self._duration, self._duration)

    def _on_error(self, msg: str) -> None:
        self._set_badge("ERROR", "BadgeError")
        QMessageBox.warning(
            self,
            "Playback Error",
            f"{msg}\n\nYou can also try the 'External Player' button.",
        )

    def _load_subtitle_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Subtitle File",
            "",
            "Subtitles (*.srt *.vtt *.ass *.ssa *.sub);;All Files (*)",
        )
        if path:
            self.mpv.add_subtitle(path)
            self.mpv.show_osd("Subtitle loaded")

    def _open_tracks_dialog(self) -> None:
        tracks = self.mpv.get_tracks()
        dlg = TrackDialog(tracks, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.mpv.set_audio_track(str(dlg.audio_combo.currentData()))
            self.mpv.set_subtitle_track(str(dlg.sub_combo.currentData()))

    def _open_external(self) -> None:
        src = self._meta.get("source", "")
        if not src:
            return
        self.mpv.set_paused(True)
        ok = open_in_external_player(
            src,
            title=self._meta.get("title", ""),
            subtitle_path=self._meta.get("subtitle_path", ""),
        )
        if not ok:
            QMessageBox.information(self, "External Player", "No external player (mpv, celluloid, vlc) found on PATH.")

    def stop_and_save(self) -> None:
        if self._meta and self.mpv.last_position >= 2.0:
            self._save_progress(self.mpv.last_position, self.mpv.last_duration)
        self.mpv.stop()

    def _on_back(self) -> None:
        self.stop_and_save()
        if self._is_fullscreen:
            self._is_fullscreen = False
            self.fullscreen_toggled.emit(False)
        self.back_requested.emit()

    def toggle_fullscreen(self) -> None:
        self._is_fullscreen = not self._is_fullscreen
        self.fullscreen_toggled.emit(self._is_fullscreen)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        k = event.key()
        if k == Qt.Key.Key_Space:
            self.mpv.toggle_pause()
        elif k == Qt.Key.Key_Left:
            self.mpv.seek_relative(-10)
        elif k == Qt.Key.Key_Right:
            self.mpv.seek_relative(15)
        elif k == Qt.Key.Key_Up:
            self.vol_slider.setValue(min(150, self.vol_slider.value() + 5))
        elif k == Qt.Key.Key_Down:
            self.vol_slider.setValue(max(0, self.vol_slider.value() - 5))
        elif k == Qt.Key.Key_M:
            self.mpv.toggle_mute()
        elif k == Qt.Key.Key_F:
            self.toggle_fullscreen()
        elif k == Qt.Key.Key_Escape:
            if self._is_fullscreen:
                self.toggle_fullscreen()
            else:
                self._on_back()
        else:
            super().keyPressEvent(event)

    def shutdown(self) -> None:
        self.stop_and_save()
        self.mpv.shutdown()
