#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="agy-autopilot"
VERSION="$(python3 -c '
import pathlib, re, sys
src = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")
m = re.search(r"^APP_VERSION\s*=\s*\"([^\"]+)\"", src, re.M)
if not m:
    raise SystemExit("APP_VERSION not found in src/agy_autopilot.py")
print(m.group(1))
' "$ROOT_DIR/src/agy_autopilot.py")"
ARCH="all"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/DEBIAN" \
         "$STAGE_DIR/usr/bin" \
         "$STAGE_DIR/usr/share/applications" \
         "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
         "$DIST_DIR"

cp "$ROOT_DIR/src/agy_autopilot.py" "$STAGE_DIR/usr/bin/agy-autopilot"
cp "$ROOT_DIR/packaging/usr/share/applications/agy-autopilot.desktop" \
   "$STAGE_DIR/usr/share/applications/agy-autopilot.desktop"
cp "$ROOT_DIR/packaging/usr/share/icons/hicolor/scalable/apps/agy-autopilot.svg" \
   "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/agy-autopilot.svg"

INSTALLED_SIZE="$(du -sk "$STAGE_DIR/usr" | cut -f1)"
python3 -c '
import pathlib, re, sys
src = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")
version, size = sys.argv[2], sys.argv[3]
src = re.sub(r"^Version:.*$", f"Version: {version}", src, flags=re.M)
if re.search(r"^Installed-Size:.*$", src, flags=re.M):
    src = re.sub(r"^Installed-Size:.*$", f"Installed-Size: {size}", src, flags=re.M)
else:
    src = re.sub(r"^(Architecture:.*)$", rf"\1\nInstalled-Size: {size}", src, flags=re.M)
pathlib.Path(sys.argv[4]).write_text(src, encoding="utf-8")
' "$ROOT_DIR/packaging/DEBIAN/control" "$VERSION" "$INSTALLED_SIZE" "$STAGE_DIR/DEBIAN/control"

chmod 0755 "$STAGE_DIR/DEBIAN" \
           "$STAGE_DIR/usr" \
           "$STAGE_DIR/usr/bin" \
           "$STAGE_DIR/usr/bin/agy-autopilot" \
           "$STAGE_DIR/usr/share" \
           "$STAGE_DIR/usr/share/applications" \
           "$STAGE_DIR/usr/share/icons" \
           "$STAGE_DIR/usr/share/icons/hicolor" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps"
chmod 0644 "$STAGE_DIR/DEBIAN/control" \
           "$STAGE_DIR/usr/share/applications/agy-autopilot.desktop" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/agy-autopilot.svg"

dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
