"""Ventoy bootloader execution and ISO file management."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from .config import AppSettings
from .threshold import evaluate_drive_threshold, format_capacity
from .usb import UsbDrive, mount_partition, unmount_drive_partitions

BOOTABLE_EXTENSIONS = {".iso", ".img", ".wim", ".vhd", ".vhdx", ".efi"}
SKIP_DIRS = {"system volume information", "$recycle.bin", "ventoy", ".trash-1000"}

INSTALLED_VENTOY_DIR = Path("/usr/lib/ventoy-manager/vendor/ventoy")
INSTALLED_HELPER = Path("/usr/lib/ventoy-manager/ventoy-root-helper")


class ThresholdViolationError(RuntimeError):
    """Raised when a USB drive exceeds the configured storage threshold."""


@dataclass
class InstalledIso:
    """Represents a bootable ISO/image currently stored on a Ventoy drive."""

    name: str
    rel_path: str
    full_path: Path
    size_bytes: int


@dataclass
class VentoyInfo:
    """Parsed output of `Ventoy2Disk.sh -l`."""

    installed: bool
    version: Optional[str]
    partition_style: Optional[str]
    secure_boot: Optional[bool]
    raw_output: str


@dataclass
class CopySummary:
    """Result summary for copying ISOs onto a Ventoy drive."""

    copied: List[str]
    skipped: List[str]
    errors: List[str]
    cancelled: bool = False


def get_repo_root() -> Path:
    """Return the repository root when running from a source checkout."""
    return Path(__file__).resolve().parents[2]


def find_ventoy_dir() -> Path:
    """Locate the bundled Ventoy distribution directory."""
    if (INSTALLED_VENTOY_DIR / "Ventoy2Disk.sh").is_file():
        return INSTALLED_VENTOY_DIR
    repo_vendor = get_repo_root() / "vendor"
    for candidate in sorted(repo_vendor.glob("ventoy-*"), reverse=True):
        if candidate.is_dir() and (candidate / "Ventoy2Disk.sh").is_file():
            return candidate
    raise FileNotFoundError(
        "Bundled Ventoy distribution not found. Expected at /usr/lib/ventoy-manager/vendor/ventoy."
    )


def find_root_helper() -> Path:
    """Locate the privileged Ventoy helper script."""
    if INSTALLED_HELPER.is_file():
        return INSTALLED_HELPER
    dev_helper = get_repo_root() / "packaging" / "lib" / "ventoy-root-helper"
    if dev_helper.is_file():
        return dev_helper
    raise FileNotFoundError("Privileged helper ventoy-root-helper not found.")


def get_bundled_ventoy_version() -> str:
    """Read the version string from the bundled Ventoy directory."""
    try:
        vfile = find_ventoy_dir() / "ventoy" / "version"
        if vfile.is_file():
            return vfile.read_text(encoding="utf-8").strip()
    except Exception:
        pass
    return "unknown"


def _assert_threshold_ok(drive: UsbDrive, settings: AppSettings) -> None:
    check = evaluate_drive_threshold(drive.size_bytes, settings, drive.display_name)
    if not check.allowed:
        raise ThresholdViolationError(check.message)


def build_ventoy_helper_args(
    mode: str,
    device_path: str,
    partition_style: str = "MBR",
    secure_boot: bool = True,
    label: str = "Ventoy",
    force: bool = False,
) -> List[str]:
    """Build validated CLI arguments for ventoy-root-helper."""
    if not re.fullmatch(r"/dev/(sd[a-z]+|hd[a-z]+|vd[a-z]+|mmcblk[0-9]+)", device_path):
        raise ValueError(f"Unsupported or unsafe target device path: {device_path}")

    args: List[str] = [str(find_root_helper()), "--ventoy-dir", str(find_ventoy_dir())]

    if mode == "install":
        args.extend(["--mode", "force-install" if force else "install"])
        if partition_style.upper() == "GPT":
            args.append("--gpt")
        if secure_boot:
            args.append("--secure-boot")
        else:
            args.append("--no-secure-boot")
        clean_label = (label or "Ventoy").strip()[:11] or "Ventoy"
        args.extend(["--label", clean_label])
    elif mode == "update":
        args.extend(["--mode", "update"])
        if secure_boot:
            args.append("--secure-boot")
        else:
            args.append("--no-secure-boot")
    elif mode == "list":
        args.extend(["--mode", "list"])
    else:
        raise ValueError(f"Unknown Ventoy mode: {mode}")

    args.append(device_path)
    return args


def run_ventoy_operation(
    mode: str,
    drive: UsbDrive,
    settings: AppSettings,
    partition_style: str = "MBR",
    secure_boot: bool = True,
    label: str = "Ventoy",
    force: bool = False,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Tuple[int, str]:
    """Execute a Ventoy install, update, or list operation via pkexec."""
    if mode != "list":
        _assert_threshold_ok(drive, settings)

    if mode in ("install", "update"):
        # Pre-unmount via udisksctl in user session cleanly before pkexec runs
        try:
            unmount_drive_partitions(drive)
        except Exception as exc:
            if log_cb:
                log_cb(f"Note: pre-unmount returned '{exc}'; privileged helper will retry.")

    helper_args = build_ventoy_helper_args(
        mode=mode,
        device_path=drive.path,
        partition_style=partition_style,
        secure_boot=secure_boot,
        label=label,
        force=force,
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


def parse_ventoy_list_output(output: str) -> VentoyInfo:
    """Parse output produced by `Ventoy2Disk.sh -l`."""
    version = None
    style = None
    secure_boot = None
    installed = False

    m_ver = re.search(r"Ventoy Version in Disk:\s*([^\s]+)", output)
    if m_ver:
        installed = True
        version = m_ver.group(1).strip()

    m_style = re.search(r"Disk Partition Style\s*:\s*(GPT|MBR)", output, re.IGNORECASE)
    if m_style:
        style = m_style.group(1).upper()

    m_sb = re.search(r"Secure Boot Support\s*:\s*(YES|NO)", output, re.IGNORECASE)
    if m_sb:
        secure_boot = m_sb.group(1).upper() == "YES"

    return VentoyInfo(
        installed=installed,
        version=version,
        partition_style=style,
        secure_boot=secure_boot,
        raw_output=output,
    )


def ensure_ventoy_data_mounted(drive: UsbDrive) -> str:
    """Ensure the Ventoy data partition is mounted and return its mountpoint."""
    if not drive.has_ventoy or not drive.ventoy_data_part:
        raise RuntimeError(
            f"{drive.display_name} does not have Ventoy installed yet. "
            "Install Ventoy to the drive first before copying ISOs."
        )
    if drive.ventoy_data_part.mountpoint and Path(drive.ventoy_data_part.mountpoint).is_dir():
        return drive.ventoy_data_part.mountpoint
    return mount_partition(drive.ventoy_data_part.path)


def list_installed_isos(mountpoint: str) -> List[InstalledIso]:
    """List bootable image files present on the mounted Ventoy partition."""
    root = Path(mountpoint)
    if not root.is_dir():
        return []

    found: List[InstalledIso] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames
            if d.lower() not in SKIP_DIRS and not d.startswith(".")
        ]
        for fname in filenames:
            if fname.startswith(".") or fname.endswith(".vtm_part"):
                continue
            fpath = Path(dirpath) / fname
            if fpath.suffix.lower() not in BOOTABLE_EXTENSIONS:
                continue
            try:
                size = fpath.stat().st_size
            except OSError:
                continue
            rel = fpath.relative_to(root).as_posix()
            found.append(
                InstalledIso(
                    name=fname,
                    rel_path=rel,
                    full_path=fpath,
                    size_bytes=size,
                )
            )

    found.sort(key=lambda item: item.rel_path.lower())
    return found


def is_valid_boot_image(path: Path) -> bool:
    """Return True if path exists, is a regular file, and has a supported extension."""
    return path.is_file() and path.suffix.lower() in BOOTABLE_EXTENSIONS


def copy_isos_to_drive(
    drive: UsbDrive,
    iso_paths: Sequence[Path],
    settings: AppSettings,
    dest_subdir: str = "",
    overwrite: bool = False,
    mountpoint_override: Optional[str] = None,
    progress_cb: Optional[Callable[[int, int, str, int, int, float], None]] = None,
    log_cb: Optional[Callable[[str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> CopySummary:
    """Copy bootable ISO/image files onto the Ventoy USB data partition."""
    _assert_threshold_ok(drive, settings)

    files = [Path(p) for p in iso_paths]
    if not files:
        return CopySummary(copied=[], skipped=[], errors=["No ISO files selected."])

    for f in files:
        if not f.is_file():
            raise FileNotFoundError(f"ISO file does not exist: {f}")
        if f.suffix.lower() not in BOOTABLE_EXTENSIONS:
            raise ValueError(
                f"Unsupported file type '{f.suffix}' for {f.name}. "
                f"Supported: {', '.join(sorted(BOOTABLE_EXTENSIONS))}"
            )

    mountpoint = mountpoint_override or ensure_ventoy_data_mounted(drive)
    target_dir = Path(mountpoint)
    if dest_subdir.strip("/ "):
        target_dir = target_dir / dest_subdir.strip("/ ")
        target_dir.mkdir(parents=True, exist_ok=True)

    # Compute required free space
    required_bytes = 0
    for f in files:
        dst = target_dir / f.name
        if dst.exists() and not overwrite:
            continue
        existing_size = dst.stat().st_size if dst.exists() else 0
        required_bytes += max(0, f.stat().st_size - existing_size)

    free_bytes = shutil.disk_usage(mountpoint).free
    if required_bytes > free_bytes:
        raise RuntimeError(
            f"Not enough free space on {drive.display_name}: "
            f"need {format_capacity(required_bytes)}, available {format_capacity(free_bytes)}."
        )

    copied: List[str] = []
    skipped: List[str] = []
    errors: List[str] = []
    cancelled = False

    total_files = len(files)
    total_batch_bytes = sum(f.stat().st_size for f in files)
    batch_done_bytes = 0
    batch_start_ts = time.monotonic()
    chunk_size = 4 * 1024 * 1024  # 4 MiB

    for idx, src in enumerate(files, start=1):
        if cancel_event and cancel_event.is_set():
            cancelled = True
            break

        dst = target_dir / src.name
        if dst.exists() and not overwrite:
            skipped.append(src.name)
            batch_done_bytes += src.stat().st_size
            if log_cb:
                log_cb(f"Skipped existing ISO: {src.name}")
            continue

        tmp_dst = target_dir / f".{src.name}.vtm_part"
        file_size = src.stat().st_size
        last_report = time.monotonic()

        if log_cb:
            log_cb(f"Copying {src.name} ({format_capacity(file_size)}) to {target_dir}...")

        try:
            with src.open("rb") as fin, tmp_dst.open("wb") as fout:
                while True:
                    if cancel_event and cancel_event.is_set():
                        cancelled = True
                        break
                    buf = fin.read(chunk_size)
                    if not buf:
                        break
                    fout.write(buf)
                    batch_done_bytes += len(buf)

                    now = time.monotonic()
                    if progress_cb and (now - last_report >= 0.15):
                        elapsed = max(0.001, now - batch_start_ts)
                        speed = batch_done_bytes / elapsed
                        progress_cb(
                            idx,
                            total_files,
                            src.name,
                            batch_done_bytes,
                            total_batch_bytes,
                            speed,
                        )
                        last_report = now

                fout.flush()
                os.fsync(fout.fileno())

            if cancelled:
                tmp_dst.unlink(missing_ok=True)
                break

            tmp_dst.replace(dst)
            copied.append(src.name)
            if progress_cb:
                elapsed = max(0.001, time.monotonic() - batch_start_ts)
                progress_cb(
                    idx,
                    total_files,
                    src.name,
                    batch_done_bytes,
                    total_batch_bytes,
                    batch_done_bytes / elapsed,
                )
            if log_cb:
                log_cb(f"Finished copying {src.name}.")
        except Exception as exc:
            tmp_dst.unlink(missing_ok=True)
            errors.append(f"{src.name}: {exc}")
            if log_cb:
                log_cb(f"Error copying {src.name}: {exc}")

    if log_cb:
        log_cb("Syncing filesystem buffers to USB drive...")
    os.sync()
    if log_cb:
        log_cb("Sync complete.")

    return CopySummary(
        copied=copied,
        skipped=skipped,
        errors=errors,
        cancelled=cancelled,
    )


def delete_iso_from_drive(
    drive: UsbDrive,
    iso_path: Path,
    settings: AppSettings,
    mountpoint_override: Optional[str] = None,
) -> None:
    """Remove an ISO file from the Ventoy USB drive after safety checks."""
    _assert_threshold_ok(drive, settings)
    mountpoint = mountpoint_override or ensure_ventoy_data_mounted(drive)
    root = Path(mountpoint).resolve()
    target = Path(iso_path).resolve()

    if root not in target.parents:
        raise ValueError(f"Refusing to delete file outside USB mountpoint: {target}")
    if not target.is_file():
        raise FileNotFoundError(f"ISO file not found: {target}")

    target.unlink()
    os.sync()
