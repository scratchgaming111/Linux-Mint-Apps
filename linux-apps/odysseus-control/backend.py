#!/usr/bin/env python3
"""Backend service manager for Odysseus and Ajax-9B (llama.cpp Vulkan).

Zero third-party Python dependencies so it runs on system Python 3.
Shares exact paths and PID/log state with /home/linux/odysseus/start-*.sh.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ODYSSEUS_DIR = Path(os.environ.get("ODYSSEUS_DIR", Path.home() / "odysseus"))
ENGINE_DIR = Path(
    os.environ.get(
        "AJAX_ENGINE_DIR",
        Path.home() / ".local" / "share" / "opencode-local-uncensored" / "llama.cpp",
    )
)
MODEL_DIR = Path(
    os.environ.get(
        "AJAX_MODEL_DIR",
        Path.home() / ".local" / "share" / "opencode-local-uncensored" / "models" / "ajax-9b",
    )
)

XDG_CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
XDG_STATE = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))

AJAX_STATE_DIR = XDG_STATE / "ajax-9b"
AJAX_PID_FILE = AJAX_STATE_DIR / "ajax-server.pid"
AJAX_LOG_FILE = AJAX_STATE_DIR / "ajax-server.log"
AJAX_META_FILE = AJAX_STATE_DIR / "ajax-server.json"

ODYSSEUS_STATE_DIR = XDG_STATE / "odysseus"
ODYSSEUS_PID_FILE = ODYSSEUS_STATE_DIR / "odysseus.pid"
ODYSSEUS_LOG_FILE = ODYSSEUS_STATE_DIR / "odysseus.log"

CONFIG_DIR = XDG_CONFIG / "odysseus-control"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
OPENCODE_CONFIG = XDG_CONFIG / "opencode" / "opencode.json"
AUTOSTART_DESKTOP = XDG_CONFIG / "autostart" / "odysseus-control.desktop"

BASE_MODEL = MODEL_DIR / "ajax-base-Q4_K_M.gguf"
LORA_ADAPTER = MODEL_DIR / "ajax-adapter-f32.gguf"
MMPROJ_MODEL = MODEL_DIR / "mmproj-ajax-f16.gguf"

CONTEXT_PRESETS: list[tuple[str, int, str]] = [
    ("8K  (8,192) — Lightest RAM", 8192, "q8_0"),
    ("16K (16,384) — Low RAM", 16384, "q8_0"),
    ("32K (32,768) — Recommended", 32768, "q8_0"),
    ("64K (65,536) — Close heavy apps", 65536, "q8_0"),
    ("128K (131,072) — Tight on 15 GiB", 131072, "q4_0"),
    ("256K (262,144) — Max native (Q4_0)", 262144, "q4_0"),
]

DEFAULT_SETTINGS: dict[str, Any] = {
    "ajax_host": "127.0.0.1",
    "ajax_port": 8080,
    "odysseus_host": "127.0.0.1",
    "odysseus_port": 7000,
    "ctx": 32768,
    "kv_type": "q8_0",
    "threads": 6,
    "gpu_layers": 99,
    "cache_ram_mb": 1024,
    "vision": False,
    "mtp": False,
    "safe_fp16": False,
    "no_think": False,
    "sync_opencode": True,
    "minimize_to_tray": True,
    "autostart": False,
}


def load_settings() -> dict[str, Any]:
    settings = dict(DEFAULT_SETTINGS)
    if SETTINGS_FILE.exists():
        try:
            loaded = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                settings.update(loaded)
        except Exception:
            pass
    settings["autostart"] = is_autostart_enabled()
    return settings


def save_settings(settings: dict[str, Any]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    to_save = {k: settings[k] for k in DEFAULT_SETTINGS if k in settings}
    SETTINGS_FILE.write_text(json.dumps(to_save, indent=2) + "\n", encoding="utf-8")


def is_autostart_enabled() -> bool:
    return AUTOSTART_DESKTOP.exists()


def set_autostart(enabled: bool) -> None:
    if enabled:
        AUTOSTART_DESKTOP.parent.mkdir(parents=True, exist_ok=True)
        AUTOSTART_DESKTOP.write_text(
            """[Desktop Entry]
