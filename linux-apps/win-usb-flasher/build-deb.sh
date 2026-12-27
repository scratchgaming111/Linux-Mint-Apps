#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="win-usb-flasher"
VERSION="$(python3 -c 'import pathlib, re, sys; m = re.search(r"__version__\s*=\s*\"([^\"]+)\"", pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")); print(m.group(1))' "$ROOT_DIR/src/win_usb_flasher/__init__.py")"
ARCH="all"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

rm -rf "$STAGE_DIR"
rm -f "$DIST_DIR/${PKG_NAME}_"*".deb"

mkdir -p "$STAGE_DIR/DEBIAN" \
         "$STAGE_DIR/usr/bin" \
         "$STAGE_DIR/usr/lib/win-usb-flasher/win_usb_flasher" \
         "$STAGE_DIR/usr/share/applications" \
         "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
         "$STAGE_DIR/usr/share/polkit-1/actions" \
         "$DIST_DIR"

cp "$ROOT_DIR/packaging/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postinst"
cp "$ROOT_DIR/packaging/DEBIAN/postrm" "$STAGE_DIR/DEBIAN/postrm"
cp "$ROOT_DIR/src/win_usb_flasher/"*.py "$STAGE_DIR/usr/lib/win-usb-flasher/win_usb_flasher/"
cp "$ROOT_DIR/packaging/lib/win-usb-helper" "$STAGE_DIR/usr/lib/win-usb-flasher/win-usb-helper"
cp "$ROOT_DIR/packaging/usr/share/applications/win-usb-flasher.desktop" \
   "$STAGE_DIR/usr/share/applications/win-usb-flasher.desktop"
cp "$ROOT_DIR/packaging/usr/share/icons/hicolor/scalable/apps/win-usb-flasher.svg" \
   "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/win-usb-flasher.svg"
cp "$ROOT_DIR/packaging/usr/share/polkit-1/actions/org.linux.win-usb-flasher.policy" \
   "$STAGE_DIR/usr/share/polkit-1/actions/org.linux.win-usb-flasher.policy"

cat > "$STAGE_DIR/usr/bin/win-usb-flasher" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/win-usb-flasher" not in sys.path:
    sys.path.insert(0, "/usr/lib/win-usb-flasher")

from win_usb_flasher.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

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

find "$STAGE_DIR" -type d -exec chmod 0755 {} +
chmod 0644 "$STAGE_DIR/DEBIAN/control" \
           "$STAGE_DIR/usr/lib/win-usb-flasher/win_usb_flasher/"*.py \
           "$STAGE_DIR/usr/share/applications/win-usb-flasher.desktop" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/win-usb-flasher.svg" \
           "$STAGE_DIR/usr/share/polkit-1/actions/org.linux.win-usb-flasher.policy"
chmod 0755 "$STAGE_DIR/DEBIAN/postinst" \
           "$STAGE_DIR/DEBIAN/postrm" \
           "$STAGE_DIR/usr/bin/win-usb-flasher" \
           "$STAGE_DIR/usr/lib/win-usb-flasher/win-usb-helper"

dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
