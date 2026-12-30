"""Recursive .deb scanner, metadata inspector, and recommendation engine."""

from __future__ import annotations

import os
import platform
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from .config import AppConfig

try:
    import apt_pkg as _apt_pkg

    _apt_pkg.init()
except ImportError:  # pragma: no cover - fallback tested via mock
    _apt_pkg = None

RELATION_UPDATE = "update_available"
RELATION_NOT_INSTALLED = "not_installed"
RELATION_UP_TO_DATE = "up_to_date"
RELATION_OLDER = "older_than_installed"
RELATION_INCOMPATIBLE_ARCH = "incompatible_arch"

_RELATION_SORT_ORDER = {
    RELATION_UPDATE: 0,
    RELATION_NOT_INSTALLED: 1,
    RELATION_UP_TO_DATE: 2,
    RELATION_OLDER: 3,
    RELATION_INCOMPATIBLE_ARCH: 4,
}

_SKIP_DIR_NAMES = frozenset({"node_modules", "target", ".venv", "venv", "__pycache__"})

_VERSION_OP_MAP = {
    "lt": lambda cmp_val: cmp_val < 0,
    "<<": lambda cmp_val: cmp_val < 0,
    "le": lambda cmp_val: cmp_val <= 0,
    "<=": lambda cmp_val: cmp_val <= 0,
    "eq": lambda cmp_val: cmp_val == 0,
    "=": lambda cmp_val: cmp_val == 0,
    "ne": lambda cmp_val: cmp_val != 0,
    "!=": lambda cmp_val: cmp_val != 0,
    "ge": lambda cmp_val: cmp_val >= 0,
    ">=": lambda cmp_val: cmp_val >= 0,
    "gt": lambda cmp_val: cmp_val > 0,
    ">>": lambda cmp_val: cmp_val > 0,
}

_MACHINE_TO_DEB_ARCH = {
    "x86_64": "amd64",
    "amd64": "amd64",
    "aarch64": "arm64",
    "arm64": "arm64",
    "armv7l": "armhf",
    "i686": "i386",
    "i386": "i386",
}


@dataclass
class DebPackageInfo:
    """Metadata and install recommendation status for a discovered .deb file."""

    path: Path
    package: str
    version: str
    architecture: str = "all"
    section: str = ""
    maintainer: str = ""
    depends: str = ""
    summary: str = ""
    installed_size_kb: int = 0
    file_size_bytes: int = 0
    mtime: float = 0.0
    installed_version: Optional[str] = None
    installed_state: str = ""
    relation: str = RELATION_NOT_INSTALLED
    recommended: bool = True
    recommendation_reason: str = "Not yet installed"
    older_paths: List[Path] = field(default_factory=list)
    duplicate_paths: List[Path] = field(default_factory=list)
    is_older_variant: bool = False

    def status_label(self) -> str:
        """Human-readable status label for UI and CLI tables."""
        if self.is_older_variant:
            return "Older Build"
        if self.relation == RELATION_INCOMPATIBLE_ARCH:
            return f"Incompatible Arch ({self.architecture})"
        if self.relation == RELATION_UPDATE:
            return f"Update ({self.installed_version} -> {self.version})"
        if self.relation == RELATION_NOT_INSTALLED:
            return "Not Installed"
        if self.relation == RELATION_UP_TO_DATE:
            return "Installed (Current)"
        return f"Older than Installed ({self.installed_version})"

    def action_hint(self) -> str:
        """Recommended action summary."""
        if self.is_older_variant:
            return "Skip (newer .deb available)"
        if self.relation == RELATION_INCOMPATIBLE_ARCH:
            return "Skip (incompatible architecture)"
        if self.relation == RELATION_UPDATE:
            return "Recommended: Update"
        if self.relation == RELATION_NOT_INSTALLED:
            return "Recommended: Install"
        if self.relation == RELATION_UP_TO_DATE:
            return "Up to date"
        return "Skip (installed is newer)"


@dataclass
class ScanResult:
    """Result of scanning configured folders and tracked .deb files."""

    packages: List[DebPackageInfo] = field(default_factory=list)
    total_deb_files: int = 0
    updates_count: int = 0
    new_count: int = 0
    up_to_date_count: int = 0
    older_count: int = 0
    incompatible_count: int = 0
    errors: List[str] = field(default_factory=list)

    @property
    def recommended_packages(self) -> List[DebPackageInfo]:
        """Return packages recommended for installation or update."""
        return [p for p in self.packages if p.recommended and not p.is_older_variant]


