"""Linux host capability detection for WSA-Next Linux."""

from __future__ import annotations

import os
import platform
import shutil
import socket
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class HostCapabilities:
    os_name: str
    kernel_release: str
    arch: str
    cpu_count: int
    total_ram_mb: int
    session_type: str
    kvm_present: bool
    kvm_accessible: bool
    vhost_vsock_present: bool
    vsock_socket_supported: bool
    binder_present: bool
    qemu_path: str | None
    qemu_img_path: str | None
    waydroid_path: str | None
    adb_path: str | None
    zstd_path: str | None
    pkexec_path: str | None
    fprintd_path: str | None
    bluetoothctl_path: str | None
    pcscd_present: bool
    usbip_path: str | None
    gxx_path: str | None
    recommended_backend: str
    hints: list[str] = field(default_factory=list)


def _read_total_ram_mb() -> int:
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                kb = int(line.split()[1])
                return kb // 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0


def _read_os_name() -> str:
    os_release = Path("/etc/os-release")
    if os_release.is_file():
        for line in os_release.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip().strip('"')
    return platform.platform()


def _detect_vsock_family() -> bool:
    return hasattr(socket, "AF_VSOCK")


def _detect_pcscd() -> bool:
    return bool(shutil.which("pcsc_scan") or Path("/run/pcscd/pcscd.comm").exists())


def detect_host() -> HostCapabilities:
    kvm_path = Path("/dev/kvm")
    kvm_present = kvm_path.exists()
    kvm_accessible = kvm_present and os.access(kvm_path, os.R_OK | os.W_OK)

    vhost_vsock_present = Path("/dev/vhost-vsock").exists()
    vsock_supported = _detect_vsock_family()
    binder_present = any(
        Path(p).exists() for p in ("/dev/binder", "/dev/binderfs", "/dev/hwbinder")
    )

    qemu_path = shutil.which("qemu-system-x86_64") or shutil.which("qemu-system-aarch64")
    qemu_img_path = shutil.which("qemu-img")
    waydroid_path = shutil.which("waydroid")
    adb_path = shutil.which("adb")
    zstd_path = shutil.which("zstd")
    pkexec_path = shutil.which("pkexec")
    fprintd_path = shutil.which("fprintd-verify")
    bluetoothctl_path = shutil.which("bluetoothctl")
    pcscd_present = _detect_pcscd()
    usbip_path = shutil.which("usbip")
    gxx_path = shutil.which("g++")

    hints: list[str] = []
    if not kvm_present:
        hints.append("Enable VT-x/AMD-V virtualization in firmware BIOS/UEFI for KVM acceleration.")
    elif not kvm_accessible:
        hints.append("Add your user to the 'kvm' group: sudo usermod -aG kvm $USER")

    if not qemu_path:
        hints.append("Install QEMU/KVM backend: sudo apt install qemu-system-x86 qemu-utils")
    if not qemu_img_path and qemu_path:
        hints.append("Install qemu-utils to convert VHDX disks to qcow2: sudo apt install qemu-utils")
    if not vhost_vsock_present:
        hints.append("Load vhost_vsock for native host<->guest bridges: sudo modprobe vhost_vsock")
    if not waydroid_path and binder_present:
        hints.append("Kernel has binder; Waydroid container backend is supported if installed.")
    if not adb_path:
        hints.append("Install adb for APK install & app control: sudo apt install adb")
    if not zstd_path:
        hints.append("Install zstd to unpack upstream Android 15 disk images: sudo apt install zstd")

    if qemu_path and kvm_accessible:
        recommended = "qemu-kvm"
    elif waydroid_path:
        recommended = "waydroid"
    elif adb_path:
        recommended = "adb"
    else:
        recommended = "qemu-kvm"

    session_type = os.environ.get("XDG_SESSION_TYPE") or (
        "wayland" if os.environ.get("WAYLAND_DISPLAY") else "x11" if os.environ.get("DISPLAY") else "headless"
    )

    return HostCapabilities(
        os_name=_read_os_name(),
        kernel_release=platform.release(),
        arch="arm64" if platform.machine().lower() in ("aarch64", "arm64") else "x64",
        cpu_count=os.cpu_count() or 1,
        total_ram_mb=_read_total_ram_mb(),
        session_type=session_type,
        kvm_present=kvm_present,
        kvm_accessible=kvm_accessible,
        vhost_vsock_present=vhost_vsock_present,
        vsock_socket_supported=vsock_supported,
        binder_present=binder_present,
        qemu_path=qemu_path,
        qemu_img_path=qemu_img_path,
        waydroid_path=waydroid_path,
        adb_path=adb_path,
        zstd_path=zstd_path,
        pkexec_path=pkexec_path,
        fprintd_path=fprintd_path,
        bluetoothctl_path=bluetoothctl_path,
        pcscd_present=pcscd_present,
        usbip_path=usbip_path,
        gxx_path=gxx_path,
        recommended_backend=recommended,
        hints=hints,
    )


