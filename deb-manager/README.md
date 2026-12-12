# Deb Manager

Native GTK 3 desktop application and CLI manager for discovering, dragging & dropping, downloading, installing, and updating local `.deb` applications.

## Features (v1.1.0)

- **Default `/home/linux/Projects` Scanner**: Recursively walks `/home/linux/Projects` (plus custom folders) to find `.deb` packages, skips build/dependency trees (`build/pkg`, `DEBIAN`, `node_modules`, `target`, `.venv`, `venv`, `__pycache__`), deduplicates older builds, and compares versions using `apt_pkg.version_compare` (with `dpkg --compare-versions` fallback).
- **Architecture & Multi-Arch Awareness**: Queries `dpkg --print-architecture` and `dpkg --print-foreign-architectures` to flag incompatible `.deb` packages (`Incompatible Arch (<arch>)`) and track installed multi-arch packages accurately without overwriting host-arch state.
- **Smart Recommendations & Safety Guardrails**:
  - Highlights **Updates Available**, **Not Installed**, **Installed (Current)**, **Older than Installed**, and **Incompatible Arch**.
  - **Preview / Simulate** runs an unprivileged `apt-get -s install` dry-run before modifying your system.
  - **Downgrade Guardrail** detects older `.deb` selections and requires explicit confirmation before passing `--allow-downgrades`.
  - **Clean Up Older Builds** moves superseded `.deb` builds to Trash (`gio trash` with fallback delete).
- **Async UI, Sorting & Context Menu**: Background scanning and package inspection, sortable table columns, right-click row context menu, and Tab 2 management for watched folders, configurable inbox directory, tracked `.deb` files, and tracked URLs.
- **Drag & Drop + Conditional URL & GitHub Release Downloader**:
  - Drag and drop `.deb` files, folders, direct `.deb` URLs, or GitHub repo/release URLs (`https://github.com/<owner>/<repo>` or `/releases/latest`) — GitHub releases automatically resolve the matching `.deb` asset for your host architecture.
  - Uses `ETag` / `If-None-Match` and `Last-Modified` / `If-Modified-Since` conditional HTTP checks (`304 Not Modified`) and surfaces per-URL errors cleanly.

## Build & Install `.deb`

```bash
./build-deb.sh
sudo apt install ./dist/deb-manager_1.1.0_all.deb
```

## CLI Usage

```bash
deb-manager                                  # Launch GTK 3 desktop app
deb-manager scan                             # List discovered .deb packages & recommendations
deb-manager scan --recommended --json        # Output recommended packages as JSON
deb-manager install --recommended            # Install/update all recommended packages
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
