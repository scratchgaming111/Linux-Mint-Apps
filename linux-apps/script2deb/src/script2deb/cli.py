"""Command-line interface and GUI dispatcher for Script2Deb."""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path
from typing import List, Optional

from . import __version__
from .builder import BuildConfig, build_deb, default_build_config, preview_bundled_files
from .inspector import inspect_script
from .manager import install_deb, list_managed_packages, run_installer_once, uninstall_package


def _apply_build_args(cfg: BuildConfig, args: argparse.Namespace) -> BuildConfig:
    if args.name:
        cfg.package_name = args.name
    if args.cmd:
        cfg.command_name = args.cmd
    if args.version:
        cfg.version = args.version
    if args.maintainer:
        cfg.maintainer = args.maintainer
    if args.desc:
        cfg.description = args.desc
    if args.depends is not None:
        cfg.depends = [d.strip() for d in args.depends.split(",") if d.strip()]
    if args.no_desktop:
        cfg.create_desktop_entry = False
    if args.app_name:
        cfg.app_name = args.app_name
    if args.category:
        cfg.desktop_category = args.category
    if args.gui_app:
        cfg.run_in_terminal = False
    if args.run_in_dir:
        cfg.run_in_script_dir = True
    if args.bundle_dir:
        cfg.bundle_parent_dir = True
    if args.autostart:
        cfg.autostart = True
    if args.systemd_user:
        cfg.install_systemd_user = True
    if args.icon:
        cfg.icon_path = Path(args.icon).expanduser().resolve()
    return cfg


def _add_build_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("file", help="Path to .sh, .run, or any Linux script/executable")
    parser.add_argument("--name", help="Debian package name")
    parser.add_argument("--cmd", help="Command name installed into /usr/bin/")
    parser.add_argument("--version", default=None, help="Package version (default: 1.0.0)")
    parser.add_argument("--maintainer", help="Debian package Maintainer field")
    parser.add_argument("--desc", help="Short package description")
    parser.add_argument("--depends", help="Comma-separated Debian dependencies (overrides auto-detected)")
    parser.add_argument("--no-desktop", action="store_true", help="Do not create an Applications menu .desktop entry")
    parser.add_argument("--app-name", help="Display name in Applications menu")
    parser.add_argument("--category", help="Desktop category (default: Utility)")
    parser.add_argument("--gui-app", action="store_true", help="Set Terminal=false in .desktop launcher")
    parser.add_argument("--run-in-dir", action="store_true", help="cd into /opt/script2deb/<pkg> before running")
    parser.add_argument("--bundle-dir", action="store_true", help="Include sibling files from the script's directory")
    parser.add_argument(
        "--force-bundle",
        action="store_true",
        help="Confirm bundling even on large (>200 files / >50 MiB) or personal directories",
    )
    parser.add_argument("--autostart", action="store_true", help="Add /etc/xdg/autostart entry")
    parser.add_argument(
        "--systemd-user",
        action="store_true",
        help="Install /usr/lib/systemd/user/<pkg>.service unit",
    )
    parser.add_argument("--icon", help="Custom icon path (.svg or .png)")


def _check_bundle_safety(cfg: BuildConfig, force_bundle: bool) -> None:
    if not cfg.bundle_parent_dir:
        return
    preview = preview_bundled_files(cfg.source_path, bundle_parent_dir=True)
    if not preview.warnings:
        return
    details = "\n  - ".join(preview.warnings)
    if not force_bundle:
        raise ValueError(
            f"Sibling bundling safety check failed:\n  - {details}\n"
            "Re-run with --force-bundle to include these files anyway."
        )
    print(f"Warning: proceeding with --force-bundle:\n  - {details}", file=sys.stderr)


def _cmd_inspect(file_path: str) -> int:
    analysis = inspect_script(file_path)
    print(f"File:          {analysis.path}")
    print(f"Detected Kind: {analysis.detected_kind}")
    print(f"Size:          {analysis.size_bytes} bytes")
    print(f"Executable:    {'yes' if analysis.is_executable else 'no'}")
    print(f"Shebang:       {analysis.shebang or '(none)'}")
    print(f"Recommended:   {analysis.recommended_mode.upper()}")
    print(f"  Reason:      {analysis.recommendation_reason}")
    print(f"  Package:     {analysis.recommended_pkg_name}")
    print(f"  Command:     /usr/bin/{analysis.recommended_cmd_name}")
    print(f"  Arch:        {analysis.recommended_arch}")
    print(f"  Depends:     {', '.join(analysis.recommended_depends) or '(none)'}")
    if analysis.suggested_depends:
        print(f"  Suggested:   {', '.join(analysis.suggested_depends)}")
    if analysis.warnings:
        print("Warnings:")
        for w in analysis.warnings:
            print(f"  - {w}")
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    analysis = inspect_script(args.file)
    cfg = _apply_build_args(default_build_config(analysis), args)
    _check_bundle_safety(cfg, getattr(args, "force_bundle", False))
    out_dir = Path(args.out).expanduser().resolve()
    result = build_deb(cfg, out_dir)
    print(f"Built .deb: {result.deb_path}")
    print(f"  Package:  {result.package_name} ({result.version})")
    print(f"  Command:  /usr/bin/{result.command_name}")
    print(f"Install with: sudo apt install {result.deb_path}")
    return 0


