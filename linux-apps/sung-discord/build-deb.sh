#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UPSTREAM_DIR="$ROOT_DIR/upstream"
UPSTREAM_URL="https://github.com/yappologistic/Sung.git"
PATCH_FILE="$ROOT_DIR/patches/native-discord-rpc.patch"
BASE_COMMIT_FILE="$ROOT_DIR/patches/base-commit.txt"
VENDOR_DIR="$ROOT_DIR/vendor"
SIBLING_VENDOR_DIR="$ROOT_DIR/../sung/vendor"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
PKG_NAME="sung-discord"
UPSTREAM_ID="io.github.yappologistic.sung-next"
OUR_ID="io.github.scratchgaming111.sung-discord"

BUNDLE_YTMUSICAPI=1
REFRESH=0
VERSION_OVERRIDE=""
PREBUILT_BINARY=""
SHARE_DIR_OVERRIDE=""

usage() {
    cat <<EOF
Usage: ./build-deb.sh [options]

Builds the standalone sung-discord .deb package from yappologistic/Sung with
patches/native-discord-rpc.patch applied.

Options:
  --version X.Y.Z           Override package version (default: upstream/Cargo.toml or base tag)
  --prebuilt-binary PATH    Package an already-compiled patched sung-next binary
  --share-dir PATH          Directory containing usr/share assets (used with --prebuilt-binary)
  --no-bundle-ytmusicapi    Do not bundle ytmusicapi into /usr/lib/sung-discord/pylib
  --refresh                 Re-download cached ytmusicapi wheel
  -h, --help                Show this help text
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --version)
            VERSION_OVERRIDE="${2:-}"
            shift 2
            ;;
        --prebuilt-binary)
            PREBUILT_BINARY="${2:-}"
            shift 2
            ;;
        --share-dir)
            SHARE_DIR_OVERRIDE="${2:-}"
            shift 2
            ;;
        --no-bundle-ytmusicapi)
            BUNDLE_YTMUSICAPI=0
            shift
            ;;
        --refresh)
            REFRESH=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Error: unknown argument '$1'" >&2
            usage >&2
            exit 1
            ;;
    esac
done

BASE_TAG="v1.0.1"
if [ -f "$BASE_COMMIT_FILE" ]; then
    TAG_LINE="$(sed -n '2p' "$BASE_COMMIT_FILE" | tr -d '[:space:]')"
    if [ -n "$TAG_LINE" ]; then
        BASE_TAG="$TAG_LINE"
    fi
fi

if [ -z "$PREBUILT_BINARY" ]; then
    if [ ! -d "$UPSTREAM_DIR/.git" ]; then
        echo "Cloning $UPSTREAM_URL ($BASE_TAG) into $UPSTREAM_DIR ..."
        git clone --depth 1 --branch "$BASE_TAG" "$UPSTREAM_URL" "$UPSTREAM_DIR"
    fi

    if [ ! -f "$PATCH_FILE" ]; then
        echo "Error: patch file not found: $PATCH_FILE" >&2
        exit 1
    fi

    if git -C "$UPSTREAM_DIR" apply --reverse --check "$PATCH_FILE" >/dev/null 2>&1; then
        echo "Patch already applied in $UPSTREAM_DIR"
    else
        echo "Applying $PATCH_FILE to $UPSTREAM_DIR ..."
        git -C "$UPSTREAM_DIR" apply --check "$PATCH_FILE"
        git -C "$UPSTREAM_DIR" apply "$PATCH_FILE"
    fi
fi

if [ -n "$VERSION_OVERRIDE" ]; then
    VERSION="$VERSION_OVERRIDE"
elif [ -f "$UPSTREAM_DIR/Cargo.toml" ]; then
    VERSION="$(sed -n '/^\[workspace.package\]/,/^\[/s/^version = "\(.*\)"/\1/p' "$UPSTREAM_DIR/Cargo.toml" | head -n1)"
else
    VERSION="${BASE_TAG#v}"
fi

if [ -z "$VERSION" ]; then
    echo "Error: could not determine version" >&2
    exit 1
fi

UNAME_ARCH="$(uname -m)"
case "$UNAME_ARCH" in
    x86_64)  DEB_ARCH="amd64" ;;
    aarch64) DEB_ARCH="arm64" ;;
    *)
        echo "Error: unsupported architecture '$UNAME_ARCH'" >&2
        exit 1
        ;;
