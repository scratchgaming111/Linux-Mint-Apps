"""Android runtime backends for Linux (QEMU/KVM + vsock, Waydroid, ADB)."""

from .adb_device import AdbBackend
from .base import AndroidBackend, BackendStatus
from .qemu_kvm import QemuKvmBackend
from .waydroid import WaydroidBackend

__all__ = [
    "AdbBackend",
    "AndroidBackend",
    "BackendStatus",
    "QemuKvmBackend",
    "WaydroidBackend",
]