def compare_versions(ver_a: str, op: str, ver_b: str) -> bool:
    """Compare two Debian package versions using `apt_pkg` or `dpkg` fallback."""
    op_fn = _VERSION_OP_MAP.get(op)
    if _apt_pkg is not None and op_fn is not None:
        try:
            return op_fn(_apt_pkg.version_compare(ver_a, ver_b))
        except (ValueError, RuntimeError):
            pass
    try:
        proc = subprocess.run(
            ["dpkg", "--compare-versions", ver_a, op, ver_b],
            capture_output=True,
            check=False,
        )
        return proc.returncode == 0
    except OSError:
        return False


def query_supported_architectures() -> Tuple[str, Set[str]]:
    """Return (host_arch, supported_architectures_including_all_and_foreign)."""
    host_arch = ""
    try:
        proc = subprocess.run(
            ["dpkg", "--print-architecture"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            host_arch = proc.stdout.strip()
    except OSError:
        pass

    if not host_arch:
        host_arch = _MACHINE_TO_DEB_ARCH.get(platform.machine().lower(), "")

    supported: Set[str] = {"all"}
    if host_arch:
        supported.add(host_arch)

    try:
        f_proc = subprocess.run(
            ["dpkg", "--print-foreign-architectures"],
            capture_output=True,
            text=True,
            check=False,
        )
        if f_proc.returncode == 0:
            for line in f_proc.stdout.splitlines():
                arch = line.strip()
                if arch:
                    supported.add(arch)
    except OSError:
        pass

    return host_arch, supported


def query_installed_packages(host_arch: Optional[str] = None) -> Dict[str, Tuple[str, str]]:
    """Return mapping of installed package keys to (installed_version, status_abbrev).

    Stores `pkg:arch` keys for multi-arch accuracy, plus bare `pkg` for host/all arch.
    """
    installed: Dict[str, Tuple[str, str]] = {}
    if host_arch is None:
        host_arch, _ = query_supported_architectures()
    try:
        proc = subprocess.run(
            ["dpkg-query", "-W", "-f=${Package}\t${Architecture}\t${Version}\t${db:Status-Abbrev}\n"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return installed

    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        pkg, arch, ver, state = (
            parts[0].strip(),
            parts[1].strip(),
            parts[2].strip(),
            parts[3].strip(),
        )
        if not pkg or not ver:
            continue
        # "ii" indicates fully installed; ignore config-only ("rc") or uninstalled ("un")
        if state.startswith("ii") or state.startswith("hi"):
            if arch:
                installed[f"{pkg}:{arch}"] = (ver, state)
            if not host_arch or arch in ("", "all", host_arch):
                installed[pkg] = (ver, state)
    return installed


def inspect_deb_file(deb_path: Path) -> Optional[DebPackageInfo]:
    """Read package metadata from a .deb archive using `dpkg-deb`."""
    if not deb_path.is_file():
        return None
    fmt = (
        "${Package}\t${Version}\t${Architecture}\t${Section}\t"
        "${Maintainer}\t${Depends}\t${Installed-Size}\t${binary:Summary}"
    )
    try:
        proc = subprocess.run(
            ["dpkg-deb", "-W", f"--showformat={fmt}", str(deb_path)],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None

    if proc.returncode != 0 or not proc.stdout.strip():
        return None

    parts = proc.stdout.rstrip("\r\n").split("\t")
    while len(parts) < 8:
        parts.append("")

    pkg = parts[0].strip()
    ver = parts[1].strip()
    if not pkg or not ver:
        return None

    try:
        inst_kb = int(parts[6].strip()) if parts[6].strip() else 0
    except ValueError:
        inst_kb = 0

    try:
        st = deb_path.stat()
        fsize = st.st_size
        mtime = st.st_mtime
    except OSError:
        fsize = 0
        mtime = 0.0

    return DebPackageInfo(
        path=deb_path,
        package=pkg,
        version=ver,
        architecture=parts[2].strip() or "all",
        section=parts[3].strip(),
        maintainer=parts[4].strip(),
        depends=parts[5].strip(),
        summary=parts[7].strip(),
        installed_size_kb=inst_kb,
        file_size_bytes=fsize,
        mtime=mtime,
    )


def get_deb_full_details(deb_path: Path) -> str:
    """Return full control metadata and archive contents summary for inspection."""
    sections: List[str] = [f"File: {deb_path}"]
    try:
        info_proc = subprocess.run(
            ["dpkg-deb", "-I", str(deb_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if info_proc.returncode == 0 and info_proc.stdout.strip():
            sections.append(info_proc.stdout.strip())
        contents_proc = subprocess.run(
            ["dpkg-deb", "-c", str(deb_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if contents_proc.returncode == 0 and contents_proc.stdout.strip():
            lines = contents_proc.stdout.strip().splitlines()
            preview = "\n".join(lines[:120])
            if len(lines) > 120:
                preview += f"\n... ({len(lines) - 120} more entries)"
            sections.append("--- Package Contents ---\n" + preview)
    except OSError as exc:
        sections.append(f"Error inspecting package: {exc}")
    return "\n\n".join(sections)


def _is_central_output_copy(deb_path: Path) -> bool:
    """Return True if a .deb resides in a centralized `deb-output` mirror directory."""
    return "deb-output" in deb_path.parts


def _is_staging_dir(dir_path: Path) -> bool:
    """Skip temporary Debian build staging trees (e.g. build/pkg or DEBIAN)."""
    parts = dir_path.parts
    if "DEBIAN" in parts:
        return True
    for i in range(len(parts) - 1):
        if parts[i] == "build" and parts[i + 1] == "pkg":
            return True
    return False


def discover_deb_files(cfg: AppConfig) -> Tuple[List[Path], List[str]]:
    """Recursively collect all .deb files in watched folders and tracked files."""
    discovered: List[Path] = []
    seen_real = set()
    errors: List[str] = []

    for folder in cfg.normalized_folders():
        if not folder.exists():
            errors.append(f"Folder does not exist: {folder}")
            continue
        if not folder.is_dir():
            errors.append(f"Not a directory: {folder}")
            continue

        for root, dirnames, filenames in os.walk(folder):
            root_path = Path(root)
            if cfg.ignore_build_staging:
                dirnames[:] = [
                    d
                    for d in sorted(dirnames)
                    if not d.startswith(".")
                    and d not in _SKIP_DIR_NAMES
                    and not _is_staging_dir(root_path / d)
                ]
            else:
                dirnames[:] = [
                    d
                    for d in sorted(dirnames)
                    if not d.startswith(".") and d not in _SKIP_DIR_NAMES
                ]

            for fname in sorted(filenames):
                if not fname.lower().endswith(".deb"):
                    continue
                candidate = root_path / fname
                try:
                    real = str(candidate.resolve())
                except OSError:
                    real = str(candidate)
                if real not in seen_real and candidate.is_file():
                    seen_real.add(real)
                    discovered.append(candidate)

    for raw_file in cfg.tracked_files:
        candidate = Path(raw_file).expanduser()
        if not candidate.is_file():
            continue
        try:
            real = str(candidate.resolve())
        except OSError:
            real = str(candidate)
        if real not in seen_real:
            seen_real.add(real)
            discovered.append(candidate)

    return discovered, errors


def _lookup_installed_entry(
    installed: Dict[str, Tuple[str, str]],
    package: str,
    deb_arch: str,
    host_arch: str,
) -> Optional[Tuple[str, str]]:
    """Look up installed version/state for `package`, preferring exact architecture match."""
    exact = installed.get(f"{package}:{deb_arch}")
    if exact is not None:
        return exact
    if deb_arch == "all" and host_arch:
        host_entry = installed.get(f"{package}:{host_arch}")
        if host_entry is not None:
            return host_entry
    if not host_arch or deb_arch in ("all", host_arch):
        return installed.get(package)
    return None


def _apply_installed_relation(
    info: DebPackageInfo,
    installed: Dict[str, Tuple[str, str]],
    host_arch: str = "",
    supported_arches: Optional[Set[str]] = None,
) -> None:
    """Compare a DebPackageInfo against installed system packages and set recommendation."""
    if supported_arches and info.architecture not in supported_arches:
        info.installed_version = None
        info.installed_state = ""
        info.relation = RELATION_INCOMPATIBLE_ARCH
        info.recommended = False
        host_label = host_arch or "this host"
        info.recommendation_reason = (
            f"Architecture {info.architecture} is incompatible with {host_label}"
        )
        return

    entry = _lookup_installed_entry(installed, info.package, info.architecture, host_arch)
    if entry is None:
        info.installed_version = None
        info.installed_state = ""
        info.relation = RELATION_NOT_INSTALLED
        info.recommended = True
        info.recommendation_reason = "Not installed on this system"
        return

    inst_ver, inst_state = entry
    info.installed_version = inst_ver
    info.installed_state = inst_state

    if compare_versions(info.version, "gt", inst_ver):
        info.relation = RELATION_UPDATE
        info.recommended = True
        info.recommendation_reason = f"Newer version available ({inst_ver} -> {info.version})"
    elif compare_versions(info.version, "eq", inst_ver):
        info.relation = RELATION_UP_TO_DATE
        info.recommended = False
        info.recommendation_reason = f"Already installed at {inst_ver}"
    else:
        info.relation = RELATION_OLDER
        info.recommended = False
        info.recommendation_reason = f"Installed version ({inst_ver}) is newer"


def scan_deb_packages(cfg: AppConfig) -> ScanResult:
    """Discover, inspect, deduplicate, and rank all .deb packages."""
    deb_paths, errors = discover_deb_files(cfg)
    host_arch, supported_arches = query_supported_architectures()
    installed = query_installed_packages(host_arch=host_arch)

    by_pkg: Dict[Tuple[str, str], List[DebPackageInfo]] = {}
    valid_count = 0

    for p in deb_paths:
        info = inspect_deb_file(p)
        if info is None:
            errors.append(f"Skipped invalid or unreadable .deb: {p}")
            continue
        valid_count += 1
        by_pkg.setdefault((info.package, info.architecture), []).append(info)

    final_packages: List[DebPackageInfo] = []
    updates = 0
    new_pkgs = 0
    up_to_date = 0
    older = 0
    incompatible = 0

    for _pkg_key, variants in by_pkg.items():
        # Pick highest version; on equal version prefer canonical project paths
        # (outside `deb-output/`) over mirrored copies, then newest mtime.
        best = variants[0]
        for candidate in variants[1:]:
            if compare_versions(candidate.version, "gt", best.version):
                best = candidate
            elif compare_versions(candidate.version, "eq", best.version):
                cand_is_output = _is_central_output_copy(candidate.path)
                best_is_output = _is_central_output_copy(best.path)
                if best_is_output and not cand_is_output:
                    best = candidate
                elif cand_is_output == best_is_output and candidate.mtime > best.mtime:
                    best = candidate

        older_variants = [
            v
            for v in variants
            if v is not best and compare_versions(v.version, "lt", best.version)
        ]
        duplicate_variants = [
            v
            for v in variants
            if v is not best and not compare_versions(v.version, "lt", best.version)
        ]
        best.older_paths = [v.path for v in older_variants]
        best.duplicate_paths = [v.path for v in duplicate_variants]
        _apply_installed_relation(best, installed, host_arch, supported_arches)
        final_packages.append(best)

        if best.relation == RELATION_INCOMPATIBLE_ARCH:
            incompatible += 1
        elif best.relation == RELATION_UPDATE:
            updates += 1
        elif best.relation == RELATION_NOT_INSTALLED:
            new_pkgs += 1
        elif best.relation == RELATION_UP_TO_DATE:
            up_to_date += 1
        else:
            older += 1

        if cfg.show_older_versions:
            for ov in older_variants:
                _apply_installed_relation(ov, installed, host_arch, supported_arches)
                ov.is_older_variant = True
                ov.recommended = False
                ov.recommendation_reason = f"Superseded by {best.version}"
                final_packages.append(ov)

    final_packages.sort(
        key=lambda item: (
            1 if item.is_older_variant else 0,
            _RELATION_SORT_ORDER.get(item.relation, 9),
            item.package.lower(),
            item.version,
        )
    )

    return ScanResult(
        packages=final_packages,
        total_deb_files=valid_count,
        updates_count=updates,
        new_count=new_pkgs,
        up_to_date_count=up_to_date,
        older_count=older,
        incompatible_count=incompatible,
        errors=errors,
    )
