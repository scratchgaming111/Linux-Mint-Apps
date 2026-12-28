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
- `bridge/sung_discord_rpc.py` — Discord Rich Presence ("Listening to") MPRIS bridge (works with native, Flatpak, and Snap Discord)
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

## Discord Integration ("Listening to")

Sung includes a Spotify-style Discord Rich Presence bridge (`sung-discord-rpc`, also accessible via `sung-next --discord`). It uses Discord's `Listening` activity type (`type: 2`) with song title, artist, album, live progress bar timestamps, and HTTPS album cover art (via cached iTunes Search API lookup when Sung only exposes a local `file://` cover). Supports native Discord, **Flatpak Discord** (`com.discordapp.Discord`), Snap Discord, Vesktop, Canary, and PTB.

### One-Time Setup

1. Open [Discord Developer Applications](https://discord.com/developers/applications).
2. Click **New Application** and name it **Sung** (this name appears as `Listening to Sung`).
3. Copy the **Application ID** from **General Information**.
4. Configure Sung:
   ```bash
   sung-discord-rpc --setup <APPLICATION_ID>
   ```
5. Verify it works:
   ```bash
   sung-discord-rpc --status
   sung-discord-rpc --test
   ```

Once configured, Discord Rich Presence starts automatically whenever you launch `sung-next` and clears automatically when playback stops or Sung closes.

### Useful Options

```bash
# Change member-list status text: app ("Listening to Sung"), artist, or title
sung-discord-rpc --display app|artist|title

# Toggle options
sung-discord-rpc --artwork on|off
sung-discord-rpc --timestamps on|off
sung-discord-rpc --paused on|off
sung-discord-rpc --disable
sung-discord-rpc --enable

# Same commands also work via sung-next --discord
sung-next --discord --status
```

Settings are stored in `~/.config/sung-next/discord.toml` and cached artwork URLs in `~/.cache/sung-next/discord-art.json`.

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
