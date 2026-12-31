#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UPSTREAM_DIR="$ROOT_DIR/upstream"
UPSTREAM_URL="https://github.com/yappologistic/Sung.git"
RELEASE_BASE="https://github.com/yappologistic/Sung/releases/download"
VENDOR_DIR="$ROOT_DIR/vendor"
STAGE_DIR="$ROOT_DIR/build/pkg"
DIST_DIR="$ROOT_DIR/dist"
PKG_NAME="sung-next"

MODE="release"
BUNDLE_YTMUSICAPI=1
REFRESH=0
VERSION_OVERRIDE=""

usage() {
    cat <<EOF
Usage: ./build-deb.sh [options]

Options:
  --mode release|source   Build from verified GitHub release binary (default: release)
                          or compile from upstream/ source via cargo xtask (needs Rust 1.100+)
  --version X.Y.Z         Override version (default: read from upstream/Cargo.toml)
  --no-bundle-ytmusicapi  Do not bundle ytmusicapi into /usr/lib/sung-next/pylib
  --refresh               Re-download cached release tarball, SHA256SUMS, and ytmusicapi wheel
  -h, --help              Show this help text
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --mode)
            MODE="${2:-}"
            shift 2
            ;;
        --version)
            VERSION_OVERRIDE="${2:-}"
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

case "$MODE" in
    release|source) ;;
    *)
        echo "Error: --mode must be 'release' or 'source', got '$MODE'" >&2
        exit 1
        ;;
esac

if [ ! -d "$UPSTREAM_DIR/.git" ]; then
    echo "Cloning $UPSTREAM_URL into $UPSTREAM_DIR ..."
    git clone --depth 1 "$UPSTREAM_URL" "$UPSTREAM_DIR"
fi

if [ -n "$VERSION_OVERRIDE" ]; then
    VERSION="$VERSION_OVERRIDE"
else
    VERSION="$(sed -n '/^\[workspace.package\]/,/^\[/s/^version = "\(.*\)"/\1/p' "$UPSTREAM_DIR/Cargo.toml" | head -n1)"
fi

if [ -z "$VERSION" ]; then
    echo "Error: could not determine version from $UPSTREAM_DIR/Cargo.toml" >&2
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
mkdir -p "$STAGE_DIR/DEBIAN" "$VENDOR_DIR" "$DIST_DIR"

if [ "$MODE" = "release" ]; then
    TARBALL_NAME="${PKG_NAME}-${VERSION}-linux-${UNAME_ARCH}.tar.gz"
    TARBALL_PATH="$VENDOR_DIR/$TARBALL_NAME"
    SUMS_PATH="$VENDOR_DIR/SHA256SUMS"
    TAG="v${VERSION}"

    if [ "$REFRESH" -eq 1 ] || [ ! -f "$SUMS_PATH" ] || ! grep -q "$TARBALL_NAME" "$SUMS_PATH"; then
        echo "Downloading $TAG/SHA256SUMS ..."
        curl -fsSL "$RELEASE_BASE/$TAG/SHA256SUMS" -o "$SUMS_PATH"
    fi

    if [ "$REFRESH" -eq 1 ] || [ ! -f "$TARBALL_PATH" ]; then
        echo "Downloading $TAG/$TARBALL_NAME ..."
        curl -fsSL "$RELEASE_BASE/$TAG/$TARBALL_NAME" -o "$TARBALL_PATH"
    fi

    echo "Verifying checksum for $TARBALL_NAME ..."
    (cd "$VENDOR_DIR" && grep " $TARBALL_NAME\$" SHA256SUMS | sha256sum -c -)

    EXTRACT_DIR="$ROOT_DIR/build/extract"
    rm -rf "$EXTRACT_DIR"
    mkdir -p "$EXTRACT_DIR"
    tar -xzf "$TARBALL_PATH" -C "$EXTRACT_DIR"

    SRC_PREFIX="$EXTRACT_DIR/${PKG_NAME}-${VERSION}-linux-${UNAME_ARCH}"
    mkdir -p "$STAGE_DIR/usr"
    cp -a "$SRC_PREFIX/bin" "$STAGE_DIR/usr/"
    cp -a "$SRC_PREFIX/share" "$STAGE_DIR/usr/"

    if [ -f "$SRC_PREFIX/README.md" ]; then
        install -D -m 0644 "$SRC_PREFIX/README.md" "$STAGE_DIR/usr/share/doc/${PKG_NAME}/README.md"
    fi
else
    if ! command -v cargo >/dev/null 2>&1; then
        echo "Error: cargo not found. Install Rust 1.100+ (https://rustup.rs) or use --mode release." >&2
        exit 1
    fi
    echo "Building $PKG_NAME $VERSION from source in $UPSTREAM_DIR ..."
    if [ -d "$ROOT_DIR/patches" ]; then
        mapfile -t PATCH_FILES < <(printf '%s\n' "$ROOT_DIR/patches/"*.patch | sort)
        APPLIED_IDX=-1
        for i in "${!PATCH_FILES[@]}"; do
            patch_file="${PATCH_FILES[$i]}"
            [ -f "$patch_file" ] || continue
            if git -C "$UPSTREAM_DIR" apply --reverse --check "$patch_file" >/dev/null 2>&1; then
                APPLIED_IDX="$i"
            fi
        done
        for i in "${!PATCH_FILES[@]}"; do
            patch_file="${PATCH_FILES[$i]}"
            [ -f "$patch_file" ] || continue
            if [ "$i" -le "$APPLIED_IDX" ]; then
                echo "Patch already applied: $(basename "$patch_file")"
            else
                echo "Applying patch: $(basename "$patch_file")"
                git -C "$UPSTREAM_DIR" apply "$patch_file"
            fi
        done
    fi
    (cd "$UPSTREAM_DIR" && cargo xtask install --prefix /usr --destdir "$STAGE_DIR")
    if [ -f "$UPSTREAM_DIR/README.md" ]; then
        install -D -m 0644 "$UPSTREAM_DIR/README.md" "$STAGE_DIR/usr/share/doc/${PKG_NAME}/README.md"
    fi
