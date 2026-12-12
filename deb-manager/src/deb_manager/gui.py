"""Native GTK 3 desktop interface for Deb Manager."""

from __future__ import annotations

import subprocess
import threading
import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from .config import (
    APP_ID,
    APP_NAME,
    DEFAULT_INBOX_DIR,
    DEFAULT_PROJECTS_DIR,
    AppConfig,
    ensure_dirs,
    load_config,
    remove_watched_folder,
    save_config,
)
from .installer import (
    ActionResult,
    CleanupResult,
    UrlRefreshResult,
    cleanup_older_builds,
    download_deb_from_url,
    import_local_paths,
    install_deb_packages,
    refresh_tracked_urls,
    remove_packages,
    simulate_install_packages,
)
from .scanner import (
    _RELATION_SORT_ORDER,
    RELATION_INCOMPATIBLE_ARCH,
    RELATION_NOT_INSTALLED,
    RELATION_OLDER,
    RELATION_UP_TO_DATE,
    RELATION_UPDATE,
    DebPackageInfo,
    ScanResult,
    compare_versions,
    get_deb_full_details,
    scan_deb_packages,
)

# ListStore columns
COL_SELECTED = 0
COL_PACKAGE = 1
COL_AVAILABLE = 2
COL_INSTALLED = 3
COL_STATUS_MARKUP = 4
COL_ARCH = 5
COL_LOCATION = 6
COL_PATH_STR = 7
COL_RECOMMENDED = 8
COL_RELATION = 9
COL_SUMMARY = 10


def _format_display_path(path: Path) -> str:
    """Shorten paths under /home/linux/Projects for compact table display."""
    projects = Path(DEFAULT_PROJECTS_DIR)
    try:
        rel = path.resolve().relative_to(projects.resolve())
        return f"Projects/{rel}"
    except (OSError, ValueError):
        return str(path)


def _status_markup(pkg: DebPackageInfo) -> str:
    """Return Pango markup badge for recommendation status."""
    text = GLib.markup_escape_text(pkg.status_label())
    if pkg.is_older_variant:
        return f"<span foreground='#616161'>{text}</span>"
    if pkg.relation == RELATION_INCOMPATIBLE_ARCH:
        return f"<span foreground='#c62828' weight='bold'>{text}</span>"
    if pkg.relation == RELATION_UPDATE:
        return f"<span foreground='#e65100' weight='bold'>{text}</span>"
    if pkg.relation == RELATION_NOT_INSTALLED:
        return f"<span foreground='#1565c0' weight='bold'>{text}</span>"
    if pkg.relation == RELATION_UP_TO_DATE:
        return f"<span foreground='#2e7d32'>{text}</span>"
    return f"<span foreground='#616161'>{text}</span>"


def parse_dropped_uris(raw_uris: str) -> tuple[List[Path], List[str]]:
    """Split dropped text/uri-list or text payload into local Paths and HTTP(S) URLs."""
    local_paths: List[Path] = []
    urls: List[str] = []
    for line in raw_uris.splitlines():
        item = line.strip()
        if not item or item.startswith("#"):
            continue
        parsed = urllib.parse.urlparse(item)
        if parsed.scheme == "file":
            local_path = urllib.parse.unquote(parsed.path)
            if local_path:
                local_paths.append(Path(local_path))
        elif parsed.scheme in ("http", "https") and parsed.netloc:
            urls.append(item)
        elif item.startswith("/") or item.startswith("~/"):
            local_paths.append(Path(item).expanduser())
    return local_paths, urls


