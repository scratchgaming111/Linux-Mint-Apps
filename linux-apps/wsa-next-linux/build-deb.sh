#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG="wsa-next-linux"
VER="0.6.2"
ARCH="$(dpkg --print-architecture)"
STAGE="$ROOT/build/deb-root"
OUT="$ROOT/dist/${PKG}_${VER}_${ARCH}.deb"

rm -rf "$STAGE"
mkdir -p \
    "$STAGE/DEBIAN" \
    "$STAGE/usr/bin" \
    "$STAGE/usr/lib/$PKG" \
    "$STAGE/usr/share/applications" \
    "$STAGE/usr/share/icons/hicolor/scalable/apps"

cp -r "$ROOT/src/wsa_next_linux" "$STAGE/usr/lib/$PKG/"
install -m 755 "$ROOT/packaging/wsa-next-linux" "$STAGE/usr/bin/wsa-next-linux"
install -m 644 "$ROOT/packaging/wsa-next-linux.desktop" "$STAGE/usr/share/applications/wsa-next-linux.desktop"
install -m 644 "$ROOT/packaging/wsa-next-linux-apk.desktop" "$STAGE/usr/share/applications/wsa-next-linux-apk.desktop"
install -m 644 "$ROOT/packaging/wsa-next-linux.svg" "$STAGE/usr/share/icons/hicolor/scalable/apps/wsa-next-linux.svg"

if command -v g++ >/dev/null 2>&1; then
    g++ -std=c++23 -O2 -Wall -Wextra -o "$STAGE/usr/bin/wsa-vsock-tool" "$ROOT/native/wsa_vsock_tool.cpp"
fi

cat > "$STAGE/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database /usr/share/applications || true
exit 0
EOF
chmod 755 "$STAGE/DEBIAN/postinst"

cat > "$STAGE/DEBIAN/control" <<EOF
Package: $PKG
Version: $VER
Section: utils
Priority: optional
Architecture: $ARCH
Depends: python3 (>= 3.10), python3-pyqt6, zstd, tar
Recommends: qemu-system-x86, qemu-utils, adb, policykit-1
Maintainer: WSA-Next Linux Contributors
Description: Linux edition and upgrade of wesmar/wsa-next
 Android 15 subsystem manager, upstream-compatible AF_VSOCK bridges,
 pure-Python APK/AXML inspector, double-click .apk installer dialog,
 XDG .desktop launcher generator, and QEMU/KVM + Waydroid + ADB
 controller with a TokyoNight-Sapphire dark UI.
EOF

mkdir -p "$ROOT/dist"
dpkg-deb --build --root-owner-group "$STAGE" "$OUT"
echo "Built $OUT"
