"""Native GTK 3 desktop interface for Deb Manager."""

from __future__ import annotations

import os
import shutil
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
from .deps import (
    STATUS_MISSING,
    STATUS_TOOL_UNAVAILABLE,
    STATUS_UP_TO_DATE,
    STATUS_UPGRADABLE,
    DependencyItem,
    DependencyScanResult,
    scan_dependencies,
)
from .guard import (
    ensure_guard_initialized,
    is_guard_configured,
    is_protected_package,
    verify_guard_password,
)
from .installer import (
    ActionResult,
    CleanupResult,
    UrlRefreshResult,
    autoremove_apt_packages,
    cleanup_older_builds,
    download_deb_from_url,
    import_local_paths,
    install_deb_packages,
    refresh_apt_cache,
    refresh_tracked_urls,
    remove_packages,
    run_all_in_one_upgrade,
    simulate_dependency_upgrades,
    simulate_install_packages,
    simulate_system_upgrade,
    upgrade_dependencies,
    verify_admin_password,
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

# Dependency ListStore columns
DEP_COL_SELECTED = 0
DEP_COL_NAME = 1
DEP_COL_SCOPE = 2
DEP_COL_INSTALLED = 3
DEP_COL_AVAILABLE = 4
DEP_COL_STATUS_MARKUP = 5
DEP_COL_AUTH_MARKUP = 6
DEP_COL_PROJECTS = 7
DEP_COL_KEY = 8
DEP_COL_STATUS = 9
DEP_COL_SOURCE_SCOPE = 10
DEP_COL_REQUIRES_ADMIN = 11
DEP_COL_CATEGORY = 12


def _format_display_path(path: Path) -> str:
    """Shorten paths under DEFAULT_PROJECTS_DIR for compact table display."""
    projects = Path(DEFAULT_PROJECTS_DIR)
    try:
        rel = path.resolve().relative_to(projects.resolve())
        return f"{projects.name}/{rel}"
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
        ensure_guard_initialized()
        self.config: AppConfig = load_config()
        self.scan_result: ScanResult = ScanResult()
        self.pkg_by_path: Dict[str, DebPackageInfo] = {}
        self.selected_paths: Set[str] = set()
        self.dep_scan_result: DependencyScanResult = DependencyScanResult()
        self.dep_by_key: Dict[str, DependencyItem] = {}
        self.selected_dep_keys: Set[str] = set()
        self._dep_scan_in_progress: bool = False
        self._removal_unlocked: bool = False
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
        self.refresh_dependencies(auto_select_actionable=True)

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
        hb.set_subtitle("System Software Updates & Local .deb Projects")

        rescan_btn = Gtk.Button(label="Rescan")
        rescan_btn.set_image(
            Gtk.Image.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        )
        rescan_btn.set_always_show_image(True)
        rescan_btn.set_tooltip_text("Rescan system software updates and local .deb folders")
        rescan_btn.connect("clicked", self._on_rescan_all_clicked)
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

        all_in_one_btn = Gtk.Button(label="System & All-in-One Upgrade")
        all_in_one_btn.get_style_context().add_class("suggested-action")
        all_in_one_btn.set_tooltip_text(
            "Check & upgrade all system software (APT, Flatpak, Snap, Firmware) and local .deb projects"
        )
        all_in_one_btn.connect("clicked", self._on_all_in_one_upgrade_clicked)
        hb.pack_end(all_in_one_btn)
        self.all_in_one_btn = all_in_one_btn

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
            label=f"Scans system software updates (APT, Flatpak, Snap, Firmware) plus local .deb packages & dependencies in {DEFAULT_PROJECTS_DIR}"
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
            self._build_dependencies_tab(), Gtk.Label(label="Update Manager & Dependencies")
        )
        self.notebook.append_page(
            self._build_sources_tab(), Gtk.Label(label="Watched Folders & URLs")
        )
        self.log_tab_index = self.notebook.append_page(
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

        self.unlock_removal_btn = Gtk.Button(label="Unlock Removal Section...")
        self.unlock_removal_btn.set_tooltip_text(
            "Removal / Uninstall section stays closed until unlocked with your hidden Delete Guard password"
        )
        self.unlock_removal_btn.connect("clicked", self._on_toggle_removal_section_clicked)
        sel_row.pack_end(self.unlock_removal_btn, False, False, 0)

        box.pack_start(sel_row, False, False, 0)

        action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

        self.preview_btn = Gtk.Button(label="Preview / Simulate")
        self.preview_btn.set_tooltip_text("Run unprivileged apt-get -s dry-run for selected packages")
        self.preview_btn.connect("clicked", self._on_preview_clicked)
        action_row.pack_start(self.preview_btn, False, False, 0)

        self.removal_panel = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.removal_panel.set_no_show_all(True)

        self.cleanup_old_btn = Gtk.Button(label="Clean Up Older Builds")
        self.cleanup_old_btn.set_tooltip_text("Move superseded older .deb builds to Trash")
        self.cleanup_old_btn.connect("clicked", self._on_cleanup_older_clicked)
        self.cleanup_old_btn.show()
        self.removal_panel.pack_start(self.cleanup_old_btn, False, False, 0)

        self.remove_btn = Gtk.Button(label="Uninstall Selected")
        self.remove_btn.get_style_context().add_class("destructive-action")
        self.remove_btn.connect("clicked", self._on_remove_selected_clicked)
        self.remove_btn.show()
        self.removal_panel.pack_start(self.remove_btn, False, False, 0)

        action_row.pack_end(self.removal_panel, False, False, 0)

        self.install_sel_btn = Gtk.Button(label="Install / Update Selected (0)")
        self.install_sel_btn.get_style_context().add_class("suggested-action")
        self.install_sel_btn.connect("clicked", self._on_install_selected_clicked)
        action_row.pack_end(self.install_sel_btn, False, False, 0)

        self.install_rec_btn = Gtk.Button(label="Install All Recommended (0)")
        self.install_rec_btn.connect("clicked", self._on_install_recommended_clicked)
        action_row.pack_end(self.install_rec_btn, False, False, 0)

        box.pack_start(action_row, False, False, 0)
        return box

    def _build_dependencies_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        box.set_margin_start(8)
        box.set_margin_end(8)

        # Top recommendation & action bar
        header_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.dep_summary_label = Gtk.Label(label="Scanning project & system dependencies...")
        self.dep_summary_label.set_xalign(0.0)
        header_row.pack_start(self.dep_summary_label, True, True, 0)

        self.dep_auth_combo = Gtk.ComboBoxText()
        self.dep_auth_combo.append("password_prompt", "Admin Password (Recommended)")
        self.dep_auth_combo.append("pkexec", "System Polkit (pkexec)")
        self.dep_auth_combo.set_active_id(self.config.elevation_mode or "password_prompt")
        self.dep_auth_combo.set_tooltip_text(
            "Recommended: enter admin password in-app once for APT upgrades; "
            "local npm/cargo/venv dependencies need no password."
        )
        self.dep_auth_combo.connect("changed", self._on_dep_auth_mode_changed)
        header_row.pack_end(self.dep_auth_combo, False, False, 0)
        header_row.pack_end(Gtk.Label(label="Elevation:"), False, False, 0)

        self.dep_apt_update_btn = Gtk.Button(label="Refresh All Updates")
        self.dep_apt_update_btn.set_tooltip_text(
            "Run apt-get update, refresh Flatpak metadata & tracked .deb URLs, and rescan all updates"
        )
        self.dep_apt_update_btn.connect("clicked", self._on_refresh_apt_clicked)
        header_row.pack_end(self.dep_apt_update_btn, False, False, 0)

        self.dep_scan_btn = Gtk.Button(label="Rescan")
        self.dep_scan_btn.connect("clicked", lambda _b: self.refresh_dependencies(auto_select_actionable=False))
        header_row.pack_end(self.dep_scan_btn, False, False, 0)

        box.pack_start(header_row, False, False, 0)

        # Filter & search row
        filter_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        rec_hint = Gtk.Label()
        rec_hint.set_xalign(0.0)
        rec_hint.set_markup(
            "<span foreground='#4a90d9'><b>Recommendation:</b></span> "
            "System &amp; APT items require your admin password; local project tools (npm/cargo/venv) run without a password."
        )
        rec_hint.get_style_context().add_class("dim-label")
        filter_row.pack_start(rec_hint, True, True, 0)

        self.dep_filter_combo = Gtk.ComboBoxText()
        self.dep_filter_combo.append("all", "Show: All")
        self.dep_filter_combo.append("actionable", "Show: Missing & Upgradable")
        self.dep_filter_combo.append("security_kernel", "Show: Security & Kernel Updates")
        self.dep_filter_combo.append("system", "Show: System APT Updates")
        self.dep_filter_combo.append("flatpak", "Show: Flatpak Updates")
        self.dep_filter_combo.append("snap", "Show: Snap Updates")
        self.dep_filter_combo.append("firmware", "Show: Firmware Updates")
        self.dep_filter_combo.append("project", "Show: Project Dependencies")
        self.dep_filter_combo.append("admin", "Show: Requires Admin Password")
        self.dep_filter_combo.append("no_admin", "Show: No Password Needed")
        self.dep_filter_combo.set_active_id("all")
        self.dep_filter_combo.connect("changed", lambda _w: self.dep_filter.refilter())
        filter_row.pack_end(self.dep_filter_combo, False, False, 0)

        self.dep_search_entry = Gtk.SearchEntry()
        self.dep_search_entry.set_placeholder_text("Filter dependency or project...")
        self.dep_search_entry.set_width_chars(24)
        self.dep_search_entry.connect("search-changed", lambda _w: self.dep_filter.refilter())
        filter_row.pack_end(self.dep_search_entry, False, False, 0)

        box.pack_start(filter_row, False, False, 0)

        # Dependency ListStore & TreeView
        self.dep_store = Gtk.ListStore(
            bool,  # DEP_COL_SELECTED
            str,   # DEP_COL_NAME
            str,   # DEP_COL_SCOPE
            str,   # DEP_COL_INSTALLED
            str,   # DEP_COL_AVAILABLE
            str,   # DEP_COL_STATUS_MARKUP
            str,   # DEP_COL_AUTH_MARKUP
            str,   # DEP_COL_PROJECTS
            str,   # DEP_COL_KEY
            str,   # DEP_COL_STATUS
            str,   # DEP_COL_SOURCE_SCOPE
            bool,  # DEP_COL_REQUIRES_ADMIN
            str,   # DEP_COL_CATEGORY
        )
        self.dep_filter = self.dep_store.filter_new()
        self.dep_filter.set_visible_func(self._filter_dep_row_visible)
        self.dep_sort = Gtk.TreeModelSort(model=self.dep_filter)

        self.dep_tree = Gtk.TreeView(model=self.dep_sort)
        toggle_r = Gtk.CellRendererToggle()
        toggle_r.connect("toggled", self._on_dep_row_toggled)
        c_sel = Gtk.TreeViewColumn("", toggle_r, active=DEP_COL_SELECTED)
        c_sel.set_fixed_width(36)
        self.dep_tree.append_column(c_sel)

        for title, col_id, width, bold, is_markup in [
            ("Dependency", DEP_COL_NAME, 175, True, False),
            ("Scope", DEP_COL_SCOPE, 115, False, False),
            ("Installed", DEP_COL_INSTALLED, 110, False, False),
            ("Upgradable / Candidate", DEP_COL_AVAILABLE, 130, False, False),
            ("Status", DEP_COL_STATUS_MARKUP, 190, False, True),
            ("Admin Auth", DEP_COL_AUTH_MARKUP, 145, False, True),
            ("Used By / Source", DEP_COL_PROJECTS, 150, False, False),
        ]:
            renderer = Gtk.CellRendererText()
            if bold:
                renderer.set_property("weight", Pango.Weight.BOLD)
            if is_markup:
                col = Gtk.TreeViewColumn(title, renderer, markup=col_id)
            else:
                col = Gtk.TreeViewColumn(title, renderer, text=col_id)
            col.set_resizable(True)
            col.set_min_width(width)
            col.set_sort_column_id(col_id)
            if col_id == DEP_COL_PROJECTS:
                col.set_expand(True)
            self.dep_tree.append_column(col)

        dep_scroll = Gtk.ScrolledWindow()
        dep_scroll.set_shadow_type(Gtk.ShadowType.IN)
        dep_scroll.add(self.dep_tree)
        box.pack_start(dep_scroll, True, True, 0)

        # Selection & Action rows
        sel_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        btn_act = Gtk.Button(label="Select Missing & Upgradable")
        btn_act.connect("clicked", self._on_dep_select_actionable_clicked)
        sel_row.pack_start(btn_act, False, False, 0)

        btn_miss = Gtk.Button(label="Select Project Missing")
        btn_miss.connect("clicked", self._on_dep_select_missing_clicked)
        sel_row.pack_start(btn_miss, False, False, 0)

        btn_all = Gtk.Button(label="Select All")
        btn_all.connect("clicked", self._on_dep_select_all_clicked)
        sel_row.pack_start(btn_all, False, False, 0)

        btn_clr = Gtk.Button(label="Clear")
        btn_clr.connect("clicked", self._on_dep_clear_clicked)
        sel_row.pack_start(btn_clr, False, False, 0)
        box.pack_start(sel_row, False, False, 0)

        act_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.dep_preview_btn = Gtk.Button(label="Dry-Run Preview")
        self.dep_preview_btn.set_tooltip_text(
            "Simulate selected APT updates, or simulate full system APT upgrade when none selected"
        )
        self.dep_preview_btn.connect("clicked", self._on_dep_preview_clicked)
        act_row.pack_start(self.dep_preview_btn, False, False, 0)

        self.dep_removal_panel = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.dep_removal_panel.set_no_show_all(True)
        self.dep_autoremove_btn = Gtk.Button(label="Clean Unused (0)")
        self.dep_autoremove_btn.set_tooltip_text("Run apt-get autoremove to clean unused dependencies & old kernels")
        self.dep_autoremove_btn.connect("clicked", self._on_autoremove_clicked)
        self.dep_autoremove_btn.show()
        self.dep_removal_panel.pack_start(self.dep_autoremove_btn, False, False, 0)
        act_row.pack_start(self.dep_removal_panel, False, False, 0)

        self.dep_upgrade_sel_btn = Gtk.Button(label="Install / Upgrade Selected (0)")
        self.dep_upgrade_sel_btn.connect("clicked", self._on_dep_upgrade_selected_clicked)
        act_row.pack_end(self.dep_upgrade_sel_btn, False, False, 0)

        self.dep_upgrade_all_btn = Gtk.Button(label="All-in-One Upgrade (0)")
        self.dep_upgrade_all_btn.get_style_context().add_class("suggested-action")
        self.dep_upgrade_all_btn.connect("clicked", self._on_all_in_one_upgrade_clicked)
        act_row.pack_end(self.dep_upgrade_all_btn, False, False, 0)

        box.pack_start(act_row, False, False, 0)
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
        """Return deduplicated list of superseded older .deb paths, keeping installed protected builds."""
        seen: Set[str] = set()
        older_paths: List[Path] = []
        for pkg in self.scan_result.packages:
            if pkg.is_older_variant:
                continue
            is_prot = is_protected_package(pkg.package)
            for p in pkg.older_paths:
                if is_prot and pkg.installed_version and f"_{pkg.installed_version}_" in p.name:
                    continue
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
        if hasattr(self, "dep_upgrade_sel_btn"):
            self._update_dep_buttons()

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
        if self.is_busy or not self._removal_unlocked:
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
        if not self._prompt_delete_guard_password(
            f"Delete Protection is active.\n\nEnter the generated Delete Guard password "
            f"(saved in your hidden .txt file) to move {len(existing)} older .deb file(s) to Trash."
        ):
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

        proceed, use_pkexec, admin_pw = self._acquire_elevation(
            f"Installing/updating {len(pkgs)} local .deb package(s) requires administrator privileges."
        )
        if not proceed:
            return

        names = ", ".join(f"{p.package} ({p.version})" for p in pkgs[:5])
        if len(pkgs) > 5:
            names += f", and {len(pkgs) - 5} more"
        self._append_log(f"\n=== Installing/Updating {len(pkgs)} package(s): {names} ===")
        self._set_busy(True, f"Installing {len(pkgs)} package(s)...")
        self.notebook.set_current_page(self.log_tab_index)

        paths = [p.path for p in pkgs]

        def worker() -> None:
            res = install_deb_packages(
                paths,
                use_pkexec=use_pkexec,
                allow_downgrades=allow_downgrades,
                on_log=lambda m: GLib.idle_add(self._append_log, m),
                admin_password=admin_pw,
            )
            GLib.idle_add(self._on_apt_action_finished, res, None)

        threading.Thread(target=worker, daemon=True).start()

    def _prompt_delete_guard_password(self, reason_text: str) -> bool:
        """Require the generated Delete Guard password before uninstalling or deleting apps."""
        ensure_guard_initialized()
        if not is_guard_configured():
            return True

        dialog = Gtk.Dialog(
            title="Delete Guard Password Required",
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
        )
        dialog.set_default_size(460, 210)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        unlock_btn = dialog.add_button("Unlock Delete Action", Gtk.ResponseType.OK)
        unlock_btn.get_style_context().add_class("destructive-action")
        dialog.set_default_response(Gtk.ResponseType.OK)

        area = dialog.get_content_area()
        area.set_spacing(10)
        area.set_margin_top(14)
        area.set_margin_bottom(10)
        area.set_margin_start(16)
        area.set_margin_end(16)

        info_lbl = Gtk.Label(label=reason_text)
        info_lbl.set_xalign(0.0)
        info_lbl.set_line_wrap(True)
        area.add(info_lbl)

        pw_entry = Gtk.Entry()
        pw_entry.set_visibility(False)
        pw_entry.set_activates_default(True)
        pw_entry.set_placeholder_text("Enter generated Delete Guard password...")
        area.add(pw_entry)

        show_chk = Gtk.CheckButton(label="Show password")
        show_chk.connect("toggled", lambda b: pw_entry.set_visibility(b.get_active()))
        area.add(show_chk)

        err_lbl = Gtk.Label()
        err_lbl.set_xalign(0.0)
        area.add(err_lbl)
        area.show_all()

        while True:
            resp = dialog.run()
            if resp != Gtk.ResponseType.OK:
                pw_entry.set_text("")
                dialog.destroy()
                return False

            candidate = pw_entry.get_text()
            if verify_guard_password(candidate):
                pw_entry.set_text("")
                dialog.destroy()
                return True
            pw_entry.set_text("")
            pw_entry.grab_focus()
            err_lbl.set_markup(
                "<span foreground='#c62828'>Incorrect Delete Guard password. Action blocked to prevent accidental deletion.</span>"
            )

    def _on_toggle_removal_section_clicked(self, _btn: Gtk.Button) -> None:
        if self._removal_unlocked:
            self._removal_unlocked = False
            self.removal_panel.hide()
            self.dep_removal_panel.hide()
            self.unlock_removal_btn.set_label("Unlock Removal Section...")
            self.status_label.set_text("Package Removal section locked.")
            return

        if not self._prompt_delete_guard_password(
            "The Package Removal section is locked so you do not accidentally remove or delete apps.\n\n"
            "Enter the generated Delete Guard password (stored in your hidden .txt file) to open it."
        ):
            return

        self._removal_unlocked = True
        self.removal_panel.show()
        self.dep_removal_panel.show()
        self.unlock_removal_btn.set_label("Lock Removal Section")
        self.status_label.set_text("Package Removal section unlocked.")

    def _on_remove_selected_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_busy or not self._removal_unlocked:
            return
        removable = [
            p.package
            for p in self._get_selected_packages()
            if p.installed_version is not None
        ]
        if not removable:
            return

        protected = [name for name in removable if is_protected_package(name)]
        if protected:
            self._show_error(
                "Protected App Cannot Be Deleted",
                f"The installed version of {', '.join(protected)} is protected and cannot be deleted "
                "or uninstalled — it can only be upgraded when a newer version is available.",
            )
            return

        if not self._prompt_delete_guard_password(
            f"Delete Protection is active to prevent accidentally uninstalling apps.\n\n"
            f"Enter the generated Delete Guard password (stored in a hidden .txt file) "
            f"to uninstall: {', '.join(removable)}"
        ):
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

        proceed, use_pkexec, admin_pw = self._acquire_elevation(
            f"Uninstalling {len(removable)} package(s) requires administrator privileges."
        )
        if not proceed:
            return

        self._append_log(f"\n=== Uninstalling: {', '.join(removable)} ===")
        self._set_busy(True, f"Removing {len(removable)} package(s)...")
        self.notebook.set_current_page(self.log_tab_index)

        removed_set = set(removable)

        def worker() -> None:
            res = remove_packages(
                removable,
                use_pkexec=use_pkexec,
                on_log=lambda m: GLib.idle_add(self._append_log, m),
                admin_password=admin_pw,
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
        self.refresh_dependencies(auto_select_actionable=False)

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

    # ---- Dependencies & System Upgrades Tab Handlers ----

    def _on_rescan_all_clicked(self, _btn: Gtk.Button) -> None:
        self.refresh_packages(auto_select_recommended=False)
        self.refresh_dependencies(auto_select_actionable=False)

    def _on_dep_auth_mode_changed(self, combo: Gtk.ComboBoxText) -> None:
        if self._building_ui:
            return
        mode = combo.get_active_id() or "password_prompt"
        self.config.elevation_mode = mode
        save_config(self.config)

    def refresh_dependencies(
        self, auto_select_actionable: bool = False, flatpak_cached: bool = True
    ) -> None:
        """Scan project manifests, system APT updates, and Flatpak updates."""
        if self._dep_scan_in_progress:
            return
        self._dep_scan_in_progress = True
        if hasattr(self, "dep_scan_btn"):
            self.dep_scan_btn.set_sensitive(False)
            self.dep_summary_label.set_text("Scanning project, APT, & Flatpak updates...")

        def worker() -> None:
            try:
                res = scan_dependencies(self.config, flatpak_cached=flatpak_cached)
            except Exception as exc:
                res = DependencyScanResult(errors=[f"Dependency scan error: {exc}"])
            GLib.idle_add(self._on_dep_scan_finished, res, auto_select_actionable)

        threading.Thread(target=worker, daemon=True).start()

    def _on_dep_scan_finished(
        self, res: DependencyScanResult, auto_select_actionable: bool
    ) -> None:
        self._dep_scan_in_progress = False
        if hasattr(self, "dep_scan_btn"):
            self.dep_scan_btn.set_sensitive(True)
        self.dep_scan_result = res
        self.dep_by_key = {item.key: item for item in res.items}

        if auto_select_actionable:
            self.selected_dep_keys = {item.key for item in res.actionable_items}
        else:
            self.selected_dep_keys = {k for k in self.selected_dep_keys if k in self.dep_by_key}

        self._rebuild_dep_store()
        self._update_dep_buttons()

    def _dep_status_markup(self, item: DependencyItem) -> str:
        text = GLib.markup_escape_text(item.status_label())
        if item.status == STATUS_MISSING:
            return f"<span foreground='#c62828' weight='bold'>{text}</span>"
        if item.status == STATUS_UPGRADABLE:
            return f"<span foreground='#e65100' weight='bold'>{text}</span>"
        if item.status == STATUS_UP_TO_DATE:
            return f"<span foreground='#2e7d32'>{text}</span>"
        return f"<span foreground='#616161'>{text}</span>"

    def _dep_auth_markup(self, item: DependencyItem) -> str:
        text = GLib.markup_escape_text(item.auth_label())
        if item.requires_admin:
            return f"<span foreground='#e65100'>{text}</span>"
        return f"<span foreground='#1565c0'>{text}</span>"

    def _rebuild_dep_store(self) -> None:
        self.dep_store.clear()
        eco_labels = {
            "apt-project": "Project (APT)",
            "apt-system": "System (APT)",
            "flatpak": "Flatpak",
            "snap": "Snap",
            "fwupd": "Firmware (fwupd)",
            "npm": "Project (npm)",
            "cargo": "Project (Cargo)",
            "pip": "Project (pip)",
        }
        for item in self.dep_scan_result.items:
            scope_lbl = eco_labels.get(item.ecosystem, item.ecosystem)
            if item.category == "security":
                scope_lbl = "Security (APT)"
            elif item.category == "kernel":
                scope_lbl = "Kernel (APT)"
            elif item.ecosystem == "flatpak" and item.flatpak_scope:
                scope_lbl = f"Flatpak ({item.flatpak_scope})"
            self.dep_store.append(
                [
                    item.key in self.selected_dep_keys,
                    item.name,
                    scope_lbl,
                    item.installed_version or "—",
                    item.available_version or "—",
                    self._dep_status_markup(item),
                    self._dep_auth_markup(item),
                    item.projects_label(),
                    item.key,
                    item.status,
                    item.source_scope,
                    item.requires_admin,
                    item.category,
                ]
            )

    def _filter_dep_row_visible(
        self, model: Gtk.TreeModel, iter_: Gtk.TreeIter, _data: object
    ) -> bool:
        mode = self.dep_filter_combo.get_active_id() or "all"
        status = model[iter_][DEP_COL_STATUS]
        scope = model[iter_][DEP_COL_SOURCE_SCOPE]
        req_admin = model[iter_][DEP_COL_REQUIRES_ADMIN]
        cat = model[iter_][DEP_COL_CATEGORY]

        if mode == "actionable" and status not in (STATUS_MISSING, STATUS_UPGRADABLE):
            return False
        if mode == "security_kernel" and cat not in ("security", "kernel"):
            return False
        if mode == "system" and scope != "System":
            return False
        if mode == "flatpak" and cat != "flatpak":
            return False
        if mode == "snap" and cat != "snap":
            return False
        if mode == "firmware" and cat != "firmware":
            return False
        if mode == "project" and scope != "Project":
            return False
        if mode == "admin" and not req_admin:
            return False
        if mode == "no_admin" and req_admin:
            return False

        query = self.dep_search_entry.get_text().strip().lower()
        if query:
            hay = (
                f"{model[iter_][DEP_COL_NAME]} {model[iter_][DEP_COL_SCOPE]} "
                f"{model[iter_][DEP_COL_PROJECTS]}"
            ).lower()
            if query not in hay:
                return False
        return True

    def _update_dep_buttons(self) -> None:
        sr = self.dep_scan_result
        actionable_count = len(sr.actionable_items)
        deb_rec_count = len(self.scan_result.recommended_packages)
        all_in_one_total = actionable_count + deb_rec_count
        sel_count = len(self.selected_dep_keys)
        extra_parts = ""
        if sr.snap_count:
            extra_parts += f", <span foreground='#00695c'><b>{sr.snap_count}</b> Snap</span>"
        if sr.fwupd_count:
            extra_parts += f", <span foreground='#4527a0'><b>{sr.fwupd_count}</b> Firmware</span>"
        self.dep_summary_label.set_markup(
            f"<b>{len(sr.items)}</b> item(s) — "
            f"<span foreground='#c62828'><b>{sr.missing_count}</b> missing</span>, "
            f"<span foreground='#b71c1c'><b>{sr.security_count}</b> security</span>, "
            f"<span foreground='#6a1b9a'><b>{sr.kernel_count}</b> kernel</span>, "
            f"<span foreground='#e65100'><b>{sr.upgradable_count}</b> upgradable</span>, "
            f"<span foreground='#0277bd'><b>{sr.flatpak_count}</b> Flatpak</span>"
            f"{extra_parts} "
            f"({sr.admin_needed_count} admin)"
        )
        self.dep_upgrade_sel_btn.set_label(f"Install / Upgrade Selected ({sel_count})")
        self.dep_upgrade_sel_btn.set_sensitive(not self.is_busy and sel_count > 0)
        all_label = (
            f"All-in-One Upgrade ({all_in_one_total})"
            if all_in_one_total > 0
            else "System & All-in-One Upgrade"
        )
        self.dep_upgrade_all_btn.set_label(all_label)
        self.dep_upgrade_all_btn.set_sensitive(not self.is_busy)
        if hasattr(self, "all_in_one_btn"):
            self.all_in_one_btn.set_label(all_label)
            self.all_in_one_btn.set_sensitive(not self.is_busy)
        self.dep_autoremove_btn.set_label(
            f"Clean Unused ({sr.autoremove_count})" if sr.autoremove_count else "Clean Unused"
        )
        self.dep_autoremove_btn.set_sensitive(not self.is_busy and sr.autoremove_count > 0)
        self.dep_preview_btn.set_sensitive(not self.is_busy)
        self.dep_apt_update_btn.set_sensitive(not self.is_busy)
        self.dep_scan_btn.set_sensitive(not self.is_busy and not self._dep_scan_in_progress)

    def _on_dep_row_toggled(self, _renderer: Gtk.CellRendererToggle, path_str: str) -> None:
        sort_iter = self.dep_sort.get_iter_from_string(path_str)
        if sort_iter is None:
            return
        filter_iter = self.dep_sort.convert_iter_to_child_iter(sort_iter)
        child_iter = self.dep_filter.convert_iter_to_child_iter(filter_iter)
        key = self.dep_store[child_iter][DEP_COL_KEY]
        new_val = not self.dep_store[child_iter][DEP_COL_SELECTED]
        self.dep_store[child_iter][DEP_COL_SELECTED] = new_val
        if new_val:
            self.selected_dep_keys.add(key)
        else:
            self.selected_dep_keys.discard(key)
        self._update_dep_buttons()

    def _set_dep_selection_predicate(self, predicate) -> None:
        self.selected_dep_keys.clear()
        for row in self.dep_store:
            item = self.dep_by_key.get(row[DEP_COL_KEY])
            checked = bool(item and predicate(item))
            row[DEP_COL_SELECTED] = checked
            if checked:
                self.selected_dep_keys.add(row[DEP_COL_KEY])
        self._update_dep_buttons()

    def _on_dep_select_actionable_clicked(self, _btn: Gtk.Button) -> None:
        self._set_dep_selection_predicate(lambda i: i.actionable)

    def _on_dep_select_missing_clicked(self, _btn: Gtk.Button) -> None:
        self._set_dep_selection_predicate(lambda i: i.status == STATUS_MISSING)

    def _on_dep_select_all_clicked(self, _btn: Gtk.Button) -> None:
        self._set_dep_selection_predicate(lambda i: i.status != STATUS_TOOL_UNAVAILABLE)

    def _on_dep_clear_clicked(self, _btn: Gtk.Button) -> None:
        self._set_dep_selection_predicate(lambda _i: False)

    def _get_selected_dep_items(self) -> List[DependencyItem]:
        return [
            self.dep_by_key[k]
            for k in self.selected_dep_keys
            if k in self.dep_by_key
        ]

    def _prompt_admin_password(self, reason_text: str) -> Optional[str]:
        """Show recommended in-app admin password dialog and verify via sudo before running."""
        if os.geteuid() == 0:
            return ""

        dialog = Gtk.Dialog(
            title="Administrator Password Required",
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
        )
        dialog.set_default_size(450, 210)
        cancel_btn = dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        auth_btn = dialog.add_button("Authenticate & Continue", Gtk.ResponseType.OK)
        auth_btn.get_style_context().add_class("suggested-action")
        dialog.set_default_response(Gtk.ResponseType.OK)

        area = dialog.get_content_area()
        area.set_spacing(10)
        area.set_margin_top(14)
        area.set_margin_bottom(10)
        area.set_margin_start(16)
        area.set_margin_end(16)

        info_lbl = Gtk.Label(label=reason_text)
        info_lbl.set_xalign(0.0)
        info_lbl.set_line_wrap(True)
        area.add(info_lbl)

        pw_entry = Gtk.Entry()
        pw_entry.set_visibility(False)
        pw_entry.set_activates_default(True)
        pw_entry.set_placeholder_text("Enter sudo / administrator password...")
        area.add(pw_entry)

        show_chk = Gtk.CheckButton(label="Show password")
        show_chk.connect("toggled", lambda b: pw_entry.set_visibility(b.get_active()))
        area.add(show_chk)

        err_lbl = Gtk.Label()
        err_lbl.set_xalign(0.0)
        area.add(err_lbl)
        area.show_all()

        while True:
            resp = dialog.run()
            if resp != Gtk.ResponseType.OK:
                pw_entry.set_text("")
                dialog.destroy()
                return None

            password = pw_entry.get_text()
            ok, msg = verify_admin_password(password)
            if ok:
                pw_entry.set_text("")
                dialog.destroy()
                return password
            pw_entry.set_text("")
            pw_entry.grab_focus()
            err_lbl.set_markup(
                f"<span foreground='#c62828'>{GLib.markup_escape_text(msg)}</span>"
            )

    def _acquire_elevation(self, reason_text: str) -> Tuple[bool, bool, Optional[str]]:
        """Return (proceed, use_pkexec, admin_password) per user's recommended elevation mode."""
        mode = self.dep_auth_combo.get_active_id() or self.config.elevation_mode or "password_prompt"
        if mode == "pkexec":
            return True, True, None
        pw = self._prompt_admin_password(reason_text)
        if pw is None:
            return False, False, None
        return True, False, pw

    def _on_refresh_apt_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_busy:
            return
        proceed, use_pkexec, pw = self._acquire_elevation(
            "Refreshing all update sources (APT apt-get update, Flatpak remotes, and tracked .deb URLs) "
            "requires your admin password for APT."
        )
        if not proceed:
            return

        self._append_log("\n=== Refreshing All Update Sources (APT + Flatpak + Tracked URLs) ===")
        self._set_busy(True, "Refreshing APT, Flatpak & .deb URLs...")
        self.notebook.set_current_page(self.log_tab_index)

        def worker() -> None:
            res = refresh_apt_cache(
                use_pkexec=use_pkexec,
                admin_password=pw,
                on_log=lambda m: GLib.idle_add(self._append_log, m),
            )
            if self.config.tracked_urls:
                GLib.idle_add(self._append_log, "[URLs] Checking tracked .deb URLs...")
                refresh_tracked_urls(
                    self.config,
                    on_log=lambda m: GLib.idle_add(self._append_log, m),
                )
            GLib.idle_add(self._on_refresh_all_finished, res)

        threading.Thread(target=worker, daemon=True).start()

    def _on_refresh_all_finished(self, res: ActionResult) -> None:
        self._set_busy(False, res.message)
        self.refresh_dependencies(auto_select_actionable=False, flatpak_cached=False)
        self.refresh_packages(auto_select_recommended=False)
        if not res.success:
            self._show_error("Update Refresh Failed", res.message)
        else:
            self.notebook.set_current_page(1)

    def _on_autoremove_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_busy:
            return
        proceed, use_pkexec, pw = self._acquire_elevation(
            f"Removing {self.dep_scan_result.autoremove_count} unused package(s) via "
            "apt-get autoremove requires administrator privileges."
        )
        if not proceed:
            return
        self._append_log("\n=== Cleaning Unused Packages (apt-get autoremove) ===")
        self._set_busy(True, "Cleaning unused packages...")
        self.notebook.set_current_page(self.log_tab_index)

        def worker() -> None:
            res = autoremove_apt_packages(
                use_pkexec=use_pkexec,
                admin_password=pw,
                on_log=lambda m: GLib.idle_add(self._append_log, m),
            )
            GLib.idle_add(self._on_dep_action_finished, res)

        threading.Thread(target=worker, daemon=True).start()

    def _on_dep_preview_clicked(self, _btn: Gtk.Button) -> None:
        items = self._get_selected_dep_items()
        apt_names = [i.name for i in items if i.ecosystem in ("apt-project", "apt-system")]
        if items and apt_names:
            res = simulate_dependency_upgrades(apt_names)
            header = "Dependency Dry-Run Preview"
        else:
            res = simulate_system_upgrade(full_upgrade=False)
            header = "System APT Upgrade Dry-Run Preview"
        self._append_log(f"\n=== {header} ===\n{res.output or res.message}")
        self.notebook.set_current_page(self.log_tab_index)
        self.status_label.set_text(res.message)

    def _on_dep_upgrade_selected_clicked(self, _btn: Gtk.Button) -> None:
        items = self._get_selected_dep_items()
        if items:
            self._start_dependency_upgrade(items)

    def _on_all_in_one_upgrade_clicked(self, _btn: Gtk.Button) -> None:
        if self.is_busy:
            return
        rec_debs = list(self.scan_result.recommended_packages)
        actionable = list(self.dep_scan_result.actionable_items)

        apt_items = [i for i in actionable if i.ecosystem in ("apt-project", "apt-system")]
        missing_apt_items = [
            i for i in actionable if i.ecosystem == "apt-project" and i.status == STATUS_MISSING
        ]
        fp_items = [i for i in actionable if i.ecosystem == "flatpak"]
        snap_items = [i for i in actionable if i.ecosystem == "snap"]
        fw_items = [i for i in actionable if i.ecosystem == "fwupd"]
        local_items = [i for i in actionable if i.ecosystem in ("npm", "cargo", "pip")]

        has_flatpak = shutil.which("flatpak") is not None or bool(fp_items)
        has_snap = shutil.which("snap") is not None or bool(snap_items)
        has_fwupd = shutil.which("fwupdmgr") is not None or bool(fw_items)
        all_in_one_total = len(rec_debs) + len(actionable)

        dialog = Gtk.Dialog(
            title="System & All-in-One Upgrade",
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
        )
        dialog.set_default_size(520, 300)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        run_btn = dialog.add_button("Upgrade Now", Gtk.ResponseType.OK)
        run_btn.get_style_context().add_class("suggested-action")
        dialog.set_default_response(Gtk.ResponseType.OK)

        area = dialog.get_content_area()
        area.set_spacing(8)
        area.set_margin_top(12)
        area.set_margin_bottom(10)
        area.set_margin_start(14)
        area.set_margin_end(14)

        summary_lines = [
            f"• {len(apt_items)} currently cached APT system/project update(s)",
            f"• {len(fp_items)} cached Flatpak update(s)" if has_flatpak else "• Flatpak not installed",
        ]
        if has_snap:
            summary_lines.append(f"• {len(snap_items)} cached Snap update(s)")
        if has_fwupd:
            summary_lines.append(f"• {len(fw_items)} cached Firmware update(s)")
        if rec_debs:
            summary_lines.append(f"• {len(rec_debs)} local .deb update/install(s)")
        if local_items:
            summary_lines.append(f"• {len(local_items)} local project tool update(s) (no password)")

        header_lbl = Gtk.Label()
        header_lbl.set_xalign(0.0)
        header_lbl.set_markup("<b>Upgrade all system software and local project packages:</b>")
        area.add(header_lbl)

        summary_lbl = Gtk.Label(label="\n".join(summary_lines))
        summary_lbl.set_xalign(0.0)
        summary_lbl.get_style_context().add_class("dim-label")
        area.add(summary_lbl)

        refresh_chk = Gtk.CheckButton(
            label="Refresh package lists first (apt-get update & tracked .deb URLs)"
        )
        refresh_chk.set_active(all_in_one_total == 0)
        area.add(refresh_chk)

        sys_apt_chk = Gtk.CheckButton(
            label="Upgrade all system APT software (apt-get upgrade --with-new-pkgs)"
        )
        sys_apt_chk.set_active(True)
        area.add(sys_apt_chk)

        full_upg_chk = Gtk.CheckButton(
            label="Use full distribution upgrade (apt-get dist-upgrade)"
        )
        full_upg_chk.set_active(False)
        area.add(full_upg_chk)

        fp_chk = None
        if has_flatpak:
            fp_chk = Gtk.CheckButton(label="Upgrade all Flatpak apps & runtimes")
            fp_chk.set_active(True)
            area.add(fp_chk)

        snap_chk = None
        if has_snap:
            snap_chk = Gtk.CheckButton(label="Upgrade all Snap packages")
            snap_chk.set_active(True)
            area.add(snap_chk)

        fw_chk = None
        if has_fwupd:
            fw_chk = Gtk.CheckButton(label="Install device firmware updates (fwupdmgr)")
            fw_chk.set_active(bool(fw_items))
            area.add(fw_chk)

        deb_chk = None
        if rec_debs:
            deb_chk = Gtk.CheckButton(
                label=f"Install/update {len(rec_debs)} recommended local .deb package(s)"
            )
            deb_chk.set_active(True)
            area.add(deb_chk)

        local_chk = None
        if local_items:
            local_chk = Gtk.CheckButton(
                label=f"Update {len(local_items)} local project tool(s) (npm/cargo/pip)"
            )
            local_chk.set_active(True)
            area.add(local_chk)

        auto_chk = None
        if self._removal_unlocked and self.dep_scan_result.autoremove_count > 0:
            auto_chk = Gtk.CheckButton(
                label=f"Also clean {self.dep_scan_result.autoremove_count} unused package(s) (apt autoremove)"
            )
            area.add(auto_chk)

        area.show_all()
        resp = dialog.run()
        do_refresh = refresh_chk.get_active()
        do_sys_apt = sys_apt_chk.get_active()
        do_full_upg = full_upg_chk.get_active()
        do_fp = bool(fp_chk and fp_chk.get_active())
        do_snap = bool(snap_chk and snap_chk.get_active())
        do_fw = bool(fw_chk and fw_chk.get_active())
        do_debs = bool(deb_chk and deb_chk.get_active())
        do_locals = bool(local_chk and local_chk.get_active())
        run_auto = bool(auto_chk and auto_chk.get_active())
        dialog.destroy()
        if resp != Gtk.ResponseType.OK:
            return

        chosen_debs = [p.path for p in rec_debs] if do_debs else []
        chosen_locals = local_items if do_locals else []
        missing_apt_names = [i.name for i in missing_apt_items] if do_sys_apt else []
        needs_admin = bool(
            do_refresh
            or do_sys_apt
            or do_full_upg
            or do_fp
            or do_snap
            or do_fw
            or chosen_debs
            or run_auto
        )
        if not needs_admin and not chosen_locals:
            return

        use_pkexec = False
        admin_pw: Optional[str] = None
        if needs_admin:
            proceed, use_pkexec, admin_pw = self._acquire_elevation(
                "System & All-in-One Upgrade requires your administrator password once for APT, "
                "system software, and .deb updates."
            )
            if not proceed:
                return

        self._append_log(
            f"\n=== System & All-in-One Upgrade: refresh={do_refresh}, system_apt={do_sys_apt or do_full_upg}, "
            f"flatpak={do_fp}, snap={do_snap}, firmware={do_fw}, debs={len(chosen_debs)} ==="
        )
        self._set_busy(True, "Running System & All-in-One Upgrade...")
        self.notebook.set_current_page(self.log_tab_index)

        def worker() -> None:
            res = run_all_in_one_upgrade(
                deb_paths=chosen_debs,
                apt_packages=[],
                flatpak_items=fp_items if do_fp else [],
                local_items=chosen_locals,
                run_autoremove=run_auto,
                use_pkexec=use_pkexec,
                admin_password=admin_pw,
                on_log=lambda m: GLib.idle_add(self._append_log, m),
                refresh_sources=do_refresh,
                cfg=self.config,
                upgrade_system_apt_all=do_sys_apt or do_full_upg,
                full_upgrade=do_full_upg,
                missing_apt_packages=missing_apt_names,
                upgrade_all_flatpaks=do_fp,
                snap_items=snap_items if do_snap else [],
                upgrade_all_snaps=do_snap,
                fwupd_items=fw_items if do_fw else [],
                upgrade_firmware=do_fw,
            )
            GLib.idle_add(self._on_dep_action_finished, res)

        threading.Thread(target=worker, daemon=True).start()

    def _start_dependency_upgrade(self, items: List[DependencyItem]) -> None:
        if self.is_busy:
            return
        apt_items = [i for i in items if i.ecosystem in ("apt-project", "apt-system")]
        fp_items = [i for i in items if i.ecosystem == "flatpak"]
        snap_items = [i for i in items if i.ecosystem == "snap"]
        fw_items = [i for i in items if i.ecosystem == "fwupd"]
        local_items = [
            i for i in items
            if i.ecosystem in ("npm", "cargo", "pip") and i.status != STATUS_TOOL_UNAVAILABLE
        ]
        if not apt_items and not fp_items and not snap_items and not fw_items and not local_items:
            return

        admin_count = (
            len(apt_items)
            + len(snap_items)
            + len(fw_items)
            + sum(1 for i in fp_items if i.requires_admin)
        )
        no_admin_count = len(local_items) + sum(1 for i in fp_items if not i.requires_admin)

        use_pkexec = False
        admin_pw: Optional[str] = None
        if admin_count > 0:
            local_note = (
                f" ({no_admin_count} user/local item(s) will update without a password.)"
                if no_admin_count
                else ""
            )
            proceed, use_pkexec, admin_pw = self._acquire_elevation(
                f"{admin_count} system/APT package(s) require administrator privileges "
                f"to install or upgrade.{local_note}"
            )
            if not proceed:
                return

        apt_names = [i.name for i in apt_items]
        self._append_log(
            f"\n=== Installing/Upgrading {len(apt_names)} APT + {len(fp_items)} Flatpak + "
            f"{len(snap_items)} Snap + {len(fw_items)} Firmware + {len(local_items)} local item(s) ==="
        )
        self._set_busy(True, "Upgrading selected items...")
        self.notebook.set_current_page(self.log_tab_index)

        def worker() -> None:
            res = upgrade_dependencies(
                apt_names,
                local_items=local_items,
                use_pkexec=use_pkexec,
                admin_password=admin_pw,
                on_log=lambda m: GLib.idle_add(self._append_log, m),
                flatpak_items=fp_items,
                snap_items=snap_items,
                fwupd_items=fw_items,
            )
            GLib.idle_add(self._on_dep_action_finished, res)

        threading.Thread(target=worker, daemon=True).start()

    def _on_dep_action_finished(self, res: ActionResult) -> None:
        self._set_busy(False, res.message)
        self.refresh_dependencies(auto_select_actionable=False)
        self.refresh_packages(auto_select_recommended=False)
        if not res.success:
            self._show_error("Dependency Upgrade Failed", res.message)
        else:
            self.notebook.set_current_page(1)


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
