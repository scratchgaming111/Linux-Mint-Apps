# SpotDL Manager

Native GTK 3 desktop application and CLI wrapper for [spotDL](https://github.com/spotDL/spotify-downloader) (`v4.6.0`), packaged as a local `.deb` for Debian, Ubuntu, and Linux Mint.

## Features

- **AI Song Picker (`AI Song Picker` tab & `spotdl-manager ai`)**: Ask AI to pick songs by mood, genre, artist vibe, or your own library taste using Antigravity CLI (`agy`), local Ollama, or an OpenAI-compatible REST API. Supports entering a custom song count (`1–100` or `Auto`), **Pick & Download** in 1 step, **Pick Songs** to review reasons and check/uncheck tracks, library-aware duplicate avoidance, quick mood chips, and adding picks directly as Queue Boxes.
- **Interactive Queue Boxes**: Add, check/uncheck, reorder (`↑`/`↓`), deduplicate, drag-and-drop links or `.txt`/`.spotdl` files, run a single box (`▶`), edit, or delete individual boxes for Spotify playlists, albums, tracks, artists, `YouTubeURL|SpotifyURL` pairs, or song search queries (`Artist - Title`), with live type detection badges, status pills, multi-line **Paste & Split**, **Bulk Add**, `.txt` export/import, YouTube URL pairing, keyboard shortcuts (`Ctrl+N`, `Ctrl+P`, `Ctrl+Enter`, `Esc`), and persistent queue state.
- **Pre-Flight Track Preview**: Click **Preview Checked** (or preview a single box, or run `spotdl-manager preview <queries...>`) to search/filter tracks (`Title`, `Artist`, `Album`, `Duration`, `Year`), uncheck unwanted tracks, or add selected tracks as individual queue boxes.
- **Audio Format & Advanced Options**: Choose `mp3` (recommended default), `m4a`, `opus`, `flac`, `ogg`, or `wav`, bitrate quality, up to 16 download threads, configurable retries, multi-provider audio fallback (`YouTube Music`, `YouTube`, `SoundCloud`, `Bandcamp`, `Piped`), SponsorBlock segment skipping, explicit track filtering, `.m3u8` playlist generation, download archive tracking, existing-song scanning, `.lrc` synced lyrics, Netscape `cookies.txt`, `--ytm-data`, proxy, custom `--yt-dlp-args`, and max filename length.
- **Library Stats & Setup Diagnostics**: Scan your destination music folder from the header bar (`Library Stats` or `spotdl-manager library`) for track counts, disk usage, `.lrc` count, and format breakdown, and check/install `spotdl`, `ffmpeg`, and `deno` via **Check Setup**.
- **Smart Destination Folder & Quick-Pick**: Defaults to `/media/linux/A8C09A88C09A5BFE/Music` when mounted or automatically falls back to `~/Music` on unconfigured systems, with a **Drives** quick-pick menu for `~/Music` and mounted `/media/$USER/*` drives plus mount safety checks.
- **Folder Organization Presets**:
  - **Recommended**: `Artist / Year - Album / Track` (`{artist}/{year} - {album}/{track-number} - {title}.{output-ext}`)
  - `Artist / Album / Track`
  - `Artist / Title` (one folder per artist)
  - `Year / Artist / Title` or `Year / Artist / Album / Track`
  - `Release Date / Artist / Title`
  - `Playlist / Artist / Title` or `Playlist / # - Artists - Title`
  - Custom template support
- **Two-Phase Failed Download Handling & Interactive Repair**:
  - Any song that fails in Phase 1 is automatically **set aside** separately.
  - After successful downloads finish, Phase 2 **automatically retries** failed songs using single-threaded fallback (`youtube-music` + `youtube`).
  - Remaining failures stay in the **Failed Downloads** tab (and `<Destination>/_Failed_Downloads/failed_downloads.txt`), where you can double-click or use **Fix with YouTube URL / Edit Query** to pair a `YouTubeURL|SpotifyURL` or refine the query and retry immediately.
  - Matching tracks that succeed later are automatically pruned from the failed queue.
- **Synced Playlist Profiles**: Save named playlist profiles in `~/.config/spotdl-manager/playlists.json` and incrementally sync newly added tracks from the **Synced Playlists** tab or via `spotdl-manager playlists` / `spotdl-manager sync`.
- **Live Session Tracks, History & Failed Repair**: Monitor downloaded, skipped, and failed tracks live in **Session Tracks**, inspect past runs in **History** (with 1-click re-queuing), and use **Find on YouTube** / **Paste YT** or **Send to Boxes** in **Failed Downloads**.
- **Rate-Limit Detection & Desktop Notifications**: Detects HTTP `429` / rate-limit messages with an in-app warning banner and sends desktop notifications on completion. Old `run_*` / `retry_*` session logs are automatically pruned to keep the latest 20.

## Build & Install `.deb`

The `.deb` package installs the bundled `spotdl` v4.6.0 executable to `/opt/spotdl-manager/bin/spotdl` and symlinks `/usr/bin/spotdl` alongside `/usr/bin/spotdl-manager`.

```bash
./build-deb.sh
sudo apt install ./dist/spotdl-manager_1.3.0_amd64.deb
```

## Usage

### Desktop App
Launch **SpotDL Manager** from your Applications menu (**Projects** category), or run:
```bash
spotdl-manager
```

### CLI
```bash
spotdl-manager status
spotdl-manager presets
spotdl-manager preview "https://open.spotify.com/playlist/..."
spotdl-manager download "https://open.spotify.com/playlist/..."
spotdl-manager download "https://open.spotify.com/track/..." --format mp3 --preset artist_year_album
spotdl-manager retry-failed
spotdl-manager playlists
spotdl-manager playlists --add "Workout" "https://open.spotify.com/playlist/..." --preset playlist_numbered
spotdl-manager sync "Workout"
spotdl-manager sync
spotdl-manager queue --add "https://open.spotify.com/track/..." "The Weeknd - Blinding Lights"
spotdl-manager queue --download
spotdl-manager history
spotdl-manager library
spotdl-manager ai "Pick a dreamy synthwave song for night driving" --download
spotdl-manager ai "Pick 3 upbeat workout songs" --add-boxes
```
