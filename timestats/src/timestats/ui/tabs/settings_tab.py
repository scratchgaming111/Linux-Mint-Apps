"""Settings, Startup Autorun, Daily Goals, DB Maintenance, Categorization Rules & Export tab."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...autostart import (
    get_user_autostart_path,
    is_autostart_enabled,
    set_autostart_enabled,
    start_daemon_background,
    stop_daemon_background,
)
from ...config import DEFAULT_CATEGORIES, get_db_path
from ...db import Database
from ...exporters import (
    export_json_bundle,
    export_open_intervals_csv,
    export_r_analysis_bundle,
    export_sessions_csv,
)


class SettingsTab(QWidget):
    """Manage background tracker, goals, DB maintenance, category rules, and statistical exports."""

    def __init__(self, db: Database, on_data_changed: Callable[[], None]) -> None:
        super().__init__()
        self.db = db
        self.on_data_changed = on_data_changed
        self._sessions: list[dict[str, Any]] = []
        self._open_intervals: list[dict[str, Any]] = []
        self._site_intervals: list[dict[str, Any]] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        # 1. Startup Autorun & Daemon Controls
        daemon_box = QGroupBox("Background Tracker Daemon & Startup Autorun")
        d_lay = QGridLayout(daemon_box)

        self.autostart_chk = QCheckBox("Autorun background tracker automatically on desktop startup (XDG Autostart)")
        self.autostart_chk.setChecked(is_autostart_enabled())
        self.autostart_chk.toggled.connect(self._toggle_autostart)
        d_lay.addWidget(self.autostart_chk, 0, 0, 1, 4)

        self.autostart_path_lbl = QLabel(f"Autostart file: {get_user_autostart_path()} | DB: {get_db_path()}")
        self.autostart_path_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
        d_lay.addWidget(self.autostart_path_lbl, 1, 0, 1, 4)

        d_lay.addWidget(QLabel("Poll Interval (sec):"), 2, 0)
        self.poll_spin = QDoubleSpinBox()
        self.poll_spin.setRange(0.5, 10.0)
        self.poll_spin.setSingleStep(0.5)
        d_lay.addWidget(self.poll_spin, 2, 1)

        d_lay.addWidget(QLabel("Idle Threshold (sec):"), 2, 2)
        self.idle_spin = QDoubleSpinBox()
        self.idle_spin.setRange(15.0, 1800.0)
        self.idle_spin.setSingleStep(15.0)
        d_lay.addWidget(self.idle_spin, 2, 3)

        d_lay.addWidget(QLabel("Sleep / Gap Split (sec):"), 3, 0)
        self.gap_split_spin = QDoubleSpinBox()
        self.gap_split_spin.setRange(3.0, 300.0)
        self.gap_split_spin.setSingleStep(1.0)
        d_lay.addWidget(self.gap_split_spin, 3, 1)

        self.deduct_idle_chk = QCheckBox("Deduct idle threshold from pre-idle session on idle transition")
        d_lay.addWidget(self.deduct_idle_chk, 3, 2, 1, 2)

        self.track_open_chk = QCheckBox("Track Open Background App Windows (_NET_CLIENT_LIST)")
        self.track_urls_chk = QCheckBox("Track Firefox / Browser Website URLs (jsonlz4 + places.sqlite)")
        self.track_open_tabs_chk = QCheckBox("Track Open Background Browser Tabs (site_open_intervals)")
        d_lay.addWidget(self.track_open_chk, 4, 0, 1, 2)
        d_lay.addWidget(self.track_urls_chk, 4, 2, 1, 2)
        d_lay.addWidget(self.track_open_tabs_chk, 5, 0, 1, 4)

        d_lay.addWidget(QLabel("Ignored Apps (comma-separated):"), 6, 0)
        self.ignored_apps_edit = QLineEdit()
        d_lay.addWidget(self.ignored_apps_edit, 6, 1, 1, 3)

        d_lay.addWidget(QLabel("Ignored Domains (comma-separated):"), 7, 0)
        self.ignored_doms_edit = QLineEdit()
        d_lay.addWidget(self.ignored_doms_edit, 7, 1, 1, 3)

        btn_row = QHBoxLayout()
        save_btn = QPushButton("Save Tracker Settings")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._save_settings)
        start_btn = QPushButton("Start / Ensure Daemon")
        start_btn.clicked.connect(self._start_daemon)
        stop_btn = QPushButton("Stop Daemon")
        stop_btn.clicked.connect(self._stop_daemon)
        btn_row.addWidget(save_btn)
        btn_row.addWidget(start_btn)
        btn_row.addWidget(stop_btn)
        btn_row.addStretch(1)
        d_lay.addLayout(btn_row, 8, 0, 1, 4)
        root.addWidget(daemon_box)

        # 2. Daily Category Goals & Caps
        goals_box = QGroupBox("Daily Category Goals & Caps (Minutes / Day)")
        g_lay = QVBoxLayout(goals_box)
        g_ctrl = QHBoxLayout()
        self.goal_cat = QComboBox()
        self.goal_cat.addItems(DEFAULT_CATEGORIES)
        self.goal_type = QComboBox()
        self.goal_type.addItem("Minimum Target (≥)", "min")
        self.goal_type.addItem("Daily Cap (≤)", "max")
        self.goal_mins = QDoubleSpinBox()
        self.goal_mins.setRange(5.0, 1440.0)
        self.goal_mins.setSingleStep(15.0)
        self.goal_mins.setValue(60.0)
        g_add_btn = QPushButton("Set Goal / Cap")
        g_add_btn.setObjectName("PrimaryBtn")
        g_add_btn.clicked.connect(self._set_goal)
        g_del_btn = QPushButton("Remove Selected")
        g_del_btn.clicked.connect(self._delete_goal)
        g_ctrl.addWidget(QLabel("Category:"))
        g_ctrl.addWidget(self.goal_cat)
        g_ctrl.addWidget(QLabel("Rule:"))
        g_ctrl.addWidget(self.goal_type)
        g_ctrl.addWidget(QLabel("Minutes:"))
        g_ctrl.addWidget(self.goal_mins)
        g_ctrl.addWidget(g_add_btn)
        g_ctrl.addWidget(g_del_btn)
        g_ctrl.addStretch(1)
        g_lay.addLayout(g_ctrl)

        self.goals_table = QTableWidget(0, 3)
        self.goals_table.setHorizontalHeaderLabels(["Category", "Goal Type", "Target (min/day)"])
        self.goals_table.setAlternatingRowColors(True)
        self.goals_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.goals_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.goals_table.verticalHeader().setVisible(False)
        self.goals_table.setMaximumHeight(160)
        self.goals_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        g_lay.addWidget(self.goals_table)
        root.addWidget(goals_box)

        # 3. Data Export for Stats / R / Python
        exp_box = QGroupBox("Reproducible Data Export (Selected Timeframe)")
        exp_lay = QHBoxLayout(exp_box)
        b_csv = QPushButton("Export Sessions CSV")
        b_csv.clicked.connect(self._export_sessions_csv)
        b_open = QPushButton("Export App Open Intervals CSV")
        b_open.clicked.connect(self._export_open_csv)
        b_r = QPushButton("Export R Analysis Bundle (.csv + .R)")
        b_r.setObjectName("PrimaryBtn")
        b_r.clicked.connect(self._export_r_bundle)
        b_json = QPushButton("Export Full JSON")
        b_json.clicked.connect(self._export_json)
        exp_lay.addWidget(b_csv)
        exp_lay.addWidget(b_open)
        exp_lay.addWidget(b_r)
        exp_lay.addWidget(b_json)
        exp_lay.addStretch(1)
        root.addWidget(exp_box)

        # 4. Database Maintenance
        maint_box = QGroupBox("Database Maintenance & Cleanup")
        m_lay = QHBoxLayout(maint_box)
        b_vac = QPushButton("Integrity Check & VACUUM")
        b_vac.clicked.connect(self._vacuum_and_check)
        b_bak = QPushButton("Backup Database (.db)...")
        b_bak.clicked.connect(self._backup_db)
        b_purge = QPushButton("Purge Ignored Apps/Domains from DB")
        b_purge.clicked.connect(self._purge_ignored)
        m_lay.addWidget(b_vac)
        m_lay.addWidget(b_bak)
        m_lay.addWidget(b_purge)
        m_lay.addStretch(1)
        root.addWidget(maint_box)

        # 5. Categorization Rules Editor
        rule_box = QGroupBox("Auto-Categorization Rules (Lower Priority = Evaluated First)")
        r_lay = QVBoxLayout(rule_box)

        add_row = QHBoxLayout()
        self.rule_prio = QSpinBox()
        self.rule_prio.setRange(1, 999)
        self.rule_prio.setValue(5)
        self.rule_field = QComboBox()
        self.rule_field.addItems(["domain", "app", "title"])
        self.rule_pattern = QLineEdit()
        self.rule_pattern.setPlaceholderText("Pattern (substring or re:regex)")
        self.rule_cat = QComboBox()
        self.rule_cat.addItems(DEFAULT_CATEGORIES)
        add_btn = QPushButton("Add Rule")
        add_btn.clicked.connect(self._add_rule)
        del_btn = QPushButton("Delete Selected")
        del_btn.clicked.connect(self._delete_rule)
        reapply_btn = QPushButton("Re-apply Rules to History")
        reapply_btn.setObjectName("PrimaryBtn")
        reapply_btn.clicked.connect(self._reapply_rules)

        add_row.addWidget(QLabel("Prio:"))
        add_row.addWidget(self.rule_prio)
        add_row.addWidget(self.rule_field)
        add_row.addWidget(self.rule_pattern, 1)
        add_row.addWidget(self.rule_cat)
        add_row.addWidget(add_btn)
        add_row.addWidget(del_btn)
        add_row.addWidget(reapply_btn)
        r_lay.addLayout(add_row)

        self.rules_table = QTableWidget(0, 5)
        self.rules_table.setHorizontalHeaderLabels(["ID", "Priority", "Field", "Pattern", "Category"])
        self.rules_table.setAlternatingRowColors(True)
        self.rules_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.rules_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.rules_table.verticalHeader().setVisible(False)
        self.rules_table.setMinimumHeight(240)
        hdr = self.rules_table.horizontalHeader()
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        r_lay.addWidget(self.rules_table, 1)

        root.addWidget(rule_box, 1)

        scroll.setWidget(content)
        outer.addWidget(scroll)
        self.load_settings()

    def update_export_context(
        self,
        sessions: list[dict[str, Any]],
        open_intervals: list[dict[str, Any]],
        site_intervals: list[dict[str, Any]],
    ) -> None:
        self._sessions = sessions
        self._open_intervals = open_intervals
        self._site_intervals = site_intervals

    def load_settings(self) -> None:
        s = self.db.get_settings()
        self.poll_spin.setValue(float(s.get("poll_interval_sec", "1.0")))
        self.idle_spin.setValue(float(s.get("idle_threshold_sec", "120.0")))
        self.gap_split_spin.setValue(float(s.get("gap_split_sec", "10.0")))
        self.deduct_idle_chk.setChecked(s.get("deduct_idle_threshold", "true").lower() == "true")
        self.track_open_chk.setChecked(s.get("track_open_windows", "true").lower() == "true")
        self.track_urls_chk.setChecked(s.get("track_browser_urls", "true").lower() == "true")
        self.track_open_tabs_chk.setChecked(s.get("track_open_tabs", "true").lower() == "true")
        try:
            self.ignored_apps_edit.setText(", ".join(json.loads(s.get("ignored_apps", "[]"))))
        except Exception:
            self.ignored_apps_edit.setText("")
        try:
            self.ignored_doms_edit.setText(", ".join(json.loads(s.get("ignored_domains", "[]"))))
        except Exception:
            self.ignored_doms_edit.setText("")
        self.autostart_chk.blockSignals(True)
        self.autostart_chk.setChecked(is_autostart_enabled())
        self.autostart_chk.blockSignals(False)
        self._load_goals_table()
        self._load_rules_table()

    def _load_goals_table(self) -> None:
        goals = self.db.get_category_goals()
        self.goals_table.setRowCount(0)
        for idx, g in enumerate(goals):
            self.goals_table.insertRow(idx)
            type_lbl = "Minimum Target (≥)" if g.goal_type == "min" else "Daily Cap (≤)"
            for c, val in enumerate((g.category, type_lbl, f"{g.target_minutes:.0f} min")):
                self.goals_table.setItem(idx, c, QTableWidgetItem(val))

    def _load_rules_table(self) -> None:
        rules = self.db.get_category_rules()
        self.rules_table.setRowCount(0)
        for idx, r in enumerate(rules):
            self.rules_table.insertRow(idx)
            for c, val in enumerate((str(r.id), str(r.priority), r.match_field, r.pattern, r.category)):
                self.rules_table.setItem(idx, c, QTableWidgetItem(val))

    def _toggle_autostart(self, checked: bool) -> None:
        path = set_autostart_enabled(checked)
        state = "enabled" if checked else "disabled"
        QMessageBox.information(self, "Startup Autorun", f"Startup autorun {state}.\n({path})")
        self.on_data_changed()

    def _save_settings(self) -> None:
        self.db.set_setting("poll_interval_sec", str(self.poll_spin.value()))
        self.db.set_setting("idle_threshold_sec", str(self.idle_spin.value()))
        self.db.set_setting("gap_split_sec", str(self.gap_split_spin.value()))
        self.db.set_setting("deduct_idle_threshold", "true" if self.deduct_idle_chk.isChecked() else "false")
        self.db.set_setting("track_open_windows", "true" if self.track_open_chk.isChecked() else "false")
        self.db.set_setting("track_browser_urls", "true" if self.track_urls_chk.isChecked() else "false")
        self.db.set_setting("track_open_tabs", "true" if self.track_open_tabs_chk.isChecked() else "false")
        apps = [x.strip().lower() for x in self.ignored_apps_edit.text().split(",") if x.strip()]
        doms = [x.strip().lower() for x in self.ignored_doms_edit.text().split(",") if x.strip()]
        self.db.set_setting("ignored_apps", json.dumps(apps))
        self.db.set_setting("ignored_domains", json.dumps(doms))
        QMessageBox.information(self, "Settings Saved", "Tracker settings saved (daemon picks them up within 10s).")

    def _set_goal(self) -> None:
        cat = self.goal_cat.currentText()
        g_type = str(self.goal_type.currentData() or "min")
        mins = self.goal_mins.value()
        self.db.set_category_goal(cat, g_type, mins)
        self._load_goals_table()
        self.on_data_changed()

    def _delete_goal(self) -> None:
        rows = self.goals_table.selectionModel().selectedRows()
        if not rows:
            return
        cat = self.goals_table.item(rows[0].row(), 0).text()
        self.db.delete_category_goal(cat)
        self._load_goals_table()
        self.on_data_changed()

    def _vacuum_and_check(self) -> None:
        ok, msg = self.db.check_integrity()
        before, after = self.db.vacuum()
        saved_kb = (before - after) / 1024.0
        QMessageBox.information(
            self,
            "Database Maintenance",
            f"Integrity check: {'OK' if ok else 'FAILED'} ({msg})\n"
            f"VACUUM complete: {before / 1024:.1f} KB → {after / 1024:.1f} KB (reclaimed {saved_kb:.1f} KB).",
        )

    def _backup_db(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Backup TimeStats SQLite Database",
            str(Path.home() / "timestats_backup.db"),
            "SQLite DB (*.db)",
        )
        if path:
            dest = self.db.backup_to(Path(path))
            QMessageBox.information(self, "Backup Created", f"WAL-safe database backup saved to:\n{dest}")

    def _purge_ignored(self) -> None:
        reply = QMessageBox.question(
            self,
            "Purge Ignored Apps/Domains",
            "Permanently delete all historical focus sessions and open intervals matching the current ignored apps & domains?",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        counts = self.db.purge_ignored()
        QMessageBox.information(
            self,
            "Purge Complete",
            f"Removed:\n"
            f"- {counts['focus_sessions']} focus session(s)\n"
            f"- {counts['app_open_intervals']} app open interval(s)\n"
            f"- {counts['site_open_intervals']} site open interval(s)",
        )
        self.on_data_changed()

    def _start_daemon(self) -> None:
        ok, msg = start_daemon_background()
        if ok:
            QMessageBox.information(self, "Tracker Daemon", msg)
        else:
            QMessageBox.warning(self, "Tracker Daemon", msg)
        self.on_data_changed()

    def _stop_daemon(self) -> None:
        ok, msg = stop_daemon_background()
        QMessageBox.information(self, "Tracker Daemon", msg)
        self.on_data_changed()

    def _add_rule(self) -> None:
        pat = self.rule_pattern.text().strip()
        if not pat:
            return
        self.db.add_category_rule(
            self.rule_prio.value(),
            self.rule_field.currentText(),
            pat,
            self.rule_cat.currentText(),
        )
        self.rule_pattern.clear()
        self._load_rules_table()

    def _delete_rule(self) -> None:
        rows = self.rules_table.selectionModel().selectedRows()
        if not rows:
            return
        rule_id = int(self.rules_table.item(rows[0].row(), 0).text())
        self.db.delete_category_rule(rule_id)
        self._load_rules_table()

    def _reapply_rules(self) -> None:
        n = self.db.recategorize_all()
        QMessageBox.information(self, "Re-categorized", f"Updated categories on {n} historical session(s).")
        self.on_data_changed()

    def _export_sessions_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save Sessions CSV", str(Path.home() / "timestats_sessions.csv"), "CSV Files (*.csv)")
        if path:
            export_sessions_csv(self._sessions, Path(path))
            QMessageBox.information(self, "Export Complete", f"Saved {len(self._sessions)} sessions to:\n{path}")

    def _export_open_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save Open Intervals CSV", str(Path.home() / "timestats_open_intervals.csv"), "CSV Files (*.csv)")
        if path:
            export_open_intervals_csv(self._open_intervals, Path(path))
            QMessageBox.information(self, "Export Complete", f"Saved {len(self._open_intervals)} open intervals to:\n{path}")

    def _export_r_bundle(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder for R Analysis Bundle", str(Path.home()))
        if folder:
            s_csv, o_csv, r_scr = export_r_analysis_bundle(self._sessions, self._open_intervals, Path(folder))
            QMessageBox.information(self, "R Bundle Exported", f"Created:\n- {s_csv.name}\n- {o_csv.name}\n- {r_scr.name}")

    def _export_json(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save Full JSON Export", str(Path.home() / "timestats_export.json"), "JSON Files (*.json)")
        if path:
            export_json_bundle(self._sessions, self._open_intervals, self._site_intervals, Path(path))
            QMessageBox.information(self, "Export Complete", f"Saved JSON bundle to:\n{path}")
