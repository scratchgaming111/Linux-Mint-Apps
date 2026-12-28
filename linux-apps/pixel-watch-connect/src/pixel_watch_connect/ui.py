"""GTK 3 desktop interface for Pixel Watch Connect."""

from __future__ import annotations

from datetime import datetime
import threading
from typing import Callable

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from . import __app_name__, __version__
from .adb_client import (
    ActionResult,
    AdbDevice,
    DiscoveredService,
    connect_target,
    disconnect_target,
    discover_services,
    enable_tcpip_5555,
    find_adb,
    find_avahi_tool,
    list_devices,
    pair_target,
    resolve_mdns,
    restart_server,
)
from .config import AppConfig, DeviceProfile, load_config, save_config
from .parser import normalize_pairing_code, parse_endpoint


APP_CSS = b"""
.pwc-card {
    background-color: alpha(@theme_fg_color, 0.04);
    border: 1px solid @borders;
    border-radius: 10px;
    padding: 12px 14px;
}

.pwc-section-title {
    font-weight: 700;
    font-size: 13px;
}

.pwc-muted {
    opacity: 0.72;
    font-size: 11px;
}

.pwc-mono {
    font-family: monospace;
    font-size: 12px;
}

.pwc-badge {
    border-radius: 6px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}

.pwc-badge-info {
    background-color: rgba(125, 207, 255, 0.14);
    border: 1px solid rgba(125, 207, 255, 0.35);
    color: #7dcfff;
}

.pwc-badge-ok {
    background-color: rgba(74, 222, 128, 0.14);
    border: 1px solid rgba(74, 222, 128, 0.35);
    color: #4ade80;
}

.pwc-badge-warn {
    background-color: rgba(251, 191, 36, 0.14);
    border: 1px solid rgba(251, 191, 36, 0.35);
    color: #fbbf24;
}

.pwc-badge-error {
    background-color: rgba(251, 113, 133, 0.14);
    border: 1px solid rgba(251, 113, 133, 0.35);
    color: #fb7185;
}

.pwc-log-view,
.pwc-log-view text {
    background-color: alpha(@theme_base_color, 0.92);
    color: @theme_fg_color;
    font-family: monospace;
    font-size: 11.5px;
}
"""


