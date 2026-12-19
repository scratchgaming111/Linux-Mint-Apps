"""Build native .deb packages from .sh, .run, and other Linux scripts."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Sequence

from . import __version__
from .config import DEFAULT_CATEGORY, DEFAULT_MAINTAINER, UserConfig, load_config
from .inspector import ScriptAnalysis, inspect_script

MANIFEST_DIR = Path("/usr/share/script2deb/manifests")

DEFAULT_BUNDLE_EXCLUDES = (
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    "build",
    "dist",
    "*.deb",
)
BUNDLE_MAX_FILES = 200
BUNDLE_MAX_BYTES = 50 * 1024 * 1024

RESERVED_COMMANDS = {
    "apt",
    "apt-get",
    "bash",
    "cat",
    "chmod",
    "chown",
    "cp",
    "dash",
    "dpkg",
    "dpkg-deb",
    "env",
    "grep",
    "init",
    "kill",
    "ln",
    "login",
    "ls",
    "mkdir",
    "mount",
    "mv",
    "pkexec",
    "python",
    "python3",
    "rm",
    "rmdir",
    "script2deb",
    "sh",
    "su",
    "sudo",
    "systemctl",
}

PKG_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]+\Z")
VERSION_RE = re.compile(r"^[0-9][A-Za-z0-9.+:~-]*\Z")
CMD_NAME_RE = re.compile(r"^[a-zA-Z0-9._-]+\Z")


@dataclass
class BuildConfig:
    """Configuration for building a .deb package from a script."""

    source_path: Path
    package_name: str
    command_name: str
    version: str = "1.0.0"
    architecture: str = "all"
    maintainer: str = DEFAULT_MAINTAINER
    description: str = ""
    depends: List[str] = field(default_factory=list)
    fix_crlf: bool = True
    wrap_missing_shebang: bool = True
    run_in_script_dir: bool = False
    bundle_parent_dir: bool = False
    create_desktop_entry: bool = True
    app_name: str = ""
    desktop_category: str = DEFAULT_CATEGORY
    run_in_terminal: bool = True
    icon_path: Optional[Path] = None
    autostart: bool = False
    install_systemd_user: bool = False


@dataclass
class BuildResult:
    """Result of a .deb build operation."""

    deb_path: Path
    package_name: str
    command_name: str
    version: str
    installed_size_kib: int


@dataclass
class BundleEntry:
    """Single file staged into /opt/script2deb/<package>/."""

    src: Path
    rel_path: str
    size_bytes: int
    is_main_script: bool = False
    is_symlink: bool = False


@dataclass
class BundlePreview:
    """Summary of files to stage and safety warnings for sibling bundling."""

    source_path: Path
    entries: List[BundleEntry]
    total_files: int
    total_bytes: int
    unsafe_dir_warning: Optional[str] = None
    large_bundle_warning: Optional[str] = None

    @property
    def warnings(self) -> List[str]:
        """Return all non-empty bundling warnings."""
        return [w for w in (self.unsafe_dir_warning, self.large_bundle_warning) if w]


def sanitize_single_line(value: str) -> str:
    """Strip newlines and ASCII control characters from single-line metadata."""
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", value)
    return re.sub(r"\s+", " ", cleaned).strip()


def detect_png_dimensions(icon_path: Path) -> Optional[tuple[int, int]]:
    """Read width and height from a PNG file's IHDR header (bytes 16-24)."""
    try:
        with icon_path.open("rb") as fh:
            header = fh.read(24)
    except OSError:
        return None
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", header[16:24])
    if width <= 0 or height <= 0:
        return None
    return width, height


def _matches_exclude(name: str, patterns: Sequence[str]) -> bool:
    return any(fnmatch.fnmatch(name, pat) for pat in patterns)


def _unsafe_dir_label(directory: Path) -> Optional[str]:
    resolved = directory.resolve()
    home = Path.home().resolve()
    unsafe = {
        home: "~",
        (home / "Downloads").resolve(): "~/Downloads",
        (home / "Desktop").resolve(): "~/Desktop",
    }
    return unsafe.get(resolved)


