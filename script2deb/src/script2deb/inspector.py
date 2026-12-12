"""Inspect .sh, .run, and other Linux scripts to infer safe .deb recommendations."""

from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

INTERPRETER_DEPS = {
    "bash": ["bash"],
    "sh": [],
    "dash": [],
    "zsh": ["zsh"],
    "fish": ["fish"],
    "ksh": ["ksh"],
    "python": ["python3"],
    "python3": ["python3"],
    "perl": ["perl"],
    "ruby": ["ruby"],
    "node": ["nodejs"],
    "nodejs": ["nodejs"],
    "pwsh": ["powershell"],
}

EXTERNAL_TOOL_DEPS = {
    "curl": "curl",
    "wget": "wget",
    "jq": "jq",
    "zenity": "zenity",
    "kdialog": "kdialog",
    "yad": "yad",
    "notify-send": "libnotify-bin",
    "ffmpeg": "ffmpeg",
    "sqlite3": "sqlite3",
    "xclip": "xclip",
    "wl-copy": "wl-clipboard",
    "pkexec": "pkexec",
}

ELF_ARCH_MAP = {
    (2, 62): "amd64",    # ELFCLASS64 + EM_X86_64
    (1, 3): "i386",      # ELFCLASS32 + EM_386
    (2, 183): "arm64",   # ELFCLASS64 + EM_AARCH64
    (1, 40): "armhf",    # ELFCLASS32 + EM_ARM
    (2, 243): "riscv64", # ELFCLASS64 + EM_RISCV
}

GUI_HINTS = (
    "gi.repository",
    "Gtk",
    "PyQt",
    "PySide",
    "tkinter",
    "zenity",
    "kdialog",
    "yad",
    "DISPLAY=",
)

MAKSELF_MARKERS = (
    b"makeself",
    b"Makeself",
    b"__ARCHIVE_BELOW__",
    b"__START_TAR__",
    b"SKIP=",
)


@dataclass
class ScriptAnalysis:
    """Inspection result and recommended .deb packaging settings for a script."""

    path: Path
    filename: str
    size_bytes: int
    is_executable: bool
    is_binary: bool
    is_elf: bool
    is_hybrid_installer: bool
    has_crlf: bool
    shebang: Optional[str]
    interpreter: Optional[str]
    detected_kind: str
    recommended_mode: str  # "package" or "installer"
    recommendation_reason: str
    recommended_pkg_name: str
    recommended_cmd_name: str
    recommended_app_name: str
    recommended_arch: str
    recommended_depends: List[str] = field(default_factory=list)
    suggested_depends: List[str] = field(default_factory=list)
    recommended_terminal: bool = True
    recommended_run_in_dir: bool = False
    preview_text: str = ""
    warnings: List[str] = field(default_factory=list)


def sanitize_package_name(raw_name: str) -> str:
    """Convert an arbitrary filename stem into a valid Debian package name."""
    stem = raw_name.lower()
    for ext in (".sh", ".run", ".bash", ".zsh", ".py", ".pl", ".rb", ".js", ".bin"):
        if stem.endswith(ext) and len(stem) > len(ext):
            stem = stem[: -len(ext)]
            break
    cleaned = re.sub(r"[^a-z0-9+.-]+", "-", stem).strip(".-+")
    if not cleaned or not cleaned[0].isalnum():
        cleaned = f"script-{cleaned}" if cleaned else "custom-script"
    if len(cleaned) < 2:
        cleaned = f"{cleaned}-app"
    return cleaned[:64]


def sanitize_command_name(raw_name: str) -> str:
    """Convert an arbitrary filename into a safe /usr/bin command name."""
    stem = raw_name
    for ext in (".sh", ".run", ".bash", ".zsh", ".py", ".pl", ".rb", ".js"):
        if stem.lower().endswith(ext) and len(stem) > len(ext):
            stem = stem[: -len(ext)]
            break
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", stem).strip(".-")
    if not cleaned:
        return "custom-script"
    return cleaned.lower()[:64]


