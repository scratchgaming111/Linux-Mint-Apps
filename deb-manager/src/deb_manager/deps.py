"""Project & system dependency scanner and upgradable package detector."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

from .config import DEFAULT_PROJECTS_DIR, AppConfig
from .scanner import compare_versions, discover_deb_files, inspect_deb_file

try:
    import apt as _apt  # provided by python3-apt
except ImportError:  # pragma: no cover
    _apt = None

STATUS_MISSING = "missing"
STATUS_UPGRADABLE = "upgradable"
STATUS_UP_TO_DATE = "up_to_date"
STATUS_TOOL_UNAVAILABLE = "tool_unavailable"

_STATUS_SORT_ORDER = {
    STATUS_MISSING: 0,
    STATUS_UPGRADABLE: 1,
    STATUS_TOOL_UNAVAILABLE: 2,
    STATUS_UP_TO_DATE: 3,
}

_DEP_TOKEN_RE = re.compile(r"^\s*([a-z0-9][a-z0-9+.\-]+)(?::[a-z0-9\-]+)?(?:\s*\(([^)]+)\))?", re.IGNORECASE)
_REQ_LINE_RE = re.compile(r"^\s*([A-Za-z0-9_.\-]+)\s*([<>=!~]+.*)?$")
_SKIP_SCAN_DIRS = frozenset({".git", "node_modules", "target", ".venv", "venv", "__pycache__"})


@dataclass
class DependencyItem:
    """Represents a project or system dependency and its upgrade/auth status."""

    key: str
    name: str
    ecosystem: str  # apt-project | apt-system | flatpak | snap | fwupd | pip | npm | cargo
    source_scope: str  # Project | System | Flatpak | Snap | Firmware
    projects: List[str] = field(default_factory=list)
    project_dir: Optional[Path] = None
    installed_version: str = ""
    available_version: str = ""
    constraint: str = ""
    status: str = STATUS_UP_TO_DATE
    requires_admin: bool = True
    category: str = "system"  # security | kernel | system | project-dep | flatpak | snap | firmware | local-dev
    flatpak_scope: str = ""  # user | system
    flatpak_ref: str = ""

    @property
    def actionable(self) -> bool:
        return self.status in (STATUS_MISSING, STATUS_UPGRADABLE)

    def projects_label(self) -> str:
        if not self.projects:
            return "System (APT)"
        if len(self.projects) <= 3:
            return ", ".join(self.projects)
        return f"{', '.join(self.projects[:3])} (+{len(self.projects) - 3})"

    def status_label(self) -> str:
        if self.status == STATUS_MISSING:
            return f"Missing (Install {self.available_version})" if self.available_version else "Missing"
        if self.status == STATUS_UPGRADABLE:
            return f"Upgradable ({self.installed_version} -> {self.available_version})"
        if self.status == STATUS_TOOL_UNAVAILABLE:
            return "Local Tool Not Installed"
        return "Up to Date"

    def auth_label(self) -> str:
        return "Admin Password (APT)" if self.requires_admin else "No Password (Local)"


@dataclass
class DependencyScanResult:
    """Aggregated dependency & Update Manager scan output."""

    items: List[DependencyItem] = field(default_factory=list)
    missing_count: int = 0
    upgradable_count: int = 0
    up_to_date_count: int = 0
    admin_needed_count: int = 0
    security_count: int = 0
    kernel_count: int = 0
    flatpak_count: int = 0
    snap_count: int = 0
    fwupd_count: int = 0
    autoremove_count: int = 0
    errors: List[str] = field(default_factory=list)

    @property
    def actionable_items(self) -> List[DependencyItem]:
        return [item for item in self.items if item.actionable]


def parse_deb_depends(raw_depends: str) -> List[List[Tuple[str, str]]]:
    """Parse Debian `Depends` string into groups of `(pkg_name, constraint)` alternatives."""
    groups: List[List[Tuple[str, str]]] = []
    if not raw_depends:
        return groups

    for clause in raw_depends.split(","):
        clause = clause.strip()
        if not clause or clause.startswith("${"):
            continue
        alts: List[Tuple[str, str]] = []
        for alt in clause.split("|"):
            m = _DEP_TOKEN_RE.match(alt.strip())
            if m:
                pkg_name = m.group(1).strip()
                constraint = (m.group(2) or "").strip()
                alts.append((pkg_name, constraint))
        if alts:
            groups.append(alts)
    return groups


def _version_satisfies(installed_ver: str, constraint: str) -> bool:
    """Check whether `installed_ver` satisfies a Debian version constraint like `>= 3.10`."""
    if not constraint or not installed_ver:
        return bool(installed_ver)
    parts = constraint.strip().split(None, 1)
    if len(parts) != 2:
        return True
    op, target = parts[0].strip(), parts[1].strip()
    return compare_versions(installed_ver, op, target)


def _extract_deb_control_depends(control_path: Path) -> str:
    """Read folded `Depends` / `Pre-Depends` fields from a Debian control file."""
    try:
        lines = control_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""

    collected: List[str] = []
    active = False
    for line in lines:
        if not line.strip():
            active = False
            continue
        if line[0] in (" ", "\t") and active:
            collected.append(line.strip())
            continue
        active = False
        lowered = line.lower()
        for field_name in ("depends:", "pre-depends:", "build-depends:"):
            if lowered.startswith(field_name):
                val = line.split(":", 1)[1].strip()
                if val:
                    collected.append(val)
                active = True
                break
    return ", ".join(collected)


def _derive_project_name(file_path: Path, watched_folders: Iterable[Path]) -> str:
    """Determine a short human-readable project name for a manifest path."""
    for folder in watched_folders:
        try:
            rel = file_path.resolve().relative_to(folder.resolve())
            if rel.parts:
                return rel.parts[0]
        except (OSError, ValueError):
            continue
    return file_path.parent.name or "Project"


def _discover_project_manifests(
    cfg: AppConfig,
) -> Tuple[List[Tuple[str, Path, str]], List[Path], List[Path], List[Path]]:
    """Find Debian control files, package.json, Cargo.toml, and requirements.txt across watched folders."""
    control_sources: List[Tuple[str, Path, str]] = []  # (project_name, path, raw_depends)
    package_jsons: List[Path] = []
    cargo_tomls: List[Path] = []
    requirements_files: List[Path] = []

    watched = cfg.normalized_folders()
    seen_files: Set[str] = set()

    for folder in watched:
        if not folder.is_dir():
            continue
        for root, dirnames, filenames in os.walk(folder):
            root_path = Path(root)
            dirnames[:] = [
                d
                for d in sorted(dirnames)
                if not d.startswith(".")
                and d not in _SKIP_SCAN_DIRS
                and not (root_path.name == "build" and d == "pkg")
            ]

            for fname in sorted(filenames):
                fpath = root_path / fname
                try:
                    real = str(fpath.resolve())
                except OSError:
                    real = str(fpath)
                if real in seen_files:
                    continue
                seen_files.add(real)

                if fname == "control" and root_path.name in ("DEBIAN", "debian"):
                    raw_deps = _extract_deb_control_depends(fpath)
                    if raw_deps:
                        proj = _derive_project_name(fpath, watched)
                        control_sources.append((proj, fpath, raw_deps))
                elif fname == "package.json":
                    package_jsons.append(fpath)
                elif fname == "Cargo.toml":
                    cargo_tomls.append(fpath)
                elif fname in ("requirements.txt", "requirements-dev.txt"):
                    requirements_files.append(fpath)

    # Also inspect discovered .deb files for runtime dependencies
    deb_paths, _ = discover_deb_files(cfg)
    for deb_path in deb_paths:
        info = inspect_deb_file(deb_path)
        if info and info.depends:
            proj = _derive_project_name(deb_path, watched)
            control_sources.append((proj, deb_path, info.depends))

    return control_sources, package_jsons, cargo_tomls, requirements_files


def _classify_apt_category(pkg_name: str, origins: Iterable[str] = ()) -> str:
    """Classify an APT package into kernel, security, or normal system update."""
    lower = pkg_name.lower()
    if lower.startswith(("linux-image-", "linux-headers-", "linux-modules", "linux-generic")):
        return "kernel"
    for origin in origins:
        if "security" in (origin or "").lower():
            return "security"
    return "system"


def _load_apt_details() -> Tuple[Dict[str, Tuple[bool, str, str, bool]], Dict[str, str], int]:
    """Return `(status_map, category_map, autoremove_count)` from APT cache or CLI fallback."""
    status_map: Dict[str, Tuple[bool, str, str, bool]] = {}
    category_map: Dict[str, str] = {}
    autoremove_count = 0

    if _apt is not None:
        try:
            cache = _apt.Cache()
            for pkg in cache:
                inst_ver = pkg.installed.version if pkg.installed else ""
                cand_ver = pkg.candidate.version if pkg.candidate else ""
                is_upg = bool(pkg.is_installed and pkg.is_upgradable)
                status_map[pkg.name] = (
                    bool(pkg.is_installed),
                    inst_ver,
                    cand_ver,
                    is_upg,
                )
                if is_upg and pkg.candidate:
                    origins = [getattr(o, "archive", "") for o in pkg.candidate.origins]
                    category_map[pkg.name] = _classify_apt_category(pkg.name, origins)
                if pkg.is_installed and pkg.is_auto_removable:
                    autoremove_count += 1
            return status_map, category_map, autoremove_count
        except Exception:
            pass

    # Fallback via dpkg-query + apt list --upgradable
    try:
        dq = subprocess.run(
            ["dpkg-query", "-W", "-f=${Package}\t${Version}\t${db:Status-Abbrev}\n"],
            capture_output=True,
            text=True,
            check=False,
        )
        for line in dq.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) >= 3 and parts[2].startswith(("ii", "hi")):
                status_map[parts[0].strip()] = (True, parts[1].strip(), parts[1].strip(), False)
    except OSError:
        pass

    try:
        apt_bin = "/usr/bin/apt" if Path("/usr/bin/apt").exists() else "apt"
        up = subprocess.run(
            [apt_bin, "list", "--upgradable"],
            capture_output=True,
            text=True,
            check=False,
        )
        for line in up.stdout.splitlines():
            if "/" not in line or line.startswith("Listing"):
                continue
            pkg_part, rest = line.split("/", 1)
            pkg_name = pkg_part.strip()
            archive = rest.split(None, 1)[0] if rest else ""
            tokens = line.split()
            cand_ver = tokens[1] if len(tokens) > 1 else ""
            inst_ver = ""
            m = re.search(r"\[upgradable from:\s*([^\]]+)\]", line)
            if m:
                inst_ver = m.group(1).strip()
            elif pkg_name in status_map:
                inst_ver = status_map[pkg_name][1]
            status_map[pkg_name] = (True, inst_ver, cand_ver, True)
            category_map[pkg_name] = _classify_apt_category(pkg_name, [archive])
    except OSError:
        pass
    return status_map, category_map, autoremove_count


def scan_flatpak_updates(cached: bool = True) -> List[DependencyItem]:
    """Detect upgradable Flatpak applications & runtimes for both user and system scopes."""
    if shutil.which("flatpak") is None:
        return []

    items: List[DependencyItem] = []
    seen: Set[str] = set()
    for scope, flag, req_admin in (("user", "--user", False), ("system", "--system", True)):
        cmd = ["flatpak", "remote-ls", "--updates", flag, "--columns=application,name,version,branch,origin"]
        if cached:
            cmd.append("--cached")
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=15 if cached else 35,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if proc.returncode != 0 or not proc.stdout.strip():
            continue
        for line in proc.stdout.splitlines():
            cols = [c.strip() for c in line.split("\t")]
            if not cols or not cols[0] or cols[0] == "Application ID":
                continue
            app_id = cols[0]
            app_name = cols[1] if len(cols) > 1 and cols[1] else app_id
            new_ver = cols[2] if len(cols) > 2 and cols[2] else "update"
            branch = cols[3] if len(cols) > 3 else ""
            origin = cols[4] if len(cols) > 4 else "flathub"
            key = f"flatpak:{scope}:{app_id}:{branch}"
            if key in seen:
                continue
            seen.add(key)
            items.append(
                DependencyItem(
                    key=key,
                    name=app_name,
                    ecosystem="flatpak",
                    source_scope="Flatpak",
                    projects=[f"Flatpak ({scope}, {origin})"],
                    installed_version=branch or "installed",
                    available_version=new_ver,
                    status=STATUS_UPGRADABLE,
                    requires_admin=req_admin,
                    category="flatpak",
                    flatpak_scope=scope,
                    flatpak_ref=app_id,
                )
            )
    return items


def scan_snap_updates() -> List[DependencyItem]:
    """Detect upgradable Snap packages when `snap` is installed."""
    if shutil.which("snap") is None:
        return []

    try:
        proc = subprocess.run(
            ["snap", "refresh", "--list"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []

    if proc.returncode != 0 or not proc.stdout.strip():
        return []

    items: List[DependencyItem] = []
    for line in proc.stdout.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("Name ") or stripped.lower().startswith("all snaps"):
            continue
        cols = stripped.split()
        if len(cols) < 2:
            continue
        snap_name = cols[0]
        new_ver = cols[1]
        publisher = cols[4] if len(cols) > 4 else "snapcraft"
        items.append(
            DependencyItem(
                key=f"snap:{snap_name}",
                name=snap_name,
                ecosystem="snap",
                source_scope="Snap",
                projects=[f"Snap ({publisher})"],
                installed_version="installed",
                available_version=new_ver,
                status=STATUS_UPGRADABLE,
                requires_admin=True,
                category="snap",
            )
        )
    return items


def scan_fwupd_updates() -> List[DependencyItem]:
    """Detect available device firmware updates via `fwupdmgr`."""
    if shutil.which("fwupdmgr") is None:
        return []

    try:
        proc = subprocess.run(
            ["fwupdmgr", "get-updates", "--json", "--no-authenticate"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []

    if not proc.stdout.strip():
        return []
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return []

    devices = payload.get("Devices") if isinstance(payload, dict) else None
    if not isinstance(devices, list):
        return []

    items: List[DependencyItem] = []
    seen: Set[str] = set()
    for dev in devices:
        if not isinstance(dev, dict):
            continue
        releases = dev.get("Releases")
        if not isinstance(releases, list) or not releases:
            continue
        dev_name = str(dev.get("Name") or dev.get("DeviceId") or "Firmware Device").strip()
        dev_id = str(dev.get("DeviceId") or dev_name).strip()
        inst_ver = str(dev.get("Version") or "installed").strip()
        latest_rel = releases[0] if isinstance(releases[0], dict) else {}
        new_ver = str(latest_rel.get("Version") or "update").strip()
        key = f"fwupd:{dev_id}"
        if key in seen:
            continue
        seen.add(key)
        items.append(
            DependencyItem(
                key=key,
                name=dev_name,
                ecosystem="fwupd",
                source_scope="Firmware",
                projects=["System Firmware (LVFS)"],
                installed_version=inst_ver,
                available_version=new_ver,
                status=STATUS_UPGRADABLE,
                requires_admin=True,
                category="firmware",
            )
        )
    return items


def _scan_local_npm(package_jsons: List[Path], watched: List[Path]) -> List[DependencyItem]:
    """Inspect package.json projects; use `npm outdated` when npm & node_modules exist."""
    items: List[DependencyItem] = []
    has_npm = shutil.which("npm") is not None

    for pkg_json in package_jsons:
        try:
            data = json.loads(pkg_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        proj_dir = pkg_json.parent
        proj_name = _derive_project_name(pkg_json, watched)
        declared: Dict[str, str] = {}
        for section in ("dependencies", "devDependencies"):
            sec_map = data.get(section)
            if isinstance(sec_map, dict):
                for k, v in sec_map.items():
                    declared[str(k)] = str(v)
        if not declared:
            continue

        outdated_map: Dict[str, Dict[str, str]] = {}
        if has_npm and (proj_dir / "node_modules").is_dir():
            try:
                proc = subprocess.run(
                    ["npm", "outdated", "--json"],
                    cwd=str(proj_dir),
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
                if proc.stdout.strip():
                    parsed = json.loads(proc.stdout)
                    if isinstance(parsed, dict):
                        outdated_map = parsed
            except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
                pass

        for dep_name, spec in sorted(declared.items()):
            out_info = outdated_map.get(dep_name)
            if isinstance(out_info, dict) and out_info.get("latest"):
                current = str(out_info.get("current") or spec)
                latest = str(out_info.get("latest"))
                status = STATUS_UPGRADABLE if current != latest else STATUS_UP_TO_DATE
                avail = latest
            else:
                current = spec
                avail = spec
                status = STATUS_UP_TO_DATE if has_npm else STATUS_TOOL_UNAVAILABLE

            items.append(
                DependencyItem(
                    key=f"npm:{proj_dir}:{dep_name}",
                    name=dep_name,
                    ecosystem="npm",
                    source_scope="Project",
                    projects=[proj_name],
                    project_dir=proj_dir,
                    installed_version=current,
                    available_version=avail,
                    constraint=spec,
                    status=status,
                    requires_admin=False,
                )
            )
    return items


def _scan_local_cargo(cargo_tomls: List[Path], watched: List[Path]) -> List[DependencyItem]:
    """Inspect Rust Cargo.toml dependencies (local project scope, no admin password needed)."""
    items: List[DependencyItem] = []
    has_cargo = shutil.which("cargo") is not None

    for toml_path in cargo_tomls:
        try:
            lines = toml_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        proj_dir = toml_path.parent
        proj_name = _derive_project_name(toml_path, watched)
        in_deps = False
        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith("["):
                in_deps = stripped in ("[dependencies]", "[dev-dependencies]", "[build-dependencies]")
                continue
            if in_deps and "=" in stripped:
                dep_name, raw_val = [p.strip() for p in stripped.split("=", 1)]
                spec = raw_val.strip().strip('"').strip("'")
                items.append(
                    DependencyItem(
                        key=f"cargo:{proj_dir}:{dep_name}",
                        name=dep_name,
                        ecosystem="cargo",
                        source_scope="Project",
                        projects=[proj_name],
                        project_dir=proj_dir,
                        installed_version=spec,
                        available_version=spec,
                        constraint=spec,
                        status=STATUS_UP_TO_DATE if has_cargo else STATUS_TOOL_UNAVAILABLE,
                        requires_admin=False,
                    )
                )
    return items


def _scan_local_pip(req_files: List[Path], watched: List[Path]) -> List[DependencyItem]:
    """Inspect project requirements.txt files when a local venv or pip exists."""
    items: List[DependencyItem] = []
    for req_path in req_files:
        try:
            lines = req_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        proj_dir = req_path.parent
        proj_name = _derive_project_name(req_path, watched)
        venv_pip = None
        for cand in (proj_dir / ".venv" / "bin" / "pip", proj_dir / "venv" / "bin" / "pip"):
            if cand.is_file():
                venv_pip = str(cand)
                break

        outdated_map: Dict[str, Tuple[str, str]] = {}
        if venv_pip:
            try:
                proc = subprocess.run(
                    [venv_pip, "list", "--outdated", "--format=json"],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    for row in json.loads(proc.stdout):
                        outdated_map[row["name"].lower()] = (
                            str(row.get("version", "")),
                            str(row.get("latest_version", "")),
                        )
            except (OSError, subprocess.SubprocessError, json.JSONDecodeError, KeyError):
                pass

        for line in lines:
            clean = line.split("#", 1)[0].strip()
            if not clean or clean.startswith("-"):
                continue
            m = _REQ_LINE_RE.match(clean)
            if not m:
                continue
            pkg_name = m.group(1)
            spec = (m.group(2) or "").strip()
            out_info = outdated_map.get(pkg_name.lower())
            if out_info:
                inst, latest = out_info
                status = STATUS_UPGRADABLE
            else:
                inst = spec or "declared"
                latest = spec or "declared"
                status = STATUS_UP_TO_DATE if venv_pip else STATUS_TOOL_UNAVAILABLE

            items.append(
                DependencyItem(
                    key=f"pip:{proj_dir}:{pkg_name}",
                    name=pkg_name,
                    ecosystem="pip",
                    source_scope="Project",
                    projects=[proj_name],
                    project_dir=proj_dir,
                    installed_version=inst,
                    available_version=latest,
                    constraint=spec,
                    status=status,
                    requires_admin=False,
                )
            )
    return items


def scan_dependencies(
    cfg: AppConfig,
    apt_status_override: Optional[Dict[str, Tuple[bool, str, str, bool]]] = None,
    flatpak_override: Optional[List[DependencyItem]] = None,
    flatpak_cached: bool = True,
    snap_override: Optional[List[DependencyItem]] = None,
    fwupd_override: Optional[List[DependencyItem]] = None,
) -> DependencyScanResult:
    """Scan watched projects, system APT updates (security/kernel/system), Flatpak, Snap, and Firmware updates."""
    result = DependencyScanResult()
    watched = cfg.normalized_folders()

    control_sources, package_jsons, cargo_tomls, req_files = _discover_project_manifests(cfg)
    if apt_status_override is not None:
        apt_map = apt_status_override
        apt_categories = {
            name: _classify_apt_category(name)
            for name, vals in apt_map.items()
            if vals[0] and vals[3]
        }
        autoremove_count = 0
    else:
        apt_map, apt_categories, autoremove_count = _load_apt_details()
    result.autoremove_count = autoremove_count

    # Track aggregated project APT dependencies
    project_apt: Dict[str, DependencyItem] = {}

    for proj_name, _manifest_path, raw_depends in control_sources:
        for alt_group in parse_deb_depends(raw_depends):
            chosen_pkg, chosen_constraint = alt_group[0]
            for alt_pkg, alt_con in alt_group:
                info = apt_map.get(alt_pkg)
                if info and info[0] and _version_satisfies(info[1], alt_con):
                    chosen_pkg, chosen_constraint = alt_pkg, alt_con
                    break

            apt_entry = apt_map.get(chosen_pkg)
            if apt_entry is None:
                is_inst, inst_ver, cand_ver, is_upg = False, "", "", False
            else:
                is_inst, inst_ver, cand_ver, is_upg = apt_entry

            if not is_inst:
                status = STATUS_MISSING
            elif is_upg or (chosen_constraint and not _version_satisfies(inst_ver, chosen_constraint)):
                status = STATUS_UPGRADABLE
            else:
                status = STATUS_UP_TO_DATE

            key = f"apt:{chosen_pkg}"
            if key in project_apt:
                existing = project_apt[key]
                if proj_name not in existing.projects:
                    existing.projects.append(proj_name)
                if chosen_constraint and not existing.constraint:
                    existing.constraint = chosen_constraint
            else:
                project_apt[key] = DependencyItem(
                    key=key,
                    name=chosen_pkg,
                    ecosystem="apt-project",
                    source_scope="Project",
                    projects=[proj_name],
                    installed_version=inst_ver or "Not installed",
                    available_version=cand_ver or "-",
                    constraint=chosen_constraint,
                    status=status,
                    requires_admin=True,
                    category="project-dep",
                )

    all_items: List[DependencyItem] = list(project_apt.values())

    # Add system-wide upgradable APT packages (Update Manager view)
    for pkg_name, (is_inst, inst_ver, cand_ver, is_upg) in sorted(apt_map.items()):
        if not (is_inst and is_upg):
            continue
        key = f"apt:{pkg_name}"
        if key in project_apt:
            continue
        cat = apt_categories.get(pkg_name, _classify_apt_category(pkg_name))
        all_items.append(
            DependencyItem(
                key=key,
                name=pkg_name,
                ecosystem="apt-system",
                source_scope="System",
                projects=["System (APT)"],
                installed_version=inst_ver,
                available_version=cand_ver,
                status=STATUS_UPGRADABLE,
                requires_admin=True,
                category=cat,
            )
        )

    # Add Flatpak updates (like Mint Update Manager)
    if flatpak_override is not None:
        all_items.extend(flatpak_override)
    elif apt_status_override is None:
        all_items.extend(scan_flatpak_updates(cached=flatpak_cached))

    # Add Snap & Firmware updates when available
    if snap_override is not None:
        all_items.extend(snap_override)
    elif apt_status_override is None:
        all_items.extend(scan_snap_updates())

    if fwupd_override is not None:
        all_items.extend(fwupd_override)
    elif apt_status_override is None:
        all_items.extend(scan_fwupd_updates())

    for item in _scan_local_npm(package_jsons, watched):
        item.category = "local-dev"
        all_items.append(item)
    for item in _scan_local_cargo(cargo_tomls, watched):
        item.category = "local-dev"
        all_items.append(item)
    for item in _scan_local_pip(req_files, watched):
        item.category = "local-dev"
        all_items.append(item)

    cat_priority = {
        "security": 0,
        "kernel": 1,
        "project-dep": 2,
        "system": 3,
        "flatpak": 4,
        "snap": 5,
        "firmware": 6,
        "local-dev": 7,
    }
    all_items.sort(
        key=lambda item: (
            _STATUS_SORT_ORDER.get(item.status, 9),
            cat_priority.get(item.category, 9),
            item.name.lower(),
        )
    )

    result.items = all_items
    for item in all_items:
        if item.status == STATUS_MISSING:
            result.missing_count += 1
        elif item.status == STATUS_UPGRADABLE:
            result.upgradable_count += 1
        elif item.status == STATUS_UP_TO_DATE:
            result.up_to_date_count += 1
        if item.actionable:
            if item.requires_admin:
                result.admin_needed_count += 1
            if item.category == "security":
                result.security_count += 1
            elif item.category == "kernel":
                result.kernel_count += 1
            elif item.category == "flatpak":
                result.flatpak_count += 1
            elif item.category == "snap":
                result.snap_count += 1
            elif item.category == "firmware":
                result.fwupd_count += 1

    return result
