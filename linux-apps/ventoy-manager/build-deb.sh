#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="ventoy-manager"
VERSION="$(python3 -c 'import pathlib, re, sys; m = re.search(r"__version__\s*=\s*\"([^\"]+)\"", pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")); print(m.group(1))' "$ROOT_DIR/src/ventoy_manager/__init__.py")"
ARCH="$(dpkg --print-architecture 2>/dev/null || echo amd64)"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

VENDOR_VENTOY_SRC="$(find "$ROOT_DIR/vendor" -maxdepth 1 -type d -name 'ventoy-*' | sort -r | head -n 1)"
if [[ -z "$VENDOR_VENTOY_SRC" || ! -f "$VENDOR_VENTOY_SRC/Ventoy2Disk.sh" ]]; then
    echo "Error: Ventoy directory not found under $ROOT_DIR/vendor/" >&2
    exit 1
fi

rm -rf "$STAGE_DIR"
rm -f "$DIST_DIR/${PKG_NAME}_"*".deb"
mkdir -p "$STAGE_DIR/DEBIAN" \
         "$STAGE_DIR/usr/bin" \
         "$STAGE_DIR/usr/lib/ventoy-manager/ventoy_manager" \
         "$STAGE_DIR/usr/lib/ventoy-manager/vendor/ventoy" \
         "$STAGE_DIR/usr/share/applications" \
         "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
         "$STAGE_DIR/usr/share/polkit-1/actions" \
         "$DIST_DIR"

cp "$ROOT_DIR/packaging/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postinst"
cp "$ROOT_DIR/packaging/DEBIAN/postrm" "$STAGE_DIR/DEBIAN/postrm"
cp "$ROOT_DIR/src/ventoy_manager/"*.py "$STAGE_DIR/usr/lib/ventoy-manager/ventoy_manager/"
cp "$ROOT_DIR/packaging/lib/ventoy-root-helper" "$STAGE_DIR/usr/lib/ventoy-manager/ventoy-root-helper"
cp "$ROOT_DIR/packaging/lib/windows-usb-helper" "$STAGE_DIR/usr/lib/ventoy-manager/windows-usb-helper"

# Stage bundled Ventoy runtime
VENTOY_DST="$STAGE_DIR/usr/lib/ventoy-manager/vendor/ventoy"
cp -a "$VENDOR_VENTOY_SRC/boot" "$VENTOY_DST/"
cp -a "$VENDOR_VENTOY_SRC/ventoy" "$VENTOY_DST/"
cp -a "$VENDOR_VENTOY_SRC/plugin" "$VENTOY_DST/"
cp -a "$VENDOR_VENTOY_SRC/Ventoy2Disk.sh" "$VENTOY_DST/"
mkdir -p "$VENTOY_DST/tool"
cp -a "$VENDOR_VENTOY_SRC/tool/ventoy_lib.sh" "$VENTOY_DST/tool/"
cp -a "$VENDOR_VENTOY_SRC/tool/VentoyWorker.sh" "$VENTOY_DST/tool/"
if [[ -f "$VENDOR_VENTOY_SRC/tool/create_ventoy_iso_part_dm.sh" ]]; then
    cp -a "$VENDOR_VENTOY_SRC/tool/create_ventoy_iso_part_dm.sh" "$VENTOY_DST/tool/"
fi

# Include host arch toolset and pre-decompress .xz utilities
HOST_TOOL_ARCH="x86_64"
if [[ "$ARCH" == "arm64" ]]; then
    HOST_TOOL_ARCH="aarch64"
fi
cp -a "$VENDOR_VENTOY_SRC/tool/$HOST_TOOL_ARCH" "$VENTOY_DST/tool/"
if compgen -G "$VENTOY_DST/tool/$HOST_TOOL_ARCH/*.xz" > /dev/null; then
    for xzfile in "$VENTOY_DST/tool/$HOST_TOOL_ARCH/"*.xz; do
        xz -d -f "$xzfile"
    done
fi
chmod +x "$VENTOY_DST/tool/$HOST_TOOL_ARCH/"*

cat > "$STAGE_DIR/usr/bin/ventoy-manager" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/ventoy-manager" not in sys.path:
    sys.path.insert(0, "/usr/lib/ventoy-manager")

from ventoy_manager.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

cp "$ROOT_DIR/packaging/usr/share/applications/ventoy-manager.desktop" \
   "$STAGE_DIR/usr/share/applications/ventoy-manager.desktop"
cp "$ROOT_DIR/packaging/usr/share/icons/hicolor/scalable/apps/ventoy-manager.svg" \
   "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/ventoy-manager.svg"
cp "$ROOT_DIR/packaging/usr/share/polkit-1/actions/org.linux.ventoy-manager.policy" \
   "$STAGE_DIR/usr/share/polkit-1/actions/org.linux.ventoy-manager.policy"

INSTALLED_SIZE_KB="$(du -sk "$STAGE_DIR/usr" | cut -f1)"
python3 - "$ROOT_DIR/packaging/DEBIAN/control" "$STAGE_DIR/DEBIAN/control" "$VERSION" "$ARCH" "$INSTALLED_SIZE_KB" <<'PY'
import pathlib, re, sys
src, dst, ver, arch, size_kb = sys.argv[1:]
text = pathlib.Path(src).read_text(encoding="utf-8")
text = re.sub(r"^Version:\s*.*$", f"Version: {ver}", text, flags=re.MULTILINE)
text = re.sub(r"^Architecture:\s*.*$", f"Architecture: {arch}", text, flags=re.MULTILINE)
if re.search(r"^Installed-Size:\s*", text, flags=re.MULTILINE):
    text = re.sub(r"^Installed-Size:\s*.*$", f"Installed-Size: {size_kb}", text, flags=re.MULTILINE)
else:
    text = re.sub(r"^(Architecture:\s*.*)$", rf"\1\nInstalled-Size: {size_kb}", text, flags=re.MULTILINE)
pathlib.Path(dst).write_text(text, encoding="utf-8")
PY

find "$STAGE_DIR" -type d -exec chmod 0755 {} +
chmod 0644 "$STAGE_DIR/DEBIAN/control" \
           "$STAGE_DIR/usr/lib/ventoy-manager/ventoy_manager/"*.py \
           "$STAGE_DIR/usr/share/applications/ventoy-manager.desktop" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/ventoy-manager.svg" \
           "$STAGE_DIR/usr/share/polkit-1/actions/org.linux.ventoy-manager.policy"
chmod 0755 "$STAGE_DIR/DEBIAN/postinst" \
           "$STAGE_DIR/DEBIAN/postrm" \
           "$STAGE_DIR/usr/bin/ventoy-manager" \
           "$STAGE_DIR/usr/lib/ventoy-manager/ventoy-root-helper" \
           "$STAGE_DIR/usr/lib/ventoy-manager/windows-usb-helper" \
           "$VENTOY_DST/Ventoy2Disk.sh" \
           "$VENTOY_DST/tool/VentoyWorker.sh"

dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
