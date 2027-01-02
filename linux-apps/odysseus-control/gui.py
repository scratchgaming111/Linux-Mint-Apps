#!/usr/bin/env python3
"""PyQt6 desktop & system-tray control panel for Odysseus and Ajax-9B."""

from __future__ import annotations

import argparse
import fcntl
import os
import sys
import webbrowser
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSystemTrayIcon,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

__version__ = "1.0.0"

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import backend  # noqa: E402

LOCK_FILE = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / f"odysseus-control-{os.getuid()}.lock"

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #161822;
    color: #e2e8f0;
    font-family: "Inter", "Cantarell", "Noto Sans", "DejaVu Sans", sans-serif;
    font-size: 10pt;
}
QLabel#title {
    color: #f8fafc;
    font-size: 15pt;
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
QLabel#warn {
    color: #fbbf24;
    font-size: 9pt;
}
QLabel#cardTitle {
    color: #94a3b8;
    font-size: 8pt;
    font-weight: 600;
}
QLabel#cardValue {
    color: #f8fafc;
    font-size: 11.5pt;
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
    padding: 14px 12px 12px 12px;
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
QComboBox QAbstractItemView {
    background-color: #141722;
    border: 1px solid #333b54;
    selection-background-color: #2d3a5c;
    color: #e2e8f0;
}
QPushButton {
    background-color: #24293b;
    border: 1px solid #363e59;
    border-radius: 7px;
    padding: 8px 14px;
    color: #e2e8f0;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #2d354c;
    border-color: #7aa2f7;
}
QPushButton:disabled {
    color: #64748b;
    background-color: #1a1d28;
    border-color: #262b3b;
}
QPushButton#primaryStart {
    background-color: #1f4d3a;
    border: 1px solid #4ade80;
    color: #dcfce7;
}
QPushButton#primaryStart:hover {
    background-color: #266048;
}
QPushButton#primaryStop {
    background-color: #54232d;
    border: 1px solid #fb7185;
    color: #ffe4e6;
}
QPushButton#primaryStop:hover {
    background-color: #6b2b38;
}
QPushButton#accent {
    background-color: #233863;
    border: 1px solid #7aa2f7;
    color: #dbeafe;
}
QPushButton#accent:hover {
    background-color: #2d477d;
}
QCheckBox {
    spacing: 8px;
    color: #e2e8f0;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #3e4766;
    background-color: #141722;
}
QCheckBox::indicator:checked {
    background-color: #7aa2f7;
    border-color: #7dcfff;
}
QProgressBar {
    background-color: #141722;
    border: 1px solid #2d3348;
    border-radius: 5px;
    height: 10px;
    text-align: center;
    font-size: 7.5pt;
    color: #f8fafc;
}
QProgressBar::chunk {
    background-color: #7aa2f7;
    border-radius: 4px;
}
QTabWidget::pane {
    border: 1px solid #2d3348;
    border-radius: 8px;
    background-color: #161822;
}
QTabBar::tab {
    background-color: #1e2230;
    color: #94a3b8;
    border: 1px solid #2d3348;
    border-bottom: none;
    padding: 7px 16px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 4px;
}
QTabBar::tab:selected {
    background-color: #161822;
    color: #7dcfff;
    font-weight: 600;
}
QPlainTextEdit {
    background-color: #0f1118;
    border: 1px solid #2d3348;
    border-radius: 6px;
    color: #cbd5e1;
    font-family: "JetBrains Mono", "Fira Code", "DejaVu Sans Mono", monospace;
    font-size: 9pt;
    padding: 8px;
}
"""


def make_tray_icon(dot_color: str) -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#1e2230"))
    p.setPen(QPen(QColor("#2d3348"), 3))
    p.drawRoundedRect(3, 3, 58, 58, 16, 16)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("#7dcfff"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawArc(16, 16, 32, 32, 130 * 16, 280 * 16)
    p.drawLine(32, 12, 32, 30)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(dot_color))
    p.drawEllipse(25, 42, 14, 14)
    p.end()
    return QIcon(pix)


class Worker(QThread):
    finished_msg = pyqtSignal(bool, str)

    def __init__(self, fn: Callable[[], tuple[bool, str]]) -> None:
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            ok, msg = self._fn()
        except Exception as exc:
            ok, msg = False, str(exc)
        self.finished_msg.emit(ok, msg)


class MainWindow(QMainWindow):
    def __init__(self, start_hidden: bool = False) -> None:
        super().__init__()
        self.settings = backend.load_settings()
        self.workers: list[Worker] = []
        self._busy = False
        self._quitting = False
        self._last_icon_color = ""

        self.setWindowTitle("Odysseus & Ajax Control")
        self.setWindowIcon(make_tray_icon("#94a3b8"))
        self.resize(780, 650)
        self.setMinimumSize(680, 560)

        self._build_ui()
        self._build_tray()
        self._load_settings_into_ui()

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.refresh_status)
        self.refresh_timer.start(2500)
        self.refresh_status()

        if start_hidden and self.tray is not None:
            self.hide()
        else:
            self.show()

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(16, 14, 16, 14)
        main_layout.setSpacing(12)

        # Header
        header = QFrame()
        header.setObjectName("headerBar")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(16, 12, 16, 12)
        title_box = QVBoxLayout()
        title_lbl = QLabel("Odysseus & Ajax Control")
        title_lbl.setObjectName("title")
        sub_lbl = QLabel(f"Local AI Control Panel  ·  Intel Arc Vulkan  ·  v{__version__}")
        sub_lbl.setObjectName("subtitle")
        title_box.addWidget(title_lbl)
        title_box.addWidget(sub_lbl)
        hl.addLayout(title_box)
        hl.addStretch()

        self.status_banner = QLabel("Ready")
        self.status_banner.setObjectName("muted")
        hl.addWidget(self.status_banner)
        main_layout.addWidget(header)

        # Stat cards row
        cards = QHBoxLayout()
        cards.setSpacing(10)

        self.ajax_card_val = QLabel("Stopped")
        self.ajax_card_val.setObjectName("cardValue")
        self.ajax_card_sub = QLabel("http://127.0.0.1:8080/v1")
        self.ajax_card_sub.setObjectName("muted")
        cards.addWidget(self._make_stat_card("AJAX-9B MODEL", self.ajax_card_val, self.ajax_card_sub))

        self.ody_card_val = QLabel("Stopped")
        self.ody_card_val.setObjectName("cardValue")
        self.ody_card_sub = QLabel("http://127.0.0.1:7000")
        self.ody_card_sub.setObjectName("muted")
        cards.addWidget(self._make_stat_card("ODYSSEUS WORKSPACE", self.ody_card_val, self.ody_card_sub))

        self.ram_card_val = QLabel("-- / -- GiB")
        self.ram_card_val.setObjectName("cardValue")
        self.ram_bar = QProgressBar()
        self.ram_bar.setRange(0, 100)
        self.ram_bar.setFormat("%p%")
        cards.addWidget(self._make_stat_card("SYSTEM RAM", self.ram_card_val, self.ram_bar))
        main_layout.addLayout(cards)

        # Tabs
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_control_tab(), "Controls")
        self.tabs.addTab(self._build_logs_tab(), "Live Logs")
        self.tabs.addTab(self._build_test_tab(), "Health & Test")
        main_layout.addWidget(self.tabs, 1)

    def _make_stat_card(self, title: str, value_lbl: QLabel, bottom_widget: QWidget) -> QFrame:
        card = QFrame()
        card.setObjectName("statCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(4)
        t = QLabel(title)
        t.setObjectName("cardTitle")
        cl.addWidget(t)
        cl.addWidget(value_lbl)
        cl.addWidget(bottom_widget)
        return card

    def _build_control_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        # Ajax-9B group
        ajax_grp = QGroupBox("Ajax-9B Model (llama.cpp Vulkan + Mandatory LoRA)")
        ag = QVBoxLayout(ajax_grp)
        ag.setSpacing(10)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        grid.addWidget(QLabel("Context Window:"), 0, 0)
        self.ctx_combo = QComboBox()
        for label, ctx_val, _kv in backend.CONTEXT_PRESETS:
            self.ctx_combo.addItem(label, ctx_val)
        self.ctx_combo.currentIndexChanged.connect(self._on_ctx_or_opt_changed)
        grid.addWidget(self.ctx_combo, 0, 1)

        grid.addWidget(QLabel("KV Cache Quant:"), 0, 2)
        self.kv_combo = QComboBox()
        self.kv_combo.addItem("q8_0 (Balanced)", "q8_0")
        self.kv_combo.addItem("q4_0 (Lowest RAM)", "q4_0")
        self.kv_combo.addItem("f16 (Unquantized)", "f16")
        self.kv_combo.currentIndexChanged.connect(self._on_ctx_or_opt_changed)
        grid.addWidget(self.kv_combo, 0, 3)
        ag.addLayout(grid)

        self.ram_est_lbl = QLabel("")
        self.ram_est_lbl.setObjectName("muted")
        ag.addWidget(self.ram_est_lbl)

        opts = QHBoxLayout()
        self.chk_no_think = QCheckBox("Disable <think> (faster)")
        self.chk_vision = QCheckBox("Vision (mmproj, +0.9G)")
        self.chk_mtp = QCheckBox("Draft MTP (exp.)")
        self.chk_safe_fp16 = QCheckBox("Arc Safe FP16")
        for chk in (self.chk_no_think, self.chk_vision, self.chk_mtp, self.chk_safe_fp16):
            chk.stateChanged.connect(self._on_ctx_or_opt_changed)
            opts.addWidget(chk)
        ag.addLayout(opts)

        ajax_btns = QHBoxLayout()
        self.btn_ajax_toggle = QPushButton("Turn On Ajax-9B")
        self.btn_ajax_toggle.setObjectName("primaryStart")
        self.btn_ajax_toggle.clicked.connect(self.toggle_ajax)

        self.btn_ajax_apply = QPushButton("Apply Context / Restart Ajax")
        self.btn_ajax_apply.setObjectName("accent")
        self.btn_ajax_apply.clicked.connect(self.apply_and_restart_ajax)

        self.btn_sync_opencode = QPushButton("Sync OpenCode Config")
        self.btn_sync_opencode.clicked.connect(self.sync_opencode_now)

        ajax_btns.addWidget(self.btn_ajax_toggle, 2)
        ajax_btns.addWidget(self.btn_ajax_apply, 2)
        ajax_btns.addWidget(self.btn_sync_opencode, 1)
        ag.addLayout(ajax_btns)
        layout.addWidget(ajax_grp)

        # Odysseus group
        ody_grp = QGroupBox("Odysseus AI Workspace (Self-Hosted Web UI)")
        og = QHBoxLayout(ody_grp)
        self.btn_ody_toggle = QPushButton("Turn On Odysseus")
        self.btn_ody_toggle.setObjectName("primaryStart")
        self.btn_ody_toggle.clicked.connect(self.toggle_odysseus)

        self.btn_ody_open = QPushButton("Open in Browser")
        self.btn_ody_open.setObjectName("accent")
        self.btn_ody_open.clicked.connect(self.open_odysseus_ui)

        self.btn_both_start = QPushButton("Start Both")
        self.btn_both_start.clicked.connect(self.start_both)

        self.btn_both_stop = QPushButton("Stop Both")
        self.btn_both_stop.clicked.connect(self.stop_both)

        og.addWidget(self.btn_ody_toggle, 2)
        og.addWidget(self.btn_ody_open, 2)
        og.addWidget(self.btn_both_start, 1)
        og.addWidget(self.btn_both_stop, 1)
        layout.addWidget(ody_grp)

        # System integration group
        sys_grp = QGroupBox("Always-Available Controls")
        sg = QHBoxLayout(sys_grp)
        self.chk_autostart = QCheckBox("Start in tray when I log in")
        self.chk_autostart.stateChanged.connect(self._on_autostart_changed)
        self.chk_tray_close = QCheckBox("Keep running in tray when closed")
        self.chk_tray_close.stateChanged.connect(self._save_ui_settings)
        self.chk_auto_sync = QCheckBox("Auto-sync OpenCode v2 config")
        self.chk_auto_sync.stateChanged.connect(self._save_ui_settings)
        sg.addWidget(self.chk_autostart)
        sg.addWidget(self.chk_tray_close)
        sg.addWidget(self.chk_auto_sync)
        layout.addWidget(sys_grp)

        layout.addStretch()
        return tab

    def _build_logs_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        top = QHBoxLayout()
        top.addWidget(QLabel("Service Log:"))
        self.log_selector = QComboBox()
        self.log_selector.addItem("Ajax-9B (llama-server)", "ajax")
        self.log_selector.addItem("Odysseus (uvicorn)", "odysseus")
        self.log_selector.currentIndexChanged.connect(self._refresh_logs)
        top.addWidget(self.log_selector)
        top.addStretch()
        btn_ref = QPushButton("Refresh")
        btn_ref.clicked.connect(self._refresh_logs)
        top.addWidget(btn_ref)
        layout.addLayout(top)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        layout.addWidget(self.log_view, 1)
        return tab

    def _build_test_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        top = QHBoxLayout()
        self.btn_run_test = QPushButton("Run Smoke Test (Ajax + Odysseus + OpenCode)")
        self.btn_run_test.setObjectName("accent")
        self.btn_run_test.clicked.connect(self.run_test)
        top.addWidget(self.btn_run_test)
        top.addStretch()
        layout.addLayout(top)
        self.test_out = QPlainTextEdit()
        self.test_out.setReadOnly(True)
        self.test_out.setPlaceholderText("Click 'Run Smoke Test' to check live chat speed, Odysseus, and OpenCode config.")
        layout.addWidget(self.test_out, 1)
        return tab

    def _build_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = None
            return
        self.tray = QSystemTrayIcon(make_tray_icon("#94a3b8"), self)
        self.tray.setToolTip("Odysseus & Ajax Control")
        menu = QMenu()

        act_show = QAction("Open Control Panel", self)
        act_show.triggered.connect(self.show_and_raise)
        menu.addAction(act_show)
        menu.addSeparator()

        self.tray_act_ajax = QAction("Turn On Ajax-9B", self)
        self.tray_act_ajax.triggered.connect(self.toggle_ajax)
        menu.addAction(self.tray_act_ajax)

        ctx_menu = QMenu("Ajax Context Window", self)
        self.tray_ctx_actions: dict[int, QAction] = {}
        for label, ctx_val, kv in backend.CONTEXT_PRESETS:
            act = QAction(label, self, checkable=True)
            act.triggered.connect(lambda _c, c=ctx_val, k=kv: self._tray_set_context(c, k))
            ctx_menu.addAction(act)
            self.tray_ctx_actions[ctx_val] = act
        menu.addMenu(ctx_menu)

        self.tray_act_ody = QAction("Turn On Odysseus", self)
        self.tray_act_ody.triggered.connect(self.toggle_odysseus)
        menu.addAction(self.tray_act_ody)

        act_open = QAction("Open Odysseus in Browser", self)
        act_open.triggered.connect(self.open_odysseus_ui)
        menu.addAction(act_open)

        menu.addSeparator()
        act_start_all = QAction("Start Both", self)
        act_start_all.triggered.connect(self.start_both)
        act_stop_all = QAction("Stop Both", self)
        act_stop_all.triggered.connect(self.stop_both)
        menu.addAction(act_start_all)
        menu.addAction(act_stop_all)

        menu.addSeparator()
        act_quit = QAction("Quit Control Panel", self)
        act_quit.triggered.connect(self.quit_app)
        menu.addAction(act_quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self.show_and_raise()

    def show_and_raise(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _load_settings_into_ui(self) -> None:
        for w in (
            self.ctx_combo,
            self.kv_combo,
            self.chk_no_think,
            self.chk_vision,
            self.chk_mtp,
            self.chk_safe_fp16,
            self.chk_autostart,
            self.chk_tray_close,
            self.chk_auto_sync,
        ):
            w.blockSignals(True)

        idx = self.ctx_combo.findData(int(self.settings["ctx"]))
        self.ctx_combo.setCurrentIndex(idx if idx >= 0 else 2)
        kidx = self.kv_combo.findData(self.settings["kv_type"])
        self.kv_combo.setCurrentIndex(kidx if kidx >= 0 else 0)
        self.chk_no_think.setChecked(bool(self.settings["no_think"]))
        self.chk_vision.setChecked(bool(self.settings["vision"]))
        self.chk_mtp.setChecked(bool(self.settings["mtp"]))
        self.chk_safe_fp16.setChecked(bool(self.settings["safe_fp16"]))
        self.chk_autostart.setChecked(bool(self.settings["autostart"]))
        self.chk_tray_close.setChecked(bool(self.settings["minimize_to_tray"]))
        self.chk_auto_sync.setChecked(bool(self.settings["sync_opencode"]))

        for w in (
            self.ctx_combo,
            self.kv_combo,
            self.chk_no_think,
            self.chk_vision,
            self.chk_mtp,
            self.chk_safe_fp16,
            self.chk_autostart,
            self.chk_tray_close,
            self.chk_auto_sync,
        ):
            w.blockSignals(False)
        self._update_ram_estimate()

    def _save_ui_settings(self) -> None:
        self.settings["ctx"] = int(self.ctx_combo.currentData())
        self.settings["kv_type"] = str(self.kv_combo.currentData())
        self.settings["no_think"] = self.chk_no_think.isChecked()
        self.settings["vision"] = self.chk_vision.isChecked()
        self.settings["mtp"] = self.chk_mtp.isChecked()
        self.settings["safe_fp16"] = self.chk_safe_fp16.isChecked()
        self.settings["minimize_to_tray"] = self.chk_tray_close.isChecked()
        self.settings["sync_opencode"] = self.chk_auto_sync.isChecked()
        backend.save_settings(self.settings)

    def _on_ctx_or_opt_changed(self) -> None:
        # Auto-suggest q4_0 for 128K/256K to keep unified RAM viable
        ctx = int(self.ctx_combo.currentData())
        if ctx >= 131072 and self.kv_combo.currentData() == "f16":
            self.kv_combo.setCurrentIndex(self.kv_combo.findData("q4_0"))
        self._save_ui_settings()
        self._update_ram_estimate()

    def _on_autostart_changed(self) -> None:
        enabled = self.chk_autostart.isChecked()
        backend.set_autostart(enabled)
        self.settings["autostart"] = enabled
        backend.save_settings(self.settings)
        self.status_banner.setText("Autostart enabled" if enabled else "Autostart disabled")

    def _update_ram_estimate(self) -> None:
        ctx = int(self.ctx_combo.currentData())
        kv = str(self.kv_combo.currentData())
        est = backend.estimate_ajax_ram_gb(ctx, kv, self.chk_vision.isChecked(), self.chk_mtp.isChecked())
        total, _used, _avail = backend.get_ram_info()
        if est > total * 0.72:
            self.ram_est_lbl.setObjectName("warn")
            self.ram_est_lbl.setText(
                f"Estimated Ajax footprint: ~{est:.1f} GiB  ·  Tight on {total:.1f} GiB RAM — close browsers/apps first or pick q4_0 KV"
            )
        else:
            self.ram_est_lbl.setObjectName("muted")
            self.ram_est_lbl.setText(
                f"Estimated Ajax footprint: ~{est:.1f} GiB  (ctx={ctx:,}, kv={kv}, Vulkan -ngl 99)"
            )
        self.ram_est_lbl.style().unpolish(self.ram_est_lbl)
        self.ram_est_lbl.style().polish(self.ram_est_lbl)

    def _tray_set_context(self, ctx: int, kv: str) -> None:
        self.ctx_combo.setCurrentIndex(self.ctx_combo.findData(ctx))
        self.kv_combo.setCurrentIndex(self.kv_combo.findData(kv))
        self._save_ui_settings()
        if backend.get_ajax_pid():
            self.apply_and_restart_ajax()
        elif self.settings.get("sync_opencode", True):
            ok, msg = backend.sync_opencode_config(self.settings)
            self.status_banner.setText(msg)

    def _run_async(self, label: str, fn: Callable[[], tuple[bool, str]], on_done: Callable[[bool, str], None] | None = None) -> None:
        if self._busy:
            return
        self._busy = True
        self._set_buttons_enabled(False)
        self.status_banner.setText(label)
        worker = Worker(fn)

        def _finish(ok: bool, msg: str) -> None:
            self._busy = False
            self._set_buttons_enabled(True)
            self.status_banner.setText(msg.splitlines()[0][:80])
            if on_done:
                on_done(ok, msg)
            elif not ok:
                QMessageBox.warning(self, "Action Failed", msg)
            if self.tray and not self.isVisible():
                self.tray.showMessage("Odysseus & Ajax Control", msg.splitlines()[0], QSystemTrayIcon.MessageIcon.Information if ok else QSystemTrayIcon.MessageIcon.Warning, 3000)
            self.refresh_status()

        worker.finished_msg.connect(_finish)
        self.workers.append(worker)
        worker.start()

    def _set_buttons_enabled(self, enabled: bool) -> None:
        for b in (
            self.btn_ajax_toggle,
            self.btn_ajax_apply,
            self.btn_sync_opencode,
            self.btn_ody_toggle,
            self.btn_both_start,
            self.btn_both_stop,
            self.btn_run_test,
        ):
            b.setEnabled(enabled)

    def toggle_ajax(self) -> None:
        if backend.get_ajax_pid():
            self._run_async("Stopping Ajax-9B...", backend.stop_ajax)
        else:
            self._save_ui_settings()
            cfg = dict(self.settings)
            self._run_async(f"Loading Ajax-9B (ctx={cfg['ctx']:,})...", lambda: backend.start_ajax(cfg))

    def apply_and_restart_ajax(self) -> None:
        self._save_ui_settings()
        cfg = dict(self.settings)
        self._run_async(f"Restarting Ajax-9B (ctx={cfg['ctx']:,})...", lambda: backend.start_ajax(cfg))

    def sync_opencode_now(self) -> None:
        self._save_ui_settings()
        ok, msg = backend.sync_opencode_config(self.settings)
        self.status_banner.setText(msg)
        if not ok:
            QMessageBox.warning(self, "OpenCode Sync", msg)

    def toggle_odysseus(self) -> None:
        if backend.get_odysseus_pid():
            self._run_async("Stopping Odysseus...", backend.stop_odysseus)
        else:
            cfg = dict(self.settings)
            self._run_async("Starting Odysseus...", lambda: backend.start_odysseus(cfg))

    def start_both(self) -> None:
        self._save_ui_settings()
        cfg = dict(self.settings)

        def _do() -> tuple[bool, str]:
            ok1, m1 = backend.start_odysseus(cfg)
            ok2, m2 = backend.start_ajax(cfg)
            return (ok1 and ok2), f"{m1}\n{m2}"

        self._run_async("Starting Odysseus + Ajax-9B...", _do)

    def stop_both(self) -> None:
        def _do() -> tuple[bool, str]:
            ok1, m1 = backend.stop_ajax()
            ok2, m2 = backend.stop_odysseus()
            return (ok1 and ok2), f"{m1}\n{m2}"

        self._run_async("Stopping both services...", _do)

    def open_odysseus_ui(self) -> None:
        url = f"http://{self.settings['odysseus_host']}:{self.settings['odysseus_port']}"
        webbrowser.open(url)

    def run_test(self) -> None:
        self.test_out.setPlainText("Running live smoke tests (this takes ~10-25s on Vulkan)...")
        cfg = dict(self.settings)
        self._run_async(
            "Running smoke test...",
            lambda: (True, backend.run_smoke_test(cfg)),
            on_done=lambda _ok, msg: self.test_out.setPlainText(msg),
        )

    def _refresh_logs(self) -> None:
        kind = self.log_selector.currentData()
        path = backend.AJAX_LOG_FILE if kind == "ajax" else backend.ODYSSEUS_LOG_FILE
        bar = self.log_view.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum() - 10
        self.log_view.setPlainText(backend.tail_log(path, 150))
        if at_bottom:
            bar.setValue(bar.maximum())

    def refresh_status(self) -> None:
        ajax_pid = backend.get_ajax_pid()
        ajax_ok = bool(ajax_pid) and backend.check_ajax_health(
            self.settings["ajax_host"], int(self.settings["ajax_port"])
        )
        if ajax_pid:
            meta = backend.read_ajax_meta()
            ctx_lbl = f"{meta.get('ctx', '?'):,}" if isinstance(meta.get("ctx"), int) else str(meta.get("ctx", "?"))
            kv_lbl = meta.get("kv_type", "?")
            self.ajax_card_val.setText("Running" if ajax_ok else "Loading...")
            self.ajax_card_val.setStyleSheet(f"color: {'#4ade80' if ajax_ok else '#fbbf24'};")
            self.ajax_card_sub.setText(f"PID {ajax_pid}  ·  ctx={ctx_lbl}  ·  kv={kv_lbl}")
            self.btn_ajax_toggle.setText("Turn Off Ajax-9B")
            self.btn_ajax_toggle.setObjectName("primaryStop")
        else:
            self.ajax_card_val.setText("Stopped")
            self.ajax_card_val.setStyleSheet("color: #94a3b8;")
            self.ajax_card_sub.setText(f"http://{self.settings['ajax_host']}:{self.settings['ajax_port']}/v1")
            self.btn_ajax_toggle.setText("Turn On Ajax-9B")
            self.btn_ajax_toggle.setObjectName("primaryStart")
        self.btn_ajax_toggle.style().unpolish(self.btn_ajax_toggle)
        self.btn_ajax_toggle.style().polish(self.btn_ajax_toggle)

        ody_pid = backend.get_odysseus_pid()
        ody_ok = bool(ody_pid) and backend.check_odysseus_health(
            self.settings["odysseus_host"], int(self.settings["odysseus_port"])
        )
        if ody_pid:
            self.ody_card_val.setText("Running" if ody_ok else "Starting...")
            self.ody_card_val.setStyleSheet(f"color: {'#4ade80' if ody_ok else '#fbbf24'};")
            self.ody_card_sub.setText(f"PID {ody_pid}  ·  http://{self.settings['odysseus_host']}:{self.settings['odysseus_port']}")
            self.btn_ody_toggle.setText("Turn Off Odysseus")
            self.btn_ody_toggle.setObjectName("primaryStop")
        else:
            self.ody_card_val.setText("Stopped")
            self.ody_card_val.setStyleSheet("color: #94a3b8;")
            self.ody_card_sub.setText(f"http://{self.settings['odysseus_host']}:{self.settings['odysseus_port']}")
            self.btn_ody_toggle.setText("Turn On Odysseus")
            self.btn_ody_toggle.setObjectName("primaryStart")
        self.btn_ody_toggle.style().unpolish(self.btn_ody_toggle)
        self.btn_ody_toggle.style().polish(self.btn_ody_toggle)

        total, used, avail = backend.get_ram_info()
        pct = int((used / total) * 100) if total > 0 else 0
        self.ram_card_val.setText(f"{used:.1f} / {total:.1f} GiB  ({avail:.1f} free)")
        self.ram_bar.setValue(pct)
        chunk_color = "#fb7185" if pct >= 90 else "#fbbf24" if pct >= 80 else "#7aa2f7"
        self.ram_bar.setStyleSheet(f"QProgressBar::chunk {{ background-color: {chunk_color}; border-radius: 4px; }}")

        if self.tray:
            self.tray_act_ajax.setText("Turn Off Ajax-9B" if ajax_pid else "Turn On Ajax-9B")
            self.tray_act_ody.setText("Turn Off Odysseus" if ody_pid else "Turn On Odysseus")
            cur_ctx = int(self.settings["ctx"])
            for c_val, act in self.tray_ctx_actions.items():
                act.setChecked(c_val == cur_ctx)
            color = "#4ade80" if (ajax_ok and ody_ok) else "#7dcfff" if ajax_ok else "#fbbf24" if ody_ok else "#64748b"
            if color != self._last_icon_color:
                self._last_icon_color = color
                icon = make_tray_icon(color)
                self.tray.setIcon(icon)
                self.setWindowIcon(icon)
            self.tray.setToolTip(
                f"Ajax-9B: {'ON' if ajax_ok else 'loading' if ajax_pid else 'OFF'} | "
                f"Odysseus: {'ON' if ody_ok else 'starting' if ody_pid else 'OFF'} | "
                f"RAM free: {avail:.1f} GiB"
            )

        if self.tabs.currentIndex() == 1:
            self._refresh_logs()

    def closeEvent(self, event) -> None:
        if not self._quitting and self.tray is not None and self.chk_tray_close.isChecked():
            event.ignore()
            self.hide()
            return
        super().closeEvent(event)

    def quit_app(self) -> None:
        self._quitting = True
        if self.tray:
            self.tray.hide()
        QApplication.quit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Odysseus & Ajax-9B desktop control panel")
    parser.add_argument("--tray", action="store_true", help="Start minimized to the system tray")
    parser.add_argument("--status", action="store_true", help="Print service status and exit")
    parser.add_argument("--start-ajax", action="store_true", help="Start Ajax-9B and exit")
    parser.add_argument("--stop-ajax", action="store_true", help="Stop Ajax-9B and exit")
    parser.add_argument("--start-odysseus", action="store_true", help="Start Odysseus and exit")
    parser.add_argument("--stop-odysseus", action="store_true", help="Stop Odysseus and exit")
    args = parser.parse_args(argv)

    cfg = backend.load_settings()
    if args.status:
        print(f"Ajax-9B PID: {backend.get_ajax_pid()}  healthy={backend.check_ajax_health(cfg['ajax_host'], int(cfg['ajax_port']))}")
        print(f"Odysseus PID: {backend.get_odysseus_pid()}  healthy={backend.check_odysseus_health(cfg['odysseus_host'], int(cfg['odysseus_port']))}")
        return 0
    if args.start_ajax:
        ok, msg = backend.start_ajax(cfg)
        print(msg)
        return 0 if ok else 1
    if args.stop_ajax:
        ok, msg = backend.stop_ajax()
        print(msg)
        return 0 if ok else 1
    if args.start_odysseus:
        ok, msg = backend.start_odysseus(cfg)
        print(msg)
        return 0 if ok else 1
    if args.stop_odysseus:
        ok, msg = backend.stop_odysseus()
        print(msg)
        return 0 if ok else 1

    # Single-instance guard so clicking the app menu icon doesn't duplicate tray icons
    lock_fh = LOCK_FILE.open("w", encoding="utf-8")
    try:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("Odysseus & Ajax Control is already running (check your system tray).")
        return 0

    app = QApplication(sys.argv)
    app.setApplicationName("Odysseus & Ajax Control")
    app.setDesktopFileName("odysseus-control")
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(DARK_STYLESHEET)

    window = MainWindow(start_hidden=args.tray)
    _keep = window  # keep reference alive
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
