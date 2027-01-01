# Sung (`.deb` Package Project)

Debian/Ubuntu/Linux Mint `.deb` packaging project for **[yappologistic/Sung](https://github.com/yappologistic/Sung)** (`sung-next`), a native Rust/Rune music player for YouTube Music, local files, Subsonic/Navidrome, Jellyfin, and Cider (no embedded browser).

## Recommended Setup (Linux Mint 27 / Ubuntu 24.04–26.04)

| Component | Choice | Why |
|---|---|---|
| Binary | Official verified release (`--mode release`, default) | Avoids installing Rust 1.100, `libclang-dev`, `cmake`, and 10+ min fat-LTO compile; verified against upstream `SHA256SUMS` |
| Source build | Optional (`--mode source`) | Uses `upstream/` with `cargo xtask install --prefix /usr --destdir ...` if you install Rust 1.100+ and dev headers |
| `libpipewire` | `libpipewire-0.3-0t64 \| libpipewire-0.3-0` | Matches Ubuntu 24.04+/Mint 27 `t64` package rename |
| `ytmusicapi` | Bundled pure-Python wheel in `/usr/lib/sung-next/pylib/` | `python3-ytmusicapi` is not in Ubuntu/Mint apt repos; only dependency (`python3-requests`) comes from apt |
| `yt-dlp` | System `yt-dlp` apt package (or user venv) | Already available via apt; kept cleanly upgradeable |
| User venv override | `~/.local/lib/sung/runtime/bin/python` | Wrapper skips `PYTHONPATH` when this venv exists, so upgraded `yt-dlp`/`ytmusicapi` always win |

## Project Layout

- `upstream/` — cloned `https://github.com/yappologistic/Sung` repository (gitignored)
- `vendor/` — cached release tarball, `SHA256SUMS`, and `ytmusicapi` wheel (gitignored)
- `packaging/DEBIAN/` — `control.in`, `postinst`, `postrm`
- `bridge/sung_sync_server.py` — LAN HTTP server for Android star ratings sync and PC `spotdl` dispatch
- `build-deb.sh` — builds `dist/sung-next_<version>_<arch>.deb`
- `update-upstream.sh` — pulls latest commits in `upstream/`

## Build & Install

```bash
cd /home/linux/Project/linux-apps/sung

# Build .deb from verified GitHub release (default) + bundled ytmusicapi
./build-deb.sh

# Install (pulls in any missing apt dependencies automatically)
sudo apt install ./dist/sung-next_1.0.0_amd64.deb

# Launch
sung-next
```

### Other Build Options

```bash
# Re-download latest cached release files and ytmusicapi wheel
./build-deb.sh --refresh

# Build without bundling ytmusicapi (if you manage your own venv/package)
./build-deb.sh --no-bundle-ytmusicapi

# Compile from upstream/ source (requires Rust 1.100+, cmake, libclang-dev,
# libpipewire-0.3-dev, libasound2-dev)
./build-deb.sh --mode source
```

### Uninstall

```bash
sudo apt remove sung-next
```

Your settings (`~/.config/sung-next`), library (`~/.local/share/sung-next`), and cache (`~/.cache/sung-next`) are preserved.

## Troubleshooting

- **Some YouTube songs cut off early**: install a JavaScript runtime (recommended in `.deb` metadata):
  ```bash
  sudo apt install nodejs
  ```
- **YouTube changes break playback or browsing**: give Sung its own up-to-date Python runtime (the `sung-next` wrapper automatically detects and prefers it over the bundled `ytmusicapi` and system `yt-dlp`):
  ```bash
  sudo apt install python3-venv
  python3 -m venv ~/.local/lib/sung/runtime
  ~/.local/lib/sung/runtime/bin/pip install --upgrade 'yt-dlp[default]' ytmusicapi
  ```
- **Media keys / shortcuts**: bind `sung-next --play-pause`, `sung-next --next`, and `sung-next --previous`.
- **Update to a newer Sung release**:
  ```bash
  ./update-upstream.sh
  ./build-deb.sh --refresh
  sudo apt install ./dist/sung-next_*_amd64.deb
  ```

## Pixel 10 Android App (`Sung+` v2.0.0 — Android 17 / API 37 Only)

`android/` now holds the unified, **Google Pixel 10-only** (`minSdk = 37`, `targetSdk = 37`, `compileSdk = 37`, `arm64-v8a`) APK project (`com.sung.player.plus`), with the Wear OS module removed. It converts the Sung Linux feature set to native Android/Compose:

- **Streaming & Discovery**: YouTube Music Home, Search (All/Songs/Albums/Artists/Playlists/Podcasts/Videos), Discover (New Releases, 68-country Charts, Moods & Genres, Podcasts), Auto Radio
- **spotDL & Offline Music**: Paste Spotify track/album/playlist links (or share straight to Sung+) to match & download offline on Pixel 10 or dispatch to PC `spotdl` via `sung_sync_server.py` (`/api/spotdl/start`); auto-cache toggle & storage limit
- **Local Files & Music Servers**: Android `MediaStore` scanner (with `.lrc` sidecar lyrics) + native Subsonic/Navidrome & Jellyfin clients
- **Library & Taste**: Likes, playlists & folders, Smart Playlists rule builder, `Rating` folder (0.0–5.0 half-stars, 5-min safeguard, time-weighted averaging, Weighted Mix), inline 5-star bars in Mini Player & song rows, "Not for me" blocklist, Pinned items, Following, Saved Queue Sessions, Statistics & rating distribution chart
- **Sound & Stages**: Real 5-band `Equalizer`, `BassBoost`, `Virtualizer`, LUFS `LoudnessEnhancer`, Speed/Pitch, Crossfade, Sleep Timer + Stop-at-time-of-day, 5 Now Playing stages (`Cover`, `Records`, `Horizon`, `Words`, `Visualizer`), synced LRCLib lyrics with tap-to-seek & offline Romanization (Hangul/Kana/Cyrillic/Greek), seasonal particles, and TokyoNight-Sapphire / AMOLED / Slate / cover-adaptive themes
- **Wireless Sync**: Automatic bidirectional ADB wireless sync with `sung_adb_sync.py` and LAN star ratings sync via `sung_sync_server.py`

### Build & Deploy to Pixel 10

```bash
cd /home/linux/Project/linux-apps/sung

# Build APK only (collected to /home/linux/Project/android-output/sung-plus-pixel10_2.0.0.apk)
./android/build-apk.sh

# Build + install + launch on connected Google Pixel 10 (enforces API 37+)
./deploy-android.sh
```