Type=Application
Name=Odysseus & Ajax Control
Comment=Tray control panel for Odysseus and Ajax-9B local AI
Exec=/usr/bin/odysseus-control --tray
Icon=odysseus-control
Terminal=false
X-GNOME-Autostart-enabled=true
""",
            encoding="utf-8",
        )
    else:
        AUTOSTART_DESKTOP.unlink(missing_ok=True)


def get_ram_info() -> tuple[float, float, float]:
    """Return (total_gb, used_gb, available_gb)."""
    total = avail = 0.0
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                total = int(line.split()[1]) / (1024 * 1024)
            elif line.startswith("MemAvailable:"):
                avail = int(line.split()[1]) / (1024 * 1024)
    except OSError:
        pass
    return total, max(0.0, total - avail), avail


def estimate_ajax_ram_gb(ctx: int, kv_type: str, vision: bool, mtp: bool) -> float:
    """Rough unified RAM footprint estimate for Ajax-9B Q4_K_M + LoRA on Lunar Lake."""
    base = 5.75  # Q4_K_M (~5.38 GiB) + F32 adapter (~0.32 GiB)
    overhead = 0.45
    bytes_per_elem = {"f16": 2.0, "q8_0": 1.06, "q4_0": 0.56}.get(kv_type, 1.06)
    # Qwen 3.5 hybrid Gated DeltaNet: 8 of 32 layers use full KV attention
    kv_gb = (ctx * 16384 * bytes_per_elem) / (1024**3)
    extra = (0.95 if vision else 0.0) + (0.45 if mtp else 0.0)
    return base + overhead + kv_gb + extra


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def _read_pid_file(path: Path) -> int | None:
    if not path.exists():
        return None
    try:
        pid = int(path.read_text(encoding="utf-8").strip())
        return pid if _pid_alive(pid) else None
    except (ValueError, OSError):
        return None


def _find_pid_by_cmdline(needles: list[str]) -> int | None:
    proc_root = Path("/proc")
    my_pid = os.getpid()
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == my_pid:
            continue
        try:
            raw = (entry / "cmdline").read_bytes().decode("utf-8", errors="ignore")
        except OSError:
            continue
        if all(n in raw for n in needles):
            return pid
    return None


def get_ajax_pid() -> int | None:
    pid = _read_pid_file(AJAX_PID_FILE)
    if pid:
        return pid
    return _find_pid_by_cmdline(["llama-server", "ajax-base-Q4_K_M.gguf"])


def get_odysseus_pid() -> int | None:
    pid = _read_pid_file(ODYSSEUS_PID_FILE)
    if pid:
        return pid
    return _find_pid_by_cmdline(["odysseus/venv/bin/python", "uvicorn", "app:app"])


def read_ajax_meta() -> dict[str, Any]:
    if AJAX_META_FILE.exists():
        try:
            return json.loads(AJAX_META_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    pid = get_ajax_pid()
    if pid:
        try:
            args = (Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", errors="ignore")).split("\x00")
            meta: dict[str, Any] = {"pid": pid}
            for flag, key, cast in [
                ("-c", "ctx", int),
                ("-ctk", "kv_type", str),
                ("--port", "port", int),
            ]:
                if flag in args:
                    idx = args.index(flag)
                    if idx + 1 < len(args):
                        meta[key] = cast(args[idx + 1])
            meta["vision"] = "--mmproj" in args
            meta["mtp"] = "draft-mtp" in args
            meta["no_think"] = "--reasoning" in args and "off" in args
            return meta
        except OSError:
            pass
    return {}


def http_json(url: str, payload: dict[str, Any] | None = None, timeout: float = 5.0) -> dict[str, Any]:
    headers = {"Accept": "application/json", "Authorization": "Bearer local"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check_ajax_health(host: str, port: int) -> bool:
    try:
        res = http_json(f"http://{host}:{port}/health", timeout=1.5)
        return res.get("status") == "ok"
    except Exception:
        return False


def check_odysseus_health(host: str, port: int) -> bool:
    try:
        req = urllib.request.Request(f"http://{host}:{port}/login", method="HEAD")
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            return 200 <= resp.status < 400
    except Exception:
        return False


def sync_opencode_config(settings: dict[str, Any]) -> tuple[bool, str]:
    """Update only providers['ajax-local'] in ~/.config/opencode/opencode.json."""
    try:
        OPENCODE_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        cfg: dict[str, Any] = {"$schema": "https://opencode.ai/config.json"}
        if OPENCODE_CONFIG.exists():
            raw = OPENCODE_CONFIG.read_text(encoding="utf-8")
            cfg = json.loads(raw)
        cfg.setdefault("$schema", "https://opencode.ai/config.json")
        providers = cfg.setdefault("providers", {})

        host = settings["ajax_host"]
        port = int(settings["ajax_port"])
        ctx = int(settings["ctx"])
        vision = bool(settings.get("vision", False))
        inputs = ["text", "image"] if vision else ["text"]

        providers["ajax-local"] = {
            "name": "Ajax 9B Local (llama.cpp Vulkan)",
            "package": "aisdk:@ai-sdk/openai-compatible",
            "settings": {
                "baseURL": f"http://{host}:{port}/v1",
                "apiKey": "local",
                "timeout": False,
            },
            "models": {
                "ajax-9b": {
                    "name": "Ajax 9B Uncensored (Q4_K_M + LoRA)",
                    "capabilities": {
                        "tools": True,
                        "input": inputs,
                        "output": ["text"],
                        "temperature": True,
                        "reasoning": {"supported": True},
                    },
                    "limit": {
                        "context": ctx,
                        "output": 8192,
                    },
                }
            },
        }
        OPENCODE_CONFIG.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        return True, f"Synced OpenCode v2 (ctx={ctx:,}, vision={vision})"
    except Exception as exc:
        return False, f"OpenCode sync failed: {exc}"


def _stop_pid(pid: int | None, pid_file: Path, label: str) -> tuple[bool, str]:
    if not pid:
        pid_file.unlink(missing_ok=True)
        return True, f"{label} was already stopped."
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pid_file.unlink(missing_ok=True)
        return True, f"{label} stopped."
    except PermissionError as exc:
        return False, f"Cannot stop {label} (PID {pid}): {exc}"

    for _ in range(30):
        if not _pid_alive(pid):
            break
        time.sleep(0.2)
    else:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    pid_file.unlink(missing_ok=True)
    return True, f"Stopped {label} (PID {pid})."


def stop_ajax() -> tuple[bool, str]:
    ok, msg = _stop_pid(get_ajax_pid(), AJAX_PID_FILE, "Ajax-9B")
    AJAX_META_FILE.unlink(missing_ok=True)
    return ok, msg


def stop_odysseus() -> tuple[bool, str]:
    return _stop_pid(get_odysseus_pid(), ODYSSEUS_PID_FILE, "Odysseus")


def start_ajax(settings: dict[str, Any], wait_seconds: int = 120) -> tuple[bool, str]:
    llama_bin = ENGINE_DIR / "llama-server"
    for p in (llama_bin, BASE_MODEL, LORA_ADAPTER):
        if not p.exists():
            return False, f"Missing required file: {p}"
    if settings.get("vision") and not MMPROJ_MODEL.exists():
        return False, f"Missing vision projector: {MMPROJ_MODEL}"

    existing = get_ajax_pid()
    if existing:
        stop_ajax()

    AJAX_STATE_DIR.mkdir(parents=True, exist_ok=True)
    host = str(settings["ajax_host"])
    port = int(settings["ajax_port"])
    ctx = int(settings["ctx"])
    kv = str(settings["kv_type"])
    threads = int(settings.get("threads", 6))
    ngl = int(settings.get("gpu_layers", 99))
    cram = int(settings.get("cache_ram_mb", 1024))
    vision = bool(settings.get("vision", False))
    mtp = bool(settings.get("mtp", False))
    safe_fp16 = bool(settings.get("safe_fp16", False))
    no_think = bool(settings.get("no_think", False))

    cmd = [
        str(llama_bin),
        "-m", str(BASE_MODEL),
        "--lora", str(LORA_ADAPTER),
        "--alias", "ajax-9b",
        "--host", host,
        "--port", str(port),
        "-ngl", str(ngl),
        "-c", str(ctx),
        "-np", "1",
        "-t", str(threads),
        "-fa", "on",
        "-ctk", kv,
        "-ctv", kv,
        "-cram", str(cram),
        "--temp", "1.0",
        "--jinja",
        "--metrics",
    ]
    if vision:
        cmd.extend(["--mmproj", str(MMPROJ_MODEL)])
    if mtp:
        cmd.extend(["--spec-type", "draft-mtp", "--spec-draft-n-max", "3"])
    if no_think:
        cmd.extend(["--reasoning", "off"])

    env = os.environ.copy()
    ld = env.get("LD_LIBRARY_PATH", "")
    env["LD_LIBRARY_PATH"] = f"{ENGINE_DIR}:{ld}" if ld else str(ENGINE_DIR)
    if safe_fp16:
        env["GGML_VK_DISABLE_F16"] = "1"

    with AJAX_LOG_FILE.open("w", encoding="utf-8") as log_fh:
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    AJAX_PID_FILE.write_text(str(proc.pid), encoding="utf-8")
    AJAX_META_FILE.write_text(
        json.dumps(
            {
                "pid": proc.pid,
                "host": host,
                "port": port,
                "ctx": ctx,
                "kv_type": kv,
                "vision": vision,
                "mtp": mtp,
                "safe_fp16": safe_fp16,
                "no_think": no_think,
                "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    if settings.get("sync_opencode", True):
        sync_opencode_config(settings)

    for _ in range(wait_seconds):
        if proc.poll() is not None:
            AJAX_PID_FILE.unlink(missing_ok=True)
            tail = tail_log(AJAX_LOG_FILE, 20)
            return False, f"Ajax-9B exited early (code {proc.returncode}).\n{tail}"
        if check_ajax_health(host, port):
            return True, f"Ajax-9B ready (PID {proc.pid}, ctx={ctx:,}, kv={kv}) at http://{host}:{port}/v1"
        time.sleep(1.0)

    return True, f"Ajax-9B is still loading (PID {proc.pid}). Check the Logs tab."


def start_odysseus(settings: dict[str, Any], wait_seconds: int = 60) -> tuple[bool, str]:
    venv_py = ODYSSEUS_DIR / "venv" / "bin" / "python"
    if not venv_py.exists():
        return False, f"Odysseus virtualenv missing: {venv_py}"

    existing = get_odysseus_pid()
    if existing:
        return True, f"Odysseus already running (PID {existing})."

    ODYSSEUS_STATE_DIR.mkdir(parents=True, exist_ok=True)
    host = str(settings["odysseus_host"])
    port = int(settings["odysseus_port"])

    cmd = [str(venv_py), "-m", "uvicorn", "app:app", "--host", host, "--port", str(port)]
    with ODYSSEUS_LOG_FILE.open("w", encoding="utf-8") as log_fh:
        proc = subprocess.Popen(
            cmd,
            cwd=str(ODYSSEUS_DIR),
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    ODYSSEUS_PID_FILE.write_text(str(proc.pid), encoding="utf-8")

    for _ in range(wait_seconds):
        if proc.poll() is not None:
            ODYSSEUS_PID_FILE.unlink(missing_ok=True)
            tail = tail_log(ODYSSEUS_LOG_FILE, 20)
            return False, f"Odysseus exited early (code {proc.returncode}).\n{tail}"
        if check_odysseus_health(host, port):
            return True, f"Odysseus ready (PID {proc.pid}) at http://{host}:{port}"
        time.sleep(1.0)

    return True, f"Odysseus is still starting (PID {proc.pid}). Check the Logs tab."


def tail_log(path: Path, lines: int = 120) -> str:
    if not path.exists():
        return f"No log file yet at {path}"
    try:
        all_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(all_lines[-lines:])
    except OSError as exc:
        return f"Could not read log: {exc}"


def run_smoke_test(settings: dict[str, Any]) -> str:
    out: list[str] = []
    ahost, aport = settings["ajax_host"], int(settings["ajax_port"])
    ohost, oport = settings["odysseus_host"], int(settings["odysseus_port"])
    base = f"http://{ahost}:{aport}/v1"

    out.append(f"=== Ajax-9B ({base}) ===")
    if not get_ajax_pid():
        out.append("  Status: STOPPED (turn Ajax-9B on first)")
    else:
        try:
            models = http_json(f"{base}/models", timeout=5.0)
            ids = [m.get("id") for m in models.get("data", [])]
            out.append(f"  /v1/models OK: {ids}")

            t0 = time.time()
            resp = http_json(
                f"{base}/chat/completions",
                {
                    "model": "ajax-9b",
                    "messages": [{"role": "user", "content": "Reply with exactly: AJAX_OK"}],
                    "max_tokens": 256,
                    "temperature": 0.2,
                },
                timeout=90.0,
            )
            dt = time.time() - t0
            msg = resp["choices"][0]["message"]
            timings = resp.get("timings", {})
            out.append(f"  Chat reply: {msg.get('content')!r}")
            out.append(
                f"  Speed: {timings.get('predicted_per_second', 0):.1f} tok/s gen | "
                f"{timings.get('prompt_per_second', 0):.1f} tok/s prompt | {dt:.2f}s"
            )
        except Exception as exc:
            out.append(f"  ERROR: {exc}")

    out.append(f"\n=== Odysseus (http://{ohost}:{oport}) ===")
    if check_odysseus_health(ohost, oport):
        out.append(f"  HTTP OK at http://{ohost}:{oport} (PID {get_odysseus_pid()})")
    else:
        out.append("  Status: NOT REACHABLE / STOPPED")

    out.append(f"\n=== OpenCode v2 Config ({OPENCODE_CONFIG}) ===")
    if OPENCODE_CONFIG.exists():
        try:
            cfg = json.loads(OPENCODE_CONFIG.read_text(encoding="utf-8"))
            prov = cfg.get("providers", {}).get("ajax-local", {})
            model = prov.get("models", {}).get("ajax-9b", {})
            out.append(f"  ajax-local URL: {prov.get('settings', {}).get('baseURL')}")
            out.append(f"  ajax-9b context: {model.get('limit', {}).get('context')}")
            out.append(f"  ajax-9b inputs: {model.get('capabilities', {}).get('input')}")
        except Exception as exc:
            out.append(f"  INVALID JSON: {exc}")
    else:
        out.append("  Config file missing")

    return "\n".join(out)
