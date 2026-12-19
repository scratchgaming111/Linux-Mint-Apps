"""Custom Cairo gauges and time-series charts for Battery Health Manager."""

from __future__ import annotations

import math
from datetime import datetime

import cairo
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402


class HealthGaugeWidget(Gtk.DrawingArea):
    """Circular Cairo arc gauge displaying Battery SoC, Charge Limit marker, and Health %."""

    def __init__(self) -> None:
        super().__init__()
        self.set_size_request(190, 190)
        self._soc: float = 0.0
        self._health: float | None = None
        self._threshold: int | None = None
        self._status: str = "Unknown"
        self.connect("draw", self._on_draw)

    def update_values(
        self,
        soc_percent: float,
        health_percent: float | None,
        threshold_percent: int | None,
        status: str,
    ) -> None:
        self._soc = max(0.0, min(100.0, float(soc_percent)))
        self._health = health_percent
        self._threshold = threshold_percent
        self._status = status
        self.queue_draw()

    def _on_draw(self, _widget: Gtk.Widget, cr: cairo.Context) -> bool:
        alloc = self.get_allocation()
        w, h = alloc.width, alloc.height
        cx, cy = w / 2.0, h / 2.0
        radius = max(36.0, min(w, h) / 2.0 - 18.0)

        start_angle = math.radians(135.0)
        sweep_total = math.radians(270.0)

        # Background track
        cr.set_line_width(13.0)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_source_rgba(0.5, 0.55, 0.65, 0.22)
        cr.arc(cx, cy, radius, start_angle, start_angle + sweep_total)
        cr.stroke()

        # Inner health arc
        if self._health is not None:
            health_frac = max(0.0, min(1.0, self._health / 100.0))
            cr.set_line_width(5.0)
            if self._health >= 85.0:
                cr.set_source_rgba(0.24, 0.78, 0.56, 0.85)
            elif self._health >= 72.0:
                cr.set_source_rgba(0.92, 0.70, 0.24, 0.85)
            else:
                cr.set_source_rgba(0.92, 0.34, 0.34, 0.85)
            cr.arc(cx, cy, radius - 14.0, start_angle, start_angle + sweep_total * health_frac)
            cr.stroke()

        # SoC arc
        soc_frac = self._soc / 100.0
        if soc_frac > 0.0:
            cr.set_line_width(13.0)
            if self._status.lower() == "charging":
                cr.set_source_rgb(0.29, 0.64, 0.96)
            elif self._soc <= 20.0:
                cr.set_source_rgb(0.92, 0.34, 0.34)
            else:
                cr.set_source_rgb(0.32, 0.82, 0.60)
            cr.arc(cx, cy, radius, start_angle, start_angle + sweep_total * soc_frac)
            cr.stroke()

        # Charge limit tick marker
        if self._threshold is not None:
            th_frac = max(0.0, min(1.0, self._threshold / 100.0))
            angle = start_angle + sweep_total * th_frac
            x1 = cx + (radius - 9.0) * math.cos(angle)
            y1 = cy + (radius - 9.0) * math.sin(angle)
            x2 = cx + (radius + 9.0) * math.cos(angle)
            y2 = cy + (radius + 9.0) * math.sin(angle)
            cr.set_line_width(3.0)
            cr.set_source_rgb(0.98, 0.76, 0.28)
            cr.move_to(x1, y1)
            cr.line_to(x2, y2)
            cr.stroke()

        # Center text (using theme foreground color)
        style_ctx = self.get_style_context()
        fg = style_ctx.get_color(Gtk.StateFlags.NORMAL)
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.95)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(28.0)
        soc_text = f"{int(round(self._soc))}%"
        ext = cr.text_extents(soc_text)
        cr.move_to(cx - ext.width / 2.0 - ext.x_bearing, cy + 4.0)
        cr.show_text(soc_text)

        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.68)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(11.5)
        sub_text = f"Health {self._health:.1f}%" if self._health is not None else self._status
        ext2 = cr.text_extents(sub_text)
        cr.move_to(cx - ext2.width / 2.0 - ext2.x_bearing, cy + 25.0)
        cr.show_text(sub_text)

        if self._threshold is not None:
            cr.set_source_rgba(0.95, 0.75, 0.28, 0.92)
            cr.set_font_size(10.5)
            lim_text = f"Limit {self._threshold}%"
            ext3 = cr.text_extents(lim_text)
            cr.move_to(cx - ext3.width / 2.0 - ext3.x_bearing, cy + radius * 0.76)
            cr.show_text(lim_text)

        return False


