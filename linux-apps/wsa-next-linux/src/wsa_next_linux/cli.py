"""Command-line interface for WSA-Next Linux (mirrors upstream WSA-Next.exe + Linux upgrades)."""

from __future__ import annotations

import argparse
import json
import signal
import sys
import time
from pathlib import Path

from . import APP_TITLE, UPSTREAM_VERSION, __version__
from .apk import extract_apk_icon, inspect_apk
from .backend_detect import detect_host, format_doctor_report
from .backends import AdbBackend, QemuKvmBackend, WaydroidBackend
from .bridges.biometrics import LinuxAuthenticator
from .bridges.host import BridgeHost
from .config import Settings, default_icons_dir, load_settings, save_settings
from .core.backup import create_backup, list_backups, restore_backup, verify_backup
from .core.google_play import refresh_google_play_check, register_google_play
from .core.keymap_profiles import list_profiles, load_profile
from .core.root_tools import (
    find_kernelsu_next,
    find_latest_magisk,
    store_root_apk,
    verified_root_apk,
)
from .desktop_integration import (
    create_app_shortcut,
    is_default_apk_handler,
    list_app_shortcuts,
    query_default_apk_handler,
    register_apk_file_handler,
    remove_app_shortcut,
)
from .downloader import download_and_install_components
from .manifest import fetch_manifest, human_bytes
from .protocols import ALL_PORTS


def _select_backend(settings: Settings):
    choice = settings.backend
    if choice == "auto":
        choice = detect_host().recommended_backend
    if choice == "qemu-kvm":
        return QemuKvmBackend(settings)
    if choice == "waydroid":
        return WaydroidBackend()
    return AdbBackend(target=settings.adb_target)


def cmd_doctor(args: argparse.Namespace) -> int:
    caps = detect_host()
    if args.json:
        print(json.dumps(caps.__dict__, indent=2))
    else:
        print(f"{APP_TITLE} v{__version__} (upstream WSA-Next {UPSTREAM_VERSION})")
        print(format_doctor_report(caps))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    settings = load_settings()
    backend = _select_backend(settings)
    st = backend.status()
    payload = {
        "version": __version__,
        "upstream_version": UPSTREAM_VERSION,
        "backend": st.__dict__,
        "variant": settings.variant,
        "source": settings.source,
        "manifest_url": settings.manifest_url(),
        "install_dir": settings.install_dir,
        "shortcuts_count": len(list_app_shortcuts()),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"{APP_TITLE} v{__version__} — backend: {st.name}")
        print(f"  Available: {'yes' if st.available else 'no'}")
        print(f"  Running:   {'yes' if st.running else 'no'}")
        print(f"  Detail:    {st.detail}")
        print(f"  Variant:   {settings.variant} (source: {settings.source})")
        print(f"  Install:   {settings.install_dir}")
        print(f"  Shortcuts: {payload['shortcuts_count']} .desktop launcher(s)")
    return 0


def cmd_ports(_args: argparse.Namespace) -> int:
    print(f"{'CODE':<6} {'HEX PORT':<12} DESCRIPTION")
    print("-" * 64)
    for code, (port, desc) in ALL_PORTS.items():
        print(f"{code:<6} 0x{port:08X}   {desc}")
    return 0


def cmd_fetch_manifest(args: argparse.Namespace) -> int:
    settings = load_settings()
    url = args.url or settings.manifest_url()
    manifest = fetch_manifest(url, allow_other_arch=args.any_arch)
    no_gapps = args.nogapps or (settings.variant == "nogapps")
    if args.json:
        comps = manifest.components_for(no_gapps=no_gapps, linux_only=not args.include_windows)
        print(
            json.dumps(
                {
                    "name": manifest.name,
                    "version": manifest.version,
                    "android": manifest.android,
                    "arch": manifest.arch,
                    "variant": "NoGApps" if no_gapps else "Google Play",
                    "has_nogapps": manifest.has_nogapps(),
                    "kernelsu": manifest.kernelsu.__dict__ if manifest.kernelsu else None,
                    "components": [c.__dict__ for c in comps],
                },
                indent=2,
            )
        )
        return 0

    print(f"{manifest.name} {manifest.version} — {manifest.android} ({manifest.arch})")
    print(f"Source:   {manifest.source}")
    print(f"NoGApps:  {'available' if manifest.has_nogapps() else 'no'}")
    if manifest.kernelsu:
        print(f"KernelSU: {manifest.kernelsu.tag} (code {manifest.kernelsu.version})")
    print(f"Variant:  {'NoGApps' if no_gapps else 'Google Play'}")
    print()
    comps = manifest.components_for(no_gapps=no_gapps, linux_only=not args.include_windows)
    print(f"{'ID':<12} {'KIND':<8} {'PACKED':<10} {'UNPACKED':<10} TARGET")
    print("-" * 70)
    for c in comps:
        print(f"{c.id:<12} {c.kind:<8} {human_bytes(c.packed_size):<10} {human_bytes(c.size):<10} {c.target}")
    print("-" * 70)
    print(
        f"Total (Linux images): {human_bytes(manifest.total_packed_bytes(no_gapps=no_gapps))} packed / "
        f"{human_bytes(manifest.total_unpacked_bytes(no_gapps=no_gapps))} unpacked"
    )
    return 0


