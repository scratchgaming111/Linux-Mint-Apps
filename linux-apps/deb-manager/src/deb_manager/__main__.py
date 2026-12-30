"""CLI and GUI entrypoint for Deb Manager."""

from __future__ import annotations

import argparse
import getpass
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
from .deps import STATUS_MISSING, scan_dependencies
from .guard import is_guard_configured, is_protected_package, verify_guard_password
from .installer import (
    cleanup_older_builds,
    download_deb_from_url,
    import_local_paths,
    install_deb_packages,
    refresh_apt_cache,
    refresh_tracked_urls,
    remove_packages,
    run_all_in_one_upgrade,
    simulate_dependency_upgrades,
    simulate_install_packages,
    simulate_system_upgrade,
    upgrade_dependencies,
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
            f"Deb Manager — Upgrade all system software (APT, Flatpak, Snap, Firmware) "
            f"and discover/install local .deb packages from {DEFAULT_PROJECTS_DIR}."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    sub = parser.add_subparsers(dest="command")
    sub.add_parser("gui", help="Launch the GTK 3 desktop application (default)")

    sc = sub.add_parser(
        "scan",
        help="Scan watched folders for .deb files and/or system software updates",
    )
    sc.add_argument(
        "--recommended",
        action="store_true",
        help="Only show packages recommended to install or update",
    )
    sc.add_argument(
        "--system",
        action="store_true",
        help="Scan system software updates (APT, Flatpak, Snap, Firmware) and project dependencies",
    )
    sc.add_argument(
        "--all",
        action="store_true",
        dest="scan_all",
        help="Scan both local .deb packages and system software updates",
    )
    sc.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Output scan results as JSON",
    )

    ref = sub.add_parser(
        "refresh",
        help="Refresh APT package lists, Flatpak remotes, and tracked .deb URLs",
    )
    ref.add_argument(
        "--sudo",
        action="store_true",
        help="Use terminal sudo instead of GUI pkexec",
    )

    upg = sub.add_parser(
        "upgrade",
        help="Upgrade all system software (APT, Flatpak, Snap, Firmware) and local .deb apps",
    )
    upg.add_argument(
        "targets",
        nargs="*",
        help="Optional specific package names to upgrade (omit to upgrade all system software)",
    )
    upg.add_argument(
        "--refresh",
        "-r",
        action="store_true",
        help="Run apt-get update and check tracked URLs before upgrading",
    )
    upg.add_argument(
        "--full-upgrade",
        action="store_true",
        help="Use apt-get dist-upgrade instead of apt-get upgrade --with-new-pkgs",
    )
    upg.add_argument(
        "--no-debs",
        action="store_true",
        help="Skip recommended local .deb packages in watched folders",
    )
    upg.add_argument(
        "--no-flatpak",
        action="store_true",
        help="Skip Flatpak updates",
    )
    upg.add_argument(
        "--no-snap",
        action="store_true",
        help="Skip Snap updates",
    )
    upg.add_argument(
        "--firmware",
        action="store_true",
        help="Include device firmware updates via fwupdmgr",
    )
    upg.add_argument(
        "--local",
        action="store_true",
        help="Also update local project dev dependencies (npm/cargo/pip)",
    )
    upg.add_argument(
        "--autoremove",
        action="store_true",
        help="Run apt-get autoremove -y after upgrading",
    )
    upg.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate system APT upgrade without modifying the system",
    )
    upg.add_argument(
        "--sudo",
        action="store_true",
        help="Use terminal sudo instead of GUI pkexec",
    )
    upg.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="Proceed without interactive confirmation prompt",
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
    rem.add_argument(
        "--guard-password",
        default="",
        help="Generated Delete Guard password (if Delete Guard is active)",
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


def _cmd_scan(
    recommended_only: bool,
    json_output: bool = False,
    include_system: bool = False,
    scan_all: bool = False,
) -> int:
    ensure_dirs()
    cfg = load_config()
    include_debs = scan_all or not include_system
    include_sys = scan_all or include_system

    res = scan_deb_packages(cfg) if include_debs else None
    dep_res = scan_dependencies(cfg, flatpak_cached=True) if include_sys else None
    items = (res.recommended_packages if recommended_only else res.packages) if res else []
    sys_items = (
        (dep_res.actionable_items if recommended_only else dep_res.items) if dep_res else []
    )

    if json_output:
        payload: Dict[str, object] = {}
        if res is not None:
            payload["watched_folders"] = [str(p) for p in cfg.normalized_folders()]
            payload["summary"] = {
                "total_deb_files": res.total_deb_files,
                "updates_count": res.updates_count,
                "new_count": res.new_count,
                "up_to_date_count": res.up_to_date_count,
                "older_count": res.older_count,
                "incompatible_count": res.incompatible_count,
            }
            payload["packages"] = [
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
                    "duplicate_paths": [str(dp) for dp in pkg.duplicate_paths],
                    "is_older_variant": pkg.is_older_variant,
                    "summary": pkg.summary,
                }
                for pkg in items
            ]
            payload["errors"] = res.errors

        if dep_res is not None:
            payload["system_summary"] = {
                "total_items": len(dep_res.items),
                "actionable_count": len(dep_res.actionable_items),
                "missing_count": dep_res.missing_count,
                "upgradable_count": dep_res.upgradable_count,
                "security_count": dep_res.security_count,
                "kernel_count": dep_res.kernel_count,
                "flatpak_count": dep_res.flatpak_count,
                "snap_count": dep_res.snap_count,
                "fwupd_count": dep_res.fwupd_count,
                "autoremove_count": dep_res.autoremove_count,
            }
            payload["system_updates"] = [
                {
                    "name": it.name,
                    "ecosystem": it.ecosystem,
                    "source_scope": it.source_scope,
                    "category": it.category,
                    "installed_version": it.installed_version,
                    "available_version": it.available_version,
                    "status": it.status,
                    "requires_admin": it.requires_admin,
                    "projects": it.projects,
                }
                for it in sys_items
            ]
        print(json.dumps(payload, indent=2))
        return 0

    if res is not None:
        print(
            f"Watched folders: {', '.join(str(p) for p in cfg.normalized_folders())}\n"
            f"Found {res.total_deb_files} .deb file(s) -> "
            f"{res.updates_count} update(s), {res.new_count} new, "
            f"{res.up_to_date_count} current, {res.incompatible_count} incompatible\n"
        )
        if items:
            print(f"{'PACKAGE':26s} {'AVAILABLE':12s} {'INSTALLED':12s} {'STATUS':28s} PATH")
            print("-" * 110)
            for pkg in items:
                inst = pkg.installed_version or "-"
                print(
                    f"{pkg.package[:26]:26s} {pkg.version[:12]:12s} {inst[:12]:12s} "
                    f"{pkg.status_label()[:28]:28s} {pkg.path}"
                )
        else:
            print("No matching local .deb packages found.")

    if dep_res is not None:
        if res is not None:
            print()
        print(
            f"System & Dependency Scan -> "
            f"{dep_res.upgradable_count} upgradable, {dep_res.missing_count} missing, "
            f"{dep_res.security_count} security, {dep_res.kernel_count} kernel, "
            f"{dep_res.flatpak_count} Flatpak, {dep_res.snap_count} Snap, "
            f"{dep_res.fwupd_count} Firmware\n"
        )
        if sys_items:
            print(f"{'SOFTWARE':28s} {'SCOPE':14s} {'INSTALLED':18s} {'AVAILABLE':18s} STATUS")
            print("-" * 105)
            for it in sys_items:
                print(
                    f"{it.name[:28]:28s} {it.source_scope[:14]:14s} "
                    f"{(it.installed_version or '-')[:18]:18s} "
                    f"{(it.available_version or '-')[:18]:18s} {it.status_label()}"
                )
        else:
            print("No pending system or dependency updates found.")
    return 0


