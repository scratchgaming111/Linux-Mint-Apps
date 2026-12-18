"""Diagnostics tab: raw sysfs attributes, peripheral batteries, and report copy."""

from __future__ import annotations

import json
from collections.abc import Callable

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

from ...sysfs import PowerSnapshot


class DiagnosticsTab(Gtk.ScrolledWindow):
    """Displays full sysfs power_supply inspection and peripheral device batteries."""

    def __init__(self, on_status_message: Callable[[str], None]) -> None:
        super().__init__()
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._on_status_message = on_status_message
        self._latest_json = "{}"

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(16)
        root.set_margin_bottom(16)
        root.set_margin_start(16)
        root.set_margin_end(16)
        self.add(root)

        hdr_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl = Gtk.Label(label="Hardware & Sysfs Diagnostics")
        lbl.set_xalign(0.0)
        lbl.get_style_context().add_class("bhm-subheading")
        hdr_box.pack_start(lbl, True, True, 0)

        btn_copy = Gtk.Button(label="Copy JSON Report")
        btn_copy.connect("clicked", self._on_copy_clicked)
        hdr_box.pack_end(btn_copy, False, False, 0)
        root.pack_start(hdr_box, False, False, 0)

        # Peripheral batteries section
        periph_frame = Gtk.Frame()
        periph_frame.get_style_context().add_class("bhm-card")
        self._periph_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._periph_box.set_margin_top(12)
        self._periph_box.set_margin_bottom(12)
        self._periph_box.set_margin_start(14)
        self._periph_box.set_margin_end(14)
        periph_frame.add(self._periph_box)
        root.pack_start(periph_frame, False, False, 0)

        # Raw sysfs table
        raw_frame = Gtk.Frame()
        raw_frame.get_style_context().add_class("bhm-card")
        self._text_view = Gtk.TextView()
        self._text_view.set_editable(False)
        self._text_view.set_monospace(True)
        self._text_view.set_margin_top(10)
        self._text_view.set_margin_bottom(10)
        self._text_view.set_margin_start(12)
        self._text_view.set_margin_end(12)
        raw_frame.add(self._text_view)
        root.pack_start(raw_frame, True, True, 0)

    def update_snapshot(self, snapshot: PowerSnapshot) -> None:
        self._latest_json = json.dumps(snapshot.to_dict(), indent=2)

        for child in self._periph_box.get_children():
            self._periph_box.remove(child)
        p_hdr = Gtk.Label(label="Peripheral / HID Power Supplies")
        p_hdr.set_xalign(0.0)
        p_hdr.get_style_context().add_class("bhm-bold")
        self._periph_box.pack_start(p_hdr, False, False, 0)

        if not snapshot.peripherals:
            none_lbl = Gtk.Label(label="No peripheral HID batteries reported.")
            none_lbl.set_xalign(0.0)
            none_lbl.get_style_context().add_class("dim-label")
            self._periph_box.pack_start(none_lbl, False, False, 0)
        else:
            for p in snapshot.peripherals:
                cap = f"{p.capacity_percent}%" if p.capacity_percent is not None else "—"
                row = Gtk.Label(label=f"{p.model_name or p.name} ({p.name})  —  {cap}  [{p.status}]")
                row.set_xalign(0.0)
                self._periph_box.pack_start(row, False, False, 0)
        self._periph_box.show_all()

        lines: list[str] = [
            f"Timestamp   : {snapshot.timestamp}",
            f"AC Adapters : {', '.join(snapshot.ac_adapters) or 'None'} (online={snapshot.ac_online})",
            "",
        ]
        for bat in snapshot.batteries:
            lines.append(f"[{bat.name}] ({bat.path})")
            lines.append(f"  threshold_supported : {bat.threshold_supported} (value={bat.charge_end_threshold})")
            for k, v in sorted(bat.raw_attributes.items()):
                lines.append(f"  {k:30s} = {v}")
            lines.append("")

        buf = self._text_view.get_buffer()
        buf.set_text("\n".join(lines))

    def _on_copy_clicked(self, _btn: Gtk.Button) -> None:
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(self._latest_json, -1)
        self._on_status_message("Diagnostics JSON copied to clipboard.")
