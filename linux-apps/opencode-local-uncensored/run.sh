#!/usr/bin/env bash
# One-command setup, configure, start, and verify script for opencode-local-uncensored.
# Uses TokyoNight-Sapphire dark-theme ANSI palette when writing to a TTY.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLI="$SCRIPT_DIR/uncensored-ai"

# Colors (disabled when piped or NO_COLOR is set)
if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
  RESET=$'\033[0m'
  BOLD=$'\033[1m'
  FG=$'\033[38;2;226;232;240m'
  MUTED=$'\033[38;2;148;163;184m'
  CYAN=$'\033[38;2;125;207;255m'
  OK=$'\033[38;2;74;222;128m'
  WARN=$'\033[38;2;251;191;36m'
  ERR=$'\033[38;2;251;113;133m'
else
  RESET="" BOLD="" FG="" MUTED="" CYAN="" OK="" WARN="" ERR=""
fi

info()  { printf '%s\n' "${CYAN}${BOLD}==>${RESET} ${FG}$*${RESET}"; }
ok()    { printf '%s\n' "${OK}${BOLD}[ok]${RESET} ${FG}$*${RESET}"; }
warn()  { printf '%s\n' "${WARN}${BOLD}[warn]${RESET} ${FG}$*${RESET}"; }
die()   { printf '%s\n' "${ERR}${BOLD}[error]${RESET} ${FG}$*${RESET}" >&2; exit 1; }

MODEL="qwen3.5-9b-abliterated"
HOST="127.0.0.1"
PORT="8080"
CTX=""
KV_TYPE=""
PARALLEL=""
CACHE_RAM=""
CACHE_REUSE=""
NO_THINK=1
SAFE_FP16=0
FORCE_CTX=0
FOREGROUND=0
SET_DEFAULT=0
SKIP_CONFIG=0
SKIP_TEST=0

usage() {
  cat <<EOF
${CYAN}${BOLD}Usage:${RESET} ./run.sh [model_id] [options]

One-command setup and launch for the local uncensored llama.cpp Vulkan server.
Installs llama-server if missing, downloads the model if missing, starts the
server, syncs OpenCode v2 config, and runs a quick health + tool-calling test.

${BOLD}Options:${RESET}
  --model ID          Model ID from catalog (default: qwen3.5-9b-abliterated)
  --ctx SIZE          Context window (e.g. 64k, 128k, 256k, native, max)
  --kv-type TYPE      KV cache quant type: q8_0, q4_0, f16 (default: q8_0)
  --parallel, -np N   Concurrent server slots (default: 1)
  --cache-ram MB      Max prompt cache RAM in MiB (default: 1024; 0 disables)
  --cache-reuse N     Min chunk size for KV shifting cache reuse
  --host HOST         Bind host (default: 127.0.0.1)
  --port PORT         Bind port (default: 8080)
  --think             Enable <think> reasoning (slower initial reply)
  --no-think          Disable <think> reasoning (default)
  --safe-fp16         Set GGML_VK_DISABLE_F16=1 (Intel iGPU NaN workaround)
  --force-ctx         Allow --ctx above model max_ctx
  --foreground        Run server in foreground (skips config sync & test)
  --set-default       Also set this model as OpenCode's default model
  --skip-config       Do not update ~/.config/opencode/opencode.json
  --skip-test         Skip post-start /chat/completions & tool-calling test

${BOLD}Shortcuts:${RESET}
  --list              List curated models and exit
  --status            Show server/engine/config status and exit
  --stop              Stop running background server and exit
  --logs [N]          Show last N lines of server log (default: 40)
  -h, --help          Show this help

${BOLD}Examples:${RESET}
  ./run.sh                                          # Setup & run 9B @ 128K q8_0
  ./run.sh qwen3.5-9b-abliterated --ctx 256k --kv-type q4_0
  ./run.sh qwen3.5-4b-heretic --ctx native --set-default
  ./run.sh --stop
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --list)
      exec "$CLI" list
      ;;
    --status)
      exec "$CLI" status
      ;;
    --stop)
      exec "$CLI" stop
      ;;
    --logs)
      if [[ $# -ge 2 && "$2" =~ ^[0-9]+$ ]]; then
        exec "$CLI" logs -n "$2"
      fi
      exec "$CLI" logs
      ;;
    --model)
      [[ $# -ge 2 ]] || die "--model requires a value"
      MODEL="$2"; shift 2
      ;;
    --ctx)
      [[ $# -ge 2 ]] || die "--ctx requires a value"
      CTX="$2"; shift 2
      ;;
    --kv-type)
      [[ $# -ge 2 ]] || die "--kv-type requires a value"
      KV_TYPE="$2"; shift 2
      ;;
    --parallel|-np)
      [[ $# -ge 2 ]] || die "$1 requires a value"
      PARALLEL="$2"; shift 2
      ;;
    --cache-ram)
      [[ $# -ge 2 ]] || die "--cache-ram requires a value"
      CACHE_RAM="$2"; shift 2
      ;;
    --cache-reuse)
      [[ $# -ge 2 ]] || die "--cache-reuse requires a value"
      CACHE_REUSE="$2"; shift 2
      ;;
    --host)
      [[ $# -ge 2 ]] || die "--host requires a value"
      HOST="$2"; shift 2
      ;;
    --port)
      [[ $# -ge 2 ]] || die "--port requires a value"
      PORT="$2"; shift 2
      ;;
    --think)
      NO_THINK=0; shift
      ;;
    --no-think)
      NO_THINK=1; shift
      ;;
    --safe-fp16)
      SAFE_FP16=1; shift
      ;;
    --force-ctx)
      FORCE_CTX=1; shift
      ;;
    --foreground)
      FOREGROUND=1; shift
      ;;
    --set-default)
      SET_DEFAULT=1; shift
      ;;
    --skip-config)
      SKIP_CONFIG=1; shift
      ;;
    --skip-test)
      SKIP_TEST=1; shift
      ;;
    -*)
      die "Unknown option: $1 (try ./run.sh --help)"
      ;;
    *)
      MODEL="$1"; shift
      ;;
  esac
