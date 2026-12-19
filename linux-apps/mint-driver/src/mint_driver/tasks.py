"""Catalog of curated driver, firmware, and gaming setup tasks."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class DriverTask:
    id: str
    title: str
    category: str  # "graphics", "firmware", "gaming", "system", "compute"
    description: str
    recommended: bool = True
    requires_reboot: bool = False
    packages: tuple[str, ...] = ()
    ppa: str | None = None
    action: str = "apt"  # "apt", "ppa", "guc-firmware", "user-groups", "vaapi-env", "i386-arch"
    notes: str = ""
    depends_on: tuple[str, ...] = field(default_factory=tuple)


TASKS: tuple[DriverTask, ...] = (
    DriverTask(
        id="i386-arch",
        title="Enable 32-bit (i386) Multiarch",
        category="gaming",
        description="Required for Steam, Proton, Wine, and 32-bit Vulkan/OpenGL/GameMode libraries.",
        recommended=True,
        action="i386-arch",
    ),
    DriverTask(
        id="intel-kobuk-ppa",
        title="Intel Graphics PPA (kobuk-team/intel-graphics)",
        category="graphics",
        description=(
            "Official Intel/Canonical PPA for Ubuntu 24.04 providing Lunar Lake-ready "
            "VA-API (26.x), libvpl2, OpenCL, and Level Zero compute packages."
        ),
        recommended=True,
        action="ppa",
        ppa="ppa:kobuk-team/intel-graphics",
    ),
    DriverTask(
        id="intel-vaapi",
        title="Intel Hardware Video Acceleration (VA-API 64+32-bit)",
        category="graphics",
        description=(
            "Installs intel-media-va-driver-non-free (amd64 & i386), libva2, libvpl2, "
            "and libmfx-gen1.2. Replaces Ubuntu 24.04's broken 24.1.0 driver on Lunar Lake."
        ),
        recommended=True,
        packages=(
            "intel-media-va-driver-non-free",
            "intel-media-va-driver-non-free:i386",
            "libva2",
            "libva2:i386",
            "libva-drm2",
            "libva-drm2:i386",
            "libva-x11-2",
            "libva-x11-2:i386",
            "libva-glx2",
            "libva-glx2:i386",
            "libvpl2",
            "libmfx-gen1.2",
            "vainfo",
        ),
        depends_on=("i386-arch", "intel-kobuk-ppa"),
        notes="Replaces intel-media-va-driver (video only; audio untouched).",
    ),
    DriverTask(
        id="vaapi-env",
        title="Configure Intel xe VA-API Environment (LIBVA_DRIVER_NAME=iHD)",
        category="graphics",
        description=(
            "Writes /etc/profile.d/mint-driver-graphics.sh so libva selects iHD "
            "instead of failing to locate a non-existent xe_drv_video.so."
        ),
        recommended=True,
        requires_reboot=False,
        action="vaapi-env",
        notes="Takes effect on next login/shell.",
    ),
    DriverTask(
        id="intel-compute",
        title="Intel OpenCL & Level Zero Compute Stack",
        category="compute",
        description=(
            "Installs OpenCL ICD, Level Zero GPU runtime, metrics discovery, and clinfo "
            "for Lunar Lake GPU compute and AI/video workloads."
        ),
        recommended=True,
        packages=(
            "intel-opencl-icd",
            "libze1",
            "libze-intel-gpu1",
            "intel-metrics-discovery",
            "intel-gsc",
            "clinfo",
        ),
        depends_on=("intel-kobuk-ppa",),
    ),
    DriverTask(
        id="user-groups",
        title="Add User to render & video Groups (GPU/NPU Access)",
        category="compute",
        description=(
            "Grants access to /dev/accel/accel0 (Intel Lunar Lake NPU) and "
            "/dev/dri/renderD128 for OpenCL, Level Zero, and monitoring tools."
        ),
        recommended=True,
        requires_reboot=True,
        action="user-groups",
        notes="Log out and back in (or reboot) to apply group membership.",
    ),
    DriverTask(
        id="lnl-guc-firmware",
        title="Update Intel Lunar Lake GuC Firmware (xe/lnl_guc_70.bin)",
        category="firmware",
        description=(
            "Downloads the latest xe/lnl_guc_70.bin from upstream linux-firmware "
            "(resolves kernel recommendation for 70.53.0+), backs up the original "
            "to /var/backups/mint-driver, and rebuilds initramfs."
        ),
        recommended=True,
        requires_reboot=True,
        action="guc-firmware",
        notes="Reversible via the Restore GuC Backup button or --restore-guc.",
    ),
    DriverTask(
        id="kisak-mesa",
        title="Latest Gaming Mesa Drivers (kisak-mesa PPA, 26.x)",
        category="gaming",
        description=(
            "Adds ppa:kisak/kisak-mesa and upgrades Mesa OpenGL/Vulkan (ANV) drivers "
            "for amd64 & i386 from Ubuntu's 25.2.x to Mesa 26.x for better Xe2/Arc gaming."
        ),
        recommended=False,
        requires_reboot=True,
        action="ppa",
        ppa="ppa:kisak/kisak-mesa",
        packages=(
            "mesa-vulkan-drivers",
            "mesa-vulkan-drivers:i386",
            "libgl1-mesa-dri",
            "libgl1-mesa-dri:i386",
            "libglx-mesa0",
            "libglx-mesa0:i386",
            "libegl-mesa0",
            "libegl-mesa0:i386",
            "mesa-va-drivers",
            "mesa-va-drivers:i386",
            "mesa-vdpau-drivers",
            "mesa-vdpau-drivers:i386",
        ),
        depends_on=("i386-arch",),
        notes="Optional upgrade — Ubuntu 25.2.8 is already installed and stable.",
    ),
    DriverTask(
        id="gaming-core",
        title="Gaming Stack (GameMode 32-bit, MangoHud, GOverlay)",
        category="gaming",
        description=(
            "Installs 32-bit GameMode client/host libraries for Steam/Proton/Wine, "
            "plus MangoHud FPS/GPU overlay and GOverlay GUI configurator."
        ),
        recommended=True,
        packages=(
            "gamemode",
            "libgamemode0",
            "libgamemodeauto0",
            "libgamemode0:i386",
            "libgamemodeauto0:i386",
            "mangohud",
            "goverlay",
        ),
        depends_on=("i386-arch",),
    ),
    DriverTask(
        id="gaming-launchers",
        title="Windows Gaming Tools (Lutris, Wine, Winetricks)",
        category="gaming",
        description=(
            "Installs Lutris game launcher along with Wine (64-bit) and Winetricks "
            "for running non-Steam Windows games and launchers."
        ),
        recommended=True,
        packages=(
            "lutris",
            "wine",
            "wine64",
            "winetricks",
        ),
        notes="Uses --no-install-recommends and audio guard to protect existing audio.",
    ),
    DriverTask(
        id="system-tools",
        title="Platform & GPU Monitoring Drivers/Tools",
        category="system",
        description=(
            "Installs intel-gpu-tools (intel_gpu_top), nvme-cli (WD NVMe diagnostics), "
            "lm-sensors, thermald, power-profiles-daemon, bolt, bluez, fwupd, "
            "intel-microcode, and iio-sensor-proxy."
        ),
        recommended=True,
        packages=(
            "intel-gpu-tools",
            "nvme-cli",
            "lm-sensors",
            "thermald",
            "power-profiles-daemon",
            "bolt",
            "bluez",
            "fwupd",
            "intel-microcode",
            "iio-sensor-proxy",
        ),
    ),
    DriverTask(
        id="gaming-base-verify",
        title="Verify Vulkan & Mesa 64/32-bit Core",
        category="gaming",
        description=(
            "Ensures libvulkan1, mesa-vulkan-drivers, libgl1-mesa-dri, and vulkan-tools "
            "are installed for both amd64 and i386."
        ),
        recommended=True,
        packages=(
            "libvulkan1",
            "libvulkan1:i386",
            "mesa-vulkan-drivers",
            "mesa-vulkan-drivers:i386",
            "libgl1-mesa-dri",
            "libgl1-mesa-dri:i386",
            "libglx-mesa0",
            "libglx-mesa0:i386",
            "libegl-mesa0",
            "libegl-mesa0:i386",
            "vulkan-tools",
        ),
        depends_on=("i386-arch",),
    ),
)

TASKS_BY_ID: dict[str, DriverTask] = {task.id: task for task in TASKS}

CATEGORY_LABELS: dict[str, str] = {
    "graphics": "Intel Graphics & Video",
    "compute": "Compute & NPU Access",
    "firmware": "Hardware Firmware",
    "gaming": "Gaming & Compatibility",
    "system": "Platform & Monitoring",
}


def resolve_task_order(task_ids: list[str] | tuple[str, ...]) -> list[DriverTask]:
    """Validate task IDs, expand dependencies, and return ordered unique DriverTasks."""
    seen: set[str] = set()
    ordered: list[DriverTask] = []

    def visit(tid: str) -> None:
        if tid in seen:
            return
        if tid not in TASKS_BY_ID:
            raise ValueError(f"Unknown task ID: {tid}")
        seen.add(tid)
        task = TASKS_BY_ID[tid]
        for dep in task.depends_on:
            visit(dep)
        ordered.append(task)

    for tid in task_ids:
        cleaned = tid.strip()
        if cleaned:
            visit(cleaned)

    return ordered


def recommended_task_ids() -> list[str]:
    """Return all task IDs marked recommended by default."""
    return [t.id for t in TASKS if t.recommended]
