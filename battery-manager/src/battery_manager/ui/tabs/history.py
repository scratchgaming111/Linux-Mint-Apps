"""History tab: interactive Cairo charts, summary stats, and CSV/JSON export."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

from ...storage import BatteryStorage
from ..widgets import TimeSeriesChart


class HistoryTab(Gtk.ScrolledWindow):
    """Historical battery SoC, power draw, health trend charts, and event log."""

    def __init__(self, storage: BatteryStorage, on_status_message: Callable[[str], None]) -> None:
        super().__init__()
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._storage = storage
        self._on_status_message = on_status_message
        self._hours: int | None = 24

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(16)
        root.set_margin_bottom(16)
        root.set_margin_start(16)
        root.set_margin_end(16)
        self.add(root)

        # Toolbar: Timeframe + Export buttons
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl = Gtk.Label(label="Timeframe:")
        bar.pack_start(lbl, False, False, 0)

        tf_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        tf_box.get_style_context().add_class("linked")
        self._tf_buttons: list[tuple[int | None, Gtk.ToggleButton]] = []
        for hours, title in ((24, "24h"), (168, "7d"), (720, "30d"), (None, "All")):
            tb = Gtk.ToggleButton(label=title)
            tb.set_active(hours == 24)
            tb.connect("toggled", self._on_timeframe_toggled, hours)
            tf_box.pack_start(tb, False, False, 0)
            self._tf_buttons.append((hours, tb))
        bar.pack_start(tf_box, False, False, 0)

        btn_export_csv = Gtk.Button(label="Export CSV")
        btn_export_csv.connect("clicked", self._on_export, "csv")
        btn_export_json = Gtk.Button(label="Export JSON")
        btn_export_json.connect("clicked", self._on_export, "json")
        bar.pack_end(btn_export_json, False, False, 0)
        bar.pack_end(btn_export_csv, False, False, 0)
        root.pack_start(bar, False, False, 0)

        self.lbl_summary = Gtk.Label(label="No history samples recorded yet.")
        self.lbl_summary.set_xalign(0.0)
        self.lbl_summary.get_style_context().add_class("dim-label")
        root.pack_start(self.lbl_summary, False, False, 0)

        # Charts
        self.chart_soc = TimeSeriesChart("State of Charge (%)", "%", (0.32, 0.82, 0.60), fixed_range=(0.0, 100.0))
        self.chart_power = TimeSeriesChart("Power Draw / Charge Rate (W)", "W", (0.29, 0.64, 0.96))
        self.chart_health = TimeSeriesChart("Battery Health (%)", "%", (0.95, 0.75, 0.28), fixed_range=(50.0, 100.0))

        for chart in (self.chart_soc, self.chart_power, self.chart_health):
            frame = Gtk.Frame()
            frame.get_style_context().add_class("bhm-card")
            frame.add(chart)
            root.pack_start(frame, False, False, 0)

        # Recent Events
        ev_frame = Gtk.Frame()
        ev_frame.get_style_context().add_class("bhm-card")
        ev_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        ev_box.set_margin_top(12)
        ev_box.set_margin_bottom(12)
        ev_box.set_margin_start(14)
        ev_box.set_margin_end(14)
        ev_frame.add(ev_box)

        ev_hdr = Gtk.Label(label="Recent Power & Health Events")
        ev_hdr.set_xalign(0.0)
        ev_hdr.get_style_context().add_class("bhm-subheading")
        ev_box.pack_start(ev_hdr, False, False, 0)

        self._events_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        ev_box.pack_start(self._events_list, False, False, 0)
        root.pack_start(ev_frame, False, False, 0)

        self._ignore_tf = False

    def refresh(self) -> None:
        samples = self._storage.query_samples(hours=self._hours)
        summary = self._storage.compute_summary(hours=self._hours)

        if summary.sample_count == 0:
            self.lbl_summary.set_text("No samples in selected window yet. Keep the daemon running or wait a minute.")
        else:
            avg_w = f"{summary.avg_power_watts:.1f} W" if summary.avg_power_watts is not None else "—"
            peak_w = f"{summary.peak_power_watts:.1f} W" if summary.peak_power_watts is not None else "—"
            ac_pct = f"{summary.ac_connected_ratio:.0f}%" if summary.ac_connected_ratio is not None else "—"
            self.lbl_summary.set_text(
                f"{summary.sample_count} samples  •  SoC {summary.min_capacity}%–{summary.max_capacity}%  •  "
                f"Avg {avg_w} (Peak {peak_w})  •  AC Connected {ac_pct}"
            )

        self.chart_soc.set_points([(s.ts_utc, float(s.capacity_percent)) for s in samples])
        self.chart_power.set_points([(s.ts_utc, float(s.power_watts or 0.0)) for s in samples])
        self.chart_health.set_points([(s.ts_utc, float(s.health_percent)) for s in samples if s.health_percent is not None])

        for child in self._events_list.get_children():
            self._events_list.remove(child)
        events = self._storage.query_events(limit=12)
        if not events:
            empty = Gtk.Label(label="No events recorded yet.")
            empty.set_xalign(0.0)
            empty.get_style_context().add_class("dim-label")
            self._events_list.pack_start(empty, False, False, 0)
        else:
            for ev in events:
                row = Gtk.Label(label=f"{ev.ts_utc[:19].replace('T', ' ')} UTC  —  [{ev.event_type}] {ev.summary}")
                row.set_xalign(0.0)
                row.set_line_wrap(True)
                self._events_list.pack_start(row, False, False, 0)
        self._events_list.show_all()

    def _on_timeframe_toggled(self, btn: Gtk.ToggleButton, hours: int | None) -> None:
        if self._ignore_tf or not btn.get_active():
            return
        self._ignore_tf = True
        for h_val, tb in self._tf_buttons:
            tb.set_active(h_val == hours)
        self._ignore_tf = False
        self._hours = hours
        self.refresh()

    def _on_export(self, _btn: Gtk.Button, fmt: str) -> None:
        dialog = Gtk.FileChooserDialog(
            title=f"Export Battery History ({fmt.upper()})",
            transient_for=self.get_toplevel() if isinstance(self.get_toplevel(), Gtk.Window) else None,
            action=Gtk.FileChooserAction.SAVE,
        )
        dialog.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK)
        dialog.set_do_overwrite_confirmation(True)
        dialog.set_current_name(f"battery-history.{fmt}")

        if dialog.run() == Gtk.ResponseType.OK:
            filename = dialog.get_filename()
            if filename:
                dest = Path(filename)
                if fmt == "json":
                    count = self._storage.export_json(dest, hours=self._hours)
                else:
                    count = self._storage.export_csv(dest, hours=self._hours)
                self._on_status_message(f"Exported {count} samples to {dest}")
        dialog.destroy()
