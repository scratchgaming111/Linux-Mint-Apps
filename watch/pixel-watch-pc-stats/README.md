# Pixel Watch PC Stats (v3.0)

A Wear OS companion dashboard for the **Google Pixel Watch 5** displaying live **CPU**, **per-core load & clock**, **Intel GPU clock**, **RAM/swap**, **disk (+ free space)**, **dual RX/TX network speed & Wi-Fi signal/bitrate**, **thermals (CPU/NVMe/Wi-Fi) & fan RPM**, **battery (wattage, ETA, health %, cycle count, charge limit)**, and **top processes (with RSS MB)** served over the LAN by a lightweight Python server on this Linux machine.

## Components

- `server/pc_stats_server.py` — Lightweight HTTP/1.1 JSON server **v3** (uses `psutil` if installed, with `/proc`, `/sys`, and `shutil` fallbacks).
  - `GET /stats` — Full live metrics snapshot (pass `?history=1` to include rolling 30-sample buffers so newly-opened watches render graphs instantly).
  - `GET /history` — Rolling `cpu_history`, `ram_history`, `net_rx_history`, `net_tx_history` arrays.
  - `GET /health` — Simple liveness and version check.
  - `--no-wifi-link` — Optional flag to disable `iw dev <iface> link` RSSI/bitrate polling.
- `server/test_pc_stats_server.py` — Unit and HTTP integration tests.
- `app/` — Wear OS Jetpack Compose app (`com.pixelwatch.pcstats`, **v3.0.0**).
  - **Page 1 (Dashboard):** Round-screen gauges for CPU, RAM, and battery (wattage/ETA), live pulsing status dot, color-coded latency (`ms`), and live `↓/↑` network speed or `"Xs ago"` stale indicator. Tap anywhere to refresh.
  - **Page 2 (Hardware):** Pre-hydrated CPU/RAM sparkline with session peak %, per-core CPU equalizer with GHz clock, GPU clock bar (Intel Xe/i915), dual RX/TX network sparkline + Wi-Fi signal/link bitrate, disk used/total + free GB, swap, CPU/SSD/Wi-Fi temps (+ session peak), fan RPM, battery health/cycles/charge limit, load avg, and uptime. Uses synchronous rotary crown scrolling (`dispatchRawDelta`).
  - **Page 3 (Procs & Settings):** Top CPU and dynamically-scaled Top RAM (showing MB/GB RSS) cards, refresh button, interval cycle (`1s` / `2s` / `5s` / `10s`), **Keep Awake** toggle, optional **Haptic Alerts** toggle (CPU ≥ 90°C or battery ≤ 15% unplugged, 60s cooldown), and validated **Edit Host** screen.
  - Automatic offline poll backoff (`interval` → `3s` → `5s` → `10s`) to save watch battery when the PC is asleep/unreachable.
- `deploy.sh` — Builds the APK, installs it on the connected watch, and passes this PC's current LAN IP automatically.

## Auto-start Service (`systemd --user`)

The server is installed as `~/.config/systemd/user/pc-stats-server.service` so it starts automatically on login and restarts on failure:

```bash
systemctl --user status pc-stats-server.service
systemctl --user restart pc-stats-server.service
systemctl --user disable --now pc-stats-server.service
```

## Tests & Manual Server Usage

```bash
python3 ./server/test_pc_stats_server.py -v
./server/pc_stats_server.py --port 8765 --interval 1.0
```

## Build & Deploy to Pixel Watch 5

```bash
./deploy.sh
```

> **Firewall note:** UFW is active on this machine — make sure TCP port `8765` is allowed on your local Wi-Fi network so the watch can reach the server:
> ```bash
> sudo ufw allow from 192.168.0.0/24 to any port 8765 proto tcp
> ```
