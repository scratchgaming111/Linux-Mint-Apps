"""Privileged Windows USB flashing orchestration, validation, and progress parsing."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import subprocess
from typing import Callable, Dict, List, Optional, Tuple

from .usb import UsbDrive, unmount_drive_partitions

INSTALLED_HELPER_PATH = Path("/usr/lib/win-usb-flasher/win-usb-helper")
REQUIRED_TOOLS = ("parted", "mkfs.vfat", "wimlib-imagex", "rsync", "wipefs", "lsblk", "pkexec")
DEVICE_PATH_RE = re.compile(r"^/dev/(sd[a-z]+|hd[a-z]+|vd[a-z]+|mmcblk[0-9]+)$")
RSYNC_PROGRESS_RE = re.compile(r"\b(\d{1,3})%")
WIM_SPLIT_PROGRESS_RE = re.compile(r"Splitting WIM:\s*(\d{1,3})%")

BOOT_MODES: List[Tuple[str, str]] = [
    ("GPT", "UEFI — GPT + FAT32 (Recommended, Secure Boot ready)"),
    ("MBR", "Legacy BIOS — MBR + FAT32 (Older PCs)"),
]


def get_project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def find_helper_script() -> Path:
    """Locate the privileged win-usb-helper script."""
    if INSTALLED_HELPER_PATH.is_file():
        return INSTALLED_HELPER_PATH
    dev_helper = get_project_root() / "packaging" / "lib" / "win-usb-helper"
    if dev_helper.is_file():
        return dev_helper
    raise FileNotFoundError("Privileged helper 'win-usb-helper' was not found.")


def check_system_tools() -> Dict[str, bool]:
    """Return availability map for required host CLI tools."""
    status = {tool: shutil.which(tool) is not None for tool in REQUIRED_TOOLS}
    status["7z"] = shutil.which("7z") is not None
    status["grub-bios"] = (
        shutil.which("grub-install") is not None and Path("/usr/lib/grub/i386-pc").is_dir()
    )
    return status


def sanitize_fat32_label(label: str) -> str:
    """Sanitize a volume label for FAT32 (max 11 uppercase ASCII chars)."""
    cleaned = re.sub(r"[^A-Z0-9_-]", "", (label or "").upper())[:11]
    return cleaned or "WININSTALL"


def suggest_label_from_iso(iso_path: Path) -> str:
    """Suggest a neat FAT32 label from a Windows ISO filename."""
    stem = iso_path.stem.upper()
    if "WIN11" in stem or "WINDOWS_11" in stem or "WINDOWS11" in stem or "WIN 11" in stem:
        return "WIN11SETUP"
    if "WIN10" in stem or "WINDOWS_10" in stem or "WINDOWS10" in stem or "WIN 10" in stem:
        return "WIN10SETUP"
    if "SERVER" in stem:
        return "WINSERVER"
    return "WININSTALL"


def generate_win11_bypass_xml() -> str:
    """Return a minimal autounattend.xml that sets LabConfig bypass keys in Windows PE."""
    return """<?xml version="1.0" encoding="utf-8"?>
<unattend xmlns="urn:schemas-microsoft-com:unattend">
  <settings pass="windowsPE">
    <component name="Microsoft-Windows-Setup" processorArchitecture="amd64" publicKeyToken="31bf3856ad364e35" language="neutral" versionScope="nonSxS">
      <RunSynchronous>
        <RunSynchronousCommand wcm:action="add" xmlns:wcm="http://schemas.microsoft.com/WMIConfig/2002/State">
          <Order>1</Order>
          <Path>reg add HKLM\\SYSTEM\\Setup\\LabConfig /v BypassTPMCheck /t REG_DWORD /d 1 /f</Path>
        </RunSynchronousCommand>
        <RunSynchronousCommand wcm:action="add" xmlns:wcm="http://schemas.microsoft.com/WMIConfig/2002/State">
          <Order>2</Order>
          <Path>reg add HKLM\\SYSTEM\\Setup\\LabConfig /v BypassSecureBootCheck /t REG_DWORD /d 1 /f</Path>
        </RunSynchronousCommand>
        <RunSynchronousCommand wcm:action="add" xmlns:wcm="http://schemas.microsoft.com/WMIConfig/2002/State">
          <Order>3</Order>
          <Path>reg add HKLM\\SYSTEM\\Setup\\LabConfig /v BypassRAMCheck /t REG_DWORD /d 1 /f</Path>
        </RunSynchronousCommand>
        <RunSynchronousCommand wcm:action="add" xmlns:wcm="http://schemas.microsoft.com/WMIConfig/2002/State">
          <Order>4</Order>
          <Path>reg add HKLM\\SYSTEM\\Setup\\LabConfig /v BypassCPUCheck /t REG_DWORD /d 1 /f</Path>
        </RunSynchronousCommand>
        <RunSynchronousCommand wcm:action="add" xmlns:wcm="http://schemas.microsoft.com/WMIConfig/2002/State">
          <Order>5</Order>
          <Path>reg add HKLM\\SYSTEM\\Setup\\LabConfig /v BypassStorageCheck /t REG_DWORD /d 1 /f</Path>
        </RunSynchronousCommand>
      </RunSynchronous>
    </component>
  </settings>