def cmd_download(args: argparse.Namespace) -> int:
    settings = load_settings()
    url = args.url or settings.manifest_url()
    no_gapps = args.nogapps or (settings.variant == "nogapps")
    only_ids = set(args.component) if args.component else None
    manifest = fetch_manifest(url, allow_other_arch=args.any_arch)
    install_dir = Path(args.dest or settings.install_dir)

    def log(msg: str) -> None:
        print(msg, flush=True)

    paths = download_and_install_components(
        manifest,
        install_dir,
        no_gapps=no_gapps,
        include_windows=args.include_windows,
        only_ids=only_ids,
        convert_vhdx_to_qcow2=args.convert_qcow2,
        log=log,
    )
    print(f"Installed {len(paths)} component(s) into {install_dir}")
    return 0


def cmd_inspect_apk(args: argparse.Namespace) -> int:
    info = inspect_apk(args.apk)
    if args.json:
        print(
            json.dumps(
                {
                    **info.__dict__,
                    "path": str(info.path),
                    "display_name": info.display_name,
                },
                indent=2,
            )
        )
        return 0
    print(f"File:       {info.path}")
    print(f"Size:       {human_bytes(info.file_size)}")
    print(f"SHA-256:    {info.sha256}")
    print(f"Package:    {info.package or '(unknown)'}")
    print(f"Label:      {info.display_name}")
    print(f"Version:    {info.version_name} (code {info.version_code})")
    print(f"SDK:        min={info.min_sdk} target={info.target_sdk}")
    print(f"Activity:   {info.launchable_activity or '(none found)'}")
    print(f"ABIs:       {', '.join(info.abis) if info.abis else 'pure Java/Kotlin'}")
    print(f"DEX files:  {info.dex_count}")
    print(f"Icon:       {info.icon_entry or '(none)'}")
    if info.permissions:
        print(f"Permissions ({len(info.permissions)}):")
        for p in info.permissions[:15]:
            print(f"  - {p}")
    return 0


def cmd_install_apk(args: argparse.Namespace) -> int:
    settings = load_settings()
    apk_path = Path(args.apk)
    info = inspect_apk(apk_path)
    backend = _select_backend(settings)
    ok, msg = backend.install_apk(apk_path)
    print(msg)
    if ok and (args.shortcut or settings.auto_create_shortcut_on_install) and info.package:
        icon_file = None
        if info.icon_entry:
            icon_file = extract_apk_icon(
                apk_path,
                default_icons_dir() / f"wsa-next-{info.package}.png",
            )
        sc = create_app_shortcut(
            info.package,
            info.display_name,
            activity=info.launchable_activity,
            icon_source=icon_file,
        )
        print(f"Created desktop launcher: {sc.desktop_file}")
    return 0 if ok else 1


def cmd_launch(args: argparse.Namespace) -> int:
    settings = load_settings()
    backend = _select_backend(settings)
    ok, msg = backend.launch_app(args.package, activity=args.activity or "")
    print(msg)
    return 0 if ok else 1


def cmd_shortcuts(args: argparse.Namespace) -> int:
    if args.action == "list":
        items = list_app_shortcuts()
        if not items:
            print("No WSA-Next Linux .desktop shortcuts found.")
            return 0
        for sc in items:
            print(f"{sc.name} ({sc.package}) -> {sc.desktop_file}")
        return 0
    if args.action == "remove":
        if not args.package:
            print("Error: --package required for remove", file=sys.stderr)
            return 1
        removed = remove_app_shortcut(args.package)
        print(f"Removed shortcut for {args.package}" if removed else f"No shortcut found for {args.package}")
        return 0 if removed else 1
    if args.action == "add":
        if not args.package:
            print("Error: --package required for add", file=sys.stderr)
            return 1
        sc = create_app_shortcut(
            args.package,
            args.name or args.package,
            activity=args.activity or "",
            icon_source=Path(args.icon) if args.icon else None,
        )
        print(f"Created: {sc.desktop_file}")
        return 0
    return 1


