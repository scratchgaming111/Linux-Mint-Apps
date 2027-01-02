"""Main GTK3 window for RAM Guard."""

from __future__ import annotations

import threading
from typing import List, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from .. import APP_NAME, __version__
from ..metrics import (
    HistoryBuffer,
    MemorySnapshot,
    ProcessEntry,
    format_kb,
    group_processes,
    list_processes,
    read_memory_snapshot,
    read_ttm_pool_pages,
    system_summary,
)
from ..prompts import (
    BUILTIN_PROMPTS,
    PromptTemplate,
    build_prompt,
    launch_prompt_in_ai_terminal,
    load_custom_prompts,
    save_custom_prompt,
)
from ..reducer import ActionResult, run_privileged_action, terminate_pids
from .charts import HistoryLineChart, MemoryBarChart

APP_CSS = b"""
window, .rg-bg {
    background-color: #11151d;
    color: #e6ebf2;
}
.rg-header {
    background-color: #161b26;
    border-bottom: 1px solid rgba(255, 255, 255, 0.08);
    padding: 10px 16px;
}
.rg-title {
    font-size: 16px;
    font-weight: 700;
    color: #f3f6fb;
}
.rg-subtitle {
    font-size: 11px;
    color: #93a0b4;
}
.rg-card {
    background-color: #181e2a;
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 10px;
    padding: 12px 14px;
}
.rg-metric-label {
    font-size: 11px;
    color: #8f9db3;
    font-weight: 600;
}
.rg-metric-value {
    font-size: 19px;
    font-weight: 700;
    color: #f3f6fb;
}
.rg-metric-sub {
    font-size: 11px;
    color: #7c8aa0;
}
.rg-section-title {
    font-size: 13px;
    font-weight: 700;
    color: #d7e0ec;
}
.rg-btn-primary {
    background-image: none;
    background-color: #2563eb;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}
.rg-btn-primary:hover {
    background-color: #3b82f6;
}
.rg-btn-warn {
    background-image: none;
    background-color: #b45309;
    color: #fff7ed;
    border: none;
    border-radius: 8px;
    padding: 7px 12px;
    font-weight: 600;
}
.rg-btn-warn:hover {
    background-color: #d97706;
}
.rg-btn-danger {
    background-image: none;
    background-color: #b91c1c;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 6px 12px;
    font-weight: 600;
}
.rg-btn-danger:hover {
    background-color: #dc2626;
}
.rg-btn-soft {
    background-image: none;
    background-color: #232b3b;
    color: #e2e8f0;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 8px;
    padding: 7px 12px;
    font-weight: 600;
}
.rg-btn-soft:hover {
    background-color: #2d374c;
}
.rg-prompt-btn {
    background-image: none;
    background-color: #1f2a3d;
    color: #e6f0ff;
    border: 1px solid rgba(96, 165, 250, 0.30);
    border-radius: 8px;
    padding: 8px 12px;
    font-weight: 600;
}
.rg-prompt-btn:hover {
    background-color: #283854;
    border-color: rgba(96, 165, 250, 0.65);
}
.rg-status-bar {
    background-color: #151a24;
    border-top: 1px solid rgba(255, 255, 255, 0.07);
    padding: 6px 14px;
    font-size: 12px;
    color: #b8c4d6;
}
.rg-textview, .rg-textview text {
    background-color: #0f131b;
    color: #dce5f2;
    font-family: monospace;
    font-size: 11px;
}
notebook > header {
    background-color: #141923;
    border-bottom: 1px solid rgba(255, 255, 255, 0.07);
}
notebook > header tab {
    padding: 7px 16px;
    color: #93a0b4;
}
notebook > header tab:checked {
    color: #60a5fa;
    border-bottom: 2px solid #3b82f6;
}
treeview {
    background-color: #141923;
    color: #e2e8f0;
}
treeview:selected {
    background-color: #2563eb;
    color: #ffffff;
}
entry {
    background-color: #0f131b;
    color: #e6ebf2;
    border: 1px solid rgba(255, 255, 255, 0.14);
    border-radius: 6px;
}
"""


def _apply_css() -> None:
    provider = Gtk.CssProvider()
    provider.load_from_data(APP_CSS)
    screen = Gdk.Screen.get_default()
    if screen is not None:
        Gtk.StyleContext.add_provider_for_screen(
            screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )


