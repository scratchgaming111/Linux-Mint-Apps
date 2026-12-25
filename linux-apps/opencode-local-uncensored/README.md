# opencode-local-uncensored

Zero-dependency local uncensored LLM runner & OpenCode v2 (`opencode-rune 2.6.7`) setup tailored for **Intel Lunar Lake** laptops with unified memory.

## Why This Stack (Matched to Your Specs)

| Component | Detected | Choice |
|---|---|---|
| CPU | Intel Core Ultra 7 256V (8 cores, AVX-VNNI) | `-t 6` leaves 2 cores responsive |
| GPU | Intel Arc 130V / 140V (Xe2 iGPU, unified memory) | [`ggml-org/llama.cpp`](https://github.com/ggml-org/llama.cpp) prebuilt **Vulkan** binary (~29.5 MB) — zero compilation |
| Memory | 15 GiB LPDDR5x total (no swap) | 4B–9B `Q4_K_M` GGUFs + `q8_0` KV cache (`-ctk q8_0 -ctv q8_0`) |
| OpenCode | `opencode-rune 2.6.7` | Uses OpenCode **v2** schema (`providers`, `package: "aisdk:@ai-sdk/openai-compatible"`, `settings.baseURL`) |
| Storage | 938 GB NVMe (~865 GB free) | Models stored in `~/.local/share/opencode-local-uncensored/models/` |

> Models in the 14B (`~9 GB`) and 30B-A3B (`~18 GB`) classes leave too little unified RAM for OS + browser + KV cache on a 15 GiB machine.

## Researched GitHub Projects

- **[ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp)** — Recommended backend. Prebuilt `ubuntu-vulkan-x64` binary works directly with Mesa Intel ANV Vulkan 1.4, supports `--jinja` tool calling, flash attention, and `q8_0` KV cache quantization.
- **[p-e-w/heretic](https://github.com/p-e-w/heretic)** (★49.9k) — Automated Optuna-guided directional ablation tool used to produce low-KL-divergence uncensored models (`heretic` variants in the catalog).
- **[PurpleDoubleD/locally-uncensored](https://github.com/PurpleDoubleD/locally-uncensored)** (★10.4k) — Full desktop GUI studio if you ever want chat/image/video alongside coding.
- **[huihui-ai](https://huggingface.co/huihui-ai)** — Maintainer of the widely used abliterated Qwen 2.5 Coder / Qwen 3 / Qwen 3.5 families (quantized to GGUF by `mradermacher` and `bartowski`).

## Curated Model Catalog

| Model ID | Size | Est. RAM | Default Ctx | Best For |
|---|---:|---:|---:|---|
| `qwen3.5-9b-abliterated` | 5.63 GB | ~7.8 GB | 16384 | Best overall quality & OpenCode tool calling |
| `qwen3.5-9b-heretic` | 5.78 GB | ~8.0 GB | 16384 | Best uncensored reasoning (Heretic ablation) |
| `qwen3.5-4b-heretic` | 2.78 GB | ~4.8 GB | 32768 | Fastest speed; plenty of RAM left for apps |
| `qwen2.5-coder-7b-abliterated` | 4.68 GB | ~6.6 GB | 16384 | Non-thinking pure code specialist |
| `qwen3-8b-abliterated` | 5.03 GB | ~7.0 GB | 16384 | Balanced classic Qwen 3 v2 |

## Quickstart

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
