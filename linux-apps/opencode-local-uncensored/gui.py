#!/usr/bin/env python3
"""PyQt6 desktop control panel for opencode-local-uncensored (TokyoNight-Sapphire)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QPoint, QRect, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

__version__ = "1.0.0"

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import manage  # noqa: E402

MANAGE_SCRIPT = APP_DIR / "manage.py"
SETTINGS_PATH = (
    Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    / "uncensored-ai-control"
    / "settings.json"
)

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #161822;
    color: #e2e8f0;
    font-family: "Inter", "Cantarell", "Noto Sans", "DejaVu Sans", sans-serif;
    font-size: 10pt;
}
QLabel#title {
    color: #f8fafc;
    font-size: 16pt;
    font-weight: 700;
}
QLabel#subtitle {
    color: #94a3b8;
    font-size: 9pt;
}
QLabel#muted {
    color: #94a3b8;
    font-size: 9pt;
}
QLabel#cardTitle {
    color: #94a3b8;
    font-size: 8.5pt;
    font-weight: 600;
    text-transform: uppercase;
}
QLabel#cardValue {
    color: #f8fafc;
    font-size: 12pt;
    font-weight: 600;
}
QFrame#headerBar {
    background-color: #12141c;
    border: 1px solid #2d3348;
    border-radius: 10px;
}
QFrame#statCard {
    background-color: #1e2230;
    border: 1px solid #2d3348;
    border-radius: 8px;
}
QGroupBox {
    background-color: #1e2230;
    border: 1px solid #2d3348;
    border-radius: 10px;
    margin-top: 10px;
    padding: 12px 12px 10px 12px;
    font-weight: 600;
    color: #f8fafc;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    color: #7dcfff;
    background-color: #161822;
    border-radius: 4px;
}
QComboBox {
    background-color: #141722;
    border: 1px solid #333b54;
    border-radius: 6px;
    padding: 6px 10px;
    color: #e2e8f0;
    min-height: 20px;
}
QComboBox:hover, QComboBox:focus {
    border-color: #7aa2f7;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background-color: #141722;
    border: 1px solid #333b54;
    color: #e2e8f0;
    selection-background-color: #172a45;
    selection-color: #7dcfff;
}
QCheckBox {
    spacing: 8px;
    color: #e2e8f0;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #333b54;
    background-color: #141722;
}
QCheckBox::indicator:checked {
    background-color: #7aa2f7;
    border-color: #7dcfff;
}
QPushButton {
    background-color: #1e2230;
    border: 1px solid #333b54;
    border-radius: 7px;
    color: #e2e8f0;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton:hover {
    border-color: #7aa2f7;
    background-color: #252b3d;
}
QPushButton:disabled {
    color: #64748b;
    border-color: #252a3a;
    background-color: #171a26;
}
QPushButton#powerOn {
    background-color: #14332a;
    border: 1px solid #4ade80;
    color: #4ade80;
    font-size: 11pt;
    padding: 10px 22px;
}
QPushButton#powerOn:hover {
    background-color: #1b4337;
    color: #86efac;
}
QPushButton#powerOff {
    background-color: #3a1922;
    border: 1px solid #fb7185;
    color: #fb7185;
    font-size: 11pt;
    padding: 10px 22px;
}
QPushButton#powerOff:hover {
    background-color: #4c212c;
    color: #fda4af;
}
QPushButton#accentBtn {
    background-color: #172a45;
    border: 1px solid #7dcfff;
    color: #7dcfff;
}
QPushButton#accentBtn:hover {
    background-color: #1f395e;
}
QPushButton#dangerBtn {
    background-color: #3a1922;
    border: 1px solid #fb7185;
    color: #fb7185;
}
QTabWidget::pane {
    border: 1px solid #2d3348;
    border-radius: 8px;
    background-color: #141722;
    top: -1px;
}
QTabBar::tab {
    background-color: #12141c;
    border: 1px solid #2d3348;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 6px 14px;
    color: #94a3b8;
    margin-right: 4px;
}
QTabBar::tab:selected {
    background-color: #141722;
    color: #7dcfff;
    border-color: #333b54;
}
QPlainTextEdit {
    background-color: #141722;
    border: 1px solid #333b54;
    border-radius: 6px;
    color: #e2e8f0;
    font-family: "JetBrains Mono", "Fira Code", "DejaVu Sans Mono", monospace;
    font-size: 8.8pt;
    padding: 6px;
}
QTableWidget {
    background-color: #141722;
    border: 1px solid #333b54;
    border-radius: 6px;
    gridline-color: #262c3f;
    color: #e2e8f0;
}
QHeaderView::section {
    background-color: #12141c;
    color: #94a3b8;
    border: none;
    border-bottom: 1px solid #2d3348;
    padding: 6px 8px;
    font-weight: 600;
}
QScrollBar:vertical {
    background: #12141c;
    width: 10px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #333b54;
    min-height: 24px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background: #7aa2f7;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QMessageBox {
    background-color: #161822;
}
"""

