#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Determine target desktop user & home cleanly (works under sudo/root too)
TARGET_USER="${SUDO_USER:-$(id -un)}"
if [ "$EUID" -eq 0 ] && [ "$TARGET_USER" = "root" ] && id linux >/dev/null 2>&1; then
    TARGET_USER="linux"
fi
TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
[ -n "$TARGET_HOME" ] || TARGET_HOME="$HOME"

BASE_THEME="/usr/share/themes/Mint-Y-Dark-Aqua"
BASE_METACITY="/usr/share/themes/Mint-Y/metacity-1"
DEST_THEME="$TARGET_HOME/.themes/Glassify-Ice"
EXT_UUID="BlurCinnamon@klangman"
EXT_DEST="$TARGET_HOME/.local/share/cinnamon/extensions/$EXT_UUID"
EXT_VENDOR="$PROJECT_DIR/vendor/$EXT_UUID"

if [ ! -d "$BASE_THEME" ]; then
    echo "ERROR: Base theme not found at $BASE_THEME" >&2
    exit 1
fi

echo "==> Building Glassify-Ice theme at $DEST_THEME..."
mkdir -p "$TARGET_HOME/.themes" "$TARGET_HOME/.local/share/themes" "$TARGET_HOME/.local/share/cinnamon/extensions"
rm -rf "$DEST_THEME"
cp -a "$BASE_THEME" "$DEST_THEME"

if [ -d "$BASE_METACITY" ] && [ ! -d "$DEST_THEME/metacity-1" ]; then
    cp -a "$BASE_METACITY" "$DEST_THEME/metacity-1"
fi

# Write theme metadata
cat > "$DEST_THEME/index.theme" << 'EOF'
[Desktop Entry]
Type=X-GNOME-Metatheme
Name=Glassify-Ice
Comment=Dark smoked glass theme with cool ice-blue/cyan accents for Linux Mint Cinnamon (paired with Blur Cinnamon Liquid Glass)
Encoding=UTF-8

[X-GNOME-Metatheme]
GtkTheme=Glassify-Ice
MetacityTheme=Glassify-Ice
IconTheme=Mint-Y-Cyan
CursorTheme=Bibata-Modern-Ice
ButtonLayout=:minimize,maximize,close
EOF

# Recolor base Mint-Y-Dark-Aqua palette -> Dark smoked slate-navy + cool ice-blue/cyan accents
python3 - "$DEST_THEME" << 'PY'
import re
import sys
from pathlib import Path

dest = Path(sys.argv[1])

COLOR_MAP = {
    # Primary & secondary accents -> cool ice-blue / cyan
    "#1f9ede": "#38bdf8",
    "#34a8e3": "#38bdf8",
    "#4ab2e6": "#67e8f9",
    "#a4d8f2": "#bae6fd",
    "#3c5669": "#1e3a52",
    # Neutral dark greys -> smoked slate-navy glass tones
    "#1d1d20": "#0b121d",
    "#222226": "#101826",
    "#28282c": "#131d2d",
    "#29292e": "#141e2f",
    "#2a2a2f": "#152032",
    "#2e2e32": "#121b2a",
    "#2e2e33": "#121b2a",
    "#303030": "#121b2a",
    "#303036": "#182436",
    "#333339": "#0f1724",
    "#36363a": "#141e2e",
    "#38383e": "#1a273a",
    "#3c3c44": "#1e2d42",
    "#44444c": "#24364e",
    "#494951": "#2a3e58",
    "#55555f": "#344b68",
    "#5e5e69": "#3d5778",
    # Light foregrounds -> crisp icy white
    "#e1e1e1": "#e6f4ff",
    "#c3c3c3": "#bae6fd",
}

pattern = re.compile("|".join(re.escape(k) for k in COLOR_MAP), re.IGNORECASE)

def replace_fn(m: re.Match[str]) -> str:
    return COLOR_MAP[m.group(0).lower()]

targets = [
    dest / "cinnamon/cinnamon.css",
    dest / "gtk-3.0/gtk.css",
    dest / "gtk-3.0/gtk-dark.css",
    dest / "gtk-4.0/gtk.css",
    dest / "gtk-4.0/gtk-dark.css",
    dest / "libadwaita-1.9/gtk.css",
    dest / "metacity-1/metacity-theme-3.xml",
]

for path in targets:
    if path.is_file():
        text = path.read_text(encoding="utf-8")
        new_text = pattern.sub(replace_fn, text)
        if path.suffix == ".css" and path.parent.name == "gtk-3.0":
            # Strip GTK4-only properties from GTK3 stylesheets to avoid Gtk-WARNING
            new_text = "\n".join(line for line in new_text.splitlines() if "border-spacing:" not in line) + "\n"
        path.write_text(new_text, encoding="utf-8")
