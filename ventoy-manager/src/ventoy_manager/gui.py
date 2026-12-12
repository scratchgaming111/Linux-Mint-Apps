"""Native GTK 3 desktop application for Ventoy Manager."""

from __future__ import annotations

import datetime
import subprocess
import threading
import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from . import APP_ID, APP_NAME, __version__
from .config import (
    COMMON_THRESHOLDS_GB,
    RECOMMENDED_THRESHOLD_GB,
    THRESHOLD_DESCRIPTIONS,
    AppSettings,
    load_settings,
    save_settings,
)
from .threshold import ThresholdEvaluation, evaluate_drive_threshold, format_capacity
from .usb import (
    UsbDrive,
    detect_usb_drives,
    get_mount_space,
    mount_partition,
    safely_eject_drive,
    unmount_drive_partitions,
)
from .ventoy import (
    BOOTABLE_EXTENSIONS,
    InstalledIso,
    copy_isos_to_drive,
    delete_iso_from_drive,
    get_bundled_ventoy_version,
    is_valid_boot_image,
    list_installed_isos,
    parse_ventoy_list_output,
    run_ventoy_operation,
)

CSS_STYLES = """
.vm-card {
    background-color: @theme_base_color;
    border: 1px solid alpha(@theme_fg_color, 0.14);
    border-radius: 10px;
    padding: 14px;
}
.vm-section-title {
    font-weight: 700;
    font-size: 13.5px;
}
.vm-muted {
    color: alpha(@theme_fg_color, 0.68);
    font-size: 12px;
}
.vm-pill {
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 700;
}
.vm-pill-ok {
    background-color: rgba(46, 160, 67, 0.18);
    color: #2ea043;
}
.vm-pill-info {
    background-color: rgba(53, 132, 228, 0.18);
    color: #3584e4;
}
.vm-pill-warn {
    background-color: rgba(229, 165, 10, 0.20);
    color: #c67a00;
}
.vm-pill-danger {
    background-color: rgba(224, 27, 36, 0.18);
    color: #e01b24;
}
.vm-warning-banner {
    background-color: rgba(224, 27, 36, 0.11);
    border: 1.5px solid rgba(224, 27, 36, 0.55);
    border-radius: 10px;
    padding: 12px 14px;
}
.vm-warning-title {
    color: #c01c28;
    font-weight: 700;
    font-size: 13.5px;
}
.vm-preset-row {
    background-color: alpha(@theme_fg_color, 0.03);
    border: 1px solid alpha(@theme_fg_color, 0.12);
    border-radius: 10px;
    padding: 8px 12px;
}
.vm-preset-row-active {
    background-color: rgba(53, 132, 228, 0.11);
    border: 1.5px solid #3584e4;
    border-radius: 10px;
    padding: 8px 12px;
}
.vm-limit-btn {
    border-radius: 999px;
    padding: 3px 12px;
    font-weight: 600;
}
"""