def _cmd_refresh(use_sudo: bool) -> int:
    ensure_dirs()
    cfg = load_config()
    apt_res = refresh_apt_cache(
        use_pkexec=not use_sudo,
        on_log=lambda line: print(line, flush=True),
    )
    if not apt_res.success:
        print(f"Error: {apt_res.message}", file=sys.stderr)
        return 1

    if cfg.tracked_urls:
        refresh_tracked_urls(cfg, on_log=lambda line: print(line, flush=True))

    deb_res = scan_deb_packages(cfg)
    dep_res = scan_dependencies(cfg, flatpak_cached=False)
    print(
        f"Refresh complete: {len(dep_res.actionable_items)} system/dependency update(s) "
        f"({dep_res.security_count} security, {dep_res.kernel_count} kernel, "
        f"{dep_res.flatpak_count} Flatpak, {dep_res.snap_count} Snap, {dep_res.fwupd_count} Firmware) "
        f"and {len(deb_res.recommended_packages)} local .deb recommendation(s)."
    )
    return 0


def _cmd_upgrade(args: argparse.Namespace) -> int:
    ensure_dirs()
    cfg = load_config()
    use_pkexec = not args.sudo

    if args.targets:
        dep_res = scan_dependencies(cfg, flatpak_cached=not args.refresh)
        deb_res = scan_deb_packages(cfg) if not args.no_debs else None
        target_set = set(args.targets)

        matched_debs = (
            [p.path for p in deb_res.recommended_packages if p.package in target_set]
            if deb_res
            else []
        )
        matched_fp = [
            i
            for i in dep_res.actionable_items
            if i.ecosystem == "flatpak" and (i.name in target_set or i.flatpak_ref in target_set)
        ]
        matched_snap = [
            i for i in dep_res.actionable_items if i.ecosystem == "snap" and i.name in target_set
        ]
        matched_names = {p.name for p in matched_fp} | {p.name for p in matched_snap}
        matched_deb_names = {
            p.package for p in (deb_res.recommended_packages if deb_res else []) if p.package in target_set
        }
        apt_targets = [
            t for t in args.targets if t not in matched_names and t not in matched_deb_names
        ]

        if args.dry_run:
            if apt_targets:
                sim = simulate_dependency_upgrades(apt_targets)
                print(sim.output or sim.message)
                return 0 if sim.success else 1
            print(
                f"Dry-run: {len(matched_debs)} .deb, {len(matched_fp)} Flatpak, {len(matched_snap)} Snap."
            )
            return 0

        if matched_debs:
            deb_act = install_deb_packages(
                matched_debs,
                use_pkexec=use_pkexec,
                on_log=lambda line: print(line, flush=True),
            )
            if not deb_act.success:
                print(f"Error: {deb_act.message}", file=sys.stderr)
                return 1

        if apt_targets or matched_fp or matched_snap:
            dep_act = upgrade_dependencies(
                apt_targets,
                use_pkexec=use_pkexec,
                on_log=lambda line: print(line, flush=True),
                flatpak_items=matched_fp,
                snap_items=matched_snap,
            )
            if not dep_act.success:
                print(f"Error: {dep_act.message}", file=sys.stderr)
                return 1
        return 0

    if args.dry_run:
        sim = simulate_system_upgrade(full_upgrade=args.full_upgrade)
        dep_res = scan_dependencies(cfg, flatpak_cached=True)
        deb_res = scan_deb_packages(cfg) if not args.no_debs else None
        print(sim.output or sim.message)
        if dep_res.flatpak_count and not args.no_flatpak:
            print(f"Flatpak updates available: {dep_res.flatpak_count}")
        if dep_res.snap_count and not args.no_snap:
            print(f"Snap updates available: {dep_res.snap_count}")
        if dep_res.fwupd_count and args.firmware:
            print(f"Firmware updates available: {dep_res.fwupd_count}")
        if deb_res and deb_res.recommended_packages:
            print(f"Local .deb recommendations: {len(deb_res.recommended_packages)}")
        return 0 if sim.success else 1

    deb_res = scan_deb_packages(cfg) if not args.no_debs else None
    dep_res = scan_dependencies(cfg, flatpak_cached=not args.refresh)
    rec_debs = [p.path for p in deb_res.recommended_packages] if deb_res else []
    missing_apt = [
        i.name
        for i in dep_res.actionable_items
        if i.ecosystem == "apt-project" and i.status == STATUS_MISSING
    ]
    local_items = (
        [i for i in dep_res.actionable_items if i.ecosystem in ("npm", "cargo", "pip")]
        if args.local
        else []
    )
    apt_count = sum(1 for i in dep_res.actionable_items if i.ecosystem in ("apt-project", "apt-system"))

    if not args.yes:
        mode_name = "dist-upgrade" if args.full_upgrade else "upgrade --with-new-pkgs"
        print(
            f"System Upgrade Plan:\n"
            f"  - Refresh sources first: {'yes' if args.refresh else 'no'}\n"
            f"  - System APT ({mode_name}): {apt_count} cached update(s)\n"
            f"  - Flatpak: {'enabled' if not args.no_flatpak else 'skipped'} ({dep_res.flatpak_count} cached)\n"
            f"  - Snap: {'enabled' if not args.no_snap else 'skipped'} ({dep_res.snap_count} cached)\n"
            f"  - Firmware (fwupdmgr): {'enabled' if args.firmware else 'skipped'} ({dep_res.fwupd_count} cached)\n"
            f"  - Local .deb packages: {len(rec_debs)}\n"
            f"  - APT autoremove: {'yes' if args.autoremove else 'no'}"
        )
        try:
            reply = input("Proceed with full system upgrade? [y/N]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\nCancelled.")
            return 1
        if reply not in ("y", "yes"):
            print("Cancelled.")
            return 0

    res = run_all_in_one_upgrade(
        deb_paths=rec_debs,
        apt_packages=[],
        local_items=local_items,
        run_autoremove=args.autoremove,
        use_pkexec=use_pkexec,
        on_log=lambda line: print(line, flush=True),
        refresh_sources=args.refresh,
        cfg=cfg,
        upgrade_system_apt_all=True,
        full_upgrade=args.full_upgrade,
        missing_apt_packages=missing_apt,
        upgrade_all_flatpaks=not args.no_flatpak,
        upgrade_all_snaps=not args.no_snap,
        upgrade_firmware=args.firmware,
    )
    if not res.success:
        print(f"Error: {res.message}", file=sys.stderr)
        return 1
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
    protected = [p for p in args.pkgs if is_protected_package(p)]
    if protected:
        print(
            f"Error: {', '.join(protected)} is protected (installed version cannot be deleted, only upgraded).",
            file=sys.stderr,
        )
        return 1

    if is_guard_configured():
        candidate = args.guard_password
        if not candidate:
            try:
                candidate = getpass.getpass("Delete Guard password: ")
            except (EOFError, KeyboardInterrupt):
                print("Cancelled.", file=sys.stderr)
                return 1
        if not verify_guard_password(candidate):
            print("Error: incorrect Delete Guard password.", file=sys.stderr)
            return 1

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
        return _cmd_scan(
            recommended_only=args.recommended,
            json_output=args.json_output,
            include_system=args.system,
            scan_all=args.scan_all,
        )
    if args.command == "refresh":
        return _cmd_refresh(use_sudo=args.sudo)
    if args.command == "upgrade":
        return _cmd_upgrade(args)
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