PY

# Update Metacity theme name
if [ -f "$DEST_THEME/metacity-1/metacity-theme-3.xml" ]; then
    sed -i 's|<name>Mint-Y</name>|<name>Glassify-Ice</name>|g' "$DEST_THEME/metacity-1/metacity-theme-3.xml"
fi

# Append custom Glassify-Ice overlays
cat "$PROJECT_DIR/src/cinnamon-glassify.css" >> "$DEST_THEME/cinnamon/cinnamon.css"
cat "$PROJECT_DIR/src/gtk3-glassify.css" >> "$DEST_THEME/gtk-3.0/gtk.css"
cat "$PROJECT_DIR/src/gtk3-glassify.css" >> "$DEST_THEME/gtk-3.0/gtk-dark.css"
cat "$PROJECT_DIR/src/gtk4-glassify.css" >> "$DEST_THEME/gtk-4.0/gtk.css"
cat "$PROJECT_DIR/src/gtk4-glassify.css" >> "$DEST_THEME/gtk-4.0/gtk-dark.css"

if [ -f "$DEST_THEME/libadwaita-1.9/gtk.css" ]; then
    cat "$PROJECT_DIR/src/gtk4-glassify.css" >> "$DEST_THEME/libadwaita-1.9/gtk.css"
fi

for libdir in libadwaita-1.5 libadwaita-1.7 libadapta-1.5; do
    if [ -d "$DEST_THEME/$libdir" ]; then
        cp "$PROJECT_DIR/src/libadwaita-defaults-dark.css" "$DEST_THEME/$libdir/defaults-dark.css"
    fi
done

# Expose in ~/.local/share/themes for XDG & Flatpak consistency
ln -sfn "$DEST_THEME" "$TARGET_HOME/.local/share/themes/Glassify-Ice"

# Link GTK4 config for Libadwaita apps
mkdir -p "$TARGET_HOME/.config/gtk-4.0"
rm -rf "$TARGET_HOME/.config/gtk-4.0/assets" "$TARGET_HOME/.config/gtk-4.0/gtk.css" "$TARGET_HOME/.config/gtk-4.0/gtk-dark.css"
ln -s "$DEST_THEME/gtk-4.0/assets" "$TARGET_HOME/.config/gtk-4.0/assets"
ln -s "$DEST_THEME/gtk-4.0/gtk.css" "$TARGET_HOME/.config/gtk-4.0/gtk.css"
ln -s "$DEST_THEME/gtk-4.0/gtk-dark.css" "$TARGET_HOME/.config/gtk-4.0/gtk-dark.css"

# Install Blur Cinnamon extension (prefer vendored copy, fallback to official Spices zip)
if [ -d "$EXT_VENDOR/6.0" ]; then
    rm -rf "$EXT_DEST"
    cp -a "$EXT_VENDOR" "$EXT_DEST"
    echo "==> Installed vendored $EXT_UUID at $EXT_DEST"
elif [ ! -d "$EXT_DEST/6.0" ]; then
    echo "==> Downloading $EXT_UUID from Cinnamon Spices..."
    tmp_dir="$(mktemp -d)"
    trap 'rm -rf "$tmp_dir"' EXIT
    curl -fsSL "https://cinnamon-spices.linuxmint.com/files/extensions/${EXT_UUID}.zip" -o "$tmp_dir/ext.zip"
    unzip -q "$tmp_dir/ext.zip" -d "$tmp_dir"
    rm -rf "$EXT_DEST"
    cp -a "$tmp_dir/$EXT_UUID" "$EXT_DEST"
    echo "==> Installed $EXT_UUID at $EXT_DEST"
fi

# Generate tuned Liquid Glass settings for Blur Cinnamon
python3 "$PROJECT_DIR/configure-blur.py" "$TARGET_HOME"

# Fix ownership if run as root
if [ "$EUID" -eq 0 ]; then
    TARGET_GROUP="$(id -gn "$TARGET_USER")"
    chown -R "$TARGET_USER:$TARGET_GROUP" \
        "$DEST_THEME" \
        "$TARGET_HOME/.local/share/themes/Glassify-Ice" \
        "$TARGET_HOME/.config/gtk-4.0" \
        "$EXT_DEST" \
        "$TARGET_HOME/.config/cinnamon/spices/$EXT_UUID"
fi

echo "==> Built Glassify-Ice theme and Blur Cinnamon Liquid Glass config successfully."
