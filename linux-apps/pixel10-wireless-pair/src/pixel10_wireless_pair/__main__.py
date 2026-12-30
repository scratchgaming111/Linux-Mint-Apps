"""CLI and desktop entry point for Pixel 10 Wireless Pair."""

from __future__ import annotations

import argparse
import sys
import threading

from . import __app_name__, __version__
from .adb_client import (
    ActionResult,
    DiscoveredService,
    QrMdnsWatcher,
    connect_pixel10,
    discover_services,
    find_adb,
    find_avahi_tool,
    get_adb_version,
    is_avahi_daemon_active,
    list_devices,
    pair_and_verify,
)
from .config import load_config, save_config
from .device_filter import evaluate_mdns_service
from .parser import normalize_pairing_code, parse_endpoint
from .qr_pairing import format_qr_ascii, generate_pairing_session


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pixel10-wireless-pair",
        description=f"{__app_name__} v{__version__} — Pair Google Pixel 10 only via QR code or 6-digit code.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--qr",
        action="store_true",
        help="Show a QR code in the terminal and wait to pair Google Pixel 10.",
    )
    mode.add_argument(
        "--pair",
        nargs=2,
        metavar=("IP:PORT", "CODE"),
        help="Pair Google Pixel 10 using pairing IP:port and 6-digit code.",
    )
    mode.add_argument(
        "--scan",
        action="store_true",
        help="Scan local Wi-Fi for wireless debugging services and show Pixel 10 filter status.",
    )
    mode.add_argument(
        "--connect",
        action="store_true",
        help="Auto-discover and connect to Google Pixel 10.",
    )
    mode.add_argument(
        "--status",
        action="store_true",
        help="Show environment status and attached ADB devices.",
    )
    return parser


def _print_result(res: ActionResult) -> int:
    for line in res.logs:
        print(line)
    print(res.message)
    if res.hint:
        print(f"Hint: {res.hint}")
    return 0 if res.ok else 1


def _run_qr_cli() -> int:
    cfg = load_config()
    session = generate_pairing_session()
    print(f"{__app_name__} — Google Pixel 10 QR Pairing")
    print("On your Google Pixel 10: Settings -> Developer options -> Wireless debugging -> Pair device with QR code\n")
    print(format_qr_ascii(session.payload))
    print(f"Session: {session.service_name}")
    print(f"Payload: {session.payload}")
    print("Waiting for Google Pixel 10 to scan (Ctrl+C to cancel)...")

    done = threading.Event()
    holder: dict[str, DiscoveredService | str] = {}

    watcher = QrMdnsWatcher(
        service_name=session.service_name,
        on_match=lambda svc: (holder.setdefault("svc", svc), done.set()),
        on_error=lambda err: (holder.setdefault("err", err), done.set()),
    )
    watcher.start()
    try:
        done.wait()
    except KeyboardInterrupt:
        watcher.stop()
        print("\nCancelled.")
        return 130
    watcher.stop()

    if "err" in holder:
        print(f"Error: {holder['err']}", file=sys.stderr)
        return 1

    svc = holder["svc"]
    assert isinstance(svc, DiscoveredService)
    target_host = svc.address or svc.hostname
    print(f"QR scanned by {svc.hostname or target_host}:{svc.port}. Verifying Google Pixel 10...")
    res = pair_and_verify(
        target_host=target_host,
        port=svc.port,
        pairing_code=session.password,
        cfg=cfg,
        is_qr_password=True,
        hostname=svc.hostname,
        txt=svc.txt,
    )
    if res.ok:
        cfg.record_verified_pixel10(
            hostname=res.hostname,
            ip=res.resolved_ip,
            connect_port=res.connect_port,
            serial=res.device_serial_id,
        )
        save_config(cfg)
    return _print_result(res)


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    cfg = load_config()

    if args.qr:
        return _run_qr_cli()

    if args.pair:
        addr_raw, code_raw = args.pair
        try:
            endpoint = parse_endpoint(addr_raw, require_port=True)
            code = normalize_pairing_code(code_raw)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        res = pair_and_verify(
            target_host=endpoint.host,
            port=endpoint.port or 0,
            pairing_code=code,
            cfg=cfg,
            is_qr_password=False,
            hostname=endpoint.host if not endpoint.is_ip else "",
        )
        if res.ok:
            cfg.record_verified_pixel10(
                hostname=res.hostname,
                ip=res.resolved_ip,
                connect_port=res.connect_port,
                serial=res.device_serial_id,
            )
            save_config(cfg)
        return _print_result(res)

    if args.scan:
        services, logs, hint = discover_services(timeout=5)
        for line in logs:
            print(line)
        if hint:
            print(f"Hint: {hint}")
        if not services:
            print("No wireless debugging services discovered.")
            return 0
        for svc in services:
            decision = evaluate_mdns_service(
                hostname=svc.hostname,
                address=svc.address,
                txt=svc.txt,
                expected_hostname=cfg.expected_hostname,
                known_serial=cfg.last_serial,
                peer_services=services,
            )
            tag = "PAIR" if svc.is_pairing else "CONN"
            ep = svc.ip_endpoint or svc.mdns_endpoint
            print(f"[{decision.status.upper():7}] [{tag}] {ep}  {svc.hostname}  — {decision.reason}")
        return 0

    if args.connect:
        res = connect_pixel10(cfg)
        if res.ok:
            cfg.record_verified_pixel10(
                hostname=res.hostname,
                ip=res.resolved_ip,
                connect_port=res.connect_port,
                serial=res.device_serial_id,
            )
            save_config(cfg)
        return _print_result(res)

    if args.status:
        adb_bin = find_adb()
        adb_ver = get_adb_version(adb_bin) if adb_bin else ""
        adb_display = f"{adb_bin} ({adb_ver})" if adb_bin and adb_ver else (adb_bin or "MISSING")
        print(f"adb:          {adb_display}")
        print(f"avahi-browse: {find_avahi_tool('avahi-browse') or 'MISSING'}")
        print(f"avahi-daemon: {'active' if is_avahi_daemon_active() else 'inactive'}")
        print(f"expected:     {cfg.expected_hostname or '(unset)'}")
        devices, _, _ = list_devices()
        print(f"devices:      {len(devices)}")
        for d in devices:
            print(f"  - {d.serial} ({d.state}) model={d.model or 'unknown'}")
        return 0

    from .ui import run_gui

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
