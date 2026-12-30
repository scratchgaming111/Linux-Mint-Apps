#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
OUTPUT_DIR="$PROJECT_DIR/deb-output"
COLLECT_DEBS=1
DRY_RUN=0
FAIL_FAST=0

usage() {
    cat <<EOF
Usage: ./build-all-debs.sh [options]

Scans all immediate subfolders (including newly added folders) in:
  $SCRIPT_DIR

For each folder, it looks for build_deb.sh or build-deb.sh (checking the
folder root first, then nested subdirectories while skipping build, dist,
vendor, upstream, node_modules, target, __pycache__, and hidden directories),
builds every .deb package found, validates each package with dpkg-deb, and
optionally collects all built .deb files into a single output directory.

Options:
  --output-dir DIR   Directory to copy all built .deb files into
                     (default: $PROJECT_DIR/deb-output)
  --no-collect       Do not copy built .deb files into the output directory
  --dry-run, --list  Show discovered folders and build scripts without building
  --fail-fast        Stop immediately on the first failed build
  -h, --help         Show this help text
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --output-dir)
            if [ "$#" -lt 2 ] || [ -z "${2:-}" ]; then
                echo "Error: --output-dir requires a directory path." >&2
                exit 1
            fi
            OUTPUT_DIR="$2"
            shift 2
            ;;
        --no-collect)
            COLLECT_DEBS=0
            shift
            ;;
        --dry-run|--list)
            DRY_RUN=1
            shift
            ;;
        --fail-fast)
            FAIL_FAST=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Error: unknown option '$1'" >&2
            usage >&2
            exit 1
            ;;
    esac
done

if [ "$DRY_RUN" -eq 0 ] && ! command -v dpkg-deb >/dev/null 2>&1; then
    echo "Error: dpkg-deb is required but not installed." >&2
    exit 1
fi

OUTPUT_DIR_REAL=""
if [ "$COLLECT_DEBS" -eq 1 ]; then
    if [ "$DRY_RUN" -eq 0 ]; then
        OUTPUT_DIR_REAL="$(mkdir -p "$OUTPUT_DIR" && cd "$OUTPUT_DIR" && pwd -P)"
    elif [ -d "$OUTPUT_DIR" ]; then
        OUTPUT_DIR_REAL="$(cd "$OUTPUT_DIR" && pwd -P)"
    fi
fi

MARKER_FILE="$(mktemp)"
cleanup() {
    rm -f "$MARKER_FILE"
}
trap cleanup EXIT

# Collect immediate non-hidden subdirectories sorted deterministically.
declare -a APP_DIRS=()
while IFS= read -r -d '' dir; do
    base="$(basename "$dir")"
    case "$base" in
        .*|dist|build|__pycache__) continue ;;
    esac
    if [ -n "$OUTPUT_DIR_REAL" ]; then
        dir_real="$(cd "$dir" && pwd -P)"
        if [ "$dir_real" = "$OUTPUT_DIR_REAL" ]; then
            continue
        fi
    fi
    APP_DIRS+=("$dir")
done < <(find "$SCRIPT_DIR" -mindepth 1 -maxdepth 1 -type d -print0 | LC_ALL=C sort -z)

find_build_script() {
    local app_dir="$1"

    # Prefer direct children of the app folder.
    if [ -f "$app_dir/build_deb.sh" ]; then
        if [ -f "$app_dir/build-deb.sh" ]; then
            echo "    Note: both build_deb.sh and build-deb.sh found in $(basename "$app_dir"); using build_deb.sh" >&2
        fi
        printf '%s\n' "$app_dir/build_deb.sh"
        return 0
    fi
    if [ -f "$app_dir/build-deb.sh" ]; then
        printf '%s\n' "$app_dir/build-deb.sh"
        return 0
    fi

    # Fallback: look in nested subdirectories (skipping generated/vendor trees).
    local -a nested_underscore=()
    local -a nested_hyphen=()
    while IFS= read -r -d '' match; do
        case "$(basename "$match")" in
            build_deb.sh) nested_underscore+=("$match") ;;
            build-deb.sh) nested_hyphen+=("$match") ;;
        esac
    done < <(
        find "$app_dir" \
            \( -name '.*' -o -name build -o -name dist -o -name vendor -o -name upstream -o -name node_modules -o -name target -o -name __pycache__ \) -prune \
            -o -type f \( -name 'build_deb.sh' -o -name 'build-deb.sh' \) -print0 \
        | LC_ALL=C sort -z
    )

    if [ "${#nested_underscore[@]}" -gt 0 ]; then
        printf '%s\n' "${nested_underscore[0]}"
        return 0
    fi
    if [ "${#nested_hyphen[@]}" -gt 0 ]; then
        printf '%s\n' "${nested_hyphen[0]}"
        return 0
    fi

    return 1
}

