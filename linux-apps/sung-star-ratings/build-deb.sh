#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="sung-star-ratings"
VERSION="1.1.0"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_all.deb"

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/DEBIAN" "$STAGE_DIR/usr/bin" "$STAGE_DIR/usr/lib/$PKG_NAME" \
    "$STAGE_DIR/usr/share/$PKG_NAME/covers" \
    "$STAGE_DIR/usr/share/applications" \
    "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
    "$DIST_DIR"

install -m 0644 "$ROOT_DIR/sung_ratings_core.py" "$STAGE_DIR/usr/lib/$PKG_NAME/sung_ratings_core.py"
install -m 0755 "$ROOT_DIR/sung_star_ratings_app.py" "$STAGE_DIR/usr/lib/$PKG_NAME/sung_star_ratings_app.py"
cp -f "$ROOT_DIR/assets/covers/"*.jpg "$STAGE_DIR/usr/share/$PKG_NAME/covers/"
chmod 0644 "$STAGE_DIR/usr/share/$PKG_NAME/covers/"*.jpg

cat > "$STAGE_DIR/usr/bin/$PKG_NAME" <<'EOF'
#!/usr/bin/env bash
exec python3 /usr/lib/sung-star-ratings/sung_star_ratings_app.py "$@"
EOF
chmod 0755 "$STAGE_DIR/usr/bin/$PKG_NAME"

cat > "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/$PKG_NAME.svg" <<'EOF'
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 108 108">
  <rect width="108" height="108" rx="22" fill="#161822"/>
  <circle cx="54" cy="54" r="40" fill="#1e2230" stroke="#2d3348" stroke-width="2"/>
  <polygon points="54,22 63,42 85,44 68,58 73,80 54,68 35,80 40,58 23,44 45,42" fill="#fbbf24" stroke="#7dcfff" stroke-width="2"/>
</svg>
EOF
chmod 0644 "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/$PKG_NAME.svg"

install -m 0644 "$ROOT_DIR/packaging/usr/share/applications/$PKG_NAME.desktop" \
    "$STAGE_DIR/usr/share/applications/$PKG_NAME.desktop"

INSTALLED_SIZE_KB="$(du -sk "$STAGE_DIR/usr" | cut -f1)"
python3 - "$ROOT_DIR/packaging/DEBIAN/control.in" "$STAGE_DIR/DEBIAN/control" "$VERSION" "$INSTALLED_SIZE_KB" <<'PY'
import pathlib, sys
src, dst, ver, size = sys.argv[1:]
text = pathlib.Path(src).read_text(encoding="utf-8")
pathlib.Path(dst).write_text(text.replace("@VERSION@", ver).replace("@INSTALLED_SIZE@", size), encoding="utf-8")
PY

install -m 0755 "$ROOT_DIR/packaging/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postinst"
install -m 0755 "$ROOT_DIR/packaging/DEBIAN/postrm" "$STAGE_DIR/DEBIAN/postrm"

rm -f "$DIST_DIR/${PKG_NAME}_"*_all.deb
dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
