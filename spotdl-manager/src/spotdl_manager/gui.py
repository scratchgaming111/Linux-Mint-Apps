"""Native GTK 3 desktop interface for SpotDL Manager."""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from .config import (
    APP_ID,
    APP_NAME,
    AUDIO_FORMATS,
    BITRATE_OPTIONS,
    DEFAULT_DESTINATION,
    FAILED_TXT_FILE,
    ORGANIZATION_PRESETS,
    OVERWRITE_OPTIONS,
    PRESET_BY_KEY,
    RESTRICT_OPTIONS,
    SESSIONS_DIR,
    AppConfig,
    PlaylistProfile,
    ensure_dirs,
    find_ffmpeg_binary,
    find_spotdl_binary,
    list_destination_presets,
    load_config,
    load_playlists,
    remove_playlist_profile,
    resolve_default_destination,
    save_config,
    save_playlists,
    upsert_playlist_profile,
    validate_destination_path,
)
from .runner import (
    DownloadSummary,
    FailedTrack,
    PreviewResult,
    PreviewTrack,
    SpotDLRunner,
    load_failed_queue,
    merge_failed_tracks,
    normalize_spotify_url,
    parse_queries,
    prune_failed_tracks,
    save_failed_queue,
)

_APP_CSS = b"""
.mono-text {
    font-family: monospace;
    font-size: 9pt;
}
"""


