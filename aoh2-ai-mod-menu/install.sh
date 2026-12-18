#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"
AUTOSTART_DIR="$HOME/.config/autostart"

if [[ "${1:-}" == "--uninstall" ]]; then
    pkill -f "aoh2_mod_menu\.main" >/dev/null 2>&1 || true
    python3 "$PROJECT_DIR/bridge/patch_jar.py" --uninstall
    rm -f "$BIN_DIR/aoh2-mod-menu" "$APP_DIR/aoh2-mod-menu.desktop" "$AUTOSTART_DIR/aoh2-mod-menu.desktop"
    echo "Uninstalled AoH2 AI Mod Menu and restored original AoC2.jar."
    exit 0
fi

python3 "$PROJECT_DIR/bridge/patch_jar.py" --install

mkdir -p "$BIN_DIR" "$APP_DIR" "$AUTOSTART_DIR"

cat > "$BIN_DIR/aoh2-mod-menu" << EOF
#!/usr/bin/env bash
export PYTHONPATH="$PROJECT_DIR\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m aoh2_mod_menu.main "\$@"
EOF
chmod +x "$BIN_DIR/aoh2-mod-menu"

cat > "$APP_DIR/aoh2-mod-menu.desktop" << EOF
[Desktop Entry]
Name=AoH2 AI Mod Menu
Comment=Ins (Fn+Del) / Ctrl+Shift+M in-game AI Mod Menu for Age of History II (Single Player)
Exec=$BIN_DIR/aoh2-mod-menu
Icon=steam_icon_603850
Terminal=false
Type=Application
Categories=Projects;
EOF

cat > "$AUTOSTART_DIR/aoh2-mod-menu.desktop" << EOF
[Desktop Entry]
Name=AoH2 AI Mod Menu (Tray Listener)
Comment=Background hotkey listener (Ins / Ctrl+Shift+M) for Age of History II
Exec=$BIN_DIR/aoh2-mod-menu --hidden
Icon=steam_icon_603850
Terminal=false
Type=Application
X-GNOME-Autostart-enabled=true
EOF

if [[ -n "${DISPLAY:-}" || -S /tmp/.X11-unix/X0 ]]; then
    export DISPLAY="${DISPLAY:-:0}"
    echo "Starting AoH2 AI Mod Menu background hotkey listener..."
    if command -v systemd-run >/dev/null 2>&1; then
        systemctl --user stop aoh2-mod-menu.service >/dev/null 2>&1 || true
        systemd-run --user --collect --unit="aoh2-mod-menu" \
            --setenv="DISPLAY=$DISPLAY" \
            --setenv="XAUTHORITY=${XAUTHORITY:-$HOME/.Xauthority}" \
            --setenv="DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/$(id -u)/bus}" \
            "$BIN_DIR/aoh2-mod-menu" --replace --hidden >/dev/null 2>&1
    elif command -v setsid >/dev/null 2>&1; then
        setsid -f "$BIN_DIR/aoh2-mod-menu" --replace --hidden </dev/null >/dev/null 2>&1
    else
        nohup "$BIN_DIR/aoh2-mod-menu" --replace --hidden </dev/null >/dev/null 2>&1 &
    fi
fi

echo "Installed!"
echo "  Launcher: $BIN_DIR/aoh2-mod-menu"
echo "  Desktop entry: $APP_DIR/aoh2-mod-menu.desktop (Category: Projects)"
echo "  Autostart entry: $AUTOSTART_DIR/aoh2-mod-menu.desktop"
echo "  Hotkeys: Ins (Fn+Del) or Ctrl+Shift+M (plus Bind Extra Key in the menu)"
