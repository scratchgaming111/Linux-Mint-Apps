"""GTK 3 desktop interface for Pixel 10 Wireless Pair."""

from __future__ import annotations

from datetime import datetime
import threading
from typing import Callable

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk  # noqa: E402

from . import __app_name__, __pkg_name__, __version__
from .adb_client import (
    ActionResult,
    AdbDevice,
    DiscoveredService,
    QrMdnsWatcher,
    connect_pixel10,
    disconnect_device,
    discover_services,
    find_adb,
    find_avahi_tool,
    is_avahi_daemon_active,
    list_devices,
    pair_and_verify,
    restart_adb_server,
)
from .config import AppConfig, DEFAULT_PIXEL10_HOSTNAME, load_config, save_config
from .device_filter import evaluate_mdns_service, is_pixel10_model_name
from .parser import normalize_pairing_code, parse_endpoint, split_pasted_adb_pair
from .qr_pairing import QrPairingSession, generate_pairing_session, render_qr_png_bytes


APP_CSS = b"""
.p10-card {
    background-color: alpha(@theme_fg_color, 0.04);
    border: 1px solid @borders;
    border-radius: 12px;
    padding: 14px 16px;
}

.p10-qr-frame {
    background-color: #ffffff;
    border: 1px solid rgba(0, 0, 0, 0.14);
    border-radius: 14px;
    padding: 12px;
}

.p10-section-title {
    font-weight: 700;
    font-size: 13.5px;
}

.p10-muted {
    opacity: 0.72;
    font-size: 11.5px;
}

.p10-mono {
    font-family: monospace;
    font-size: 12px;
}

.p10-code-entry {
    font-family: monospace;
    font-size: 20px;
    font-weight: 700;
    letter-spacing: 4px;
    min-height: 44px;
}

.p10-badge {
    border-radius: 8px;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
}

.p10-pill {
    border-radius: 999px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}

.p10-badge-info {
    background-color: rgba(96, 165, 250, 0.16);
    border: 1px solid rgba(96, 165, 250, 0.38);
    color: #60a5fa;
}

.p10-badge-ok {
    background-color: rgba(74, 222, 128, 0.16);
    border: 1px solid rgba(74, 222, 128, 0.40);
    color: #4ade80;
}

.p10-badge-warn {
    background-color: rgba(251, 191, 36, 0.16);
    border: 1px solid rgba(251, 191, 36, 0.40);
    color: #fbbf24;
}

.p10-badge-error {
    background-color: rgba(251, 113, 133, 0.16);
    border: 1px solid rgba(251, 113, 133, 0.40);
    color: #fb7185;
}

.p10-log-view,
.p10-log-view text {
    background-color: alpha(@theme_base_color, 0.92);
    color: @theme_fg_color;
    font-family: monospace;
    font-size: 11.5px;
}

.p10-svc-row {
    border-radius: 8px;
    padding: 6px 8px;
}

.p10-svc-blocked {
    opacity: 0.65;
}
"""


def _png_bytes_to_pixbuf(png_bytes: bytes, target_size: int = 248) -> GdkPixbuf.Pixbuf:
    loader = GdkPixbuf.PixbufLoader.new_with_type("png")
    loader.write(png_bytes)
    loader.close()
    pixbuf = loader.get_pixbuf()
    if pixbuf is None:
        raise RuntimeError("Failed to decode QR code PNG image.")
    if pixbuf.get_width() != target_size or pixbuf.get_height() != target_size:
        pixbuf = pixbuf.scale_simple(target_size, target_size, GdkPixbuf.InterpType.NEAREST)
    return pixbuf


