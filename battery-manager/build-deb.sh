#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="battery-manager"
VERSION="1.0.1"
ARCH="all"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/DEBIAN" \
         "$STAGE_DIR/etc/xdg/autostart" \
         "$STAGE_DIR/usr/bin" \
         "$STAGE_DIR/usr/lib/battery-manager/battery_manager/ui/tabs" \
         "$STAGE_DIR/usr/lib/systemd/user" \
         "$STAGE_DIR/usr/lib/systemd/system" \
         "$STAGE_DIR/usr/lib/systemd/system-sleep" \
         "$STAGE_DIR/usr/share/applications" \
         "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
         "$STAGE_DIR/usr/share/polkit-1/actions" \
         "$DIST_DIR"

cp "$ROOT_DIR/packaging/DEBIAN/control" "$STAGE_DIR/DEBIAN/control"
cp "$ROOT_DIR/packaging/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postinst"
cp "$ROOT_DIR/packaging/DEBIAN/postrm" "$STAGE_DIR/DEBIAN/postrm"

cp "$ROOT_DIR/src/battery_manager/"*.py "$STAGE_DIR/usr/lib/battery-manager/battery_manager/"
cp "$ROOT_DIR/src/battery_manager/ui/"*.py "$STAGE_DIR/usr/lib/battery-manager/battery_manager/ui/"
cp "$ROOT_DIR/src/battery_manager/ui/tabs/"*.py "$STAGE_DIR/usr/lib/battery-manager/battery_manager/ui/tabs/"

cat > "$STAGE_DIR/usr/bin/battery-manager" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/battery-manager" not in sys.path:
    sys.path.insert(0, "/usr/lib/battery-manager")

from battery_manager.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

cat > "$STAGE_DIR/usr/bin/battery-manager-daemon" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/battery-manager" not in sys.path:
    sys.path.insert(0, "/usr/lib/battery-manager")

from battery_manager.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main(["--daemon"]))
EOF

cat > "$STAGE_DIR/usr/lib/battery-manager/battery-manager-helper" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/battery-manager" not in sys.path:
    sys.path.insert(0, "/usr/lib/battery-manager")

from battery_manager.helper import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

cp "$ROOT_DIR/packaging/etc/xdg/autostart/battery-manager.desktop" \
   "$STAGE_DIR/etc/xdg/autostart/battery-manager.desktop"
cp "$ROOT_DIR/packaging/etc/xdg/autostart/battery-manager-daemon.desktop" \
   "$STAGE_DIR/etc/xdg/autostart/battery-manager-daemon.desktop"
cp "$ROOT_DIR/packaging/usr/lib/systemd/user/battery-manager-daemon.service" \
   "$STAGE_DIR/usr/lib/systemd/user/battery-manager-daemon.service"
cp "$ROOT_DIR/packaging/usr/lib/systemd/system/battery-manager-restore.service" \
   "$STAGE_DIR/usr/lib/systemd/system/battery-manager-restore.service"
cp "$ROOT_DIR/packaging/usr/lib/systemd/system-sleep/battery-manager" \
   "$STAGE_DIR/usr/lib/systemd/system-sleep/battery-manager"
cp "$ROOT_DIR/packaging/usr/share/applications/battery-manager.desktop" \
   "$STAGE_DIR/usr/share/applications/battery-manager.desktop"
cp "$ROOT_DIR/packaging/usr/share/icons/hicolor/scalable/apps/battery-manager.svg" \
   "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/battery-manager.svg"
cp "$ROOT_DIR/packaging/usr/share/polkit-1/actions/org.linuxmint.batterymanager.policy" \
   "$STAGE_DIR/usr/share/polkit-1/actions/org.linuxmint.batterymanager.policy"

find "$STAGE_DIR" -type d -exec chmod 0755 {} +
find "$STAGE_DIR/usr/lib/battery-manager" -type f -name "*.py" -exec chmod 0644 {} +
chmod 0644 "$STAGE_DIR/DEBIAN/control" \
           "$STAGE_DIR/etc/xdg/autostart/battery-manager.desktop" \
           "$STAGE_DIR/etc/xdg/autostart/battery-manager-daemon.desktop" \
           "$STAGE_DIR/usr/lib/systemd/user/battery-manager-daemon.service" \
           "$STAGE_DIR/usr/lib/systemd/system/battery-manager-restore.service" \
           "$STAGE_DIR/usr/share/applications/battery-manager.desktop" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/battery-manager.svg" \
           "$STAGE_DIR/usr/share/polkit-1/actions/org.linuxmint.batterymanager.policy"
chmod 0755 "$STAGE_DIR/DEBIAN/postinst" \
           "$STAGE_DIR/DEBIAN/postrm" \
           "$STAGE_DIR/usr/bin/battery-manager" \
           "$STAGE_DIR/usr/bin/battery-manager-daemon" \
           "$STAGE_DIR/usr/lib/battery-manager/battery-manager-helper" \
           "$STAGE_DIR/usr/lib/systemd/system-sleep/battery-manager"

INSTALLED_SIZE_KB=$(du -sk --exclude=DEBIAN "$STAGE_DIR" | awk '{print $1}')
echo "Installed-Size: ${INSTALLED_SIZE_KB}" >> "$STAGE_DIR/DEBIAN/control"

dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
