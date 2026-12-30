# Sung+ (`com.sung.player.plus`) — Standalone Custom Android App

Standalone custom Android music player upgraded from **[yappologistic/Sung](https://github.com/yappologistic/Sung)** with **dual-mode Discord Rich Presence**, multi-client direct audio resolution, sleep timer, enhanced playlist/queue management, and **TokyoNight-Sapphire** dark theme.

Installs cleanly alongside any existing `com.sung.player` APK without signature conflicts.

## Upgrades Over v1.0.0

- **Standalone custom package**: `com.sung.player.plus` (**Sung+** v1.1.0, green `+` launcher badge)
- **Dual-mode Discord Rich Presence ("Listening to")**:
  - **PC Relay Mode (recommended, zero token)**: sends live track state over LAN HTTP to `sung-discord-relay` on your Linux Mint PC (`http://192.168.0.147:8766`), which pushes to Discord's official local IPC socket using your Discord Application ID
  - **Direct Gateway Mode (optional, mobile-only anywhere)**: WebSocket client (`wss://gateway.discord.gg/?v=10&encoding=json`) with Hello/heartbeat, Identify, Presence Update (`type: 2`), `status_display_type`, timestamps, and external cover artwork proxy
  - Built-in **Test** and **Clear** buttons + live status badge in **Settings → Discord Rich Presence** and on the **Home** header
- **Multi-client direct audio resolver**: tries `VISIONOS` first with automatic `ANDROID_VR` fallback and session refresh
- **Sleep Timer**: `15m`, `30m`, `45m`, `60m`, or `End of song` with live countdown badge
- **Relaxed LRCLib synced lyrics** fallback matching (still matches if duration differs slightly)
- **Queue management**: remove individual tracks or clear upcoming queue
- **Local playlist management**: rename playlists, remove individual tracks, share YouTube Music links
- **Search & Home polish**: refresh button on Home, clear search history button, LUFS + client badge in Now Playing

## Build & Install

```bash
cd /home/linux/Project/android/sung-android

# Build APK only (collected to /home/linux/Project/android-output/)
./build-apk.sh

# Build + install + launch on connected Pixel 10 via ADB
./deploy.sh
```

## Discord Setup

### Option A: PC Relay (Official IPC — Zero Token)

1. Run `sung-discord-rpc --setup <APPLICATION_ID>` on your Linux Mint PC (using your Application ID from <https://discord.com/developers/applications>).
2. Start Discord desktop app and run:
   ```bash
   python3 /home/linux/Project/linux-apps/sung/bridge/sung_discord_relay.py
   ```
3. In **Sung+** on your Pixel 10 → **Settings → Discord Rich Presence**:
   - Mode: **PC Relay**
   - Relay URL: `http://192.168.0.147:8766`
   - Toggle **Enable Discord Status** on and tap **Test**.

### Option B: Direct Gateway (Away From PC)

In **Settings → Discord Rich Presence**, pick **Direct Gateway** (or **Both**), enter your own Discord Application ID & token, and tap **Test**.