class TimeSeriesChart(Gtk.DrawingArea):
    """Lightweight Cairo area/line chart for battery SoC, power draw, or health history."""

    def __init__(self, title: str, unit: str, color_rgb: tuple[float, float, float], fixed_range: tuple[float, float] | None = None) -> None:
        super().__init__()
        self.set_size_request(360, 175)
        self._title = title
        self._unit = unit
        self._color = color_rgb
        self._fixed_range = fixed_range
        self._points: list[tuple[str, float]] = []
        self.connect("draw", self._on_draw)

    def set_points(self, points: list[tuple[str, float]]) -> None:
        self._points = points
        self.queue_draw()

    def _on_draw(self, _widget: Gtk.Widget, cr: cairo.Context) -> bool:
        alloc = self.get_allocation()
        w, h = alloc.width, alloc.height
        style_ctx = self.get_style_context()
        fg = style_ctx.get_color(Gtk.StateFlags.NORMAL)

        pad_l, pad_r, pad_t, pad_b = 48.0, 16.0, 28.0, 26.0
        plot_w = max(40.0, w - pad_l - pad_r)
        plot_h = max(40.0, h - pad_t - pad_b)

        # Title
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.9)
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(12.0)
        cr.move_to(pad_l, 17.0)
        cr.show_text(self._title)

        if len(self._points) < 2:
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.5)
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
            cr.set_font_size(11.5)
            msg = "Waiting for enough telemetry samples..."
            ext = cr.text_extents(msg)
            cr.move_to(pad_l + (plot_w - ext.width) / 2.0, pad_t + plot_h / 2.0)
            cr.show_text(msg)
            return False

        vals = [p[1] for p in self._points]
        if self._fixed_range is not None:
            y_min, y_max = self._fixed_range
        else:
            raw_min, raw_max = min(vals), max(vals)
            span = max(1.0, raw_max - raw_min)
            y_min = max(0.0, raw_min - span * 0.1)
            y_max = raw_max + span * 0.1

        # Horizontal grid lines
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(10.0)
        for i in range(5):
            frac = i / 4.0
            y = pad_t + plot_h * (1.0 - frac)
            val = y_min + (y_max - y_min) * frac
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.12)
            cr.set_line_width(1.0)
            cr.move_to(pad_l, y)
            cr.line_to(pad_l + plot_w, y)
            cr.stroke()

            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.6)
            label = f"{val:.0f}{self._unit}" if (y_max - y_min) >= 8 else f"{val:.1f}{self._unit}"
            cr.move_to(4.0, y + 3.5)
            cr.show_text(label)

        # Map points
        coords: list[tuple[float, float]] = []
        n = len(self._points)
        for idx, (_ts, val) in enumerate(self._points):
            x = pad_l + (idx / max(1, n - 1)) * plot_w
            norm = (val - y_min) / max(1e-6, (y_max - y_min))
            norm = max(0.0, min(1.0, norm))
            y = pad_t + plot_h * (1.0 - norm)
            coords.append((x, y))

        # Area fill
        r, g, b = self._color
        cr.move_to(coords[0][0], pad_t + plot_h)
        for x, y in coords:
            cr.line_to(x, y)
        cr.line_to(coords[-1][0], pad_t + plot_h)
        cr.close_path()
        cr.set_source_rgba(r, g, b, 0.16)
        cr.fill()

        # Line stroke
        cr.move_to(coords[0][0], coords[0][1])
        for x, y in coords[1:]:
            cr.line_to(x, y)
        cr.set_source_rgba(r, g, b, 0.95)
        cr.set_line_width(2.2)
        cr.stroke()

        # Time axis labels (start / end)
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.55)
        cr.set_font_size(9.5)
        for ts_str, x_pos in ((self._points[0][0], pad_l), (self._points[-1][0], pad_l + plot_w - 42.0)):
            try:
                dt = datetime.fromisoformat(ts_str).astimezone()
                lbl = dt.strftime("%m-%d %H:%M")
            except ValueError:
                lbl = ts_str[:16]
            cr.move_to(max(pad_l, x_pos - (24.0 if x_pos > pad_l else 0.0)), h - 6.0)
            cr.show_text(lbl)

        return False
