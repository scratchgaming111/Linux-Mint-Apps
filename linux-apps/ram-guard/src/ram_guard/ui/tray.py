"""Optional AyatanaAppIndicator3 system tray integration for RAM Guard."""

from __future__ import annotations

import threading
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk

from ..metrics import format_kb, read_memory_snapshot
from ..prompts import build_prompt
from ..reducer import run_privileged_action

try:
    gi.require_version("AyatanaAppIndicator3", "0.1")
    from gi.repository import AyatanaAppIndicator3 as AppIndicator

    HAS_INDICATOR = True
except (ValueError, ImportError):
    AppIndicator = None
    HAS_INDICATOR = False


class RamGuardTray:
    def __init__(self, on_open: Callable[[], None], on_quit: Callable[[], None]) -> None:
        self._on_open = on_open
        self._on_quit = on_quit
        self._indicator: Optional[object] = None
        if not HAS_INDICATOR:
            return

        self._indicator = AppIndicator.Indicator.new(
            "ram-guard",
            "ram-guard",
            AppIndicator.IndicatorCategory.SYSTEM_SERVICES,
        )
        self._indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)

        menu = Gtk.Menu()
        item_open = Gtk.MenuItem(label="Open RAM Guard")
        item_open.connect("activate", lambda *_: self._on_open())
        menu.append(item_open)

        menu.append(Gtk.SeparatorMenuItem())

        item_ttm = Gtk.MenuItem(label="Drain GPU Pool (TTM)")
        item_ttm.connect("activate", lambda *_: self._run_bg("drain-ttm"))
        menu.append(item_ttm)

        item_cache = Gtk.MenuItem(label="Drop Page Caches")
        item_cache.connect("activate", lambda *_: self._run_bg("drop-caches"))
        menu.append(item_cache)

        item_boost = Gtk.MenuItem(label="Full Safe Boost")
        item_boost.connect("activate", lambda *_: self._run_bg("full-boost"))
        menu.append(item_boost)

        menu.append(Gtk.SeparatorMenuItem())

        item_ai = Gtk.MenuItem(label="Copy AI Analyze Prompt")
        item_ai.connect("activate", lambda *_: self._copy_prompt("analyze"))
        menu.append(item_ai)

        menu.append(Gtk.SeparatorMenuItem())

        item_quit = Gtk.MenuItem(label="Quit")
        item_quit.connect("activate", lambda *_: self._on_quit())
        menu.append(item_quit)

        menu.show_all()
        self._indicator.set_menu(menu)
        self._update_label()
        GLib.timeout_add_seconds(3, self._update_label)

    @property
    def active(self) -> bool:
        return self._indicator is not None

    def _update_label(self) -> bool:
        if self._indicator is not None:
            snap = read_memory_snapshot()
            self._indicator.set_label(f"RAM {format_kb(snap.used_kb, decimals=1)}", "")
        return True

    def _run_bg(self, action: str) -> None:
        threading.Thread(target=lambda: run_privileged_action(action), daemon=True).start()

    def _copy_prompt(self, key: str) -> None:
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        cb.set_text(build_prompt(key), -1)
        cb.store()
