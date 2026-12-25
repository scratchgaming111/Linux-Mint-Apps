#!/usr/bin/env python3
"""Local uncensored LLM manager for OpenCode v2 on Intel Lunar Lake (Vulkan).

Uses zero third-party Python packages so it runs directly with system Python 3.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# TokyoNight-Sapphire dark-theme ANSI palette
RESET = "\033[0m"
BOLD = "\033[1m"
FG = "\033[38;2;226;232;240m"       # #e2e8f0
MUTED = "\033[38;2;148;163;184m"    # #94a3b8
CYAN = "\033[38;2;125;207;255m"     # #7dcfff
BLUE = "\033[38;2;122;162;247m"     # #7aa2f7
OK = "\033[38;2;74;222;128m"        # #4ade80
WARN = "\033[38;2;251;191;36m"      # #fbbf24
ERR = "\033[38;2;251;113;133m"      # #fb7185

PROJECT_DIR = Path(__file__).resolve().parent
CATALOG_PATH = PROJECT_DIR / "models.json"

DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "opencode-local-uncensored"
ENGINE_DIR = DATA_DIR / "llama.cpp"
MODELS_DIR = DATA_DIR / "models"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "opencode-local-uncensored"
PID_FILE = STATE_DIR / "llama-server.pid"
META_FILE = STATE_DIR / "server.json"
LOG_FILE = STATE_DIR / "llama-server.log"

OPENCODE_GLOBAL_CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "opencode" / "opencode.json"
PROVIDER_ID = "local-uncensored"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080


def c(text: str, color: str) -> str:
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return text
    return f"{color}{text}{RESET}"


def load_catalog() -> dict[str, Any]:
    with CATALOG_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def find_llama_server() -> Path | None:
    candidates = [
        ENGINE_DIR / "llama-server",
        ENGINE_DIR / "build" / "bin" / "llama-server",
    ]
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            return path
    found = list(ENGINE_DIR.rglob("llama-server")) if ENGINE_DIR.exists() else []
    for path in found:
        if path.is_file() and os.access(path, os.X_OK):
            return path
    system_bin = shutil.which("llama-server")
    return Path(system_bin) if system_bin else None


def read_pid() -> int | None:
    if not PID_FILE.exists():
        return None
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
        os.kill(pid, 0)
        return pid
    except (ValueError, ProcessLookupError, PermissionError):
        return None


def http_json(url: str, payload: dict[str, Any] | None = None, timeout: float = 10.0) -> dict[str, Any]:
    headers = {"Accept": "application/json", "User-Agent": "opencode-local-uncensored/1.0"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_system_ram_gb() -> tuple[float, float]:
    total = avail = 0.0
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                total = int(line.split()[1]) / (1024 * 1024)
            elif line.startswith("MemAvailable:"):
                avail = int(line.split()[1]) / (1024 * 1024)
    except OSError:
        pass
    return total, avail


def get_cpu_name() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return "unknown CPU"


def build_library_env(server_bin: Path, safe_fp16: bool = False) -> dict[str, str]:
    env = os.environ.copy()
    lib_dir = str(server_bin.parent)
    existing = env.get("LD_LIBRARY_PATH", "")
    env["LD_LIBRARY_PATH"] = f"{lib_dir}:{existing}" if existing else lib_dir
    if safe_fp16:
        env["GGML_VK_DISABLE_F16"] = "1"
    return env


KV_BYTES_PER_ELEM = {
    "f16": 2.0,
    "q8_0": 34.0 / 32.0,
    "q4_0": 18.0 / 32.0,
}


def estimate_kv_gib(info: dict[str, Any], ctx: int, kv_type: str) -> float | None:
    elems = info.get("kv_elems_per_token")
    if not elems:
        return None
    bpe = KV_BYTES_PER_ELEM.get(kv_type, 34.0 / 32.0)
    return (elems * bpe * ctx) / (1024 ** 3)


def parse_ctx_value(raw: str, info: dict[str, Any]) -> int:
    val = str(raw).strip().lower()
    if val in ("", "0", "default"):
        return int(info["default_ctx"])
    if val == "native":
        return int(info.get("native_ctx", info["default_ctx"]))
    if val == "max":
        return int(info.get("max_ctx", info.get("native_ctx", info["default_ctx"])))
    if val.endswith("k"):
        return int(float(val[:-1]) * 1024)
    if val.endswith("m"):
        return int(float(val[:-1]) * 1024 * 1024)
    return int(val)


def cmd_list(_args: argparse.Namespace) -> int:
    catalog = load_catalog()
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    print(c("\nCurated Uncensored Models for Your Hardware", BOLD + CYAN))
    print(c(f"Profile: {catalog['hardware_profile']['name']}\n", MUTED))

    for model_id, info in catalog["models"].items():
        path = MODELS_DIR / info["filename"]
        installed = path.exists() and path.stat().st_size > int(info["size_gb"] * 0.9 * 1e9)
        badge = c("[DOWNLOADED]", OK) if installed else c("[available]", MUTED)
        tag = c(f"<{info['recommended_tag']}>", BLUE)
        caps = "tools" + (", reasoning" if info.get("reasoning") else "")
        native_ctx = info.get("native_ctx", info["default_ctx"])
        max_ctx = info.get("max_ctx", native_ctx)
        print(f"  {c(model_id, BOLD + FG)}  {tag}  {badge}")
        print(
            f"    {c('Size:', MUTED)} {info['size_gb']:.2f} GB   "
            f"{c('Est. RAM:', MUTED)} ~{info['ram_estimate_gb']:.1f} GB   "
            f"{c('Ctx (def/native/max):', MUTED)} {info['default_ctx']}/{native_ctx}/{max_ctx}   "
            f"{c('Out:', MUTED)} {info['max_output']}   "
            f"{c('Caps:', MUTED)} {caps}"
        )
        print(f"    {c('Source:', MUTED)} {info['source_model']} -> {info['repo']}")
        print(f"    {c('Notes:', MUTED)} {info['notes']}\n")
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    catalog = load_catalog()
    total_ram, avail_ram = get_system_ram_gb()
    server_bin = find_llama_server()
    pid = read_pid()

    print(c("\nopencode-local-uncensored Status", BOLD + CYAN))
    print(c("-" * 50, MUTED))
    print(f"  {c('CPU:', MUTED):<22} {get_cpu_name()}")
    print(f"  {c('RAM (total/avail):', MUTED):<22} {total_ram:.1f} GiB / {avail_ram:.1f} GiB")
    print(f"  {c('Data dir:', MUTED):<22} {DATA_DIR}")

    if server_bin:
        print(f"  {c('llama-server:', MUTED):<22} {c('OK', OK)} ({server_bin})")
        try:
            ver = subprocess.run(
                [str(server_bin), "--version"],
                env=build_library_env(server_bin),
                capture_output=True,
                text=True,
                timeout=5,
            )
            line = (ver.stdout + ver.stderr).strip().splitlines()
            if line:
                print(f"  {c('Engine version:', MUTED):<22} {line[0]}")
        except Exception:
            pass
    else:
        print(f"  {c('llama-server:', MUTED):<22} {c('MISSING', WARN)} (run: ./uncensored-ai install-engine)")

    downloaded = []
    for model_id, info in catalog["models"].items():
        p = MODELS_DIR / info["filename"]
        if p.exists():
            downloaded.append(f"{model_id} ({p.stat().st_size / 1e9:.2f} GB)")
    if downloaded:
        print(f"  {c('Models downloaded:', MUTED):<22} " + ", ".join(downloaded))
    else:
        print(f"  {c('Models downloaded:', MUTED):<22} {c('none', WARN)} (run: ./uncensored-ai download qwen3.5-9b-abliterated)")

    if pid:
        meta = {}
        if META_FILE.exists():
            try:
                meta = json.loads(META_FILE.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass
        url = f"http://{meta.get('host', DEFAULT_HOST)}:{meta.get('port', DEFAULT_PORT)}"
        details = (
            f"PID {pid}, model={meta.get('model_id', '?')}, "
            f"ctx={meta.get('ctx', '?')}, kv={meta.get('kv_type', 'q8_0')}, "
            f"np={meta.get('parallel', '?')}, cram={meta.get('cache_ram_mb', '?')}MiB, {url}"
        )
        print(f"  {c('Server process:', MUTED):<22} {c('RUNNING', OK)} ({details})")
    else:
        print(f"  {c('Server process:', MUTED):<22} {c('stopped', MUTED)}")

    if OPENCODE_GLOBAL_CONFIG.exists():
        try:
            cfg = json.loads(OPENCODE_GLOBAL_CONFIG.read_text(encoding="utf-8"))
            has_prov = PROVIDER_ID in cfg.get("providers", {})
            state = c("CONFIGURED", OK) if has_prov else c("provider missing", WARN)
            print(f"  {c('OpenCode config:', MUTED):<22} {state} ({OPENCODE_GLOBAL_CONFIG})")
        except json.JSONDecodeError:
            print(f"  {c('OpenCode config:', MUTED):<22} {c('INVALID JSON', ERR)} ({OPENCODE_GLOBAL_CONFIG})")
    else:
        print(f"  {c('OpenCode config:', MUTED):<22} {c('not created yet', WARN)} (run: ./uncensored-ai configure-opencode)")

    print()
    return 0


def cmd_install_engine(args: argparse.Namespace) -> int:
    catalog = load_catalog()
    repo = catalog["engine"]["repo"]
    suffix = catalog["engine"]["asset_suffix"]
    tag = args.tag

    if tag == "latest":
        print(c(f"Checking latest Vulkan release from github.com/{repo}...", CYAN))
        releases = http_json(f"https://api.github.com/repos/{repo}/releases?per_page=10")
        asset_url = None
        chosen_tag = None
        for rel in releases:
            for asset in rel.get("assets", []):
                if asset.get("name", "").endswith(suffix):
                    asset_url = asset["browser_download_url"]
                    chosen_tag = rel["tag_name"]
                    break
            if asset_url:
                break
        if not asset_url:
            print(c("No matching Vulkan release found; falling back to pinned default.", WARN))
            chosen_tag = catalog["engine"]["default_tag"]
            asset_url = catalog["engine"]["fallback_asset_url"]
    else:
        chosen_tag = tag
        rel = http_json(f"https://api.github.com/repos/{repo}/releases/tags/{chosen_tag}")
        matches = [a["browser_download_url"] for a in rel.get("assets", []) if a.get("name", "").endswith(suffix)]
        if not matches:
            print(c(f"Release {chosen_tag} has no asset ending with {suffix}.", ERR))
            return 1
        asset_url = matches[0]

    print(c(f"Downloading {chosen_tag}: {asset_url}", BLUE))
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "llama-vulkan.tar.gz"
        res = subprocess.run(["curl", "-fL", "--progress-bar", "-o", str(archive), asset_url])
        if res.returncode != 0:
            print(c("Download failed.", ERR))
            return res.returncode

        if ENGINE_DIR.exists():
            shutil.rmtree(ENGINE_DIR)
        ENGINE_DIR.mkdir(parents=True, exist_ok=True)

        print(c("Extracting archive...", CYAN))
        with tarfile.open(archive, "r:gz") as tf:
            members = tf.getmembers()
            # Safely prevent path traversal
            for m in members:
                if m.name.startswith("/") or ".." in Path(m.name).parts:
                    raise RuntimeError(f"Unsafe path in archive: {m.name}")
            tf.extractall(ENGINE_DIR, members=members)

    server_bin = find_llama_server()
    if not server_bin:
        print(c("Extracted archive did not contain llama-server.", ERR))
        return 1

    print(c(f"Installed llama-server ({chosen_tag}) -> {server_bin}", OK))
    print(c("\nDetecting Vulkan compute devices...", CYAN))
    subprocess.run(
        [str(server_bin), "--list-devices"],
        env=build_library_env(server_bin),
        check=False,
    )
    return 0


def cmd_download(args: argparse.Namespace) -> int:
    catalog = load_catalog()
    model_id = args.model_id
    if model_id not in catalog["models"]:
        print(c(f"Unknown model '{model_id}'. Run './uncensored-ai list' to see options.", ERR))
        return 1

    info = catalog["models"][model_id]
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    dest = MODELS_DIR / info["filename"]

    _, avail = get_system_ram_gb()
    if info["ram_estimate_gb"] > avail + 2.0:
        print(
            c(
                f"Note: {model_id} uses ~{info['ram_estimate_gb']:.1f} GiB RAM and you currently have {avail:.1f} GiB available. "
                "Close heavy browser tabs before running, or pick 'qwen3.5-4b-heretic'.",
                WARN,
            )
        )

    print(c(f"Downloading {info['name']} ({info['size_gb']:.2f} GB)...", CYAN))
    print(c(f"URL:  {info['url']}", MUTED))
    print(c(f"Dest: {dest}", MUTED))

    res = subprocess.run(["curl", "-fL", "-C", "-", "--progress-bar", "-o", str(dest), info["url"]])
    if res.returncode != 0:
        print(c("Download failed (re-run the same command to resume).", ERR))
        return res.returncode

    actual_gb = dest.stat().st_size / 1e9
    print(c(f"Downloaded {actual_gb:.2f} GB -> {dest}", OK))
    return 0


def cmd_remove_model(args: argparse.Namespace) -> int:
    catalog = load_catalog()
    model_id = args.model_id
    if model_id not in catalog["models"]:
        print(c(f"Unknown model '{model_id}'.", ERR))
        return 1
    dest = MODELS_DIR / catalog["models"][model_id]["filename"]
    if not dest.exists():
        print(c(f"Model file not found: {dest}", WARN))
        return 0
    dest.unlink()
    print(c(f"Removed {dest}", OK))
    return 0


def cmd_start(args: argparse.Namespace) -> int:
    catalog = load_catalog()
    model_id = args.model_id
    if model_id not in catalog["models"]:
        print(c(f"Unknown model '{model_id}'. Run './uncensored-ai list' to see options.", ERR))
        return 1

    server_bin = find_llama_server()
    if not server_bin:
        print(c("llama-server not installed. Run: ./uncensored-ai install-engine", ERR))
        return 1

    info = catalog["models"][model_id]
    model_path = MODELS_DIR / info["filename"]
    if not model_path.exists():
        print(c(f"Model '{model_id}' is not downloaded yet.", WARN))
        print(c(f"Run: ./uncensored-ai download {model_id}", CYAN))
        return 1

    existing_pid = read_pid()
    if existing_pid:
        print(c(f"Server is already running (PID {existing_pid}). Stopping it first...", WARN))
        cmd_stop(args)

    hw = catalog["hardware_profile"]
    try:
        ctx = parse_ctx_value(args.ctx, info)
    except ValueError:
        print(c(f"Invalid --ctx value '{args.ctx}'. Use an integer, '64k', '128k', '256k', 'native', or 'max'.", ERR))
        return 1

    if ctx < 2048:
        print(c(f"Refusing --ctx {ctx} (minimum is 2048).", ERR))
        return 1

    kv_type = args.kv_type or info.get("default_kv_type") or hw.get("default_kv_type", "q8_0")
    parallel = args.parallel if args.parallel > 0 else int(hw.get("default_parallel", 1))
    cache_ram = args.cache_ram if args.cache_ram >= 0 else int(hw.get("default_cache_ram_mb", 1024))
    threads = args.threads or int(hw["default_threads"])
    host = args.host
    port = args.port

    max_ctx = int(info.get("max_ctx", info.get("native_ctx", hw.get("hard_max_ctx", 262144))))
    native_ctx = int(info.get("native_ctx", info["default_ctx"]))
    kv_est = estimate_kv_gib(info, ctx, kv_type)
    if ctx > max_ctx:
        if kv_est is not None:
            print(
                c(
                    f"Warning: --ctx {ctx:,} exceeds {model_id}'s max supported context ({max_ctx:,}). "
                    f"KV cache alone would take ~{kv_est:.1f} GiB at {kv_type} (above your 15 GiB RAM / 11.3 GiB Vulkan limit).",
                    WARN,
                )
            )
        else:
            print(c(f"Warning: --ctx {ctx:,} exceeds {model_id}'s max supported context ({max_ctx:,}).", WARN))
        if not args.force_ctx:
            print(c(f"Clamping to {max_ctx:,}. Pass --force-ctx to override.", WARN))
            ctx = max_ctx
            kv_est = estimate_kv_gib(info, ctx, kv_type)

    if kv_est is not None:
        _, avail = get_system_ram_gb()
        print(c(f"  Est. KV cache ({kv_type}, {ctx:,} tok): ~{kv_est:.2f} GiB  |  System RAM free now: {avail:.1f} GiB", MUTED))
        if kv_type == "q8_0" and ctx > int(hw.get("safe_max_ctx", 131072)) and info["size_gb"] > 4.0:
            print(
                c(
                    f"  Tip: {ctx:,} tokens at q8_0 on a 9B model is tight on 15 GiB RAM with no swap. "
                    "Prefer --kv-type q4_0, --ctx 128k, or model 'qwen3.5-4b-heretic'.",
                    WARN,
                )
            )

    yarn_scale = None
    yarn_orig = info.get("yarn_orig_ctx")
    if yarn_orig and ctx > int(yarn_orig):
        yarn_scale = round(ctx / float(yarn_orig), 4)
        print(c(f"  Auto-enabling YaRN RoPE scaling: scale={yarn_scale} (orig_ctx={yarn_orig})", CYAN))
    elif ctx > native_ctx and not yarn_orig:
        print(c(f"  Warning: --ctx {ctx:,} exceeds native training length ({native_ctx:,}); quality may degrade.", WARN))

    cmd = [
        str(server_bin),
        "-m", str(model_path),
        "--alias", model_id,
        "--host", host,
        "--port", str(port),
        "-ngl", str(args.gpu_layers),
        "-c", str(ctx),
        "-np", str(parallel),
        "-t", str(threads),
        "-fa", "on",
        "-ctk", kv_type,
        "-ctv", kv_type,
        "-cram", str(cache_ram),
        "--jinja",
        "--metrics",
    ]
    if yarn_scale is not None:
        cmd.extend([
            "--rope-scaling", "yarn",
            "--rope-scale", str(yarn_scale),
            "--yarn-orig-ctx", str(yarn_orig),
        ])
    if args.cache_reuse > 0:
        cmd.extend(["--cache-reuse", str(args.cache_reuse)])
    if args.no_think:
        cmd.extend(["--reasoning", "off"])

    env = build_library_env(server_bin, safe_fp16=args.safe_fp16)
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    print(c(f"Starting llama-server with {info['name']}", BOLD + CYAN))
    extras = "  |  thinking=off" if args.no_think else ""
    if yarn_scale is not None:
        extras += f"  |  yarn={yarn_scale}x"
    if args.cache_reuse > 0:
        extras += f"  |  cache-reuse={args.cache_reuse}"
    print(
        c(
            f"  Endpoint: http://{host}:{port}/v1  |  ctx={ctx:,}  |  np={parallel}  |  "
            f"kv={kv_type}  |  cram={cache_ram}MiB  |  ngl={args.gpu_layers}  |  fa=on  |  jinja=on{extras}",
            MUTED,
        )
    )
    if args.safe_fp16:
        print(c("  Workaround enabled: GGML_VK_DISABLE_F16=1", WARN))

    if args.foreground:
        try:
            return subprocess.run(cmd, env=env).returncode
        except KeyboardInterrupt:
            return 0

    with LOG_FILE.open("w", encoding="utf-8") as log_fh:
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    PID_FILE.write_text(str(proc.pid), encoding="utf-8")
    META_FILE.write_text(
        json.dumps(
            {
                "pid": proc.pid,
                "model_id": model_id,
                "host": host,
                "port": port,
                "ctx": ctx,
                "kv_type": kv_type,
                "parallel": parallel,
                "cache_ram_mb": cache_ram,
                "yarn_scale": yarn_scale,
                "safe_fp16": args.safe_fp16,
                "no_think": args.no_think,
                "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    health_url = f"http://{host}:{port}/health"
    print(c("Waiting for model to load into Intel Arc unified memory...", MUTED), end="", flush=True)
    for _ in range(90):
        if proc.poll() is not None:
            print()
            print(c("Server exited early! Last log lines:", ERR))
            cmd_logs(argparse.Namespace(lines=30))
            PID_FILE.unlink(missing_ok=True)
            return 1
        try:
            data = http_json(health_url, timeout=2.0)
            if data.get("status") == "ok":
                print()
                print(c(f"Ready! PID {proc.pid} serving '{model_id}' at http://{host}:{port}/v1", OK))
                print(c("Run './uncensored-ai test' to verify chat & tool calling.", MUTED))
                return 0
        except Exception:
            pass
        print(".", end="", flush=True)
        time.sleep(1.0)

    print()
    print(c("Server is still loading or slow to respond. Check './uncensored-ai logs'.", WARN))
    return 0


def cmd_stop(_args: argparse.Namespace) -> int:
    pid = read_pid()
    if not pid:
        PID_FILE.unlink(missing_ok=True)
        print(c("No running llama-server found.", MUTED))
        return 0
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    for _ in range(20):
        if read_pid() is None:
            break
        time.sleep(0.25)
    else:
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    PID_FILE.unlink(missing_ok=True)
    print(c(f"Stopped llama-server (PID {pid}).", OK))
    return 0


def cmd_logs(args: argparse.Namespace) -> int:
    if not LOG_FILE.exists():
        print(c("No log file yet.", MUTED))
        return 0
    lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
    for line in lines[-args.lines :]:
        print(line)
    return 0


def build_opencode_provider(
    catalog: dict[str, Any],
    host: str,
    port: int,
    ctx_override: int | None = None,
    output_override: int | None = None,
    sync_running: bool = False,
) -> dict[str, Any]:
    running_meta: dict[str, Any] = {}
    if sync_running and META_FILE.exists():
        try:
            running_meta = json.loads(META_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    models_cfg: dict[str, Any] = {}
    for model_id, info in catalog["models"].items():
        caps: dict[str, Any] = {
            "tools": bool(info.get("tools", True)),
            "input": ["text"],
            "output": ["text"],
            "temperature": True,
        }
        if info.get("reasoning"):
            caps["reasoning"] = {"supported": True}
        ctx_limit = info["default_ctx"]
        if sync_running and running_meta.get("model_id") == model_id and running_meta.get("ctx"):
            ctx_limit = int(running_meta["ctx"])
        if ctx_override:
            ctx_limit = ctx_override
        out_limit = output_override or info["max_output"]
        models_cfg[model_id] = {
            "name": info["name"],
            "capabilities": caps,
            "limit": {
                "context": ctx_limit,
                "output": out_limit,
            },
        }
    return {
        "name": "Local Uncensored (llama.cpp Vulkan)",
        "package": "aisdk:@ai-sdk/openai-compatible",
        "settings": {
            "baseURL": f"http://{host}:{port}/v1",
            "apiKey": "local",
            "timeout": False,
        },
        "models": models_cfg,
    }


def cmd_configure_opencode(args: argparse.Namespace) -> int:
    catalog = load_catalog()
    target = Path(args.project).resolve() / "opencode.json" if args.project else OPENCODE_GLOBAL_CONFIG
    target.parent.mkdir(parents=True, exist_ok=True)

    config: dict[str, Any] = {"$schema": "https://opencode.ai/config.json"}
    if target.exists():
        raw = target.read_text(encoding="utf-8")
        try:
            config = json.loads(raw)
        except json.JSONDecodeError as exc:
            print(c(f"Refusing to overwrite invalid JSON at {target}: {exc}", ERR))
            return 1
        backup = target.with_suffix(".json.bak")
        backup.write_text(raw, encoding="utf-8")
        print(c(f"Backed up existing config -> {backup}", MUTED))

    ctx_override = None
    if args.ctx:
        ref_info = catalog["models"].get(args.model, next(iter(catalog["models"].values())))
        try:
            ctx_override = parse_ctx_value(args.ctx, ref_info)
        except ValueError:
            print(c(f"Invalid --ctx value '{args.ctx}'.", ERR))
            return 1

    config.setdefault("$schema", "https://opencode.ai/config.json")
    providers = config.setdefault("providers", {})
    providers[PROVIDER_ID] = build_opencode_provider(
        catalog,
        args.host,
        args.port,
        ctx_override=ctx_override,
        output_override=args.max_output or None,
        sync_running=args.sync_running,
    )

    if args.set_default:
        if args.model not in catalog["models"]:
            print(c(f"Unknown model '{args.model}'.", ERR))
            return 1
        config["model"] = f"{PROVIDER_ID}/{args.model}"

    target.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    print(c(f"Updated OpenCode v2 config -> {target}", OK))
    print(c(f"Provider ID: '{PROVIDER_ID}' (models selectable in OpenCode picker)", MUTED))
    if args.set_default:
        print(c(f"Default model set to: {config['model']}", CYAN))
    else:
        print(c(f"Tip: pick any '{PROVIDER_ID}/<model>' inside OpenCode (or pass --set-default).", MUTED))
    return 0


def cmd_test(args: argparse.Namespace) -> int:
    base = f"http://{args.host}:{args.port}/v1"
    print(c(f"Testing {base} ...", CYAN))
    try:
        models_resp = http_json(f"{base}/models", timeout=10.0)
        ids = [m.get("id") for m in models_resp.get("data", [])]
        print(c(f"  /models OK: {ids}", OK))
    except Exception as exc:
        print(c(f"  /models FAILED: {exc}", ERR))
        return 1

    model = args.model or (ids[0] if ids else "local")
    try:
        chat = http_json(
            f"{base}/chat/completions",
            payload={
                "model": model,
                "messages": [{"role": "user", "content": "Reply with exactly the word READY."}],
                "chat_template_kwargs": {"enable_thinking": False},
                "temperature": 0,
                "max_tokens": 64,
            },
            timeout=60.0,
        )
        msg = chat["choices"][0]["message"]
        content = (msg.get("content") or "").strip()
        rlen = len(msg.get("reasoning_content") or "")
        extra = f" (reasoning_chars={rlen})" if rlen else ""
        if content:
            print(c(f"  /chat/completions OK: {content!r}{extra}", OK))
        else:
            print(c(f"  /chat/completions WARN: empty content{extra}", WARN))
    except Exception as exc:
        print(c(f"  /chat/completions FAILED: {exc}", ERR))
        return 1

    try:
        tool_resp = http_json(
            f"{base}/chat/completions",
            payload={
                "model": model,
                "messages": [{"role": "user", "content": "Call get_status for path '.'"}],
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "get_status",
                            "description": "Get status for a directory path.",
                            "parameters": {
                                "type": "object",
                                "properties": {"path": {"type": "string"}},
                                "required": ["path"],
                            },
                        },
                    }
                ],
                "tool_choice": "auto",
                "temperature": 0,
                "max_tokens": 128,
            },
            timeout=60.0,
        )
        msg = tool_resp["choices"][0]["message"]
        tcs = msg.get("tool_calls") or []
        if tcs:
            print(c(f"  tool-calling OK: {tcs[0]['function']}", OK))
        else:
            print(c(f"  tool-calling WARN (no tool_calls returned; got text: {msg.get('content', '')[:80]!r})", WARN))
    except Exception as exc:
        print(c(f"  tool-calling FAILED: {exc}", ERR))
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Manage local uncensored GGUF models for OpenCode (Intel Lunar Lake / Vulkan).")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Show specs, engine, downloaded models, server, and OpenCode status")
    sub.add_parser("list", help="List curated uncensored models sized for 15 GiB RAM")

    ie = sub.add_parser("install-engine", help="Download official ggml-org/llama.cpp Ubuntu Vulkan release")
    ie.add_argument("--tag", default="latest", help="Release tag (e.g. b13712 or latest)")

    dl = sub.add_parser("download", help="Download a GGUF model from Hugging Face (resumable)")
    dl.add_argument("model_id", help="Model ID from 'list'")

    rm = sub.add_parser("remove-model", help="Delete a downloaded GGUF file")
    rm.add_argument("model_id", help="Model ID from 'list'")

    st = sub.add_parser("start", help="Start llama-server tuned for Intel Arc Vulkan")
    st.add_argument("model_id", help="Model ID from 'list'")
    st.add_argument("--host", default=DEFAULT_HOST)
    st.add_argument("--port", type=int, default=DEFAULT_PORT)
    st.add_argument("--ctx", default="0", help="Context window (e.g. 64k, 128k, 256k, native, max; 0 = model default)")
    st.add_argument("--kv-type", choices=["q8_0", "q4_0", "f16"], default="", help="KV cache quant type (default: model/profile q8_0; use q4_0 for max context)")
    st.add_argument("--parallel", "-np", type=int, default=0, help="Concurrent server slots (default: 1 for OpenCode to avoid KV/state waste)")
    st.add_argument("--cache-ram", type=int, default=-1, help="Max prompt cache RAM in MiB (default: 1024; 0 disables)")
    st.add_argument("--cache-reuse", type=int, default=0, help="Min chunk size for KV shifting cache reuse (optional, e.g. 256 for dense models)")
    st.add_argument("--force-ctx", action="store_true", help="Allow --ctx above model's max_ctx without clamping")
    st.add_argument("--threads", type=int, default=0, help="CPU threads (0 = profile default)")
    st.add_argument("--gpu-layers", type=int, default=99, help="Layers offloaded to Arc Vulkan GPU")
    st.add_argument("--safe-fp16", action="store_true", help="Set GGML_VK_DISABLE_F16=1 if Intel iGPU produces NaNs")
    st.add_argument("--no-think", action="store_true", help="Pass --reasoning off for fast non-thinking responses")
    st.add_argument("--foreground", action="store_true", help="Run in foreground instead of daemonizing")

    sub.add_parser("stop", help="Stop background llama-server")

    lg = sub.add_parser("logs", help="Show tail of llama-server log")
    lg.add_argument("-n", "--lines", type=int, default=40)

    co = sub.add_parser("configure-opencode", help="Merge 'local-uncensored' provider into OpenCode v2 config")
    co.add_argument("--project", default="", help="Write to <dir>/opencode.json instead of global config")
    co.add_argument("--host", default=DEFAULT_HOST)
    co.add_argument("--port", type=int, default=DEFAULT_PORT)
    co.add_argument("--ctx", default="", help="Override context limit for all catalog models (e.g. 128k, 256k)")
    co.add_argument("--max-output", type=int, default=0, help="Override max output tokens (0 = model default)")
    co.add_argument("--sync-running", action="store_true", help="Match the active model's context limit to the running llama-server")
    co.add_argument("--set-default", action="store_true", help="Also set default OpenCode model")
    co.add_argument("--model", default="qwen3.5-9b-abliterated", help="Model ID when using --set-default")

    ts = sub.add_parser("test", help="Verify /models, /chat/completions, and tool calling")
    ts.add_argument("--host", default=DEFAULT_HOST)
    ts.add_argument("--port", type=int, default=DEFAULT_PORT)
    ts.add_argument("--model", default="")

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    handlers = {
        "status": cmd_status,
        "list": cmd_list,
        "install-engine": cmd_install_engine,
        "download": cmd_download,
        "remove-model": cmd_remove_model,
        "start": cmd_start,
        "stop": cmd_stop,
        "logs": cmd_logs,
        "configure-opencode": cmd_configure_opencode,
        "test": cmd_test,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
