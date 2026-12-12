"""CLI and GUI entry point for Ventoy Manager."""

from __future__ import annotations

import argparse
import sys

from . import APP_NAME, __version__
from .config import load_settings
from .threshold import evaluate_drive_threshold, format_capacity
from .usb import detect_usb_drives


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ventoy-manager",
        description=f"{APP_NAME} — Detect external USB drives, enforce storage threshold, and install Ventoy + ISOs.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--list-drives",
        action="store_true",
        help="List detected external USB drives against the configured storage threshold and exit.",
    )
    args = parser.parse_args(argv)

    if args.list_drives:
        settings = load_settings()
        drives = detect_usb_drives()
        print(f"Configured USB storage threshold: {settings.storage_threshold_gb} GB")
        if not drives:
            print("No external USB drives detected.")
            return 0
        for drv in drives:
            ev = evaluate_drive_threshold(drv.size_bytes, settings, drv.display_name)
            status = "ALLOWED" if ev.allowed else "BLOCKED (TOO LARGE)"
            ventoy_flag = "Ventoy Ready" if drv.has_ventoy else "No Ventoy"
            print(f"- {drv.display_name} | {format_capacity(drv.size_bytes)} | {ventoy_flag} | {status}")
        return 0

    from .gui import run_gui

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
