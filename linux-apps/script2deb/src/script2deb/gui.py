"""Native GTK 3 desktop application for Script2Deb."""

from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import unquote, urlparse

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import __version__
from .builder import BuildConfig, build_deb, default_build_config, preview_bundled_files
from .config import UserConfig, load_config, save_config
from .inspector import ScriptAnalysis, inspect_script
from .manager import (
    ManagedPackage,
    RunnerProcess,
    build_launch_command,
    bump_patch_version,
    get_installed_files,
    install_deb,
    list_managed_packages,
    read_package_manifest,
    run_installer_once,
    uninstall_package,
)

CATEGORIES = ["Projects", "Utility", "Development", "System", "Network", "Graphics", "AudioVideo", "Office"]


def _format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KiB"
    return f"{size_bytes / (1024 * 1024):.2f} MiB"


class Script2DebWindow(Gtk.ApplicationWindow):
    """Main GTK 3 window for Script2Deb."""

    def __init__(self, app: Gtk.Application, initial_file: Optional[str] = None) -> None:
        super().__init__(application=app, title="Script2Deb")
        self.set_default_size(860, 780)
        self.set_border_width(0)

        self._user_config: UserConfig = load_config()
        self._analysis: Optional[ScriptAnalysis] = None
        self._runner_path: Optional[Path] = None
        self._runner_proc: Optional[RunnerProcess] = None
        self._managed_packages: Dict[str, ManagedPackage] = {}
        self._syncing_runner_chooser = False
        self._busy = False

        self._build_header()
        self._build_body()
        self._setup_drag_and_drop()
        self.refresh_installed_list()

        if initial_file:
            GLib.idle_add(self.load_script, initial_file)

    def _build_header(self) -> None:
        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.set_title("Script2Deb")
        header.set_subtitle("Add .sh, .run & Linux scripts cleanly to your .deb OS")

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.stack.set_transition_duration(180)

        switcher = Gtk.StackSwitcher()
        switcher.set_stack(self.stack)
        header.set_custom_title(switcher)

        help_btn = Gtk.Button.new_from_icon_name("help-about-symbolic", Gtk.IconSize.BUTTON)
        help_btn.set_tooltip_text("View Debian/Mint script recommendations")
        help_btn.connect("clicked", self._on_help_clicked)
        header.pack_end(help_btn)

        self.set_titlebar(header)

    def _build_body(self) -> None:
        root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(root_box)

        root_box.pack_start(self.stack, True, True, 0)

        # Page 1: Add & Package
        pkg_scroll = Gtk.ScrolledWindow()
        pkg_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        pkg_scroll.add(self._build_package_page())
        self.stack.add_titled(pkg_scroll, "package", "Add & Package (.deb)")

        # Page 2: Run Installer Once
        self.stack.add_titled(self._build_runner_page(), "runner", "Run Installer Once")

        # Page 3: Installed Scripts
        self.stack.add_titled(self._build_installed_page(), "installed", "Installed Scripts")

        # Bottom shared activity log expander
        self.log_expander = Gtk.Expander(label="Activity Log")
        self.log_expander.set_margin_start(12)
        self.log_expander.set_margin_end(12)
        self.log_expander.set_margin_bottom(10)

        log_scroll = Gtk.ScrolledWindow()
        log_scroll.set_min_content_height(130)
        self.log_view = Gtk.TextView()
        self.log_view.set_editable(False)
        self.log_view.set_monospace(True)
        self.log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        log_scroll.add(self.log_view)
        self.log_expander.add(log_scroll)
        root_box.pack_end(self.log_expander, False, False, 0)

    def _make_script_file_chooser(self, title: str) -> Gtk.FileChooserButton:
        chooser = Gtk.FileChooserButton(title=title, action=Gtk.FileChooserAction.OPEN)
        script_filter = Gtk.FileFilter()
        script_filter.set_name("Linux Scripts & Installers (*.sh, *.run, *.py, *.bash, *.zsh)")
        for pattern in ("*.sh", "*.run", "*.bash", "*.zsh", "*.py", "*.pl", "*.rb", "*.bin"):
            script_filter.add_pattern(pattern)
        all_filter = Gtk.FileFilter()
        all_filter.set_name("All Files")
        all_filter.add_pattern("*")
        chooser.add_filter(script_filter)
        chooser.add_filter(all_filter)
        return chooser

    def _build_package_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(14)
        box.set_margin_bottom(14)
        box.set_margin_start(16)
        box.set_margin_end(16)

        # 1. File picker bar
        pick_frame = Gtk.Frame(label=" 1. Choose .sh, .run, or Linux Script (or drag & drop here) ")
        pick_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        pick_box.set_margin_top(10)
        pick_box.set_margin_bottom(10)
        pick_box.set_margin_start(10)
        pick_box.set_margin_end(10)

        self.file_chooser = self._make_script_file_chooser("Select a Linux script or .run file")
        self.file_chooser.connect("file-set", self._on_file_chosen)
        pick_box.pack_start(self.file_chooser, True, True, 0)

        self.inspect_btn = Gtk.Button(label="Re-Analyze")
        self.inspect_btn.set_sensitive(False)
        self.inspect_btn.connect("clicked", lambda _b: self._reload_current_file())
        pick_box.pack_start(self.inspect_btn, False, False, 0)

        pick_frame.add(pick_box)
        box.pack_start(pick_frame, False, False, 0)

        # 2. Analysis & Recommendation banner
        self.info_bar = Gtk.InfoBar()
        self.info_bar.set_message_type(Gtk.MessageType.INFO)
        self.info_label = Gtk.Label(
            label="Select any .sh, .run, .py, or extensionless Linux script to inspect it and auto-fill recommended .deb settings."
        )
        self.info_label.set_line_wrap(True)
        self.info_label.set_xalign(0.0)
        self.info_bar.get_content_area().add(self.info_label)
        box.pack_start(self.info_bar, False, False, 0)

        self.preview_expander = Gtk.Expander(label="Script Preview & Details")
        preview_scroll = Gtk.ScrolledWindow()
        preview_scroll.set_min_content_height(130)
        self.preview_view = Gtk.TextView()
        self.preview_view.set_editable(False)
        self.preview_view.set_monospace(True)
        preview_scroll.add(self.preview_view)
        self.preview_expander.add(preview_scroll)
        box.pack_start(self.preview_expander, False, False, 0)

        # 3. Package & Integration Settings
        cfg_frame = Gtk.Frame(label=" 2. Recommended .deb Package Settings ")
        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        grid.set_margin_top(10)
        grid.set_margin_bottom(10)
        grid.set_margin_start(12)
        grid.set_margin_end(12)

        self.pkg_entry = Gtk.Entry()
        self.cmd_entry = Gtk.Entry()
        self.ver_entry = Gtk.Entry(text="1.0.0")
        self.arch_entry = Gtk.Entry(text="all")
        self.maintainer_entry = Gtk.Entry(text=self._user_config.maintainer)
        self.depends_entry = Gtk.Entry()
        self.deps_entry = self.depends_entry  # backwards-compatible alias
        self.desc_entry = Gtk.Entry()

        rows = [
            ("Package Name:", self.pkg_entry, "Command (/usr/bin):", self.cmd_entry),
            ("Version:", self.ver_entry, "Architecture:", self.arch_entry),
        ]
        for r_idx, (l1, w1, l2, w2) in enumerate(rows):
            lbl1 = Gtk.Label(label=l1, xalign=0.0)
            lbl2 = Gtk.Label(label=l2, xalign=0.0)
            w1.set_hexpand(True)
            w2.set_hexpand(True)
            grid.attach(lbl1, 0, r_idx, 1, 1)
            grid.attach(w1, 1, r_idx, 1, 1)
            grid.attach(lbl2, 2, r_idx, 1, 1)
            grid.attach(w2, 3, r_idx, 1, 1)

        save_prefs_btn = Gtk.Button(label="Save Defaults")
        save_prefs_btn.set_tooltip_text("Save Maintainer, Category, and Output Folder to ~/.config/script2deb/config.json")
        save_prefs_btn.connect("clicked", self._on_save_defaults)
        self.maintainer_entry.set_hexpand(True)
        grid.attach(Gtk.Label(label="Maintainer:", xalign=0.0), 0, 2, 1, 1)
        grid.attach(self.maintainer_entry, 1, 2, 2, 1)
        grid.attach(save_prefs_btn, 3, 2, 1, 1)

        grid.attach(Gtk.Label(label="Depends (apt):", xalign=0.0), 0, 3, 1, 1)
        grid.attach(self.depends_entry, 1, 3, 3, 1)

        self.suggest_label = Gtk.Label(label="Suggested:", xalign=0.0)
        self.suggest_box = Gtk.FlowBox()
        self.suggest_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self.suggest_box.set_column_spacing(6)
        self.suggest_box.set_row_spacing(4)
        grid.attach(self.suggest_label, 0, 4, 1, 1)
        grid.attach(self.suggest_box, 1, 4, 3, 1)

        grid.attach(Gtk.Label(label="Description:", xalign=0.0), 0, 5, 1, 1)
        grid.attach(self.desc_entry, 1, 5, 3, 1)

        # Checkboxes
        self.chk_crlf = Gtk.CheckButton(label="Convert Windows CRLF line endings to LF (recommended for text scripts)")
        self.chk_crlf.set_active(True)
        self.chk_shebang = Gtk.CheckButton(label="Auto-wrap with bash/python3 if #! shebang is missing")
        self.chk_shebang.set_active(True)
        self.chk_rundir = Gtk.CheckButton(label="Run from script's installed directory (/opt/script2deb/<pkg>)")
        self.chk_bundle = Gtk.CheckButton(label="Include sibling files from the script's parent folder")
        self.preview_files_btn = Gtk.Button(label="Preview Files...")
        self.preview_files_btn.set_sensitive(False)
        self.preview_files_btn.connect("clicked", self._on_preview_files)
        bundle_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bundle_row.pack_start(self.chk_bundle, True, True, 0)
        bundle_row.pack_end(self.preview_files_btn, False, False, 0)

        self.chk_autostart = Gtk.CheckButton(label="Run automatically on login (/etc/xdg/autostart)")
        self.chk_systemd_user = Gtk.CheckButton(
            label="Install systemd user service (/usr/lib/systemd/user/<pkg>.service)"
        )

        grid.attach(self.chk_crlf, 0, 6, 4, 1)
        grid.attach(self.chk_shebang, 0, 7, 4, 1)
        grid.attach(self.chk_rundir, 0, 8, 4, 1)
        grid.attach(bundle_row, 0, 9, 4, 1)
        grid.attach(self.chk_autostart, 0, 10, 4, 1)
        grid.attach(self.chk_systemd_user, 0, 11, 4, 1)

        # Desktop entry sub-section
        self.chk_desktop = Gtk.CheckButton(label="Add to Applications Menu (.desktop launcher)")
        self.chk_desktop.set_active(True)
        self.chk_desktop.connect("toggled", self._on_desktop_toggled)
        grid.attach(self.chk_desktop, 0, 12, 4, 1)

        self.desktop_box = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.desktop_box.set_margin_start(20)
        self.app_name_entry = Gtk.Entry()
        self.category_combo = Gtk.ComboBoxText()
        for cat in CATEGORIES:
            self.category_combo.append_text(cat)
        self._set_category(self._user_config.default_category)
        self.chk_terminal = Gtk.CheckButton(label="Run in Terminal window")
        self.chk_terminal.set_active(True)

        self.icon_chooser = Gtk.FileChooserButton(
            title="Optional Custom Icon (.svg or .png)",
            action=Gtk.FileChooserAction.OPEN,
        )
        icon_filter = Gtk.FileFilter()
        icon_filter.set_name("Icons (*.svg, *.png)")
        icon_filter.add_pattern("*.svg")
        icon_filter.add_pattern("*.png")
        self.icon_chooser.add_filter(icon_filter)
        clear_icon_btn = Gtk.Button(label="Clear")
        clear_icon_btn.connect("clicked", lambda _b: self.icon_chooser.unselect_all())

        self.desktop_box.attach(Gtk.Label(label="Menu Name:", xalign=0.0), 0, 0, 1, 1)
        self.app_name_entry.set_hexpand(True)
        self.desktop_box.attach(self.app_name_entry, 1, 0, 1, 1)
        self.desktop_box.attach(Gtk.Label(label="Category:", xalign=0.0), 2, 0, 1, 1)
        self.desktop_box.attach(self.category_combo, 3, 0, 1, 1)
        self.desktop_box.attach(Gtk.Label(label="Custom Icon:", xalign=0.0), 0, 1, 1, 1)
        self.desktop_box.attach(self.icon_chooser, 1, 1, 2, 1)
        self.desktop_box.attach(clear_icon_btn, 3, 1, 1, 1)
        self.desktop_box.attach(self.chk_terminal, 0, 2, 4, 1)

        grid.attach(self.desktop_box, 0, 13, 4, 1)
        cfg_frame.add(grid)
        box.pack_start(cfg_frame, False, False, 0)

        # Action buttons
        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        btn_row.set_halign(Gtk.Align.END)

        self.build_only_btn = Gtk.Button(label="Build .deb Only...")
        self.build_only_btn.set_sensitive(False)
        self.build_only_btn.connect("clicked", self._on_build_only)
        btn_row.pack_start(self.build_only_btn, False, False, 0)

        self.install_btn = Gtk.Button(label="Build & Install (.deb)")
        self.install_btn.get_style_context().add_class("suggested-action")
        self.install_btn.set_sensitive(False)
        self.install_btn.connect("clicked", self._on_build_and_install)
        btn_row.pack_start(self.install_btn, False, False, 0)

        box.pack_start(btn_row, False, False, 0)
        return box

    def _build_runner_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(14)
        box.set_margin_bottom(14)
        box.set_margin_start(16)
        box.set_margin_end(16)

        tip = Gtk.InfoBar()
        tip.set_message_type(Gtk.MessageType.WARNING)
        tip_lbl = Gtk.Label(
            label=(
                "Use this tab for self-extracting .run vendor installers (e.g. hardware drivers or "
                "one-time setup scripts) that manage their own installation. For normal scripts/tools, "
                "use 'Add & Package (.deb)' so apt/dpkg can track and uninstall them cleanly."
            )
        )
        tip_lbl.set_line_wrap(True)
        tip_lbl.set_xalign(0.0)
        tip.get_content_area().add(tip_lbl)
        box.pack_start(tip, False, False, 0)

        form = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.runner_file_chooser = self._make_script_file_chooser("Select installer or script to run once")
        self.runner_file_chooser.connect("file-set", self._on_runner_file_chosen)
        self.runner_file_lbl = Gtk.Label(
            label="(No file selected yet — choose one above, in Tab 1, or drag & drop)",
            xalign=0.0,
        )
        self.runner_file_lbl.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.runner_args_entry = Gtk.Entry()
        self.runner_args_entry.set_placeholder_text("Optional arguments, e.g. --nox11 or --help")
        self.runner_root_chk = Gtk.CheckButton(label="Run with Administrator privileges (pkexec)")

        form.attach(Gtk.Label(label="Choose Script:", xalign=0.0), 0, 0, 1, 1)
        self.runner_file_chooser.set_hexpand(True)
        form.attach(self.runner_file_chooser, 1, 0, 1, 1)
        form.attach(Gtk.Label(label="Selected Path:", xalign=0.0), 0, 1, 1, 1)
        form.attach(self.runner_file_lbl, 1, 1, 1, 1)
        form.attach(Gtk.Label(label="Arguments:", xalign=0.0), 0, 2, 1, 1)
        self.runner_args_entry.set_hexpand(True)
        form.attach(self.runner_args_entry, 1, 2, 1, 1)
        form.attach(self.runner_root_chk, 0, 3, 2, 1)
        box.pack_start(form, False, False, 0)

        ctrl_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.run_once_btn = Gtk.Button(label="Run Script / Installer Now")
        self.run_once_btn.get_style_context().add_class("destructive-action")
        self.run_once_btn.set_sensitive(False)
        self.run_once_btn.connect("clicked", self._on_run_once)
        ctrl_row.pack_start(self.run_once_btn, False, False, 0)

        self.stop_run_btn = Gtk.Button(label="Stop")
        self.stop_run_btn.set_sensitive(False)
        self.stop_run_btn.connect("clicked", self._on_stop_runner)
        ctrl_row.pack_start(self.stop_run_btn, False, False, 0)
        box.pack_start(ctrl_row, False, False, 0)

        out_scroll = Gtk.ScrolledWindow()
        self.runner_output = Gtk.TextView()
        self.runner_output.set_editable(False)
        self.runner_output.set_monospace(True)
        self.runner_output.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        out_scroll.add(self.runner_output)
        box.pack_start(out_scroll, True, True, 0)

        stdin_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.runner_stdin_entry = Gtk.Entry()
        self.runner_stdin_entry.set_placeholder_text("Send stdin response (e.g. y) to prompts like [y/N]...")
        self.runner_stdin_entry.set_sensitive(False)
        self.runner_stdin_entry.connect("activate", self._on_send_runner_stdin)
        self.runner_stdin_btn = Gtk.Button(label="Send Stdin")
        self.runner_stdin_btn.set_sensitive(False)
        self.runner_stdin_btn.connect("clicked", self._on_send_runner_stdin)
        stdin_row.pack_start(self.runner_stdin_entry, True, True, 0)
        stdin_row.pack_start(self.runner_stdin_btn, False, False, 0)
        box.pack_start(stdin_row, False, False, 0)
        return box

    def _build_installed_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(14)
        box.set_margin_bottom(14)
        box.set_margin_start(16)
        box.set_margin_end(16)

        self.pkg_store = Gtk.ListStore(str, str, str, str, str)
        self.pkg_tree = Gtk.TreeView(model=self.pkg_store)
        columns = [
            ("Package", 0),
            ("Version", 1),
            ("Command (/usr/bin)", 2),
            ("Menu Entry", 3),
            ("Detected Type", 4),
        ]
        for title, col_id in columns:
            renderer = Gtk.CellRendererText()
            col = Gtk.TreeViewColumn(title, renderer, text=col_id)
            col.set_resizable(True)
            col.set_sort_column_id(col_id)
            self.pkg_tree.append_column(col)

        scroll = Gtk.ScrolledWindow()
        scroll.add(self.pkg_tree)
        box.pack_start(scroll, True, True, 0)

        btn_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        refresh_btn = Gtk.Button(label="Refresh")
        refresh_btn.connect("clicked", lambda _b: self.refresh_installed_list())
        btn_bar.pack_start(refresh_btn, False, False, 0)

        run_installed_btn = Gtk.Button(label="Run Selected")
        run_installed_btn.connect("clicked", self._on_run_selected_installed)
        btn_bar.pack_start(run_installed_btn, False, False, 0)

        files_btn = Gtk.Button(label="View Installed Files (dpkg -L)")
        files_btn.connect("clicked", self._on_view_installed_files)
        btn_bar.pack_start(files_btn, False, False, 0)

        upgrade_btn = Gtk.Button(label="Load into Builder (Upgrade)")
        upgrade_btn.connect("clicked", self._on_load_for_upgrade)
        btn_bar.pack_start(upgrade_btn, False, False, 0)

        uninstall_btn = Gtk.Button(label="Uninstall Selected (.deb)")
        uninstall_btn.get_style_context().add_class("destructive-action")
        uninstall_btn.connect("clicked", self._on_uninstall_selected)
        btn_bar.pack_end(uninstall_btn, False, False, 0)

        box.pack_start(btn_bar, False, False, 0)
        return box

    def _setup_drag_and_drop(self) -> None:
        target = Gtk.TargetEntry.new("text/uri-list", 0, 0)
        self.drag_dest_set(Gtk.DestDefaults.ALL, [target], Gdk.DragAction.COPY)
        self.connect("drag-data-received", self._on_drag_data_received)

    def _on_drag_data_received(self, _widget, _ctx, _x, _y, data, _info, _time) -> None:
        uris = data.get_uris()
        if not uris:
            return
        parsed = urlparse(uris[0])
        if parsed.scheme == "file":
            path = unquote(parsed.path)
            self.file_chooser.set_filename(path)
            self.load_script(path)

    def _on_file_chosen(self, chooser: Gtk.FileChooserButton) -> None:
        fname = chooser.get_filename()
        if fname:
            self.load_script(fname)

    def _on_runner_file_chosen(self, chooser: Gtk.FileChooserButton) -> None:
        if self._syncing_runner_chooser:
            return
        fname = chooser.get_filename()
        if fname:
            self._set_runner_file(Path(fname))

    def _set_runner_file(self, path: Path) -> None:
        resolved = path.expanduser().resolve()
        self._runner_path = resolved
        self.runner_file_lbl.set_text(str(resolved))
        self._syncing_runner_chooser = True
        try:
            self.runner_file_chooser.set_filename(str(resolved))
        finally:
            self._syncing_runner_chooser = False
        self.run_once_btn.set_sensitive(not self._busy and self._runner_proc is None)

    def _reload_current_file(self) -> None:
        if self._analysis is not None:
            self.load_script(str(self._analysis.path))

    def _set_category(self, category: str) -> None:
        clean = (category or "").strip(";")
        if clean in CATEGORIES:
            self.category_combo.set_active(CATEGORIES.index(clean))
        elif "Utility" in CATEGORIES:
            self.category_combo.set_active(CATEGORIES.index("Utility"))
        else:
            self.category_combo.set_active(0)

    def _rebuild_suggestion_chips(self, suggestions: List[str]) -> None:
        for child in self.suggest_box.get_children():
            self.suggest_box.remove(child)
        has_suggestions = bool(suggestions)
        self.suggest_label.set_visible(has_suggestions)
        self.suggest_box.set_visible(has_suggestions)
        for pkg in suggestions:
            chip = Gtk.Button(label=f"+ {pkg}")
            chip.set_tooltip_text(f"Add '{pkg}' to Depends")
            chip.connect("clicked", self._on_suggestion_chip_clicked, pkg)
            self.suggest_box.add(chip)
        self.suggest_box.show_all()

    def _on_suggestion_chip_clicked(self, btn: Gtk.Button, pkg: str) -> None:
        current = [d.strip() for d in self.depends_entry.get_text().split(",") if d.strip()]
        if pkg not in current:
            current.append(pkg)
            self.depends_entry.set_text(", ".join(current))
        btn.set_sensitive(False)
        btn.set_label(f"Added: {pkg}")

    def load_script(self, file_path: str) -> None:
        """Inspect a script and reset Tab 1 controls to recommended defaults."""
        try:
            analysis = inspect_script(file_path)
        except Exception as exc:
            self._show_error("Could not inspect file", str(exc))
            return

        self._analysis = analysis
        self.file_chooser.set_filename(str(analysis.path))
        self.inspect_btn.set_sensitive(True)
        self.preview_files_btn.set_sensitive(True)
        self.build_only_btn.set_sensitive(True)
        self.install_btn.set_sensitive(True)
        self._set_runner_file(analysis.path)

        # Populate recommendation banner
        lines = [
            f"Detected: {analysis.detected_kind}  |  Size: {analysis.size_bytes:,} bytes  |  Executable: {'Yes' if analysis.is_executable else 'No'}",
            analysis.recommendation_reason,
        ]
        if analysis.warnings:
            lines.append("Notes: " + " ".join(analysis.warnings))
        self.info_label.set_text("\n".join(lines))
        self.info_bar.set_message_type(
            Gtk.MessageType.WARNING if analysis.recommended_mode == "installer" else Gtk.MessageType.INFO
        )

        # Preview text
        self.preview_view.get_buffer().set_text(analysis.preview_text)

        # Reset stale state and populate recommended config
        cfg = default_build_config(analysis, user_config=self._user_config)
        self.pkg_entry.set_text(cfg.package_name)
        self.cmd_entry.set_text(cfg.command_name)
        self.ver_entry.set_text(cfg.version)
        self.arch_entry.set_text(cfg.architecture)
        self.maintainer_entry.set_text(cfg.maintainer)
        self.depends_entry.set_text(", ".join(cfg.depends))
        self.desc_entry.set_text(cfg.description)
        self.app_name_entry.set_text(cfg.app_name)

        self.chk_crlf.set_active(cfg.fix_crlf)
        self.chk_crlf.set_sensitive(not analysis.is_binary and not analysis.is_hybrid_installer)
        self.chk_shebang.set_active(cfg.wrap_missing_shebang)
        self.chk_shebang.set_sensitive(not analysis.is_binary)
        self.chk_rundir.set_active(cfg.run_in_script_dir)
        self.chk_bundle.set_active(False)
        self.chk_autostart.set_active(False)
        self.chk_systemd_user.set_active(False)
        self.chk_desktop.set_active(cfg.create_desktop_entry)
        self._set_category(self._user_config.default_category)
        self.icon_chooser.unselect_all()
        self.chk_terminal.set_active(cfg.run_in_terminal)
        self._rebuild_suggestion_chips(analysis.suggested_depends)

    def _on_desktop_toggled(self, btn: Gtk.CheckButton) -> None:
        self.desktop_box.set_sensitive(btn.get_active())

    def _on_save_defaults(self, _btn: Gtk.Button) -> None:
        self._user_config = UserConfig(
            maintainer=self.maintainer_entry.get_text().strip() or self._user_config.maintainer,
            default_output_dir=self._user_config.default_output_dir,
            default_category=self.category_combo.get_active_text() or self._user_config.default_category,
        )
        path = save_config(self._user_config)
        self._append_log(f"Saved default preferences to {path}\n")
        self._show_info("Defaults Saved", f"Saved maintainer and category defaults to:\n{path}")

    def _on_preview_files(self, _btn: Gtk.Button) -> None:
        if self._analysis is None:
            return
        try:
            preview = preview_bundled_files(self._analysis.path, self.chk_bundle.get_active())
        except Exception as exc:
            self._show_error("Preview Failed", str(exc))
            return

        pkg_name = self.pkg_entry.get_text().strip() or self._analysis.recommended_pkg_name
        lines = [
            f"Files to stage into /opt/script2deb/{pkg_name}/: {preview.total_files} file(s), {_format_size(preview.total_bytes)}",
        ]
        if preview.warnings:
            lines.append("")
            lines.append("WARNINGS:")
            for warning in preview.warnings:
                lines.append(f"  - {warning}")
        lines.append("")
        for entry in preview.entries:
            tag = " [main]" if entry.is_main_script else (" [symlink]" if entry.is_symlink else "")
            lines.append(f"/opt/script2deb/{pkg_name}/{entry.rel_path}  ({_format_size(entry.size_bytes)}){tag}")

        self._show_scrollable_dialog("Staged Payload Preview", "\n".join(lines))

    def _collect_build_config(self) -> BuildConfig:
        if self._analysis is None:
            raise ValueError("Please choose a script file first.")
        icon_fname = self.icon_chooser.get_filename()
        deps = [d.strip() for d in self.depends_entry.get_text().split(",") if d.strip()]
        return BuildConfig(
            source_path=self._analysis.path,
            package_name=self.pkg_entry.get_text().strip(),
            command_name=self.cmd_entry.get_text().strip(),
            version=self.ver_entry.get_text().strip() or "1.0.0",
            architecture=self.arch_entry.get_text().strip() or "all",
            maintainer=self.maintainer_entry.get_text().strip() or self._user_config.maintainer,
            description=self.desc_entry.get_text().strip(),
            depends=deps,
            fix_crlf=self.chk_crlf.get_active(),
            wrap_missing_shebang=self.chk_shebang.get_active(),
            run_in_script_dir=self.chk_rundir.get_active(),
            bundle_parent_dir=self.chk_bundle.get_active(),
            create_desktop_entry=self.chk_desktop.get_active(),
            app_name=self.app_name_entry.get_text().strip(),
            desktop_category=self.category_combo.get_active_text() or "Utility",
            run_in_terminal=self.chk_terminal.get_active(),
            icon_path=Path(icon_fname) if icon_fname else None,
            autostart=self.chk_autostart.get_active(),
            install_systemd_user=self.chk_systemd_user.get_active(),
        )

    def _confirm_bundle_if_needed(self, cfg: BuildConfig) -> bool:
        if not cfg.bundle_parent_dir:
            return True
        preview = preview_bundled_files(cfg.source_path, bundle_parent_dir=True)
        if not preview.warnings:
            return True
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.YES_NO,
            text="Confirm Large or Sensitive Folder Bundle",
        )
        dlg.format_secondary_text(
            "\n".join(preview.warnings)
            + f"\n\nTotal staged size: {preview.total_files} file(s), {_format_size(preview.total_bytes)}.\n"
            "Do you want to include all of these files in the .deb package?"
        )
        resp = dlg.run()
        dlg.destroy()
        return resp == Gtk.ResponseType.YES

    def _append_log(self, text: str, target_view: Optional[Gtk.TextView] = None) -> None:
        view = target_view or self.log_view

        def _do() -> bool:
            buf = view.get_buffer()
            end_iter = buf.get_end_iter()
            buf.insert(end_iter, text)
            mark = buf.create_mark(None, buf.get_end_iter(), False)
            view.scroll_to_mark(mark, 0.0, True, 0.0, 1.0)
            return False

        GLib.idle_add(_do)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        has_file = self._analysis is not None
        runner_active = self._runner_proc is not None
        self.build_only_btn.set_sensitive(has_file and not busy)
        self.install_btn.set_sensitive(has_file and not busy)
        self.run_once_btn.set_sensitive(self._runner_path is not None and not busy and not runner_active)
        self.stop_run_btn.set_sensitive(runner_active)
        self.runner_stdin_entry.set_sensitive(runner_active)
        self.runner_stdin_btn.set_sensitive(runner_active)

    def _on_build_only(self, _btn: Gtk.Button) -> None:
        try:
            cfg = self._collect_build_config()
        except Exception as exc:
            self._show_error("Invalid Settings", str(exc))
            return
        if not self._confirm_bundle_if_needed(cfg):
            return

        dialog = Gtk.FileChooserDialog(
            title="Select Output Folder for .deb Package",
            parent=self,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, "Save Here", Gtk.ResponseType.OK)
        dialog.set_current_folder(str(self._user_config.resolved_output_dir()))
        resp = dialog.run()
        out_folder = dialog.get_filename()
        dialog.destroy()
        if resp != Gtk.ResponseType.OK or not out_folder:
            return

        self._user_config.default_output_dir = out_folder
        save_config(self._user_config)

        self.log_expander.set_expanded(True)
        self._set_busy(True)
        self._append_log(f"Building {cfg.package_name}_{cfg.version}_{cfg.architecture}.deb...\n")

        def worker() -> None:
            try:
                res = build_deb(cfg, out_folder)
                self._append_log(f"Success: built {res.deb_path} ({res.installed_size_kib} KiB)\n")
                GLib.idle_add(
                    self._show_info,
                    "Package Built",
                    f"Built:\n{res.deb_path}\n\nInstall anytime with:\nsudo apt install {res.deb_path}",
                )
            except Exception as exc:
                self._append_log(f"Error: {exc}\n")
                GLib.idle_add(self._show_error, "Build Failed", str(exc))
            finally:
                GLib.idle_add(self._set_busy, False)

        threading.Thread(target=worker, daemon=True).start()

    def _on_build_and_install(self, _btn: Gtk.Button) -> None:
        try:
            cfg = self._collect_build_config()
        except Exception as exc:
            self._show_error("Invalid Settings", str(exc))
            return
        if not self._confirm_bundle_if_needed(cfg):
            return

        self.log_expander.set_expanded(True)
        self._set_busy(True)
        self._append_log(f"Building and installing '{cfg.package_name}'...\n")

        def worker() -> None:
            try:
                with tempfile.TemporaryDirectory(prefix="script2deb-gui-") as tmp:
                    os.chmod(tmp, 0o755)
                    res = build_deb(cfg, tmp)
                    self._append_log(f"Built {res.deb_path.name}; launching installer...\n")
                    install_deb(res.deb_path, on_output=self._append_log, use_pkexec=True)
                self._append_log(f"Installed '{cfg.package_name}' successfully!\n")
                GLib.idle_add(self.refresh_installed_list)
                systemd_note = (
                    f"\nEnable user service: systemctl --user enable --now {cfg.package_name}.service"
                    if cfg.install_systemd_user
                    else ""
                )
                GLib.idle_add(
                    self._show_info,
                    "Installed Successfully",
                    f"'{cfg.package_name}' is now installed as a native .deb package.\n\n"
                    f"Run command: {cfg.command_name}{systemd_note}\n"
                    f"Remove anytime from the 'Installed Scripts' tab or via:\n"
                    f"sudo apt remove {cfg.package_name}",
                )
            except Exception as exc:
                self._append_log(f"Error: {exc}\n")
                GLib.idle_add(self._show_error, "Install Failed", str(exc))
            finally:
                GLib.idle_add(self._set_busy, False)

        threading.Thread(target=worker, daemon=True).start()

    def _on_run_once(self, _btn: Gtk.Button) -> None:
        if self._runner_path is None:
            return
        extra = shlex.split(self.runner_args_entry.get_text().strip())
        as_root = self.runner_root_chk.get_active()
        self.runner_output.get_buffer().set_text("")
        runner_proc = RunnerProcess()
        self._runner_proc = runner_proc
        self._set_busy(True)
        script_path = self._runner_path

        def worker() -> None:
            try:
                rc = run_installer_once(
                    script_path,
                    extra_args=extra,
                    as_root=as_root,
                    on_output=lambda s: self._append_log(s, self.runner_output),
                    use_pkexec=True,
                    runner_process=runner_proc,
                )
                self._append_log(f"\n[Process exited with code {rc}]\n", self.runner_output)
            except Exception as exc:
                self._append_log(f"\nError: {exc}\n", self.runner_output)
            finally:
                def _finish() -> bool:
                    self._runner_proc = None
                    self._set_busy(False)
                    return False

                GLib.idle_add(_finish)

        threading.Thread(target=worker, daemon=True).start()

    def _on_stop_runner(self, _btn: Gtk.Button) -> None:
        if self._runner_proc is None:
            return
        self._append_log("\n[Stopping process...]\n", self.runner_output)
        threading.Thread(target=self._runner_proc.terminate, daemon=True).start()

    def _on_send_runner_stdin(self, _widget: Gtk.Widget) -> None:
        if self._runner_proc is None:
            return
        text = self.runner_stdin_entry.get_text()
        if self._runner_proc.send_input(text):
            self._append_log(f"> {text}\n", self.runner_output)
            self.runner_stdin_entry.set_text("")

    def refresh_installed_list(self) -> None:
        """Reload the list of Script2Deb-managed installed packages."""
        self.pkg_store.clear()
        self._managed_packages.clear()
        for pkg in list_managed_packages():
            self._managed_packages[pkg.package_name] = pkg
            self.pkg_store.append([
                pkg.package_name,
                pkg.version,
                pkg.command_name,
                "Yes" if pkg.desktop_entry else "No",
                pkg.detected_kind,
            ])

    def _get_selected_installed(self) -> Optional[ManagedPackage]:
        sel = self.pkg_tree.get_selection()
        model, tree_iter = sel.get_selected()
        if tree_iter is None:
            return None
        pkg_name = model[tree_iter][0]
        cmd_name = model[tree_iter][2]
        return self._managed_packages.get(pkg_name) or ManagedPackage(
            package_name=pkg_name,
            version=model[tree_iter][1],
            command_name=cmd_name,
            app_name=pkg_name,
            detected_kind=model[tree_iter][4],
            desktop_entry=(model[tree_iter][3] == "Yes"),
            autostart=False,
            created_at="",
            status="install ok installed",
        )

    def _on_run_selected_installed(self, _btn: Gtk.Button) -> None:
        pkg = self._get_selected_installed()
        if not pkg:
            return
        try:
            cmd = build_launch_command(pkg.command_name, run_in_terminal=pkg.run_in_terminal)
            subprocess.Popen(cmd, start_new_session=True)
        except Exception as exc:
            self._show_error("Could Not Launch Command", str(exc))

    def _on_view_installed_files(self, _btn: Gtk.Button) -> None:
        pkg = self._get_selected_installed()
        if not pkg:
            return
        try:
            files = get_installed_files(pkg.package_name)
        except Exception as exc:
            self._show_error("Could Not List Files", str(exc))
            return
        self._show_scrollable_dialog(
            f"Installed Files — {pkg.package_name}",
            "\n".join(files) if files else "(No files reported by dpkg -L)",
        )

    def _on_load_for_upgrade(self, _btn: Gtk.Button) -> None:
        pkg = self._get_selected_installed()
        if not pkg:
            return
        manifest = read_package_manifest(pkg.package_name) or {}
        source_candidate = Path(str(manifest.get("source_path") or ""))
        if not source_candidate.is_file():
            fallback_name = str(manifest.get("source_filename") or "")
            if fallback_name:
                source_candidate = Path("/opt/script2deb") / pkg.package_name / fallback_name
        if not source_candidate.is_file():
            self._show_error(
                "Source File Not Found",
                f"Could not find the original script for '{pkg.package_name}' to load into Builder.",
            )
            return

        self.load_script(str(source_candidate))
        self.pkg_entry.set_text(str(manifest.get("package_name") or pkg.package_name))
        self.cmd_entry.set_text(str(manifest.get("command_name") or pkg.command_name))
        self.ver_entry.set_text(bump_patch_version(str(manifest.get("version") or pkg.version)))
        if manifest.get("architecture"):
            self.arch_entry.set_text(str(manifest["architecture"]))
        if manifest.get("maintainer"):
            self.maintainer_entry.set_text(str(manifest["maintainer"]))
        if manifest.get("description"):
            self.desc_entry.set_text(str(manifest["description"]))
        if isinstance(manifest.get("depends"), list):
            self.depends_entry.set_text(", ".join(str(d) for d in manifest["depends"] if str(d).strip()))
        if "fix_crlf" in manifest:
            self.chk_crlf.set_active(bool(manifest["fix_crlf"]))
        if "wrap_missing_shebang" in manifest:
            self.chk_shebang.set_active(bool(manifest["wrap_missing_shebang"]))
        if "run_in_script_dir" in manifest:
            self.chk_rundir.set_active(bool(manifest["run_in_script_dir"]))
        if "bundle_parent_dir" in manifest:
            self.chk_bundle.set_active(bool(manifest["bundle_parent_dir"]))
        if "desktop_entry" in manifest:
            self.chk_desktop.set_active(bool(manifest["desktop_entry"]))
        if manifest.get("app_name"):
            self.app_name_entry.set_text(str(manifest["app_name"]))
        if manifest.get("desktop_category"):
            self._set_category(str(manifest["desktop_category"]))
        if "run_in_terminal" in manifest:
            self.chk_terminal.set_active(bool(manifest["run_in_terminal"]))
        if manifest.get("icon_path") and Path(str(manifest["icon_path"])).is_file():
            self.icon_chooser.set_filename(str(manifest["icon_path"]))
        self.chk_autostart.set_active(bool(manifest.get("autostart", pkg.autostart)))
        self.chk_systemd_user.set_active(bool(manifest.get("install_systemd_user", pkg.install_systemd_user)))
        self.stack.set_visible_child_name("package")

    def _on_uninstall_selected(self, _btn: Gtk.Button) -> None:
        pkg = self._get_selected_installed()
        if not pkg:
            return
        pkg_name = pkg.package_name
        confirm = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text=f"Uninstall '{pkg_name}'?",
        )
        confirm.format_secondary_text(
            f"This removes the .deb package '{pkg_name}', its /usr/bin command, and its menu entry."
        )
        resp = confirm.run()
        confirm.destroy()
        if resp != Gtk.ResponseType.YES:
            return

        self.log_expander.set_expanded(True)
        self._set_busy(True)

        def worker() -> None:
            try:
                uninstall_package(pkg_name, on_output=self._append_log, use_pkexec=True)
                GLib.idle_add(self.refresh_installed_list)
            except Exception as exc:
                self._append_log(f"Error: {exc}\n")
                GLib.idle_add(self._show_error, "Uninstall Failed", str(exc))
            finally:
                GLib.idle_add(self._set_busy, False)

        threading.Thread(target=worker, daemon=True).start()

    def _on_help_clicked(self, _btn: Gtk.Button) -> None:
        self._show_info(
            f"Script2Deb {__version__} — Recommendations",
            "Best-practice workflow for .sh, .run, and Linux scripts on Debian/Ubuntu/Mint:\n\n"
            "1. Package utility scripts as native .deb files:\n"
            "   Instead of scattering loose scripts or manually copying into /usr/local/bin, "
            "packaging into a .deb tracks every file with dpkg/apt, fixes permissions (0755) & CRLF, "
            "adds a /usr/bin command and menu launcher, and lets you uninstall cleanly.\n\n"
            "2. Inspect .run installers before running:\n"
            "   Self-extracting .run vendor installers (like drivers) usually unpack and run their own "
            "setup. Preview them first, then either use 'Run Installer Once' or package them as a .deb command.",
        )

    def _show_scrollable_dialog(self, title: str, content: str) -> None:
        dlg = Gtk.Dialog(title=title, transient_for=self, flags=0)
        dlg.add_buttons(Gtk.STOCK_CLOSE, Gtk.ResponseType.CLOSE)
        dlg.set_default_size(640, 420)
        scroll = Gtk.ScrolledWindow()
        scroll.set_border_width(10)
        view = Gtk.TextView()
        view.set_editable(False)
        view.set_monospace(True)
        view.get_buffer().set_text(content)
        scroll.add(view)
        dlg.get_content_area().pack_start(scroll, True, True, 0)
        dlg.show_all()
        dlg.run()
        dlg.destroy()

    def _show_error(self, title: str, msg: str) -> None:
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.OK,
            text=title,
        )
        dlg.format_secondary_text(msg)
        dlg.run()
        dlg.destroy()

    def _show_info(self, title: str, msg: str) -> None:
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.OK,
            text=title,
        )
        dlg.format_secondary_text(msg)
        dlg.run()
        dlg.destroy()