class SpotDLManagerWindow(Gtk.ApplicationWindow):
    """Main GTK 3 application window."""

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(980, 780)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_name(APP_ID)

        self._apply_css()

        ensure_dirs()
        self.config: AppConfig = load_config()
        self.failed_queue: List[FailedTrack] = load_failed_queue()
        self.playlists: List[PlaylistProfile] = load_playlists()
        self.runner: Optional[SpotDLRunner] = None
        self.is_running: bool = False
        self._building_ui: bool = True
        self._pulsing_progress: bool = False
        self._pulse_timer_id: Optional[int] = None
        self._lockable_controls: List[Gtk.Widget] = []

        self._build_header_bar()
        self._build_main_layout()
        self._load_config_into_widgets()
        self._refresh_failed_tree()
        self._refresh_playlists_tree()
        self._update_preview_and_status()
        self._building_ui = False

    def _apply_css(self) -> None:
        screen = Gdk.Screen.get_default()
        if screen is None:
            return
        provider = Gtk.CssProvider()
        provider.load_from_data(_APP_CSS)
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _build_header_bar(self) -> None:
        hb = Gtk.HeaderBar()
        hb.set_show_close_button(True)
        hb.set_title(APP_NAME)
        hb.set_subtitle("Spotify Playlist & Music Downloader")

        self.open_dest_btn = Gtk.Button.new_from_icon_name(
            "folder-music-symbolic", Gtk.IconSize.BUTTON
        )
        self.open_dest_btn.set_tooltip_text("Open Music destination folder")
        self.open_dest_btn.connect("clicked", self._on_open_destination_clicked)
        hb.pack_end(self.open_dest_btn)

        self.tools_btn = Gtk.Button(label="Check Setup")
        self.tools_btn.set_tooltip_text("Check spotdl & ffmpeg installation")
        self.tools_btn.connect("clicked", self._on_check_setup_clicked)
        hb.pack_end(self.tools_btn)

        self.set_titlebar(hb)

    def _build_main_layout(self) -> None:
        root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        root_box.set_margin_top(10)
        root_box.set_margin_bottom(10)
        root_box.set_margin_start(12)
        root_box.set_margin_end(12)
        self.add(root_box)

        # Rate-limit warning banner (hidden until triggered)
        self.rate_limit_bar = Gtk.InfoBar()
        self.rate_limit_bar.set_message_type(Gtk.MessageType.WARNING)
        self.rate_limit_bar.set_show_close_button(True)
        self.rate_limit_bar.set_no_show_all(True)
        self.rate_limit_bar.connect("response", lambda bar, _resp: bar.hide())
        self.rate_limit_label = Gtk.Label(
            label=(
                "Rate limit detected (HTTP 429). Lower threads (1–2) or wait a few minutes before retrying."
            )
        )
        self.rate_limit_label.set_line_wrap(True)
        self.rate_limit_label.set_xalign(0.0)
        self.rate_limit_label.show()
        self.rate_limit_bar.get_content_area().pack_start(
            self.rate_limit_label, True, True, 0
        )
        root_box.pack_start(self.rate_limit_bar, False, False, 0)

        self.notebook = Gtk.Notebook()
        root_box.pack_start(self.notebook, True, True, 0)

        # Tab 1: Download & Organize
        download_page = self._build_download_tab()
        self.notebook.append_page(download_page, Gtk.Label(label="Download & Organize"))

        # Tab 2: Failed Downloads (Set Aside)
        self.failed_page = self._build_failed_tab()
        self.failed_tab_label = Gtk.Label(label="Failed Downloads (0)")
        self.notebook.append_page(self.failed_page, self.failed_tab_label)

        # Tab 3: Synced Playlists
        self.playlists_page = self._build_playlists_tab()
        self.notebook.append_page(
            self.playlists_page, Gtk.Label(label="Synced Playlists")
        )

        # Tab 4: Activity Log
        log_page = self._build_log_tab()
        self.notebook.append_page(log_page, Gtk.Label(label="Activity Log"))

        # Bottom Progress & Action Bar
        bottom_box = self._build_bottom_bar()
        root_box.pack_start(bottom_box, False, False, 0)

    def _build_download_tab(self) -> Gtk.Widget:
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        vbox.set_margin_top(10)
        vbox.set_margin_bottom(10)
        vbox.set_margin_start(10)
        vbox.set_margin_end(10)
        scrolled.add(vbox)

        # 1. Paste URLs / Songs frame
        input_frame = Gtk.Frame(
            label="  1. Paste Spotify Playlist, Album, Track URLs, or Song Names  "
        )
        input_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        input_box.set_margin_top(8)
        input_box.set_margin_bottom(8)
        input_box.set_margin_start(10)
        input_box.set_margin_end(10)
        input_frame.add(input_box)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.paste_btn = Gtk.Button(label="Paste from Clipboard")
        self.paste_btn.connect("clicked", self._on_paste_clicked)
        btn_row.pack_start(self.paste_btn, False, False, 0)

        self.import_btn = Gtk.Button(label="Import .txt / .spotdl")
        self.import_btn.connect("clicked", self._on_import_clicked)
        btn_row.pack_start(self.import_btn, False, False, 0)

        self.clear_input_btn = Gtk.Button(label="Clear")
        self.clear_input_btn.connect("clicked", self._on_clear_input_clicked)
        btn_row.pack_start(self.clear_input_btn, False, False, 0)

        self.preview_btn = Gtk.Button(label="Preview Tracks")
        self.preview_btn.set_tooltip_text(
            "Inspect track list before downloading and choose specific tracks"
        )
        self.preview_btn.connect("clicked", self._on_preview_clicked)
        btn_row.pack_start(self.preview_btn, False, False, 0)

        hint_lbl = Gtk.Label(
            label="One link or song query per line (playlists, albums, tracks, or 'Artist - Title')"
        )
        hint_lbl.set_xalign(1.0)
        hint_lbl.get_style_context().add_class("dim-label")
        btn_row.pack_end(hint_lbl, True, True, 0)
        input_box.pack_start(btn_row, False, False, 0)

        tv_scroll = Gtk.ScrolledWindow()
        tv_scroll.set_min_content_height(120)
        tv_scroll.set_shadow_type(Gtk.ShadowType.IN)
        self.query_textview = Gtk.TextView()
        self.query_textview.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.query_textview.set_top_margin(6)
        self.query_textview.set_bottom_margin(6)
        self.query_textview.set_left_margin(6)
        self.query_textview.set_right_margin(6)
        tv_scroll.add(self.query_textview)
        input_box.pack_start(tv_scroll, True, True, 0)

        vbox.pack_start(input_frame, False, False, 0)

        # 2. Destination & Audio Format frame
        dest_frame = Gtk.Frame(label="  2. Destination Folder & Audio Format  ")
        dest_grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        dest_grid.set_margin_top(8)
        dest_grid.set_margin_bottom(8)
        dest_grid.set_margin_start(10)
        dest_grid.set_margin_end(10)
        dest_frame.add(dest_grid)

        dest_lbl = Gtk.Label(label="Destination Folder:")
        dest_lbl.set_xalign(0.0)
        dest_grid.attach(dest_lbl, 0, 0, 1, 1)

        dest_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.dest_entry = Gtk.Entry()
        self.dest_entry.set_hexpand(True)
        self.dest_entry.connect("changed", self._on_setting_changed)
        dest_row.pack_start(self.dest_entry, True, True, 0)

        self.dest_quick_btn = Gtk.Button(label="Drives ▾")
        self.dest_quick_btn.set_tooltip_text(
            "Quick-pick ~/Music or mounted /media drives"
        )
        self.dest_quick_btn.connect("clicked", self._on_dest_quick_pick_clicked)
        dest_row.pack_start(self.dest_quick_btn, False, False, 0)

        self.browse_btn = Gtk.Button(label="Browse...")
        self.browse_btn.connect("clicked", self._on_browse_clicked)
        dest_row.pack_start(self.browse_btn, False, False, 0)

        self.reset_dest_btn = Gtk.Button(label="Default")
        self.reset_dest_btn.set_tooltip_text(
            f"Reset to default ({resolve_default_destination()})"
        )
        self.reset_dest_btn.connect("clicked", self._on_reset_dest_clicked)
        dest_row.pack_start(self.reset_dest_btn, False, False, 0)

        dest_grid.attach(dest_row, 1, 0, 3, 1)

        self.dest_status_label = Gtk.Label()
        self.dest_status_label.set_xalign(0.0)
        dest_grid.attach(self.dest_status_label, 1, 1, 3, 1)

        fmt_lbl = Gtk.Label(label="Audio Format:")
        fmt_lbl.set_xalign(0.0)
        dest_grid.attach(fmt_lbl, 0, 2, 1, 1)

        self.format_combo = Gtk.ComboBoxText()
        for fmt_id, fmt_label in AUDIO_FORMATS:
            self.format_combo.append(fmt_id, fmt_label)
        self.format_combo.connect("changed", self._on_setting_changed)
        dest_grid.attach(self.format_combo, 1, 2, 1, 1)

        br_lbl = Gtk.Label(label="Bitrate / Quality:")
        br_lbl.set_xalign(0.0)
        dest_grid.attach(br_lbl, 2, 2, 1, 1)

        self.bitrate_combo = Gtk.ComboBoxText()
        for br_id, br_label in BITRATE_OPTIONS:
            self.bitrate_combo.append(br_id, br_label)
        self.bitrate_combo.connect("changed", self._on_setting_changed)
        dest_grid.attach(self.bitrate_combo, 3, 2, 1, 1)

        vbox.pack_start(dest_frame, False, False, 0)

        # 3. Folder Organization frame
        org_frame = Gtk.Frame(label="  3. Folder & Song Organization  ")
        org_grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        org_grid.set_margin_top(8)
        org_grid.set_margin_bottom(8)
        org_grid.set_margin_start(10)
        org_grid.set_margin_end(10)
        org_frame.add(org_grid)

        org_lbl = Gtk.Label(label="Folder Structure:")
        org_lbl.set_xalign(0.0)
        org_grid.attach(org_lbl, 0, 0, 1, 1)

        self.org_combo = Gtk.ComboBoxText()
        self.org_combo.set_hexpand(True)
        for preset in ORGANIZATION_PRESETS:
            self.org_combo.append(preset["key"], preset["label"])
        self.org_combo.connect("changed", self._on_org_preset_changed)
        org_grid.attach(self.org_combo, 1, 0, 3, 1)

        tpl_lbl = Gtk.Label(label="Template:")
        tpl_lbl.set_xalign(0.0)
        org_grid.attach(tpl_lbl, 0, 1, 1, 1)

        self.template_entry = Gtk.Entry()
        self.template_entry.set_hexpand(True)
        self.template_entry.connect("changed", self._on_setting_changed)
        org_grid.attach(self.template_entry, 1, 1, 3, 1)

        prev_lbl = Gtk.Label(label="Output Preview:")
        prev_lbl.set_xalign(0.0)
        org_grid.attach(prev_lbl, 0, 2, 1, 1)

        self.preview_label = Gtk.Label()
        self.preview_label.set_xalign(0.0)
        self.preview_label.set_line_wrap(True)
        self.preview_label.set_selectable(True)
        self.preview_label.get_style_context().add_class("mono-text")
        org_grid.attach(self.preview_label, 1, 2, 3, 1)

        vbox.pack_start(org_frame, False, False, 0)

        # 4. Failed Downloads & Behavior Options frame
        opt_frame = Gtk.Frame(label="  4. Failed Download Handling & Options  ")
        opt_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        opt_box.set_margin_top(8)
        opt_box.set_margin_bottom(8)
        opt_box.set_margin_start(10)
        opt_box.set_margin_end(10)
        opt_frame.add(opt_box)

        self.auto_retry_check = Gtk.CheckButton(
            label="Set aside failed songs and automatically retry them after successful downloads finish (Recommended)"
        )
        self.auto_retry_check.connect("toggled", self._on_setting_changed)
        opt_box.pack_start(self.auto_retry_check, False, False, 0)

        self.save_failed_dest_check = Gtk.CheckButton(
            label="Save remaining failed list to <Destination>/_Failed_Downloads/failed_downloads.txt"
        )
        self.save_failed_dest_check.connect("toggled", self._on_setting_changed)
        opt_box.pack_start(self.save_failed_dest_check, False, False, 0)

        self.fallback_audio_check = Gtk.CheckButton(
            label="Use YouTube fallback if YouTube Music match is unavailable"
        )
        self.fallback_audio_check.connect("toggled", self._on_setting_changed)
        opt_box.pack_start(self.fallback_audio_check, False, False, 0)

        row_adv = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        ow_lbl = Gtk.Label(label="Existing files:")
        row_adv.pack_start(ow_lbl, False, False, 0)
        self.overwrite_combo = Gtk.ComboBoxText()
        for oid, olabel in OVERWRITE_OPTIONS:
            self.overwrite_combo.append(oid, olabel)
        self.overwrite_combo.connect("changed", self._on_setting_changed)
        row_adv.pack_start(self.overwrite_combo, False, False, 0)

        rs_lbl = Gtk.Label(label="Filenames:")
        row_adv.pack_start(rs_lbl, False, False, 0)
        self.restrict_combo = Gtk.ComboBoxText()
        for rid, rlabel in RESTRICT_OPTIONS:
            self.restrict_combo.append(rid, rlabel)
        self.restrict_combo.connect("changed", self._on_setting_changed)
        row_adv.pack_start(self.restrict_combo, False, False, 0)

        th_lbl = Gtk.Label(label="Threads:")
        row_adv.pack_start(th_lbl, False, False, 0)
        self.threads_spin = Gtk.SpinButton.new_with_range(1, 16, 1)
        self.threads_spin.connect("value-changed", self._on_setting_changed)
        row_adv.pack_start(self.threads_spin, False, False, 0)

        opt_box.pack_start(row_adv, False, False, 4)

        row_extra = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        self.lrc_check = Gtk.CheckButton(label="Generate .lrc lyrics files")
        self.lrc_check.connect("toggled", self._on_setting_changed)
        row_extra.pack_start(self.lrc_check, False, False, 0)

        self.playlist_num_check = Gtk.CheckButton(
            label="Number tracks by playlist order"
        )
        self.playlist_num_check.connect("toggled", self._on_setting_changed)
        row_extra.pack_start(self.playlist_num_check, False, False, 0)
        opt_box.pack_start(row_extra, False, False, 0)

        vbox.pack_start(opt_frame, False, False, 0)

        self._lockable_controls.extend(
            [
                self.paste_btn,
                self.import_btn,
                self.clear_input_btn,
                self.preview_btn,
                self.dest_entry,
                self.dest_quick_btn,
                self.browse_btn,
                self.reset_dest_btn,
                self.format_combo,
                self.bitrate_combo,
                self.org_combo,
                self.overwrite_combo,
                self.restrict_combo,
                self.threads_spin,
                self.auto_retry_check,
                self.save_failed_dest_check,
                self.fallback_audio_check,
                self.lrc_check,
                self.playlist_num_check,
            ]
        )
        return scrolled

    def _build_failed_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(10)
        box.set_margin_end(10)

        info_lbl = Gtk.Label(
            label=(
                "Songs that fail during download are isolated here so successful songs finish first.\n"
                "Double-click any item or click 'Fix with YouTube URL / Edit Query' to pair a YouTube link or refine the query."
            )
        )
        info_lbl.set_xalign(0.0)
        box.pack_start(info_lbl, False, False, 0)

        # ListStore: [query, display_title, album, error, attempts_str]
        self.failed_store = Gtk.ListStore(str, str, str, str, str)
        self.failed_tree = Gtk.TreeView(model=self.failed_store)
        self.failed_tree.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
        self.failed_tree.connect("row-activated", self._on_failed_row_activated)

        columns = [
            ("Track / Query", 1, 260),
            ("Album", 2, 160),
            ("Error Reason", 3, 280),
            ("Attempts", 4, 70),
            ("URL / Query", 0, 220),
        ]
        for title, col_idx, width in columns:
            renderer = Gtk.CellRendererText()
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            col = Gtk.TreeViewColumn(title, renderer, text=col_idx)
            col.set_resizable(True)
            col.set_min_width(width)
            self.failed_tree.append_column(col)

        tree_scroll = Gtk.ScrolledWindow()
        tree_scroll.set_shadow_type(Gtk.ShadowType.IN)
        tree_scroll.add(self.failed_tree)
        box.pack_start(tree_scroll, True, True, 0)

        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        self.retry_all_btn = Gtk.Button(label="Retry All Failed")
        self.retry_all_btn.get_style_context().add_class("suggested-action")
        self.retry_all_btn.connect("clicked", self._on_retry_all_clicked)
        action_row.pack_start(self.retry_all_btn, False, False, 0)

        self.retry_sel_btn = Gtk.Button(label="Retry Selected")
        self.retry_sel_btn.connect("clicked", self._on_retry_selected_clicked)
        action_row.pack_start(self.retry_sel_btn, False, False, 0)

        self.edit_failed_btn = Gtk.Button(label="Fix with YouTube URL / Edit Query")
        self.edit_failed_btn.connect("clicked", self._on_edit_failed_clicked)
        action_row.pack_start(self.edit_failed_btn, False, False, 0)

        copy_btn = Gtk.Button(label="Copy URLs")
        copy_btn.connect("clicked", self._on_copy_failed_urls_clicked)
        action_row.pack_start(copy_btn, False, False, 0)

        report_btn = Gtk.Button(label="Open Failed Report")
        report_btn.connect("clicked", self._on_open_failed_report_clicked)
        action_row.pack_start(report_btn, False, False, 0)

        self.remove_sel_btn = Gtk.Button(label="Remove Selected")
        self.remove_sel_btn.connect("clicked", self._on_remove_selected_failed_clicked)
        action_row.pack_end(self.remove_sel_btn, False, False, 0)

        self.clear_all_btn = Gtk.Button(label="Clear All")
        self.clear_all_btn.connect("clicked", self._on_clear_failed_clicked)
        action_row.pack_end(self.clear_all_btn, False, False, 0)

        box.pack_start(action_row, False, False, 0)
        return box

    def _build_playlists_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(10)
        box.set_margin_end(10)

        info_lbl = Gtk.Label(
            label=(
                "Save your favorite Spotify playlists as sync profiles to quickly fetch newly added tracks without re-downloading existing ones."
            )
        )
        info_lbl.set_xalign(0.0)
        info_lbl.set_line_wrap(True)
        box.pack_start(info_lbl, False, False, 0)

        # ListStore: [name, url, preset_label, destination, last_synced]
        self.playlists_store = Gtk.ListStore(str, str, str, str, str)
        self.playlists_tree = Gtk.TreeView(model=self.playlists_store)
        self.playlists_tree.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
        self.playlists_tree.connect("row-activated", self._on_playlist_row_activated)

        columns = [
            ("Name", 0, 170),
            ("Playlist URL", 1, 250),
            ("Preset", 2, 180),
            ("Destination", 3, 200),
            ("Last Synced", 4, 150),
        ]
        for title, col_idx, width in columns:
            renderer = Gtk.CellRendererText()
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            col = Gtk.TreeViewColumn(title, renderer, text=col_idx)
            col.set_resizable(True)
            col.set_min_width(width)
            self.playlists_tree.append_column(col)

        tree_scroll = Gtk.ScrolledWindow()
        tree_scroll.set_shadow_type(Gtk.ShadowType.IN)
        tree_scroll.add(self.playlists_tree)
        box.pack_start(tree_scroll, True, True, 0)

        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        self.sync_all_btn = Gtk.Button(label="Sync All")
        self.sync_all_btn.get_style_context().add_class("suggested-action")
        self.sync_all_btn.connect("clicked", self._on_sync_all_clicked)
        action_row.pack_start(self.sync_all_btn, False, False, 0)

        self.sync_sel_btn = Gtk.Button(label="Sync Selected")
        self.sync_sel_btn.connect("clicked", self._on_sync_selected_clicked)
        action_row.pack_start(self.sync_sel_btn, False, False, 0)

        self.add_playlist_btn = Gtk.Button(label="Add Playlist")
        self.add_playlist_btn.connect("clicked", self._on_add_playlist_clicked)
        action_row.pack_start(self.add_playlist_btn, False, False, 0)

        self.edit_playlist_btn = Gtk.Button(label="Edit")
        self.edit_playlist_btn.connect("clicked", self._on_edit_playlist_clicked)
        action_row.pack_start(self.edit_playlist_btn, False, False, 0)

        self.remove_playlist_btn = Gtk.Button(label="Remove")
        self.remove_playlist_btn.connect("clicked", self._on_remove_playlist_clicked)
        action_row.pack_end(self.remove_playlist_btn, False, False, 0)

        box.pack_start(action_row, False, False, 0)
        return box

    def _build_log_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(10)
        box.set_margin_end(10)

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        lbl = Gtk.Label(label="spotDL Output & Diagnostics:")
        lbl.set_xalign(0.0)
        top_row.pack_start(lbl, True, True, 0)

        clear_log_btn = Gtk.Button(label="Clear Log")
        clear_log_btn.connect("clicked", lambda _b: self.log_buffer.set_text(""))
        top_row.pack_end(clear_log_btn, False, False, 0)
        box.pack_start(top_row, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_shadow_type(Gtk.ShadowType.IN)
        self.log_textview = Gtk.TextView()
        self.log_textview.set_editable(False)
        self.log_textview.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.log_textview.get_style_context().add_class("mono-text")
        self.log_buffer = self.log_textview.get_buffer()
        scroll.add(self.log_textview)
        box.pack_start(scroll, True, True, 0)
        return box

    def _build_bottom_bar(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        self.progress_bar = Gtk.ProgressBar()
        self.progress_bar.set_show_text(True)
        self.progress_bar.set_text("Ready")
        box.pack_start(self.progress_bar, False, False, 0)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        self.status_label = Gtk.Label(label="Ready to download.")
        self.status_label.set_xalign(0.0)
        self.status_label.set_ellipsize(Pango.EllipsizeMode.END)
        row.pack_start(self.status_label, True, True, 0)

        self.save_defaults_btn = Gtk.Button(label="Save as Default")
        self.save_defaults_btn.connect("clicked", self._on_save_defaults_clicked)
        row.pack_start(self.save_defaults_btn, False, False, 0)

        self.cancel_btn = Gtk.Button(label="Stop")
        self.cancel_btn.get_style_context().add_class("destructive-action")
        self.cancel_btn.set_sensitive(False)
        self.cancel_btn.connect("clicked", self._on_cancel_clicked)
        row.pack_start(self.cancel_btn, False, False, 0)

        self.download_btn = Gtk.Button(label="Download Songs")
        self.download_btn.get_style_context().add_class("suggested-action")
        self.download_btn.connect("clicked", self._on_download_clicked)
        row.pack_start(self.download_btn, False, False, 0)

        box.pack_start(row, False, False, 0)
        self._lockable_controls.extend([self.save_defaults_btn, self.download_btn])
        return box

    def _load_config_into_widgets(self) -> None:
        self.dest_entry.set_text(self.config.destination_dir)
        self.format_combo.set_active_id(self.config.audio_format)
        self.bitrate_combo.set_active_id(self.config.bitrate)
        self.org_combo.set_active_id(self.config.organization_preset)
        self.template_entry.set_text(self.config.active_template())
        self.template_entry.set_sensitive(self.config.organization_preset == "custom")
        self.overwrite_combo.set_active_id(self.config.overwrite_mode)
        self.restrict_combo.set_active_id(self.config.restrict_mode)
        self.threads_spin.set_value(self.config.threads)
        self.auto_retry_check.set_active(self.config.auto_retry_failed)
        self.save_failed_dest_check.set_active(self.config.save_failed_to_destination)
        self.fallback_audio_check.set_active(self.config.extra_audio_fallback)
        self.lrc_check.set_active(self.config.generate_lrc)
        self.playlist_num_check.set_active(self.config.playlist_numbering)

    def _read_widgets_into_config(self) -> AppConfig:
        preset_key = self.org_combo.get_active_id() or "artist_year_album"
        custom_tpl = (
            self.template_entry.get_text().strip()
            if preset_key == "custom"
            else self.config.custom_template
        )
        return AppConfig(
            destination_dir=self.dest_entry.get_text().strip() or DEFAULT_DESTINATION,
            audio_format=self.format_combo.get_active_id() or "mp3",
            bitrate=self.bitrate_combo.get_active_id() or "auto",
            organization_preset=preset_key,
            custom_template=custom_tpl,
            overwrite_mode=self.overwrite_combo.get_active_id() or "skip",
            restrict_mode=self.restrict_combo.get_active_id() or "none",
            threads=int(self.threads_spin.get_value()),
            auto_retry_failed=self.auto_retry_check.get_active(),
            save_failed_to_destination=self.save_failed_dest_check.get_active(),
            generate_lrc=self.lrc_check.get_active(),
            playlist_numbering=self.playlist_num_check.get_active(),
            extra_audio_fallback=self.fallback_audio_check.get_active(),
        )

    def _on_org_preset_changed(self, _combo: Gtk.ComboBoxText) -> None:
        if self._building_ui:
            return
        preset_key = self.org_combo.get_active_id() or "artist_year_album"
        is_custom = preset_key == "custom"
        self.template_entry.set_sensitive(is_custom and not self.is_running)
        if not is_custom and preset_key in PRESET_BY_KEY:
            self._building_ui = True
            self.template_entry.set_text(PRESET_BY_KEY[preset_key]["template"])
            self._building_ui = False
        self._on_setting_changed(None)

    def _on_setting_changed(self, _widget: object) -> None:
        if self._building_ui:
            return
        self.config = self._read_widgets_into_config()
        self._update_preview_and_status()

    def _update_preview_and_status(self) -> None:
        ok, msg = validate_destination_path(self.config.destination_dir)
        if ok:
            self.dest_status_label.set_markup(
                f"<span foreground='#2e7d32'>Destination ready: {GLib.markup_escape_text(msg)}</span>"
            )
        else:
            self.dest_status_label.set_markup(
                f"<span foreground='#c62828'>Warning: {GLib.markup_escape_text(msg)}</span>"
            )
        self.preview_label.set_text(self.config.preview_path())
        self.open_dest_btn.set_tooltip_text(
            f"Open destination folder: {self.config.destination_dir}"
        )

    def _refresh_failed_tree(self) -> None:
        self.failed_store.clear()
        for track in self.failed_queue:
            self.failed_store.append(
                [
                    track.query,
                    track.display_label(),
                    track.album,
                    track.error,
                    str(track.attempts),
                ]
            )
        count = len(self.failed_queue)
        self.failed_tab_label.set_text(f"Failed Downloads ({count})")
        self._update_action_sensitivities()

    def _refresh_playlists_tree(self) -> None:
        self.playlists_store.clear()
        for p in self.playlists:
            preset_lbl = PRESET_BY_KEY.get(p.preset, {}).get("label", p.preset)
            dest_lbl = p.destination or f"(Default: {self.config.destination_dir})"
            self.playlists_store.append(
                [
                    p.name,
                    p.url,
                    preset_lbl,
                    dest_lbl,
                    p.last_synced or "Never",
                ]
            )
        self._update_action_sensitivities()

    def _update_action_sensitivities(self) -> None:
        running = self.is_running
        has_failed = len(self.failed_queue) > 0
        has_playlists = len(self.playlists) > 0

        self.cancel_btn.set_sensitive(running)
        for widget in self._lockable_controls:
            widget.set_sensitive(not running)

        is_custom = (self.org_combo.get_active_id() or "") == "custom"
        self.template_entry.set_sensitive((not running) and is_custom)

        self.retry_all_btn.set_sensitive((not running) and has_failed)
        self.retry_sel_btn.set_sensitive((not running) and has_failed)
        self.edit_failed_btn.set_sensitive((not running) and has_failed)
        self.remove_sel_btn.set_sensitive((not running) and has_failed)
        self.clear_all_btn.set_sensitive((not running) and has_failed)

        self.add_playlist_btn.set_sensitive(not running)
        self.edit_playlist_btn.set_sensitive((not running) and has_playlists)
        self.remove_playlist_btn.set_sensitive((not running) and has_playlists)
        self.sync_sel_btn.set_sensitive((not running) and has_playlists)
        self.sync_all_btn.set_sensitive((not running) and has_playlists)

    def _append_log(self, text: str) -> None:
        end_iter = self.log_buffer.get_end_iter()
        self.log_buffer.insert(end_iter, text + "\n")
        mark = self.log_buffer.create_mark(None, self.log_buffer.get_end_iter(), False)
        self.log_textview.scroll_to_mark(mark, 0.0, True, 0.0, 1.0)

    def _start_pulse_timer(self) -> None:
        self._pulsing_progress = True
        if self._pulse_timer_id is None:
            self._pulse_timer_id = GLib.timeout_add(120, self._pulse_progress_cb)

    def _stop_pulse_timer(self) -> None:
        self._pulsing_progress = False
        if self._pulse_timer_id is not None:
            GLib.source_remove(self._pulse_timer_id)
            self._pulse_timer_id = None

    def _pulse_progress_cb(self) -> bool:
        if not self._pulsing_progress or not self.is_running:
            self._pulse_timer_id = None
            return False
        self.progress_bar.pulse()
        return True

    def _set_running_state(self, running: bool) -> None:
        self.is_running = running
        if running:
            self.rate_limit_bar.hide()
            self._start_pulse_timer()
        else:
            self._stop_pulse_timer()
        self._update_action_sensitivities()

    def _make_runner(self) -> SpotDLRunner:
        return SpotDLRunner(
            on_log=lambda line: GLib.idle_add(self._append_log, line),
            on_status=lambda st: GLib.idle_add(self.status_label.set_text, st),
            on_progress=lambda done, total, label: GLib.idle_add(
                self._update_progress, done, total, label
            ),
            on_rate_limit=lambda line: GLib.idle_add(
                self._show_rate_limit_warning, line
            ),
        )

    def _show_rate_limit_warning(self, _line: str) -> None:
        self.rate_limit_label.set_text(
            "Spotify / YouTube rate limit detected (HTTP 429). Lower threads (1–2) or wait a few minutes before retrying."
        )
        self.rate_limit_bar.show()

    def _notify_completion(self, title: str, body: str) -> None:
        app = self.get_application()
        if app is None:
            return
        try:
            if app.get_is_registered():
                notif = Gio.Notification.new(title)
                notif.set_body(body)
                app.send_notification("spotdl-manager-complete", notif)
        except Exception:
            pass

    @staticmethod
    def _format_summary_text(summary: DownloadSummary) -> str:
        parts = [f"{summary.succeeded_count} downloaded"]
        if summary.skipped_count:
            parts.append(f"{summary.skipped_count} skipped")
        if summary.recovered_on_retry_count:
            parts.append(f"{summary.recovered_on_retry_count} recovered")
        parts.append(f"{len(summary.remaining_failed)} failed")
        return ", ".join(parts)

    def _apply_summary_to_failed_queue(
        self, summary: DownloadSummary, cfg: AppConfig
    ) -> None:
        pruned = prune_failed_tracks(
            self.failed_queue, summary.succeeded_urls, summary.succeeded_items
        )
        if summary.remaining_failed:
            self.failed_queue = merge_failed_tracks(pruned, summary.remaining_failed)
        else:
            self.failed_queue = pruned

        save_failed_queue(
            self.failed_queue,
            destination_dir=cfg.destination_dir,
            save_to_destination=cfg.save_failed_to_destination,
        )
        self._refresh_failed_tree()

    # ---- Button & Menu Callbacks ----

    def _on_paste_clicked(self, _btn: Gtk.Button) -> None:
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        text = clipboard.wait_for_text()
        if not text:
            return
        buf = self.query_textview.get_buffer()
        existing = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False).strip()
        if existing:
            buf.set_text(existing + "\n" + text.strip())
        else:
            buf.set_text(text.strip())

    def _on_clear_input_clicked(self, _btn: Gtk.Button) -> None:
        self.query_textview.get_buffer().set_text("")

    def _on_import_clicked(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileChooserDialog(
            title="Import Playlist/Song List (.txt or .spotdl)",
            parent=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        dialog.add_buttons(
            "Cancel",
            Gtk.ResponseType.CANCEL,
            "Open",
            Gtk.ResponseType.OK,
        )
        if dialog.run() == Gtk.ResponseType.OK:
            fpath = Path(dialog.get_filename())
            buf = self.query_textview.get_buffer()
            if fpath.suffix == ".spotdl":
                buf.set_text(str(fpath))
            else:
                try:
                    content = fpath.read_text(encoding="utf-8", errors="replace").strip()
                    buf.set_text(content)
                except OSError as exc:
                    self._show_error("Failed to read file", str(exc))
        dialog.destroy()

    def _on_dest_quick_pick_clicked(self, btn: Gtk.Button) -> None:
        menu = Gtk.Menu()
        for label, path in list_destination_presets():
            item = Gtk.MenuItem(label=label)
            item.connect("activate", lambda _mi, p=path: self.dest_entry.set_text(p))
            menu.append(item)
        menu.show_all()
        menu.popup_at_widget(
            btn, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, None
        )

    def _on_browse_clicked(self, _btn: Gtk.Button) -> None:
        chosen = self._choose_folder_dialog(
            "Choose Default Music Destination Folder",
            self.dest_entry.get_text().strip() or resolve_default_destination(),
        )
        if chosen:
            self.dest_entry.set_text(chosen)

    def _choose_folder_dialog(self, title: str, initial_path: str) -> Optional[str]:
        dialog = Gtk.FileChooserDialog(
            title=title,
            parent=self,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_buttons(
            "Cancel",
            Gtk.ResponseType.CANCEL,
            "Open",
            Gtk.ResponseType.OK,
        )
        current = Path(initial_path)
        if current.exists():
            dialog.set_current_folder(str(current))
        elif current.parent.exists():
            dialog.set_current_folder(str(current.parent))

        chosen: Optional[str] = None
        if dialog.run() == Gtk.ResponseType.OK:
            chosen = dialog.get_filename()
        dialog.destroy()
        return chosen

    def _on_reset_dest_clicked(self, _btn: Gtk.Button) -> None:
        self.dest_entry.set_text(resolve_default_destination())

    def _on_save_defaults_clicked(self, _btn: Gtk.Button) -> None:
        self.config = self._read_widgets_into_config()
        save_config(self.config, sync_spotdl=True)
        self.status_label.set_text(
            "Saved preferences as default (and synced to spotDL config)."
        )

    def _on_open_destination_clicked(self, _btn: Gtk.Button) -> None:
        dest = Path(self.config.destination_dir)
        target = dest if dest.exists() else dest.parent
        if target.exists():
            subprocess.Popen(["xdg-open", str(target)])
        else:
            self._show_error(
                "Folder Not Found", f"Destination does not exist yet:\n{dest}"
            )

    def _on_check_setup_clicked(self, _btn: Gtk.Button) -> None:
        self.tools_btn.set_sensitive(False)
        self.status_label.set_text("Checking spotdl & ffmpeg setup...")
        dest_dir = self.config.destination_dir
        threading.Thread(
            target=self._check_setup_worker, args=(dest_dir,), daemon=True
        ).start()

    def _check_setup_worker(self, dest_dir: str) -> None:
        spotdl_bin = find_spotdl_binary()
        ffmpeg_bin = find_ffmpeg_binary()
        spotdl_ver = "Not found"
        if spotdl_bin:
            try:
                out = subprocess.check_output(
                    [str(spotdl_bin), "--version"], text=True, timeout=15
                ).strip()
                spotdl_ver = f"{out} ({spotdl_bin})"
            except Exception as exc:  # pragma: no cover
                spotdl_ver = f"Error: {exc}"

        ffmpeg_str = (
            str(ffmpeg_bin) if ffmpeg_bin else "Not found (will offer download)"
        )
        ok_dest, dest_msg = validate_destination_path(dest_dir)
        GLib.idle_add(
            self._show_setup_dialog,
            spotdl_bin,
            ffmpeg_bin,
            spotdl_ver,
            ffmpeg_str,
            dest_dir,
            ok_dest,
            dest_msg,
        )

    def _show_setup_dialog(
        self,
        spotdl_bin: Optional[Path],
        ffmpeg_bin: Optional[Path],
        spotdl_ver: str,
        ffmpeg_str: str,
        dest_dir: str,
        ok_dest: bool,
        dest_msg: str,
    ) -> None:
        self.tools_btn.set_sensitive(True)
        self.status_label.set_text("Setup check complete.")
        msg = (
            f"spotDL: {spotdl_ver}\n"
            f"FFmpeg: {ffmpeg_str}\n"
            f"Default Folder: {dest_dir}\n"
            f"Destination Status: {'Ready' if ok_dest else dest_msg}"
        )
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.OK,
            text="SpotDL Manager Setup Status",
        )
        dialog.format_secondary_text(msg)
        if spotdl_bin and not ffmpeg_bin:
            dialog.add_button("Download FFmpeg Now", Gtk.ResponseType.APPLY)
        resp = dialog.run()
        dialog.destroy()
        if resp == Gtk.ResponseType.APPLY and spotdl_bin:
            threading.Thread(
                target=self._download_ffmpeg_worker, args=(spotdl_bin,), daemon=True
            ).start()

    def _download_ffmpeg_worker(self, spotdl_bin: Path) -> None:
        GLib.idle_add(self._append_log, "[Setup] Downloading FFmpeg via spotdl...")
        try:
            proc = subprocess.Popen(
                [str(spotdl_bin), "--download-ffmpeg"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.rstrip("\r\n")
                if line.strip():
                    GLib.idle_add(self._append_log, line)
            proc.stdout.close()
            rc = proc.wait()
            GLib.idle_add(
                self._append_log,
                f"[Setup] FFmpeg download finished (exit code {rc}).",
            )
            GLib.idle_add(
                self.status_label.set_text,
                "FFmpeg downloaded successfully."
                if rc == 0
                else f"FFmpeg download exited with code {rc}.",
            )
        except OSError as exc:
            GLib.idle_add(self._append_log, f"[Setup] FFmpeg download failed: {exc}")

    def _get_input_queries(self) -> Optional[List[str]]:
        buf = self.query_textview.get_buffer()
        raw_text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        queries = parse_queries(raw_text)
        if not queries:
            self._show_error(
                "No Songs or Playlists Entered",
                "Paste one or more Spotify playlist, album, or track URLs (or song names) first.",
            )
            return None
        return queries

    # ---- Pre-Flight Preview ----

    def _on_preview_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        queries = self._get_input_queries()
        if not queries:
            return

        self.config = self._read_widgets_into_config()
        self._set_running_state(True)
        self.progress_bar.set_text("Fetching track list for preview...")
        self.runner = self._make_runner()
        threading.Thread(
            target=self._preview_worker, args=(queries, self.config), daemon=True
        ).start()

    def _preview_worker(self, queries: List[str], cfg: AppConfig) -> None:
        assert self.runner is not None
        result = self.runner.preview_queries(queries, cfg=cfg, preload=False)
        GLib.idle_add(self._on_preview_finished, result, cfg)

    def _on_preview_finished(self, result: PreviewResult, cfg: AppConfig) -> None:
        self._set_running_state(False)
        if result.cancelled:
            self.progress_bar.set_fraction(0.0)
            self.progress_bar.set_text("Preview cancelled")
            return
        if result.error_message:
            self.progress_bar.set_fraction(0.0)
            self.progress_bar.set_text("Preview Error")
            self._show_error("Preview Error", result.error_message)
            return
        if not result.tracks:
            self.progress_bar.set_fraction(0.0)
            self.progress_bar.set_text("No tracks found")
            self._show_error("No Tracks Found", "No tracks were returned for preview.")
            return

        self.progress_bar.set_fraction(1.0)
        self.progress_bar.set_text(f"Preview ready: {len(result.tracks)} track(s)")
        self._show_preview_dialog(result.tracks, cfg)

    def _show_preview_dialog(
        self, tracks: List[PreviewTrack], cfg: AppConfig
    ) -> None:
        dialog = Gtk.Dialog(
            title=f"Preview Tracks ({len(tracks)} found)",
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
        )
        dialog.set_default_size(800, 500)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dl_btn = dialog.add_button("Download Checked Tracks", Gtk.ResponseType.OK)
        dl_btn.get_style_context().add_class("suggested-action")

        content = dialog.get_content_area()
        content.set_spacing(8)
        content.set_margin_top(10)
        content.set_margin_bottom(10)
        content.set_margin_start(10)
        content.set_margin_end(10)

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        count_lbl = Gtk.Label()
        count_lbl.set_xalign(0.0)
        top_bar.pack_start(count_lbl, True, True, 0)

        sel_all_btn = Gtk.Button(label="Select All")
        unsel_all_btn = Gtk.Button(label="Unselect All")
        top_bar.pack_end(unsel_all_btn, False, False, 0)
        top_bar.pack_end(sel_all_btn, False, False, 0)
        content.pack_start(top_bar, False, False, 0)

        # [checked, title, artist, album, duration, year]
        store = Gtk.ListStore(bool, str, str, str, str, str)
        for t in tracks:
            store.append(
                [True, t.title, t.artist, t.album, t.duration_text, t.year]
            )

        def update_count() -> None:
            checked = sum(1 for row in store if row[0])
            count_lbl.set_text(f"{checked} of {len(tracks)} track(s) selected")
            dl_btn.set_sensitive(checked > 0)

        update_count()

        tree = Gtk.TreeView(model=store)
        toggle_renderer = Gtk.CellRendererToggle()

        def on_toggled(_cell: Gtk.CellRendererToggle, path_str: str) -> None:
            store[path_str][0] = not store[path_str][0]
            update_count()

        toggle_renderer.connect("toggled", on_toggled)
        col_check = Gtk.TreeViewColumn("Get", toggle_renderer, active=0)
        tree.append_column(col_check)

        for title, col_idx, width in [
            ("Title", 1, 220),
            ("Artist", 2, 180),
            ("Album", 3, 180),
            ("Duration", 4, 75),
            ("Year", 5, 60),
        ]:
            renderer = Gtk.CellRendererText()
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            col = Gtk.TreeViewColumn(title, renderer, text=col_idx)
            col.set_resizable(True)
            col.set_min_width(width)
            tree.append_column(col)

        def set_all(val: bool) -> None:
            for row in store:
                row[0] = val
            update_count()

        sel_all_btn.connect("clicked", lambda _b: set_all(True))
        unsel_all_btn.connect("clicked", lambda _b: set_all(False))

        scroll = Gtk.ScrolledWindow()
        scroll.set_shadow_type(Gtk.ShadowType.IN)
        scroll.add(tree)
        content.pack_start(scroll, True, True, 0)
        dialog.show_all()

        resp = dialog.run()
        selected_tracks = [
            tracks[idx] for idx, row in enumerate(store) if row[0]
        ]
        dialog.destroy()

        if resp == Gtk.ResponseType.OK and selected_tracks:
            self._download_selected_preview_tracks(selected_tracks, cfg)

    def _download_selected_preview_tracks(
        self, selected_tracks: List[PreviewTrack], cfg: AppConfig
    ) -> None:
        song_dicts = [t.song_json for t in selected_tracks if t.song_json]
        plain_urls = [
            t.url for t in selected_tracks if not t.song_json and t.url
        ]
        batch_queries: List[str] = []
        if song_dicts:
            ensure_dirs()
            preview_dir = Path(
                tempfile.mkdtemp(prefix="preview_batch_", dir=SESSIONS_DIR)
            )
            batch_file = preview_dir / "selected_tracks.spotdl"
            batch_file.write_text(
                json.dumps(song_dicts, indent=2) + "\n", encoding="utf-8"
            )
            batch_queries.append(str(batch_file))
        batch_queries.extend(plain_urls)
        if batch_queries:
            self._start_download(batch_queries, cfg)

    # ---- Downloads ----

    def _on_download_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        queries = self._get_input_queries()
        if not queries:
            return
        self.config = self._read_widgets_into_config()
        self._start_download(queries, self.config)

    def _start_download(self, queries: List[str], cfg: AppConfig) -> None:
        save_config(cfg, sync_spotdl=True)

        ok, msg = validate_destination_path(cfg.destination_dir)
        if not ok:
            self._show_error("Destination Folder Unavailable", msg)
            return

        self._set_running_state(True)
        self.progress_bar.set_fraction(0.0)
        self.progress_bar.set_text("Starting download...")
        self.runner = self._make_runner()
        threading.Thread(
            target=self._download_worker, args=(queries, cfg), daemon=True
        ).start()

    def _download_worker(self, queries: List[str], cfg: AppConfig) -> None:
        assert self.runner is not None
        summary = self.runner.run_download(queries, cfg)
        GLib.idle_add(self._on_download_finished, summary, cfg)

    def _on_download_finished(self, summary: DownloadSummary, cfg: AppConfig) -> None:
        self._set_running_state(False)
        if summary.error_message:
            self.progress_bar.set_text("Error")
            self.status_label.set_text(summary.error_message)
            self._show_error("Download Error", summary.error_message)
            return

        self._apply_summary_to_failed_queue(summary, cfg)
        if summary.remaining_failed:
            failed_idx = self.notebook.page_num(self.failed_page)
            if failed_idx >= 0:
                self.notebook.set_current_page(failed_idx)

        summary_text = self._format_summary_text(summary)
        self.progress_bar.set_fraction(1.0 if not summary.cancelled else 0.0)
        if summary.cancelled:
            self.progress_bar.set_text(f"Cancelled ({summary_text})")
            self.status_label.set_text(f"Cancelled: {summary_text}")
        else:
            self.progress_bar.set_text(f"Done: {summary_text}")
            self.status_label.set_text(f"Complete: {summary_text}")
            self._notify_completion("SpotDL Manager — Download Complete", summary_text)

    def _on_cancel_clicked(self, _btn: Gtk.Button) -> None:
        if self.runner:
            self.runner.cancel()

    # ---- Failed Downloads Tab ----

    def _on_retry_all_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running or not self.failed_queue:
            return
        self._start_retry(list(self.failed_queue))

    def _on_retry_selected_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running or not self.failed_queue:
            return
        selection = self.failed_tree.get_selection()
        model, paths = selection.get_selected_rows()
        if not paths:
            self._show_error(
                "No Tracks Selected", "Select one or more failed tracks to retry."
            )
            return
        selected_queries = {normalize_spotify_url(model[p][0]) for p in paths}
        subset = [
            t
            for t in self.failed_queue
            if normalize_spotify_url(t.query) in selected_queries
        ]
        self._start_retry(subset)

    def _on_failed_row_activated(
        self, _tree: Gtk.TreeView, path: Gtk.TreePath, _col: Gtk.TreeViewColumn
    ) -> None:
        if self.is_running or not self.failed_queue:
            return
        idx = path.get_indices()[0]
        if 0 <= idx < len(self.failed_queue):
            self._edit_failed_track_at_index(idx)

    def _on_edit_failed_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running or not self.failed_queue:
            return
        selection = self.failed_tree.get_selection()
        _model, paths = selection.get_selected_rows()
        if not paths:
            self._show_error(
                "No Track Selected",
                "Select a failed track to pair a YouTube URL or edit its query.",
            )
            return
        idx = paths[0].get_indices()[0]
        if 0 <= idx < len(self.failed_queue):
            self._edit_failed_track_at_index(idx)

    def _edit_failed_track_at_index(self, idx: int) -> None:
        track = self.failed_queue[idx]
        spotify_url = ""
        if "|" in track.query:
            parts = [p.strip() for p in track.query.split("|", 1)]
            if len(parts) == 2 and "spotify.com" in parts[1]:
                spotify_url = parts[1]
        elif "spotify.com" in track.query:
            spotify_url = track.query.strip()
        elif track.song_json and track.song_json.get("url"):
            spotify_url = str(track.song_json["url"]).strip()

        dialog = Gtk.Dialog(
            title="Fix with YouTube URL / Edit Query",
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
        )
        dialog.set_default_size(620, 260)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Save", Gtk.ResponseType.APPLY)
        retry_btn = dialog.add_button("Save & Retry Now", Gtk.ResponseType.OK)
        retry_btn.get_style_context().add_class("suggested-action")

        content = dialog.get_content_area()
        content.set_spacing(10)
        content.set_margin_top(12)
        content.set_margin_bottom(12)
        content.set_margin_start(12)
        content.set_margin_end(12)

        track_lbl = Gtk.Label()
        track_lbl.set_markup(
            f"<b>Track:</b> {GLib.markup_escape_text(track.display_label())}\n"
            f"<b>Last Error:</b> {GLib.markup_escape_text(track.error)}"
        )
        track_lbl.set_xalign(0.0)
        track_lbl.set_line_wrap(True)
        content.pack_start(track_lbl, False, False, 0)

        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        content.pack_start(grid, True, True, 0)

        q_lbl = Gtk.Label(label="Query / YouTubeURL|SpotifyURL:")
        q_lbl.set_xalign(0.0)
        grid.attach(q_lbl, 0, 0, 1, 1)

        query_entry = Gtk.Entry()
        query_entry.set_hexpand(True)
        query_entry.set_text(track.query)
        grid.attach(query_entry, 1, 0, 1, 1)

        yt_lbl = Gtk.Label(label="Pair YouTube URL (optional):")
        yt_lbl.set_xalign(0.0)
        grid.attach(yt_lbl, 0, 1, 1, 1)

        yt_entry = Gtk.Entry()
        yt_entry.set_hexpand(True)
        yt_entry.set_placeholder_text(
            "https://www.youtube.com/watch?v=... (auto-combines with Spotify URL)"
        )
        if "|" in track.query:
            yt_entry.set_text(track.query.split("|", 1)[0].strip())
        if not spotify_url:
            yt_entry.set_sensitive(False)
            yt_entry.set_placeholder_text(
                "No Spotify URL on this item — edit the Query field directly above"
            )
        grid.attach(yt_entry, 1, 1, 1, 1)

        def on_yt_changed(_entry: Gtk.Entry) -> None:
            yt_val = yt_entry.get_text().strip()
            if spotify_url:
                if yt_val:
                    query_entry.set_text(f"{yt_val}|{spotify_url}")
                else:
                    query_entry.set_text(spotify_url)

        yt_entry.connect("changed", on_yt_changed)
        dialog.show_all()

        resp = dialog.run()
        new_query = query_entry.get_text().strip()
        dialog.destroy()

        if resp not in (Gtk.ResponseType.APPLY, Gtk.ResponseType.OK):
            return
        if not new_query:
            self._show_error("Invalid Query", "Query cannot be empty.")
            return

        if normalize_spotify_url(new_query) != normalize_spotify_url(track.query):
            track.query = new_query
            # Clear cached song_json if query changed so retry passes the edited query
            if track.song_json:
                song_url = normalize_spotify_url(str(track.song_json.get("url") or ""))
                if normalize_spotify_url(new_query) != song_url:
                    track.song_json = None
        else:
            track.query = new_query

        save_failed_queue(
            self.failed_queue,
            destination_dir=self.config.destination_dir,
            save_to_destination=self.config.save_failed_to_destination,
        )
        self._refresh_failed_tree()
        self.status_label.set_text(f"Updated query for '{track.display_label()}'.")

        if resp == Gtk.ResponseType.OK:
            self._start_retry([track])

    def _start_retry(self, subset: List[FailedTrack]) -> None:
        self.config = self._read_widgets_into_config()
        save_config(self.config, sync_spotdl=True)

        self._set_running_state(True)
        self.progress_bar.set_fraction(0.0)
        self.progress_bar.set_text(f"Retrying {len(subset)} failed track(s)...")
        self.runner = self._make_runner()
        threading.Thread(
            target=self._retry_worker, args=(subset, self.config), daemon=True
        ).start()

    def _retry_worker(self, subset: List[FailedTrack], cfg: AppConfig) -> None:
        assert self.runner is not None
        summary = self.runner.retry_failed_tracks(subset, cfg)
        GLib.idle_add(self._on_retry_finished, subset, summary, cfg)

    def _on_retry_finished(
        self, attempted: List[FailedTrack], summary: DownloadSummary, cfg: AppConfig
    ) -> None:
        self._set_running_state(False)
        if summary.error_message:
            self.progress_bar.set_text("Retry Error")
            self._show_error("Retry Error", summary.error_message)
            return

        attempted_keys = {normalize_spotify_url(t.query) for t in attempted}
        still_failed_by_key = {
            normalize_spotify_url(t.query): t for t in summary.remaining_failed
        }

        updated_queue: List[FailedTrack] = []
        for item in self.failed_queue:
            k = normalize_spotify_url(item.query)
            if k not in attempted_keys:
                updated_queue.append(item)
            elif k in still_failed_by_key:
                updated_queue.append(still_failed_by_key[k])

        self.failed_queue = updated_queue
        save_failed_queue(
            self.failed_queue,
            destination_dir=cfg.destination_dir,
            save_to_destination=cfg.save_failed_to_destination,
        )
        self._refresh_failed_tree()
        self.progress_bar.set_fraction(1.0 if not summary.cancelled else 0.0)
        summary_text = (
            f"{summary.recovered_on_retry_count} recovered, "
            f"{len(summary.remaining_failed)} remaining"
        )
        if summary.cancelled:
            self.progress_bar.set_text(f"Retry cancelled: {summary_text}")
        else:
            self.progress_bar.set_text(f"Retry done: {summary_text}")
            self._notify_completion("SpotDL Manager — Retry Complete", summary_text)

    def _on_copy_failed_urls_clicked(self, _btn: Gtk.Button) -> None:
        if not self.failed_queue:
            return
        urls = "\n".join(t.query for t in self.failed_queue)
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(urls, -1)
        self.status_label.set_text(
            f"Copied {len(self.failed_queue)} failed URL(s) to clipboard."
        )

    def _on_open_failed_report_clicked(self, _btn: Gtk.Button) -> None:
        dest_report = (
            Path(self.config.destination_dir)
            / "_Failed_Downloads"
            / "failed_downloads.txt"
        )
        target = dest_report if dest_report.exists() else FAILED_TXT_FILE
        if target.exists():
            subprocess.Popen(["xdg-open", str(target)])
        else:
            self._show_error(
                "No Failed Report", "There are currently no failed downloads recorded."
            )

    def _on_remove_selected_failed_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        selection = self.failed_tree.get_selection()
        model, paths = selection.get_selected_rows()
        if not paths:
            return
        selected_queries = {normalize_spotify_url(model[p][0]) for p in paths}
        self.failed_queue = [
            t
            for t in self.failed_queue
            if normalize_spotify_url(t.query) not in selected_queries
        ]
        save_failed_queue(
            self.failed_queue,
            destination_dir=self.config.destination_dir,
            save_to_destination=self.config.save_failed_to_destination,
        )
        self._refresh_failed_tree()

    def _on_clear_failed_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        self.failed_queue = []
        save_failed_queue(
            self.failed_queue,
            destination_dir=self.config.destination_dir,
            save_to_destination=self.config.save_failed_to_destination,
        )
        self._refresh_failed_tree()

    # ---- Synced Playlists Tab ----

    def _on_add_playlist_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        self._open_playlist_profile_dialog(None)

    def _on_edit_playlist_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running or not self.playlists:
            return
        selection = self.playlists_tree.get_selection()
        _model, paths = selection.get_selected_rows()
        if not paths:
            self._show_error(
                "No Playlist Selected", "Select a playlist profile to edit."
            )
            return
        idx = paths[0].get_indices()[0]
        if 0 <= idx < len(self.playlists):
            self._open_playlist_profile_dialog(self.playlists[idx])

    def _on_playlist_row_activated(
        self, _tree: Gtk.TreeView, path: Gtk.TreePath, _col: Gtk.TreeViewColumn
    ) -> None:
        if self.is_running or not self.playlists:
            return
        idx = path.get_indices()[0]
        if 0 <= idx < len(self.playlists):
            self._open_playlist_profile_dialog(self.playlists[idx])

    def _open_playlist_profile_dialog(
        self, existing: Optional[PlaylistProfile]
    ) -> None:
        dialog = Gtk.Dialog(
            title="Edit Synced Playlist" if existing else "Add Synced Playlist",
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
        )
        dialog.set_default_size(560, 250)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        save_btn = dialog.add_button("Save", Gtk.ResponseType.OK)
        save_btn.get_style_context().add_class("suggested-action")

        content = dialog.get_content_area()
        content.set_spacing(10)
        content.set_margin_top(12)
        content.set_margin_bottom(12)
        content.set_margin_start(12)
        content.set_margin_end(12)

        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        content.pack_start(grid, True, True, 0)

        name_entry = Gtk.Entry()
        name_entry.set_hexpand(True)
        name_entry.set_placeholder_text("e.g. Workout Mix")
        if existing:
            name_entry.set_text(existing.name)

        url_entry = Gtk.Entry()
        url_entry.set_hexpand(True)
        url_entry.set_placeholder_text("https://open.spotify.com/playlist/...")
        if existing:
            url_entry.set_text(existing.url)

        preset_combo = Gtk.ComboBoxText()
        for preset in ORGANIZATION_PRESETS:
            if preset["key"] != "custom":
                preset_combo.append(preset["key"], preset["label"])
        preset_combo.set_active_id(
            existing.preset
            if existing and existing.preset != "custom"
            else (
                self.config.organization_preset
                if self.config.organization_preset != "custom"
                else "artist_year_album"
            )
        )

        dest_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        dest_entry = Gtk.Entry()
        dest_entry.set_hexpand(True)
        dest_entry.set_placeholder_text(
            f"Leave blank to use default ({self.config.destination_dir})"
        )
        if existing and existing.destination:
            dest_entry.set_text(existing.destination)
        browse_btn = Gtk.Button(label="Browse...")
        browse_btn.connect(
            "clicked",
            lambda _b: (
                lambda chosen: dest_entry.set_text(chosen) if chosen else None
            )(
                self._choose_folder_dialog(
                    "Choose Playlist Destination Folder",
                    dest_entry.get_text().strip() or self.config.destination_dir,
                )
            ),
        )
        dest_box.pack_start(dest_entry, True, True, 0)
        dest_box.pack_start(browse_btn, False, False, 0)

        for row_idx, (lbl_text, widget) in enumerate(
            [
                ("Profile Name:", name_entry),
                ("Playlist URL:", url_entry),
                ("Folder Preset:", preset_combo),
                ("Destination:", dest_box),
            ]
        ):
            lbl = Gtk.Label(label=lbl_text)
            lbl.set_xalign(0.0)
            grid.attach(lbl, 0, row_idx, 1, 1)
            grid.attach(widget, 1, row_idx, 1, 1)

        dialog.show_all()
        resp = dialog.run()
        name_val = name_entry.get_text().strip()
        url_val = url_entry.get_text().strip()
        preset_val = preset_combo.get_active_id() or "artist_year_album"
        dest_val = dest_entry.get_text().strip()
        dialog.destroy()

        if resp != Gtk.ResponseType.OK:
            return
        if not name_val or not url_val:
            self._show_error(
                "Missing Fields", "Both Profile Name and Playlist URL are required."
            )
            return

        updated_profile = PlaylistProfile(
            name=name_val,
            url=url_val,
            preset=preset_val,
            destination=dest_val,
            last_synced=existing.last_synced if existing else "",
        )
        self.playlists = upsert_playlist_profile(
            self.playlists,
            updated_profile,
            original_name=existing.name if existing else None,
        )
        save_playlists(self.playlists)
        self._refresh_playlists_tree()

    def _on_remove_playlist_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running or not self.playlists:
            return
        selection = self.playlists_tree.get_selection()
        model, paths = selection.get_selected_rows()
        if not paths:
            return
        names = [model[p][0] for p in paths]
        for name in names:
            self.playlists = remove_playlist_profile(self.playlists, name)
        save_playlists(self.playlists)
        self._refresh_playlists_tree()

    def _on_sync_selected_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running or not self.playlists:
            return
        selection = self.playlists_tree.get_selection()
        model, paths = selection.get_selected_rows()
        if not paths:
            self._show_error(
                "No Playlists Selected", "Select one or more playlists to sync."
            )
            return
        selected_names = {model[p][0] for p in paths}
        targets = [p for p in self.playlists if p.name in selected_names]
        self._start_sync(targets)

    def _on_sync_all_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running or not self.playlists:
            return
        self._start_sync(list(self.playlists))

    def _start_sync(self, targets: List[PlaylistProfile]) -> None:
        self.config = self._read_widgets_into_config()
        save_config(self.config, sync_spotdl=True)

        self._set_running_state(True)
        self.progress_bar.set_fraction(0.0)
        self.progress_bar.set_text(f"Syncing {len(targets)} playlist(s)...")
        self.runner = self._make_runner()
        threading.Thread(
            target=self._sync_worker, args=(targets, self.config), daemon=True
        ).start()

    def _sync_worker(
        self, targets: List[PlaylistProfile], cfg: AppConfig
    ) -> None:
        assert self.runner is not None
        total_dl = 0
        total_skip = 0
        total_rec = 0
        errors: List[str] = []
        cancelled = False

        for profile in targets:
            summary = self.runner.sync_playlist(profile, cfg)
            if summary.error_message:
                errors.append(f"{profile.name}: {summary.error_message}")
                continue
            if summary.cancelled:
                cancelled = True
                break
            total_dl += summary.succeeded_count
            total_skip += summary.skipped_count
            total_rec += summary.recovered_on_retry_count
            profile.last_synced = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            GLib.idle_add(self._on_single_playlist_synced, profile, summary, cfg)

        GLib.idle_add(
            self._on_sync_finished,
            len(targets),
            total_dl,
            total_skip,
            total_rec,
            errors,
            cancelled,
        )

    def _on_single_playlist_synced(
        self, profile: PlaylistProfile, summary: DownloadSummary, cfg: AppConfig
    ) -> None:
        self.playlists = upsert_playlist_profile(self.playlists, profile)
        save_playlists(self.playlists)
        self._refresh_playlists_tree()
        self._apply_summary_to_failed_queue(summary, cfg)

    def _on_sync_finished(
        self,
        count: int,
        total_dl: int,
        total_skip: int,
        total_rec: int,
        errors: List[str],
        cancelled: bool,
    ) -> None:
        self._set_running_state(False)
        if errors:
            self._show_error("Playlist Sync Errors", "\n".join(errors))
        summary_text = (
            f"Synced {count} playlist(s): {total_dl} downloaded, "
            f"{total_skip} skipped, {total_rec} recovered"
        )
        self.progress_bar.set_fraction(1.0 if not cancelled else 0.0)
        if cancelled:
            self.progress_bar.set_text(f"Sync cancelled ({summary_text})")
            self.status_label.set_text("Playlist sync cancelled.")
        else:
            self.progress_bar.set_text(summary_text)
            self.status_label.set_text(summary_text)
            self._notify_completion("SpotDL Manager — Playlist Sync Complete", summary_text)

    # ---- Progress & Errors ----

    def _update_progress(self, done: int, total: int, label: str) -> None:
        if total > 0:
            self._stop_pulse_timer()
            frac = min(1.0, max(0.0, done / total))
            self.progress_bar.set_fraction(frac)
            self.progress_bar.set_text(f"{label} ({done}/{total})")
        else:
            self._start_pulse_timer()
            self.progress_bar.set_text(f"{label}: resolving metadata...")

    def _show_error(self, title: str, message: str) -> None:
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.OK,
            text=title,
        )
        dialog.format_secondary_text(message)
        dialog.run()
        dialog.destroy()


class SpotDLManagerApp(Gtk.Application):
    """GTK Application wrapper."""

    def __init__(self) -> None:
        super().__init__(application_id="org.local.spotdl_manager")

    def do_activate(self) -> None:
        win = self.props.active_window
        if not win:
            win = SpotDLManagerWindow(self)
            win.show_all()
        win.present()


def launch_gui() -> int:
    """Launch the SpotDL Manager GTK 3 desktop application."""
    app = SpotDLManagerApp()
    return app.run(None)
