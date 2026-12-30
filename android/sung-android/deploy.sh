#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
"$ROOT_DIR/build-apk.sh"

APK="$ROOT_DIR/app/build/outputs/apk/debug/app-debug.apk"

PHONE_SERIAL="${ADB_SERIAL:-}"
if [ -z "$PHONE_SERIAL" ]; then
    while read -r line; do
        serial="$(awk '{print $1}' <<<"$line")"
        [ -z "$serial" ] && continue
        if grep -qE "watch|wisteria|aurora|r11|selene" <<<"$(tr '[:upper:]' '[:lower:]' <<<"$line")"; then
            continue
        elif grep -qE "device " <<<"$line"; then
            PHONE_SERIAL="$serial"
            break
        fi
    done < <(adb devices -l | tail -n +2)
fi

if [ -z "$PHONE_SERIAL" ]; then
    echo "No Android phone detected via adb." >&2
    exit 1
fi

echo "Installing Sung+ APK to $PHONE_SERIAL ..."
adb -s "$PHONE_SERIAL" install -r "$APK"
adb -s "$PHONE_SERIAL" shell "am start -n com.sung.player.plus/.MainActivity"
echo "Installed and launched com.sung.player.plus on $PHONE_SERIAL!"