def cmd_vm(args: argparse.Namespace) -> int:
    settings = load_settings()
    qemu = QemuKvmBackend(settings)
    if args.action == "command":
        print(" ".join(qemu.build_command()))
        return 0
    if args.action == "convert":
        converted = qemu.convert_vhdx_disks()
        print(f"Converted {len(converted)} disk(s).")
        for p in converted:
            print(f"  -> {p}")
        return 0
    backend = _select_backend(settings)
    if args.action == "start":
        ok, msg = backend.start()
        print(msg)
        return 0 if ok else 1
    if args.action == "stop":
        ok, msg = backend.stop()
        print(msg)
        return 0 if ok else 1
    return 1


def cmd_bridge(args: argparse.Namespace) -> int:
    settings = load_settings()
    if args.transport:
        settings.bridge_transport = args.transport
    if args.enable_all:
        settings.biometrics_enabled = True
        settings.elevation_enabled = True
        settings.bridge_registration_enabled = True
        settings.bridge_wifi_enabled = True
        settings.bridge_proxy_enabled = True
    host = BridgeHost(settings, log=lambda m: print(m, flush=True))
    started = host.start()
    if not started:
        print("No bridge sockets could be started.", file=sys.stderr)
        return 1

    stop = False

    def _handle(_sig, _frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _handle)
    signal.signal(signal.SIGTERM, _handle)
    print(f"Running {len(started)} bridge listener(s). Press Ctrl+C to stop.")
    if args.duration and args.duration > 0:
        time.sleep(args.duration)
    else:
        while not stop:
            time.sleep(0.25)
    host.stop()
    return 0


def cmd_hello(args: argparse.Namespace) -> int:
    settings = load_settings()
    auth = LinuxAuthenticator(
        backend=settings.biometrics_backend,
        remember_mode=settings.remember_auth_mode,
    )
    if args.check:
        avail = auth.is_available()
        print(f"Linux auth bridge ({settings.biometrics_backend}): {'READY' if avail else 'NOT AVAILABLE'}")
        return 0 if avail else 1
    if args.test:
        res = auth.verify("WSA-Next Linux authentication test")
        print(f"Result: {res.name}")
        return 0 if res.name == "VERIFIED" else 1
    if args.remember:
        settings.remember_auth_mode = args.remember
        save_settings(settings)
        print(f"Remember auth mode set to: {args.remember}")
        return 0
    return 0


def cmd_elevation(args: argparse.Namespace) -> int:
    settings = load_settings()
    target = args.mode
    if target == "on":
        settings.elevation_enabled = True
    elif target == "off":
        settings.elevation_enabled = False
    elif target == "su-on":
        settings.elevation_enabled = True
        settings.elevation_su_enabled = True
    elif target == "su-off":
        settings.elevation_su_enabled = False
    elif target == "magisk-on":
        settings.elevation_enabled = True
        settings.magisk_enabled = True
        settings.kernelsu_enabled = False
    elif target == "magisk-off":
        settings.magisk_enabled = False
    elif target == "kernelsu-on":
        settings.elevation_enabled = True
        settings.kernelsu_enabled = True
        settings.magisk_enabled = False
    elif target == "kernelsu-off":
        settings.kernelsu_enabled = False
    save_settings(settings)
    print(
        f"Elevation={settings.elevation_enabled} su={settings.elevation_su_enabled} "
        f"magisk={settings.magisk_enabled} kernelsu={settings.kernelsu_enabled}"
    )
    return 0


def cmd_root_tool(args: argparse.Namespace) -> int:
    settings = load_settings()
    install_dir = Path(settings.install_dir)
    if args.tool == "magisk":
        if args.action == "check":
            src = find_latest_magisk()
            print(f"Latest Magisk: {src.version} ({human_bytes(src.size)})\n  {src.url}")
            return 0
        if args.action == "download":
            src = find_latest_magisk()
            out = store_root_apk(src, install_dir)
            print(f"Stored verified Magisk APK: {out}")
            return 0
        p = verified_root_apk("magisk", install_dir)
        print(f"Stored Magisk: {p}" if p else "No verified Magisk APK stored.")
        return 0
    if args.tool == "kernelsu":
        if args.action == "check":
            tag = args.tag
            if not tag:
                m = fetch_manifest(settings.manifest_url())
                tag = m.kernelsu.tag if m.kernelsu else ""
            if not tag:
                print("No KernelSU-Next tag available.", file=sys.stderr)
                return 1
            src = find_kernelsu_next(tag)
            print(f"KernelSU-Next: {src.version} ({human_bytes(src.size)})\n  {src.url}")
            return 0
        if args.action == "download":
            tag = args.tag
            if not tag:
                m = fetch_manifest(settings.manifest_url())
                tag = m.kernelsu.tag if m.kernelsu else ""
            if not tag:
                print("No KernelSU-Next tag available.", file=sys.stderr)
                return 1
            src = find_kernelsu_next(tag)
            out = store_root_apk(src, install_dir)
            print(f"Stored verified KernelSU-Next APK: {out}")
            return 0
        p = verified_root_apk("kernelsu-next", install_dir)
        print(f"Stored KernelSU-Next: {p}" if p else "No verified KernelSU-Next APK stored.")
        return 0
    return 1


