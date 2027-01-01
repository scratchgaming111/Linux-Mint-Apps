#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_DIR="$(cd "$ROOT_DIR/../../.." && pwd)/android-output"

export JAVA_HOME="${JAVA_HOME:-/home/linux/.local/jdks/jdk-17}"
export ANDROID_HOME="${ANDROID_HOME:-/home/linux/Android/Sdk}"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$PATH"

cd "$ROOT_DIR"
./gradlew :app:assembleDebug

APK_SRC="$ROOT_DIR/app/build/outputs/apk/debug/app-debug.apk"
VERSION="$(sed -n 's/.*versionName = "\(.*\)".*/\1/p' "$ROOT_DIR/app/build.gradle.kts" | head -n1)"
APK_OUT="$OUT_DIR/sung-plus-pixel10_${VERSION:-2.0.0}.apk"

mkdir -p "$OUT_DIR"
cp -f "$APK_SRC" "$APK_OUT"

echo "Built Pixel 10 (Android 17 / API 37 / arm64-v8a) APK:"
echo "  Source:    $APK_SRC"
echo "  Collected: $APK_OUT"