def _card(title: str) -> tuple[Gtk.Box, Gtk.Label, Gtk.Label]:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    box.get_style_context().add_class("rg-card")
    box.set_hexpand(True)

    lbl_title = Gtk.Label(label=title, xalign=0)
    lbl_title.get_style_context().add_class("rg-metric-label")
    lbl_val = Gtk.Label(label="--", xalign=0)
    lbl_val.get_style_context().add_class("rg-metric-value")
    lbl_sub = Gtk.Label(label="", xalign=0)
    lbl_sub.get_style_context().add_class("rg-metric-sub")

    box.pack_start(lbl_title, False, False, 0)
    box.pack_start(lbl_val, False, False, 0)
    box.pack_start(lbl_sub, False, False, 0)
    return box, lbl_val, lbl_sub


class RamGuardWindow(Gtk.ApplicationWindow):
    def __init__(self, application: Optional[Gtk.Application] = None) -> None:
        super().__init__(application=application, title=APP_NAME)
        _apply_css()
        self.set_default_size(980, 680)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_name("ram-guard")
        self.get_style_context().add_class("rg-bg")

        self.history = HistoryBuffer(maxlen=60)
        self.paused = False
        self.group_mode = True
        self._busy = False
        self._current_procs: List[ProcessEntry] = []
        self._last_snap = MemorySnapshot()
        self._clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        self._custom_box: Optional[Gtk.FlowBox] = None

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(root)

        root.pack_start(self._build_header(), False, False, 0)

        # Initialize status bar widgets before building tabs that may call _set_status()
        status_wrap = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        status_wrap.get_style_context().add_class("rg-status-bar")
        self.lbl_status = Gtk.Label(label="Ready.", xalign=0)
        self.lbl_status.set_ellipsize(Pango.EllipsizeMode.END)
        self.spinner = Gtk.Spinner()
        status_wrap.pack_start(self.spinner, False, False, 0)
        status_wrap.pack_start(self.lbl_status, True, True, 0)

        self.notebook = Gtk.Notebook()
        self.notebook.set_vexpand(True)
        root.pack_start(self.notebook, True, True, 0)

        self.notebook.append_page(self._build_dashboard_tab(), Gtk.Label(label="Dashboard"))
        self.notebook.append_page(self._build_processes_tab(), Gtk.Label(label="Processes"))
        self.notebook.append_page(self._build_prompts_tab(), Gtk.Label(label="AI Prompts"))

        root.pack_start(status_wrap, False, False, 0)

        self.refresh_all()
        self._timer_id = GLib.timeout_add_seconds(2, self._on_tick)

    def _build_header(self) -> Gtk.Widget:
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        bar.get_style_context().add_class("rg-header")

        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        t = Gtk.Label(label=f"{APP_NAME}", xalign=0)
        t.get_style_context().add_class("rg-title")
        info = system_summary()
        sub = Gtk.Label(
            label=f"v{__version__} · Linux {info['kernel']} · GPU: {info['gpu_driver']} · swappiness={info['swappiness']}",
            xalign=0,
        )
        sub.get_style_context().add_class("rg-subtitle")
        title_box.pack_start(t, False, False, 0)
        title_box.pack_start(sub, False, False, 0)
        bar.pack_start(title_box, True, True, 0)

        self.btn_pause = Gtk.ToggleButton(label="Pause")
        self.btn_pause.get_style_context().add_class("rg-btn-soft")
        self.btn_pause.connect("toggled", self._on_pause_toggled)
        bar.pack_start(self.btn_pause, False, False, 0)

        btn_refresh = Gtk.Button(label="Refresh")
        btn_refresh.get_style_context().add_class("rg-btn-soft")
        btn_refresh.connect("clicked", lambda *_: self.refresh_all())
        bar.pack_start(btn_refresh, False, False, 0)

        return bar

    def _build_dashboard_tab(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(14)
        box.set_margin_bottom(14)
        box.set_margin_start(16)
        box.set_margin_end(16)
        scroll.add(box)

        # Metric cards row
        cards = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        c_used, self.val_used, self.sub_used = _card("USED RAM")
        c_avail, self.val_avail, self.sub_avail = _card("AVAILABLE RAM")
        c_gpu, self.val_gpu, self.sub_gpu = _card("GPU / TTM POOL")
        c_swap, self.val_swap, self.sub_swap = _card("SWAP")
        for c in (c_used, c_avail, c_gpu, c_swap):
            cards.pack_start(c, True, True, 0)
        box.pack_start(cards, False, False, 0)

        # Breakdown bar card
        bar_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        bar_card.get_style_context().add_class("rg-card")
        bar_lbl = Gtk.Label(label="Memory Breakdown", xalign=0)
        bar_lbl.get_style_context().add_class("rg-section-title")
        self.mem_bar = MemoryBarChart()
        bar_card.pack_start(bar_lbl, False, False, 0)
        bar_card.pack_start(self.mem_bar, False, False, 0)
        box.pack_start(bar_card, False, False, 0)

        # Safe RAM Reducers card
        red_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        red_card.get_style_context().add_class("rg-card")
        red_lbl = Gtk.Label(label="Safe RAM Reducers", xalign=0)
        red_lbl.get_style_context().add_class("rg-section-title")
        red_hint = Gtk.Label(
            label="Uses pkexec/sudo allow-listed helper to free idle kernel & GPU buffers safely.",
            xalign=0,
        )
        red_hint.get_style_context().add_class("rg-metric-sub")

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_boost = Gtk.Button(label="Full Safe Boost")
        b_boost.get_style_context().add_class("rg-btn-primary")
        b_boost.connect("clicked", lambda *_: self._run_reducer("full-boost"))

        b_ttm = Gtk.Button(label="Drain GPU Pool (TTM)")
        b_ttm.get_style_context().add_class("rg-btn-warn")
        b_ttm.connect("clicked", lambda *_: self._run_reducer("drain-ttm"))

        b_cache = Gtk.Button(label="Drop Page Caches")
        b_cache.get_style_context().add_class("rg-btn-soft")
        b_cache.connect("clicked", lambda *_: self._run_reducer("drop-caches"))

        b_compact = Gtk.Button(label="Compact Memory")
        b_compact.get_style_context().add_class("rg-btn-soft")
        b_compact.connect("clicked", lambda *_: self._run_reducer("compact-memory"))

        for b in (b_boost, b_ttm, b_cache, b_compact):
            b.set_hexpand(True)
            btn_row.pack_start(b, True, True, 0)

        red_card.pack_start(red_lbl, False, False, 0)
        red_card.pack_start(red_hint, False, False, 0)
        red_card.pack_start(btn_row, False, False, 0)
        box.pack_start(red_card, False, False, 0)

        # Quick AI Prompt Buttons card
        ai_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        ai_card.get_style_context().add_class("rg-card")
        ai_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        ai_lbl = Gtk.Label(label="Quick AI Prompt Buttons (copies live RAM snapshot)", xalign=0)
        ai_lbl.get_style_context().add_class("rg-section-title")
        ai_more = Gtk.Button(label="Open Prompt Studio →")
        ai_more.get_style_context().add_class("rg-btn-soft")
        ai_more.connect("clicked", lambda *_: self.notebook.set_current_page(2))
        ai_hdr.pack_start(ai_lbl, True, True, 0)
        ai_hdr.pack_start(ai_more, False, False, 0)

        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_max_children_per_line(3)
        flow.set_min_children_per_line(2)
        flow.set_column_spacing(8)
        flow.set_row_spacing(8)
        flow.set_homogeneous(True)
        for tpl in BUILTIN_PROMPTS:
            btn = Gtk.Button(label=f"{tpl.title}  —  {tpl.subtitle}")
            btn.get_style_context().add_class("rg-prompt-btn")
            btn.connect("clicked", lambda _w, k=tpl.key: self._quick_copy_prompt(k))
            flow.add(btn)

        ai_card.pack_start(ai_hdr, False, False, 0)
        ai_card.pack_start(flow, False, False, 0)
        box.pack_start(ai_card, False, False, 0)

        # History chart card
        hist_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        hist_card.get_style_context().add_class("rg-card")
        hist_lbl = Gtk.Label(label="Live History (last 2 minutes)", xalign=0)
        hist_lbl.get_style_context().add_class("rg-section-title")
        self.hist_chart = HistoryLineChart(self.history)
        hist_card.pack_start(hist_lbl, False, False, 0)
        hist_card.pack_start(self.hist_chart, False, False, 0)
        box.pack_start(hist_card, False, False, 0)

        return scroll

    def _build_processes_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(14)
        box.set_margin_end(14)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Filter by app, PID, or user...")
        self.search_entry.connect("search-changed", lambda *_: self._render_process_table())
        controls.pack_start(self.search_entry, True, True, 0)

        self.chk_group = Gtk.CheckButton(label="Group by app")
        self.chk_group.set_active(True)
        self.chk_group.connect("toggled", self._on_group_toggled)
        controls.pack_start(self.chk_group, False, False, 0)

        btn_quit = Gtk.Button(label="Quit (SIGTERM)")
        btn_quit.get_style_context().add_class("rg-btn-warn")
        btn_quit.connect("clicked", lambda *_: self._on_kill_selected(force=False))
        controls.pack_start(btn_quit, False, False, 0)

        btn_kill = Gtk.Button(label="Force Kill (SIGKILL)")
        btn_kill.get_style_context().add_class("rg-btn-danger")
        btn_kill.connect("clicked", lambda *_: self._on_kill_selected(force=True))
        controls.pack_start(btn_kill, False, False, 0)

        box.pack_start(controls, False, False, 0)

        # Columns: index, name, pid_text, count, rss_kb, rss_text, pct_text, user
        self.proc_store = Gtk.ListStore(int, str, str, int, int, str, str, str)
        self.proc_view = Gtk.TreeView(model=self.proc_store)
        self.proc_view.set_headers_visible(True)
        self.proc_view.set_vexpand(True)

        cols = [
            ("App / Process", 1, True, 220),
            ("PID", 2, False, 80),
            ("Procs", 3, False, 60),
            ("RAM", 5, False, 100),
            ("% Total", 6, False, 75),
            ("User", 7, False, 90),
        ]
        for title, col_idx, expand, min_w in cols:
            renderer = Gtk.CellRendererText()
            if col_idx == 1:
                renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
            column = Gtk.TreeViewColumn(title, renderer, text=col_idx)
            column.set_resizable(True)
            column.set_expand(expand)
            column.set_min_width(min_w)
            self.proc_view.append_column(column)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.proc_view)
        box.pack_start(scroll, True, True, 0)

        return box

    def _build_prompts_tab(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(14)
        box.set_margin_end(14)

        hdr = Gtk.Label(
            label="Click any AI prompt button below to generate a live prompt with your current RAM, GPU pool, swap, and top processes:",
            xalign=0,
        )
        hdr.set_line_wrap(True)
        hdr.get_style_context().add_class("rg-metric-sub")
        box.pack_start(hdr, False, False, 0)

        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_max_children_per_line(3)
        flow.set_min_children_per_line(2)
        flow.set_column_spacing(8)
        flow.set_row_spacing(8)
        flow.set_homogeneous(True)
        for tpl in BUILTIN_PROMPTS:
            btn = Gtk.Button(label=f"{tpl.title} — {tpl.subtitle}")
            btn.get_style_context().add_class("rg-prompt-btn")
            btn.connect("clicked", lambda _w, k=tpl.key: self._load_prompt_into_editor(k))
            flow.add(btn)
        box.pack_start(flow, False, False, 0)

        # Saved custom prompts row
        custom_hdr = Gtk.Label(label="Saved Custom Prompts", xalign=0)
        custom_hdr.get_style_context().add_class("rg-metric-label")
        box.pack_start(custom_hdr, False, False, 0)
        self._custom_box = Gtk.FlowBox()
        self._custom_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self._custom_box.set_max_children_per_line(4)
        self._custom_box.set_column_spacing(8)
        self._custom_box.set_row_spacing(6)
        box.pack_start(self._custom_box, False, False, 0)
        self._reload_custom_buttons()

        # Custom instruction input + save
        custom_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.custom_entry = Gtk.Entry()
        self.custom_entry.set_placeholder_text("Or type a custom AI question to pair with your live RAM snapshot...")
        custom_row.pack_start(self.custom_entry, True, True, 0)

        btn_gen = Gtk.Button(label="Build Custom Prompt")
        btn_gen.get_style_context().add_class("rg-btn-soft")
        btn_gen.connect("clicked", self._on_build_custom_prompt)
        custom_row.pack_start(btn_gen, False, False, 0)

        btn_save = Gtk.Button(label="Save")
        btn_save.get_style_context().add_class("rg-btn-soft")
        btn_save.connect("clicked", self._on_save_custom_prompt)
        custom_row.pack_start(btn_save, False, False, 0)
        box.pack_start(custom_row, False, False, 0)

        # Preview text view
        self.prompt_view = Gtk.TextView()
        self.prompt_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.prompt_view.get_style_context().add_class("rg-textview")
        self.prompt_buffer = self.prompt_view.get_buffer()

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.prompt_view)
        box.pack_start(scroll, True, True, 0)

        # Action bar
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_copy = Gtk.Button(label="Copy Prompt to Clipboard")
        btn_copy.get_style_context().add_class("rg-btn-primary")
        btn_copy.connect("clicked", self._on_copy_editor_prompt)
        actions.pack_start(btn_copy, False, False, 0)

        btn_send = Gtk.Button(label="Open in AI Terminal (agy)")
        btn_send.get_style_context().add_class("rg-btn-warn")
        btn_send.connect("clicked", self._on_send_editor_prompt)
        actions.pack_start(btn_send, False, False, 0)

        btn_refresh_prompt = Gtk.Button(label="Refresh Snapshot")
        btn_refresh_prompt.get_style_context().add_class("rg-btn-soft")
        btn_refresh_prompt.connect("clicked", lambda *_: self._load_prompt_into_editor("analyze"))
        actions.pack_start(btn_refresh_prompt, False, False, 0)
        box.pack_start(actions, False, False, 0)

        self._load_prompt_into_editor("analyze")
        return box

    def _reload_custom_buttons(self) -> None:
        if self._custom_box is None:
            return
        for child in self._custom_box.get_children():
            self._custom_box.remove(child)
        custom = load_custom_prompts()
        if not custom:
            lbl = Gtk.Label(label="None saved yet — enter a custom question below and click Save.", xalign=0)
            lbl.get_style_context().add_class("rg-metric-sub")
            self._custom_box.add(lbl)
        else:
            for tpl in custom:
                btn = Gtk.Button(label=tpl.title)
                btn.get_style_context().add_class("rg-btn-soft")
                btn.connect("clicked", lambda _w, ins=tpl.instruction: self._set_editor_text(build_prompt("custom", ins)))
                self._custom_box.add(btn)
        self._custom_box.show_all()

    def _set_status(self, message: str) -> None:
        self.lbl_status.set_text(message)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        if busy:
            self.spinner.start()
        else:
            self.spinner.stop()

    def _on_pause_toggled(self, btn: Gtk.ToggleButton) -> None:
        self.paused = btn.get_active()
        btn.set_label("Resume" if self.paused else "Pause")
        self._set_status("Live updates paused." if self.paused else "Live updates resumed.")

    def _on_group_toggled(self, btn: Gtk.CheckButton) -> None:
        self.group_mode = btn.get_active()
        self._render_process_table()

    def _on_tick(self) -> bool:
        if not self.paused and not self._busy:
            self.refresh_all()
        return True

    def refresh_all(self) -> None:
        snap = read_memory_snapshot()
        self._last_snap = snap
        self.history.push(snap)

        self.val_used.set_text(format_kb(snap.used_kb))
        self.sub_used.set_text(f"{snap.used_pct:.1f}% of {format_kb(snap.total_kb)}")

        self.val_avail.set_text(format_kb(snap.available_kb))
        self.sub_avail.set_text(f"Free: {format_kb(snap.free_kb)} · Cache: {format_kb(snap.cache_total_kb)}")

        ttm = read_ttm_pool_pages()
        if ttm is not None:
            self.val_gpu.set_text(format_kb(ttm[0] * 4))
            self.sub_gpu.set_text(f"TTM pool: {ttm[0]:,} / {ttm[1]:,} pages")
        else:
            self.val_gpu.set_text(format_kb(snap.gpu_reclaim_kb))
            self.sub_gpu.set_text(f"Active: {format_kb(snap.gpu_active_kb)} (reclaimable pool)")

        if snap.swap_total_kb > 0:
            self.val_swap.set_text(format_kb(snap.swap_used_kb))
            self.sub_swap.set_text(f"{snap.swap_pct:.0f}% of {format_kb(snap.swap_total_kb)}")
        else:
            self.val_swap.set_text("0 B")
            self.sub_swap.set_text("No swap / zram configured")

        self.mem_bar.update(snap)
        self.hist_chart.queue_draw()
        self._render_process_table()

    def _render_process_table(self) -> None:
        raw = list_processes(total_kb=self._last_snap.total_kb, limit=180)
        rows = group_processes(raw, total_kb=self._last_snap.total_kb) if self.group_mode else raw
        query = self.search_entry.get_text().strip().lower()
        if query:
            rows = [
                r
                for r in rows
                if query in r.name.lower()
                or query in r.user.lower()
                or query in str(r.pid)
                or query in r.cmdline.lower()
            ]
        self._current_procs = rows[:100]

        sel = self.proc_view.get_selection()
        selected_name: Optional[str] = None
        model, it = sel.get_selected()
        if it is not None:
            selected_name = model.get_value(it, 1)

        self.proc_store.clear()
        for idx, r in enumerate(self._current_procs):
            pid_text = str(r.pid) if r.count == 1 else f"{r.count} PIDs"
            new_it = self.proc_store.append(
                [
                    idx,
                    r.name,
                    pid_text,
                    r.count,
                    r.rss_kb,
                    format_kb(r.rss_kb),
                    f"{r.mem_pct:.1f}%",
                    r.user,
                ]
            )
            if selected_name and r.name == selected_name:
                sel.select_iter(new_it)

    def _run_reducer(self, action: str) -> None:
        if self._busy:
            return
        self._set_busy(True)
        self._set_status(f"Running {action}...")

        def worker() -> None:
            result = run_privileged_action(action)
            GLib.idle_add(self._on_reducer_done, result)

        threading.Thread(target=worker, daemon=True).start()

    def _on_reducer_done(self, result: ActionResult) -> bool:
        self._set_busy(False)
        self._set_status(result.summary)
        self.refresh_all()
        return False

    def _on_kill_selected(self, force: bool) -> None:
        sel = self.proc_view.get_selection()
        model, it = sel.get_selected()
        if it is None:
            self._set_status("Select a process row first.")
            return
        idx = model.get_value(it, 0)
        if idx < 0 or idx >= len(self._current_procs):
            return
        entry = self._current_procs[idx]

        if entry.protected or entry.user == "root":
            dlg = Gtk.MessageDialog(
                transient_for=self,
                flags=Gtk.DialogFlags.MODAL,
                message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.YES_NO,
                text=f"Signal '{entry.name}'?",
            )
            dlg.format_secondary_text(
                "This appears to be a system or critical desktop process. Stopping it may interrupt your session."
            )
            resp = dlg.run()
            dlg.destroy()
            if resp != Gtk.ResponseType.YES:
                return

        result = terminate_pids(entry.pids, force=force)
        self._set_status(result.summary)
        GLib.timeout_add(400, lambda: (self.refresh_all(), False)[1])

    def _set_editor_text(self, text: str) -> None:
        self.prompt_buffer.set_text(text)

    def _get_editor_text(self) -> str:
        start, end = self.prompt_buffer.get_bounds()
        return self.prompt_buffer.get_text(start, end, True).strip()

    def _load_prompt_into_editor(self, key: str) -> None:
        prompt = build_prompt(key)
        self._set_editor_text(prompt)
        self._set_status(f"Generated live '{key}' AI prompt ({len(prompt):,} chars).")

    def _quick_copy_prompt(self, key: str) -> None:
        prompt = build_prompt(key)
        self._set_editor_text(prompt)
        self._clipboard.set_text(prompt, -1)
        self._clipboard.store()
        self._set_status(f"Copied live '{key}' AI prompt to clipboard — ready to paste into your AI!")

    def _on_build_custom_prompt(self, _btn: Gtk.Button) -> None:
        q = self.custom_entry.get_text().strip()
        if not q:
            self._set_status("Type a custom question first.")
            return
        self._set_editor_text(build_prompt("custom", q))
        self._set_status("Built custom AI prompt with live RAM snapshot.")

    def _on_save_custom_prompt(self, _btn: Gtk.Button) -> None:
        q = self.custom_entry.get_text().strip()
        if not q:
            self._set_status("Type a custom question first to save it.")
            return
        title = q[:28] + ("…" if len(q) > 28 else "")
        save_custom_prompt(title, q)
        self._reload_custom_buttons()
        self._set_status(f"Saved custom prompt '{title}'.")

    def _on_copy_editor_prompt(self, _btn: Gtk.Button) -> None:
        text = self._get_editor_text()
        if not text:
            self._set_status("Prompt editor is empty.")
            return
        self._clipboard.set_text(text, -1)
        self._clipboard.store()
        self._set_status("Copied AI prompt to clipboard!")

    def _on_send_editor_prompt(self, _btn: Gtk.Button) -> None:
        text = self._get_editor_text()
        if not text:
            self._set_status("Prompt editor is empty.")
            return
        ok, msg = launch_prompt_in_ai_terminal(text)
        self._set_status(msg if ok else f"Could not launch terminal: {msg}")