def cmd_register(args: argparse.Namespace) -> int:
    settings = load_settings()
    ok, msg = register_google_play(settings, android_id=args.id, open_browser=not args.no_browser)
    print(msg)
    return 0 if ok else 1


def cmd_refresh_google_play(_args: argparse.Namespace) -> int:
    settings = load_settings()
    ok, msg = refresh_google_play_check(settings)
    print(msg)
    return 0 if ok else 1


def cmd_backup(args: argparse.Namespace) -> int:
    settings = load_settings()
    install_dir = Path(settings.install_dir)
    backup_dir = Path(settings.backup_dir)
    if args.action == "create":
        info = create_backup(install_dir, backup_dir, label=args.label or "")
        print(f"Created backup: {info.archive} ({human_bytes(info.size_bytes)}, sha256={info.sha256[:16]}...)")
        return 0
    if args.action == "list":
        items = list_backups(backup_dir)
        if not items:
            print("No backups found.")
            return 0
        for b in items:
            print(f"{b.created_utc}  {human_bytes(b.size_bytes):<10}  {b.archive.name}")
        return 0
    if args.action == "verify":
        if not args.archive:
            print("Error: --archive required", file=sys.stderr)
            return 1
        ok, msg = verify_backup(Path(args.archive))
        print(msg)
        return 0 if ok else 1
    if args.action == "restore":
        if not args.archive:
            print("Error: --archive required", file=sys.stderr)
            return 1
        restore_backup(Path(args.archive), install_dir)
        print(f"Restored {args.archive} into {install_dir}")
        return 0
    return 1


def cmd_keymap(args: argparse.Namespace) -> int:
    if args.action == "list":
        for prof in list_profiles():
            print(f"{prof.name:<16} ({len(prof.bindings)} bindings) — {prof.description}")
        return 0
    if args.action == "show":
        prof = load_profile(args.profile or "fps-wasd")
        print(f"{prof.name}: {prof.description}")
        for b in prof.bindings:
            print(f"  {b.key:<8} -> slot {b.slot} ({b.x:.2f}, {b.y:.2f})  {b.label}")
        return 0
    return 1


def cmd_open_apk(args: argparse.Namespace) -> int:
    from .gui.apk_dialog import launch_apk_dialog

    return launch_apk_dialog(args.apk)


def cmd_set_apk_handler(args: argparse.Namespace) -> int:
    ok, path, msg = register_apk_file_handler(set_default=not args.no_default)
    print(msg)
    if args.no_default:
        print(f"Handler file: {path}")
    return 0 if ok else 1


def cmd_apk_handler_status(_args: argparse.Namespace) -> int:
    current = query_default_apk_handler() or "(none)"
    active = is_default_apk_handler()
    print(f"Default .apk handler: {current} ({'WSA-Next Linux' if active else 'other'})")
    return 0


