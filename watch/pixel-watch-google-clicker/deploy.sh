#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

export JAVA_HOME="${JAVA_HOME:-/home/linux/.local/jdks/jdk-17}"
export ANDROID_HOME="${ANDROID_HOME:-/home/linux/Android/Sdk}"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$PATH"

echo "==> Building G Clicker APK (optimized release)..."
./gradlew assembleRelease

APK_PATH="app/build/outputs/apk/release/app-release.apk"
if [[ ! -f "$APK_PATH" ]]; then
  echo "ERROR: APK not found at $APK_PATH" >&2
  exit 1
fi

echo "==> Checking ADB devices..."
if ! adb devices | grep -qE '[[:space:]]device$'; then
  if command -v avahi-browse >/dev/null 2>&1; then
    WATCH_ADDR="$(avahi-browse -rt _adb-tls-connect._tcp 2>/dev/null | awk '/address = \[/{gsub(/[\[\]]/,"",$3); addr=$3} /port = \[/{gsub(/[\[\]]/,"",$3); if (addr && $3 ~ /^[0-9]+$/) {print addr ":" $3; exit}}')"
    if [[ -n "${WATCH_ADDR:-}" ]]; then
      echo "==> Connecting to Pixel Watch at $WATCH_ADDR..."
      adb connect "$WATCH_ADDR" || true
    fi
  fi
fi
adb devices -l

echo "==> Installing to Pixel Watch..."
adb install -r "$APK_PATH"

echo "==> Launching G Clicker..."
adb shell "input keyevent KEYCODE_WAKEUP; am start -W -S -n com.pixelwatch.googleclicker/.MainActivity"
echo "Done!"