BADGE_STYLES = {
    "ok": "background-color: #14332a; color: #4ade80; border: 1px solid #4ade80; border-radius: 11px; padding: 4px 12px; font-weight: 700;",
    "warn": "background-color: #362814; color: #fbbf24; border: 1px solid #fbbf24; border-radius: 11px; padding: 4px 12px; font-weight: 700;",
    "err": "background-color: #3a1922; color: #fb7185; border: 1px solid #fb7185; border-radius: 11px; padding: 4px 12px; font-weight: 700;",
    "info": "background-color: #172a45; color: #7dcfff; border: 1px solid #7dcfff; border-radius: 11px; padding: 4px 12px; font-weight: 700;",
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "model": "qwen3.5-9b-abliterated",
    "ctx": "128k",
    "kv_type": "q8_0",
    "no_think": True,
    "sync_opencode": True,
    "safe_fp16": False,
}


def load_settings() -> dict[str, Any]:
    data = dict(DEFAULT_SETTINGS)
    if SETTINGS_PATH.exists():
        try:
            loaded = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update({k: v for k, v in loaded.items() if k in DEFAULT_SETTINGS})
        except (OSError, json.JSONDecodeError):
            pass
    return data


def save_settings(data: dict[str, Any]) -> None:
    try:
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def make_status_icon(active: bool) -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#161822"))
    painter.setPen(QPen(QColor("#2d3348"), 3))
    painter.drawRoundedRect(QRect(3, 3, 58, 58), 14, 14)
    ring_color = QColor("#4ade80") if active else QColor("#7aa2f7")
    painter.setPen(QPen(ring_color, 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawArc(QRect(16, 17, 32, 32), 130 * 16, 280 * 16)
    painter.drawLine(QPoint(32, 13), QPoint(32, 31))
    painter.setBrush(QColor("#4ade80") if active else QColor("#fb7185"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QPoint(32, 50), 4, 4)
    painter.end()
    return QIcon(pix)


def is_model_downloaded(info: dict[str, Any]) -> bool:
    path = manage.MODELS_DIR / info["filename"]
    min_bytes = int(info["size_gb"] * 0.9 * 1e9)
    return path.exists() and path.stat().st_size > min_bytes


class CommandWorker(QThread):
    output = pyqtSignal(str)
    finished_cmd = pyqtSignal(str, int)

    def __init__(self, label: str, commands: list[list[str]], parent: QWidget | None = None):
        super().__init__(parent)
        self.label = label
        self.commands = commands

    def run(self) -> None:
        env = os.environ.copy()
        env["NO_COLOR"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        rc = 0
        for args in self.commands:
            self.output.emit(f"$ {' '.join(args)}")
            try:
                proc = subprocess.Popen(
                    [sys.executable, str(MANAGE_SCRIPT), *args],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    env=env,
                    bufsize=1,
                )
                assert proc.stdout is not None
                for line in proc.stdout:
                    clean = line.rstrip("\n").replace("\r", " ")
                    if clean.strip():
                        self.output.emit(clean)
                rc = proc.wait()
            except Exception as exc:
                self.output.emit(f"[error] {exc}")
                rc = 1
            if rc != 0:
                break
        self.finished_cmd.emit(self.label, rc)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.catalog = manage.load_catalog()
        self.settings = load_settings()
        self.worker: CommandWorker | None = None
        self.busy = False
        self.last_running = False
        self._last_log_mtime = 0.0

        self.setWindowTitle("Uncensored AI Control")
        self.setMinimumSize(780, 620)
        self.resize(860, 680)
        self.setWindowIcon(make_status_icon(False))

        self._build_ui()
        self._build_tray()
        self._restore_settings()
        self._populate_models_table()
        self.refresh_state()

        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(2000)
        self.poll_timer.timeout.connect(self.refresh_state)
        self.poll_timer.start()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # Header bar
        header = QFrame()
        header.setObjectName("headerBar")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(16, 12, 16, 12)
        hl.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        t_lbl = QLabel("Uncensored AI Control")
        t_lbl.setObjectName("title")
        s_lbl = QLabel("llama.cpp Vulkan  ·  Intel Arc 130V/140V  ·  OpenCode v2")
        s_lbl.setObjectName("subtitle")
        title_col.addWidget(t_lbl)
        title_col.addWidget(s_lbl)
        hl.addLayout(title_col, 1)

        self.status_badge = QLabel("STOPPED")
        self.status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_badge.setMinimumWidth(110)
        self.status_badge.setStyleSheet(BADGE_STYLES["err"])
        hl.addWidget(self.status_badge)
        root.addWidget(header)

        # Stats strip
        stats_row = QHBoxLayout()
        stats_row.setSpacing(10)
        self.card_endpoint = self._make_stat_card("Endpoint", "—")
        self.card_context = self._make_stat_card("Active Context / KV", "—")
        self.card_ram = self._make_stat_card("System RAM Available", "—")
        stats_row.addWidget(self.card_endpoint[0], 1)
        stats_row.addWidget(self.card_context[0], 1)
        stats_row.addWidget(self.card_ram[0], 1)
        root.addLayout(stats_row)

        # Power controls
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(10)
        self.btn_toggle = QPushButton("Turn ON Server")
        self.btn_toggle.setObjectName("powerOn")
        self.btn_toggle.setMinimumHeight(44)
        self.btn_toggle.clicked.connect(self.on_toggle_server)

        self.btn_restart = QPushButton("Restart")
        self.btn_restart.setMinimumHeight(44)
        self.btn_restart.clicked.connect(self.on_restart_server)

        self.btn_test = QPushButton("Smoke Test")
        self.btn_test.setObjectName("accentBtn")
        self.btn_test.setMinimumHeight(44)
        self.btn_test.clicked.connect(self.on_test_server)

        self.btn_rec = QPushButton("Recommended Preset")
        self.btn_rec.setMinimumHeight(44)
        self.btn_rec.clicked.connect(self.on_apply_recommended)

        ctrl_row.addWidget(self.btn_toggle, 2)
        ctrl_row.addWidget(self.btn_restart, 1)
        ctrl_row.addWidget(self.btn_test, 1)
        ctrl_row.addWidget(self.btn_rec, 1)
        root.addLayout(ctrl_row)

        # Config group
        cfg_box = QGroupBox("Server Configuration")
        grid = QGridLayout(cfg_box)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)

        grid.addWidget(QLabel("Model:"), 0, 0)
        self.combo_model = QComboBox()
        for model_id, info in self.catalog["models"].items():
            self.combo_model.addItem(f"{model_id} — {info['name']}", model_id)
        self.combo_model.currentIndexChanged.connect(self._update_kv_preview)
        self.combo_model.currentIndexChanged.connect(self._persist_settings)
        grid.addWidget(self.combo_model, 0, 1, 1, 3)

        grid.addWidget(QLabel("Context:"), 1, 0)
        self.combo_ctx = QComboBox()
        for label, val in [
            ("32K (32,768)", "32k"),
            ("64K (65,536)", "64k"),
            ("128K (131,072 — Recommended for 9B)", "128k"),
            ("256K (262,144 — Native Qwen 3.5)", "256k"),
            ("Model Default", "default"),
            ("Model Max", "max"),
        ]:
            self.combo_ctx.addItem(label, val)
        self.combo_ctx.currentIndexChanged.connect(self._update_kv_preview)
        self.combo_ctx.currentIndexChanged.connect(self._persist_settings)
        grid.addWidget(self.combo_ctx, 1, 1)

        grid.addWidget(QLabel("KV Cache:"), 1, 2)
        self.combo_kv = QComboBox()
        for label, val in [
            ("q8_0 (Recommended quality)", "q8_0"),
            ("q4_0 (Lowest RAM / max ctx)", "q4_0"),
            ("f16 (Unquantized, heavy)", "f16"),
        ]:
            self.combo_kv.addItem(label, val)
        self.combo_kv.currentIndexChanged.connect(self._update_kv_preview)
        self.combo_kv.currentIndexChanged.connect(self._persist_settings)
        grid.addWidget(self.combo_kv, 1, 3)

        chk_row = QHBoxLayout()
        chk_row.setSpacing(18)
        self.chk_no_think = QCheckBox("Disable <think> reasoning (faster replies)")
        self.chk_sync_oc = QCheckBox("Sync OpenCode config on start")
        self.chk_safe_fp16 = QCheckBox("Safe FP16 workaround (Intel iGPU)")
        for chk in (self.chk_no_think, self.chk_sync_oc, self.chk_safe_fp16):
            chk.stateChanged.connect(self._persist_settings)
            chk_row.addWidget(chk)
        chk_row.addStretch(1)
        grid.addLayout(chk_row, 2, 0, 1, 4)

        self.lbl_kv_preview = QLabel("")
        self.lbl_kv_preview.setObjectName("muted")
        grid.addWidget(self.lbl_kv_preview, 3, 0, 1, 4)
        root.addWidget(cfg_box)

        # Bottom tabs: Activity, Server Log, Models
        self.tabs = QTabWidget()

        # Activity tab
        self.txt_activity = QPlainTextEdit()
        self.txt_activity.setReadOnly(True)
        self.txt_activity.setPlaceholderText("Action output (install, download, start, stop, smoke test) appears here...")
        self.tabs.addTab(self.txt_activity, "Activity")

        # Live server log tab
        log_tab = QWidget()
        log_layout = QVBoxLayout(log_tab)
        log_layout.setContentsMargins(6, 6, 6, 6)
        log_layout.setSpacing(6)
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        log_layout.addWidget(self.txt_log, 1)
        self.tabs.addTab(log_tab, "Server Log")

        # Models & Engine tab
        models_tab = QWidget()
        ml = QVBoxLayout(models_tab)
        ml.setContentsMargins(6, 6, 6, 6)
        ml.setSpacing(8)
        self.tbl_models = QTableWidget(0, 5)
        self.tbl_models.setHorizontalHeaderLabels(["Model ID", "Size", "Default / Max Ctx", "Status", "Action"])
        self.tbl_models.verticalHeader().setVisible(False)
        self.tbl_models.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_models.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        hdr = self.tbl_models.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3, 4):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        ml.addWidget(self.tbl_models, 1)

        tools_row = QHBoxLayout()
        self.btn_install_engine = QPushButton("Install / Update llama.cpp Vulkan")
        self.btn_install_engine.setObjectName("accentBtn")
        self.btn_install_engine.clicked.connect(self.on_install_engine)
        self.btn_sync_oc = QPushButton("Sync OpenCode Config Now")
        self.btn_sync_oc.clicked.connect(self.on_sync_opencode)
        self.lbl_engine = QLabel("")
        self.lbl_engine.setObjectName("muted")
        tools_row.addWidget(self.btn_install_engine)
        tools_row.addWidget(self.btn_sync_oc)
        tools_row.addStretch(1)
        tools_row.addWidget(self.lbl_engine)
        ml.addLayout(tools_row)

        self.tabs.addTab(models_tab, "Models & Engine")
        root.addWidget(self.tabs, 1)

        foot = QLabel("Closing this window leaves a running server active in the background — click 'Turn OFF Server' to free RAM.")
        foot.setObjectName("muted")
        root.addWidget(foot)

    def _make_stat_card(self, title: str, value: str) -> tuple[QFrame, QLabel]:
        frame = QFrame()
        frame.setObjectName("statCard")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(2)
        tl = QLabel(title)
        tl.setObjectName("cardTitle")
        vl = QLabel(value)
        vl.setObjectName("cardValue")
        lay.addWidget(tl)
        lay.addWidget(vl)
        return frame, vl

    def _build_tray(self) -> None:
        self.tray: QSystemTrayIcon | None = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(make_status_icon(False), self)
        self.tray.setToolTip("Uncensored AI Control")
        menu = QMenu()
        self.act_show = QAction("Show Window", self)
        self.act_show.triggered.connect(self._show_raise)
        self.act_tray_toggle = QAction("Turn ON Server", self)
        self.act_tray_toggle.triggered.connect(self.on_toggle_server)
        act_quit = QAction("Quit Controller", self)
        act_quit.triggered.connect(QApplication.quit)
        menu.addAction(self.act_show)
        menu.addAction(self.act_tray_toggle)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self._show_raise() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray.show()

    def _show_raise(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _restore_settings(self) -> None:
        for combo, key in (
            (self.combo_model, "model"),
            (self.combo_ctx, "ctx"),
            (self.combo_kv, "kv_type"),
        ):
            idx = combo.findData(self.settings.get(key))
            if idx >= 0:
                combo.setCurrentIndex(idx)
        self.chk_no_think.setChecked(bool(self.settings.get("no_think", True)))
        self.chk_sync_oc.setChecked(bool(self.settings.get("sync_opencode", True)))
        self.chk_safe_fp16.setChecked(bool(self.settings.get("safe_fp16", False)))
        self._update_kv_preview()

    def _persist_settings(self) -> None:
        self.settings = {
            "model": self.combo_model.currentData(),
            "ctx": self.combo_ctx.currentData(),
            "kv_type": self.combo_kv.currentData(),
            "no_think": self.chk_no_think.isChecked(),
            "sync_opencode": self.chk_sync_oc.isChecked(),
            "safe_fp16": self.chk_safe_fp16.isChecked(),
        }
        save_settings(self.settings)

    def _update_kv_preview(self) -> None:
        model_id = self.combo_model.currentData()
        info = self.catalog["models"].get(model_id)
        if not info:
            return
        ctx_raw = str(self.combo_ctx.currentData())
        kv_type = str(self.combo_kv.currentData())
        try:
            ctx = manage.parse_ctx_value(ctx_raw, info)
        except ValueError:
            ctx = int(info["default_ctx"])
        max_ctx = int(info.get("max_ctx", info.get("native_ctx", 262144)))
        effective_ctx = min(ctx, max_ctx)
        kv_gib = manage.estimate_kv_gib(info, effective_ctx, kv_type)
        _, avail = manage.get_system_ram_gb()
        dl_text = "downloaded" if is_model_downloaded(info) else f"will download {info['size_gb']:.2f} GB"
        parts = [f"Model: {dl_text}", f"Effective ctx: {effective_ctx:,}"]
        if kv_gib is not None:
            parts.append(f"Est. KV ({kv_type}): ~{kv_gib:.2f} GiB")
        else:
            parts.append(f"KV ({kv_type}) dense transformer")
        if effective_ctx == 262144 and kv_type == "q8_0" and info["size_gb"] > 4.0:
            parts.append("⚠ Tight on 15 GiB RAM (prefer q4_0 or 128K)")
            self.lbl_kv_preview.setStyleSheet("color: #fbbf24; font-size: 9pt;")
        elif kv_gib is not None and not self.last_running and (info["size_gb"] + kv_gib > avail + 2.0):
            parts.append("⚠ Consider closing heavy apps or using q4_0")
            self.lbl_kv_preview.setStyleSheet("color: #fbbf24; font-size: 9pt;")
        else:
            self.lbl_kv_preview.setStyleSheet("color: #94a3b8; font-size: 9pt;")
        if info.get("yarn_orig_ctx") and effective_ctx > int(info["yarn_orig_ctx"]):
            parts.append(f"YaRN auto-enabled (orig {info['yarn_orig_ctx']:,})")
        self.lbl_kv_preview.setText("  ·  ".join(parts))

    def _populate_models_table(self) -> None:
        models = list(self.catalog["models"].items())
        self.tbl_models.setRowCount(len(models))
        for row, (model_id, info) in enumerate(models):
            downloaded = is_model_downloaded(info)
            self.tbl_models.setItem(row, 0, QTableWidgetItem(f"{model_id}  <{info['recommended_tag']}>"))
            self.tbl_models.setItem(row, 1, QTableWidgetItem(f"{info['size_gb']:.2f} GB"))
            max_ctx = info.get("max_ctx", info["default_ctx"])
            self.tbl_models.setItem(row, 2, QTableWidgetItem(f"{info['default_ctx']:,} / {max_ctx:,}"))
            st_item = QTableWidgetItem("Downloaded" if downloaded else "Available")
            st_item.setForeground(QColor("#4ade80" if downloaded else "#94a3b8"))
            self.tbl_models.setItem(row, 3, st_item)

            if downloaded:
                btn = QPushButton("Remove")
                btn.setObjectName("dangerBtn")
                btn.clicked.connect(lambda _checked=False, mid=model_id: self.on_remove_model(mid))
            else:
                btn = QPushButton("Download")
                btn.setObjectName("accentBtn")
                btn.clicked.connect(lambda _checked=False, mid=model_id: self.on_download_model(mid))
            btn.setEnabled(not self.busy)
            self.tbl_models.setCellWidget(row, 4, btn)

    def refresh_state(self) -> None:
        total_ram, avail_ram = manage.get_system_ram_gb()
        self.card_ram[1].setText(f"{avail_ram:.1f} / {total_ram:.1f} GiB free")

        engine = manage.find_llama_server()
        self.lbl_engine.setText(f"Engine: {engine.parent.name}" if engine else "Engine: NOT INSTALLED")

        pid = manage.read_pid()
        running = pid is not None
        self.last_running = running

        if running:
            meta: dict[str, Any] = {}
            if manage.META_FILE.exists():
                try:
                    meta = json.loads(manage.META_FILE.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    pass
            host = meta.get("host", manage.DEFAULT_HOST)
            port = meta.get("port", manage.DEFAULT_PORT)
            ctx = meta.get("ctx", "?")
            ctx_str = f"{int(ctx):,}" if isinstance(ctx, int) or str(ctx).isdigit() else str(ctx)
            kv = meta.get("kv_type", "q8_0")
            np_val = meta.get("parallel", 1)
            self.card_endpoint[1].setText(f"http://{host}:{port}/v1")
            self.card_context[1].setText(f"{ctx_str} · {kv} · np={np_val}")
            if not self.busy:
                self.status_badge.setText(f"RUNNING ({pid})")
                self.status_badge.setStyleSheet(BADGE_STYLES["ok"])
                self.btn_toggle.setText("Turn OFF Server")
                self.btn_toggle.setObjectName("powerOff")
                self._repolish(self.btn_toggle)
            if self.tray:
                self.tray.setIcon(make_status_icon(True))
                self.tray.setToolTip(f"Uncensored AI: RUNNING ({meta.get('model_id', '?')})")
                self.act_tray_toggle.setText("Turn OFF Server")
            self.setWindowIcon(make_status_icon(True))
        else:
            self.card_endpoint[1].setText("Offline")
            self.card_context[1].setText("—")
            if not self.busy:
                self.status_badge.setText("STOPPED")
                self.status_badge.setStyleSheet(BADGE_STYLES["err"])
                self.btn_toggle.setText("Turn ON Server")
                self.btn_toggle.setObjectName("powerOn")
                self._repolish(self.btn_toggle)
            if self.tray:
                self.tray.setIcon(make_status_icon(False))
                self.tray.setToolTip("Uncensored AI: STOPPED")
                self.act_tray_toggle.setText("Turn ON Server")
            self.setWindowIcon(make_status_icon(False))

        self.btn_restart.setEnabled(running and not self.busy)
        self.btn_test.setEnabled(running and not self.busy)
        self.btn_toggle.setEnabled(not self.busy)
        self.btn_install_engine.setEnabled(not self.busy)
        self.btn_sync_oc.setEnabled(not self.busy)

        self._refresh_log_tail()
        self._update_kv_preview()

    def _repolish(self, widget: QWidget) -> None:
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def _refresh_log_tail(self) -> None:
        if not manage.LOG_FILE.exists():
            return
        try:
            mtime = manage.LOG_FILE.stat().st_mtime
            if mtime == self._last_log_mtime:
                return
            self._last_log_mtime = mtime
            lines = manage.LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
            self.txt_log.setPlainText("\n".join(lines[-120:]))
            sb = self.txt_log.verticalScrollBar()
            sb.setValue(sb.maximum())
        except OSError:
            pass

    def _run_commands(self, label: str, commands: list[list[str]], badge_text: str) -> None:
        if self.busy:
            return
        self.busy = True
        self.status_badge.setText(badge_text)
        self.status_badge.setStyleSheet(BADGE_STYLES["warn"])
        self.btn_toggle.setEnabled(False)
        self.btn_restart.setEnabled(False)
        self.btn_test.setEnabled(False)
        self.btn_install_engine.setEnabled(False)
        self.btn_sync_oc.setEnabled(False)
        self.tabs.setCurrentIndex(0)
        self.txt_activity.appendPlainText(f"\n=== {label} ===")

        self.worker = CommandWorker(label, commands, self)
        self.worker.output.connect(self.txt_activity.appendPlainText)
        self.worker.finished_cmd.connect(self._on_worker_done)
        self.worker.start()

    def _on_worker_done(self, label: str, rc: int) -> None:
        self.busy = False
        self.worker = None
        if rc == 0:
            self.txt_activity.appendPlainText(f"[ok] {label} finished.")
        else:
            self.txt_activity.appendPlainText(f"[error] {label} failed (exit code {rc}).")
            QMessageBox.warning(self, "Uncensored AI Control", f"{label} failed (exit code {rc}).\nCheck the Activity tab for details.")
        self._populate_models_table()
        self.refresh_state()

    def _start_commands(self) -> list[list[str]]:
        model_id = str(self.combo_model.currentData())
        info = self.catalog["models"][model_id]
        cmds: list[list[str]] = []
        if not manage.find_llama_server():
            cmds.append(["install-engine"])
        if not is_model_downloaded(info):
            cmds.append(["download", model_id])

        start_args = [
            "start", model_id,
            "--ctx", str(self.combo_ctx.currentData()),
            "--kv-type", str(self.combo_kv.currentData()),
        ]
        if self.chk_no_think.isChecked():
            start_args.append("--no-think")
        if self.chk_safe_fp16.isChecked():
            start_args.append("--safe-fp16")
        cmds.append(start_args)

        if self.chk_sync_oc.isChecked():
            cmds.append(["configure-opencode", "--sync-running"])
        return cmds

    def on_toggle_server(self) -> None:
        if manage.read_pid() is not None:
            self._run_commands("Turn OFF Server", [["stop"]], "STOPPING...")
        else:
            self._run_commands("Turn ON Server", self._start_commands(), "STARTING...")

    def on_restart_server(self) -> None:
        self._run_commands("Restart Server", self._start_commands(), "RESTARTING...")

    def on_test_server(self) -> None:
        self._run_commands("Smoke Test", [["test"]], "TESTING...")

    def on_install_engine(self) -> None:
        self._run_commands("Install / Update Engine", [["install-engine"]], "INSTALLING...")

    def on_sync_opencode(self) -> None:
        self._run_commands("Sync OpenCode Config", [["configure-opencode", "--sync-running"]], "SYNCING...")

    def on_download_model(self, model_id: str) -> None:
        self._run_commands(f"Download {model_id}", [["download", model_id]], "DOWNLOADING...")

    def on_remove_model(self, model_id: str) -> None:
        reply = QMessageBox.question(
            self,
            "Remove Model",
            f"Delete the downloaded GGUF file for '{model_id}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._run_commands(f"Remove {model_id}", [["remove-model", model_id]], "REMOVING...")

    def on_apply_recommended(self) -> None:
        self.combo_model.setCurrentIndex(self.combo_model.findData("qwen3.5-9b-abliterated"))
        self.combo_ctx.setCurrentIndex(self.combo_ctx.findData("128k"))
        self.combo_kv.setCurrentIndex(self.combo_kv.findData("q8_0"))
        self.chk_no_think.setChecked(True)
        self.chk_sync_oc.setChecked(True)
        self.chk_safe_fp16.setChecked(False)
        self.txt_activity.appendPlainText("[info] Applied recommended preset: qwen3.5-9b-abliterated · 128K · q8_0 · no-think.")


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Uncensored AI Control")
    app.setDesktopFileName("uncensored-ai-control")
    app.setStyleSheet(DARK_STYLESHEET)
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
