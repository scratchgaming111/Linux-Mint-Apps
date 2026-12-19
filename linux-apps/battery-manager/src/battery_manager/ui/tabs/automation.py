"""Automation tab: auto power-profile rules, desktop alerts, and daemon settings."""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

from ...config import AppConfig
from ...controller import (
    is_boot_persistence_configured,
    is_gui_autostart_enabled,
    set_gui_autostart_enabled,
)


class AutomationTab(Gtk.ScrolledWindow):
    """Configure AC/battery power-profile switching, desktop notifications, and sampling."""

    def __init__(self, on_status_message: Callable[[str], None]) -> None:
        super().__init__()
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._on_status_message = on_status_message

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(16)
        root.set_margin_bottom(16)
        root.set_margin_start(16)
        root.set_margin_end(16)
        self.add(root)

        # Auto Power Profile Rules
        prof_frame = Gtk.Frame()
        prof_frame.get_style_context().add_class("bhm-card")
        prof_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        prof_box.set_margin_top(14)
        prof_box.set_margin_bottom(14)
        prof_box.set_margin_start(16)
        prof_box.set_margin_end(16)
        prof_frame.add(prof_box)

        lbl_p = Gtk.Label(label="Automatic Power Profile Switching")
        lbl_p.set_xalign(0.0)
        lbl_p.get_style_context().add_class("bhm-subheading")
        prof_box.pack_start(lbl_p, False, False, 0)

        self.chk_auto_profile = Gtk.CheckButton(label="Automatically switch power profile when AC charger is plugged or unplugged")
        prof_box.pack_start(self.chk_auto_profile, False, False, 0)

        grid = Gtk.Grid(column_spacing=16, row_spacing=8)
        grid.attach(Gtk.Label(label="On AC Power:", xalign=0.0), 0, 0, 1, 1)
        self.cmb_ac_profile = Gtk.ComboBoxText()
        for p in ("balanced", "performance", "power-saver"):
            self.cmb_ac_profile.append(p, p)
        grid.attach(self.cmb_ac_profile, 1, 0, 1, 1)

        grid.attach(Gtk.Label(label="On Battery Power:", xalign=0.0), 0, 1, 1, 1)
        self.cmb_bat_profile = Gtk.ComboBoxText()
        for p in ("power-saver", "balanced", "performance"):
            self.cmb_bat_profile.append(p, p)
        grid.attach(self.cmb_bat_profile, 1, 1, 1, 1)
        prof_box.pack_start(grid, False, False, 0)
        root.pack_start(prof_frame, False, False, 0)

        # Notifications Card
        notif_frame = Gtk.Frame()
        notif_frame.get_style_context().add_class("bhm-card")
        notif_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        notif_box.set_margin_top(14)
        notif_box.set_margin_bottom(14)
        notif_box.set_margin_start(16)
        notif_box.set_margin_end(16)
        notif_frame.add(notif_box)

        lbl_n = Gtk.Label(label="Smart Health Alerts")
        lbl_n.set_xalign(0.0)
        lbl_n.get_style_context().add_class("bhm-subheading")
        notif_box.pack_start(lbl_n, False, False, 0)

        ngrid = Gtk.Grid(column_spacing=14, row_spacing=8)
        self.chk_low_bat = Gtk.CheckButton(label="Low battery warning below (%)")
        self.spin_low_bat = Gtk.SpinButton.new_with_range(5, 50, 5)
        ngrid.attach(self.chk_low_bat, 0, 0, 1, 1)
        ngrid.attach(self.spin_low_bat, 1, 0, 1, 1)

        self.chk_charge_target = Gtk.CheckButton(label="Unplug reminder above (%) when unlimited")
        self.spin_charge_target = Gtk.SpinButton.new_with_range(50, 100, 5)
        ngrid.attach(self.chk_charge_target, 0, 1, 1, 1)
        ngrid.attach(self.spin_charge_target, 1, 1, 1, 1)

        self.chk_high_power = Gtk.CheckButton(label="High power draw alert above (Watts)")
        self.spin_high_power = Gtk.SpinButton.new_with_range(10, 200, 5)
        ngrid.attach(self.chk_high_power, 0, 2, 1, 1)
        ngrid.attach(self.spin_high_power, 1, 2, 1, 1)

        notif_box.pack_start(ngrid, False, False, 0)
        root.pack_start(notif_frame, False, False, 0)

        # Daemon & Boot Persistence Card
        daemon_frame = Gtk.Frame()
        daemon_frame.get_style_context().add_class("bhm-card")
        daemon_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        daemon_box.set_margin_top(14)
        daemon_box.set_margin_bottom(14)
        daemon_box.set_margin_start(16)
        daemon_box.set_margin_end(16)
        daemon_frame.add(daemon_box)

        lbl_d = Gtk.Label(label="Daemon & Telemetry Settings")
        lbl_d.set_xalign(0.0)
        lbl_d.get_style_context().add_class("bhm-subheading")
        daemon_box.pack_start(lbl_d, False, False, 0)

        dgrid = Gtk.Grid(column_spacing=14, row_spacing=8)
        dgrid.attach(Gtk.Label(label="Daemon poll interval (seconds):", xalign=0.0), 0, 0, 1, 1)
        self.spin_poll = Gtk.SpinButton.new_with_range(10, 600, 10)
        dgrid.attach(self.spin_poll, 1, 0, 1, 1)

        dgrid.attach(Gtk.Label(label="History retention (days):", xalign=0.0), 0, 1, 1, 1)
        self.spin_retention = Gtk.SpinButton.new_with_range(7, 730, 30)
        dgrid.attach(self.spin_retention, 1, 1, 1, 1)
        daemon_box.pack_start(dgrid, False, False, 0)

        self.chk_autostart = Gtk.CheckButton(label="Autostart Battery Health Manager in system tray on login")
        daemon_box.pack_start(self.chk_autostart, False, False, 0)

        self.chk_tray = Gtk.CheckButton(label="Minimize to system tray when closing window (if tray indicator is active)")
        daemon_box.pack_start(self.chk_tray, False, False, 0)

        self.lbl_boot_status = Gtk.Label(label="")
        self.lbl_boot_status.set_xalign(0.0)
        self.lbl_boot_status.get_style_context().add_class("dim-label")
        daemon_box.pack_start(self.lbl_boot_status, False, False, 0)
        root.pack_start(daemon_frame, False, False, 0)

        # Save Button
        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_save = Gtk.Button(label="Save Automation Settings")
        btn_save.get_style_context().add_class("suggested-action")
        btn_save.connect("clicked", self._on_save_clicked)
        btn_row.pack_end(btn_save, False, False, 0)
        root.pack_start(btn_row, False, False, 0)

        self.load_from_config(AppConfig.load())

    def load_from_config(self, cfg: AppConfig) -> None:
        self.chk_auto_profile.set_active(cfg.auto_switch_power_profile)
        self.cmb_ac_profile.set_active_id(cfg.ac_power_profile)
        self.cmb_bat_profile.set_active_id(cfg.battery_power_profile)
        self.chk_low_bat.set_active(cfg.notify_low_battery)
        self.spin_low_bat.set_value(cfg.low_battery_percent)
        self.chk_charge_target.set_active(cfg.notify_charge_target)
        self.spin_charge_target.set_value(cfg.charge_target_notify_percent)
        self.chk_high_power.set_active(cfg.notify_high_power)
        self.spin_high_power.set_value(cfg.high_power_watts)
        self.spin_poll.set_value(cfg.poll_interval_seconds)
        self.spin_retention.set_value(cfg.retention_days)
        self.chk_autostart.set_active(is_gui_autostart_enabled())
        self.chk_tray.set_active(cfg.minimize_to_tray)

        persisted, val = is_boot_persistence_configured()
        if persisted:
            self.lbl_boot_status.set_text(f"Boot restore configured: {val}% saved in /etc/battery-manager/threshold.conf")
        else:
            self.lbl_boot_status.set_text("Boot restore not configured yet (apply a charge limit on Overview to save).")

    def _on_save_clicked(self, _btn: Gtk.Button) -> None:
        cfg = AppConfig.load()
        cfg.auto_switch_power_profile = self.chk_auto_profile.get_active()
        cfg.ac_power_profile = self.cmb_ac_profile.get_active_id() or "balanced"
        cfg.battery_power_profile = self.cmb_bat_profile.get_active_id() or "power-saver"
        cfg.notify_low_battery = self.chk_low_bat.get_active()
        cfg.low_battery_percent = int(self.spin_low_bat.get_value())
        cfg.notify_charge_target = self.chk_charge_target.get_active()
        cfg.charge_target_notify_percent = int(self.spin_charge_target.get_value())
        cfg.notify_high_power = self.chk_high_power.get_active()
        cfg.high_power_watts = float(self.spin_high_power.get_value())
        cfg.poll_interval_seconds = int(self.spin_poll.get_value())
        cfg.retention_days = int(self.spin_retention.get_value())
        cfg.minimize_to_tray = self.chk_tray.get_active()
        cfg.save()
        set_gui_autostart_enabled(self.chk_autostart.get_active())
        self._on_status_message("Automation settings saved.")
