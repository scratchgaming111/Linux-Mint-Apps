"""Main window for TimeStats desktop analytics application."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QDateTime, Qt, QTimer
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from ..autostart import is_autostart_enabled, start_daemon_background
from ..config import APP_NAME, APP_VERSION, DEFAULT_CATEGORIES
from ..daemon import is_daemon_running
from ..db import Database
from ..stats_engine import format_duration
from .tabs.distributions_tab import DistributionsTab
from .tabs.graphs_tab import GraphsTab
from .tabs.hypothesis_tab import HypothesisTab
from .tabs.overview_tab import OverviewTab
from .tabs.settings_tab import SettingsTab
from .tabs.timeline_tab import TimelineTab
from .tabs.timeseries_tab import TimeSeriesTab
from .tabs.websites_tab import WebsitesTab
from .theme import APP_STYLESHEET, PALETTE


def _resolve_app_icon() -> QIcon:
    """Locate TimeStats SVG icon from installed share path or local repo packaging."""
    candidates = [
        Path("/usr/share/icons/hicolor/scalable/apps/timestats.svg"),
        Path(__file__).resolve().parents[3] / "packaging" / "usr" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "timestats.svg",
    ]
    for p in candidates:
        if p.is_file():
            return QIcon(str(p))
    return QIcon.fromTheme("utilities-system-monitor")


class MainWindow(QMainWindow):
    """Primary TimeStats statistical dashboard window."""

    def __init__(self, db: Database | None = None) -> None:
        super().__init__()
        self.db = db or Database()
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION} — Timeframe & Statistical Activity Analyzer")
        self.resize(1380, 860)
        self.setStyleSheet(APP_STYLESHEET)
        self.setWindowIcon(_resolve_app_icon())

        # Cached query state for smart lazy tab rendering
        self._dirty_tabs: set[int] = set()
        self._cached_sessions: list[dict[str, Any]] = []
        self._cached_open_intervals: list[dict[str, Any]] = []
        self._cached_site_intervals: list[dict[str, Any]] = []
        self._cached_goals: list[Any] = []
        self._cached_start_ts: float | None = None
        self._cached_end_ts: float | None = None
        self._cached_metric: str = "active_sec"

        # Ensure background tracker daemon is running if desired
        if self.db.get_setting("autorun_desired", "true") == "true":
            running, _, _ = is_daemon_running(self.db)
            if not running:
                start_daemon_background()

        central = QWidget()
        self.setCentralWidget(central)
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ------------------------------------------------------------------
        # Left Sidebar
        # ------------------------------------------------------------------
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(226)
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(12, 14, 12, 14)
        sb_lay.setSpacing(6)

        brand = QLabel(f"📊 {APP_NAME}")
        brand.setStyleSheet("font-size: 18px; font-weight: 800; color: #38bdf8;")
        sub_brand = QLabel(f"v{APP_VERSION} · Statistical Activity & Web Tracker")
        sub_brand.setStyleSheet("font-size: 11px; color: #94a3b8; margin-bottom: 10px;")
        sb_lay.addWidget(brand)
        sb_lay.addWidget(sub_brand)

        self._nav_buttons: list[QPushButton] = []
        nav_items = [
            "1. Overview & KPIs",
            "2. Graphs Studio",
            "3. Timeframes & Ledger",
            "4. Distributions & EDA",
            "5. Time Series & Markov",
            "6. Hypothesis & Correlation",
            "7. Websites & Domains",
            "8. Exports, Rules & Autorun",
        ]
        for idx, title in enumerate(nav_items):
            btn = QPushButton(title)
            btn.setObjectName("NavBtn")
            btn.setProperty("active", idx == 0)
            btn.clicked.connect(lambda _=False, i=idx: self._switch_tab(i))
            sb_lay.addWidget(btn)
            self._nav_buttons.append(btn)

        sb_lay.addStretch(1)

        # Daemon status card in sidebar footer
        status_card = QFrame()
        status_card.setObjectName("Card")
        sc_lay = QVBoxLayout(status_card)
        sc_lay.setContentsMargins(10, 10, 10, 10)
        sc_lay.setSpacing(4)
        self.daemon_lbl = QLabel("● Checking daemon...")
        self.daemon_lbl.setWordWrap(True)
        self.autorun_lbl = QLabel("Autorun: ...")
        self.autorun_lbl.setStyleSheet("font-size: 11px; color: #94a3b8;")
        self.live_ctx_lbl = QLabel("")
        self.live_ctx_lbl.setStyleSheet("font-size: 11px; color: #94a3b8;")
        self.live_ctx_lbl.setWordWrap(True)
        self.quick_start_btn = QPushButton("Start Tracker")
        self.quick_start_btn.clicked.connect(self._on_quick_start)
        sc_lay.addWidget(self.daemon_lbl)
        sc_lay.addWidget(self.autorun_lbl)
        sc_lay.addWidget(self.live_ctx_lbl)
        sc_lay.addWidget(self.quick_start_btn)
        sb_lay.addWidget(status_card)

        outer.addWidget(sidebar)

        # ------------------------------------------------------------------
        # Right Content Column (Top Filter Bar + Stacked Tabs)
        # ------------------------------------------------------------------
        right_col = QWidget()
        rc_lay = QVBoxLayout(right_col)
        rc_lay.setContentsMargins(0, 0, 0, 0)
        rc_lay.setSpacing(0)

        topbar = QFrame()
        topbar.setObjectName("TopBar")
        tb_lay = QHBoxLayout(topbar)
        tb_lay.setContentsMargins(12, 8, 12, 8)
        tb_lay.setSpacing(8)

        tb_lay.addWidget(QLabel("Timeframe:"))
        self.range_combo = QComboBox()
        self.range_combo.addItems([
            "Today",
            "Yesterday",
            "Last 7 Days",
            "Last 30 Days",
            "All Time",
            "Custom Range",
        ])
        self.range_combo.currentIndexChanged.connect(self._on_range_preset_changed)
        tb_lay.addWidget(self.range_combo)

        self.start_dt = QDateTimeEdit()
        self.start_dt.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.start_dt.setCalendarPopup(True)
        self.start_dt.setEnabled(False)
        self.start_dt.dateTimeChanged.connect(self.refresh_all)
        tb_lay.addWidget(self.start_dt)

        tb_lay.addWidget(QLabel("→"))
        self.end_dt = QDateTimeEdit()
        self.end_dt.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.end_dt.setCalendarPopup(True)
        self.end_dt.setEnabled(False)
        self.end_dt.dateTimeChanged.connect(self.refresh_all)
        tb_lay.addWidget(self.end_dt)

        tb_lay.addSpacing(8)
        tb_lay.addWidget(QLabel("Scope:"))
        self.scope_combo = QComboBox()
        self.scope_combo.addItems(["All Activity", "Websites Only", "Non-Browser Apps"])
        self.scope_combo.currentIndexChanged.connect(self.refresh_all)
        tb_lay.addWidget(self.scope_combo)

        tb_lay.addWidget(QLabel("Category:"))
        self.cat_combo = QComboBox()
        self.cat_combo.addItem("All Categories")
        self.cat_combo.addItems(DEFAULT_CATEGORIES)
        self.cat_combo.currentIndexChanged.connect(self.refresh_all)
        tb_lay.addWidget(self.cat_combo)

        self.excl_idle_chk = QCheckBox("Exclude Idle")
        self.excl_idle_chk.setChecked(True)
        self.excl_idle_chk.toggled.connect(self.refresh_all)
        tb_lay.addWidget(self.excl_idle_chk)

        tb_lay.addStretch(1)
        self.pause_refresh_btn = QPushButton("⏸ Pause Auto-Refresh")
        self.pause_refresh_btn.setCheckable(True)
        self.pause_refresh_btn.toggled.connect(self._on_pause_refresh_toggled)
        tb_lay.addWidget(self.pause_refresh_btn)

        refresh_btn = QPushButton("↻ Refresh")
        refresh_btn.setObjectName("PrimaryBtn")
        refresh_btn.clicked.connect(self.refresh_all)
        tb_lay.addWidget(refresh_btn)
        rc_lay.addWidget(topbar)

        # Stacked Tabs
        self.stack = QStackedWidget()
        self.overview_tab = OverviewTab()
        self.graphs_tab = GraphsTab()
        self.timeline_tab = TimelineTab(db=self.db, on_rules_changed=self.refresh_all)
        self.distributions_tab = DistributionsTab()
        self.timeseries_tab = TimeSeriesTab()
        self.hypothesis_tab = HypothesisTab()
        self.websites_tab = WebsitesTab(db=self.db, on_rules_changed=self.refresh_all)
        self.settings_tab = SettingsTab(self.db, self.refresh_all)

        for tab in (
            self.overview_tab,
            self.graphs_tab,
            self.timeline_tab,
            self.distributions_tab,
            self.timeseries_tab,
            self.hypothesis_tab,
            self.websites_tab,
            self.settings_tab,
        ):
            self.stack.addWidget(tab)

        rc_lay.addWidget(self.stack, 1)
        outer.addWidget(right_col, 1)

        # Optional System Tray Icon
        self._tray: QSystemTrayIcon | None = None
        self._tray_pause_action: QAction | None = None
        self._tray_focus_action: QAction | None = None
        self._setup_tray()

        # Live auto-refresh timer (10s)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_auto_refresh_tick)
        self._timer.start(10000)

        self._apply_preset_dates(0)
        self.refresh_all()

    def _setup_tray(self) -> None:
        """Initialize optional system tray icon & actions when tray is available."""
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(_resolve_app_icon(), self)
        menu = QMenu(self)

        act_toggle = menu.addAction("Show / Hide TimeStats")
        act_toggle.triggered.connect(self._toggle_window_visibility)

        self._tray_pause_action = menu.addAction("Pause Tracking")
        self._tray_pause_action.triggered.connect(self._toggle_tracking_pause)

        self._tray_focus_action = menu.addAction("Start Focus Block...")
        self._tray_focus_action.triggered.connect(self._toggle_focus_block)

        menu.addSeparator()
        act_quit = menu.addAction("Quit TimeStats")
        act_quit.triggered.connect(lambda: QApplication.instance() and QApplication.instance().quit())

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.setToolTip(f"{APP_NAME} v{APP_VERSION}")
        tray.show()
        self._tray = tray
        self._sync_tray_menu_labels()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._toggle_window_visibility()

    def _toggle_window_visibility(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.showNormal()
            self.raise_()
            self.activateWindow()

    def _get_active_focus_block(self) -> dict[str, Any] | None:
        raw = self.db.get_setting("active_focus_block", "")
        if not raw:
            return None
        try:
            blk = json.loads(raw)
            return blk if isinstance(blk, dict) and blk.get("start_ts") else None
        except Exception:
            return None

    def _sync_tray_menu_labels(self) -> None:
        paused = (self.db.get_setting("tracking_paused", "false") or "false").lower() == "true"
        if self._tray_pause_action is not None:
            self._tray_pause_action.setText("Resume Tracking" if paused else "Pause Tracking")
        blk = self._get_active_focus_block()
        if self._tray_focus_action is not None:
            if blk:
                self._tray_focus_action.setText(f"Stop Focus Block ({blk.get('label', 'Focus')})")
            else:
                self._tray_focus_action.setText("Start Focus Block...")

    def _toggle_tracking_pause(self) -> None:
        paused = (self.db.get_setting("tracking_paused", "false") or "false").lower() == "true"
        self.db.set_setting("tracking_paused", "false" if paused else "true")
        self._sync_tray_menu_labels()
        self._refresh_daemon_status()

    def _toggle_focus_block(self) -> None:
        blk = self._get_active_focus_block()
        now_ts = time.time()
        if blk is None:
            dlg = QDialog(self)
            dlg.setWindowTitle("Start Focus Block")
            form = QFormLayout(dlg)
            lbl_edit = QLineEdit("Deep Work")
            cat_combo = QComboBox()
            cat_combo.addItems(DEFAULT_CATEGORIES)
            form.addRow("Focus Block Label:", lbl_edit)
            form.addRow("Category:", cat_combo)
            btns = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
            )
            btns.accepted.connect(dlg.accept)
            btns.rejected.connect(dlg.reject)
            form.addRow(btns)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                payload = {
                    "label": lbl_edit.text().strip() or "Focus Block",
                    "category": cat_combo.currentText(),
                    "start_ts": now_ts,
                }
                self.db.set_setting("active_focus_block", json.dumps(payload))
        else:
            start_ts = float(blk["start_ts"])
            dur = max(0.0, now_ts - start_ts)
            if dur >= 1.0:
                self.db.insert_focus_session(
                    start_ts=start_ts,
                    end_ts=now_ts,
                    active_sec=dur,
                    idle_sec=0.0,
                    app_name="focus-block",
                    app_display="Focus Block",
                    window_title=str(blk.get("label") or "Focus Block"),
                    is_browser=False,
                    site_domain=None,
                    site_url=None,
                    page_title=None,
                    category=str(blk.get("category") or "Productivity"),
                    was_idle=False,
                )
            self.db.set_setting("active_focus_block", "")
            QMessageBox.information(
                self,
                "Focus Block Logged",
                f"Logged '{blk.get('label', 'Focus Block')}' ({format_duration(dur)}) under {blk.get('category', 'Productivity')}.",
            )
        self._sync_tray_menu_labels()
        self.refresh_all()

    def _on_pause_refresh_toggled(self, paused: bool) -> None:
        self.pause_refresh_btn.setText("▶ Resume Auto-Refresh" if paused else "⏸ Pause Auto-Refresh")

    def _is_static_historical_range(self) -> bool:
        idx = self.range_combo.currentIndex()
        if idx == 1:  # Yesterday
            return True
        if idx == 5:  # Custom Range ending strictly in the past
            return float(self.end_dt.dateTime().toSecsSinceEpoch()) < time.time()
        return False

    def _on_auto_refresh_tick(self) -> None:
        if self.pause_refresh_btn.isChecked() or self._is_static_historical_range():
            self._refresh_daemon_status()
            return
        self.refresh_all()

    def _switch_tab(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self._nav_buttons):
            btn.setProperty("active", i == index)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if index in self._dirty_tabs:
            self._render_tab(index)

    def _render_tab(self, index: int) -> None:
        """Recompute and render only the requested tab using cached query data."""
        self._dirty_tabs.discard(index)
        sessions = self._cached_sessions
        open_ivs = self._cached_open_intervals
        site_ivs = self._cached_site_intervals
        goals = self._cached_goals
        start_ts = self._cached_start_ts
        end_ts = self._cached_end_ts
        metric = self._cached_metric

        if index == 0:
            self.overview_tab.update_data(sessions, open_ivs, site_ivs, metric=metric, goals=goals)
        elif index == 1:
            self.graphs_tab.update_data(sessions, open_ivs, start_ts, end_ts, metric=metric)
        elif index == 2:
            self.timeline_tab.update_data(sessions, open_ivs)
        elif index == 3:
            self.distributions_tab.update_data(sessions, metric=metric)
        elif index == 4:
            self.timeseries_tab.update_data(sessions, start_ts, end_ts, metric=metric)
        elif index == 5:
            self.hypothesis_tab.update_data(sessions, metric=metric)
        elif index == 6:
            self.websites_tab.update_data(sessions, site_ivs, metric=metric)
        elif index == 7:
            self.settings_tab.update_export_context(sessions, open_ivs, site_ivs)
            self.settings_tab.load_settings()

    def _apply_preset_dates(self, preset_idx: int) -> None:
        now = datetime.now()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if preset_idx == 0:  # Today
            s, e = today_start, now
        elif preset_idx == 1:  # Yesterday
            s = today_start - timedelta(days=1)
            e = today_start - timedelta(seconds=1)
        elif preset_idx == 2:  # Last 7 Days
            s = today_start - timedelta(days=6)
            e = now
        elif preset_idx == 3:  # Last 30 Days
            s = today_start - timedelta(days=29)
            e = now
        elif preset_idx == 4:  # All Time
            earliest = self.db.get_earliest_timestamp()
            s = datetime.fromtimestamp(earliest) if earliest else (today_start - timedelta(days=30))
            e = now
        else:
            return

        self.start_dt.blockSignals(True)
        self.end_dt.blockSignals(True)
        self.start_dt.setDateTime(QDateTime.fromSecsSinceEpoch(int(s.timestamp())))
        self.end_dt.setDateTime(QDateTime.fromSecsSinceEpoch(int(e.timestamp())))
        self.start_dt.blockSignals(False)
        self.end_dt.blockSignals(False)

    def _on_range_preset_changed(self, idx: int) -> None:
        is_custom = idx == 5
        self.start_dt.setEnabled(is_custom)
        self.end_dt.setEnabled(is_custom)
        if not is_custom:
            self._apply_preset_dates(idx)
        self.refresh_all()

    def _current_time_bounds(self) -> tuple[float | None, float | None]:
        idx = self.range_combo.currentIndex()
        if idx == 4:  # All Time
            return None, time.time()
        if idx in (0, 2, 3):  # Keep end live up to "now"
            self._apply_preset_dates(idx)
        s_ts = float(self.start_dt.dateTime().toSecsSinceEpoch())
        e_ts = float(self.end_dt.dateTime().toSecsSinceEpoch())
        return s_ts, max(s_ts, e_ts)

    def _refresh_daemon_status(self) -> None:
        running, pid, hb = is_daemon_running(self.db)
        auto = is_autostart_enabled()
        paused = (self.db.get_setting("tracking_paused", "false") or "false").lower() == "true"
        blk = self._get_active_focus_block()
        self.autorun_lbl.setText(f"Startup Autorun: {'ON' if auto else 'OFF'}")
        self._sync_tray_menu_labels()

        tray_lines = [f"{APP_NAME} v{APP_VERSION}"]
        if running:
            uptime = ""
            if hb and hb.get("started_ts"):
                uptime = f" | Up {format_duration(time.time() - float(hb['started_ts']))}"
            hb_status = (hb or {}).get("status", "running")
            if paused or hb_status == "paused":
                self.daemon_lbl.setText(f"⏸ Tracking Paused (PID {pid})")
                self.daemon_lbl.setStyleSheet(f"color: {PALETTE['amber']}; font-weight: 700;")
                tray_lines.append("Status: Paused")
            elif hb_status == "locked":
                self.daemon_lbl.setText(f"🔒 Screen Locked (PID {pid})")
                self.daemon_lbl.setStyleSheet(f"color: {PALETTE['amber']}; font-weight: 700;")
                tray_lines.append("Status: Locked")
            else:
                self.daemon_lbl.setText(f"● Tracking Active (PID {pid}){uptime}")
                self.daemon_lbl.setStyleSheet(f"color: {PALETTE['green']}; font-weight: 700;")
                tray_lines.append(f"Status: Active{uptime}")
            self.quick_start_btn.setVisible(False)
            if hb and hb.get("current_app"):
                dom = f" · {hb['current_domain']}" if hb.get("current_domain") else ""
                ctx_txt = f"Now: {hb['current_app']}{dom}"
                self.live_ctx_lbl.setText(ctx_txt)
                tray_lines.append(ctx_txt)
            else:
                self.live_ctx_lbl.setText("")
        else:
            self.daemon_lbl.setText("○ Tracker Stopped")
            self.daemon_lbl.setStyleSheet(f"color: {PALETTE['red']}; font-weight: 700;")
            self.quick_start_btn.setVisible(True)
            self.live_ctx_lbl.setText("Click Start Tracker to record live apps & websites.")
            tray_lines.append("Status: Stopped")

        if blk:
            elapsed = format_duration(max(0.0, time.time() - float(blk["start_ts"])))
            blk_txt = f"Focus Block: {blk.get('label', 'Focus')} ({elapsed})"
            self.live_ctx_lbl.setText(
                f"{self.live_ctx_lbl.text()}\n{blk_txt}".strip()
            )
            tray_lines.append(blk_txt)

        if self._tray is not None:
            self._tray.setToolTip("\n".join(tray_lines))

    def _on_quick_start(self) -> None:
        start_daemon_background()
        self.refresh_all()

    def refresh_all(self) -> None:
        self._refresh_daemon_status()
        start_ts, end_ts = self._current_time_bounds()

        scope_idx = self.scope_combo.currentIndex()
        only_browsers = True if scope_idx == 1 else (False if scope_idx == 2 else None)
        cat_txt = self.cat_combo.currentText()
        cat_filter = None if cat_txt == "All Categories" else cat_txt
        excl_idle = self.excl_idle_chk.isChecked()
        metric = "active_sec" if excl_idle else "duration_sec"

        self._cached_sessions = self.db.query_focus_sessions(
            start_ts=start_ts,
            end_ts=end_ts,
            only_browsers=only_browsers,
            exclude_idle=excl_idle,
            category_filter=cat_filter,
        )
        self._cached_open_intervals = self.db.query_app_open_intervals(
            start_ts=start_ts,
            end_ts=end_ts,
            category_filter=cat_filter,
            only_browsers=only_browsers,
        )
        self._cached_site_intervals = self.db.query_site_open_intervals(
            start_ts=start_ts,
            end_ts=end_ts,
            category_filter=cat_filter,
            only_browsers=only_browsers,
        )
        self._cached_goals = self.db.get_category_goals()
        self._cached_start_ts = start_ts
        self._cached_end_ts = end_ts
        self._cached_metric = metric

        # Keep export context updated immediately and mark all tabs dirty for lazy render
        self.settings_tab.update_export_context(
            self._cached_sessions,
            self._cached_open_intervals,
            self._cached_site_intervals,
        )
        self._dirty_tabs = set(range(self.stack.count()))
        self._render_tab(self.stack.currentIndex())
