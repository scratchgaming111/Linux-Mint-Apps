#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ANDROID_DIR="$ROOT_DIR/android"
export JAVA_HOME="${JAVA_HOME:-/home/linux/.local/jdks/jdk-17}"
export ANDROID_HOME="${ANDROID_HOME:-/home/linux/Android/Sdk}"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$PATH"

cd "$ANDROID_DIR"
./gradlew :phone:assembleDebug :wear:assembleDebug

PHONE_APK="$ANDROID_DIR/phone/build/outputs/apk/debug/phone-debug.apk"
WEAR_APK="$ANDROID_DIR/wear/build/outputs/apk/debug/wear-debug.apk"

echo "Built:"
echo "  Phone: $PHONE_APK"
echo "  Watch: $WEAR_APK"

PHONE_SERIAL=""
WATCH_SERIAL=""

while read -r line; do
    serial="$(awk '{print $1}' <<<"$line")"
    [ -z "$serial" ] && continue
    if grep -qE "watch|wisteria|aurora|r11|selene" <<<"$(tr '[:upper:]' '[:lower:]' <<<"$line")"; then
        WATCH_SERIAL="$serial"
    elif grep -qE "device " <<<"$line"; then
        PHONE_SERIAL="$serial"
    fi
done < <(adb devices -l | tail -n +2)

if [ -n "$PHONE_SERIAL" ]; then
    echo "Installing phone APK to $PHONE_SERIAL ..."
    adb -s "$PHONE_SERIAL" install -r "$PHONE_APK"
    adb -s "$PHONE_SERIAL" shell "am start -n com.sung.player/.MainActivity"
else
    echo "No phone detected via adb (skipping phone install)."
fi

if [ -n "$WATCH_SERIAL" ]; then
    echo "Installing watch APK to $WATCH_SERIAL ..."
    adb -s "$WATCH_SERIAL" install -r "$WEAR_APK"
    adb -s "$WATCH_SERIAL" shell "am start -n com.sung.player/.MainActivity"
else
    echo "No watch detected via adb (skipping watch install)."
fi