def preview_bundled_files(
    source_path: str | Path,
    bundle_parent_dir: bool,
    exclude_patterns: Optional[Sequence[str]] = None,
) -> BundlePreview:
    """Return the exact list of files that will be staged into /opt/script2deb/<pkg>/."""
    src = Path(source_path).expanduser().resolve()
    if not src.is_file():
        raise ValueError(f"Source file does not exist: {src}")

    patterns = list(DEFAULT_BUNDLE_EXCLUDES)
    if exclude_patterns:
        patterns.extend(exclude_patterns)

    main_size = src.stat().st_size if not src.is_symlink() else 0
    entries: List[BundleEntry] = [
        BundleEntry(
            src=src,
            rel_path=src.name,
            size_bytes=main_size,
            is_main_script=True,
            is_symlink=False,
        )
    ]

    unsafe_warning: Optional[str] = None
    large_warning: Optional[str] = None

    if bundle_parent_dir:
        src_parent = src.parent
        unsafe_label = _unsafe_dir_label(src_parent)
        if unsafe_label is not None:
            unsafe_warning = (
                f"Bundling '{unsafe_label}' may include unrelated personal files from that folder."
            )

        for root, dirnames, filenames in os.walk(src_parent, topdown=True, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if not _matches_exclude(d, patterns))
            root_path = Path(root)
            for fname in sorted(filenames):
                if _matches_exclude(fname, patterns):
                    continue
                item = root_path / fname
                try:
                    if item.resolve() == src:
                        continue
                except OSError:
                    pass
                rel = item.relative_to(src_parent).as_posix()
                if rel == src.name:
                    continue
                is_link = item.is_symlink()
                size = 0 if is_link else item.stat().st_size
                entries.append(
                    BundleEntry(
                        src=item,
                        rel_path=rel,
                        size_bytes=size,
                        is_main_script=False,
                        is_symlink=is_link,
                    )
                )

    total_files = len(entries)
    total_bytes = sum(e.size_bytes for e in entries)
    if bundle_parent_dir and (total_files > BUNDLE_MAX_FILES or total_bytes > BUNDLE_MAX_BYTES):
        size_mib = total_bytes / (1024 * 1024)
        large_warning = (
            f"Bundle contains {total_files} files ({size_mib:.1f} MiB), exceeding recommended "
            f"limits ({BUNDLE_MAX_FILES} files / {BUNDLE_MAX_BYTES // (1024 * 1024)} MiB)."
        )

    return BundlePreview(
        source_path=src,
        entries=entries,
        total_files=total_files,
        total_bytes=total_bytes,
        unsafe_dir_warning=unsafe_warning,
        large_bundle_warning=large_warning,
    )


def validate_build_config(cfg: BuildConfig) -> None:
    """Validate package metadata before staging files."""
    if not cfg.source_path.is_file():
        raise ValueError(f"Source file does not exist: {cfg.source_path}")
    if not PKG_NAME_RE.match(cfg.package_name):
        raise ValueError(
            "Package name must be at least 2 characters, start with a-z or 0-9, "
            "and contain only lowercase letters, digits, +, ., or -."
        )
    if cfg.package_name == "script2deb":
        raise ValueError("Package name 'script2deb' is reserved for Script2Deb itself.")
    if not VERSION_RE.match(cfg.version):
        raise ValueError("Version must start with a digit and contain only valid Debian version characters.")
    if not CMD_NAME_RE.match(cfg.command_name):
        raise ValueError("Command name may only contain letters, digits, '.', '_', and '-'.")
    if cfg.command_name in RESERVED_COMMANDS:
        raise ValueError(f"Command name '{cfg.command_name}' is reserved to protect system tools.")
    if cfg.icon_path is not None and not cfg.icon_path.is_file():
        raise ValueError(f"Icon file does not exist: {cfg.icon_path}")


