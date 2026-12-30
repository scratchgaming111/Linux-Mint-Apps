#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUILD_ONLY=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --build-only)
            BUILD_ONLY=1
            shift
            ;;
        -h|--help)
            cat <<EOF
Usage: ./install.sh [--build-only]

Builds TokyoNight-Sapphire (automatically bootstrapping fonts, icons, and the
base Tokyonight-Dark theme from vendor/ if missing) and applies desktop settings.

Options:
  --build-only   Build and link the theme without changing gsettings/Flatpak
  -h, --help     Show this help text
EOF
            exit 0
            ;;
        *)
            echo "Error: unknown option '$1'" >&2
            exit 1
            ;;
    esac
done

bash "$PROJECT_DIR/build-theme.sh"

if [ "$BUILD_ONLY" -eq 0 ]; then
    bash "$PROJECT_DIR/apply-settings.sh"
fi