class PixelWatchConnectWindow(Gtk.ApplicationWindow):
    """Main desktop window."""

    def __init__(self, application: Gtk.Application) -> None:
        super().__init__(application=application, title=__app_name__)
        self.set_default_size(820, 680)
        self.set_position(Gtk.WindowPosition.CENTER)

        self.config: AppConfig = load_config()
        self._busy = False
        self._updating_profiles = False
        self._discovered: list[DiscoveredService] = []
        self._devices: list[AdbDevice] = []
        self._action_widgets: list[Gtk.Widget] = []

        self._apply_theme()
        self._build_header()
        self._build_ui()
        self._restore_state()
        self._check_environment()
        self._refresh_devices(silent=True)

    def _apply_theme(self) -> None:
        settings = Gtk.Settings.get_default()
        if settings is not None:
            settings.set_property("gtk-application-prefer-dark-theme", True)

        provider = Gtk.CssProvider()
        provider.load_from_data(APP_CSS)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

    def _build_header(self) -> None:
        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.set_title(__app_name__)
        header.set_subtitle(f"Wireless ADB & mDNS  •  v{__version__}")

        self.spinner = Gtk.Spinner()
        header.pack_start(self.spinner)

        self.scan_btn = Gtk.Button(label="Scan Network")
        self.scan_btn.set_tooltip_text("Discover wireless debugging services via Avahi mDNS")
        self.scan_btn.connect("clicked", lambda *_: self._scan_network())
        header.pack_end(self.scan_btn)
        self._action_widgets.append(self.scan_btn)

        self.refresh_btn = Gtk.Button(label="Refresh")
        self.refresh_btn.set_tooltip_text("Refresh connected ADB devices")
        self.refresh_btn.connect("clicked", lambda *_: self._refresh_devices())
        header.pack_end(self.refresh_btn)
        self._action_widgets.append(self.refresh_btn)

        self.set_titlebar(header)

    def _build_ui(self) -> None:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        outer.set_margin_top(12)
        outer.set_margin_bottom(12)
        outer.set_margin_start(14)
        outer.set_margin_end(14)
        self.add(outer)

        # Status banner
        self.status_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.status_box.get_style_context().add_class("pwc-badge")
        self.status_box.get_style_context().add_class("pwc-badge-info")
        self.status_label = Gtk.Label(label="Ready. Enter your watch's mDNS hostname or IP address with port.")
        self.status_label.set_xalign(0.0)
        self.status_label.set_line_wrap(True)
        self.status_label.set_selectable(True)
        self.status_box.pack_start(self.status_label, True, True, 0)
        outer.pack_start(self.status_box, False, False, 0)

        # Direct Connect Card
        connect_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        connect_card.get_style_context().add_class("pwc-card")
        outer.pack_start(connect_card, False, False, 0)

        title_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.card_title = Gtk.Label(label="Connect to Device")
        self.card_title.get_style_context().add_class("pwc-section-title")
        self.card_title.set_xalign(0.0)
        title_row.pack_start(self.card_title, True, True, 0)

        self.env_label = Gtk.Label(label="")
        self.env_label.get_style_context().add_class("pwc-muted")
        self.env_label.set_xalign(1.0)
        title_row.pack_end(self.env_label, False, False, 0)
        connect_card.pack_start(title_row, False, False, 0)

        # Saved Device Profiles Row
        profile_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        profile_lbl = Gtk.Label(label="Device Profile:")
        profile_lbl.set_xalign(0.0)
        profile_row.pack_start(profile_lbl, False, False, 0)

        self.profile_combo = Gtk.ComboBoxText()
        self.profile_combo.set_hexpand(True)
        self.profile_combo.connect("changed", self._on_profile_changed)
        profile_row.pack_start(self.profile_combo, True, True, 0)

        self.save_profile_btn = Gtk.Button(label="Save")
        self.save_profile_btn.set_tooltip_text("Save current mDNS, IP, and pairing fields to this device profile")
        self.save_profile_btn.connect("clicked", lambda *_: self._save_active_profile())
        profile_row.pack_start(self.save_profile_btn, False, False, 0)

        self.add_profile_btn = Gtk.Button(label="+ Add")
        self.add_profile_btn.set_tooltip_text("Add a new saved device profile")
        self.add_profile_btn.connect("clicked", lambda *_: self._add_profile_dialog())
        profile_row.pack_start(self.add_profile_btn, False, False, 0)

        self.del_profile_btn = Gtk.Button(label="Delete")
        self.del_profile_btn.set_tooltip_text("Remove the selected device profile")
        self.del_profile_btn.connect("clicked", lambda *_: self._delete_active_profile())
        profile_row.pack_start(self.del_profile_btn, False, False, 0)

        connect_card.pack_start(profile_row, False, False, 0)

        grid = Gtk.Grid(column_spacing=8, row_spacing=8)
        grid.set_column_homogeneous(False)
        connect_card.pack_start(grid, False, False, 0)

        # Row 0: mDNS Hostname:Port
        mdns_lbl = Gtk.Label(label="mDNS Hostname:")
        mdns_lbl.set_xalign(0.0)
        grid.attach(mdns_lbl, 0, 0, 1, 1)

        self.mdns_entry = Gtk.Entry()
        self.mdns_entry.set_hexpand(True)
        self.mdns_entry.set_placeholder_text("Android_8Y5S1W6P.local:37625 or Android_1ME5AXEE.local:4304")
        self.mdns_entry.get_style_context().add_class("pwc-mono")
        self.mdns_entry.connect("activate", lambda *_: self._connect_from_entry(self.mdns_entry, "mdns"))
        grid.attach(self.mdns_entry, 1, 0, 1, 1)

        self.resolve_btn = Gtk.Button(label="Resolve")
        self.resolve_btn.set_tooltip_text("Resolve the .local hostname to an IPv4 address")
        self.resolve_btn.connect("clicked", lambda *_: self._resolve_mdns_field())
        grid.attach(self.resolve_btn, 2, 0, 1, 1)
        self._action_widgets.append(self.resolve_btn)

        self.connect_mdns_btn = Gtk.Button(label="Connect")
        self.connect_mdns_btn.get_style_context().add_class("suggested-action")
        self.connect_mdns_btn.connect("clicked", lambda *_: self._connect_from_entry(self.mdns_entry, "mdns"))
        grid.attach(self.connect_mdns_btn, 3, 0, 1, 1)
        self._action_widgets.append(self.connect_mdns_btn)

        # Row 1: IP Address:Port
        ip_lbl = Gtk.Label(label="IP Address:")
        ip_lbl.set_xalign(0.0)
        grid.attach(ip_lbl, 0, 1, 1, 1)

        self.ip_entry = Gtk.Entry()
        self.ip_entry.set_hexpand(True)
        self.ip_entry.set_placeholder_text("192.168.0.102:37625 or 192.168.0.165:43047")
        self.ip_entry.get_style_context().add_class("pwc-mono")
        self.ip_entry.connect("activate", lambda *_: self._connect_from_entry(self.ip_entry, "ip"))
        grid.attach(self.ip_entry, 1, 1, 2, 1)

        self.connect_ip_btn = Gtk.Button(label="Connect")
        self.connect_ip_btn.get_style_context().add_class("suggested-action")
        self.connect_ip_btn.connect("clicked", lambda *_: self._connect_from_entry(self.ip_entry, "ip"))
        grid.attach(self.connect_ip_btn, 3, 1, 1, 1)
        self._action_widgets.append(self.connect_ip_btn)

        # Options row
        opts_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.auto_resolve_check = Gtk.CheckButton(
            label="Auto-resolve .local hostnames to IPv4 before adb connect (recommended)"
        )
        self.auto_resolve_check.set_active(True)
        self.auto_resolve_check.connect("toggled", self._on_auto_resolve_toggled)
        opts_row.pack_start(self.auto_resolve_check, False, False, 0)

        self.resolved_label = Gtk.Label(label="")
        self.resolved_label.get_style_context().add_class("pwc-muted")
        self.resolved_label.set_selectable(True)
        self.resolved_label.set_xalign(1.0)
        opts_row.pack_end(self.resolved_label, True, True, 0)
        connect_card.pack_start(opts_row, False, False, 0)

        # First-time Pairing Expander
        self.pair_expander = Gtk.Expander(label="First-Time Pairing (6-digit Wireless Debugging Code)")
        self.pair_expander.set_expanded(False)
        outer.pack_start(self.pair_expander, False, False, 0)

        pair_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        pair_card.get_style_context().add_class("pwc-card")
        pair_card.set_margin_top(6)
        self.pair_expander.add(pair_card)

        pair_tip = Gtk.Label(
            label=(
                "Watch or phone: Settings → (System →) Developer options → Wireless debugging → "
                "Pair device with pairing code. Note: the pairing port is different from the connect port."
            )
        )
        pair_tip.get_style_context().add_class("pwc-muted")
        pair_tip.set_xalign(0.0)
        pair_tip.set_line_wrap(True)
        pair_card.pack_start(pair_tip, False, False, 0)

        pair_grid = Gtk.Grid(column_spacing=8, row_spacing=8)
        pair_card.pack_start(pair_grid, False, False, 0)

        pair_addr_lbl = Gtk.Label(label="Pairing Host:Port:")
        pair_addr_lbl.set_xalign(0.0)
        pair_grid.attach(pair_addr_lbl, 0, 0, 1, 1)

        self.pair_addr_entry = Gtk.Entry()
        self.pair_addr_entry.set_hexpand(True)
        self.pair_addr_entry.set_placeholder_text("192.168.0.165:37123 or Android_1ME5AXEE.local:37123")
        self.pair_addr_entry.get_style_context().add_class("pwc-mono")
        pair_grid.attach(self.pair_addr_entry, 1, 0, 1, 1)

        pair_code_lbl = Gtk.Label(label="Code:")
        pair_code_lbl.set_xalign(0.0)
        pair_grid.attach(pair_code_lbl, 2, 0, 1, 1)

        self.pair_code_entry = Gtk.Entry()
        self.pair_code_entry.set_width_chars(8)
        self.pair_code_entry.set_max_length(8)
        self.pair_code_entry.set_placeholder_text("123456")
        self.pair_code_entry.get_style_context().add_class("pwc-mono")
        self.pair_code_entry.connect("activate", lambda *_: self._pair_watch())
        pair_grid.attach(self.pair_code_entry, 3, 0, 1, 1)

        self.pair_btn = Gtk.Button(label="Pair Device")
        self.pair_btn.get_style_context().add_class("suggested-action")
        self.pair_btn.connect("clicked", lambda *_: self._pair_watch())
        pair_grid.attach(self.pair_btn, 4, 0, 1, 1)
        self._action_widgets.append(self.pair_btn)

        # Notebook for Devices, Discovered, History, Log
        self.notebook = Gtk.Notebook()
        self.notebook.set_vexpand(True)
        outer.pack_start(self.notebook, True, True, 0)

        self.notebook.append_page(self._build_devices_tab(), Gtk.Label(label="Connected Devices"))
        self.notebook.append_page(self._build_discovered_tab(), Gtk.Label(label="Discovered (mDNS)"))
        self.notebook.append_page(self._build_history_tab(), Gtk.Label(label="Recent History"))
        self.notebook.append_page(self._build_log_tab(), Gtk.Label(label="Activity Log"))

    def _build_devices_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        box.set_margin_start(8)
        box.set_margin_end(8)

        # Columns: serial, state, model, transport
        self.devices_store = Gtk.ListStore(str, str, str, str)
        self.devices_view = Gtk.TreeView(model=self.devices_store)
        self.devices_view.set_headers_visible(True)
        self.devices_view.get_style_context().add_class("pwc-mono")
        for idx, title in enumerate(("Serial / Address", "State", "Model", "Transport ID")):
            renderer = Gtk.CellRendererText()
            col = Gtk.TreeViewColumn(title, renderer, text=idx)
            col.set_resizable(True)
            if idx == 0:
                col.set_expand(True)
            self.devices_view.append_column(col)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_shadow_type(Gtk.ShadowType.IN)
        scrolled.add(self.devices_view)
        box.pack_start(scrolled, True, True, 0)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        disc_sel_btn = Gtk.Button(label="Disconnect Selected")
        disc_sel_btn.connect("clicked", lambda *_: self._disconnect_selected())
        btn_row.pack_start(disc_sel_btn, False, False, 0)
        self._action_widgets.append(disc_sel_btn)

        disc_all_btn = Gtk.Button(label="Disconnect All")
        disc_all_btn.connect("clicked", lambda *_: self._disconnect_all())
        btn_row.pack_start(disc_all_btn, False, False, 0)
        self._action_widgets.append(disc_all_btn)

        tcpip_btn = Gtk.Button(label="Switch Selected to :5555")
        tcpip_btn.set_tooltip_text("Run 'adb tcpip 5555' on the selected watch (resets after watch reboot)")
        tcpip_btn.connect("clicked", lambda *_: self._switch_tcpip())
        btn_row.pack_start(tcpip_btn, False, False, 0)
        self._action_widgets.append(tcpip_btn)

        restart_btn = Gtk.Button(label="Restart ADB Server")
        restart_btn.connect("clicked", lambda *_: self._restart_adb())
        btn_row.pack_end(restart_btn, False, False, 0)
        self._action_widgets.append(restart_btn)

        box.pack_start(btn_row, False, False, 0)
        return box

    def _build_discovered_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        box.set_margin_start(8)
        box.set_margin_end(8)

        # Columns: type_label, mdns_endpoint, ip_endpoint, protocol, instance_name
        self.disc_store = Gtk.ListStore(str, str, str, str, str)
        self.disc_view = Gtk.TreeView(model=self.disc_store)
        self.disc_view.set_headers_visible(True)
        self.disc_view.get_style_context().add_class("pwc-mono")
        self.disc_view.connect("row-activated", lambda *_: self._use_discovered(connect_now=False))

        for idx, title in enumerate(("Service", "mDNS Hostname:Port", "IP:Port", "Proto", "Instance")):
            renderer = Gtk.CellRendererText()
            col = Gtk.TreeViewColumn(title, renderer, text=idx)
            col.set_resizable(True)
            if idx in (1, 4):
                col.set_expand(True)
            self.disc_view.append_column(col)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_shadow_type(Gtk.ShadowType.IN)
        scrolled.add(self.disc_view)
        box.pack_start(scrolled, True, True, 0)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        fill_btn = Gtk.Button(label="Fill Fields")
        fill_btn.connect("clicked", lambda *_: self._use_discovered(connect_now=False))
        btn_row.pack_start(fill_btn, False, False, 0)

        fill_conn_btn = Gtk.Button(label="Connect Selected")
        fill_conn_btn.get_style_context().add_class("suggested-action")
        fill_conn_btn.connect("clicked", lambda *_: self._use_discovered(connect_now=True))
        btn_row.pack_start(fill_conn_btn, False, False, 0)
        self._action_widgets.append(fill_conn_btn)

        rescan_btn = Gtk.Button(label="Scan Again")
        rescan_btn.connect("clicked", lambda *_: self._scan_network())
        btn_row.pack_end(rescan_btn, False, False, 0)
        self._action_widgets.append(rescan_btn)

        box.pack_start(btn_row, False, False, 0)
        return box

    def _build_history_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        box.set_margin_start(8)
        box.set_margin_end(8)

        # Columns: device_name, kind, address, resolved_ip, last_used
        self.hist_store = Gtk.ListStore(str, str, str, str, str)
        self.hist_view = Gtk.TreeView(model=self.hist_store)
        self.hist_view.set_headers_visible(True)
        self.hist_view.get_style_context().add_class("pwc-mono")
        self.hist_view.connect("row-activated", lambda *_: self._use_history(connect_now=False))

        for idx, title in enumerate(("Device", "Type", "Address", "Resolved IP", "Last Used")):
            renderer = Gtk.CellRendererText()
            col = Gtk.TreeViewColumn(title, renderer, text=idx)
            col.set_resizable(True)
            if idx == 2:
                col.set_expand(True)
            self.hist_view.append_column(col)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_shadow_type(Gtk.ShadowType.IN)
        scrolled.add(self.hist_view)
        box.pack_start(scrolled, True, True, 0)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        load_btn = Gtk.Button(label="Load into Field")
        load_btn.connect("clicked", lambda *_: self._use_history(connect_now=False))
        btn_row.pack_start(load_btn, False, False, 0)

        conn_btn = Gtk.Button(label="Connect Selected")
        conn_btn.get_style_context().add_class("suggested-action")
        conn_btn.connect("clicked", lambda *_: self._use_history(connect_now=True))
        btn_row.pack_start(conn_btn, False, False, 0)
        self._action_widgets.append(conn_btn)

        del_btn = Gtk.Button(label="Remove")
        del_btn.connect("clicked", lambda *_: self._remove_history_selected())
        btn_row.pack_end(del_btn, False, False, 0)

        box.pack_start(btn_row, False, False, 0)
        return box

    def _build_log_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        box.set_margin_start(8)
        box.set_margin_end(8)

        self.log_buffer = Gtk.TextBuffer()
        self.log_view = Gtk.TextView(buffer=self.log_buffer)
        self.log_view.set_editable(False)
        self.log_view.set_cursor_visible(False)
        self.log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.log_view.set_left_margin(8)
        self.log_view.set_right_margin(8)
        self.log_view.set_top_margin(6)
        self.log_view.set_bottom_margin(6)
        self.log_view.get_style_context().add_class("pwc-log-view")

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_shadow_type(Gtk.ShadowType.IN)
        scrolled.add(self.log_view)
        box.pack_start(scrolled, True, True, 0)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        copy_btn = Gtk.Button(label="Copy Log")
        copy_btn.connect("clicked", lambda *_: self._copy_log())
        btn_row.pack_start(copy_btn, False, False, 0)

        clear_btn = Gtk.Button(label="Clear")
        clear_btn.connect("clicked", lambda *_: self.log_buffer.set_text(""))
        btn_row.pack_end(clear_btn, False, False, 0)
        box.pack_start(btn_row, False, False, 0)
        return box

    def _restore_state(self) -> None:
        self.auto_resolve_check.set_active(self.config.auto_resolve_mdns)
        self._reload_profiles_combo(select_name=self.config.active_profile)
        active = self._get_active_profile()
        if active is not None:
            self._apply_profile_to_fields(active)
        else:
            if self.config.last_mdns:
                self.mdns_entry.set_text(self.config.last_mdns)
            if self.config.last_ip:
                self.ip_entry.set_text(self.config.last_ip)
            if self.config.last_pair_addr:
                self.pair_addr_entry.set_text(self.config.last_pair_addr)
        self._reload_history_store()

    def _reload_profiles_combo(self, select_name: str = "") -> None:
        self._updating_profiles = True
        try:
            self.profile_combo.remove_all()
            selected_idx = -1
            target = select_name.strip().lower()
            for idx, prof in enumerate(self.config.profiles):
                self.profile_combo.append_text(prof.name)
                if prof.name.lower() == target:
                    selected_idx = idx
            if selected_idx == -1 and self.config.profiles:
                selected_idx = 0
            if selected_idx >= 0:
                self.profile_combo.set_active(selected_idx)
                self.config.active_profile = self.config.profiles[selected_idx].name
            self.del_profile_btn.set_sensitive(bool(self.config.profiles))
            self.save_profile_btn.set_sensitive(bool(self.config.profiles))
        finally:
            self._updating_profiles = False

    def _get_active_profile(self) -> DeviceProfile | None:
        name = self.profile_combo.get_active_text()
        if not name:
            return None
        return self.config.get_profile(name)

    def _apply_profile_to_fields(self, prof: DeviceProfile) -> None:
        self.card_title.set_text(f"Connect to {prof.name}")
        self.mdns_entry.set_text(prof.mdns)
        self.ip_entry.set_text(prof.ip)
        self.pair_addr_entry.set_text(prof.pair_addr)
        self.resolved_label.set_text("")

    def _on_profile_changed(self, combo: Gtk.ComboBoxText) -> None:
        if self._updating_profiles:
            return
        name = combo.get_active_text()
        if not name:
            self.card_title.set_text("Connect to Device")
            return
        prof = self.config.get_profile(name)
        if prof is None:
            return
        self.config.active_profile = prof.name
        save_config(self.config)
        self._apply_profile_to_fields(prof)
        self._set_status(f"Loaded profile: {prof.name}", "info")

    def _save_active_profile(self) -> None:
        prof = self._get_active_profile()
        if prof is None:
            self._add_profile_dialog()
            return
        prof.mdns = self.mdns_entry.get_text().strip()
        prof.ip = self.ip_entry.get_text().strip()
        prof.pair_addr = self.pair_addr_entry.get_text().strip()
        save_config(self.config)
        self._set_status(f"Saved current addresses to profile '{prof.name}'.", "ok")

    def _add_profile_dialog(self) -> None:
        dialog = Gtk.Dialog(
            title="Add Device Profile",
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL,
            Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OK,
            Gtk.ResponseType.OK,
        )
        dialog.set_default_response(Gtk.ResponseType.OK)
        dialog.set_default_size(400, 120)

        area = dialog.get_content_area()
        area.set_spacing(8)
        area.set_margin_top(12)
        area.set_margin_bottom(12)
        area.set_margin_start(14)
        area.set_margin_end(14)

        lbl = Gtk.Label(label="Device name (saves current mDNS, IP, and pairing fields):")
        lbl.set_xalign(0.0)
        area.pack_start(lbl, False, False, 0)

        name_entry = Gtk.Entry()
        name_entry.set_placeholder_text("e.g. Google Pixel 10")
        name_entry.set_activates_default(True)
        area.pack_start(name_entry, False, False, 0)

        dialog.show_all()
        response = dialog.run()
        new_name = name_entry.get_text().strip()
        dialog.destroy()

        if response != Gtk.ResponseType.OK:
            return
        if not new_name:
            self._set_status("Device name cannot be empty.", "warn")
            return

        prof = self.config.upsert_profile(
            new_name,
            mdns=self.mdns_entry.get_text().strip(),
            ip=self.ip_entry.get_text().strip(),
            pair_addr=self.pair_addr_entry.get_text().strip(),
        )
        save_config(self.config)
        self._reload_profiles_combo(select_name=prof.name)
        self._apply_profile_to_fields(prof)
        self._set_status(f"Added profile '{prof.name}'.", "ok")

    def _delete_active_profile(self) -> None:
        prof = self._get_active_profile()
        if prof is None:
            return
        removed_name = prof.name
        self.config.remove_profile(removed_name)
        save_config(self.config)
        self._reload_profiles_combo(select_name=self.config.active_profile)
        nxt = self._get_active_profile()
        if nxt is not None:
            self._apply_profile_to_fields(nxt)
        else:
            self.card_title.set_text("Connect to Device")
        self._set_status(f"Removed profile '{removed_name}'.", "info")

    def _check_environment(self) -> None:
        adb_path = find_adb()
        avahi_ok = bool(find_avahi_tool("avahi-browse"))
        parts: list[str] = []
        parts.append(f"ADB: {'OK' if adb_path else 'Missing'}")
        parts.append(f"Avahi: {'OK' if avahi_ok else 'Missing'}")
        self.env_label.set_text("  •  ".join(parts))

        if adb_path:
            self._append_log(f"Using adb: {adb_path}")
        else:
            self._set_status(
                "ADB not found. Install it with: sudo apt install adb  (or add Android/Sdk/platform-tools to PATH).",
                "warn",
            )
            self._append_log("WARNING: 'adb' not found in PATH or ~/Android/Sdk/platform-tools.")

        if not avahi_ok:
            self._append_log("NOTE: 'avahi-browse' not found. Install with: sudo apt install avahi-utils libnss-mdns")

    def _set_status(self, message: str, level: str = "info") -> None:
        ctx = self.status_box.get_style_context()
        for cls in ("pwc-badge-info", "pwc-badge-ok", "pwc-badge-warn", "pwc-badge-error"):
            ctx.remove_class(cls)
        ctx.add_class(f"pwc-badge-{level}")
        self.status_label.set_text(message)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for widget in self._action_widgets:
            widget.set_sensitive(not busy)
        if busy:
            self.spinner.start()
        else:
            self.spinner.stop()

    def _append_log(self, text: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        end_iter = self.log_buffer.get_end_iter()
        lines = [line for line in text.splitlines() if line.strip() != ""]
        if not lines:
            return
        chunk = "\n".join(f"[{ts}] {line}" for line in lines) + "\n"
        self.log_buffer.insert(end_iter, chunk)
        mark = self.log_buffer.create_mark(None, self.log_buffer.get_end_iter(), False)
        self.log_view.scroll_to_mark(mark, 0.0, False, 0.0, 1.0)

    def _run_async(self, work: Callable[[], object], on_done: Callable[[object], None]) -> None:
        if self._busy:
            return
        self._set_busy(True)

        def runner() -> None:
            try:
                result = work()
            except Exception as exc:  # pragma: no cover - defensive UI guard
                result = exc

            def finish() -> bool:
                self._set_busy(False)
                if isinstance(result, Exception):
                    self._set_status(f"Error: {result}", "error")
                    self._append_log(f"ERROR: {result}")
                else:
                    on_done(result)
                return False

            GLib.idle_add(finish)

        threading.Thread(target=runner, daemon=True).start()

    def _on_auto_resolve_toggled(self, btn: Gtk.CheckButton) -> None:
        self.config.auto_resolve_mdns = btn.get_active()
        save_config(self.config)

    def _reload_history_store(self) -> None:
        self.hist_store.clear()
        for item in self.config.history:
            ts_str = datetime.fromtimestamp(item.last_used).strftime("%Y-%m-%d %H:%M") if item.last_used else "—"
            self.hist_store.append([item.device_name or "—", item.kind.upper(), item.address, item.resolved_ip or "—", ts_str])

    def _resolve_mdns_field(self) -> None:
        raw = self.mdns_entry.get_text().strip()
        try:
            endpoint = parse_endpoint(raw, require_port=False, append_local_if_bare=True)
        except ValueError as exc:
            self._set_status(str(exc), "warn")
            return

        if endpoint.is_ip:
            self._set_status(f"'{endpoint.host}' is already an IP address.", "info")
            return

        self._set_status(f"Resolving {endpoint.host}...", "info")
        self._run_async(
            lambda: resolve_mdns(endpoint.host),
            lambda res: self._on_resolve_done(endpoint, res),
        )

    def _on_resolve_done(self, endpoint, res: object) -> None:
        ip, logs = res
        for line in logs:
            self._append_log(line)
        if ip:
            self.resolved_label.set_text(f"Resolved: {endpoint.host} → {ip}")
            formatted_ip = endpoint.format(override_host=ip)
            self.ip_entry.set_text(formatted_ip)
            self._set_status(f"Resolved {endpoint.host} → {ip} (filled IP field).", "ok")
        else:
            self.resolved_label.set_text("")
            self._set_status(
                f"Could not resolve {endpoint.host}. Ensure Avahi is running and watch is awake on the same Wi-Fi.",
                "error",
            )

    def _connect_from_entry(self, entry: Gtk.Entry, kind: str) -> None:
        raw = entry.get_text().strip()
        try:
            endpoint = parse_endpoint(
                raw,
                require_port=True,
                append_local_if_bare=(kind == "mdns"),
            )
        except ValueError as exc:
            self._set_status(str(exc), "warn")
            return

        entry.set_text(endpoint.format())
        auto_resolve = self.auto_resolve_check.get_active()
        self._set_status(f"Connecting to {endpoint.format()}...", "info")

        def done(result: object) -> None:
            assert isinstance(result, ActionResult)
            for line in result.logs:
                self._append_log(line)
            if result.hint:
                self._append_log(f"TIP: {result.hint}")

            if result.resolved_ip and not endpoint.is_ip:
                self.resolved_label.set_text(f"Resolved: {endpoint.host} → {result.resolved_ip}")
                self.ip_entry.set_text(endpoint.format(override_host=result.resolved_ip))

            if result.ok:
                active = self._get_active_profile()
                self.config.record(
                    endpoint.format(),
                    kind,
                    resolved_ip=result.resolved_ip,
                    device_name=active.name if active else "",
                )
                save_config(self.config)
                self._reload_history_store()
                self._set_status(result.message, "ok")
                self._refresh_devices(silent=True)
            else:
                msg = result.message
                if result.hint:
                    msg = f"{msg}  —  {result.hint}"
                self._set_status(msg, "error")
                self.notebook.set_current_page(3)

        self._run_async(
            lambda: connect_target(endpoint, auto_resolve_mdns=auto_resolve),
            done,
        )

    def _pair_watch(self) -> None:
        raw_addr = self.pair_addr_entry.get_text().strip()
        raw_code = self.pair_code_entry.get_text().strip()
        try:
            endpoint = parse_endpoint(raw_addr, require_port=True, append_local_if_bare=True)
            code = normalize_pairing_code(raw_code)
        except ValueError as exc:
            self._set_status(str(exc), "warn")
            return

        self.pair_addr_entry.set_text(endpoint.format())
        self.pair_code_entry.set_text(code)
        auto_resolve = self.auto_resolve_check.get_active()
        self._set_status(f"Pairing with {endpoint.format()}...", "info")

        def done(result: object) -> None:
            assert isinstance(result, ActionResult)
            for line in result.logs:
                self._append_log(line)
            if result.hint:
                self._append_log(f"TIP: {result.hint}")

            if result.ok:
                self.config.last_pair_addr = endpoint.format()
                active = self._get_active_profile()
                if active is not None:
                    active.pair_addr = endpoint.format()
                save_config(self.config)
                self.pair_code_entry.set_text("")
                self._set_status(result.message, "ok")
            else:
                msg = result.message
                if result.hint:
                    msg = f"{msg}  —  {result.hint}"
                self._set_status(msg, "error")
                self.notebook.set_current_page(3)

        self._run_async(
            lambda: pair_target(endpoint, code, auto_resolve_mdns=auto_resolve),
            done,
        )

    def _scan_network(self) -> None:
        self._set_status("Scanning local network for wireless ADB services (mDNS)...", "info")

        def done(payload: object) -> None:
            services, logs, hint = payload
            self._discovered = services
            for line in logs:
                self._append_log(line)
            if hint:
                self._append_log(f"TIP: {hint}")

            self.disc_store.clear()
            for svc in services:
                svc_label = "Pairing" if svc.is_pairing else "Connect"
                self.disc_store.append(
                    [
                        svc_label,
                        svc.mdns_endpoint or "—",
                        svc.ip_endpoint or "—",
                        svc.protocol,
                        svc.instance_name,
                    ]
                )
            self.notebook.set_current_page(1)
            if services:
                self._set_status(
                    f"Discovered {len(services)} mDNS wireless debugging service(s). Select one to fill or connect.",
                    "ok",
                )
            else:
                msg = "No wireless debugging services discovered on the local network."
                if hint:
                    msg = f"{msg}  —  {hint}"
                self._set_status(msg, "warn")

        self._run_async(discover_services, done)

    def _refresh_devices(self, silent: bool = False) -> None:
        if not silent:
            self._set_status("Refreshing connected ADB devices...", "info")

        def done(payload: object) -> None:
            devices, logs, hint = payload
            self._devices = devices
            if not silent:
                for line in logs:
                    self._append_log(line)
            self.devices_store.clear()
            for dev in devices:
                self.devices_store.append([dev.serial, dev.state, dev.model or "—", dev.transport_id or "—"])
            if not silent:
                if devices:
                    self._set_status(f"{len(devices)} ADB device(s) listed.", "ok")
                elif hint:
                    self._set_status(hint, "warn")
                else:
                    self._set_status("No ADB devices connected.", "info")

        self._run_async(list_devices, done)

    def _get_selected_device_serial(self) -> str | None:
        sel = self.devices_view.get_selection()
        model, tree_iter = sel.get_selected()
        if tree_iter is None:
            return None
        return str(model[tree_iter][0])

    def _disconnect_selected(self) -> None:
        serial = self._get_selected_device_serial()
        if not serial:
            self._set_status("Select a connected device first.", "warn")
            return
        self._run_async(
            lambda: disconnect_target(serial),
            lambda res: self._on_simple_action(res, refresh=True),
        )

    def _disconnect_all(self) -> None:
        self._run_async(
            lambda: disconnect_target(None),
            lambda res: self._on_simple_action(res, refresh=True),
        )

    def _restart_adb(self) -> None:
        self._set_status("Restarting ADB server...", "info")
        self._run_async(
            restart_server,
            lambda res: self._on_simple_action(res, refresh=True),
        )

    def _switch_tcpip(self) -> None:
        serial = self._get_selected_device_serial()
        if not serial:
            self._set_status("Select a connected device first.", "warn")
            return
        self._set_status(f"Switching {serial} to TCP/IP port 5555...", "info")
        self._run_async(
            lambda: enable_tcpip_5555(serial),
            lambda res: self._on_simple_action(res, refresh=True),
        )

    def _on_simple_action(self, result: object, refresh: bool = False) -> None:
        assert isinstance(result, ActionResult)
        for line in result.logs:
            self._append_log(line)
        if result.hint:
            self._append_log(f"TIP: {result.hint}")
        self._set_status(result.message, "ok" if result.ok else "error")
        if refresh:
            self._refresh_devices(silent=True)

    def _use_discovered(self, connect_now: bool) -> None:
        sel = self.disc_view.get_selection()
        model, tree_iter = sel.get_selected()
        if tree_iter is None:
            self._set_status("Select a discovered service first.", "warn")
            return
        path = model.get_path(tree_iter)
        idx = path.get_indices()[0]
        svc = self._discovered[idx]

        if svc.is_pairing:
            target = svc.mdns_endpoint or svc.ip_endpoint
            self.pair_addr_entry.set_text(target)
            self.pair_expander.set_expanded(True)
            self.pair_code_entry.grab_focus()
            self._set_status(f"Filled pairing address: {target}. Enter the 6-digit code and click Pair Device.", "info")
            return

        if svc.mdns_endpoint:
            self.mdns_entry.set_text(svc.mdns_endpoint)
        if svc.ip_endpoint:
            self.ip_entry.set_text(svc.ip_endpoint)
        if svc.hostname and svc.address:
            self.resolved_label.set_text(f"Resolved: {svc.hostname} → {svc.address}")

        if connect_now:
            if svc.ip_endpoint:
                self._connect_from_entry(self.ip_entry, "ip")
            elif svc.mdns_endpoint:
                self._connect_from_entry(self.mdns_entry, "mdns")
        else:
            self._set_status(f"Filled endpoints for {svc.instance_name}.", "info")

    def _use_history(self, connect_now: bool) -> None:
        sel = self.hist_view.get_selection()
        model, tree_iter = sel.get_selected()
        if tree_iter is None:
            self._set_status("Select a history entry first.", "warn")
            return
        kind = str(model[tree_iter][1]).lower()
        address = str(model[tree_iter][2])
        target_entry = self.mdns_entry if kind == "mdns" else self.ip_entry
        target_entry.set_text(address)
        if connect_now:
            self._connect_from_entry(target_entry, kind)
        else:
            self._set_status(f"Loaded {address}.", "info")

    def _remove_history_selected(self) -> None:
        sel = self.hist_view.get_selection()
        model, tree_iter = sel.get_selected()
        if tree_iter is None:
            return
        address = str(model[tree_iter][2])
        self.config.remove_history(address)
        save_config(self.config)
        self._reload_history_store()

    def _copy_log(self) -> None:
        start, end = self.log_buffer.get_bounds()
        text = self.log_buffer.get_text(start, end, True)
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(text, -1)
        self._set_status("Copied activity log to clipboard.", "info")


class PixelWatchConnectApp(Gtk.Application):
    """GTK Application wrapper."""

    def __init__(self) -> None:
        super().__init__(application_id="org.linuxmint.pixelwatchconnect")

    def do_activate(self) -> None:  # pragma: no cover - GUI lifecycle
        win = self.props.active_window
        if win is None:
            win = PixelWatchConnectWindow(self)
        win.show_all()
        win.present()


def run_gui() -> int:
    app = PixelWatchConnectApp()
    return app.run(None)