def default_build_config(
    analysis: ScriptAnalysis,
    user_config: Optional[UserConfig] = None,
) -> BuildConfig:
    """Create a recommended BuildConfig from a ScriptAnalysis and user preferences."""
    prefs = user_config or load_config()
    desc = f"Packaged {analysis.detected_kind}: {analysis.filename}"
    return BuildConfig(
        source_path=analysis.path,
        package_name=analysis.recommended_pkg_name,
        command_name=analysis.recommended_cmd_name,
        version="1.0.0",
        architecture=analysis.recommended_arch,
        maintainer=prefs.maintainer,
        description=desc,
        depends=list(analysis.recommended_depends),
        fix_crlf=analysis.has_crlf and not analysis.is_hybrid_installer and not analysis.is_binary,
        wrap_missing_shebang=not analysis.is_binary and analysis.shebang is None,
        run_in_script_dir=analysis.recommended_run_in_dir,
        bundle_parent_dir=False,
        create_desktop_entry=True,
        app_name=analysis.recommended_app_name,
        desktop_category=prefs.default_category or DEFAULT_CATEGORY,
        run_in_terminal=analysis.recommended_terminal,
        icon_path=None,
        autostart=False,
        install_systemd_user=False,
    )


def _normalize_crlf_file(src: Path, dst: Path) -> None:
    raw = src.read_bytes()
    dst.write_bytes(raw.replace(b"\r\n", b"\n"))


def _calc_dir_kib(root: Path) -> int:
    total = 0
    for item in root.rglob("*"):
        if item.is_file() and not item.is_symlink():
            total += item.stat().st_size
    return max(1, (total + 1023) // 1024)


def _render_desktop_entry(
    app_name: str,
    comment: str,
    exec_cmd: str,
    icon_name: str,
    terminal: bool,
    category: str,
) -> str:
    term_val = "true" if terminal else "false"
    clean_cat = sanitize_single_line(category).strip(";") or "Utility"
    clean_name = sanitize_single_line(app_name)
    clean_comment = sanitize_single_line(comment)
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={clean_name}\n"
        f"Comment={clean_comment}\n"
        f"Exec={exec_cmd}\n"
        f"Icon={icon_name}\n"
        f"Terminal={term_val}\n"
        f"Categories={clean_cat};\n"
        "StartupNotify=true\n"
    )


