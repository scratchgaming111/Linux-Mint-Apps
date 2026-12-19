"""Overview tab: live telemetry, health gauge, charge limit presets, and power profile."""

from __future__ import annotations

import threading
from collections.abc import Callable

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from ...config import THRESHOLD_PRESETS, AppConfig
from ...controller import (
    ActionResult,
    PowerProfileState,
    evaluate_health_recommendations,
    set_charge_threshold,
    set_power_profile,
)
from ...storage import BatteryStorage
from ...sysfs import PowerSnapshot
from ..widgets import HealthGaugeWidget


def _format_eta(minutes: int | None) -> str:
    if minutes is None:
        return "—"
    h, m = divmod(minutes, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


class OverviewTab(Gtk.ScrolledWindow):
    """Primary dashboard showing battery health, live power, and charge limit controls."""

    def __init__(
        self,
        storage: BatteryStorage,
        on_refresh_request: Callable[[], None],
        on_status_message: Callable[[str], None],
    ) -> None:
        super().__init__()
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._storage = storage
        self._on_refresh_request = on_refresh_request
        self._on_status_message = on_status_message
        self._current_battery_name: str | None = None
        self._busy = False
        self._last_observed_threshold: int | None = None

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(16)
        root.set_margin_bottom(16)
        root.set_margin_start(16)
        root.set_margin_end(16)
        self.add(root)

        # Top Hero Card: Gauge + Live Telemetry Grid
        hero_frame = Gtk.Frame()
        hero_frame.get_style_context().add_class("bhm-card")
        hero_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20)
        hero_box.set_margin_top(14)
        hero_box.set_margin_bottom(14)
        hero_box.set_margin_start(16)
        hero_box.set_margin_end(16)
        hero_frame.add(hero_box)

        self.gauge = HealthGaugeWidget()
        hero_box.pack_start(self.gauge, False, False, 0)

        info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        hero_box.pack_start(info_box, True, True, 0)

        self.lbl_title = Gtk.Label(label="Detecting battery...")
        self.lbl_title.set_xalign(0.0)
        self.lbl_title.get_style_context().add_class("bhm-heading")
        info_box.pack_start(self.lbl_title, False, False, 0)

        self.lbl_subtitle = Gtk.Label(label="")
        self.lbl_subtitle.set_xalign(0.0)
        self.lbl_subtitle.get_style_context().add_class("dim-label")
        info_box.pack_start(self.lbl_subtitle, False, False, 0)

        grid = Gtk.Grid(column_spacing=24, row_spacing=6)
        grid.set_margin_top(6)
        info_box.pack_start(grid, False, False, 0)

        self._stat_labels: dict[str, Gtk.Label] = {}
        fields = [
            ("capacity_wh", "Full / Design"),
            ("wear", "Wear / Cycles"),
            ("power", "Power Rate"),
            ("voltage", "Voltage"),
            ("eta", "Time Estimate"),
            ("temp", "Temperature"),
        ]
        for idx, (key, title) in enumerate(fields):
            row, col_pair = divmod(idx, 2)
            k_lbl = Gtk.Label(label=f"{title}:")
            k_lbl.set_xalign(0.0)
            k_lbl.get_style_context().add_class("dim-label")
            v_lbl = Gtk.Label(label="—")
            v_lbl.set_xalign(0.0)
            v_lbl.get_style_context().add_class("bhm-metric")
            grid.attach(k_lbl, col_pair * 2, row, 1, 1)
            grid.attach(v_lbl, col_pair * 2 + 1, row, 1, 1)
            self._stat_labels[key] = v_lbl

        root.pack_start(hero_frame, False, False, 0)

        # Charge Limit Control Card
        limit_frame = Gtk.Frame()
        limit_frame.get_style_context().add_class("bhm-card")
        limit_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        limit_box.set_margin_top(14)
        limit_box.set_margin_bottom(14)
        limit_box.set_margin_start(16)
        limit_box.set_margin_end(16)
        limit_frame.add(limit_box)

        limit_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl_lim = Gtk.Label(label="Charge Threshold Protection")
        lbl_lim.set_xalign(0.0)
        lbl_lim.get_style_context().add_class("bhm-subheading")
        limit_hdr.pack_start(lbl_lim, True, True, 0)
        self.lbl_limit_badge = Gtk.Label(label="—")
        self.lbl_limit_badge.get_style_context().add_class("bhm-badge")
        limit_hdr.pack_end(self.lbl_limit_badge, False, False, 0)
        limit_box.pack_start(limit_hdr, False, False, 0)

        preset_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        preset_row.set_homogeneous(True)
        for key, info in THRESHOLD_PRESETS.items():
            btn = Gtk.Button()
            btn_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t_lbl = Gtk.Label(label=f"{info['label']} ({info['threshold']}%)")
            t_lbl.get_style_context().add_class("bhm-bold")
            d_lbl = Gtk.Label(label=info["description"])
            d_lbl.set_line_wrap(True)
            d_lbl.set_max_width_chars(24)
            d_lbl.get_style_context().add_class("dim-label")
            btn_box.add(t_lbl)
            btn_box.add(d_lbl)
            btn.add(btn_box)
            btn.connect("clicked", self._on_preset_clicked, int(info["threshold"]), key)
            preset_row.pack_start(btn, True, True, 0)
        limit_box.pack_start(preset_row, False, False, 0)

        custom_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        custom_lbl = Gtk.Label(label="Custom Limit:")
        custom_row.pack_start(custom_lbl, False, False, 0)
        self.scale_threshold = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 40, 100, 5)
        self.scale_threshold.set_value(80)
        self.scale_threshold.set_value_pos(Gtk.PositionType.RIGHT)
        for mark in (40, 60, 80, 100):
            self.scale_threshold.add_mark(mark, Gtk.PositionType.BOTTOM, f"{mark}%")
        custom_row.pack_start(self.scale_threshold, True, True, 0)
        self.btn_apply_threshold = Gtk.Button(label="Apply Limit")
        self.btn_apply_threshold.get_style_context().add_class("suggested-action")
        self.btn_apply_threshold.connect("clicked", self._on_apply_custom_clicked)
        custom_row.pack_end(self.btn_apply_threshold, False, False, 0)
        limit_box.pack_start(custom_row, False, False, 0)

        self.chk_persist_boot = Gtk.CheckButton(label="Persist charge limit across reboots (/etc/battery-manager/threshold.conf)")
        self.chk_persist_boot.set_active(True)
        limit_box.pack_start(self.chk_persist_boot, False, False, 0)

        root.pack_start(limit_frame, False, False, 0)

        # Power Profile Switcher Card
        prof_frame = Gtk.Frame()
        prof_frame.get_style_context().add_class("bhm-card")
        prof_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        prof_box.set_margin_top(12)
        prof_box.set_margin_bottom(12)
        prof_box.set_margin_start(16)
        prof_box.set_margin_end(16)
        prof_frame.add(prof_box)

        lbl_prof = Gtk.Label(label="System Power Profile")
        lbl_prof.get_style_context().add_class("bhm-subheading")
        prof_box.pack_start(lbl_prof, False, False, 0)

        self._profile_buttons: dict[str, Gtk.ToggleButton] = {}
        btn_group_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        btn_group_box.get_style_context().add_class("linked")
        for prof_key, prof_label in (("power-saver", "Power Saver"), ("balanced", "Balanced"), ("performance", "Performance")):
            tb = Gtk.ToggleButton(label=prof_label)
            tb.connect("toggled", self._on_profile_toggled, prof_key)
            btn_group_box.pack_start(tb, False, False, 0)
            self._profile_buttons[prof_key] = tb
        prof_box.pack_end(btn_group_box, False, False, 0)

        root.pack_start(prof_frame, False, False, 0)

        # Recommendations Card
        rec_frame = Gtk.Frame()
        rec_frame.get_style_context().add_class("bhm-card")
        self._rec_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._rec_box.set_margin_top(12)
        self._rec_box.set_margin_bottom(12)
        self._rec_box.set_margin_start(16)
        self._rec_box.set_margin_end(16)
        rec_frame.add(self._rec_box)
        root.pack_start(rec_frame, False, False, 0)

        self._ignore_profile_toggle = False

    def update_state(self, snapshot: PowerSnapshot, profile_state: PowerProfileState, cfg: AppConfig) -> None:
        bat = snapshot.primary_battery
        self.chk_persist_boot.set_active(cfg.persist_threshold_on_boot)

        if bat is None:
            self._current_battery_name = None
            self.gauge.update_values(0.0, None, None, "Unavailable")
            self.lbl_title.set_text("No System Battery Detected")
            self.lbl_subtitle.set_text("Running on AC power or virtualized environment.")
            self.btn_apply_threshold.set_sensitive(False)
        else:
            self._current_battery_name = bat.name
            self.gauge.update_values(
                bat.capacity_percent,
                bat.health_percent,
                bat.charge_end_threshold,
                bat.status,
            )
            ac_txt = "AC Connected" if snapshot.ac_online else ("On Battery" if snapshot.ac_online is False else "AC Unknown")
            hw_name = " ".join(p for p in (bat.manufacturer, bat.model_name) if p) or bat.name
            self.lbl_title.set_text(f"{bat.name} — {bat.status} ({bat.capacity_percent}%)")
            self.lbl_subtitle.set_text(f"{hw_name}  •  {ac_txt}")

            if bat.energy_full_wh is not None and bat.energy_full_design_wh is not None:
                self._stat_labels["capacity_wh"].set_text(f"{bat.energy_full_wh:.2f} / {bat.energy_full_design_wh:.2f} Wh")
            else:
                self._stat_labels["capacity_wh"].set_text("—")

            wear_txt = f"{bat.wear_percent:.1f}%" if bat.wear_percent is not None else "—"
            cyc_txt = f"{bat.cycle_count} cycles" if bat.cycle_count is not None else "— cycles"
            self._stat_labels["wear"].set_text(f"{wear_txt} ({cyc_txt})")
            self._stat_labels["power"].set_text(f"{bat.power_watts:.2f} W" if bat.power_watts is not None else "0.00 W (Idle)")
            self._stat_labels["voltage"].set_text(f"{bat.voltage_volts:.2f} V" if bat.voltage_volts is not None else "—")
            self._stat_labels["eta"].set_text(_format_eta(bat.eta_minutes))
            self._stat_labels["temp"].set_text(f"{bat.temperature_c:.1f} °C" if bat.temperature_c is not None else "Not reported")

            if bat.threshold_supported and bat.charge_end_threshold is not None:
                if cfg.persist_threshold_on_boot and bat.charge_end_threshold != cfg.target_threshold:
                    self.lbl_limit_badge.set_text(
                        f"Active: {bat.charge_end_threshold}% (Saved plan: {cfg.target_threshold}%)"
                    )
                else:
                    self.lbl_limit_badge.set_text(f"Active: {bat.charge_end_threshold}%")
                if not self._busy:
                    self.btn_apply_threshold.set_sensitive(True)
                    if self._last_observed_threshold != bat.charge_end_threshold:
                        self._last_observed_threshold = bat.charge_end_threshold
                        self.scale_threshold.set_value(
                            cfg.target_threshold if cfg.persist_threshold_on_boot else bat.charge_end_threshold
                        )
            else:
                self.lbl_limit_badge.set_text("Not Supported by Driver")
                self.btn_apply_threshold.set_sensitive(False)

        # Update power profiles
        self._ignore_profile_toggle = True
        for key, btn in self._profile_buttons.items():
            btn.set_sensitive(profile_state.available and key in profile_state.profiles)
            btn.set_active(profile_state.active == key)
        self._ignore_profile_toggle = False

        # Rebuild recommendations
        for child in self._rec_box.get_children():
            self._rec_box.remove(child)
        hdr = Gtk.Label(label="Health Insights & Recommendations")
        hdr.set_xalign(0.0)
        hdr.get_style_context().add_class("bhm-subheading")
        self._rec_box.pack_start(hdr, False, False, 0)

        for rec in evaluate_health_recommendations(bat, snapshot.ac_online):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            badge = Gtk.Label(label=rec.severity.upper())
            badge.get_style_context().add_class(f"bhm-sev-{rec.severity}")
            badge.set_valign(Gtk.Align.START)
            row.pack_start(badge, False, False, 0)

            txt_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            t = Gtk.Label(label=rec.title)
            t.set_xalign(0.0)
            t.get_style_context().add_class("bhm-bold")
            d = Gtk.Label(label=rec.detail)
            d.set_xalign(0.0)
            d.set_line_wrap(True)
            d.get_style_context().add_class("dim-label")
            txt_box.pack_start(t, False, False, 0)
            txt_box.pack_start(d, False, False, 0)
            row.pack_start(txt_box, True, True, 0)
            self._rec_box.pack_start(row, False, False, 0)

        self._rec_box.show_all()

    def _on_preset_clicked(self, _btn: Gtk.Button, threshold: int, preset_key: str) -> None:
        self.scale_threshold.set_value(threshold)
        self._apply_threshold_async(threshold, preset_key)

    def _on_apply_custom_clicked(self, _btn: Gtk.Button) -> None:
        value = int(round(self.scale_threshold.get_value()))
        preset_key = next((k for k, v in THRESHOLD_PRESETS.items() if v["threshold"] == value), "custom")
        self._apply_threshold_async(value, preset_key)

    def _apply_threshold_async(self, value: int, preset_key: str) -> None:
        if not self._current_battery_name or self._busy:
            return
        self._busy = True
        self.btn_apply_threshold.set_sensitive(False)
        persist = self.chk_persist_boot.get_active()
        bat_name = self._current_battery_name
        self._on_status_message(f"Applying {value}% charge threshold on {bat_name}...")

        def _worker() -> None:
            result: ActionResult = set_charge_threshold(bat_name, value, persist=persist)

            def _done() -> bool:
                self._busy = False
                self.btn_apply_threshold.set_sensitive(True)
                if result.ok:
                    cfg = AppConfig.load()
                    cfg.target_threshold = value
                    cfg.preset = preset_key
                    cfg.persist_threshold_on_boot = persist
                    cfg.save()
                    self._storage.record_event(
                        "threshold_change",
                        f"Charge limit set to {value}%",
                        {"battery": bat_name, "threshold": value, "persist": persist},
                    )
                    self._on_refresh_request()
                self._on_status_message(result.message)
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_profile_toggled(self, btn: Gtk.ToggleButton, profile_key: str) -> None:
        if self._ignore_profile_toggle or not btn.get_active():
            return
        res = set_power_profile(profile_key)
        self._on_status_message(res.message)
        self._on_refresh_request()
