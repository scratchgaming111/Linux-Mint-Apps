"""Custom interactive vector chart widgets (QPainter) for TimeStats."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QSizePolicy, QToolTip, QWidget

from ..stats_engine import format_duration, format_p_value
from .theme import CATEGORY_COLORS, PALETTE, SERIES_COLORS


class BaseChartWidget(QWidget):
    """Base widget providing dark card styling, title header, and hover hitboxes."""

    def __init__(self, title: str = "", subtitle: str = "", min_height: int = 260) -> None:
        super().__init__()
        self.title = title
        self.subtitle = subtitle
        self.setMinimumHeight(min_height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self._hitboxes: list[tuple[QRectF, str]] = []

    def _begin_paint(self, painter: QPainter) -> QRectF:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect())
        painter.fillRect(rect, QColor(PALETTE["card"]))
        painter.setPen(QPen(QColor(PALETTE["border"]), 1))
        painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)

        top_y = 14.0
        if self.title:
            f = QFont(self.font())
            f.setPointSize(10)
            f.setBold(True)
            painter.setFont(f)
            painter.setPen(QColor(PALETTE["text"]))
            painter.drawText(QRectF(14, top_y, rect.width() - 28, 20), Qt.AlignmentFlag.AlignLeft, self.title)
            top_y += 20
        if self.subtitle:
            f2 = QFont(self.font())
            f2.setPointSize(8)
            painter.setFont(f2)
            painter.setPen(QColor(PALETTE["text_muted"]))
            painter.drawText(QRectF(14, top_y, rect.width() - 28, 16), Qt.AlignmentFlag.AlignLeft, self.subtitle)
            top_y += 18

        return QRectF(56, top_y + 8, max(60.0, rect.width() - 78), max(40.0, rect.height() - top_y - 42))

    def _draw_empty(self, painter: QPainter, plot: QRectF, msg: str = "No observations in selected timeframe") -> None:
        painter.setPen(QColor(PALETTE["text_muted"]))
        f = QFont(self.font())
        f.setPointSize(9)
        painter.setFont(f)
        painter.drawText(plot, Qt.AlignmentFlag.AlignCenter, msg)

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        for rect, tip in self._hitboxes:
            if rect.contains(pos):
                QToolTip.showText(event.globalPosition().toPoint(), tip, self)
                return
        QToolTip.hideText()
        super().mouseMoveEvent(event)


class ParetoBarChart(BaseChartWidget):
    """Horizontal ranked bar chart with cumulative % line (Pareto / Concentration)."""

    def __init__(self, title: str = "Ranked Time Distribution (Pareto)", subtitle: str = "") -> None:
        super().__init__(title, subtitle, min_height=280)
        self._items: list[tuple[str, float, str]] = []  # (label, seconds, color)

    def set_data(self, items: list[tuple[str, float, str | None]]) -> None:
        self._items = [
            (lbl, float(val), col or SERIES_COLORS[i % len(SERIES_COLORS)])
            for i, (lbl, val, col) in enumerate(items[:12])
            if val > 0
        ]
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self._hitboxes.clear()
        plot = self._begin_paint(p)
        if not self._items:
            self._draw_empty(p, plot)
            return

        left_pad = 130.0
        chart = QRectF(left_pad, plot.top(), max(60.0, self.width() - left_pad - 36), plot.height())
        total = sum(v for _, v, _ in self._items)
        max_v = max(v for _, v, _ in self._items) or 1.0
        n = len(self._items)
        row_h = chart.height() / max(1, n)
        bar_h = min(22.0, row_h * 0.65)

        f = QFont(self.font())
        f.setPointSize(8)
        p.setFont(f)

        # Gridlines
        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            x = chart.left() + frac * chart.width()
            p.setPen(QPen(QColor(PALETTE["border"]), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(x, chart.top()), QPointF(x, chart.bottom()))
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(x - 32, chart.bottom() + 4, 64, 16), Qt.AlignmentFlag.AlignCenter, format_duration(max_v * frac))

        cum_pts: list[QPointF] = []
        cum_sum = 0.0
        for i, (lbl, val, col) in enumerate(self._items):
            cy = chart.top() + (i + 0.5) * row_h
            bw = (val / max_v) * chart.width()
            bar_rect = QRectF(chart.left(), cy - bar_h / 2.0, max(2.0, bw), bar_h)

            p.setPen(QColor(PALETTE["text"]))
            short_lbl = lbl if len(lbl) <= 18 else lbl[:16] + "…"
            p.drawText(QRectF(12, cy - 10, left_pad - 20, 20), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, short_lbl)

            p.fillRect(bar_rect, QColor(col))
            pct = (val / total * 100.0) if total > 0 else 0.0
            cum_sum += val
            cum_pct = (cum_sum / total * 100.0) if total > 0 else 0.0
            cum_pts.append(QPointF(chart.left() + (cum_sum / total) * chart.width(), cy))

            tip = f"{lbl}\nTime: {format_duration(val)} ({pct:.1f}%)\nCumulative: {cum_pct:.1f}%"
            self._hitboxes.append((QRectF(12, cy - row_h / 2, self.width() - 24, row_h), tip))

        # Cumulative Pareto overlay line
        if len(cum_pts) >= 2:
            path = QPainterPath()
            path.moveTo(cum_pts[0])
            for pt in cum_pts[1:]:
                path.lineTo(pt)
            p.setPen(QPen(QColor(PALETTE["amber"]), 1.8))
            p.drawPath(path)
            for pt in cum_pts:
                p.setBrush(QColor(PALETTE["amber"]))
                p.drawEllipse(pt, 3, 3)


class SwimlaneTimelineChart(BaseChartWidget):
    """Exact chronological timeframe blocks per App/Domain with hover tooltips."""

    def __init__(self, title: str = "Chronological Timeframes (Swimlane)", subtitle: str = "Exact start -> end intervals") -> None:
        super().__init__(title, subtitle, min_height=310)
        self._sessions: list[dict[str, Any]] = []
        self._lane_mode: str = "app"  # 'app' or 'domain'

    def set_data(self, sessions: list[dict[str, Any]], lane_mode: str = "app") -> None:
        self._sessions = sessions
        self._lane_mode = lane_mode
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self._hitboxes.clear()
        plot = self._begin_paint(p)
        if not self._sessions:
            self._draw_empty(p, plot)
            return

        # Group top 10 lanes by total duration
        totals: dict[str, float] = {}
        for s in self._sessions:
            lbl = (s.get("site_domain") or s.get("app_display")) if self._lane_mode == "domain" else s.get("app_display", "Other")
            if not lbl:
                continue
            totals[lbl] = totals.get(lbl, 0.0) + float(s["duration_sec"])
        lanes = [k for k, _ in sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:10]]
        if not lanes:
            self._draw_empty(p, plot)
            return
        lane_idx = {k: i for i, k in enumerate(lanes)}

        min_ts = min(float(s["start_ts"]) for s in self._sessions)
        max_ts = max(float(s["end_ts"]) for s in self._sessions)
        span = max(60.0, max_ts - min_ts)

        left_pad = 135.0
        chart = QRectF(left_pad, plot.top(), max(60.0, self.width() - left_pad - 24), plot.height())
        row_h = chart.height() / len(lanes)
        bar_h = min(20.0, row_h * 0.62)

        f = QFont(self.font())
        f.setPointSize(8)
        p.setFont(f)

        # Time axis ticks
        ticks = 6
        for i in range(ticks + 1):
            frac = i / ticks
            x = chart.left() + frac * chart.width()
            ts = min_ts + frac * span
            dt = datetime.fromtimestamp(ts)
            lbl = dt.strftime("%H:%M") if span <= 86400 * 1.2 else dt.strftime("%m-%d %H:%M")
            p.setPen(QPen(QColor(PALETTE["border"]), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(x, chart.top()), QPointF(x, chart.bottom()))
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(x - 42, chart.bottom() + 4, 84, 16), Qt.AlignmentFlag.AlignCenter, lbl)

        # Lane labels & horizontal guide
        for i, lane in enumerate(lanes):
            cy = chart.top() + (i + 0.5) * row_h
            p.setPen(QPen(QColor("#1e293b"), 1))
            p.drawLine(QPointF(chart.left(), cy), QPointF(chart.right(), cy))
            p.setPen(QColor(PALETTE["text"]))
            short = lane if len(lane) <= 18 else lane[:16] + "…"
            p.drawText(QRectF(10, cy - 10, left_pad - 18, 20), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, short)

        # Draw intervals
        for s in self._sessions:
            lbl = (s.get("site_domain") or s.get("app_display")) if self._lane_mode == "domain" else s.get("app_display", "Other")
            if lbl not in lane_idx:
                continue
            i = lane_idx[lbl]
            cy = chart.top() + (i + 0.5) * row_h
            st = float(s["start_ts"])
            en = float(s["end_ts"])
            x0 = chart.left() + ((st - min_ts) / span) * chart.width()
            x1 = chart.left() + ((en - min_ts) / span) * chart.width()
            w = max(2.5, x1 - x0)
            r = QRectF(x0, cy - bar_h / 2.0, w, bar_h)
            col = CATEGORY_COLORS.get(s.get("category", "Other"), SERIES_COLORS[i % len(SERIES_COLORS)])
            p.fillRect(r, QColor(col))

            s_str = datetime.fromtimestamp(st).strftime("%Y-%m-%d %H:%M:%S")
            e_str = datetime.fromtimestamp(en).strftime("%H:%M:%S")
            dom_line = f"\nSite: {s['site_domain']}" if s.get("site_domain") else ""
            tip = (
                f"{s.get('app_display', lbl)}{dom_line}\n"
                f"{s_str} -> {e_str} ({format_duration(float(s['duration_sec']))})\n"
                f"Active: {format_duration(float(s['active_sec']))} | {s.get('category', 'Other')}\n"
                f"{(s.get('window_title') or '')[:80]}"
            )
            self._hitboxes.append((r.adjusted(-1, -2, 1, 2), tip))


class HistogramKDEChart(BaseChartWidget):
    """Histogram + Silverman Gaussian KDE overlay + Mean/Median markers."""

    def __init__(self, title: str = "Duration Histogram & Gaussian KDE", subtitle: str = "") -> None:
        super().__init__(title, subtitle, min_height=260)
        self._values: list[float] = []
        self._kde_x: list[float] = []
        self._kde_y: list[float] = []
        self._mean: float = 0.0
        self._median: float = 0.0
        self._log_mode: bool = False

    def set_data(
        self,
        values: list[float],
        kde_x: list[float],
        kde_y: list[float],
        mean: float,
        median: float,
        log_mode: bool = False,
    ) -> None:
        self._values = values
        self._kde_x = kde_x
        self._kde_y = kde_y
        self._mean = mean
        self._median = median
        self._log_mode = log_mode
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self._hitboxes.clear()
        plot = self._begin_paint(p)
        if len(self._values) < 2:
            self._draw_empty(p, plot, "Need at least 2 sessions for distribution plot")
            return

        pts = [math.log1p(max(0.0, v)) if self._log_mode else float(v) for v in self._values]
        lo = min(pts)
        hi = max(pts)
        if hi <= lo:
            hi = lo + 1.0

        bins = min(24, max(6, int(math.sqrt(len(pts)))))
        bin_w = (hi - lo) / bins
        counts = [0] * bins
        for v in pts:
            idx = min(bins - 1, max(0, int((v - lo) / bin_w)))
            counts[idx] += 1
        densities = [c / (len(pts) * bin_w) for c in counts]
        max_dens = max(max(densities), max(self._kde_y) if self._kde_y else 0.0, 1e-6) * 1.1

        f = QFont(self.font())
        f.setPointSize(8)
        p.setFont(f)

        # Y grid
        for frac in (0.0, 0.5, 1.0):
            y = plot.bottom() - frac * plot.height()
            p.setPen(QPen(QColor(PALETTE["border"]), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(4, y - 8, plot.left() - 8, 16), Qt.AlignmentFlag.AlignRight, f"{max_dens * frac:.3f}")

        # Histogram bars
        for i, d in enumerate(densities):
            x0 = plot.left() + (i / bins) * plot.width()
            x1 = plot.left() + ((i + 1) / bins) * plot.width()
            bh = (d / max_dens) * plot.height()
            r = QRectF(x0 + 1, plot.bottom() - bh, max(1.0, x1 - x0 - 2), bh)
            p.fillRect(r, QColor(56, 189, 248, 95))
            p.setPen(QPen(QColor(PALETTE["accent"]), 1))
            p.drawRect(r)

            b0 = lo + i * bin_w
            b1 = lo + (i + 1) * bin_w
            if self._log_mode:
                lbl_rng = f"{format_duration(math.expm1(b0))} - {format_duration(math.expm1(b1))}"
            else:
                lbl_rng = f"{format_duration(b0)} - {format_duration(b1)}"
            self._hitboxes.append((r, f"Bin: {lbl_rng}\nCount: {counts[i]} ({counts[i]/len(pts)*100:.1f}%)\nDensity: {d:.4f}"))

        # KDE Curve
        if self._kde_x and self._kde_y:
            path = QPainterPath()
            for i, (kx, ky) in enumerate(zip(self._kde_x, self._kde_y)):
                px = plot.left() + ((kx - lo) / (hi - lo)) * plot.width()
                px = max(plot.left(), min(plot.right(), px))
                py = plot.bottom() - (ky / max_dens) * plot.height()
                if i == 0:
                    path.moveTo(px, py)
                else:
                    path.lineTo(px, py)
            p.setPen(QPen(QColor(PALETTE["pink"]), 2.2))
            p.drawPath(path)

        # Mean & Median vertical lines
        m_val = math.log1p(max(0.0, self._mean)) if self._log_mode else self._mean
        med_val = math.log1p(max(0.0, self._median)) if self._log_mode else self._median
        for val, col, tag in ((m_val, PALETTE["amber"], "Mean"), (med_val, PALETTE["green"], "Median")):
            if lo <= val <= hi:
                vx = plot.left() + ((val - lo) / (hi - lo)) * plot.width()
                p.setPen(QPen(QColor(col), 1.8, Qt.PenStyle.DashLine))
                p.drawLine(QPointF(vx, plot.top()), QPointF(vx, plot.bottom()))
                p.setPen(QColor(col))
                p.drawText(QRectF(vx - 30, plot.top() - 14, 60, 14), Qt.AlignmentFlag.AlignCenter, tag)

        # X axis labels
        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            xv = lo + frac * (hi - lo)
            x = plot.left() + frac * plot.width()
            txt = format_duration(math.expm1(xv)) if self._log_mode else format_duration(xv)
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(x - 36, plot.bottom() + 4, 72, 16), Qt.AlignmentFlag.AlignCenter, txt)


class SurvivalECDFChart(BaseChartWidget):
    """Kaplan-Meier Empirical Survival S(t) = P(T > t) with Exponential & Log-Normal fits."""

    def __init__(self, title: str = "Session Survival Curve S(t) = P(T > t)", subtitle: str = "Empirical vs Exponential & Log-Normal MLE") -> None:
        super().__init__(title, subtitle, min_height=260)
        self._data: dict[str, Any] = {}

    def set_data(self, data: dict[str, Any]) -> None:
        self._data = data
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self._hitboxes.clear()
        plot = self._begin_paint(p)
        ts = self._data.get("t", [])
        surv = self._data.get("survival", [])
        if len(ts) < 2:
            self._draw_empty(p, plot, "Need at least 2 sessions for survival curve")
            return

        lo = 0.0
        hi = max(ts[-1], 1.0)
        f = QFont(self.font())
        f.setPointSize(8)
        p.setFont(f)

        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            y = plot.bottom() - frac * plot.height()
            p.setPen(QPen(QColor(PALETTE["border"]), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(4, y - 8, plot.left() - 8, 16), Qt.AlignmentFlag.AlignRight, f"{frac:.2f}")

        def draw_curve(ys: list[float], color: str, width: float = 2.0, dashed: bool = False) -> None:
            path = QPainterPath()
            for i, (t_val, y_val) in enumerate(zip(ts, ys)):
                px = plot.left() + ((t_val - lo) / (hi - lo)) * plot.width()
                py = plot.bottom() - max(0.0, min(1.0, y_val)) * plot.height()
                if i == 0:
                    path.moveTo(plot.left(), plot.top())
                    path.lineTo(px, py)
                else:
                    path.lineTo(px, py)
            pen = QPen(QColor(color), width)
            if dashed:
                pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawPath(path)

        exp_s = self._data.get("exp_surv", [])
        ln_s = self._data.get("lognorm_surv", [])
        draw_curve(exp_s, PALETTE["amber"], 1.6, dashed=True)
        draw_curve(ln_s, PALETTE["pink"], 1.8, dashed=True)
        draw_curve(surv, PALETTE["accent"], 2.3, dashed=False)

        # Hover hitboxes along survival points
        n_pts = len(ts)
        for i, (t_val, s_val) in enumerate(zip(ts, surv)):
            px = plot.left() + ((t_val - lo) / (hi - lo)) * plot.width()
            prev_px = plot.left() if i == 0 else plot.left() + ((ts[i - 1] - lo) / (hi - lo)) * plot.width()
            next_px = plot.right() if i == n_pts - 1 else plot.left() + ((ts[i + 1] - lo) / (hi - lo)) * plot.width()
            x0 = 0.5 * (prev_px + px) if i > 0 else plot.left()
            x1 = 0.5 * (px + next_px) if i < n_pts - 1 else plot.right()
            e_val = exp_s[i] if i < len(exp_s) else 0.0
            ln_val = ln_s[i] if i < len(ln_s) else 0.0
            tip = (
                f"t = {format_duration(t_val)}\n"
                f"Empirical S(t) = {s_val:.3f} (ECDF = {1.0 - s_val:.3f})\n"
                f"Exp MLE S(t) = {e_val:.3f}\n"
                f"LogNorm MLE S(t) = {ln_val:.3f}"
            )
            self._hitboxes.append((QRectF(x0, plot.top(), max(4.0, x1 - x0), plot.height()), tip))

        # Legend
        p.setPen(QColor(PALETTE["accent"]))
        p.drawText(QRectF(plot.right() - 250, plot.top() + 2, 246, 16), Qt.AlignmentFlag.AlignRight, "— Empirical   -- Exp MLE   -- LogNorm MLE")
        p.setPen(QColor(PALETTE["pink"]))
        p.drawText(QRectF(plot.right() - 250, plot.top() + 18, 246, 16), Qt.AlignmentFlag.AlignRight, f"λ={self._data.get('lambda', 0):.4f}/s")

        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            x = plot.left() + frac * plot.width()
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(x - 35, plot.bottom() + 4, 70, 16), Qt.AlignmentFlag.AlignCenter, format_duration(hi * frac))


class BoxCompareChart(BaseChartWidget):
    """Side-by-side Box-and-Whisker comparison across top apps/sites."""

    def __init__(self, title: str = "Session Duration Boxplots (Top Groups)", subtitle: str = "Box: Q1-Q3 | Line: Median | Diamond: Mean") -> None:
        super().__init__(title, subtitle, min_height=260)
        self._groups: list[tuple[str, dict[str, float]]] = []

    def set_data(self, groups: list[tuple[str, dict[str, float]]]) -> None:
        self._groups = groups[:8]
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self._hitboxes.clear()
        plot = self._begin_paint(p)
        if not self._groups:
            self._draw_empty(p, plot)
            return

        max_v = max((g[1]["p95"] for g in self._groups), default=1.0)
        max_v = max(max_v, max((g[1]["max"] for g in self._groups), default=1.0) * 0.5, 10.0)
        f = QFont(self.font())
        f.setPointSize(8)
        p.setFont(f)

        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            y = plot.bottom() - frac * plot.height()
            p.setPen(QPen(QColor(PALETTE["border"]), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(2, y - 8, plot.left() - 6, 16), Qt.AlignmentFlag.AlignRight, format_duration(max_v * frac))

        n = len(self._groups)
        col_w = plot.width() / n
        box_w = min(38.0, col_w * 0.5)

        def y_of(v: float) -> float:
            clamped = max(0.0, min(max_v, v))
            return plot.bottom() - (clamped / max_v) * plot.height()

        for i, (lbl, st) in enumerate(self._groups):
            cx = plot.left() + (i + 0.5) * col_w
            col = QColor(SERIES_COLORS[i % len(SERIES_COLORS)])
            y_min = y_of(st["min"])
            y_q1 = y_of(st["q1"])
            y_med = y_of(st["median"])
            y_q3 = y_of(st["q3"])
            y_p95 = y_of(min(st["max"], st["q3"] + 1.5 * max(1.0, st["q3"] - st["q1"])))
            y_mean = y_of(st["mean"])

            p.setPen(QPen(col, 1.6))
            p.drawLine(QPointF(cx, y_p95), QPointF(cx, y_q3))
            p.drawLine(QPointF(cx, y_q1), QPointF(cx, y_min))
            p.drawLine(QPointF(cx - box_w * 0.3, y_p95), QPointF(cx + box_w * 0.3, y_p95))
            p.drawLine(QPointF(cx - box_w * 0.3, y_min), QPointF(cx + box_w * 0.3, y_min))

            box = QRectF(cx - box_w / 2, y_q3, box_w, max(2.0, y_q1 - y_q3))
            fill = QColor(col)
            fill.setAlpha(95)
            p.fillRect(box, fill)
            p.drawRect(box)

            # Median line
            p.setPen(QPen(QColor("#ffffff"), 2.2))
            p.drawLine(QPointF(cx - box_w / 2, y_med), QPointF(cx + box_w / 2, y_med))

            # Mean diamond
            p.setBrush(QColor(PALETTE["amber"]))
            p.setPen(QPen(QColor(PALETTE["amber"]), 1))
            diam = QPainterPath()
            diam.moveTo(cx, y_mean - 4)
            diam.lineTo(cx + 4, y_mean)
            diam.lineTo(cx, y_mean + 4)
            diam.lineTo(cx - 4, y_mean)
            diam.closeSubpath()
            p.drawPath(diam)

            short = lbl if len(lbl) <= 11 else lbl[:9] + "…"
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(cx - col_w / 2, plot.bottom() + 4, col_w, 16), Qt.AlignmentFlag.AlignCenter, short)

            tip = (
                f"{lbl} (n={int(st['n'])})\n"
                f"Mean: {format_duration(st['mean'])} | Median: {format_duration(st['median'])}\n"
                f"Q1: {format_duration(st['q1'])} | Q3: {format_duration(st['q3'])}\n"
                f"Min: {format_duration(st['min'])} | Max: {format_duration(st['max'])}"
            )
            self._hitboxes.append((QRectF(cx - col_w / 2, plot.top(), col_w, plot.height()), tip))


class QQPlotChart(BaseChartWidget):
    """Normal / Log-Normal Q-Q plot with OLS reference line, R^2, and JB/KS p-values."""

    def __init__(self, title: str = "Log-Normal Q-Q Plot", subtitle: str = "Goodness-of-fit to theoretical quantiles") -> None:
        super().__init__(title, subtitle, min_height=260)
        self._qq: dict[str, Any] = {}
        self._log_normal: bool = True

    def set_data(self, qq_data: dict[str, Any], log_normal: bool = True) -> None:
        self._qq = qq_data
        self._log_normal = log_normal
        self.title = "Log-Normal Q-Q Plot" if log_normal else "Normal Q-Q Plot"
        r2 = qq_data.get("r2", 0.0)
        if "jb_p" in qq_data and qq_data.get("n", 0) >= 3:
            jb_p = format_p_value(float(qq_data["jb_p"]))
            ks_p = format_p_value(float(qq_data.get("ks_p", 1.0)))
            self.subtitle = f"R² = {r2:.4f} | JB p = {jb_p} | KS p = {ks_p}"
        else:
            self.subtitle = f"R² = {r2:.4f} (closer to 1.0 = stronger fit)"
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self._hitboxes.clear()
        plot = self._begin_paint(p)
        theo = self._qq.get("theoretical", [])
        samp = self._qq.get("sample", [])
        if len(theo) < 3:
            self._draw_empty(p, plot, "Need at least 3 sessions for Q-Q plot")
            return

        x_lo, x_hi = min(theo), max(theo)
        y_lo, y_hi = min(samp), max(samp)
        if x_hi <= x_lo:
            x_hi = x_lo + 1.0
        if y_hi <= y_lo:
            y_hi = y_lo + 1.0

        f = QFont(self.font())
        f.setPointSize(8)
        p.setFont(f)

        # Grid
        for frac in (0.0, 0.5, 1.0):
            y = plot.bottom() - frac * plot.height()
            p.setPen(QPen(QColor(PALETTE["border"]), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(4, y - 8, plot.left() - 8, 16), Qt.AlignmentFlag.AlignRight, f"{y_lo + frac*(y_hi-y_lo):.1f}")

        # Reference line
        slope = self._qq.get("slope", 1.0)
        intercept = self._qq.get("intercept", 0.0)
        ry0 = slope * x_lo + intercept
        ry1 = slope * x_hi + intercept

        def map_pt(xv: float, yv: float) -> QPointF:
            px = plot.left() + ((xv - x_lo) / (x_hi - x_lo)) * plot.width()
            py = plot.bottom() - ((yv - y_lo) / (y_hi - y_lo)) * plot.height()
            return QPointF(px, max(plot.top(), min(plot.bottom(), py)))

        p.setPen(QPen(QColor(PALETTE["amber"]), 1.8, Qt.PenStyle.DashLine))
        p.drawLine(map_pt(x_lo, ry0), map_pt(x_hi, ry1))

        # Scatter points & interactive hover tooltips
        p.setBrush(QColor(PALETTE["accent"]))
        p.setPen(Qt.PenStyle.NoPen)
        for xv, yv in zip(theo, samp):
            pt = map_pt(xv, yv)
            p.drawEllipse(pt, 2.8, 2.8)
            expected_y = slope * xv + intercept
            resid = yv - expected_y
            dur_note = f"\nDuration: {format_duration(math.exp(yv))}" if self._log_normal else f"\nDuration: {format_duration(yv)}"
            tip = (
                f"Theoretical z = {xv:+.3f}\n"
                f"Sample q = {yv:.3f}{dur_note}\n"
                f"OLS Line = {expected_y:.3f} (resid {resid:+.3f})"
            )
            self._hitboxes.append((QRectF(pt.x() - 6, pt.y() - 6, 12, 12), tip))

        for frac in (0.0, 0.5, 1.0):
            x = plot.left() + frac * plot.width()
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(x - 24, plot.bottom() + 4, 48, 16), Qt.AlignmentFlag.AlignCenter, f"{x_lo + frac*(x_hi-x_lo):.1f}")


class CircadianHeatmapChart(BaseChartWidget):
    """7x24 Weekday x Hour-of-Day activity intensity heatmap."""

    DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

    def __init__(self, title: str = "Circadian Intensity Heatmap (7 × 24)", subtitle: str = "Minutes active per weekday-hour slot") -> None:
        super().__init__(title, subtitle, min_height=240)
        self._grid: list[list[float]] = []

    def set_data(self, grid: list[list[float]]) -> None:
        self._grid = grid
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self._hitboxes.clear()
        plot = self._begin_paint(p)
        if not self._grid:
            self._draw_empty(p, plot)
            return
        max_val = max((v for row in self._grid for v in row), default=0.0)
        if max_val <= 0:
            self._draw_empty(p, plot, "No circadian activity recorded yet")
            return

        cw = plot.width() / 24.0
        ch = plot.height() / 7.0
        f = QFont(self.font())
        f.setPointSize(8)
        p.setFont(f)

        for d in range(7):
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(8, plot.top() + d * ch, plot.left() - 14, ch), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self.DAYS[d])
            for h in range(24):
                val = self._grid[d][h]
                intensity = val / max_val
                # Interpolate dark slate -> cyan -> bright emerald
                if intensity <= 0.01:
                    col = QColor("#0f172a")
                elif intensity < 0.5:
                    t = intensity * 2.0
                    col = QColor(int(15 + t * 23), int(23 + t * 140), int(42 + t * 170))
                else:
                    t = (intensity - 0.5) * 2.0
                    col = QColor(int(38 + t * 14), int(163 + t * 50), int(212 - t * 59))
                r = QRectF(plot.left() + h * cw + 1, plot.top() + d * ch + 1, max(2.0, cw - 2), max(2.0, ch - 2))
                p.fillRect(r, col)
                self._hitboxes.append((r, f"{self.DAYS[d]} {h:02d}:00-{h:02d}:59\nActive: {val:.1f} min"))

        for h in range(0, 24, 3):
            x = plot.left() + (h + 0.5) * cw
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(x - 16, plot.bottom() + 4, 32, 16), Qt.AlignmentFlag.AlignCenter, f"{h:02d}")


class TimeSeriesChart(BaseChartWidget):
    """Daily usage bars + 7-day SMA + OLS trend line."""

    def __init__(self, title: str = "Daily Time Series, 7-Day SMA & OLS Trend", subtitle: str = "") -> None:
        super().__init__(title, subtitle, min_height=260)
        self._ts: dict[str, Any] = {}

    def set_data(self, ts_data: dict[str, Any]) -> None:
        self._ts = ts_data
        tr = ts_data.get("trend")
        if tr:
            self.subtitle = (
                f"OLS Slope: {tr['slope_min_per_day']:+.2f} min/day | "
                f"R² = {tr['r2']:.3f} | p = {tr['p_value']:.4f}"
            )
        else:
            self.subtitle = "Daily totals (minutes)"
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self._hitboxes.clear()
        plot = self._begin_paint(p)
        dates = self._ts.get("dates", [])
        mins = self._ts.get("minutes", [])
        sma = self._ts.get("sma7", [])
        if not dates:
            self._draw_empty(p, plot)
            return

        max_m = max(max(mins, default=0.0), 10.0) * 1.1
        n = len(dates)
        bw = plot.width() / n
        f = QFont(self.font())
        f.setPointSize(8)
        p.setFont(f)

        for frac in (0.0, 0.5, 1.0):
            y = plot.bottom() - frac * plot.height()
            p.setPen(QPen(QColor(PALETTE["border"]), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(4, y - 8, plot.left() - 8, 16), Qt.AlignmentFlag.AlignRight, f"{max_m * frac:.0f}m")

        sma_path = QPainterPath()
        for i, (d, m, s) in enumerate(zip(dates, mins, sma)):
            x = plot.left() + i * bw
            bh = (m / max_m) * plot.height()
            r = QRectF(x + max(1.0, bw * 0.15), plot.bottom() - bh, max(2.0, bw * 0.7), bh)
            p.fillRect(r, QColor(56, 189, 248, 115))
            sx = plot.left() + (i + 0.5) * bw
            sy = plot.bottom() - (s / max_m) * plot.height()
            if i == 0:
                sma_path.moveTo(sx, sy)
            else:
                sma_path.lineTo(sx, sy)
            self._hitboxes.append((QRectF(x, plot.top(), bw, plot.height()), f"{d}\nActive: {m:.1f} min\n7d SMA: {s:.1f} min"))

        if n >= 2:
            p.setPen(QPen(QColor(PALETTE["green"]), 2.0))
            p.drawPath(sma_path)

        tr = self._ts.get("trend")
        if tr and n >= 3:
            y0 = tr["intercept"]
            y1 = tr["intercept"] + tr["slope_min_per_day"] * (n - 1)
            p0 = QPointF(plot.left() + 0.5 * bw, plot.bottom() - max(0.0, min(max_m, y0)) / max_m * plot.height())
            p1 = QPointF(plot.right() - 0.5 * bw, plot.bottom() - max(0.0, min(max_m, y1)) / max_m * plot.height())
            p.setPen(QPen(QColor(PALETTE["amber"]), 1.8, Qt.PenStyle.DashLine))
            p.drawLine(p0, p1)

        step = max(1, n // 6)
        for i in range(0, n, step):
            x = plot.left() + (i + 0.5) * bw
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(x - 35, plot.bottom() + 4, 70, 16), Qt.AlignmentFlag.AlignCenter, dates[i][5:])


class ACFBarChart(BaseChartWidget):
    """Sample Autocorrelation (ACF) & Partial Autocorrelation (PACF) with 95% bounds."""

    def __init__(self, title: str = "Daily Autocorrelation (ACF & PACF)", subtitle: str = "Dashed lines = 95% white-noise bounds") -> None:
        super().__init__(title, subtitle, min_height=240)
        self._acf: dict[str, Any] = {}
        self._pacf: dict[str, Any] = {}

    def set_data(self, acf_data: dict[str, Any], pacf_data: dict[str, Any] | None = None) -> None:
        self._acf = acf_data
        self._pacf = pacf_data or {}
        if self._pacf.get("pacf"):
            self.title = "Daily Autocorrelation (ACF & PACF)"
            self.subtitle = "Cyan/Pink = ACF | Indigo/Green = PACF | Dashed = 95% white-noise bounds"
        else:
            self.title = "Daily Autocorrelation (ACF)"
            self.subtitle = "Dashed lines = 95% white-noise bounds"
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self._hitboxes.clear()
        plot = self._begin_paint(p)
        lags = self._acf.get("lags", [])
        vals = self._acf.get("acf", [])
        p_vals = self._pacf.get("pacf", [])
        ci = float(self._acf.get("ci_bound", 0.0))
        if not lags:
            self._draw_empty(p, plot, "Need at least 4 days for ACF / PACF")
            return

        mid_y = plot.top() + plot.height() * 0.5
        half_h = plot.height() * 0.5
        f = QFont(self.font())
        f.setPointSize(8)
        p.setFont(f)

        p.setPen(QPen(QColor(PALETTE["border"]), 1))
        p.drawLine(QPointF(plot.left(), mid_y), QPointF(plot.right(), mid_y))
        for val_lbl, y in (("+1.0", plot.top()), ("0.0", mid_y), ("-1.0", plot.bottom())):
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(4, y - 8, plot.left() - 8, 16), Qt.AlignmentFlag.AlignRight, val_lbl)

        if 0 < ci <= 1.0:
            for sign in (1, -1):
                cy = mid_y - sign * ci * half_h
                p.setPen(QPen(QColor(PALETTE["amber"]), 1.2, Qt.PenStyle.DashLine))
                p.drawLine(QPointF(plot.left(), cy), QPointF(plot.right(), cy))

        n = len(lags)
        cw = plot.width() / n
        has_pacf = len(p_vals) == n
        offset = min(5.0, cw * 0.16) if has_pacf else 0.0

        for i, (lag, v) in enumerate(zip(lags, vals)):
            cx = plot.left() + (i + 0.5) * cw
            ax = cx - offset
            vy = mid_y - max(-1.0, min(1.0, v)) * half_h
            sig = abs(v) > ci and ci > 0
            col = QColor(PALETTE["pink"] if sig else PALETTE["accent"])
            p.setPen(QPen(col, 2.6 if has_pacf else 3.0))
            p.drawLine(QPointF(ax, mid_y), QPointF(ax, vy))
            p.setBrush(col)
            p.drawEllipse(QPointF(ax, vy), 3.2, 3.2)

            pacf_line = ""
            if has_pacf:
                pv = p_vals[i]
                px = cx + offset
                pvy = mid_y - max(-1.0, min(1.0, pv)) * half_h
                psig = abs(pv) > ci and ci > 0
                pcol = QColor(PALETTE["green"] if psig else PALETTE["accent2"])
                p.setPen(QPen(pcol, 2.6))
                p.drawLine(QPointF(px, mid_y), QPointF(px, pvy))
                p.setBrush(pcol)
                p.drawEllipse(QPointF(px, pvy), 3.2, 3.2)
                pacf_line = f"\nPACF = {pv:+.3f}"

            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(cx - 12, plot.bottom() + 4, 24, 16), Qt.AlignmentFlag.AlignCenter, str(lag))
            self._hitboxes.append((
                QRectF(cx - cw / 2, plot.top(), cw, plot.height()),
                f"Lag k={lag} days\nACF = {v:+.3f}{pacf_line}\n95% bound = ±{ci:.3f}",
            ))


class MatrixHeatmapChart(BaseChartWidget):
    """Markov Transition Probability Matrix P_ij heatmap."""

    def __init__(self, title: str = "Markov Transition Matrix P(Next | Current)", subtitle: str = "") -> None:
        super().__init__(title, subtitle, min_height=280)
        self._mat: dict[str, Any] = {}

    def set_data(self, mat_data: dict[str, Any]) -> None:
        self._mat = mat_data
        sph = mat_data.get("switches_per_hour", 0.0)
        self.subtitle = f"Context switches: {mat_data.get('switch_count', 0)} ({sph:.1f}/hr)"
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self._hitboxes.clear()
        plot = self._begin_paint(p)
        labels = self._mat.get("labels", [])
        probs = self._mat.get("probs", [])
        counts = self._mat.get("counts", [])
        stat = self._mat.get("stationary", [])
        k = len(labels)
        if k < 2:
            self._draw_empty(p, plot, "Need transitions between >= 2 apps/sites")
            return

        left_pad = 120.0
        top_pad = plot.top() + 26.0
        chart = QRectF(left_pad, top_pad, max(60.0, self.width() - left_pad - 24), max(60.0, self.height() - top_pad - 20))
        cw = chart.width() / k
        ch = chart.height() / k

        f = QFont(self.font())
        f.setPointSize(8)
        p.setFont(f)

        for j, lbl in enumerate(labels):
            short = lbl if len(lbl) <= 10 else lbl[:8] + "…"
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(chart.left() + j * cw, chart.top() - 22, cw, 20), Qt.AlignmentFlag.AlignCenter, short)

        for i, row_lbl in enumerate(labels):
            short = row_lbl if len(row_lbl) <= 15 else row_lbl[:13] + "…"
            p.setPen(QColor(PALETTE["text"]))
            p.drawText(QRectF(8, chart.top() + i * ch, left_pad - 14, ch), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, short)
            for j in range(k):
                pr = probs[i][j]
                cnt = counts[i][j]
                r = QRectF(chart.left() + j * cw + 1, chart.top() + i * ch + 1, max(2.0, cw - 2), max(2.0, ch - 2))
                alpha = int(20 + 210 * min(1.0, pr))
                p.fillRect(r, QColor(129, 140, 248, alpha))
                p.setPen(QColor("#ffffff" if pr > 0.35 else PALETTE["text_muted"]))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, f"{pr:.2f}")
                pi_j = stat[j] if j < len(stat) else 0.0
                self._hitboxes.append((r, f"From: {row_lbl}\nTo: {labels[j]}\nP = {pr:.3f} ({cnt} transitions)\nStationary π({labels[j]}) = {pi_j:.3f}"))


class ScatterRegressionChart(BaseChartWidget):
    """Scatter plot + OLS regression fit for Hypothesis / Correlation Lab."""

    def __init__(self, title: str = "Bivariate Scatter & OLS Regression", subtitle: str = "") -> None:
        super().__init__(title, subtitle, min_height=250)
        self._xs: list[float] = []
        self._ys: list[float] = []
        self._labels: list[str] = []
        self._corr: dict[str, float] = {}
        self._x_name: str = "X"
        self._y_name: str = "Y"

    def set_data(
        self,
        xs: list[float],
        ys: list[float],
        labels: list[str],
        corr: dict[str, float],
        x_name: str,
        y_name: str,
    ) -> None:
        self._xs = xs
        self._ys = ys
        self._labels = labels
        self._corr = corr
        self._x_name = x_name
        self._y_name = y_name
        self.subtitle = (
            f"{x_name} vs {y_name} | Pearson r = {corr.get('pearson_r', 0):+.3f} "
            f"(p={corr.get('pearson_p', 1):.4f}) | Spearman ρ = {corr.get('spearman_rho', 0):+.3f}"
        )
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self._hitboxes.clear()
        plot = self._begin_paint(p)
        if len(self._xs) < 3:
            self._draw_empty(p, plot, "Need at least 3 paired days/observations for correlation")
            return

        x_lo, x_hi = min(self._xs), max(self._xs)
        y_lo, y_hi = min(self._ys), max(self._ys)
        if x_hi <= x_lo:
            x_hi = x_lo + 1.0
        if y_hi <= y_lo:
            y_hi = y_lo + 1.0

        f = QFont(self.font())
        f.setPointSize(8)
        p.setFont(f)

        for frac in (0.0, 0.5, 1.0):
            y = plot.bottom() - frac * plot.height()
            p.setPen(QPen(QColor(PALETTE["border"]), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(4, y - 8, plot.left() - 8, 16), Qt.AlignmentFlag.AlignRight, f"{y_lo + frac*(y_hi-y_lo):.1f}")

        def map_pt(xv: float, yv: float) -> QPointF:
            px = plot.left() + ((xv - x_lo) / (x_hi - x_lo)) * plot.width()
            py = plot.bottom() - ((yv - y_lo) / (y_hi - y_lo)) * plot.height()
            return QPointF(px, max(plot.top(), min(plot.bottom(), py)))

        # OLS Line
        sl = self._corr.get("ols_slope", 0.0)
        ic = self._corr.get("ols_intercept", 0.0)
        p.setPen(QPen(QColor(PALETTE["amber"]), 1.8))
        p.drawLine(map_pt(x_lo, sl * x_lo + ic), map_pt(x_hi, sl * x_hi + ic))

        p.setBrush(QColor(PALETTE["accent"]))
        p.setPen(Qt.PenStyle.NoPen)
        for xv, yv, lbl in zip(self._xs, self._ys, self._labels):
            pt = map_pt(xv, yv)
            p.drawEllipse(pt, 4.0, 4.0)
            self._hitboxes.append((QRectF(pt.x() - 6, pt.y() - 6, 12, 12), f"{lbl}\n{self._x_name}: {xv:.1f} min\n{self._y_name}: {yv:.1f} min"))

        for frac in (0.0, 0.5, 1.0):
            x = plot.left() + frac * plot.width()
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(x - 28, plot.bottom() + 4, 56, 16), Qt.AlignmentFlag.AlignCenter, f"{x_lo + frac*(x_hi-x_lo):.1f}")


class CategoryDonutChart(BaseChartWidget):
    """Donut chart showing proportional time share across categories or domains."""

    def __init__(self, title: str = "Category Composition (Share of Time)", subtitle: str = "") -> None:
        super().__init__(title, subtitle, min_height=260)
        self._slices: list[tuple[str, float, str]] = []

    def set_data(self, items: list[tuple[str, float, str | None]]) -> None:
        filtered = [
            (lbl, float(val), col or CATEGORY_COLORS.get(lbl, SERIES_COLORS[i % len(SERIES_COLORS)]))
            for i, (lbl, val, col) in enumerate(items)
            if val > 0
        ]
        # Keep top 8 and aggregate remainder into "Other" if needed
        if len(filtered) > 8:
            head = filtered[:7]
            rem = sum(v for _, v, _ in filtered[7:])
            head.append(("Other", rem, CATEGORY_COLORS.get("Other", "#64748b")))
            filtered = head
        self._slices = filtered
        total = sum(v for _, v, _ in self._slices)
        self.subtitle = f"Total: {format_duration(total)} across {len(self._slices)} groups" if total > 0 else ""
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self._hitboxes.clear()
        plot = self._begin_paint(p)
        total = sum(v for _, v, _ in self._slices)
        if total <= 0:
            self._draw_empty(p, plot)
            return

        # Left side: Donut ring; Right side: Legend
        legend_w = min(210.0, max(130.0, plot.width() * 0.44))
        donut_area = QRectF(18.0, plot.top(), max(100.0, plot.left() + plot.width() - legend_w - 28.0), plot.height())
        size = min(donut_area.width(), donut_area.height()) - 12.0
        size = max(60.0, size)
        cx = donut_area.center().x()
        cy = donut_area.center().y()
        outer_r = QRectF(cx - size / 2.0, cy - size / 2.0, size, size)
        inner_r = size * 0.28

        start_angle = 90.0 * 16.0
        for lbl, val, col in self._slices:
            frac = val / total
            span = -frac * 360.0 * 16.0
            p.setBrush(QColor(col))
            p.setPen(QPen(QColor(PALETTE["card"]), 1.8))
            p.drawPie(outer_r, int(round(start_angle)), int(round(span)))
            start_angle += span

        # Inner cutout
        p.setBrush(QColor(PALETTE["card"]))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy), inner_r, inner_r)

        f_center = QFont(self.font())
        f_center.setPointSize(9)
        f_center.setBold(True)
        p.setFont(f_center)
        p.setPen(QColor(PALETTE["text"]))
        p.drawText(QRectF(cx - inner_r, cy - 14, inner_r * 2, 16), Qt.AlignmentFlag.AlignCenter, format_duration(total))
        f_sub = QFont(self.font())
        f_sub.setPointSize(7)
        p.setFont(f_sub)
        p.setPen(QColor(PALETTE["text_muted"]))
        p.drawText(QRectF(cx - inner_r, cy + 2, inner_r * 2, 14), Qt.AlignmentFlag.AlignCenter, "Total")

        # Legend & hover hitboxes
        lx = donut_area.right() + 10.0
        ly = plot.top() + 6.0
        row_h = min(24.0, max(16.0, (plot.height() - 12.0) / max(1, len(self._slices))))
        f_leg = QFont(self.font())
        f_leg.setPointSize(8)
        p.setFont(f_leg)
        for i, (lbl, val, col) in enumerate(self._slices):
            y = ly + i * row_h
            swatch = QRectF(lx, y + 3, 10, 10)
            p.fillRect(swatch, QColor(col))
            pct = val / total * 100.0
            short = lbl if len(lbl) <= 17 else lbl[:15] + "…"
            p.setPen(QColor(PALETTE["text"]))
            p.drawText(QRectF(lx + 15, y, legend_w - 62, row_h), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, short)
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(lx + legend_w - 48, y, 44, row_h), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{pct:.1f}%")
            tip = f"{lbl}\nTime: {format_duration(val)} ({pct:.1f}%)"
            self._hitboxes.append((QRectF(lx, y, legend_w, row_h), tip))


class LorenzCurveChart(BaseChartWidget):
    """Lorenz Curve L(p) vs line of equality y=x with shaded Gini inequality area."""

    def __init__(self, title: str = "Lorenz Concentration Curve (Apps)", subtitle: str = "") -> None:
        super().__init__(title, subtitle, min_height=260)
        self._pts: list[tuple[float, float]] = []
        self._gini: float = 0.0

    def set_data(self, pts: list[tuple[float, float]], gini: float, entity_label: str = "Applications") -> None:
        self._pts = pts
        self._gini = gini
        self.title = f"Lorenz Concentration Curve ({entity_label})"
        self.subtitle = f"Gini Coefficient G = {gini:.3f} (0 = equal, 1 = concentrated)"
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self._hitboxes.clear()
        plot = self._begin_paint(p)
        if len(self._pts) < 3:
            self._draw_empty(p, plot, "Need >= 2 entities for Lorenz curve")
            return

        f = QFont(self.font())
        f.setPointSize(8)
        p.setFont(f)

        # Grid
        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            y = plot.bottom() - frac * plot.height()
            x = plot.left() + frac * plot.width()
            p.setPen(QPen(QColor(PALETTE["border"]), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(4, y - 8, plot.left() - 8, 16), Qt.AlignmentFlag.AlignRight, f"{int(frac * 100)}%")
            p.drawText(QRectF(x - 20, plot.bottom() + 4, 40, 16), Qt.AlignmentFlag.AlignCenter, f"{int(frac * 100)}%")

        def map_pt(px_v: float, py_v: float) -> QPointF:
            return QPointF(
                plot.left() + max(0.0, min(1.0, px_v)) * plot.width(),
                plot.bottom() - max(0.0, min(1.0, py_v)) * plot.height(),
            )

        # Shaded inequality region between equality diagonal and Lorenz curve
        poly = QPainterPath()
        poly.moveTo(map_pt(0.0, 0.0))
        for px_v, py_v in self._pts:
            poly.lineTo(map_pt(px_v, py_v))
        poly.lineTo(map_pt(1.0, 1.0))
        poly.closeSubpath()
        p.fillPath(poly, QColor(244, 114, 182, 48))

        # 45-degree Line of Perfect Equality
        p.setPen(QPen(QColor(PALETTE["amber"]), 1.6, Qt.PenStyle.DashLine))
        p.drawLine(map_pt(0.0, 0.0), map_pt(1.0, 1.0))

        # Lorenz curve
        l_path = QPainterPath()
        for i, (px_v, py_v) in enumerate(self._pts):
            pt = map_pt(px_v, py_v)
            if i == 0:
                l_path.moveTo(pt)
            else:
                l_path.lineTo(pt)
            if i > 0:
                self._hitboxes.append(
                    (
                        QRectF(pt.x() - 7, pt.y() - 7, 14, 14),
                        f"Bottom {px_v * 100:.1f}% of entities\nAccount for {py_v * 100:.1f}% of time",
                    )
                )
        p.setPen(QPen(QColor(PALETTE["pink"]), 2.4))
        p.drawPath(l_path)

        p.setBrush(QColor(PALETTE["pink"]))
        p.setPen(Qt.PenStyle.NoPen)
        for px_v, py_v in self._pts:
            p.drawEllipse(map_pt(px_v, py_v), 2.8, 2.8)


class HourlyProfileChart(BaseChartWidget):
    """24-hour diurnal activity profile (minutes per hour-of-day 00..23)."""

    def __init__(self, title: str = "24-Hour Diurnal Activity Profile", subtitle: str = "") -> None:
        super().__init__(title, subtitle, min_height=250)
        self._hours: list[float] = [0.0] * 24

    def set_data(self, hourly_minutes: list[float]) -> None:
        self._hours = list(hourly_minutes[:24]) + [0.0] * max(0, 24 - len(hourly_minutes))
        total = sum(self._hours)
        if total > 0:
            peak_hr = max(range(24), key=lambda h: self._hours[h])
            self.subtitle = f"Peak hour: {peak_hr:02d}:00–{peak_hr:02d}:59 ({self._hours[peak_hr]:.1f} min)"
        else:
            self.subtitle = "Active minutes aggregated by hour of day"
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self._hitboxes.clear()
        plot = self._begin_paint(p)
        total = sum(self._hours)
        if total <= 0:
            self._draw_empty(p, plot, "No hourly activity recorded yet")
            return

        max_m = max(self._hours) * 1.12 or 1.0
        peak_hr = max(range(24), key=lambda h: self._hours[h])
        bw = plot.width() / 24.0

        f = QFont(self.font())
        f.setPointSize(8)
        p.setFont(f)

        for frac in (0.0, 0.5, 1.0):
            y = plot.bottom() - frac * plot.height()
            p.setPen(QPen(QColor(PALETTE["border"]), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(4, y - 8, plot.left() - 8, 16), Qt.AlignmentFlag.AlignRight, f"{max_m * frac:.0f}m")

        curve = QPainterPath()
        for h, mins in enumerate(self._hours):
            x = plot.left() + h * bw
            bh = (mins / max_m) * plot.height()
            bar_r = QRectF(x + max(1.0, bw * 0.14), plot.bottom() - bh, max(2.0, bw * 0.72), bh)
            col = QColor(PALETTE["green"] if h == peak_hr else PALETTE["accent"])
            col.setAlpha(175 if h == peak_hr else 115)
            p.fillRect(bar_r, col)
            p.setPen(QPen(QColor(PALETTE["green"] if h == peak_hr else PALETTE["accent"]), 1))
            p.drawRect(bar_r)

            pt = QPointF(x + 0.5 * bw, plot.bottom() - bh)
            if h == 0:
                curve.moveTo(pt)
            else:
                curve.lineTo(pt)

            pct = mins / total * 100.0
            self._hitboxes.append(
                (QRectF(x, plot.top(), bw, plot.height()), f"Hour {h:02d}:00–{h:02d}:59\nActive: {mins:.1f} min ({pct:.1f}%)")
            )

        p.setPen(QPen(QColor(PALETTE["amber"]), 1.8))
        p.drawPath(curve)

        for h in range(0, 24, 3):
            x = plot.left() + (h + 0.5) * bw
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(x - 16, plot.bottom() + 4, 32, 16), Qt.AlignmentFlag.AlignCenter, f"{h:02d}")


class FocusVsOpenChart(BaseChartWidget):
    """Grouped horizontal bars comparing Active Focus Time vs Total Open Window Time."""

    def __init__(self, title: str = "Active Focus vs Window Open Lifetime (Top Apps)", subtitle: str = "") -> None:
        super().__init__(title, subtitle, min_height=260)
        self._items: list[tuple[str, float, float]] = []  # (label, focus_sec, open_sec)

    def set_data(self, items: list[tuple[str, float, float]]) -> None:
        self._items = [(lbl, float(f), float(o)) for lbl, f, o in items[:10] if (f > 0 or o > 0)]
        self.subtitle = "Cyan = Active Focus Time | Indigo = Total Window Open Time"
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        self._hitboxes.clear()
        plot = self._begin_paint(p)
        if not self._items:
            self._draw_empty(p, plot)
            return

        left_pad = 130.0
        chart = QRectF(left_pad, plot.top(), max(60.0, self.width() - left_pad - 36), plot.height())
        max_v = max((max(f_val, o_val) for _, f_val, o_val in self._items), default=1.0) or 1.0
        n = len(self._items)
        row_h = chart.height() / max(1, n)
        bar_h = min(11.0, row_h * 0.34)

        f = QFont(self.font())
        f.setPointSize(8)
        p.setFont(f)

        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            x = chart.left() + frac * chart.width()
            p.setPen(QPen(QColor(PALETTE["border"]), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(x, chart.top()), QPointF(x, chart.bottom()))
            p.setPen(QColor(PALETTE["text_muted"]))
            p.drawText(QRectF(x - 32, chart.bottom() + 4, 64, 16), Qt.AlignmentFlag.AlignCenter, format_duration(max_v * frac))

        for i, (lbl, foc, opn) in enumerate(self._items):
            cy = chart.top() + (i + 0.5) * row_h
            p.setPen(QColor(PALETTE["text"]))
            short = lbl if len(lbl) <= 18 else lbl[:16] + "…"
            p.drawText(QRectF(12, cy - 10, left_pad - 20, 20), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, short)

            w_foc = (foc / max_v) * chart.width()
            w_opn = (opn / max_v) * chart.width()
            if opn > 0:
                r_opn = QRectF(chart.left(), cy + 1.0, max(2.0, w_opn), bar_h)
                p.fillRect(r_opn, QColor(PALETTE["accent2"]))
            if foc > 0:
                r_foc = QRectF(chart.left(), cy - bar_h - 1.0, max(2.0, w_foc), bar_h)
                p.fillRect(r_foc, QColor(PALETTE["accent"]))

            ratio = (foc / opn * 100.0) if opn > 0 else 0.0
            tip = (
                f"{lbl}\n"
                f"Active Focus: {format_duration(foc)}\n"
                f"Window Open:  {format_duration(opn)}\n"
                f"Focus/Open Ratio: {ratio:.1f}%"
            )
            self._hitboxes.append((QRectF(12, cy - row_h / 2, self.width() - 24, row_h), tip))
