"""File detection and inspection for .deb, .sh, .run, and Linux scripts/binaries."""

from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
import urllib.parse
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

MAX_HEAD_BYTES = 8192
MAX_PREVIEW_LINES = 80

SHELL_EXTENSIONS = {".sh", ".bash", ".dash", ".zsh", ".ksh", ".fish"}
RUN_EXTENSIONS = {".run", ".bin"}
PYTHON_EXTENSIONS = {".py", ".pyw"}
SCRIPT_EXTENSIONS = {".pl", ".rb", ".js", ".mjs", ".php"}

INTERPRETER_BY_EXT = {
    ".sh": "bash",
    ".bash": "bash",
    ".dash": "dash",
    ".zsh": "zsh",
    ".ksh": "ksh",
    ".fish": "fish",
    ".py": "python3",
    ".pyw": "python3",
    ".pl": "perl",
    ".rb": "ruby",
    ".js": "node",
    ".mjs": "node",
    ".php": "php",
}

ELF_ARCH_MAP = {
    (2, 62): "amd64",
    (1, 3): "i386",
    (2, 183): "arm64",
    (1, 40): "armhf",
    (2, 243): "riscv64",
}

MAKSELF_MARKERS = (
    b"makeself",
    b"Makeself",
    b"__ARCHIVE_BELOW__",
    b"__START_TAR__",
    b"SKIP=",
)

ADMIN_COMMAND_HINTS = (
    "apt ",
    "apt-get",
    "dpkg",
    "systemctl",
    "service ",
    "usermod",
    "chown ",
    "mkfs",
    "mount ",
    "modprobe",
    "EUID",
    "id -u",
    "/etc/",
    "/usr/local/",
    "/opt/",
)


class ScriptKind(str, Enum):
    """Supported runnable package, script, or installer categories."""

    DEB = "deb"
    SHELL = "shell"
    RUN = "run"
    PYTHON = "python"
    SCRIPT = "script"
    APPIMAGE = "appimage"
    ELF = "elf"
    UNKNOWN = "unknown"


KIND_LABELS = {
    ScriptKind.DEB: ".DEB Package",
    ScriptKind.SHELL: ".SH Shell Script",
    ScriptKind.RUN: ".RUN Installer",
    ScriptKind.PYTHON: ".PY Python Script",
    ScriptKind.SCRIPT: "Linux Script",
    ScriptKind.APPIMAGE: "AppImage",
    ScriptKind.ELF: "ELF Executable",
    ScriptKind.UNKNOWN: "Unsupported File",
}

KIND_BADGES = {
    ScriptKind.DEB: "DEB",
    ScriptKind.SHELL: "SH",
    ScriptKind.RUN: "RUN",
    ScriptKind.PYTHON: "PY",
    ScriptKind.SCRIPT: "SCRIPT",
    ScriptKind.APPIMAGE: "APPIMAGE",
    ScriptKind.ELF: "ELF",
    ScriptKind.UNKNOWN: "?",
}


@dataclass
class DetectedItem:
    """Inspection result for a dropped or selected file."""

    path: Path
    name: str
    kind: ScriptKind
    kind_label: str
    badge: str
    size_bytes: int
    is_executable: bool
    is_binary: bool
    is_elf: bool
    has_crlf: bool
    shebang: Optional[str] = None
    interpreter: Optional[str] = None
    arch: Optional[str] = None
    deb_package: Optional[str] = None
    deb_version: Optional[str] = None
    deb_summary: Optional[str] = None
    recommended_admin: bool = False
    warnings: List[str] = field(default_factory=list)
    preview_text: str = ""

    @property
    def is_supported(self) -> bool:
        return self.kind != ScriptKind.UNKNOWN

    @property
    def summary_line(self) -> str:
        if self.kind == ScriptKind.DEB:
            pkg = self.deb_package or self.name
            ver = f" v{self.deb_version}" if self.deb_version else ""
            arch = f" ({self.arch})" if self.arch else ""
            return f"{pkg}{ver}{arch} — {self.deb_summary or 'Debian package'}"
        parts: List[str] = []
        if self.interpreter:
            parts.append(f"via {self.interpreter}")
        elif self.is_elf:
            parts.append(f"ELF {self.arch or 'native'}")
        parts.append(_format_size(self.size_bytes))
        if not self.is_executable and self.kind in (ScriptKind.RUN, ScriptKind.APPIMAGE, ScriptKind.ELF):
            parts.append("not +x (will enable)")
        if self.has_crlf:
            parts.append("CRLF")
        return " · ".join(parts)


def _format_size(num_bytes: int) -> str:
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{num_bytes} B"


