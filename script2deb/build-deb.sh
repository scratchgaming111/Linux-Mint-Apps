#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="script2deb"
VERSION="$(awk -F': ' '/^Version:/ {print $2; exit}' "$ROOT_DIR/packaging/DEBIAN/control" | tr -d '\r')"
ARCH="$(awk -F': ' '/^Architecture:/ {print $2; exit}' "$ROOT_DIR/packaging/DEBIAN/control" | tr -d '\r')"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/DEBIAN" \
         "$STAGE_DIR/usr/bin" \
         "$STAGE_DIR/usr/lib/script2deb/script2deb" \
         "$STAGE_DIR/usr/share/applications" \
         "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
         "$DIST_DIR"

cp "$ROOT_DIR/packaging/DEBIAN/control" "$STAGE_DIR/DEBIAN/control"
cp "$ROOT_DIR/packaging/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postinst"
cp "$ROOT_DIR/packaging/DEBIAN/postrm" "$STAGE_DIR/DEBIAN/postrm"
cp "$ROOT_DIR/src/script2deb/"*.py "$STAGE_DIR/usr/lib/script2deb/script2deb/"

cat > "$STAGE_DIR/usr/bin/script2deb" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/script2deb" not in sys.path:
    sys.path.insert(0, "/usr/lib/script2deb")

from script2deb.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

cp "$ROOT_DIR/packaging/usr/share/applications/script2deb.desktop" \
   "$STAGE_DIR/usr/share/applications/script2deb.desktop"
cp "$ROOT_DIR/packaging/usr/share/icons/hicolor/scalable/apps/script2deb.svg" \
   "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/script2deb.svg"

find "$STAGE_DIR" -type d -exec chmod 0755 {} +
chmod 0644 "$STAGE_DIR/usr/lib/script2deb/script2deb/"*.py \
           "$STAGE_DIR/usr/share/applications/script2deb.desktop" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/script2deb.svg"
chmod 0755 "$STAGE_DIR/DEBIAN/postinst" \
           "$STAGE_DIR/DEBIAN/postrm" \
           "$STAGE_DIR/usr/bin/script2deb"

INSTALLED_SIZE="$(du -sk --exclude="$STAGE_DIR/DEBIAN" "$STAGE_DIR" | awk '{print $1}')"
awk -v size="$INSTALLED_SIZE" '
  /^Installed-Size:/ { next }
  /^Architecture:/ { print; print "Installed-Size: " size; next }
  { print }
' "$STAGE_DIR/DEBIAN/control" > "$STAGE_DIR/DEBIAN/control.tmp"
mv "$STAGE_DIR/DEBIAN/control.tmp" "$STAGE_DIR/DEBIAN/control"
chmod 0644 "$STAGE_DIR/DEBIAN/control"

dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
