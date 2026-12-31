#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

TARGET_USER="${SUDO_USER:-$(id -un)}"
if [ "$EUID" -eq 0 ] && [ "$TARGET_USER" = "root" ] && id linux >/dev/null 2>&1; then
    TARGET_USER="linux"
fi
TARGET_UID="$(id -u "$TARGET_USER")"
TARGET_GROUP="$(id -gn "$TARGET_USER")"
TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
[ -n "$TARGET_HOME" ] || TARGET_HOME="$HOME"

# Run desktop session commands (gsettings/dconf/flatpak/gdbus) as the live desktop user
run_as_user() {
    if [ "$EUID" -eq 0 ] && [ "$TARGET_USER" != "root" ]; then
        sudo -u "$TARGET_USER" env \
            HOME="$TARGET_HOME" \
            XDG_RUNTIME_DIR="/run/user/$TARGET_UID" \
            DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$TARGET_UID/bus" \
            DISPLAY="${DISPLAY:-:0}" \
            "$@"
    else
        "$@"
    fi
}

THEME_NAME="Glassify-Ice"
EXT_UUID="BlurCinnamon@klangman"

# Pick matching icons & cursor installed on the system
ICON_THEME="Mint-Y-Cyan"
if [ ! -d "/usr/share/icons/$ICON_THEME" ] && [ ! -d "$TARGET_HOME/.icons/$ICON_THEME" ]; then
    ICON_THEME="Tokyonight-Dark-Cyan"
fi

CURSOR_THEME="Bibata-Modern-Ice"
if [ ! -d "/usr/share/icons/$CURSOR_THEME" ] && [ ! -d "$TARGET_HOME/.icons/$CURSOR_THEME" ]; then
    CURSOR_THEME="Bibata-Modern-Classic"
fi

# Pick crisp fonts (prefer Inter / JetBrains Mono if installed)
UI_FONT="Inter 10"
TITLE_FONT="Inter SemiBold 10"
MONO_FONT="JetBrains Mono 10"
FONT_FAMILIES="$(run_as_user fc-list : family 2>/dev/null || true)"
if ! printf '%s\n' "$FONT_FAMILIES" | grep -qi "^Inter$"; then
    UI_FONT="Ubuntu 10"
    TITLE_FONT="Ubuntu Medium 10"
fi
if ! printf '%s\n' "$FONT_FAMILIES" | grep -qi "^JetBrains Mono$"; then
    MONO_FONT="Ubuntu Mono 11"
fi

echo "==> Applying Glassify-Ice desktop settings for user '$TARGET_USER'..."

# 1. Cinnamon, GTK, Metacity & Portal settings
run_as_user gsettings set org.cinnamon.desktop.interface gtk-theme "$THEME_NAME"
run_as_user gsettings set org.cinnamon.theme name "$THEME_NAME"
run_as_user gsettings set org.cinnamon.desktop.wm.preferences theme "$THEME_NAME"
run_as_user gsettings set org.cinnamon.desktop.wm.preferences button-layout ':minimize,maximize,close'
run_as_user gsettings set org.cinnamon.desktop.interface icon-theme "$ICON_THEME"
run_as_user gsettings set org.cinnamon.desktop.interface cursor-theme "$CURSOR_THEME"
run_as_user gsettings set org.cinnamon.desktop.interface cursor-size 24
run_as_user gsettings set org.cinnamon.desktop.interface font-name "$UI_FONT"
run_as_user gsettings set org.cinnamon.desktop.wm.preferences titlebar-font "$TITLE_FONT"

run_as_user gsettings set org.gnome.desktop.interface gtk-theme "$THEME_NAME"
run_as_user gsettings set org.gnome.desktop.interface icon-theme "$ICON_THEME"
run_as_user gsettings set org.gnome.desktop.interface cursor-theme "$CURSOR_THEME"
run_as_user gsettings set org.gnome.desktop.interface color-scheme 'prefer-dark'
run_as_user gsettings set org.gnome.desktop.interface font-name "$UI_FONT"
run_as_user gsettings set org.gnome.desktop.interface document-font-name "$UI_FONT"
run_as_user gsettings set org.gnome.desktop.interface monospace-font-name "$MONO_FONT"
run_as_user gsettings set org.x.apps.portal color-scheme 'prefer-dark' 2>/dev/null || true

# 2. GTK3 & GTK4 settings.ini
for gtk_cfg_dir in "$TARGET_HOME/.config/gtk-3.0" "$TARGET_HOME/.config/gtk-4.0"; do
    mkdir -p "$gtk_cfg_dir"
    cat > "$gtk_cfg_dir/settings.ini" << EOF
[Settings]
gtk-theme-name=${THEME_NAME}
gtk-icon-theme-name=${ICON_THEME}
gtk-cursor-theme-name=${CURSOR_THEME}
gtk-cursor-theme-size=24
gtk-font-name=${UI_FONT}
gtk-application-prefer-dark-theme=1
EOF
done