</unattend>
"""


def build_helper_args(
    iso_path: Path,
    device_path: str,
    partition_style: str = "GPT",
    label: str = "WININSTALL",
    bypass_win11_reqs: bool = False,
) -> List[str]:
    """Validate inputs and build CLI arguments for win-usb-helper."""
    if not DEVICE_PATH_RE.fullmatch(device_path):
        raise ValueError(f"Unsupported or unsafe target device path: {device_path}")

    style = (partition_style or "GPT").strip().upper()
    if style not in ("GPT", "MBR"):
        raise ValueError(f"Unsupported boot mode '{partition_style}'. Expected GPT or MBR.")

    iso = Path(iso_path)
    if iso.suffix.lower() != ".iso":
        raise ValueError(f"A .iso file is required (got '{iso.suffix}').")
    if not iso.is_file():
        raise FileNotFoundError(f"Windows ISO file not found: {iso}")

    args = [
        str(find_helper_script()),
        "--iso",
        str(iso.resolve()),
        "--device",
        device_path,
        "--style",
        style,
        "--label",
        sanitize_fat32_label(label),
    ]
    if bypass_win11_reqs:
        args.append("--bypass-win11-reqs")
    return args


@dataclass
class FlashEvent:
    """Parsed output event from win-usb-helper."""

    kind: str  # "step", "progress", "done", "error", "log"
    text: str = ""
    percent: Optional[int] = None


def parse_helper_line(line: str) -> FlashEvent:
    """Parse one stdout line (newline or carriage-return terminated) from the helper."""
    stripped = line.strip()
    if stripped.startswith("[STEP] "):
        return FlashEvent(kind="step", text=stripped[7:].strip())
    if stripped.startswith("[PROGRESS] "):
        raw_pct = stripped[11:].strip()
        try:
            pct = max(0, min(100, int(raw_pct)))
            return FlashEvent(kind="progress", percent=pct)
        except ValueError:
            return FlashEvent(kind="log", text=stripped)
    if stripped.startswith("[DONE] "):
        return FlashEvent(kind="done", text=stripped[7:].strip(), percent=100)
    if stripped.startswith("[ERROR] "):
        return FlashEvent(kind="error", text=stripped[8:].strip())

    # Fallback direct parsing for rsync --info=progress2 and wimlib-imagex split output
    wim_match = WIM_SPLIT_PROGRESS_RE.search(stripped)
    if wim_match:
        pct = max(0, min(100, int(wim_match.group(1))))
        return FlashEvent(kind="progress", text=stripped, percent=pct)

    return FlashEvent(kind="log", text=stripped)


def run_flash_operation(
    iso_path: Path,
    drive: UsbDrive,
    partition_style: str = "GPT",
    label: str = "WININSTALL",
    bypass_win11_reqs: bool = False,
    event_cb: Optional[Callable[[FlashEvent], None]] = None,
) -> Tuple[int, str]:
    """Execute Windows ISO flashing via pkexec and stream parsed progress events."""
    try:
        unmount_drive_partitions(drive)
    except Exception as exc:
        if event_cb:
            event_cb(
                FlashEvent(
                    kind="log",
                    text=f"Note: pre-unmount returned '{exc}'; privileged helper will retry.",
                )
            )

    helper_args = build_helper_args(
        iso_path=iso_path,
        device_path=drive.path,
        partition_style=partition_style,
        label=label,
        bypass_win11_reqs=bypass_win11_reqs,
    )
    cmd = ["pkexec", *helper_args]
    if event_cb:
        event_cb(FlashEvent(kind="log", text=f"Launching privileged helper for {drive.path}..."))

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=0,
    )
    assert proc.stdout is not None

    log_lines: List[str] = []
    buffer = bytearray()

    def handle_segment(raw_bytes: bytes) -> None:
        text = raw_bytes.decode("utf-8", errors="replace").strip()
        if not text:
            return
        event = parse_helper_line(text)
        # Keep log clean by not flooding with raw [PROGRESS] ticks.
        if event.kind != "progress":
            log_lines.append(text)
        if event_cb:
            event_cb(event)

    while True:
        chunk = proc.stdout.read(256)
        if not chunk:
            break
        buffer.extend(chunk)
        while True:
            idx_n = buffer.find(b"\n")
            idx_r = buffer.find(b"\r")
            if idx_n == -1 and idx_r == -1:
                break
            if idx_n == -1:
                split_idx = idx_r
            elif idx_r == -1:
                split_idx = idx_n
            else:
                split_idx = min(idx_n, idx_r)
            seg = bytes(buffer[:split_idx])
            del buffer[: split_idx + 1]
            handle_segment(seg)

    if buffer:
        handle_segment(bytes(buffer))

    rc = proc.wait()
    return rc, "\n".join(log_lines)