def parse_dropped_uris(raw_payload: str) -> List[Path]:
    """Parse `text/uri-list` or newline-separated local paths into Path objects."""
    paths: List[Path] = []
    seen: set[str] = set()
    for raw_line in raw_payload.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if (line.startswith('"') and line.endswith('"')) or (
            line.startswith("'") and line.endswith("'")
        ):
            line = line[1:-1].strip()
        if line.startswith("file://"):
            parsed = urllib.parse.urlparse(line)
            if parsed.netloc not in ("", "localhost"):
                continue
            local_str = urllib.parse.unquote(parsed.path)
            if not local_str:
                continue
            p = Path(local_str)
        elif "://" in line:
            # Skip remote http(s) URLs; only local files/folders are executed.
            continue
        else:
            p = Path(line).expanduser()
        key = str(p)
        if key not in seen:
            seen.add(key)
            paths.append(p)
    return paths


def _parse_shebang(first_line: str) -> tuple[Optional[str], Optional[str]]:
    if not first_line.startswith("#!"):
        return None, None
    raw = first_line[2:].strip()
    if not raw:
        return first_line.strip(), None
    tokens = raw.split()
    exe = os.path.basename(tokens[0])
    if exe == "env" and len(tokens) > 1:
        idx = 1
        while idx < len(tokens) and tokens[idx].startswith("-"):
            idx += 1
        if idx < len(tokens):
            exe = os.path.basename(tokens[idx])
    return first_line.strip(), exe


def _detect_elf_arch(raw_head: bytes) -> Optional[str]:
    if len(raw_head) >= 20 and raw_head.startswith(b"\x7fELF"):
        ei_class = raw_head[4]
        ei_data = raw_head[5]
        endian = "<" if ei_data == 1 else (">" if ei_data == 2 else None)
        if endian is not None:
            (e_machine,) = struct.unpack(f"{endian}H", raw_head[18:20])
            return ELF_ARCH_MAP.get((ei_class, e_machine))
    return None


