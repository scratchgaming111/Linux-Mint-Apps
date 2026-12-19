"""Read-only hardware, driver, firmware, and gaming diagnostics."""

from __future__ import annotations

import grp
import os
import pwd
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import GUC_BACKUP_DIR, GRAPHICS_ENV_FILE
from .guard import is_audio_pci_device
from .tasks import TASKS, DriverTask


@dataclass
class PciDevice:
    slot: str
    pci_class: str
    description: str
    driver: str
    ignored_audio: bool = False


@dataclass
class TaskStatus:
    task_id: str
    status: str  # "installed", "missing", "outdated", "action-needed"
    detail: str


@dataclass
class SystemReport:
    os_name: str = "Unknown"
    ubuntu_codename: str = ""
    kernel: str = "Unknown"
    vendor: str = ""
    product: str = ""
    cpu: str = "Unknown"
    gpu_renderer: str = "Unknown"
    mesa_version: str = "Unknown"
    vulkan_gpu: str = "Unknown"
    vulkan_api: str = "Unknown"
    vaapi_ok: bool = False
    vaapi_detail: str = "Not checked"
    vaapi_env_set: bool = False
    guc_loaded: str = "Unknown"
    guc_recommended: str = ""
    guc_backup_exists: bool = False
    i386_enabled: bool = False
    user_name: str = ""
    user_in_render: bool = False
    user_in_video: bool = False
    npu_present: bool = False
    npu_driver: str = ""
    wifi_desc: str = ""
    wifi_driver: str = ""
    vm_max_map_count: int = 0
    pci_devices: list[PciDevice] = field(default_factory=list)
    audio_devices: list[PciDevice] = field(default_factory=list)
    installed_packages: dict[str, str] = field(default_factory=dict)
    enabled_ppas: list[str] = field(default_factory=list)
    task_statuses: dict[str, TaskStatus] = field(default_factory=dict)


def _run(cmd: list[str], env: dict[str, str] | None = None, timeout: int = 12) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
            env=env,
            check=False,
        )
        return proc.returncode, proc.stdout
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as exc:
        return 127, str(exc)


