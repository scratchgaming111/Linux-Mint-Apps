#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
APPS_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"

mkdir -p "$BIN_DIR" "$APPS_DIR" "$ICON_DIR"
chmod +x "$ROOT/packaging/wsa-next-linux"

if command -v g++ >/dev/null 2>&1; then
    echo "Building native C++23 wsa-vsock-tool..."
    g++ -std=c++23 -O2 -Wall -Wextra -o "$ROOT/native/wsa-vsock-tool" "$ROOT/native/wsa_vsock_tool.cpp"
fi

ln -sf "$ROOT/packaging/wsa-next-linux" "$BIN_DIR/wsa-next-linux"
cp "$ROOT/packaging/wsa-next-linux.svg" "$ICON_DIR/wsa-next-linux.svg"
cp "$ROOT/packaging/wsa-next-linux.desktop" "$APPS_DIR/wsa-next-linux.desktop"
cp "$ROOT/packaging/wsa-next-linux-apk.desktop" "$APPS_DIR/wsa-next-linux-apk.desktop"

command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS_DIR" || true
if command -v xdg-mime >/dev/null 2>&1; then
    xdg-mime default wsa-next-linux-apk.desktop application/vnd.android.package-archive
fi
echo "Installed WSA-Next Linux and registered double-click .apk handler (wsa-next-linux-apk.desktop)."
