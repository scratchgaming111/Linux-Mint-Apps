# Script Runner

GTK 3 drag-and-drop runner for `.deb`, `.sh`, `.run`, and Linux scripts — runs in **standard mode** by default with an on-demand **Run as Admin** button.

## Features

- **Standard Mode by Default (No Admin Required)**: Opens directly into the drag-and-drop workspace so you can queue, inspect, simulate `.deb` packages (`apt-get -s`), and run scripts/binaries as a standard user with no password prompt.
- **On-Demand `Run as Admin`**: Every script row has a dedicated **Run as Admin** button (plus **Run Selected as Admin** for batches and **Unlock Admin / Lock Admin** in the header bar). Admin authentication (`sudo -S -k -p "" -v`) is only requested when you choose an admin action.
- **Automatic File Detection**:
  - `.deb` packages (inspects package metadata via `dpkg-deb`, supports `apt-get -s` dry-run simulation without admin and `apt-get install -y --reinstall` with admin)
  - `.sh`, `.bash`, `.zsh`, `.dash`, `.ksh`, `.fish` scripts (parses shebangs, detects CRLF line endings and normalizes on the fly)
  - `.run` & `.bin` installers (distinguishes Makeself/shell hybrid installers from ELF binaries, auto-applies `+x` when needed)
  - `.py`, `.pl`, `.rb`, `.js`, `.AppImage`, extensionless `#!` scripts / ELF binaries, and folders
- **Built-in Interactive PTY Console & External Terminal Mode**: Streams output live in the app with an interactive stdin box for prompts, or opens scripts in an external desktop terminal.
- **One-Click Lock Admin**: Clears any cached in-memory credential and resets `sudo -k`, returning to standard mode.

## Build the `.deb` Package

```bash
cd /home/linux/Projects/linux-apps/script-runner
./build-deb.sh
```

The package is written to `dist/script-runner_1.1.0_all.deb`.

## Install / Upgrade

```bash
sudo apt install ./dist/script-runner_1.1.0_all.deb
```

Or install it using **Deb Manager**, then launch **Script Runner** from the **Projects** menu category or run `script-runner`.

## Run Tests

```bash
python3 -m unittest discover -s /home/linux/Projects/linux-apps/script-runner/tests -v
```
