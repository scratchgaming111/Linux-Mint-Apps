"""Native GTK 3 desktop interface for Mint Driver."""

from __future__ import annotations

import os
import subprocess
import threading
from typing import Callable

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from . import APP_NAME, HELPER_PATH, __version__
from .probe import SystemReport, collect_report
from .tasks import CATEGORY_LABELS, TASKS, DriverTask, recommended_task_ids, resolve_task_order

CSS = b"""
.dm-header {
    padding: 12px 16px;
}
.dm-title {
    font-size: 16pt;
    font-weight: 700;
}
.dm-subtitle {
    opacity: 0.78;
}
.dm-card {
    border: 1px solid alpha(@theme_fg_color, 0.14);
    border-radius: 10px;
    padding: 12px 14px;
    background-color: alpha(@theme_base_color, 0.7);
}
.dm-audio-banner {
    border: 1px solid rgba(76, 175, 80, 0.45);
    background-color: rgba(76, 175, 80, 0.12);
    border-radius: 10px;
    padding: 10px 14px;
}
.dm-badge {
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 8.5pt;
    font-weight: 700;
}
.dm-badge-ok {
    background-color: rgba(76, 175, 80, 0.22);
    color: #3fa65a;
}
.dm-badge-warn {
    background-color: rgba(255, 167, 38, 0.22);
    color: #d9822b;
}
.dm-badge-missing {
    background-color: rgba(239, 83, 80, 0.20);
    color: #d9534f;
}
.dm-badge-ignored {
    background-color: rgba(120, 144, 156, 0.22);
    color: #607d8b;
}
.dm-badge-opt {
    background-color: rgba(66, 165, 245, 0.18);
    color: #3b82f6;
}
.dm-mono {
    font-family: monospace;
    font-size: 9.5pt;
}
"""


def _badge_class(status: str) -> str:
    if status == "installed":
        return "dm-badge-ok"
    if status in ("outdated", "action-needed"):
        return "dm-badge-warn"
    if status == "ignored":
        return "dm-badge-ignored"
    return "dm-badge-missing"


def _make_badge(text: str, status: str) -> Gtk.Label:
    lbl = Gtk.Label(label=text)
    lbl.set_xalign(0.5)
    ctx = lbl.get_style_context()
    ctx.add_class("dm-badge")
    ctx.add_class(_badge_class(status))
    return lbl


class DriverManagerWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(application=app, title=f"{APP_NAME} v{__version__}")
        self.set_default_size(940, 680)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_name("mint-driver")

        self.report: SystemReport | None = None
        self.task_checks: dict[str, Gtk.CheckButton] = {}
        self.busy = False
        self.active_proc: subprocess.Popen[str] | None = None

        self._apply_css()
        self._build_ui()
        self.refresh_report()

    def _apply_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    def _build_ui(self) -> None:
        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.set_title(APP_NAME)
        header.set_subtitle("Intel Lunar Lake, Graphics, Firmware & Gaming Setup")

        self.btn_refresh = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        self.btn_refresh.set_tooltip_text("Refresh hardware & driver diagnostics")
        self.btn_refresh.connect("clicked", lambda *_: self.refresh_report())
        header.pack_start(self.btn_refresh)

        self.btn_apply_rec = Gtk.Button(label="Apply Recommended Setup")
        self.btn_apply_rec.get_style_context().add_class("suggested-action")
        self.btn_apply_rec.connect("clicked", self._on_apply_recommended)
        header.pack_end(self.btn_apply_rec)

        self.set_titlebar(header)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(root)

        self.notebook = Gtk.Notebook()
        self.notebook.set_margin_top(6)
        self.notebook.set_margin_start(8)
        self.notebook.set_margin_end(8)
        root.pack_start(self.notebook, True, True, 0)

        # Tab 1: Overview
        self.overview_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.overview_box.set_border_width(14)
        ov_scroll = Gtk.ScrolledWindow()
        ov_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        ov_scroll.add(self.overview_box)
        self.notebook.append_page(ov_scroll, Gtk.Label(label="Overview"))

        # Tab 2: Drivers & Gaming
        tasks_outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        tasks_outer.set_border_width(12)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_sel_rec = Gtk.Button(label="Select Recommended")
        btn_sel_rec.connect("clicked", lambda *_: self._set_selection(recommended_task_ids()))
        btn_sel_all = Gtk.Button(label="Select All")
        btn_sel_all.connect("clicked", lambda *_: self._set_selection([t.id for t in TASKS]))
        btn_sel_none = Gtk.Button(label="Clear")
        btn_sel_none.connect("clicked", lambda *_: self._set_selection([]))
        self.btn_restore_guc = Gtk.Button(label="Restore GuC Backup")
        self.btn_restore_guc.set_sensitive(False)
        self.btn_restore_guc.connect("clicked", self._on_restore_guc)
        self.btn_install_sel = Gtk.Button(label="Install Selected")
        self.btn_install_sel.get_style_context().add_class("suggested-action")
        self.btn_install_sel.connect("clicked", self._on_install_selected)

        toolbar.pack_start(btn_sel_rec, False, False, 0)
        toolbar.pack_start(btn_sel_all, False, False, 0)
        toolbar.pack_start(btn_sel_none, False, False, 0)
        toolbar.pack_end(self.btn_install_sel, False, False, 0)
        toolbar.pack_end(self.btn_restore_guc, False, False, 0)
        tasks_outer.pack_start(toolbar, False, False, 0)

        self.tasks_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        t_scroll = Gtk.ScrolledWindow()
        t_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        t_scroll.add(self.tasks_list_box)
        tasks_outer.pack_start(t_scroll, True, True, 0)
        self.notebook.append_page(tasks_outer, Gtk.Label(label="Drivers & Gaming"))

        # Tab 3: Hardware Devices
        self.hw_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.hw_box.set_border_width(12)
        self.hw_store = Gtk.ListStore(str, str, str, str)
        tv = Gtk.TreeView(model=self.hw_store)
        for idx, (title, width) in enumerate(
            [("Slot", 85), ("Class", 65), ("Device", 480), ("Driver / Status", 220)]
        ):
            renderer = Gtk.CellRendererText()
            if idx == 2:
                renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            col = Gtk.TreeViewColumn(title, renderer, text=idx)
            col.set_resizable(True)
            col.set_min_width(width)
            tv.append_column(col)
        hw_scroll = Gtk.ScrolledWindow()
        hw_scroll.add(tv)
        self.hw_box.pack_start(hw_scroll, True, True, 0)
        self.notebook.append_page(self.hw_box, Gtk.Label(label="Hardware Devices"))

        # Tab 4: Install Log
        log_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        log_box.set_border_width(12)
        log_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        log_lbl = Gtk.Label(label="Live command & installation output:")
        log_lbl.set_xalign(0.0)
        btn_copy = Gtk.Button(label="Copy Log")
        btn_copy.connect("clicked", self._on_copy_log)
        btn_clear_log = Gtk.Button(label="Clear Log")
        btn_clear_log.connect("clicked", lambda *_: self.log_buffer.set_text(""))
        log_top.pack_start(log_lbl, True, True, 0)
        log_top.pack_end(btn_clear_log, False, False, 0)
        log_top.pack_end(btn_copy, False, False, 0)
        log_box.pack_start(log_top, False, False, 0)

        self.log_buffer = Gtk.TextBuffer()
        self.log_view = Gtk.TextView(buffer=self.log_buffer)
        self.log_view.set_editable(False)
        self.log_view.set_monospace(True)
        self.log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.log_view.get_style_context().add_class("dm-mono")
        log_scroll = Gtk.ScrolledWindow()
        log_scroll.add(self.log_view)
        log_box.pack_start(log_scroll, True, True, 0)
        self.notebook.append_page(log_box, Gtk.Label(label="Install Log"))

        # Footer status bar
        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        footer.set_margin_start(12)
        footer.set_margin_end(12)
        footer.set_margin_top(6)
        footer.set_margin_bottom(8)
        self.spinner = Gtk.Spinner()
        self.status_label = Gtk.Label(label="Ready")
        self.status_label.set_xalign(0.0)
        self.status_label.set_ellipsize(Pango.EllipsizeMode.END)
        footer.pack_start(self.spinner, False, False, 0)
        footer.pack_start(self.status_label, True, True, 0)
        root.pack_start(footer, False, False, 0)

    def _set_busy(self, busy: bool, message: str) -> None:
        self.busy = busy
        self.status_label.set_text(message)
        self.btn_refresh.set_sensitive(not busy)
        self.btn_apply_rec.set_sensitive(not busy)
        self.btn_install_sel.set_sensitive(not busy)
        self.btn_restore_guc.set_sensitive(
            (not busy) and bool(self.report and self.report.guc_backup_exists)
        )
        if busy:
            self.spinner.start()
        else:
            self.spinner.stop()

    def _append_log(self, line: str) -> None:
        end = self.log_buffer.get_end_iter()
        self.log_buffer.insert(end, line + "\n")
        mark = self.log_buffer.create_mark(None, self.log_buffer.get_end_iter(), False)
        self.log_view.scroll_to_mark(mark, 0.0, True, 0.0, 1.0)

    def _clear_box(self, box: Gtk.Box) -> None:
        for child in list(box.get_children()):
            box.remove(child)

    def refresh_report(self) -> None:
        if self.busy:
            return
        self._set_busy(True, "Scanning hardware, graphics, firmware, and gaming packages...")

        def worker() -> None:
            rep = collect_report(os.environ.get("USER"))
            GLib.idle_add(self._on_report_ready, rep)

        threading.Thread(target=worker, daemon=True).start()

    def _on_report_ready(self, report: SystemReport) -> bool:
        self.report = report
        self._render_overview(report)
        self._render_tasks(report)
        self._render_hardware(report)

        needs_action = sum(
            1
            for t in TASKS
            if t.recommended
            and report.task_statuses.get(t.id)
            and report.task_statuses[t.id].status != "installed"
        )
        if needs_action == 0:
            msg = "All recommended drivers & gaming tools are installed. Audio remains untouched."
        else:
            msg = f"{needs_action} recommended item(s) need setup or update. Audio is ignored & protected."
        self._set_busy(False, msg)
        return False

    def _render_overview(self, r: SystemReport) -> None:
        self._clear_box(self.overview_box)

        # Audio guard banner
        banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        banner.get_style_context().add_class("dm-audio-banner")
        audio_icon = Gtk.Image.new_from_icon_name("security-high-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        audio_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t_lbl = Gtk.Label(xalign=0.0)
        t_lbl.set_markup("<b>Audio Driver — Ignored &amp; Protected</b>")
        aud_desc = ", ".join(f"{d.description} ({d.driver})" for d in r.audio_devices) or "All audio packages"
        s_lbl = Gtk.Label(label=f"Excluded from every install/update/removal: {aud_desc}", xalign=0.0)
        s_lbl.set_line_wrap(True)
        audio_text.pack_start(t_lbl, False, False, 0)
        audio_text.pack_start(s_lbl, False, False, 0)
        banner.pack_start(audio_icon, False, False, 0)
        banner.pack_start(audio_text, True, True, 0)
        banner.pack_end(_make_badge("LOCKED", "ignored"), False, False, 0)
        self.overview_box.pack_start(banner, False, False, 0)

        # System summary card
        sys_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sys_card.get_style_context().add_class("dm-card")
        hdr = Gtk.Label(xalign=0.0)
        hdr.set_markup("<b>System &amp; Hardware Profile</b>")
        sys_card.pack_start(hdr, False, False, 2)

        grid = Gtk.Grid(column_spacing=18, row_spacing=5)
        rows = [
            ("Device", f"{r.vendor} {r.product}".strip() or "Linux PC"),
            ("OS / Base", f"{r.os_name} (Ubuntu {r.ubuntu_codename or 'unknown'})"),
            ("Kernel", r.kernel),
            ("CPU", r.cpu),
            ("GPU (OpenGL)", f"{r.gpu_renderer}  •  Mesa {r.mesa_version}"),
            ("GPU (Vulkan)", f"{r.vulkan_gpu}  •  API {r.vulkan_api}"),
            ("NPU", f"Present (driver: {r.npu_driver})" if r.npu_present else "Not detected"),
            ("Wi-Fi", f"{r.wifi_desc or 'N/A'} ({r.wifi_driver or 'n/a'})"),
            ("Multiarch (i386)", "Enabled" if r.i386_enabled else "Not enabled"),
            ("vm.max_map_count", str(r.vm_max_map_count)),
        ]
        for row_i, (k, v) in enumerate(rows):
            kl = Gtk.Label(label=k, xalign=0.0)
            kl.get_style_context().add_class("dm-subtitle")
            vl = Gtk.Label(label=v, xalign=0.0)
            vl.set_selectable(True)
            vl.set_line_wrap(True)
            grid.attach(kl, 0, row_i, 1, 1)
            grid.attach(vl, 1, row_i, 1, 1)
        sys_card.pack_start(grid, False, False, 0)
        self.overview_box.pack_start(sys_card, False, False, 0)

        # Key health checks grid
        health_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        health_card.get_style_context().add_class("dm-card")
        h_hdr = Gtk.Label(xalign=0.0)
        h_hdr.set_markup("<b>Detected Driver &amp; Gaming Checks</b>")
        health_card.pack_start(h_hdr, False, False, 0)

        checks = [
            (
                "VA-API Hardware Video Decode/Encode",
                r.vaapi_detail,
                "installed" if r.vaapi_ok else "outdated",
                "OK" if r.vaapi_ok else "NEEDS FIX",
            ),
            (
                "LIBVA_DRIVER_NAME=iHD Environment",
                "Configured for Intel xe driver" if r.vaapi_env_set else "Not set (defaults to missing xe_drv_video.so)",
                "installed" if r.vaapi_env_set else "action-needed",
                "OK" if r.vaapi_env_set else "MISSING",
            ),
            (
                "Intel Lunar Lake GuC Firmware",
                f"Loaded {r.guc_loaded}"
                + (f" (kernel recommends {r.guc_recommended})" if r.guc_recommended else ""),
                "outdated" if r.guc_recommended else ("installed" if r.guc_loaded != "Unknown" else "action-needed"),
                "UPDATE" if r.guc_recommended else "OK",
            ),
            (
                "GPU / NPU Group Permissions",
                f"render={'yes' if r.user_in_render else 'no'}, video={'yes' if r.user_in_video else 'no'} for {r.user_name}",
                "installed" if (r.user_in_render and r.user_in_video) else "action-needed",
                "OK" if (r.user_in_render and r.user_in_video) else "ADD GROUP",
            ),
        ]
        for title, detail, status, badge_txt in checks:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            tl = Gtk.Label(xalign=0.0)
            tl.set_markup(f"<b>{GLib.markup_escape_text(title)}</b>")
            dl = Gtk.Label(label=detail, xalign=0.0)
            dl.get_style_context().add_class("dm-subtitle")
            dl.set_line_wrap(True)
            col.pack_start(tl, False, False, 0)
            col.pack_start(dl, False, False, 0)
            row.pack_start(col, True, True, 0)
            row.pack_end(_make_badge(badge_txt, status), False, False, 0)
            health_card.pack_start(row, False, False, 2)

        self.overview_box.pack_start(health_card, False, False, 0)
        self.overview_box.show_all()

    def _render_tasks(self, r: SystemReport) -> None:
        self._clear_box(self.tasks_list_box)
        self.task_checks.clear()

        grouped: dict[str, list[DriverTask]] = {}
        for task in TASKS:
            grouped.setdefault(task.category, []).append(task)

        for cat_key in ("graphics", "compute", "firmware", "gaming", "system"):
            items = grouped.get(cat_key, [])
            if not items:
                continue
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.get_style_context().add_class("dm-card")
            cat_lbl = Gtk.Label(xalign=0.0)
            cat_lbl.set_markup(f"<b>{GLib.markup_escape_text(CATEGORY_LABELS[cat_key])}</b>")
            card.pack_start(cat_lbl, False, False, 2)

            for task in items:
                st = r.task_statuses.get(task.id)
                status = st.status if st else "missing"
                detail = st.detail if st else ""

                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                chk = Gtk.CheckButton()
                # Pre-check recommended tasks that are not already installed
                chk.set_active(task.recommended and status != "installed")
                self.task_checks[task.id] = chk

                text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                title_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                tl = Gtk.Label(xalign=0.0)
                tl.set_markup(f"<b>{GLib.markup_escape_text(task.title)}</b>")
                title_row.pack_start(tl, False, False, 0)
                if not task.recommended:
                    opt_b = Gtk.Label(label="OPTIONAL")
                    opt_b.get_style_context().add_class("dm-badge")
                    opt_b.get_style_context().add_class("dm-badge-opt")
                    title_row.pack_start(opt_b, False, False, 0)
                if task.requires_reboot:
                    rb = Gtk.Label(label="REBOOT/RELOGIN")
                    rb.get_style_context().add_class("dm-badge")
                    rb.get_style_context().add_class("dm-badge-ignored")
                    title_row.pack_start(rb, False, False, 0)

                desc_l = Gtk.Label(label=task.description, xalign=0.0)
                desc_l.set_line_wrap(True)
                desc_l.get_style_context().add_class("dm-subtitle")

                st_l = Gtk.Label(
                    label=f"Status: {detail}" + (f"  •  {task.notes}" if task.notes else ""),
                    xalign=0.0,
                )
                st_l.set_line_wrap(True)

                text_box.pack_start(title_row, False, False, 0)
                text_box.pack_start(desc_l, False, False, 0)
                text_box.pack_start(st_l, False, False, 0)

                row.pack_start(chk, False, False, 0)
                row.pack_start(text_box, True, True, 0)
                row.pack_end(_make_badge(status.replace("-", " ").upper(), status), False, False, 0)
                card.pack_start(row, False, False, 2)

            self.tasks_list_box.pack_start(card, False, False, 0)

        self.tasks_list_box.show_all()

    def _render_hardware(self, r: SystemReport) -> None:
        self.hw_store.clear()
        for dev in r.audio_devices:
            self.hw_store.append([dev.slot, dev.pci_class, dev.description, f"IGNORED ({dev.driver})"])
        for dev in r.pci_devices:
            self.hw_store.append([dev.slot, dev.pci_class, dev.description, dev.driver])

    def _set_selection(self, ids: list[str]) -> None:
        wanted = set(ids)
        for tid, chk in self.task_checks.items():
            chk.set_active(tid in wanted)

    def _selected_ids(self) -> list[str]:
        return [tid for tid, chk in self.task_checks.items() if chk.get_active()]

    def _on_apply_recommended(self, *_: object) -> None:
        if not self.report:
            return
        ids = [
            tid
            for tid in recommended_task_ids()
            if self.report.task_statuses.get(tid) and self.report.task_statuses[tid].status != "installed"
        ]
        if not ids:
            self._show_info("Everything up to date", "All recommended drivers and gaming tools are already installed.")
            return
        self._confirm_and_run(ids)

    def _on_install_selected(self, *_: object) -> None:
        ids = self._selected_ids()
        if not ids:
            self._show_info("Nothing selected", "Check one or more driver/gaming tasks to install.")
            return
        self._confirm_and_run(ids)

    def _confirm_and_run(self, task_ids: list[str]) -> None:
        ordered = resolve_task_order(task_ids)
        summary = "\n".join(f"• {t.title}" for t in ordered)
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            text=f"Install {len(ordered)} selected task(s)?",
        )
        dlg.format_secondary_text(
            f"{summary}\n\n"
            "Audio drivers and packages are strictly ignored and will not be modified."
        )
        resp = dlg.run()
        dlg.destroy()
        if resp != Gtk.ResponseType.OK:
            return

        user = os.environ.get("USER") or ""
        cmd = ["pkexec", HELPER_PATH, "run", "--tasks", ",".join(t.id for t in ordered), "--user", user]
        self._run_privileged(cmd, f"Applying {len(ordered)} task(s)...")

    def _on_restore_guc(self, *_: object) -> None:
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            text="Restore backed-up Intel Lunar Lake GuC firmware?",
        )
        dlg.format_secondary_text("This restores the original firmware backup and rebuilds initramfs.")
        resp = dlg.run()
        dlg.destroy()
        if resp != Gtk.ResponseType.OK:
            return
        self._run_privileged(["pkexec", HELPER_PATH, "restore-guc"], "Restoring GuC firmware backup...")

    def _run_privileged(self, cmd: list[str], status_msg: str) -> None:
        if self.busy:
            return
        self.notebook.set_current_page(3)  # Switch to Install Log tab
        self._append_log(f"=== Starting: {' '.join(cmd)} ===")
        self._set_busy(True, status_msg)

        def worker() -> None:
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                self.active_proc = proc
                assert proc.stdout is not None
                for line in proc.stdout:
                    GLib.idle_add(self._append_log, line.rstrip("\n"))
                rc = proc.wait()
            except OSError as exc:
                GLib.idle_add(self._append_log, f"[ERROR] Failed to launch helper: {exc}")
                rc = 1
            finally:
                self.active_proc = None
            GLib.idle_add(self._on_helper_finished, rc)

        threading.Thread(target=worker, daemon=True).start()

    def _on_helper_finished(self, rc: int) -> bool:
        if rc == 0:
            self._append_log("=== Completed successfully! Refreshing diagnostics... ===\n")
            self._set_busy(False, "Installation completed. Refreshing status...")
            self.refresh_report()
        else:
            self._append_log(f"=== Exited with code {rc} ===\n")
            self._set_busy(False, f"Operation finished with error (code {rc}). Check Install Log.")
        return False

    def _on_copy_log(self, *_: object) -> None:
        start, end = self.log_buffer.get_bounds()
        text = self.log_buffer.get_text(start, end, False)
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        cb.set_text(text, -1)
        self.status_label.set_text("Copied install log to clipboard.")

    def _show_info(self, title: str, message: str) -> None:
        dlg = Gtk.MessageDialog(
            transient_for=self,
            flags=0,
            message_type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.OK,
            text=title,
        )
        dlg.format_secondary_text(message)
        dlg.run()
        dlg.destroy()


class DriverManagerApp(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(application_id="org.linuxmint.mintdriver")

    def do_activate(self) -> None:
        win = self.props.active_window
        if not win:
            win = DriverManagerWindow(self)
        win.show_all()
        win.present()


def run_gui() -> int:
    app = DriverManagerApp()
    return app.run(None)
