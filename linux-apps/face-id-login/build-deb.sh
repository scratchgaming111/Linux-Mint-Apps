#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_NAME="face-id-login"
VERSION="$(python3 -c 'import pathlib, re, sys; m = re.search(r"__version__\s*=\s*\"([^\"]+)\"", pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")); print(m.group(1))' "$ROOT_DIR/src/face_id_login/__init__.py")"
ARCH="all"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_${ARCH}.deb"

rm -rf "$STAGE_DIR"
rm -f "$DIST_DIR/${PKG_NAME}_"*".deb"

mkdir -p "$STAGE_DIR/DEBIAN" \
         "$STAGE_DIR/etc/pam.d" \
         "$STAGE_DIR/usr/bin" \
         "$STAGE_DIR/usr/lib/face-id-login/face_id_login" \
         "$STAGE_DIR/usr/share/face-id-login/models" \
         "$STAGE_DIR/usr/share/pam-configs" \
         "$STAGE_DIR/usr/lib/systemd/system/polkit-agent-helper@.service.d" \
         "$STAGE_DIR/usr/share/applications" \
         "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps" \
         "$DIST_DIR"

cp "$ROOT_DIR/packaging/DEBIAN/conffiles" "$STAGE_DIR/DEBIAN/conffiles"
cp "$ROOT_DIR/packaging/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postinst"
cp "$ROOT_DIR/packaging/DEBIAN/prerm" "$STAGE_DIR/DEBIAN/prerm"
cp "$ROOT_DIR/packaging/DEBIAN/postrm" "$STAGE_DIR/DEBIAN/postrm"

cp "$ROOT_DIR/src/face_id_login/"*.py "$STAGE_DIR/usr/lib/face-id-login/face_id_login/"
cp "$ROOT_DIR/models/face_detection_yunet_2023mar.onnx" "$STAGE_DIR/usr/share/face-id-login/models/"
cp "$ROOT_DIR/models/face_recognition_sface_2021dec.onnx" "$STAGE_DIR/usr/share/face-id-login/models/"

cp "$ROOT_DIR/packaging/etc/pam.d/face-id-login-app" "$STAGE_DIR/etc/pam.d/face-id-login-app"
cp "$ROOT_DIR/packaging/usr/share/pam-configs/face-id-login" "$STAGE_DIR/usr/share/pam-configs/face-id-login"
cp "$ROOT_DIR/packaging/usr/lib/systemd/system/polkit-agent-helper@.service.d/50-face-id-login.conf" \
   "$STAGE_DIR/usr/lib/systemd/system/polkit-agent-helper@.service.d/50-face-id-login.conf"
cp "$ROOT_DIR/packaging/usr/share/applications/face-id-login.desktop" \
   "$STAGE_DIR/usr/share/applications/face-id-login.desktop"
cp "$ROOT_DIR/packaging/usr/share/icons/hicolor/scalable/apps/face-id-login.svg" \
   "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/face-id-login.svg"

cat > "$STAGE_DIR/usr/bin/face-id-login" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/face-id-login" not in sys.path:
    sys.path.insert(0, "/usr/lib/face-id-login")

from face_id_login.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

cat > "$STAGE_DIR/usr/lib/face-id-login/pam-face-auth" <<'EOF'
#!/usr/bin/env python3
import sys

if "/usr/lib/face-id-login" not in sys.path:
    sys.path.insert(0, "/usr/lib/face-id-login")

from face_id_login.pam_auth import main

if __name__ == "__main__":
    raise SystemExit(main())
EOF

INSTALLED_SIZE_KB="$(du -sk "$STAGE_DIR/usr" "$STAGE_DIR/etc" | awk '{s+=$1} END {print s}')"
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
           "$STAGE_DIR/DEBIAN/conffiles" \
           "$STAGE_DIR/etc/pam.d/face-id-login-app" \
           "$STAGE_DIR/usr/lib/face-id-login/face_id_login/"*.py \
           "$STAGE_DIR/usr/share/face-id-login/models/"*.onnx \
           "$STAGE_DIR/usr/share/pam-configs/face-id-login" \
           "$STAGE_DIR/usr/lib/systemd/system/polkit-agent-helper@.service.d/50-face-id-login.conf" \
           "$STAGE_DIR/usr/share/applications/face-id-login.desktop" \
           "$STAGE_DIR/usr/share/icons/hicolor/scalable/apps/face-id-login.svg"
chmod 0755 "$STAGE_DIR/DEBIAN/postinst" \
           "$STAGE_DIR/DEBIAN/prerm" \
           "$STAGE_DIR/DEBIAN/postrm" \
           "$STAGE_DIR/usr/bin/face-id-login" \
           "$STAGE_DIR/usr/lib/face-id-login/pam-face-auth"

dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
