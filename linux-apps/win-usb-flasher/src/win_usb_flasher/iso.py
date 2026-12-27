"""Unprivileged Windows installation ISO inspection using 7z."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
from typing import Optional

FAT32_MAX_FILE_BYTES = 4_294_967_295  # 4 GiB - 1 byte
REQUIRED_SLACK_BYTES = 128 * 1024 * 1024  # 128 MiB overhead slack


@dataclass
class IsoInfo:
    """Summary of a selected ISO file inspected before flashing."""

    path: Path
    file_size_bytes: int
    total_extracted_bytes: int
    inspected: bool
    is_windows_iso: bool
    has_efi_boot: bool = False
    has_bootmgr: bool = False
    has_setup_exe: bool = False
    has_boot_wim: bool = False
    image_rel_path: Optional[str] = None
    image_kind: Optional[str] = None  # "wim", "esd", "swm"
    image_size_bytes: int = 0
    needs_wim_split: bool = False
    largest_file_path: Optional[str] = None
    largest_file_bytes: int = 0
    file_count: int = 0
    note: str = ""

    @property
    def required_usb_bytes(self) -> int:
        base = self.total_extracted_bytes if self.total_extracted_bytes > 0 else self.file_size_bytes
        return base + REQUIRED_SLACK_BYTES

    @property
    def unsupported_large_non_wim(self) -> bool:
        """True if a non-install.wim file exceeds FAT32's 4 GiB limit."""
        if self.largest_file_bytes <= FAT32_MAX_FILE_BYTES:
            return False
        if self.image_rel_path and self.largest_file_path:
            if (
                self.image_kind == "wim"
                and self.largest_file_path.replace("\\", "/").lower()
                == self.image_rel_path.replace("\\", "/").lower()
            ):
                return False
        return True


def parse_7z_slt_listing(iso_path: Path, file_size_bytes: int, stdout: str) -> IsoInfo:
    """Parse `7z l -slt` output into an IsoInfo summary."""
    # Split off header above the dashed separator line after archive metadata.
    parts = stdout.split("----------")
    body = parts[-1] if len(parts) > 1 else stdout

    total_bytes = 0
    file_count = 0
    has_efi = False
    has_bootmgr = False
    has_setup = False
    has_boot_wim = False
    image_rel_path: Optional[str] = None
    image_kind: Optional[str] = None
    image_size = 0
    largest_path: Optional[str] = None
    largest_bytes = 0

    for block in body.split("\n\n"):
        entry: dict[str, str] = {}
        for line in block.splitlines():
            if " = " in line:
                key, val = line.split(" = ", 1)
                entry[key.strip()] = val.strip()

        raw_path = entry.get("Path")
        if not raw_path:
            continue
        is_folder = entry.get("Folder") == "+" or entry.get("Attributes", "").startswith("D")
        if is_folder:
            continue

        norm_rel = raw_path.replace("\\", "/").lstrip("/")
        lower = norm_rel.lower()
        try:
            size = int(entry.get("Size") or 0)
        except ValueError:
            size = 0

        file_count += 1
        total_bytes += size
        if size > largest_bytes:
            largest_bytes = size
            largest_path = norm_rel

        if lower in ("efi/boot/bootx64.efi", "efi/boot/bootaa64.efi"):
            has_efi = True
        elif lower == "bootmgr":
            has_bootmgr = True
        elif lower == "setup.exe":
            has_setup = True
        elif lower == "sources/boot.wim":
            has_boot_wim = True
        elif lower == "sources/install.wim":
            image_rel_path = norm_rel
            image_kind = "wim"
            image_size = size
        elif lower == "sources/install.esd" and image_kind != "wim":
            image_rel_path = norm_rel
            image_kind = "esd"
            image_size = size
        elif lower == "sources/install.swm" and image_kind is None:
            image_rel_path = norm_rel
            image_kind = "swm"
            image_size = size

    is_windows = bool(image_rel_path and (has_boot_wim or has_setup or has_efi or has_bootmgr))
    needs_split = bool(image_kind == "wim" and image_size > FAT32_MAX_FILE_BYTES)

    note = ""
    if not is_windows:
        note = "Missing expected Windows installer files (sources/install.wim or install.esd)."
    elif needs_split:
        note = "install.wim exceeds 4 GiB FAT32 limit — it will be split into install.swm automatically."
    elif image_kind == "esd":
        note = "Compressed install.esd detected — fits directly on FAT32 without splitting."
    elif image_kind == "wim":
        note = "Standard install.wim fits directly on FAT32 without splitting."

    return IsoInfo(
        path=iso_path,
        file_size_bytes=file_size_bytes,
        total_extracted_bytes=total_bytes,
        inspected=True,
        is_windows_iso=is_windows,
        has_efi_boot=has_efi,
        has_bootmgr=has_bootmgr,
        has_setup_exe=has_setup,
        has_boot_wim=has_boot_wim,
        image_rel_path=image_rel_path,
        image_kind=image_kind,
        image_size_bytes=image_size,
        needs_wim_split=needs_split,
        largest_file_path=largest_path,
        largest_file_bytes=largest_bytes,
        file_count=file_count,
        note=note,
    )


def inspect_iso(iso_path: Path) -> IsoInfo:
    """Inspect a Windows ISO file without requiring root privileges."""
    path = Path(iso_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"ISO file not found: {path}")
    if path.suffix.lower() != ".iso":
        raise ValueError(f"Expected an .iso file, got '{path.suffix or '(none)'}'.")

    file_size = path.stat().st_size
    if not shutil.which("7z"):
        return IsoInfo(
            path=path,
            file_size_bytes=file_size,
            total_extracted_bytes=file_size,
            inspected=False,
            is_windows_iso=True,
            note="7z is not installed; ISO contents will be verified during flashing.",
        )

    try:
        res = subprocess.run(
            ["7z", "l", "-slt", str(path)],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except Exception as exc:
        return IsoInfo(
            path=path,
            file_size_bytes=file_size,
            total_extracted_bytes=file_size,
            inspected=False,
            is_windows_iso=True,
            note=f"Could not pre-inspect ISO ({exc}); helper will verify after mounting.",
        )

    if res.returncode != 0:
        err = (res.stderr or res.stdout).strip().splitlines()
        hint = err[-1] if err else "unknown 7z error"
        return IsoInfo(
            path=path,
            file_size_bytes=file_size,
            total_extracted_bytes=file_size,
            inspected=False,
            is_windows_iso=True,
            note=f"Pre-inspection skipped ({hint}); helper will verify after mounting.",
        )

    return parse_7z_slt_listing(path, file_size, res.stdout)