find_built_debs() {
    local script_dir="$1"
    local app_dir="$2"
    local marker="$3"
    local -a found=()

    # Prefer .deb files created/updated during this run.
    local search_dirs=("$script_dir/dist" "$script_dir")
    if [ "$app_dir" != "$script_dir" ]; then
        search_dirs+=("$app_dir/dist" "$app_dir")
    fi

    local d f
    for d in "${search_dirs[@]}"; do
        [ -d "$d" ] || continue
        while IFS= read -r -d '' f; do
            found+=("$f")
        done < <(find "$d" -maxdepth 1 -type f -name '*.deb' -newer "$marker" -print0 | LC_ALL=C sort -z)
        if [ "${#found[@]}" -gt 0 ]; then
            printf '%s\n' "${found[@]}"
            return 0
        fi
    done

    # Fallback: latest existing .deb in dist/ (in case a script skipped rebuilding).
    for d in "$script_dir/dist" "$app_dir/dist"; do
        [ -d "$d" ] || continue
        local latest
        latest="$(find "$d" -maxdepth 1 -type f -name '*.deb' | sort -V | tail -n 1 || true)"
        if [ -n "$latest" ]; then
            printf '%s\n' "$latest"
            return 0
        fi
    done

    return 1
}

declare -a BUILT=()
declare -a SKIPPED=()
declare -a FAILED=()
declare -a COLLECTED=()

TOTAL="${#APP_DIRS[@]}"
echo "Scanning $TOTAL folder(s) in $SCRIPT_DIR..."

INDEX=0
for app_dir in "${APP_DIRS[@]}"; do
    INDEX=$((INDEX + 1))
    app_name="$(basename "$app_dir")"

    if ! script_path="$(find_build_script "$app_dir")"; then
        echo "[$INDEX/$TOTAL] SKIP  $app_name (no build_deb.sh or build-deb.sh found)"
        SKIPPED+=("$app_name")
        continue
    fi

    rel_script="${script_path#"$SCRIPT_DIR"/}"
    script_dir="$(dirname "$script_path")"

    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[$INDEX/$TOTAL] FOUND $app_name -> $rel_script"
        BUILT+=("$app_name ($rel_script)")
        continue
    fi

    echo ""
    echo "==> [$INDEX/$TOTAL] Building $app_name ($rel_script)..."
    touch "$MARKER_FILE"

    # Wait briefly if needed only when filesystem mtime granularity could collide.
    if (cd "$script_dir" && bash "$script_path"); then
        mapfile -t debs < <(find_built_debs "$script_dir" "$app_dir" "$MARKER_FILE" || true)

        if [ "${#debs[@]}" -eq 0 ]; then
            echo "    ERROR: $rel_script exited 0, but no .deb file was found." >&2
            FAILED+=("$app_name (no .deb produced)")
            if [ "$FAIL_FAST" -eq 1 ]; then
                exit 1
            fi
            continue
        fi

        deb_ok=1
        for deb in "${debs[@]}"; do
            if ! meta="$(dpkg-deb -f "$deb" Package Version Architecture 2>&1)"; then
                echo "    ERROR: invalid .deb '$deb': $meta" >&2
                deb_ok=0
                continue
            fi
            pkg="$(echo "$meta" | awk -F': ' '/^Package:/{print $2}')"
            ver="$(echo "$meta" | awk -F': ' '/^Version:/{print $2}')"
            arch="$(echo "$meta" | awk -F': ' '/^Architecture:/{print $2}')"
            echo "    OK: $(basename "$deb") (${pkg} ${ver} ${arch})"

            if [ "$COLLECT_DEBS" -eq 1 ]; then
                cp -f "$deb" "$OUTPUT_DIR_REAL/$(basename "$deb")"
                COLLECTED+=("$OUTPUT_DIR_REAL/$(basename "$deb")")
            fi
        done

        if [ "$deb_ok" -eq 1 ]; then
            BUILT+=("$app_name -> $(basename "${debs[0]}")")
        else
            FAILED+=("$app_name (invalid .deb)")
            if [ "$FAIL_FAST" -eq 1 ]; then
                exit 1
            fi
        fi
    else
        echo "    ERROR: build failed for $app_name ($rel_script)" >&2
        FAILED+=("$app_name ($rel_script)")
        if [ "$FAIL_FAST" -eq 1 ]; then
            exit 1
        fi
    fi
done

echo ""
echo "========================================"
if [ "$DRY_RUN" -eq 1 ]; then
    echo "Dry-run summary: ${#BUILT[@]} script(s) found, ${#SKIPPED[@]} skipped"
else
    echo "Build summary: ${#BUILT[@]} built, ${#SKIPPED[@]} skipped, ${#FAILED[@]} failed"
fi
echo "========================================"

if [ "${#BUILT[@]}" -gt 0 ]; then
    echo "Built / Matched:"
    for item in "${BUILT[@]}"; do
        echo "  + $item"
    done
fi

if [ "${#SKIPPED[@]}" -gt 0 ]; then
    echo "Skipped:"
    for item in "${SKIPPED[@]}"; do
        echo "  - $item"
    done
fi

if [ "${#FAILED[@]}" -gt 0 ]; then
    echo "Failed:"
    for item in "${FAILED[@]}"; do
        echo "  ! $item"
    done
fi

if [ "$DRY_RUN" -eq 0 ] && [ "$COLLECT_DEBS" -eq 1 ] && [ "${#COLLECTED[@]}" -gt 0 ]; then
    echo "Collected ${#COLLECTED[@]} .deb file(s) in: $OUTPUT_DIR_REAL"
fi

if [ "${#FAILED[@]}" -gt 0 ]; then
    exit 1
fi
