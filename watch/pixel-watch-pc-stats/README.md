# Pixel Watch PC Stats (v2.0)

A Wear OS companion dashboard for the **Google Pixel Watch 5** displaying live **CPU**, **per-core load**, **RAM/swap**, **disk**, **network speed**, **thermals/fan**, **battery/wattage**, and **top processes** served over the LAN by a lightweight Python script on this Linux machine.

## Components

- `server/pc_stats_server.py` — Lightweight HTTP JSON server v2 (uses `psutil` if installed, falls back to `/proc` and `/sys`).
  - `GET /stats` — Full live metrics snapshot (CPU total + per-core, RAM, swap, disk `/`, network rx/tx bps, CPU/NVMe temps, fan RPM, battery %/charging/watts/ETA, top 3 CPU/RAM processes, load, uptime).
  - `GET /health` — Simple liveness and version check.
- `app/` — Wear OS Jetpack Compose app (`com.pixelwatch.pcstats`, v2.0.0).
  - **Page 1 (Dashboard):** Glanceable round-screen gauges for CPU, RAM, and battery (with wattage/ETA), live pulsing indicator + latency (`ms`), and live `↓/↑` network speed footer. Tap anywhere to refresh.
  - **Page 2 (Hardware):** Filled CPU/RAM history sparkline, 8-core CPU equalizer bar chart, live network card + download graph, disk & swap bars, CPU/SSD temps, fan RPM, battery wattage, load avg, and uptime. Supports rotary crown scrolling with curved scrollbar (`PositionIndicator`).
  - **Page 3 (Procs & Settings):** Top CPU and top RAM process cards, refresh button, interval toggle (`1s` / `2s` / `5s`), **Keep Awake** toggle (`FLAG_KEEP_SCREEN_ON`), and in-app **Edit Host** screen.
  - Pager dots automatically fade out on scrollable pages so they never overlap list text.
- `deploy.sh` — Builds the APK, installs it on the connected watch, and passes this PC's current LAN IP automatically.

## Auto-start Service (`systemd --user`)

The server is installed as `~/.config/systemd/user/pc-stats-server.service` so it starts automatically on login and restarts on failure:

```bash
systemctl --user status pc-stats-server.service
systemctl --user restart pc-stats-server.service
systemctl --user disable --now pc-stats-server.service
```

## Manual Server Usage

```bash
./server/pc_stats_server.py --port 8765 --interval 1.0
```

## Build & Deploy to Pixel Watch 5

```bash
./deploy.sh
```

The app saves your host, polling interval, and keep-awake preference in `SharedPreferences`.

> **Firewall note:** Make sure TCP port `8765` is reachable from your watch on the local Wi-Fi network (for example, `sudo ufw allow 8765/tcp` if UFW is enabled).
