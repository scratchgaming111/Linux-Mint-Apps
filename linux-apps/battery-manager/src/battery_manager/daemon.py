"""Background telemetry logger, power-profile automation, and notification daemon."""

from __future__ import annotations

import shutil
import signal
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .config import AppConfig
from .controller import set_power_profile
from .storage import BatteryStorage
from .sysfs import DEFAULT_POWER_SUPPLY_PATH, PowerSnapshot, read_power_snapshot

NotifierFn = Callable[[str, str, str], None]


def send_desktop_notification(title: str, body: str, urgency: str = "normal") -> None:
    """Send a desktop notification via notify-send if available."""
    if not shutil.which("notify-send"):
        return
    try:
        subprocess.run(
            [
                "notify-send",
                "--app-name=Battery Health Manager",
                f"--urgency={urgency}",
                "--icon=battery-manager",
                title,
                body,
            ],
            capture_output=True,
            timeout=3,
            check=False,
        )
    except OSError:
        pass


@dataclass
class DaemonState:
    last_ac_online: bool | None = None
    low_battery_notified: bool = False
    charge_target_notified: bool = False
    high_power_notified: bool = False
    last_health_percent: float | None = None
    ticks: int = 0


class BatteryDaemon:
    """Polls sysfs telemetry, persists history, and executes automation rules."""

    def __init__(
        self,
        storage: BatteryStorage | None = None,
        config_path: Path | None = None,
        power_supply_root: Path = DEFAULT_POWER_SUPPLY_PATH,
        notifier: NotifierFn = send_desktop_notification,
        profile_setter: Callable[[str], object] = set_power_profile,
    ) -> None:
        self.storage = storage or BatteryStorage()
        self.config_path = config_path
        self.power_supply_root = power_supply_root
        self.notifier = notifier
        self.profile_setter = profile_setter
        self.state = DaemonState()
        self._running = False

    def step_once(self) -> PowerSnapshot:
        """Execute a single monitoring tick and return the captured PowerSnapshot."""
        cfg = AppConfig.load(self.config_path)
        snapshot = read_power_snapshot(self.power_supply_root, preferred_battery=cfg.preferred_battery)
        self.storage.record_snapshot(snapshot)
        self.state.ticks += 1

        if self.state.ticks % 720 == 0:
            self.storage.prune_old_samples(cfg.retention_days)

        bat = snapshot.primary_battery

        # Handle AC connect / disconnect transitions
        if snapshot.ac_online is not None and self.state.last_ac_online is not None:
            if snapshot.ac_online != self.state.last_ac_online:
                state_label = "connected" if snapshot.ac_online else "disconnected"
                cap = bat.capacity_percent if bat else None
                self.storage.record_event(
                    "ac_transition",
                    f"AC power {state_label}",
                    {"ac_online": snapshot.ac_online, "capacity_percent": cap},
                )
                if snapshot.ac_online:
                    self.state.low_battery_notified = False
                else:
                    self.state.charge_target_notified = False

                if cfg.auto_switch_power_profile:
                    target_profile = cfg.ac_power_profile if snapshot.ac_online else cfg.battery_power_profile
                    self.profile_setter(target_profile)
                    self.storage.record_event(
                        "profile_switch",
                        f"Auto-switched power profile to {target_profile}",
                        {"profile": target_profile, "ac_online": snapshot.ac_online},
                    )

        if snapshot.ac_online is not None:
            self.state.last_ac_online = snapshot.ac_online

        if bat is not None:
            # Record notable health change
            if (
                bat.health_percent is not None
                and self.state.last_health_percent is not None
                and abs(bat.health_percent - self.state.last_health_percent) >= 0.5
            ):
                self.storage.record_event(
                    "health_change",
                    f"Battery health updated to {bat.health_percent:.1f}%",
                    {
                        "previous": self.state.last_health_percent,
                        "current": bat.health_percent,
                        "cycle_count": bat.cycle_count,
                    },
                )
            if bat.health_percent is not None:
                self.state.last_health_percent = bat.health_percent

            # Low battery alert
            is_discharging = bat.status.lower() == "discharging" or snapshot.ac_online is False
            if cfg.notify_low_battery and is_discharging and bat.capacity_percent <= cfg.low_battery_percent:
                if not self.state.low_battery_notified:
                    self.notifier(
                        f"Low Battery ({bat.capacity_percent}%)",
                        f"Battery is at {bat.capacity_percent}%. Plug in charger to avoid deep discharge.",
                        "critical",
                    )
                    self.storage.record_event(
                        "alert_low_battery",
                        f"Low battery alert at {bat.capacity_percent}%",
                        {"capacity_percent": bat.capacity_percent},
                    )
                    self.state.low_battery_notified = True
            elif bat.capacity_percent > cfg.low_battery_percent + 5:
                self.state.low_battery_notified = False

            # Charge target alert
            is_charging = bat.status.lower() in {"charging", "full"} and snapshot.ac_online is True
            if (
                cfg.notify_charge_target
                and is_charging
                and bat.capacity_percent >= cfg.charge_target_notify_percent
                and (not bat.threshold_supported or (bat.charge_end_threshold or 100) > cfg.charge_target_notify_percent)
            ):
                if not self.state.charge_target_notified:
                    self.notifier(
                        f"Charge Target Reached ({bat.capacity_percent}%)",
                        f"Battery reached {bat.capacity_percent}%. Unplugging now helps preserve long-term cell health.",
                        "normal",
                    )
                    self.storage.record_event(
                        "alert_charge_target",
                        f"Charge target reached at {bat.capacity_percent}%",
                        {"capacity_percent": bat.capacity_percent},
                    )
                    self.state.charge_target_notified = True
            elif bat.capacity_percent < cfg.charge_target_notify_percent - 5:
                self.state.charge_target_notified = False

            # High power draw alert
            if cfg.notify_high_power and bat.power_watts is not None and bat.power_watts >= cfg.high_power_watts:
                if not self.state.high_power_notified:
                    self.notifier(
                        f"High Power Draw ({bat.power_watts:.1f} W)",
                        f"Battery power rate reached {bat.power_watts:.1f} W.",
                        "normal",
                    )
                    self.state.high_power_notified = True
            elif bat.power_watts is not None and bat.power_watts < cfg.high_power_watts * 0.8:
                self.state.high_power_notified = False

        return snapshot

    def run_forever(self) -> int:
        """Run the polling loop until SIGTERM or SIGINT."""
        self._running = True

        def _stop(_signum: int, _frame: object) -> None:
            self._running = False

        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGINT, _stop)

        while self._running:
            try:
                self.step_once()
            except Exception:
                # Keep daemon resilient across transient sysfs or DB errors
                pass
            cfg = AppConfig.load(self.config_path)
            slept = 0
            while self._running and slept < cfg.poll_interval_seconds:
                time.sleep(1)
                slept += 1
        return 0
