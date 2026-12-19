"""Standalone Windows-only bootable USB creation (UEFI/Secure Boot FAT32 + WIM split)."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from .config import AppSettings
from .threshold import BYTES_PER_GB, evaluate_drive_threshold
from .usb import UsbDrive, unmount_drive_partitions
from .ventoy import ThresholdViolationError, get_repo_root

INSTALLED_WINDOWS_HELPER = Path("/usr/lib/ventoy-manager/windows-usb-helper")
FAT32_MAX_FILE_BYTES = 4_294_967_295  # 4 GiB - 1


def find_windows_helper() -> Path:
    """Locate the privileged standalone Windows USB helper script."""
    if INSTALLED_WINDOWS_HELPER.is_file():
        return INSTALLED_WINDOWS_HELPER
    dev_helper = get_repo_root() / "packaging" / "lib" / "windows-usb-helper"
    if dev_helper.is_file():
        return dev_helper
    raise FileNotFoundError("Privileged helper windows-usb-helper not found.")


def has_wimlib() -> bool:
    """Return True if `wimlib-imagex` (from `wimtools`) is installed."""
    return shutil.which("wimlib-imagex") is not None


def sanitize_fat32_label(label: str) -> str:
    """Sanitize a volume label for FAT32 (max 11 uppercase ASCII chars)."""
    cleaned = re.sub(r"[^A-Z0-9_-]", "", (label or "").upper())[:11]
    return cleaned or "WININSTALL"


def build_windows_usb_helper_args(
    iso_path: Path,
    device_path: str,
    partition_style: str = "GPT",
    label: str = "WININSTALL",
    max_bytes: Optional[int] = None,
) -> List[str]:
    """Build validated CLI arguments for windows-usb-helper."""
    if not re.fullmatch(r"/dev/(sd[a-z]+|hd[a-z]+|vd[a-z]+|mmcblk[0-9]+)", device_path):
        raise ValueError(f"Unsupported or unsafe target device path: {device_path}")

    style = (partition_style or "GPT").strip().upper()
    if style not in ("GPT", "MBR"):
        raise ValueError(f"Unsupported partition style: {partition_style}")

    iso = Path(iso_path)
    if iso.suffix.lower() != ".iso":
        raise ValueError(f"Standalone Windows USB requires an .iso file (got '{iso.suffix}').")
    if not iso.is_file():
        raise FileNotFoundError(f"Windows ISO file not found: {iso}")

    clean_label = sanitize_fat32_label(label)
    args: List[str] = [
        str(find_windows_helper()),
        "--iso",
        str(iso.resolve()),
        "--device",
        device_path,
        "--style",
        style,
        "--label",
        clean_label,
    ]
    if max_bytes is not None and max_bytes > 0:
        args.extend(["--max-bytes", str(int(max_bytes))])
    return args


def run_windows_usb_operation(
    iso_path: Path,
    drive: UsbDrive,
    settings: AppSettings,
    partition_style: str = "GPT",
    label: str = "WININSTALL",
    log_cb: Optional[Callable[[str], None]] = None,
) -> Tuple[int, str]:
    """Execute standalone Windows bootable USB creation via pkexec."""
    ev = evaluate_drive_threshold(drive.size_bytes, settings, drive.display_name)
    if not ev.allowed:
        raise ThresholdViolationError(ev.message)

    clean_settings = settings.sanitized()
    max_bytes = clean_settings.storage_threshold_gb * BYTES_PER_GB
    if clean_settings.strict_smaller_than:
        max_bytes = max(1, max_bytes - 1)

    try:
        unmount_drive_partitions(drive)
    except Exception as exc:
        if log_cb:
            log_cb(f"Note: pre-unmount returned '{exc}'; privileged helper will retry.")

    helper_args = build_windows_usb_helper_args(
        iso_path=iso_path,
        device_path=drive.path,
        partition_style=partition_style,
        label=label,
        max_bytes=max_bytes,
    )
    cmd = ["pkexec", *helper_args]
    if log_cb:
        log_cb(f"Running: {' '.join(cmd)}")

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    lines: List[str] = []
    assert proc.stdout is not None
    for raw_line in proc.stdout:
        line = raw_line.rstrip("\r\n")
        lines.append(line)
        if log_cb and line:
            log_cb(line)

    rc = proc.wait()
    return rc, "\n".join(lines)
