#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UPSTREAM_DIR="$ROOT_DIR/upstream"
UPSTREAM_URL="https://github.com/yappologistic/Sung.git"
PATCH_FILE="$ROOT_DIR/patches/native-discord-rpc.patch"

if [ ! -d "$UPSTREAM_DIR/.git" ]; then
    git clone --depth 1 "$UPSTREAM_URL" "$UPSTREAM_DIR"
else
    OLD_VER="$(sed -n '/^\[workspace.package\]/,/^\[/s/^version = "\(.*\)"/\1/p' "$UPSTREAM_DIR/Cargo.toml" | head -n1)"
    git -C "$UPSTREAM_DIR" checkout -- .
    git -C "$UPSTREAM_DIR" clean -fd crates/
    git -C "$UPSTREAM_DIR" pull --ff-only
    NEW_VER="$(sed -n '/^\[workspace.package\]/,/^\[/s/^version = "\(.*\)"/\1/p' "$UPSTREAM_DIR/Cargo.toml" | head -n1)"
    echo "Upstream version: ${OLD_VER:-unknown} -> ${NEW_VER:-unknown}"
fi

if [ -f "$PATCH_FILE" ]; then
    if git -C "$UPSTREAM_DIR" apply --check "$PATCH_FILE"; then
        echo "Patch check passed: $PATCH_FILE applies cleanly."
    else
        echo "Warning: $PATCH_FILE no longer applies cleanly against the latest upstream commit." >&2
        exit 1
    fi
fi
