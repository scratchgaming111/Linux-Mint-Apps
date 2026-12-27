#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UPSTREAM_DIR="$ROOT_DIR/upstream"
UPSTREAM_URL="https://github.com/yappologistic/Sung.git"

if [ ! -d "$UPSTREAM_DIR/.git" ]; then
    git clone --depth 1 "$UPSTREAM_URL" "$UPSTREAM_DIR"
else
    OLD_VER="$(sed -n '/^\[workspace.package\]/,/^\[/s/^version = "\(.*\)"/\1/p' "$UPSTREAM_DIR/Cargo.toml" | head -n1)"
    git -C "$UPSTREAM_DIR" pull --ff-only
    NEW_VER="$(sed -n '/^\[workspace.package\]/,/^\[/s/^version = "\(.*\)"/\1/p' "$UPSTREAM_DIR/Cargo.toml" | head -n1)"
    echo "Upstream version: ${OLD_VER:-unknown} -> ${NEW_VER:-unknown}"
fi
