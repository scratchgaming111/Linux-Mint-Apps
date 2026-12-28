"""CLI and GUI entry point for pixel-watch-connect."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .adb_client import (
    connect_target,
    disconnect_target,
    discover_services,
    list_devices,
    pair_target,
    resolve_mdns,
)
from .config import load_config, save_config
from .parser import parse_endpoint


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pixel-watch-connect",
        description="Wireless ADB connector for Google Pixel Watch 5 & Google Pixel 10 (mDNS hostname & IP:port GUI/CLI).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--profiles",
        action="store_true",
        help="List saved device profiles (e.g. Google Pixel Watch 5, Google Pixel 10).",
    )
    parser.add_argument(
        "--device",
        metavar="NAME",
        help="Connect to a saved device profile by name (e.g. 'pixel 10', 'watch').",
    )
    parser.add_argument(
        "--use-ip",
        action="store_true",
        help="When used with --device, connect directly via the profile's saved IPv4:port.",
    )
    parser.add_argument(
        "--connect",
        metavar="HOST:PORT",
        help="Connect via mDNS hostname or IP (e.g. Android_8Y5S1W6P.local:37625 or 192.168.0.102:37625).",
    )
    parser.add_argument(
        "--pair",
        nargs=2,
        metavar=("HOST:PORT", "CODE"),
        help="Pair using Wireless debugging pairing host:port and 6-digit code.",
    )
    parser.add_argument(
        "--resolve",
        metavar="HOST",
        help="Resolve an mDNS hostname (e.g. Android_1ME5AXEE.local) to an IP address.",
    )
    parser.add_argument(
        "--discover",
        action="store_true",
        help="Scan local network for _adb-tls-connect._tcp and _adb-tls-pairing._tcp via Avahi.",
    )
    parser.add_argument(
        "--devices",
        action="store_true",
        help="List currently connected ADB devices.",
    )
    parser.add_argument(
        "--disconnect",
        nargs="?",
        const="",
        metavar="SERIAL",
        help="Disconnect a specific device serial, or all wireless devices if omitted.",
    )
    parser.add_argument(
        "--no-auto-resolve",
        action="store_true",
        help="Do not pre-resolve .local hostnames to IPv4 before calling adb.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    auto_resolve = not args.no_auto_resolve

    if args.resolve:
        try:
            endpoint = parse_endpoint(args.resolve, require_port=False, append_local_if_bare=True)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        ip, logs = resolve_mdns(endpoint.host)
        for line in logs:
            print(line, file=sys.stderr)
        if ip:
            print(endpoint.format(override_host=ip))
            return 0
        print(f"ERROR: Could not resolve {endpoint.host}", file=sys.stderr)
        return 1

    if args.discover:
        services, logs, hint = discover_services()
        for svc in services:
            kind = "PAIR" if svc.is_pairing else "CONNECT"
            print(f"[{kind}] {svc.mdns_endpoint or '-'}  {svc.ip_endpoint or '-'}  ({svc.protocol})  {svc.instance_name}")
        if not services:
            for line in logs:
                print(line, file=sys.stderr)
            if hint:
                print(f"TIP: {hint}", file=sys.stderr)
            return 1
        return 0

    if args.devices:
        devices, _logs, hint = list_devices()
        for dev in devices:
            model = f" ({dev.model})" if dev.model else ""
            print(f"{dev.serial}\t{dev.state}{model}")
        if not devices and hint:
            print(f"TIP: {hint}", file=sys.stderr)
        return 0

    if args.disconnect is not None:
        serial = args.disconnect or None
        res = disconnect_target(serial)
        print(res.message)
        return 0 if res.ok else 1

    if args.pair:
        host_port, code = args.pair
        try:
            endpoint = parse_endpoint(host_port, require_port=True, append_local_if_bare=True)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        res = pair_target(endpoint, code, auto_resolve_mdns=auto_resolve)
        for line in res.logs:
            print(line)
        print(res.message)
        if res.hint:
            print(f"TIP: {res.hint}", file=sys.stderr)
        if res.ok:
            cfg = load_config()
            cfg.last_pair_addr = endpoint.format()
            save_config(cfg)
        return 0 if res.ok else 1

    if args.profiles:
        cfg = load_config()
        if not cfg.profiles:
            print("No saved device profiles.")
            return 0
        for prof in cfg.profiles:
            marker = "*" if prof.name.lower() == cfg.active_profile.lower() else " "
            print(f"{marker} {prof.name}\tmDNS={prof.mdns or '-'}\tIP={prof.ip or '-'}")
        return 0

    if args.device:
        cfg = load_config()
        prof = cfg.match_profile(args.device)
        if prof is None:
            names = ", ".join(p.name for p in cfg.profiles) or "(none)"
            print(f"ERROR: No matching device profile for '{args.device}'. Available: {names}", file=sys.stderr)
            return 2
        raw_target = prof.ip if (args.use_ip and prof.ip) else (prof.mdns or prof.ip)
        if not raw_target:
            print(f"ERROR: Profile '{prof.name}' has no saved mDNS or IP address.", file=sys.stderr)
            return 2
        try:
            endpoint = parse_endpoint(raw_target, require_port=True, append_local_if_bare=True)
        except ValueError as exc:
            print(f"ERROR: Invalid saved endpoint '{raw_target}' for {prof.name}: {exc}", file=sys.stderr)
            return 2
        res = connect_target(endpoint, auto_resolve_mdns=auto_resolve)
        for line in res.logs:
            print(line)
        print(res.message)
        if res.hint:
            print(f"TIP: {res.hint}", file=sys.stderr)
        if res.ok:
            cfg.active_profile = prof.name
            cfg.record(
                endpoint.format(),
                "mdns" if endpoint.is_mdns else "ip",
                resolved_ip=res.resolved_ip,
                device_name=prof.name,
            )
            save_config(cfg)
        return 0 if res.ok else 1

    if args.connect:
        try:
            endpoint = parse_endpoint(args.connect, require_port=True, append_local_if_bare=True)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        res = connect_target(endpoint, auto_resolve_mdns=auto_resolve)
        for line in res.logs:
            print(line)
        print(res.message)
        if res.hint:
            print(f"TIP: {res.hint}", file=sys.stderr)
        if res.ok:
            cfg = load_config()
            cfg.record(endpoint.format(), "mdns" if endpoint.is_mdns else "ip", resolved_ip=res.resolved_ip)
            save_config(cfg)
        return 0 if res.ok else 1

    # Default: launch GTK 3 GUI
    from .ui import run_gui

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
