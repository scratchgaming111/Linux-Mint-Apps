#!/usr/bin/env python3
"""Lightweight LAN HTTP server reporting live Linux PC stats for Wear OS.

Serves CPU (total + per-core), RAM, swap, disk, network throughput, battery
(percent, charging, wattage, ETA), thermals, fan RPM, and top processes.
Uses psutil when available (with /proc and /sys fallbacks) and Python stdlib.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

try:
    import psutil  # type: ignore
except ImportError:
    psutil = None

SERVER_VERSION = 2


def detect_lan_ip() -> str:
    """Best-effort detection of the primary LAN IPv4 address."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.168.0.1", 80))
            return sock.getsockname()[0]
    except OSError:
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
                    time_left_min = int(secs // 60) if secs is not None and secs > 0 and secs < 100 * 3600 else None
                return percent, plugged, status, watts, time_left_min
        except Exception:
            pass
    percent, plugged, status, time_left = read_sys_battery()
    return percent, plugged, status, watts, time_left


def read_temps() -> tuple[float | None, float | None]:
    """Return (cpu_temp_c, nvme_temp_c)."""
    cpu_temp: float | None = None
    nvme_temp: float | None = None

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

    return cpu_temp, nvme_temp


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


def _read_proc_uptime() -> int:
    try:
        return int(float(Path("/proc/uptime").read_text().split()[0]))
    except (OSError, ValueError):
        return 0


class StatsCollector:
    """Samples system stats in a background thread for instant HTTP replies."""

    def __init__(self, interval: float = 1.0) -> None:
        self._interval = max(0.5, interval)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._hostname = socket.gethostname()
        self._tick = 0
        self._last_net_ts: float | None = None
        self._last_net_io: dict[str, tuple[int, int]] = {}
        self._top_cpu: list[dict[str, Any]] = []
        self._top_mem: list[dict[str, Any]] = []
        self._cached_disk: tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._cached_ip = detect_lan_ip()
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
        self._latest: dict[str, Any] = self._sample(initial=True)
        self._thread = threading.Thread(target=self._run, name="stats-sampler", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)

    def get(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._latest)

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            snapshot = self._sample(initial=False)
            with self._lock:
                self._latest = snapshot

    def _sample_network(self) -> tuple[str | None, int, int]:
        if psutil is None:
            return None, 0, 0
        now = time.monotonic()
        try:
            counters = psutil.net_io_counters(pernic=True) or {}
        except Exception:
            return None, 0, 0

        current: dict[str, tuple[int, int]] = {}
        for iface, io in counters.items():
            if iface == "lo" or iface.startswith(("veth", "docker", "br-", "virbr")):
                continue
            current[iface] = (io.bytes_recv, io.bytes_sent)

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
        elif current:
            best_iface = max(current.items(), key=lambda kv: kv[1][0] + kv[1][1])[0]

        self._last_net_ts = now
        self._last_net_io = current
        return best_iface, best_rx, best_tx

    def _sample_top_processes(self) -> None:
        if psutil is None:
            return
        rows: list[tuple[str, float, float]] = []
        cores = max(1, psutil.cpu_count(logical=True) or 1)
        try:
            for proc in psutil.process_iter(["name", "cpu_percent", "memory_percent"]):
                try:
                    info = proc.info
                    name = _short_proc_name(info.get("name") or "")
                    cpu = float(info.get("cpu_percent") or 0.0) / cores
                    mem = float(info.get("memory_percent") or 0.0)
                    rows.append((name, cpu, mem))
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue
        except Exception:
            return

        # Merge duplicate process names (e.g. browser tabs/workers).
        merged: dict[str, list[float]] = {}
        for name, cpu, mem in rows:
            if name in merged:
                merged[name][0] += cpu
                merged[name][1] += mem
            else:
                merged[name] = [cpu, mem]

        by_cpu = sorted(merged.items(), key=lambda kv: kv[1][0], reverse=True)[:3]
        by_mem = sorted(merged.items(), key=lambda kv: kv[1][1], reverse=True)[:3]
        self._top_cpu = [
            {"name": n, "cpu": round(min(100.0, v[0]), 1), "mem": round(min(100.0, v[1]), 1)}
            for n, v in by_cpu
        ]
        self._top_mem = [
            {"name": n, "cpu": round(min(100.0, v[0]), 1), "mem": round(min(100.0, v[1]), 1)}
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
            if initial or self._tick % 10 == 0:
                try:
                    d = psutil.disk_usage("/")
                    self._cached_disk = (
                        round(d.used / (1024 ** 3), 1),
                        round(d.total / (1024 ** 3), 1),
                        round(float(d.percent), 1),
                    )
                except Exception:
                    pass
                self._cached_ip = detect_lan_ip()
            if initial or self._tick % 2 == 0:
                self._sample_top_processes()
        else:
            ram_used_gb, ram_total_gb, ram_percent = _read_proc_mem()
            uptime_seconds = _read_proc_uptime()

        try:
            load1, load5, load15 = os.getloadavg()
            load_avg = [round(load1, 2), round(load5, 2), round(load15, 2)]
        except OSError:
            load_avg = [0.0, 0.0, 0.0]

        net_iface, net_rx_bps, net_tx_bps = self._sample_network()
        battery_percent, battery_plugged, battery_status, battery_watts, battery_eta_min = read_battery()
        cpu_temp_c, nvme_temp_c = read_temps()
        fan_rpm = read_fan_rpm()
        disk_used_gb, disk_total_gb, disk_percent = self._cached_disk

        return {
            "version": SERVER_VERSION,
            "hostname": self._hostname,
            "ip": self._cached_ip,
            "timestamp": now,
            "cpu_percent": round(max(0.0, min(100.0, cpu_percent)), 1),
            "cpu_per_core": cpu_per_core,
            "cpu_cores": int(cpu_cores),
            "cpu_freq_ghz": cpu_freq_ghz,
            "cpu_temp_c": cpu_temp_c,
            "nvme_temp_c": nvme_temp_c,
            "fan_rpm": fan_rpm,
            "load_avg": load_avg,
            "ram_percent": round(max(0.0, min(100.0, ram_percent)), 1),
            "ram_used_gb": ram_used_gb,
            "ram_total_gb": ram_total_gb,
            "swap_percent": swap_percent,
            "disk_percent": disk_percent,
            "disk_used_gb": disk_used_gb,
            "disk_total_gb": disk_total_gb,
            "net_iface": net_iface,
            "net_rx_bps": net_rx_bps,
            "net_tx_bps": net_tx_bps,
            "battery_percent": battery_percent,
            "battery_plugged": battery_plugged,
            "battery_status": battery_status,
            "battery_watts": battery_watts,
            "battery_eta_min": battery_eta_min,
            "process_count": process_count,
            "top_cpu": list(self._top_cpu),
            "top_mem": list(self._top_mem),
            "uptime_seconds": uptime_seconds,
        }


def make_handler(collector: StatsCollector) -> type[BaseHTTPRequestHandler]:
    class StatsHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0].rstrip("/") or "/"
            if path in ("/", "/stats"):
                self._send_json(200, collector.get())
            elif path == "/health":
                self._send_json(200, {"ok": True, "version": SERVER_VERSION, "hostname": socket.gethostname()})
            else:
                self._send_json(404, {"error": "not_found"})

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except BrokenPipeError:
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
    args = parser.parse_args()

    collector = StatsCollector(interval=args.interval)
    collector.start()

    server = ReusableHTTPServer((args.host, args.port), make_handler(collector))
    lan_ip = detect_lan_ip()
    print(f"PC Stats server v{SERVER_VERSION} listening on http://{args.host}:{args.port}", flush=True)
    print(f"LAN endpoint: http://{lan_ip}:{args.port}/stats", flush=True)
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
