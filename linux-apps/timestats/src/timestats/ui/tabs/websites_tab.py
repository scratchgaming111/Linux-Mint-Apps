"""Websites & Domains Deep-Dive tab (Firefox + browser URLs & open tabs)."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any, Callable

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QSplitter,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ...db import Database
from ...stats_engine import compute_descriptive, format_duration
from ..widgets import make_table_item, show_entity_context_menu


class WebsitesTab(QWidget):
    """Domain-level browser analytics and URL/timeframe drilldown."""

    def __init__(
        self,
        db: Database | None = None,
        on_rules_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.db = db
        self.on_rules_changed = on_rules_changed
        self._sessions: list[dict[str, Any]] = []
        self._site_intervals: list[dict[str, Any]] = []
        self._metric = "active_sec"
        self._domain_sessions: dict[str, list[dict[str, Any]]] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel("Search Domain / URL:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("e.g., youtube.com, github.com, arxiv.org...")
        self.search_edit.textChanged.connect(self._render_domains)
        ctrl.addWidget(self.search_edit, 1)
        self.summary_lbl = QLabel("")
        ctrl.addWidget(self.summary_lbl)
        root.addLayout(ctrl)

        split = QSplitter(Qt.Orientation.Vertical)

        self.domain_table = self._build_table(
            [
                "Website Domain",
                "Category",
                "Visits",
                "Focus Time",
                "Tab Open Time",
                "Mean",
                "Median",
                "Max Stretch",
                "First Seen",
                "Last Seen",
            ]
        )
        self.domain_table.itemSelectionChanged.connect(self._on_domain_selected)
        self.domain_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.domain_table.customContextMenuRequested.connect(self._on_domain_context_menu)
        split.addWidget(self.domain_table)

        drill_wrap = QWidget()
        dl = QVBoxLayout(drill_wrap)
        dl.setContentsMargins(0, 4, 0, 0)
        self.drill_lbl = QLabel("Select a website domain above to inspect exact URLs & visit timeframes")
        self.drill_lbl.setStyleSheet("color: #38bdf8; font-weight: 600;")
        dl.addWidget(self.drill_lbl)

        self.url_table = self._build_table(
            ["Date", "Start -> End Timeframe", "Duration", "Active", "Browser", "Page Title", "Full URL"]
        )
        self.url_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.url_table.customContextMenuRequested.connect(self._on_url_context_menu)
        dl.addWidget(self.url_table, 1)
        split.addWidget(drill_wrap)
        split.setSizes([360, 320])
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
        if len(headers) == 7:
            hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        else:
            hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        return tbl

    def update_data(
        self,
        sessions: list[dict[str, Any]],
        site_intervals: list[dict[str, Any]],
        metric: str = "active_sec",
    ) -> None:
        self._sessions = sessions
        self._site_intervals = site_intervals
        self._metric = metric
        self._render_domains()

    def _selected_domain(self) -> str | None:
        rows = self.domain_table.selectionModel().selectedRows()
        if not rows:
            return None
        item = self.domain_table.item(rows[0].row(), 0)
        return item.text() if item else None

    def _render_domains(self) -> None:
        prev_dom = self._selected_domain()
        prev_dom_scroll = self.domain_table.verticalScrollBar().value()
        prev_url_scroll = self.url_table.verticalScrollBar().value()

        q = self.search_edit.text().strip().lower()
        dom_sess: dict[str, list[dict[str, Any]]] = defaultdict(list)
        dom_open: dict[str, float] = defaultdict(float)
        dom_open_cat: dict[str, str] = {}

        for s in self._sessions:
            dom = s.get("site_domain")
            if not dom:
                continue
            if q and q not in dom.lower() and q not in (s.get("site_url") or "").lower():
                continue
            dom_sess[dom].append(s)

        for iv in self._site_intervals:
            dom = iv["site_domain"]
            if q and q not in dom.lower() and q not in (iv.get("site_url") or "").lower():
                continue
            dom_open[dom] += float(iv["duration_sec"])
            if iv.get("category"):
                dom_open_cat[dom] = str(iv["category"])

        self._domain_sessions = dom_sess
        all_doms = sorted(
            set(dom_sess.keys()) | set(dom_open.keys()),
            key=lambda d: sum(float(x.get(self._metric, x["duration_sec"])) for x in dom_sess.get(d, [])),
            reverse=True,
        )

        total_web_sec = sum(
            sum(float(x.get(self._metric, x["duration_sec"])) for x in v)
            for v in dom_sess.values()
        )
        self.summary_lbl.setText(f"{len(all_doms)} domains | Total Focus: {format_duration(total_web_sec)}")

        was_sorting = self.domain_table.isSortingEnabled()
        self.domain_table.blockSignals(True)
        self.domain_table.setSortingEnabled(False)
        self.domain_table.setRowCount(0)

        for row_idx, dom in enumerate(all_doms):
            sess_list = dom_sess.get(dom, [])
            durs = [float(x.get(self._metric, x["duration_sec"])) for x in sess_list if float(x.get(self._metric, x["duration_sec"])) > 0]
            desc = compute_descriptive(durs, bootstrap_reps=0)
            cat = sess_list[-1].get("category", "Research & Docs") if sess_list else dom_open_cat.get(dom, "Research & Docs")
            first_ts = min((float(x["start_ts"]) for x in sess_list), default=0.0)
            last_ts = max((float(x["end_ts"]) for x in sess_list), default=0.0)
            first_str = datetime.fromtimestamp(first_ts).strftime("%m-%d %H:%M") if first_ts else "—"
            last_str = datetime.fromtimestamp(last_ts).strftime("%m-%d %H:%M") if last_ts else "—"

            self.domain_table.insertRow(row_idx)
            cells = [
                (dom, dom.lower(), False),
                (cat, cat.lower(), False),
                (str(len(sess_list)), len(sess_list), True),
                (format_duration(desc.total), desc.total, True),
                (format_duration(dom_open.get(dom, 0.0)), dom_open.get(dom, 0.0), True),
                (format_duration(desc.mean) if durs else "—", desc.mean if durs else -1.0, True),
                (format_duration(desc.median) if durs else "—", desc.median if durs else -1.0, True),
                (format_duration(desc.maximum) if durs else "—", desc.maximum if durs else -1.0, True),
                (first_str, first_ts, False),
                (last_str, last_ts, False),
            ]
            for c, (txt, sort_v, right) in enumerate(cells):
                self.domain_table.setItem(row_idx, c, make_table_item(txt, sort_value=sort_v, align_right=right))

        self.domain_table.setSortingEnabled(was_sorting)

        # Restore previously selected domain (do NOT blindly select row 0 when a domain was already selected)
        target_row: int | None = None
        if prev_dom is not None:
            for r in range(self.domain_table.rowCount()):
                item = self.domain_table.item(r, 0)
                if item and item.text() == prev_dom:
                    target_row = r
                    break
        elif self.domain_table.rowCount() > 0:
            target_row = 0

        if target_row is not None:
            self.domain_table.selectRow(target_row)
            self.domain_table.blockSignals(False)
            self.domain_table.verticalScrollBar().setValue(prev_dom_scroll)
            self._on_domain_selected(preserve_scroll=prev_url_scroll if prev_dom is not None else 0)
        else:
            self.domain_table.blockSignals(False)
            self.domain_table.verticalScrollBar().setValue(prev_dom_scroll)
            self.url_table.setRowCount(0)
            if prev_dom is None:
                self.drill_lbl.setText("Select a website domain above to inspect exact URLs & visit timeframes")

    def _on_domain_selected(self, preserve_scroll: int = 0) -> None:
        rows = self.domain_table.selectionModel().selectedRows()
        if not rows:
            return
        dom = self.domain_table.item(rows[0].row(), 0).text()
        sess_list = sorted(self._domain_sessions.get(dom, []), key=lambda x: float(x["start_ts"]), reverse=True)
        self.drill_lbl.setText(f"Exact Visit Timeframes & URLs for: {dom} ({len(sess_list)} visits)")

        was_sorting = self.url_table.isSortingEnabled()
        self.url_table.setSortingEnabled(False)
        self.url_table.setRowCount(0)
        for idx, s in enumerate(sess_list[:300]):
            st = datetime.fromtimestamp(float(s["start_ts"]))
            en = datetime.fromtimestamp(float(s["end_ts"]))
            self.url_table.insertRow(idx)
            cells = [
                (st.strftime("%Y-%m-%d"), float(s["start_ts"]), False),
                (f"{st.strftime('%H:%M:%S')} -> {en.strftime('%H:%M:%S')}", float(s["start_ts"]), False),
                (format_duration(float(s["duration_sec"])), float(s["duration_sec"]), True),
                (format_duration(float(s["active_sec"])), float(s["active_sec"]), True),
                (s.get("app_display") or "Browser", (s.get("app_display") or "Browser").lower(), False),
                ((s.get("page_title") or s.get("window_title") or "")[:90], None, False),
                (s.get("site_url") or "(resolved from title)", None, False),
            ]
            payload = {"app_name": s.get("app_name"), "site_domain": dom}
            for c, (txt, sort_v, right) in enumerate(cells):
                self.url_table.setItem(
                    idx,
                    c,
                    make_table_item(txt, sort_value=sort_v, align_right=right, user_payload=payload if c == 0 else None),
                )
        self.url_table.setSortingEnabled(was_sorting)
        self.url_table.verticalScrollBar().setValue(preserve_scroll)

    def _on_domain_context_menu(self, pos: QPoint) -> None:
        idx = self.domain_table.indexAt(pos)
        if not idx.isValid():
            return
        dom_item = self.domain_table.item(idx.row(), 0)
        if not dom_item:
            return
        show_entity_context_menu(
            self,
            self.domain_table,
            pos,
            self.db,
            site_domain=dom_item.text(),
            on_changed=self.on_rules_changed,
        )

    def _on_url_context_menu(self, pos: QPoint) -> None:
        idx = self.url_table.indexAt(pos)
        if not idx.isValid():
            return
        first_item = self.url_table.item(idx.row(), 0)
        payload = first_item.data(Qt.ItemDataRole.UserRole + 1) if first_item else None
        if not isinstance(payload, dict):
            return
        show_entity_context_menu(
            self,
            self.url_table,
            pos,
            self.db,
            app_name=payload.get("app_name"),
            site_domain=payload.get("site_domain"),
            on_changed=self.on_rules_changed,
        )
