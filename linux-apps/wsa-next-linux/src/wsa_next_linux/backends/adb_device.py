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

    def _cmd(self, *args: str) -> list[str]:
        binary = self._bin() or "adb"
        if self.target:
            return [binary, "-s", self.target, *args]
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
            proc = subprocess.run([binary, "devices"], capture_output=True, text=True, timeout=5.0)
            lines = [ln.strip() for ln in proc.stdout.splitlines()[1:] if ln.strip()]
            online = [ln for ln in lines if ln.endswith("\tdevice") or " device" in ln]
            if self.target:
                matched = any(ln.startswith(self.target) for ln in online)
                return BackendStatus(
                    name=self.name,
                    available=True,
                    running=matched,
                    detail=f"target {self.target} {'connected' if matched else 'offline'} ({len(online)} total online)",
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
        try:
            proc = self.run("install", "-r", str(apk_path), timeout=120.0)
            return proc.returncode == 0, (proc.stdout + proc.stderr).strip()
        except Exception as exc:
            return False, str(exc)

    def uninstall_app(self, package: str) -> tuple[bool, str]:
        try:
            proc = self.run("uninstall", package, timeout=60.0)
            return proc.returncode == 0, (proc.stdout + proc.stderr).strip()
        except Exception as exc:
            return False, str(exc)

    def list_apps(self) -> list[tuple[str, str]]:
        try:
            proc = self.run("shell", "pm", "list", "packages", "-3", timeout=15.0)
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
        try:
            if activity:
                comp = f"{package}/{activity}"
                proc = self.run("shell", "am", "start", "-n", comp, timeout=15.0)
            else:
                proc = self.run(
                    "shell", "monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1",
                    timeout=15.0,
                )
            return proc.returncode == 0, (proc.stdout + proc.stderr).strip() or f"Launched {package}"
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
