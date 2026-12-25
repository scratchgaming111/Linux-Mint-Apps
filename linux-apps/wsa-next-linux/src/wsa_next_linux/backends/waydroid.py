"""Waydroid (LXC container) backend adapter for native Linux Android."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .base import AndroidBackend, BackendStatus


class WaydroidBackend(AndroidBackend):
    name = "waydroid"

    def _bin(self) -> str | None:
        return shutil.which("waydroid")

    def _run(self, *args: str, timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
        binary = self._bin()
        if not binary:
            raise RuntimeError("waydroid is not installed")
        return subprocess.run([binary, *args], capture_output=True, text=True, timeout=timeout)

    def status(self) -> BackendStatus:
        binary = self._bin()
        if not binary:
            return BackendStatus(
                name=self.name,
                available=False,
                running=False,
                detail="waydroid not installed",
            )
        try:
            proc = self._run("status", timeout=5.0)
            running = "RUNNING" in proc.stdout.upper()
            detail = proc.stdout.strip().replace("\n", " | ")
            return BackendStatus(name=self.name, available=True, running=running, detail=detail)
        except Exception as exc:
            return BackendStatus(name=self.name, available=True, running=False, detail=str(exc))

    def start(self) -> tuple[bool, str]:
        if not self._bin():
            return False, "waydroid is not installed."
        proc = self._run("session", "start")
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip() or "Waydroid session started"

    def stop(self) -> tuple[bool, str]:
        if not self._bin():
            return False, "waydroid is not installed."
        proc = self._run("session", "stop")
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip() or "Waydroid session stopped"

    def install_apk(self, apk_path: Path) -> tuple[bool, str]:
        if not self._bin():
            return False, "waydroid is not installed."
        proc = self._run("app", "install", str(apk_path), timeout=120.0)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip()

    def uninstall_app(self, package: str) -> tuple[bool, str]:
        if not self._bin():
            return False, "waydroid is not installed."
        proc = self._run("app", "remove", package, timeout=60.0)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip()

    def list_apps(self) -> list[tuple[str, str]]:
        if not self._bin():
            return []
        try:
            proc = self._run("app", "list", timeout=15.0)
        except Exception:
            return []
        apps: list[tuple[str, str]] = []
        current_name = ""
        for line in proc.stdout.splitlines():
            line = line.strip()
            if line.startswith("Name:"):
                current_name = line.split(":", 1)[1].strip()
            elif line.startswith("packageName:"):
                pkg = line.split(":", 1)[1].strip()
                apps.append((pkg, current_name or pkg))
                current_name = ""
        return apps

    def launch_app(self, package: str, activity: str = "") -> tuple[bool, str]:
        if not self._bin():
            return False, "waydroid is not installed."
        proc = self._run("app", "launch", package)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip() or f"Launched {package}"

    def show_full_ui(self) -> tuple[bool, str]:
        if not self._bin():
            return False, "waydroid is not installed."
        subprocess.Popen([self._bin() or "waydroid", "show-full-ui"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True, "Opening Waydroid full UI."
