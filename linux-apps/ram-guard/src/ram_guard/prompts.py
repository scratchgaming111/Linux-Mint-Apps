"""Live-snapshot AI prompt templates and terminal launcher helpers."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from .metrics import (
    format_kb,
    group_processes,
    list_autostart_apps,
    list_processes,
    read_memory_snapshot,
    read_ttm_pool_pages,
    system_summary,
)

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "ram-guard"
CUSTOM_PROMPTS_FILE = CONFIG_DIR / "prompts.json"


@dataclass(frozen=True)
class PromptTemplate:
    key: str
    title: str
    subtitle: str
    icon: str
    instruction: str


BUILTIN_PROMPTS: List[PromptTemplate] = [
    PromptTemplate(
        key="analyze",
        title="Analyze RAM",
        subtitle="Full breakdown & anomalies",
        icon="system-search-symbolic",
        instruction=(
            "Analyze my live Linux RAM snapshot below. Identify the biggest real memory users, "
            "flag any anomalies (such as GPU/TTM pool bloat, kernel leaks, idle daemons, or missing swap), "
            "and rank the top 5 actions by MB saved and safety."
        ),
    ),
    PromptTemplate(
        key="close",
        title="Safe to Close",
        subtitle="Idle & background apps",
        icon="edit-clear-all-symbolic",
        instruction=(
            "From the live process list and autostart items below, list which apps/daemons are "
            "safe to close or disable right now without breaking my desktop session. "
            "Give exact commands and expected RAM savings for each item."
        ),
    ),
    PromptTemplate(
        key="gpu",
        title="Fix GPU / AI Leak",
        subtitle="Intel xe / Vulkan TTM pool",
        icon="video-display-symbolic",
        instruction=(
            "Check my GPUActive, GPUReclaim, and TTM pool figures below for lingering memory left behind "
            "by local AI models (llama.cpp / Vulkan / Ollama) or graphics drivers. "
            "Explain how much is reclaimable and give safe commands to free it immediately and prevent buildup."
        ),
    ),
    PromptTemplate(
        key="swap",
        title="Swap & ZRAM Plan",
        subtitle="Tune swappiness & headroom",
        icon="drive-harddisk-symbolic",
        instruction=(
            "Based on my total RAM, swap configuration, and swappiness below, recommend an optimal "
            "zram or swap setup for smooth multitasking on Linux Mint (no unnecessary SSD wear). "
            "Include exact install/config commands and how to verify it."
        ),
    ),
    PromptTemplate(
        key="browser",
        title="Browser Trim",
        subtitle="Cut multi-process RSS",
        icon="web-browser-symbolic",
        instruction=(
            "Look at my browser processes in the snapshot below and give me practical steps to cut "
            "browser RAM usage without losing my open work (tab sleeping, process count limits, "
            "hardware accel/cache tips, and extension auditing)."
        ),
    ),
    PromptTemplate(
        key="script",
        title="Cleanup Script",
        subtitle="Safe dry-run bash script",
        icon="utilities-terminal-symbolic",
        instruction=(
            "Write a short, safe bash script with a --dry-run default that inspects and cleans up "
            "reclaimable memory shown in this snapshot (GPU TTM pool, optional cache drop, and idle "
            "user-confirmed background apps). Never kill critical desktop or system processes."
        ),
    ),
]


def load_custom_prompts() -> List[PromptTemplate]:
    if not CUSTOM_PROMPTS_FILE.exists():
        return []
    try:
        data = json.loads(CUSTOM_PROMPTS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    result: List[PromptTemplate] = []
    if isinstance(data, list):
        for idx, item in enumerate(data):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title", "")).strip()
            instr = str(item.get("instruction", "")).strip()
            if title and instr:
                result.append(
                    PromptTemplate(
                        key=f"custom-{idx}",
                        title=title,
                        subtitle="Saved custom prompt",
                        icon="bookmark-new-symbolic",
                        instruction=instr,
                    )
                )
    return result


def save_custom_prompt(title: str, instruction: str) -> None:
    title = title.strip()
    instruction = instruction.strip()
    if not title or not instruction:
        return
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    existing: List[Dict[str, str]] = []
    if CUSTOM_PROMPTS_FILE.exists():
        try:
            loaded = json.loads(CUSTOM_PROMPTS_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                existing = [i for i in loaded if isinstance(i, dict)]
        except (OSError, json.JSONDecodeError):
            existing = []
    existing.append({"title": title, "instruction": instruction})
    CUSTOM_PROMPTS_FILE.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")


def build_snapshot_block(top_n: int = 15) -> str:
    snap = read_memory_snapshot()
    info = system_summary()
    procs = list_processes(total_kb=snap.total_kb, limit=200)
    grouped = group_processes(procs, total_kb=snap.total_kb)[:top_n]
    ttm = read_ttm_pool_pages()
    autostart = list_autostart_apps()

    lines = [
        "=== LIVE SYSTEM RAM SNAPSHOT ===",
        f"Host/Kernel: {info['hostname']} | Linux {info['kernel']} ({info['machine']})",
        f"GPU Driver: {info['gpu_driver']} | swappiness={info['swappiness']}",
        f"Total RAM: {format_kb(snap.total_kb)} ({snap.total_kb} kB)",
        f"Used (Total - Available): {format_kb(snap.used_kb)} ({snap.used_pct:.1f}%)",
        f"Available: {format_kb(snap.available_kb)} ({snap.available_pct:.1f}%)",
        f"Free: {format_kb(snap.free_kb)}",
        f"Buffers/Cache/SReclaimable: {format_kb(snap.cache_total_kb)}",
        f"AnonPages: {format_kb(snap.anon_pages_kb)} | Slab: {format_kb(snap.slab_kb)} | Shmem: {format_kb(snap.shmem_kb)}",
        f"Swap: {format_kb(snap.swap_used_kb)} / {format_kb(snap.swap_total_kb)}",
    ]

    if snap.gpu_active_kb or snap.gpu_reclaim_kb:
        lines.append(
            f"GPU Memory: GPUActive={format_kb(snap.gpu_active_kb)} | GPUReclaim={format_kb(snap.gpu_reclaim_kb)}"
        )
    if ttm is not None:
        lines.append(f"TTM Page Pool: {ttm[0]:,} / {ttm[1]:,} pages (~{format_kb(ttm[0] * 4)})")

    lines.append("")
    lines.append(f"--- Top {len(grouped)} Apps (Grouped by Name) ---")
    for g in grouped:
        lines.append(
            f"  {format_kb(g.rss_kb):>10}  ({g.mem_pct:4.1f}%)  [{g.count:>2} proc]  {g.name}  (user={g.user})"
        )

    lines.append("")
    lines.append("--- Top 10 Individual Processes ---")
    for p in procs[:10]:
        lines.append(f"  PID {p.pid:<7} {format_kb(p.rss_kb):>10}  {p.user:<10} {p.name}")

    if autostart:
        lines.append("")
        lines.append("--- User Autostart Apps ---")
        for item in autostart:
            lines.append(f"  - {item}")

    return "\n".join(lines)


def build_prompt(key_or_instruction: str, custom_instruction: Optional[str] = None) -> str:
    instruction = custom_instruction
    if instruction is None:
        for tpl in BUILTIN_PROMPTS + load_custom_prompts():
            if tpl.key == key_or_instruction:
                instruction = tpl.instruction
                break
    if not instruction:
        instruction = key_or_instruction.strip()

    snapshot = build_snapshot_block()
    return f"{instruction}\n\n{snapshot}\n"


def detect_terminal() -> Optional[List[str]]:
    candidates = [
        (["velocitty", "-e"], "velocitty"),
        (["kitty", "--"], "kitty"),
        (["alacritty", "-e"], "alacritty"),
        (["xfce4-terminal", "-e"], "xfce4-terminal"),
        (["gnome-terminal", "--"], "gnome-terminal"),
        (["x-terminal-emulator", "-e"], "x-terminal-emulator"),
        (["xterm", "-e"], "xterm"),
    ]
    for cmd, bin_name in candidates:
        if shutil.which(bin_name):
            return cmd
    return None


def launch_prompt_in_ai_terminal(prompt: str) -> tuple[bool, str]:
    """Save prompt to a temp file and launch an interactive terminal with agy or print instructions."""
    tmp = tempfile.NamedTemporaryFile(
        mode="w",
        prefix="ram-guard-prompt-",
        suffix=".txt",
        delete=False,
        encoding="utf-8",
    )
    tmp.write(prompt)
    tmp.close()

    term = detect_terminal()
    if not term:
        return False, f"Prompt saved to {tmp.name} (no terminal emulator detected)."

    agy = shutil.which("agy")
    quoted_file = shlex.quote(tmp.name)
    if agy:
        inner = (
            f"echo '=== RAM Guard AI Prompt saved to {quoted_file} ==='; "
            f"echo 'Starting agy with your live RAM snapshot...'; "
            f"exec {shlex.quote(agy)} -p \"$(cat {quoted_file})\" || exec bash"
        )
    else:
        inner = (
            f"cat {quoted_file}; echo; "
            f"echo '--- Prompt saved to {quoted_file}. Paste into your AI CLI. ---'; "
            f"exec bash"
        )

    cmd = term + ["bash", "-lc", inner]
    try:
        subprocess.Popen(cmd, start_new_session=True)
        target = "agy" if agy else "terminal"
        return True, f"Opened prompt in {target} (saved at {tmp.name})."
    except OSError as exc:
        return False, f"Failed to launch terminal: {exc}"