def format_doctor_report(caps: HostCapabilities) -> str:
    def badge(ok: bool, yes: str = "OK", no: str = "MISSING") -> str:
        return f"[{yes}]" if ok else f"[{no}]"

    lines = [
        f"OS:               {caps.os_name}",
        f"Kernel:           {caps.kernel_release} ({caps.arch}, {caps.cpu_count} CPUs, {caps.total_ram_mb} MiB RAM)",
        f"Session:          {caps.session_type}",
        f"Recommended:      {caps.recommended_backend}",
        "",
        "Virtualization & Backends:",
        f"  /dev/kvm:       {badge(caps.kvm_accessible, 'READY', 'NO ACCESS' if caps.kvm_present else 'MISSING')}",
        f"  vhost-vsock:    {badge(caps.vhost_vsock_present, 'LOADED', 'MISSING')} (Python AF_VSOCK: {'yes' if caps.vsock_socket_supported else 'no'})",
        f"  qemu-system:    {badge(bool(caps.qemu_path), caps.qemu_path or '')}",
        f"  qemu-img:       {badge(bool(caps.qemu_img_path), caps.qemu_img_path or '')}",
        f"  waydroid:       {badge(bool(caps.waydroid_path), caps.waydroid_path or '')}",
        f"  binder device:  {badge(caps.binder_present, 'PRESENT', 'ABSENT')}",
        f"  adb:            {badge(bool(caps.adb_path), caps.adb_path or '')}",
        "",
        "Host Integration & Bridges:",
        f"  zstd:           {badge(bool(caps.zstd_path), caps.zstd_path or '')}",
        f"  pkexec:         {badge(bool(caps.pkexec_path), caps.pkexec_path or '')}",
        f"  fprintd-verify: {badge(bool(caps.fprintd_path), caps.fprintd_path or '')}",
        f"  bluetoothctl:   {badge(bool(caps.bluetoothctl_path), caps.bluetoothctl_path or '')}",
        f"  pcscd (NFC):    {badge(caps.pcscd_present, 'READY', 'NOT RUNNING')}",
        f"  usbip:          {badge(bool(caps.usbip_path), caps.usbip_path or '')}",
        f"  g++ (C++23):    {badge(bool(caps.gxx_path), caps.gxx_path or '')}",
    ]
    if caps.hints:
        lines.append("")
        lines.append("Setup Hints:")
        for hint in caps.hints:
            lines.append(f"  - {hint}")
    return "\n".join(lines)


def list_adb_devices() -> list[tuple[str, str]]:
    adb = shutil.which("adb")
    if not adb:
        return []
    try:
        proc = subprocess.run([adb, "devices"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return []
    out: list[tuple[str, str]] = []
    for line in proc.stdout.splitlines()[1:]:
        parts = line.strip().split()
        if len(parts) >= 2:
            out.append((parts[0], parts[1]))
    return out