class DebManagerWindow(Gtk.ApplicationWindow):
    """Main GTK 3 application window."""

    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(1040, 740)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_name("deb-manager")

        ensure_dirs()
        self.config: AppConfig = load_config()
        self.scan_result: ScanResult = ScanResult()
        self.pkg_by_path: Dict[str, DebPackageInfo] = {}
        self.selected_paths: Set[str] = set()
        self.is_busy: bool = False
        self._scan_in_progress: bool = False
        self._pending_scan: Optional[Tuple[bool, Optional[Set[str]]]] = None
        self._building_ui: bool = True

        self._apply_css()
        self._build_header_bar()
        self._build_main_layout()
        self._setup_drag_and_drop()
        self._refresh_sources_ui()
        self._building_ui = False

        self.refresh_packages(auto_select_recommended=True)

    def _apply_css(self) -> None:
        css = b"""
        .drop-zone {
            border: 2px dashed #4a90d9;
            border-radius: 8px;
            background-color: alpha(#4a90d9, 0.06);
            padding: 10px 14px;
        }
        .drop-zone-active {
            border: 2px solid #2e7d32;
            background-color: alpha(#2e7d32, 0.12);
        }
        .mono-view {
            font-family: monospace;
            font-size: 9pt;
        }
        """
        provider = Gtk.CssProvider()
        provider.load_from_data(css)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    def _build_header_bar(self) -> None:
        hb = Gtk.HeaderBar()
        hb.set_show_close_button(True)
        hb.set_title(APP_NAME)
        hb.set_subtitle(f"Default Folder: {DEFAULT_PROJECTS_DIR}")

        rescan_btn = Gtk.Button(label="Rescan")
        rescan_btn.set_image(
            Gtk.Image.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        )
        rescan_btn.set_always_show_image(True)
        rescan_btn.set_tooltip_text("Rescan /home/linux/Projects and all watched folders")
        rescan_btn.connect("clicked", lambda _b: self.refresh_packages(auto_select_recommended=False))
        hb.pack_start(rescan_btn)
        self.rescan_btn = rescan_btn

        open_btn = Gtk.Button.new_from_icon_name("folder-open-symbolic", Gtk.IconSize.BUTTON)
        open_btn.set_tooltip_text(f"Open {DEFAULT_PROJECTS_DIR}")
        open_btn.connect("clicked", self._on_open_projects_clicked)
        hb.pack_end(open_btn)

        check_urls_btn = Gtk.Button(label="Check URL Updates")
        check_urls_btn.set_tooltip_text("Re-download saved .deb URLs to check for newer releases")
        check_urls_btn.connect("clicked", self._on_refresh_urls_clicked)
        hb.pack_end(check_urls_btn)
        self.check_urls_btn = check_urls_btn

        self.set_titlebar(hb)

    def _build_main_layout(self) -> None:
        root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        root_box.set_margin_top(10)
        root_box.set_margin_bottom(10)
        root_box.set_margin_start(12)
        root_box.set_margin_end(12)
        self.add(root_box)

        # Drag & Drop banner + quick add actions
        self.drop_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.drop_box.get_style_context().add_class("drop-zone")

        drop_icon = Gtk.Image.new_from_icon_name("system-software-install-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        self.drop_box.pack_start(drop_icon, False, False, 0)

        drop_text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        drop_title = Gtk.Label(label="Drag & Drop .deb files, folders, or .deb download URLs anywhere here")
        drop_title.set_xalign(0.0)
        drop_title.set_markup(
            "<b>Drag &amp; Drop .deb files, folders, or download URLs anywhere here</b>"
        )
        drop_sub = Gtk.Label(
            label=f"Automatically scans all folders inside {DEFAULT_PROJECTS_DIR} and recommends updates or new installs"
        )
        drop_sub.set_xalign(0.0)
        drop_sub.get_style_context().add_class("dim-label")
        drop_text_box.pack_start(drop_title, False, False, 0)
        drop_text_box.pack_start(drop_sub, False, False, 0)
        self.drop_box.pack_start(drop_text_box, True, True, 0)

        add_file_btn = Gtk.Button(label="Add .deb File(s)...")
        add_file_btn.connect("clicked", self._on_add_files_clicked)
        self.drop_box.pack_start(add_file_btn, False, False, 0)

        add_url_btn = Gtk.Button(label="Download URL...")
        add_url_btn.connect("clicked", self._on_add_url_clicked)
        self.drop_box.pack_start(add_url_btn, False, False, 0)

        add_folder_btn = Gtk.Button(label="Add Folder...")
        add_folder_btn.connect("clicked", self._on_add_folder_clicked)
        self.drop_box.pack_start(add_folder_btn, False, False, 0)

        root_box.pack_start(self.drop_box, False, False, 0)

        # Main notebook
        self.notebook = Gtk.Notebook()
        root_box.pack_start(self.notebook, True, True, 0)

        self.notebook.append_page(
            self._build_packages_tab(), Gtk.Label(label="Applications & Updates")
        )
        self.notebook.append_page(
            self._build_sources_tab(), Gtk.Label(label="Watched Folders & URLs")
        )
        self.notebook.append_page(
            self._build_log_tab(), Gtk.Label(label="Install Log")
        )

        # Bottom status & progress bar
        bottom_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.status_label = Gtk.Label(label="Ready.")
        self.status_label.set_xalign(0.0)
        self.status_label.set_ellipsize(Pango.EllipsizeMode.END)
        bottom_box.pack_start(self.status_label, True, True, 0)

        self.progress_bar = Gtk.ProgressBar()
        self.progress_bar.set_size_request(220, -1)
        self.progress_bar.set_show_text(True)
        self.progress_bar.set_text("Idle")
        bottom_box.pack_end(self.progress_bar, False, False, 0)

        root_box.pack_start(bottom_box, False, False, 0)

    def _build_packages_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        box.set_margin_start(8)
        box.set_margin_end(8)

        # Summary & filter row
        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        self.summary_label = Gtk.Label(label="Scanning...")
        self.summary_label.set_xalign(0.0)
        top_row.pack_start(self.summary_label, True, True, 0)

        self.older_check = Gtk.CheckButton(label="Show older builds")
        self.older_check.set_active(self.config.show_older_versions)
        self.older_check.connect("toggled", self._on_show_older_toggled)
        top_row.pack_end(self.older_check, False, False, 0)

        self.filter_combo = Gtk.ComboBoxText()
        self.filter_combo.append("all", "Show: All")
        self.filter_combo.append("recommended", "Show: Recommended")
        self.filter_combo.append("updates", "Show: Updates Only")
        self.filter_combo.append("new", "Show: Not Installed")
        self.filter_combo.append("current", "Show: Installed (Current)")
        self.filter_combo.append("incompatible", "Show: Incompatible Arch")
        self.filter_combo.set_active_id("all")
        self.filter_combo.connect("changed", lambda _w: self._apply_filter())
        top_row.pack_end(self.filter_combo, False, False, 0)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Filter by name or folder...")
        self.search_entry.set_width_chars(22)
        self.search_entry.connect("search-changed", lambda _w: self._apply_filter())
        top_row.pack_end(self.search_entry, False, False, 0)

        box.pack_start(top_row, False, False, 0)

        # Package ListStore, Filter & Sortable TreeView
        self.pkg_store = Gtk.ListStore(
            bool,  # COL_SELECTED
            str,   # COL_PACKAGE
            str,   # COL_AVAILABLE
            str,   # COL_INSTALLED
            str,   # COL_STATUS_MARKUP
            str,   # COL_ARCH
            str,   # COL_LOCATION
            str,   # COL_PATH_STR
            bool,  # COL_RECOMMENDED
            str,   # COL_RELATION
            str,   # COL_SUMMARY
        )
        self.pkg_filter = self.pkg_store.filter_new()
        self.pkg_filter.set_visible_func(self._filter_row_visible)

        self.pkg_sort = Gtk.TreeModelSort(model=self.pkg_filter)
        self.pkg_sort.set_sort_func(COL_AVAILABLE, self._sort_version_col, COL_AVAILABLE)
        self.pkg_sort.set_sort_func(COL_INSTALLED, self._sort_version_col, COL_INSTALLED)
        self.pkg_sort.set_sort_func(COL_RELATION, self._sort_status_col, None)

        self.pkg_tree = Gtk.TreeView(model=self.pkg_sort)
        self.pkg_tree.set_tooltip_column(COL_SUMMARY)
        self.pkg_tree.connect("row-activated", self._on_row_activated)
        self.pkg_tree.connect("button-press-event", self._on_pkg_tree_button_press)

        toggle_renderer = Gtk.CellRendererToggle()
        toggle_renderer.connect("toggled", self._on_row_toggled)
        col_sel = Gtk.TreeViewColumn("", toggle_renderer, active=COL_SELECTED)
        col_sel.set_fixed_width(36)
        self.pkg_tree.append_column(col_sel)

        col_pkg = Gtk.TreeViewColumn("Package", Gtk.CellRendererText(weight=Pango.Weight.BOLD), text=COL_PACKAGE)
        col_pkg.set_resizable(True)
        col_pkg.set_min_width(170)
        col_pkg.set_sort_column_id(COL_PACKAGE)
        self.pkg_tree.append_column(col_pkg)

        col_avail = Gtk.TreeViewColumn("Available", Gtk.CellRendererText(), text=COL_AVAILABLE)
        col_avail.set_resizable(True)
        col_avail.set_min_width(95)
        col_avail.set_sort_column_id(COL_AVAILABLE)
        self.pkg_tree.append_column(col_avail)

        col_inst = Gtk.TreeViewColumn("Installed", Gtk.CellRendererText(), text=COL_INSTALLED)
        col_inst.set_resizable(True)
        col_inst.set_min_width(95)
        col_inst.set_sort_column_id(COL_INSTALLED)
        self.pkg_tree.append_column(col_inst)

        status_renderer = Gtk.CellRendererText()
        col_status = Gtk.TreeViewColumn("Status & Recommendation", status_renderer, markup=COL_STATUS_MARKUP)
        col_status.set_resizable(True)
        col_status.set_min_width(200)
        col_status.set_sort_column_id(COL_RELATION)
        self.pkg_tree.append_column(col_status)

        col_arch = Gtk.TreeViewColumn("Arch", Gtk.CellRendererText(), text=COL_ARCH)
        col_arch.set_min_width(60)
        col_arch.set_sort_column_id(COL_ARCH)
        self.pkg_tree.append_column(col_arch)

        loc_renderer = Gtk.CellRendererText()
        loc_renderer.set_property("ellipsize", Pango.EllipsizeMode.START)
        col_loc = Gtk.TreeViewColumn("Location", loc_renderer, text=COL_LOCATION)
        col_loc.set_resizable(True)
        col_loc.set_expand(True)
        col_loc.set_sort_column_id(COL_LOCATION)
        self.pkg_tree.append_column(col_loc)

        scroll = Gtk.ScrolledWindow()
        scroll.set_shadow_type(Gtk.ShadowType.IN)
        scroll.add(self.pkg_tree)
        box.pack_start(scroll, True, True, 0)

        # Selection & Action rows
        sel_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

        rec_btn = Gtk.Button(label="Select Recommended")
        rec_btn.set_tooltip_text("Select all updates and uninstalled .deb packages")
        rec_btn.connect("clicked", self._on_select_recommended_clicked)
        sel_row.pack_start(rec_btn, False, False, 0)

        upd_btn = Gtk.Button(label="Select Updates")
        upd_btn.connect("clicked", self._on_select_updates_clicked)
        sel_row.pack_start(upd_btn, False, False, 0)

        all_btn = Gtk.Button(label="Select All")
        all_btn.connect("clicked", self._on_select_all_clicked)
        sel_row.pack_start(all_btn, False, False, 0)

        none_btn = Gtk.Button(label="Clear")
        none_btn.connect("clicked", self._on_clear_selection_clicked)
        sel_row.pack_start(none_btn, False, False, 0)

        inspect_btn = Gtk.Button(label="Inspect .deb")
        inspect_btn.connect("clicked", self._on_inspect_clicked)
        sel_row.pack_start(inspect_btn, False, False, 0)

        self.cleanup_old_btn = Gtk.Button(label="Clean Up Older Builds")
        self.cleanup_old_btn.set_tooltip_text("Move superseded older .deb builds to Trash")
        self.cleanup_old_btn.connect("clicked", self._on_cleanup_older_clicked)
        sel_row.pack_end(self.cleanup_old_btn, False, False, 0)

        box.pack_start(sel_row, False, False, 0)

        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

        self.preview_btn = Gtk.Button(label="Preview / Simulate")
        self.preview_btn.set_tooltip_text("Run unprivileged apt-get -s dry-run for selected packages")
        self.preview_btn.connect("clicked", self._on_preview_clicked)
        action_row.pack_start(self.preview_btn, False, False, 0)

        self.remove_btn = Gtk.Button(label="Uninstall Selected")
        self.remove_btn.get_style_context().add_class("destructive-action")
        self.remove_btn.connect("clicked", self._on_remove_selected_clicked)
        action_row.pack_end(self.remove_btn, False, False, 0)

        self.install_sel_btn = Gtk.Button(label="Install / Update Selected (0)")
        self.install_sel_btn.get_style_context().add_class("suggested-action")
        self.install_sel_btn.connect("clicked", self._on_install_selected_clicked)
        action_row.pack_end(self.install_sel_btn, False, False, 0)

        self.install_rec_btn = Gtk.Button(label="Install All Recommended (0)")
        self.install_rec_btn.connect("clicked", self._on_install_recommended_clicked)
        action_row.pack_end(self.install_rec_btn, False, False, 0)

        box.pack_start(action_row, False, False, 0)
        return box

    def _build_sources_tab(self) -> Gtk.Widget:
        scrolled_outer = Gtk.ScrolledWindow()
        scrolled_outer.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(10)
        box.set_margin_end(10)
        scrolled_outer.add(box)

        # Watched folders frame
        folders_frame = Gtk.Frame(label="  Watched .deb Folders (Scanned Recursively)  ")
        f_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        f_box.set_margin_top(8)
        f_box.set_margin_bottom(8)
        f_box.set_margin_start(10)
        f_box.set_margin_end(10)
        folders_frame.add(f_box)

        self.folders_store = Gtk.ListStore(str)
        self.folders_tree = Gtk.TreeView(model=self.folders_store)
        self.folders_tree.append_column(
            Gtk.TreeViewColumn("Folder Path", Gtk.CellRendererText(), text=0)
        )
        f_scroll = Gtk.ScrolledWindow()
        f_scroll.set_min_content_height(110)
        f_scroll.set_shadow_type(Gtk.ShadowType.IN)
        f_scroll.add(self.folders_tree)
        f_box.pack_start(f_scroll, True, True, 0)

        f_btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        add_f_btn = Gtk.Button(label="Add Folder...")
        add_f_btn.connect("clicked", self._on_add_folder_clicked)
        f_btn_row.pack_start(add_f_btn, False, False, 0)

        rem_f_btn = Gtk.Button(label="Remove Selected")
        rem_f_btn.connect("clicked", self._on_remove_folder_clicked)
        f_btn_row.pack_start(rem_f_btn, False, False, 0)

        reset_f_btn = Gtk.Button(label=f"Reset to {DEFAULT_PROJECTS_DIR}")
        reset_f_btn.connect("clicked", self._on_reset_folders_clicked)
        f_btn_row.pack_end(reset_f_btn, False, False, 0)
        f_box.pack_start(f_btn_row, False, False, 0)

        inbox_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.copy_inbox_check = Gtk.CheckButton(
            label=f"Copy dropped/added external .deb files into {self.config.inbox_dir}"
        )
        self.copy_inbox_check.set_active(self.config.copy_dropped_to_inbox)
        self.copy_inbox_check.connect("toggled", self._on_copy_inbox_toggled)
        inbox_row.pack_start(self.copy_inbox_check, True, True, 0)

        change_inbox_btn = Gtk.Button(label="Change Inbox...")
        change_inbox_btn.connect("clicked", self._on_change_inbox_clicked)
        inbox_row.pack_end(change_inbox_btn, False, False, 0)

        reset_inbox_btn = Gtk.Button(label="Default Inbox")
        reset_inbox_btn.connect("clicked", self._on_reset_inbox_clicked)
        inbox_row.pack_end(reset_inbox_btn, False, False, 0)
        f_box.pack_start(inbox_row, False, False, 0)

        box.pack_start(folders_frame, True, True, 0)

        # Tracked individual .deb files frame
        files_frame = Gtk.Frame(label="  Tracked Individual .deb Files  ")
        tf_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        tf_box.set_margin_top(8)
        tf_box.set_margin_bottom(8)
        tf_box.set_margin_start(10)
        tf_box.set_margin_end(10)
        files_frame.add(tf_box)

        self.files_store = Gtk.ListStore(str, str, str)
        self.files_tree = Gtk.TreeView(model=self.files_store)
        self.files_tree.append_column(Gtk.TreeViewColumn("Filename", Gtk.CellRendererText(), text=0))
        self.files_tree.append_column(Gtk.TreeViewColumn("Status", Gtk.CellRendererText(), text=1))
        self.files_tree.append_column(Gtk.TreeViewColumn("Path", Gtk.CellRendererText(), text=2))

        tf_scroll = Gtk.ScrolledWindow()
        tf_scroll.set_min_content_height(90)
        tf_scroll.set_shadow_type(Gtk.ShadowType.IN)
        tf_scroll.add(self.files_tree)
        tf_box.pack_start(tf_scroll, True, True, 0)

        tf_btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        add_tf_btn = Gtk.Button(label="Add .deb File(s)...")
        add_tf_btn.connect("clicked", self._on_add_files_clicked)
        tf_btn_row.pack_start(add_tf_btn, False, False, 0)

        insp_tf_btn = Gtk.Button(label="Inspect Selected File")
        insp_tf_btn.connect("clicked", self._on_inspect_tracked_file_clicked)
        tf_btn_row.pack_start(insp_tf_btn, False, False, 0)

        rem_tf_btn = Gtk.Button(label="Remove Selected File")
        rem_tf_btn.connect("clicked", self._on_remove_tracked_file_clicked)
        tf_btn_row.pack_end(rem_tf_btn, False, False, 0)
        tf_box.pack_start(tf_btn_row, False, False, 0)

        box.pack_start(files_frame, True, True, 0)

        # Saved URLs frame
        urls_frame = Gtk.Frame(label="  Saved .deb Download URLs (Direct & GitHub Releases)  ")
        u_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        u_box.set_margin_top(8)
        u_box.set_margin_bottom(8)
        u_box.set_margin_start(10)
        u_box.set_margin_end(10)
        urls_frame.add(u_box)

        self.urls_store = Gtk.ListStore(str, str, str, str)
        self.urls_tree = Gtk.TreeView(model=self.urls_store)
        self.urls_tree.append_column(Gtk.TreeViewColumn("Package", Gtk.CellRendererText(), text=0))
        self.urls_tree.append_column(Gtk.TreeViewColumn("Filename", Gtk.CellRendererText(), text=1))
        self.urls_tree.append_column(Gtk.TreeViewColumn("Last Checked", Gtk.CellRendererText(), text=3))
        self.urls_tree.append_column(Gtk.TreeViewColumn("URL", Gtk.CellRendererText(), text=2))

        u_scroll = Gtk.ScrolledWindow()
        u_scroll.set_min_content_height(110)
        u_scroll.set_shadow_type(Gtk.ShadowType.IN)
        u_scroll.add(self.urls_tree)
        u_box.pack_start(u_scroll, True, True, 0)

        u_btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        add_u_btn = Gtk.Button(label="Download .deb URL...")
        add_u_btn.connect("clicked", self._on_add_url_clicked)
        u_btn_row.pack_start(add_u_btn, False, False, 0)

        upd_u_btn = Gtk.Button(label="Download / Check All URLs Now")
        upd_u_btn.connect("clicked", self._on_refresh_urls_clicked)
        u_btn_row.pack_start(upd_u_btn, False, False, 0)

        rem_u_btn = Gtk.Button(label="Remove Selected URL")
        rem_u_btn.connect("clicked", self._on_remove_url_clicked)
        u_btn_row.pack_end(rem_u_btn, False, False, 0)
        u_box.pack_start(u_btn_row, False, False, 0)

        box.pack_start(urls_frame, True, True, 0)
        return scrolled_outer

    def _build_log_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        box.set_margin_start(8)
        box.set_margin_end(8)

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        lbl = Gtk.Label(label="APT / dpkg & Download Output:")
        lbl.set_xalign(0.0)
        top_row.pack_start(lbl, True, True, 0)

        clear_btn = Gtk.Button(label="Clear Log")
        clear_btn.connect("clicked", lambda _b: self.log_buffer.set_text(""))
        top_row.pack_end(clear_btn, False, False, 0)
        box.pack_start(top_row, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_shadow_type(Gtk.ShadowType.IN)
        self.log_textview = Gtk.TextView()
        self.log_textview.set_editable(False)
        self.log_textview.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.log_textview.get_style_context().add_class("mono-view")
        self.log_buffer = self.log_textview.get_buffer()
        scroll.add(self.log_textview)
        box.pack_start(scroll, True, True, 0)
        return box

    def _setup_drag_and_drop(self) -> None:
        targets = [
            Gtk.TargetEntry.new("text/uri-list", 0, 0),
            Gtk.TargetEntry.new("text/plain", 0, 1),
        ]
        for widget in (self, self.drop_box, self.pkg_tree):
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

    def _on_drag_data_received(
        self,
        _widget: Gtk.Widget,
        _context: Gdk.DragContext,
        _x: int,
        _y: int,
        data: Gtk.SelectionData,
        _info: int,
        _time: int,
    ) -> None:
        self.drop_box.get_style_context().remove_class("drop-zone-active")
        raw = ""
        uris = data.get_uris()
        if uris:
            raw = "\n".join(uris)
        else:
            text = data.get_text()
            if text:
                raw = text
        if not raw.strip():
            return

        local_paths, urls = parse_dropped_uris(raw)
        if local_paths:
            self._import_paths_and_refresh(local_paths)
        if urls:
            self._download_urls_async(urls)

    def _import_paths_and_refresh(self, paths: List[Path]) -> None:
        res = import_local_paths(paths, self.config)
        for folder in res.added_folders:
            self._append_log(f"[Folder Added] {folder}")
        for fpath in res.added_files:
            self._append_log(f"[Added .deb] {fpath}")
            self.selected_paths.add(str(fpath))
        for msg in res.skipped:
            self._append_log(f"[Skipped] {msg}")

        self._refresh_sources_ui()
        self.refresh_packages(auto_select_recommended=False)
        if res.added_files or res.added_folders:
            self.status_label.set_text(
                f"Added {len(res.added_files)} .deb file(s) and {len(res.added_folders)} folder(s)."
            )
        elif res.skipped:
            self.status_label.set_text(res.skipped[0])

    def _download_urls_async(self, urls: List[str]) -> None:
        if self.is_busy:
            self._show_error("Operation In Progress", "Wait for the current task to finish.")
            return
        self._set_busy(True, f"Downloading {len(urls)} .deb URL(s)...")

        def worker() -> None:
            saved: List[Path] = []
            errs: List[str] = []
            for url in urls:
                try:
                    p = download_deb_from_url(
                        url,
                        self.config,
                        on_log=lambda m: GLib.idle_add(self._append_log, m),
                        on_progress=lambda d, t: GLib.idle_add(self._update_dl_progress, d, t),
                    )
                    saved.append(p)
                except Exception as exc:
                    errs.append(f"{url}: {exc}")
                    GLib.idle_add(self._append_log, f"[Download Error] {url}: {exc}")
            GLib.idle_add(self._on_downloads_done, saved, errs)

        threading.Thread(target=worker, daemon=True).start()

    def _update_dl_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            frac = min(1.0, downloaded / total)
            self.progress_bar.set_fraction(frac)
            self.progress_bar.set_text(f"{downloaded // 1024} / {total // 1024} KB")
        else:
            self.progress_bar.pulse()
            self.progress_bar.set_text(f"{downloaded // 1024} KB")

    def _on_downloads_done(
        self,
        saved: List[Path],
        errs: List[str],
        unchanged_count: int = 0,
    ) -> None:
        self._set_busy(False, "Ready.")
        for p in saved:
            self.selected_paths.add(str(p))
        self._refresh_sources_ui()
        self.refresh_packages(auto_select_recommended=False)
        if errs:
            self._show_error("Download Error", "\n".join(errs))
        elif saved:
            self.status_label.set_text(f"Downloaded {len(saved)} .deb package(s).")
        elif unchanged_count > 0:
            self.status_label.set_text(
                f"All {unchanged_count} saved URL(s) are up to date (304 Not Modified)."
            )

    def refresh_packages(
        self,
        auto_select_recommended: bool = False,
        uninstalled_packages: Optional[Set[str]] = None,
    ) -> None:
        """Scan configured folders and tracked files asynchronously on a worker thread."""
        if self._scan_in_progress:
            self._pending_scan = (auto_select_recommended, uninstalled_packages)
            return

        self._scan_in_progress = True
        self._set_busy(True, "Scanning .deb packages...")

        def worker() -> None:
            try:
                result = scan_deb_packages(self.config)
            except Exception as exc:
                result = ScanResult(errors=[f"Scan error: {exc}"])
            GLib.idle_add(
                self._on_scan_finished,
                result,
                auto_select_recommended,
                uninstalled_packages,
            )

        threading.Thread(target=worker, daemon=True).start()

    def _on_scan_finished(
        self,
        result: ScanResult,
        auto_select_recommended: bool,
        uninstalled_packages: Optional[Set[str]],
    ) -> None:
        self._scan_in_progress = False
        self.scan_result = result
        self.pkg_by_path = {str(p.path): p for p in self.scan_result.packages}
        excluded = uninstalled_packages or set()

        if auto_select_recommended:
            self.selected_paths = {
                str(p.path)
                for p in self.scan_result.recommended_packages
                if p.package not in excluded
            }
        else:
            # Keep still-existing selected paths (excluding just-uninstalled or incompatible)
            self.selected_paths = {
                s
                for s in self.selected_paths
                if s in self.pkg_by_path
                and self.pkg_by_path[s].package not in excluded
                and self.pkg_by_path[s].relation != RELATION_INCOMPATIBLE_ARCH
            }

        self._rebuild_package_store()
        self._set_busy(False, f"Found {len(self.scan_result.packages)} package(s).")
        for err in self.scan_result.errors:
            self._append_log(f"[Scan] {err}")

        if self._pending_scan is not None:
            pending_auto, pending_uninst = self._pending_scan
            self._pending_scan = None
            self.refresh_packages(
                auto_select_recommended=pending_auto,
                uninstalled_packages=pending_uninst,
            )

    def _rebuild_package_store(self) -> None:
        self.pkg_store.clear()
        for pkg in self.scan_result.packages:
            path_str = str(pkg.path)
            is_sel = path_str in self.selected_paths
            self.pkg_store.append(
                [
                    is_sel,
                    pkg.package,
                    pkg.version,
                    pkg.installed_version or "—",
                    _status_markup(pkg),
                    pkg.architecture,
                    _format_display_path(pkg.path),
                    path_str,
                    pkg.recommended,
                    pkg.relation,
                    pkg.summary or str(pkg.path),
                ]
            )

    def _filter_row_visible(
        self, model: Gtk.TreeModel, iter_: Gtk.TreeIter, _data: object
    ) -> bool:
        mode = self.filter_combo.get_active_id() or "all"
        relation = model[iter_][COL_RELATION]
        recommended = model[iter_][COL_RECOMMENDED]

        if mode == "recommended" and not recommended:
            return False
        if mode == "updates" and relation != RELATION_UPDATE:
            return False
        if mode == "new" and relation != RELATION_NOT_INSTALLED:
            return False
        if mode == "current" and relation != RELATION_UP_TO_DATE:
            return False
        if mode == "incompatible" and relation != RELATION_INCOMPATIBLE_ARCH:
            return False

        query = self.search_entry.get_text().strip().lower()
        if query:
            haystack = (
                f"{model[iter_][COL_PACKAGE]} {model[iter_][COL_LOCATION]} {model[iter_][COL_SUMMARY]}"
            ).lower()
            if query not in haystack:
                return False
        return True

    def _sort_version_col(
        self,
        model: Gtk.TreeModel,
        iter_a: Gtk.TreeIter,
        iter_b: Gtk.TreeIter,
        col_id: int,
    ) -> int:
        """Custom TreeModelSort comparator using Debian version comparison."""
        ver_a = (model[iter_a][col_id] or "").strip()
        ver_b = (model[iter_b][col_id] or "").strip()
        empty_a = ver_a in ("", "—")
        empty_b = ver_b in ("", "—")
        if empty_a and empty_b:
            return 0
        if empty_a:
            return -1
        if empty_b:
            return 1
        if compare_versions(ver_a, "lt", ver_b):
            return -1
        if compare_versions(ver_a, "gt", ver_b):
            return 1
        return 0

    def _sort_status_col(
        self,
        model: Gtk.TreeModel,
        iter_a: Gtk.TreeIter,
        iter_b: Gtk.TreeIter,
        _data: object,
    ) -> int:
        """Custom TreeModelSort comparator ordering by recommendation priority."""
        pkg_a = self.pkg_by_path.get(model[iter_a][COL_PATH_STR])
        pkg_b = self.pkg_by_path.get(model[iter_b][COL_PATH_STR])
        key_a = (
            1 if (pkg_a and pkg_a.is_older_variant) else 0,
            _RELATION_SORT_ORDER.get(model[iter_a][COL_RELATION], 9),
            (model[iter_a][COL_PACKAGE] or "").lower(),
        )
        key_b = (
            1 if (pkg_b and pkg_b.is_older_variant) else 0,
            _RELATION_SORT_ORDER.get(model[iter_b][COL_RELATION], 9),
            (model[iter_b][COL_PACKAGE] or "").lower(),
        )
        return (key_a > key_b) - (key_a < key_b)

    def _apply_filter(self) -> None:
        self.pkg_filter.refilter()

    def _collect_all_older_paths(self) -> List[Path]:
        """Return deduplicated list of superseded older .deb paths across scan results."""
        seen: Set[str] = set()
        older_paths: List[Path] = []
        for pkg in self.scan_result.packages:
            if pkg.is_older_variant:
                continue
            for p in pkg.older_paths:
                key = str(p)
                if key not in seen:
                    seen.add(key)
                    older_paths.append(p)
        return older_paths

    def _update_summary_and_buttons(self) -> None:
        sr = self.scan_result
        rec_count = len(sr.recommended_packages)
        sel_count = len(self.selected_paths)
        older_count = len(self._collect_all_older_paths())

        incompat_part = ""
        if sr.incompatible_count > 0:
            incompat_part = (
                f", <span foreground='#c62828'><b>{sr.incompatible_count}</b> incompatible</span>"
            )

        self.summary_label.set_markup(
            f"<b>{len(sr.packages)}</b> package(s) ({sr.total_deb_files} .deb files) — "
            f"<span foreground='#e65100'><b>{sr.updates_count}</b> update(s)</span>, "
            f"<span foreground='#1565c0'><b>{sr.new_count}</b> new</span>, "
            f"<span foreground='#2e7d32'>{sr.up_to_date_count} current</span>"
            f"{incompat_part}"
        )
        self.install_sel_btn.set_label(f"Install / Update Selected ({sel_count})")
        self.install_sel_btn.set_sensitive(not self.is_busy and sel_count > 0)
        self.install_rec_btn.set_label(f"Install All Recommended ({rec_count})")
        self.install_rec_btn.set_sensitive(not self.is_busy and rec_count > 0)
        self.preview_btn.set_sensitive(not self.is_busy and sel_count > 0)
        self.cleanup_old_btn.set_label(
            f"Clean Up Older Builds ({older_count})" if older_count else "Clean Up Older Builds"
        )
        self.cleanup_old_btn.set_sensitive(not self.is_busy and older_count > 0)

        removable = [
            p
            for p in self._get_selected_packages()
            if p.installed_version is not None
        ]
        self.remove_btn.set_sensitive(not self.is_busy and len(removable) > 0)

    def _get_selected_packages(self) -> List[DebPackageInfo]:
        return [
            self.pkg_by_path[p]
            for p in self.selected_paths
            if p in self.pkg_by_path
        ]

    def _refresh_sources_ui(self) -> None:
        self.folders_store.clear()
        for folder in self.config.normalized_folders():
            self.folders_store.append([str(folder)])

        self.copy_inbox_check.set_label(
            f"Copy dropped/added external .deb files into {self.config.inbox_dir}"
        )

        self.files_store.clear()
        for raw_file in self.config.tracked_files:
            p = Path(raw_file).expanduser()
            status = "Available" if p.is_file() else "Missing"
            self.files_store.append([p.name, status, raw_file])

        self.urls_store.clear()
        for entry in self.config.tracked_urls:
            self.urls_store.append(
                [
                    entry.get("package", ""),
                    entry.get("filename", ""),
                    entry.get("url", ""),
                    entry.get("last_checked", "") or "Never",
                ]
            )
        self.check_urls_btn.set_sensitive(not self.is_busy and len(self.config.tracked_urls) > 0)

    def _append_log(self, text: str) -> None:
        end_iter = self.log_buffer.get_end_iter()
        self.log_buffer.insert(end_iter, text + "\n")
        mark = self.log_buffer.create_mark(None, self.log_buffer.get_end_iter(), False)
        self.log_textview.scroll_to_mark(mark, 0.0, True, 0.0, 1.0)

    def _set_busy(self, busy: bool, status_text: str) -> None:
        self.is_busy = busy
        self.rescan_btn.set_sensitive(not busy)
        self.check_urls_btn.set_sensitive(not busy and len(self.config.tracked_urls) > 0)
        self.status_label.set_text(status_text)
        if busy:
            self.progress_bar.pulse()
            self.progress_bar.set_text("Working...")
        else:
            self.progress_bar.set_fraction(0.0)
            self.progress_bar.set_text("Idle")
        self._update_summary_and_buttons()

    # ---- Table & Selection Handlers ----

    def _on_row_toggled(self, _renderer: Gtk.CellRendererToggle, path_str: str) -> None:
        sort_iter = self.pkg_sort.get_iter_from_string(path_str)
        if sort_iter is None:
            return
        filter_iter = self.pkg_sort.convert_iter_to_child_iter(sort_iter)
        child_iter = self.pkg_filter.convert_iter_to_child_iter(filter_iter)
        deb_path = self.pkg_store[child_iter][COL_PATH_STR]
        pkg = self.pkg_by_path.get(deb_path)

        new_val = not self.pkg_store[child_iter][COL_SELECTED]
        if new_val and pkg and pkg.relation == RELATION_INCOMPATIBLE_ARCH:
            self.status_label.set_text(
                f"Blocked selection: {pkg.package} ({pkg.architecture}) is incompatible with this host."
            )
            return

        self.pkg_store[child_iter][COL_SELECTED] = new_val
        if new_val:
            self.selected_paths.add(deb_path)
        else:
            self.selected_paths.discard(deb_path)
        self._update_summary_and_buttons()

    def _set_selection_predicate(self, predicate) -> None:
        self.selected_paths.clear()
        for row in self.pkg_store:
            pkg = self.pkg_by_path.get(row[COL_PATH_STR])
            checked = bool(pkg and predicate(pkg))
            row[COL_SELECTED] = checked
            if checked:
                self.selected_paths.add(row[COL_PATH_STR])
        self._update_summary_and_buttons()

    def _on_select_recommended_clicked(self, _btn: Gtk.Button) -> None:
        self._set_selection_predicate(lambda p: p.recommended and not p.is_older_variant)

    def _on_select_updates_clicked(self, _btn: Gtk.Button) -> None:
        self._set_selection_predicate(
            lambda p: p.relation == RELATION_UPDATE and not p.is_older_variant
        )

    def _on_select_all_clicked(self, _btn: Gtk.Button) -> None:
        self._set_selection_predicate(
            lambda p: not p.is_older_variant and p.relation != RELATION_INCOMPATIBLE_ARCH
        )

    def _on_clear_selection_clicked(self, _btn: Gtk.Button) -> None:
        self._set_selection_predicate(lambda _p: False)

    def _on_show_older_toggled(self, btn: Gtk.CheckButton) -> None:
        if self._building_ui:
            return
        self.config.show_older_versions = btn.get_active()
        save_config(self.config)
        self.refresh_packages(auto_select_recommended=False)

    def _on_row_activated(
        self, _tree: Gtk.TreeView, path: Gtk.TreePath, _col: Gtk.TreeViewColumn
    ) -> None:
        sort_iter = self.pkg_sort.get_iter(path)
        if sort_iter is None:
            return
        deb_path = self.pkg_sort[sort_iter][COL_PATH_STR]
        pkg = self.pkg_by_path.get(deb_path)
        if pkg:
            self._show_inspect_dialog(pkg)

    def _on_pkg_tree_button_press(
        self, tree: Gtk.TreeView, event: Gdk.EventButton
    ) -> bool:
        """Show right-click context menu on package rows."""
        if event.type != Gdk.EventType.BUTTON_PRESS or event.button != 3:
            return False
        hit = tree.get_path_at_pos(int(event.x), int(event.y))
        if hit is None:
            return False

        path = hit[0]
        tree.get_selection().select_path(path)
        sort_iter = self.pkg_sort.get_iter(path)
        if sort_iter is None:
            return False
        pkg = self.pkg_by_path.get(self.pkg_sort[sort_iter][COL_PATH_STR])
        if pkg is None:
            return False

        menu = Gtk.Menu()

        install_item = Gtk.MenuItem(label="Install / Update")
        install_item.set_sensitive(
            not self.is_busy and pkg.relation != RELATION_INCOMPATIBLE_ARCH
        )
        install_item.connect("activate", lambda _i: self._start_install([pkg]))
        menu.append(install_item)

        inspect_item = Gtk.MenuItem(label="Inspect .deb")
        inspect_item.connect("activate", lambda _i: self._show_inspect_dialog(pkg))
        menu.append(inspect_item)

        open_item = Gtk.MenuItem(label="Open Folder")
        open_item.connect("activate", lambda _i: subprocess.Popen(["xdg-open", str(pkg.path.parent)]))
        menu.append(open_item)

        older_count = len(pkg.older_paths)
        clean_label = f"Clean Older Builds ({older_count})" if older_count else "Clean Older Builds"
        clean_item = Gtk.MenuItem(label=clean_label)
        clean_item.set_sensitive(not self.is_busy and older_count > 0)
        clean_item.connect("activate", lambda _i: self._confirm_and_cleanup_paths(pkg.older_paths))
        menu.append(clean_item)

        menu.show_all()
        menu.popup_at_pointer(event)
        return True

    def _get_highlighted_or_selected_package(self) -> Optional[DebPackageInfo]:
        selection = self.pkg_tree.get_selection()
        model, tree_iter = selection.get_selected()
        if tree_iter is not None:
            pkg = self.pkg_by_path.get(model[tree_iter][COL_PATH_STR])
            if pkg:
                return pkg
        selected = self._get_selected_packages()
        return selected[0] if selected else None

    def _on_inspect_clicked(self, _btn: Gtk.Button) -> None:
        pkg = self._get_highlighted_or_selected_package()
        if pkg:
            self._show_inspect_dialog(pkg)
        else:
            self._show_error("No Package Highlighted", "Click or check a package row to inspect it.")

    def _show_inspect_dialog(self, pkg: DebPackageInfo) -> None:
        dialog = Gtk.Dialog(
            title=f"{pkg.package} ({pkg.version})",
            transient_for=self,
            flags=0,
        )
        dialog.set_default_size(680, 480)
        dialog.add_button("Open Folder", Gtk.ResponseType.HELP)
        install_btn = dialog.add_button("Install / Update This Package", Gtk.ResponseType.APPLY)
        install_btn.set_sensitive(pkg.relation != RELATION_INCOMPATIBLE_ARCH)
        dialog.add_button(Gtk.STOCK_CLOSE, Gtk.ResponseType.CLOSE)

        content = dialog.get_content_area()
        content.set_spacing(8)
        content.set_margin_top(10)
        content.set_margin_bottom(10)
        content.set_margin_start(10)
        content.set_margin_end(10)

        header = Gtk.Label()
        header.set_xalign(0.0)
        header.set_markup(
            f"<b>{GLib.markup_escape_text(pkg.package)}</b> {GLib.markup_escape_text(pkg.version)} "
            f"— {GLib.markup_escape_text(pkg.recommendation_reason)}"
        )
        content.pack_start(header, False, False, 0)

        tv = Gtk.TextView()
        tv.set_editable(False)
        tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        tv.get_style_context().add_class("mono-view")
        tv.get_buffer().set_text("Loading package details...")

        sc = Gtk.ScrolledWindow()
        sc.set_shadow_type(Gtk.ShadowType.IN)
        sc.add(tv)
        content.pack_start(sc, True, True, 0)

        state = {"closed": False}

        def load_worker() -> None:
            details = get_deb_full_details(pkg.path)

            def apply_details() -> bool:
                if not state["closed"]:
                    tv.get_buffer().set_text(details)
                return False

            GLib.idle_add(apply_details)

        threading.Thread(target=load_worker, daemon=True).start()

        dialog.show_all()
        resp = dialog.run()
        state["closed"] = True
        dialog.destroy()

        if resp == Gtk.ResponseType.APPLY:
            self._start_install([pkg])
        elif resp == Gtk.ResponseType.HELP:
            subprocess.Popen(["xdg-open", str(pkg.path.parent)])

    # ---- Install / Preview / Cleanup / Remove Actions ----

    def _on_preview_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_busy:
            return
        pkgs = self._get_selected_packages()
        if not pkgs:
            self._show_error("No Packages Selected", "Check one or more packages to preview.")
            return
        incompatible = [p for p in pkgs if p.relation == RELATION_INCOMPATIBLE_ARCH]
        if incompatible:
            names = ", ".join(f"{p.package} ({p.architecture})" for p in incompatible)
            self._show_error("Incompatible Architecture", f"Cannot simulate incompatible package(s): {names}")
            return

        has_downgrades = any(p.relation == RELATION_OLDER for p in pkgs)
        paths = [p.path for p in pkgs]
        self._set_busy(True, "Running APT dry-run simulation...")

        def worker() -> None:
            res = simulate_install_packages(paths, allow_downgrades=has_downgrades)
            GLib.idle_add(self._on_simulation_finished, pkgs, res)

        threading.Thread(target=worker, daemon=True).start()

    def _on_simulation_finished(
        self, pkgs: List[DebPackageInfo], res: ActionResult
    ) -> None:
        self._set_busy(False, res.message)
        dialog = Gtk.Dialog(
            title="APT Dry-Run Preview (apt-get -s install)",
            transient_for=self,
            flags=0,
        )
        dialog.set_default_size(720, 480)
        install_btn = dialog.add_button("Proceed to Install", Gtk.ResponseType.APPLY)
        install_btn.set_sensitive(res.success)
        dialog.add_button(Gtk.STOCK_CLOSE, Gtk.ResponseType.CLOSE)

        area = dialog.get_content_area()
        area.set_spacing(8)
        area.set_margin_top(10)
        area.set_margin_bottom(10)
        area.set_margin_start(10)
        area.set_margin_end(10)

        lbl = Gtk.Label()
        lbl.set_xalign(0.0)
        lbl.set_markup(f"<b>{GLib.markup_escape_text(res.message)}</b>")
        area.pack_start(lbl, False, False, 0)

        tv = Gtk.TextView()
        tv.set_editable(False)
        tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        tv.get_style_context().add_class("mono-view")
        tv.get_buffer().set_text(res.output or res.message)

        sc = Gtk.ScrolledWindow()
        sc.set_shadow_type(Gtk.ShadowType.IN)
        sc.add(tv)
        area.pack_start(sc, True, True, 0)

        dialog.show_all()
        resp = dialog.run()
        dialog.destroy()

        if resp == Gtk.ResponseType.APPLY:
            self._start_install(pkgs)

    def _on_cleanup_older_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_busy:
            return
        older_paths = self._collect_all_older_paths()
        if not older_paths:
            self.status_label.set_text("No older builds found to clean up.")
            return
        self._confirm_and_cleanup_paths(older_paths)

    def _confirm_and_cleanup_paths(self, older_paths: List[Path]) -> None:
        existing = [p for p in older_paths if p.is_file()]
        if not existing:
            return
        total_mb = sum(p.stat().st_size for p in existing) / (1024 * 1024)
        preview_lines = "\n".join(str(p) for p in existing[:10])
        if len(existing) > 10:
            preview_lines += f"\n... and {len(existing) - 10} more"

        confirm = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text=f"Move {len(existing)} older .deb build(s) ({total_mb:.1f} MB) to Trash?",
        )
        confirm.format_secondary_text(
            f"Files will be moved to Trash (or deleted if Trash is unavailable):\n\n{preview_lines}"
        )
        resp = confirm.run()
        confirm.destroy()
        if resp != Gtk.ResponseType.YES:
            return

        res: CleanupResult = cleanup_older_builds(
            existing,
            cfg=self.config,
            on_log=self._append_log,
        )
        cleaned_count = len(res.trashed) + len(res.deleted)
        self.status_label.set_text(
            f"Cleaned up {cleaned_count} older .deb build(s)."
        )
        if res.errors:
            self._show_error("Cleanup Errors", "\n".join(res.errors))
        self.refresh_packages(auto_select_recommended=False)

    def _on_install_selected_clicked(self, _btn: Gtk.Button) -> None:
        pkgs = self._get_selected_packages()
        if pkgs:
            self._start_install(pkgs)

    def _on_install_recommended_clicked(self, _btn: Gtk.Button) -> None:
        pkgs = self.scan_result.recommended_packages
        if pkgs:
            self._start_install(pkgs)

    def _confirm_downgrades(self, downgrades: List[DebPackageInfo]) -> bool:
        """Require explicit user confirmation before enabling `--allow-downgrades`."""
        details = "\n".join(
            f"• {p.package}: installed {p.installed_version} -> {p.version}"
            for p in downgrades[:10]
        )
        if len(downgrades) > 10:
            details += f"\n... and {len(downgrades) - 10} more"

        confirm = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.YES_NO,
            text=f"Allow downgrading {len(downgrades)} package(s)?",
        )
        confirm.format_secondary_text(
            "One or more selected .deb files are older than the currently installed version:\n\n"
            f"{details}\n\nProceed with --allow-downgrades?"
        )
        resp = confirm.run()
        confirm.destroy()
        return resp == Gtk.ResponseType.YES

    def _start_install(self, pkgs: List[DebPackageInfo]) -> None:
        if self.is_busy:
            return
        incompatible = [p for p in pkgs if p.relation == RELATION_INCOMPATIBLE_ARCH]
        if incompatible:
            names = ", ".join(f"{p.package} ({p.architecture})" for p in incompatible)
            self._show_error("Incompatible Architecture", f"Cannot install incompatible package(s): {names}")
            return

        downgrades = [p for p in pkgs if p.relation == RELATION_OLDER]
        allow_downgrades = False
        if downgrades:
            if not self._confirm_downgrades(downgrades):
                return
            allow_downgrades = True

        names = ", ".join(f"{p.package} ({p.version})" for p in pkgs[:5])
        if len(pkgs) > 5:
            names += f", and {len(pkgs) - 5} more"
        self._append_log(f"\n=== Installing/Updating {len(pkgs)} package(s): {names} ===")
        self._set_busy(True, f"Installing {len(pkgs)} package(s)...")
        self.notebook.set_current_page(2)

        paths = [p.path for p in pkgs]

        def worker() -> None:
            res = install_deb_packages(
                paths,
                use_pkexec=True,
                allow_downgrades=allow_downgrades,
                on_log=lambda m: GLib.idle_add(self._append_log, m),
            )
            GLib.idle_add(self._on_apt_action_finished, res, None)

        threading.Thread(target=worker, daemon=True).start()

    def _on_remove_selected_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_busy:
            return
        removable = [
            p.package
            for p in self._get_selected_packages()
            if p.installed_version is not None
        ]
        if not removable:
            return

        confirm = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.YES_NO,
            text=f"Uninstall {len(removable)} package(s)?",
        )
        confirm.format_secondary_text(", ".join(removable))
        resp = confirm.run()
        confirm.destroy()
        if resp != Gtk.ResponseType.YES:
            return

        self._append_log(f"\n=== Uninstalling: {', '.join(removable)} ===")
        self._set_busy(True, f"Removing {len(removable)} package(s)...")
        self.notebook.set_current_page(2)

        removed_set = set(removable)

        def worker() -> None:
            res = remove_packages(
                removable,
                use_pkexec=True,
                on_log=lambda m: GLib.idle_add(self._append_log, m),
            )
            GLib.idle_add(self._on_apt_action_finished, res, removed_set)

        threading.Thread(target=worker, daemon=True).start()

    def _on_apt_action_finished(
        self,
        res: ActionResult,
        uninstalled_packages: Optional[Set[str]] = None,
    ) -> None:
        self._set_busy(False, res.message)
        self.refresh_packages(
            auto_select_recommended=True,
            uninstalled_packages=uninstalled_packages if res.success else None,
        )
        if not res.success:
            self._show_error("Package Action Failed", res.message)
        else:
            self.notebook.set_current_page(0)

    # ---- Add Files / Folders / URLs ----

    def _on_add_files_clicked(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileChooserDialog(
            title="Select .deb Package(s) to Add",
            parent=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        dialog.set_select_multiple(True)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL,
            Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OPEN,
            Gtk.ResponseType.OK,
        )
        flt = Gtk.FileFilter()
        flt.set_name("Debian Packages (*.deb)")
        flt.add_pattern("*.deb")
        dialog.add_filter(flt)

        if dialog.run() == Gtk.ResponseType.OK:
            paths = [Path(f) for f in dialog.get_filenames()]
            dialog.destroy()
            self._import_paths_and_refresh(paths)
        else:
            dialog.destroy()

    def _on_add_folder_clicked(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileChooserDialog(
            title="Select Folder Containing .deb Packages",
            parent=self,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL,
            Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OPEN,
            Gtk.ResponseType.OK,
        )
        if Path(DEFAULT_PROJECTS_DIR).exists():
            dialog.set_current_folder(DEFAULT_PROJECTS_DIR)

        if dialog.run() == Gtk.ResponseType.OK:
            folder = Path(dialog.get_filename())
            dialog.destroy()
            self._import_paths_and_refresh([folder])
        else:
            dialog.destroy()

    def _on_add_url_clicked(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.Dialog(title="Download .deb from URL", transient_for=self, flags=0)
        dialog.set_default_size(520, 120)
        dialog.add_buttons(
            Gtk.STOCK_CANCEL,
            Gtk.ResponseType.CANCEL,
            "Download",
            Gtk.ResponseType.OK,
        )
        area = dialog.get_content_area()
        area.set_spacing(8)
        area.set_margin_top(10)
        area.set_margin_bottom(10)
        area.set_margin_start(10)
        area.set_margin_end(10)

        lbl = Gtk.Label(label="Enter direct .deb URL or GitHub repo/release link:")
        lbl.set_xalign(0.0)
        area.pack_start(lbl, False, False, 0)

        entry = Gtk.Entry()
        entry.set_placeholder_text("https://github.com/owner/repo/releases/latest")
        entry.set_activates_default(True)
        area.pack_start(entry, False, False, 0)
        dialog.set_default_response(Gtk.ResponseType.OK)
        dialog.show_all()

        resp = dialog.run()
        url = entry.get_text().strip()
        dialog.destroy()
        if resp == Gtk.ResponseType.OK and url:
            self._download_urls_async([url])

    def _on_refresh_urls_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_busy or not self.config.tracked_urls:
            return
        self._set_busy(True, "Checking saved URLs for updates...")

        def worker() -> None:
            res: UrlRefreshResult = refresh_tracked_urls(
                self.config,
                on_log=lambda m: GLib.idle_add(self._append_log, m),
            )
            GLib.idle_add(
                self._on_downloads_done,
                res.downloaded,
                res.errors,
                len(res.unchanged),
            )

        threading.Thread(target=worker, daemon=True).start()

    def _on_remove_folder_clicked(self, _btn: Gtk.Button) -> None:
        sel = self.folders_tree.get_selection()
        model, tree_iter = sel.get_selected()
        if tree_iter is None:
            return
        target = model[tree_iter][0]
        if remove_watched_folder(self.config, target):
            save_config(self.config)
            self._refresh_sources_ui()
            self.refresh_packages(auto_select_recommended=False)

    def _on_reset_folders_clicked(self, _btn: Gtk.Button) -> None:
        self.config.watched_folders = [DEFAULT_PROJECTS_DIR]
        save_config(self.config)
        self._refresh_sources_ui()
        self.refresh_packages(auto_select_recommended=False)

    def _on_copy_inbox_toggled(self, btn: Gtk.CheckButton) -> None:
        self.config.copy_dropped_to_inbox = btn.get_active()
        save_config(self.config)

    def _on_change_inbox_clicked(self, _btn: Gtk.Button) -> None:
        dialog = Gtk.FileChooserDialog(
            title="Select Inbox Folder for Dropped & Downloaded .deb Files",
            parent=self,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL,
            Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OPEN,
            Gtk.ResponseType.OK,
        )
        current = Path(self.config.inbox_dir or DEFAULT_INBOX_DIR).expanduser()
        if current.exists():
            dialog.set_current_folder(str(current))
        elif Path(DEFAULT_PROJECTS_DIR).exists():
            dialog.set_current_folder(DEFAULT_PROJECTS_DIR)

        if dialog.run() == Gtk.ResponseType.OK:
            chosen = dialog.get_filename()
            dialog.destroy()
            if chosen:
                self.config.inbox_dir = chosen
                save_config(self.config)
                self._refresh_sources_ui()
                self.status_label.set_text(f"Inbox folder set to {chosen}")
        else:
            dialog.destroy()

    def _on_reset_inbox_clicked(self, _btn: Gtk.Button) -> None:
        self.config.inbox_dir = DEFAULT_INBOX_DIR
        save_config(self.config)
        self._refresh_sources_ui()
        self.status_label.set_text(f"Inbox folder reset to {DEFAULT_INBOX_DIR}")

    def _on_inspect_tracked_file_clicked(self, _btn: Gtk.Button) -> None:
        sel = self.files_tree.get_selection()
        model, tree_iter = sel.get_selected()
        if tree_iter is None:
            return
        raw_path = model[tree_iter][2]
        pkg = self.pkg_by_path.get(raw_path) or self.pkg_by_path.get(
            str(Path(raw_path).expanduser())
        )
        if pkg:
            self._show_inspect_dialog(pkg)
        else:
            self._show_error("Package Not Loaded", f"File not available in scan results: {raw_path}")

    def _on_remove_tracked_file_clicked(self, _btn: Gtk.Button) -> None:
        sel = self.files_tree.get_selection()
        model, tree_iter = sel.get_selected()
        if tree_iter is None:
            return
        raw_path = model[tree_iter][2]
        self.config.tracked_files = [
            f for f in self.config.tracked_files if f != raw_path
        ]
        save_config(self.config)
        self._refresh_sources_ui()
        self.refresh_packages(auto_select_recommended=False)

    def _on_remove_url_clicked(self, _btn: Gtk.Button) -> None:
        sel = self.urls_tree.get_selection()
        model, tree_iter = sel.get_selected()
        if tree_iter is None:
            return
        url_val = model[tree_iter][2]
        self.config.tracked_urls = [
            u for u in self.config.tracked_urls if u.get("url") != url_val
        ]
        save_config(self.config)
        self._refresh_sources_ui()

    def _on_open_projects_clicked(self, _btn: Gtk.Button) -> None:
        target = Path(DEFAULT_PROJECTS_DIR)
        if target.exists():
            subprocess.Popen(["xdg-open", str(target)])
        else:
            self._show_error("Folder Not Found", f"Folder does not exist: {target}")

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


class DebManagerApp(Gtk.Application):
    """GTK Application wrapper."""

    def __init__(self) -> None:
        super().__init__(application_id=APP_ID)

    def do_activate(self) -> None:
        win = self.props.active_window
        if not win:
            win = DebManagerWindow(self)
            win.show_all()
        win.present()


def launch_gui() -> int:
    """Launch the Deb Manager GTK 3 desktop application."""
    app = DebManagerApp()
    return app.run(None)