def _render_systemd_user_unit(description: str, command_name: str) -> str:
    clean_desc = sanitize_single_line(description) or command_name
    return (
        "[Unit]\n"
        f"Description={clean_desc}\n"
        "After=default.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"ExecStart=/usr/bin/{command_name}\n"
        "Restart=on-failure\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def _render_maintainer_hook(has_desktop: bool, has_icon: bool) -> str:
    lines = ["#!/bin/sh", "set -e"]
    if has_desktop:
        lines.extend(
            [
                "if command -v update-desktop-database >/dev/null 2>&1; then",
                "    update-desktop-database -q /usr/share/applications || true",
                "fi",
            ]
        )
    if has_icon:
        lines.extend(
            [
                "if command -v gtk-update-icon-cache >/dev/null 2>&1; then",
                "    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true",
                "fi",
            ]
        )
    return "\n".join(lines) + "\n"


def _stage_payload(
    entries: Sequence[BundleEntry],
    opt_dir: Path,
    normalize_main_crlf: bool,
) -> None:
    for entry in entries:
        dest = opt_dir / entry.rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        if entry.is_main_script:
            if normalize_main_crlf:
                _normalize_crlf_file(entry.src, dest)
            else:
                shutil.copy2(entry.src, dest)
            os.chmod(dest, 0o755)
        elif entry.is_symlink:
            os.symlink(os.readlink(entry.src), dest)
        else:
            shutil.copy2(entry.src, dest)


def _stage_icon(icon_path: Path, stage: Path, package_name: str) -> str:
    ext = icon_path.suffix.lower()
    if ext == ".svg":
        size_dir = "scalable"
    else:
        dims = detect_png_dimensions(icon_path)
        size_dir = f"{dims[0]}x{dims[1]}" if dims else "256x256"
    icon_dir = stage / "usr" / "share" / "icons" / "hicolor" / size_dir / "apps"
    icon_dir.mkdir(parents=True, exist_ok=True)
    icon_dest = icon_dir / f"{package_name}{ext}"
    shutil.copy2(icon_path, icon_dest)
    os.chmod(icon_dest, 0o644)
    return package_name


def build_deb(cfg: BuildConfig, output_dir: str | Path) -> BuildResult:
    """Stage package contents and invoke dpkg-deb to build a .deb file."""
    validate_build_config(cfg)
    if not shutil.which("dpkg-deb"):
        raise RuntimeError("dpkg-deb was not found on this system.")

    analysis = inspect_script(cfg.source_path)
    bundle_preview = preview_bundled_files(cfg.source_path, cfg.bundle_parent_dir)
    out_dir = Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    clean_version = sanitize_single_line(cfg.version)
    clean_maintainer = sanitize_single_line(cfg.maintainer) or DEFAULT_MAINTAINER
    clean_category = sanitize_single_line(cfg.desktop_category).strip(";") or DEFAULT_CATEGORY
    app_title = sanitize_single_line(cfg.app_name) or analysis.recommended_app_name
    comment = sanitize_single_line(cfg.description) or f"Run {cfg.command_name}"
    clean_deps = [sanitize_single_line(d) for d in cfg.depends if sanitize_single_line(d)]

    deb_path = out_dir / f"{cfg.package_name}_{clean_version}_{cfg.architecture}.deb"

    with tempfile.TemporaryDirectory(prefix="script2deb-build-") as tmp:
        stage = Path(tmp) / "pkg"
        debian_dir = stage / "DEBIAN"
        opt_dir = stage / "opt" / "script2deb" / cfg.package_name
        bin_dir = stage / "usr" / "bin"
        manifest_dir = stage / "usr" / "share" / "script2deb" / "manifests"

        for d in (debian_dir, opt_dir, bin_dir, manifest_dir):
            d.mkdir(parents=True, exist_ok=True)

        # Stage payload using safe bundle enumeration
        _stage_payload(
            bundle_preview.entries,
            opt_dir,
            normalize_main_crlf=cfg.fix_crlf and not analysis.is_binary and not analysis.is_hybrid_installer,
        )

        # Build /usr/bin/<command_name> wrapper
        installed_script_ref = f"/opt/script2deb/{cfg.package_name}/{cfg.source_path.name}"
        quoted_dir = shlex.quote(f"/opt/script2deb/{cfg.package_name}")
        quoted_script = shlex.quote(installed_script_ref)

        wrapper_lines = ["#!/bin/sh", "set -e"]
        if cfg.run_in_script_dir:
            wrapper_lines.append(f"cd {quoted_dir}")
        if cfg.wrap_missing_shebang and not analysis.is_binary and not analysis.shebang:
            interp = analysis.interpreter or "bash"
            interp_cmd = "python3" if interp in ("python", "python3") else interp
            wrapper_lines.append(f'exec /usr/bin/env {interp_cmd} {quoted_script} "$@"')
        else:
            wrapper_lines.append(f'exec {quoted_script} "$@"')

        wrapper_path = bin_dir / cfg.command_name
        wrapper_path.write_text("\n".join(wrapper_lines) + "\n", encoding="utf-8")
        os.chmod(wrapper_path, 0o755)

        # Optional custom icon
        icon_name = "utilities-terminal" if cfg.run_in_terminal else "application-x-executable"
        has_icon = cfg.icon_path is not None
        if cfg.icon_path is not None:
            icon_name = _stage_icon(cfg.icon_path, stage, cfg.package_name)

        # Optional .desktop entry and autostart
        exec_line = f"/usr/bin/{cfg.command_name}"
        desktop_content = _render_desktop_entry(
            app_name=app_title,
            comment=comment,
            exec_cmd=exec_line,
            icon_name=icon_name,
            terminal=cfg.run_in_terminal,
            category=clean_category,
        )

        if cfg.create_desktop_entry:
            apps_dir = stage / "usr" / "share" / "applications"
            apps_dir.mkdir(parents=True, exist_ok=True)
            desktop_file = apps_dir / f"{cfg.package_name}.desktop"
            desktop_file.write_text(desktop_content, encoding="utf-8")
            os.chmod(desktop_file, 0o644)

        if cfg.autostart:
            auto_dir = stage / "etc" / "xdg" / "autostart"
            auto_dir.mkdir(parents=True, exist_ok=True)
            auto_file = auto_dir / f"{cfg.package_name}.desktop"
            auto_file.write_text(desktop_content, encoding="utf-8")
            os.chmod(auto_file, 0o644)

        if cfg.install_systemd_user:
            systemd_dir = stage / "usr" / "lib" / "systemd" / "user"
            systemd_dir.mkdir(parents=True, exist_ok=True)
            unit_file = systemd_dir / f"{cfg.package_name}.service"
            unit_file.write_text(
                _render_systemd_user_unit(app_title, cfg.command_name),
                encoding="utf-8",
            )
            os.chmod(unit_file, 0o644)

        # Write full Script2Deb manifest inside the package (1.0.0 compatible keys preserved)
        manifest_data = {
            "builder_version": __version__,
            "package_name": cfg.package_name,
            "version": clean_version,
            "command_name": cfg.command_name,
            "architecture": cfg.architecture,
            "maintainer": clean_maintainer,
            "description": comment,
            "depends": clean_deps,
            "fix_crlf": cfg.fix_crlf,
            "wrap_missing_shebang": cfg.wrap_missing_shebang,
            "run_in_script_dir": cfg.run_in_script_dir,
            "bundle_parent_dir": cfg.bundle_parent_dir,
            "app_name": app_title,
            "desktop_category": clean_category,
            "source_filename": cfg.source_path.name,
            "source_path": str(cfg.source_path),
            "detected_kind": analysis.detected_kind,
            "desktop_entry": cfg.create_desktop_entry,
            "run_in_terminal": cfg.run_in_terminal,
            "icon_path": str(cfg.icon_path) if cfg.icon_path is not None else None,
            "autostart": cfg.autostart,
            "install_systemd_user": cfg.install_systemd_user,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        manifest_file = manifest_dir / f"{cfg.package_name}.json"
        manifest_file.write_text(json.dumps(manifest_data, indent=2) + "\n", encoding="utf-8")
        os.chmod(manifest_file, 0o644)

        # Compute Installed-Size before writing DEBIAN/control
        installed_kib = _calc_dir_kib(stage)
        summary_line = comment[:120] if comment else f"Script2Deb package for {cfg.source_path.name}"

        control_lines = [
            f"Package: {cfg.package_name}",
            f"Version: {clean_version}",
            "Section: utils",
            "Priority: optional",
            f"Architecture: {cfg.architecture}",
            f"Installed-Size: {installed_kib}",
            f"Maintainer: {clean_maintainer}",
        ]
        if clean_deps:
            control_lines.append(f"Depends: {', '.join(clean_deps)}")
        control_lines.append(f"Description: {summary_line}")
        control_lines.append(
            f" Packaged from {cfg.source_path.name} ({analysis.detected_kind}) using Script2Deb."
        )

        control_file = debian_dir / "control"
        control_file.write_text("\n".join(control_lines) + "\n", encoding="utf-8")
        os.chmod(control_file, 0o644)

        if cfg.create_desktop_entry or has_icon:
            hook_content = _render_maintainer_hook(
                has_desktop=cfg.create_desktop_entry,
                has_icon=has_icon,
            )
            for hook_name in ("postinst", "postrm"):
                hook_path = debian_dir / hook_name
                hook_path.write_text(hook_content, encoding="utf-8")
                os.chmod(hook_path, 0o755)

        for d in stage.rglob("*"):
            if d.is_dir():
                os.chmod(d, 0o755)
        os.chmod(stage, 0o755)

        proc = subprocess.run(
            ["dpkg-deb", "--build", "--root-owner-group", str(stage), str(deb_path)],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "dpkg-deb failed")

    return BuildResult(
        deb_path=deb_path,
        package_name=cfg.package_name,
        command_name=cfg.command_name,
        version=clean_version,
        installed_size_kib=installed_kib,
    )
