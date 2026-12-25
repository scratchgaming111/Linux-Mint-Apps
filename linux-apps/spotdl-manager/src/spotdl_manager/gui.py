"""Native GTK 3 desktop interface for SpotDL Manager."""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional
from urllib.parse import unquote, urlsplit

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from .config import (
    AI_BACKENDS,
    APP_ID,
    APP_NAME,
    ARCHIVE_FILE,
    AUDIO_FORMATS,
    AUDIO_PROVIDER_OPTIONS,
    BITRATE_OPTIONS,
    DEFAULT_DESTINATION,
    FAILED_TXT_FILE,
    ORGANIZATION_PRESETS,
    OVERWRITE_OPTIONS,
    PRESET_BY_KEY,
    RESTRICT_OPTIONS,
    SESSIONS_DIR,
    AppConfig,
    DownloadHistoryEntry,
    LibraryStats,
    PlaylistProfile,
    QueueItem,
    append_history,
    clear_history,
    ensure_dirs,
    find_deno_binary,
    find_ffmpeg_binary,
    find_spotdl_binary,
    list_destination_presets,
    load_config,
    load_history,
    load_playlists,
    load_queue_items,
    remove_playlist_profile,
    resolve_default_destination,
    save_config,
    save_playlists,
    save_queue_items,
    scan_music_library,
    upsert_playlist_profile,
    validate_destination_path,
)
from .ai_picker import (
    MAX_AI_SONG_COUNT,
    AIPick,
    AIPickResult,
    ask_ai_for_songs,
    detect_ai_backend,
    parse_ai_song_count,
)
from .runner import (
    DownloadSummary,
    FailedTrack,
    PreviewResult,
    PreviewTrack,
    SpotDLRunner,
    build_youtube_search_url,
    classify_query,
    extract_spotify_url,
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
.queue-box {
    border: 1px solid alpha(@borders, 0.75);
    border-radius: 6px;
    padding: 5px 8px;
    background-color: alpha(@theme_base_color, 0.8);
}
.queue-box-disabled {
    opacity: 0.62;
}
.type-badge {
    border-radius: 4px;
    padding: 2px 7px;
    font-size: 8.5pt;
    font-weight: bold;
    min-width: 74px;
}
.badge-playlist { background-color: rgba(34, 197, 94, 0.20); color: #86efac; }
.badge-album    { background-color: rgba(168, 85, 247, 0.22); color: #d8b4fe; }
.badge-track    { background-color: rgba(56, 189, 248, 0.20); color: #7dd3fc; }
.badge-artist   { background-color: rgba(251, 146, 60, 0.22); color: #fdba74; }
.badge-pair     { background-color: rgba(244, 114, 182, 0.20); color: #f9a8d4; }
.badge-youtube  { background-color: rgba(248, 113, 113, 0.22); color: #fca5a5; }
.badge-file     { background-color: rgba(148, 163, 184, 0.22); color: #cbd5e1; }
.badge-library  { background-color: rgba(45, 212, 191, 0.20); color: #5eead4; }
.badge-search   { background-color: rgba(129, 140, 248, 0.22); color: #a5b4fc; }
.badge-empty    { background-color: rgba(100, 116, 139, 0.22); color: #94a3b8; }
.box-status {
    border-radius: 4px;
    padding: 2px 6px;
    font-size: 8pt;
    font-weight: bold;
}
.status-running { background-color: rgba(245, 158, 11, 0.22); color: #fde68a; }
.status-done    { background-color: rgba(34, 197, 94, 0.22); color: #86efac; }
.status-failed  { background-color: rgba(239, 68, 68, 0.22); color: #fca5a5; }
"""

_BADGE_CLASSES = (
    "badge-playlist",
    "badge-album",
    "badge-track",
    "badge-artist",
    "badge-pair",
    "badge-youtube",
    "badge-file",
    "badge-library",
    "badge-search",
    "badge-empty",
)

_STATUS_CLASSES = ("status-running", "status-done", "status-failed")


class _QueueBoxRow(Gtk.Box):
    """Single interactive queue box widget representing one URL or song query."""

    def __init__(
        self,
        item: QueueItem,
        on_changed: Callable[[], None],
        on_enter: Callable[["_QueueBoxRow"], None],
        on_paste_multi: Callable[["_QueueBoxRow", List[str]], None],
        on_move: Callable[["_QueueBoxRow", int], None],
        on_download_one: Callable[["_QueueBoxRow"], None],
        on_pair_yt: Callable[["_QueueBoxRow"], None],
        on_preview_one: Callable[["_QueueBoxRow"], None],
        on_save_sync: Callable[["_QueueBoxRow"], None],
        on_delete: Callable[["_QueueBoxRow"], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        self._on_changed = on_changed
        self._on_paste_multi = on_paste_multi
        self._updating = False

        self.get_style_context().add_class("queue-box")

        self.check = Gtk.CheckButton()
        self.check.set_active(item.enabled)
        self.check.set_tooltip_text("Include this box when downloading or previewing")
        self.check.connect("toggled", self._handle_toggled)
        self.pack_start(self.check, False, False, 0)

        self.badge = Gtk.Label()
        self.badge.set_xalign(0.5)
        self.badge.get_style_context().add_class("type-badge")
        self.pack_start(self.badge, False, False, 0)

        self.entry = Gtk.Entry()
        self.entry.set_hexpand(True)
        self.entry.set_text(item.query)
        self.entry.set_placeholder_text(
            "Paste Spotify playlist/album/track URL, YouTube|Spotify pair, or 'Artist - Title'..."
        )
        self.entry.set_icon_from_icon_name(
            Gtk.EntryIconPosition.SECONDARY, "edit-clear-symbolic"
        )
        self.entry.set_icon_tooltip_text(
            Gtk.EntryIconPosition.SECONDARY, "Clear text in this box"
        )
        self.entry.connect("icon-press", self._handle_clear_icon)
        self.entry.connect("changed", self._handle_entry_changed)
        self.entry.connect("activate", lambda _e: on_enter(self))
        self.entry.connect("paste-clipboard", self._handle_paste_clipboard)
        self.pack_start(self.entry, True, True, 0)

        self.status_badge = Gtk.Label()
        self.status_badge.set_no_show_all(True)
        self.status_badge.get_style_context().add_class("box-status")
        self.pack_start(self.status_badge, False, False, 0)

        self.up_btn = Gtk.Button.new_from_icon_name(
            "go-up-symbolic", Gtk.IconSize.BUTTON
        )
        self.up_btn.set_tooltip_text("Move box up")
        self.up_btn.connect("clicked", lambda _b: on_move(self, -1))
        self.pack_start(self.up_btn, False, False, 0)

        self.down_btn = Gtk.Button.new_from_icon_name(
            "go-down-symbolic", Gtk.IconSize.BUTTON
        )
        self.down_btn.set_tooltip_text("Move box down")
        self.down_btn.connect("clicked", lambda _b: on_move(self, 1))
        self.pack_start(self.down_btn, False, False, 0)

        self.run_btn = Gtk.Button.new_from_icon_name(
            "media-playback-start-symbolic", Gtk.IconSize.BUTTON
        )
        self.run_btn.set_tooltip_text("Download only this box now")
        self.run_btn.connect("clicked", lambda _b: on_download_one(self))
        self.pack_start(self.run_btn, False, False, 0)

        self.pair_btn = Gtk.Button.new_from_icon_name(
            "insert-link-symbolic", Gtk.IconSize.BUTTON
        )
        self.pair_btn.set_tooltip_text(
            "Pair a YouTube URL with this Spotify link (YouTubeURL|SpotifyURL)"
        )
        self.pair_btn.connect("clicked", lambda _b: on_pair_yt(self))
        self.pack_start(self.pair_btn, False, False, 0)

        self.preview_btn = Gtk.Button.new_from_icon_name(
            "view-list-symbolic", Gtk.IconSize.BUTTON
        )
        self.preview_btn.set_tooltip_text("Preview tracks for this box")
        self.preview_btn.connect("clicked", lambda _b: on_preview_one(self))
        self.pack_start(self.preview_btn, False, False, 0)

        self.sync_btn = Gtk.Button.new_from_icon_name(
            "emblem-synchronizing-symbolic", Gtk.IconSize.BUTTON
        )
        self.sync_btn.set_tooltip_text("Save this playlist to Synced Playlists")
        self.sync_btn.connect("clicked", lambda _b: on_save_sync(self))
        self.pack_start(self.sync_btn, False, False, 0)

        self.delete_btn = Gtk.Button.new_from_icon_name(
            "user-trash-symbolic", Gtk.IconSize.BUTTON
        )
        self.delete_btn.set_tooltip_text("Delete this box")
        self.delete_btn.connect("clicked", lambda _b: on_delete(self))
        self.pack_start(self.delete_btn, False, False, 0)

        self._refresh_visual_state()

    def get_query(self) -> str:
        return self.entry.get_text().strip()

    def is_enabled(self) -> bool:
        return self.check.get_active()

    def to_queue_item(self) -> QueueItem:
        return QueueItem(query=self.entry.get_text().strip(), enabled=self.is_enabled())

    def set_run_status(self, state: str, text: str = "") -> None:
        ctx = self.status_badge.get_style_context()
        for cls in _STATUS_CLASSES:
            ctx.remove_class(cls)
        if not state:
            self.status_badge.hide()
            return
        ctx.add_class(f"status-{state}")
        self.status_badge.set_text(text)
        self.status_badge.show()

    def set_interactive(self, interactive: bool) -> None:
        self.check.set_sensitive(interactive)
        self.entry.set_sensitive(interactive)
        self.up_btn.set_sensitive(interactive)
        self.down_btn.set_sensitive(interactive)
        self.delete_btn.set_sensitive(interactive)
        self._update_button_states(interactive)

    def _update_button_states(self, interactive: bool = True) -> None:
        query = self.get_query()
        kind, _ = classify_query(query)
        has_text = bool(query)
        can_pair = bool(extract_spotify_url(query))
        self.run_btn.set_sensitive(interactive and has_text)
        self.pair_btn.set_sensitive(interactive and can_pair)
        self.preview_btn.set_sensitive(interactive and has_text)
        self.sync_btn.set_sensitive(interactive and kind == "playlist")

    def _refresh_visual_state(self) -> None:
        query = self.get_query()
        kind, label = classify_query(query)
        self.badge.set_text(label)
        ctx = self.badge.get_style_context()
        for cls in _BADGE_CLASSES:
            ctx.remove_class(cls)
        ctx.add_class(f"badge-{kind}")

        box_ctx = self.get_style_context()
        if self.is_enabled():
            box_ctx.remove_class("queue-box-disabled")
        else:
            box_ctx.add_class("queue-box-disabled")

        self._update_button_states(self.entry.get_sensitive())

    def _handle_toggled(self, _chk: Gtk.CheckButton) -> None:
        self._refresh_visual_state()
        if not self._updating:
            self._on_changed()

    def _handle_entry_changed(self, _entry: Gtk.Entry) -> None:
        self.set_run_status("")
        self._refresh_visual_state()
        if not self._updating:
            self._on_changed()

    def _handle_clear_icon(
        self, _entry: Gtk.Entry, _pos: Gtk.EntryIconPosition, _event: Gdk.Event
    ) -> None:
        if self.entry.get_sensitive():
            self.entry.set_text("")
            self.entry.grab_focus()

    def _handle_paste_clipboard(self, entry: Gtk.Entry) -> None:
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        text = clipboard.wait_for_text()
        if not text:
            return
        parsed = parse_queries(text)
        if len(parsed) > 1:
            entry.stop_emission_by_name("paste-clipboard")
            self._on_paste_multi(self, parsed)


class SpotDLManagerWindow(Gtk.ApplicationWindow):
    """Main GTK 3 application window."""

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(1060, 800)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_name(APP_ID)

        self._apply_css()

        ensure_dirs()
        self.config: AppConfig = load_config()
        self.failed_queue: List[FailedTrack] = load_failed_queue()
        self.playlists: List[PlaylistProfile] = load_playlists()
        self.history_entries: List[DownloadHistoryEntry] = load_history()
        self.queue_rows: List[_QueueBoxRow] = []
        self._active_run_rows: List[_QueueBoxRow] = []
        self._session_tracks_count: int = 0
        self.ai_picks: List[AIPick] = []
        self.runner: Optional[SpotDLRunner] = None
        self.is_running: bool = False
        self._building_ui: bool = True
        self._pulsing_progress: bool = False
        self._pulse_timer_id: Optional[int] = None
        self._lockable_controls: List[Gtk.Widget] = []

        self._build_header_bar()
        self._build_main_layout()
        self._load_config_into_widgets()
        self._load_initial_queue_boxes()
        self._refresh_failed_tree()
        self._refresh_playlists_tree()
        self._refresh_history_tree()
        self._update_preview_and_status()
        self.connect("key-press-event", self._on_window_key_press)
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

        self.library_stats_btn = Gtk.Button(label="Library Stats")
        self.library_stats_btn.set_tooltip_text(
            "Scan destination folder for song counts and disk usage"
        )
        self.library_stats_btn.connect("clicked", self._on_library_stats_clicked)
        hb.pack_end(self.library_stats_btn)

        self.tools_btn = Gtk.Button(label="Check Setup")
        self.tools_btn.set_tooltip_text("Check spotdl, ffmpeg, and deno installation")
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

        # Tab 2: AI Song Picker
        self.ai_page = self._build_ai_tab()
        self.notebook.append_page(self.ai_page, Gtk.Label(label="AI Song Picker"))

        # Tab 3: Failed Downloads (Set Aside)
        self.failed_page = self._build_failed_tab()
        self.failed_tab_label = Gtk.Label(label="Failed Downloads (0)")
        self.notebook.append_page(self.failed_page, self.failed_tab_label)

        # Tab 3: Synced Playlists
        self.playlists_page = self._build_playlists_tab()
        self.notebook.append_page(
            self.playlists_page, Gtk.Label(label="Synced Playlists")
        )

        # Tab 4: Session Tracks (live results)
        self.session_page = self._build_session_tracks_tab()
        self.session_tab_label = Gtk.Label(label="Session Tracks (0)")
        self.notebook.append_page(self.session_page, self.session_tab_label)

        # Tab 5: Download History
        self.history_page = self._build_history_tab()
        self.notebook.append_page(
            self.history_page, Gtk.Label(label="History")
        )

        # Tab 6: Activity Log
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

        # 1. Queue Boxes frame (add/delete individual boxes instead of plain text)
        input_frame = Gtk.Frame(
            label="  1. Download Queue Boxes (Playlists, Albums, Tracks, or Song Names)  "
        )
        input_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        input_box.set_margin_top(8)
        input_box.set_margin_bottom(8)
        input_box.set_margin_start(10)
        input_box.set_margin_end(10)
        input_frame.add(input_box)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.add_box_btn = Gtk.Button(label="+ Add Box")
        self.add_box_btn.get_style_context().add_class("suggested-action")
        self.add_box_btn.set_tooltip_text("Add a new empty box for a URL or song query")
        self.add_box_btn.connect("clicked", self._on_add_box_clicked)
        btn_row.pack_start(self.add_box_btn, False, False, 0)

        self.paste_btn = Gtk.Button(label="Paste & Split")
        self.paste_btn.set_tooltip_text(
            "Paste clipboard links or song names and create a box for each"
        )
        self.paste_btn.connect("clicked", self._on_paste_clicked)
        btn_row.pack_start(self.paste_btn, False, False, 0)

        self.bulk_add_btn = Gtk.Button(label="Bulk Add...")
        self.bulk_add_btn.set_tooltip_text(
            "Paste or edit multiple lines at once and add each as a box"
        )
        self.bulk_add_btn.connect("clicked", self._on_bulk_add_clicked)
        btn_row.pack_start(self.bulk_add_btn, False, False, 0)

        self.import_btn = Gtk.Button(label="Import .txt / .spotdl")
        self.import_btn.connect("clicked", self._on_import_clicked)
        btn_row.pack_start(self.import_btn, False, False, 0)

        self.export_btn = Gtk.Button(label="Export .txt")
        self.export_btn.set_tooltip_text("Save current queue boxes to a text file")
        self.export_btn.connect("clicked", self._on_export_queue_clicked)
        btn_row.pack_start(self.export_btn, False, False, 0)

        self.ask_ai_shortcut_btn = Gtk.Button(label="✨ Ask AI")
        self.ask_ai_shortcut_btn.set_tooltip_text(
            "Ask AI to pick a song or playlist and download it"
        )
        self.ask_ai_shortcut_btn.connect("clicked", self._on_ask_ai_shortcut_clicked)
        btn_row.pack_start(self.ask_ai_shortcut_btn, False, False, 0)

        self.preview_btn = Gtk.Button(label="Preview Checked")
        self.preview_btn.set_tooltip_text(
            "Inspect track list for all checked boxes and choose specific tracks"
        )
        self.preview_btn.connect("clicked", self._on_preview_clicked)
        btn_row.pack_end(self.preview_btn, False, False, 0)
        input_box.pack_start(btn_row, False, False, 0)

        boxes_scroll = Gtk.ScrolledWindow()
        boxes_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        boxes_scroll.set_min_content_height(185)
        boxes_scroll.set_shadow_type(Gtk.ShadowType.IN)

        self.boxes_viewport_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.boxes_viewport_box.set_margin_top(6)
        self.boxes_viewport_box.set_margin_bottom(6)
        self.boxes_viewport_box.set_margin_start(6)
        self.boxes_viewport_box.set_margin_end(6)

        self.queue_empty_label = Gtk.Label(
            label="No boxes yet — click '+ Add Box', 'Paste & Split', or 'Bulk Add...' to get started."
        )
        self.queue_empty_label.set_no_show_all(True)
        self.queue_empty_label.get_style_context().add_class("dim-label")
        self.queue_empty_label.set_margin_top(45)
        self.queue_empty_label.set_margin_bottom(45)
        self.boxes_viewport_box.pack_start(self.queue_empty_label, False, False, 0)

        self.queue_boxes_container = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=6
        )
        self.boxes_viewport_box.pack_start(self.queue_boxes_container, False, False, 0)
        boxes_scroll.add(self.boxes_viewport_box)
        boxes_scroll.drag_dest_set(
            Gtk.DestDefaults.ALL,
            [
                Gtk.TargetEntry.new("text/uri-list", 0, 0),
                Gtk.TargetEntry.new("text/plain", 0, 1),
            ],
            Gdk.DragAction.COPY,
        )
        boxes_scroll.connect("drag-data-received", self._on_boxes_drag_data_received)
        input_box.pack_start(boxes_scroll, True, True, 0)

        sub_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.select_all_boxes_btn = Gtk.Button(label="Check All")
        self.select_all_boxes_btn.connect(
            "clicked", lambda _b: self._set_all_boxes_enabled(True)
        )
        sub_row.pack_start(self.select_all_boxes_btn, False, False, 0)

        self.unselect_all_boxes_btn = Gtk.Button(label="Uncheck All")
        self.unselect_all_boxes_btn.connect(
            "clicked", lambda _b: self._set_all_boxes_enabled(False)
        )
        sub_row.pack_start(self.unselect_all_boxes_btn, False, False, 0)

        self.dedupe_boxes_btn = Gtk.Button(label="Deduplicate")
        self.dedupe_boxes_btn.set_tooltip_text(
            "Remove duplicate URLs or queries across boxes"
        )
        self.dedupe_boxes_btn.connect("clicked", self._on_deduplicate_boxes_clicked)
        sub_row.pack_start(self.dedupe_boxes_btn, False, False, 0)

        self.remove_empty_boxes_btn = Gtk.Button(label="Remove Empty")
        self.remove_empty_boxes_btn.connect("clicked", self._on_remove_empty_boxes_clicked)
        sub_row.pack_start(self.remove_empty_boxes_btn, False, False, 0)

        self.clear_input_btn = Gtk.Button(label="Delete All Boxes")
        self.clear_input_btn.connect("clicked", self._on_clear_input_clicked)
        sub_row.pack_start(self.clear_input_btn, False, False, 0)

        self.queue_summary_label = Gtk.Label(label="0 boxes")
        self.queue_summary_label.set_xalign(1.0)
        self.queue_summary_label.get_style_context().add_class("dim-label")
        sub_row.pack_end(self.queue_summary_label, True, True, 0)
        input_box.pack_start(sub_row, False, False, 0)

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
        opt_frame = Gtk.Frame(label="  4. Failed Download Handling, Sources & Options  ")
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

        row_adv = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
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

        rt_lbl = Gtk.Label(label="Retries:")
        row_adv.pack_start(rt_lbl, False, False, 0)
        self.retries_spin = Gtk.SpinButton.new_with_range(0, 10, 1)
        self.retries_spin.connect("value-changed", self._on_setting_changed)
        row_adv.pack_start(self.retries_spin, False, False, 0)

        opt_box.pack_start(row_adv, False, False, 4)

        row_extra = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        self.lrc_check = Gtk.CheckButton(label="Generate .lrc lyrics")
        self.lrc_check.connect("toggled", self._on_setting_changed)
        row_extra.pack_start(self.lrc_check, False, False, 0)

        self.playlist_num_check = Gtk.CheckButton(
            label="Number by playlist order"
        )
        self.playlist_num_check.connect("toggled", self._on_setting_changed)
        row_extra.pack_start(self.playlist_num_check, False, False, 0)

        self.sponsor_block_check = Gtk.CheckButton(
            label="SponsorBlock (skip intros/outros)"
        )
        self.sponsor_block_check.connect("toggled", self._on_setting_changed)
        row_extra.pack_start(self.sponsor_block_check, False, False, 0)

        self.skip_explicit_check = Gtk.CheckButton(label="Skip explicit")
        self.skip_explicit_check.connect("toggled", self._on_setting_changed)
        row_extra.pack_start(self.skip_explicit_check, False, False, 0)
        opt_box.pack_start(row_extra, False, False, 0)

        adv_expander = Gtk.Expander(
            label="Advanced Options (Audio Sources, Archive, M3U Playlist, Scan, Cookies)"
        )
        adv_grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        adv_grid.set_margin_top(6)
        adv_expander.add(adv_grid)

        ap_lbl = Gtk.Label(label="Audio Sources:")
        ap_lbl.set_xalign(0.0)
        adv_grid.attach(ap_lbl, 0, 0, 1, 1)
        self.audio_provider_combo = Gtk.ComboBoxText()
        self.audio_provider_combo.set_hexpand(True)
        for mode_id, mode_label, _providers in AUDIO_PROVIDER_OPTIONS:
            self.audio_provider_combo.append(mode_id, mode_label)
        self.audio_provider_combo.connect("changed", self._on_setting_changed)
        adv_grid.attach(self.audio_provider_combo, 1, 0, 2, 1)

        toggles_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        self.use_archive_check = Gtk.CheckButton(
            label=f"Use download archive ({ARCHIVE_FILE.name})"
        )
        self.use_archive_check.set_tooltip_text(
            f"Skip previously downloaded tracks tracked in {ARCHIVE_FILE}"
        )
        self.use_archive_check.connect("toggled", self._on_setting_changed)
        toggles_row.pack_start(self.use_archive_check, False, False, 0)

        self.generate_m3u_check = Gtk.CheckButton(label="Generate .m3u8 playlist")
        self.generate_m3u_check.connect("toggled", self._on_setting_changed)
        toggles_row.pack_start(self.generate_m3u_check, False, False, 0)

        self.scan_songs_check = Gtk.CheckButton(label="Scan existing files")
        self.scan_songs_check.set_tooltip_text(
            "Scan output directory for already-downloaded songs before downloading"
        )
        self.scan_songs_check.connect("toggled", self._on_setting_changed)
        toggles_row.pack_start(self.scan_songs_check, False, False, 0)
        adv_grid.attach(toggles_row, 0, 1, 3, 1)

        ck_lbl = Gtk.Label(label="Cookie File:")
        ck_lbl.set_xalign(0.0)
        adv_grid.attach(ck_lbl, 0, 2, 1, 1)

        ck_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.cookie_entry = Gtk.Entry()
        self.cookie_entry.set_hexpand(True)
        self.cookie_entry.set_placeholder_text(
            "Optional Netscape cookies.txt for YouTube / YouTube Music auth"
        )
        self.cookie_entry.connect("changed", self._on_setting_changed)
        ck_box.pack_start(self.cookie_entry, True, True, 0)

        self.cookie_browse_btn = Gtk.Button(label="Browse...")
        self.cookie_browse_btn.connect("clicked", self._on_browse_cookie_clicked)
        ck_box.pack_start(self.cookie_browse_btn, False, False, 0)

        self.cookie_clear_btn = Gtk.Button(label="Clear")
        self.cookie_clear_btn.connect(
            "clicked", lambda _b: self.cookie_entry.set_text("")
        )
        ck_box.pack_start(self.cookie_clear_btn, False, False, 0)
        adv_grid.attach(ck_box, 1, 2, 2, 1)

        toggles_row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        self.ytm_data_check = Gtk.CheckButton(
            label="Use YouTube Music metadata (--ytm-data)"
        )
        self.ytm_data_check.connect("toggled", self._on_setting_changed)
        toggles_row2.pack_start(self.ytm_data_check, False, False, 0)

        self.retain_cover_check = Gtk.CheckButton(
            label="Retain track album art in playlists"
        )
        self.retain_cover_check.connect("toggled", self._on_setting_changed)
        toggles_row2.pack_start(self.retain_cover_check, False, False, 0)

        self.preload_urls_check = Gtk.CheckButton(
            label="Preload download URLs"
        )
        self.preload_urls_check.connect("toggled", self._on_setting_changed)
        toggles_row2.pack_start(self.preload_urls_check, False, False, 0)
        adv_grid.attach(toggles_row2, 0, 3, 3, 1)

        px_lbl = Gtk.Label(label="Proxy / yt-dlp:")
        px_lbl.set_xalign(0.0)
        adv_grid.attach(px_lbl, 0, 4, 1, 1)

        net_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.proxy_entry = Gtk.Entry()
        self.proxy_entry.set_hexpand(True)
        self.proxy_entry.set_placeholder_text("Proxy URL (e.g. http://127.0.0.1:8080)")
        self.proxy_entry.connect("changed", self._on_setting_changed)
        net_box.pack_start(self.proxy_entry, True, True, 0)

        self.ytdlp_args_entry = Gtk.Entry()
        self.ytdlp_args_entry.set_hexpand(True)
        self.ytdlp_args_entry.set_placeholder_text("Extra --yt-dlp-args (optional)")
        self.ytdlp_args_entry.connect("changed", self._on_setting_changed)
        net_box.pack_start(self.ytdlp_args_entry, True, True, 0)

        mfn_lbl = Gtk.Label(label="Max filename len:")
        net_box.pack_start(mfn_lbl, False, False, 0)
        self.max_fname_spin = Gtk.SpinButton.new_with_range(0, 255, 5)
        self.max_fname_spin.set_tooltip_text("0 = OS default (no extra limit)")
        self.max_fname_spin.connect("value-changed", self._on_setting_changed)
        net_box.pack_start(self.max_fname_spin, False, False, 0)
        adv_grid.attach(net_box, 1, 4, 2, 1)

        opt_box.pack_start(adv_expander, False, False, 4)

        vbox.pack_start(opt_frame, False, False, 0)

        self._lockable_controls.extend(
            [
                self.add_box_btn,
                self.paste_btn,
                self.bulk_add_btn,
                self.import_btn,
                self.export_btn,
                self.ask_ai_shortcut_btn,
                self.select_all_boxes_btn,
                self.unselect_all_boxes_btn,
                self.dedupe_boxes_btn,
                self.remove_empty_boxes_btn,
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
                self.retries_spin,
                self.auto_retry_check,
                self.save_failed_dest_check,
                self.audio_provider_combo,
                self.lrc_check,
                self.playlist_num_check,
                self.sponsor_block_check,
                self.skip_explicit_check,
                self.use_archive_check,
                self.generate_m3u_check,
                self.scan_songs_check,
                self.cookie_entry,
                self.cookie_browse_btn,
                self.cookie_clear_btn,
                self.ytm_data_check,
                self.retain_cover_check,
                self.preload_urls_check,
                self.proxy_entry,
                self.ytdlp_args_entry,
                self.max_fname_spin,
            ]
        )
        return scrolled

    def _build_ai_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(10)
        box.set_margin_end(10)

        info_lbl = Gtk.Label(
            label=(
                "Describe a mood, genre, artist vibe, or ask AI to pick songs — "
                "enter how many songs to pick (or Auto) and click 'Pick & Download' or 'Pick Songs' to review first."
            )
        )
        info_lbl.set_xalign(0.0)
        info_lbl.set_line_wrap(True)
        box.pack_start(info_lbl, False, False, 0)

        prompt_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.ai_prompt_entry = Gtk.Entry()
        self.ai_prompt_entry.set_hexpand(True)
        self.ai_prompt_entry.set_placeholder_text(
            "e.g. 'Pick a dreamy synthwave song for night driving' or '5 upbeat 2000s workout tracks'"
        )
        self.ai_prompt_entry.connect(
            "activate", lambda _e: self._start_ai_pick(auto_download=False)
        )
        prompt_row.pack_start(self.ai_prompt_entry, True, True, 0)

        cnt_lbl = Gtk.Label(label="Songs:")
        cnt_lbl.set_tooltip_text(
            f"How many songs AI should pick (enter 1–{MAX_AI_SONG_COUNT}, or 'Auto')"
        )
        prompt_row.pack_start(cnt_lbl, False, False, 0)
        self.ai_count_combo = Gtk.ComboBoxText.new_with_entry()
        for cid, clabel in [
            ("auto", "Auto"),
            ("1", "1"),
            ("3", "3"),
            ("5", "5"),
            ("10", "10"),
            ("15", "15"),
            ("20", "20"),
            ("25", "25"),
            ("50", "50"),
        ]:
            self.ai_count_combo.append(cid, clabel)
        self.ai_count_combo.set_active_id("auto")
        count_child = self.ai_count_combo.get_child()
        assert isinstance(count_child, Gtk.Entry)
        self.ai_count_entry: Gtk.Entry = count_child
        self.ai_count_entry.set_width_chars(6)
        self.ai_count_entry.set_max_width_chars(10)
        self.ai_count_entry.set_placeholder_text("Auto")
        self.ai_count_entry.set_tooltip_text(
            f"Enter how many songs to pick (1–{MAX_AI_SONG_COUNT}) or choose Auto"
        )
        self.ai_count_entry.connect(
            "activate", lambda _e: self._start_ai_pick(auto_download=False)
        )
        self.ai_count_entry.connect("changed", self._on_setting_changed)
        self.ai_count_entry.connect("focus-in-event", self._on_ai_count_focus_in)
        prompt_row.pack_start(self.ai_count_combo, False, False, 0)

        self.ai_pick_btn = Gtk.Button(label="Pick Songs")
        self.ai_pick_btn.set_tooltip_text(
            "Ask AI to suggest songs without downloading yet"
        )
        self.ai_pick_btn.connect(
            "clicked", lambda _b: self._start_ai_pick(auto_download=False)
        )
        prompt_row.pack_start(self.ai_pick_btn, False, False, 0)

        self.ai_pick_dl_btn = Gtk.Button(label="Pick & Download")
        self.ai_pick_dl_btn.get_style_context().add_class("suggested-action")
        self.ai_pick_dl_btn.set_tooltip_text(
            "Ask AI to pick song(s) and download immediately"
        )
        self.ai_pick_dl_btn.connect(
            "clicked", lambda _b: self._start_ai_pick(auto_download=True)
        )
        prompt_row.pack_start(self.ai_pick_dl_btn, False, False, 0)
        box.pack_start(prompt_row, False, False, 0)

        chips_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        chips_lbl = Gtk.Label(label="Quick Picks:")
        chips_lbl.get_style_context().add_class("dim-label")
        chips_row.pack_start(chips_lbl, False, False, 0)
        quick_prompts = [
            (
                "Night Drive (1)",
                "Pick 1 atmospheric synthwave or indie electronic song for late-night driving",
                "1",
            ),
            (
                "Chill Lo-Fi (3)",
                "Pick 3 chill instrumental lo-fi or jazzhop study tracks",
                "3",
            ),
            ("Gym Hype (5)", "Pick 5 high-energy workout / gym songs", "5"),
            (
                "90s Classic (1)",
                "Pick 1 iconic 1990s hit song across rock, R&B, or hip-hop",
                "1",
            ),
            (
                "Library Vibe (3)",
                "Pick 3 great songs that fit the vibe of my music library",
                "3",
            ),
            (
                "Surprise Gem (1)",
                "Pick 1 underrated hidden gem song worth discovering",
                "1",
            ),
        ]
        self._ai_chip_buttons: List[Gtk.Button] = []
        for chip_label, chip_prompt, chip_count in quick_prompts:
            cbtn = Gtk.Button(label=chip_label)
            cbtn.connect(
                "clicked",
                lambda _b, p=chip_prompt, c=chip_count: self._on_ai_chip_clicked(
                    p, c
                ),
            )
            chips_row.pack_start(cbtn, False, False, 0)
            self._ai_chip_buttons.append(cbtn)
        box.pack_start(chips_row, False, False, 0)

        opts_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        self.ai_avoid_existing_check = Gtk.CheckButton(
            label="Avoid songs already in my destination library"
        )
        self.ai_avoid_existing_check.connect("toggled", self._on_setting_changed)
        opts_row.pack_start(self.ai_avoid_existing_check, False, False, 0)

        self.ai_match_library_check = Gtk.CheckButton(
            label="Match taste of my existing library"
        )
        self.ai_match_library_check.connect("toggled", self._on_setting_changed)
        opts_row.pack_start(self.ai_match_library_check, False, False, 0)

        self.ai_backend_status_label = Gtk.Label()
        self.ai_backend_status_label.set_xalign(1.0)
        self.ai_backend_status_label.get_style_context().add_class("dim-label")
        opts_row.pack_end(self.ai_backend_status_label, True, True, 0)
        box.pack_start(opts_row, False, False, 0)

        ai_exp = Gtk.Expander(
            label="AI Backend Settings (Antigravity CLI / Local Ollama / OpenAI-compatible API)"
        )
        ai_grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        ai_grid.set_margin_top(6)
        ai_exp.add(ai_grid)

        b_lbl = Gtk.Label(label="AI Backend:")
        b_lbl.set_xalign(0.0)
        ai_grid.attach(b_lbl, 0, 0, 1, 1)
        self.ai_backend_combo = Gtk.ComboBoxText()
        self.ai_backend_combo.set_hexpand(True)
        for bid, blabel in AI_BACKENDS:
            self.ai_backend_combo.append(bid, blabel)
        self.ai_backend_combo.connect("changed", self._on_setting_changed)
        ai_grid.attach(self.ai_backend_combo, 1, 0, 1, 1)

        m_lbl = Gtk.Label(label="Model (optional):")
        m_lbl.set_xalign(0.0)
        ai_grid.attach(m_lbl, 2, 0, 1, 1)
        self.ai_model_entry = Gtk.Entry()
        self.ai_model_entry.set_hexpand(True)
        self.ai_model_entry.set_placeholder_text(
            "Default (gemini-4-hydrogen-low for agy, llama3.2 for Ollama)"
        )
        self.ai_model_entry.connect("changed", self._on_setting_changed)
        ai_grid.attach(self.ai_model_entry, 3, 0, 1, 1)

        u_lbl = Gtk.Label(label="API / Ollama URL:")
        u_lbl.set_xalign(0.0)
        ai_grid.attach(u_lbl, 0, 1, 1, 1)
        self.ai_base_url_entry = Gtk.Entry()
        self.ai_base_url_entry.set_hexpand(True)
        self.ai_base_url_entry.set_placeholder_text("http://127.0.0.1:11434")
        self.ai_base_url_entry.connect("changed", self._on_setting_changed)
        ai_grid.attach(self.ai_base_url_entry, 1, 1, 1, 1)

        k_lbl = Gtk.Label(label="API Key (optional):")
        k_lbl.set_xalign(0.0)
        ai_grid.attach(k_lbl, 2, 1, 1, 1)
        self.ai_api_key_entry = Gtk.Entry()
        self.ai_api_key_entry.set_hexpand(True)
        self.ai_api_key_entry.set_visibility(False)
        self.ai_api_key_entry.set_placeholder_text("Only needed for REST API backend")
        self.ai_api_key_entry.connect("changed", self._on_setting_changed)
        ai_grid.attach(self.ai_api_key_entry, 3, 1, 1, 1)

        box.pack_start(ai_exp, False, False, 0)

        # ListStore: [checked, artist, title, query, reason]
        self.ai_store = Gtk.ListStore(bool, str, str, str, str)
        self.ai_tree = Gtk.TreeView(model=self.ai_store)

        toggle_renderer = Gtk.CellRendererToggle()

        def on_ai_toggled(_cell: Gtk.CellRendererToggle, path_str: str) -> None:
            self.ai_store[path_str][0] = not self.ai_store[path_str][0]
            self._update_action_sensitivities()

        toggle_renderer.connect("toggled", on_ai_toggled)
        self.ai_tree.append_column(
            Gtk.TreeViewColumn("Get", toggle_renderer, active=0)
        )

        for title, col_idx, width in [
            ("Artist", 1, 180),
            ("Title", 2, 210),
            ("spotDL Query", 3, 240),
            ("Why AI Picked It", 4, 300),
        ]:
            renderer = Gtk.CellRendererText()
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            col = Gtk.TreeViewColumn(title, renderer, text=col_idx)
            col.set_resizable(True)
            col.set_min_width(width)
            self.ai_tree.append_column(col)

        scroll = Gtk.ScrolledWindow()
        scroll.set_shadow_type(Gtk.ShadowType.IN)
        scroll.add(self.ai_tree)
        box.pack_start(scroll, True, True, 0)

        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.ai_dl_checked_btn = Gtk.Button(label="Download Checked Picks")
        self.ai_dl_checked_btn.get_style_context().add_class("suggested-action")
        self.ai_dl_checked_btn.connect("clicked", self._on_ai_download_checked_clicked)
        action_row.pack_start(self.ai_dl_checked_btn, False, False, 0)

        self.ai_add_boxes_btn = Gtk.Button(label="Add Checked to Queue Boxes")
        self.ai_add_boxes_btn.connect("clicked", self._on_ai_add_to_boxes_clicked)
        action_row.pack_start(self.ai_add_boxes_btn, False, False, 0)

        self.ai_preview_btn = Gtk.Button(label="Preview on Spotify")
        self.ai_preview_btn.connect("clicked", self._on_ai_preview_clicked)
        action_row.pack_start(self.ai_preview_btn, False, False, 0)

        self.ai_sel_all_btn = Gtk.Button(label="Select All")
        self.ai_sel_all_btn.connect(
            "clicked", lambda _b: self._set_all_ai_picks_checked(True)
        )
        action_row.pack_end(self.ai_sel_all_btn, False, False, 0)

        self.ai_unsel_all_btn = Gtk.Button(label="Unselect All")
        self.ai_unsel_all_btn.connect(
            "clicked", lambda _b: self._set_all_ai_picks_checked(False)
        )
        action_row.pack_end(self.ai_unsel_all_btn, False, False, 0)

        self.ai_clear_btn = Gtk.Button(label="Clear")
        self.ai_clear_btn.connect("clicked", lambda _b: self._clear_ai_picks())
        action_row.pack_end(self.ai_clear_btn, False, False, 0)

        box.pack_start(action_row, False, False, 0)

        self._lockable_controls.extend(
            [
                self.ai_prompt_entry,
                self.ai_count_combo,
                self.ai_pick_btn,
                self.ai_pick_dl_btn,
                self.ai_avoid_existing_check,
                self.ai_match_library_check,
                self.ai_backend_combo,
                self.ai_model_entry,
                self.ai_base_url_entry,
                self.ai_api_key_entry,
                *self._ai_chip_buttons,
            ]
        )
        return box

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

        self.search_yt_failed_btn = Gtk.Button(label="Find on YouTube")
        self.search_yt_failed_btn.set_tooltip_text(
            "Open YouTube search in browser for the selected failed track"
        )
        self.search_yt_failed_btn.connect("clicked", self._on_search_yt_failed_clicked)
        action_row.pack_start(self.search_yt_failed_btn, False, False, 0)

        self.send_failed_boxes_btn = Gtk.Button(label="Send to Boxes")
        self.send_failed_boxes_btn.set_tooltip_text(
            "Add selected failed tracks back into Download Queue Boxes"
        )
        self.send_failed_boxes_btn.connect(
            "clicked", self._on_send_failed_to_boxes_clicked
        )
        action_row.pack_start(self.send_failed_boxes_btn, False, False, 0)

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

        self.preview_playlist_btn = Gtk.Button(label="Preview")
        self.preview_playlist_btn.set_tooltip_text(
            "Preview tracks in selected playlist profile"
        )
        self.preview_playlist_btn.connect("clicked", self._on_preview_playlist_clicked)
        action_row.pack_start(self.preview_playlist_btn, False, False, 0)

        self.queue_playlist_btn = Gtk.Button(label="Add to Boxes")
        self.queue_playlist_btn.set_tooltip_text(
            "Add selected playlist URL(s) to Download Queue Boxes"
        )
        self.queue_playlist_btn.connect("clicked", self._on_queue_playlist_clicked)
        action_row.pack_start(self.queue_playlist_btn, False, False, 0)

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

    def _build_session_tracks_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(10)
        box.set_margin_end(10)

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        info_lbl = Gtk.Label(
            label="Live track results for the current or most recent run:"
        )
        info_lbl.set_xalign(0.0)
        top_row.pack_start(info_lbl, True, True, 0)

        self.session_filter_entry = Gtk.SearchEntry()
        self.session_filter_entry.set_placeholder_text("Filter session tracks...")
        self.session_filter_entry.set_width_chars(24)
        top_row.pack_end(self.session_filter_entry, False, False, 0)
        box.pack_start(top_row, False, False, 0)

        # ListStore: [status_text, track_label, url_or_query, time_str]
        self.session_store = Gtk.ListStore(str, str, str, str)
        self.session_filter_model = self.session_store.filter_new()
        self.session_filter_model.set_visible_func(self._is_session_track_visible)
        self.session_filter_entry.connect(
            "search-changed", lambda _e: self.session_filter_model.refilter()
        )

        self.session_tree = Gtk.TreeView(model=self.session_filter_model)
        self.session_tree.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)

        for title, col_idx, width in [
            ("Status", 0, 110),
            ("Track / Label", 1, 340),
            ("URL / Query", 2, 320),
            ("Time", 3, 90),
        ]:
            renderer = Gtk.CellRendererText()
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            col = Gtk.TreeViewColumn(title, renderer, text=col_idx)
            col.set_resizable(True)
            col.set_min_width(width)
            self.session_tree.append_column(col)

        scroll = Gtk.ScrolledWindow()
        scroll.set_shadow_type(Gtk.ShadowType.IN)
        scroll.add(self.session_tree)
        box.pack_start(scroll, True, True, 0)

        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        copy_btn = Gtk.Button(label="Copy Selected / All URLs")
        copy_btn.connect("clicked", self._on_copy_session_urls_clicked)
        action_row.pack_start(copy_btn, False, False, 0)

        requeue_btn = Gtk.Button(label="Add Selected to Boxes")
        requeue_btn.connect("clicked", self._on_session_add_to_boxes_clicked)
        action_row.pack_start(requeue_btn, False, False, 0)

        clear_btn = Gtk.Button(label="Clear List")
        clear_btn.connect("clicked", lambda _b: self._clear_session_tracks())
        action_row.pack_end(clear_btn, False, False, 0)

        box.pack_start(action_row, False, False, 0)
        return box

    def _build_history_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(10)
        box.set_margin_end(10)

        info_lbl = Gtk.Label(
            label="Recent downloads, retries, and playlist syncs. Select an entry to re-queue its items back into Download Queue Boxes."
        )
        info_lbl.set_xalign(0.0)
        info_lbl.set_line_wrap(True)
        box.pack_start(info_lbl, False, False, 0)

        # ListStore: [timestamp, action, queries_summary, result_summary, destination]
        self.history_store = Gtk.ListStore(str, str, str, str, str)
        self.history_tree = Gtk.TreeView(model=self.history_store)
        self.history_tree.get_selection().set_mode(Gtk.SelectionMode.SINGLE)

        for title, col_idx, width in [
            ("Time", 0, 145),
            ("Action", 1, 90),
            ("Items / Queries", 2, 280),
            ("Result", 3, 210),
            ("Destination", 4, 210),
        ]:
            renderer = Gtk.CellRendererText()
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            col = Gtk.TreeViewColumn(title, renderer, text=col_idx)
            col.set_resizable(True)
            col.set_min_width(width)
            self.history_tree.append_column(col)

        scroll = Gtk.ScrolledWindow()
        scroll.set_shadow_type(Gtk.ShadowType.IN)
        scroll.add(self.history_tree)
        box.pack_start(scroll, True, True, 0)

        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.requeue_hist_btn = Gtk.Button(label="Re-queue Selected to Boxes")
        self.requeue_hist_btn.get_style_context().add_class("suggested-action")
        self.requeue_hist_btn.connect("clicked", self._on_requeue_history_clicked)
        action_row.pack_start(self.requeue_hist_btn, False, False, 0)

        self.open_hist_dest_btn = Gtk.Button(label="Open Destination")
        self.open_hist_dest_btn.connect("clicked", self._on_open_history_dest_clicked)
        action_row.pack_start(self.open_hist_dest_btn, False, False, 0)

        self.clear_hist_btn = Gtk.Button(label="Clear History")
        self.clear_hist_btn.connect("clicked", self._on_clear_history_clicked)
        action_row.pack_end(self.clear_hist_btn, False, False, 0)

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
        self.download_btn.set_tooltip_text(
            "Download checked Queue Boxes, or checked songs in AI Song Picker"
        )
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
        self.retries_spin.set_value(self.config.max_retries)
        self.auto_retry_check.set_active(self.config.auto_retry_failed)
        self.save_failed_dest_check.set_active(self.config.save_failed_to_destination)
        self.audio_provider_combo.set_active_id(self.config.audio_providers_mode)
        self.lrc_check.set_active(self.config.generate_lrc)
        self.playlist_num_check.set_active(self.config.playlist_numbering)
        self.sponsor_block_check.set_active(self.config.sponsor_block)
        self.skip_explicit_check.set_active(self.config.skip_explicit)
        self.use_archive_check.set_active(self.config.use_archive)
        self.generate_m3u_check.set_active(self.config.generate_m3u)
        self.scan_songs_check.set_active(self.config.scan_for_songs)
        self.cookie_entry.set_text(self.config.cookie_file)
        self.ytm_data_check.set_active(self.config.ytm_data)
        self.retain_cover_check.set_active(self.config.playlist_retain_track_cover)
        self.preload_urls_check.set_active(self.config.preload_urls)
        self.proxy_entry.set_text(self.config.proxy)
        self.ytdlp_args_entry.set_text(self.config.yt_dlp_args)
        self.max_fname_spin.set_value(self.config.max_filename_length)
        self.ai_backend_combo.set_active_id(self.config.ai_backend)
        self.ai_model_entry.set_text(self.config.ai_model)
        self.ai_base_url_entry.set_text(self.config.ai_base_url)
        self.ai_api_key_entry.set_text(self.config.ai_api_key)
        self.ai_avoid_existing_check.set_active(self.config.ai_avoid_existing)
        self.ai_match_library_check.set_active(self.config.ai_match_library)
        self._set_ai_count_value(self.config.ai_count)

    def _read_widgets_into_config(self) -> AppConfig:
        preset_key = self.org_combo.get_active_id() or "artist_year_album"
        custom_tpl = (
            self.template_entry.get_text().strip()
            if preset_key == "custom"
            else self.config.custom_template
        )
        provider_mode = self.audio_provider_combo.get_active_id() or "ytm_yt"
        parsed_ai_count, ai_count_err = parse_ai_song_count(self._get_ai_count_raw())
        if ai_count_err:
            ai_count_cfg = self.config.ai_count
        elif parsed_ai_count is None:
            ai_count_cfg = "auto"
        else:
            ai_count_cfg = str(parsed_ai_count)
        return AppConfig(
            destination_dir=self.dest_entry.get_text().strip() or DEFAULT_DESTINATION,
            audio_format=self.format_combo.get_active_id() or "mp3",
            bitrate=self.bitrate_combo.get_active_id() or "auto",
            organization_preset=preset_key,
            custom_template=custom_tpl,
            overwrite_mode=self.overwrite_combo.get_active_id() or "skip",
            restrict_mode=self.restrict_combo.get_active_id() or "none",
            threads=int(self.threads_spin.get_value()),
            max_retries=int(self.retries_spin.get_value()),
            auto_retry_failed=self.auto_retry_check.get_active(),
            save_failed_to_destination=self.save_failed_dest_check.get_active(),
            generate_lrc=self.lrc_check.get_active(),
            playlist_numbering=self.playlist_num_check.get_active(),
            extra_audio_fallback=(provider_mode != "ytm_only"),
            audio_providers_mode=provider_mode,
            sponsor_block=self.sponsor_block_check.get_active(),
            skip_explicit=self.skip_explicit_check.get_active(),
            use_archive=self.use_archive_check.get_active(),
            generate_m3u=self.generate_m3u_check.get_active(),
            scan_for_songs=self.scan_songs_check.get_active(),
            cookie_file=self.cookie_entry.get_text().strip(),
            ytm_data=self.ytm_data_check.get_active(),
            playlist_retain_track_cover=self.retain_cover_check.get_active(),
            preload_urls=self.preload_urls_check.get_active(),
            proxy=self.proxy_entry.get_text().strip(),
            yt_dlp_args=self.ytdlp_args_entry.get_text().strip(),
            max_filename_length=int(self.max_fname_spin.get_value()),
            ai_backend=self.ai_backend_combo.get_active_id() or "auto",
            ai_model=self.ai_model_entry.get_text().strip(),
            ai_base_url=self.ai_base_url_entry.get_text().strip() or "http://127.0.0.1:11434",
            ai_api_key=self.ai_api_key_entry.get_text().strip(),
            ai_avoid_existing=self.ai_avoid_existing_check.get_active(),
            ai_match_library=self.ai_match_library_check.get_active(),
            ai_count=ai_count_cfg,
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
        _b_key, b_desc = detect_ai_backend(self.config)
        self.ai_backend_status_label.set_text(f"AI: {b_desc}")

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

    def _refresh_history_tree(self) -> None:
        self.history_store.clear()
        for entry in self.history_entries:
            q_summary = (
                entry.queries[0]
                if len(entry.queries) == 1
                else f"{len(entry.queries)} item(s): {entry.queries[0]}"
                if entry.queries
                else "(none)"
            )
            res_parts = [f"{entry.succeeded_count} dl"]
            if entry.skipped_count:
                res_parts.append(f"{entry.skipped_count} skip")
            if entry.recovered_count:
                res_parts.append(f"{entry.recovered_count} rec")
            if entry.failed_count:
                res_parts.append(f"{entry.failed_count} fail")
            if entry.cancelled:
                res_parts.append("cancelled")
            self.history_store.append(
                [
                    entry.timestamp,
                    entry.action,
                    q_summary,
                    ", ".join(res_parts),
                    entry.destination,
                ]
            )
        self._update_action_sensitivities()

    def _update_action_sensitivities(self) -> None:
        running = self.is_running
        has_failed = len(self.failed_queue) > 0
        has_playlists = len(self.playlists) > 0
        has_history = len(self.history_entries) > 0

        self.cancel_btn.set_sensitive(running)
        for widget in self._lockable_controls:
            widget.set_sensitive(not running)
        for row in self.queue_rows:
            row.set_interactive(not running)

        is_custom = (self.org_combo.get_active_id() or "") == "custom"
        self.template_entry.set_sensitive((not running) and is_custom)

        self.retry_all_btn.set_sensitive((not running) and has_failed)
        self.retry_sel_btn.set_sensitive((not running) and has_failed)
        self.edit_failed_btn.set_sensitive((not running) and has_failed)
        self.search_yt_failed_btn.set_sensitive(has_failed)
        self.send_failed_boxes_btn.set_sensitive((not running) and has_failed)
        self.remove_sel_btn.set_sensitive((not running) and has_failed)
        self.clear_all_btn.set_sensitive((not running) and has_failed)

        self.add_playlist_btn.set_sensitive(not running)
        self.edit_playlist_btn.set_sensitive((not running) and has_playlists)
        self.remove_playlist_btn.set_sensitive((not running) and has_playlists)
        self.sync_sel_btn.set_sensitive((not running) and has_playlists)
        self.sync_all_btn.set_sensitive((not running) and has_playlists)
        self.preview_playlist_btn.set_sensitive((not running) and has_playlists)
        self.queue_playlist_btn.set_sensitive((not running) and has_playlists)

        self.requeue_hist_btn.set_sensitive((not running) and has_history)
        self.open_hist_dest_btn.set_sensitive(has_history)
        self.clear_hist_btn.set_sensitive((not running) and has_history)

        has_ai_picks = len(self.ai_picks) > 0
        any_ai_checked = any(bool(row[0]) for row in self.ai_store)
        self.ai_dl_checked_btn.set_sensitive((not running) and any_ai_checked)
        self.ai_add_boxes_btn.set_sensitive((not running) and any_ai_checked)
        self.ai_preview_btn.set_sensitive((not running) and any_ai_checked)
        self.ai_sel_all_btn.set_sensitive((not running) and has_ai_picks)
        self.ai_unsel_all_btn.set_sensitive((not running) and has_ai_picks)
        self.ai_clear_btn.set_sensitive((not running) and has_ai_picks)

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
            on_track_event=lambda kind, label, url: GLib.idle_add(
                self._on_track_event, kind, label, url
            ),
        )

    def _clear_session_tracks(self) -> None:
        self.session_store.clear()
        self._session_tracks_count = 0
        self.session_tab_label.set_text("Session Tracks (0)")

    def _is_session_track_visible(
        self, model: Gtk.TreeModel, it: Gtk.TreeIter, _data: object
    ) -> bool:
        needle = self.session_filter_entry.get_text().strip().lower()
        if not needle:
            return True
        haystack = " ".join(str(model[it][c] or "") for c in (0, 1, 2)).lower()
        return needle in haystack

    def _on_track_event(self, kind: str, label: str, url: str = "") -> None:
        status_map = {
            "downloaded": "Downloaded",
            "skipped": "Skipped",
            "failed": "Failed",
        }
        status_text = status_map.get(kind, kind.title())
        now_str = datetime.now().strftime("%H:%M:%S")
        self.session_store.append([status_text, label, url or label, now_str])
        self._session_tracks_count += 1
        self.session_tab_label.set_text(
            f"Session Tracks ({self._session_tracks_count})"
        )
        if kind == "downloaded":
            self.status_label.set_text(f"Downloaded: {label}")
        elif kind == "skipped":
            self.status_label.set_text(f"Skipped existing: {label}")

    def _on_copy_session_urls_clicked(self, _btn: Gtk.Button) -> None:
        selection = self.session_tree.get_selection()
        model, paths = selection.get_selected_rows()
        if paths:
            urls = [str(model[p][2]) for p in paths if model[p][2]]
        else:
            urls = [str(row[2]) for row in self.session_store if row[2]]
        if not urls:
            return
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text("\n".join(urls), -1)
        self.status_label.set_text(f"Copied {len(urls)} item(s) to clipboard.")

    def _on_session_add_to_boxes_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        selection = self.session_tree.get_selection()
        model, paths = selection.get_selected_rows()
        if not paths:
            self._show_error(
                "No Session Tracks Selected",
                "Select one or more tracks in Session Tracks to add as queue boxes.",
            )
            return
        queries = [str(model[p][2]) for p in paths if model[p][2]]
        added = self._add_queries_as_boxes(queries, deduplicate=True)
        self.notebook.set_current_page(0)
        self.status_label.set_text(f"Added {added} track(s) to queue boxes.")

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

    # ---- Queue Boxes Management ----

    def _load_initial_queue_boxes(self) -> None:
        items = load_queue_items()
        if not items:
            items = [QueueItem(query="", enabled=True)]
        for item in items:
            self._add_queue_box(item, focus=False, persist=False)
        self._refresh_queue_ui_state(persist=False)

    def _add_queue_box(
        self,
        item: Optional[QueueItem] = None,
        insert_after: Optional[_QueueBoxRow] = None,
        focus: bool = True,
        persist: bool = True,
    ) -> _QueueBoxRow:
        row = _QueueBoxRow(
            item=item or QueueItem(query="", enabled=True),
            on_changed=lambda: self._refresh_queue_ui_state(persist=True),
            on_enter=self._on_box_enter,
            on_paste_multi=self._on_box_paste_multi,
            on_move=self._on_box_move,
            on_download_one=self._on_box_download_one,
            on_pair_yt=self._on_box_pair_yt,
            on_preview_one=self._on_box_preview_one,
            on_save_sync=self._on_box_save_sync,
            on_delete=self._on_box_delete,
        )
        if insert_after is not None and insert_after in self.queue_rows:
            idx = self.queue_rows.index(insert_after) + 1
            self.queue_rows.insert(idx, row)
            self.queue_boxes_container.pack_start(row, False, False, 0)
            self.queue_boxes_container.reorder_child(row, idx)
        else:
            self.queue_rows.append(row)
            self.queue_boxes_container.pack_start(row, False, False, 0)
        row.show_all()
        row.set_interactive(not self.is_running)
        if focus:
            row.entry.grab_focus()
        if persist:
            self._refresh_queue_ui_state(persist=True)
        return row

    def _on_box_delete(self, row: _QueueBoxRow) -> None:
        if self.is_running or row not in self.queue_rows:
            return
        self.queue_rows.remove(row)
        self.queue_boxes_container.remove(row)
        row.destroy()
        self._refresh_queue_ui_state(persist=True)

    def _on_box_move(self, row: _QueueBoxRow, delta: int) -> None:
        if self.is_running or row not in self.queue_rows:
            return
        idx = self.queue_rows.index(row)
        new_idx = idx + delta
        if new_idx < 0 or new_idx >= len(self.queue_rows):
            return
        self.queue_rows[idx], self.queue_rows[new_idx] = (
            self.queue_rows[new_idx],
            self.queue_rows[idx],
        )
        self.queue_boxes_container.reorder_child(row, new_idx)
        self._refresh_queue_ui_state(persist=True)

    def _on_box_download_one(self, row: _QueueBoxRow) -> None:
        if self.is_running:
            return
        q = row.get_query()
        if not q:
            return
        parsed = parse_queries(q)
        if not parsed:
            return
        self.config = self._read_widgets_into_config()
        self._start_download(parsed, self.config, active_rows=[row])

    def _on_deduplicate_boxes_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        seen = set()
        removed = 0
        for row in list(self.queue_rows):
            q = row.get_query()
            if not q:
                continue
            norm = normalize_spotify_url(q)
            if norm in seen:
                self.queue_rows.remove(row)
                self.queue_boxes_container.remove(row)
                row.destroy()
                removed += 1
            else:
                seen.add(norm)
        self._refresh_queue_ui_state(persist=True)
        self.status_label.set_text(
            f"Removed {removed} duplicate box(es)."
            if removed
            else "No duplicate queue boxes found."
        )

    def _on_boxes_drag_data_received(
        self,
        _widget: Gtk.Widget,
        _context: Gdk.DragContext,
        _x: int,
        _y: int,
        selection: Gtk.SelectionData,
        _info: int,
        _timestamp: int,
    ) -> None:
        if self.is_running:
            return
        collected: List[str] = []
        uris = selection.get_uris()
        if uris:
            for uri in uris:
                if uri.startswith("file://"):
                    fpath = Path(unquote(urlsplit(uri).path))
                    if fpath.suffix == ".spotdl":
                        collected.append(str(fpath))
                    elif fpath.is_file():
                        try:
                            collected.extend(
                                parse_queries(
                                    fpath.read_text(encoding="utf-8", errors="replace")
                                )
                            )
                        except OSError:
                            pass
                else:
                    collected.extend(parse_queries(uri))
        else:
            text = selection.get_text()
            if text:
                collected.extend(parse_queries(text))

        if collected:
            added = self._add_queries_as_boxes(collected, deduplicate=True)
            self.status_label.set_text(f"Dropped {added} new queue box(es).")

    def _on_window_key_press(
        self, _widget: Gtk.Widget, event: Gdk.EventKey
    ) -> bool:
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        keyval = event.keyval
        if keyval == Gdk.KEY_Escape and self.is_running:
            self._on_cancel_clicked(self.cancel_btn)
            return True
        if ctrl and keyval in (Gdk.KEY_n, Gdk.KEY_N) and not self.is_running:
            self.notebook.set_current_page(0)
            self._on_add_box_clicked(self.add_box_btn)
            return True
        if ctrl and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and not self.is_running:
            self._on_download_clicked(self.download_btn)
            return True
        if ctrl and keyval in (Gdk.KEY_p, Gdk.KEY_P) and not self.is_running:
            self._on_preview_clicked(self.preview_btn)
            return True
        return False

    def _on_box_enter(self, row: _QueueBoxRow) -> None:
        if self.is_running:
            return
        self._add_queue_box(QueueItem(query="", enabled=True), insert_after=row, focus=True)

    def _on_box_paste_multi(self, row: _QueueBoxRow, queries: List[str]) -> None:
        if self.is_running or not queries:
            return
        if not row.get_query():
            row._updating = True
            row.entry.set_text(queries[0])
            row._updating = False
            row._refresh_visual_state()
            remaining = queries[1:]
        else:
            remaining = queries

        existing_norm = {
            normalize_spotify_url(r.get_query())
            for r in self.queue_rows
            if r.get_query()
        }
        anchor = row
        added = 0
        for q in remaining:
            norm = normalize_spotify_url(q)
            if norm in existing_norm:
                continue
            existing_norm.add(norm)
            anchor = self._add_queue_box(
                QueueItem(query=q, enabled=True),
                insert_after=anchor,
                focus=False,
                persist=False,
            )
            added += 1
        self._refresh_queue_ui_state(persist=True)
        self.status_label.set_text(
            f"Split pasted text into {added + (1 if remaining != queries else 0)} queue box(es)."
        )

    def _on_box_pair_yt(self, row: _QueueBoxRow) -> None:
        if self.is_running:
            return
        query = row.get_query()
        sp_url = extract_spotify_url(query)
        if not sp_url:
            return
        current_yt = query.split("|", 1)[0].strip() if "|" in query else ""

        dialog = Gtk.Dialog(
            title="Pair YouTube URL with Box",
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
        )
        dialog.set_default_size(560, 170)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        ok_btn = dialog.add_button("Apply Pair", Gtk.ResponseType.OK)
        ok_btn.get_style_context().add_class("suggested-action")

        content = dialog.get_content_area()
        content.set_spacing(8)
        content.set_margin_top(12)
        content.set_margin_bottom(12)
        content.set_margin_start(12)
        content.set_margin_end(12)

        lbl = Gtk.Label()
        lbl.set_markup(
            f"<b>Spotify Link:</b> {GLib.markup_escape_text(sp_url)}"
        )
        lbl.set_xalign(0.0)
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        content.pack_start(lbl, False, False, 0)

        yt_entry = Gtk.Entry()
        yt_entry.set_hexpand(True)
        yt_entry.set_text(current_yt)
        yt_entry.set_placeholder_text(
            "https://www.youtube.com/watch?v=... (leave empty to keep Spotify-only)"
        )
        yt_entry.connect("activate", lambda _e: dialog.response(Gtk.ResponseType.OK))
        content.pack_start(yt_entry, False, False, 0)
        dialog.show_all()

        resp = dialog.run()
        yt_val = yt_entry.get_text().strip()
        dialog.destroy()
        if resp != Gtk.ResponseType.OK:
            return

        new_val = f"{yt_val}|{sp_url}" if yt_val else sp_url
        row.entry.set_text(new_val)

    def _on_box_preview_one(self, row: _QueueBoxRow) -> None:
        if self.is_running:
            return
        q = row.get_query()
        if not q:
            return
        self._start_preview([q])

    def _on_box_save_sync(self, row: _QueueBoxRow) -> None:
        if self.is_running:
            return
        q = row.get_query()
        if not q:
            return
        self._open_playlist_profile_dialog(None, prefill_url=q)

    def _add_queries_as_boxes(
        self, queries: List[str], deduplicate: bool = True
    ) -> int:
        if not queries:
            return 0
        # Remove single trailing empty box before appending new items
        if len(self.queue_rows) == 1 and not self.queue_rows[0].get_query():
            only_row = self.queue_rows.pop()
            self.queue_boxes_container.remove(only_row)
            only_row.destroy()

        existing_norm = {
            normalize_spotify_url(r.get_query())
            for r in self.queue_rows
            if r.get_query()
        }
        added = 0
        for q in queries:
            clean = q.strip()
            if not clean:
                continue
            norm = normalize_spotify_url(clean)
            if deduplicate and norm in existing_norm:
                continue
            existing_norm.add(norm)
            self._add_queue_box(
                QueueItem(query=clean, enabled=True), focus=False, persist=False
            )
            added += 1

        if not self.queue_rows:
            self._add_queue_box(QueueItem(query="", enabled=True), focus=False, persist=False)
        self._refresh_queue_ui_state(persist=True)
        return added

    def _refresh_queue_ui_state(self, persist: bool = True) -> None:
        total = len(self.queue_rows)
        enabled = sum(1 for r in self.queue_rows if r.is_enabled())
        ready = sum(1 for r in self.queue_rows if r.is_enabled() and r.get_query())

        if total == 0:
            self.queue_empty_label.show()
            self.queue_summary_label.set_text("0 boxes")
        else:
            self.queue_empty_label.hide()
            self.queue_summary_label.set_text(
                f"{total} box(es) • {enabled} checked • {ready} ready"
            )

        if persist and not self._building_ui:
            save_queue_items([r.to_queue_item() for r in self.queue_rows])

    def _set_all_boxes_enabled(self, val: bool) -> None:
        if self.is_running:
            return
        for row in self.queue_rows:
            row._updating = True
            row.check.set_active(val)
            row._updating = False
            row._refresh_visual_state()
        self._refresh_queue_ui_state(persist=True)

    def _on_add_box_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        self._add_queue_box(QueueItem(query="", enabled=True), focus=True, persist=True)

    def _on_remove_empty_boxes_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        to_remove = [r for r in self.queue_rows if not r.get_query()]
        for r in to_remove:
            self.queue_rows.remove(r)
            self.queue_boxes_container.remove(r)
            r.destroy()
        self._refresh_queue_ui_state(persist=True)

    # ---- Button & Menu Callbacks ----

    def _on_paste_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        text = clipboard.wait_for_text()
        if not text:
            return
        parsed = parse_queries(text)
        if not parsed:
            self.status_label.set_text("Clipboard did not contain valid links or queries.")
            return
        added = self._add_queries_as_boxes(parsed, deduplicate=True)
        self.status_label.set_text(
            f"Added {added} new box(es) from clipboard."
            if added
            else "All clipboard items are already in your queue boxes."
        )

    def _on_bulk_add_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        dialog = Gtk.Dialog(
            title="Bulk Add Links / Songs as Boxes",
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
        )
        dialog.set_default_size(620, 340)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        add_btn = dialog.add_button("Add as Individual Boxes", Gtk.ResponseType.OK)
        add_btn.get_style_context().add_class("suggested-action")

        content = dialog.get_content_area()
        content.set_spacing(8)
        content.set_margin_top(10)
        content.set_margin_bottom(10)
        content.set_margin_start(10)
        content.set_margin_end(10)

        lbl = Gtk.Label(
            label="Paste one or more URLs or 'Artist - Title' queries (one per line). Each item becomes its own box:"
        )
        lbl.set_xalign(0.0)
        lbl.set_line_wrap(True)
        content.pack_start(lbl, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_shadow_type(Gtk.ShadowType.IN)
        tv = Gtk.TextView()
        tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        tv.set_top_margin(6)
        tv.set_bottom_margin(6)
        tv.set_left_margin(6)
        tv.set_right_margin(6)
        scroll.add(tv)
        content.pack_start(scroll, True, True, 0)
        dialog.show_all()

        resp = dialog.run()
        buf = tv.get_buffer()
        raw = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        dialog.destroy()
        if resp != Gtk.ResponseType.OK:
            return

        parsed = parse_queries(raw)
        if not parsed:
            return
        added = self._add_queries_as_boxes(parsed, deduplicate=True)
        self.status_label.set_text(f"Added {added} queue box(es) from bulk input.")

    def _on_clear_input_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        for row in list(self.queue_rows):
            self.queue_boxes_container.remove(row)
            row.destroy()
        self.queue_rows.clear()
        self._refresh_queue_ui_state(persist=True)

    def _on_import_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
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
            if fpath.suffix == ".spotdl":
                added = self._add_queries_as_boxes([str(fpath)], deduplicate=True)
                self.status_label.set_text(
                    f"Added batch file box: {fpath.name}" if added else "Batch file already in queue."
                )
            else:
                try:
                    content = fpath.read_text(encoding="utf-8", errors="replace")
                    parsed = parse_queries(content)
                    added = self._add_queries_as_boxes(parsed, deduplicate=True)
                    self.status_label.set_text(
                        f"Imported {added} box(es) from {fpath.name}."
                    )
                except OSError as exc:
                    self._show_error("Failed to read file", str(exc))
        dialog.destroy()

    def _on_export_queue_clicked(self, _btn: Gtk.Button) -> None:
        queries = [r.get_query() for r in self.queue_rows if r.get_query()]
        if not queries:
            self._show_error(
                "Nothing to Export", "Add at least one non-empty queue box first."
            )
            return
        dialog = Gtk.FileChooserDialog(
            title="Export Queue Boxes to Text File",
            parent=self,
            action=Gtk.FileChooserAction.SAVE,
        )
        dialog.add_buttons(
            "Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.OK
        )
        dialog.set_do_overwrite_confirmation(True)
        dialog.set_current_name("spotdl-queue.txt")
        if dialog.run() == Gtk.ResponseType.OK:
            target = Path(dialog.get_filename())
            try:
                target.write_text("\n".join(queries) + "\n", encoding="utf-8")
                self.status_label.set_text(
                    f"Exported {len(queries)} box(es) to {target.name}."
                )
            except OSError as exc:
                self._show_error("Export Failed", str(exc))
        dialog.destroy()

    def _on_browse_cookie_clicked(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileChooserDialog(
            title="Select Netscape Cookies File (cookies.txt)",
            parent=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        dialog.add_buttons(
            "Cancel", Gtk.ResponseType.CANCEL, "Open", Gtk.ResponseType.OK
        )
        if dialog.run() == Gtk.ResponseType.OK:
            self.cookie_entry.set_text(dialog.get_filename() or "")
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

    def _on_library_stats_clicked(self, _btn: Gtk.Button) -> None:
        self.library_stats_btn.set_sensitive(False)
        self.status_label.set_text("Scanning destination music library...")
        dest_dir = self.config.destination_dir
        threading.Thread(
            target=self._library_stats_worker, args=(dest_dir,), daemon=True
        ).start()

    def _library_stats_worker(self, dest_dir: str) -> None:
        stats = scan_music_library(dest_dir)
        GLib.idle_add(self._show_library_stats_dialog, dest_dir, stats)

    def _show_library_stats_dialog(self, dest_dir: str, stats: LibraryStats) -> None:
        self.library_stats_btn.set_sensitive(True)
        self.status_label.set_text("Library scan complete.")
        if not stats.exists:
            self._show_error(
                "Destination Folder Not Found",
                f"Cannot scan library because destination does not exist yet:\n{dest_dir}",
            )
            return

        fmt_lines = ", ".join(
            f"{k.upper()}: {v}"
            for k, v in sorted(stats.by_format.items(), key=lambda kv: (-kv[1], kv[0]))
        ) or "None"
        msg = (
            f"Folder: {dest_dir}\n"
            f"Audio Tracks: {stats.total_files}\n"
            f"Total Size: {stats.formatted_size()}\n"
            f"Subfolders: {stats.total_folders}\n"
            f"Lyrics (.lrc): {stats.lrc_count}\n"
            f"Formats: {fmt_lines}"
        )
        dialog = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.OK,
            text="Music Library Summary",
        )
        dialog.format_secondary_text(msg)
        dialog.run()
        dialog.destroy()

    def _on_check_setup_clicked(self, _btn: Gtk.Button) -> None:
        self.tools_btn.set_sensitive(False)
        self.status_label.set_text("Checking spotdl, ffmpeg, deno & library setup...")
        dest_dir = self.config.destination_dir
        threading.Thread(
            target=self._check_setup_worker, args=(dest_dir,), daemon=True
        ).start()

    def _check_setup_worker(self, dest_dir: str) -> None:
        spotdl_bin = find_spotdl_binary()
        ffmpeg_bin = find_ffmpeg_binary()
        deno_bin = find_deno_binary()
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
        deno_str = str(deno_bin) if deno_bin else "Not found (optional for YouTube JS)"
        ok_dest, dest_msg = validate_destination_path(dest_dir)
        stats = scan_music_library(dest_dir) if ok_dest else LibraryStats(exists=False)
        _ai_key, ai_desc = detect_ai_backend(self.config)
        GLib.idle_add(
            self._show_setup_dialog,
            spotdl_bin,
            ffmpeg_bin,
            deno_bin,
            spotdl_ver,
            ffmpeg_str,
            deno_str,
            ai_desc,
            dest_dir,
            ok_dest,
            dest_msg,
            stats,
        )

    def _show_setup_dialog(
        self,
        spotdl_bin: Optional[Path],
        ffmpeg_bin: Optional[Path],
        deno_bin: Optional[Path],
        spotdl_ver: str,
        ffmpeg_str: str,
        deno_str: str,
        ai_desc: str,
        dest_dir: str,
        ok_dest: bool,
        dest_msg: str,
        stats: LibraryStats,
    ) -> None:
        self.tools_btn.set_sensitive(True)
        self.status_label.set_text("Setup check complete.")
        lib_line = (
            f"{stats.total_files} track(s) ({stats.formatted_size()})"
            if stats.exists
            else "Not created yet"
        )
        msg = (
            f"spotDL: {spotdl_ver}\n"
            f"FFmpeg: {ffmpeg_str}\n"
            f"Deno: {deno_str}\n"
            f"AI Backend: {ai_desc}\n"
            f"Default Folder: {dest_dir}\n"
            f"Destination Status: {'Ready' if ok_dest else dest_msg}\n"
            f"Library: {lib_line}"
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
        if spotdl_bin and not deno_bin:
            dialog.add_button("Download Deno Now", Gtk.ResponseType.YES)
        resp = dialog.run()
        dialog.destroy()
        if resp == Gtk.ResponseType.APPLY and spotdl_bin:
            threading.Thread(
                target=self._download_tool_worker,
                args=(spotdl_bin, "--download-ffmpeg", "FFmpeg"),
                daemon=True,
            ).start()
        elif resp == Gtk.ResponseType.YES and spotdl_bin:
            threading.Thread(
                target=self._download_tool_worker,
                args=(spotdl_bin, "--download-deno", "Deno"),
                daemon=True,
            ).start()

    def _download_tool_worker(
        self, spotdl_bin: Path, flag: str, tool_name: str
    ) -> None:
        GLib.idle_add(self._append_log, f"[Setup] Downloading {tool_name} via spotdl...")
        try:
            proc = subprocess.Popen(
                [str(spotdl_bin), flag],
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
                f"[Setup] {tool_name} download finished (exit code {rc}).",
            )
            GLib.idle_add(
                self.status_label.set_text,
                f"{tool_name} downloaded successfully."
                if rc == 0
                else f"{tool_name} download exited with code {rc}.",
            )
        except OSError as exc:
            GLib.idle_add(
                self._append_log, f"[Setup] {tool_name} download failed: {exc}"
            )

    def _get_input_queries(self, show_error: bool = True) -> Optional[List[str]]:
        raw_queries = [
            r.get_query()
            for r in self.queue_rows
            if r.is_enabled() and r.get_query()
        ]
        queries: List[str] = []
        seen = set()
        for q in raw_queries:
            for parsed in parse_queries(q):
                if parsed not in seen:
                    seen.add(parsed)
                    queries.append(parsed)

        if not queries:
            if show_error:
                self._show_error(
                    "No Checked Boxes Ready",
                    "Add a box with a Spotify URL or song name and make sure its checkbox is checked.",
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
        self._start_preview(queries)

    def _start_preview(self, queries: List[str]) -> None:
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
        dialog.set_default_size(860, 540)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        add_boxes_btn = dialog.add_button("Add Checked as Boxes", Gtk.ResponseType.APPLY)
        dl_btn = dialog.add_button("Download Checked Tracks", Gtk.ResponseType.OK)
        dl_btn.get_style_context().add_class("suggested-action")

        content = dialog.get_content_area()
        content.set_spacing(8)
        content.set_margin_top(10)
        content.set_margin_bottom(10)
        content.set_margin_start(10)
        content.set_margin_end(10)

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        search_entry = Gtk.SearchEntry()
        search_entry.set_placeholder_text("Filter by title, artist, or album...")
        search_entry.set_width_chars(28)
        top_bar.pack_start(search_entry, False, False, 0)

        count_lbl = Gtk.Label()
        count_lbl.set_xalign(0.0)
        top_bar.pack_start(count_lbl, True, True, 0)

        sel_all_btn = Gtk.Button(label="Select Visible")
        unsel_all_btn = Gtk.Button(label="Unselect Visible")
        top_bar.pack_end(unsel_all_btn, False, False, 0)
        top_bar.pack_end(sel_all_btn, False, False, 0)
        content.pack_start(top_bar, False, False, 0)

        # [checked, title, artist, album, duration, year]
        store = Gtk.ListStore(bool, str, str, str, str, str)
        for t in tracks:
            store.append(
                [True, t.title, t.artist, t.album, t.duration_text, t.year]
            )

        filter_model = store.filter_new()

        def is_row_visible(model: Gtk.TreeModel, it: Gtk.TreeIter, _data: object) -> bool:
            needle = search_entry.get_text().strip().lower()
            if not needle:
                return True
            haystack = " ".join(
                str(model[it][col] or "") for col in (1, 2, 3, 5)
            ).lower()
            return needle in haystack

        filter_model.set_visible_func(is_row_visible)

        def update_count() -> None:
            checked = sum(1 for row in store if row[0])
            count_lbl.set_text(f"{checked} of {len(tracks)} track(s) selected")
            dl_btn.set_sensitive(checked > 0)
            add_boxes_btn.set_sensitive(checked > 0)

        update_count()
        search_entry.connect("search-changed", lambda _e: filter_model.refilter())

        tree = Gtk.TreeView(model=filter_model)
        toggle_renderer = Gtk.CellRendererToggle()

        def on_toggled(_cell: Gtk.CellRendererToggle, path_str: str) -> None:
            filter_path = Gtk.TreePath.new_from_string(path_str)
            child_path = filter_model.convert_path_to_child_path(filter_path)
            if child_path is not None:
                store[child_path][0] = not store[child_path][0]
                update_count()

        toggle_renderer.connect("toggled", on_toggled)
        col_check = Gtk.TreeViewColumn("Get", toggle_renderer, active=0)
        tree.append_column(col_check)

        for title, col_idx, width in [
            ("Title", 1, 230),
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

        def set_visible(val: bool) -> None:
            it = filter_model.get_iter_first()
            while it is not None:
                child_it = filter_model.convert_iter_to_child_iter(it)
                store[child_it][0] = val
                it = filter_model.iter_next(it)
            update_count()

        sel_all_btn.connect("clicked", lambda _b: set_visible(True))
        unsel_all_btn.connect("clicked", lambda _b: set_visible(False))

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
        elif resp == Gtk.ResponseType.APPLY and selected_tracks:
            queries_to_add = [
                t.url or f"{t.artist} - {t.title}".strip(" -")
                for t in selected_tracks
                if t.url or t.title
            ]
            added = self._add_queries_as_boxes(queries_to_add, deduplicate=True)
            self.status_label.set_text(
                f"Added {added} track(s) from preview as individual queue boxes."
            )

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

        current_page = self.notebook.get_nth_page(self.notebook.get_current_page())
        if current_page is self.ai_page:
            ai_queries = self._selected_ai_queries()
            if ai_queries:
                self.config = self._read_widgets_into_config()
                self._start_download(ai_queries, self.config)
                return
            if self.ai_picks:
                self._show_error(
                    "No Picked Songs Checked",
                    "Check one or more picked songs in the AI Song Picker list to download.",
                )
                return
            if self.ai_prompt_entry.get_text().strip():
                self._show_error(
                    "No Picked Songs Yet",
                    "Click 'Pick Songs' first to see song picks, or click 'Pick & Download'.",
                )
                return

        queries = self._get_input_queries(show_error=False)
        if not queries:
            ai_queries = self._selected_ai_queries()
            if ai_queries:
                self.config = self._read_widgets_into_config()
                self._start_download(ai_queries, self.config)
                return
            self._show_error(
                "No Checked Boxes Ready",
                "Add a box with a Spotify URL or song name and make sure its checkbox is checked.",
            )
            return
        active_rows = [
            r for r in self.queue_rows if r.is_enabled() and r.get_query()
        ]
        self.config = self._read_widgets_into_config()
        self._start_download(queries, self.config, active_rows=active_rows)

    def _start_download(
        self,
        queries: List[str],
        cfg: AppConfig,
        active_rows: Optional[List[_QueueBoxRow]] = None,
    ) -> None:
        save_config(cfg, sync_spotdl=True)

        ok, msg = validate_destination_path(cfg.destination_dir)
        if not ok:
            self._show_error("Destination Folder Unavailable", msg)
            return

        self._clear_session_tracks()
        for r in self.queue_rows:
            r.set_run_status("")
        self._active_run_rows = list(active_rows or [])
        for r in self._active_run_rows:
            r.set_run_status("running", "Running")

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
        GLib.idle_add(self._on_download_finished, queries, summary, cfg)

    def _record_history(
        self,
        action: str,
        queries: List[str],
        summary: DownloadSummary,
        destination: str,
    ) -> None:
        entry = DownloadHistoryEntry(
            timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            action=action,
            queries=list(queries),
            destination=destination,
            succeeded_count=summary.succeeded_count,
            skipped_count=summary.skipped_count,
            recovered_count=summary.recovered_on_retry_count,
            failed_count=len(summary.remaining_failed),
            cancelled=summary.cancelled,
            sample_tracks=summary.succeeded_items[:10],
        )
        self.history_entries = append_history(entry)
        self._refresh_history_tree()

    def _on_download_finished(
        self, queries: List[str], summary: DownloadSummary, cfg: AppConfig
    ) -> None:
        self._set_running_state(False)
        if summary.error_message:
            for r in self._active_run_rows:
                r.set_run_status("failed", "Error")
            self._active_run_rows = []
            self.progress_bar.set_text("Error")
            self.status_label.set_text(summary.error_message)
            self._show_error("Download Error", summary.error_message)
            return

        failed_norm = {normalize_spotify_url(f.query) for f in summary.remaining_failed}
        for r in self._active_run_rows:
            if summary.cancelled:
                r.set_run_status("")
            elif normalize_spotify_url(r.get_query()) in failed_norm:
                r.set_run_status("failed", "Failed")
            elif summary.remaining_failed and len(self._active_run_rows) == 1:
                r.set_run_status("failed", f"{len(summary.remaining_failed)} failed")
            else:
                r.set_run_status("done", "Done")
        self._active_run_rows = []

        self._apply_summary_to_failed_queue(summary, cfg)
        self._record_history("Download", queries, summary, cfg.destination_dir)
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

        yt_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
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
        yt_box.pack_start(yt_entry, True, True, 0)

        paste_yt_btn = Gtk.Button(label="Paste YT")
        paste_yt_btn.set_sensitive(bool(spotify_url))
        paste_yt_btn.connect(
            "clicked",
            lambda _b: (
                lambda t: yt_entry.set_text(t.strip()) if t and t.strip() else None
            )(Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text()),
        )
        yt_box.pack_start(paste_yt_btn, False, False, 0)

        search_yt_btn = Gtk.Button(label="Search YouTube")
        search_yt_btn.connect(
            "clicked",
            lambda _b: subprocess.Popen(
                ["xdg-open", build_youtube_search_url(track.display_label())]
            ),
        )
        yt_box.pack_start(search_yt_btn, False, False, 0)
        grid.attach(yt_box, 1, 1, 1, 1)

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

        self._clear_session_tracks()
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
        self._record_history(
            "Retry",
            [t.query for t in attempted],
            summary,
            cfg.destination_dir,
        )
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

    def _on_search_yt_failed_clicked(self, _btn: Gtk.Button) -> None:
        if not self.failed_queue:
            return
        selection = self.failed_tree.get_selection()
        _model, paths = selection.get_selected_rows()
        if not paths:
            self._show_error(
                "No Track Selected",
                "Select a failed track to search for it on YouTube.",
            )
            return
        idx = paths[0].get_indices()[0]
        if 0 <= idx < len(self.failed_queue):
            track = self.failed_queue[idx]
            subprocess.Popen(["xdg-open", build_youtube_search_url(track.display_label())])

    def _on_send_failed_to_boxes_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running or not self.failed_queue:
            return
        selection = self.failed_tree.get_selection()
        model, paths = selection.get_selected_rows()
        if not paths:
            self._show_error(
                "No Tracks Selected",
                "Select one or more failed tracks to send to Queue Boxes.",
            )
            return
        queries = [str(model[p][0]) for p in paths if model[p][0]]
        added = self._add_queries_as_boxes(queries, deduplicate=True)
        self.notebook.set_current_page(0)
        self.status_label.set_text(
            f"Sent {added} failed track(s) to Download Queue Boxes."
        )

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
        self, existing: Optional[PlaylistProfile], prefill_url: str = ""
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
        elif prefill_url:
            url_entry.set_text(prefill_url)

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

    def _on_preview_playlist_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running or not self.playlists:
            return
        selection = self.playlists_tree.get_selection()
        model, paths = selection.get_selected_rows()
        if not paths:
            self._show_error(
                "No Playlist Selected", "Select a playlist profile to preview."
            )
            return
        urls = [str(model[p][1]) for p in paths if model[p][1]]
        if urls:
            self._start_preview(urls)

    def _on_queue_playlist_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running or not self.playlists:
            return
        selection = self.playlists_tree.get_selection()
        model, paths = selection.get_selected_rows()
        if not paths:
            self._show_error(
                "No Playlist Selected",
                "Select one or more playlist profiles to add to Queue Boxes.",
            )
            return
        urls = [str(model[p][1]) for p in paths if model[p][1]]
        added = self._add_queries_as_boxes(urls, deduplicate=True)
        self.notebook.set_current_page(0)
        self.status_label.set_text(
            f"Added {added} synced playlist(s) to Download Queue Boxes."
        )

    def _start_sync(self, targets: List[PlaylistProfile]) -> None:
        self.config = self._read_widgets_into_config()
        save_config(self.config, sync_spotdl=True)

        self._clear_session_tracks()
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
        self._record_history(
            f"Sync: {profile.name}",
            [profile.url],
            summary,
            profile.destination or cfg.destination_dir,
        )

    # ---- History Tab ----

    def _on_requeue_history_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running or not self.history_entries:
            return
        selection = self.history_tree.get_selection()
        _model, paths = selection.get_selected_rows()
        if not paths:
            self._show_error(
                "No History Entry Selected",
                "Select a history entry to re-add its queries as queue boxes.",
            )
            return
        idx = paths[0].get_indices()[0]
        if 0 <= idx < len(self.history_entries):
            entry = self.history_entries[idx]
            added = self._add_queries_as_boxes(entry.queries, deduplicate=True)
            self.notebook.set_current_page(0)
            self.status_label.set_text(
                f"Re-queued {added} item(s) into Download Queue Boxes."
                if added
                else "Those items are already present in Download Queue Boxes."
            )

    def _on_open_history_dest_clicked(self, _btn: Gtk.Button) -> None:
        if not self.history_entries:
            return
        selection = self.history_tree.get_selection()
        _model, paths = selection.get_selected_rows()
        if not paths:
            return
        idx = paths[0].get_indices()[0]
        if 0 <= idx < len(self.history_entries):
            dest = Path(self.history_entries[idx].destination)
            target = dest if dest.exists() else dest.parent
            if target.exists():
                subprocess.Popen(["xdg-open", str(target)])
            else:
                self._show_error(
                    "Folder Not Found", f"Destination folder does not exist:\n{dest}"
                )

    def _on_clear_history_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        clear_history()
        self.history_entries = []
        self._refresh_history_tree()
        self.status_label.set_text("Download history cleared.")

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

    # ---- AI Song Picker ----

    def _on_ask_ai_shortcut_clicked(self, _btn: Gtk.Button) -> None:
        ai_idx = self.notebook.page_num(self.ai_page)
        if ai_idx >= 0:
            self.notebook.set_current_page(ai_idx)
        self.ai_prompt_entry.grab_focus()

    def _on_ai_count_focus_in(self, _entry: Gtk.Entry, _event: object) -> bool:
        def _select_auto_if_focused() -> bool:
            if (
                self.ai_count_entry.has_focus()
                and self.ai_count_entry.get_text().strip().lower() == "auto"
            ):
                self.ai_count_entry.select_region(0, -1)
            return False

        GLib.idle_add(_select_auto_if_focused)
        return False

    def _get_ai_count_raw(self) -> str:
        return self.ai_count_entry.get_text().strip()

    def _set_ai_count_value(self, value: str) -> None:
        norm = (value or "").strip()
        if not norm or norm.lower() == "auto":
            self.ai_count_combo.set_active_id("auto")
            return
        if self.ai_count_combo.set_active_id(norm):
            return
        self.ai_count_entry.set_text(norm)

    def _on_ai_chip_clicked(self, prompt_text: str, count_id: str) -> None:
        if self.is_running:
            return
        self.ai_prompt_entry.set_text(prompt_text)
        self._set_ai_count_value(count_id)
        if "music library" in prompt_text.lower():
            self.ai_match_library_check.set_active(True)
        self._start_ai_pick(auto_download=False)

    def _start_ai_pick(self, auto_download: bool) -> None:
        if self.is_running:
            return
        prompt_text = self.ai_prompt_entry.get_text().strip()
        if not prompt_text:
            self._show_error(
                "No AI Request Entered",
                "Type what kind of song or playlist you want the AI to pick first.",
            )
            self.ai_prompt_entry.grab_focus()
            return

        count_val, count_err = parse_ai_song_count(self._get_ai_count_raw())
        if count_err:
            self._show_error("Invalid Song Count", count_err)
            self.ai_count_entry.grab_focus()
            return

        self.config = self._read_widgets_into_config()
        save_config(self.config, sync_spotdl=False)

        count_desc = f"{count_val} song(s)" if count_val is not None else "Auto"
        self._set_running_state(True)
        self.progress_bar.set_fraction(0.0)
        self.progress_bar.set_text("Asking AI to pick songs...")
        self.status_label.set_text("Asking AI to pick songs...")
        self._append_log(f"[AI Picker] Request ({count_desc}): {prompt_text}")

        threading.Thread(
            target=self._ai_pick_worker,
            args=(prompt_text, count_val, self.config, auto_download),
            daemon=True,
        ).start()

    def _ai_pick_worker(
        self,
        prompt_text: str,
        count_val: Optional[int],
        cfg: AppConfig,
        auto_download: bool,
    ) -> None:
        result = ask_ai_for_songs(
            user_request=prompt_text,
            cfg=cfg,
            count=count_val,
            on_status=lambda st: GLib.idle_add(self.status_label.set_text, st),
        )
        GLib.idle_add(self._on_ai_pick_finished, result, cfg, auto_download)

    def _on_ai_pick_finished(
        self, result: AIPickResult, cfg: AppConfig, auto_download: bool
    ) -> None:
        self._set_running_state(False)
        if result.error_message:
            self.progress_bar.set_fraction(0.0)
            self.progress_bar.set_text("AI Pick Error")
            self.status_label.set_text(result.error_message)
            self._append_log(f"[AI Picker] Error: {result.error_message}")
            self._show_error("AI Song Picker Error", result.error_message)
            return

        self.ai_picks = list(result.picks)
        self._refresh_ai_tree()

        for p in self.ai_picks:
            why = f" — {p.reason}" if p.reason else ""
            self._append_log(f"[AI Picker] Picked: {p.query}{why}")

        self.progress_bar.set_fraction(1.0)
        self.progress_bar.set_text(
            f"AI picked {len(self.ai_picks)} song(s) ({result.backend_used})"
        )
        if auto_download:
            self.status_label.set_text(
                f"AI ({result.model_used or result.backend_used}) picked {len(self.ai_picks)} song(s)."
            )
            queries = [p.query for p in self.ai_picks if p.query]
            if queries:
                self._start_download(queries, cfg)
        else:
            ai_idx = self.notebook.page_num(self.ai_page)
            if ai_idx >= 0:
                self.notebook.set_current_page(ai_idx)
            self.status_label.set_text(
                f"AI ({result.model_used or result.backend_used}) picked {len(self.ai_picks)} song(s) — click 'Download Songs' to download."
            )

    def _refresh_ai_tree(self) -> None:
        self.ai_store.clear()
        for p in self.ai_picks:
            self.ai_store.append([True, p.artist, p.title, p.query, p.reason])
        self._update_action_sensitivities()

    def _clear_ai_picks(self) -> None:
        if self.is_running:
            return
        self.ai_picks = []
        self._refresh_ai_tree()

    def _set_all_ai_picks_checked(self, val: bool) -> None:
        if self.is_running:
            return
        for row in self.ai_store:
            row[0] = val
        self._update_action_sensitivities()

    def _selected_ai_queries(self) -> List[str]:
        return [str(row[3]).strip() for row in self.ai_store if row[0] and str(row[3]).strip()]

    def _on_ai_download_checked_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        queries = self._selected_ai_queries()
        if not queries:
            return
        self.config = self._read_widgets_into_config()
        self._start_download(queries, self.config)

    def _on_ai_add_to_boxes_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        queries = self._selected_ai_queries()
        if not queries:
            return
        added = self._add_queries_as_boxes(queries, deduplicate=True)
        self.notebook.set_current_page(0)
        self.status_label.set_text(
            f"Added {added} AI pick(s) as Download Queue Boxes."
        )

    def _on_ai_preview_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_running:
            return
        queries = self._selected_ai_queries()
        if not queries:
            return
        self._start_preview(queries)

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
