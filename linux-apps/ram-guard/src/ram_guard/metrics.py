"""System memory, GPU pool, and process metrics collection from /proc and /sys."""

from __future__ import annotations

import os
import platform
import subprocess
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

MEMINFO_PATH = Path("/proc/meminfo")
PROC_DIR = Path("/proc")
TTM_POOL_PATH = Path("/sys/kernel/debug/ttm/page_pool")
AUTOSTART_DIR = Path.home() / ".config" / "autostart"

PROTECTED_COMMS = {
    "systemd",
    "init",
    "Xorg",
    "Xwayland",
    "cinnamon",
    "cinnamon-sessio",
    "gnome-shell",
    "dbus-daemon",
    "dbus-broker",
    "lightdm",
    "gdm",
    "NetworkManager",
    "systemd-journal",
    "systemd-logind",
    "systemd-udevd",
    "pulseaudio",
    "pipewire",
    "wireplumber",
}


@dataclass
class MemorySnapshot:
    total_kb: int = 0
    free_kb: int = 0
    available_kb: int = 0
    buffers_kb: int = 0
    cached_kb: int = 0
    sreclaimable_kb: int = 0
    shmem_kb: int = 0
    swap_total_kb: int = 0
    swap_free_kb: int = 0
    gpu_active_kb: int = 0
    gpu_reclaim_kb: int = 0
    anon_pages_kb: int = 0
    slab_kb: int = 0

    @property
    def used_kb(self) -> int:
        # Matches modern free(1): total - available
        if self.total_kb <= 0:
            return 0
        return max(0, self.total_kb - self.available_kb)

    @property
    def cache_total_kb(self) -> int:
        return self.buffers_kb + self.cached_kb + self.sreclaimable_kb

    @property
    def swap_used_kb(self) -> int:
        return max(0, self.swap_total_kb - self.swap_free_kb)

    @property
    def used_pct(self) -> float:
        return (self.used_kb / self.total_kb * 100.0) if self.total_kb else 0.0

    @property
    def available_pct(self) -> float:
        return (self.available_kb / self.total_kb * 100.0) if self.total_kb else 0.0

    @property
    def swap_pct(self) -> float:
        return (self.swap_used_kb / self.swap_total_kb * 100.0) if self.swap_total_kb else 0.0

    @property
    def apps_est_kb(self) -> int:
        # Non-cache, non-GPU-reclaim used portion for stacked bar clarity
        val = self.total_kb - self.free_kb - self.cache_total_kb - self.gpu_reclaim_kb
        return max(0, val)


@dataclass
class ProcessEntry:
    pid: int
    name: str
    user: str
    rss_kb: int
    cmdline: str
    mem_pct: float = 0.0
    count: int = 1
    pids: List[int] = field(default_factory=list)
    protected: bool = False


def parse_meminfo(text: str) -> MemorySnapshot:
    values: Dict[str, int] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        parts = rest.strip().split()
        if parts and parts[0].isdigit():
            values[key.strip()] = int(parts[0])

    return MemorySnapshot(
        total_kb=values.get("MemTotal", 0),
        free_kb=values.get("MemFree", 0),
        available_kb=values.get("MemAvailable", 0),
        buffers_kb=values.get("Buffers", 0),
        cached_kb=values.get("Cached", 0),
        sreclaimable_kb=values.get("SReclaimable", 0),
        shmem_kb=values.get("Shmem", 0),
        swap_total_kb=values.get("SwapTotal", 0),
        swap_free_kb=values.get("SwapFree", 0),
        gpu_active_kb=values.get("GPUActive", 0),
        gpu_reclaim_kb=values.get("GPUReclaim", 0),
        anon_pages_kb=values.get("AnonPages", 0),
        slab_kb=values.get("Slab", 0),
    )


def read_memory_snapshot() -> MemorySnapshot:
    try:
        return parse_meminfo(MEMINFO_PATH.read_text(encoding="utf-8", errors="ignore"))
    except OSError:
        return MemorySnapshot()


def format_kb(kb: float, decimals: int = 1) -> str:
    if kb >= 1024 * 1024:
        return f"{kb / (1024 * 1024):.{decimals}f} GiB"
    if kb >= 1024:
        return f"{kb / 1024:.{0 if decimals == 0 else 1}f} MiB"
    return f"{int(kb)} KiB"


def read_ttm_pool_pages() -> Optional[Tuple[int, int]]:
    """Return (current_pages, max_pages) if readable without elevation."""
    try:
        text = TTM_POOL_PATH.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    for line in text.splitlines():
        if line.strip().startswith("total"):
            parts = line.replace(":", " ").replace("of", " ").split()
            nums = [int(p) for p in parts if p.isdigit()]
            if len(nums) >= 2:
                return nums[0], nums[1]
    return None