def _read_first_line(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return ""


def _parse_os_release() -> tuple[str, str]:
    pretty = "Linux"
    codename = ""
    try:
        for line in Path("/etc/os-release").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("PRETTY_NAME="):
                pretty = line.split("=", 1)[1].strip().strip('"')
            elif line.startswith("UBUNTU_CODENAME="):
                codename = line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return pretty, codename


def _parse_cpu() -> str:
    _, out = _run(["lscpu"])
    for line in out.splitlines():
        if line.lower().startswith("model name:"):
            return line.split(":", 1)[1].strip()
    return "Unknown"


def _parse_lspci() -> tuple[list[PciDevice], list[PciDevice]]:
    _, out = _run(["lspci", "-nnk"])
    devices: list[PciDevice] = []
    audio: list[PciDevice] = []
    cur: PciDevice | None = None
    header_re = re.compile(r"^([0-9a-fA-F:\.]+)\s+([^:]+)\s+\[([0-9a-fA-F]{4})\]:\s+(.+)$")

    for line in out.splitlines():
        m = header_re.match(line)
        if m:
            slot, _cls_name, pci_class, desc = m.groups()
            is_aud = is_audio_pci_device(pci_class, desc)
            cur = PciDevice(
                slot=slot,
                pci_class=pci_class,
                description=desc.strip(),
                driver="(none)",
                ignored_audio=is_aud,
            )
            if is_aud:
                audio.append(cur)
            else:
                devices.append(cur)
        elif cur and "Kernel driver in use:" in line:
            cur.driver = line.split(":", 1)[1].strip()
    return devices, audio


def _installed_packages_map() -> dict[str, str]:
    code, out = _run(["dpkg-query", "-W", "-f=${Package}:${Architecture}\t${Status}\t${Version}\n"])
    if code != 0:
        return {}
    pkgs: dict[str, str] = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        pkg_arch, status, version = parts
        if status != "install ok installed":
            continue
        pkgs[pkg_arch] = version
        name, _arch = pkg_arch.split(":", 1)
        # Keep unsuffixed key pointing to native/amd64/all when possible
        if name not in pkgs or pkg_arch.endswith((":amd64", ":all")):
            pkgs[name] = version
    return pkgs


def is_package_installed(pkg: str, installed: dict[str, str]) -> bool:
    if ":" in pkg:
        return pkg in installed
    return pkg in installed


def _detect_ppas() -> list[str]:
    found: list[str] = []
    sources_dir = Path("/etc/apt/sources.list.d")
    if not sources_dir.is_dir():
        return found
    for entry in sorted(sources_dir.iterdir()):
        if not entry.is_file() or entry.suffix not in (".list", ".sources"):
            continue
        try:
            text = entry.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if "kobuk-team/intel-graphics" in text:
            found.append("ppa:kobuk-team/intel-graphics")
        if "kisak/kisak-mesa" in text:
            found.append("ppa:kisak/kisak-mesa")
    return sorted(set(found))


def _check_user_groups(user_name: str) -> tuple[bool, bool]:
    if not user_name:
        return False, False
    try:
        user_gid = pwd.getpwnam(user_name).pw_gid
    except KeyError:
        return False, False

    def in_group(group_name: str) -> bool:
        try:
            g = grp.getgrnam(group_name)
        except KeyError:
            return False
        return user_name in g.gr_mem or g.gr_gid == user_gid

    return in_group("render"), in_group("video")


def _probe_guc_firmware() -> tuple[str, str, bool]:
    loaded = "Unknown"
    recommended = ""
    _, out = _run(["journalctl", "-b", "-k", "--no-pager"], timeout=8)
    for line in out.splitlines():
        if "Using GuC firmware" in line:
            m = re.search(r"version\s+([0-9\.]+)", line)
            if m:
                loaded = m.group(1)
        elif "GuC firmware (" in line and "is recommended" in line:
            m = re.search(r"GuC firmware \(([0-9\.]+)\) is recommended", line)
            if m:
                recommended = m.group(1)
    backup_exists = any(
        Path(GUC_BACKUP_DIR, name).exists()
        for name in ("lnl_guc_70.bin.zst.bak", "lnl_guc_70.bin.bak")
    )
    return loaded, recommended, backup_exists


def _probe_graphics() -> tuple[str, str, str, str, bool, str]:
    gpu_renderer = "Unknown"
    mesa_version = "Unknown"
    code, glx = _run(["glxinfo", "-B"], timeout=8)
    if code == 0:
        for line in glx.splitlines():
            s = line.strip()
            if s.startswith("Device:"):
                gpu_renderer = s.split(":", 1)[1].strip()
            elif s.startswith("Version:"):
                mesa_version = s.split(":", 1)[1].strip()

    vulkan_gpu = "Unknown"
    vulkan_api = "Unknown"
    code, vk = _run(["vulkaninfo", "--summary"], timeout=8)
    if code == 0:
        in_gpu0 = False
        for line in vk.splitlines():
            s = line.strip()
            if s == "GPU0:":
                in_gpu0 = True
                continue
            if in_gpu0 and s.startswith("GPU") and s.endswith(":"):
                break
            if in_gpu0:
                if s.startswith("deviceName"):
                    vulkan_gpu = s.split("=", 1)[1].strip()
                elif s.startswith("apiVersion"):
                    vulkan_api = s.split("=", 1)[1].strip()

    va_env = os.environ.copy()
    va_env["LIBVA_DRIVER_NAME"] = "iHD"
    code, va_out = _run(["vainfo"], env=va_env, timeout=8)
    vaapi_ok = code == 0 and "VAProfile" in va_out
    if vaapi_ok:
        profiles = sum(1 for ln in va_out.splitlines() if ln.strip().startswith("VAProfile"))
        vaapi_detail = f"Working via iHD ({profiles} profiles)"
    else:
        err_line = next(
            (ln.strip() for ln in va_out.splitlines() if "failed" in ln.lower() or "error" in ln.lower()),
            "Failed to initialize",
        )
        vaapi_detail = f"Unavailable ({err_line})"

    return gpu_renderer, mesa_version, vulkan_gpu, vulkan_api, vaapi_ok, vaapi_detail


def _check_vaapi_env() -> bool:
    if os.environ.get("LIBVA_DRIVER_NAME") == "iHD":
        return True
    p = Path(GRAPHICS_ENV_FILE)
    if p.exists():
        try:
            return "LIBVA_DRIVER_NAME=iHD" in p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return False
    return False


def _evaluate_task(task: DriverTask, report: SystemReport) -> TaskStatus:
    if task.action == "i386-arch":
        return TaskStatus(
            task.id,
            "installed" if report.i386_enabled else "missing",
            "i386 enabled" if report.i386_enabled else "i386 not enabled",
        )
    if task.action == "ppa":
        has_ppa = bool(task.ppa and task.ppa in report.enabled_ppas)
        if task.id == "kisak-mesa":
            if has_ppa and report.mesa_version.startswith(("26.", "27.")):
                return TaskStatus(task.id, "installed", f"Mesa {report.mesa_version} (kisak-mesa)")
            if has_ppa:
                return TaskStatus(task.id, "outdated", f"PPA enabled; Mesa {report.mesa_version}")
            return TaskStatus(task.id, "missing", f"Optional (current Mesa {report.mesa_version})")
        return TaskStatus(
            task.id,
            "installed" if has_ppa else "missing",
            "PPA enabled" if has_ppa else "PPA not added yet",
        )
    if task.action == "vaapi-env":
        if report.vaapi_env_set:
            return TaskStatus(task.id, "installed", "LIBVA_DRIVER_NAME=iHD configured")
        return TaskStatus(task.id, "action-needed", "Not set (libva tries missing xe_drv_video.so)")
    if task.action == "user-groups":
        missing_groups = []
        if not report.user_in_render:
            missing_groups.append("render")
        if not report.user_in_video:
            missing_groups.append("video")
        if not missing_groups:
            return TaskStatus(task.id, "installed", f"{report.user_name} in render & video")
        return TaskStatus(task.id, "action-needed", f"Missing group(s): {', '.join(missing_groups)}")
    if task.action == "guc-firmware":
        if report.guc_recommended and report.guc_loaded != "Unknown":
            return TaskStatus(
                task.id,
                "outdated",
                f"Loaded {report.guc_loaded}; kernel recommends {report.guc_recommended}",
            )
        if report.guc_loaded != "Unknown":
            return TaskStatus(task.id, "installed", f"Loaded {report.guc_loaded}")
        return TaskStatus(task.id, "action-needed", "Could not confirm GuC version")

    # Standard apt package task
    missing = [p for p in task.packages if not is_package_installed(p, report.installed_packages)]
    if task.id == "intel-vaapi":
        if not missing and report.vaapi_ok:
            ver = report.installed_packages.get("intel-media-va-driver-non-free", "?")
            return TaskStatus(task.id, "installed", f"VA-API OK ({ver})")
        if not report.vaapi_ok:
            return TaskStatus(task.id, "outdated", report.vaapi_detail)
        return TaskStatus(task.id, "missing", f"Missing {len(missing)} pkg(s): {', '.join(missing[:3])}")

    if not missing:
        return TaskStatus(task.id, "installed", f"All {len(task.packages)} packages installed")
    return TaskStatus(
        task.id,
        "missing",
        f"Missing {len(missing)}/{len(task.packages)}: {', '.join(missing[:3])}"
        + ("..." if len(missing) > 3 else ""),
    )


def collect_report(user_name: str | None = None) -> SystemReport:
    """Gather a complete read-only snapshot of hardware, drivers, and gaming readiness."""
    report = SystemReport()
    report.os_name, report.ubuntu_codename = _parse_os_release()
    _, k_out = _run(["uname", "-r"])
    report.kernel = k_out.strip() or "Unknown"
    report.vendor = _read_first_line("/sys/class/dmi/id/sys_vendor")
    report.product = _read_first_line("/sys/class/dmi/id/product_name")
    report.cpu = _parse_cpu()

    report.pci_devices, report.audio_devices = _parse_lspci()
    for dev in report.pci_devices:
        if "npu" in dev.description.lower() or "8086:643e" in dev.description.lower():
            report.npu_present = True
            report.npu_driver = dev.driver
        if dev.pci_class == "0280" and not report.wifi_desc:
            report.wifi_desc = dev.description
            report.wifi_driver = dev.driver

    _, foreign = _run(["dpkg", "--print-foreign-architectures"])
    report.i386_enabled = "i386" in foreign.split()

    report.user_name = user_name or os.environ.get("SUDO_USER") or os.environ.get("USER") or ""
    report.user_in_render, report.user_in_video = _check_user_groups(report.user_name)

    report.installed_packages = _installed_packages_map()
    report.enabled_ppas = _detect_ppas()
    report.guc_loaded, report.guc_recommended, report.guc_backup_exists = _probe_guc_firmware()
    (
        report.gpu_renderer,
        report.mesa_version,
        report.vulkan_gpu,
        report.vulkan_api,
        report.vaapi_ok,
        report.vaapi_detail,
    ) = _probe_graphics()
    report.vaapi_env_set = _check_vaapi_env()

    raw_map = _read_first_line("/proc/sys/vm/max_map_count")
    if raw_map.isdigit():
        report.vm_max_map_count = int(raw_map)

    for task in TASKS:
        report.task_statuses[task.id] = _evaluate_task(task, report)

    return report


def format_report_text(report: SystemReport) -> str:
    """Format a human-readable CLI diagnostic summary."""
    lines = [
        "=== Mint Driver System Report ===",
        f"OS:           {report.os_name} (base: {report.ubuntu_codename or 'unknown'})",
        f"Kernel:       {report.kernel}",
        f"Hardware:     {report.vendor} {report.product}".strip(),
        f"CPU:          {report.cpu}",
        f"GPU (GL):     {report.gpu_renderer} | Mesa {report.mesa_version}",
        f"GPU (Vulkan): {report.vulkan_gpu} | API {report.vulkan_api}",
        f"VA-API:       {report.vaapi_detail} | LIBVA_DRIVER_NAME=iHD: {'yes' if report.vaapi_env_set else 'no'}",
        f"GuC Firmware: loaded={report.guc_loaded}"
        + (f", recommended={report.guc_recommended}" if report.guc_recommended else ""),
        f"NPU:          {'present (' + report.npu_driver + ')' if report.npu_present else 'not detected'}",
        f"Wi-Fi:        {report.wifi_desc or 'none'} ({report.wifi_driver or 'n/a'})",
        f"Multiarch:    i386 {'enabled' if report.i386_enabled else 'disabled'}",
        f"Groups:       {report.user_name}: render={'yes' if report.user_in_render else 'no'}, "
        f"video={'yes' if report.user_in_video else 'no'}",
        f"max_map_cnt:  {report.vm_max_map_count}",
        "",
        "--- Protected Audio Devices (IGNORED) ---",
    ]
    if report.audio_devices:
        for dev in report.audio_devices:
            lines.append(f"  [IGNORED] {dev.slot} {dev.description} (driver: {dev.driver})")
    else:
        lines.append("  [IGNORED] All audio packages/modules remain protected by audio guard.")

    lines.append("")
    lines.append("--- Driver & Gaming Tasks ---")
    for task in TASKS:
        st = report.task_statuses.get(task.id)
        tag = st.status.upper() if st else "UNKNOWN"
        detail = st.detail if st else ""
        rec = " [rec]" if task.recommended else " [opt]"
        lines.append(f"  [{tag:13}] {task.id:20}{rec} — {task.title}")
        if detail:
            lines.append(f"                  {detail}")
    return "\n".join(lines)
