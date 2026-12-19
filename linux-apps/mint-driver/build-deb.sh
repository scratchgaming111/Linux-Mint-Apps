#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="mint-driver"
VERSION="1.0.0"
ARCH="all"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/DEBIAN" \
         "$STAGE_DIR/usr/bin" \
         "$STAGE_DIR/usr/lib/mint-driver/mint_driver" \
         "$STAGE_DIR/usr/share/applications" \
         "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
         "$STAGE_DIR/usr/share/polkit-1/actions" \
         "$DIST_DIR"

cp "$ROOT_DIR/packaging/DEBIAN/control" "$STAGE_DIR/DEBIAN/control"
cp "$ROOT_DIR/packaging/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postinst"
cp "$ROOT_DIR/packaging/DEBIAN/postrm" "$STAGE_DIR/DEBIAN/postrm"

cp "$ROOT_DIR/src/mint_driver/"*.py "$STAGE_DIR/usr/lib/mint-driver/mint_driver/"

cat > "$STAGE_DIR/usr/bin/mint-driver" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/mint-driver" not in sys.path:
    sys.path.insert(0, "/usr/lib/mint-driver")

from mint_driver.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

cat > "$STAGE_DIR/usr/lib/mint-driver/mint-driver-helper" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/mint-driver" not in sys.path:
    sys.path.insert(0, "/usr/lib/mint-driver")

from mint_driver.helper import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

cp "$ROOT_DIR/packaging/usr/share/applications/mint-driver.desktop" \
   "$STAGE_DIR/usr/share/applications/mint-driver.desktop"
cp "$ROOT_DIR/packaging/usr/share/icons/hicolor/scalable/apps/mint-driver.svg" \
   "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/mint-driver.svg"
cp "$ROOT_DIR/packaging/usr/share/polkit-1/actions/org.linuxmint.mintdriver.policy" \
   "$STAGE_DIR/usr/share/polkit-1/actions/org.linuxmint.mintdriver.policy"

find "$STAGE_DIR" -type d -exec chmod 0755 {} +
find "$STAGE_DIR/usr/lib/mint-driver" -type f -name "*.py" -exec chmod 0644 {} +
chmod 0644 "$STAGE_DIR/DEBIAN/control" \
           "$STAGE_DIR/usr/share/applications/mint-driver.desktop" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/mint-driver.svg" \
           "$STAGE_DIR/usr/share/polkit-1/actions/org.linuxmint.mintdriver.policy"
chmod 0755 "$STAGE_DIR/DEBIAN/postinst" \
           "$STAGE_DIR/DEBIAN/postrm" \
           "$STAGE_DIR/usr/bin/mint-driver" \
           "$STAGE_DIR/usr/lib/mint-driver/mint-driver-helper"

INSTALLED_SIZE_KB=$(du -sk --exclude=DEBIAN "$STAGE_DIR" | awk '{print $1}')
echo "Installed-Size: ${INSTALLED_SIZE_KB}" >> "$STAGE_DIR/DEBIAN/control"

dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
