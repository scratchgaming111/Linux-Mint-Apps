# Env Manager

Centralized API key & `.env` vault desktop app (PyQt6), CLI, and Python library for Linux Mint / Ubuntu. Store keys once in GNOME Keyring (`libsecret`) with an atomic `0600` JSON fallback, test them live, and let every project reuse them safely without duplicating secrets.

## Features

- **Global & Per-Project Profiles**: Store shared API keys once (e.g. `FINNHUB_API_KEY`, `GITHUB_TOKEN`, `OPENAI_API_KEY`) and inherit or override them per project.
- **Live API Key Testing**: Auto-detects provider from key name and tests live against GitHub, Finnhub, Twelve Data, Alpha Vantage, Financial Modeling Prep, Polygon.io, Tiingo, Marketstack, OpenAI, Anthropic, Google Gemini, or any custom URL template (`{KEY}`), with secret redaction.
- **3 Ways Projects Use Env Manager**:
  1. **Symlinked `.env` (default)**: Links `<project>/.env` → `~/.local/share/env-manager/generated/<profile>.env` (`0600`) so updating a key updates every project immediately, while automatically adding `.env` rules to `.gitignore`.
  2. **Runtime Injection (no `.env` on disk)**: `env-manager run --profile my-app -- python3 app.py`
  3. **Shell / Python Helpers**: `eval "$(env-manager export my-app)"` or `from env_manager import load_env, get_key`.
- **`.env` / `.env.example` Paste, Scanner & Exporter**: Paste multi-line `.env` or `.env.example` blocks directly (with live preview, comment handling, blank-value protection, and global-key linking), scan `/home/linux/Projects` to import keys in one click, and export value-stripped `.env.example` templates safe for GitHub.

## CLI Usage

```bash
env-manager                                         # Launch desktop GUI
env-manager status                                  # Show vault path, keyring backend, profiles
env-manager set FINNHUB_API_KEY -                   # Store key safely (prompts without echo)
env-manager list                                    # List keys (masked by default)
env-manager import watch/pixel-watch-stocks/.env.example --profile pixel-watch-stocks
env-manager import-text --profile pixel-watch-stocks # Paste multi-line .env text (Ctrl-D to finish)
env-manager create-profile pixel-watch-stocks --folder /home/linux/Projects/watch/pixel-watch-stocks --link-mode symlink
env-manager sync --all                              # Link/write .env and protect .gitignore
env-manager test --all                              # Test all keys live
env-manager run --profile pixel-watch-stocks -- ./deploy.sh
env-manager scan /home/linux/Projects               # Discover .env & .env.example files
```

## Build `.deb` Package

```bash
./build-deb.sh
```

The package is written to `dist/env-manager_1.1.0_all.deb`.

## Install

```bash
sudo apt install ./dist/env-manager_1.1.0_all.deb
```
