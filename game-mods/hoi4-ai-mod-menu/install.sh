#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"
AUTOSTART_DIR="$HOME/.config/autostart"
HOI4_MOD_DIR="$HOME/.local/share/Paradox Interactive/Hearts of Iron IV/mod/hoi4_ai_mod_menu"
HOI4_MOD_DESC="$HOME/.local/share/Paradox Interactive/Hearts of Iron IV/mod/hoi4_ai_mod_menu.mod"

if [[ "${1:-}" == "--uninstall" ]]; then
    pkill -f "hoi4_mod_menu\.main" >/dev/null 2>&1 || true
    rm -f "$BIN_DIR/hoi4-mod-menu" "$APP_DIR/hoi4-mod-menu.desktop" "$AUTOSTART_DIR/hoi4-mod-menu.desktop"
    rm -rf "$HOI4_MOD_DIR" "$HOI4_MOD_DESC"
    echo "Uninstalled HOI4 AI Mod Menu and removed companion mod."
    exit 0
fi

# Install & enable companion HOI4 mod automatically
PYTHONPATH="$PROJECT_DIR${PYTHONPATH:+:$PYTHONPATH}" python3 -c "
from hoi4_mod_menu.paths import HOI4FilesManager
from hoi4_mod_menu.mod_generator import CompanionModManager
files = HOI4FilesManager()
mgr = CompanionModManager(files)
res = mgr.install(enable_in_launcher=True)
print('Companion mod installed:', res['mod_dir'])
print('  Supported version:', res['supported_version'])
print('  Techs indexed:', res['tech_count'])
print('  Equipment indexed:', res['equipment_count'])
print('  Enabled in dlc_load.json:', res['enabled'])
"

mkdir -p "$BIN_DIR" "$APP_DIR" "$AUTOSTART_DIR"

cat > "$BIN_DIR/hoi4-mod-menu" << EOF
#!/usr/bin/env bash
export PYTHONPATH="$PROJECT_DIR\${PYTHONPATH:+:\$PYTHONPATH}"
exec python3 -m hoi4_mod_menu.main "\$@"
EOF
chmod +x "$BIN_DIR/hoi4-mod-menu"

cat > "$APP_DIR/hoi4-mod-menu.desktop" << EOF
[Desktop Entry]
Name=HOI4 AI Mod Menu
Comment=Ins (Fn+Del) / Ctrl+Shift+M in-game AI Mod Menu for Hearts of Iron IV (Single Player)
Exec=$BIN_DIR/hoi4-mod-menu
Icon=steam_icon_394360
Terminal=false
Type=Application
Categories=Projects;
EOF

cat > "$AUTOSTART_DIR/hoi4-mod-menu.desktop" << EOF
[Desktop Entry]
Name=HOI4 AI Mod Menu (Tray Listener)
Comment=Background hotkey listener (Ins / Ctrl+Shift+M) for Hearts of Iron IV
Exec=$BIN_DIR/hoi4-mod-menu --hidden
Icon=steam_icon_394360
Terminal=false
Type=Application
X-GNOME-Autostart-enabled=true
EOF

if [[ -n "${DISPLAY:-}" || -S /tmp/.X11-unix/X0 ]]; then
    export DISPLAY="${DISPLAY:-:0}"
    echo "Starting HOI4 AI Mod Menu background hotkey listener..."
    if command -v systemd-run >/dev/null 2>&1; then
        systemctl --user stop hoi4-mod-menu.service >/dev/null 2>&1 || true
        systemd-run --user --collect --unit="hoi4-mod-menu" \
            --setenv="DISPLAY=$DISPLAY" \
            --setenv="XAUTHORITY=${XAUTHORITY:-$HOME/.Xauthority}" \
            --setenv="DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/$(id -u)/bus}" \
            "$BIN_DIR/hoi4-mod-menu" --replace --hidden >/dev/null 2>&1
    elif command -v setsid >/dev/null 2>&1; then
        setsid -f "$BIN_DIR/hoi4-mod-menu" --replace --hidden </dev/null >/dev/null 2>&1
    else
        nohup "$BIN_DIR/hoi4-mod-menu" --replace --hidden </dev/null >/dev/null 2>&1 &
    fi
fi

echo "Installed!"
echo "  Launcher: $BIN_DIR/hoi4-mod-menu"
echo "  Desktop entry: $APP_DIR/hoi4-mod-menu.desktop (Category: Projects)"
echo "  Autostart entry: $AUTOSTART_DIR/hoi4-mod-menu.desktop"
echo "  Hotkeys: Ins (Fn+Del) or Ctrl+Shift+M (plus Bind Extra Key in the menu)"
