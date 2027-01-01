#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ANDROID_DIR="$ROOT_DIR/android"
export JAVA_HOME="${JAVA_HOME:-/home/linux/.local/jdks/jdk-17}"
export ANDROID_HOME="${ANDROID_HOME:-/home/linux/Android/Sdk}"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$PATH"

"$ANDROID_DIR/build-apk.sh"

PHONE_APK="$ANDROID_DIR/app/build/outputs/apk/debug/app-debug.apk"
PHONE_SERIAL="${ADB_SERIAL:-}"

if [ -z "$PHONE_SERIAL" ]; then
    while read -r line; do
        serial="$(awk '{print $1}' <<<"$line")"
        [ -z "$serial" ] && continue
        low="$(tr '[:upper:]' '[:lower:]' <<<"$line")"
        if grep -qE "watch|wisteria|aurora|r11|selene" <<<"$low"; then
            continue
        elif grep -qE "pixel_10|frankel" <<<"$low"; then
            PHONE_SERIAL="$serial"
            break
        elif [ -z "$PHONE_SERIAL" ] && grep -qE "device " <<<"$line"; then
            PHONE_SERIAL="$serial"
        fi
    done < <(adb devices -l | tail -n +2)
fi

if [ -z "$PHONE_SERIAL" ]; then
    echo "No Google Pixel 10 detected via adb (skipping install)." >&2
    exit 1
fi

SDK="$(adb -s "$PHONE_SERIAL" shell getprop ro.build.version.sdk | tr -d '\r')"
MODEL="$(adb -s "$PHONE_SERIAL" shell getprop ro.product.model | tr -d '\r')"
echo "Detected: $MODEL ($PHONE_SERIAL, Android API $SDK)"
if [ "$SDK" -lt 37 ]; then
    echo "Error: This APK targets Android 17 (API 37) for Google Pixel 10 only (device is API $SDK)." >&2
    exit 1
fi

echo "Installing Sung+ Pixel 10 APK to $PHONE_SERIAL ..."
adb -s "$PHONE_SERIAL" install -r "$PHONE_APK"
adb -s "$PHONE_SERIAL" shell "am start -n com.sung.player.plus/.MainActivity"
echo "Installed and launched com.sung.player.plus on $MODEL ($PHONE_SERIAL)!"
