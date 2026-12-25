"""Linux XDG desktop integration (.desktop launchers, icons, notifications, clipboard)."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import default_applications_dir, default_icons_dir


def _sanitize_id(package: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", package).strip("-").lower() or "app"


@dataclass
class DesktopShortcut:
    package: str
    name: str
    desktop_file: Path
    icon_file: Path | None
    exec_cmd: str


def shortcut_path_for(package: str, apps_dir: Path | None = None) -> Path:
    base = apps_dir or default_applications_dir()
    return base / f"wsa-next-app-{_sanitize_id(package)}.desktop"


def create_app_shortcut(
    package: str,
    name: str,
    *,
    activity: str = "",
    icon_source: Path | None = None,
    launcher_bin: str = "wsa-next-linux",
    apps_dir: Path | None = None,
    icons_dir: Path | None = None,
) -> DesktopShortcut:
    """Create an XDG .desktop launcher for an Android app (Linux equivalent of Start menu entries)."""
    a_dir = apps_dir or default_applications_dir()
    i_dir = icons_dir or default_icons_dir()
    a_dir.mkdir(parents=True, exist_ok=True)
    i_dir.mkdir(parents=True, exist_ok=True)

    icon_name = f"wsa-next-{_sanitize_id(package)}"
    icon_dest: Path | None = None
    if icon_source and icon_source.is_file():
        icon_dest = i_dir / f"{icon_name}{icon_source.suffix.lower() or '.png'}"
        shutil.copy2(icon_source, icon_dest)

    cmd_parts = [launcher_bin, "launch", package]
    if activity:
        cmd_parts.extend(["--activity", activity])
    exec_cmd = " ".join(shlex.quote(p) for p in cmd_parts)

    safe_name = name.replace("\n", " ").replace("\r", " ").strip() or package
    desktop_file = shortcut_path_for(package, a_dir)
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.0",
        f"Name={safe_name}",
        f"Comment=Android app ({package}) via WSA-Next Linux",
        f"Exec={exec_cmd}",
        f"Icon={icon_dest if icon_dest else 'wsa-next-linux'}",
        "Terminal=false",
        "Categories=Network;Utility;X-Android;",
        f"StartupWMClass={package}",
        f"X-WSA-Next-Package={package}",
    ]
    desktop_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    desktop_file.chmod(0o755)
    return DesktopShortcut(
        package=package,
        name=safe_name,
        desktop_file=desktop_file,
        icon_file=icon_dest,
        exec_cmd=exec_cmd,
    )


def list_app_shortcuts(apps_dir: Path | None = None) -> list[DesktopShortcut]:
    a_dir = apps_dir or default_applications_dir()
    if not a_dir.is_dir():
        return []
    out: list[DesktopShortcut] = []
    for path in sorted(a_dir.glob("wsa-next-app-*.desktop")):
        text = path.read_text(encoding="utf-8", errors="replace")
        vals: dict[str, str] = {}
        for line in text.splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip()
        pkg = vals.get("X-WSA-Next-Package", "")
        if not pkg:
            continue
        icon_val = vals.get("Icon", "")
        icon_path = Path(icon_val) if icon_val.startswith("/") else None
        out.append(
            DesktopShortcut(
                package=pkg,
                name=vals.get("Name", pkg),
                desktop_file=path,
                icon_file=icon_path,
                exec_cmd=vals.get("Exec", ""),
            )
        )
    return out


def remove_app_shortcut(package: str, apps_dir: Path | None = None) -> bool:
    path = shortcut_path_for(package, apps_dir)
    if path.is_file():
        path.unlink()
        return True
    return False


def send_notification(title: str, body: str, *, urgency: str = "normal") -> bool:
    notify = shutil.which("notify-send")
    if not notify or not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    proc = subprocess.run(
        [notify, "-a", "WSA-Next Linux", "-u", urgency, title, body],
        capture_output=True,
    )
    return proc.returncode == 0


def copy_to_clipboard(text: str) -> bool:
    for cmd in (
        ["wl-copy"],
        ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"],
    ):
        binary = shutil.which(cmd[0])
        if binary:
            proc = subprocess.run([binary, *cmd[1:]], input=text, text=True, capture_output=True)
            if proc.returncode == 0:
                return True
    return False


def open_url(url: str) -> bool:
    xdg = shutil.which("xdg-open")
    if not xdg:
        return False
    proc = subprocess.Popen(
        [xdg, url],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return proc.poll() is None or proc.returncode == 0
