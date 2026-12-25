#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="moviedex-linux"
VERSION="$(python3 -c '
import pathlib, re, sys
text = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")
m = re.search(r"__version__\s*=\s*\"([^\"]+)\"", text)
if not m:
    raise SystemExit("Unable to read __version__")
print(m.group(1))
' "$ROOT_DIR/src/moviedex_linux/__init__.py")"

ARCH="all"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/DEBIAN" \
         "$STAGE_DIR/usr/bin" \
         "$STAGE_DIR/usr/lib/moviedex-linux/moviedex_linux" \
         "$STAGE_DIR/usr/share/applications" \
         "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
         "$DIST_DIR"

cp "$ROOT_DIR/packaging/DEBIAN/control" "$STAGE_DIR/DEBIAN/control"
sed -i -E "s/^Version:.*/Version: ${VERSION}/" "$STAGE_DIR/DEBIAN/control"
cp "$ROOT_DIR/packaging/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postinst"
cp "$ROOT_DIR/packaging/DEBIAN/postrm" "$STAGE_DIR/DEBIAN/postrm"
cp "$ROOT_DIR/src/moviedex_linux/"*.py "$STAGE_DIR/usr/lib/moviedex-linux/moviedex_linux/"

cat > "$STAGE_DIR/usr/bin/moviedex-linux" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/moviedex-linux" not in sys.path:
    sys.path.insert(0, "/usr/lib/moviedex-linux")

from moviedex_linux.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

cp "$ROOT_DIR/packaging/usr/share/applications/moviedex-linux.desktop" \
   "$STAGE_DIR/usr/share/applications/moviedex-linux.desktop"
cp "$ROOT_DIR/packaging/usr/share/icons/hicolor/scalable/apps/moviedex-linux.svg" \
   "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/moviedex-linux.svg"

find "$STAGE_DIR" -type d -exec chmod 0755 {} +
chmod 0644 "$STAGE_DIR/DEBIAN/control" \
           "$STAGE_DIR/usr/lib/moviedex-linux/moviedex_linux/"*.py \
           "$STAGE_DIR/usr/share/applications/moviedex-linux.desktop" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/moviedex-linux.svg"
chmod 0755 "$STAGE_DIR/DEBIAN/postinst" \
           "$STAGE_DIR/DEBIAN/postrm" \
           "$STAGE_DIR/usr/bin/moviedex-linux"

INSTALLED_SIZE="$(du -sk --exclude="$STAGE_DIR/DEBIAN" "$STAGE_DIR" | awk '{print $1}')"
if grep -q '^Installed-Size:' "$STAGE_DIR/DEBIAN/control"; then
    sed -i -E "s/^Installed-Size:.*/Installed-Size: ${INSTALLED_SIZE}/" "$STAGE_DIR/DEBIAN/control"
else
    sed -i -E "/^Architecture:/a Installed-Size: ${INSTALLED_SIZE}" "$STAGE_DIR/DEBIAN/control"
fi

dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
