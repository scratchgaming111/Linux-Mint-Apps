# Sung+ (`com.sung.player.plus`) — Standalone Custom Android App

Standalone custom Android music player upgraded from **[yappologistic/Sung](https://github.com/yappologistic/Sung)** with multi-client direct audio resolution, sleep timer, enhanced playlist/queue management, star ratings sync, and **TokyoNight-Sapphire** dark theme.

Installs cleanly alongside any existing `com.sung.player` APK without signature conflicts.

## Features

- **Standalone custom package**: `com.sung.player.plus` (**Sung+**)
- **Multi-client direct audio resolver**: tries `VISIONOS` first with automatic `ANDROID_VR` fallback and session refresh
- **Sleep Timer**: `15m`, `30m`, `45m`, `60m`, or `End of song` with live countdown badge
- **Relaxed LRCLib synced lyrics** fallback matching (still matches if duration differs slightly)
- **Star Ratings & PC Sync**: 0.0–5.0 star ratings with Rating folder playlists and LAN sync via `sung_sync_server.py`

## Build & Deploy

```bash
./build-apk.sh
# Or build + install + launch on connected phone:
./deploy.sh
```