def _inspect_deb_metadata(path: Path) -> tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """Query package, version, arch, and short summary using `dpkg-deb -f`."""
    dpkg_deb = shutil.which("dpkg-deb")
    if not dpkg_deb:
        return None, None, None, None
    try:
        res = subprocess.run(
            [
                dpkg_deb,
                "-W",
                "--showformat=${Package}\t${Version}\t${Architecture}\t${binary:Summary}\n",
                str(path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None, None, None, None

    if res.returncode != 0 or not res.stdout.strip():
        return None, None, None, None

    parts = res.stdout.rstrip("\n").split("\t")
    pkg = parts[0].strip() if len(parts) > 0 and parts[0].strip() else None
    ver = parts[1].strip() if len(parts) > 1 and parts[1].strip() else None
    arch = parts[2].strip() if len(parts) > 2 and parts[2].strip() else None
    summary = parts[3].strip() if len(parts) > 3 and parts[3].strip() else None
    return pkg, ver, arch, summary


def _extract_preview(raw_head: bytes, is_binary: bool) -> str:
    if not raw_head:
        return "(Empty file)"
    if is_binary:
        # Show ASCII header lines up to binary payload for hybrid .run installers.
        text_lines: List[str] = []
        for raw_line in raw_head.splitlines():
            if b"\x00" in raw_line:
                break
            decoded = raw_line.decode("utf-8", errors="replace")
            if sum(1 for c in decoded if ord(c) < 32 and c not in "\t\r") > 3:
                break
            text_lines.append(decoded.rstrip("\r"))
            if len(text_lines) >= MAX_PREVIEW_LINES:
                break
        if text_lines:
            return "\n".join(text_lines) + "\n\n[... binary payload follows ...]"
        return "[Binary / ELF payload]"

    text = raw_head.decode("utf-8", errors="replace")
    lines = text.splitlines()[:MAX_PREVIEW_LINES]
    return "\n".join(lines)


def _needs_admin_hint(text_preview: str) -> bool:
    if not text_preview:
        return False
    non_comments = "\n".join(
        line for line in text_preview.splitlines() if not line.lstrip().startswith("#")
    )
    return any(hint in non_comments for hint in ADMIN_COMMAND_HINTS)


def inspect_file(path: Path) -> DetectedItem:
    """Inspect a local file and classify whether it is .deb, .sh, .run, or another script."""
    resolved = path.expanduser()
    name = resolved.name
    lower_name = name.lower()
    suffix = resolved.suffix.lower()

    stat = resolved.stat()
    size_bytes = stat.st_size
    is_executable = os.access(resolved, os.X_OK)

    with open(resolved, "rb") as fh:
        head = fh.read(MAX_HEAD_BYTES)

    is_elf = head.startswith(b"\x7fELF")
    is_ar_deb = head.startswith(b"!<arch>\n")
    is_appimage = lower_name.endswith(".appimage") and is_elf

    # Determine whether header is text or binary/hybrid.
    first_chunk = head[:512]
    has_nul = b"\x00" in first_chunk
    is_binary = is_elf or is_ar_deb or has_nul
    has_crlf = b"\r\n" in head and not is_elf and not is_ar_deb

    shebang: Optional[str] = None
    interpreter: Optional[str] = None
    if not is_elf and not is_ar_deb and head.startswith(b"#!"):
        first_line = head.splitlines()[0].decode("utf-8", errors="replace").rstrip("\r")
        shebang, interpreter = _parse_shebang(first_line)

    warnings: List[str] = []

    # 1. Debian package (.deb)
    if suffix == ".deb" or (is_ar_deb and suffix == ".deb"):
        pkg, ver, arch, summary = _inspect_deb_metadata(resolved)
        if not is_ar_deb:
            warnings.append("File ends with .deb but lacks Debian archive header.")
        return DetectedItem(
            path=resolved,
            name=name,
            kind=ScriptKind.DEB,
            kind_label=KIND_LABELS[ScriptKind.DEB],
            badge=KIND_BADGES[ScriptKind.DEB],
            size_bytes=size_bytes,
            is_executable=is_executable,
            is_binary=True,
            is_elf=False,
            has_crlf=False,
            arch=arch,
            deb_package=pkg,
            deb_version=ver,
            deb_summary=summary,
            recommended_admin=True,
            warnings=warnings,
            preview_text=(
                f"Package: {pkg or 'unknown'}\n"
                f"Version: {ver or 'unknown'}\n"
                f"Architecture: {arch or 'unknown'}\n"
                f"Summary: {summary or 'N/A'}\n"
                f"Path: {resolved}"
            ),
        )

    # 2. AppImage
    if is_appimage or lower_name.endswith(".appimage"):
        if not is_executable:
            warnings.append("Not marked executable (+x will be applied before launch).")
        return DetectedItem(
            path=resolved,
            name=name,
            kind=ScriptKind.APPIMAGE,
            kind_label=KIND_LABELS[ScriptKind.APPIMAGE],
            badge=KIND_BADGES[ScriptKind.APPIMAGE],
            size_bytes=size_bytes,
            is_executable=is_executable,
            is_binary=True,
            is_elf=is_elf,
            has_crlf=False,
            arch=_detect_elf_arch(head) if is_elf else None,
            recommended_admin=False,
            warnings=warnings,
            preview_text=_extract_preview(head, True),
        )

    # 3. .run / .bin installers
    if suffix in RUN_EXTENSIONS:
        is_hybrid = any(marker in head for marker in MAKSELF_MARKERS) or (shebang is not None)
        if not is_elf and interpreter is None:
            # Self-extracting .run scripts commonly start with POSIX shell even without #!
            if is_hybrid or not has_nul:
                interpreter = "sh"
        if has_crlf:
            warnings.append("Windows CRLF line endings detected in script header.")
        if not is_executable:
            warnings.append("Not marked executable (+x will be applied or run via shell).")
        preview = _extract_preview(head, is_binary or is_hybrid)
        return DetectedItem(
            path=resolved,
            name=name,
            kind=ScriptKind.RUN,
            kind_label=KIND_LABELS[ScriptKind.RUN],
            badge=KIND_BADGES[ScriptKind.RUN],
            size_bytes=size_bytes,
            is_executable=is_executable,
            is_binary=is_binary or is_hybrid,
            is_elf=is_elf,
            has_crlf=has_crlf,
            shebang=shebang,
            interpreter=interpreter,
            arch=_detect_elf_arch(head) if is_elf else None,
            recommended_admin=True,
            warnings=warnings,
            preview_text=preview,
        )

    # 4. Shell scripts (.sh, .bash, .zsh, etc.)
    if suffix in SHELL_EXTENSIONS or (
        interpreter in {"sh", "bash", "dash", "zsh", "ksh", "fish"}
    ):
        resolved_interp = interpreter or INTERPRETER_BY_EXT.get(suffix, "bash")
        if has_crlf:
            warnings.append("Windows CRLF line endings detected; will normalize for execution.")
        if not is_executable:
            warnings.append("Not marked executable (will execute via interpreter).")
        preview = _extract_preview(head, False)
        return DetectedItem(
            path=resolved,
            name=name,
            kind=ScriptKind.SHELL,
            kind_label=KIND_LABELS[ScriptKind.SHELL],
            badge=KIND_BADGES[ScriptKind.SHELL],
            size_bytes=size_bytes,
            is_executable=is_executable,
            is_binary=False,
            is_elf=False,
            has_crlf=has_crlf,
            shebang=shebang,
            interpreter=resolved_interp,
            recommended_admin=_needs_admin_hint(preview),
            warnings=warnings,
            preview_text=preview,
        )

    # 5. Python scripts
    if suffix in PYTHON_EXTENSIONS or (interpreter in {"python", "python3"}):
        resolved_interp = interpreter or "python3"
        if has_crlf:
            warnings.append("Windows CRLF line endings detected.")
        preview = _extract_preview(head, False)
        return DetectedItem(
            path=resolved,
            name=name,
            kind=ScriptKind.PYTHON,
            kind_label=KIND_LABELS[ScriptKind.PYTHON],
            badge=KIND_BADGES[ScriptKind.PYTHON],
            size_bytes=size_bytes,
            is_executable=is_executable,
            is_binary=False,
            is_elf=False,
            has_crlf=has_crlf,
            shebang=shebang,
            interpreter=resolved_interp,
            recommended_admin=_needs_admin_hint(preview),
            warnings=warnings,
            preview_text=preview,
        )

    # 6. Other interpreted scripts (.pl, .rb, .js, etc. or extensionless with #!)
    if suffix in SCRIPT_EXTENSIONS or interpreter is not None:
        resolved_interp = interpreter or INTERPRETER_BY_EXT.get(suffix)
        if has_crlf:
            warnings.append("Windows CRLF line endings detected.")
        preview = _extract_preview(head, False)
        return DetectedItem(
            path=resolved,
            name=name,
            kind=ScriptKind.SCRIPT,
            kind_label=KIND_LABELS[ScriptKind.SCRIPT],
            badge=KIND_BADGES[ScriptKind.SCRIPT],
            size_bytes=size_bytes,
            is_executable=is_executable,
            is_binary=False,
            is_elf=False,
            has_crlf=has_crlf,
            shebang=shebang,
            interpreter=resolved_interp,
            recommended_admin=_needs_admin_hint(preview),
            warnings=warnings,
            preview_text=preview,
        )

    # 7. Native ELF binary (extensionless executable or binary tool)
    if is_elf:
        if not is_executable:
            warnings.append("Not marked executable (+x will be applied before launch).")
        return DetectedItem(
            path=resolved,
            name=name,
            kind=ScriptKind.ELF,
            kind_label=KIND_LABELS[ScriptKind.ELF],
            badge=KIND_BADGES[ScriptKind.ELF],
            size_bytes=size_bytes,
            is_executable=is_executable,
            is_binary=True,
            is_elf=True,
            has_crlf=False,
            arch=_detect_elf_arch(head),
            recommended_admin=False,
            warnings=warnings,
            preview_text=_extract_preview(head, True),
        )

    # 8. Unknown / unsupported
    return DetectedItem(
        path=resolved,
        name=name,
        kind=ScriptKind.UNKNOWN,
        kind_label=KIND_LABELS[ScriptKind.UNKNOWN],
        badge=KIND_BADGES[ScriptKind.UNKNOWN],
        size_bytes=size_bytes,
        is_executable=is_executable,
        is_binary=is_binary,
        is_elf=False,
        has_crlf=has_crlf,
        warnings=["Unsupported file type (expected .deb, .sh, .run, or executable script)."],
        preview_text=_extract_preview(head, is_binary),
    )


def collect_dropped_items(
    paths: Iterable[Path],
    *,
    max_folder_depth: int = 2,
) -> tuple[List[DetectedItem], List[str]]:
    """Inspect files and scan dropped directories for .deb, .sh, .run, and scripts."""
    detected: List[DetectedItem] = []
    skipped: List[str] = []
    seen_paths: set[str] = set()

    def _add_file(file_path: Path, ignore_unknown: bool) -> None:
        try:
            key = str(file_path.resolve())
        except OSError:
            key = str(file_path)
        if key in seen_paths:
            return
        try:
            item = inspect_file(file_path)
        except OSError as exc:
            skipped.append(f"{file_path.name}: {exc}")
            return
        if not item.is_supported:
            if not ignore_unknown:
                skipped.append(f"Unsupported file: {file_path.name}")
            return
        seen_paths.add(key)
        detected.append(item)

    for raw in paths:
        p = Path(raw).expanduser()
        if not p.exists():
            skipped.append(f"Missing path: {p}")
            continue
        if p.is_file():
            _add_file(p, ignore_unknown=False)
            continue
        if p.is_dir():
            base_depth = len(p.parts)
            found_in_dir = 0
            for root, dirs, files in os.walk(p):
                # Ignore hidden directories such as .git
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                current_depth = len(Path(root).parts) - base_depth
                if current_depth >= max_folder_depth:
                    dirs[:] = []
                for fname in sorted(files):
                    if fname.startswith("."):
                        continue
                    candidate = Path(root) / fname
                    before = len(detected)
                    _add_file(candidate, ignore_unknown=True)
                    if len(detected) > before:
                        found_in_dir += 1
            if found_in_dir == 0:
                skipped.append(f"No .deb, .sh, .run, or scripts found in folder: {p.name}")
            continue
        skipped.append(f"Not a regular file or folder: {p}")

    return detected, skipped
