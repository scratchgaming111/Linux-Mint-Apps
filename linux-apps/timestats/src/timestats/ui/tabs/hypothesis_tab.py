"""Hypothesis Testing & Correlation Lab tab for TimeStats."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ...stats_engine import (
    chi_square_independence,
    compute_descriptive,
    correlation_analysis,
    format_duration,
    format_p_value,
    log_rank_test,
    mann_whitney_u,
    split_session_by_local_day,
    welch_t_test,
)
from ..charts import ScatterRegressionChart


class HypothesisTab(QWidget):
    """Two-sample parametric/non-parametric testing, Chi-square, and daily correlation lab."""

    def __init__(self) -> None:
        super().__init__()
        self._sessions: list[dict[str, Any]] = []
        self._metric = "active_sec"

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        split = QSplitter(Qt.Orientation.Vertical)

        # Top section: Two-Sample Hypothesis Lab
        hyp_box = QGroupBox("Two-Sample Hypothesis Lab (Welch's t-Test, Mann-Whitney U, Effect Sizes & χ²)")
        hyp_lay = QVBoxLayout(hyp_box)

        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel("Design:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItems([
            "Entity A vs Entity B (Session Durations)",
            "Weekday vs Weekend (Session Durations)",
            "Daytime (08-18) vs Night (18-04)",
            "Browser vs Native Apps",
        ])
        self.mode_combo.currentIndexChanged.connect(self._on_mode_change)
        ctrl.addWidget(self.mode_combo)

        ctrl.addWidget(QLabel("Group A:"))
        self.grp_a_combo = QComboBox()
        self.grp_a_combo.setMinimumWidth(180)
        self.grp_a_combo.currentIndexChanged.connect(self._run_tests)
        ctrl.addWidget(self.grp_a_combo)

        ctrl.addWidget(QLabel("Group B:"))
        self.grp_b_combo = QComboBox()
        self.grp_b_combo.setMinimumWidth(180)
        self.grp_b_combo.currentIndexChanged.connect(self._run_tests)
        ctrl.addWidget(self.grp_b_combo)
        ctrl.addStretch(1)
        hyp_lay.addLayout(ctrl)

        res_grid = QGridLayout()
        res_grid.setSpacing(8)
        self._test_labels: dict[str, QLabel] = {}
        fields = [
            ("n_ab", "Sample Sizes (nA / nB)"),
            ("means", "Means (x̄A vs x̄B)"),
            ("medians", "Medians (Q₂A vs Q₂B)"),
            ("welch", "Welch t-test (t, df, p)"),
            ("ci_diff", "95% CI (μA - μB)"),
            ("effect_d", "Cohen's d / Hedges' g"),
            ("mwu", "Mann-Whitney U (z, p)"),
            ("cliff", "Cliff's δ / Rank-biserial r"),
            ("chi2", "Time-of-Day χ² (df, p, V)"),
            ("logrank", "Survival Log-Rank (χ², p, HR)"),
            ("verdict", "Statistical Conclusion (α=0.05)"),
        ]
        for idx, (k, title) in enumerate(fields):
            r = idx // 2
            c = (idx % 2) * 2
            lk = QLabel(f"{title}:")
            lk.setStyleSheet("color: #94a3b8; font-weight: 600;")
            lv = QLabel("—")
            lv.setWordWrap(True)
            res_grid.addWidget(lk, r, c)
            res_grid.addWidget(lv, r, c + 1)
            self._test_labels[k] = lv
        hyp_lay.addLayout(res_grid)
        split.addWidget(hyp_box)

        # Bottom section: Bivariate Daily Correlation Lab
        corr_box = QGroupBox("Daily Bivariate Correlation & OLS Regression Explorer (Minutes / Day)")
        corr_lay = QVBoxLayout(corr_box)
        c_ctrl = QHBoxLayout()
        c_ctrl.addWidget(QLabel("X Variable:"))
        self.corr_x_combo = QComboBox()
        self.corr_x_combo.setMinimumWidth(200)
        self.corr_x_combo.currentIndexChanged.connect(self._run_correlation)
        c_ctrl.addWidget(self.corr_x_combo)

        c_ctrl.addWidget(QLabel("Y Variable:"))
        self.corr_y_combo = QComboBox()
        self.corr_y_combo.setMinimumWidth(200)
        self.corr_y_combo.currentIndexChanged.connect(self._run_correlation)
        c_ctrl.addWidget(self.corr_y_combo)

        self.corr_summary_lbl = QLabel("")
        self.corr_summary_lbl.setStyleSheet("color: #38bdf8; font-weight: 600;")
        c_ctrl.addWidget(self.corr_summary_lbl, 1)
        corr_lay.addLayout(c_ctrl)

        self.scatter_chart = ScatterRegressionChart()
        corr_lay.addWidget(self.scatter_chart, 1)
        split.addWidget(corr_box)

        split.setSizes([300, 420])
        root.addWidget(split, 1)

    def update_data(self, sessions: list[dict[str, Any]], metric: str = "active_sec") -> None:
        self._sessions = sessions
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

        entities: list[tuple[str, tuple[str, str]]] = []
        for k, _ in sorted(app_totals.items(), key=lambda kv: kv[1], reverse=True)[:12]:
            entities.append((f"App: {k}", ("app", k)))
        for k, _ in sorted(dom_totals.items(), key=lambda kv: kv[1], reverse=True)[:12]:
            entities.append((f"Site: {k}", ("domain", k)))
        for k, _ in sorted(cat_totals.items(), key=lambda kv: kv[1], reverse=True):
            entities.append((f"Category: {k}", ("category", k)))

        for combo, default_idx in (
            (self.grp_a_combo, 0),
            (self.grp_b_combo, 1),
            (self.corr_x_combo, 0),
            (self.corr_y_combo, 1),
        ):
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

        self._on_mode_change()
        self._run_correlation()

    def _on_mode_change(self) -> None:
        custom = self.mode_combo.currentIndex() == 0
        self.grp_a_combo.setEnabled(custom)
        self.grp_b_combo.setEnabled(custom)
        self._run_tests()

    @staticmethod
    def _matches_entity(s: dict[str, Any], entity: tuple[str, str] | None) -> bool:
        if not entity:
            return False
        kind, val = entity
        if kind == "app":
            return (s.get("app_display") or s.get("app_name")) == val
        if kind == "domain":
            return s.get("site_domain") == val
        if kind == "category":
            return (s.get("category") or "Other") == val
        return False

    def _run_tests(self) -> None:
        mode = self.mode_combo.currentIndex()
        grp_a: list[float] = []
        grp_b: list[float] = []
        bins_a = [0.0, 0.0, 0.0]  # Morning(6-12), Afternoon(12-18), Evening/Night(18-6)
        bins_b = [0.0, 0.0, 0.0]

        ea = self.grp_a_combo.currentData()
        eb = self.grp_b_combo.currentData()

        for s in self._sessions:
            dur = float(s.get(self._metric, s["duration_sec"]))
            if dur <= 0:
                continue
            dt = datetime.fromtimestamp(float(s["start_ts"]))
            hr = dt.hour
            tod_idx = 0 if 6 <= hr < 12 else (1 if 12 <= hr < 18 else 2)

            in_a = False
            in_b = False
            if mode == 0:
                in_a = self._matches_entity(s, ea)
                in_b = self._matches_entity(s, eb)
            elif mode == 1:
                if dt.weekday() < 5:
                    in_a = True
                else:
                    in_b = True
            elif mode == 2:
                if 8 <= hr < 18:
                    in_a = True
                elif hr >= 18 or hr < 4:
                    in_b = True
            elif mode == 3:
                if s.get("is_browser"):
                    in_a = True
                else:
                    in_b = True

            if in_a:
                grp_a.append(dur)
                bins_a[tod_idx] += 1
            elif in_b:
                grp_b.append(dur)
                bins_b[tod_idx] += 1

        if len(grp_a) < 2 or len(grp_b) < 2:
            for k in self._test_labels:
                self._test_labels[k].setText("Need ≥ 2 sessions in both Group A and Group B")
            return

        da = compute_descriptive(grp_a, bootstrap_reps=0)
        db = compute_descriptive(grp_b, bootstrap_reps=0)
        wt = welch_t_test(grp_a, grp_b)
        mw = mann_whitney_u(grp_a, grp_b)
        chi = chi_square_independence([bins_a, bins_b])
        lr = log_rank_test(grp_a, grp_b)

        self._test_labels["n_ab"].setText(f"{da.n} vs {db.n}")
        self._test_labels["means"].setText(f"{format_duration(da.mean)} (s={format_duration(da.sd)}) vs {format_duration(db.mean)} (s={format_duration(db.sd)})")
        self._test_labels["medians"].setText(f"{format_duration(da.median)} [IQR {format_duration(da.iqr)}] vs {format_duration(db.median)} [IQR {format_duration(db.iqr)}]")
        self._test_labels["welch"].setText(f"t = {wt['t_stat']:+.3f}, df = {wt['df']:.1f}, p = {format_p_value(wt['p_value'])}")
        self._test_labels["ci_diff"].setText(f"{wt['diff']:+.1f}s  [{wt['ci95_lo']:+.1f}s, {wt['ci95_hi']:+.1f}s]")
        self._test_labels["effect_d"].setText(f"d = {wt['cohens_d']:+.3f} | Hedges' g = {wt['hedges_g']:+.3f}")
        self._test_labels["mwu"].setText(f"U = {mw['u1']:.1f}, z = {mw['z']:+.3f}, p = {format_p_value(mw['p_value'])}")
        self._test_labels["cliff"].setText(f"δ = {mw['cliffs_delta']:+.3f} (non-parametric effect)")
        self._test_labels["chi2"].setText(f"χ² = {chi['chi2']:.2f}, df = {int(chi['df'])}, p = {format_p_value(chi['p_value'])}, V = {chi['cramers_v']:.3f}")
        self._test_labels["logrank"].setText(f"χ² = {lr['chi2']:.2f}, df = 1, p = {format_p_value(lr['p_value'])}, HR = {lr['hazard_ratio']:.2f}")

        sig_t = wt["p_value"] < 0.05
        sig_u = mw["p_value"] < 0.05
        sig_lr = lr["p_value"] < 0.05
        if sig_t and sig_u:
            verdict = "Reject H₀ (both Welch t & Mann-Whitney p < 0.05)"
        elif sig_u:
            verdict = "Reject H₀ non-parametrically (Mann-Whitney p < 0.05; skewed data)"
        elif sig_t:
            verdict = "Welch t p < 0.05 (check skewness / outliers with Mann-Whitney)"
        elif sig_lr:
            verdict = "Survival curves differ (Log-Rank p < 0.05)"
        else:
            verdict = "Fail to reject H₀ (no significant difference at α = 0.05)"
        self._test_labels["verdict"].setText(verdict)

    def _run_correlation(self) -> None:
        ex = self.corr_x_combo.currentData()
        ey = self.corr_y_combo.currentData()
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
            self.corr_x_combo.currentText(),
            self.corr_y_combo.currentText(),
        )
        if len(xs) >= 3:
            self.corr_summary_lbl.setText(
                f"n={len(xs)} days | OLS: ŷ = {corr['ols_slope']:+.3f}x + {corr['ols_intercept']:.1f} | R²={corr['pearson_r']**2:.3f}"
            )
        else:
            self.corr_summary_lbl.setText(f"n={len(xs)} days (need ≥3 days)")
