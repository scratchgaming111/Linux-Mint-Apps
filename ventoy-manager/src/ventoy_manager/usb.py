"""External USB drive detection, Ventoy partition inspection, and mounting."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class PartitionInfo:
    """Represents a partition on a block device."""

    name: str
    path: str
    size_bytes: int
    fstype: Optional[str] = None
    label: Optional[str] = None
    mountpoint: Optional[str] = None


@dataclass
class UsbDrive:
    """Represents a detected external USB disk."""

    name: str
    path: str
    size_bytes: int
    model: str
    vendor: str
    serial: str
    tran: str
    removable: bool
    hotplug: bool
    read_only: bool
    partitions: List[PartitionInfo] = field(default_factory=list)
    has_ventoy: bool = False
    ventoy_data_part: Optional[PartitionInfo] = None
    ventoy_efi_part: Optional[PartitionInfo] = None

    @property
    def display_name(self) -> str:
        parts = [p for p in (self.vendor.strip(), self.model.strip()) if p]
        label = " ".join(parts) if parts else "USB Flash Drive"
        return f"{label} ({self.path})"

    @property
    def primary_mountpoint(self) -> Optional[str]:
        if self.ventoy_data_part and self.ventoy_data_part.mountpoint:
            return self.ventoy_data_part.mountpoint
        for part in self.partitions:
            if part.mountpoint:
                return part.mountpoint
        return None


def _to_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        return val.strip().lower() in ("1", "true", "yes", "y")
    return False


def _to_int(val: Any) -> int:
    try:
        return int(val or 0)
    except (ValueError, TypeError):
        return 0


def _clean_str(val: Any) -> str:
    return str(val or "").strip()


def _is_system_mount(mountpoint: Optional[str]) -> bool:
    if not mountpoint:
        return False
    critical = {"/", "/boot", "/boot/efi", "/home", "/usr", "/var", "/etc", "/opt"}
    return mountpoint in critical


def parse_lsblk_json(raw_json: str) -> List[UsbDrive]:
    """Parse `lsblk -b -J` output and return only safe external USB disks."""
    data = json.loads(raw_json)
    devices = data.get("blockdevices", [])
    drives: List[UsbDrive] = []

    for dev in devices:
        if _clean_str(dev.get("type")) != "disk":
            continue

        path = _clean_str(dev.get("path"))
        name = _clean_str(dev.get("name"))
        tran = _clean_str(dev.get("tran")).lower()
        removable = _to_bool(dev.get("rm"))
        hotplug = _to_bool(dev.get("hotplug"))
        size_bytes = _to_int(dev.get("size"))

        # Safety filter: must be USB transport or explicitly removable/hotplug non-NVMe/SATA internal disk.
        # Strictly exclude loop, nvme, mmcblk0boot, zram, and system mount disks.
        if not path.startswith("/dev/"):
            continue
        if name.startswith(("loop", "zram", "ram", "dm-", "sr", "nvme")):
            continue
        if tran and tran != "usb" and not (removable and hotplug):
            continue
        if not tran and not (removable or hotplug):
            continue
        if size_bytes <= 0:
            continue

        children_raw = dev.get("children") or []
        partitions: List[PartitionInfo] = []
        has_system_mount = _is_system_mount(_clean_str(dev.get("mountpoint")) or None)

        for child in children_raw:
            if _clean_str(child.get("type")) != "part":
                continue
            mp = _clean_str(child.get("mountpoint")) or None
            if _is_system_mount(mp):
                has_system_mount = True
            partitions.append(
                PartitionInfo(
                    name=_clean_str(child.get("name")),
                    path=_clean_str(child.get("path")),
                    size_bytes=_to_int(child.get("size")),
                    fstype=_clean_str(child.get("fstype")) or None,
                    label=_clean_str(child.get("label")) or None,
                    mountpoint=mp,
                )
            )

        if has_system_mount:
            continue

        ventoy_efi_part: Optional[PartitionInfo] = None
        ventoy_data_part: Optional[PartitionInfo] = None
        for idx, part in enumerate(partitions):
            if (part.label or "").upper() == "VTOYEFI":
                ventoy_efi_part = part
                # Ventoy places the data partition as partition 1 (before VTOYEFI)
                if idx > 0:
                    ventoy_data_part = partitions[0]
                elif len(partitions) >= 1 and partitions[0].path != part.path:
                    ventoy_data_part = partitions[0]
                break

        has_ventoy = ventoy_efi_part is not None

        drives.append(
            UsbDrive(
                name=name,
                path=path,
                size_bytes=size_bytes,
                model=_clean_str(dev.get("model")),
                vendor=_clean_str(dev.get("vendor")),
                serial=_clean_str(dev.get("serial")),
                tran=tran or "usb",
                removable=removable,
                hotplug=hotplug,
                read_only=_to_bool(dev.get("ro")),
                partitions=partitions,
                has_ventoy=has_ventoy,
                ventoy_data_part=ventoy_data_part,
                ventoy_efi_part=ventoy_efi_part,
            )
        )

    drives.sort(key=lambda d: d.path)
    return drives


def detect_usb_drives() -> List[UsbDrive]:
    """Query lsblk and return detected external USB drives."""
    cmd = [
        "lsblk",
        "-b",
        "-J",
        "-o",
        "NAME,PATH,SIZE,MODEL,VENDOR,SERIAL,TRAN,RM,HOTPLUG,RO,MOUNTPOINT,FSTYPE,LABEL,TYPE",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=10)
    return parse_lsblk_json(res.stdout)


def get_mount_space(mountpoint: str) -> Tuple[int, int, int]:
    """Return (total_bytes, used_bytes, free_bytes) for a mounted path."""
    usage = shutil.disk_usage(mountpoint)
    return usage.total, usage.used, usage.free


def mount_partition(part_path: str) -> str:
    """Mount a partition unprivileged via udisksctl and return its mountpoint."""
    res = subprocess.run(
        ["udisksctl", "mount", "-b", part_path, "--no-user-interaction"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if res.returncode != 0:
        # Check if already mounted
        drives = detect_usb_drives()
        for drv in drives:
            for part in drv.partitions:
                if part.path == part_path and part.mountpoint:
                    return part.mountpoint
        raise RuntimeError(res.stderr.strip() or res.stdout.strip() or f"Failed to mount {part_path}")

    # Re-query lsblk to get exact mountpoint cleanly
    drives = detect_usb_drives()
    for drv in drives:
        for part in drv.partitions:
            if part.path == part_path and part.mountpoint:
                return part.mountpoint

    # Fallback parse: "Mounted /dev/sda1 at /media/linux/Ventoy"
    out = res.stdout.strip()
    if " at " in out:
        return out.split(" at ", 1)[1].rstrip(".")
    raise RuntimeError(f"Mounted {part_path}, but could not determine mountpoint.")


def unmount_drive_partitions(drive: UsbDrive) -> List[str]:
    """Sync and unmount all mounted partitions on a USB drive via udisksctl."""
    os.sync()
    unmounted: List[str] = []
    for part in drive.partitions:
        if not part.mountpoint:
            continue
        res = subprocess.run(
            ["udisksctl", "unmount", "-b", part.path, "--no-user-interaction"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if res.returncode != 0:
            raise RuntimeError(
                res.stderr.strip() or res.stdout.strip() or f"Failed to unmount {part.path}"
            )
        unmounted.append(part.path)
    return unmounted


def safely_eject_drive(drive: UsbDrive) -> None:
    """Unmount all partitions and power off the USB drive safely."""
    unmount_drive_partitions(drive)
    res = subprocess.run(
        ["udisksctl", "power-off", "-b", drive.path, "--no-user-interaction"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if res.returncode != 0:
        raise RuntimeError(
            res.stderr.strip() or res.stdout.strip() or f"Failed to power off {drive.path}"
        )
