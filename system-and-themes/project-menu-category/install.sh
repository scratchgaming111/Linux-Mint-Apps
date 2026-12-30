#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DIR_TARGET="${XDG_DATA_HOME:-$HOME/.local/share}/desktop-directories/project-category.directory"
MENU_TARGET="${XDG_CONFIG_HOME:-$HOME/.config}/menus/applications-merged/project-category.menu"

if [ "${1:-}" = "--uninstall" ]; then
    rm -f "$DIR_TARGET" "$MENU_TARGET"
    echo "Removed Project menu category files."
    exit 0
fi

mkdir -p "$(dirname "$DIR_TARGET")" "$(dirname "$MENU_TARGET")"
cp -f "$SCRIPT_DIR/project-category.directory" "$DIR_TARGET"
cp -f "$SCRIPT_DIR/project-category.menu" "$MENU_TARGET"
chmod 0644 "$DIR_TARGET" "$MENU_TARGET"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${XDG_DATA_HOME:-$HOME/.local/share}/applications" >/dev/null 2>&1 || true
fi

# Touch applications-merged dir so Cinnamon/menu monitors reload immediately.
touch "$(dirname "$MENU_TARGET")"

echo "Installed Project menu category:"
echo "  Directory: $DIR_TARGET"
echo "  Menu:      $MENU_TARGET"
