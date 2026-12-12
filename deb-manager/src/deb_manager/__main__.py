"""CLI and GUI entrypoint for Deb Manager."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

from . import __version__
from .config import (
    DEFAULT_PROJECTS_DIR,
    ensure_dirs,
    load_config,
    remove_watched_folder,
    save_config,
)
from .installer import (
    cleanup_older_builds,
    download_deb_from_url,
    import_local_paths,
    install_deb_packages,
    refresh_tracked_urls,
    remove_packages,
    simulate_install_packages,
)
from .scanner import (
    RELATION_INCOMPATIBLE_ARCH,
    RELATION_OLDER,
    DebPackageInfo,
    get_deb_full_details,
    inspect_deb_file,
    scan_deb_packages,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="deb-manager",
        description=(
            f"Deb Manager — Scan {DEFAULT_PROJECTS_DIR} for .deb packages, "
            "drag-and-drop or download .deb apps, and install/update single, multiple, or all packages."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    sub = parser.add_subparsers(dest="command")
    sub.add_parser("gui", help="Launch the GTK 3 desktop application (default)")

    sc = sub.add_parser("scan", help="Scan watched folders for .deb files and show recommendations")
    sc.add_argument(
        "--recommended",
        action="store_true",
        help="Only show packages recommended to install or update",
    )
    sc.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Output scan results as JSON",
    )

    inst = sub.add_parser("install", help="Install or update single, multiple, or all .deb packages")
    inst.add_argument(
        "targets",
        nargs="*",
        help="Package names or .deb file paths to install/update",
    )
    inst.add_argument(
        "--recommended",
        action="store_true",
        help="Install/update all recommended packages (updates + uninstalled)",
    )
    inst.add_argument(
        "--all",
        action="store_true",
        help="Install/reinstall all compatible discovered packages",
    )
    inst.add_argument(
        "--sudo",
        action="store_true",
        help="Use terminal sudo instead of GUI pkexec",
    )
    inst.add_argument(
        "--allow-downgrades",
        action="store_true",
        help="Allow downgrading packages when a .deb is older than installed",
    )
    inst.add_argument(
        "--dry-run",
        action="store_true",
        help="Run unprivileged apt-get -s install simulation without modifying the system",
    )

    rem = sub.add_parser("remove", help="Uninstall one or more packages via APT")
    rem.add_argument("pkgs", nargs="+", help="Installed package names to remove")
    rem.add_argument(
        "--sudo",
        action="store_true",
        help="Use terminal sudo instead of GUI pkexec",
    )

    insp = sub.add_parser("inspect", help="Inspect control metadata and archive contents of a .deb")
    insp.add_argument("target", help="Package name or path to a .deb file")

    add_p = sub.add_parser("add", help="Add .deb files or folders to Deb Manager")
    add_p.add_argument("paths", nargs="+", help="Local .deb file or folder paths")

    rem_f = sub.add_parser("remove-folder", help="Remove a watched folder from configuration")
    rem_f.add_argument("path", help="Watched folder path to remove")

    url_p = sub.add_parser("add-url", help="Download a .deb from a URL and track it for updates")
    url_p.add_argument("url", help="Direct HTTP/HTTPS link or GitHub release URL")

    sub.add_parser("list-urls", help="List tracked .deb download URLs")

    rem_u = sub.add_parser("remove-url", help="Remove a tracked .deb download URL")
    rem_u.add_argument("url", help="Tracked URL to remove")

    sub.add_parser("update-urls", help="Check tracked .deb URLs for updates")

    clean_p = sub.add_parser("cleanup-old", help="Move superseded older .deb builds to Trash")
    clean_p.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="Confirm cleanup without interactive prompt",
    )
    return parser


def _cmd_scan(recommended_only: bool, json_output: bool = False) -> int:
    ensure_dirs()
    cfg = load_config()
    res = scan_deb_packages(cfg)
    items = res.recommended_packages if recommended_only else res.packages

    if json_output:
        payload = {
            "watched_folders": [str(p) for p in cfg.normalized_folders()],
            "summary": {
                "total_deb_files": res.total_deb_files,
                "updates_count": res.updates_count,
                "new_count": res.new_count,
                "up_to_date_count": res.up_to_date_count,
                "older_count": res.older_count,
                "incompatible_count": res.incompatible_count,
            },
            "packages": [
                {
                    "package": pkg.package,
                    "version": pkg.version,
                    "architecture": pkg.architecture,
                    "installed_version": pkg.installed_version,
                    "relation": pkg.relation,
                    "status": pkg.status_label(),
                    "recommended": pkg.recommended,
                    "recommendation_reason": pkg.recommendation_reason,
                    "path": str(pkg.path),
                    "older_paths": [str(op) for op in pkg.older_paths],
                    "is_older_variant": pkg.is_older_variant,
                    "summary": pkg.summary,
                }
                for pkg in items
            ],
            "errors": res.errors,
        }
        print(json.dumps(payload, indent=2))
        return 0

    print(
        f"Watched folders: {', '.join(str(p) for p in cfg.normalized_folders())}\n"
        f"Found {res.total_deb_files} .deb file(s) -> "
        f"{res.updates_count} update(s), {res.new_count} new, "
        f"{res.up_to_date_count} current, {res.incompatible_count} incompatible\n"
    )
    if not items:
        print("No matching packages found.")
        return 0

    print(f"{'PACKAGE':26s} {'AVAILABLE':12s} {'INSTALLED':12s} {'STATUS':28s} PATH")
    print("-" * 110)
    for pkg in items:
        inst = pkg.installed_version or "-"
        print(
            f"{pkg.package[:26]:26s} {pkg.version[:12]:12s} {inst[:12]:12s} "
            f"{pkg.status_label()[:28]:28s} {pkg.path}"
        )
    return 0


def _resolve_target_infos(
    targets: List[str], packages: List[DebPackageInfo]
) -> Optional[List[DebPackageInfo]]:
    by_name: Dict[str, DebPackageInfo] = {}
    for p in packages:
        if not p.is_older_variant and p.package not in by_name:
            by_name[p.package] = p
        elif not p.is_older_variant and p.relation != RELATION_INCOMPATIBLE_ARCH:
            by_name[p.package] = p

    chosen: List[DebPackageInfo] = []
    for t in targets:
        p = Path(t).expanduser()
        if p.is_file() and p.suffix.lower() == ".deb":
            info = inspect_deb_file(p)
            if info is None:
                print(f"Error: invalid .deb file: {p}", file=sys.stderr)
                return None
            chosen.append(info)
        elif t in by_name:
            chosen.append(by_name[t])
        else:
            print(f"Error: package or .deb file not found: {t}", file=sys.stderr)
            return None
    return chosen


def _cmd_install(args: argparse.Namespace) -> int:
    ensure_dirs()
    cfg = load_config()
    res = scan_deb_packages(cfg)

    if args.recommended:
        selected_infos = res.recommended_packages
    elif args.all:
        selected_infos = [
            p
            for p in res.packages
            if not p.is_older_variant and p.relation != RELATION_INCOMPATIBLE_ARCH
        ]
    elif args.targets:
        resolved = _resolve_target_infos(args.targets, res.packages)
        if not resolved:
            return 1
        selected_infos = resolved
    else:
        print("Specify package names/.deb paths, --recommended, or --all.", file=sys.stderr)
        return 1

    if not selected_infos:
        print("Nothing to install or update — all packages are up to date.")
        return 0

    incompatible = [p for p in selected_infos if p.relation == RELATION_INCOMPATIBLE_ARCH]
    if incompatible:
        names = ", ".join(f"{p.package} ({p.architecture})" for p in incompatible)
        print(f"Error: incompatible architecture: {names}", file=sys.stderr)
        return 1

    downgrades = [p for p in selected_infos if p.relation == RELATION_OLDER]
    if downgrades and not args.allow_downgrades:
        names = ", ".join(f"{p.package} ({p.installed_version} -> {p.version})" for p in downgrades)
        print(
            f"Error: downgrade refused without --allow-downgrades: {names}",
            file=sys.stderr,
        )
        return 1

    deb_paths = [p.path for p in selected_infos]
    if args.dry_run:
        sim = simulate_install_packages(deb_paths, allow_downgrades=args.allow_downgrades)
        if sim.output:
            print(sim.output)
        else:
            print(sim.message)
        return 0 if sim.success else 1

    action = install_deb_packages(
        deb_paths,
        use_pkexec=not args.sudo,
        allow_downgrades=args.allow_downgrades,
        on_log=lambda line: print(line, flush=True),
    )
    return 0 if action.success else 1


def _cmd_remove(args: argparse.Namespace) -> int:
    action = remove_packages(
        args.pkgs,
        use_pkexec=not args.sudo,
        on_log=lambda line: print(line, flush=True),
    )
    return 0 if action.success else 1


def _cmd_inspect(target: str) -> int:
    p = Path(target).expanduser()
    if p.is_file() and p.suffix.lower() == ".deb":
        print(get_deb_full_details(p))
        return 0

    ensure_dirs()
    cfg = load_config()
    res = scan_deb_packages(cfg)
    match = next(
        (pkg for pkg in res.packages if not pkg.is_older_variant and pkg.package == target),
        None,
    )
    if match is None:
        print(f"Error: package or .deb file not found: {target}", file=sys.stderr)
        return 1
    print(get_deb_full_details(match.path))
    return 0


def _cmd_add(paths: List[str]) -> int:
    ensure_dirs()
    cfg = load_config()
    res = import_local_paths([Path(p) for p in paths], cfg)
    for f in res.added_folders:
        print(f"Added folder: {f}")
    for f in res.added_files:
        print(f"Added .deb: {f}")
    for s in res.skipped:
        print(f"Skipped: {s}", file=sys.stderr)
    return 0 if (res.added_files or res.added_folders) else 1


def _cmd_remove_folder(folder_path: str) -> int:
    ensure_dirs()
    cfg = load_config()
    if not remove_watched_folder(cfg, folder_path):
        print(f"Error: watched folder not found: {folder_path}", file=sys.stderr)
        return 1
    save_config(cfg)
    print(f"Removed folder: {folder_path}")
    return 0


def _cmd_add_url(url: str) -> int:
    ensure_dirs()
    cfg = load_config()
    try:
        saved = download_deb_from_url(url, cfg, on_log=lambda m: print(m, flush=True))
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Saved: {saved}")
    return 0


def _cmd_list_urls() -> int:
    ensure_dirs()
    cfg = load_config()
    if not cfg.tracked_urls:
        print("No tracked URLs.")
        return 0
    for entry in cfg.tracked_urls:
        pkg = entry.get("package", "") or "-"
        fname = entry.get("filename", "") or "-"
        checked = entry.get("last_checked", "") or "never"
        url = entry.get("url", "")
        print(f"{pkg}\t{fname}\t{checked}\t{url}")
    return 0


def _cmd_remove_url(url: str) -> int:
    ensure_dirs()
    cfg = load_config()
    cleaned = url.strip()
    before = len(cfg.tracked_urls)
    cfg.tracked_urls = [u for u in cfg.tracked_urls if u.get("url") != cleaned]
    if len(cfg.tracked_urls) == before:
        print(f"Error: tracked URL not found: {cleaned}", file=sys.stderr)
        return 1
    save_config(cfg)
    print(f"Removed URL: {cleaned}")
    return 0


def _cmd_update_urls() -> int:
    ensure_dirs()
    cfg = load_config()
    res = refresh_tracked_urls(cfg, on_log=lambda m: print(m, flush=True))
    print(
        f"Downloaded {len(res.downloaded)} package(s), "
        f"{len(res.unchanged)} up to date (304), {len(res.errors)} error(s)."
    )
    for err in res.errors:
        print(f"Error: {err}", file=sys.stderr)
    return 1 if res.errors else 0


def _cmd_cleanup_old(assume_yes: bool) -> int:
    ensure_dirs()
    cfg = load_config()
    res = scan_deb_packages(cfg)
    older_paths: List[Path] = []
    seen = set()
    for pkg in res.packages:
        if pkg.is_older_variant:
            continue
        for p in pkg.older_paths:
            key = str(p)
            if key not in seen and p.is_file():
                seen.add(key)
                older_paths.append(p)

    if not older_paths:
        print("No older .deb builds found.")
        return 0

    for p in older_paths:
        print(f"  {p}")

    if not assume_yes:
        reply = input(f"Move {len(older_paths)} older .deb build(s) to Trash? [y/N]: ").strip().lower()
        if reply not in ("y", "yes"):
            print("Cancelled.")
            return 0

    cleanup = cleanup_older_builds(
        older_paths,
        cfg=cfg,
        on_log=lambda m: print(m, flush=True),
    )
    print(
        f"Cleaned up {len(cleanup.trashed)} trashed, {len(cleanup.deleted)} deleted, "
        f"{len(cleanup.errors)} error(s)."
    )
    return 1 if cleanup.errors else 0


def main(argv: Optional[List[str]] = None) -> int:
    """CLI/GUI entrypoint."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command is None or args.command == "gui":
        from .gui import launch_gui

        return launch_gui()
    if args.command == "scan":
        return _cmd_scan(recommended_only=args.recommended, json_output=args.json_output)
    if args.command == "install":
        return _cmd_install(args)
    if args.command == "remove":
        return _cmd_remove(args)
    if args.command == "inspect":
        return _cmd_inspect(args.target)
    if args.command == "add":
        return _cmd_add(args.paths)
    if args.command == "remove-folder":
        return _cmd_remove_folder(args.path)
    if args.command == "add-url":
        return _cmd_add_url(args.url)
    if args.command == "list-urls":
        return _cmd_list_urls()
    if args.command == "remove-url":
        return _cmd_remove_url(args.url)
    if args.command == "update-urls":
        return _cmd_update_urls()
    if args.command == "cleanup-old":
        return _cmd_cleanup_old(assume_yes=args.yes)

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
