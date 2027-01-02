"""CLI & GTK3 entrypoint for RAM Guard."""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from . import APP_NAME, __version__
from .metrics import format_kb, group_processes, list_processes, read_memory_snapshot, read_ttm_pool_pages
from .prompts import build_prompt
from .reducer import run_privileged_action


def _print_status() -> int:
    snap = read_memory_snapshot()
    ttm = read_ttm_pool_pages()
    procs = group_processes(list_processes(total_kb=snap.total_kb, limit=150), total_kb=snap.total_kb)[:10]

    print(f"{APP_NAME} v{__version__}")
    print(f"RAM Used:      {format_kb(snap.used_kb)} / {format_kb(snap.total_kb)} ({snap.used_pct:.1f}%)")
    print(f"RAM Available: {format_kb(snap.available_kb)} | Free: {format_kb(snap.free_kb)}")
    print(f"Buffers/Cache: {format_kb(snap.cache_total_kb)}")
    print(f"Swap:          {format_kb(snap.swap_used_kb)} / {format_kb(snap.swap_total_kb)}")
    if snap.gpu_active_kb or snap.gpu_reclaim_kb:
        print(f"GPU Memory:    Active={format_kb(snap.gpu_active_kb)} | Reclaim={format_kb(snap.gpu_reclaim_kb)}")
    if ttm is not None:
        print(f"TTM Pool:      {ttm[0]:,} / {ttm[1]:,} pages (~{format_kb(ttm[0] * 4)})")
    print("\nTop Apps:")
    for g in procs:
        print(f"  {format_kb(g.rss_kb):>10}  ({g.mem_pct:4.1f}%)  [{g.count:>2}]  {g.name}")
    return 0


def _run_gui(start_in_tray: bool = False) -> int:
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    from .ui.tray import RamGuardTray
    from .ui.window import RamGuardWindow

    app = Gtk.Application(application_id="org.linuxmint.ramguard")
    state: dict[str, object] = {}

    def show_window() -> None:
        win = state.get("win")
        if win is None:
            win = RamGuardWindow(application=app)
            win.connect("delete-event", on_delete)
            state["win"] = win
        win.show_all()
        win.present()

    def quit_app() -> None:
        app.quit()

    def on_delete(win: Gtk.Window, _evt: object) -> bool:
        tray = state.get("tray")
        if tray is not None and getattr(tray, "active", False) and start_in_tray:
            win.hide()
            return True
        return False

    def on_activate(_app: Gtk.Application) -> None:
        if "tray" not in state:
            state["tray"] = RamGuardTray(on_open=show_window, on_quit=quit_app)
        tray = state["tray"]
        if start_in_tray and getattr(tray, "active", False):
            # Keep GTK main loop alive while hidden in tray
            app.hold()
            return
        show_window()

    app.connect("activate", on_activate)
    return app.run(None)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="RAM Guard — monitor, safely reclaim RAM, and generate AI prompts.")
    parser.add_argument("--version", action="store_true", help="Show version and exit")
    parser.add_argument("--tray", action="store_true", help="Start minimized in system tray (if AyatanaAppIndicator3 is available)")
    parser.add_argument("--status", action="store_true", help="Print live RAM and top process summary")
    parser.add_argument("--prompt", metavar="KEY", help="Print a live AI prompt (analyze|close|gpu|swap|browser|script or custom text)")
    parser.add_argument("--boost", action="store_true", help="Run full safe boost (TTM pool + drop caches + compact memory)")
    parser.add_argument("--drain-ttm", action="store_true", help="Drain idle kernel GPU/TTM page pool")
    parser.add_argument("--drop-caches", action="store_true", help="Sync and drop clean Linux page caches")
    args = parser.parse_args(argv)

    if args.version:
        print(f"{APP_NAME} {__version__}")
        return 0
    if args.status:
        return _print_status()
    if args.prompt:
        print(build_prompt(args.prompt), end="")
        return 0
    if args.boost:
        res = run_privileged_action("full-boost")
        print(res.summary)
        return 0 if res.ok else 1
    if args.drain_ttm:
        res = run_privileged_action("drain-ttm")
        print(res.summary)
        return 0 if res.ok else 1
    if args.drop_caches:
        res = run_privileged_action("drop-caches")
        print(res.summary)
        return 0 if res.ok else 1

    return _run_gui(start_in_tray=args.tray)


if __name__ == "__main__":
    raise SystemExit(main())