class Pixel10WirelessPairWindow(Gtk.ApplicationWindow):
    """Main GTK 3 window."""

    def __init__(self, application: Gtk.Application) -> None:
        super().__init__(application=application, title=__app_name__)
        self.set_default_size(760, 720)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_name(__pkg_name__)

        self.config: AppConfig = load_config()
        self._busy = False
        self._qr_session: QrPairingSession | None = None
        self._qr_watcher: QrMdnsWatcher | None = None
        self._qr_listening = False
        self._action_widgets: list[Gtk.Widget] = []
        self._discovered_services: list[DiscoveredService] = []
        self._devices: list[AdbDevice] = []
        self._updating_pair_addr = False

        self._apply_css()
        self._build_header()
        self._build_ui()

        self.connect("destroy", self._on_destroy)

        self._check_environment()
        self._refresh_devices(silent=True)
        self._start_new_qr_session()
        self._scan_pairing_services(silent=True)

    def _apply_css(self) -> None:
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
        header.set_subtitle("Wireless debugging • Google Pixel 10 only")

        pill = Gtk.Label(label="PIXEL 10 ONLY")
        pill.get_style_context().add_class("p10-pill")
        pill.get_style_context().add_class("p10-badge-info")
        header.pack_start(pill)

        settings_btn = Gtk.Button.new_from_icon_name("emblem-system-symbolic", Gtk.IconSize.BUTTON)
        settings_btn.set_tooltip_text("Pixel 10 Filter & Connection Settings")
        settings_btn.connect("clicked", self._on_open_settings)
        header.pack_end(settings_btn)

        self.set_titlebar(header)

    def _build_ui(self) -> None:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        outer.set_margin_top(14)
        outer.set_margin_bottom(14)
        outer.set_margin_start(16)
        outer.set_margin_end(16)
        self.add(outer)

        # Status banner
        self.status_label = Gtk.Label(label="Ready — scan the QR code or use a 6-digit code with your Google Pixel 10.")
        self.status_label.set_xalign(0.0)
        self.status_label.set_line_wrap(True)
        self.status_label.set_selectable(True)
        self.status_label.get_style_context().add_class("p10-badge")
        self.status_label.get_style_context().add_class("p10-badge-info")
        outer.pack_start(self.status_label, False, False, 0)

        # Environment warning bar (hidden when healthy)
        self.env_label = Gtk.Label()
        self.env_label.set_xalign(0.0)
        self.env_label.set_line_wrap(True)
        self.env_label.get_style_context().add_class("p10-badge")
        self.env_label.get_style_context().add_class("p10-badge-warn")
        self.env_label.set_no_show_all(True)
        outer.pack_start(self.env_label, False, False, 0)

        # Main pairing tabs
        self.notebook = Gtk.Notebook()
        self.notebook.set_vexpand(True)
        outer.pack_start(self.notebook, True, True, 0)

        self.notebook.append_page(
            self._build_qr_tab(),
            self._tab_label("camera-photo-symbolic", "Pair with QR Code"),
        )
        self.notebook.append_page(
            self._build_code_tab(),
            self._tab_label("dialog-password-symbolic", "Pair with 6-Digit Code"),
        )

        # Bottom connected devices panel
        outer.pack_start(self._build_devices_card(), False, False, 0)

        # Collapsible activity log
        outer.pack_start(self._build_log_expander(), False, False, 0)

    def _tab_label(self, icon_name: str, text: str) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        icon = Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.MENU)
        lbl = Gtk.Label(label=text)
        box.pack_start(icon, False, False, 0)
        box.pack_start(lbl, False, False, 0)
        box.show_all()
        return box

    def _build_qr_tab(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=22)
        page.set_margin_top(16)
        page.set_margin_bottom(16)
        page.set_margin_start(16)
        page.set_margin_end(16)
        page.set_valign(Gtk.Align.CENTER)

        # Left: high-contrast QR code card
        qr_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        qr_col.set_halign(Gtk.Align.CENTER)

        qr_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        qr_frame.get_style_context().add_class("p10-qr-frame")
        self.qr_image = Gtk.Image()
        self.qr_image.set_size_request(248, 248)
        qr_frame.pack_start(self.qr_image, False, False, 0)
        qr_col.pack_start(qr_frame, False, False, 0)

        listen_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        listen_row.set_halign(Gtk.Align.CENTER)
        self.qr_spinner = Gtk.Spinner()
        self.qr_state_label = Gtk.Label(label="Waiting for Google Pixel 10…")
        self.qr_state_label.get_style_context().add_class("p10-muted")
        listen_row.pack_start(self.qr_spinner, False, False, 0)
        listen_row.pack_start(self.qr_state_label, False, False, 0)
        qr_col.pack_start(listen_row, False, False, 0)

        page.pack_start(qr_col, False, False, 0)

        # Right: instructions & actions
        info_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        info_col.set_valign(Gtk.Align.CENTER)
        info_col.set_hexpand(True)

        title = Gtk.Label(label="Scan with your Google Pixel 10")
        title.set_xalign(0.0)
        title.get_style_context().add_class("p10-section-title")
        info_col.pack_start(title, False, False, 0)

        steps = Gtk.Label()
        steps.set_xalign(0.0)
        steps.set_line_wrap(True)
        steps.set_markup(
            "1. Connect this PC and your <b>Google Pixel 10</b> to the same Wi-Fi.\n"
            "2. On your phone open <b>Settings → Developer options → Wireless debugging</b>.\n"
            "3. Tap <b>Pair device with QR code</b>.\n"
            "4. Point the scanner at the QR code on the left."
        )
        info_col.pack_start(steps, False, False, 0)

        guard_note = Gtk.Label()
        guard_note.set_xalign(0.0)
        guard_note.set_line_wrap(True)
        guard_note.get_style_context().add_class("p10-muted")
        guard_note.set_text(
            "Only Google Pixel 10 is allowed to pair. Pixel Watch 5 and other devices "
            "are automatically blocked and rejected."
        )
        info_col.pack_start(guard_note, False, False, 0)

        self.qr_session_label = Gtk.Label()
        self.qr_session_label.set_xalign(0.0)
        self.qr_session_label.set_selectable(True)
        self.qr_session_label.get_style_context().add_class("p10-mono")
        self.qr_session_label.get_style_context().add_class("p10-muted")
        info_col.pack_start(self.qr_session_label, False, False, 0)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_qr_regen = Gtk.Button(label="New QR Code")
        self.btn_qr_regen.get_style_context().add_class("suggested-action")
        self.btn_qr_regen.connect("clicked", lambda *_: self._start_new_qr_session())
        self._action_widgets.append(self.btn_qr_regen)
        btn_row.pack_start(self.btn_qr_regen, False, False, 0)

        self.btn_qr_toggle = Gtk.Button(label="Stop Listening")
        self.btn_qr_toggle.connect("clicked", self._on_toggle_qr_listening)
        btn_row.pack_start(self.btn_qr_toggle, False, False, 0)

        btn_copy_qr = Gtk.Button(label="Copy Payload")
        btn_copy_qr.set_tooltip_text("Copy raw WIFI:T:ADB;... QR payload")
        btn_copy_qr.connect("clicked", self._on_copy_qr_payload)
        btn_row.pack_start(btn_copy_qr, False, False, 0)

        info_col.pack_start(btn_row, False, False, 4)

        page.pack_start(info_col, True, True, 0)
        return page

    def _build_code_tab(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_top(14)
        page.set_margin_bottom(14)
        page.set_margin_start(16)
        page.set_margin_end(16)

        steps = Gtk.Label()
        steps.set_xalign(0.0)
        steps.set_line_wrap(True)
        steps.set_markup(
            "On your <b>Google Pixel 10</b> open <b>Settings → Developer options → Wireless debugging → "
            "Pair device with pairing code</b>, then enter the IP:port and 6-digit code below."
        )
        page.pack_start(steps, False, False, 0)

        # Form card
        form_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        form_card.get_style_context().add_class("p10-card")

        grid = Gtk.Grid(column_spacing=12, row_spacing=10)

        addr_lbl = Gtk.Label(label="Pairing IP:Port or mDNS:")
        addr_lbl.set_xalign(0.0)
        self.pair_addr_entry = Gtk.Entry()
        self.pair_addr_entry.set_placeholder_text("e.g. 192.168.0.102:37123  or paste 'adb pair ...'")
        self.pair_addr_entry.set_hexpand(True)
        self.pair_addr_entry.get_style_context().add_class("p10-mono")
        self.pair_addr_entry.connect("changed", self._on_pair_addr_changed)
        self.pair_addr_entry.connect("activate", lambda *_: self.pair_code_entry.grab_focus())
        grid.attach(addr_lbl, 0, 0, 1, 1)
        grid.attach(self.pair_addr_entry, 1, 0, 1, 1)

        code_lbl = Gtk.Label(label="6-Digit Pairing Code:")
        code_lbl.set_xalign(0.0)
        self.pair_code_entry = Gtk.Entry()
        self.pair_code_entry.set_placeholder_text("000000")
        self.pair_code_entry.set_max_length(8)
        self.pair_code_entry.set_alignment(0.5)
        self.pair_code_entry.get_style_context().add_class("p10-code-entry")
        self.pair_code_entry.connect("activate", self._on_pair_with_code)
        grid.attach(code_lbl, 0, 1, 1, 1)
        grid.attach(self.pair_code_entry, 1, 1, 1, 1)

        form_card.pack_start(grid, False, False, 0)

        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.chk_auto_connect = Gtk.CheckButton(label="Auto-connect & verify Google Pixel 10 after pairing")
        self.chk_auto_connect.set_active(self.config.auto_connect_after_pair)
        self.chk_auto_connect.connect("toggled", self._on_auto_connect_toggled)
        action_row.pack_start(self.chk_auto_connect, True, True, 0)

        self.btn_pair_code = Gtk.Button(label="Pair Pixel 10")
        self.btn_pair_code.get_style_context().add_class("suggested-action")
        self.btn_pair_code.connect("clicked", self._on_pair_with_code)
        self._action_widgets.append(self.btn_pair_code)
        action_row.pack_end(self.btn_pair_code, False, False, 0)

        form_card.pack_start(action_row, False, False, 2)
        page.pack_start(form_card, False, False, 0)

        # Discovered pairing endpoints card
        disc_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        disc_card.get_style_context().add_class("p10-card")

        disc_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        disc_title = Gtk.Label(label="Nearby Wireless Debugging Devices")
        disc_title.set_xalign(0.0)
        disc_title.get_style_context().add_class("p10-section-title")
        disc_hdr.pack_start(disc_title, True, True, 0)

        self.btn_scan = Gtk.Button(label="Scan Network")
        self.btn_scan.connect("clicked", lambda *_: self._scan_pairing_services(silent=False))
        self._action_widgets.append(self.btn_scan)
        disc_hdr.pack_end(self.btn_scan, False, False, 0)
        disc_card.pack_start(disc_hdr, False, False, 0)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_min_content_height(110)
        self.services_box = Gtk.ListBox()
        self.services_box.set_selection_mode(Gtk.SelectionMode.NONE)
        scrolled.add(self.services_box)
        disc_card.pack_start(scrolled, True, True, 0)

        page.pack_start(disc_card, True, True, 0)
        return page

    def _build_devices_card(self) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.get_style_context().add_class("p10-card")

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = Gtk.Label(label="Connected Devices")
        title.set_xalign(0.0)
        title.get_style_context().add_class("p10-section-title")
        hdr.pack_start(title, True, True, 0)

        self.btn_connect = Gtk.Button(label="Connect Pixel 10")
        self.btn_connect.connect("clicked", self._on_connect_pixel10)
        self._action_widgets.append(self.btn_connect)
        hdr.pack_start(self.btn_connect, False, False, 0)

        self.btn_refresh = Gtk.Button(label="Refresh")
        self.btn_refresh.connect("clicked", lambda *_: self._refresh_devices(silent=False))
        self._action_widgets.append(self.btn_refresh)
        hdr.pack_start(self.btn_refresh, False, False, 0)

        self.btn_disconnect = Gtk.Button(label="Disconnect")
        self.btn_disconnect.connect("clicked", self._on_disconnect_all)
        self._action_widgets.append(self.btn_disconnect)
        hdr.pack_start(self.btn_disconnect, False, False, 0)

        self.btn_restart = Gtk.Button(label="Restart ADB")
        self.btn_restart.connect("clicked", self._on_restart_adb)
        self._action_widgets.append(self.btn_restart)
        hdr.pack_start(self.btn_restart, False, False, 0)

        card.pack_start(hdr, False, False, 0)

        self.devices_label = Gtk.Label(label="No wireless ADB devices connected.")
        self.devices_label.set_xalign(0.0)
        self.devices_label.set_line_wrap(True)
        self.devices_label.set_selectable(True)
        self.devices_label.get_style_context().add_class("p10-mono")
        card.pack_start(self.devices_label, False, False, 0)

        return card

    def _build_log_expander(self) -> Gtk.Widget:
        expander = Gtk.Expander(label="Activity Log")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(6)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_min_content_height(110)
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)

        self.log_buffer = Gtk.TextBuffer()
        log_view = Gtk.TextView(buffer=self.log_buffer)
        log_view.set_editable(False)
        log_view.set_monospace(True)
        log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        log_view.get_style_context().add_class("p10-log-view")
        scrolled.add(log_view)
        box.pack_start(scrolled, True, True, 0)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        clear_btn = Gtk.Button(label="Clear Log")
        clear_btn.connect("clicked", lambda *_: self.log_buffer.set_text(""))
        copy_btn = Gtk.Button(label="Copy Log")
        copy_btn.connect("clicked", self._on_copy_log)
        btn_row.pack_end(clear_btn, False, False, 0)
        btn_row.pack_end(copy_btn, False, False, 0)
        box.pack_start(btn_row, False, False, 0)

        expander.add(box)
        return expander

    def _set_status(self, message: str, level: str = "info") -> None:
        self.status_label.set_text(message)
        ctx = self.status_label.get_style_context()
        for cls in ("p10-badge-info", "p10-badge-ok", "p10-badge-warn", "p10-badge-error"):
            ctx.remove_class(cls)
        ctx.add_class(f"p10-badge-{level}")

    def _append_log(self, lines: list[str] | str) -> None:
        items = [lines] if isinstance(lines, str) else lines
        stamp = datetime.now().strftime("%H:%M:%S")
        text = "".join(f"[{stamp}] {line}\n" for line in items if line.strip())
        if not text:
            return
        end_iter = self.log_buffer.get_end_iter()
        self.log_buffer.insert(end_iter, text)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for w in self._action_widgets:
            w.set_sensitive(not busy)

    def _run_async(self, worker: Callable[[], object], on_done: Callable[[object], None]) -> None:
        def _target() -> None:
            result = worker()
            GLib.idle_add(on_done, result)

        threading.Thread(target=_target, daemon=True).start()

    def _check_environment(self) -> None:
        issues: list[str] = []
        if not find_adb():
            issues.append("ADB not found (install: sudo apt install adb)")
        if not find_avahi_tool("avahi-browse"):
            issues.append("avahi-browse not found (install: sudo apt install avahi-utils)")
        elif not is_avahi_daemon_active():
            issues.append("avahi-daemon is not running (run: sudo systemctl start avahi-daemon)")
        if issues:
            self.env_label.set_text("Environment warning: " + " • ".join(issues))
            self.env_label.show()
        else:
            self.env_label.hide()

    # ------------------------------------------------------------------ QR Pairing

    def _stop_qr_watcher(self) -> None:
        if self._qr_watcher is not None:
            self._qr_watcher.stop()
            self._qr_watcher = None
        self._qr_listening = False
        self.qr_spinner.stop()
        self.btn_qr_toggle.set_label("Start Listening")

    def _start_new_qr_session(self) -> None:
        self._stop_qr_watcher()
        session = generate_pairing_session()
        self._qr_session = session

        try:
            png_bytes = render_qr_png_bytes(session.payload, box_size=8, border=3)
            pixbuf = _png_bytes_to_pixbuf(png_bytes, target_size=248)
            self.qr_image.set_from_pixbuf(pixbuf)
        except Exception as exc:
            self._set_status(f"Failed to render QR code: {exc}", "error")
            self._append_log(f"QR render error: {exc}")
            return

        self.qr_session_label.set_text(
            f"Session: {session.service_name}  •  Filter: Google Pixel 10"
            + (f" ({self.config.expected_hostname})" if self.config.expected_hostname else "")
        )
        self._append_log(f"Generated new QR pairing session: {session.service_name}")
        self._start_qr_listener()

    def _start_qr_listener(self) -> None:
        if self._qr_session is None:
            return
        self._stop_qr_watcher()
        session = self._qr_session
        self._qr_listening = True
        self.qr_spinner.start()
        self.btn_qr_toggle.set_label("Stop Listening")
        self.qr_state_label.set_text("Listening for Pixel 10 QR scan…")

        watcher = QrMdnsWatcher(
            service_name=session.service_name,
            on_match=lambda svc: GLib.idle_add(self._on_qr_mdns_match, session, svc),
            on_error=lambda err: GLib.idle_add(self._on_qr_mdns_error, err),
        )
        self._qr_watcher = watcher
        watcher.start()

    def _on_toggle_qr_listening(self, *_: object) -> None:
        if self._qr_listening:
            self._stop_qr_watcher()
            self.qr_state_label.set_text("Paused.")
            self._set_status("QR listener paused. Click 'Start Listening' or 'New QR Code'.", "info")
        else:
            self._start_qr_listener()
            self._set_status("Listening for Google Pixel 10 to scan the QR code…", "info")

    def _on_copy_qr_payload(self, *_: object) -> None:
        if self._qr_session is None:
            return
        clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clip.set_text(self._qr_session.payload, -1)
        self._set_status("Copied QR pairing payload to clipboard.", "info")

    def _on_qr_mdns_error(self, err: str) -> None:
        self._stop_qr_watcher()
        self.qr_state_label.set_text("Listener error.")
        self._append_log(f"mDNS watcher error: {err}")
        self._set_status(f"QR listener stopped: {err}", "error")

    def _on_qr_mdns_match(self, session: QrPairingSession, svc: DiscoveredService) -> None:
        if self._qr_session is None or session.service_name != self._qr_session.service_name:
            return
        self._stop_qr_watcher()
        target_host = svc.address or svc.hostname
        self.qr_state_label.set_text(f"QR scanned by {svc.hostname or target_host}, verifying…")
        self._set_status(f"QR scanned by {svc.hostname or target_host}:{svc.port}. Verifying Google Pixel 10…", "info")
        self._append_log(
            f"QR mDNS match: name={svc.instance_name} host={svc.hostname} ip={svc.address} port={svc.port} txt={svc.txt}"
        )
        self._set_busy(True)

        def _work() -> ActionResult:
            return pair_and_verify(
                target_host=target_host,
                port=svc.port,
                pairing_code=session.password,
                cfg=self.config,
                is_qr_password=True,
                hostname=svc.hostname,
                txt=svc.txt,
            )

        self._run_async(_work, self._on_pair_result)

    # ------------------------------------------------------------------ 6-Digit Code Pairing

    def _on_pair_addr_changed(self, entry: Gtk.Entry) -> None:
        if self._updating_pair_addr:
            return
        text = entry.get_text()
        if "adb" not in text.lower() or "pair" not in text.lower():
            return
        addr, code = split_pasted_adb_pair(text)
        if addr != text:
            self._updating_pair_addr = True
            entry.set_text(addr)
            self._updating_pair_addr = False
            if code:
                self.pair_code_entry.set_text(code)
                self._set_status("Split pasted 'adb pair' command into address and 6-digit code.", "info")

    def _on_auto_connect_toggled(self, btn: Gtk.CheckButton) -> None:
        self.config.auto_connect_after_pair = btn.get_active()
        save_config(self.config)

    def _on_pair_with_code(self, *_: object) -> None:
        if self._busy:
            return
        raw_addr = self.pair_addr_entry.get_text()
        raw_code = self.pair_code_entry.get_text()

        try:
            endpoint = parse_endpoint(raw_addr, require_port=True)
            code = normalize_pairing_code(raw_code)
        except ValueError as exc:
            self._set_status(str(exc), "warn")
            return

        assert endpoint.port is not None
        self._set_busy(True)
        self._set_status(f"Verifying & pairing Google Pixel 10 at {endpoint.format()}…", "info")

        peer_copy = list(self._discovered_services)

        def _work() -> ActionResult:
            return pair_and_verify(
                target_host=endpoint.host,
                port=endpoint.port or 0,
                pairing_code=code,
                cfg=self.config,
                is_qr_password=False,
                hostname=endpoint.host if not endpoint.is_ip else "",
                peer_services=peer_copy,
            )

        self._run_async(_work, self._on_pair_result)

    def _on_pair_result(self, result: object) -> None:
        assert isinstance(result, ActionResult)
        self._set_busy(False)
        self._append_log(result.logs)

        if result.ok:
            self.config.record_verified_pixel10(
                hostname=result.hostname,
                ip=result.resolved_ip,
                connect_port=result.connect_port,
                serial=result.device_serial_id,
            )
            save_config(self.config)
            self.qr_state_label.set_text("Paired & verified Google Pixel 10!")
            self.pair_code_entry.set_text("")
            self._set_status(result.message, "ok")
        elif result.blocked:
            self.qr_state_label.set_text("Blocked non-Pixel-10 device.")
            msg = result.message + (f"\n{result.hint}" if result.hint else "")
            self._set_status(msg, "warn")
        else:
            self.qr_state_label.set_text("Pairing failed — click 'New QR Code' to retry.")
            msg = result.message + (f"\nHint: {result.hint}" if result.hint else "")
            self._set_status(msg, "error")

        self._refresh_devices(silent=True)

    # ------------------------------------------------------------------ Discovery & Devices

    def _scan_pairing_services(self, silent: bool = False) -> None:
        if not silent:
            self._set_status("Scanning local Wi-Fi for Google Pixel 10 wireless debugging…", "info")

        def _work() -> tuple[list[DiscoveredService], list[str], str]:
            return discover_services(timeout=4)

        def _done(payload: object) -> None:
            services, logs, hint = payload  # type: ignore[misc]
            self._discovered_services = services
            if not silent:
                self._append_log(logs)
            self._render_services(services)
            if not silent:
                if hint:
                    self._set_status(hint, "warn")
                else:
                    pairing_count = sum(1 for s in services if s.is_pairing)
                    self._set_status(
                        f"Scan complete: {pairing_count} pairing service(s), {len(services)} total.",
                        "info",
                    )

        self._run_async(_work, _done)

    def _render_services(self, services: list[DiscoveredService]) -> None:
        for child in self.services_box.get_children():
            self.services_box.remove(child)

        # Deduplicate IPv4/IPv6 preferring IPv4
        best: dict[tuple[str, str, int], DiscoveredService] = {}
        for svc in services:
            key = (svc.service_type, svc.hostname or svc.address, svc.port)
            if key not in best or (best[key].protocol != "IPv4" and svc.protocol == "IPv4"):
                best[key] = svc
        items = list(best.values())
        items.sort(key=lambda s: (0 if s.is_pairing else 1, s.hostname.lower(), s.port))

        if not items:
            lbl = Gtk.Label(
                label="No wireless debugging services detected yet. Open 'Pair device with pairing code' on your Pixel 10 and click Scan Network."
            )
            lbl.set_xalign(0.0)
            lbl.set_line_wrap(True)
            lbl.set_margin_top(6)
            lbl.set_margin_bottom(6)
            lbl.set_margin_start(6)
            lbl.get_style_context().add_class("p10-muted")
            self.services_box.add(lbl)
            self.services_box.show_all()
            return

        for svc in items:
            decision = evaluate_mdns_service(
                hostname=svc.hostname,
                address=svc.address,
                txt=svc.txt,
                expected_hostname=self.config.expected_hostname,
                known_serial=self.config.last_serial,
                peer_services=services,
            )
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.get_style_context().add_class("p10-svc-row")
            if decision.is_rejected:
                row.get_style_context().add_class("p10-svc-blocked")

            mode_tag = "PAIRING" if svc.is_pairing else "CONNECT"
            endpoint_str = svc.ip_endpoint or svc.mdns_endpoint
            name_str = decision.detected_name or svc.display_name or svc.hostname

            left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            top_lbl = Gtk.Label(label=f"{name_str}  •  {mode_tag}")
            top_lbl.set_xalign(0.0)
            sub_lbl = Gtk.Label(label=f"{endpoint_str}  ({svc.hostname or svc.protocol})")
            sub_lbl.set_xalign(0.0)
            sub_lbl.get_style_context().add_class("p10-mono")
            sub_lbl.get_style_context().add_class("p10-muted")
            left.pack_start(top_lbl, False, False, 0)
            left.pack_start(sub_lbl, False, False, 0)
            row.pack_start(left, True, True, 0)

            badge_text = "PIXEL 10" if decision.is_allowed else ("BLOCKED" if decision.is_rejected else "VERIFY")
            badge_cls = "p10-badge-ok" if decision.is_allowed else ("p10-badge-error" if decision.is_rejected else "p10-badge-warn")
            badge = Gtk.Label(label=badge_text)
            badge.get_style_context().add_class("p10-pill")
            badge.get_style_context().add_class(badge_cls)
            badge.set_tooltip_text(decision.reason)
            row.pack_start(badge, False, False, 0)

            if svc.is_pairing and not decision.is_rejected:
                use_btn = Gtk.Button(label="Use")
                use_btn.connect("clicked", lambda _b, ep=endpoint_str: self._use_pairing_endpoint(ep))
                row.pack_start(use_btn, False, False, 0)

            self.services_box.add(row)

        self.services_box.show_all()

    def _use_pairing_endpoint(self, endpoint: str) -> None:
        self.pair_addr_entry.set_text(endpoint)
        self.pair_code_entry.grab_focus()
        self._set_status(f"Selected {endpoint}. Enter the 6-digit pairing code shown on your Pixel 10.", "info")

    def _refresh_devices(self, silent: bool = False) -> None:
        def _work() -> tuple[list[AdbDevice], list[str], str]:
            return list_devices()

        def _done(payload: object) -> None:
            devices, logs, hint = payload  # type: ignore[misc]
            self._devices = devices
            if not silent:
                self._append_log(logs)
            if not devices:
                self.devices_label.set_text("No wireless ADB devices connected.")
                if not silent:
                    self._set_status(hint or "No ADB devices attached.", "info")
                return
            lines: list[str] = []
            for d in devices:
                tag = "[Pixel 10]" if is_pixel10_model_name(d.model) else "[Not Pixel 10 — ignored]"
                model_str = d.model or "unknown model"
                lines.append(f"{d.serial}  ({d.state})  —  {model_str}  {tag}")
            self.devices_label.set_text("\n".join(lines))
            if not silent:
                self._set_status(f"{len(devices)} ADB device(s) attached.", "info")

        self._run_async(_work, _done)

    def _on_connect_pixel10(self, *_: object) -> None:
        if self._busy:
            return
        self._set_busy(True)
        self._set_status("Finding and connecting to Google Pixel 10…", "info")

        def _work() -> ActionResult:
            return connect_pixel10(self.config)

        self._run_async(_work, self._on_pair_result)

    def _on_disconnect_all(self, *_: object) -> None:
        if self._busy:
            return
        self._set_busy(True)

        def _done(res: object) -> None:
            assert isinstance(res, ActionResult)
            self._set_busy(False)
            self._append_log(res.logs)
            self._set_status(res.message, "ok" if res.ok else "error")
            self._refresh_devices(silent=True)

        self._run_async(lambda: disconnect_device(None), _done)

    def _on_restart_adb(self, *_: object) -> None:
        if self._busy:
            return
        self._set_busy(True)
        self._set_status("Restarting ADB server…", "info")

        def _done(res: object) -> None:
            assert isinstance(res, ActionResult)
            self._set_busy(False)
            self._append_log(res.logs)
            self._set_status(res.message, "ok" if res.ok else "error")
            self._refresh_devices(silent=True)

        self._run_async(restart_adb_server, _done)

    def _on_copy_log(self, *_: object) -> None:
        start, end = self.log_buffer.get_bounds()
        text = self.log_buffer.get_text(start, end, True)
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)
        self._set_status("Copied activity log to clipboard.", "info")

    # ------------------------------------------------------------------ Settings Dialog

    def _on_open_settings(self, *_: object) -> None:
        dialog = Gtk.Dialog(
            title="Google Pixel 10 Settings",
            transient_for=self,
            modal=True,
        )
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Save", Gtk.ResponseType.OK)
        dialog.set_default_size(460, 240)

        area = dialog.get_content_area()
        area.set_spacing(10)
        area.set_margin_top(14)
        area.set_margin_bottom(14)
        area.set_margin_start(16)
        area.set_margin_end(16)

        host_lbl = Gtk.Label(label="Expected Google Pixel 10 mDNS Hostname:")
        host_lbl.set_xalign(0.0)
        host_entry = Gtk.Entry()
        host_entry.set_text(self.config.expected_hostname or DEFAULT_PIXEL10_HOSTNAME)
        host_entry.set_placeholder_text("Android_8Y5S1W6P.local")
        area.pack_start(host_lbl, False, False, 0)
        area.pack_start(host_entry, False, False, 0)

        chk_strict = Gtk.CheckButton(label="Strictly allow Google Pixel 10 only (block all other devices)")
        chk_strict.set_active(self.config.strict_pixel10_only)
        area.pack_start(chk_strict, False, False, 0)

        chk_autodisc = Gtk.CheckButton(label="Automatically disconnect non-Pixel-10 devices after model check")
        chk_autodisc.set_active(self.config.auto_disconnect_non_pixel10)
        area.pack_start(chk_autodisc, False, False, 0)

        chk_resolve = Gtk.CheckButton(label="Pre-resolve .local hostnames using Avahi")
        chk_resolve.set_active(self.config.auto_resolve_mdns)
        area.pack_start(chk_resolve, False, False, 0)

        dialog.show_all()
        resp = dialog.run()
        if resp == Gtk.ResponseType.OK:
            self.config.expected_hostname = host_entry.get_text().strip()
            self.config.strict_pixel10_only = chk_strict.get_active()
            self.config.auto_disconnect_non_pixel10 = chk_autodisc.get_active()
            self.config.auto_resolve_mdns = chk_resolve.get_active()
            save_config(self.config)
            if self._qr_session is not None:
                self.qr_session_label.set_text(
                    f"Session: {self._qr_session.service_name}  •  Filter: Google Pixel 10"
                    + (f" ({self.config.expected_hostname})" if self.config.expected_hostname else "")
                )
            self._render_services(self._discovered_services)
            self._set_status("Saved Google Pixel 10 settings.", "ok")
        dialog.destroy()

    def _on_destroy(self, *_: object) -> None:
        self._stop_qr_watcher()


class Pixel10WirelessPairApp(Gtk.Application):
    """Gtk.Application wrapper."""

    def __init__(self) -> None:
        super().__init__(application_id="com.local.Pixel10WirelessPair")

    def do_activate(self) -> None:
        win = self.props.active_window
        if not win:
            win = Pixel10WirelessPairWindow(self)
        win.show_all()
        win.present()


def run_gui() -> int:
    app = Pixel10WirelessPairApp()
    return app.run(None)