def humanize_app_name(pkg_name: str) -> str:
    """Build a readable application title from a package name."""
    parts = [p for p in re.split(r"[-_.]+", pkg_name) if p]
    if not parts:
        return "Custom Script"
    return " ".join(part.capitalize() for part in parts)


def _detect_host_arch() -> str:
    if shutil.which("dpkg"):
        try:
            res = subprocess.run(
                ["dpkg", "--print-architecture"],
                capture_output=True,
                text=True,
                check=True,
                timeout=3,
            )
            arch = res.stdout.strip()
            if arch:
                return arch
        except (subprocess.SubprocessError, OSError):
            pass
    return "amd64"


def detect_elf_arch(raw_head: bytes) -> str:
    """Detect Debian architecture from the 20-byte ELF header, falling back to host arch."""
    if len(raw_head) >= 20 and raw_head.startswith(b"\x7fELF"):
        ei_class = raw_head[4]
        ei_data = raw_head[5]
        endian = "<" if ei_data == 1 else (">" if ei_data == 2 else None)
        if endian is not None:
            (e_machine,) = struct.unpack(f"{endian}H", raw_head[18:20])
            arch = ELF_ARCH_MAP.get((ei_class, e_machine))
            if arch:
                return arch
    return _detect_host_arch()


def detect_suggested_depends(script_text: str, existing_depends: Optional[List[str]] = None) -> List[str]:
    """Scan non-comment lines of a text script for common external CLI/GUI tools."""
    if not script_text:
        return []
    existing = set(existing_depends or [])
    non_comment_lines = [
        line for line in script_text.splitlines() if not line.lstrip().startswith("#")
    ]
    searchable = "\n".join(non_comment_lines)
    suggestions: List[str] = []
    for tool, pkg in EXTERNAL_TOOL_DEPS.items():
        if pkg in existing or pkg in suggestions:
            continue
        pattern = rf"(?<![A-Za-z0-9_./-]){re.escape(tool)}(?![A-Za-z0-9_.-])"
        if re.search(pattern, searchable):
            suggestions.append(pkg)
    return suggestions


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
    return first_line.strip(), exe.lower()


def _extract_preview(raw_head: bytes, is_elf: bool, is_hybrid: bool) -> str:
    if is_elf:
        return "[Compiled ELF binary executable — text preview unavailable]"
    text = raw_head.decode("utf-8", errors="replace")
    lines: List[str] = []
    for idx, line in enumerate(text.splitlines()):
        if idx >= 60:
            lines.append("... (preview truncated after 60 lines) ...")
            break
        if is_hybrid and any(m.decode("ascii", errors="ignore") in line for m in MAKSELF_MARKERS[2:]):
            lines.append(line)
            lines.append("... (binary archive payload follows) ...")
            break
        if "\x00" in line:
            lines.append("... (binary payload follows) ...")
            break
        lines.append(line)
    return "\n".join(lines)


