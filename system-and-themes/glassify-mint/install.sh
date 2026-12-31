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

Builds Glassify-Ice (dark smoked glass with cool ice-blue/cyan accents),
installs and configures Blur Cinnamon (Liquid Glass dynamic blur), and
optionally applies all live Cinnamon/GTK/Terminal settings.

Options:
  --build-only   Build theme and extension config without modifying live settings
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
