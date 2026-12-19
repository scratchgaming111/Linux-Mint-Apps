# G Clicker — Pixel Watch 5

A simple, lag-free endless idle clicker game for **Google Pixel Watch 5** (Wear OS), themed around Google products and tuned to the apps actually installed on your watch.

## Features
- **Tap to earn** — big 4-color Google-style **G** button with GPU-accelerated spring bounce, crisp `CLOCK_TICK` haptic feedback, isolated floating `+X` numbers, and a milestone progress ring.
- **Watch App Synergy (automatic, no extra permissions)** — counts installed launchable apps on your Pixel Watch 5 via `<queries>`:
  - **+2% global boost** per Google-ecosystem app (`com.google.*`, `com.fitbit.*`, Play Store)
  - **+1% global boost** per other installed watch app (capped at `5x`)
  - **+25% `WATCH +25%` product boost** for Google products installed directly on your watch (e.g., Gmail, Maps, YouTube Music, Gemini/Assistant, Android, Pixel Watch)
- **Upgrade Shop** (synchronous rotating crown / bezel scrolling + swipe-to-dismiss):
  - **Tap Power**: Search, Chrome, Gemini, DeepMind
  - **Google Products (Auto-Idle)**: Gmail, Maps, YouTube, Drive, Photos, Android, Pixel Phone, Pixel Watch, Cloud, Fiber, Waymo, Willow
- **Low-lag Wear OS optimizations** — non-debuggable release build, `500ms` idle tick with whole-number UI emit throttling, background `Dispatchers.IO` saves & app scans, `drawWithCache` vector logo, `graphicsLayer`-only tap/popup animations, primitive-arg shop rows, and synchronous `dispatchRawDelta` crown scrolling.
- **Offline idle earnings** — automatically earns clicks while away (capped at 24h) and shows a `+X away!` banner when you return.

## Build & Deploy
```bash
./deploy.sh
```

Or run unit tests and build manually:
```bash
./gradlew testDebugUnitTest assembleRelease
```
