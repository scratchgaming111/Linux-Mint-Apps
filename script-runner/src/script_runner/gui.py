"""GTK 3 GUI for Script Runner: standard execution by default with on-demand Run as Admin."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from . import APP_NAME, __version__
from .auth import AdminSession, AuthResult
from .detector import DetectedItem, ScriptKind, collect_dropped_items, parse_dropped_uris
from .runner import (
    ExecutionPlan,
    ExecutionResult,
    PtyProcessRunner,
    build_execution_plan,
    launch_in_terminal,
    parse_extra_args,
)

APP_CSS = b"""
.drop-zone {
    border: 2px dashed alpha(@theme_selected_bg_color, 0.55);
    border-radius: 10px;
    padding: 16px;
    background-color: alpha(@theme_selected_bg_color, 0.05);
}
.drop-zone-active {
    border: 2px solid @theme_selected_bg_color;
    background-color: alpha(@theme_selected_bg_color, 0.16);
}
.pill-badge {
    border-radius: 6px;
    padding: 2px 8px;
    font-weight: bold;
    font-size: 11px;
}
.badge-deb {
    background-color: #c0392b;
    color: #ffffff;
}
.badge-sh {
    background-color: #1f6feb;
    color: #ffffff;
}
.badge-run {
    background-color: #8e44ad;
    color: #ffffff;
}
.badge-py {
    background-color: #2e7d32;
    color: #ffffff;
}
.badge-other {
    background-color: #546e7a;
    color: #ffffff;
}
.badge-standard {
    background-color: alpha(@theme_fg_color, 0.09);
    color: @theme_fg_color;
    border: 1px solid alpha(@theme_fg_color, 0.25);
    border-radius: 999px;
    padding: 3px 10px;
    font-weight: bold;
    font-size: 11px;
}
.badge-unlocked {
    background-color: alpha(#2e7d32, 0.16);
    color: #2e7d32;
    border: 1px solid alpha(#2e7d32, 0.45);
    border-radius: 999px;
    padding: 3px 10px;
    font-weight: bold;
    font-size: 11px;
}
.btn-admin {
    border: 1px solid alpha(#b26a00, 0.55);
    color: #9a5b00;
}
.status-ok {
    color: #2e7d32;
    font-weight: bold;
}
.status-err {
    color: #c62828;
    font-weight: bold;
}
.status-warn {
    color: #b26a00;
    font-weight: bold;
}
.console-view {
    font-family: monospace;
    font-size: 10pt;
}
"""


def _badge_css_class(kind: ScriptKind) -> str:
    if kind == ScriptKind.DEB:
        return "badge-deb"
    if kind == ScriptKind.SHELL:
        return "badge-sh"
    if kind == ScriptKind.RUN:
        return "badge-run"
    if kind == ScriptKind.PYTHON:
        return "badge-py"
    return "badge-other"


class AdminAuthDialog(Gtk.Dialog):
    """On-demand modal dialog for verifying sudo/admin credentials."""

    def __init__(
        self,
        parent: Gtk.Window,
        session: AdminSession,
        reason: str = "Authenticate with your sudo password for admin execution.",
    ) -> None:
        super().__init__(
            title="Admin Authentication",
            transient_for=parent,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        self.set_default_size(430, -1)
        self.set_resizable(False)
        self.session = session
        self.auth_result: Optional[AuthResult] = None
        self._busy = False

        self.cancel_btn = self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        self.unlock_btn = self.add_button("Authenticate", Gtk.ResponseType.NONE)
        self.unlock_btn.get_style_context().add_class("suggested-action")
        self.unlock_btn.connect("clicked", self._on_unlock_clicked)

        box = self.get_content_area()
        box.set_spacing(10)
        box.set_margin_top(16)
        box.set_margin_bottom(12)
        box.set_margin_start(18)
        box.set_margin_end(18)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        icon = Gtk.Image.new_from_icon_name("dialog-password-symbolic", Gtk.IconSize.DIALOG)
        hdr.pack_start(icon, False, False, 0)

        txt_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        title = Gtk.Label()
        title.set_markup("<b>Admin (sudo) Password Required</b>")
        title.set_xalign(0.0)
        txt_box.pack_start(title, False, False, 0)

        desc = Gtk.Label(label=f"{reason}\nUser: {session.username}")
        desc.set_xalign(0.0)
        desc.set_line_wrap(True)
        desc.set_max_width_chars(46)
        desc.get_style_context().add_class("dim-label")
        txt_box.pack_start(desc, False, False, 0)
        hdr.pack_start(txt_box, True, True, 0)
        box.pack_start(hdr, False, False, 0)

        self._pw_entry = Gtk.Entry()
        self._pw_entry.set_visibility(False)
        self._pw_entry.set_invisible_char("●")
        self._pw_entry.set_placeholder_text(f"Password for {session.username}")
        self._pw_entry.set_icon_from_icon_name(
            Gtk.EntryIconPosition.SECONDARY, "view-reveal-symbolic"
        )
        self._pw_entry.set_icon_tooltip_text(
            Gtk.EntryIconPosition.SECONDARY, "Show or hide password"
        )
        self._pw_entry.connect("icon-press", self._on_pw_icon_press)
        self._pw_entry.connect("activate", self._on_unlock_clicked)
        self._pw_entry.connect("key-release-event", self._on_pw_key_event)
        box.pack_start(self._pw_entry, False, False, 0)

        self._caps_lbl = Gtk.Label(label="Caps Lock is ON")
        self._caps_lbl.get_style_context().add_class("status-warn")
        self._caps_lbl.set_xalign(0.0)
        self._caps_lbl.set_no_show_all(True)
        self._caps_lbl.hide()
        box.pack_start(self._caps_lbl, False, False, 0)

        status_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._spinner = Gtk.Spinner()
        self._spinner.set_no_show_all(True)
        self._spinner.hide()
        status_row.pack_start(self._spinner, False, False, 0)

        self._status_lbl = Gtk.Label()
        self._status_lbl.set_xalign(0.0)
        self._status_lbl.set_line_wrap(True)
        self._status_lbl.set_max_width_chars(46)
        self._status_lbl.get_style_context().add_class("status-err")
        self._status_lbl.set_no_show_all(True)
        self._status_lbl.hide()
        status_row.pack_start(self._status_lbl, True, True, 0)
        box.pack_start(status_row, False, False, 0)

        self.connect("delete-event", self._on_delete_event)
        self.show_all()
        self._pw_entry.grab_focus()

    def _on_delete_event(self, _widget, _event) -> bool:
        # Prevent destroying the dialog while sudo verification is running.
        return self._busy

    def _on_pw_icon_press(self, _entry, _icon_pos, _event) -> None:
        visible = not self._pw_entry.get_visibility()
        self._pw_entry.set_visibility(visible)
        icon = "view-conceal-symbolic" if visible else "view-reveal-symbolic"
        self._pw_entry.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, icon)

    def _on_pw_key_event(self, _widget, _event) -> bool:
        keymap = Gdk.Keymap.get_default()
        if keymap is not None and keymap.get_caps_lock_state():
            self._caps_lbl.show()
        else:
            self._caps_lbl.hide()
        return False

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._pw_entry.set_sensitive(not busy)
        self.unlock_btn.set_sensitive(not busy)
        self.cancel_btn.set_sensitive(not busy)
        if busy:
            self._spinner.show()
            self._spinner.start()
        else:
            self._spinner.stop()
            self._spinner.hide()

    def _on_unlock_clicked(self, _widget) -> None:
        if self._busy:
            return
        password = self._pw_entry.get_text()
        self._status_lbl.hide()
        self._set_busy(True)

        def _worker() -> None:
            res = self.session.unlock(password)
            GLib.idle_add(self._on_unlock_complete, res)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_unlock_complete(self, res: AuthResult) -> bool:
        self._set_busy(False)
        self._pw_entry.set_text("")
        if res.ok:
            self.auth_result = res
            self.response(Gtk.ResponseType.OK)
            return False
        self._status_lbl.set_text(res.message)
        self._status_lbl.show()
        self._pw_entry.grab_focus()
        return False


class QueueItemRow(Gtk.ListBoxRow):
    """Row widget representing one detected .deb, .sh, .run, or Linux script."""

    def __init__(
        self,
        item: DetectedItem,
        on_run_clicked,
        on_run_admin_clicked,
        on_simulate_clicked,
        on_inspect_clicked,
        on_remove_clicked,
    ) -> None:
        super().__init__()
        self.item = item
        self.set_selectable(False)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        outer.set_margin_top(8)
        outer.set_margin_bottom(8)
        outer.set_margin_start(10)
        outer.set_margin_end(10)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        self.include_check = Gtk.CheckButton()
        self.include_check.set_active(True)
        self.include_check.set_tooltip_text("Include in Run Selected batch")
        top.pack_start(self.include_check, False, False, 0)

        badge_lbl = Gtk.Label(label=item.badge)
        badge_ctx = badge_lbl.get_style_context()
        badge_ctx.add_class("pill-badge")
        badge_ctx.add_class(_badge_css_class(item.kind))
        top.pack_start(badge_lbl, False, False, 0)

        info_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title_lbl = Gtk.Label()
        title_lbl.set_markup(f"<b>{GLib.markup_escape_text(item.name)}</b>")
        title_lbl.set_xalign(0.0)
        title_lbl.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        info_box.pack_start(title_lbl, False, False, 0)

        sub_lbl = Gtk.Label(label=item.summary_line)
        sub_lbl.set_xalign(0.0)
        sub_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        sub_lbl.get_style_context().add_class("dim-label")
        info_box.pack_start(sub_lbl, False, False, 0)

        path_lbl = Gtk.Label(label=str(item.path))
        path_lbl.set_xalign(0.0)
        path_lbl.set_ellipsize(Pango.EllipsizeMode.START)
        path_lbl.get_style_context().add_class("dim-label")
        info_box.pack_start(path_lbl, False, False, 0)

        top.pack_start(info_box, True, True, 0)

        self.status_lbl = Gtk.Label(label="Queued")
        self.status_lbl.get_style_context().add_class("dim-label")
        top.pack_start(self.status_lbl, False, False, 4)

        self.inspect_btn = Gtk.Button(label="Inspect")
        self.inspect_btn.connect("clicked", lambda _b: on_inspect_clicked(self))
        top.pack_start(self.inspect_btn, False, False, 0)

        if item.kind == ScriptKind.DEB:
            self.sim_btn = Gtk.Button(label="Simulate")
            self.sim_btn.set_tooltip_text("Run apt-get -s dry-run simulation (no admin needed)")
            self.sim_btn.connect("clicked", lambda _b: on_simulate_clicked(self))
            top.pack_start(self.sim_btn, False, False, 0)

            self.run_btn = Gtk.Button(label="Install (Admin)")
            self.run_btn.set_image(
                Gtk.Image.new_from_icon_name("dialog-password-symbolic", Gtk.IconSize.BUTTON)
            )
            self.run_btn.set_always_show_image(True)
            self.run_btn.get_style_context().add_class("btn-admin")
            self.run_btn.set_tooltip_text("Install .deb package with sudo (admin privileges)")
            self.run_btn.connect("clicked", lambda _b: on_run_admin_clicked(self))
            top.pack_start(self.run_btn, False, False, 0)
            self.run_admin_btn = None
        else:
            self.sim_btn = None

            self.run_btn = Gtk.Button(label="Run")
            self.run_btn.get_style_context().add_class("suggested-action")
            self.run_btn.set_tooltip_text("Run as standard user (no admin)")
            self.run_btn.connect("clicked", lambda _b: on_run_clicked(self))
            top.pack_start(self.run_btn, False, False, 0)

            self.run_admin_btn = Gtk.Button(label="Run as Admin")
            self.run_admin_btn.set_image(
                Gtk.Image.new_from_icon_name("dialog-password-symbolic", Gtk.IconSize.BUTTON)
            )
            self.run_admin_btn.set_always_show_image(True)
            self.run_admin_btn.get_style_context().add_class("btn-admin")
            self.run_admin_btn.set_tooltip_text("Run this script with sudo (admin privileges)")
            self.run_admin_btn.connect("clicked", lambda _b: on_run_admin_clicked(self))
            top.pack_start(self.run_admin_btn, False, False, 0)

        self.remove_btn = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.BUTTON)
        self.remove_btn.set_tooltip_text("Remove from queue")
        self.remove_btn.connect("clicked", lambda _b: on_remove_clicked(self))
        top.pack_start(self.remove_btn, False, False, 0)

        outer.pack_start(top, False, False, 0)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        controls.set_margin_start(28)

        self.args_entry = Gtk.Entry()
        if item.kind == ScriptKind.DEB:
            self.args_entry.set_placeholder_text("Installed via apt-get (Simulate needs no admin; Install uses Admin)")
            self.args_entry.set_sensitive(False)
        else:
            self.args_entry.set_placeholder_text("Optional script arguments (e.g. --help --yes)")
        controls.pack_start(self.args_entry, True, True, 0)

        outer.pack_start(controls, False, False, 0)

        notes = list(item.warnings)
        if item.recommended_admin and item.kind != ScriptKind.DEB:
            notes.append("System commands detected — use 'Run as Admin' if elevated permissions are needed.")
        if notes:
            warn_lbl = Gtk.Label(label="Note: " + " | ".join(notes))
            warn_lbl.set_xalign(0.0)
            warn_lbl.set_line_wrap(True)
            warn_lbl.set_margin_start(28)
            warn_lbl.get_style_context().add_class("status-warn")
            outer.pack_start(warn_lbl, False, False, 0)

        self.add(outer)

    def set_status(self, text: str, style_class: Optional[str] = None) -> None:
        ctx = self.status_lbl.get_style_context()
        for cls in ("dim-label", "status-ok", "status-err", "status-warn"):
            ctx.remove_class(cls)
        if style_class:
            ctx.add_class(style_class)
        else:
            ctx.add_class("dim-label")
        self.status_lbl.set_text(text)

    def set_controls_sensitive(self, sensitive: bool) -> None:
        self.run_btn.set_sensitive(sensitive)
        self.remove_btn.set_sensitive(sensitive)
        if self.run_admin_btn is not None:
            self.run_admin_btn.set_sensitive(sensitive)
        if self.sim_btn is not None:
            self.sim_btn.set_sensitive(sensitive)


class ScriptRunnerWindow(Gtk.ApplicationWindow):
    """Main GTK 3 window for Script Runner."""

    def __init__(
        self,
        app: Gtk.Application,
        initial_paths: Sequence[Path] = (),
        session: Optional[AdminSession] = None,
    ) -> None:
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(980, 700)
        self.set_position(Gtk.WindowPosition.CENTER)

        self.session = session or AdminSession()
        self.runner = PtyProcessRunner()
        self._rows: List[QueueItemRow] = []
        self._batch_cancel_requested = False
        self._dnd_configured = False

        self._install_css()
        self._build_headerbar()
        self._build_main_page()
        self.add(self.main_page)

        self._enable_drag_and_drop()
        self._update_auth_ui()
        self._refresh_queue_state()
        self.connect("destroy", self._on_destroy)

        if initial_paths:
            self._ingest_paths(initial_paths)

    def _install_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(APP_CSS)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _build_headerbar(self) -> None:
        hb = Gtk.HeaderBar()
        hb.set_show_close_button(True)
        hb.set_title(APP_NAME)
        hb.set_subtitle(f"v{__version__} · Standard mode with on-demand Run as Admin")
        self.set_titlebar(hb)

        self.mode_badge = Gtk.Label(label=f"Standard: {self.session.username}")
        self.mode_badge.get_style_context().add_class("badge-standard")
        hb.pack_end(self.mode_badge)

        self.admin_btn = Gtk.Button(label="Unlock Admin")
        self.admin_btn.set_image(
            Gtk.Image.new_from_icon_name("dialog-password-symbolic", Gtk.IconSize.BUTTON)
        )
        self.admin_btn.set_always_show_image(True)
        self.admin_btn.connect("clicked", self._on_admin_btn_clicked)
        hb.pack_end(self.admin_btn)

    def _build_main_page(self) -> None:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.set_margin_top(12)
        root.set_margin_bottom(12)
        root.set_margin_start(14)
        root.set_margin_end(14)

        # Drag-and-drop zone
        self.drop_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.drop_box.get_style_context().add_class("drop-zone")

        drop_icon = Gtk.Image.new_from_icon_name(
            "system-run-symbolic", Gtk.IconSize.LARGE_TOOLBAR
        )
        self.drop_box.pack_start(drop_icon, False, False, 0)

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        drop_title = Gtk.Label()
        drop_title.set_markup(
            "<b>Drag &amp; Drop .deb, .sh, .run, or Linux scripts anywhere here</b>"
        )
        drop_title.set_xalign(0.0)
        text_box.pack_start(drop_title, False, False, 0)

        drop_sub = Gtk.Label(
            label="Runs as standard user by default — click 'Run as Admin' on any script when sudo elevation is needed"
        )
        drop_sub.set_xalign(0.0)
        drop_sub.get_style_context().add_class("dim-label")
        text_box.pack_start(drop_sub, False, False, 0)
        self.drop_box.pack_start(text_box, True, True, 0)

        add_file_btn = Gtk.Button(label="Add Files...")
        add_file_btn.connect("clicked", self._on_add_files_clicked)
        self.drop_box.pack_start(add_file_btn, False, False, 0)

        add_folder_btn = Gtk.Button(label="Add Folder...")
        add_folder_btn.connect("clicked", self._on_add_folder_clicked)
        self.drop_box.pack_start(add_folder_btn, False, False, 0)

        root.pack_start(self.drop_box, False, False, 0)

        # Split pane: Queue on top, Live Output Console on bottom
        paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        paned.set_position(280)

        queue_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        queue_toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.queue_header_lbl = Gtk.Label()
        self.queue_header_lbl.set_markup("<b>Detected Queue (0)</b>")
        self.queue_header_lbl.set_xalign(0.0)
        queue_toolbar.pack_start(self.queue_header_lbl, True, True, 0)

        self.ext_term_check = Gtk.CheckButton(label="Open in External Terminal")
        self.ext_term_check.set_tooltip_text(
            "Launch scripts in an external desktop terminal window instead of the built-in console"
        )
        queue_toolbar.pack_start(self.ext_term_check, False, False, 0)

        self.clear_queue_btn = Gtk.Button(label="Clear")
        self.clear_queue_btn.connect("clicked", self._on_clear_queue_clicked)
        queue_toolbar.pack_start(self.clear_queue_btn, False, False, 0)

        self.stop_btn = Gtk.Button(label="Stop")
        self.stop_btn.get_style_context().add_class("destructive-action")
        self.stop_btn.set_sensitive(False)
        self.stop_btn.connect("clicked", self._on_stop_clicked)
        queue_toolbar.pack_start(self.stop_btn, False, False, 0)

        self.run_selected_btn = Gtk.Button(label="Run Selected")
        self.run_selected_btn.get_style_context().add_class("suggested-action")
        self.run_selected_btn.set_tooltip_text("Run checked scripts as standard user (no admin)")
        self.run_selected_btn.set_sensitive(False)
        self.run_selected_btn.connect("clicked", self._on_run_selected_clicked)
        queue_toolbar.pack_start(self.run_selected_btn, False, False, 0)

        self.run_selected_admin_btn = Gtk.Button(label="Run Selected as Admin")
        self.run_selected_admin_btn.set_image(
            Gtk.Image.new_from_icon_name("dialog-password-symbolic", Gtk.IconSize.BUTTON)
        )
        self.run_selected_admin_btn.set_always_show_image(True)
        self.run_selected_admin_btn.get_style_context().add_class("btn-admin")
        self.run_selected_admin_btn.set_tooltip_text("Run all checked items with sudo (admin privileges)")
        self.run_selected_admin_btn.set_sensitive(False)
        self.run_selected_admin_btn.connect("clicked", self._on_run_selected_admin_clicked)
        queue_toolbar.pack_start(self.run_selected_admin_btn, False, False, 0)

        queue_frame.pack_start(queue_toolbar, False, False, 0)

        queue_scroll = Gtk.ScrolledWindow()
        queue_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        queue_scroll.set_shadow_type(Gtk.ShadowType.IN)
        self.queue_list = Gtk.ListBox()
        self.queue_list.set_selection_mode(Gtk.SelectionMode.NONE)
        placeholder = Gtk.Label(
            label="No files queued yet — drop .deb, .sh, .run, or scripts above."
        )
        placeholder.get_style_context().add_class("dim-label")
        placeholder.set_margin_top(28)
        placeholder.set_margin_bottom(28)
        placeholder.show()
        self.queue_list.set_placeholder(placeholder)
        queue_scroll.add(self.queue_list)
        queue_frame.pack_start(queue_scroll, True, True, 0)

        paned.pack1(queue_frame, resize=True, shrink=False)

        # Console pane
        console_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        console_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        con_lbl = Gtk.Label()
        con_lbl.set_markup("<b>Live Output Console</b>")
        con_lbl.set_xalign(0.0)
        console_hdr.pack_start(con_lbl, True, True, 0)

        clear_log_btn = Gtk.Button(label="Clear Log")
        clear_log_btn.connect("clicked", self._on_clear_log_clicked)
        console_hdr.pack_start(clear_log_btn, False, False, 0)
        console_box.pack_start(console_hdr, False, False, 0)

        log_scroll = Gtk.ScrolledWindow()
        log_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        log_scroll.set_shadow_type(Gtk.ShadowType.IN)
        self.log_view = Gtk.TextView()
        self.log_view.set_editable(False)
        self.log_view.set_cursor_visible(False)
        self.log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.log_view.get_style_context().add_class("console-view")
        self.log_view.set_left_margin(8)
        self.log_view.set_right_margin(8)
        self.log_view.set_top_margin(6)
        self.log_view.set_bottom_margin(6)
        self.log_buffer = self.log_view.get_buffer()
        log_scroll.add(self.log_view)
        console_box.pack_start(log_scroll, True, True, 0)

        stdin_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.stdin_entry = Gtk.Entry()
        self.stdin_entry.set_placeholder_text(
            "Send interactive input to running script (e.g. y, Enter)..."
        )
        self.stdin_entry.set_sensitive(False)
        self.stdin_entry.connect("activate", self._on_send_stdin)
        stdin_row.pack_start(self.stdin_entry, True, True, 0)

        self.stdin_btn = Gtk.Button(label="Send")
        self.stdin_btn.set_sensitive(False)
        self.stdin_btn.connect("clicked", self._on_send_stdin)
        stdin_row.pack_start(self.stdin_btn, False, False, 0)
        console_box.pack_start(stdin_row, False, False, 0)

        paned.pack2(console_box, resize=True, shrink=False)
        root.pack_start(paned, True, True, 0)

        self.main_page = root

    def _enable_drag_and_drop(self) -> None:
        if self._dnd_configured:
            return
        targets = [
            Gtk.TargetEntry.new("text/uri-list", 0, 0),
            Gtk.TargetEntry.new("text/plain", 0, 1),
            Gtk.TargetEntry.new("UTF8_STRING", 0, 2),
        ]
        for widget in (self.main_page, self.drop_box, self.queue_list):
            widget.drag_dest_set(Gtk.DestDefaults.ALL, targets, Gdk.DragAction.COPY)
            widget.connect("drag-data-received", self._on_drag_data_received)

        self.drop_box.connect(
            "drag-motion",
            lambda w, *_a: w.get_style_context().add_class("drop-zone-active") or False,
        )
        self.drop_box.connect(
            "drag-leave",
            lambda w, *_a: w.get_style_context().remove_class("drop-zone-active"),
        )
        self._dnd_configured = True

    def _update_auth_ui(self) -> None:
        ctx = self.mode_badge.get_style_context()
        ctx.remove_class("badge-standard")
        ctx.remove_class("badge-unlocked")
        if self.session.unlocked:
            self.mode_badge.set_text(f"Admin: {self.session.username}")
            ctx.add_class("badge-unlocked")
            self.admin_btn.set_label("Lock Admin")
            self.admin_btn.set_tooltip_text(
                "Clear admin credentials and return to standard mode"
            )
        else:
            self.mode_badge.set_text(f"Standard: {self.session.username}")
            ctx.add_class("badge-standard")
            self.admin_btn.set_label("Unlock Admin")
            self.admin_btn.set_tooltip_text(
                "Authenticate with sudo password for admin runs"
            )

    def _prompt_admin_auth(self, reason: str) -> bool:
        if self.session.unlocked:
            return True
        dlg = AdminAuthDialog(self, self.session, reason=reason)
        response = dlg.run()
        auth_res = dlg.auth_result
        dlg.destroy()
        self._update_auth_ui()
        if response == Gtk.ResponseType.OK and self.session.unlocked:
            if auth_res is not None:
                self._append_log(f"[Auth] {auth_res.message}\n")
            return True
        return False

    def _on_admin_btn_clicked(self, _widget) -> None:
        if self.runner.is_running:
            self._append_log("[Auth] Wait for the running process to finish first.\n")
            return
        if self.session.unlocked:
            self.session.lock(clear_sudo_cache=True)
            self._update_auth_ui()
            self._append_log("[Auth] Admin credentials cleared; standard mode active.\n")
        else:
            self._prompt_admin_auth("Unlock admin mode to run scripts with sudo without re-prompting.")

    def _on_drag_data_received(self, _widget, ctx, _x, _y, data, _info, time_) -> None:
        self.drop_box.get_style_context().remove_class("drop-zone-active")

        uris = data.get_uris()
        if uris:
            raw = "\n".join(uris)
        else:
            raw = data.get_text() or ""

        paths = parse_dropped_uris(raw)
        Gtk.drag_finish(ctx, bool(paths), False, time_)
        if paths:
            self._ingest_paths(paths)

    def _ingest_paths(self, paths: Iterable[Path]) -> None:
        items, skipped = collect_dropped_items(paths)
        existing = {str(r.item.path.resolve()) for r in self._rows}
        for item in items:
            try:
                key = str(item.path.resolve())
            except OSError:
                key = str(item.path)
            if key in existing:
                self._append_log(f"[Queue] Already queued: {item.name}\n")
                continue
            existing.add(key)
            row = QueueItemRow(
                item,
                on_run_clicked=self._on_row_run_clicked,
                on_run_admin_clicked=self._on_row_run_admin_clicked,
                on_simulate_clicked=self._on_row_simulate_clicked,
                on_inspect_clicked=self._on_row_inspect_clicked,
                on_remove_clicked=self._on_row_remove_clicked,
            )
            self._rows.append(row)
            self.queue_list.add(row)
            row.show_all()
            self._append_log(f"[Detected] {item.kind_label}: {item.path}\n")

        for msg in skipped:
            self._append_log(f"[Skipped] {msg}\n")

        self._refresh_queue_state()

    def _refresh_queue_state(self) -> None:
        count = len(self._rows)
        self.queue_header_lbl.set_markup(f"<b>Detected Queue ({count})</b>")
        busy = self.runner.is_running
        self.run_selected_btn.set_sensitive(count > 0 and not busy)
        self.run_selected_admin_btn.set_sensitive(count > 0 and not busy)
        self.clear_queue_btn.set_sensitive(count > 0 and not busy)
        self.admin_btn.set_sensitive(not busy)
        self.stop_btn.set_sensitive(busy)
        self.stdin_entry.set_sensitive(busy)
        self.stdin_btn.set_sensitive(busy)
        for row in self._rows:
            row.set_controls_sensitive(not busy)

    def _on_add_files_clicked(self, _widget) -> None:
        dlg = Gtk.FileChooserDialog(
            title="Select .deb, .sh, .run, or Linux scripts",
            transient_for=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        dlg.add_buttons(
            Gtk.STOCK_CANCEL,
            Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OPEN,
            Gtk.ResponseType.OK,
        )
        dlg.set_select_multiple(True)

        f_supported = Gtk.FileFilter()
        f_supported.set_name("Supported (.deb, .sh, .run, .py, .AppImage)")
        for pattern in ("*.deb", "*.sh", "*.bash", "*.zsh", "*.run", "*.bin", "*.py", "*.AppImage", "*.appimage"):
            f_supported.add_pattern(pattern)
        dlg.add_filter(f_supported)

        f_all = Gtk.FileFilter()
        f_all.set_name("All files (including extensionless scripts/binaries)")
        f_all.add_pattern("*")
        dlg.add_filter(f_all)

        if dlg.run() == Gtk.ResponseType.OK:
            chosen = [Path(p) for p in dlg.get_filenames()]
            self._ingest_paths(chosen)
        dlg.destroy()

    def _on_add_folder_clicked(self, _widget) -> None:
        dlg = Gtk.FileChooserDialog(
            title="Select Folder to Scan for .deb, .sh, .run, and Scripts",
            transient_for=self,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dlg.add_buttons(
            Gtk.STOCK_CANCEL,
            Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OPEN,
            Gtk.ResponseType.OK,
        )
        if dlg.run() == Gtk.ResponseType.OK:
            folder = dlg.get_filename()
            if folder:
                self._ingest_paths([Path(folder)])
        dlg.destroy()

    def _on_clear_queue_clicked(self, _widget) -> None:
        if self.runner.is_running:
            return
        for row in list(self._rows):
            self.queue_list.remove(row)
        self._rows.clear()
        self._refresh_queue_state()

    def _on_row_remove_clicked(self, row: QueueItemRow) -> None:
        if self.runner.is_running:
            return
        if row in self._rows:
            self._rows.remove(row)
            self.queue_list.remove(row)
            self._refresh_queue_state()

    def _on_row_inspect_clicked(self, row: QueueItemRow) -> None:
        item = row.item
        dlg = Gtk.Dialog(
            title=f"Inspect: {item.name}",
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
        )
        dlg.set_default_size(640, 440)
        dlg.add_button(Gtk.STOCK_CLOSE, Gtk.ResponseType.CLOSE)

        box = dlg.get_content_area()
        box.set_spacing(8)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(12)
        box.set_margin_end(12)

        meta = Gtk.Label(
            label=f"Type: {item.kind_label}   |   Path: {item.path}"
        )
        meta.set_xalign(0.0)
        meta.set_line_wrap(True)
        box.pack_start(meta, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_shadow_type(Gtk.ShadowType.IN)
        tv = Gtk.TextView()
        tv.set_editable(False)
        tv.get_style_context().add_class("console-view")
        tv.get_buffer().set_text(item.preview_text)
        scroll.add(tv)
        box.pack_start(scroll, True, True, 0)

        dlg.show_all()
        dlg.run()
        dlg.destroy()

    def _on_row_simulate_clicked(self, row: QueueItemRow) -> None:
        self._execute_rows([(row, True, False)])

    def _on_row_run_clicked(self, row: QueueItemRow) -> None:
        self._execute_rows([(row, False, False)])

    def _on_row_run_admin_clicked(self, row: QueueItemRow) -> None:
        self._execute_rows([(row, False, True)])

    def _on_run_selected_clicked(self, _widget) -> None:
        targets = [
            (row, False, row.item.kind == ScriptKind.DEB)
            for row in self._rows
            if row.include_check.get_active()
        ]
        if not targets:
            self._append_log("[Info] No checked items in queue.\n")
            return
        self._execute_rows(targets)

    def _on_run_selected_admin_clicked(self, _widget) -> None:
        targets = [
            (row, False, True)
            for row in self._rows
            if row.include_check.get_active()
        ]
        if not targets:
            self._append_log("[Info] No checked items in queue.\n")
            return
        self._execute_rows(targets)

    def _execute_rows(self, targets: List[tuple[QueueItemRow, bool, bool]]) -> None:
        if self.runner.is_running:
            return

        planned: List[tuple[QueueItemRow, ExecutionPlan]] = []
        for row, dry_run, run_as_admin in targets:
            raw_args = row.args_entry.get_text()
            extra_args, arg_err = parse_extra_args(raw_args)
            if arg_err:
                for _, existing_plan in planned:
                    existing_plan.cleanup()
                row.set_status("Bad Args", "status-err")
                self._append_log(f"[Error] {row.item.name}: {arg_err}\n")
                return
            plan = build_execution_plan(
                row.item,
                run_as_admin=run_as_admin,
                extra_args=extra_args,
                dry_run=dry_run,
            )
            planned.append((row, plan))

        if self.ext_term_check.get_active():
            for row, plan in planned:
                self._append_log(f"[Terminal] {plan.description}\n")
                res = launch_in_terminal(plan)
                row.set_status(
                    "Launched" if res.success else "Failed",
                    "status-ok" if res.success else "status-err",
                )
                self._append_log(f"[Terminal] {res.message}\n")
            return

        needs_admin = any(plan.use_sudo for _, plan in planned)
        if needs_admin and not self.session.unlocked:
            admin_names = [p.item.name for _, p in planned if p.use_sudo]
            summary = admin_names[0] if len(admin_names) == 1 else f"{len(admin_names)} item(s)"
            if not self._prompt_admin_auth(f"Admin privileges requested to run {summary}."):
                for _, plan in planned:
                    plan.cleanup()
                self._append_log("[Auth] Admin run cancelled.\n")
                return

        self._batch_cancel_requested = False
        for row, _ in planned:
            row.set_status("Pending", None)

        self.stop_btn.set_sensitive(True)
        self.run_selected_btn.set_sensitive(False)
        self.run_selected_admin_btn.set_sensitive(False)
        self.clear_queue_btn.set_sensitive(False)
        self.admin_btn.set_sensitive(False)
        self.stdin_entry.set_sensitive(True)
        self.stdin_btn.set_sensitive(True)
        for r in self._rows:
            r.set_controls_sensitive(False)

        admin_pw = self.session.get_password() if needs_admin else None

        def _worker() -> None:
            for row, plan in planned:
                if self._batch_cancel_requested:
                    plan.cleanup()
                    GLib.idle_add(row.set_status, "Cancelled", "status-warn")
                    continue
                mode_tag = "Running (Admin)..." if plan.use_sudo else "Running..."
                GLib.idle_add(row.set_status, mode_tag, "status-warn")
                suffix = " [Admin]" if plan.use_sudo else ""
                GLib.idle_add(self._append_log, f"\n=== {plan.description}{suffix} ===\n")
                res = self.runner.run(
                    plan,
                    admin_password=admin_pw if plan.use_sudo else None,
                    on_output=lambda txt: GLib.idle_add(self._append_log, txt),
                )
                GLib.idle_add(self._on_plan_finished, row, res)
            GLib.idle_add(self._on_batch_finished)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_plan_finished(self, row: QueueItemRow, res: ExecutionResult) -> bool:
        if res.cancelled:
            row.set_status("Cancelled", "status-warn")
        elif res.success:
            row.set_status("Success", "status-ok")
        else:
            row.set_status(f"Failed ({res.returncode})", "status-err")
        self._append_log(f"[Result] {row.item.name}: {res.message}\n")
        return False

    def _on_batch_finished(self) -> bool:
        self._refresh_queue_state()
        return False

    def _on_stop_clicked(self, _widget) -> None:
        self._batch_cancel_requested = True
        self.runner.cancel()
        self._append_log("[Stop] Sent termination signal to active process.\n")

    def _on_send_stdin(self, _widget) -> None:
        text = self.stdin_entry.get_text()
        self.stdin_entry.set_text("")
        if self.runner.send_input(text + "\n"):
            self._append_log(f"> {text}\n")

    def _on_clear_log_clicked(self, _widget) -> None:
        self.log_buffer.set_text("")

    def _append_log(self, text: str) -> bool:
        end_iter = self.log_buffer.get_end_iter()
        self.log_buffer.insert(end_iter, text)
        mark = self.log_buffer.create_mark(None, self.log_buffer.get_end_iter(), False)
        self.log_view.scroll_to_mark(mark, 0.0, True, 0.0, 1.0)
        return False

    def _on_destroy(self, _widget) -> None:
        self._batch_cancel_requested = True
        if self.runner.is_running:
            self.runner.cancel()
        self.session.lock(clear_sudo_cache=True)


class ScriptRunnerApp(Gtk.Application):
    """GTK Application wrapper supporting optional CLI file arguments."""

    def __init__(self, initial_paths: Sequence[Path] = ()) -> None:
        super().__init__(
            application_id="org.linux.ScriptRunner",
            flags=Gio.ApplicationFlags.NON_UNIQUE,
        )
        self._initial_paths = list(initial_paths)
        self._window: Optional[ScriptRunnerWindow] = None

    def do_activate(self) -> None:
        if self._window is None:
            self._window = ScriptRunnerWindow(self, initial_paths=self._initial_paths)
            self._window.show_all()
        self._window.present()


def run_gui(initial_paths: Sequence[Path] = ()) -> int:
    """Launch the Script Runner GTK 3 GUI."""
    app = ScriptRunnerApp(initial_paths=initial_paths)
    return app.run(None)