fi

PYTHON_NOTE="Uses system python3, yt-dlp, and ytmusicapi (or ~/.local/lib/sung/runtime if present)."

if [ "$BUNDLE_YTMUSICAPI" -eq 1 ]; then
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

    # Copy ytmusicapi license into the package license directory if present
    LICENSE_SRC="$(find "$STAGE_DIR/usr/lib/${PKG_NAME}/pylib" -type f -path '*.dist-info/*' \( -iname 'LICENSE*' -o -iname 'COPYING*' \) | head -n1 || true)"
    if [ -n "$LICENSE_SRC" ]; then
        install -D -m 0644 "$LICENSE_SRC" "$STAGE_DIR/usr/share/licenses/${PKG_NAME}/LICENSE.ytmusicapi"
    fi
    find "$STAGE_DIR/usr/lib/${PKG_NAME}/pylib" -type f -exec chmod 0644 {} +

    PYTHON_NOTE="Bundles pure-Python ytmusicapi ${YTM_VER} under /usr/lib/${PKG_NAME}/pylib (used automatically when ~/.local/lib/sung/runtime is absent)."
fi

# Install Discord Rich Presence bridge (MPRIS -> Discord IPC, supports native/Flatpak/Snap Discord).
install -D -m 0755 "$ROOT_DIR/bridge/sung_discord_rpc.py" "$STAGE_DIR/usr/lib/${PKG_NAME}/sung_discord_rpc.py"
cat > "$STAGE_DIR/usr/bin/sung-discord-rpc" <<'EOF'
#!/usr/bin/env bash
exec python3 /usr/lib/sung-next/sung_discord_rpc.py "$@"
EOF
chmod 0755 "$STAGE_DIR/usr/bin/sung-discord-rpc"

# Move real binary under /usr/lib/sung-next/ and install smart wrapper in /usr/bin/sung-next.
# The wrapper handles:
#   - `sung-next --discord ...` forwarded to `sung-discord-rpc`
#   - Bundled ytmusicapi PYTHONPATH (skipped when ~/.local/lib/sung/runtime exists)
#   - Auto-launching Discord Rich Presence alongside normal GUI launches
mkdir -p "$STAGE_DIR/usr/lib/${PKG_NAME}"
mv "$STAGE_DIR/usr/bin/${PKG_NAME}" "$STAGE_DIR/usr/lib/${PKG_NAME}/${PKG_NAME}"
chmod 0755 "$STAGE_DIR/usr/lib/${PKG_NAME}/${PKG_NAME}"

cat > "$STAGE_DIR/usr/bin/${PKG_NAME}" <<'EOF'
#!/usr/bin/env bash
if [ "${1:-}" = "--discord" ]; then
    shift
    exec /usr/bin/sung-discord-rpc "$@"
fi

if [ ! -x "${HOME}/.local/lib/sung/runtime/bin/python" ] && [ -d "/usr/lib/sung-next/pylib" ]; then
    export PYTHONPATH="/usr/lib/sung-next/pylib${PYTHONPATH:+:$PYTHONPATH}"
fi

start_discord=1
case "${1:-}" in
    --play-pause|--next|--previous|--version|--help|-h|-V|--status|--follow|--volume|--seek|--like|--shuffle|--repeat|--play|--queue)
        start_discord=0
        ;;
esac

if [ "$start_discord" -eq 1 ] && [ -x /usr/bin/sung-discord-rpc ]; then
    if command -v setsid >/dev/null 2>&1; then
        setsid /usr/bin/sung-discord-rpc --watch-pid "$$" --quiet </dev/null >/dev/null 2>&1 &
    else
        /usr/bin/sung-discord-rpc --watch-pid "$$" --quiet </dev/null >/dev/null 2>&1 &
    fi
fi

exec /usr/lib/sung-next/sung-next "$@"
EOF
chmod 0755 "$STAGE_DIR/usr/bin/${PKG_NAME}"

DESKTOP_FILE="$STAGE_DIR/usr/share/applications/io.github.yappologistic.sung-next.desktop"
if [ -f "$DESKTOP_FILE" ]; then
    sed -i -E 's|^Exec=[^ ]*sung-next|Exec=/usr/bin/sung-next|' "$DESKTOP_FILE"
fi

if command -v desktop-file-validate >/dev/null 2>&1 && [ -f "$DESKTOP_FILE" ]; then
    desktop-file-validate "$DESKTOP_FILE"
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
chmod 0755 "$STAGE_DIR/DEBIAN/postinst" "$STAGE_DIR/DEBIAN/postrm" "$STAGE_DIR/usr/bin/${PKG_NAME}" "$STAGE_DIR/usr/bin/sung-discord-rpc"
if [ -f "$STAGE_DIR/usr/lib/${PKG_NAME}/${PKG_NAME}" ]; then
    chmod 0755 "$STAGE_DIR/usr/lib/${PKG_NAME}/${PKG_NAME}"
fi
if [ -f "$STAGE_DIR/usr/lib/${PKG_NAME}/sung_discord_rpc.py" ]; then
    chmod 0755 "$STAGE_DIR/usr/lib/${PKG_NAME}/sung_discord_rpc.py"
fi

rm -f "$DIST_DIR/${PKG_NAME}_"*_"${DEB_ARCH}.deb"
dpkg-deb --build --root-owner-group "$STAGE_DIR" "$DEB_FILE"
echo "Built: $DEB_FILE"
