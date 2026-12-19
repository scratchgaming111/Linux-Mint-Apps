# Antigravity Autopilot (`agy-autopilot`)

A native Linux desktop and CLI `.deb` application (v1.2.0) that gates `agy --dangerously-skip-permissions` behind Face ID authentication (via `face-id-login`) by default, automatically falling back to your Linux user password (via PAM) when a face is not detected.

## Features
- **Face ID default with password fallback**: Uses `/usr/lib/face-id-login/pam-face-auth` by default (local sessions only) and checks account validity via `pam_acct_mgmt`. If Face ID is unavailable, skipped (`Ctrl+C`), times out, or does not detect/match your face, it falls back seamlessly to password-only PAM authentication without re-scanning the camera.
- **Password-gated auto-permissions**: Verifies your Linux account password and account status (`pam_authenticate` + `pam_acct_mgmt`) via standard PAM (`libpam.so.0`) before launching `agy --dangerously-skip-permissions`. Surfaces `PAM_TEXT_INFO` / `PAM_ERROR_MSG` prompts and rejects unsafe `PAM_PROMPT_ECHO_ON` password requests.
- **Native GTK 3 Desktop App**:
  - Password visibility toggle and live Caps Lock indicator.
  - Persistent recent workspace presets (up to 8 in `~/.config/agy-autopilot/state.json`) paired with a folder chooser.
  - Scrollable multi-line initial task prompt (`Ctrl+Enter` to submit) passing `--prompt-interactive`.
  - Collapsible **Session Options**: New Session / `--continue` / `--resume <id>`, `--model`, `--effort`, `--mode`, `--add-dir`, and `--sandbox`.
  - Launch audit log (`~/.local/state/agy-autopilot/history.log`, JSONL without prompts or secrets) with last-launch summary and **Recent Launches** viewer dialog.
- **Flexible CLI & GUI Dispatch**:
  - `--gui` opens the GTK 3 dialog; `--cli` forces terminal CLI authentication; `--password-only` skips Face ID and prompts directly for password.
  - `--history` prints recent launch audit records.
  - `--` passes all subsequent flags straight through to `agy` (including `-h` and `--version`).
  - Automatically opens the GUI only when `stdin` is not a TTY, a display (`DISPLAY` or `WAYLAND_DISPLAY`) is present, and no CLI-only flags (`-p`, `--print`, `--prompt`, `-c`, `--continue`, `-r`, `--resume`, `--conversation`) are specified.
- **Multi-Terminal Support**: Supports `gnome-terminal`, `xfce4-terminal`, `konsole`, `tilix`, `kitty`, `alacritty`, `mate-terminal`, and `x-terminal-emulator`, wrapping `agy` so non-zero exits pause for confirmation before closing.
- **Runs as your user**: Keeps your existing `~/.gemini` credentials, rules, and plugins intact.

## Usage
```bash
agy-autopilot                        # Face ID first, falls back to password in terminal
agy-autopilot --password-only        # Skip Face ID and prompt directly for password
agy-autopilot --gui                  # Open GTK 3 launcher dialog (auto-scans Face ID)
agy-autopilot --cli -p "Summarize"   # Force CLI mode with agy print flag
agy-autopilot --history              # View recent launch audit log
agy-autopilot -- --version           # Pass --version directly to agy
```

## Tests
```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Build `.deb`
```bash
./build-deb.sh
```
Output package: `dist/agy-autopilot_1.2.0_all.deb`

## Install
```bash
sudo apt install ./dist/agy-autopilot_1.2.0_all.deb
```
