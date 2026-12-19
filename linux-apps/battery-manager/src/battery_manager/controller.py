"""Hardware control (charge thresholds, power profiles) and health recommendations."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import DEFAULT_MAX_THRESHOLD, DEFAULT_MIN_THRESHOLD, clamp_threshold
from .helper import BATTERY_NAME_RE, ETC_CONFIG_PATH, apply_threshold_sysfs
from .sysfs import DEFAULT_POWER_SUPPLY_PATH, BatteryInfo

INSTALLED_HELPER_PATH = Path("/usr/lib/battery-manager/battery-manager-helper")
SYSTEM_AUTOSTART_DESKTOP = Path("/etc/xdg/autostart/battery-manager.desktop")
AUTOSTART_DESKTOP_FILENAME = "battery-manager.desktop"


def get_user_autostart_dir() -> Path:
    """Return the user's XDG autostart directory."""
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config) if xdg_config else Path.home() / ".config"
    return base / "autostart"


def is_gui_autostart_enabled(
    user_autostart_dir: Path | None = None,
    system_desktop_path: Path = SYSTEM_AUTOSTART_DESKTOP,
) -> bool:
    """Return True if Battery Health Manager tray autostart is active for the current user."""
    user_dir = user_autostart_dir or get_user_autostart_dir()
    user_desktop = user_dir / AUTOSTART_DESKTOP_FILENAME
    if user_desktop.exists():
        try:
            hidden = False
            enabled = True
            for line in user_desktop.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if "=" not in stripped or stripped.startswith("#"):
                    continue
                key, val = stripped.split("=", 1)
                key_l = key.strip().lower()
                val_l = val.strip().lower()
                if key_l == "hidden":
                    hidden = val_l == "true"
                elif key_l == "x-gnome-autostart-enabled":
                    enabled = val_l != "false"
            return (not hidden) and enabled
        except OSError:
            return False
    return system_desktop_path.exists()


def set_gui_autostart_enabled(
    enabled: bool,
    user_autostart_dir: Path | None = None,
    system_desktop_path: Path = SYSTEM_AUTOSTART_DESKTOP,
) -> Path | None:
    """Enable or disable XDG login autostart for the Battery Health Manager tray app."""
    user_dir = user_autostart_dir or get_user_autostart_dir()
    user_desktop = user_dir / AUTOSTART_DESKTOP_FILENAME

    if enabled:
        if system_desktop_path.exists():
            if user_desktop.exists():
                user_desktop.unlink()
            return system_desktop_path
        user_dir.mkdir(parents=True, exist_ok=True)
        exec_cmd = "/usr/bin/battery-manager --tray" if Path("/usr/bin/battery-manager").exists() else "battery-manager --tray"
        content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Battery Health Manager\n"
            "GenericName=Battery Health & Charge Limit Manager\n"
            "Comment=Starts Battery Health Manager in the system tray on login\n"
            f"Exec={exec_cmd}\n"
            "Icon=battery-manager\n"
            "Terminal=false\n"
            "Categories=System;Utility;\n"
            "X-GNOME-Autostart-enabled=true\n"
            "X-GNOME-Autostart-Delay=3\n"
            "X-MATE-Autostart-Delay=3\n"
            "StartupNotify=false\n"
        )
        user_desktop.write_text(content, encoding="utf-8")
        return user_desktop

    if system_desktop_path.exists():
        user_dir.mkdir(parents=True, exist_ok=True)
        content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Battery Health Manager\n"
            "Hidden=true\n"
            "X-GNOME-Autostart-enabled=false\n"
        )
        user_desktop.write_text(content, encoding="utf-8")
        return user_desktop

    if user_desktop.exists():
        user_desktop.unlink()
    return None


@dataclass
class ActionResult:
    ok: bool
    message: str


@dataclass
class HealthRecommendation:
    severity: str  # "good", "info", "warning"
    title: str
    detail: str


@dataclass
class PowerProfileState:
    available: bool
    active: str | None
    profiles: list[str]