def cmd_gui(_args: argparse.Namespace) -> int:
    from .gui.main_window import launch_gui

    return launch_gui()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wsa-next-linux",
        description=f"{APP_TITLE} v{__version__} — Linux edition & upgrade of wesmar/wsa-next ({UPSTREAM_VERSION})",
    )
    parser.add_argument("--version", action="version", version=f"{APP_TITLE} {__version__}")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("doctor", help="Inspect Linux host virtualization, vsock, and bridge tools")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("status", help="Show current backend and installation status")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("ports", help="List all upstream WSA-Next vsock protocol ports")
    p.set_defaults(func=cmd_ports)

    p = sub.add_parser("fetch-manifest", help="Fetch and validate upstream Android 15 release manifest")
    p.add_argument("--url", help="Override manifest URL")
    p.add_argument("--nogapps", action="store_true")
    p.add_argument("--include-windows", action="store_true")
    p.add_argument("--any-arch", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_fetch_manifest)

    p = sub.add_parser("download", help="Download, verify, and unpack Android 15 components")
    p.add_argument("--url")
    p.add_argument("--dest")
    p.add_argument("--nogapps", action="store_true")
    p.add_argument("--include-windows", action="store_true")
    p.add_argument("--convert-qcow2", action="store_true")
    p.add_argument("--any-arch", action="store_true")
    p.add_argument("--component", action="append", help="Download only specific component id(s)")
    p.set_defaults(func=cmd_download)

    p = sub.add_parser("inspect-apk", help="Inspect APK manifest, ABIs, permissions, and icon")
    p.add_argument("apk")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_inspect_apk)

    p = sub.add_parser("install-apk", help="Install an APK and optionally create a .desktop launcher")
    p.add_argument("apk")
    p.add_argument("--shortcut", action="store_true")
    p.set_defaults(func=cmd_install_apk)

    p = sub.add_parser("launch", help="Launch an installed Android app")
    p.add_argument("package")
    p.add_argument("--activity")
    p.set_defaults(func=cmd_launch)

    p = sub.add_parser("shortcuts", help="Manage Linux .desktop launchers for Android apps")
    p.add_argument("action", choices=["list", "add", "remove"])
    p.add_argument("--package")
    p.add_argument("--name")
    p.add_argument("--activity")
    p.add_argument("--icon")
    p.set_defaults(func=cmd_shortcuts)

    p = sub.add_parser("vm", help="Control the Android VM/runtime backend")
    p.add_argument("action", choices=["start", "stop", "command", "convert"])
    p.set_defaults(func=cmd_vm)

    p = sub.add_parser("bridge", help="Run the Linux vsock/Unix/TCP bridge daemon")
    p.add_argument("--transport", choices=["vsock", "unix", "tcp"])
    p.add_argument("--enable-all", action="store_true")
    p.add_argument("--duration", type=float, default=0.0)
    p.set_defaults(func=cmd_bridge)

    p = sub.add_parser("hello", help="Check or test Linux biometrics/Polkit authentication bridge")
    p.add_argument("--check", action="store_true")
    p.add_argument("--test", action="store_true")
    p.add_argument("--remember", choices=["off", "5", "30", "lock"])
    p.set_defaults(func=cmd_hello)

    p = sub.add_parser("elevation", help="Configure root elevation modes (0 / su / Magisk / KernelSU-Next)")
    p.add_argument(
        "mode",
        choices=["on", "off", "su-on", "su-off", "magisk-on", "magisk-off", "kernelsu-on", "kernelsu-off"],
    )
    p.set_defaults(func=cmd_elevation)

    p = sub.add_parser("magisk", help="Inspect/download official Magisk APK")
    p.add_argument("action", choices=["status", "check", "download"])
    p.set_defaults(func=cmd_root_tool, tool="magisk", tag="")

    p = sub.add_parser("kernelsu", help="Inspect/download official KernelSU-Next manager APK")
    p.add_argument("action", choices=["status", "check", "download"])
    p.add_argument("--tag", default="")
    p.set_defaults(func=cmd_root_tool, tool="kernelsu")

    p = sub.add_parser("register", help="Register device GSF ID with Google Play")
    p.add_argument("--id")
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(func=cmd_register)

    p = sub.add_parser("refresh-google-play", help="Clear cached Play certification status & re-check")
    p.set_defaults(func=cmd_refresh_google_play)

    p = sub.add_parser("backup", help="Back up, list, verify, or restore Android userdata")
    p.add_argument("action", choices=["create", "list", "verify", "restore"])
    p.add_argument("--label")
    p.add_argument("--archive")
    p.set_defaults(func=cmd_backup)

    p = sub.add_parser("keymap", help="List or inspect keymapper touch profiles")
    p.add_argument("action", choices=["list", "show"])
    p.add_argument("--profile")
    p.set_defaults(func=cmd_keymap)

    p = sub.add_parser("open-apk", help="Open the graphical APK installer dialog (used on double-click)")
    p.add_argument("apk")
    p.set_defaults(func=cmd_open_apk)

    p = sub.add_parser("set-apk-handler", help="Register WSA-Next Linux as default handler for .apk files")
    p.add_argument("--no-default", action="store_true", help="Write handler entry without changing default MIME app")
    p.set_defaults(func=cmd_set_apk_handler)

    p = sub.add_parser("apk-handler-status", help="Show the current default handler for .apk files")
    p.set_defaults(func=cmd_apk_handler_status)

    p = sub.add_parser("gui", help="Launch the TokyoNight-Sapphire PyQt6 desktop app")
    p.set_defaults(func=cmd_gui)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        return cmd_gui(args)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
