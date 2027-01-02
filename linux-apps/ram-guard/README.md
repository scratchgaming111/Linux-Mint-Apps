# RAM Guard

Lightweight native GTK3 Linux RAM monitor, safe memory reducer, and AI prompt assistant packaged as a `.deb`.

## Features
- **Live Dashboard:** Real-time Total, Used, Available, Buffers/Cache, Swap, GPU Active, GPU Reclaim / TTM page pool, Cairo stacked memory bar, and rolling 60-sample history graph.
- **Process Manager:** Filterable process table with **Group by app** toggle and safe **Quit (SIGTERM)** / **Force Kill (SIGKILL)** actions (warns before signaling root/critical desktop processes).
- **Safe RAM Reducers:** One-click buttons backed by the allow-listed `/usr/lib/ram-guard/ram-guard-helper` (via `sudo -n` or `pkexec` + Polkit policy):
  - **Full Safe Boost** (GPU TTM pool drain + drop caches + compact memory)
  - **Drain GPU Pool (TTM)** — reclaims idle Intel `xe`/Vulkan GPU pool buffers left by local AI models
  - **Drop Page Caches** — runs `sync` + `echo 3 > /proc/sys/vm/drop_caches`
  - **Compact Memory** — runs `echo 1 > /proc/sys/vm/compact_memory`
- **AI Prompt Buttons:** One-click buttons that inject a fresh live RAM/GPU/process/autostart snapshot into ready-to-use prompts:
  - Analyze RAM, Safe to Close, Fix GPU / AI Leak, Swap & ZRAM Plan, Browser Trim, Cleanup Script, plus saved custom prompts (`~/.config/ram-guard/prompts.json`)
  - Copy directly to clipboard or open straight in your terminal AI CLI (`agy`)
- **System Tray & CLI:** Optional `AyatanaAppIndicator3` tray (`--tray`) and CLI flags (`--status`, `--prompt <key>`, `--boost`, `--drain-ttm`, `--drop-caches`).

## Build
```bash
chmod +x build-deb.sh
./build-deb.sh
```
The built package is written to `dist/ram-guard_1.0.0_all.deb` and collected into `/home/linux/Project/deb-output/` via `/home/linux/Project/linux-apps/build-all-debs.sh`.

## Install
```bash
sudo apt install ./dist/ram-guard_1.0.0_all.deb
```
