"""Abstract backend interface for WSA-Next Linux runtimes."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class BackendStatus:
    name: str
    available: bool
    running: bool
    detail: str = ""
    apps_count: int = 0
    extra: dict[str, str] = field(default_factory=dict)


class AndroidBackend(ABC):
    name: str = "unknown"

    @abstractmethod
    def status(self) -> BackendStatus:
        """Return live availability and running status."""

    @abstractmethod
    def start(self) -> tuple[bool, str]:
        """Start the Android subsystem."""

    @abstractmethod
    def stop(self) -> tuple[bool, str]:
        """Stop the Android subsystem."""

    @abstractmethod
    def install_apk(self, apk_path: Path) -> tuple[bool, str]:
        """Install an APK file."""

    @abstractmethod
    def uninstall_app(self, package: str) -> tuple[bool, str]:
        """Uninstall an app by package name."""

    @abstractmethod
    def list_apps(self) -> list[tuple[str, str]]:
        """Return list of (package, label) tuples."""

    @abstractmethod
    def launch_app(self, package: str, activity: str = "") -> tuple[bool, str]:
        """Launch an installed Android app."""