esac

DEB_FILE="$DIST_DIR/${PKG_NAME}_${VERSION}_${DEB_ARCH}.deb"

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/DEBIAN" "$STAGE_DIR/usr/bin" "$STAGE_DIR/usr/lib/${PKG_NAME}" "$VENDOR_DIR" "$DIST_DIR"

if [ -n "$PREBUILT_BINARY" ]; then
    if [ ! -f "$PREBUILT_BINARY" ]; then
        echo "Error: prebuilt binary not found: $PREBUILT_BINARY" >&2
        exit 1
    fi
    echo "Packaging prebuilt binary: $PREBUILT_BINARY"
    install -D -m 0755 "$PREBUILT_BINARY" "$STAGE_DIR/usr/lib/${PKG_NAME}/${PKG_NAME}"

    if [ -n "$SHARE_DIR_OVERRIDE" ]; then
        cp -a "$SHARE_DIR_OVERRIDE" "$STAGE_DIR/usr/share"
    elif [ -d "$ROOT_DIR/../sung/build/pkg/usr/share" ]; then
        cp -a "$ROOT_DIR/../sung/build/pkg/usr/share" "$STAGE_DIR/usr/share"
    else
        echo "Error: pass --share-dir PATH when ../sung/build/pkg/usr/share is unavailable." >&2
        exit 1
    fi

    # Normalize doc/license directories if copied from sung-next staging tree
    if [ -d "$STAGE_DIR/usr/share/doc/sung-next" ] && [ ! -d "$STAGE_DIR/usr/share/doc/${PKG_NAME}" ]; then
        mv "$STAGE_DIR/usr/share/doc/sung-next" "$STAGE_DIR/usr/share/doc/${PKG_NAME}"
    fi
    if [ -d "$STAGE_DIR/usr/share/licenses/sung-next" ] && [ ! -d "$STAGE_DIR/usr/share/licenses/${PKG_NAME}" ]; then
        mv "$STAGE_DIR/usr/share/licenses/sung-next" "$STAGE_DIR/usr/share/licenses/${PKG_NAME}"
    fi
else
    if ! command -v cargo >/dev/null 2>&1; then
        echo "Error: cargo not found. Install Rust 1.100+ (https://rustup.rs)." >&2
        exit 1
    fi
    echo "Building $PKG_NAME $VERSION from patched source in $UPSTREAM_DIR ..."
    (cd "$UPSTREAM_DIR" && cargo xtask install --prefix /usr --destdir "$STAGE_DIR")
    mv "$STAGE_DIR/usr/bin/sung-next" "$STAGE_DIR/usr/lib/${PKG_NAME}/${PKG_NAME}"
    chmod 0755 "$STAGE_DIR/usr/lib/${PKG_NAME}/${PKG_NAME}"
    if [ -d "$STAGE_DIR/usr/share/licenses/sung-next" ]; then
        mv "$STAGE_DIR/usr/share/licenses/sung-next" "$STAGE_DIR/usr/share/licenses/${PKG_NAME}"
    fi
    if [ -f "$UPSTREAM_DIR/README.md" ]; then
        install -D -m 0644 "$UPSTREAM_DIR/README.md" "$STAGE_DIR/usr/share/doc/${PKG_NAME}/README.md"
    fi
fi

# Bundle project README & patch metadata into package docs
install -D -m 0644 "$ROOT_DIR/README.md" "$STAGE_DIR/usr/share/doc/${PKG_NAME}/README.sung-discord.md"

PYTHON_NOTE="Uses system python3, yt-dlp, and ytmusicapi (or ~/.local/lib/sung/runtime if present)."

