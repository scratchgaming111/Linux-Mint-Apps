"""Cairo visualizations for RAM breakdown and rolling history."""

from __future__ import annotations

import cairo
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from ..metrics import HistoryBuffer, MemorySnapshot, format_kb


def _rounded_rect(ctx: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    if w <= 0 or h <= 0:
        return
    r = min(r, w / 2.0, h / 2.0)
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -1.5707963, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, 1.5707963)
    ctx.arc(x + r, y + h - r, r, 1.5707963, 3.1415926)
    ctx.arc(x + r, y + r, r, 3.1415926, 4.7123889)
    ctx.close_path()


class MemoryBarChart(Gtk.DrawingArea):
    """Stacked horizontal memory usage bar."""

    def __init__(self) -> None:
        super().__init__()
        self._snap = MemorySnapshot()
        self.set_size_request(-1, 56)
        self.connect("draw", self._on_draw)

    def update(self, snap: MemorySnapshot) -> None:
        self._snap = snap
        self.queue_draw()

    def _on_draw(self, _widget: Gtk.Widget, ctx: cairo.Context) -> bool:
        alloc = self.get_allocation()
        w, h = float(alloc.width), float(alloc.height)
        bar_y = 6.0
        bar_h = 22.0

        # Background track
        _rounded_rect(ctx, 0, bar_y, w, bar_h, 7.0)
        ctx.set_source_rgba(0.18, 0.21, 0.27, 1.0)
        ctx.fill()

        snap = self._snap
        total = float(snap.total_kb or 1)
        segments = [
            ("Apps & Kernel", snap.apps_est_kb / total, (0.31, 0.67, 0.99)),
            ("GPU Reclaim", snap.gpu_reclaim_kb / total, (0.96, 0.62, 0.14)),
            ("Buffers / Cache", snap.cache_total_kb / total, (0.36, 0.80, 0.65)),
        ]

        ctx.save()
        _rounded_rect(ctx, 0, bar_y, w, bar_h, 7.0)
        ctx.clip()
        cur_x = 0.0
        for _label, frac, (r, g, b) in segments:
            seg_w = max(0.0, min(1.0, frac)) * w
            if seg_w <= 0.5:
                continue
            ctx.rectangle(cur_x, bar_y, seg_w, bar_h)
            ctx.set_source_rgb(r, g, b)
            ctx.fill()
            cur_x += seg_w
        ctx.restore()

        # Subtle border
        _rounded_rect(ctx, 0.5, bar_y + 0.5, w - 1.0, bar_h - 1.0, 7.0)
        ctx.set_source_rgba(1, 1, 1, 0.10)
        ctx.set_line_width(1.0)
        ctx.stroke()

        # Legend below bar
        legend_items = [
            ("Apps/Kernel", snap.apps_est_kb, (0.31, 0.67, 0.99)),
            ("GPU Pool", snap.gpu_reclaim_kb, (0.96, 0.62, 0.14)),
            ("Cache", snap.cache_total_kb, (0.36, 0.80, 0.65)),
            ("Free", snap.free_kb, (0.45, 0.49, 0.56)),
        ]
        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(11.0)
        lx = 2.0
        ly = bar_y + bar_h + 19.0
        for label, val_kb, (r, g, b) in legend_items:
            ctx.set_source_rgb(r, g, b)
            _rounded_rect(ctx, lx, ly - 8.5, 9.0, 9.0, 2.5)
            ctx.fill()
            text = f"{label}: {format_kb(val_kb)}"
            ctx.set_source_rgba(0.86, 0.89, 0.94, 0.92)
            ctx.move_to(lx + 14.0, ly)
            ctx.show_text(text)
            ext = ctx.text_extents(text)
            lx += 14.0 + ext.x_advance + 18.0
            if lx > w - 110:
                break

        return False


class HistoryLineChart(Gtk.DrawingArea):
    """Rolling 60-sample Cairo line chart for Used % and GPU Reclaim %."""

    def __init__(self, history: HistoryBuffer) -> None:
        super().__init__()
        self._history = history
        self.set_size_request(-1, 130)
        self.connect("draw", self._on_draw)

    def _on_draw(self, _widget: Gtk.Widget, ctx: cairo.Context) -> bool:
        alloc = self.get_allocation()
        w, h = float(alloc.width), float(alloc.height)
        pad_l, pad_r, pad_t, pad_b = 38.0, 10.0, 10.0, 20.0
        gw = max(10.0, w - pad_l - pad_r)
        gh = max(10.0, h - pad_t - pad_b)

        # Panel background
        _rounded_rect(ctx, 0, 0, w, h, 8.0)
        ctx.set_source_rgba(0.11, 0.13, 0.18, 1.0)
        ctx.fill()
        _rounded_rect(ctx, 0.5, 0.5, w - 1.0, h - 1.0, 8.0)
        ctx.set_source_rgba(1, 1, 1, 0.08)
        ctx.set_line_width(1.0)
        ctx.stroke()

        # Horizontal grid lines
        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(10.0)
        for pct in (0, 25, 50, 75, 100):
            y = pad_t + gh * (1.0 - pct / 100.0)
            ctx.set_source_rgba(1, 1, 1, 0.07)
            ctx.set_line_width(1.0)
            ctx.move_to(pad_l, y)
            ctx.line_to(pad_l + gw, y)
            ctx.stroke()
            ctx.set_source_rgba(0.68, 0.72, 0.80, 0.85)
            ctx.move_to(6.0, y + 3.5)
            ctx.show_text(f"{pct}%")

        def draw_series(vals: list[float], color: tuple[float, float, float], fill_alpha: float) -> None:
            if len(vals) < 2:
                return
            maxlen = max(2, self._history.used_pct.maxlen or 60)
            step = gw / (maxlen - 1)
            start_x = pad_l + gw - (len(vals) - 1) * step

            ctx.new_path()
            for i, v in enumerate(vals):
                x = start_x + i * step
                y = pad_t + gh * (1.0 - max(0.0, min(100.0, v)) / 100.0)
                if i == 0:
                    ctx.move_to(x, y)
                else:
                    ctx.line_to(x, y)

            ctx.set_source_rgb(*color)
            ctx.set_line_width(2.2)
            ctx.stroke_preserve()

            last_x = start_x + (len(vals) - 1) * step
            ctx.line_to(last_x, pad_t + gh)
            ctx.line_to(start_x, pad_t + gh)
            ctx.close_path()
            ctx.set_source_rgba(color[0], color[1], color[2], fill_alpha)
            ctx.fill()

        draw_series(list(self._history.used_pct), (0.31, 0.67, 0.99), 0.18)
        draw_series(list(self._history.gpu_reclaim_pct), (0.96, 0.62, 0.14), 0.14)

        # Tiny bottom legend
        ctx.set_source_rgba(0.31, 0.67, 0.99, 1.0)
        ctx.rectangle(pad_l, h - 13.0, 10, 4)
        ctx.fill()
        ctx.set_source_rgba(0.80, 0.84, 0.90, 0.85)
        ctx.move_to(pad_l + 14.0, h - 8.0)
        ctx.show_text("Used RAM %")

        ctx.set_source_rgba(0.96, 0.62, 0.14, 1.0)
        ctx.rectangle(pad_l + 96.0, h - 13.0, 10, 4)
        ctx.fill()
        ctx.set_source_rgba(0.80, 0.84, 0.90, 0.85)
        ctx.move_to(pad_l + 110.0, h - 8.0)
        ctx.show_text("GPU Reclaim %")

        return False
