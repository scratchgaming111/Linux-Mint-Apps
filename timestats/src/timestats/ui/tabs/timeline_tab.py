"""Timeframes & Chronological Session Ledger tab for TimeStats."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QSplitter,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...db import Database
from ...stats_engine import format_duration
from ..charts import SwimlaneTimelineChart
from ..widgets import make_table_item, show_entity_context_menu


class TimelineTab(QWidget):
    """Exact chronological timeframes: swimlane Gantt, focus ledger, and app open lifetimes."""

    def __init__(
        self,
        db: Database | None = None,
        on_rules_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.db = db
        self.on_rules_changed = on_rules_changed
        self._sessions: list[dict[str, Any]] = []
        self._open_intervals: list[dict[str, Any]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel("Swimlane Grouping:"))
        self.lane_combo = QComboBox()
        self.lane_combo.addItems(["Applications", "Websites / Domains"])
        self.lane_combo.currentIndexChanged.connect(self._refresh_swimlane)
        ctrl.addWidget(self.lane_combo)

        ctrl.addSpacing(16)
        ctrl.addWidget(QLabel("Filter Ledger:"))
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Filter by app, domain, URL, or title...")
        self.filter_edit.textChanged.connect(self._refresh_tables)
        ctrl.addWidget(self.filter_edit, 1)

        self.count_lbl = QLabel("0 sessions")
        ctrl.addWidget(self.count_lbl)
        root.addLayout(ctrl)

        split = QSplitter(Qt.Orientation.Vertical)
        self.swimlane = SwimlaneTimelineChart()
        split.addWidget(self.swimlane)

        self.subtabs = QTabWidget()
        self.ledger_table = self._build_table(
            ["Date", "Start Time", "End Time", "Duration", "Active", "App", "Website Domain", "Title / Page", "URL", "Category"]
        )
        self.ledger_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ledger_table.customContextMenuRequested.connect(self._on_ledger_context_menu)

        self.open_table = self._build_table(
            ["Application", "Opened At", "Closed / Last Seen", "Open Wall Time", "Max Windows", "Category", "State"]
        )
        self.open_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.open_table.customContextMenuRequested.connect(self._on_open_context_menu)

        self.subtabs.addTab(self.ledger_table, "Focus Timeframes Ledger (Exact Start -> End)")
        self.subtabs.addTab(self.open_table, "App Open Lifetimes (Background + Foreground)")
        split.addWidget(self.subtabs)
        split.setSizes([320, 420])
        root.addWidget(split, 1)

    @staticmethod
    def _build_table(headers: list[str]) -> QTableWidget:
        tbl = QTableWidget(0, len(headers))
        tbl.setHorizontalHeaderLabels(headers)
        tbl.setAlternatingRowColors(True)
        tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        tbl.setSortingEnabled(True)
        tbl.verticalHeader().setVisible(False)
        hdr = tbl.horizontalHeader()
        for c in range(len(headers)):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        if len(headers) >= 9:
            hdr.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        return tbl

    def update_data(
        self,
        sessions: list[dict[str, Any]],
        open_intervals: list[dict[str, Any]],
    ) -> None:
        self._sessions = sessions
        self._open_intervals = open_intervals
        self._refresh_swimlane()
        self._refresh_tables()

    def _refresh_swimlane(self) -> None:
        mode = "domain" if self.lane_combo.currentIndex() == 1 else "app"
        self.swimlane.set_data(self._sessions, lane_mode=mode)

    @staticmethod
    def _selected_payload_id(tbl: QTableWidget) -> int | None:
        rows = tbl.selectionModel().selectedRows()
        if not rows:
            return None
        item = tbl.item(rows[0].row(), 0)
        payload = item.data(Qt.ItemDataRole.UserRole + 1) if item else None
        if isinstance(payload, dict) and payload.get("id") is not None:
            return int(payload["id"])
        return None

    @staticmethod
    def _restore_selection_and_scroll(tbl: QTableWidget, target_id: int | None, scroll_val: int) -> None:
        if target_id is not None:
            for r in range(tbl.rowCount()):
                item = tbl.item(r, 0)
                payload = item.data(Qt.ItemDataRole.UserRole + 1) if item else None
                if isinstance(payload, dict) and payload.get("id") == target_id:
                    tbl.selectRow(r)
                    break
        tbl.verticalScrollBar().setValue(scroll_val)

    def _refresh_tables(self) -> None:
        prev_ledger_id = self._selected_payload_id(self.ledger_table)
        prev_ledger_scroll = self.ledger_table.verticalScrollBar().value()
        prev_open_id = self._selected_payload_id(self.open_table)
        prev_open_scroll = self.open_table.verticalScrollBar().value()

        q = self.filter_edit.text().strip().lower()
        filtered = []
        for s in reversed(self._sessions):
            if q:
                hay = " ".join(
                    str(s.get(k) or "")
                    for k in ("app_display", "app_name", "site_domain", "site_url", "window_title", "category")
                ).lower()
                if q not in hay:
                    continue
            filtered.append(s)

        self.count_lbl.setText(f"{len(filtered)} sessions (showing up to 500 newest)")

        ledger_sort = self.ledger_table.isSortingEnabled()
        self.ledger_table.blockSignals(True)
        self.ledger_table.setSortingEnabled(False)
        self.ledger_table.setRowCount(0)
        for row_idx, s in enumerate(filtered[:500]):
            st = datetime.fromtimestamp(float(s["start_ts"]))
            en = datetime.fromtimestamp(float(s["end_ts"]))
            self.ledger_table.insertRow(row_idx)
            payload = {
                "id": s.get("id"),
                "app_name": s.get("app_name"),
                "site_domain": s.get("site_domain"),
            }
            cells = [
                (st.strftime("%Y-%m-%d"), float(s["start_ts"]), False),
                (st.strftime("%H:%M:%S"), float(s["start_ts"]), False),
                (en.strftime("%H:%M:%S"), float(s["end_ts"]), False),
                (format_duration(float(s["duration_sec"])), float(s["duration_sec"]), True),
                (format_duration(float(s["active_sec"])), float(s["active_sec"]), True),
                (s.get("app_display") or s.get("app_name") or "", None, False),
                (s.get("site_domain") or "—", None, False),
                ((s.get("page_title") or s.get("window_title") or "")[:90], None, False),
                ((s.get("site_url") or "")[:80], None, False),
                (s.get("category") or "Other", None, False),
            ]
            for c, (txt, sort_v, right) in enumerate(cells):
                self.ledger_table.setItem(
                    row_idx,
                    c,
                    make_table_item(txt, sort_value=sort_v, align_right=right, user_payload=payload if c == 0 else None),
                )
        self.ledger_table.setSortingEnabled(ledger_sort)
        self._restore_selection_and_scroll(self.ledger_table, prev_ledger_id, prev_ledger_scroll)
        self.ledger_table.blockSignals(False)

        filtered_open = []
        for iv in reversed(self._open_intervals):
            if q:
                hay = f"{iv.get('app_display', '')} {iv.get('app_name', '')} {iv.get('category', '')}".lower()
                if q not in hay:
                    continue
            filtered_open.append(iv)

        open_sort = self.open_table.isSortingEnabled()
        self.open_table.blockSignals(True)
        self.open_table.setSortingEnabled(False)
        self.open_table.setRowCount(0)
        for row_idx, iv in enumerate(filtered_open[:500]):
            st = datetime.fromtimestamp(float(iv["start_ts"]))
            en = datetime.fromtimestamp(float(iv["end_ts"]))
            self.open_table.insertRow(row_idx)
            payload = {"id": iv.get("id"), "app_name": iv.get("app_name")}
            cells = [
                (iv.get("app_display") or iv.get("app_name") or "", None, False),
                (st.strftime("%Y-%m-%d %H:%M:%S"), float(iv["start_ts"]), False),
                (en.strftime("%Y-%m-%d %H:%M:%S"), float(iv["end_ts"]), False),
                (format_duration(float(iv["duration_sec"])), float(iv["duration_sec"]), True),
                (str(iv.get("max_windows", 1)), int(iv.get("max_windows", 1)), True),
                (iv.get("category") or "Other", None, False),
                ("Currently Open" if iv.get("is_open") else "Closed", None, False),
            ]
            for c, (txt, sort_v, right) in enumerate(cells):
                self.open_table.setItem(
                    row_idx,
                    c,
                    make_table_item(txt, sort_value=sort_v, align_right=right, user_payload=payload if c == 0 else None),
                )
        self.open_table.setSortingEnabled(open_sort)
        self._restore_selection_and_scroll(self.open_table, prev_open_id, prev_open_scroll)
        self.open_table.blockSignals(False)

    def _context_from_table(self, tbl: QTableWidget, pos: QPoint) -> None:
        idx = tbl.indexAt(pos)
        if not idx.isValid():
            return
        first_item = tbl.item(idx.row(), 0)
        payload = first_item.data(Qt.ItemDataRole.UserRole + 1) if first_item else None
        if not isinstance(payload, dict):
            return
        show_entity_context_menu(
            self,
            tbl,
            pos,
            self.db,
            app_name=payload.get("app_name"),
            site_domain=payload.get("site_domain"),
            on_changed=self.on_rules_changed,
        )

    def _on_ledger_context_menu(self, pos: QPoint) -> None:
        self._context_from_table(self.ledger_table, pos)

    def _on_open_context_menu(self, pos: QPoint) -> None:
        self._context_from_table(self.open_table, pos)