def _cmd_install(args: argparse.Namespace) -> int:
    analysis = inspect_script(args.file)
    cfg = _apply_build_args(default_build_config(analysis), args)
    _check_bundle_safety(cfg, getattr(args, "force_bundle", False))

    if args.keep_deb:
        result = build_deb(cfg, Path(args.keep_deb))
        print(f"Built .deb: {result.deb_path}")
        install_deb(result.deb_path, on_output=lambda s: sys.stdout.write(s), use_pkexec=False)
    else:
        with tempfile.TemporaryDirectory(prefix="script2deb-cli-") as tmp:
            result = build_deb(cfg, tmp)
            install_deb(result.deb_path, on_output=lambda s: sys.stdout.write(s), use_pkexec=False)
    print(f"Installed '{result.package_name}'. Run `{result.command_name}` or remove with `script2deb uninstall {result.package_name}`.")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    rc = run_installer_once(
        args.file,
        extra_args=args.script_args,
        as_root=args.root,
        on_output=lambda s: sys.stdout.write(s),
        use_pkexec=False,
    )
    return rc


def _cmd_list() -> int:
    pkgs = list_managed_packages()
    if not pkgs:
        print("No Script2Deb-managed packages are currently installed.")
        return 0
    print(f"{'PACKAGE':<24} {'VERSION':<10} {'COMMAND':<22} {'MENU':<5} {'TYPE'}")
    for p in pkgs:
        menu = "yes" if p.desktop_entry else "no"
        print(f"{p.package_name:<24} {p.version:<10} {p.command_name:<22} {menu:<5} {p.detected_kind}")
    return 0


def _cmd_uninstall(pkg_name: str) -> int:
    uninstall_package(pkg_name, on_output=lambda s: sys.stdout.write(s), use_pkexec=False)
    print(f"Removed '{pkg_name}'.")
    return 0


def _launch_gui(initial_file: Optional[str] = None) -> int:
    from .gui import run_gui

    return run_gui(initial_file=initial_file)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="script2deb",
        description="Inspect, package, install, and manage .sh, .run, and Linux scripts as native .deb packages.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    sub = parser.add_subparsers(dest="command")

    gui_p = sub.add_parser("gui", help="Launch the GTK 3 desktop application")
    gui_p.add_argument("file", nargs="?", help="Optional script file to load")

    insp_p = sub.add_parser("inspect", help="Inspect a script and print recommended .deb settings")
    insp_p.add_argument("file", help="Script file to inspect")

    build_p = sub.add_parser("build", help="Build a .deb package without installing it")
    _add_build_options(build_p)
    build_p.add_argument("--out", default=".", help="Output directory for the .deb file (default: current directory)")

    inst_p = sub.add_parser("install", help="Build a .deb package and install it onto this system")
    _add_build_options(inst_p)
    inst_p.add_argument("--keep-deb", help="Optional directory to keep the built .deb file")

    run_p = sub.add_parser("run", help="Safely execute a .run or installer script once with live output")
    run_p.add_argument("file", help="Script or .run installer to execute")
    run_p.add_argument("--root", action="store_true", help="Run with administrator privileges (sudo)")
    run_p.add_argument("script_args", nargs=argparse.REMAINDER, help="Arguments passed to the script")

    sub.add_parser("list", help="List Script2Deb-managed installed packages")

    uninst_p = sub.add_parser("uninstall", help="Uninstall a Script2Deb-managed package")
    uninst_p.add_argument("package", help="Package name to remove")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)

    # Shortcut: `script2deb /path/to/file.sh` opens GUI preloaded with that file
    if len(args_list) == 1 and not args_list[0].startswith("-") and args_list[0] not in {
        "gui",
        "inspect",
        "build",
        "install",
        "run",
        "list",
        "uninstall",
    }:
        candidate = Path(args_list[0]).expanduser()
        if candidate.exists():
            return _launch_gui(str(candidate))

    parser = build_parser()
    args = parser.parse_args(args_list)

    try:
        if args.command is None:
            return _launch_gui()
        if args.command == "gui":
            return _launch_gui(args.file)
        if args.command == "inspect":
            return _cmd_inspect(args.file)
        if args.command == "build":
            return _cmd_build(args)
        if args.command == "install":
            return _cmd_install(args)
        if args.command == "run":
            return _cmd_run(args)
        if args.command == "list":
            return _cmd_list()
        if args.command == "uninstall":
            return _cmd_uninstall(args.package)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
