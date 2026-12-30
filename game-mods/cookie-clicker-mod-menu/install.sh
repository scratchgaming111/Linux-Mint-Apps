#!/usr/bin/env bash
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

find_mods_dir() {
	local candidates=(
		"$HOME/.steam/debian-installation/steamapps/common/Cookie Clicker/resources/app/mods/local"
		"$HOME/.steam/steam/steamapps/common/Cookie Clicker/resources/app/mods/local"
		"$HOME/.local/share/Steam/steamapps/common/Cookie Clicker/resources/app/mods/local"
		"$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/Cookie Clicker/resources/app/mods/local"
	)
	local d
	for d in "${candidates[@]}"; do
		if [[ -d "$(dirname "$(dirname "$d")")" ]]; then
			printf '%s\n' "$d"
			return 0
		fi
	done
	printf '%s\n' "${candidates[0]}"
}

if [[ "${1:-}" == "--uninstall" ]]; then
	MODS_DIR="${2:-$(find_mods_dir)}"
	MOD_DIR="$MODS_DIR/cookieModMenu"
	rm -rf "$MOD_DIR"
	echo "Removed Cookie Mod Menu from: $MOD_DIR"
	exit 0
fi

MODS_DIR="${1:-$(find_mods_dir)}"
MOD_DIR="$MODS_DIR/cookieModMenu"

mkdir -p "$MOD_DIR"
cp "$SRC_DIR/info.txt" "$MOD_DIR/info.txt"
cp "$SRC_DIR/main.js" "$MOD_DIR/main.js"
if [[ -f "$SRC_DIR/thumbnail.png" ]]; then
	cp "$SRC_DIR/thumbnail.png" "$MOD_DIR/thumbnail.png"
fi

echo "Installed Cookie Mod Menu v3.0 to: $MOD_DIR"