def inspect_script(file_path: str | Path) -> ScriptAnalysis:
    """Inspect a Linux script or .run file and produce recommended settings."""
    path = Path(file_path).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    if not path.is_file():
        raise ValueError(f"Not a regular file: {path}")

    size_bytes = path.stat().st_size
    is_executable = os.access(path, os.X_OK)
    with path.open("rb") as fh:
        raw_head = fh.read(65536)

    is_elf = raw_head.startswith(b"\x7fELF")
    is_hybrid = (not is_elf) and (
        any(marker in raw_head for marker in MAKSELF_MARKERS)
        or (b"\x00" in raw_head and raw_head.lstrip().startswith(b"#!"))
    )
    is_binary = is_elf or (b"\x00" in raw_head[:4096] and not raw_head.lstrip().startswith(b"#!"))

    first_line = ""
    has_crlf = False
    if not is_binary:
        first_nl = raw_head.find(b"\n")
        head_line_bytes = raw_head if first_nl == -1 else raw_head[:first_nl]
        has_crlf = b"\r\n" in raw_head[:8192]
        first_line = head_line_bytes.decode("utf-8", errors="replace").rstrip("\r")

    shebang, interpreter = _parse_shebang(first_line) if not is_binary else (None, None)
    ext = path.suffix.lower()

    if is_elf:
        detected_kind = "Compiled ELF Executable"
    elif is_hybrid:
        detected_kind = "Self-Extracting .run Installer (hybrid script + archive)"
    elif is_binary:
        detected_kind = "Binary Executable"
    elif interpreter == "bash":
        detected_kind = "Bash Shell Script"
    elif interpreter in ("sh", "dash"):
        detected_kind = "POSIX Shell Script"
    elif interpreter in ("python", "python3"):
        detected_kind = "Python Script"
    elif interpreter:
        detected_kind = f"{interpreter} Script"
    elif ext == ".py":
        detected_kind = "Python Script (missing shebang)"
        interpreter = "python3"
    elif ext in (".sh", ".bash", ".run"):
        detected_kind = "Shell Script (missing shebang)"
        interpreter = "bash"
    else:
        detected_kind = "Text Script (missing shebang)"

    warnings: List[str] = []
    if not is_executable:
        warnings.append("File is not executable (+x); Script2Deb will set 0755 permissions automatically.")
    if has_crlf and not is_hybrid and not is_binary:
        warnings.append("Windows CRLF (\\r\\n) line endings detected; automatic LF conversion is recommended.")
    if not is_binary and not shebang:
        warnings.append("No #! shebang found; Script2Deb recommends wrapping or executing via bash.")
    if is_hybrid:
        warnings.append(
            "Self-extracting .run archive detected: keep original bytes unmodified (do not convert line endings)."
        )

    depends = list(INTERPRETER_DEPS.get(interpreter or "", []))
    arch = detect_elf_arch(raw_head) if is_elf else "all"

    # Decide recommended mode
    lower_name = path.name.lower()
    looks_like_installer = ext == ".run" or is_hybrid or any(
        token in lower_name for token in ("installer", "setup", "uninstall")
    )
    if looks_like_installer:
        recommended_mode = "installer"
        recommendation_reason = (
            "Looks like an installer or .run bundle. Inspect the preview first; "
            "run it once in the Guided Runner if it installs its own files, or package it "
            "as a .deb if you want a tracked command/launcher."
        )
    else:
        recommended_mode = "package"
        recommendation_reason = (
            "Recommended: Package as a native .deb so the script gets proper permissions, "
            "a /usr/bin command, an optional Applications menu launcher, and clean apt/dpkg removal."
        )

    head_text = "" if is_binary else raw_head[:16384].decode("utf-8", errors="replace")
    looks_gui = any(hint in head_text for hint in GUI_HINTS)
    suggested_depends = (
        [] if (is_binary or is_hybrid) else detect_suggested_depends(head_text, depends)
    )

    pkg_name = sanitize_package_name(path.name)
    cmd_name = sanitize_command_name(path.name)
    app_name = humanize_app_name(pkg_name)

    return ScriptAnalysis(
        path=path,
        filename=path.name,
        size_bytes=size_bytes,
        is_executable=is_executable,
        is_binary=is_binary,
        is_elf=is_elf,
        is_hybrid_installer=is_hybrid,
        has_crlf=has_crlf,
        shebang=shebang,
        interpreter=interpreter,
        detected_kind=detected_kind,
        recommended_mode=recommended_mode,
        recommendation_reason=recommendation_reason,
        recommended_pkg_name=pkg_name,
        recommended_cmd_name=cmd_name,
        recommended_app_name=app_name,
        recommended_arch=arch,
        recommended_depends=depends,
        suggested_depends=suggested_depends,
        recommended_terminal=not looks_gui,
        recommended_run_in_dir=is_hybrid or ext == ".run",
        preview_text=_extract_preview(raw_head, is_elf=is_elf, is_hybrid=is_hybrid),
        warnings=warnings,
    )
