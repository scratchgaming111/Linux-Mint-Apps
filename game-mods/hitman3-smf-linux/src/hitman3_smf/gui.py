from __future__ import annotations

import json
import os
import subprocess
import threading
import urllib.parse
from pathlib import Path
from typing import Any

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from . import APP_NAME, __version__
from .detector import (
    Hitman3Install,
    WineRuntimeInfo,
    detect_wine_runtime,
    inspect_hitman3_dir,
    scan_all_installations,
)
from .smf_bridge import launch_mod_manager, provision_smf_workspace


MOD_EXTENSIONS = {".zip", ".7z", ".rar", ".rpkg"}


def _settings_path() -> Path:
    cfg_dir = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "hitman3-smf-linux"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    return cfg_dir / "settings.json"


def load_settings() -> dict[str, Any]:
    path = _settings_path()
    defaults: dict[str, Any] = {
        "auto_open_on_full": True,
        "custom_paths": [],
    }
    if not path.is_file():
        return defaults
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            defaults.update(loaded)
    except (OSError, json.JSONDecodeError):
        pass
    return defaults


def save_settings(settings: dict[str, Any]) -> None:
    _settings_path().write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")


class Hitman3SmfWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, no_auto: bool = False) -> None:
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(760, 560)
        self.set_position(Gtk.WindowPosition.CENTER)

        self.settings = load_settings()
        self.no_auto = no_auto
        self._did_auto_launch = False
        self._launching = False
        self.installs: list[Hitman3Install] = []
        self.selected_install: Hitman3Install | None = None
        self.wine_info: WineRuntimeInfo | None = None

        self._build_ui()
        self._setup_drag_and_drop()
        self.refresh_scan()

    def _build_ui(self) -> None:
        header = Gtk.HeaderBar(show_close_button=True)
        header.set_title(APP_NAME)
        header.set_subtitle(f"Linux Mint Detector & Launcher v{__version__}")
        self.set_titlebar(header)

        rescan_btn = Gtk.Button(label="Rescan")
        rescan_btn.connect("clicked", lambda *_: self.refresh_scan())
        header.pack_start(rescan_btn)

        browse_btn = Gtk.Button(label="Browse Game Folder…")
        browse_btn.connect("clicked", self._on_browse_folder)
        header.pack_end(browse_btn)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_border_width(16)
        self.add(root)

        # Status banner
        self.status_frame = Gtk.Frame()
        status_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        status_box.set_border_width(12)
        self.status_frame.add(status_box)

        self.status_title = Gtk.Label(xalign=0)
        self.status_title.set_line_wrap(True)
        status_box.pack_start(self.status_title, False, False, 0)

        self.status_subtitle = Gtk.Label(xalign=0)
        self.status_subtitle.set_line_wrap(True)
        self.status_subtitle.set_selectable(True)
        status_box.pack_start(self.status_subtitle, False, False, 0)

        root.pack_start(self.status_frame, False, False, 0)

        # Installation selector (in case multiple installs exist)
        selector_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        selector_box.pack_start(Gtk.Label(label="Detected Install:", xalign=0), False, False, 0)
        self.install_combo = Gtk.ComboBoxText()
        self.install_combo.connect("changed", self._on_install_changed)
        selector_box.pack_start(self.install_combo, True, True, 0)
        root.pack_start(selector_box, False, False, 0)

        # Checklist scrolled area
        checks_label = Gtk.Label(xalign=0)
        checks_label.set_markup("<b>Full HITMAN 3 Verification Checks</b>")
        root.pack_start(checks_label, False, False, 0)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_shadow_type(Gtk.ShadowType.IN)
        self.checks_listbox = Gtk.ListBox()
        self.checks_listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        scrolled.add(self.checks_listbox)
        root.pack_start(scrolled, True, True, 0)

        # Drag-and-drop mod box
        drop_frame = Gtk.Frame()
        drop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        drop_box.set_border_width(10)
        drop_frame.add(drop_box)
        drop_label = Gtk.Label()
        drop_label.set_markup(
            "<b>Drag &amp; Drop Mod Files Here</b>  "
            "<span alpha='75%'>(.zip, .7z, .rar, .rpkg) — opens Simple Mod Framework directly with your mod queued</span>"
        )
        drop_label.set_line_wrap(True)
        drop_box.pack_start(drop_label, False, False, 0)
        root.pack_start(drop_frame, False, False, 0)

        # Controls footer
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.auto_open_check = Gtk.CheckButton(
            label="Auto-open Simple Mod Framework when Full HITMAN 3 is detected"
        )
        self.auto_open_check.set_active(bool(self.settings.get("auto_open_on_full", True)))
        self.auto_open_check.connect("toggled", self._on_auto_open_toggled)
        footer.pack_start(self.auto_open_check, True, True, 0)

        self.open_mods_dir_btn = Gtk.Button(label="Mods Folder")
        self.open_mods_dir_btn.set_sensitive(False)
        self.open_mods_dir_btn.connect("clicked", self._on_open_mods_folder)
        footer.pack_start(self.open_mods_dir_btn, False, False, 0)

        self.launch_btn = Gtk.Button(label="Open Simple Mod Framework")
        self.launch_btn.get_style_context().add_class("suggested-action")
        self.launch_btn.set_sensitive(False)
        self.launch_btn.connect("clicked", lambda *_: self._launch_smf())
        footer.pack_start(self.launch_btn, False, False, 0)

        root.pack_start(footer, False, False, 0)

    def _setup_drag_and_drop(self) -> None:
        targets = [Gtk.TargetEntry.new("text/uri-list", 0, 0)]
        self.drag_dest_set(Gtk.DestDefaults.ALL, targets, Gdk.DragAction.COPY)
        self.connect("drag-data-received", self._on_drag_data_received)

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
        uris = data.get_uris()
        mod_files: list[str] = []
        for uri in uris:
            if not uri.startswith("file://"):
                continue
            path_str = urllib.parse.unquote(urllib.parse.urlparse(uri).path)
            p = Path(path_str)
            if p.is_file() and p.suffix.lower() in MOD_EXTENSIONS:
                mod_files.append(str(p))

        if not mod_files:
            self._show_error(
                "Unsupported file dropped",
                "Please drop .zip, .7z, .rar, or .rpkg Hitman 3 mod files.",
            )
            return

        if not self.selected_install or not self.selected_install.is_full_install:
            self._show_error(
                "Full HITMAN 3 installation required",
                "A full HITMAN 3 installation was not detected yet, so Simple Mod Framework cannot be opened.",
            )
            return

        self._launch_smf(mod_files=mod_files)

    def _on_auto_open_toggled(self, button: Gtk.CheckButton) -> None:
        self.settings["auto_open_on_full"] = button.get_active()
        save_settings(self.settings)

    def _on_browse_folder(self, _button: Gtk.Button) -> None:
        dialog = Gtk.FileChooserDialog(
            title="Select HITMAN 3 Installation Folder",
            parent=self,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL,
            Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OPEN,
            Gtk.ResponseType.OK,
        )
        response = dialog.run()
        folder = dialog.get_filename()
        dialog.destroy()

        if response == Gtk.ResponseType.OK and folder:
            custom = list(self.settings.get("custom_paths", []))
            if folder not in custom:
                custom.append(folder)
                self.settings["custom_paths"] = custom
                save_settings(self.settings)
            self.refresh_scan(prefer_path=folder)

    def refresh_scan(self, prefer_path: str | None = None) -> None:
        self.status_title.set_markup("<b>Scanning for HITMAN 3 installations…</b>")
        self.status_subtitle.set_text("Checking Steam libraries, Heroic, Lutris, and custom paths.")
        self.launch_btn.set_sensitive(False)
        self.open_mods_dir_btn.set_sensitive(False)

        def worker() -> None:
            custom = list(self.settings.get("custom_paths", []))
            installs = scan_all_installations(custom_paths=custom)
            if prefer_path and not any(
                Path(i.game_dir) == Path(prefer_path).resolve() for i in installs
            ):
                installs.insert(0, inspect_hitman3_dir(Path(prefer_path), source="custom"))
            wine_info = detect_wine_runtime()
            GLib.idle_add(self._apply_scan_results, installs, wine_info, prefer_path)

        threading.Thread(target=worker, daemon=True).start()

    def _apply_scan_results(
        self,
        installs: list[Hitman3Install],
        wine_info: WineRuntimeInfo,
        prefer_path: str | None,
    ) -> None:
        self.installs = installs
        self.wine_info = wine_info

        self.install_combo.remove_all()
        if not installs:
            self.install_combo.append_text("No HITMAN 3 installation found")
            self.install_combo.set_active(0)
            self.selected_install = None
            self._render_selected()
            return

        selected_idx = 0
        for idx, item in enumerate(installs):
            badge = "FULL" if item.is_full_install else "INCOMPLETE"
            self.install_combo.append_text(f"[{badge}] {item.game_dir} ({item.source})")
            if prefer_path and Path(item.game_dir) == Path(prefer_path).resolve():
                selected_idx = idx

        self.install_combo.set_active(selected_idx)
        self.selected_install = installs[selected_idx]
        self._render_selected()

        if (
            self.selected_install
            and self.selected_install.is_full_install
            and not self.no_auto
            and not self._did_auto_launch
            and self.settings.get("auto_open_on_full", True)
        ):
            self._did_auto_launch = True
            GLib.idle_add(self._launch_smf)

    def _on_install_changed(self, combo: Gtk.ComboBoxText) -> None:
        idx = combo.get_active()
        if 0 <= idx < len(self.installs):
            self.selected_install = self.installs[idx]
        else:
            self.selected_install = None
        self._render_selected()

    def _render_selected(self) -> None:
        for row in self.checks_listbox.get_children():
            self.checks_listbox.remove(row)

        if not self.selected_install:
            self.status_title.set_markup(
                "<span foreground='#e06c75'><b>No HITMAN 3 Installation Detected</b></span>"
            )
            self.status_subtitle.set_text(
                "Install HITMAN World of Assassination via Steam/Heroic or click 'Browse Game Folder…'."
            )
            self.launch_btn.set_sensitive(False)
            self.open_mods_dir_btn.set_sensitive(False)
            self.checks_listbox.show_all()
            return

        inst = self.selected_install
        if inst.is_full_install:
            self.status_title.set_markup(
                "<span foreground='#98c379'><b>Full HITMAN 3 Installation Detected — Ready for Simple Mod Framework</b></span>"
            )
            self.status_subtitle.set_text(
                f"{inst.game_dir}  •  {inst.platform_name}  •  "
                f"{inst.present_chunks}/{inst.required_chunks} chunks  •  "
                f"{inst.runtime_size_bytes / (1024 ** 3):.1f} GiB"
            )
            self.launch_btn.set_sensitive(True)
            self.open_mods_dir_btn.set_sensitive(True)
        else:
            self.status_title.set_markup(
                "<span foreground='#e5c07b'><b>Incomplete HITMAN 3 Installation</b></span>"
            )
            reasons = "; ".join(inst.missing_reasons) or "Verification checks failed."
            self.status_subtitle.set_text(f"{inst.game_dir}\n{reasons}")
            self.launch_btn.set_sensitive(False)
            self.open_mods_dir_btn.set_sensitive(False)

        for chk in inst.checks:
            self._add_check_row(chk.name, chk.passed, chk.detail)

        if self.wine_info:
            self._add_check_row(
                "Linux Tool Runner (Proton / Wine)",
                self.wine_info.available,
                f"{self.wine_info.name} ({self.wine_info.wine_bin})"
                if self.wine_info.available
                else "Not found — install Steam Proton or Wine to deploy mods",
            )
            self._add_check_row(
                "Native Archive Extractor (7z)",
                bool(self.wine_info.seven_zip_bin),
                self.wine_info.seven_zip_bin or "Install 7zip package for .zip/.7z/.rar mod extraction",
            )

        self.checks_listbox.show_all()

    def _add_check_row(self, title: str, passed: bool, detail: str) -> None:
        row = Gtk.ListBoxRow()
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.set_border_width(8)

        icon = Gtk.Label()
        icon.set_markup(
            "<span foreground='#98c379'><b>✔</b></span>"
            if passed
            else "<span foreground='#e06c75'><b>✘</b></span>"
        )
        box.pack_start(icon, False, False, 0)

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title_lbl = Gtk.Label(xalign=0)
        title_lbl.set_markup(f"<b>{GLib.markup_escape_text(title)}</b>")
        detail_lbl = Gtk.Label(label=detail, xalign=0)
        detail_lbl.set_line_wrap(True)
        detail_lbl.get_style_context().add_class("dim-label")
        text_box.pack_start(title_lbl, False, False, 0)
        text_box.pack_start(detail_lbl, False, False, 0)
        box.pack_start(text_box, True, True, 0)

        row.add(box)
        self.checks_listbox.add(row)

    def _on_open_mods_folder(self, _button: Gtk.Button) -> None:
        if not self.selected_install:
            return
        try:
            smf_dir = provision_smf_workspace(self.selected_install, self.wine_info)
            subprocess.Popen(["xdg-open", str(smf_dir / "Mods")], start_new_session=True)
        except Exception as exc:
            self._show_error("Failed to open Mods folder", str(exc))

    def _launch_smf(self, mod_files: list[str] | None = None) -> bool:
        if not self.selected_install or not self.selected_install.is_full_install:
            return False
        if self._launching:
            return False

        self._launching = True
        self.launch_btn.set_sensitive(False)
        self.status_subtitle.set_text("Preparing Simple Mod Framework workspace and launching Mod Manager…")
        install = self.selected_install

        def worker() -> None:
            try:
                launch_mod_manager(install, mod_files=mod_files, open_mods=True, wait=False)
                GLib.idle_add(self._on_launch_done, None)
            except Exception as exc:
                GLib.idle_add(self._on_launch_done, str(exc))

        threading.Thread(target=worker, daemon=True).start()
        return False

    def _on_launch_done(self, error: str | None) -> None:
        self._launching = False
        if self.selected_install and self.selected_install.is_full_install:
            self.launch_btn.set_sensitive(True)
        if error:
            self._show_error("Could not launch Simple Mod Framework", error)
        elif self.selected_install:
            self.status_subtitle.set_text(
                f"Simple Mod Framework launched for {self.selected_install.game_dir}. "
                "Drag & drop .zip mod files directly onto the Mod Manager window."
            )

    def _show_error(self, heading: str, message: str) -> None:
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.OK,
            text=heading,
        )
        dlg.format_secondary_text(message)
        dlg.run()
        dlg.destroy()


class Hitman3SmfApp(Gtk.Application):
    def __init__(self, no_auto: bool = False) -> None:
        super().__init__(application_id="io.github.hitman3_smf_linux")
        self.no_auto = no_auto

    def do_activate(self) -> None:
        win = self.props.active_window
        if not win:
            win = Hitman3SmfWindow(self, no_auto=self.no_auto)
        win.present()


def run_gui(no_auto: bool = False) -> int:
    app = Hitman3SmfApp(no_auto=no_auto)
    return app.run(None)
