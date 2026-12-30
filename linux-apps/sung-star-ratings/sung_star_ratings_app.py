#!/usr/bin/env python3
"""Sung Star Ratings — PyQt6 dark-themed extension & CLI for Sung music player.

Modeled on brimell/spicetify-star-ratings and styled in TokyoNight-Sapphire.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import sung_ratings_core as core  # noqa: E402

SUNG_DISCORD_RPC_PATH = Path("/usr/lib/sung-next/sung_discord_rpc.py")
DISCORD_CONFIG_PATH = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "sung-next" / "discord.toml"
RELAY_SCRIPT = Path("/home/linux/Project/linux-apps/sung/bridge/sung_discord_relay.py")

DARK_QSS = """
QMainWindow, QWidget {
    background-color: #161822;
    color: #e2e8f0;
    font-family: "Inter", "Segoe UI", "Noto Sans", sans-serif;
    font-size: 13px;
}
QTabWidget::pane {
    border: 1px solid #2d3348;
    background-color: #161822;
    border-radius: 10px;
}
QTabBar::tab {
    background-color: #12141c;
    color: #94a3b8;
    padding: 8px 16px;
    margin-right: 4px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    border: 1px solid #2d3348;
    border-bottom: none;
}
QTabBar::tab:selected {
    background-color: #1e2230;
    color: #7dcfff;
    font-weight: 600;
}
QGroupBox, QFrame#card {
    background-color: #1e2230;
    border: 1px solid #2d3348;
    border-radius: 12px;
    padding: 12px;
    margin-top: 8px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 4px;
    color: #7dcfff;
    font-weight: 600;
}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListWidget, QTableWidget {
    background-color: #141722;
    color: #e2e8f0;
    border: 1px solid #333b54;
    border-radius: 8px;
    padding: 6px 8px;
}
QHeaderView::section {
    background-color: #12141c;
    color: #94a3b8;
    border: 1px solid #2d3348;
    padding: 5px;
}
QPushButton {
    background-color: #1e2230;
    color: #e2e8f0;
    border: 1px solid #333b54;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton:hover {
    border-color: #7dcfff;
    color: #f8fafc;
}
QPushButton#primary {
    background-color: #7aa2f7;
    color: #0b0d14;
    border: none;
}
QPushButton#discord {
    background-color: #5865f2;
    color: #ffffff;
    border: none;
}
QPushButton#danger {
    background-color: #3a1922;
    color: #fb7185;
    border: 1px solid #fb7185;
}
QCheckBox {
    spacing: 8px;
    color: #e2e8f0;
}
QScrollBar:vertical {
    background: #12141c;
    width: 10px;
}
QScrollBar::handle:vertical {
    background: #2d3348;
    border-radius: 5px;
    min-height: 24px;
}
"""


def _run_cmd(cmd: list[str], timeout: float = 2.5) -> str:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return res.stdout if res.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _mpris_extract_str(raw: str, key: str) -> str:
    m = re.search(rf"'{re.escape(key)}'\s*:\s*<(?:\[)?'([^']*)'", raw)
    return m.group(1) if m else ""


def _mpris_extract_int(raw: str, key: str) -> int:
    m = re.search(rf"'{re.escape(key)}'\s*:\s*<(?:int64 |uint64 )?(\d+)>", raw)
    return int(m.group(1)) if m else 0


def read_sung_now_playing() -> dict[str, Any] | None:
    out = _run_cmd([
        "gdbus", "call", "--session",
        "--dest", "org.freedesktop.DBus",
        "--object-path", "/org/freedesktop/DBus",
        "--method", "org.freedesktop.DBus.ListNames",
    ])
    names = re.findall(r"org\.mpris\.MediaPlayer2\.[A-Za-z0-9_.\-]+", out)
    sung_names = [n for n in names if "sung" in n.lower()]
    if not sung_names:
        return None
    bus = sung_names[0]
    status_raw = _run_cmd([
        "gdbus", "call", "--session", "--dest", bus,
        "--object-path", "/org/mpris/MediaPlayer2",
        "--method", "org.freedesktop.DBus.Properties.Get",
        "org.mpris.MediaPlayer2.Player", "PlaybackStatus",
    ])
    meta_raw = _run_cmd([
        "gdbus", "call", "--session", "--dest", bus,
        "--object-path", "/org/mpris/MediaPlayer2",
        "--method", "org.freedesktop.DBus.Properties.Get",
        "org.mpris.MediaPlayer2.Player", "Metadata",
    ])
    title = _mpris_extract_str(meta_raw, "xesam:title")
    if not title:
        return None
    artist = _mpris_extract_str(meta_raw, "xesam:artist")
    album = _mpris_extract_str(meta_raw, "xesam:album")
    art_url = _mpris_extract_str(meta_raw, "mpris:artUrl")
    length_us = _mpris_extract_int(meta_raw, "mpris:length")
    return {
        "bus": bus,
        "status": "Playing" if "'Playing'" in status_raw else ("Paused" if "'Paused'" in status_raw else "Stopped"),
        "title": title,
        "artist": artist,
        "album": album,
        "art_url": art_url,
        "duration_s": length_us / 1_000_000.0 if length_us > 0 else 0.0,
    }


def _relay_health() -> dict[str, Any]:
    try:
        with urllib.request.urlopen("http://127.0.0.1:8766/api/health", timeout=1.0) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return {"ok": False}


def _adb_sync_status() -> str:
    p = core.DATA_DIR / "sync-status.json"
    if not p.is_file():
        return "ADB Sync: Not started yet"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return f"ADB Wireless Sync: {d.get('message', 'unknown')}"
    except Exception:
        return "ADB Sync: Status unreadable"


def _discord_status_text() -> tuple[str, str]:
    out = _run_cmd(["sung-discord-rpc", "--status"], timeout=3.0)
    relay = _relay_health()
    relay_str = "Relay: Running (:8766)" if relay.get("ok") else "Relay: Not running"
    return (out.strip() or "sung-discord-rpc not installed"), f"{relay_str}\n{_adb_sync_status()}"


def run_cli(args: argparse.Namespace) -> int:
    if args.init_folder or args.sync:
        res = core.sync_to_sung_db()
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if args.weighted is not None:
        res = core.generate_weighted_playlist(
            title=args.playlist_title,
            count=args.weighted,
            mode=args.mode,
            min_rating=args.min_rating,
        )
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if args.rate is not None:
        track = read_sung_now_playing()
        if not track:
            print("No active Sung track detected via MPRIS.", file=sys.stderr)
            return 1
        res = core.rate_track(track, args.rate)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if args.status:
        data = core.load_store()
        folder = core.get_folder_summary(data)
        print(f"Folder: {data['settings'].get('folder_name', 'Rating')}")
        print(f"Half-stars: {data['settings'].get('half_stars', True)}")
        print(f"Averaging:  {data['settings'].get('use_averaging', True)}")
        for tier in folder:
            print(f"  {tier['label']:>3}★  ({len(tier['tracks'])} songs)  [{tier['playlist_id']}]")
        return 0

    return -1


def run_gui() -> int:
    from PyQt6.QtCore import Qt, QTimer, pyqtSignal
    from PyQt6.QtGui import QColor, QPainter, QPixmap, QPolygonF
    from PyQt6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QDoubleSpinBox,
        QFrame,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QMainWindow,
        QMessageBox,
        QPushButton,
        QSpinBox,
        QSplitter,
        QTabWidget,
        QTextEdit,
        QVBoxLayout,
        QWidget,
    )
    from PyQt6.QtCore import QPointF
    import math

    class StarRatingBar(QWidget):
        ratingClicked = pyqtSignal(float)

        def __init__(self, parent: QWidget | None = None) -> None:
            super().__init__(parent)
            self.rating = 0.0
            self.hover = -1.0
            self.half_stars = True
            self.setMouseTracking(True)
            self.setMinimumSize(250, 46)
            self.setCursor(Qt.CursorShape.PointingHandCursor)

        def set_value(self, val: float | None, half_stars: bool = True) -> None:
            self.rating = -1.0 if val is None else float(val)
            self.half_stars = half_stars
            self.update()

        def _val_at_x(self, x: float) -> float:
            star_w = self.width() / 5.0
            idx = max(0, min(4, int(x / star_w)))
            frac = (x - idx * star_w) / star_w
            if self.half_stars and frac < 0.5:
                return idx + 0.5
            return float(idx + 1)

        def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
            self.hover = self._val_at_x(event.position().x())
            self.update()

        def leaveEvent(self, _event) -> None:  # type: ignore[override]
            self.hover = -1.0
            self.update()

        def mousePressEvent(self, event) -> None:  # type: ignore[override]
            if event.button() == Qt.MouseButton.LeftButton:
                self.ratingClicked.emit(self._val_at_x(event.position().x()))

        def _star_polygon(self, cx: float, cy: float, r_out: float, r_in: float) -> QPolygonF:
            pts = []
            for i in range(10):
                ang = math.radians(-90 + i * 36)
                r = r_out if i % 2 == 0 else r_in
                pts.append(QPointF(cx + r * math.cos(ang), cy + r * math.sin(ang)))
            return QPolygonF(pts)

        def paintEvent(self, _event) -> None:  # type: ignore[override]
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            shown = self.hover if self.hover >= 0 else max(0.0, self.rating)
            star_w = self.width() / 5.0
            cy = self.height() / 2.0
            r_out = min(star_w * 0.36, self.height() * 0.42)
            r_in = r_out * 0.46

            for i in range(5):
                cx = star_w * i + star_w / 2.0
                poly = self._star_polygon(cx, cy, r_out, r_in)
                p.setPen(QColor("#333b54"))
                p.setBrush(QColor("#141722"))
                p.drawPolygon(poly)

                fill_amt = max(0.0, min(1.0, shown - i))
                if fill_amt > 0:
                    p.save()
                    clip_x = cx - r_out
                    p.setClipRect(int(clip_x), int(cy - r_out), int(r_out * 2 * fill_amt + 1), int(r_out * 2 + 2))
                    p.setPen(QColor("#fbbf24"))
                    p.setBrush(QColor("#fbbf24"))
                    p.drawPolygon(poly)
                    p.restore()

    class MainWindow(QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle("Sung Star Ratings & Discord")
            self.resize(820, 620)
            self.current_track: dict[str, Any] | None = None
            self.selected_tier_idx = 0

            core.ensure_local_covers()
            core.sync_to_sung_db()

            root = QWidget()
            self.setCentralWidget(root)
            layout = QVBoxLayout(root)
            layout.setContentsMargins(14, 14, 14, 14)
            layout.setSpacing(10)

            # Header
            hdr = QHBoxLayout()
            title = QLabel("★ Sung Star Ratings")
            title.setStyleSheet("font-size: 20px; font-weight: 700; color: #f8fafc;")
            hdr.addWidget(title)
            sub = QLabel("spicetify-star-ratings edition • Rating folder • Discord RPC")
            sub.setStyleSheet("color: #94a3b8; font-size: 12px;")
            hdr.addWidget(sub)
            hdr.addStretch()
            sync_btn = QPushButton("Sync Rating Folder")
            sync_btn.setObjectName("primary")
            sync_btn.clicked.connect(self.do_sync)
            hdr.addWidget(sync_btn)
            adb_btn = QPushButton("Sync Pixel 10 (ADB)")
            adb_btn.clicked.connect(self.do_adb_sync)
            hdr.addWidget(adb_btn)
            layout.addLayout(hdr)

            # Now Playing Card
            np_card = QFrame()
            np_card.setObjectName("card")
            np_layout = QVBoxLayout(np_card)
            np_top = QHBoxLayout()
            self.np_title = QLabel("No Sung track playing")
            self.np_title.setStyleSheet("font-size: 16px; font-weight: 700; color: #f8fafc;")
            self.np_meta = QLabel("Start playing a song in Sung to rate it.")
            self.np_meta.setStyleSheet("color: #94a3b8;")
            info_col = QVBoxLayout()
            info_col.addWidget(self.np_title)
            info_col.addWidget(self.np_meta)
            np_top.addLayout(info_col, 1)
            self.np_badge = QLabel("Unrated")
            self.np_badge.setStyleSheet("background:#172a45; color:#7dcfff; padding:4px 10px; border-radius:999px; font-weight:600;")
            np_top.addWidget(self.np_badge)
            np_layout.addLayout(np_top)

            rate_row = QHBoxLayout()
            zero_btn = QPushButton("0★")
            zero_btn.clicked.connect(lambda: self.apply_rating(0.0))
            rate_row.addWidget(zero_btn)
            self.star_bar = StarRatingBar()
            self.star_bar.ratingClicked.connect(self.apply_rating)
            rate_row.addWidget(self.star_bar, 1)
            clear_btn = QPushButton("Clear")
            clear_btn.setObjectName("danger")
            clear_btn.clicked.connect(self.clear_rating)
            rate_row.addWidget(clear_btn)
            np_layout.addLayout(rate_row)
            self.status_hint = QLabel("5-min safeguard: re-rating the same score within 5m removes it; different score replaces it.")
            self.status_hint.setStyleSheet("color:#94a3b8; font-size:11px;")
            np_layout.addWidget(self.status_hint)
            layout.addWidget(np_card)

            # Tabs
            tabs = QTabWidget()
            tabs.addTab(self._build_folder_tab(), "Rating Folder")
            tabs.addTab(self._build_weighted_tab(), "Weighted Playlist")
            tabs.addTab(self._build_discord_tab(), "Discord RPC")
            tabs.addTab(self._build_settings_tab(), "Settings")
            layout.addWidget(tabs, 1)

            self.refresh_folder()
            self.refresh_discord_status()
            self.poll_now_playing()

            self.timer = QTimer(self)
            self.timer.timeout.connect(self.poll_now_playing)
            self.timer.start(2000)

        def _build_folder_tab(self) -> QWidget:
            w = QWidget()
            lay = QHBoxLayout(w)
            splitter = QSplitter(Qt.Orientation.Horizontal)
            self.tier_list = QListWidget()
            self.tier_list.currentRowChanged.connect(self._on_tier_selected)
            splitter.addWidget(self.tier_list)

            right = QWidget()
            rlay = QVBoxLayout(right)
            top = QHBoxLayout()
            self.tier_cover = QLabel()
            self.tier_cover.setFixedSize(72, 72)
            self.tier_cover.setStyleSheet("border:1px solid #2d3348; border-radius:8px; background:#12141c;")
            top.addWidget(self.tier_cover)
            self.tier_heading = QLabel("Select a rating playlist")
            self.tier_heading.setStyleSheet("font-size:15px; font-weight:700; color:#f8fafc;")
            top.addWidget(self.tier_heading, 1)
            rlay.addLayout(top)

            self.tier_tracks = QListWidget()
            rlay.addWidget(self.tier_tracks, 1)
            splitter.addWidget(right)
            splitter.setSizes([250, 520])
            lay.addWidget(splitter)
            return w

        def _build_weighted_tab(self) -> QWidget:
            w = QWidget()
            lay = QVBoxLayout(w)
            box = QGroupBox("Create Weighted Random Playlist in Sung's Rating Folder")
            bl = QVBoxLayout(box)

            row1 = QHBoxLayout()
            row1.addWidget(QLabel("Playlist name:"))
            self.w_title = QLineEdit("Weighted Mix")
            row1.addWidget(self.w_title, 1)
            bl.addLayout(row1)

            row2 = QHBoxLayout()
            row2.addWidget(QLabel("Songs:"))
            self.w_count = QSpinBox()
            self.w_count.setRange(1, 500)
            self.w_count.setValue(25)
            row2.addWidget(self.w_count)
            row2.addWidget(QLabel("Weighting:"))
            self.w_mode = QComboBox()
            self.w_mode.addItems(["exponential", "linear"])
            row2.addWidget(self.w_mode)
            row2.addWidget(QLabel("Min stars:"))
            self.w_min = QDoubleSpinBox()
            self.w_min.setRange(0.0, 5.0)
            self.w_min.setSingleStep(0.5)
            self.w_min.setValue(0.0)
            row2.addWidget(self.w_min)
            bl.addLayout(row2)

            gen_btn = QPushButton("Generate Weighted Playlist")
            gen_btn.setObjectName("primary")
            gen_btn.clicked.connect(self.do_generate_weighted)
            bl.addWidget(gen_btn)

            self.w_result = QLabel("")
            self.w_result.setStyleSheet("color:#4ade80;")
            bl.addWidget(self.w_result)
            lay.addWidget(box)
            lay.addStretch()
            return w

        def _build_discord_tab(self) -> QWidget:
            w = QWidget()
            lay = QVBoxLayout(w)
            box = QGroupBox("Discord Rich Presence (PC Sung + Pixel 10 Relay)")
            bl = QVBoxLayout(box)

            row = QHBoxLayout()
            self.discord_app_id = QLineEdit()
            self.discord_app_id.setPlaceholderText("Discord Application ID (17–22 digits from discord.com/developers/applications)")
            row.addWidget(self.discord_app_id, 1)
            save_id = QPushButton("Save & Enable")
            save_id.setObjectName("discord")
            save_id.clicked.connect(self.save_discord_id)
            row.addWidget(save_id)
            bl.addLayout(row)

            btns = QHBoxLayout()
            start_relay = QPushButton("Start PC Relay (:8766)")
            start_relay.clicked.connect(self.start_relay)
            btns.addWidget(start_relay)
            test_btn = QPushButton("Send Test Presence")
            test_btn.clicked.connect(self.test_discord)
            btns.addWidget(test_btn)
            ref_btn = QPushButton("Refresh Status")
            ref_btn.clicked.connect(self.refresh_discord_status)
            btns.addWidget(ref_btn)
            bl.addLayout(btns)

            self.discord_status_box = QTextEdit()
            self.discord_status_box.setReadOnly(True)
            self.discord_status_box.setStyleSheet("background:#141722; border:1px solid #333b54; border-radius:8px; font-family:monospace;")
            bl.addWidget(self.discord_status_box, 1)
            lay.addWidget(box)
            return w

        def _build_settings_tab(self) -> QWidget:
            w = QWidget()
            lay = QVBoxLayout(w)
            box = QGroupBox("Star Rating Settings")
            bl = QVBoxLayout(box)
            data = core.load_store()
            self.chk_half = QCheckBox("Enable half-star ratings (0.5, 1.5, 2.5, 3.5, 4.5)")
            self.chk_half.setChecked(bool(data["settings"].get("half_stars", True)))
            bl.addWidget(self.chk_half)

            self.chk_avg = QCheckBox("Time-weighted average across re-ratings (after 5 min window)")
            self.chk_avg.setChecked(bool(data["settings"].get("use_averaging", True)))
            bl.addWidget(self.chk_avg)

            row = QHBoxLayout()
            row.addWidget(QLabel("Sung Folder Name:"))
            self.folder_name = QLineEdit(str(data["settings"].get("folder_name", "Rating")))
            row.addWidget(self.folder_name, 1)
            bl.addLayout(row)

            save_btn = QPushButton("Save Settings & Re-Sync")
            save_btn.setObjectName("primary")
            save_btn.clicked.connect(self.save_settings)
            bl.addWidget(save_btn)

            hint = QLabel("Restart Sung once after creating the Rating folder if it was already open so its sidebar reloads folders.")
            hint.setStyleSheet("color:#94a3b8; font-size:12px;")
            hint.setWordWrap(True)
            bl.addWidget(hint)
            lay.addWidget(box)
            lay.addStretch()
            return w

        def poll_now_playing(self) -> None:
            track = read_sung_now_playing()
            self.current_track = track
            if not track:
                self.np_title.setText("No Sung track playing")
                self.np_meta.setText("Start playing a song in Sung to rate it.")
                self.np_badge.setText("Idle")
                self.star_bar.set_value(None)
                return

            self.np_title.setText(track["title"])
            parts = [p for p in (track.get("artist"), track.get("album"), track.get("status")) if p]
            self.np_meta.setText(" • ".join(parts))
            tid = core.resolve_track_id_in_sung(track)
            data = core.load_store()
            rec = data["tracks"].get(tid)
            half = bool(data["settings"].get("half_stars", True))
            if rec:
                canon = core.canonical_rating(rec.get("history", []), bool(data["settings"].get("use_averaging", True)))
                if canon is not None:
                    cnt = len(core.normalize_entries(rec.get("history", [])))
                    self.np_badge.setText(f"{core.tier_label(canon)}★ ({cnt})")
                    self.star_bar.set_value(canon, half)
                    return
            self.np_badge.setText("Unrated")
            self.star_bar.set_value(None, half)

        def apply_rating(self, rating: float) -> None:
            if not self.current_track:
                QMessageBox.information(self, "Sung Star Ratings", "Play a song in Sung first to rate it.")
                return
            res = core.rate_track(self.current_track, rating)
            if res["removed"]:
                self.status_hint.setText("Removed rating (same score toggled within 5 min window) & synced Rating folder.")
            else:
                self.status_hint.setText(f"Rated {core.tier_label(res['rating'])}★ (history: {res['history_count']}) & synced Rating folder.")
            self.refresh_folder()
            self.poll_now_playing()

        def clear_rating(self) -> None:
            if not self.current_track:
                return
            tid = core.resolve_track_id_in_sung(self.current_track)
            core.clear_track_rating(tid)
            self.status_hint.setText("Cleared track rating & synced Rating folder.")
            self.refresh_folder()
            self.poll_now_playing()

        def do_sync(self) -> None:
            res = core.sync_to_sung_db()
            if res.get("ok"):
                self.status_hint.setText(f"Synced '{res['folder']}' folder ({res['playlists']} playlists, {res['rated_tracks']} rated songs).")
            else:
                self.status_hint.setText(res.get("error", "Sync failed"))
            self.refresh_folder()

        def do_adb_sync(self) -> None:
            script = Path("/home/linux/Project/linux-apps/sung/bridge/sung_adb_sync.py")
            if not script.is_file():
                self.status_hint.setText("sung_adb_sync.py not found.")
                return
            res = subprocess.run(["python3", str(script), "--once"], capture_output=True, text=True, check=False)
            try:
                data = json.loads(res.stdout)
                self.status_hint.setText(data.get("message", "ADB sync finished."))
            except Exception:
                self.status_hint.setText((res.stderr or res.stdout).strip()[:120] or "ADB sync failed.")
            self.refresh_folder()
            self.refresh_discord_status()

        def refresh_folder(self) -> None:
            self.summary = core.get_folder_summary()
            cur = max(0, self.tier_list.currentRow())
            self.tier_list.blockSignals(True)
            self.tier_list.clear()
            for tier in self.summary:
                item = QListWidgetItem(f"{tier['label']} ★  ({len(tier['tracks'])})")
                self.tier_list.addItem(item)
            self.tier_list.blockSignals(False)
            if self.summary:
                self.tier_list.setCurrentRow(min(cur, len(self.summary) - 1))
                self._on_tier_selected(min(cur, len(self.summary) - 1))

        def _on_tier_selected(self, row: int) -> None:
            if row < 0 or row >= len(self.summary):
                return
            tier = self.summary[row]
            self.tier_heading.setText(f"Playlist: {tier['label']} ★  ({len(tier['tracks'])} songs)")
            cov = tier.get("cover", "")
            if cov and Path(cov).is_file():
                pix = QPixmap(cov).scaled(72, 72, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
                self.tier_cover.setPixmap(pix)
            else:
                self.tier_cover.clear()
            self.tier_tracks.clear()
            for t in tier["tracks"]:
                self.tier_tracks.addItem(f"{t['title']} — {t['artist']}  [{t['history_count']}x]")

        def do_generate_weighted(self) -> None:
            res = core.generate_weighted_playlist(
                title=self.w_title.text(),
                count=self.w_count.value(),
                mode=self.w_mode.currentText(),
                min_rating=self.w_min.value(),
            )
            if res.get("ok"):
                self.w_result.setStyleSheet("color:#4ade80;")
                self.w_result.setText(f"Created '{res['title']}' ({res['count']} songs, {res['mode']}) in Rating folder!")
            else:
                self.w_result.setStyleSheet("color:#fb7185;")
                self.w_result.setText(res.get("error", "Failed"))

        def save_discord_id(self) -> None:
            cid = self.discord_app_id.text().strip()
            res = subprocess.run(["sung-discord-rpc", "--setup", cid], capture_output=True, text=True, check=False)
            if res.returncode != 0:
                QMessageBox.warning(self, "Discord Setup", res.stderr.strip() or "Invalid Application ID.")
                return
            self.refresh_discord_status()

        def start_relay(self) -> None:
            if RELAY_SCRIPT.is_file():
                subprocess.Popen(
                    ["python3", str(RELAY_SCRIPT)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            QTimer.singleShot(800, self.refresh_discord_status)

        def test_discord(self) -> None:
            subprocess.Popen(["sung-discord-rpc", "--test"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            self.status_hint.setText("Sending 15s test presence to Discord...")

        def refresh_discord_status(self) -> None:
            rpc_out, relay_out = _discord_status_text()
            self.discord_status_box.setPlainText(f"{rpc_out}\n\n{relay_out}")

        def save_settings(self) -> None:
            data = core.load_store()
            data["settings"]["half_stars"] = self.chk_half.isChecked()
            data["settings"]["use_averaging"] = self.chk_avg.isChecked()
            data["settings"]["folder_name"] = self.folder_name.text().strip() or "Rating"
            core.save_store(data)
            self.do_sync()

    app = QApplication(sys.argv)
    app.setStyleSheet(DARK_QSS)
    win = MainWindow()
    win.show()
    return app.exec()


def main() -> int:
    parser = argparse.ArgumentParser(description="Sung Star Ratings extension (inspired by brimell/spicetify-star-ratings)")
    parser.add_argument("--rate", type=float, default=None, help="Rate currently playing Sung track (0.0–5.0)")
    parser.add_argument("--status", action="store_true", help="Show Rating folder summary")
    parser.add_argument("--sync", action="store_true", help="Sync ratings into Sung's Rating folder")
    parser.add_argument("--init-folder", action="store_true", help="Create Sung's Rating folder and playlists")
    parser.add_argument("--weighted", type=int, default=None, metavar="COUNT", help="Generate a weighted playlist")
    parser.add_argument("--playlist-title", default="Weighted Mix")
    parser.add_argument("--mode", choices=("exponential", "linear"), default="exponential")
    parser.add_argument("--min-rating", type=float, default=0.0)
    args = parser.parse_args()

    rc = run_cli(args)
    if rc >= 0:
        return rc
    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
