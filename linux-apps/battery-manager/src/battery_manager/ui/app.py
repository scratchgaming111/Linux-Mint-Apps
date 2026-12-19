"""Main GTK 3 application window and optional system tray indicator."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .. import __app_name__, __version__
from ..config import AppConfig
from ..controller import get_power_profile_state
from ..storage import BatteryStorage
from ..sysfs import read_power_snapshot
from .tabs.automation import AutomationTab
from .tabs.diagnostics import DiagnosticsTab
from .tabs.history import HistoryTab
from .tabs.overview import OverviewTab

try:
    gi.require_version("AyatanaAppIndicator3", "0.1")
    from gi.repository import AyatanaAppIndicator3  # noqa: E402
except (ImportError, ValueError):
    AyatanaAppIndicator3 = None  # type: ignore[assignment]

APP_CSS = b"""
.bhm-card {
    border-radius: 10px;
}
.bhm-heading {
    font-size: 17px;
    font-weight: 700;
}
.bhm-subheading {
    font-size: 13.5px;
    font-weight: 700;
}
.bhm-bold {
    font-weight: 700;
}
.bhm-metric {
    font-weight: 600;
}
.bhm-badge {
    padding: 3px 10px;
    border-radius: 12px;
    background-color: alpha(@theme_selected_bg_color, 0.22);
    font-weight: 600;
    font-size: 11px;
}
.bhm-sev-good {
    padding: 2px 7px;
    border-radius: 6px;
    background-color: rgba(60, 195, 130, 0.22);
    color: #3cc382;
    font-weight: 700;
    font-size: 10px;
}
.bhm-sev-info {
    padding: 2px 7px;
    border-radius: 6px;
    background-color: rgba(75, 160, 245, 0.22);
    color: #4ba0f5;
    font-weight: 700;
    font-size: 10px;
}
.bhm-sev-warning {
    padding: 2px 7px;
    border-radius: 6px;
    background-color: rgba(235, 155, 50, 0.24);
    color: #eb9b32;
    font-weight: 700;
    font-size: 10px;
}
"""


class BatteryManagerWindow(Gtk.ApplicationWindow):
    """Primary desktop window hosting Overview, History, Automation, and Diagnostics."""

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(application=app, title=__app_name__)
        self.set_default_size(860, 680)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_name("battery-manager")

        self._storage = BatteryStorage()
        self._indicator = None

        provider = Gtk.CssProvider()
        provider.load_from_data(APP_CSS)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.set_title(__app_name__)
        header.set_subtitle(f"v{__version__}")

        btn_refresh = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        btn_refresh.set_tooltip_text("Refresh telemetry now")
        btn_refresh.connect("clicked", lambda _b: self.refresh_all(record_sample=True))
        header.pack_end(btn_refresh)
        self.set_titlebar(header)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(outer)

        self.notebook = Gtk.Notebook()
        outer.pack_start(self.notebook, True, True, 0)

        self.tab_overview = OverviewTab(
            storage=self._storage,
            on_refresh_request=lambda: self.refresh_all(record_sample=False),
            on_status_message=self.set_status_message,
        )
        self.tab_history = HistoryTab(storage=self._storage, on_status_message=self.set_status_message)
        self.tab_automation = AutomationTab(on_status_message=self.set_status_message)
        self.tab_diagnostics = DiagnosticsTab(on_status_message=self.set_status_message)

        self.notebook.append_page(self.tab_overview, Gtk.Label(label="Overview"))
        self.notebook.append_page(self.tab_history, Gtk.Label(label="History & Trends"))
        self.notebook.append_page(self.tab_automation, Gtk.Label(label="Automation"))
        self.notebook.append_page(self.tab_diagnostics, Gtk.Label(label="Diagnostics"))

        self.statusbar = Gtk.Label(label="Ready")
        self.statusbar.set_xalign(0.0)
        self.statusbar.set_margin_top(5)
        self.statusbar.set_margin_bottom(6)
        self.statusbar.set_margin_start(14)
        self.statusbar.set_margin_end(14)
        self.statusbar.get_style_context().add_class("dim-label")
        outer.pack_end(self.statusbar, False, False, 0)

        self._setup_tray_indicator()
        self.connect("delete-event", self._on_delete_event)

        self.refresh_all(record_sample=True)
        GLib.timeout_add_seconds(5, self._on_periodic_refresh)

    def _setup_tray_indicator(self) -> None:
        if AyatanaAppIndicator3 is None:
            return
        try:
            ind = AyatanaAppIndicator3.Indicator.new(
                "battery-manager-tray",
                "battery-manager",
                AyatanaAppIndicator3.IndicatorCategory.HARDWARE,
            )
            ind.set_status(AyatanaAppIndicator3.IndicatorStatus.ACTIVE)

            menu = Gtk.Menu()
            item_open = Gtk.MenuItem(label="Open Battery Health Manager")
            item_open.connect("activate", lambda _i: self.present_window())
            menu.append(item_open)

            item_quit = Gtk.MenuItem(label="Quit")
            item_quit.connect("activate", lambda _i: self.get_application().quit())
            menu.append(item_quit)

            menu.show_all()
            ind.set_menu(menu)
            self._indicator = ind
        except Exception:
            self._indicator = None

    @property
    def has_tray_indicator(self) -> bool:
        return self._indicator is not None

    def present_window(self) -> None:
        self.refresh_all(record_sample=False)
        self.show_all()
        self.present()

    def _on_delete_event(self, _win: Gtk.Widget, _event: Gdk.Event) -> bool:
        cfg = AppConfig.load()
        if self._indicator is not None and cfg.minimize_to_tray:
            self.hide()
            return True
        return False

    def set_status_message(self, message: str) -> None:
        self.statusbar.set_text(message)

    def _on_periodic_refresh(self) -> bool:
        if self.get_visible():
            self.refresh_all(record_sample=False)
        elif self._indicator is not None:
            self.refresh_tray_only()
        return True

    def _update_tray_label(self, snapshot) -> None:
        if self._indicator is not None and snapshot.primary_battery is not None:
            bat = snapshot.primary_battery
            lim = f"/{bat.charge_end_threshold}%" if bat.charge_end_threshold else ""
            self._indicator.set_label(f" {bat.capacity_percent}%{lim}", "")

    def refresh_tray_only(self) -> None:
        cfg = AppConfig.load()
        snapshot = read_power_snapshot(preferred_battery=cfg.preferred_battery)
        self._update_tray_label(snapshot)

    def refresh_all(self, record_sample: bool = False) -> None:
        cfg = AppConfig.load()
        snapshot = read_power_snapshot(preferred_battery=cfg.preferred_battery)
        if record_sample:
            self._storage.record_snapshot(snapshot)
        profile_state = get_power_profile_state()

        self.tab_overview.update_state(snapshot, profile_state, cfg)
        self.tab_history.refresh()
        self.tab_diagnostics.update_snapshot(snapshot)
        self._update_tray_label(snapshot)


def run_gui(start_minimized: bool = False) -> int:
    """Launch the GTK 3 desktop application."""
    app = Gtk.Application(application_id="org.linuxmint.batterymanager")
    first_activation = True

    def _on_activate(application: Gtk.Application) -> None:
        nonlocal first_activation
        windows = application.get_windows()
        win = windows[0] if windows else None
        if win is None:
            win = BatteryManagerWindow(application)
        if first_activation and start_minimized and win.has_tray_indicator:
            first_activation = False
            win.hide()
            return
        first_activation = False
        win.show_all()
        win.present()

    app.connect("activate", _on_activate)
    return app.run([])
