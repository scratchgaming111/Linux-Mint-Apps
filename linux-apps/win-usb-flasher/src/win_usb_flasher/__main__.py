"""CLI and desktop GUI entry point for WinUSB Flasher."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Optional

from . import __app_name__, __version__
from .flasher import check_system_tools
from .iso import inspect_iso
from .usb import detect_usb_drives, format_size_gib


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="win-usb-flasher",
        description="Dedicated Windows installation ISO to USB flasher.",
    )
    parser.add_argument("iso", nargs="?", help="Optional .iso file to pre-load in the GUI")
    parser.add_argument("--version", action="version", version=f"{__app_name__} {__version__}")
    parser.add_argument("--list-usb", action="store_true", help="List detected safe USB drives")
    parser.add_argument("--inspect", metavar="ISO", help="Inspect a Windows ISO without root")
    parser.add_argument(
        "--check-tools",
        action="store_true",
        help="Check availability of required system tools",
    )
    args = parser.parse_args(argv)

    if args.check_tools:
        status = check_system_tools()
        missing = 0
        for name, ok in sorted(status.items()):
            mark = "OK" if ok else "MISSING"
            print(f"{name:<15} : {mark}")
            if not ok and name not in ("7z", "grub-bios"):
                missing += 1
        return 1 if missing else 0

    if args.list_usb:
        drives = detect_usb_drives()
        if not drives:
            print("No external USB flash drives detected.")
            return 0
        for drv in drives:
            mounts = ", ".join(drv.mounted_labels) if drv.mounted_labels else "unmounted"
            print(f"{drv.path:<10} {format_size_gib(drv.size_bytes):>10}  {drv.label_text}  [{mounts}]")
        return 0

    if args.inspect:
        info = inspect_iso(Path(args.inspect))
        print(f"File:          {info.path}")
        print(f"ISO Size:      {format_size_gib(info.file_size_bytes)}")
        print(f"Extracted:     {format_size_gib(info.total_extracted_bytes)} ({info.file_count} files)")
        print(f"Windows ISO:   {'Yes' if info.is_windows_iso else 'No'}")
        print(f"Install Image: {info.image_rel_path or 'Not found'} ({format_size_gib(info.image_size_bytes)})")
        print(f"WIM Split:     {'Required (>4 GiB)' if info.needs_wim_split else 'Not needed'}")
        print(f"EFI Boot:      {'Yes' if info.has_efi_boot else 'No'}")
        print(f"Legacy Boot:   {'Yes' if info.has_bootmgr else 'No'}")
        if info.note:
            print(f"Note:          {info.note}")
        return 0 if info.is_windows_iso else 1

    from .gui import launch_gui

    initial_iso = Path(args.iso) if args.iso else None
    return launch_gui(initial_iso=initial_iso)


if __name__ == "__main__":
    raise SystemExit(main())