if [ "$BUNDLE_YTMUSICAPI" -eq 1 ]; then
    if [ "$REFRESH" -eq 0 ] && ! compgen -G "$VENDOR_DIR/ytmusicapi-*-py3-none-any.whl" >/dev/null; then
        if compgen -G "$SIBLING_VENDOR_DIR/ytmusicapi-*-py3-none-any.whl" >/dev/null; then
            echo "Reusing cached ytmusicapi wheel from $SIBLING_VENDOR_DIR ..."
            cp -a "$SIBLING_VENDOR_DIR"/ytmusicapi-*-py3-none-any.whl "$VENDOR_DIR/"
        fi
    fi

    WHEEL_META="$VENDOR_DIR/ytmusicapi-wheel.json"
    if [ "$REFRESH" -eq 1 ] || ! compgen -G "$VENDOR_DIR/ytmusicapi-*-py3-none-any.whl" >/dev/null; then
        echo "Fetching latest ytmusicapi wheel metadata from PyPI ..."
        curl -fsSL "https://pypi.org/pypi/ytmusicapi/json" -o "$WHEEL_META"
        read -r WHL_NAME WHL_SHA WHL_URL < <(python3 - "$WHEEL_META" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
for item in data["urls"]:
    if item["packagetype"] == "bdist_wheel" and item["filename"].endswith("-py3-none-any.whl"):
        print(item["filename"], item["digests"]["sha256"], item["url"])
        break
else:
    raise SystemExit("No pure-Python wheel found for ytmusicapi")
PY
        )
        rm -f "$VENDOR_DIR"/ytmusicapi-*-py3-none-any.whl
        echo "Downloading $WHL_NAME ..."
        curl -fsSL "$WHL_URL" -o "$VENDOR_DIR/$WHL_NAME"
        echo "$WHL_SHA  $VENDOR_DIR/$WHL_NAME" | sha256sum -c -
        rm -f "$WHEEL_META"
    fi

    WHL_PATH="$(ls -1 "$VENDOR_DIR"/ytmusicapi-*-py3-none-any.whl | sort -V | tail -n1)"
    WHL_BASENAME="$(basename "$WHL_PATH")"
    YTM_VER="$(printf '%s' "$WHL_BASENAME" | sed -E 's/^ytmusicapi-([^-]+)-py3-none-any\.whl$/\1/')"
    echo "Bundling $WHL_BASENAME into /usr/lib/${PKG_NAME}/pylib ..."

    mkdir -p "$STAGE_DIR/usr/lib/${PKG_NAME}/pylib"
    python3 - "$WHL_PATH" "$STAGE_DIR/usr/lib/${PKG_NAME}/pylib" <<'PY'
import pathlib, sys, zipfile
whl = pathlib.Path(sys.argv[1])
dest = pathlib.Path(sys.argv[2])
with zipfile.ZipFile(whl) as zf:
    zf.extractall(dest)
PY

    LICENSE_SRC="$(find "$STAGE_DIR/usr/lib/${PKG_NAME}/pylib" -type f -path '*.dist-info/*' \( -iname 'LICENSE*' -o -iname 'COPYING*' \) | head -n1 || true)"
    if [ -n "$LICENSE_SRC" ]; then
        install -D -m 0644 "$LICENSE_SRC" "$STAGE_DIR/usr/share/licenses/${PKG_NAME}/LICENSE.ytmusicapi"
    fi
    find "$STAGE_DIR/usr/lib/${PKG_NAME}/pylib" -type f -exec chmod 0644 {} +

    PYTHON_NOTE="Bundles pure-Python ytmusicapi ${YTM_VER} under /usr/lib/${PKG_NAME}/pylib (used automatically when ~/.local/lib/sung/runtime is absent)."
fi

# Smart launcher wrapper (does NOT spawn external sung-discord-rpc bridge;
# Discord Rich Presence is built directly into this Rust binary).
cat > "$STAGE_DIR/usr/bin/${PKG_NAME}" <<'EOF'
#!/usr/bin/env bash
if [ ! -x "${HOME}/.local/lib/sung/runtime/bin/python" ] && [ -d "/usr/lib/sung-discord/pylib" ]; then
    export PYTHONPATH="/usr/lib/sung-discord/pylib${PYTHONPATH:+:$PYTHONPATH}"
fi
exec /usr/lib/sung-discord/sung-discord "$@"
EOF
chmod 0755 "$STAGE_DIR/usr/bin/${PKG_NAME}"

# Rename desktop entry, icons, and metainfo so there are zero file conflicts with sung-next
OLD_DESKTOP="$STAGE_DIR/usr/share/applications/${UPSTREAM_ID}.desktop"
NEW_DESKTOP="$STAGE_DIR/usr/share/applications/${PKG_NAME}.desktop"
if [ -f "$OLD_DESKTOP" ]; then
    python3 - "$OLD_DESKTOP" "$NEW_DESKTOP" <<'PY'
