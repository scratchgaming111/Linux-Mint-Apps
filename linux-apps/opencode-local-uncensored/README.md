# opencode-local-uncensored

Zero-dependency local uncensored LLM runner & OpenCode v2 (`opencode-rune 2.6.7`) setup tailored for **Intel Lunar Lake** laptops with unified memory.

## Why This Stack (Matched to Your Specs)

| Component | Detected | Choice |
|---|---|---|
| CPU | Intel Core Ultra 7 256V (8 cores, AVX-VNNI) | `-t 6` leaves 2 cores responsive |
| GPU | Intel Arc 130V / 140V (Xe2 iGPU, unified memory) | [`ggml-org/llama.cpp`](https://github.com/ggml-org/llama.cpp) prebuilt **Vulkan** binary (~29.5 MB) — zero compilation |
| Memory | 15 GiB LPDDR5x total (11.3 GiB Vulkan budget, no swap) | 4B–9B `Q4_K_M` GGUFs + `-np 1` + `-cram 1024` + `q8_0`/`q4_0` KV cache |
| OpenCode | `opencode-rune 2.6.7` | Uses OpenCode **v2** schema (`providers`, `package: "aisdk:@ai-sdk/openai-compatible"`, `settings.baseURL`) |
| Storage | 938 GB NVMe (~865 GB free) | Models stored in `~/.local/share/opencode-local-uncensored/models/` |

> Models in the 14B (`~9 GB`) and 30B-A3B (`~18 GB`) classes leave too little unified RAM for OS + browser + KV cache on a 15 GiB machine.

## Researched GitHub Projects

- **[ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp)** — Recommended backend. Prebuilt `ubuntu-vulkan-x64` binary works directly with Mesa Intel ANV Vulkan 1.4, supports `--jinja` tool calling, flash attention, and `q8_0` KV cache quantization.
- **[p-e-w/heretic](https://github.com/p-e-w/heretic)** (★49.9k) — Automated Optuna-guided directional ablation tool used to produce low-KL-divergence uncensored models (`heretic` variants in the catalog).
- **[PurpleDoubleD/locally-uncensored](https://github.com/PurpleDoubleD/locally-uncensored)** (★10.4k) — Full desktop GUI studio if you ever want chat/image/video alongside coding.
- **[huihui-ai](https://huggingface.co/huihui-ai)** — Maintainer of the widely used abliterated Qwen 2.5 Coder / Qwen 3 / Qwen 3.5 families (quantized to GGUF by `mradermacher` and `bartowski`).

## Curated Model Catalog

| Model ID | Size | Est. RAM | Default / Max Ctx | Best For |
|---|---:|---:|---:|---|
| `qwen3.5-9b-abliterated` | 5.63 GB | ~8.6 GB | 131072 / 262144 | Best overall quality & OpenCode tool calling (`q8_0` at 128K; `q4_0` for 256K) |
| `qwen3.5-9b-heretic` | 5.78 GB | ~8.8 GB | 131072 / 262144 | Best uncensored reasoning (Heretic ablation, 128K default / 256K `q4_0`) |
| `qwen3.5-4b-heretic` | 2.78 GB | ~7.5 GB | 262144 / 262144 | Fastest speed & full native 256K context with `q8_0` KV cache |
| `qwen2.5-coder-7b-abliterated` | 4.68 GB | ~7.2 GB | 32768 / 131072* | Non-thinking pure code specialist (*YaRN auto-enabled above 32K) |
| `qwen3-8b-abliterated` | 5.03 GB | ~8.0 GB | 32768 / 131072* | Balanced classic Qwen 3 v2 (*YaRN auto-enabled above 32K) |

## Long Context Guide (Why 5M Tokens Isn't Possible Locally)

Qwen 3.5's hybrid **Gated DeltaNet** architecture (only **8 of 32 layers** use full KV attention) makes its KV cache **~4× smaller** than classic transformers:

- **5,000,000 tokens** would require **~81 GiB** of KV cache at `q8_0` (or **~43 GiB** at `q4_0`) — far beyond this laptop's **15 GiB RAM / 11.3 GiB Vulkan** ceiling — and at ~296 tok/s prompt eval would take **~4.7+ hours** per prompt. It is also **19×** past Qwen 3.5's native 256K training length.
- **Recommended daily max:** `qwen3.5-9b-abliterated` at **128K (`131072`)** with `q8_0` KV, `-np 1`, and `-cram 1024` (8× larger than before, leaves ~1.8 GiB RAM free with browser/apps open).
- **Full native 256K (`262144`):**
  - On 9B: `./uncensored-ai start qwen3.5-9b-abliterated --ctx 256k --kv-type q4_0` (close heavy apps first — leaves ~1.0 GiB free with Steam/Firefox/Discord open).
  - On 4B (comfortably fits with `q8_0`): `./uncensored-ai start qwen3.5-4b-heretic --ctx native`
- **Dense models (7B/8B):** stay at native **32K** by default; passing `--ctx 64k` or `--ctx 128k` automatically enables YaRN RoPE scaling.
- Keep OpenCode's context limit in sync with your running server via `./uncensored-ai configure-opencode --sync-running`.

## Quickstart

### One-Command Setup & Run (`./run.sh`)

```bash
cd /home/linux/Project/linux-apps/opencode-local-uncensored

# Installs llama-server if missing, downloads qwen3.5-9b-abliterated if missing,
# starts the server at 128K q8_0, syncs OpenCode v2 config, and runs a smoke test.
./run.sh

# Or pick a different model / context:
./run.sh qwen3.5-9b-abliterated --ctx 256k --kv-type q4_0
./run.sh qwen3.5-4b-heretic --ctx native --set-default

# Manage the server:
./run.sh --status
./run.sh --logs 60
./run.sh --stop
```

### Desktop Control App (`.deb` Package)

A PyQt6 desktop toggle app (`uncensored-ai-control`, styled in **TokyoNight-Sapphire**) lets you turn the server on/off, switch models & context windows, sync OpenCode, watch live logs, and run smoke tests — sharing the exact same engine, models, and PID state as `./run.sh`.

```bash
cd /home/linux/Project/linux-apps/opencode-local-uncensored

# Rebuild .deb anytime
./build-deb.sh

# Install (adds "Uncensored AI Control" to your app menu)
sudo apt install ./dist/uncensored-ai-control_1.0.0_all.deb

# Launch from terminal (or app menu)
uncensored-ai-control
```

### Manual Steps (`./uncensored-ai`)

```bash
cd /home/linux/Project/linux-apps/opencode-local-uncensored

# 1. Inspect hardware, engine, models, and OpenCode status
./uncensored-ai status

# 2. Install official llama.cpp Vulkan binary (~29.5 MB)
./uncensored-ai install-engine

# 3. Download a model (resumable)
./uncensored-ai download qwen3.5-9b-abliterated
#    or faster/lighter:
# ./uncensored-ai download qwen3.5-4b-heretic

# 4. Start local OpenAI-compatible server on Intel Arc Vulkan
./uncensored-ai start qwen3.5-9b-abliterated

# 5. Verify chat + tool calling
./uncensored-ai test

# 6. Register the provider in OpenCode (~/.config/opencode/opencode.json)
./uncensored-ai configure-opencode
```

Then open **OpenCode** and pick `Local Uncensored (llama.cpp Vulkan)` → your downloaded model.

## Troubleshooting

- **NaN / garbled output on Intel Arc Vulkan**: restart with `--safe-fp16` (sets `GGML_VK_DISABLE_F16=1`, a documented `ggml-org/llama.cpp` workaround for Intel iGPUs).
- **Slow `<think>` pauses**: restart with `--no-think` (passes `--reasoning off` so replies start immediately).
- **Tight RAM / slowdowns**: switch to `qwen3.5-4b-heretic` or lower context via `--ctx 8192`.
- **Inspect server output**: `./uncensored-ai logs -n 60`.
- **Stop server**: `./uncensored-ai stop`.
- **Per-project config only**: `./uncensored-ai configure-opencode --project /path/to/repo`.
