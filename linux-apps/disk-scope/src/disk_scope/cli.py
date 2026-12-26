"""CLI and launcher for Disk Scope."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from . import __app_name__, __version__
from .scanner import (
    clear_cache_target,
    discover_cache_targets,
    find_duplicates,
    human_size,
    scan_directory,
)


def _cmd_scan(args: argparse.Namespace) -> int:
    target = Path(args.path).expanduser().resolve()
    res = scan_directory(target, one_filesystem=not args.all_fs, top_n_files=args.top)
    print(f"Path:  {res.root.path}")
    print(f"Total: {human_size(res.total_bytes)} across {res.total_files:,} files in {res.total_dirs:,} dirs")
    if res.skipped_paths:
        print(f"Skipped: {res.skipped_paths} unreadable/other-fs entries")
    print("\nTop folders/items:")
    for child in res.root.children[: args.top]:
        pct = (child.size_bytes / res.total_bytes * 100) if res.total_bytes else 0.0
        tag = "DIR " if child.is_dir else "FILE"
        print(f"  {human_size(child.size_bytes):>10} ({pct:5.1f}%) [{tag}] {child.name}")
    print("\nLargest files:")
    for sz, _mt, p in res.largest_files[: args.top]:
        print(f"  {human_size(sz):>10}  {p}")
    return 0


def _cmd_dupes(args: argparse.Namespace) -> int:
    target = Path(args.path).expanduser().resolve()
    groups = find_duplicates(target, min_size=args.min_size)
    if not groups:
        print("No duplicates found.")
        return 0
    total_waste = sum(g.wasted_bytes for g in groups)
    print(f"Found {len(groups)} duplicate group(s) — {human_size(total_waste)} reclaimable:")
    for g in groups[: args.limit]:
        print(f"\n[{human_size(g.size_bytes)} each · waste {human_size(g.wasted_bytes)}] {g.sha256[:12]}")
        for p in g.paths:
            print(f"  - {p}")
    return 0


def _cmd_caches(_args: argparse.Namespace) -> int:
    targets = discover_cache_targets()
    if not targets:
        print("No cleanable caches detected.")
        return 0
    total = sum(t.size_bytes for t in targets)
    print(f"Cleanable user caches ({human_size(total)} total):")
    for t in targets:
        print(f"  {human_size(t.size_bytes):>10} ({t.file_count:>6} files)  {t.name} -> {t.path}")
    return 0


def _cmd_clean_cache(args: argparse.Namespace) -> int:
    targets = discover_cache_targets()
    if not args.apply:
        print("Dry run (pass --apply to delete cache contents):")
        return _cmd_caches(args)
    reclaimed = 0
    for t in targets:
        if t.name == "Trash Bin" and not args.include_trash:
            continue
        freed = clear_cache_target(t)
        reclaimed += freed
        print(f"Cleaned {t.name}: freed {human_size(freed)}")
    print(f"Total reclaimed: {human_size(reclaimed)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] == "gui":
        from .gui import run_gui
        return run_gui(argv[1] if len(argv) > 1 else None)

    parser = argparse.ArgumentParser(
        prog="disk-scope",
        description=f"{__app_name__} v{__version__} — visual storage & duplicate-file cleaner",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("gui", help="Launch the PyQt6 desktop app")

    p_scan = sub.add_parser("scan", help="Analyze disk usage of a directory")
    p_scan.add_argument("path", nargs="?", default=str(Path.home()))
    p_scan.add_argument("--top", type=int, default=15)
    p_scan.add_argument("--all-fs", action="store_true", help="Cross filesystem boundaries")

    p_dup = sub.add_parser("dupes", help="Find exact duplicate files")
    p_dup.add_argument("path", nargs="?", default=str(Path.home()))
    p_dup.add_argument("--min-size", type=int, default=4096, help="Minimum file size in bytes")
    p_dup.add_argument("--limit", type=int, default=30)

    sub.add_parser("caches", help="List safe cleanable user caches")

    p_clean = sub.add_parser("clean-cache", help="Clear safe user caches")
    p_clean.add_argument("--apply", action="store_true", help="Actually delete cache contents")
    p_clean.add_argument("--include-trash", action="store_true", help="Also empty Trash")

    args = parser.parse_args(argv)
    if args.command == "scan":
        return _cmd_scan(args)
    if args.command == "dupes":
        return _cmd_dupes(args)
    if args.command == "caches":
        return _cmd_caches(args)
    if args.command == "clean-cache":
        return _cmd_clean_cache(args)
    parser.print_help()
    return 0
