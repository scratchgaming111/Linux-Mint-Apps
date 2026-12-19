# Script2Deb

Native GTK 3 desktop application and CLI tool for Debian, Ubuntu, and Linux Mint that lets you inspect, package, install, run, and uninstall `.sh`, `.run`, Python, and other Linux scripts cleanly as native `.deb` packages.

## Why `.deb` Packaging Is Recommended

Instead of manually running `chmod +x`, dropping scripts into random folders, or losing track of installed files, Script2Deb wraps your script in a standards-compliant `.deb` package:

- **Automatic inspection**: Detects shebangs, ELF architectures (`amd64`, `i386`, `arm64`, `armhf`, `riscv64`), self-extracting `.run` installers, missing executable bits, Windows CRLF line endings, and common external CLI/GUI dependencies (`curl`, `wget`, `jq`, `zenity`, `notify-send` -> `libnotify-bin`, `wl-copy` -> `wl-clipboard`, etc.).
- **Clean system integration**: Places the script under `/opt/script2deb/<package>/`, adds a `/usr/bin/<command>` wrapper, and optionally adds an Applications menu `.desktop` launcher, custom PNG/SVG icon (auto-sized from PNG IHDR), `/etc/xdg/autostart` entry, or `/usr/lib/systemd/user/<package>.service` unit.
- **Safe sibling bundling**: Optional parent-directory bundling automatically excludes `.git`, `__pycache__`, `.venv`, `venv`, `node_modules`, `build`, `dist`, and `*.deb`, prevents double-copying the main script, previews all staged files, and guards against huge (>200 files / >50 MiB) or personal directories (`~`, `~/Downloads`, `~/Desktop`).
- **Interactive guided `.run` runner**: Includes a **Run Installer Once** tab with direct file selection, **Stop** process-group termination, and **Send Stdin** support for interactive `[y/N]` prompts.
- **Easy upgrades & removal**: Every installed script is tracked by `dpkg`/`apt` and can be inspected (`dpkg -L`), loaded back into the builder with a bumped patch version for upgrades, or removed cleanly in one click from the **Installed Scripts** tab or with `sudo apt remove <package>`.

## Preferences

Default `maintainer`, `default_output_dir`, and `default_category` settings are stored in `~/.config/script2deb/config.json` and can be saved directly from the GUI.

## Usage

### Desktop GUI
Launch **Script2Deb** from your Applications menu, or run:
```bash
script2deb
script2deb gui /path/to/mytool.sh
```

### CLI
```bash
script2deb inspect mytool.sh
script2deb build mytool.sh --out ~/Downloads --maintainer "Your Name <you@example.com>"
script2deb build service.sh --systemd-user --out ~/Downloads
script2deb build app.sh --bundle-dir --force-bundle --out ~/Downloads
script2deb install mytool.sh
script2deb run vendor-installer.run --root
script2deb list
script2deb uninstall mytool
```

## Building the `.deb` Package
```bash
./build-deb.sh
sudo apt install ./dist/script2deb_1.1.0_all.deb
```
