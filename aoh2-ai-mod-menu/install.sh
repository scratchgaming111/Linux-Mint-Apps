#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"

if [[ "${1:-}" == "--uninstall" ]]; then
    python3 "$PROJECT_DIR/bridge/patch_jar.py" --uninstall
    rm -f "$BIN_DIR/aoh2-mod-menu" "$APP_DIR/aoh2-mod-menu.desktop"
    echo "Uninstalled AoH2 AI Mod Menu and restored original AoC2.jar."
    exit 0
fi

python3 "$PROJECT_DIR/bridge/patch_jar.py" --install

mkdir -p "$BIN_DIR" "$APP_DIR"

cat > "$BIN_DIR/aoh2-mod-menu" << EOF
#!/usr/bin/env bash
export PYTHONPATH="$PROJECT_DIR\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m aoh2_mod_menu.main "\$@"
EOF
chmod +x "$BIN_DIR/aoh2-mod-menu"

cat > "$APP_DIR/aoh2-mod-menu.desktop" << EOF
[Desktop Entry]
Name=AoH2 AI Mod Menu
Comment=Ins (Fn+Del) in-game AI Mod Menu for Age of History II (Single Player)
Exec=$BIN_DIR/aoh2-mod-menu
Icon=steam_icon_603850
Terminal=false
Type=Application
Categories=Projects;
EOF

if pgrep -f "aoh2_mod_menu\.main" >/dev/null 2>&1; then
    echo "Restarting running AoH2 AI Mod Menu instance so new hotkey/changes take effect..."
    if command -v setsid >/dev/null 2>&1; then
        setsid -f "$BIN_DIR/aoh2-mod-menu" --replace --hidden </dev/null >/dev/null 2>&1
    else
        nohup "$BIN_DIR/aoh2-mod-menu" --replace --hidden </dev/null >/dev/null 2>&1 &
    fi
fi

echo "Installed!"
echo "  Launcher: $BIN_DIR/aoh2-mod-menu"
echo "  Desktop entry: $APP_DIR/aoh2-mod-menu.desktop (Category: Projects)"
echo "  Run 'aoh2-mod-menu' (or open from Projects menu), launch Age of History II, and press Ins (Fn+Del) in game!"
