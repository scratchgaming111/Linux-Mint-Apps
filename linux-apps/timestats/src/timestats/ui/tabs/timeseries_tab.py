"""Time Series, Circadian Heatmap & Markov Transitions tab for TimeStats."""

from __future__ import annotations

from typing import Any

from PyQt6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ...stats_engine import (
    acf,
    circadian_heatmap,
    daily_series,
    pacf,
    transition_matrix,
)
from ..charts import (
    ACFBarChart,
    CircadianHeatmapChart,
    MatrixHeatmapChart,
    TimeSeriesChart,
)


class TimeSeriesTab(QWidget):
    """Circadian 7x24 heatmap, daily trend/SMA, autocorrelation ACF, and Markov transitions."""

    def __init__(self) -> None:
        super().__init__()
        self._sessions: list[dict[str, Any]] = []
        self._start_ts: float | None = None
        self._end_ts: float | None = None
        self._metric = "active_sec"

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel("Markov Transition Entity:"))
        self.markov_combo = QComboBox()
        self.markov_combo.addItems(["Applications", "Websites / Domains"])
        self.markov_combo.currentIndexChanged.connect(self._refresh_markov)
        ctrl.addWidget(self.markov_combo)
        ctrl.addStretch(1)
        self.stationary_lbl = QLabel("")
        self.stationary_lbl.setStyleSheet("color: #94a3b8;")
        ctrl.addWidget(self.stationary_lbl)
        root.addLayout(ctrl)

        grid = QGridLayout()
        grid.setSpacing(10)
        self.heatmap_chart = CircadianHeatmapChart()
        self.ts_chart = TimeSeriesChart()
        self.acf_chart = ACFBarChart()
        self.markov_chart = MatrixHeatmapChart()

        grid.addWidget(self.heatmap_chart, 0, 0)
        grid.addWidget(self.ts_chart, 0, 1)
        grid.addWidget(self.acf_chart, 1, 0)
        grid.addWidget(self.markov_chart, 1, 1)
        root.addLayout(grid, 1)

    def update_data(
        self,
        sessions: list[dict[str, Any]],
        start_ts: float | None,
        end_ts: float | None,
        metric: str = "active_sec",
    ) -> None:
        self._sessions = sessions
        self._start_ts = start_ts
        self._end_ts = end_ts
        self._metric = metric

        self.heatmap_chart.set_data(circadian_heatmap(sessions, metric=metric))
        ts = daily_series(sessions, start_ts, end_ts, metric=metric)
        self.ts_chart.set_data(ts)
        ts_mins = ts.get("minutes", [])
        self.acf_chart.set_data(acf(ts_mins, max_lag=14), pacf(ts_mins, max_lag=14))
        self._refresh_markov()

    def _refresh_markov(self) -> None:
        by = "domain" if self.markov_combo.currentIndex() == 1 else "app"
        mat = transition_matrix(self._sessions, by=by, top_k=7)
        self.markov_chart.set_data(mat)
        labels = mat.get("labels", [])
        stat = mat.get("stationary", [])
        if labels and stat:
            top_pi = sorted(zip(labels, stat), key=lambda x: x[1], reverse=True)[:4]
            txt = "Stationary π: " + " | ".join(f"{k}: {v:.2f}" for k, v in top_pi)
            self.stationary_lbl.setText(txt)
        else:
            self.stationary_lbl.setText("")
