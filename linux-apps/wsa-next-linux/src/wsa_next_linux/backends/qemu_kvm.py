"""QEMU/KVM + vhost-vsock backend for running Android 15 disk images on Linux."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
from pathlib import Path

from ..config import Settings, detect_host_arch
from .adb_device import AdbBackend
from .base import AndroidBackend, BackendStatus

DISK_ORDER = ("system", "vendor", "system_ext", "product", "userdata", "metadata")


class QemuKvmBackend(AndroidBackend):
    name = "qemu-kvm"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.install_dir = Path(settings.install_dir)
        self.pid_file = self.install_dir / "qemu.pid"
        self.adb = AdbBackend(target=settings.adb_target)

    def _qemu_binary(self) -> str | None:
        arch = detect_host_arch()
        if arch == "arm64":
            return shutil.which("qemu-system-aarch64")
        return shutil.which("qemu-system-x86_64")

    def _read_pid(self) -> int | None:
        if not self.pid_file.is_file():
            return None
        try:
            pid = int(self.pid_file.read_text(encoding="utf-8").strip())
            os.kill(pid, 0)
            return pid
        except (ValueError, OSError):
            return None

    def find_disks(self) -> dict[str, Path]:
        found: dict[str, Path] = {}
        for name in DISK_ORDER:
            for ext in (".qcow2", ".img", ".raw", ".vhdx"):
                candidate = self.install_dir / f"{name}{ext}"
                if candidate.is_file():
                    found[name] = candidate
                    break
        return found

    def find_kernel_initrd(self) -> tuple[Path | None, Path | None]:
        kernel = None
        initrd = None
        for k in (self.install_dir / "Tools" / "kernel", self.install_dir / "kernel"):
            if k.is_file():
                kernel = k
                break
        for i in (self.install_dir / "Tools" / "initrd.img", self.install_dir / "initrd.img"):
            if i.is_file():
                initrd = i
                break
        return kernel, initrd

    def convert_vhdx_disks(self) -> list[Path]:
        """Convert any downloaded .vhdx images to .qcow2 using qemu-img."""
        qemu_img = shutil.which("qemu-img")
        if not qemu_img:
            raise RuntimeError("qemu-img not found. Install with: sudo apt install qemu-utils")
        converted: list[Path] = []
        for name in DISK_ORDER:
            src = self.install_dir / f"{name}.vhdx"
            if src.is_file():
                dst = src.with_suffix(".qcow2")
                proc = subprocess.run(
                    [qemu_img, "convert", "-f", "vhdx", "-O", "qcow2", str(src), str(dst)],
                    capture_output=True,
                    text=True,
                )
                if proc.returncode != 0:
                    raise RuntimeError(f"Failed converting {src.name}: {proc.stderr.strip()}")
                converted.append(dst)
        return converted

    def build_command(self) -> list[str]:
        """Build the full QEMU/KVM command line with vhost-vsock, virtio-gpu, and ADB forward."""
        qemu = self._qemu_binary() or "qemu-system-x86_64"
        arch = detect_host_arch()
        cmd = [qemu]

        kvm_ok = Path("/dev/kvm").exists() and os.access("/dev/kvm", os.R_OK | os.W_OK)
        if arch == "x64":
            cmd.extend(["-machine", "q35,accel=kvm" if kvm_ok else "q35"])
            cmd.extend(["-cpu", "host" if kvm_ok else "qemu64"])
        else:
            cmd.extend(["-machine", "virt,accel=kvm" if kvm_ok else "virt"])
            cmd.extend(["-cpu", "host" if kvm_ok else "cortex-a72"])

        cmd.extend(["-smp", str(max(1, self.settings.vm_cpus))])
        cmd.extend(["-m", str(max(1024, self.settings.vm_memory_mb))])

        # Display & GPU
        display = self.settings.vm_display_backend
        if display == "auto":
            display = "gtk" if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") else "none"
        if display == "none":
            cmd.extend(["-display", "none"])
        else:
            gl = "on" if self.settings.vm_gpu_mode == "virgl" else "off"
            cmd.extend(["-display", f"{display},gl={gl}"])
        if self.settings.vm_gpu_mode == "virgl":
            cmd.extend(["-device", "virtio-gpu-gl-pci,xres=1280,yres=720"])
        else:
            cmd.extend(["-device", "virtio-gpu-pci,xres=1280,yres=720"])

        # Networking with ADB port forwarding (host:5555 -> guest:5555)
        adb_port = 5555
        if ":" in self.settings.adb_target:
            try:
                adb_port = int(self.settings.adb_target.rsplit(":", 1)[1])
            except ValueError:
                adb_port = 5555
        cmd.extend([
            "-netdev", f"user,id=net0,hostfwd=tcp:127.0.0.1:{adb_port}-:5555",
            "-device", "virtio-net-pci,netdev=net0",
        ])

        # Native Linux vhost-vsock for all WSA-Next bridges (WSFP, WSEV, WSRG, WSWF, WSPX, WSKM, ...)
        if Path("/dev/vhost-vsock").exists():
            cmd.extend(["-device", f"vhost-vsock-pci,guest-cid={max(3, self.settings.vm_cid)}"])

        # Input & Audio
        cmd.extend(["-device", "virtio-keyboard-pci", "-device", "virtio-tablet-pci"])
        cmd.extend(["-audiodev", "pa,id=snd0", "-device", "intel-hda", "-device", "hda-duplex,audiodev=snd0"])

        # Disks
        disks = self.find_disks()
        for idx, name in enumerate(DISK_ORDER):
            disk = disks.get(name)
            if not disk:
                continue
            fmt = "qcow2" if disk.suffix == ".qcow2" else "vhdx" if disk.suffix == ".vhdx" else "raw"
            readonly = ",readonly=on" if name in ("system", "vendor", "system_ext", "product") else ""
            cmd.extend([
                "-drive", f"file={disk},format={fmt},if=none,id=drv{idx}{readonly}",
                "-device", f"virtio-blk-pci,drive=drv{idx}",
            ])

        # Kernel / initrd
        kernel, initrd = self.find_kernel_initrd()
        if kernel:
            cmd.extend(["-kernel", str(kernel)])
            if initrd:
                cmd.extend(["-initrd", str(initrd)])
            cmd.extend([
                "-append",
                "console=ttyS0 root=/dev/vda ro androidboot.hardware=wsa_x86_64 "
                "androidboot.fstab_suffix=1.windows quiet",
            ])

        cmd.extend(["-pidfile", str(self.pid_file)])
        cmd.extend(["-serial", f"file:{self.install_dir / 'serial.log'}"])
        return cmd

    def status(self) -> BackendStatus:
        qemu = self._qemu_binary()
        pid = self._read_pid()
        disks = self.find_disks()
        detail = f"pid={pid}" if pid else f"{len(disks)} disk image(s) in {self.install_dir}"
        if not qemu:
            detail = "qemu-system not installed (sudo apt install qemu-system-x86 qemu-utils)"
        return BackendStatus(
            name=self.name,
            available=bool(qemu),
            running=pid is not None,
            detail=detail,
            extra={
                "kvm": "yes" if os.access("/dev/kvm", os.R_OK | os.W_OK) else "no",
                "vhost_vsock": "yes" if Path("/dev/vhost-vsock").exists() else "no",
                "disks": ",".join(sorted(disks.keys())),
            },
        )

    def start(self) -> tuple[bool, str]:
        if self._read_pid():
            return True, "QEMU/KVM Android VM is already running."
        if not self._qemu_binary():
            return False, "qemu-system is not installed. Run: sudo apt install qemu-system-x86 qemu-utils"
        if not self.find_disks():
            return False, f"No Android disk images found in {self.install_dir}. Download images first."
        self.install_dir.mkdir(parents=True, exist_ok=True)
        cmd = self.build_command()
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        return True, f"Launched QEMU/KVM VM (pid={proc.pid}, cid={self.settings.vm_cid})."

    def stop(self) -> tuple[bool, str]:
        pid = self._read_pid()
        if not pid:
            return True, "QEMU/KVM Android VM is not running."
        try:
            os.kill(pid, signal.SIGTERM)
            self.pid_file.unlink(missing_ok=True)
            return True, f"Sent SIGTERM to QEMU/KVM VM (pid={pid})."
        except OSError as exc:
            return False, f"Failed to stop VM: {exc}"

    def install_apk(self, apk_path: Path) -> tuple[bool, str]:
        return self.adb.install_apk(apk_path)

    def uninstall_app(self, package: str) -> tuple[bool, str]:
        return self.adb.uninstall_app(package)

    def list_apps(self) -> list[tuple[str, str]]:
        return self.adb.list_apps()

    def launch_app(self, package: str, activity: str = "") -> tuple[bool, str]:
        return self.adb.launch_app(package, activity)
