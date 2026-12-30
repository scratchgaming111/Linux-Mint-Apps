#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC_THEME="$HOME/.themes/Tokyonight-Dark"
DEST_THEME="$HOME/.themes/TokyoNight-Sapphire"
VENDOR_THEME="$PROJECT_DIR/vendor/Tokyo-Night-GTK-Theme"

mkdir -p "$HOME/.themes" "$HOME/.icons" "$HOME/.local/share/fonts"

# Install bundled fonts if available
if [[ -d "$PROJECT_DIR/tools/font-root/usr/share/fonts" ]]; then
  cp -an "$PROJECT_DIR/tools/font-root/usr/share/fonts/"* "$HOME/.local/share/fonts/" 2>/dev/null || true
  if command -v fc-cache >/dev/null 2>&1; then
    fc-cache -f "$HOME/.local/share/fonts" >/dev/null 2>&1 || true
  fi
fi

# Install bundled Tokyonight-Dark-Cyan icon theme if missing
if [[ ! -d "$HOME/.icons/Tokyonight-Dark-Cyan" && -d "$VENDOR_THEME/icons/Tokyonight-Dark-Cyan" ]]; then
  cp -a "$VENDOR_THEME/icons/Tokyonight-Dark-Cyan" "$HOME/.icons/"
fi

# Bootstrap base Tokyonight-Dark theme from bundled vendor source if missing
if [[ ! -d "$SRC_THEME" ]]; then
  if [[ -f "$VENDOR_THEME/themes/install.sh" ]]; then
    echo "Base theme $SRC_THEME not found; building from vendored Tokyo-Night-GTK-Theme..."
    PATH="$PROJECT_DIR/tools/bin:$PATH" bash "$VENDOR_THEME/themes/install.sh" -d "$HOME/.themes" -n Tokyonight -c dark
  else
    echo "ERROR: Base theme $SRC_THEME not found and vendored source is missing." >&2
    exit 1
  fi
fi

if [[ ! -d "$SRC_THEME" ]]; then
  echo "ERROR: Base theme $SRC_THEME was not created." >&2
  exit 1
fi

rm -rf "$DEST_THEME"
cp -a "$SRC_THEME" "$DEST_THEME"

# Cleanly write index.theme with Cinnamon + GTK + Metacity metadata
cat << 'EOF' > "$DEST_THEME/index.theme"
[Desktop Entry]
Type=X-GNOME-Metatheme
Name=TokyoNight-Sapphire
Comment=Custom Tokyo Night Dark theme with Sapphire & Cyan accents for Cinnamon
Encoding=UTF-8

[X-GNOME-Metatheme]
GtkTheme=TokyoNight-Sapphire
MetacityTheme=TokyoNight-Sapphire
IconTheme=Tokyonight-Dark-Cyan
CursorTheme=Bibata-Modern-Ice
ButtonLayout=:minimize,maximize,close
EOF

# Upgrade muted teal accent (#27a1b9) to Tokyo Night Sapphire Blue (#7aa2f7) across compiled CSS
for css in \
  "$DEST_THEME/cinnamon/cinnamon.css" \
  "$DEST_THEME/gtk-3.0/gtk.css" \
  "$DEST_THEME/gtk-3.0/gtk-dark.css" \
  "$DEST_THEME/gtk-4.0/gtk.css" \
  "$DEST_THEME/gtk-4.0/gtk-dark.css"; do
  if [[ -f "$css" ]]; then
    sed -i 's/#27a1b9/#7aa2f7/gI' "$css"
  fi
done

# Remove GTK4-only border-spacing property from GTK3 CSS to prevent Gtk-WARNING
for css in "$DEST_THEME/gtk-3.0/gtk.css" "$DEST_THEME/gtk-3.0/gtk-dark.css"; do
  if [[ -f "$css" ]]; then
    sed -i '/border-spacing:/d' "$css"
  fi
done

# Append custom Cinnamon 6.6+ translucent panel, rounded menus & cornerbar polish
cat "$PROJECT_DIR/src/cinnamon-sapphire.css" >> "$DEST_THEME/cinnamon/cinnamon.css"

# Append custom GTK3 Sapphire/Cyan polish
cat "$PROJECT_DIR/src/gtk3-sapphire.css" >> "$DEST_THEME/gtk-3.0/gtk.css"
cat "$PROJECT_DIR/src/gtk3-sapphire.css" >> "$DEST_THEME/gtk-3.0/gtk-dark.css"

# Append custom GTK4 / Libadwaita @define-color overrides
cat "$PROJECT_DIR/src/gtk4-sapphire.css" >> "$DEST_THEME/gtk-4.0/gtk.css"
cat "$PROJECT_DIR/src/gtk4-sapphire.css" >> "$DEST_THEME/gtk-4.0/gtk-dark.css"

# Include Linux Mint libadwaita-1.5 support
if [[ -d /usr/share/themes/Mint-Y-Dark-Aqua/libadwaita-1.5 ]]; then
  cp -a /usr/share/themes/Mint-Y-Dark-Aqua/libadwaita-1.5 "$DEST_THEME/libadwaita-1.5"
  cp "$PROJECT_DIR/src/libadwaita-defaults-dark.css" "$DEST_THEME/libadwaita-1.5/defaults-dark.css"
fi

# Update Metacity name
if [[ -f "$DEST_THEME/metacity-1/metacity-theme-3.xml" ]]; then
  sed -i 's|<name>Tokyonight</name>|<name>TokyoNight-Sapphire</name>|' "$DEST_THEME/metacity-1/metacity-theme-3.xml"
fi

# Expose in ~/.local/share/themes as well (for XDG / Flatpak consistency)
mkdir -p "$HOME/.local/share/themes"
ln -sfn "$DEST_THEME" "$HOME/.local/share/themes/TokyoNight-Sapphire"
ln -sfn "$SRC_THEME" "$HOME/.local/share/themes/Tokyonight-Dark"

# Link GTK4 config for Libadwaita apps
mkdir -p "$HOME/.config/gtk-4.0"
rm -rf "$HOME/.config/gtk-4.0/"{assets,gtk.css,gtk-dark.css}
ln -s "$DEST_THEME/gtk-4.0/assets" "$HOME/.config/gtk-4.0/assets"
ln -s "$DEST_THEME/gtk-4.0/gtk.css" "$HOME/.config/gtk-4.0/gtk.css"
ln -s "$DEST_THEME/gtk-4.0/gtk-dark.css" "$HOME/.config/gtk-4.0/gtk-dark.css"

echo "Built and linked TokyoNight-Sapphire at $DEST_THEME"