def _uid_name_cache() -> Dict[int, str]:
    names: Dict[int, str] = {}
    try:
        with open("/etc/passwd", "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                parts = line.split(":")
                if len(parts) >= 3 and parts[2].isdigit():
                    names[int(parts[2])] = parts[0]
    except OSError:
        pass
    return names


def _friendly_app_name(comm: str, cmdline: str) -> str:
    low_cmd = cmdline.lower()
    if "firefox" in low_cmd:
        return "firefox"
    if "chromium" in low_cmd:
        return "chromium"
    if "google-chrome" in low_cmd or "/chrome" in low_cmd:
        return "chrome"
    if "electron" in low_cmd and cmdline:
        first = os.path.basename(cmdline.split()[0])
        if first and first != "electron":
            return first
    if comm.startswith("python") and cmdline:
        parts = cmdline.split()
        for tok in parts[1:]:
            if tok.startswith("-"):
                continue
            base = os.path.basename(tok)
            if base:
                return f"python3 ({base})"
    return comm or "unknown"


def list_processes(total_kb: int = 0, limit: int = 100) -> List[ProcessEntry]:
    uid_map = _uid_name_cache()
    entries: List[ProcessEntry] = []

    if total_kb <= 0:
        total_kb = read_memory_snapshot().total_kb

    for proc in PROC_DIR.iterdir():
        if not proc.name.isdigit():
            continue
        pid = int(proc.name)
        try:
            status = (proc / "status").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        comm = ""
        rss_kb = 0
        uid = -1
        for line in status.splitlines():
            if line.startswith("Name:"):
                comm = line.split(":", 1)[1].strip()
            elif line.startswith("VmRSS:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    rss_kb = int(parts[1])
            elif line.startswith("Uid:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    uid = int(parts[1])

        if rss_kb <= 0:
            continue

        try:
            raw_cmd = (proc / "cmdline").read_bytes()
            cmdline = raw_cmd.replace(b"\x00", b" ").decode("utf-8", errors="ignore").strip()
        except OSError:
            cmdline = ""

        user = uid_map.get(uid, str(uid))
        pct = (rss_kb / total_kb * 100.0) if total_kb else 0.0
        protected = comm in PROTECTED_COMMS or (uid == 0 and comm in {"Xorg", "lightdm", "systemd"})
        entries.append(
            ProcessEntry(
                pid=pid,
                name=comm,
                user=user,
                rss_kb=rss_kb,
                cmdline=cmdline or comm,
                mem_pct=pct,
                count=1,
                pids=[pid],
                protected=protected,
            )
        )

    entries.sort(key=lambda e: e.rss_kb, reverse=True)
    return entries[:limit]


def group_processes(entries: List[ProcessEntry], total_kb: int = 0) -> List[ProcessEntry]:
    grouped: Dict[str, ProcessEntry] = {}
    for entry in entries:
        label = _friendly_app_name(entry.name, entry.cmdline)
        if label not in grouped:
            grouped[label] = ProcessEntry(
                pid=entry.pid,
                name=label,
                user=entry.user,
                rss_kb=entry.rss_kb,
                cmdline=entry.cmdline,
                mem_pct=entry.mem_pct,
                count=1,
                pids=[entry.pid],
                protected=entry.protected,
            )
        else:
            g = grouped[label]
            g.rss_kb += entry.rss_kb
            g.count += 1
            g.pids.append(entry.pid)
            g.protected = g.protected or entry.protected
            if entry.user != g.user:
                g.user = "mixed"
            if total_kb > 0:
                g.mem_pct = g.rss_kb / total_kb * 100.0
            else:
                g.mem_pct += entry.mem_pct

    result = list(grouped.values())
    result.sort(key=lambda e: e.rss_kb, reverse=True)
    return result


def list_autostart_apps() -> List[str]:
    items: List[str] = []
    if not AUTOSTART_DIR.is_dir():
        return items
    for desktop in sorted(AUTOSTART_DIR.glob("*.desktop")):
        enabled = True
        name = desktop.stem
        try:
            for line in desktop.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("Name="):
                    name = line.split("=", 1)[1].strip()
                elif line.startswith("X-GNOME-Autostart-enabled=false") or line.startswith("Hidden=true"):
                    enabled = False
        except OSError:
            continue
        if enabled:
            items.append(f"{name} ({desktop.name})")
    return items


def read_gpu_driver() -> str:
    try:
        out = subprocess.check_output(["lsmod"], text=True, stderr=subprocess.DEVNULL, timeout=3)
        for drv in ("xe", "i915", "amdgpu", "nvidia"):
            for line in out.splitlines():
                if line.startswith(drv + " "):
                    return drv
    except (OSError, subprocess.SubprocessError):
        pass
    return "unknown"


def read_swappiness() -> str:
    try:
        return Path("/proc/sys/vm/swappiness").read_text(encoding="utf-8").strip()
    except OSError:
        return "unknown"


def system_summary() -> Dict[str, str]:
    return {
        "kernel": platform.release(),
        "machine": platform.machine(),
        "gpu_driver": read_gpu_driver(),
        "swappiness": read_swappiness(),
        "hostname": platform.node(),
    }


class HistoryBuffer:
    def __init__(self, maxlen: int = 60) -> None:
        self.used_pct: deque[float] = deque(maxlen=maxlen)
        self.available_pct: deque[float] = deque(maxlen=maxlen)
        self.gpu_reclaim_pct: deque[float] = deque(maxlen=maxlen)

    def push(self, snap: MemorySnapshot) -> None:
        total = snap.total_kb or 1
        self.used_pct.append(snap.used_pct)
        self.available_pct.append(snap.available_pct)
        self.gpu_reclaim_pct.append(snap.gpu_reclaim_kb / total * 100.0)
