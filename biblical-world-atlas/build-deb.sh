#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="biblical-world-atlas"
VERSION="$(tr -d '[:space:]' < "$ROOT_DIR/VERSION")"
ARCH="all"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"
APP_SHARE="$STAGE_DIR/usr/share/biblical-world-atlas"

rm -rf "$STAGE_DIR"
rm -f "$DIST_DIR/${PKG_NAME}_"*".deb"

mkdir -p "$STAGE_DIR/DEBIAN" \
         "$STAGE_DIR/usr/bin" \
         "$APP_SHARE" \
         "$STAGE_DIR/usr/share/applications" \
         "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
         "$STAGE_DIR/usr/share/doc/biblical-world-atlas" \
         "$DIST_DIR"

# Copy web app assets & data (excludes raw_data/, build/, dist/, packaging/)
cp "$ROOT_DIR/index.html" "$APP_SHARE/"
cp "$ROOT_DIR/server.py" "$APP_SHARE/"
cp "$ROOT_DIR/VERSION" "$APP_SHARE/"
cp -r "$ROOT_DIR/css" "$APP_SHARE/"
cp -r "$ROOT_DIR/js" "$APP_SHARE/"
cp -r "$ROOT_DIR/data" "$APP_SHARE/"
cp -r "$ROOT_DIR/assets" "$APP_SHARE/"
cp -r "$ROOT_DIR/vendor" "$APP_SHARE/"

# Executable wrapper in /usr/bin
cat > "$STAGE_DIR/usr/bin/biblical-world-atlas" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
exec python3 /usr/share/biblical-world-atlas/server.py --root /usr/share/biblical-world-atlas "$@"
EOF

# Desktop entry, icon, and Debian docs
cp "$ROOT_DIR/packaging/usr/share/applications/biblical-world-atlas.desktop" \
   "$STAGE_DIR/usr/share/applications/biblical-world-atlas.desktop"
cp "$ROOT_DIR/packaging/usr/share/icons/hicolor/scalable/apps/biblical-world-atlas.svg" \
   "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/biblical-world-atlas.svg"
cp "$ROOT_DIR/packaging/usr/share/doc/biblical-world-atlas/copyright" \
   "$STAGE_DIR/usr/share/doc/biblical-world-atlas/copyright"
cp "$ROOT_DIR/README.md" \
   "$STAGE_DIR/usr/share/doc/biblical-world-atlas/README.md"

# Maintainer scripts
cp "$ROOT_DIR/packaging/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postinst"
cp "$ROOT_DIR/packaging/DEBIAN/postrm" "$STAGE_DIR/DEBIAN/postrm"

# Generate DEBIAN/control with version & Installed-Size
INSTALLED_SIZE_KB="$(du -sk "$STAGE_DIR/usr" | cut -f1)"
python3 - "$ROOT_DIR/packaging/DEBIAN/control" "$STAGE_DIR/DEBIAN/control" "$VERSION" "$INSTALLED_SIZE_KB" <<'PY'
import pathlib, re, sys
src, dst, ver, size_kb = sys.argv[1:]
text = pathlib.Path(src).read_text(encoding="utf-8")
text = re.sub(r"^Version:\s*.*$", f"Version: {ver}", text, flags=re.MULTILINE)
if re.search(r"^Installed-Size:\s*", text, flags=re.MULTILINE):
    text = re.sub(r"^Installed-Size:\s*.*$", f"Installed-Size: {size_kb}", text, flags=re.MULTILINE)
else:
    text = re.sub(r"^(Architecture:\s*.*)$", rf"\1\nInstalled-Size: {size_kb}", text, flags=re.MULTILINE)
pathlib.Path(dst).write_text(text, encoding="utf-8")
PY

# Normalize permissions
find "$STAGE_DIR" -type d -exec chmod 0755 {} +
find "$APP_SHARE" -type f -exec chmod 0644 {} +
chmod 0755 "$APP_SHARE/server.py" \
           "$STAGE_DIR/usr/bin/biblical-world-atlas" \
           "$STAGE_DIR/DEBIAN/postinst" \
           "$STAGE_DIR/DEBIAN/postrm"
chmod 0644 "$STAGE_DIR/DEBIAN/control" \
           "$STAGE_DIR/usr/share/applications/biblical-world-atlas.desktop" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/biblical-world-atlas.svg" \
           "$STAGE_DIR/usr/share/doc/biblical-world-atlas/copyright" \
           "$STAGE_DIR/usr/share/doc/biblical-world-atlas/README.md"

dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
