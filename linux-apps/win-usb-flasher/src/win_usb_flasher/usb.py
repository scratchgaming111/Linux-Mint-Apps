"""External USB drive detection with strict safety filters."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
import subprocess
from typing import Any, List, Optional

SYSTEM_MOUNTPOINTS = frozenset({
    "/",
    "/boot",
    "/boot/efi",
    "/home",
    "/usr",
    "/var",
    "/etc",
    "/opt",
    "/srv",
    "/snap",
})

EXCLUDED_DEV_PREFIXES = ("loop", "zram", "ram", "dm-", "sr", "nvme", "mtdblock", "nbd")


def format_size(num_bytes: int) -> str:
    """Format byte count using human-readable units (GiB/MiB)."""
    val = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1000 or unit == "TB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1000
    return f"{val:.1f} TB"


def format_size_gib(num_bytes: int) -> str:
    """Format byte count using binary IEC units (GiB/MiB)."""
    val = float(max(0, num_bytes))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if val < 1024 or unit == "TiB":
            return f"{val:.2f} {unit}" if unit not in ("B", "KiB") else f"{val:.0f} {unit}"
        val /= 1024
    return f"{val:.2f} TiB"


@dataclass
class PartitionInfo:
    """Represents a partition on a USB block device."""

    name: str
    path: str
    size_bytes: int
    fstype: Optional[str] = None
    label: Optional[str] = None
    mountpoint: Optional[str] = None


@dataclass
class UsbDrive:
    """Represents a safe, selectable external USB flash drive."""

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

    @property
    def label_text(self) -> str:
        parts = [p for p in (self.vendor.strip(), self.model.strip()) if p]
        return " ".join(parts) if parts else "USB Flash Drive"

    @property
    def display_name(self) -> str:
        return f"{self.label_text} — {format_size(self.size_bytes)} ({self.path})"

    @property
    def mounted_labels(self) -> List[str]:
        return [p.mountpoint for p in self.partitions if p.mountpoint]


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


def _clean(val: Any) -> str:
    return str(val or "").strip()


def _has_system_mount_recursive(node: dict[str, Any]) -> bool:
    mp = _clean(node.get("mountpoint"))
    if mp in SYSTEM_MOUNTPOINTS:
        return True
    mountpoints = node.get("mountpoints")
    if isinstance(mountpoints, list):
        for entry in mountpoints:
            if _clean(entry) in SYSTEM_MOUNTPOINTS:
                return True
    for child in node.get("children") or []:
        if isinstance(child, dict) and _has_system_mount_recursive(child):
            return True
    return False


def parse_lsblk_json(raw_json: str) -> List[UsbDrive]:
    """Parse `lsblk -b -J` output and return only safe external USB disks."""
    data = json.loads(raw_json)
    devices = data.get("blockdevices") or []
    drives: List[UsbDrive] = []

    for dev in devices:
        if not isinstance(dev, dict):
            continue
        if _clean(dev.get("type")) != "disk":
            continue

        path = _clean(dev.get("path"))
        name = _clean(dev.get("name"))
        tran = _clean(dev.get("tran")).lower()
        removable = _to_bool(dev.get("rm"))
        hotplug = _to_bool(dev.get("hotplug"))
        size_bytes = _to_int(dev.get("size"))

        if not path.startswith("/dev/") or size_bytes <= 0:
            continue
        if name.startswith(EXCLUDED_DEV_PREFIXES):
            continue
        # Only allow USB transport, or removable+hotplug external media when transport is non-USB.
        if tran and tran != "usb" and not (removable and hotplug):
            continue
        if not tran and not (removable or hotplug):
            continue
        if _has_system_mount_recursive(dev):
            continue

        partitions: List[PartitionInfo] = []
        for child in dev.get("children") or []:
            if not isinstance(child, dict) or _clean(child.get("type")) != "part":
                continue
            mp = _clean(child.get("mountpoint")) or None
            if not mp and isinstance(child.get("mountpoints"), list):
                for item in child["mountpoints"]:
                    cleaned = _clean(item)
                    if cleaned:
                        mp = cleaned
                        break
            partitions.append(
                PartitionInfo(
                    name=_clean(child.get("name")),
                    path=_clean(child.get("path")),
                    size_bytes=_to_int(child.get("size")),
                    fstype=_clean(child.get("fstype")) or None,
                    label=_clean(child.get("label")) or None,
                    mountpoint=mp,
                )
            )

        drives.append(
            UsbDrive(
                name=name,
                path=path,
                size_bytes=size_bytes,
                model=_clean(dev.get("model")),
                vendor=_clean(dev.get("vendor")),
                serial=_clean(dev.get("serial")),
                tran=tran or "usb",
                removable=removable,
                hotplug=hotplug,
                read_only=_to_bool(dev.get("ro")),
                partitions=partitions,
            )
        )

    drives.sort(key=lambda d: d.path)
    return drives


def detect_usb_drives() -> List[UsbDrive]:
    """Query lsblk and return detected safe external USB drives."""
    cmd = [
        "lsblk",
        "-b",
        "-J",
        "-o",
        "NAME,PATH,SIZE,MODEL,VENDOR,SERIAL,TRAN,RM,HOTPLUG,RO,MOUNTPOINT,FSTYPE,LABEL,TYPE",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=10)
    return parse_lsblk_json(res.stdout)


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
    """Unmount all partitions on a USB drive and power it off safely."""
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
