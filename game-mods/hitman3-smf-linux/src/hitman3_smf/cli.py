from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .detector import Hitman3Install, detect_wine_runtime, inspect_hitman3_dir, scan_all_installations
from .smf_bridge import launch_mod_manager, provision_smf_workspace, run_deploy_cli


def _pick_install(custom_path: str | None) -> Hitman3Install | None:
    if custom_path:
        return inspect_hitman3_dir(Path(custom_path), source="custom")
    installs = scan_all_installations()
    return installs[0] if installs else None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hitman3-smf",
        description="Detect full HITMAN 3 installations on Linux Mint and launch Simple Mod Framework.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    sub = parser.add_subparsers(dest="command")

    gui_cmd = sub.add_parser("gui", help="Open the GTK 3 detector & launcher window (default)")
    gui_cmd.add_argument("--no-auto", action="store_true", help="Do not auto-launch Mod Manager on startup")

    detect_cmd = sub.add_parser("detect", help="Detect HITMAN 3 installations and verify completeness")
    detect_cmd.add_argument("--path", help="Inspect a specific HITMAN 3 directory")
    detect_cmd.add_argument("--json", action="store_true", help="Print detection results as JSON")

    open_cmd = sub.add_parser("open", help="Verify full HITMAN 3 install and open Simple Mod Framework")
    open_cmd.add_argument("--path", help="Use a specific HITMAN 3 directory")
    open_cmd.add_argument("--mod", action="append", default=[], help="Queue a .zip/.7z/.rar/.rpkg mod file to install")
    open_cmd.add_argument("--no-mods-page", action="store_true", help="Open SMF home screen instead of Mod List")
    open_cmd.add_argument("--wait", action="store_true", help="Wait for Mod Manager window to close")

    deploy_cmd = sub.add_parser("deploy", help="Run Simple Mod Framework Deploy in terminal")
    deploy_cmd.add_argument("--path", help="Use a specific HITMAN 3 directory")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cmd = args.command or "gui"

    if cmd == "gui":
        from .gui import run_gui

        return run_gui(no_auto=getattr(args, "no_auto", False))

    if cmd == "detect":
        installs = (
            [inspect_hitman3_dir(Path(args.path), source="custom")]
            if args.path
            else scan_all_installations()
        )
        wine_info = detect_wine_runtime()
        if args.json:
            payload = {
                "installations": [inst.to_dict() for inst in installs],
                "wine_runtime": {
                    "available": wine_info.available,
                    "kind": wine_info.kind,
                    "name": wine_info.name,
                    "wine_bin": wine_info.wine_bin,
                    "seven_zip_bin": wine_info.seven_zip_bin,
                },
            }
            print(json.dumps(payload, indent=2))
            return 0 if any(i.is_full_install for i in installs) else 1

        if not installs:
            print("No HITMAN 3 installation found.", file=sys.stderr)
            return 1

        for inst in installs:
            status = "FULL" if inst.is_full_install else "INCOMPLETE"
            print(f"[{status}] {inst.game_dir} ({inst.source}, {inst.platform_name})")
            for chk in inst.checks:
                mark = "PASS" if chk.passed else "FAIL"
                print(f"  - [{mark}] {chk.name}: {chk.detail}")
        print(
            f"Tool Runner: {wine_info.name} ({wine_info.wine_bin or 'missing'}), "
            f"7z: {wine_info.seven_zip_bin or 'missing'}"
        )
        return 0 if any(i.is_full_install for i in installs) else 1

    if cmd == "open":
        inst = _pick_install(args.path)
        if not inst:
            print("Error: No HITMAN 3 installation detected.", file=sys.stderr)
            return 1
        if not inst.is_full_install:
            print(
                f"Error: Installation at {inst.game_dir} is not a full HITMAN 3 install: "
                + "; ".join(inst.missing_reasons),
                file=sys.stderr,
            )
            return 1
        provision_smf_workspace(inst)
        launch_mod_manager(
            inst,
            mod_files=args.mod,
            open_mods=not args.no_mods_page,
            wait=args.wait,
        )
        return 0

    if cmd == "deploy":
        inst = _pick_install(args.path)
        if not inst or not inst.is_full_install:
            print("Error: No full HITMAN 3 installation detected.", file=sys.stderr)
            return 1
        return run_deploy_cli(inst)

    parser.print_help()
    return 1