class VentoyManagerWindow(Gtk.ApplicationWindow):
    """Main window for Ventoy Manager."""

    def __init__(self, application: Gtk.Application) -> None:
        super().__init__(application=application, title=APP_NAME)
        self.set_default_size(1040, 760)
        self.set_position(Gtk.WindowPosition.CENTER)

        self.settings: AppSettings = load_settings()
        self.ventoy_version: str = get_bundled_ventoy_version()

        self.drives: List[UsbDrive] = []
        self.selected_drive_path: Optional[str] = None
        self.queued_isos: List[Path] = []
        self.installed_isos: List[InstalledIso] = []
        self.busy: bool = False
        self.cancel_copy_event: Optional[threading.Event] = None
        self._syncing_threshold_ui: bool = False
        self._auto_refresh_id: Optional[int] = None

        self._apply_css()
        self._build_headerbar()
        self._build_ui()
        self._sync_settings_ui()
        self.refresh_drives(log_result=False)
        self._configure_auto_refresh()

    def _apply_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS_STYLES.encode("utf-8"))
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _build_headerbar(self) -> None:
        hb = Gtk.HeaderBar()
        hb.set_show_close_button(True)
        hb.set_title(APP_NAME)
        hb.set_subtitle(f"v{__version__} • Bundled Ventoy {self.ventoy_version}")

        self.threshold_badge_btn = Gtk.Button(label=f"Threshold: {self.settings.storage_threshold_gb} GB")
        self.threshold_badge_btn.get_style_context().add_class("vm-limit-btn")
        self.threshold_badge_btn.set_tooltip_text("Click to configure USB storage threshold in Settings")
        self.threshold_badge_btn.connect("clicked", lambda *_: self.notebook.set_current_page(1))
        hb.pack_end(self.threshold_badge_btn)

        self.refresh_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        self.refresh_btn.set_label("Refresh USBs")
        self.refresh_btn.set_always_show_image(True)
        self.refresh_btn.connect("clicked", lambda *_: self.refresh_drives(log_result=True))
        hb.pack_end(self.refresh_btn)

        self.set_titlebar(hb)

    def _build_ui(self) -> None:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(outer)

        self.notebook = Gtk.Notebook()
        self.notebook.set_border_width(10)
        outer.pack_start(self.notebook, True, True, 0)

        # Tab 1: USB Drives & ISOs
        main_scroll = Gtk.ScrolledWindow()
        main_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        main_box.set_border_width(12)
        main_scroll.add(main_box)
        self.notebook.append_page(main_scroll, Gtk.Label(label="USB Drives & ISOs"))

        self._build_drives_section(main_box)
        self._build_warning_banner(main_box)
        self._build_ventoy_actions_section(main_box)
        self._build_iso_section(main_box)
        self._build_log_section(main_box)

        # Tab 2: Settings
        settings_scroll = Gtk.ScrolledWindow()
        settings_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        settings_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        settings_box.set_border_width(14)
        settings_scroll.add(settings_box)
        self.notebook.append_page(settings_scroll, Gtk.Label(label="Settings"))

        self._build_settings_tab(settings_box)

        # Bottom status bar
        status_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        status_bar.set_border_width(6)
        self.status_label = Gtk.Label(label="Ready.")
        self.status_label.set_xalign(0.0)
        self.status_label.get_style_context().add_class("vm-muted")
        status_bar.pack_start(self.status_label, True, True, 8)
        outer.pack_end(status_bar, False, False, 0)

    def _build_drives_section(self, parent: Gtk.Box) -> None:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.get_style_context().add_class("vm-card")

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = Gtk.Label(label="1. External USB Drives")
        title.get_style_context().add_class("vm-section-title")
        title.set_xalign(0.0)
        top.pack_start(title, True, True, 0)

        self.drive_count_label = Gtk.Label(label="0 USB drives detected")
        self.drive_count_label.get_style_context().add_class("vm-muted")
        top.pack_end(self.drive_count_label, False, False, 0)
        card.pack_start(top, False, False, 0)

        self.drives_listbox = Gtk.ListBox()
        self.drives_listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.drives_listbox.connect("row-selected", self._on_drive_row_selected)
        frame = Gtk.Frame()
        frame.add(self.drives_listbox)
        card.pack_start(frame, False, False, 0)

        parent.pack_start(card, False, False, 0)

    def _build_warning_banner(self, parent: Gtk.Box) -> None:
        self.warning_banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.warning_banner.get_style_context().add_class("vm-warning-banner")

        icon = Gtk.Image.new_from_icon_name("dialog-warning-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        self.warning_banner.pack_start(icon, False, False, 0)

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.warning_title_label = Gtk.Label(label="Large Storage Warning")
        self.warning_title_label.get_style_context().add_class("vm-warning-title")
        self.warning_title_label.set_xalign(0.0)
        self.warning_title_label.set_line_wrap(True)
        text_box.pack_start(self.warning_title_label, False, False, 0)

        self.warning_body_label = Gtk.Label(label="")
        self.warning_body_label.set_xalign(0.0)
        self.warning_body_label.set_line_wrap(True)
        text_box.pack_start(self.warning_body_label, False, False, 0)
        self.warning_banner.pack_start(text_box, True, True, 0)

        open_settings_btn = Gtk.Button(label="Adjust Threshold")
        open_settings_btn.set_valign(Gtk.Align.CENTER)
        open_settings_btn.connect("clicked", lambda *_: self.notebook.set_current_page(1))
        self.warning_banner.pack_end(open_settings_btn, False, False, 0)

        self.warning_banner.set_no_show_all(True)
        self.warning_banner.hide()
        parent.pack_start(self.warning_banner, False, False, 0)

    def _build_ventoy_actions_section(self, parent: Gtk.Box) -> None:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.get_style_context().add_class("vm-card")

        header_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = Gtk.Label(label="2. Ventoy USB Setup")
        title.get_style_context().add_class("vm-section-title")
        title.set_xalign(0.0)
        header_box.pack_start(title, True, True, 0)

        self.selected_drive_summary = Gtk.Label(label="No USB drive selected")
        self.selected_drive_summary.get_style_context().add_class("vm-muted")
        header_box.pack_end(self.selected_drive_summary, False, False, 0)
        card.pack_start(header_box, False, False, 0)

        # Options row
        opts = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        opts.pack_start(Gtk.Label(label="Partition Style:"), False, False, 0)
        self.part_style_combo = Gtk.ComboBoxText()
        self.part_style_combo.append("MBR", "MBR (Best Legacy + UEFI compatibility)")
        self.part_style_combo.append("GPT", "GPT (Modern UEFI / >2TB)")
        self.part_style_combo.set_active_id(self.settings.default_partition_style)
        opts.pack_start(self.part_style_combo, False, False, 0)

        self.secure_boot_check = Gtk.CheckButton(label="Secure Boot Support")
        self.secure_boot_check.set_active(self.settings.default_secure_boot)
        opts.pack_start(self.secure_boot_check, False, False, 0)

        opts.pack_start(Gtk.Label(label="Label:"), False, False, 0)
        self.label_entry = Gtk.Entry()
        self.label_entry.set_max_length(11)
        self.label_entry.set_width_chars(12)
        self.label_entry.set_text(self.settings.default_label)
        opts.pack_start(self.label_entry, False, False, 0)
        card.pack_start(opts, False, False, 0)

        # Action buttons
        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        self.install_ventoy_btn = Gtk.Button(label="Install Ventoy to USB")
        self.install_ventoy_btn.get_style_context().add_class("suggested-action")
        self.install_ventoy_btn.connect("clicked", self._on_install_ventoy_clicked)
        btn_row.pack_start(self.install_ventoy_btn, False, False, 0)

        self.update_ventoy_btn = Gtk.Button(label="Update Ventoy (Keep ISOs)")
        self.update_ventoy_btn.connect("clicked", self._on_update_ventoy_clicked)
        btn_row.pack_start(self.update_ventoy_btn, False, False, 0)

        self.inspect_ventoy_btn = Gtk.Button(label="Inspect Ventoy Info")
        self.inspect_ventoy_btn.connect("clicked", self._on_inspect_ventoy_clicked)
        btn_row.pack_start(self.inspect_ventoy_btn, False, False, 0)

        self.mount_btn = Gtk.Button(label="Mount Partition")
        self.mount_btn.connect("clicked", self._on_mount_clicked)
        btn_row.pack_end(self.mount_btn, False, False, 0)

        self.eject_btn = Gtk.Button(label="Safely Eject")
        self.eject_btn.connect("clicked", self._on_eject_clicked)
        btn_row.pack_end(self.eject_btn, False, False, 0)

        card.pack_start(btn_row, False, False, 0)
        parent.pack_start(card, False, False, 0)

    def _build_iso_section(self, parent: Gtk.Box) -> None:
        paned = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        paned.set_homogeneous(True)

        # Left card: Queue ISOs to copy to USB
        left_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        left_card.get_style_context().add_class("vm-card")

        left_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        l_title = Gtk.Label(label="3. Install ISOs to USB")
        l_title.get_style_context().add_class("vm-section-title")
        l_title.set_xalign(0.0)
        left_hdr.pack_start(l_title, True, True, 0)
        hint = Gtk.Label(label="Drag & drop .iso files here")
        hint.get_style_context().add_class("vm-muted")
        left_hdr.pack_end(hint, False, False, 0)
        left_card.pack_start(left_hdr, False, False, 0)

        self.queue_store = Gtk.ListStore(str, str, str)  # name, size_str, full_path
        self.queue_view = Gtk.TreeView(model=self.queue_store)
        self.queue_view.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
        for idx, (col_title, width) in enumerate([("ISO File", 230), ("Size", 110)]):
            renderer = Gtk.CellRendererText()
            if idx == 0:
                renderer.set_property("ellipsize", Pango.EllipsizeMode.MIDDLE)
            col = Gtk.TreeViewColumn(col_title, renderer, text=idx)
            col.set_resizable(True)
            col.set_min_width(width)
            if idx == 0:
                col.set_expand(True)
            self.queue_view.append_column(col)

        # Enable drag-and-drop onto ISO queue
        self.queue_view.drag_dest_set(
            Gtk.DestDefaults.ALL,
            [Gtk.TargetEntry.new("text/uri-list", 0, 0)],
            Gdk.DragAction.COPY,
        )
        self.queue_view.connect("drag-data-received", self._on_iso_drag_received)

        q_scroll = Gtk.ScrolledWindow()
        q_scroll.set_min_content_height(155)
        q_scroll.add(self.queue_view)
        left_card.pack_start(q_scroll, True, True, 0)

        q_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.add_iso_btn = Gtk.Button(label="Add ISO(s)...")
        self.add_iso_btn.connect("clicked", self._on_add_isos_clicked)
        q_btns.pack_start(self.add_iso_btn, False, False, 0)

        self.remove_queue_btn = Gtk.Button(label="Remove")
        self.remove_queue_btn.connect("clicked", self._on_remove_queued_clicked)
        q_btns.pack_start(self.remove_queue_btn, False, False, 0)

        self.clear_queue_btn = Gtk.Button(label="Clear")
        self.clear_queue_btn.connect("clicked", self._on_clear_queue_clicked)
        q_btns.pack_start(self.clear_queue_btn, False, False, 0)

        self.overwrite_check = Gtk.CheckButton(label="Overwrite")
        q_btns.pack_end(self.overwrite_check, False, False, 0)
        left_card.pack_start(q_btns, False, False, 0)

        self.copy_progress = Gtk.ProgressBar()
        self.copy_progress.set_show_text(True)
        self.copy_progress.set_text("Idle")
        left_card.pack_start(self.copy_progress, False, False, 0)

        copy_action_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.copy_isos_btn = Gtk.Button(label="Install Queued ISOs to USB")
        self.copy_isos_btn.get_style_context().add_class("suggested-action")
        self.copy_isos_btn.connect("clicked", self._on_copy_isos_clicked)
        copy_action_row.pack_start(self.copy_isos_btn, True, True, 0)

        self.cancel_copy_btn = Gtk.Button(label="Cancel")
        self.cancel_copy_btn.set_sensitive(False)
        self.cancel_copy_btn.connect("clicked", self._on_cancel_copy_clicked)
        copy_action_row.pack_end(self.cancel_copy_btn, False, False, 0)
        left_card.pack_start(copy_action_row, False, False, 0)

        paned.pack_start(left_card, True, True, 0)

        # Right card: Existing ISOs on Ventoy USB drive
        right_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        right_card.get_style_context().add_class("vm-card")

        right_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        r_title = Gtk.Label(label="ISOs Currently on USB")
        r_title.get_style_context().add_class("vm-section-title")
        r_title.set_xalign(0.0)
        right_hdr.pack_start(r_title, True, True, 0)

        self.usb_space_label = Gtk.Label(label="Mount USB to inspect")
        self.usb_space_label.get_style_context().add_class("vm-muted")
        right_hdr.pack_end(self.usb_space_label, False, False, 0)
        right_card.pack_start(right_hdr, False, False, 0)

        self.usb_space_bar = Gtk.ProgressBar()
        right_card.pack_start(self.usb_space_bar, False, False, 0)

        self.installed_store = Gtk.ListStore(str, str, str)  # rel_path, size_str, full_path
        self.installed_view = Gtk.TreeView(model=self.installed_store)
        for idx, (col_title, width) in enumerate([("Installed Image", 230), ("Size", 110)]):
            renderer = Gtk.CellRendererText()
            if idx == 0:
                renderer.set_property("ellipsize", Pango.EllipsizeMode.MIDDLE)
            col = Gtk.TreeViewColumn(col_title, renderer, text=idx)
            col.set_resizable(True)
            col.set_min_width(width)
            if idx == 0:
                col.set_expand(True)
            self.installed_view.append_column(col)

        i_scroll = Gtk.ScrolledWindow()
        i_scroll.set_min_content_height(155)
        i_scroll.add(self.installed_view)
        right_card.pack_start(i_scroll, True, True, 0)

        r_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.refresh_isos_btn = Gtk.Button(label="Refresh ISOs")
        self.refresh_isos_btn.connect("clicked", lambda *_: self._refresh_installed_isos())
        r_btns.pack_start(self.refresh_isos_btn, False, False, 0)

        self.open_folder_btn = Gtk.Button(label="Open Folder")
        self.open_folder_btn.connect("clicked", self._on_open_usb_folder_clicked)
        r_btns.pack_start(self.open_folder_btn, False, False, 0)

        self.delete_iso_btn = Gtk.Button(label="Delete Selected ISO")
        self.delete_iso_btn.get_style_context().add_class("destructive-action")
        self.delete_iso_btn.connect("clicked", self._on_delete_installed_iso_clicked)
        r_btns.pack_end(self.delete_iso_btn, False, False, 0)
        right_card.pack_start(r_btns, False, False, 0)

        paned.pack_start(right_card, True, True, 0)
        parent.pack_start(paned, True, True, 0)

    def _build_log_section(self, parent: Gtk.Box) -> None:
        self.log_expander = Gtk.Expander(label="Activity Log")
        self.log_expander.set_expanded(False)

        self.log_buffer = Gtk.TextBuffer()
        log_view = Gtk.TextView(buffer=self.log_buffer)
        log_view.set_editable(False)
        log_view.set_monospace(True)
        log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)

        scroll = Gtk.ScrolledWindow()
        scroll.set_min_content_height(120)
        scroll.add(log_view)
        self.log_expander.add(scroll)
        parent.pack_start(self.log_expander, False, False, 0)

    def _build_settings_tab(self, parent: Gtk.Box) -> None:
        # Card 1: Storage Threshold with 5 common clickable circles + manual input
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        card.get_style_context().add_class("vm-card")

        title = Gtk.Label(label="USB Storage Threshold (Large-Drive Protection)")
        title.get_style_context().add_class("vm-section-title")
        title.set_xalign(0.0)
        card.pack_start(title, False, False, 0)

        desc = Gtk.Label(
            label=(
                "Set the maximum USB drive storage size allowed for Ventoy & ISO installation. "
                "If a connected drive exceeds this threshold (for example, plugging in a 128 GB+ drive "
                "or external HDD when your limit is 64 GB), Ventoy Manager warns you that it has large "
                "storage and blocks operations until you use a smaller drive or raise the threshold."
            )
        )
        desc.set_xalign(0.0)
        desc.set_line_wrap(True)
        desc.get_style_context().add_class("vm-muted")
        card.pack_start(desc, False, False, 0)

        # 5 Most Common Storage Sizes as clickable circular radio buttons
        presets_label = Gtk.Label(label="5 Most Common USB Flash Drive Sizes (Click a circle to switch):")
        presets_label.set_xalign(0.0)
        presets_label.set_markup("<b>5 Most Common USB Flash Drive Sizes</b> (click a circle to switch):")
        card.pack_start(presets_label, False, False, 0)

        self.preset_radios: Dict[int, Gtk.RadioButton] = {}
        self.preset_containers: Dict[int, Gtk.Box] = {}
        group_anchor: Optional[Gtk.RadioButton] = None

        grid = Gtk.Grid()
        grid.set_row_spacing(8)
        grid.set_column_spacing(10)
        grid.set_column_homogeneous(True)

        for idx, gb_val in enumerate(COMMON_THRESHOLDS_GB):
            row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row_box.get_style_context().add_class("vm-preset-row")

            radio = Gtk.RadioButton.new_from_widget(group_anchor)
            if group_anchor is None:
                group_anchor = radio
            self.preset_radios[gb_val] = radio
            self.preset_containers[gb_val] = row_box

            radio.connect("toggled", self._on_preset_radio_toggled, gb_val)
            row_box.pack_start(radio, False, False, 0)

            text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            lbl = Gtk.Label()
            lbl.set_markup(f"<b>{gb_val} GB</b>")
            lbl.set_xalign(0.0)
            head.pack_start(lbl, False, False, 0)
            if gb_val == RECOMMENDED_THRESHOLD_GB:
                rec = Gtk.Label(label="Recommended")
                rec.get_style_context().add_class("vm-pill")
                rec.get_style_context().add_class("vm-pill-info")
                head.pack_start(rec, False, False, 0)
            text_col.pack_start(head, False, False, 0)

            sub = Gtk.Label(label=THRESHOLD_DESCRIPTIONS[gb_val])
            sub.get_style_context().add_class("vm-muted")
            sub.set_xalign(0.0)
            sub.set_line_wrap(True)
            text_col.pack_start(sub, False, False, 0)

            # Clicking anywhere inside the preset box activates the circle
            eb = Gtk.EventBox()
            eb.add(text_col)
            eb.connect("button-press-event", lambda _w, _e, r=radio: r.set_active(True))
            row_box.pack_start(eb, True, True, 0)

            grid.attach(row_box, idx % 2, idx // 2, 1, 1)

        # 6th tile: Custom manual input circle + SpinButton
        custom_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        custom_box.get_style_context().add_class("vm-preset-row")
        self.custom_radio = Gtk.RadioButton.new_from_widget(group_anchor)
        self.custom_radio.connect("toggled", self._on_custom_radio_toggled)
        self.custom_container = custom_box
        custom_box.pack_start(self.custom_radio, False, False, 0)

        custom_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        custom_title = Gtk.Label()
        custom_title.set_markup("<b>Custom Manual Threshold</b>")
        custom_title.set_xalign(0.0)
        custom_col.pack_start(custom_title, False, False, 0)

        manual_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        adj = Gtk.Adjustment(
            value=self.settings.storage_threshold_gb,
            lower=1,
            upper=4096,
            step_increment=8,
            page_increment=32,
        )
        self.threshold_spin = Gtk.SpinButton()
        self.threshold_spin.set_adjustment(adj)
        self.threshold_spin.set_numeric(True)
        self.threshold_spin.set_width_chars(6)
        self.threshold_spin.connect("value-changed", self._on_manual_threshold_changed)
        manual_row.pack_start(self.threshold_spin, False, False, 0)
        manual_row.pack_start(Gtk.Label(label="GB (1 – 4096 GB)"), False, False, 0)
        custom_col.pack_start(manual_row, False, False, 0)

        custom_box.pack_start(custom_col, True, True, 0)
        grid.attach(custom_box, 1, 2, 1, 1)

        card.pack_start(grid, False, False, 0)

        # Strict mode + visibility options
        self.strict_check = Gtk.CheckButton(
            label="Strict limit: drive must be strictly smaller than threshold (< instead of ≤)"
        )
        self.strict_check.set_tooltip_text(
            "When unchecked (recommended), a 64 GB drive (~62.9 GB) is allowed under a 64 GB threshold "
            "while 128 GB+ drives are blocked. When checked, drives equal to or larger than the threshold are blocked."
        )
        self.strict_check.connect("toggled", self._on_setting_option_changed)
        card.pack_start(self.strict_check, False, False, 0)

        self.show_blocked_check = Gtk.CheckButton(
            label="Show oversized drives in the drive list with a warning badge (recommended)"
        )
        self.show_blocked_check.connect("toggled", self._on_setting_option_changed)
        card.pack_start(self.show_blocked_check, False, False, 0)

        # Live preview box
        self.threshold_preview_label = Gtk.Label()
        self.threshold_preview_label.set_xalign(0.0)
        self.threshold_preview_label.set_line_wrap(True)
        card.pack_start(self.threshold_preview_label, False, False, 0)

        parent.pack_start(card, False, False, 0)

        # Card 2: General & Ventoy Defaults
        card2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card2.get_style_context().add_class("vm-card")

        title2 = Gtk.Label(label="Default Ventoy & Drive Detection Settings")
        title2.get_style_context().add_class("vm-section-title")
        title2.set_xalign(0.0)
        card2.pack_start(title2, False, False, 0)

        row_style = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row_style.pack_start(Gtk.Label(label="Default Partition Style:"), False, False, 0)
        self.default_style_combo = Gtk.ComboBoxText()
        self.default_style_combo.append("MBR", "MBR (Universal Legacy + UEFI)")
        self.default_style_combo.append("GPT", "GPT (UEFI)")
        self.default_style_combo.connect("changed", self._on_setting_option_changed)
        row_style.pack_start(self.default_style_combo, False, False, 0)

        row_style.pack_start(Gtk.Label(label="Default Label:"), False, False, 0)
        self.default_label_entry = Gtk.Entry()
        self.default_label_entry.set_max_length(11)
        self.default_label_entry.set_width_chars(12)
        self.default_label_entry.connect("changed", self._on_setting_option_changed)
        row_style.pack_start(self.default_label_entry, False, False, 0)
        card2.pack_start(row_style, False, False, 0)

        self.default_sb_check = Gtk.CheckButton(label="Enable Secure Boot support by default")
        self.default_sb_check.connect("toggled", self._on_setting_option_changed)
        card2.pack_start(self.default_sb_check, False, False, 0)

        self.auto_refresh_check = Gtk.CheckButton(label="Auto-detect USB drive insertions/removals every 3 seconds")
        self.auto_refresh_check.connect("toggled", self._on_auto_refresh_toggled)
        card2.pack_start(self.auto_refresh_check, False, False, 0)

        reset_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        reset_btn = Gtk.Button(label="Reset to Recommended Defaults (64 GB)")
        reset_btn.connect("clicked", self._on_reset_defaults_clicked)
        reset_row.pack_start(reset_btn, False, False, 0)
        card2.pack_start(reset_row, False, False, 0)

        parent.pack_start(card2, False, False, 0)

    # ------------------------------------------------------------------
    # Settings synchronization & handlers
    # ------------------------------------------------------------------
    def _sync_settings_ui(self) -> None:
        self._syncing_threshold_ui = True
        try:
            gb = self.settings.storage_threshold_gb
            self.threshold_spin.set_value(gb)
            self.strict_check.set_active(self.settings.strict_smaller_than)
            self.show_blocked_check.set_active(self.settings.show_blocked_drives)
            self.default_style_combo.set_active_id(self.settings.default_partition_style)
            self.default_label_entry.set_text(self.settings.default_label)
            self.default_sb_check.set_active(self.settings.default_secure_boot)
            self.auto_refresh_check.set_active(self.settings.auto_refresh_drives)

            matched_preset = gb in self.preset_radios
            if matched_preset:
                self.preset_radios[gb].set_active(True)
            else:
                self.custom_radio.set_active(True)

            self._update_preset_highlight(gb, matched_preset)
            self.threshold_badge_btn.set_label(f"Threshold: {gb} GB")
        finally:
            self._syncing_threshold_ui = False

        self._update_threshold_preview()

    def _update_preset_highlight(self, active_gb: int, matched_preset: bool) -> None:
        for gb_val, box in self.preset_containers.items():
            ctx = box.get_style_context()
            if matched_preset and gb_val == active_gb:
                ctx.remove_class("vm-preset-row")
                ctx.add_class("vm-preset-row-active")
            else:
                ctx.remove_class("vm-preset-row-active")
                ctx.add_class("vm-preset-row")

        c_ctx = self.custom_container.get_style_context()
        if not matched_preset:
            c_ctx.remove_class("vm-preset-row")
            c_ctx.add_class("vm-preset-row-active")
        else:
            c_ctx.remove_class("vm-preset-row-active")
            c_ctx.add_class("vm-preset-row")

    def _persist_and_refresh_threshold(self) -> None:
        self.settings = save_settings(self.settings)
        self.threshold_badge_btn.set_label(f"Threshold: {self.settings.storage_threshold_gb} GB")
        self._update_threshold_preview()
        self._render_drive_list()
        self._update_controls_for_selected_drive()

    def _on_preset_radio_toggled(self, radio: Gtk.RadioButton, gb_val: int) -> None:
        if self._syncing_threshold_ui or not radio.get_active():
            return
        self._syncing_threshold_ui = True
        try:
            self.settings.storage_threshold_gb = gb_val
            self.threshold_spin.set_value(gb_val)
            self._update_preset_highlight(gb_val, True)
        finally:
            self._syncing_threshold_ui = False
        self._persist_and_refresh_threshold()

    def _on_custom_radio_toggled(self, radio: Gtk.RadioButton) -> None:
        if self._syncing_threshold_ui or not radio.get_active():
            return
        self._syncing_threshold_ui = True
        try:
            gb_val = int(self.threshold_spin.get_value())
            self.settings.storage_threshold_gb = gb_val
            self._update_preset_highlight(gb_val, False)
        finally:
            self._syncing_threshold_ui = False
        self._persist_and_refresh_threshold()

    def _on_manual_threshold_changed(self, spin: Gtk.SpinButton) -> None:
        if self._syncing_threshold_ui:
            return
        gb_val = int(spin.get_value())
        self._syncing_threshold_ui = True
        try:
            self.settings.storage_threshold_gb = gb_val
            matched_preset = gb_val in self.preset_radios
            if matched_preset:
                self.preset_radios[gb_val].set_active(True)
            else:
                self.custom_radio.set_active(True)
            self._update_preset_highlight(gb_val, matched_preset)
        finally:
            self._syncing_threshold_ui = False
        self._persist_and_refresh_threshold()

    def _on_setting_option_changed(self, *_args) -> None:
        if self._syncing_threshold_ui:
            return
        self.settings.strict_smaller_than = self.strict_check.get_active()
        self.settings.show_blocked_drives = self.show_blocked_check.get_active()
        self.settings.default_partition_style = self.default_style_combo.get_active_id() or "MBR"
        self.settings.default_secure_boot = self.default_sb_check.get_active()
        self.settings.default_label = self.default_label_entry.get_text().strip() or "Ventoy"
        self._persist_and_refresh_threshold()

    def _on_auto_refresh_toggled(self, check: Gtk.CheckButton) -> None:
        if self._syncing_threshold_ui:
            return
        self.settings.auto_refresh_drives = check.get_active()
        self.settings = save_settings(self.settings)
        self._configure_auto_refresh()

    def _on_reset_defaults_clicked(self, *_args) -> None:
        self.settings = save_settings(AppSettings())
        self._sync_settings_ui()
        self.part_style_combo.set_active_id(self.settings.default_partition_style)
        self.secure_boot_check.set_active(self.settings.default_secure_boot)
        self.label_entry.set_text(self.settings.default_label)
        self._render_drive_list()
        self._update_controls_for_selected_drive()
        self._configure_auto_refresh()
        self._append_log("Settings reset to recommended defaults (64 GB threshold).")

    def _update_threshold_preview(self) -> None:
        if not self.drives:
            self.threshold_preview_label.set_markup(
                f"<i>Live check: No external USB drives currently connected. Active threshold: {self.settings.storage_threshold_gb} GB.</i>"
            )
            return
        lines: List[str] = []
        for drv in self.drives:
            ev = evaluate_drive_threshold(drv.size_bytes, self.settings, drv.display_name)
            if ev.allowed:
                lines.append(
                    f"• <span foreground='#2ea043'><b>Allowed</b></span>: {GLib.markup_escape_text(drv.display_name)} — {format_capacity(drv.size_bytes)}"
                )
            else:
                lines.append(
                    f"• <span foreground='#e01b24'><b>Blocked</b></span>: {GLib.markup_escape_text(drv.display_name)} — {format_capacity(drv.size_bytes)} (exceeds {ev.threshold_gb} GB)"
                )
        self.threshold_preview_label.set_markup("\n".join(lines))

    # ------------------------------------------------------------------
    # Drive detection & rendering
    # ------------------------------------------------------------------
    def _configure_auto_refresh(self) -> None:
        if self._auto_refresh_id is not None:
            GLib.source_remove(self._auto_refresh_id)
            self._auto_refresh_id = None
        if self.settings.auto_refresh_drives:
            self._auto_refresh_id = GLib.timeout_add_seconds(3, self._on_auto_refresh_tick)

    def _on_auto_refresh_tick(self) -> bool:
        if not self.busy:
            self.refresh_drives(log_result=False, silent_if_unchanged=True)
        return True

    def refresh_drives(self, log_result: bool = True, silent_if_unchanged: bool = False) -> None:
        try:
            new_drives = detect_usb_drives()
        except Exception as exc:
            self._set_status(f"USB detection failed: {exc}")
            return

        if silent_if_unchanged and self._drives_signature(new_drives) == self._drives_signature(self.drives):
            return

        self.drives = new_drives
        if self.selected_drive_path and not any(d.path == self.selected_drive_path for d in self.drives):
            self.selected_drive_path = None
        if not self.selected_drive_path and self.drives:
            self.selected_drive_path = self.drives[0].path

        self._render_drive_list()
        self._update_controls_for_selected_drive()
        self._update_threshold_preview()

        if log_result:
            self._append_log(f"Detected {len(self.drives)} external USB drive(s).")

    @staticmethod
    def _drives_signature(drives: List[UsbDrive]) -> str:
        return "|".join(
            f"{d.path}:{d.size_bytes}:{d.has_ventoy}:"
            + ",".join(f"{p.path}={p.mountpoint}:{p.fstype}:{p.label}" for p in d.partitions)
            for d in drives
        )

    def _get_selected_drive(self) -> Optional[UsbDrive]:
        if not self.selected_drive_path:
            return None
        for drv in self.drives:
            if drv.path == self.selected_drive_path:
                return drv
        return None

    def _render_drive_list(self) -> None:
        for child in self.drives_listbox.get_children():
            self.drives_listbox.remove(child)

        visible_drives: List[tuple[UsbDrive, ThresholdEvaluation]] = []
        hidden_blocked = 0
        for drv in self.drives:
            ev = evaluate_drive_threshold(drv.size_bytes, self.settings, drv.display_name)
            if not ev.allowed and not self.settings.show_blocked_drives:
                hidden_blocked += 1
                continue
            visible_drives.append((drv, ev))

        if hidden_blocked:
            self.drive_count_label.set_text(
                f"{len(visible_drives)} shown ({hidden_blocked} oversized hidden by threshold)"
            )
        else:
            self.drive_count_label.set_text(f"{len(self.drives)} USB drive(s) detected")

        if not visible_drives:
            row = Gtk.ListBoxRow()
            row.set_selectable(False)
            lbl = Gtk.Label(
                label=(
                    "No external USB flash drives detected. Plug in a USB drive and click Refresh USBs."
                    if not hidden_blocked
                    else f"{hidden_blocked} external USB drive(s) exceeded your {self.settings.storage_threshold_gb} GB threshold and are hidden."
                )
            )
            lbl.set_margin_top(18)
            lbl.set_margin_bottom(18)
            lbl.get_style_context().add_class("vm-muted")
            row.add(lbl)
            self.drives_listbox.add(row)
            self.drives_listbox.show_all()
            return

        selected_row: Optional[Gtk.ListBoxRow] = None
        for drv, ev in visible_drives:
            row = Gtk.ListBoxRow()
            row._drive_path = drv.path  # type: ignore[attr-defined]

            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            box.set_margin_top(8)
            box.set_margin_bottom(8)
            box.set_margin_start(10)
            box.set_margin_end(10)

            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            icon_name = "drive-removable-media-usb" if ev.allowed else "dialog-warning-symbolic"
            top.pack_start(Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.DND), False, False, 0)

            name_lbl = Gtk.Label()
            name_lbl.set_markup(
                f"<b>{GLib.markup_escape_text(drv.display_name)}</b> — {format_capacity(drv.size_bytes)}"
            )
            name_lbl.set_xalign(0.0)
            top.pack_start(name_lbl, True, True, 0)

            # Status pills
            if drv.has_ventoy:
                v_pill = Gtk.Label(label="Ventoy Ready")
                v_pill.get_style_context().add_class("vm-pill")
                v_pill.get_style_context().add_class("vm-pill-ok")
            else:
                v_pill = Gtk.Label(label="Not Ventoy")
                v_pill.get_style_context().add_class("vm-pill")
                v_pill.get_style_context().add_class("vm-pill-info")
            top.pack_end(v_pill, False, False, 0)

            if ev.allowed:
                t_pill = Gtk.Label(label=f"≤ {ev.threshold_gb} GB OK")
                t_pill.get_style_context().add_class("vm-pill")
                t_pill.get_style_context().add_class("vm-pill-ok")
            else:
                t_pill = Gtk.Label(label=f"Too Large (> {ev.threshold_gb} GB)")
                t_pill.get_style_context().add_class("vm-pill")
                t_pill.get_style_context().add_class("vm-pill-danger")
            top.pack_end(t_pill, False, False, 0)

            box.pack_start(top, False, False, 0)

            part_strs = []
            for p in drv.partitions:
                fs = p.fstype or "unformatted"
                lbl_s = f" '{p.label}'" if p.label else ""
                mp_s = f" @ {p.mountpoint}" if p.mountpoint else ""
                part_strs.append(f"{p.name}: {fs}{lbl_s}{mp_s}")
            sub_text = " | ".join(part_strs) if part_strs else "No partitions detected"
            sub_lbl = Gtk.Label(label=sub_text)
            sub_lbl.set_xalign(0.0)
            sub_lbl.get_style_context().add_class("vm-muted")
            box.pack_start(sub_lbl, False, False, 0)

            row.add(box)
            self.drives_listbox.add(row)
            if drv.path == self.selected_drive_path:
                selected_row = row

        self.drives_listbox.show_all()
        if selected_row is not None:
            self.drives_listbox.select_row(selected_row)
        elif visible_drives:
            first_row = self.drives_listbox.get_row_at_index(0)
            if first_row is not None:
                self.drives_listbox.select_row(first_row)

    def _on_drive_row_selected(self, _listbox: Gtk.ListBox, row: Optional[Gtk.ListBoxRow]) -> None:
        if row is not None and hasattr(row, "_drive_path"):
            self.selected_drive_path = row._drive_path  # type: ignore[attr-defined]
        else:
            self.selected_drive_path = None
        self._update_controls_for_selected_drive()

    def _update_controls_for_selected_drive(self) -> None:
        drv = self._get_selected_drive()
        if drv is None:
            self.selected_drive_summary.set_text("No USB drive selected")
            self.warning_banner.hide()
            for btn in (
                self.install_ventoy_btn,
                self.update_ventoy_btn,
                self.inspect_ventoy_btn,
                self.mount_btn,
                self.eject_btn,
                self.copy_isos_btn,
                self.refresh_isos_btn,
                self.open_folder_btn,
                self.delete_iso_btn,
            ):
                btn.set_sensitive(False)
            self.installed_store.clear()
            self.usb_space_label.set_text("No drive selected")
            self.usb_space_bar.set_fraction(0.0)
            return

        ev = evaluate_drive_threshold(drv.size_bytes, self.settings, drv.display_name)
        self.selected_drive_summary.set_text(
            f"{drv.display_name} • {format_capacity(drv.size_bytes)} • "
            + ("Ventoy Ready" if drv.has_ventoy else "Needs Ventoy Install")
        )

        if not ev.allowed:
            self.warning_title_label.set_text(ev.headline)
            self.warning_body_label.set_text(ev.message)
            self.warning_banner.set_no_show_all(False)
            self.warning_banner.show_all()
            self.warning_banner.set_no_show_all(True)
        else:
            self.warning_banner.hide()

        can_write = (not self.busy) and ev.allowed and (not drv.read_only)
        self.install_ventoy_btn.set_sensitive(can_write)
        self.update_ventoy_btn.set_sensitive(can_write and drv.has_ventoy)
        self.inspect_ventoy_btn.set_sensitive(not self.busy)
        self.mount_btn.set_sensitive((not self.busy) and drv.has_ventoy and ev.allowed)
        self.eject_btn.set_sensitive(not self.busy)

        self.copy_isos_btn.set_sensitive(can_write and drv.has_ventoy and len(self.queued_isos) > 0)
        self.refresh_isos_btn.set_sensitive((not self.busy) and drv.has_ventoy)
        self.open_folder_btn.set_sensitive((not self.busy) and drv.has_ventoy and bool(drv.primary_mountpoint))
        self.delete_iso_btn.set_sensitive(can_write and drv.has_ventoy)

        self._refresh_installed_isos(auto_mount=False)

    # ------------------------------------------------------------------
    # Ventoy bootloader operations
    # ------------------------------------------------------------------
    def _confirm_dialog(self, title: str, message: str, destructive: bool = False) -> bool:
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
            message_type=Gtk.MessageType.WARNING if destructive else Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.NONE,
            text=title,
        )
        dlg.format_secondary_text(message)
        dlg.add_button("Cancel", Gtk.ResponseType.CANCEL)
        ok_btn = dlg.add_button("Continue", Gtk.ResponseType.OK)
        if destructive:
            ok_btn.get_style_context().add_class("destructive-action")
        resp = dlg.run()
        dlg.destroy()
        return resp == Gtk.ResponseType.OK

    def _show_message(self, title: str, message: str, error: bool = False) -> None:
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
            message_type=Gtk.MessageType.ERROR if error else Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.OK,
            text=title,
        )
        dlg.format_secondary_text(message)
        dlg.run()
        dlg.destroy()

    def _on_install_ventoy_clicked(self, *_args) -> None:
        drv = self._get_selected_drive()
        if drv is None:
            return
        ev = evaluate_drive_threshold(drv.size_bytes, self.settings, drv.display_name)
        if not ev.allowed:
            self._show_message(ev.headline, ev.message, error=True)
            return

        style = self.part_style_combo.get_active_id() or "MBR"
        sb = self.secure_boot_check.get_active()
        label = self.label_entry.get_text().strip() or "Ventoy"
        action_word = "Reinstall (ERASE ALL DATA)" if drv.has_ventoy else "Install Ventoy (ERASE ALL DATA)"

        if not self._confirm_dialog(
            f"{action_word} on {drv.path}?",
            (
                f"Target Drive: {drv.display_name}\n"
                f"Capacity: {format_capacity(drv.size_bytes)}\n"
                f"Partition Style: {style}  |  Secure Boot: {'ON' if sb else 'OFF'}  |  Label: {label}\n\n"
                "WARNING: All existing partitions and files on this USB drive will be permanently erased!"
            ),
            destructive=True,
        ):
            return

        self._run_ventoy_task(
            mode="install",
            drive=drv,
            partition_style=style,
            secure_boot=sb,
            label=label,
            force=drv.has_ventoy,
        )

    def _on_update_ventoy_clicked(self, *_args) -> None:
        drv = self._get_selected_drive()
        if drv is None or not drv.has_ventoy:
            return
        ev = evaluate_drive_threshold(drv.size_bytes, self.settings, drv.display_name)
        if not ev.allowed:
            self._show_message(ev.headline, ev.message, error=True)
            return

        sb = self.secure_boot_check.get_active()
        if not self._confirm_dialog(
            f"Update Ventoy on {drv.path}?",
            (
                f"This will safely upgrade Ventoy on {drv.display_name} to v{self.ventoy_version}.\n"
                "Existing ISOs and data on the main partition will be preserved."
            ),
            destructive=False,
        ):
            return

        self._run_ventoy_task(
            mode="update",
            drive=drv,
            secure_boot=sb,
        )

    def _on_inspect_ventoy_clicked(self, *_args) -> None:
        drv = self._get_selected_drive()
        if drv is None:
            return
        self._run_ventoy_task(mode="list", drive=drv)

    def _run_ventoy_task(
        self,
        mode: str,
        drive: UsbDrive,
        partition_style: str = "MBR",
        secure_boot: bool = True,
        label: str = "Ventoy",
        force: bool = False,
    ) -> None:
        self._set_busy(True, f"Running Ventoy ({mode}) on {drive.path}...")
        self.log_expander.set_expanded(True)

        def worker() -> None:
            try:
                rc, output = run_ventoy_operation(
                    mode=mode,
                    drive=drive,
                    settings=self.settings,
                    partition_style=partition_style,
                    secure_boot=secure_boot,
                    label=label,
                    force=force,
                    log_cb=lambda msg: GLib.idle_add(self._append_log, msg),
                )
            except Exception as exc:
                GLib.idle_add(self._on_ventoy_task_done, mode, drive, -1, str(exc))
                return
            GLib.idle_add(self._on_ventoy_task_done, mode, drive, rc, output)

        threading.Thread(target=worker, daemon=True).start()

    def _on_ventoy_task_done(self, mode: str, drive: UsbDrive, rc: int, output: str) -> None:
        self._set_busy(False, "Ready.")
        self.refresh_drives(log_result=False)
        if mode == "list":
            if rc == 0:
                info = parse_ventoy_list_output(output)
                if info.installed:
                    msg = (
                        f"Ventoy Version: {info.version}\n"
                        f"Partition Style: {info.partition_style or 'Unknown'}\n"
                        f"Secure Boot: {'Enabled' if info.secure_boot else 'Disabled'}"
                    )
                else:
                    msg = "Ventoy is not installed on this drive."
                self._show_message(f"Ventoy Status — {drive.path}", msg)
            else:
                self._show_message("Inspect Failed", output or f"Exit code {rc}", error=True)
            return

        if rc == 0:
            self._append_log(f"Ventoy {mode} succeeded on {drive.path}.")
            self._show_message(
                "Ventoy Complete",
                f"Ventoy {mode} completed successfully on {drive.display_name}.\n"
                "You can now queue and install ISO files onto this USB drive!",
            )
            # Try mounting Ventoy data partition automatically after install
            updated_drv = self._get_selected_drive()
            if updated_drv and updated_drv.has_ventoy and updated_drv.ventoy_data_part:
                if not updated_drv.ventoy_data_part.mountpoint:
                    try:
                        mount_partition(updated_drv.ventoy_data_part.path)
                        self.refresh_drives(log_result=False)
                    except Exception:
                        pass
        else:
            self._append_log(f"Ventoy {mode} failed (exit code {rc}).")
            self._show_message(
                f"Ventoy {mode} Failed",
                output or f"Operation exited with code {rc} (or authentication was cancelled).",
                error=True,
            )

    def _on_mount_clicked(self, *_args) -> None:
        drv = self._get_selected_drive()
        if drv is None or not drv.ventoy_data_part:
            return
        try:
            mp = mount_partition(drv.ventoy_data_part.path)
            self._append_log(f"Mounted {drv.ventoy_data_part.path} at {mp}")
            self.refresh_drives(log_result=False)
        except Exception as exc:
            self._show_message("Mount Failed", str(exc), error=True)

    def _on_eject_clicked(self, *_args) -> None:
        drv = self._get_selected_drive()
        if drv is None:
            return
        self._set_busy(True, f"Safely ejecting {drv.path}...")

        def worker() -> None:
            try:
                safely_eject_drive(drv)
                GLib.idle_add(self._on_eject_done, drv, None)
            except Exception as exc:
                GLib.idle_add(self._on_eject_done, drv, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_eject_done(self, drv: UsbDrive, err: Optional[str]) -> None:
        self._set_busy(False, "Ready.")
        if err:
            self._show_message("Eject Failed", err, error=True)
        else:
            self._append_log(f"Safely ejected {drv.display_name}.")
            self.refresh_drives(log_result=False)
            self._show_message("Safe to Remove", f"{drv.display_name} has been synced and powered off.")

    # ------------------------------------------------------------------
    # ISO queue & on-USB management
    # ------------------------------------------------------------------
    def _add_iso_paths(self, paths: List[Path]) -> None:
        existing = {p.resolve() for p in self.queued_isos}
        added = 0
        rejected: List[str] = []
        for p in paths:
            if not is_valid_boot_image(p):
                rejected.append(p.name)
                continue
            rp = p.resolve()
            if rp not in existing:
                existing.add(rp)
                self.queued_isos.append(rp)
                self.queue_store.append([rp.name, format_capacity(rp.stat().st_size), str(rp)])
                added += 1
        if added:
            self._append_log(f"Added {added} boot image(s) to install queue.")
        if rejected:
            self._show_message(
                "Unsupported File(s)",
                f"Skipped unsupported file(s): {', '.join(rejected)}\n"
                f"Supported extensions: {', '.join(sorted(BOOTABLE_EXTENSIONS))}",
                error=True,
            )
        self._update_controls_for_selected_drive()

    def _on_add_isos_clicked(self, *_args) -> None:
        dlg = Gtk.FileChooserDialog(
            title="Select Bootable ISO / Image Files",
            parent=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        dlg.add_buttons(
            Gtk.STOCK_CANCEL,
            Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OPEN,
            Gtk.ResponseType.OK,
        )
        dlg.set_select_multiple(True)
        if Path(self.settings.last_iso_dir).is_dir():
            dlg.set_current_folder(self.settings.last_iso_dir)

        flt = Gtk.FileFilter()
        flt.set_name("Bootable Images (*.iso, *.img, *.wim, *.vhd, *.efi)")
        for ext in BOOTABLE_EXTENSIONS:
            flt.add_pattern(f"*{ext}")
            flt.add_pattern(f"*{ext.upper()}")
        dlg.add_filter(flt)

        all_flt = Gtk.FileFilter()
        all_flt.set_name("All files")
        all_flt.add_pattern("*")
        dlg.add_filter(all_flt)

        resp = dlg.run()
        if resp == Gtk.ResponseType.OK:
            chosen = [Path(f) for f in dlg.get_filenames()]
            if chosen:
                self.settings.last_iso_dir = str(chosen[0].parent)
                self.settings = save_settings(self.settings)
                self._add_iso_paths(chosen)
        dlg.destroy()

    def _on_iso_drag_received(
        self,
        _widget: Gtk.Widget,
        _drag_context: Gdk.DragContext,
        _x: int,
        _y: int,
        data: Gtk.SelectionData,
        _info: int,
        _time: int,
    ) -> None:
        uris = data.get_uris()
        paths: List[Path] = []
        for uri in uris:
            parsed = urllib.parse.urlparse(uri)
            if parsed.scheme == "file":
                paths.append(Path(urllib.parse.unquote(parsed.path)))
        if paths:
            self._add_iso_paths(paths)

    def _on_remove_queued_clicked(self, *_args) -> None:
        sel = self.queue_view.get_selection()
        model, paths = sel.get_selected_rows()
        to_remove = set()
        for tree_path in paths:
            it = model.get_iter(tree_path)
            to_remove.add(model.get_value(it, 2))
        if not to_remove:
            return
        self.queued_isos = [p for p in self.queued_isos if str(p) not in to_remove]
        self.queue_store.clear()
        for p in self.queued_isos:
            self.queue_store.append([p.name, format_capacity(p.stat().st_size), str(p)])
        self._update_controls_for_selected_drive()

    def _on_clear_queue_clicked(self, *_args) -> None:
        self.queued_isos.clear()
        self.queue_store.clear()
        self._update_controls_for_selected_drive()

    def _on_copy_isos_clicked(self, *_args) -> None:
        drv = self._get_selected_drive()
        if drv is None or not self.queued_isos:
            return
        ev = evaluate_drive_threshold(drv.size_bytes, self.settings, drv.display_name)
        if not ev.allowed:
            self._show_message(ev.headline, ev.message, error=True)
            return

        files = list(self.queued_isos)
        overwrite = self.overwrite_check.get_active()
        self.cancel_copy_event = threading.Event()
        self._set_busy(True, f"Installing {len(files)} ISO(s) to {drv.path}...")
        self.cancel_copy_btn.set_sensitive(True)
        self.log_expander.set_expanded(True)

        def progress_cb(idx: int, total: int, fname: str, done_b: int, total_b: int, speed_bps: float) -> None:
            frac = min(1.0, done_b / total_b) if total_b > 0 else 0.0
            speed_mb = speed_bps / (1024 * 1024)
            text = f"[{idx}/{total}] {fname} — {frac * 100:.0f}% ({speed_mb:.1f} MB/s)"
            GLib.idle_add(self._update_copy_progress, frac, text)

        def worker() -> None:
            try:
                summary = copy_isos_to_drive(
                    drive=drv,
                    iso_paths=files,
                    settings=self.settings,
                    overwrite=overwrite,
                    progress_cb=progress_cb,
                    log_cb=lambda msg: GLib.idle_add(self._append_log, msg),
                    cancel_event=self.cancel_copy_event,
                )
                GLib.idle_add(self._on_copy_done, drv, summary, None)
            except Exception as exc:
                GLib.idle_add(self._on_copy_done, drv, None, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _update_copy_progress(self, fraction: float, text: str) -> None:
        self.copy_progress.set_fraction(fraction)
        self.copy_progress.set_text(text)

    def _on_cancel_copy_clicked(self, *_args) -> None:
        if self.cancel_copy_event:
            self.cancel_copy_event.set()
            self._append_log("Cancelling ISO transfer...")

    def _on_copy_done(self, drv: UsbDrive, summary, err: Optional[str]) -> None:
        self.cancel_copy_btn.set_sensitive(False)
        self._set_busy(False, "Ready.")
        self.refresh_drives(log_result=False)

        if err:
            self.copy_progress.set_fraction(0.0)
            self.copy_progress.set_text("Failed")
            self._show_message("ISO Installation Failed", err, error=True)
            return

        if summary.cancelled:
            self.copy_progress.set_text("Cancelled")
            self._show_message("Transfer Cancelled", "ISO installation was cancelled.")
            return

        self.copy_progress.set_fraction(1.0)
        self.copy_progress.set_text(f"Done — {len(summary.copied)} installed")
        msg_parts = []
        if summary.copied:
            msg_parts.append(f"Installed ({len(summary.copied)}): {', '.join(summary.copied)}")
        if summary.skipped:
            msg_parts.append(f"Skipped existing ({len(summary.skipped)}): {', '.join(summary.skipped)}")
        if summary.errors:
            msg_parts.append(f"Errors: {'; '.join(summary.errors)}")
        self._show_message(
            "ISO Installation Complete",
            "\n".join(msg_parts) or "Completed.",
            error=bool(summary.errors),
        )

    def _refresh_installed_isos(self, auto_mount: bool = False) -> None:
        self.installed_store.clear()
        self.installed_isos = []
        drv = self._get_selected_drive()
        if drv is None or not drv.has_ventoy or not drv.ventoy_data_part:
            self.usb_space_label.set_text("Ventoy not installed on selected drive")
            self.usb_space_bar.set_fraction(0.0)
            return

        mp = drv.ventoy_data_part.mountpoint
        if not mp and auto_mount:
            try:
                mp = mount_partition(drv.ventoy_data_part.path)
            except Exception:
                mp = None

        if not mp or not Path(mp).is_dir():
            self.usb_space_label.set_text("Unmounted — click 'Mount Partition'")
            self.usb_space_bar.set_fraction(0.0)
            return

        try:
            total, used, free = get_mount_space(mp)
            self.usb_space_bar.set_fraction(used / total if total > 0 else 0.0)
            self.usb_space_label.set_text(
                f"Free: {format_capacity(free)} / {format_capacity(total)}"
            )
        except Exception:
            self.usb_space_label.set_text(f"Mounted at {mp}")

        self.installed_isos = list_installed_isos(mp)
        for iso in self.installed_isos:
            self.installed_store.append([iso.rel_path, format_capacity(iso.size_bytes), str(iso.full_path)])

    def _on_open_usb_folder_clicked(self, *_args) -> None:
        drv = self._get_selected_drive()
        if drv and drv.primary_mountpoint:
            subprocess.Popen(["xdg-open", drv.primary_mountpoint])

    def _on_delete_installed_iso_clicked(self, *_args) -> None:
        drv = self._get_selected_drive()
        if drv is None:
            return
        sel = self.installed_view.get_selection()
        model, it = sel.get_selected()
        if it is None:
            return
        rel_path = model.get_value(it, 0)
        full_path = Path(model.get_value(it, 2))
        if not self._confirm_dialog(
            f"Delete {rel_path}?",
            f"This will permanently remove {rel_path} from {drv.display_name}.",
            destructive=True,
        ):
            return
        try:
            delete_iso_from_drive(drv, full_path, self.settings)
            self._append_log(f"Deleted ISO from USB: {rel_path}")
            self._refresh_installed_isos()
        except Exception as exc:
            self._show_message("Delete Failed", str(exc), error=True)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _set_busy(self, busy: bool, status_text: str) -> None:
        self.busy = busy
        self._set_status(status_text)
        self.refresh_btn.set_sensitive(not busy)
        self._update_controls_for_selected_drive()

    def _set_status(self, text: str) -> None:
        self.status_label.set_text(text)

    def _append_log(self, line: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        end_iter = self.log_buffer.get_end_iter()
        self.log_buffer.insert(end_iter, f"[{ts}] {line}\n")


class VentoyManagerApplication(Gtk.Application):
    """GTK Application wrapper."""

    def __init__(self) -> None:
        super().__init__(application_id=APP_ID)

    def do_activate(self) -> None:
        win = self.props.active_window
        if win is None:
            win = VentoyManagerWindow(self)
        win.show_all()
        # Keep hidden warning banner hidden if not triggered
        win._update_controls_for_selected_drive()
        win.present()


def run_gui() -> int:
    app = VentoyManagerApplication()
    return app.run(None)
