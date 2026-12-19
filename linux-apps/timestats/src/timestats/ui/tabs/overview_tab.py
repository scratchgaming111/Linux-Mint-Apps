"""Overview & KPIs tab for TimeStats."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QSplitter,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ...stats_engine import (
    compute_descriptive,
    compute_goal_adherence,
    format_duration,
    gini_coefficient,
    shannon_entropy,
    transition_matrix,
)
from ..charts import ParetoBarChart
from ..theme import CATEGORY_COLORS, PALETTE, SERIES_COLORS
from ..widgets import make_table_item


def _make_kpi_card(title: str) -> tuple[QFrame, QLabel, QLabel]:
    card = QFrame()
    card.setObjectName("Card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(12, 10, 12, 10)
    lay.setSpacing(3)
    lbl_t = QLabel(title)
    lbl_t.setObjectName("KpiTitle")
    lbl_v = QLabel("—")
    lbl_v.setObjectName("KpiValue")
    lbl_s = QLabel("")
    lbl_s.setObjectName("KpiSub")
    lay.addWidget(lbl_t)
    lay.addWidget(lbl_v)
    lay.addWidget(lbl_s)
    return card, lbl_v, lbl_s


class OverviewTab(QWidget):
    """Executive statistical overview: KPIs, entropy/Gini, ranked apps & websites, Pareto."""

    def __init__(self) -> None:
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # KPI Grid (2 rows x 4 cards)
        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(10)
        self.kpi_focus = _make_kpi_card("Active Focus Time")
        self.kpi_open = _make_kpi_card("Total App Open Time")
        self.kpi_dist = _make_kpi_card("Session Mean / Median")
        self.kpi_iqr = _make_kpi_card("Spread (SD / IQR / Skew)")
        self.kpi_entropy = _make_kpi_card("Shannon Entropy H")
        self.kpi_gini = _make_kpi_card("Gini Concentration G")
        self.kpi_switches = _make_kpi_card("Context Switch Rate")
        self.kpi_top = _make_kpi_card("Dominant App / Site")

        cards = [
            self.kpi_focus,
            self.kpi_open,
            self.kpi_dist,
            self.kpi_iqr,
            self.kpi_entropy,
            self.kpi_gini,
            self.kpi_switches,
            self.kpi_top,
        ]
        for idx, (card, _, _) in enumerate(cards):
            kpi_grid.addWidget(card, idx // 4, idx % 4)
        root.addLayout(kpi_grid)

        # Daily Category Goals & Streaks Banner
        self.goals_frame = QFrame()
        self.goals_frame.setObjectName("Card")
        gf_lay = QVBoxLayout(self.goals_frame)
        gf_lay.setContentsMargins(12, 8, 12, 8)
        gf_lay.setSpacing(6)
        hdr_row = QHBoxLayout()
        hdr_title = QLabel("DAILY CATEGORY GOALS & STREAKS")
        hdr_title.setObjectName("KpiTitle")
        self.goals_summary_lbl = QLabel("No daily category goals configured (set targets/caps in Tab 8)")
        self.goals_summary_lbl.setStyleSheet(f"color: {PALETTE['text_muted']}; font-size: 12px;")
        hdr_row.addWidget(hdr_title)
        hdr_row.addSpacing(12)
        hdr_row.addWidget(self.goals_summary_lbl, 1)
        gf_lay.addLayout(hdr_row)

        self.goals_bars_layout = QHBoxLayout()
        self.goals_bars_layout.setSpacing(10)
        gf_lay.addLayout(self.goals_bars_layout)
        root.addWidget(self.goals_frame)

        # Charts row (App Pareto + Category Pareto)
        charts_split = QSplitter(Qt.Orientation.Horizontal)
        self.app_pareto = ParetoBarChart("Top Applications (Focus Time + Cumulative %)")
        self.site_pareto = ParetoBarChart("Top Websites / Domains (Focus Time + Cumulative %)")
        charts_split.addWidget(self.app_pareto)
        charts_split.addWidget(self.site_pareto)
        charts_split.setSizes([500, 500])
        root.addWidget(charts_split, 1)

        # Tables row
        tables_split = QSplitter(Qt.Orientation.Horizontal)

        self.app_table = self._build_table(
            ["Application", "Sessions", "Focus Time", "Open Time", "Mean", "Median [IQR]", "Share %"]
        )
        self.site_table = self._build_table(
            ["Website Domain", "Visits", "Focus Time", "Tab Open Time", "Mean", "Median", "Share %"]
        )
        tables_split.addWidget(self.app_table)
        tables_split.addWidget(self.site_table)
        tables_split.setSizes([520, 480])
        root.addWidget(tables_split, 1)

    @staticmethod
    def _build_table(headers: list[str]) -> QTableWidget:
        tbl = QTableWidget(0, len(headers))
        tbl.setHorizontalHeaderLabels(headers)
        tbl.setAlternatingRowColors(True)
        tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tbl.setSortingEnabled(True)
        tbl.verticalHeader().setVisible(False)
        hdr = tbl.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in range(1, len(headers)):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        return tbl

    def _render_goals(self, sessions: list[dict[str, Any]], goals: list[Any] | None, metric: str) -> None:
        while self.goals_bars_layout.count():
            item = self.goals_bars_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if not goals:
            self.goals_summary_lbl.setText("No daily category goals configured (add targets or caps in Tab 8)")
            return

        res = compute_goal_adherence(sessions, goals, metric=metric)
        self.goals_summary_lbl.setText(
            f"Today Adherence: {res['met_today']}/{res['total_goals']} met ({res['adherence_pct']:.0f}%) | "
            f"Best Streak: {res['best_streak']} day(s)"
        )
        for g in res["items"][:6]:
            pill = QFrame()
            pill.setStyleSheet(f"background-color: {PALETTE['card_alt']}; border: 1px solid {PALETTE['border']}; border-radius: 6px;")
            pl = QVBoxLayout(pill)
            pl.setContentsMargins(8, 6, 8, 6)
            pl.setSpacing(3)
            op = "≥" if g["goal_type"] == "min" else "≤"
            status_col = PALETTE["green"] if g["met_today"] else (PALETTE["amber"] if g["goal_type"] == "min" else PALETTE["red"])
            lbl = QLabel(
                f"{g['category']} ({op}{g['target_minutes']:.0f}m) · {g['today_minutes']:.0f}m · 🔥{g['streak_days']}d"
            )
            lbl.setStyleSheet(f"color: {status_col}; font-size: 11px; font-weight: 600; border: none;")
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(max(0, min(100, int(round(g["pct"])))))
            bar.setTextVisible(False)
            bar.setFixedHeight(6)
            bar.setStyleSheet(
                f"QProgressBar {{ background: {PALETTE['surface']}; border: none; border-radius: 3px; }} "
                f"QProgressBar::chunk {{ background: {status_col}; border-radius: 3px; }}"
            )
            pl.addWidget(lbl)
            pl.addWidget(bar)
            self.goals_bars_layout.addWidget(pill, 1)

    def update_data(
        self,
        sessions: list[dict[str, Any]],
        open_intervals: list[dict[str, Any]],
        site_intervals: list[dict[str, Any]],
        metric: str = "active_sec",
        goals: list[Any] | None = None,
    ) -> None:
        self._render_goals(sessions, goals, metric)
        durations = [float(s.get(metric, s["duration_sec"])) for s in sessions if float(s.get(metric, s["duration_sec"])) > 0]
        desc = compute_descriptive(durations)
        total_focus = sum(durations)
        total_open = sum(float(iv["duration_sec"]) for iv in open_intervals)
        ratio = (total_focus / total_open * 100.0) if total_open > 0 else 0.0

        self.kpi_focus[1].setText(format_duration(total_focus))
        self.kpi_focus[2].setText(f"{desc.n} sessions")

        self.kpi_open[1].setText(format_duration(total_open))
        self.kpi_open[2].setText(f"Focus/Open ratio: {ratio:.1f}% ({len(open_intervals)} opens)")

        self.kpi_dist[1].setText(f"{format_duration(desc.mean)} / {format_duration(desc.median)}")
        self.kpi_dist[2].setText(f"95% CI(μ): [{format_duration(desc.ci95_mean_lo)}, {format_duration(desc.ci95_mean_hi)}]")

        self.kpi_iqr[1].setText(f"{format_duration(desc.sd)} / {format_duration(desc.iqr)}")
        self.kpi_iqr[2].setText(f"Skew γ₁={desc.skewness:+.2f} | Kurt={desc.excess_kurtosis:+.2f}")

        # Group by App
        app_durs: dict[str, list[float]] = defaultdict(list)
        app_cats: dict[str, str] = {}
        for s in sessions:
            val = float(s.get(metric, s["duration_sec"]))
            if val <= 0:
                continue
            lbl = s.get("app_display") or s.get("app_name") or "Unknown"
            app_durs[lbl].append(val)
            app_cats[lbl] = s.get("category", "Other")

        app_open_totals: dict[str, float] = defaultdict(float)
        for iv in open_intervals:
            lbl = iv.get("app_display") or iv.get("app_name") or "Unknown"
            app_open_totals[lbl] += float(iv["duration_sec"])

        app_totals = {k: sum(v) for k, v in app_durs.items()}
        for k in app_open_totals:
            app_totals.setdefault(k, 0.0)

        ent = shannon_entropy(list(app_totals.values()))
        gini = gini_coefficient([v for v in app_totals.values() if v > 0])
        tm = transition_matrix(sessions, by="app", top_k=8)

        self.kpi_entropy[1].setText(f"{ent['entropy_bits']:.2f} bits")
        self.kpi_entropy[2].setText(f"Evenness J={ent['evenness']:.2f} | Eff. Apps={ent['perplexity']:.1f}")

        self.kpi_gini[1].setText(f"{gini:.3f}")
        self.kpi_gini[2].setText("0 = uniform, 1 = concentrated")

        self.kpi_switches[1].setText(f"{tm['switches_per_hour']:.1f} / hr")
        self.kpi_switches[2].setText(f"{tm['switch_count']} total transitions")

        # Group by Website Domain
        dom_durs: dict[str, list[float]] = defaultdict(list)
        for s in sessions:
            dom = s.get("site_domain")
            val = float(s.get(metric, s["duration_sec"]))
            if dom and val > 0:
                dom_durs[dom].append(val)

        dom_open_totals: dict[str, float] = defaultdict(float)
        for iv in site_intervals:
            dom_open_totals[iv["site_domain"]] += float(iv["duration_sec"])

        top_app = max(app_totals.items(), key=lambda kv: kv[1], default=("—", 0.0))
        top_dom = max(((k, sum(v)) for k, v in dom_durs.items()), key=lambda kv: kv[1], default=("—", 0.0))
        self.kpi_top[1].setText(top_app[0])
        self.kpi_top[2].setText(f"Top site: {top_dom[0]} ({format_duration(top_dom[1])})")

        # Populate Pareto charts
        ranked_apps = sorted(
            ((k, sum(app_durs.get(k, [])), CATEGORY_COLORS.get(app_cats.get(k, "Other"))) for k in app_totals),
            key=lambda x: x[1],
            reverse=True,
        )
        self.app_pareto.set_data(ranked_apps)

        ranked_sites = sorted(
            ((dom, sum(vals), SERIES_COLORS[i % len(SERIES_COLORS)]) for i, (dom, vals) in enumerate(dom_durs.items())),
            key=lambda x: x[1],
            reverse=True,
        )
        self.site_pareto.set_data(ranked_sites)

        # Populate App Table (disable sorting during batch insert to keep row integrity)
        app_sort = self.app_table.isSortingEnabled()
        self.app_table.setSortingEnabled(False)
        self.app_table.setRowCount(0)
        for row_idx, (app_lbl, foc_sum, _) in enumerate(ranked_apps[:50]):
            vals = app_durs.get(app_lbl, [])
            d_app = compute_descriptive(vals, bootstrap_reps=0)
            open_sum = app_open_totals.get(app_lbl, 0.0)
            share = (foc_sum / total_focus * 100.0) if total_focus > 0 else 0.0
            self.app_table.insertRow(row_idx)
            row_cells = [
                (app_lbl, app_lbl.lower(), False),
                (str(len(vals)), len(vals), True),
                (format_duration(foc_sum), foc_sum, True),
                (format_duration(open_sum), open_sum, True),
                (format_duration(d_app.mean) if vals else "—", d_app.mean if vals else -1.0, True),
                (f"{format_duration(d_app.median)} [{format_duration(d_app.iqr)}]" if vals else "—", d_app.median if vals else -1.0, True),
                (f"{share:.1f}%", share, True),
            ]
            for c, (txt, sort_v, right) in enumerate(row_cells):
                self.app_table.setItem(row_idx, c, make_table_item(txt, sort_value=sort_v, align_right=right))
        self.app_table.setSortingEnabled(app_sort)

        # Populate Website Table
        total_web = sum(sum(v) for v in dom_durs.values())
        all_doms = set(dom_durs.keys()) | set(dom_open_totals.keys())
        ranked_web = sorted(all_doms, key=lambda d: sum(dom_durs.get(d, [])), reverse=True)
        site_sort = self.site_table.isSortingEnabled()
        self.site_table.setSortingEnabled(False)
        self.site_table.setRowCount(0)
        for row_idx, dom in enumerate(ranked_web[:50]):
            vals = dom_durs.get(dom, [])
            foc_sum = sum(vals)
            d_web = compute_descriptive(vals, bootstrap_reps=0)
            tab_open = dom_open_totals.get(dom, 0.0)
            share = (foc_sum / total_web * 100.0) if total_web > 0 else 0.0
            self.site_table.insertRow(row_idx)
            row_cells = [
                (dom, dom.lower(), False),
                (str(len(vals)), len(vals), True),
                (format_duration(foc_sum), foc_sum, True),
                (format_duration(tab_open), tab_open, True),
                (format_duration(d_web.mean) if vals else "—", d_web.mean if vals else -1.0, True),
                (format_duration(d_web.median) if vals else "—", d_web.median if vals else -1.0, True),
                (f"{share:.1f}%", share, True),
            ]
            for c, (txt, sort_v, right) in enumerate(row_cells):
                self.site_table.setItem(row_idx, c, make_table_item(txt, sort_value=sort_v, align_right=right))
        self.site_table.setSortingEnabled(site_sort)
