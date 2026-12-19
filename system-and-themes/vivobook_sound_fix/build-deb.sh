#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VERSION="0.1.5"
ARCH="amd64"
PKG_NAME="asus-sound-fix"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
OUTPUT_DEB="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

RUST_BIN="$ROOT_DIR/sound-fix/target/release/sound-fix"
if [ ! -f "$RUST_BIN" ] && [ -f "$ROOT_DIR/debian-pkg/usr/bin/asus-sound-fix" ]; then
    RUST_BIN="$ROOT_DIR/debian-pkg/usr/bin/asus-sound-fix"
fi
CTL_SCRIPT="$ROOT_DIR/src/asus_sound_fix_ctl.py"
SERVICE_FILE="$ROOT_DIR/systemd/asus-sound-fix.service"
SLEEP_HOOK="$ROOT_DIR/systemd/system-sleep/asus-sound-fix"
MODULES_CONF="$ROOT_DIR/systemd/asus-sound-fix.modules-load.conf"
DEBIAN_DIR="$ROOT_DIR/debian-pkg/DEBIAN"

for required in "$RUST_BIN" "$CTL_SCRIPT" "$SERVICE_FILE" "$SLEEP_HOOK" "$MODULES_CONF" \
    "$DEBIAN_DIR/control" "$DEBIAN_DIR/conffiles" "$DEBIAN_DIR/postinst" \
    "$DEBIAN_DIR/prerm" "$DEBIAN_DIR/postrm"; do
    if [ ! -f "$required" ]; then
        echo "Missing required build input: $required" >&2
        exit 1
    fi
done

stage_tree() {
    local target_dir="$1"
    local target_bin="$target_dir/usr/bin/asus-sound-fix"
    if [ "$(realpath -m "$RUST_BIN")" != "$(realpath -m "$target_bin")" ]; then
        install -Dm755 "$RUST_BIN" "$target_bin"
    else
        chmod 755 "$target_bin"
    fi
    install -Dm755 "$CTL_SCRIPT" "$target_dir/usr/bin/asus-sound-fix-ctl"
    install -Dm644 "$SERVICE_FILE" "$target_dir/usr/lib/systemd/system/asus-sound-fix.service"
    install -Dm755 "$SLEEP_HOOK" "$target_dir/usr/lib/systemd/system-sleep/asus-sound-fix"
    install -Dm644 "$MODULES_CONF" "$target_dir/etc/modules-load.d/asus-sound-fix.conf"
}

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/DEBIAN" "$DIST_DIR"

stage_tree "$STAGE_DIR"
stage_tree "$ROOT_DIR/debian-pkg"

install -Dm644 "$DEBIAN_DIR/control" "$STAGE_DIR/DEBIAN/control"
install -Dm644 "$DEBIAN_DIR/conffiles" "$STAGE_DIR/DEBIAN/conffiles"
install -Dm755 "$DEBIAN_DIR/postinst" "$STAGE_DIR/DEBIAN/postinst"
install -Dm755 "$DEBIAN_DIR/prerm" "$STAGE_DIR/DEBIAN/prerm"
install -Dm755 "$DEBIAN_DIR/postrm" "$STAGE_DIR/DEBIAN/postrm"

INSTALLED_SIZE="$(du -sk --exclude=DEBIAN "$STAGE_DIR" | cut -f1)"
# Remove any existing Installed-Size line and set computed KiB size before Description
awk -v size="$INSTALLED_SIZE" '
    /^Installed-Size:/ { next }
    /^Description:/ && !done { print "Installed-Size: " size; done=1 }
    { print }
' "$STAGE_DIR/DEBIAN/control" > "$STAGE_DIR/DEBIAN/control.tmp"
mv "$STAGE_DIR/DEBIAN/control.tmp" "$STAGE_DIR/DEBIAN/control"

dpkg-deb --root-owner-group --build "$STAGE_DIR" "$OUTPUT_DEB"
echo "Built $OUTPUT_DEB (Installed-Size: ${INSTALLED_SIZE} KiB)"
