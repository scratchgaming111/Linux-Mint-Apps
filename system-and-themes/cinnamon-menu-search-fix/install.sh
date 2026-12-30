#!/usr/bin/env bash
set -euo pipefail

UUID="menu@cinnamon.org"
SRC_DIR="/usr/share/cinnamon/applets/${UUID}"
DEST_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/cinnamon/applets/${UUID}"

reload_applet() {
    if ! command -v dbus-send >/dev/null 2>&1; then
        return 0
    fi
    if [ -n "${DBUS_SESSION_BUS_ADDRESS:-}" ]; then
        dbus-send --session --dest=org.Cinnamon --type=method_call \
            /org/Cinnamon org.Cinnamon.ReloadXlet \
            "string:${UUID}" "string:APPLET" >/dev/null 2>&1 || true
    elif [ "$(id -u)" -eq 0 ]; then
        local target_user target_uid bus_path
        target_user="$(stat -c '%U' "$HOME" 2>/dev/null || true)"
        target_uid="$(id -u "$target_user" 2>/dev/null || true)"
        bus_path="/run/user/${target_uid}/bus"
        if [ -n "$target_user" ] && [ "$target_user" != "root" ] && [ -S "$bus_path" ]; then
            su -s /bin/sh "$target_user" -c \
                "DBUS_SESSION_BUS_ADDRESS='unix:path=${bus_path}' dbus-send --session --dest=org.Cinnamon --type=method_call /org/Cinnamon org.Cinnamon.ReloadXlet 'string:${UUID}' 'string:APPLET'" \
                >/dev/null 2>&1 || true
        fi
    fi
}

if [ "${1:-}" = "--uninstall" ]; then
    if [ -d "$DEST_DIR" ]; then
        rm -rf "$DEST_DIR"
        reload_applet
        echo "Removed override: $DEST_DIR"
        echo "Reverted to system ${UUID}."
        echo "Note: if the change is not visible yet, restart Cinnamon (Alt+F2, type 'r', Enter)."
    else
        echo "No override found at $DEST_DIR"
    fi
    exit 0
fi

if [ ! -f "${SRC_DIR}/applet.js" ]; then
    echo "Error: system menu applet not found at ${SRC_DIR}/applet.js" >&2
    exit 1
fi

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT
cp -a "${SRC_DIR}/." "${TMP_DIR}/"

python3 - "${TMP_DIR}/applet.js" <<'PY'
import pathlib, sys

path = pathlib.Path(sys.argv[1])
text = path.read_text(encoding="utf-8")

old = """                if (ba.matchIndex < bb.matchIndex) {
                    return -1;
                } else
                if (bb.matchIndex < ba.matchIndex) {
                    return 1;
                }

                return ba.name.localeCompare(bb.name);"""

new = """                if (ba.matchIndex < bb.matchIndex) {
                    return -1;
                } else
                if (bb.matchIndex < ba.matchIndex) {
                    return 1;
                }

                if (ba.name.length !== bb.name.length) {
                    return ba.name.length - bb.name.length;
                }

                return ba.name.localeCompare(bb.name);"""

if new in text:
    print("Patch already present in source applet.js.")
elif text.count(old) == 1:
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    print("Patched search sort tie-breaker (shorter name first).")
else:
    raise SystemExit(
        f"Error: expected exactly 1 match for sort tie-breaker block in {path}, "
        f"found {text.count(old)}."
    )
PY

mkdir -p "$(dirname "$DEST_DIR")"
rm -rf "$DEST_DIR"
mv "$TMP_DIR" "$DEST_DIR"
chmod -R a+rX "$DEST_DIR"
if [ "$(id -u)" -eq 0 ]; then
    HOME_OWNER="$(stat -c '%u:%g' "$HOME" 2>/dev/null || true)"
    if [ -n "$HOME_OWNER" ] && [ "$HOME_OWNER" != "0:0" ]; then
        chown -R "$HOME_OWNER" "$DEST_DIR"
    fi
fi
trap - EXIT

reload_applet

echo "Installed Cinnamon menu search fix to: $DEST_DIR"
echo "Note: if the running menu still uses the system copy, restart Cinnamon (Alt+F2, type 'r', Enter)."