import pathlib, re, sys
src, dst = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
text = src.read_text(encoding="utf-8")
text = re.sub(r"^Name=Sung$", "Name=Sung (Discord)", text, flags=re.MULTILINE)
text = re.sub(r"^Icon=.*$", "Icon=sung-discord", text, flags=re.MULTILINE)
text = re.sub(r"^Exec=[^\s]*sung-next", "Exec=/usr/bin/sung-discord", text, flags=re.MULTILINE)
text = re.sub(r"^StartupWMClass=.*$", "StartupWMClass=io.github.yappologistic.sung-next", text, flags=re.MULTILINE)
dst.write_text(text, encoding="utf-8")
PY
    rm -f "$OLD_DESKTOP"
fi

if [ -d "$STAGE_DIR/usr/share/icons/hicolor" ]; then
    while IFS= read -r -d '' icon_path; do
        dir="$(dirname "$icon_path")"
        base="$(basename "$icon_path")"
        new_base="${base/${UPSTREAM_ID}/${PKG_NAME}}"
        if [ "$new_base" != "$base" ]; then
            mv "$icon_path" "$dir/$new_base"
        fi
    done < <(find "$STAGE_DIR/usr/share/icons/hicolor" -type f -name "${UPSTREAM_ID}*" -print0)
fi

OLD_META="$STAGE_DIR/usr/share/metainfo/${UPSTREAM_ID}.metainfo.xml"
NEW_META="$STAGE_DIR/usr/share/metainfo/${OUR_ID}.metainfo.xml"
if [ -f "$OLD_META" ]; then
    python3 - "$OLD_META" "$NEW_META" "$OUR_ID" "$PKG_NAME" <<'PY'
import pathlib, re, sys
src, dst, our_id, pkg = sys.argv[1:5]
text = pathlib.Path(src).read_text(encoding="utf-8")
text = re.sub(r"<id>.*?</id>", f"<id>{our_id}</id>", text, count=1)
text = re.sub(r"<name>Sung</name>", "<name>Sung (Discord)</name>", text, count=1)
text = re.sub(r'<launchable type="desktop-id">.*?</launchable>', f'<launchable type="desktop-id">{pkg}.desktop</launchable>', text, count=1)
text = re.sub(r"<binary>.*?</binary>", f"<binary>{pkg}</binary>", text, count=1)
pathlib.Path(dst).write_text(text, encoding="utf-8")
PY
    rm -f "$OLD_META"
fi

if command -v desktop-file-validate >/dev/null 2>&1 && [ -f "$NEW_DESKTOP" ]; then
    desktop-file-validate "$NEW_DESKTOP"
fi

INSTALLED_SIZE_KB="$(du -sk "$STAGE_DIR/usr" | cut -f1)"
python3 - "$ROOT_DIR/packaging/DEBIAN/control.in" "$STAGE_DIR/DEBIAN/control" \
    "$VERSION" "$DEB_ARCH" "$INSTALLED_SIZE_KB" "$PYTHON_NOTE" <<'PY'
import pathlib, sys
src, dst, ver, arch, size_kb, py_note = sys.argv[1:]
text = pathlib.Path(src).read_text(encoding="utf-8")
text = (
    text.replace("@VERSION@", ver)
        .replace("@ARCH@", arch)
        .replace("@INSTALLED_SIZE@", size_kb)
        .replace("@PYTHON_NOTE@", py_note)
)
pathlib.Path(dst).write_text(text, encoding="utf-8")
PY

cp "$ROOT_DIR/packaging/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postinst"
cp "$ROOT_DIR/packaging/DEBIAN/postrm" "$STAGE_DIR/DEBIAN/postrm"

find "$STAGE_DIR" -type d -exec chmod 0755 {} +
chmod 0644 "$STAGE_DIR/DEBIAN/control"
chmod 0755 "$STAGE_DIR/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postrm" "$STAGE_DIR/usr/bin/${PKG_NAME}"
if [ -f "$STAGE_DIR/usr/lib/${PKG_NAME}/${PKG_NAME}" ]; then
    chmod 0755 "$STAGE_DIR/usr/lib/${PKG_NAME}/${PKG_NAME}"
fi

rm -f "$DIST_DIR/${PKG_NAME}_"*_"${DEB_ARCH}.deb"
dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
