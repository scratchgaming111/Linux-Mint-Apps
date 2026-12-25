# MovieDex Linux

A **100% native Linux Mint / Ubuntu `.deb` desktop application** inspired by [kodify-js/MovieDex](https://github.com/kodify-js/MovieDex) — built with **PyQt6**, embedded **`libmpv2` (X11)**, and local **SQLite** storage.

**Zero localhost servers, zero Electron/Node, zero browser wrappers, zero cloud accounts required.**

## Features

- **TokyoNight-Sapphire Dark UI**: Matching the workspace desktop theme (`#161822`, `#12141c`, `#1e2230`, `#7dcfff`, `#7aa2f7`).
- **Movies & TV Discovery (TMDB v3/v4 Direct HTTPS)**:
  - Auto-rotating Hero Banner with backdrop scrim
  - Trending, Popular, Top Rated, and Genre carousels
  - Full details modal: official trailers, cast, seasons & episodes browser, recommendations, and **Where to Watch** availability by region
  - Works out of the box in **Demo Mode** with open-source Blender films even before adding a TMDB API key
- **Embedded Native `libmpv2` Player (`ctypes` X11)**:
  - Plays official YouTube trailers (via `yt-dlp`), local `.mp4`/`.mkv`/`.webm`/`.avi` files, and user-supplied HLS `.m3u8`/HTTP streams directly inside the window
  - Auto-saving **resume position** in SQLite
  - Transport controls: seek bar, skip `-10s` / `+15s`, volume/mute, speed selector (`0.5x–2.0x`), audio & subtitle track selector, external `.srt`/`.vtt` loader, fullscreen (`F`), keyboard shortcuts (`Space`, `←/→`, `↑/↓`, `M`, `F`, `Esc`), and external player fallback (`mpv`/`celluloid`/`vlc`)
- **Local Media Library**:
  - Recursive folder scanner with filename title/year/`SxxExx` parsing
  - Automatic sidecar `.srt`/`.vtt`/`.ass` subtitle matching
  - Link local video files directly to TMDB entries
- **Direct Stream Bookmarks**: Save and play your own HLS, direct video, or self-hosted LAN URLs
- **Local SQLite Storage**: Watchlist (`My List`), watch history, resume positions, API metadata cache, and disk poster/backdrop cache

> **Note:** Unlike the upstream Flutter app, `moviedex-linux` does **not** bundle unauthorized third-party streaming/piracy scrapers (`vidsrc`, `autoembed`, `vidzee`, `gogo`, `rivestream`).

## Quick Start

### Build the `.deb` package

```bash
./build-deb.sh
```

Output: `dist/moviedex-linux_1.0.1_all.deb`

### Install on Linux Mint / Ubuntu

```bash
sudo apt install ./dist/moviedex-linux_1.0.1_all.deb
```

### Run

```bash
moviedex-linux                 # Launch desktop GUI
moviedex-linux --status        # Show diagnostics (libmpv2, yt-dlp, DB, TMDB key)
moviedex-linux --scan ~/Videos # Index local videos into SQLite
moviedex-linux --play file.mp4 # Play directly in embedded libmpv2
```

## TMDB API Key Setup (Optional)

1. Create a free API key at [themoviedb.org](https://www.themoviedb.org/settings/api).
2. Store `TMDB_API_KEY` as a **global key in Env Manager** (automatically detected with zero duplication), paste it in **Settings → TMDB API Key**, **or** put `TMDB_API_KEY=...` in `~/.config/moviedex-linux/.env` (see `.env.example`).

## Run Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
