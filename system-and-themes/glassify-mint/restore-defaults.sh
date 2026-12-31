#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKUP_DIR="$PROJECT_DIR/backup"

TARGET_USER="${SUDO_USER:-$(id -un)}"
if [ "$EUID" -eq 0 ] && [ "$TARGET_USER" = "root" ] && id linux >/dev/null 2>&1; then
    TARGET_USER="linux"
fi
TARGET_UID="$(id -u "$TARGET_USER")"
TARGET_GROUP="$(id -gn "$TARGET_USER")"
TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
[ -n "$TARGET_HOME" ] || TARGET_HOME="$HOME"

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

if [ -f "$BACKUP_DIR/pre-glassify-settings.env" ]; then
    # Read key=value lines safely (handles values like @as [] without shell eval issues)
    get_bk() {
        grep "^$1=" "$BACKUP_DIR/pre-glassify-settings.env" | head -n 1 | cut -d= -f2-
    }
    run_as_user gsettings set org.cinnamon.desktop.interface gtk-theme "$(get_bk GTK_THEME)"
    run_as_user gsettings set org.cinnamon.theme name "$(get_bk CINNAMON_THEME)"
    run_as_user gsettings set org.cinnamon.desktop.wm.preferences theme "$(get_bk WM_THEME)"
    run_as_user gsettings set org.cinnamon.desktop.interface icon-theme "$(get_bk ICON_THEME)"
    run_as_user gsettings set org.cinnamon.desktop.interface cursor-theme "$(get_bk CURSOR_THEME)"
    run_as_user gsettings set org.cinnamon.desktop.interface cursor-size "$(get_bk CURSOR_SIZE)"
    run_as_user gsettings set org.cinnamon.desktop.interface font-name "$(get_bk FONT_NAME)"
    run_as_user gsettings set org.cinnamon.desktop.wm.preferences titlebar-font "$(get_bk TITLEBAR_FONT)"
    EXTS_VAL="$(get_bk ENABLED_EXTENSIONS)"
    if [ "$EXTS_VAL" = "@as []" ] || [ -z "$EXTS_VAL" ]; then
        run_as_user gsettings set org.cinnamon enabled-extensions "[]"
    else
        run_as_user gsettings set org.cinnamon enabled-extensions "$EXTS_VAL"
    fi
    run_as_user gsettings set org.gnome.desktop.interface gtk-theme "$(get_bk GNOME_GTK_THEME)"
    run_as_user gsettings set org.gnome.desktop.interface color-scheme "$(get_bk GNOME_COLOR_SCHEME)"
    run_as_user gsettings set org.x.apps.portal color-scheme "$(get_bk PORTAL_COLOR_SCHEME)" 2>/dev/null || true
else
    run_as_user gsettings set org.cinnamon.desktop.interface gtk-theme 'Mint-Y-Dark-Aqua'
    run_as_user gsettings set org.cinnamon.theme name 'Mint-Y-Dark-Aqua'
    run_as_user gsettings set org.cinnamon.desktop.wm.preferences theme 'Mint-Y'
    run_as_user gsettings set org.cinnamon enabled-extensions "[]"
fi

# Remove GTK4 theme symlinks
for link in assets gtk.css gtk-dark.css; do
    if [ -L "$TARGET_HOME/.config/gtk-4.0/$link" ]; then
        rm -f "$TARGET_HOME/.config/gtk-4.0/$link"
    fi
done

[ -f "$BACKUP_DIR/gtk3-settings.ini" ] && cp -a "$BACKUP_DIR/gtk3-settings.ini" "$TARGET_HOME/.config/gtk-3.0/settings.ini"
[ -f "$BACKUP_DIR/gtk4-settings.ini" ] && cp -a "$BACKUP_DIR/gtk4-settings.ini" "$TARGET_HOME/.config/gtk-4.0/settings.ini"
[ -f "$BACKUP_DIR/gtkrc-2.0" ] && cp -a "$BACKUP_DIR/gtkrc-2.0" "$TARGET_HOME/.gtkrc-2.0"

if [ -f "$BACKUP_DIR/gnome-terminal-profile.dconf" ] && [ -f "$BACKUP_DIR/gnome-terminal-profile.id" ]; then
    TERM_PROFILE_ID="$(cat "$BACKUP_DIR/gnome-terminal-profile.id")"
    run_as_user dconf load "/org/gnome/terminal/legacy/profiles:/:$TERM_PROFILE_ID/" < "$BACKUP_DIR/gnome-terminal-profile.dconf"
fi

if command -v flatpak >/dev/null 2>&1; then
    run_as_user flatpak override --user --unset-env=GTK_THEME || true
fi

if [ "$EUID" -eq 0 ]; then
    chown -R "$TARGET_USER:$TARGET_GROUP" \
        "$TARGET_HOME/.config/gtk-3.0" \
        "$TARGET_HOME/.config/gtk-4.0" \
        "$TARGET_HOME/.gtkrc-2.0" 2>/dev/null || true
fi

if [ -S "/run/user/$TARGET_UID/bus" ]; then
    run_as_user gdbus call --session \
        --dest org.Cinnamon \
        --object-path /org/Cinnamon \
        --method org.Cinnamon.Eval \
        "Main.themeManager._changeTheme();" >/dev/null 2>&1 || true
fi

echo "Restored pre-Glassify desktop settings."
