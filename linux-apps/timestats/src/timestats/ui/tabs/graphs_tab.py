"""Dedicated Statistical Graphs Studio tab (pure visualizations) for TimeStats."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...stats_engine import (
    acf,
    circadian_heatmap,
    compute_descriptive,
    correlation_analysis,
    daily_series,
    ecdf_and_survival,
    gaussian_kde,
    gini_coefficient,
    lorenz_curve,
    pacf,
    qq_plot_data,
    split_session_by_local_day,
    transition_matrix,
)
from ..charts import (
    ACFBarChart,
    BoxCompareChart,
    CategoryDonutChart,
    CircadianHeatmapChart,
    FocusVsOpenChart,
    HistogramKDEChart,
    HourlyProfileChart,
    LorenzCurveChart,
    MatrixHeatmapChart,
    ParetoBarChart,
    QQPlotChart,
    ScatterRegressionChart,
    SurvivalECDFChart,
    SwimlaneTimelineChart,
    TimeSeriesChart,
)
from ..theme import CATEGORY_COLORS, SERIES_COLORS


class GraphsTab(QWidget):
    """Dedicated multi-tab visualization studio containing strictly statistical graphs."""

    def __init__(self) -> None:
        super().__init__()
        self._sessions: list[dict[str, Any]] = []
        self._open_intervals: list[dict[str, Any]] = []
        self._start_ts: float | None = None
        self._end_ts: float | None = None
        self._metric = "active_sec"

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # Shared Graph Controls Bar
        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel("Target:"))
        self.target_combo = QComboBox()
        self.target_combo.setMinimumWidth(200)
        self.target_combo.currentIndexChanged.connect(self._recompute)
        ctrl.addWidget(self.target_combo)

        ctrl.addWidget(QLabel("Entity Mode:"))
        self.entity_combo = QComboBox()
        self.entity_combo.addItems(["Applications", "Websites / Domains"])
        self.entity_combo.currentIndexChanged.connect(self._recompute)
        ctrl.addWidget(self.entity_combo)

        self.log_chk = QCheckBox("Log Scale (ln(1+t))")
        self.log_chk.setChecked(True)
        self.log_chk.toggled.connect(self._recompute)
        ctrl.addWidget(self.log_chk)

        ctrl.addStretch(1)
        export_png_btn = QPushButton("📷 Export Graph Sheet (PNG)")
        export_png_btn.setObjectName("PrimaryBtn")
        export_png_btn.clicked.connect(self._export_current_png)
        ctrl.addWidget(export_png_btn)
        root.addLayout(ctrl)

        # Dedicated Graph Sub-Tabs
        self.graph_tabs = QTabWidget()

        # 1. Composition & Inequality
        comp_page = QWidget()
        comp_grid = QGridLayout(comp_page)
        comp_grid.setSpacing(10)
        self.donut_chart = CategoryDonutChart()
        self.lorenz_chart = LorenzCurveChart()
        self.app_pareto_chart = ParetoBarChart("Top Applications (Pareto)")
        self.focus_open_chart = FocusVsOpenChart()
        comp_grid.addWidget(self.donut_chart, 0, 0)
        comp_grid.addWidget(self.lorenz_chart, 0, 1)
        comp_grid.addWidget(self.app_pareto_chart, 1, 0)
        comp_grid.addWidget(self.focus_open_chart, 1, 1)
        self.graph_tabs.addTab(comp_page, "Composition & Inequality")

        # 2. Distributions & Fits
        dist_page = QWidget()
        dist_grid = QGridLayout(dist_page)
        dist_grid.setSpacing(10)
        self.hist_chart = HistogramKDEChart()
        self.surv_chart = SurvivalECDFChart()
        self.qq_chart = QQPlotChart()
        self.box_chart = BoxCompareChart()
        dist_grid.addWidget(self.hist_chart, 0, 0)
        dist_grid.addWidget(self.surv_chart, 0, 1)
        dist_grid.addWidget(self.qq_chart, 1, 0)
        dist_grid.addWidget(self.box_chart, 1, 1)
        self.graph_tabs.addTab(dist_page, "Distributions & Goodness-of-Fit")

        # 3. Time Series & Circadian
        ts_page = QWidget()
        ts_grid = QGridLayout(ts_page)
        ts_grid.setSpacing(10)
        self.hourly_chart = HourlyProfileChart()
        self.heatmap_chart = CircadianHeatmapChart()
        self.ts_chart = TimeSeriesChart()
        self.acf_chart = ACFBarChart()
        ts_grid.addWidget(self.hourly_chart, 0, 0)
        ts_grid.addWidget(self.heatmap_chart, 0, 1)
        ts_grid.addWidget(self.ts_chart, 1, 0)
        ts_grid.addWidget(self.acf_chart, 1, 1)
        self.graph_tabs.addTab(ts_page, "Time Series & Circadian")

        # 4. Relationships, Markov & Websites
        rel_page = QWidget()
        rel_lay = QVBoxLayout(rel_page)
        rel_lay.setContentsMargins(6, 8, 6, 6)
        rel_lay.setSpacing(8)

        scatter_ctrl = QHBoxLayout()
        scatter_ctrl.addWidget(QLabel("Scatter X:"))
        self.scatter_x_combo = QComboBox()
        self.scatter_x_combo.setMinimumWidth(190)
        self.scatter_x_combo.currentIndexChanged.connect(self._refresh_scatter)
        scatter_ctrl.addWidget(self.scatter_x_combo)
        scatter_ctrl.addWidget(QLabel("Scatter Y:"))
        self.scatter_y_combo = QComboBox()
        self.scatter_y_combo.setMinimumWidth(190)
        self.scatter_y_combo.currentIndexChanged.connect(self._refresh_scatter)
        scatter_ctrl.addWidget(self.scatter_y_combo)
        scatter_ctrl.addStretch(1)
        rel_lay.addLayout(scatter_ctrl)

        rel_grid = QGridLayout()
        rel_grid.setSpacing(10)
        self.site_pareto_chart = ParetoBarChart("Top Websites / Domains (Pareto)")
        self.markov_chart = MatrixHeatmapChart()
        self.scatter_chart = ScatterRegressionChart()
        self.swimlane_chart = SwimlaneTimelineChart()
        rel_grid.addWidget(self.site_pareto_chart, 0, 0)
        rel_grid.addWidget(self.markov_chart, 0, 1)
        rel_grid.addWidget(self.scatter_chart, 1, 0)
        rel_grid.addWidget(self.swimlane_chart, 1, 1)
        rel_lay.addLayout(rel_grid, 1)
        self.graph_tabs.addTab(rel_page, "Multivariate, Markov & Websites")

        root.addWidget(self.graph_tabs, 1)

    def update_data(
        self,
        sessions: list[dict[str, Any]],
        open_intervals: list[dict[str, Any]],
        start_ts: float | None,
        end_ts: float | None,
        metric: str = "active_sec",
    ) -> None:
        self._sessions = sessions
        self._open_intervals = open_intervals
        self._start_ts = start_ts
        self._end_ts = end_ts
        self._metric = metric

        app_totals: dict[str, float] = defaultdict(float)
        dom_totals: dict[str, float] = defaultdict(float)
        cat_totals: dict[str, float] = defaultdict(float)
        for s in sessions:
            v = float(s.get(metric, s["duration_sec"]))
            if v <= 0:
                continue
            app_totals[s.get("app_display") or s.get("app_name") or "Unknown"] += v
            if s.get("site_domain"):
                dom_totals[s["site_domain"]] += v
            cat_totals[s.get("category") or "Other"] += v

        prev_target = self.target_combo.currentData()
        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        self.target_combo.addItem("All Sessions", ("all", ""))
        entities: list[tuple[str, tuple[str, str]]] = []
        for k, _ in sorted(app_totals.items(), key=lambda kv: kv[1], reverse=True)[:12]:
            entities.append((f"App: {k}", ("app", k)))
        for k, _ in sorted(dom_totals.items(), key=lambda kv: kv[1], reverse=True)[:12]:
            entities.append((f"Site: {k}", ("domain", k)))
        for k, _ in sorted(cat_totals.items(), key=lambda kv: kv[1], reverse=True):
            entities.append((f"Category: {k}", ("category", k)))
        for lbl, payload in entities:
            self.target_combo.addItem(lbl, payload)
        if prev_target is not None and self.target_combo.findData(prev_target) >= 0:
            self.target_combo.setCurrentIndex(self.target_combo.findData(prev_target))
        self.target_combo.blockSignals(False)

        for combo, default_idx in ((self.scatter_x_combo, 0), (self.scatter_y_combo, 1)):
            prev = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            for lbl, payload in entities:
                combo.addItem(lbl, payload)
            if prev is not None and combo.findData(prev) >= 0:
                combo.setCurrentIndex(combo.findData(prev))
            elif combo.count() > default_idx:
                combo.setCurrentIndex(default_idx)
            combo.blockSignals(False)

        self._recompute()

    @staticmethod
    def _matches_entity(s: dict[str, Any], entity: tuple[str, str] | None) -> bool:
        if not entity:
            return False
        kind, val = entity
        if kind == "all":
            return True
        if kind == "app":
            return (s.get("app_display") or s.get("app_name")) == val
        if kind == "domain":
            return s.get("site_domain") == val
        if kind == "category":
            return (s.get("category") or "Other") == val
        return False

    def _recompute(self) -> None:
        target = self.target_combo.currentData() or ("all", "")
        entity_mode = "domain" if self.entity_combo.currentIndex() == 1 else "app"
        log_mode = self.log_chk.isChecked()

        filtered_sessions = [
            s for s in self._sessions
            if float(s.get(self._metric, s["duration_sec"])) > 0 and self._matches_entity(s, target)
        ]
        filtered_durs = [float(s.get(self._metric, s["duration_sec"])) for s in filtered_sessions]

        # 1. Composition & Inequality
        cat_totals: dict[str, float] = defaultdict(float)
        app_totals: dict[str, float] = defaultdict(float)
        app_cats: dict[str, str] = {}
        dom_totals: dict[str, float] = defaultdict(float)
        for s in self._sessions:
            v = float(s.get(self._metric, s["duration_sec"]))
            if v <= 0:
                continue
            cat = s.get("category") or "Other"
            cat_totals[cat] += v
            app_lbl = s.get("app_display") or s.get("app_name") or "Unknown"
            app_totals[app_lbl] += v
            app_cats[app_lbl] = cat
            if s.get("site_domain"):
                dom_totals[s["site_domain"]] += v

        donut_items = [
            (cat, val, CATEGORY_COLORS.get(cat))
            for cat, val in sorted(cat_totals.items(), key=lambda kv: kv[1], reverse=True)
        ]
        self.donut_chart.set_data(donut_items)

        lorenz_source = list(dom_totals.values()) if entity_mode == "domain" else list(app_totals.values())
        lorenz_lbl = "Websites / Domains" if entity_mode == "domain" else "Applications"
        self.lorenz_chart.set_data(
            lorenz_curve(lorenz_source),
            gini_coefficient(lorenz_source),
            entity_label=lorenz_lbl,
        )

        ranked_apps = sorted(
            ((k, v, CATEGORY_COLORS.get(app_cats.get(k, "Other"))) for k, v in app_totals.items()),
            key=lambda x: x[1],
            reverse=True,
        )
        self.app_pareto_chart.set_data(ranked_apps)

        app_open_totals: dict[str, float] = defaultdict(float)
        for iv in self._open_intervals:
            lbl = iv.get("app_display") or iv.get("app_name") or "Unknown"
            app_open_totals[lbl] += float(iv["duration_sec"])
        all_app_keys = set(app_totals.keys()) | set(app_open_totals.keys())
        focus_open_rows = sorted(
            ((k, app_totals.get(k, 0.0), app_open_totals.get(k, 0.0)) for k in all_app_keys),
            key=lambda x: max(x[1], x[2]),
            reverse=True,
        )
        self.focus_open_chart.set_data(focus_open_rows)

        # 2. Distributions & Fits
        desc = compute_descriptive(filtered_durs, bootstrap_reps=0)
        kx, ky, bw = gaussian_kde(filtered_durs, grid_points=100, log_transform=log_mode)
        self.hist_chart.subtitle = f"Silverman h = {bw:.3f} ({'log scale' if log_mode else 'linear sec'})"
        self.hist_chart.set_data(filtered_durs, kx, ky, desc.mean, desc.median, log_mode=log_mode)
        self.surv_chart.set_data(ecdf_and_survival(filtered_durs))
        self.qq_chart.set_data(qq_plot_data(filtered_durs, log_normal=log_mode), log_normal=log_mode)

        groups: dict[str, list[float]] = defaultdict(list)
        for s in self._sessions:
            dur = float(s.get(self._metric, s["duration_sec"]))
            if dur <= 0:
                continue
            lbl = s.get("site_domain") if entity_mode == "domain" else (s.get("app_display") or s.get("app_name") or "Unknown")
            if lbl:
                groups[lbl].append(dur)
        box_payload = []
        for lbl, vals in sorted(groups.items(), key=lambda kv: sum(kv[1]), reverse=True)[:8]:
            gd = compute_descriptive(vals, bootstrap_reps=0)
            box_payload.append(
                (
                    lbl,
                    {
                        "n": float(gd.n),
                        "min": gd.minimum,
                        "q1": gd.q1,
                        "median": gd.median,
                        "q3": gd.q3,
                        "p95": gd.p95,
                        "max": gd.maximum,
                        "mean": gd.mean,
                    },
                )
            )
        self.box_chart.set_data(box_payload)

        # 3. Time Series & Circadian
        hm = circadian_heatmap(filtered_sessions, metric=self._metric)
        self.heatmap_chart.set_data(hm)
        hourly_mins = [sum(hm[d][h] for d in range(7)) for h in range(24)]
        self.hourly_chart.set_data(hourly_mins)
        ts = daily_series(filtered_sessions, self._start_ts, self._end_ts, metric=self._metric)
        self.ts_chart.set_data(ts)
        ts_mins = ts.get("minutes", [])
        self.acf_chart.set_data(acf(ts_mins, max_lag=14), pacf(ts_mins, max_lag=14))

        # 4. Relationships, Markov & Websites
        ranked_sites = sorted(
            ((dom, val, SERIES_COLORS[i % len(SERIES_COLORS)]) for i, (dom, val) in enumerate(dom_totals.items())),
            key=lambda x: x[1],
            reverse=True,
        )
        self.site_pareto_chart.set_data(ranked_sites)
        self.markov_chart.set_data(transition_matrix(self._sessions, by=entity_mode, top_k=7))
        self.swimlane_chart.set_data(self._sessions, lane_mode=entity_mode)
        self._refresh_scatter()

    def _refresh_scatter(self) -> None:
        ex = self.scatter_x_combo.currentData()
        ey = self.scatter_y_combo.currentData()
        if not ex or not ey:
            self.scatter_chart.set_data([], [], [], {}, "X", "Y")
            return
        day_x: dict[str, float] = defaultdict(float)
        day_y: dict[str, float] = defaultdict(float)
        all_days: set[str] = set()
        for s in self._sessions:
            for d_str, dur in split_session_by_local_day(s, metric=self._metric):
                all_days.add(d_str)
                if self._matches_entity(s, ex):
                    day_x[d_str] += dur
                if self._matches_entity(s, ey):
                    day_y[d_str] += dur
        sorted_days = sorted(all_days)
        xs = [day_x.get(d, 0.0) for d in sorted_days]
        ys = [day_y.get(d, 0.0) for d in sorted_days]
        corr = correlation_analysis(xs, ys)
        self.scatter_chart.set_data(
            xs,
            ys,
            sorted_days,
            corr,
            self.scatter_x_combo.currentText(),
            self.scatter_y_combo.currentText(),
        )

    def _export_current_png(self) -> None:
        page = self.graph_tabs.currentWidget()
        if page is None:
            return
        default_name = f"timestats_graphs_{self.graph_tabs.currentIndex() + 1}.png"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Graph Sheet as PNG",
            str(Path.home() / default_name),
            "PNG Images (*.png)",
        )
        if path:
            pix = page.grab()
            pix.save(path, "PNG")
            QMessageBox.information(self, "Graph Exported", f"Saved high-res graph sheet to:\n{path}")
