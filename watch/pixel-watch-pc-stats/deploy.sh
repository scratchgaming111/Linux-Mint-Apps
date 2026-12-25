#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

export JAVA_HOME="${JAVA_HOME:-/home/linux/.local/jdks/jdk-17}"
export ANDROID_HOME="${ANDROID_HOME:-/home/linux/Android/Sdk}"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$PATH"

if [[ ! -x "$JAVA_HOME/bin/java" ]] && ! command -v java >/dev/null 2>&1; then
  echo "ERROR: JDK 17 not found (expected at $JAVA_HOME)." >&2
  exit 1
fi
if [[ ! -d "$ANDROID_HOME" ]]; then
  echo "ERROR: Android SDK not found at $ANDROID_HOME." >&2
  exit 1
fi

PC_IP="$(ip route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") {print $(i+1); exit}}')"
if [[ -z "${PC_IP:-}" ]]; then
  PC_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
fi
PORT="${PC_STATS_PORT:-8765}"
HOST_ARG="${PC_IP}:${PORT}"

echo "==> Building PC Stats APK (release, debug-signed)..."
./gradlew assembleRelease

APK_PATH="app/build/outputs/apk/release/app-release.apk"
if [[ ! -f "$APK_PATH" ]]; then
  echo "ERROR: APK not found at $APK_PATH" >&2
  exit 1
fi

echo "==> Selecting Pixel Watch ADB target..."
ADB_SERIAL="$(adb devices | awk 'NR>1 && $2=="device" {print $1; exit}')"
if [[ -z "${ADB_SERIAL:-}" ]]; then
  if command -v avahi-browse >/dev/null 2>&1; then
    WATCH_ADDR="$(avahi-browse -rt _adb-tls-connect._tcp 2>/dev/null | awk '/address = \[/{gsub(/[\[\]]/,"",$3); addr=$3} /port = \[/{gsub(/[\[\]]/,"",$3); if (addr && $3 ~ /^[0-9]+$/) {print addr ":" $3; exit}}')"
    if [[ -n "${WATCH_ADDR:-}" ]]; then
      echo "==> Connecting to Pixel Watch at $WATCH_ADDR..."
      adb connect "$WATCH_ADDR" || true
      ADB_SERIAL="$(adb devices | awk 'NR>1 && $2=="device" {print $1; exit}')"
    fi
  fi
fi

if [[ -z "${ADB_SERIAL:-}" ]]; then
  echo "ERROR: No connected ADB device found." >&2
  exit 1
fi

echo "==> Installing to $ADB_SERIAL..."
adb -s "$ADB_SERIAL" install -r "$APK_PATH"

echo "==> Launching PC Stats (pointing to $HOST_ARG)..."
adb -s "$ADB_SERIAL" shell "input keyevent KEYCODE_WAKEUP; am start -W -S -n com.pixelwatch.pcstats/.MainActivity --es host '$HOST_ARG'"
echo "Done! Server service: systemctl --user status pc-stats-server.service"
