# Deb Manager

Native GTK 3 desktop application and CLI manager for upgrading **all system software** (APT, Flatpak, Snap, Firmware) as well as discovering, dragging & dropping, downloading, installing, and updating local `.deb` applications and project dependencies.

## Features (v1.6.0)

- **Full System Software Upgrades (APT, Flatpak, Snap, Firmware)**:
  - Runs proper system-wide APT upgrades (`apt-get upgrade --with-new-pkgs` or optional `apt-get dist-upgrade`), plus user & system Flatpak updates, Snap updates (`snap refresh`), and device firmware updates (`fwupdmgr`), alongside local `.deb` packages and project dependencies.
  - Supports **System & All-in-One Upgrade** from the header bar or Update Manager tab (with optional pre-upgrade `apt-get update` + URL refresh and `apt-get autoremove`).
- **Default `/home/linux/Project` Scanner**: Recursively walks `/home/linux/Project` (plus custom folders) to find `.deb` packages across `linux-apps/`, `game-mods/`, `system-and-themes/`, and `deb-output/`. Auto-migrates legacy `/home/linux/Projects` configs when that path does not exist, skips build/dependency trees (`build/pkg`, `DEBIAN`, `node_modules`, `target`, `.venv`, `venv`, `__pycache__`), prefers canonical project `dist/` builds over identical-version `deb-output/` mirrors so `Clean Up Older Builds` never trashes current packages, deduplicates strictly older builds, and compares versions using `apt_pkg.version_compare` (with `dpkg --compare-versions` fallback).
- **Architecture & Multi-Arch Awareness**: Queries `dpkg --print-architecture` and `dpkg --print-foreign-architectures` to flag incompatible `.deb` packages (`Incompatible Arch (<arch>)`) and track installed multi-arch packages accurately without overwriting host-arch state.
- **Smart Recommendations & Safety Guardrails**:
  - Highlights **Updates Available**, **Not Installed**, **Installed (Current)**, **Older than Installed**, and **Incompatible Arch**.
  - **Preview / Simulate** runs an unprivileged `apt-get -s` dry-run before modifying your system.
  - **Downgrade Guardrail** detects older `.deb` selections and requires explicit confirmation before passing `--allow-downgrades`.
  - **Clean Up Older Builds** moves superseded `.deb` builds to Trash (`gio trash` with fallback delete).
- **Async UI, Sorting & Context Menu**: Background scanning and package inspection, sortable table columns, right-click row context menu, and Tab 3 management for watched folders, configurable inbox directory, tracked `.deb` files, and tracked URLs.
- **Drag & Drop + Conditional URL & GitHub Release Downloader**:
  - Drag and drop `.deb` files, folders, direct `.deb` URLs, or GitHub repo/release URLs (`https://github.com/<owner>/<repo>` or `/releases/latest`) — GitHub releases automatically resolve the matching `.deb` asset for your host architecture.
  - Uses `ETag` / `If-None-Match` and `Last-Modified` / `If-Modified-Since` conditional HTTP checks (`304 Not Modified`) and surfaces per-URL errors cleanly.

## Build & Install `.deb`

```bash
./build-deb.sh
sudo apt install ./dist/deb-manager_1.6.0_all.deb
```

## CLI Usage

```bash
deb-manager                                  # Launch GTK 3 desktop app
deb-manager refresh [--sudo]                 # Refresh APT lists, Flatpak remotes & tracked URLs
deb-manager upgrade [--refresh] [--sudo] [-y] # Upgrade all system software (APT, Flatpak, Snap) + local .debs
deb-manager upgrade --full-upgrade --firmware --autoremove --sudo
deb-manager upgrade --dry-run                # Simulate full system upgrade without changes
deb-manager scan                             # List discovered .deb packages & recommendations
deb-manager scan --system [--json]           # List all system software updates (APT/Flatpak/Snap/Firmware)
deb-manager scan --all [--json]              # List both local .deb packages and system updates
deb-manager scan --recommended --json        # Output recommended packages as JSON
deb-manager install --recommended            # Install/update all recommended .deb packages
deb-manager install --all [--allow-downgrades] [--dry-run]
deb-manager install spotdl-manager [--sudo]
deb-manager remove <pkg...> [--sudo]         # Uninstall installed packages
deb-manager inspect <pkg-or-deb-path>        # Inspect control metadata & archive contents
deb-manager add ~/Downloads/some-app.deb
deb-manager remove-folder /path/to/folder
deb-manager add-url https://github.com/owner/repo/releases/latest
deb-manager list-urls
deb-manager remove-url https://example.com/app.deb
deb-manager update-urls                      # Conditional check for updates on saved URLs
deb-manager cleanup-old [--yes]              # Move superseded older .deb builds to Trash
```