def get_power_profile_state() -> PowerProfileState:
    """Query powerprofilesctl for available and active system power profiles."""
    if not shutil.which("powerprofilesctl"):
        return PowerProfileState(available=False, active=None, profiles=[])
    try:
        list_proc = subprocess.run(
            ["powerprofilesctl", "list"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        get_proc = subprocess.run(
            ["powerprofilesctl", "get"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except OSError:
        return PowerProfileState(available=False, active=None, profiles=[])

    if list_proc.returncode != 0:
        return PowerProfileState(available=False, active=None, profiles=[])

    profiles: list[str] = []
    for line in list_proc.stdout.splitlines():
        stripped = line.strip()
        if stripped.startswith("*"):
            stripped = stripped[1:].strip()
        if stripped.endswith(":") and not stripped.startswith(("CpuDriver", "PlatformDriver", "Degraded")):
            name = stripped[:-1].strip()
            if name and name not in profiles:
                profiles.append(name)

    active = get_proc.stdout.strip() if get_proc.returncode == 0 else None
    return PowerProfileState(available=bool(profiles), active=active or None, profiles=profiles)


def set_power_profile(profile: str) -> ActionResult:
    """Switch the active power profile via powerprofilesctl."""
    if not shutil.which("powerprofilesctl"):
        return ActionResult(False, "powerprofilesctl is not installed on this system.")
    if profile not in {"power-saver", "balanced", "performance"}:
        return ActionResult(False, f"Unsupported power profile: {profile}")
    try:
        proc = subprocess.run(
            ["powerprofilesctl", "set", profile],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except OSError as exc:
        return ActionResult(False, f"Failed to run powerprofilesctl: {exc}")
    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip() or "unknown error"
        return ActionResult(False, f"Failed to set power profile: {err}")
    return ActionResult(True, f"Power profile switched to {profile}.")


def build_threshold_command(
    battery_name: str,
    threshold: int,
    persist: bool = True,
    installed_helper: Path = INSTALLED_HELPER_PATH,
) -> list[str]:
    """Build the command list used to elevate and apply a charge threshold."""
    if not BATTERY_NAME_RE.match(battery_name):
        raise ValueError(f"Invalid battery name: {battery_name!r}")
    value = clamp_threshold(threshold, DEFAULT_MIN_THRESHOLD, DEFAULT_MAX_THRESHOLD)
    if installed_helper.exists():
        cmd = [str(installed_helper), "set-threshold", "--battery", battery_name, "--value", str(value)]
    else:
        src_root = str(Path(__file__).resolve().parent.parent)
        cmd = [
            "env",
            f"PYTHONPATH={src_root}",
            "python3",
            "-m",
            "battery_manager.helper",
            "set-threshold",
            "--battery",
            battery_name,
            "--value",
            str(value),
        ]
    if not persist:
        cmd.append("--no-persist")
    return cmd


def set_charge_threshold(
    battery_name: str,
    threshold: int,
    persist: bool = True,
    sysfs_root: Path = DEFAULT_POWER_SUPPLY_PATH,
    etc_config_path: Path = ETC_CONFIG_PATH,
) -> ActionResult:
    """Apply charge_control_end_threshold directly if permitted, otherwise via pkexec."""
    if not BATTERY_NAME_RE.match(battery_name):
        return ActionResult(False, f"Invalid battery name: {battery_name}")
    value = clamp_threshold(threshold, DEFAULT_MIN_THRESHOLD, DEFAULT_MAX_THRESHOLD)
    target = sysfs_root / battery_name / "charge_control_end_threshold"
    if not target.exists():
        return ActionResult(False, f"Charge limit control is not exposed by kernel for {battery_name}.")

    can_direct = os.geteuid() == 0 or (os.access(target, os.W_OK) and (not persist or os.access(etc_config_path.parent, os.W_OK)))
    if can_direct:
        try:
            apply_threshold_sysfs(
                battery_name,
                value,
                persist=persist,
                sysfs_root=sysfs_root,
                etc_config_path=etc_config_path,
            )
            return ActionResult(True, f"Charge limit set to {value}% on {battery_name}.")
        except OSError as exc:
            return ActionResult(False, f"Failed writing {target}: {exc}")

    if not shutil.which("pkexec"):
        return ActionResult(False, "pkexec is unavailable and root privileges are required to write sysfs.")

    cmd = ["pkexec", *build_threshold_command(battery_name, value, persist=persist)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return ActionResult(False, f"Authorization failed or timed out: {exc}")

    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip() or f"exit code {proc.returncode}"
        if proc.returncode in (126, 127):
            return ActionResult(False, "Authorization was cancelled or dismissed.")
        return ActionResult(False, f"Failed to apply threshold: {err}")
    return ActionResult(True, f"Charge limit set to {value}% on {battery_name}.")


def is_boot_persistence_configured(etc_config_path: Path = ETC_CONFIG_PATH) -> tuple[bool, int | None]:
    """Check if /etc/battery-manager/threshold.conf exists and return (exists, threshold)."""
    if not etc_config_path.exists():
        return (False, None)
    try:
        import json

        data = json.loads(etc_config_path.read_text(encoding="utf-8"))
        return (True, int(data.get("threshold")))
    except Exception:
        return (False, None)


def evaluate_health_recommendations(battery: BatteryInfo | None, ac_online: bool | None = None) -> list[HealthRecommendation]:
    """Generate practical battery longevity recommendations from live hardware state."""
    if battery is None:
        return [
            HealthRecommendation(
                severity="warning",
                title="No system battery detected",
                detail="No primary laptop battery was found under /sys/class/power_supply.",
            )
        ]

    recs: list[HealthRecommendation] = []

    if battery.threshold_supported:
        if battery.charge_end_threshold is not None and battery.charge_end_threshold >= 95:
            recs.append(
                HealthRecommendation(
                    severity="info",
                    title="Enable an 80% daily charge limit",
                    detail=(
                        f"Your current limit is {battery.charge_end_threshold}%. Keeping a lithium-ion battery "
                        "at 100% on AC accelerates capacity fade; 80% (or 60% when docked) can noticeably slow wear."
                    ),
                )
            )
        elif battery.charge_end_threshold is not None and battery.charge_end_threshold <= 80:
            recs.append(
                HealthRecommendation(
                    severity="good",
                    title=f"Charge limit active ({battery.charge_end_threshold}%)",
                    detail="Your hardware charge limiter is actively protecting the cells from high-voltage dwell stress.",
                )
            )
    else:
        recs.append(
            HealthRecommendation(
                severity="info",
                title="Hardware charge threshold not exposed",
                detail=(
                    "Your kernel driver does not expose charge_control_end_threshold. Use charge-target alerts "
                    "in Automation to remind you to unplug around 80–85%."
                ),
            )
        )

    if battery.health_percent is not None:
        if battery.health_percent >= 90.0:
            recs.append(
                HealthRecommendation(
                    severity="good",
                    title=f"Battery health is strong ({battery.health_percent:.1f}%)",
                    detail=f"Full charge capacity is {battery.energy_full_wh:.2f} Wh out of {battery.energy_full_design_wh:.2f} Wh design.",
                )
            )
        elif battery.health_percent >= 78.0:
            recs.append(
                HealthRecommendation(
                    severity="info",
                    title=f"Moderate normal wear ({battery.health_percent:.1f}% health)",
                    detail=(
                        f"Capacity has worn by {battery.wear_percent:.1f}% over "
                        f"{battery.cycle_count if battery.cycle_count is not None else 'recorded'} cycles. "
                        "Limiting top-off to 80% and avoiding deep discharges below 15% helps preserve remaining capacity."
                    ),
                )
            )
        else:
            recs.append(
                HealthRecommendation(
                    severity="warning",
                    title=f"Significant battery wear ({battery.health_percent:.1f}% health)",
                    detail=(
                        f"Remaining full capacity is {battery.energy_full_wh:.2f} Wh vs {battery.energy_full_design_wh:.2f} Wh design. "
                        "Consider recalibrating once (full discharge to ~10% then full charge) or planning a replacement."
                    ),
                )
            )

    if battery.temperature_c is not None and battery.temperature_c >= 42.0:
        recs.append(
            HealthRecommendation(
                severity="warning",
                title=f"Elevated battery temperature ({battery.temperature_c:.1f}°C)",
                detail="High heat accelerates lithium-ion degradation. Ensure vents are unobstructed and consider switching to Balanced or Power Saver.",
            )
        )

    if ac_online is False and battery.capacity_percent <= 15:
        recs.append(
            HealthRecommendation(
                severity="warning",
                title=f"Low state of charge ({battery.capacity_percent}%)",
                detail="Frequent deep discharges below 10–15% increase cell wear. Plug in soon when convenient.",
            )
        )

    return recs