# 3. GTK2 settings
if [ -f "$TARGET_HOME/.gtkrc-2.0" ]; then
    grep -vE '^(gtk-theme-name|gtk-icon-theme-name|gtk-cursor-theme-name|gtk-cursor-theme-size)=' "$TARGET_HOME/.gtkrc-2.0" > "$TARGET_HOME/.gtkrc-2.0.tmp"
else
    : > "$TARGET_HOME/.gtkrc-2.0.tmp"
fi
{
    cat "$TARGET_HOME/.gtkrc-2.0.tmp"
    printf 'gtk-theme-name="%s"\n' "$THEME_NAME"
    printf 'gtk-icon-theme-name="%s"\n' "$ICON_THEME"
    printf 'gtk-cursor-theme-name="%s"\n' "$CURSOR_THEME"
    printf 'gtk-cursor-theme-size=24\n'
} > "$TARGET_HOME/.gtkrc-2.0"
rm -f "$TARGET_HOME/.gtkrc-2.0.tmp"

# 4. GNOME Terminal — dark smoked ice-blue translucent glass (paired with Liquid Glass window blur)
if run_as_user gsettings list-schemas 2>/dev/null | grep -qx 'org.gnome.Terminal.ProfilesList'; then
    TERM_PROFILE_ID="$(run_as_user gsettings get org.gnome.Terminal.ProfilesList default | tr -d "'")"
    if [ -n "$TERM_PROFILE_ID" ]; then
        TERM_PATH="/org/gnome/terminal/legacy/profiles:/:$TERM_PROFILE_ID/"
        run_as_user gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" visible-name 'Glassify Ice'
        run_as_user gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" use-theme-colors false
        run_as_user gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" use-theme-transparency false
        run_as_user gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" use-transparent-background true
        run_as_user gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" background-transparency-percent 18
        run_as_user gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" background-color 'rgb(10,18,30)'
        run_as_user gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" foreground-color 'rgb(226,242,255)'
        run_as_user gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" bold-is-bright true
        run_as_user gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" cursor-colors-set true
        run_as_user gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" cursor-background-color 'rgb(103,232,249)'
        run_as_user gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" cursor-foreground-color 'rgb(8,24,38)'
        run_as_user gsettings set "org.gnome.Terminal.Legacy.Profile:$TERM_PATH" palette "['rgb(15,23,36)', 'rgb(251,113,133)', 'rgb(74,222,128)', 'rgb(250,204,21)', 'rgb(56,189,248)', 'rgb(192,132,252)', 'rgb(103,232,249)', 'rgb(203,225,245)', 'rgb(71,95,125)', 'rgb(253,164,175)', 'rgb(134,239,172)', 'rgb(253,224,71)', 'rgb(125,211,252)', 'rgb(216,180,254)', 'rgb(165,243,252)', 'rgb(240,249,255)']"
    fi
fi

# 5. Flatpak theme & icon access
if command -v flatpak >/dev/null 2>&1; then
    run_as_user flatpak override --user \
        --filesystem=xdg-data/themes:ro \
        --filesystem=xdg-data/icons:ro \
        --filesystem="$TARGET_HOME/.themes:ro" \
        --filesystem="$TARGET_HOME/.icons:ro" \
        --filesystem=xdg-config/gtk-3.0:ro \
        --filesystem=xdg-config/gtk-4.0:ro \
        --env=GTK_THEME="$THEME_NAME" || true
fi

# 6. Enable Blur Cinnamon extension cleanly (preserving any other enabled extensions)
UPDATED_EXTS="$(run_as_user python3 - "$EXT_UUID" << 'PY'
import ast
import subprocess
import sys

ext_uuid = sys.argv[1]
raw = subprocess.check_output(["gsettings", "get", "org.cinnamon", "enabled-extensions"], text=True).strip()
if raw.startswith("@as"):
    raw = raw.split(None, 1)[1].strip()
try:
    exts = list(ast.literal_eval(raw))
except Exception:
    exts = []
if ext_uuid not in exts:
    exts.append(ext_uuid)
print(repr(exts))
PY
)"
run_as_user gsettings set org.cinnamon enabled-extensions "$UPDATED_EXTS"

# 7. Fix file ownership if invoked as root
if [ "$EUID" -eq 0 ]; then
    chown -R "$TARGET_USER:$TARGET_GROUP" \
        "$TARGET_HOME/.config/gtk-3.0" \
        "$TARGET_HOME/.config/gtk-4.0" \
        "$TARGET_HOME/.gtkrc-2.0"
fi

# 8. Notify live Cinnamon to reload theme & enable the extension immediately
if [ -S "/run/user/$TARGET_UID/bus" ]; then
    run_as_user gdbus call --session \
        --dest org.Cinnamon \
        --object-path /org/Cinnamon \
        --method org.Cinnamon.Eval \
        "Main.themeManager._changeTheme();" >/dev/null 2>&1 || true

    run_as_user gdbus call --session \
        --dest org.Cinnamon \
        --object-path /org/Cinnamon \
        --method org.Cinnamon.ReloadXlet \
        "$EXT_UUID" "EXTENSION" >/dev/null 2>&1 || true
fi

echo "==> Applied Glassify-Ice theme, $ICON_THEME icons, $CURSOR_THEME cursor, and enabled $EXT_UUID."
