#!/usr/bin/env bash
set -euo pipefail

THEME_NAME="${1:-Mint-Y-Dark-Aqua}"
WM_THEME="${2:-Mint-Y}"

# Preserve the user's current icon and cursor themes
ICON_THEME="$(gsettings get org.cinnamon.desktop.interface icon-theme 2>/dev/null | tr -d "'" || echo 'Mint-Y-Sand')"
CURSOR_THEME="$(gsettings get org.cinnamon.desktop.interface cursor-theme 2>/dev/null | tr -d "'" || echo 'Bibata-Modern-Classic')"
CURSOR_SIZE="$(gsettings get org.cinnamon.desktop.interface cursor-size 2>/dev/null || echo '24')"

# 1. Cinnamon, GNOME, MATE, and XApp Portal defaults
gsettings set org.cinnamon.desktop.interface gtk-theme "$THEME_NAME"
gsettings set org.cinnamon.theme name "$THEME_NAME"
gsettings set org.cinnamon.desktop.wm.preferences theme "$WM_THEME"
gsettings set org.gnome.desktop.interface gtk-theme "$THEME_NAME"
gsettings set org.gnome.desktop.interface color-scheme 'prefer-dark'
gsettings set org.mate.interface gtk-theme "$THEME_NAME"
gsettings set org.x.apps.portal color-scheme 'prefer-dark' 2>/dev/null || true

# 2. GTK 3 & GTK 4 user configs (clear any conflicting GTK 4 CSS symlinks)
mkdir -p "$HOME/.config/gtk-3.0" "$HOME/.config/gtk-4.0"
for link in assets gtk.css gtk-dark.css; do
  if [ -L "$HOME/.config/gtk-4.0/$link" ]; then
    rm -f "$HOME/.config/gtk-4.0/$link"
  fi
done

for gtk_dir in "$HOME/.config/gtk-3.0" "$HOME/.config/gtk-4.0"; do
  cat > "$gtk_dir/settings.ini" <<EOF
[Settings]
gtk-theme-name=${THEME_NAME}
gtk-icon-theme-name=${ICON_THEME}
gtk-cursor-theme-name=${CURSOR_THEME}
gtk-cursor-theme-size=${CURSOR_SIZE}
gtk-application-prefer-dark-theme=1
EOF
done

# 3. GTK 2 user config (preserve existing includes such as .gtkrc-xfce)
if [ -f "$HOME/.gtkrc-2.0" ]; then
  grep -vE '^(gtk-theme-name|gtk-icon-theme-name|gtk-cursor-theme-name|gtk-cursor-theme-size)=' "$HOME/.gtkrc-2.0" > "$HOME/.gtkrc-2.0.tmp"
else
  : > "$HOME/.gtkrc-2.0.tmp"
fi
{
  cat "$HOME/.gtkrc-2.0.tmp"
  printf 'gtk-theme-name="%s"\n' "$THEME_NAME"
  printf 'gtk-icon-theme-name="%s"\n' "$ICON_THEME"
  printf 'gtk-cursor-theme-name="%s"\n' "$CURSOR_THEME"
  printf 'gtk-cursor-theme-size=%s\n' "$CURSOR_SIZE"
} > "$HOME/.gtkrc-2.0"
rm -f "$HOME/.gtkrc-2.0.tmp"

# 4. Per-app dark preferences
if gsettings list-schemas | grep -qx 'org.x.editor.preferences.editor'; then
  gsettings set org.x.editor.preferences.editor prefer-dark-theme true
  gsettings set org.x.editor.preferences.editor scheme 'oblivion'
fi
if gsettings list-schemas | grep -qx 'com.github.maoschanz.drawing'; then
  gsettings set com.github.maoschanz.drawing dark-theme-variant true
fi
if [ -d "$HOME/.config/rstudio" ] || command -v rstudio >/dev/null 2>&1; then
  mkdir -p "$HOME/.config/rstudio"
  python3 - <<'PY'
import json
from pathlib import Path

prefs_path = Path.home() / ".config" / "rstudio" / "rstudio-prefs.json"
data = {}
if prefs_path.exists():
    try:
        data = json.loads(prefs_path.read_text(encoding="utf-8"))
    except Exception:
        data = {}
data["editor_theme"] = "Tomorrow Night"
prefs_path.write_text(json.dumps(data, indent=4) + "\n", encoding="utf-8")
PY
fi

# 5. Qt5/Qt6 GTK3 platform theme (so Qt apps follow the dark GTK palette)
mkdir -p "$HOME/.config/environment.d"
cat > "$HOME/.config/environment.d/90-dark-theme.conf" <<'EOF'
QT_QPA_PLATFORMTHEME=gtk3
EOF
if ! grep -qs 'QT_QPA_PLATFORMTHEME' "$HOME/.xprofile" 2>/dev/null; then
  cat >> "$HOME/.xprofile" <<'EOF'
# Make Qt5/Qt6 apps follow the GTK/Cinnamon dark theme
export QT_QPA_PLATFORMTHEME=gtk3
EOF
fi

# 6. Flatpak user overrides & local theme copy for sandbox access
if command -v flatpak >/dev/null 2>&1; then
  flatpak override --user \
    --filesystem=xdg-config/gtk-3.0:ro \
    --filesystem=xdg-config/gtk-4.0:ro \
    --filesystem=xdg-data/themes:ro \
    --filesystem=xdg-data/icons:ro
  if [ -d "/usr/share/themes/$THEME_NAME" ] && [ ! -d "$HOME/.local/share/themes/$THEME_NAME" ]; then
    mkdir -p "$HOME/.local/share/themes"
    cp -a "/usr/share/themes/$THEME_NAME" "$HOME/.local/share/themes/$THEME_NAME"
  fi
fi

echo "Applied user-level dark theme default: $THEME_NAME (portal color-scheme=prefer-dark)."
