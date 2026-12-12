#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="spotdl-manager"
VERSION="$(python3 -c '
import pathlib, re, sys
text = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")
m = re.search(r"__version__\s*=\s*\"([^\"]+)\"", text)
if not m:
    raise SystemExit("Unable to read __version__")
print(m.group(1))
' "$ROOT_DIR/src/spotdl_manager/__init__.py" 2>/dev/null || sed -nE 's/^__version__[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' "$ROOT_DIR/src/spotdl_manager/__init__.py")"
if [ -z "$VERSION" ]; then
    echo "Error: could not read version from src/spotdl_manager/__init__.py" >&2
    exit 1
fi

ARCH="amd64"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"
SPOTDL_BIN="$ROOT_DIR/vendor/spotdl"

if [ ! -x "$SPOTDL_BIN" ]; then
    echo "Error: $SPOTDL_BIN is missing or not executable." >&2
    exit 1
fi

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/DEBIAN" \
         "$STAGE_DIR/opt/spotdl-manager/bin" \
         "$STAGE_DIR/usr/bin" \
         "$STAGE_DIR/usr/lib/spotdl-manager/spotdl_manager" \
         "$STAGE_DIR/usr/share/applications" \
         "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
         "$DIST_DIR"

cp "$ROOT_DIR/packaging/DEBIAN/control" "$STAGE_DIR/DEBIAN/control"
sed -i -E "s/^Version:.*/Version: ${VERSION}/" "$STAGE_DIR/DEBIAN/control"
cp "$ROOT_DIR/packaging/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postinst"
cp "$ROOT_DIR/packaging/DEBIAN/postrm" "$STAGE_DIR/DEBIAN/postrm"
cp "$SPOTDL_BIN" "$STAGE_DIR/opt/spotdl-manager/bin/spotdl"
cp "$ROOT_DIR/src/spotdl_manager/"*.py "$STAGE_DIR/usr/lib/spotdl-manager/spotdl_manager/"

# Expose bundled spotdl v4.6.0 on PATH alongside spotdl-manager
ln -sf /opt/spotdl-manager/bin/spotdl "$STAGE_DIR/usr/bin/spotdl"

cat > "$STAGE_DIR/usr/bin/spotdl-manager" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/spotdl-manager" not in sys.path:
    sys.path.insert(0, "/usr/lib/spotdl-manager")

from spotdl_manager.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

cp "$ROOT_DIR/packaging/usr/share/applications/spotdl-manager.desktop" \
   "$STAGE_DIR/usr/share/applications/spotdl-manager.desktop"
cp "$ROOT_DIR/packaging/usr/share/icons/hicolor/scalable/apps/spotdl-manager.svg" \
   "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/spotdl-manager.svg"

find "$STAGE_DIR" -type d -exec chmod 0755 {} +
chmod 0644 "$STAGE_DIR/DEBIAN/control" \
           "$STAGE_DIR/usr/lib/spotdl-manager/spotdl_manager/"*.py \
           "$STAGE_DIR/usr/share/applications/spotdl-manager.desktop" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/spotdl-manager.svg"
chmod 0755 "$STAGE_DIR/DEBIAN/postinst" \
           "$STAGE_DIR/DEBIAN/postrm" \
           "$STAGE_DIR/opt/spotdl-manager/bin/spotdl" \
           "$STAGE_DIR/usr/bin/spotdl-manager"

INSTALLED_SIZE="$(du -sk --exclude="$STAGE_DIR/DEBIAN" "$STAGE_DIR" | awk '{print $1}')"
if grep -q '^Installed-Size:' "$STAGE_DIR/DEBIAN/control"; then
    sed -i -E "s/^Installed-Size:.*/Installed-Size: ${INSTALLED_SIZE}/" "$STAGE_DIR/DEBIAN/control"
else
    sed -i -E "/^Architecture:/a Installed-Size: ${INSTALLED_SIZE}" "$STAGE_DIR/DEBIAN/control"
fi

dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
