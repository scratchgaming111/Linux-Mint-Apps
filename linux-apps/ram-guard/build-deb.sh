#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="ram-guard"
VERSION="1.0.0"
ARCH="all"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/DEBIAN" \
         "$STAGE_DIR/usr/bin" \
         "$STAGE_DIR/usr/lib/ram-guard/ram_guard/ui" \
         "$STAGE_DIR/usr/share/applications" \
         "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
         "$STAGE_DIR/usr/share/polkit-1/actions" \
         "$DIST_DIR"

cp "$ROOT_DIR/packaging/DEBIAN/control" "$STAGE_DIR/DEBIAN/control"
cp "$ROOT_DIR/packaging/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postinst"
cp "$ROOT_DIR/packaging/DEBIAN/postrm" "$STAGE_DIR/DEBIAN/postrm"

cp "$ROOT_DIR/src/ram_guard/"*.py "$STAGE_DIR/usr/lib/ram-guard/ram_guard/"
cp "$ROOT_DIR/src/ram_guard/ui/"*.py "$STAGE_DIR/usr/lib/ram-guard/ram_guard/ui/"

cat > "$STAGE_DIR/usr/bin/ram-guard" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/ram-guard" not in sys.path:
    sys.path.insert(0, "/usr/lib/ram-guard")

from ram_guard.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

cat > "$STAGE_DIR/usr/lib/ram-guard/ram-guard-helper" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/ram-guard" not in sys.path:
    sys.path.insert(0, "/usr/lib/ram-guard")

from ram_guard.helper import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

cp "$ROOT_DIR/packaging/usr/share/applications/ram-guard.desktop" \
   "$STAGE_DIR/usr/share/applications/ram-guard.desktop"
cp "$ROOT_DIR/packaging/usr/share/icons/hicolor/scalable/apps/ram-guard.svg" \
   "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/ram-guard.svg"
cp "$ROOT_DIR/packaging/usr/share/polkit-1/actions/org.linuxmint.ramguard.policy" \
   "$STAGE_DIR/usr/share/polkit-1/actions/org.linuxmint.ramguard.policy"

find "$STAGE_DIR" -type d -exec chmod 0755 {} +
find "$STAGE_DIR/usr/lib/ram-guard" -type f -name "*.py" -exec chmod 0644 {} +
chmod 0644 "$STAGE_DIR/DEBIAN/control" \
           "$STAGE_DIR/usr/share/applications/ram-guard.desktop" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/ram-guard.svg" \
           "$STAGE_DIR/usr/share/polkit-1/actions/org.linuxmint.ramguard.policy"
chmod 0755 "$STAGE_DIR/DEBIAN/postinst" \
           "$STAGE_DIR/DEBIAN/postrm" \
           "$STAGE_DIR/usr/bin/ram-guard" \
           "$STAGE_DIR/usr/lib/ram-guard/ram-guard-helper"

INSTALLED_SIZE_KB=$(du -sk --exclude=DEBIAN "$STAGE_DIR" | awk '{print $1}')
echo "Installed-Size: ${INSTALLED_SIZE_KB}" >> "$STAGE_DIR/DEBIAN/control"

dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
