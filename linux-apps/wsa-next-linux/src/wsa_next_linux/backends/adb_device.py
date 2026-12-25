"""Generic ADB backend (works with QEMU/KVM, Waydroid, emulators, and physical devices)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .base import AndroidBackend, BackendStatus


class AdbBackend(AndroidBackend):
    name = "adb"

    def __init__(self, target: str = "") -> None:
        self.target = target.strip()

    def _bin(self) -> str | None:
        return shutil.which("adb")

    def online_devices(self) -> list[str]:
        binary = self._bin()
        if not binary:
            return []
        try:
            proc = subprocess.run([binary, "devices"], capture_output=True, text=True, timeout=5.0)
        except Exception:
            return []
        devices: list[str] = []
        for line in proc.stdout.splitlines()[1:]:
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1] == "device":
                devices.append(parts[0])
        return devices

    def _resolve_target(self, *, try_connect: bool = False) -> tuple[str | None, str]:
        """Return (serial_to_use, error_message_if_none)."""
        binary = self._bin()
        if not binary:
            return None, "adb is not installed. Run: sudo apt install adb"

        online = self.online_devices()
        if self.target and self.target in online:
            return self.target, ""

        if try_connect and self.target and ":" in self.target:
            try:
                subprocess.run(
                    [binary, "connect", self.target],
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                )
            except Exception:
                pass
            online = self.online_devices()
            if self.target in online:
                return self.target, ""

        if len(online) == 1:
            return online[0], ""
        if len(online) > 1:
            return None, (
                f"Configured ADB target '{self.target}' is not connected. "
                f"Online devices: {', '.join(online)}. Update ADB target in Backups & Settings."
            )
        return None, (
            f"No Android device or VM is running (target '{self.target or 'default'}' is offline).\n"
            "Start your Android VM/emulator, or connect a device with USB debugging / `adb connect <ip:port>`."
        )

    def _cmd(self, *args: str, target_override: str | None = None) -> list[str]:
        binary = self._bin() or "adb"
        tgt = target_override if target_override is not None else self.target
        if tgt:
            return [binary, "-s", tgt, *args]
        return [binary, *args]

    def run(self, *args: str, timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
        binary = self._bin()
        if not binary:
            raise RuntimeError("adb is not installed (sudo apt install adb)")
        return subprocess.run(self._cmd(*args), capture_output=True, text=True, timeout=timeout)

    def status(self) -> BackendStatus:
        binary = self._bin()
        if not binary:
            return BackendStatus(name=self.name, available=False, running=False, detail="adb not installed")
        try:
            online = self.online_devices()
            if self.target:
                if self.target in online:
                    return BackendStatus(
                        name=self.name,
                        available=True,
                        running=True,
                        detail=f"target {self.target} connected",
                    )
                if len(online) == 1:
                    return BackendStatus(
                        name=self.name,
                        available=True,
                        running=True,
                        detail=f"using online device {online[0]} (configured target {self.target} offline)",
                    )
                return BackendStatus(
                    name=self.name,
                    available=True,
                    running=False,
                    detail=f"no Android device connected ({self.target} offline)",
                )
            return BackendStatus(
                name=self.name,
                available=True,
                running=bool(online),
                detail=f"{len(online)} ADB device(s) online" if online else "No ADB devices connected",
            )
        except Exception as exc:
            return BackendStatus(name=self.name, available=True, running=False, detail=str(exc))

    def start(self) -> tuple[bool, str]:
        binary = self._bin()
        if not binary:
            return False, "adb not installed"
        if self.target:
            proc = subprocess.run([binary, "connect", self.target], capture_output=True, text=True, timeout=15.0)
            return proc.returncode == 0, (proc.stdout + proc.stderr).strip()
        proc = subprocess.run([binary, "start-server"], capture_output=True, text=True, timeout=10.0)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip() or "ADB server started"

    def stop(self) -> tuple[bool, str]:
        binary = self._bin()
        if not binary:
            return False, "adb not installed"
        if self.target:
            proc = subprocess.run([binary, "disconnect", self.target], capture_output=True, text=True, timeout=10.0)
            return proc.returncode == 0, (proc.stdout + proc.stderr).strip()
        return True, "No ADB target configured to disconnect."

    def install_apk(self, apk_path: Path) -> tuple[bool, str]:
        target, err = self._resolve_target(try_connect=True)
        if not target:
            return False, err
        try:
            proc = subprocess.run(
                self._cmd("install", "-r", str(apk_path), target_override=target),
                capture_output=True,
                text=True,
                timeout=120.0,
            )
            out = (proc.stdout + proc.stderr).strip()
            return proc.returncode == 0, out or f"Installed on {target}"
        except Exception as exc:
            return False, str(exc)

    def uninstall_app(self, package: str) -> tuple[bool, str]:
        target, err = self._resolve_target(try_connect=True)
        if not target:
            return False, err
        try:
            proc = subprocess.run(
                self._cmd("uninstall", package, target_override=target),
                capture_output=True,
                text=True,
                timeout=60.0,
            )
            return proc.returncode == 0, (proc.stdout + proc.stderr).strip()
        except Exception as exc:
            return False, str(exc)

    def list_apps(self) -> list[tuple[str, str]]:
        target, _err = self._resolve_target(try_connect=False)
        if not target:
            return []
        try:
            proc = subprocess.run(
                self._cmd("shell", "pm", "list", "packages", "-3", target_override=target),
                capture_output=True,
                text=True,
                timeout=15.0,
            )
        except Exception:
            return []
        apps: list[tuple[str, str]] = []
        for line in proc.stdout.splitlines():
            if line.startswith("package:"):
                pkg = line.split(":", 1)[1].strip()
                if pkg:
                    label = pkg.split(".")[-1].replace("_", " ").title()
                    apps.append((pkg, label))
        return sorted(apps)

    def launch_app(self, package: str, activity: str = "") -> tuple[bool, str]:
        target, err = self._resolve_target(try_connect=True)
        if not target:
            return False, err
        try:
            if activity:
                comp = f"{package}/{activity}"
                args = ("shell", "am", "start", "-n", comp)
            else:
                args = ("shell", "monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1")
            proc = subprocess.run(
                self._cmd(*args, target_override=target),
                capture_output=True,
                text=True,
                timeout=15.0,
            )
            return proc.returncode == 0, (proc.stdout + proc.stderr).strip() or f"Launched {package} on {target}"
        except Exception as exc:
            return False, str(exc)

    def read_gsf_android_id(self) -> str | None:
        """Read Google Services Framework android_id (requires root ADB)."""
        try:
            proc = self.run(
                "shell",
                "grep -o 'android_id\">[0-9]*' /data/data/com.google.android.gms/shared_prefs/Checkin.xml",
                timeout=10.0,
            )
            if proc.returncode == 0 and ">" in proc.stdout:
                val = proc.stdout.split(">", 1)[1].strip()
                if val.isdigit():
                    return val
        except Exception:
            pass
        return None

    def open_android_settings(self) -> tuple[bool, str]:
        try:
            proc = self.run("shell", "am", "start", "-a", "android.settings.SETTINGS", timeout=10.0)
            return proc.returncode == 0, (proc.stdout + proc.stderr).strip()
        except Exception as exc:
            return False, str(exc)

    def open_android_files(self) -> tuple[bool, str]:
        try:
            proc = self.run(
                "shell", "am", "start", "-a", "android.intent.action.VIEW",
                "-d", "content://com.android.externalstorage.documents/root/primary",
                timeout=10.0,
            )
            return proc.returncode == 0, (proc.stdout + proc.stderr).strip()
        except Exception as exc:
            return False, str(exc)