class Script2DebApp(Gtk.Application):
    """GTK Application wrapper for Script2Deb."""

    def __init__(self, initial_file: Optional[str] = None) -> None:
        super().__init__(
            application_id="local.script2deb.App",
            flags=Gio.ApplicationFlags.HANDLES_OPEN,
        )
        self._initial_file = initial_file

    def do_activate(self) -> None:
        win = self.props.active_window
        if not win:
            win = Script2DebWindow(self, initial_file=self._initial_file)
            win.show_all()
        win.present()

    def do_open(self, files, _n_files: int, _hint: str) -> None:
        """Open a file in an existing window or create one if none exists."""
        path: Optional[str] = None
        if files:
            path = files[0].get_path()
            if not path:
                parsed = urlparse(files[0].get_uri())
                if parsed.scheme == "file":
                    path = unquote(parsed.path)
        win = self.props.active_window
        if not win:
            win = Script2DebWindow(self, initial_file=path)
            win.show_all()
        elif path:
            win.load_script(path)
            if hasattr(win, "stack"):
                win.stack.set_visible_child_name("package")
        win.present()


def run_gui(initial_file: Optional[str] = None) -> int:
    """Launch the GTK 3 desktop application."""
    app = Script2DebApp(initial_file=initial_file)
    argv = ["script2deb", initial_file] if initial_file else []
    return app.run(argv)
