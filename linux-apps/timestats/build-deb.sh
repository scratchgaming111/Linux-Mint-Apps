#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="timestats"
VERSION="1.1.0"
ARCH="all"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/DEBIAN" \
         "$STAGE_DIR/etc/xdg/autostart" \
         "$STAGE_DIR/usr/bin" \
         "$STAGE_DIR/usr/lib/timestats/timestats/ui/tabs" \
         "$STAGE_DIR/usr/lib/systemd/user" \
         "$STAGE_DIR/usr/share/applications" \
         "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
         "$DIST_DIR"

cp "$ROOT_DIR/packaging/DEBIAN/control" "$STAGE_DIR/DEBIAN/control"
cp "$ROOT_DIR/packaging/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postinst"
cp "$ROOT_DIR/packaging/DEBIAN/postrm" "$STAGE_DIR/DEBIAN/postrm"

cp "$ROOT_DIR/src/timestats/"*.py "$STAGE_DIR/usr/lib/timestats/timestats/"
cp "$ROOT_DIR/src/timestats/ui/"*.py "$STAGE_DIR/usr/lib/timestats/timestats/ui/"
cp "$ROOT_DIR/src/timestats/ui/tabs/"*.py "$STAGE_DIR/usr/lib/timestats/timestats/ui/tabs/"

cat > "$STAGE_DIR/usr/bin/timestats" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/timestats" not in sys.path:
    sys.path.insert(0, "/usr/lib/timestats")

from timestats.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

cat > "$STAGE_DIR/usr/bin/timestats-daemon" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/timestats" not in sys.path:
    sys.path.insert(0, "/usr/lib/timestats")

from timestats.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main(["--daemon"]))
EOF

cp "$ROOT_DIR/packaging/etc/xdg/autostart/timestats-daemon.desktop" \
   "$STAGE_DIR/etc/xdg/autostart/timestats-daemon.desktop"
cp "$ROOT_DIR/packaging/usr/lib/systemd/user/timestats-daemon.service" \
   "$STAGE_DIR/usr/lib/systemd/user/timestats-daemon.service"
cp "$ROOT_DIR/packaging/usr/share/applications/timestats.desktop" \
   "$STAGE_DIR/usr/share/applications/timestats.desktop"
cp "$ROOT_DIR/packaging/usr/share/icons/hicolor/scalable/apps/timestats.svg" \
   "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/timestats.svg"

find "$STAGE_DIR" -type d -exec chmod 0755 {} +
find "$STAGE_DIR/usr/lib/timestats" -type f -name "*.py" -exec chmod 0644 {} +
chmod 0644 "$STAGE_DIR/DEBIAN/control" \
           "$STAGE_DIR/etc/xdg/autostart/timestats-daemon.desktop" \
           "$STAGE_DIR/usr/lib/systemd/user/timestats-daemon.service" \
           "$STAGE_DIR/usr/share/applications/timestats.desktop" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/timestats.svg"
chmod 0755 "$STAGE_DIR/DEBIAN/postinst" \
           "$STAGE_DIR/DEBIAN/postrm" \
           "$STAGE_DIR/usr/bin/timestats" \
           "$STAGE_DIR/usr/bin/timestats-daemon"

INSTALLED_SIZE_KB=$(du -sk --exclude=DEBIAN "$STAGE_DIR" | awk '{print $1}')
echo "Installed-Size: ${INSTALLED_SIZE_KB}" >> "$STAGE_DIR/DEBIAN/control"

dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
