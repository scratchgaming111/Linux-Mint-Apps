#!/usr/bin/env bash
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_MODS_DIR="/home/linux/.steam/debian-installation/steamapps/common/Cookie Clicker/resources/app/mods/local"
MOD_DIR="${1:-$DEFAULT_MODS_DIR}/cookieModMenu"

mkdir -p "$MOD_DIR"
cp "$SRC_DIR/info.txt" "$MOD_DIR/info.txt"
cp "$SRC_DIR/main.js" "$MOD_DIR/main.js"
if [[ -f "$SRC_DIR/thumbnail.png" ]]; then
	cp "$SRC_DIR/thumbnail.png" "$MOD_DIR/thumbnail.png"
fi

echo "Installed Cookie Mod Menu to: $MOD_DIR"
