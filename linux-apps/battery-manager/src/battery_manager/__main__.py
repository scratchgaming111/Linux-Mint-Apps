"""CLI, daemon, and GUI entrypoint for Battery Health Manager."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .config import THRESHOLD_PRESETS, AppConfig, clamp_threshold
from .controller import (
    evaluate_health_recommendations,
    get_power_profile_state,
    set_charge_threshold,
    set_power_profile,
)
from .daemon import BatteryDaemon
from .storage import BatteryStorage
from .sysfs import read_power_snapshot


def _format_eta(minutes: int | None) -> str:
    if minutes is None:
        return "—"
    hours, mins = divmod(minutes, 60)
    return f"{hours}h {mins:02d}m" if hours else f"{mins}m"


def _cmd_status(as_json: bool) -> int:
    cfg = AppConfig.load()
    snapshot = read_power_snapshot(preferred_battery=cfg.preferred_battery)
    profile_state = get_power_profile_state()
    recs = evaluate_health_recommendations(snapshot.primary_battery, snapshot.ac_online)

    if as_json:
        payload = snapshot.to_dict()
        payload["power_profile"] = {
            "available": profile_state.available,
            "active": profile_state.active,
            "profiles": profile_state.profiles,
        }
        payload["recommendations"] = [r.__dict__ for r in recs]
        print(json.dumps(payload, indent=2))
        return 0

    bat = snapshot.primary_battery
    if bat is None:
        print("No primary system battery found under /sys/class/power_supply.")
        return 1

    ac_label = "Connected" if snapshot.ac_online else ("Disconnected" if snapshot.ac_online is False else "Unknown")
    print(f"Battery Health Manager v{__version__}")
    print(f"  Battery        : {bat.name} ({bat.manufacturer or 'Unknown'} {bat.model_name or ''})".rstrip())
    print(f"  Status         : {bat.status} ({bat.capacity_percent}%) | AC: {ac_label}")
    if bat.health_percent is not None:
        print(
            f"  Health         : {bat.health_percent:.1f}% "
            f"(Full: {bat.energy_full_wh:.2f} Wh / Design: {bat.energy_full_design_wh:.2f} Wh, Wear: {bat.wear_percent:.1f}%)"
        )
    if bat.cycle_count is not None:
        print(f"  Cycle Count    : {bat.cycle_count}")
    if bat.power_watts is not None or bat.voltage_volts is not None:
        p_str = f"{bat.power_watts:.2f} W" if bat.power_watts is not None else "—"
        v_str = f"{bat.voltage_volts:.2f} V" if bat.voltage_volts is not None else "—"
        print(f"  Power / Volt   : {p_str} | {v_str} | ETA: {_format_eta(bat.eta_minutes)}")
    if bat.threshold_supported:
        print(f"  Charge Limit   : {bat.charge_end_threshold}%")
    else:
        print("  Charge Limit   : Not exposed by kernel driver")
    if profile_state.available:
        print(f"  Power Profile  : {profile_state.active or 'unknown'}")
    if recs:
        print("  Recommendations:")
        for rec in recs:
            print(f"    [{rec.severity.upper()}] {rec.title} — {rec.detail}")
    return 0


def _cmd_threshold(target: str, no_persist: bool) -> int:
    cfg = AppConfig.load()
    snapshot = read_power_snapshot(preferred_battery=cfg.preferred_battery)
    bat = snapshot.primary_battery
    if bat is None:
        print("Error: No primary system battery detected.", file=sys.stderr)
        return 1

    if target in THRESHOLD_PRESETS:
        value = int(THRESHOLD_PRESETS[target]["threshold"])
        preset_key = target
    else:
        try:
            value = clamp_threshold(int(target))
        except ValueError:
            print(f"Error: Invalid threshold '{target}'. Use 40-100 or lifespan/balanced/travel.", file=sys.stderr)
            return 1
        preset_key = next((k for k, v in THRESHOLD_PRESETS.items() if v["threshold"] == value), "custom")

    result = set_charge_threshold(bat.name, value, persist=not no_persist)
    if not result.ok:
        print(f"Error: {result.message}", file=sys.stderr)
        return 1

    cfg.target_threshold = value
    cfg.preset = preset_key
    cfg.persist_threshold_on_boot = not no_persist
    cfg.save()
    BatteryStorage().record_event(
        "threshold_change",
        f"Charge limit set to {value}%",
        {"battery": bat.name, "threshold": value, "persist": not no_persist},
    )
    print(result.message)
    return 0


def _cmd_history(hours: int, export_path: str | None) -> int:
    storage = BatteryStorage()
    if export_path:
        dest = Path(export_path)
        if dest.suffix.lower() == ".json":
            count = storage.export_json(dest, hours=hours if hours > 0 else None)
        else:
            count = storage.export_csv(dest, hours=hours if hours > 0 else None)
        print(f"Exported {count} samples to {dest}")
        return 0

    summary = storage.compute_summary(hours=hours if hours > 0 else None)
    print(f"History Summary (last {hours}h)" if hours > 0 else "History Summary (all time)")
    print(f"  Samples        : {summary.sample_count}")
    if summary.avg_power_watts is not None:
        print(f"  Avg / Peak W   : {summary.avg_power_watts:.2f} W / {summary.peak_power_watts:.2f} W")
    if summary.min_capacity is not None:
        print(f"  SoC Range      : {summary.min_capacity}% – {summary.max_capacity}%")
    if summary.latest_health_percent is not None:
        delta = f" ({summary.health_delta_percent:+.2f}%)" if summary.health_delta_percent is not None else ""
        print(f"  Latest Health  : {summary.latest_health_percent:.1f}%{delta}")
    if summary.ac_connected_ratio is not None:
        print(f"  On AC Time     : {summary.ac_connected_ratio:.1f}%")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="battery-manager",
        description="Linux Battery Health Manager (GUI, CLI, and background logger)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--daemon", action="store_true", help="Run the background telemetry & automation daemon")
    parser.add_argument("--gui", action="store_true", help="Launch the GTK3 desktop application (default)")
    parser.add_argument(
        "--tray",
        "--minimized",
        dest="tray",
        action="store_true",
        help="Start minimized in the system tray when supported",
    )

    sub = parser.add_subparsers(dest="command")

    status_p = sub.add_parser("status", help="Show live battery health and telemetry")
    status_p.add_argument("--json", action="store_true", help="Output structured JSON")

    thresh_p = sub.add_parser("threshold", help="Set hardware charge_control_end_threshold")
    thresh_p.add_argument("value", help="Percentage (40-100) or preset (lifespan, balanced, travel)")
    thresh_p.add_argument("--no-persist", action="store_true", help="Do not persist across reboots")

    prof_p = sub.add_parser("profile", help="Switch system power profile")
    prof_p.add_argument("name", choices=["power-saver", "balanced", "performance"])

    hist_p = sub.add_parser("history", help="View historical battery summary or export telemetry")
    hist_p.add_argument("--hours", type=int, default=24, help="Lookback hours (0 for all time)")
    hist_p.add_argument("--export", metavar="PATH", help="Export history to .csv or .json")

    args = parser.parse_args(argv)

    if args.daemon:
        return BatteryDaemon().run_forever()
    if args.command == "status":
        return _cmd_status(as_json=args.json)
    if args.command == "threshold":
        return _cmd_threshold(args.value, no_persist=args.no_persist)
    if args.command == "profile":
        res = set_power_profile(args.name)
        print(res.message, file=sys.stdout if res.ok else sys.stderr)
        return 0 if res.ok else 1
    if args.command == "history":
        return _cmd_history(hours=args.hours, export_path=args.export)

    from .ui.app import run_gui

    return run_gui(start_minimized=args.tray)


if __name__ == "__main__":
    raise SystemExit(main())