done

command -v python3 >/dev/null 2>&1 || die "python3 is required but not found in PATH."
command -v curl >/dev/null 2>&1 || die "curl is required but not found in PATH."
[[ -x "$CLI" ]] || chmod +x "$CLI"

# Validate model ID & inspect engine/model state via manage.py (single source of truth)
read -r MODEL_VALID ENGINE_OK MODEL_OK < <(
  PYTHONPATH="$SCRIPT_DIR" python3 - "$MODEL" <<'PY'
import sys
import manage

model_id = sys.argv[1]
catalog = manage.load_catalog()
info = catalog["models"].get(model_id)
if not info:
    print("0 0 0")
    sys.exit(0)

engine_ok = "1" if manage.find_llama_server() else "0"
model_path = manage.MODELS_DIR / info["filename"]
min_bytes = int(info["size_gb"] * 0.9 * 1e9)
model_ok = "1" if (model_path.exists() and model_path.stat().st_size > min_bytes) else "0"
print(f"1 {engine_ok} {model_ok}")
PY
)

if [[ "$MODEL_VALID" != "1" ]]; then
  die "Unknown model '$MODEL'. Run './run.sh --list' to see available models."
fi

# 1. Install llama.cpp Vulkan engine if missing
if [[ "$ENGINE_OK" == "1" ]]; then
  ok "llama-server engine already installed."
else
  info "Installing llama.cpp Vulkan binary..."
  "$CLI" install-engine
fi

# 2. Download GGUF model if missing or incomplete
if [[ "$MODEL_OK" == "1" ]]; then
  ok "Model '$MODEL' already downloaded."
else
  info "Downloading model '$MODEL' (resumable)..."
  "$CLI" download "$MODEL"
fi

# 3. Build start command
START_ARGS=(start "$MODEL" --host "$HOST" --port "$PORT")
[[ -n "$CTX" ]]         && START_ARGS+=(--ctx "$CTX")
[[ -n "$KV_TYPE" ]]     && START_ARGS+=(--kv-type "$KV_TYPE")
[[ -n "$PARALLEL" ]]    && START_ARGS+=(--parallel "$PARALLEL")
[[ -n "$CACHE_RAM" ]]   && START_ARGS+=(--cache-ram "$CACHE_RAM")
[[ -n "$CACHE_REUSE" ]] && START_ARGS+=(--cache-reuse "$CACHE_REUSE")
[[ "$NO_THINK" == "1" ]]   && START_ARGS+=(--no-think)
[[ "$SAFE_FP16" == "1" ]]  && START_ARGS+=(--safe-fp16)
[[ "$FORCE_CTX" == "1" ]]  && START_ARGS+=(--force-ctx)

if [[ "$FOREGROUND" == "1" ]]; then
  START_ARGS+=(--foreground)
  info "Starting '$MODEL' in foreground (Ctrl+C to stop)..."
  exec "$CLI" "${START_ARGS[@]}"
fi

info "Starting '$MODEL' server..."
"$CLI" "${START_ARGS[@]}"

# 4. Sync OpenCode v2 config to match running server
if [[ "$SKIP_CONFIG" != "1" ]]; then
  CFG_ARGS=(configure-opencode --sync-running --host "$HOST" --port "$PORT")
  if [[ "$SET_DEFAULT" == "1" ]]; then
    CFG_ARGS+=(--set-default --model "$MODEL")
  fi
  info "Syncing OpenCode config..."
  "$CLI" "${CFG_ARGS[@]}"
fi

# 5. Smoke test chat + tool calling
if [[ "$SKIP_TEST" != "1" ]]; then
  info "Running chat & tool-calling verification..."
  "$CLI" test --host "$HOST" --port "$PORT" --model "$MODEL"
fi

printf '\n%s\n' "${OK}${BOLD}All set!${RESET} ${FG}Serving '${MODEL}' at ${CYAN}http://${HOST}:${PORT}/v1${RESET}"
printf '%s\n' "${MUTED}  Status: ./run.sh --status   |   Logs: ./run.sh --logs 60   |   Stop: ./run.sh --stop${RESET}"
