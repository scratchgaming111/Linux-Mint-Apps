#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="hitman3-smf-linux"
VERSION="$(python3 -c 'import pathlib, re, sys; m = re.search(r"__version__\s*=\s*\"([^\"]+)\"", pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")); print(m.group(1))' "$ROOT_DIR/src/hitman3_smf/__init__.py")"
ARCH="amd64"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

if [[ ! -f "$ROOT_DIR/smf/compiled/main.js" ]] || [[ ! -d "$ROOT_DIR/smf/Mod Manager/dist/linux-unpacked" ]]; then
    echo "Error: SMF compiled engine or Mod Manager Linux build is missing." >&2
    echo "Build smf/compiled and smf/Mod Manager/dist/linux-unpacked first." >&2
    exit 1
fi

rm -rf "$STAGE_DIR"
rm -f "$DIST_DIR/${PKG_NAME}_"*".deb"
mkdir -p "$STAGE_DIR/DEBIAN" \
         "$STAGE_DIR/usr/bin" \
         "$STAGE_DIR/usr/lib/hitman3-smf-linux/hitman3_smf" \
         "$STAGE_DIR/usr/lib/hitman3-smf-linux/smf/Mod Manager/dist" \
         "$STAGE_DIR/usr/lib/hitman3-smf-linux/smf/For Build" \
         "$STAGE_DIR/usr/share/applications" \
         "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
         "$DIST_DIR"

cp "$ROOT_DIR/packaging/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postinst"
cp "$ROOT_DIR/packaging/DEBIAN/postrm" "$STAGE_DIR/DEBIAN/postrm"
cp "$ROOT_DIR/src/hitman3_smf/"*.py "$STAGE_DIR/usr/lib/hitman3-smf-linux/hitman3_smf/"

# Copy runtime SMF payload (excluding dev node_modules & Rust target build cache)
cp -a "$ROOT_DIR/smf/compiled" "$STAGE_DIR/usr/lib/hitman3-smf-linux/smf/"
cp -a "$ROOT_DIR/smf/node_modules" "$STAGE_DIR/usr/lib/hitman3-smf-linux/smf/"
cp -a "$ROOT_DIR/smf/Third-Party" "$STAGE_DIR/usr/lib/hitman3-smf-linux/smf/"
cp -a "$ROOT_DIR/smf/docs" "$STAGE_DIR/usr/lib/hitman3-smf-linux/smf/"
cp -a "$ROOT_DIR/smf/Mod Manager/dist/linux-unpacked" "$STAGE_DIR/usr/lib/hitman3-smf-linux/smf/Mod Manager/dist/"
cp "$ROOT_DIR/smf/For Build/config.json" "$STAGE_DIR/usr/lib/hitman3-smf-linux/smf/For Build/"
cp "$ROOT_DIR/smf/For Build/cleanMicrosoftThumbs.dat" "$STAGE_DIR/usr/lib/hitman3-smf-linux/smf/For Build/"
cp "$ROOT_DIR/smf/cleanPackageDefinition.txt" \
   "$ROOT_DIR/smf/cleanThumbs.dat" \
   "$ROOT_DIR/smf/package.json" \
   "$ROOT_DIR/smf/COPYING" \
   "$ROOT_DIR/smf/COPYING.LESSER" \
   "$STAGE_DIR/usr/lib/hitman3-smf-linux/smf/"

cat > "$STAGE_DIR/usr/bin/hitman3-smf" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/hitman3-smf-linux" not in sys.path:
    sys.path.insert(0, "/usr/lib/hitman3-smf-linux")

from hitman3_smf.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

cp "$ROOT_DIR/packaging/usr/share/applications/hitman3-smf.desktop" \
   "$STAGE_DIR/usr/share/applications/hitman3-smf.desktop"
cp "$ROOT_DIR/packaging/usr/share/icons/hicolor/scalable/apps/hitman3-smf.svg" \
   "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/hitman3-smf.svg"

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
           "$STAGE_DIR/usr/lib/hitman3-smf-linux/hitman3_smf/"*.py \
           "$STAGE_DIR/usr/share/applications/hitman3-smf.desktop" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/hitman3-smf.svg"
chmod 0755 "$STAGE_DIR/DEBIAN/postinst" \
           "$STAGE_DIR/DEBIAN/postrm" \
           "$STAGE_DIR/usr/bin/hitman3-smf"

dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
