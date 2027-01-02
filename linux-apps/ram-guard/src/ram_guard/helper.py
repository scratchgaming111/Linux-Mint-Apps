"""Privileged allow-listed helper for safe Linux RAM reclamation."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Dict

TTM_POOL_PATH = Path("/sys/kernel/debug/ttm/page_pool")
TTM_SHRINK_PATH = Path("/sys/kernel/debug/ttm/page_pool_shrink")
DROP_CACHES_PATH = Path("/proc/sys/vm/drop_caches")
COMPACT_PATH = Path("/proc/sys/vm/compact_memory")
MEMINFO_PATH = Path("/proc/meminfo")


def _read_mem_kb(key: str) -> int:
    try:
        for line in MEMINFO_PATH.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith(key + ":"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    return int(parts[1])
    except OSError:
        pass
    return 0


def _read_ttm_pages() -> Dict[str, int]:
    if not TTM_POOL_PATH.exists():
        return {"supported": 0, "current": 0, "max": 0}
    try:
        text = TTM_POOL_PATH.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return {"supported": 0, "current": 0, "max": 0}
    for line in text.splitlines():
        if line.strip().startswith("total"):
            parts = line.replace(":", " ").replace("of", " ").split()
            nums = [int(p) for p in parts if p.isdigit()]
            if len(nums) >= 2:
                return {"supported": 1, "current": nums[0], "max": nums[1]}
    return {"supported": 1, "current": 0, "max": 0}


def drain_ttm(max_iters: int = 5000) -> Dict[str, object]:
    if not TTM_SHRINK_PATH.exists():
        return {
            "ok": False,
            "action": "drain-ttm",
            "message": "TTM debugfs shrinker not available on this kernel/driver.",
            "freed_kb": 0,
        }

    before_avail = _read_mem_kb("MemAvailable")
    before_free = _read_mem_kb("MemFree")
    before_pool = _read_ttm_pages()

    iters = 0
    try:
        for _ in range(max_iters):
            out = TTM_SHRINK_PATH.read_text(encoding="utf-8", errors="ignore").strip()
            iters += 1
            if "/" not in out:
                break
            avail_s, freed_s = out.split("/", 1)
            avail = int(avail_s)
            freed = int(freed_s)
            if avail <= 0 or freed <= 0:
                break
    except OSError as exc:
        return {
            "ok": False,
            "action": "drain-ttm",
            "message": f"Failed to shrink TTM pool: {exc}",
            "freed_kb": 0,
        }

    after_avail = _read_mem_kb("MemAvailable")
    after_free = _read_mem_kb("MemFree")
    after_pool = _read_ttm_pages()
    freed_pages = max(0, before_pool.get("current", 0) - after_pool.get("current", 0))
    freed_kb = max(0, after_free - before_free, freed_pages * 4)

    return {
        "ok": True,
        "action": "drain-ttm",
        "iterations": iters,
        "pages_before": before_pool.get("current", 0),
        "pages_after": after_pool.get("current", 0),
        "freed_kb": freed_kb,
        "avail_delta_kb": after_avail - before_avail,
        "message": f"Drained TTM GPU pool ({before_pool.get('current', 0):,} -> {after_pool.get('current', 0):,} pages).",
    }


def drop_caches() -> Dict[str, object]:
    before_free = _read_mem_kb("MemFree")
    before_avail = _read_mem_kb("MemAvailable")
    try:
        os.sync()
        DROP_CACHES_PATH.write_text("3\n", encoding="utf-8")
    except OSError as exc:
        return {
            "ok": False,
            "action": "drop-caches",
            "message": f"Failed to drop caches: {exc}",
            "freed_kb": 0,
        }
    after_free = _read_mem_kb("MemFree")
    after_avail = _read_mem_kb("MemAvailable")
    freed_kb = max(0, after_free - before_free)
    return {
        "ok": True,
        "action": "drop-caches",
        "freed_kb": freed_kb,
        "avail_delta_kb": after_avail - before_avail,
        "message": "Synced disks and dropped clean page cache, dentries, and inodes.",
    }


def compact_memory() -> Dict[str, object]:
    before_free = _read_mem_kb("MemFree")
    try:
        COMPACT_PATH.write_text("1\n", encoding="utf-8")
    except OSError as exc:
        return {
            "ok": False,
            "action": "compact-memory",
            "message": f"Failed to compact memory: {exc}",
            "freed_kb": 0,
        }
    after_free = _read_mem_kb("MemFree")
    return {
        "ok": True,
        "action": "compact-memory",
        "freed_kb": max(0, after_free - before_free),
        "message": "Triggered kernel memory compaction.",
    }


def full_boost() -> Dict[str, object]:
    before_free = _read_mem_kb("MemFree")
    before_avail = _read_mem_kb("MemAvailable")
    steps = []
    if TTM_SHRINK_PATH.exists():
        steps.append(drain_ttm())
    steps.append(drop_caches())
    if COMPACT_PATH.exists():
        steps.append(compact_memory())
    after_free = _read_mem_kb("MemFree")
    after_avail = _read_mem_kb("MemAvailable")
    ok = any(bool(s.get("ok")) for s in steps)
    return {
        "ok": ok,
        "action": "full-boost",
        "freed_kb": max(0, after_free - before_free),
        "avail_delta_kb": after_avail - before_avail,
        "steps": steps,
        "message": "Completed safe memory boost (GPU pool + page cache + compaction).",
    }


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print(json.dumps({"ok": False, "message": "Usage: ram-guard-helper <ttm-status|drain-ttm|drop-caches|compact-memory|full-boost>"}))
        return 2

    cmd = args[0]
    if cmd == "ttm-status":
        print(json.dumps({"ok": True, **_read_ttm_pages()}))
        return 0
    if cmd == "drain-ttm":
        res = drain_ttm()
    elif cmd == "drop-caches":
        res = drop_caches()
    elif cmd == "compact-memory":
        res = compact_memory()
    elif cmd == "full-boost":
        res = full_boost()
    else:
        print(json.dumps({"ok": False, "message": f"Unknown command: {cmd}"}))
        return 2

    print(json.dumps(res))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
