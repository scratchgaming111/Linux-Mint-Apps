# SpotDL Manager

Native GTK 3 desktop application and CLI wrapper for [spotDL](https://github.com/spotDL/spotify-downloader) (`v4.6.0`), packaged as a local `.deb` for Debian, Ubuntu, and Linux Mint.

## Features

- **Copy & Paste Playlists or Songs**: Paste Spotify playlist, album, track, artist URLs, `YouTubeURL|SpotifyURL` pairs, or plain song search queries (`Artist - Title`).
- **Pre-Flight Track Preview**: Click **Preview Tracks** (or run `spotdl-manager preview <queries...>`) to inspect track metadata (`Title`, `Artist`, `Album`, `Duration`, `Year`) and uncheck unwanted tracks before downloading.
- **Audio Format Selection**: Choose `mp3` (recommended default), `m4a`, `opus`, `flac`, `ogg`, or `wav`, plus bitrate quality and up to 16 download threads.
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
- **Rate-Limit Detection & Desktop Notifications**: Detects HTTP `429` / rate-limit messages with an in-app warning banner and sends desktop notifications on completion. Old `run_*` / `retry_*` session logs are automatically pruned to keep the latest 20.

## Build & Install `.deb`

The `.deb` package installs the bundled `spotdl` v4.6.0 executable to `/opt/spotdl-manager/bin/spotdl` and symlinks `/usr/bin/spotdl` alongside `/usr/bin/spotdl-manager`.

```bash
./build-deb.sh
sudo apt install ./dist/spotdl-manager_1.1.0_amd64.deb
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
```
