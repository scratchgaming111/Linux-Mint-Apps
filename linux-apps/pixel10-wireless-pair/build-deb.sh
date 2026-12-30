#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="pixel10-wireless-pair"
VERSION="1.0.0"
ARCH="all"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/DEBIAN" \
         "$STAGE_DIR/usr/bin" \
         "$STAGE_DIR/usr/lib/${PKG_NAME}/pixel10_wireless_pair" \
         "$STAGE_DIR/usr/share/applications" \
         "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
         "$DIST_DIR"

cp "$ROOT_DIR/packaging/DEBIAN/control" "$STAGE_DIR/DEBIAN/control"
cp "$ROOT_DIR/packaging/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postinst"
cp "$ROOT_DIR/packaging/DEBIAN/postrm" "$STAGE_DIR/DEBIAN/postrm"

cp "$ROOT_DIR/src/pixel10_wireless_pair/"*.py \
   "$STAGE_DIR/usr/lib/${PKG_NAME}/pixel10_wireless_pair/"

cat > "$STAGE_DIR/usr/bin/${PKG_NAME}" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/pixel10-wireless-pair" not in sys.path:
    sys.path.insert(0, "/usr/lib/pixel10-wireless-pair")

from pixel10_wireless_pair.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

cp "$ROOT_DIR/packaging/usr/share/applications/${PKG_NAME}.desktop" \
   "$STAGE_DIR/usr/share/applications/${PKG_NAME}.desktop"
cp "$ROOT_DIR/packaging/usr/share/icons/hicolor/scalable/apps/${PKG_NAME}.svg" \
   "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/${PKG_NAME}.svg"

find "$STAGE_DIR" -type d -exec chmod 0755 {} +
find "$STAGE_DIR/usr/lib/${PKG_NAME}" -type f -name "*.py" -exec chmod 0644 {} +
chmod 0644 "$STAGE_DIR/DEBIAN/control" \
           "$STAGE_DIR/usr/share/applications/${PKG_NAME}.desktop" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/${PKG_NAME}.svg"
chmod 0755 "$STAGE_DIR/DEBIAN/postinst" \
           "$STAGE_DIR/DEBIAN/postrm" \
           "$STAGE_DIR/usr/bin/${PKG_NAME}"

INSTALLED_SIZE_KB=$(du -sk --exclude=DEBIAN "$STAGE_DIR" | awk '{print $1}')
echo "Installed-Size: ${INSTALLED_SIZE_KB}" >> "$STAGE_DIR/DEBIAN/control"

dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
