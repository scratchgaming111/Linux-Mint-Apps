"""Distributions & Descriptive Statistics tab for TimeStats."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ...stats_engine import (
    compute_descriptive,
    ecdf_and_survival,
    format_duration,
    gaussian_kde,
    qq_plot_data,
)
from ..charts import (
    BoxCompareChart,
    HistogramKDEChart,
    QQPlotChart,
    SurvivalECDFChart,
)


class DistributionsTab(QWidget):
    """Parametric/non-parametric session duration EDA: moments, quantiles, KDE, survival, Q-Q."""

    def __init__(self) -> None:
        super().__init__()
        self._sessions: list[dict[str, Any]] = []
        self._metric = "active_sec"

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel("Distribution Target:"))
        self.target_combo = QComboBox()
        self.target_combo.setMinimumWidth(240)
        self.target_combo.currentIndexChanged.connect(self._recompute)
        ctrl.addWidget(self.target_combo)

        ctrl.addSpacing(12)
        self.log_kde_chk = QCheckBox("Log-Transform KDE & Q-Q (ln(1 + t))")
        self.log_kde_chk.setChecked(True)
        self.log_kde_chk.toggled.connect(self._recompute)
        ctrl.addWidget(self.log_kde_chk)
        ctrl.addStretch(1)
        root.addLayout(ctrl)

        # Descriptive stats card
        stat_box = QGroupBox("Descriptive Statistics & Confidence Intervals (Session Duration)")
        self.stat_grid = QGridLayout(stat_box)
        self.stat_grid.setSpacing(6)
        self._stat_labels: dict[str, QLabel] = {}
        stat_keys = [
            ("n", "Sample Size n"),
            ("total", "Total Σt"),
            ("mean", "Mean x̄"),
            ("trimmed", "10% Trimmed Mean"),
            ("ci_mean", "95% t-CI (μ)"),
            ("sd_se", "SD (s) / SE"),
            ("var_cv", "Variance / CV"),
            ("median", "Median Q₂"),
            ("ci_med", "95% Boot CI (Med)"),
            ("iqr", "Q₁ / Q₃ / IQR"),
            ("mad", "MAD (scaled)"),
            ("tail", "P90 / P95 / P99"),
            ("minmax", "Min / Max / Range"),
            ("shape", "Skew γ₁ / Excess Kurt"),
        ]
        for idx, (k, title) in enumerate(stat_keys):
            r = idx // 5
            c = (idx % 5) * 2
            lbl_k = QLabel(f"{title}:")
            lbl_k.setStyleSheet("color: #94a3b8; font-weight: 600;")
            lbl_v = QLabel("—")
            lbl_v.setStyleSheet("color: #f1f5f9;")
            self.stat_grid.addWidget(lbl_k, r, c)
            self.stat_grid.addWidget(lbl_v, r, c + 1)
            self._stat_labels[k] = lbl_v
        root.addWidget(stat_box)

        # 2x2 Charts Grid
        charts = QGridLayout()
        charts.setSpacing(10)
        self.hist_chart = HistogramKDEChart()
        self.surv_chart = SurvivalECDFChart()
        self.box_chart = BoxCompareChart()
        self.qq_chart = QQPlotChart()
        charts.addWidget(self.hist_chart, 0, 0)
        charts.addWidget(self.surv_chart, 0, 1)
        charts.addWidget(self.box_chart, 1, 0)
        charts.addWidget(self.qq_chart, 1, 1)
        root.addLayout(charts, 1)

    def update_data(self, sessions: list[dict[str, Any]], metric: str = "active_sec") -> None:
        self._sessions = sessions
        self._metric = metric

        prev = self.target_combo.currentData()
        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        self.target_combo.addItem("All Sessions", ("all", ""))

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

        for k, _ in sorted(app_totals.items(), key=lambda kv: kv[1], reverse=True)[:15]:
            self.target_combo.addItem(f"App: {k}", ("app", k))
        for k, _ in sorted(dom_totals.items(), key=lambda kv: kv[1], reverse=True)[:15]:
            self.target_combo.addItem(f"Site: {k}", ("domain", k))
        for k, _ in sorted(cat_totals.items(), key=lambda kv: kv[1], reverse=True):
            self.target_combo.addItem(f"Category: {k}", ("category", k))

        if prev is not None:
            idx = self.target_combo.findData(prev)
            if idx >= 0:
                self.target_combo.setCurrentIndex(idx)
        self.target_combo.blockSignals(False)
        self._recompute()

    def _recompute(self) -> None:
        target = self.target_combo.currentData() or ("all", "")
        kind, val = target
        filtered = []
        for s in self._sessions:
            dur = float(s.get(self._metric, s["duration_sec"]))
            if dur <= 0:
                continue
            if kind == "app" and (s.get("app_display") or s.get("app_name")) != val:
                continue
            if kind == "domain" and s.get("site_domain") != val:
                continue
            if kind == "category" and (s.get("category") or "Other") != val:
                continue
            filtered.append(dur)

        d = compute_descriptive(filtered)
        self._stat_labels["n"].setText(str(d.n))
        self._stat_labels["total"].setText(format_duration(d.total))
        self._stat_labels["mean"].setText(format_duration(d.mean))
        self._stat_labels["trimmed"].setText(format_duration(d.trimmed_mean_10))
        self._stat_labels["ci_mean"].setText(f"[{format_duration(d.ci95_mean_lo)}, {format_duration(d.ci95_mean_hi)}]")
        self._stat_labels["sd_se"].setText(f"{format_duration(d.sd)} / {format_duration(d.se)}")
        self._stat_labels["var_cv"].setText(f"{d.variance:.1f}s² / CV={d.cv:.2f}")
        self._stat_labels["median"].setText(format_duration(d.median))
        self._stat_labels["ci_med"].setText(f"[{format_duration(d.ci95_median_lo)}, {format_duration(d.ci95_median_hi)}]")
        self._stat_labels["iqr"].setText(f"{format_duration(d.q1)} / {format_duration(d.q3)} / {format_duration(d.iqr)}")
        self._stat_labels["mad"].setText(format_duration(d.mad))
        self._stat_labels["tail"].setText(f"{format_duration(d.p90)} / {format_duration(d.p95)} / {format_duration(d.p99)}")
        self._stat_labels["minmax"].setText(f"{format_duration(d.minimum)} / {format_duration(d.maximum)} ({format_duration(d.value_range)})")
        self._stat_labels["shape"].setText(f"{d.skewness:+.2f} / {d.excess_kurtosis:+.2f}")

        log_mode = self.log_kde_chk.isChecked()
        kx, ky, bw = gaussian_kde(filtered, grid_points=100, log_transform=log_mode)
        self.hist_chart.subtitle = f"Silverman bandwidth h = {bw:.3f} ({'log scale' if log_mode else 'linear sec'})"
        self.hist_chart.set_data(filtered, kx, ky, d.mean, d.median, log_mode=log_mode)

        self.surv_chart.set_data(ecdf_and_survival(filtered))
        self.qq_chart.set_data(qq_plot_data(filtered, log_normal=log_mode), log_normal=log_mode)

        # Boxplots across top 8 apps (or domains if site target selected)
        groups: dict[str, list[float]] = defaultdict(list)
        for s in self._sessions:
            dur = float(s.get(self._metric, s["duration_sec"]))
            if dur <= 0:
                continue
            if kind == "domain":
                lbl = s.get("site_domain")
                if not lbl:
                    continue
            else:
                lbl = s.get("app_display") or s.get("app_name") or "Unknown"
            groups[lbl].append(dur)

        top_groups = sorted(groups.items(), key=lambda kv: sum(kv[1]), reverse=True)[:8]
        box_payload = []
        for lbl, vals in top_groups:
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
