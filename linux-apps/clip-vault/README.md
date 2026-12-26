# Clip Vault

Offline encrypted clipboard history & snippet manager for Linux (PyQt6 + SQLite + Fernet). **No localhost / no web server / no sockets.**

## Features
- Fernet (AES-128-CBC + HMAC-SHA256) encryption at rest with 0600 local keyfile by default
- Optional Master Password lock using PBKDF2-SHA256 (390,000 iterations)
- Automatic sensitive-string detection (API keys, JWTs, private keys, password assignments) with configurable TTL auto-expiry
- Text and PNG image clipboard history, pinning, tags, live search, and system tray controls
- Encrypted reusable snippets library
- CLI (`clip-vault list|add|snippets|prune|clear|stats`)
- TokyoNight-Sapphire dark theme by default

## Build `.deb`
```bash
chmod +x build-deb.sh
./build-deb.sh
sudo apt install ./dist/clip-vault_1.0.0_all.deb
```
