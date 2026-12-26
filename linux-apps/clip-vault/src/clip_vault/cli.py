"""CLI and launcher for Clip Vault."""

from __future__ import annotations

import argparse
import getpass
import sys

from . import __app_name__, __version__
from .store import ClipVaultStore, VaultLockedError


def _open_store() -> ClipVaultStore:
    store = ClipVaultStore()
    if store.is_password_protected:
        pw = getpass.getpass("Clip Vault master password: ")
        if not store.unlock(pw):
            print("Invalid master password.", file=sys.stderr)
            raise SystemExit(1)
    return store


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] == "gui":
        from .gui import run_gui
        return run_gui()

    parser = argparse.ArgumentParser(
        prog="clip-vault",
        description=f"{__app_name__} v{__version__} — offline encrypted clipboard history & snippets",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("gui", help="Launch the PyQt6 desktop app")

    p_list = sub.add_parser("list", help="List recent clipboard entries")
    p_list.add_argument("--limit", type=int, default=25)
    p_list.add_argument("--search", "-s", default="")
    p_list.add_argument("--pinned", action="store_true")

    p_add = sub.add_parser("add", help="Add a text entry to the vault")
    p_add.add_argument("text")
    p_add.add_argument("--pin", action="store_true")
    p_add.add_argument("--tag", default="")

    sub.add_parser("snippets", help="List saved snippets")
    sub.add_parser("prune", help="Delete expired and overflowing entries")
    sub.add_parser("stats", help="Show vault statistics")

    p_clear = sub.add_parser("clear", help="Clear unpinned clipboard history")
    p_clear.add_argument("--unpinned", action="store_true", required=True)

    args = parser.parse_args(argv)
    if args.command == "stats":
        store = ClipVaultStore()
        try:
            for k, v in store.stats().items():
                print(f"{k}: {v}")
        finally:
            store.close()
        return 0

    store = _open_store()
    try:
        if args.command == "list":
            mode = "pinned" if args.pinned else "all"
            entries = store.list_clips(filter_mode=mode, search=args.search, limit=args.limit)
            for e in entries:
                flags = "".join(["*" if e.pinned else "", "!" if e.sensitive else ""])
                print(f"#{e.id:<4} [{flags:<2}] {e.preview}")
        elif args.command == "add":
            cid = store.add_text(args.text, pinned=args.pin, tags=args.tag)
            print(f"Saved entry #{cid}")
        elif args.command == "snippets":
            for s in store.list_snippets():
                print(f"[{s.category}] {s.title} ({s.trigger or '—'}): {s.body.splitlines()[0][:80]}")
        elif args.command == "prune":
            print(f"Pruned {store.prune_expired_and_overflow()} expired/old entry(s).")
        elif args.command == "clear":
            print(f"Cleared {store.clear_unpinned()} unpinned entry(s).")
        else:
            parser.print_help()
    except VaultLockedError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        store.close()
    return 0
