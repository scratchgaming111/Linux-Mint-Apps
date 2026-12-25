#!/usr/bin/env python3
"""Lightweight LAN HTTP server reporting live Linux PC stats for Wear OS.

Serves CPU (total + per-core), RAM, swap, disk, network throughput + Wi-Fi link,
GPU clocks, battery (percent, charging, wattage, ETA, health, cycles, limit),
thermals, fan RPM, top processes (with RSS MB), and rolling history buffers.
Uses psutil when available (with /proc, /sys, and shutil fallbacks).
"""

from __future__ import annotations

import argparse
from collections import deque
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

try:
    import psutil  # type: ignore
except ImportError:
    psutil = None

SERVER_VERSION = 3
HISTORY_LIMIT = 30

_IW_SIGNAL_RE = re.compile(r"signal:\s*(-?\d+)\s*dBm")
_IW_RX_RATE_RE = re.compile(r"rx bitrate:\s*([\d.]+)\s*MBit/s")
_IW_TX_RATE_RE = re.compile(r"tx bitrate:\s*([\d.]+)\s*MBit/s")


def detect_lan_ip() -> str:
    """Best-effort detection of the primary LAN IPv4 address."""
    for target in ("1.1.1.1", "192.168.0.1"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect((target, 80))
                ip = sock.getsockname()[0]
                if ip and not ip.startswith("127."):
                    return ip
        except OSError:
            continue
    return "127.0.0.1"


def _read_int_file(path: Path) -> int | None:
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def _read_str_file(path: Path) -> str | None:
    try:
        val = path.read_text().strip()
        return val if val else None
    except OSError:
        return None


def read_battery_watts() -> float | None:
    """Read live battery power draw/charge rate in Watts from sysfs."""
    ps_dir = Path("/sys/class/power_supply")
    if not ps_dir.is_dir():
        return None
    for entry in sorted(ps_dir.iterdir()):
        if not entry.name.startswith("BAT"):
            continue
        power_uw = _read_int_file(entry / "power_now")
        if power_uw is not None and power_uw >= 0:
            return round(power_uw / 1_000_000.0, 2)
        current_ua = _read_int_file(entry / "current_now")
        voltage_uv = _read_int_file(entry / "voltage_now")
        if current_ua is not None and voltage_uv is not None and current_ua >= 0 and voltage_uv > 0:
            return round((current_ua * voltage_uv) / 1_000_000_000_000.0, 2)
    return None


def read_battery_meta() -> tuple[float | None, int | None, int | None]:
    """Return (battery_health_pct, cycle_count, charge_control_end_threshold)."""
    ps_dir = Path("/sys/class/power_supply")
    if not ps_dir.is_dir():
        return None, None, None
    for entry in sorted(ps_dir.iterdir()):
        if not entry.name.startswith("BAT"):
            continue
        health_pct: float | None = None
        full = _read_int_file(entry / "energy_full") or _read_int_file(entry / "charge_full")
        design = _read_int_file(entry / "energy_full_design") or _read_int_file(entry / "charge_full_design")
        if full is not None and design is not None and design > 0 and full > 0:
            health_pct = round(min(100.0, (full / design) * 100.0), 1)
        cycles = _read_int_file(entry / "cycle_count")
        if cycles is not None and cycles < 0:
            cycles = None
        limit = _read_int_file(entry / "charge_control_end_threshold")
        if limit is not None and not (1 <= limit <= 100):
            limit = None
        return health_pct, cycles, limit
    return None, None, None


def read_sys_battery() -> tuple[int | None, bool | None, str, int | None]:
    """Fallback battery reader using /sys/class/power_supply."""
    ps_dir = Path("/sys/class/power_supply")
    if not ps_dir.is_dir():
        return None, None, "Desktop", None

    ac_online: bool | None = None
    for entry in ps_dir.iterdir():
        supply_type = _read_str_file(entry / "type")
        online_raw = _read_str_file(entry / "online")
        if supply_type in ("Mains", "USB") and online_raw is not None:
            if online_raw == "1":
                ac_online = True
            elif ac_online is None:
                ac_online = False

    for entry in sorted(ps_dir.iterdir()):
        if not entry.name.startswith("BAT"):
            continue
        percent = _read_int_file(entry / "capacity")
        if percent is not None:
            status = _read_str_file(entry / "status") or "Unknown"
            plugged = ac_online if ac_online is not None else (status in ("Charging", "Full"))
            return max(0, min(100, percent)), plugged, status, None

    return None, ac_online, "AC Power" if ac_online else "Desktop", None


def read_battery() -> tuple[int | None, bool | None, str, float | None, int | None]:
    watts = read_battery_watts()
    if psutil is not None and hasattr(psutil, "sensors_battery"):
        try:
            bat = psutil.sensors_battery()
            if bat is not None:
                percent = max(0, min(100, int(round(bat.percent))))
                plugged = bool(bat.power_plugged) if bat.power_plugged is not None else None
                if plugged:
                    status = "Full" if percent >= 99 else "Charging"
                    time_left_min = None
                else:
                    status = "Discharging"
                    secs = bat.secsleft
                    time_left_min = int(secs // 60) if secs is not None and 0 < secs < 100 * 3600 else None
                return percent, plugged, status, watts, time_left_min
        except Exception:
            pass
    percent, plugged, status, time_left = read_sys_battery()
    return percent, plugged, status, watts, time_left


def read_gpu_freqs() -> tuple[int | None, int | None, int | None]:
    """Return (gpu_cur_freq_mhz, gpu_max_freq_mhz, gpu_act_freq_mhz) for Intel xe/i915."""
    drm_dir = Path("/sys/class/drm")
    if not drm_dir.is_dir():
        return None, None, None
    for card in sorted(drm_dir.glob("card[0-9]*")):
        # Intel xe driver layout
        xe_dir = card / "device" / "tile0" / "gt0" / "freq0"
        if xe_dir.is_dir():
            cur = _read_int_file(xe_dir / "cur_freq")
            mx = _read_int_file(xe_dir / "max_freq")
            act = _read_int_file(xe_dir / "act_freq")
            if cur is not None or mx is not None:
                return cur, mx, act
        # Intel legacy i915 layout
        cur = _read_int_file(card / "gt_cur_freq_mhz")
        mx = _read_int_file(card / "gt_max_freq_mhz")
        act = _read_int_file(card / "gt_act_freq_mhz")
        if cur is not None or mx is not None:
            return cur, mx, act
    return None, None, None


def read_temps() -> tuple[float | None, float | None, float | None]:
    """Return (cpu_temp_c, nvme_temp_c, wifi_temp_c)."""
    cpu_temp: float | None = None
    nvme_temp: float | None = None
    wifi_temp: float | None = None

    if psutil is not None and hasattr(psutil, "sensors_temperatures"):
        try:
            temps = psutil.sensors_temperatures() or {}
            # Prefer CPU package sensors over generic/Wi-Fi zones.
            for key in ("coretemp", "k10temp", "zenpower", "cpu_thermal"):
                entries = temps.get(key) or []
                for entry in entries:
                    label = (entry.label or "").lower()
                    if any(tag in label for tag in ("package", "tctl", "tdie", "cpu")):
                        if entry.current and 0 < entry.current < 150:
                            cpu_temp = round(float(entry.current), 1)
                            break
                if cpu_temp is None and entries:
                    val = entries[0].current
                    if val and 0 < val < 150:
                        cpu_temp = round(float(val), 1)
                if cpu_temp is not None:
                    break

            if cpu_temp is None:
                acpitz = temps.get("acpitz") or []
                if acpitz and acpitz[0].current and 0 < acpitz[0].current < 150:
                    cpu_temp = round(float(acpitz[0].current), 1)

            nvme_entries = temps.get("nvme") or []
            for entry in nvme_entries:
                if "composite" in (entry.label or "").lower() and entry.current and 0 < entry.current < 150:
                    nvme_temp = round(float(entry.current), 1)
                    break
            if nvme_temp is None and nvme_entries and nvme_entries[0].current:
                nvme_temp = round(float(nvme_entries[0].current), 1)

            for key, entries in temps.items():
                if key.startswith(("iwlwifi", "ath", "mt7", "rtw")) and entries:
                    val = entries[0].current
                    if val and 0 < val < 150:
                        wifi_temp = round(float(val), 1)
                        break
        except Exception:
            pass

    if cpu_temp is None:
        thermal_dir = Path("/sys/class/thermal")
        if thermal_dir.is_dir():
            for zone in sorted(thermal_dir.glob("thermal_zone*")):
                zone_type = (_read_str_file(zone / "type") or "").lower()
                if any(tag in zone_type for tag in ("x86_pkg", "cpu", "tctl", "core", "soc")):
                    raw = _read_int_file(zone / "temp")
                    if raw is not None:
                        c = raw / 1000.0 if raw > 200 else float(raw)
                        if 0 < c < 150:
                            cpu_temp = round(c, 1)
                            break

    return cpu_temp, nvme_temp, wifi_temp


def read_fan_rpm() -> int | None:
    if psutil is not None and hasattr(psutil, "sensors_fans"):
        try:
            fans = psutil.sensors_fans() or {}
            # Prefer vendor CPU fan entries first (e.g. asus cpu_fan), then acpi_fan.
            for key in ("asus", "thinkpad", "dell_smm", "hp", "coretemp", "acpi_fan"):
                entries = fans.get(key) or []
                for entry in entries:
                    if entry.current and entry.current > 0:
                        return int(round(entry.current))
            for entries in fans.values():
                for entry in entries:
                    if entry.current and entry.current > 0:
                        return int(round(entry.current))
        except Exception:
            pass
    return None


def parse_iw_link(output: str) -> tuple[int | None, float | None]:
    """Parse `iw dev <iface> link` output for (signal_dbm, bitrate_mbps)."""
    sig_match = _IW_SIGNAL_RE.search(output)
    signal_dbm = int(sig_match.group(1)) if sig_match else None
    rx_match = _IW_RX_RATE_RE.search(output)
    tx_match = _IW_TX_RATE_RE.search(output)
    bitrate_mbps: float | None = None
    if rx_match:
        bitrate_mbps = round(float(rx_match.group(1)), 1)
    elif tx_match:
        bitrate_mbps = round(float(tx_match.group(1)), 1)
    return signal_dbm, bitrate_mbps


def read_wifi_link(iface: str | None) -> tuple[int | None, float | None]:
    """Read current Wi-Fi signal (dBm) and bitrate (Mbps) via `iw` without scanning."""
    if not iface or not iface.startswith(("wl", "wifi", "wlan")):
        return None, None
    iw_bin = shutil.which("iw") or ("/usr/sbin/iw" if os.path.exists("/usr/sbin/iw") else None)
    if not iw_bin:
        return None, None
    try:
        proc = subprocess.run(
            [iw_bin, "dev", iface, "link"],
            capture_output=True,
            text=True,
            timeout=1.0,
            check=False,
        )
        if proc.returncode != 0 or "Not connected" in proc.stdout:
            return None, None
        return parse_iw_link(proc.stdout)
    except (OSError, subprocess.SubprocessError):
        return None, None


def _short_proc_name(name: str) -> str:
    cleaned = (name or "").strip()
    if len(cleaned) > 16:
        return cleaned[:15] + "…"
    return cleaned or "proc"


def _read_proc_mem() -> tuple[float, float, float]:
    info: dict[str, int] = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            parts = line.split()
            if len(parts) >= 2:
                info[parts[0].rstrip(":")] = int(parts[1])
        total_kb = info.get("MemTotal", 0)
        avail_kb = info.get("MemAvailable", info.get("MemFree", 0))
        used_kb = max(0, total_kb - avail_kb)
        pct = (used_kb / total_kb * 100.0) if total_kb > 0 else 0.0
        return round(used_kb / (1024 ** 2), 2), round(total_kb / (1024 ** 2), 2), round(pct, 1)
    except (OSError, ValueError):
        return 0.0, 0.0, 0.0


def _read_proc_stat_times() -> tuple[tuple[int, int] | None, list[tuple[int, int]]]:
    """Read (total_cpu, per_core_list) as (total_ticks, idle_ticks) from /proc/stat."""
    total: tuple[int, int] | None = None
    per_core: list[tuple[int, int]] = []
    try:
        for line in Path("/proc/stat").read_text().splitlines():
            if not line.startswith("cpu"):
                continue
            parts = line.split()
            label = parts[0]
            nums = [int(x) for x in parts[1:9]]
            if len(nums) < 4:
                continue
            idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
            tick_sum = sum(nums)
            if label == "cpu":
                total = (tick_sum, idle)
            elif label[3:].isdigit():
                per_core.append((tick_sum, idle))
    except (OSError, ValueError):
        pass
    return total, per_core


def _read_proc_net_dev() -> dict[str, tuple[int, int]]:
    out: dict[str, tuple[int, int]] = {}
    try:
        for line in Path("/proc/net/dev").read_text().splitlines()[2:]:
            if ":" not in line:
                continue
            iface, rest = line.split(":", 1)
            iface = iface.strip()
            if iface == "lo" or iface.startswith(("veth", "docker", "br-", "virbr")):
                continue
            fields = rest.split()
            if len(fields) >= 10:
                out[iface] = (int(fields[0]), int(fields[8]))
    except (OSError, ValueError):
        pass
    return out


def _read_proc_uptime() -> int:
    try:
        return int(float(Path("/proc/uptime").read_text().split()[0]))
    except (OSError, ValueError):
        return 0


def _read_disk_usage(path: str = "/") -> tuple[float, float, float, float]:
    """Return (used_gb, total_gb, free_gb, percent)."""
    try:
        d = shutil.disk_usage(path)
        pct = (d.used / d.total * 100.0) if d.total > 0 else 0.0
        return (
            round(d.used / (1024 ** 3), 1),
            round(d.total / (1024 ** 3), 1),
            round(d.free / (1024 ** 3), 1),
            round(pct, 1),
        )
    except OSError:
        return 0.0, 0.0, 0.0, 0.0


class StatsCollector:
    """Samples system stats in a background thread for instant HTTP replies."""

    def __init__(self, interval: float = 1.0, enable_wifi_link: bool = True) -> None:
        self._interval = max(0.5, interval)
        self._enable_wifi_link = enable_wifi_link
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._hostname = socket.gethostname()
        self._tick = 0
        self._last_net_ts: float | None = None
        self._last_net_io: dict[str, tuple[int, int]] = {}
        self._last_cpu_total: tuple[int, int] | None = None
        self._last_cpu_cores: list[tuple[int, int]] = []
        self._top_cpu: list[dict[str, Any]] = []
        self._top_mem: list[dict[str, Any]] = []
        self._cached_disk: tuple[float, float, float, float] = _read_disk_usage("/")
        self._cached_ip = detect_lan_ip()
        self._cached_bat_meta: tuple[float | None, int | None, int | None] = read_battery_meta()
        self._cached_wifi_link: tuple[int | None, float | None] = (None, None)

        # Rolling history ring buffers so newly-opened watches draw full sparklines immediately.
        self._cpu_history: deque[float] = deque(maxlen=HISTORY_LIMIT)
        self._ram_history: deque[float] = deque(maxlen=HISTORY_LIMIT)
        self._net_rx_history: deque[float] = deque(maxlen=HISTORY_LIMIT)
        self._net_tx_history: deque[float] = deque(maxlen=HISTORY_LIMIT)

        # Prime per-process CPU% deltas if psutil is available.
        if psutil is not None:
            try:
                for p in psutil.process_iter(["name"]):
                    try:
                        p.cpu_percent(interval=None)
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        continue
            except Exception:
                pass
        else:
            self._last_cpu_total, self._last_cpu_cores = _read_proc_stat_times()

        self._latest: dict[str, Any] = self._sample(initial=True)
        self._thread = threading.Thread(target=self._run, name="stats-sampler", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)

    def get(self, include_history: bool = False) -> dict[str, Any]:
        with self._lock:
            snap = dict(self._latest)
            if include_history:
                snap["cpu_history"] = list(self._cpu_history)
                snap["ram_history"] = list(self._ram_history)
                snap["net_rx_history"] = list(self._net_rx_history)
                snap["net_tx_history"] = list(self._net_tx_history)
            return snap

    def get_history(self) -> dict[str, Any]:
        with self._lock:
            return {
                "version": SERVER_VERSION,
                "cpu_history": list(self._cpu_history),
                "ram_history": list(self._ram_history),
                "net_rx_history": list(self._net_rx_history),
                "net_tx_history": list(self._net_tx_history),
            }

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            snapshot = self._sample(initial=False)
            with self._lock:
                self._latest = snapshot

    def _sample_network(self) -> tuple[str | None, int, int]:
        now = time.monotonic()
        current: dict[str, tuple[int, int]] = {}
        if psutil is not None:
            try:
                counters = psutil.net_io_counters(pernic=True) or {}
                for iface, io in counters.items():
                    if iface == "lo" or iface.startswith(("veth", "docker", "br-", "virbr")):
                        continue
                    current[iface] = (io.bytes_recv, io.bytes_sent)
            except Exception:
                current = _read_proc_net_dev()
        else:
            current = _read_proc_net_dev()

        best_iface: str | None = None
        best_rx = 0
        best_tx = 0
        if self._last_net_ts is not None and now > self._last_net_ts:
            dt = now - self._last_net_ts
            best_total = -1
            for iface, (rx, tx) in current.items():
                prev = self._last_net_io.get(iface)
                if prev is None:
                    continue
                d_rx = max(0, rx - prev[0])
                d_tx = max(0, tx - prev[1])
                total = d_rx + d_tx
                if total > best_total:
                    best_total = total
                    best_iface = iface
                    best_rx = int(d_rx / dt)
                    best_tx = int(d_tx / dt)
        if best_iface is None and current:
            best_iface = max(current.items(), key=lambda kv: kv[1][0] + kv[1][1])[0]

        self._last_net_ts = now
        self._last_net_io = current
        return best_iface, best_rx, best_tx

    def _sample_cpu_fallback(self) -> tuple[float, list[float]]:
        total, cores = _read_proc_stat_times()
        cpu_pct = 0.0
        per_core: list[float] = []
        if total is not None and self._last_cpu_total is not None:
            dt = total[0] - self._last_cpu_total[0]
            di = total[1] - self._last_cpu_total[1]
            if dt > 0:
                cpu_pct = max(0.0, min(100.0, (1.0 - di / dt) * 100.0))
        if cores and len(cores) == len(self._last_cpu_cores):
            for (t1, i1), (t0, i0) in zip(cores, self._last_cpu_cores):
                dt = t1 - t0
                di = i1 - i0
                per_core.append(round(max(0.0, min(100.0, (1.0 - di / dt) * 100.0)) if dt > 0 else 0.0, 1))
        self._last_cpu_total = total
        self._last_cpu_cores = cores
        return cpu_pct, per_core

    def _sample_top_processes(self) -> None:
        if psutil is None:
            return
        rows: list[tuple[str, float, float, float]] = []
        cores = max(1, psutil.cpu_count(logical=True) or 1)
        try:
            for proc in psutil.process_iter(["name", "cpu_percent", "memory_percent", "memory_info"]):
                try:
                    info = proc.info
                    name = _short_proc_name(info.get("name") or "")
                    cpu = float(info.get("cpu_percent") or 0.0) / cores
                    mem = float(info.get("memory_percent") or 0.0)
                    mem_info = info.get("memory_info")
                    rss_mb = (mem_info.rss / (1024 ** 2)) if mem_info is not None else 0.0
                    rows.append((name, cpu, mem, rss_mb))
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue
        except Exception:
            return

        # Merge duplicate process names (e.g. browser tabs/workers).
        merged: dict[str, list[float]] = {}
        for name, cpu, mem, rss_mb in rows:
            if name in merged:
                merged[name][0] += cpu
                merged[name][1] += mem
                merged[name][2] += rss_mb
            else:
                merged[name] = [cpu, mem, rss_mb]

        by_cpu = sorted(merged.items(), key=lambda kv: kv[1][0], reverse=True)[:3]
        by_mem = sorted(merged.items(), key=lambda kv: kv[1][1], reverse=True)[:3]
        self._top_cpu = [
            {
                "name": n,
                "cpu": round(min(100.0, v[0]), 1),
                "mem": round(min(100.0, v[1]), 1),
                "mem_mb": int(round(v[2])),
            }
            for n, v in by_cpu
        ]
        self._top_mem = [
            {
                "name": n,
                "cpu": round(min(100.0, v[0]), 1),
                "mem": round(min(100.0, v[1]), 1),
                "mem_mb": int(round(v[2])),
            }
            for n, v in by_mem
        ]

    def _sample(self, initial: bool) -> dict[str, Any]:
        self._tick += 1
        now = int(time.time())
        cpu_percent = 0.0
        cpu_per_core: list[float] = []
        cpu_cores = os.cpu_count() or 1
        cpu_freq_ghz: float | None = None
        ram_percent = 0.0
        ram_used_gb = 0.0
        ram_total_gb = 0.0
        swap_percent = 0.0
        uptime_seconds = 0
        process_count = 0

        if psutil is not None:
            per_core_raw = psutil.cpu_percent(interval=None if not initial else 0.12, percpu=True)
            cpu_per_core = [round(max(0.0, min(100.0, float(v))), 1) for v in per_core_raw]
            cpu_percent = sum(cpu_per_core) / len(cpu_per_core) if cpu_per_core else 0.0
            cpu_cores = len(cpu_per_core) or (psutil.cpu_count(logical=True) or cpu_cores)
            try:
                freq = psutil.cpu_freq()
                if freq and freq.current > 0:
                    cpu_freq_ghz = round(freq.current / 1000.0, 2)
            except Exception:
                pass
            mem = psutil.virtual_memory()
            ram_percent = float(mem.percent)
            ram_used_gb = round((mem.total - mem.available) / (1024 ** 3), 2)
            ram_total_gb = round(mem.total / (1024 ** 3), 2)
            try:
                swap_percent = round(float(psutil.swap_memory().percent), 1)
            except Exception:
                pass
            try:
                uptime_seconds = max(0, int(time.time() - psutil.boot_time()))
            except Exception:
                pass
            try:
                process_count = len(psutil.pids())
            except Exception:
                pass
            if initial or self._tick % 2 == 0:
                self._sample_top_processes()
        else:
            cpu_percent, cpu_per_core = self._sample_cpu_fallback()
            cpu_cores = len(cpu_per_core) or cpu_cores
            ram_used_gb, ram_total_gb, ram_percent = _read_proc_mem()
            uptime_seconds = _read_proc_uptime()

        if initial or self._tick % 10 == 0:
            self._cached_disk = _read_disk_usage("/")
            self._cached_ip = detect_lan_ip()
            self._cached_bat_meta = read_battery_meta()

        try:
            load1, load5, load15 = os.getloadavg()
            load_avg = [round(load1, 2), round(load5, 2), round(load15, 2)]
        except OSError:
            load_avg = [0.0, 0.0, 0.0]

        net_iface, net_rx_bps, net_tx_bps = self._sample_network()
        if self._enable_wifi_link and (initial or self._tick % 5 == 0):
            self._cached_wifi_link = read_wifi_link(net_iface)

        battery_percent, battery_plugged, battery_status, battery_watts, battery_eta_min = read_battery()
        battery_health_pct, battery_cycles, battery_charge_limit = self._cached_bat_meta
        cpu_temp_c, nvme_temp_c, wifi_temp_c = read_temps()
        fan_rpm = read_fan_rpm()
        gpu_freq_mhz, gpu_max_freq_mhz, gpu_act_freq_mhz = read_gpu_freqs()
        wifi_signal_dbm, wifi_bitrate_mbps = self._cached_wifi_link
        disk_used_gb, disk_total_gb, disk_free_gb, disk_percent = self._cached_disk

        cpu_rounded = round(max(0.0, min(100.0, cpu_percent)), 1)
        ram_rounded = round(max(0.0, min(100.0, ram_percent)), 1)

        with self._lock:
            self._cpu_history.append(cpu_rounded)
            self._ram_history.append(ram_rounded)
            self._net_rx_history.append(round(net_rx_bps / 1024.0, 1))
            self._net_tx_history.append(round(net_tx_bps / 1024.0, 1))

        return {
            "version": SERVER_VERSION,
            "hostname": self._hostname,
            "ip": self._cached_ip,
            "timestamp": now,
            "cpu_percent": cpu_rounded,
            "cpu_per_core": cpu_per_core,
            "cpu_cores": int(cpu_cores),
            "cpu_freq_ghz": cpu_freq_ghz,
            "cpu_temp_c": cpu_temp_c,
            "nvme_temp_c": nvme_temp_c,
            "wifi_temp_c": wifi_temp_c,
            "fan_rpm": fan_rpm,
            "gpu_freq_mhz": gpu_freq_mhz,
            "gpu_max_freq_mhz": gpu_max_freq_mhz,
            "gpu_act_freq_mhz": gpu_act_freq_mhz,
            "load_avg": load_avg,
            "ram_percent": ram_rounded,
            "ram_used_gb": ram_used_gb,
            "ram_total_gb": ram_total_gb,
            "swap_percent": swap_percent,
            "disk_percent": disk_percent,
            "disk_used_gb": disk_used_gb,
            "disk_total_gb": disk_total_gb,
            "disk_free_gb": disk_free_gb,
            "net_iface": net_iface,
            "net_rx_bps": net_rx_bps,
            "net_tx_bps": net_tx_bps,
            "wifi_signal_dbm": wifi_signal_dbm,
            "wifi_bitrate_mbps": wifi_bitrate_mbps,
            "battery_percent": battery_percent,
            "battery_plugged": battery_plugged,
            "battery_status": battery_status,
            "battery_watts": battery_watts,
            "battery_eta_min": battery_eta_min,
            "battery_health_pct": battery_health_pct,
            "battery_cycles": battery_cycles,
            "battery_charge_limit": battery_charge_limit,
            "process_count": process_count,
            "top_cpu": list(self._top_cpu),
            "top_mem": list(self._top_mem),
            "uptime_seconds": uptime_seconds,
        }


def make_handler(collector: StatsCollector) -> type[BaseHTTPRequestHandler]:
    class StatsHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_HEAD(self) -> None:  # noqa: N802
            self._handle_request(send_body=False)

        def do_GET(self) -> None:  # noqa: N802
            self._handle_request(send_body=True)

        def _handle_request(self, send_body: bool) -> None:
            parsed = urlsplit(self.path)
            path = parsed.path.rstrip("/") or "/"
            query = parse_qs(parsed.query)
            if path in ("/", "/stats"):
                want_history = query.get("history", ["0"])[0] in ("1", "true", "yes")
                self._send_json(200, collector.get(include_history=want_history), send_body=send_body)
            elif path == "/history":
                self._send_json(200, collector.get_history(), send_body=send_body)
            elif path == "/health":
                self._send_json(
                    200,
                    {"ok": True, "version": SERVER_VERSION, "hostname": socket.gethostname()},
                    send_body=send_body,
                )
            else:
                self._send_json(404, {"error": "not_found"}, send_body=send_body)

        def _send_json(self, code: int, payload: dict[str, Any], send_body: bool = True) -> None:
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if send_body:
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, TimeoutError):
                    pass

        def log_message(self, fmt: str, *args: Any) -> None:
            return

    return StatsHandler


class ReusableHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> int:
    parser = argparse.ArgumentParser(description="PC Stats companion server for Wear OS")
    parser.add_argument("--host", default="0.0.0.0", help="Bind address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8765, help="Port to listen on (default: 8765)")
    parser.add_argument("--interval", type=float, default=1.0, help="Sample interval in seconds")
    parser.add_argument("--no-wifi-link", action="store_true", help="Disable `iw` Wi-Fi signal/bitrate polling")
    args = parser.parse_args()

    collector = StatsCollector(interval=args.interval, enable_wifi_link=not args.no_wifi_link)
    collector.start()

    server = ReusableHTTPServer((args.host, args.port), make_handler(collector))
    lan_ip = detect_lan_ip()
    print(f"PC Stats server v{SERVER_VERSION} listening on http://{args.host}:{args.port}", flush=True)
    print(f"LAN endpoint: http://{lan_ip}:{args.port}/stats", flush=True)
    print(f"History:      http://{lan_ip}:{args.port}/history", flush=True)
    print(f"Health check: http://{lan_ip}:{args.port}/health", flush=True)

    def _shutdown(_sig: int, _frame: Any) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    try:
        server.serve_forever()
    finally:
        server.server_close()
        collector.stop()
        print("PC Stats server stopped.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
