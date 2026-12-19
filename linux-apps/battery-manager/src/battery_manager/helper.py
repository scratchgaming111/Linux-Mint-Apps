"""Privileged threshold helper invoked by pkexec or systemd boot-restore."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

from .config import DEFAULT_MAX_THRESHOLD, DEFAULT_MIN_THRESHOLD, clamp_threshold

BATTERY_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
ETC_CONFIG_PATH = Path("/etc/battery-manager/threshold.conf")
SYSFS_ROOT = Path("/sys/class/power_supply")


def apply_threshold_sysfs(
    battery_name: str,
    threshold: int,
    persist: bool = True,
    sysfs_root: Path = SYSFS_ROOT,
    etc_config_path: Path = ETC_CONFIG_PATH,
) -> None:
    """Write charge_control_end_threshold and optionally save boot-restore config."""
    if not BATTERY_NAME_RE.match(battery_name):
        raise ValueError(f"Invalid battery name: {battery_name!r}")
    value = clamp_threshold(threshold, DEFAULT_MIN_THRESHOLD, DEFAULT_MAX_THRESHOLD)
    target = sysfs_root / battery_name / "charge_control_end_threshold"
    if not target.exists():
        raise FileNotFoundError(f"Charge threshold control not found: {target}")
    target.write_text(f"{value}\n", encoding="utf-8")

    if persist:
        etc_config_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"battery": battery_name, "threshold": value}
        tmp = etc_config_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        tmp.replace(etc_config_path)


def restore_saved_threshold(
    sysfs_root: Path = SYSFS_ROOT,
    etc_config_path: Path = ETC_CONFIG_PATH,
    wait_seconds: float = 0.0,
    poll_interval: float = 0.25,
) -> bool:
    """Restore persisted charge threshold from /etc/battery-manager/threshold.conf if present."""
    if not etc_config_path.exists():
        return False
    try:
        data = json.loads(etc_config_path.read_text(encoding="utf-8"))
        battery = str(data.get("battery", "BAT0"))
        threshold = int(data["threshold"])
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return False
    if not BATTERY_NAME_RE.match(battery):
        raise ValueError(f"Invalid battery name: {battery!r}")

    target = sysfs_root / battery / "charge_control_end_threshold"
    deadline = time.monotonic() + max(0.0, wait_seconds)
    while not target.exists() and time.monotonic() < deadline:
        time.sleep(poll_interval)

    apply_threshold_sysfs(battery, threshold, persist=False, sysfs_root=sysfs_root, etc_config_path=etc_config_path)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Battery Health Manager privileged threshold helper")
    sub = parser.add_subparsers(dest="command", required=True)

    set_cmd = sub.add_parser("set-threshold", help="Apply charge_control_end_threshold")
    set_cmd.add_argument("--battery", default="BAT0", help="Battery sysfs name (e.g. BAT0)")
    set_cmd.add_argument("--value", type=int, required=True, help="Threshold percentage (40-100)")
    set_cmd.add_argument("--no-persist", action="store_true", help="Do not save boot-restore config")

    restore_cmd = sub.add_parser("restore", help="Restore saved charge threshold at boot")
    restore_cmd.add_argument(
        "--wait",
        type=float,
        default=0.0,
        help="Seconds to wait for sysfs charge_control_end_threshold to appear",
    )

    args = parser.parse_args(argv)
    try:
        if args.command == "set-threshold":
            apply_threshold_sysfs(args.battery, args.value, persist=not args.no_persist)
            return 0
        if args.command == "restore":
            restore_saved_threshold(wait_seconds=args.wait)
            return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
