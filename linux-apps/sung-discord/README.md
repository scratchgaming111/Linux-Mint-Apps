# Sung (Discord) — Standalone `.deb` Project

Standalone Debian/Ubuntu/Linux Mint `.deb` packaging project for the patched build of **[yappologistic/Sung](https://github.com/yappologistic/Sung)** with **native Rust Discord Rich Presence** ("Listening to") built directly into the application and its Settings UI.

Because it is packaged as **`sung-discord`** with its own filesystem paths (`/usr/bin/sung-discord`, `/usr/lib/sung-discord`, `sung-discord.desktop`), **Deb Manager** and **GitHub Uploader** track, release, and install it independently from upstream `sung-next` with **zero file conflicts** (so `apt-get install --no-remove` works cleanly alongside `sung-next`).

## Project Layout

- `patches/native-discord-rpc.patch` — unified git patch against `yappologistic/Sung` adding native Discord Rich Presence across `sung-model`, `sung-store`, `sung-desktop`, and `sung-app` (16 modified files + 3 new `discord.rs` files)
- `patches/base-commit.txt` — upstream commit hash and tag (`v1.0.1`) the patch targets
- `packaging/DEBIAN/` — `control.in`, `postinst`, `postrm`
- `build-deb.sh` — clones upstream, applies `patches/native-discord-rpc.patch`, compiles via `cargo xtask`, bundles `ytmusicapi`, and builds `dist/sung-discord_<version>_<arch>.deb`
- `update-upstream.sh` — updates `upstream/` and verifies the patch still applies cleanly
- `upstream/`, `vendor/`, `build/`, `dist/` — gitignored local directories

## Build `.deb`

### Full Source Build (requires Rust 1.100+)

```bash
./build-deb.sh
```

### Fast Repackage (from an already-compiled patched binary)

```bash
./build-deb.sh --prebuilt-binary ../sung/build/pkg/usr/lib/sung-next/sung-next \
    --share-dir ../sung/build/pkg/usr/share
```

The built package is written to `dist/sung-discord_<version>_<arch>.deb`.

## Install & Sync via Deb Manager

Deb Manager automatically scans `/home/linux/Projects` and lists `sung-discord` separately from `sung-next`:

```bash
deb-manager scan
deb-manager install sung-discord --sudo
```

Or install directly:

```bash
sudo apt install ./dist/sung-discord_1.0.1_amd64.deb
```

## Configuration

Launch **Sung (Discord)** (or run `sung-discord`) and configure your Discord Application ID directly in **Settings -> Discord**. Both `sung-next` and `sung-discord` share your existing Sung library and settings (`~/.config/sung-next`, `~/.local/share/sung-next`).

> **Note:** Don't run `sung-next` and `sung-discord` at the exact same time — both enforce the single-instance lock and share the same library database. Also disable the external Python bridge (`sung-discord-rpc --disable`) if you previously configured it, since Discord presence is built natively into `sung-discord`.

## Updating to a New Upstream Version

```bash
./update-upstream.sh
./build-deb.sh
```

Then run `github-uploader --sync-releases` (or Deb Manager) to publish and sync the new `sung-discord-v<version>` release.
