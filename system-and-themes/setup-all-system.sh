#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
DEB_OUTPUT_DIR="$PROJECT_DIR/deb-output"
COLLECT_DEBS=1
BUILD_ONLY=0
DRY_RUN=0
FAIL_FAST=0

usage() {
    cat <<EOF
Usage: ./setup-all-system.sh [options]

Scans all immediate subfolders (including newly added folders) in:
  $SCRIPT_DIR

For each folder, it discovers:
  - build_deb.sh or build-deb.sh  (builds .deb package and collects it into
                                   $DEB_OUTPUT_DIR)
  - install.sh or setup.sh        (runs the installer/theme setup script)
  - build-theme.sh (+ apply-settings.sh) fallback for theme folders

Options:
  --build-only          Build .deb packages and themes without applying live
                        desktop settings or running non-theme installers
  --deb-output-dir DIR  Directory to copy built .deb files into
                        (default: $PROJECT_DIR/deb-output)
  --no-collect          Do not copy built .deb files into the output directory
  --dry-run, --list     Show discovered folders and actions without running them
  --fail-fast           Stop immediately on the first failure
  -h, --help            Show this help text
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --build-only)
            BUILD_ONLY=1
            shift
            ;;
        --deb-output-dir)
            if [ "$#" -lt 2 ] || [ -z "${2:-}" ]; then
                echo "Error: --deb-output-dir requires a directory path." >&2
                exit 1
            fi
            DEB_OUTPUT_DIR="$2"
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

DEB_OUTPUT_REAL=""
if [ "$COLLECT_DEBS" -eq 1 ] && [ -d "$DEB_OUTPUT_DIR" ]; then
    DEB_OUTPUT_REAL="$(cd "$DEB_OUTPUT_DIR" && pwd -P)"
fi

MARKER_FILE="$(mktemp)"
cleanup() {
    rm -f "$MARKER_FILE"
}
trap cleanup EXIT

declare -a SYS_DIRS=()
while IFS= read -r -d '' dir; do
    base="$(basename "$dir")"
    case "$base" in
        .*|dist|build|__pycache__) continue ;;
    esac
    if [ -n "$DEB_OUTPUT_REAL" ]; then
        dir_real="$(cd "$dir" && pwd -P)"
        if [ "$dir_real" = "$DEB_OUTPUT_REAL" ]; then
            continue
        fi
    fi
    SYS_DIRS+=("$dir")
done < <(find "$SCRIPT_DIR" -mindepth 1 -maxdepth 1 -type d -print0 | LC_ALL=C sort -z)

find_first_script() {
    local app_dir="$1"
    shift
    local names=("$@")
    local name match

    for name in "${names[@]}"; do
        if [ -f "$app_dir/$name" ]; then
            printf '%s\n' "$app_dir/$name"
            return 0
        fi
    done

    for name in "${names[@]}"; do
        match="$(
            find "$app_dir" \
                \( -name '.*' -o -name build -o -name dist -o -name vendor -o -name tools -o -name debian-pkg -o -name node_modules -o -name target -o -name __pycache__ \) -prune \
                -o -type f -name "$name" -print0 \
            | LC_ALL=C sort -z | head -z -n 1 | tr -d '\0'
        )"
        if [ -n "$match" ]; then
            printf '%s\n' "$match"
            return 0
        fi
    done

    return 1
}

find_built_debs() {
    local script_dir="$1"
    local app_dir="$2"
    local marker="$3"
    local -a found=()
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

declare -a SUCCEEDED=()
declare -a SKIPPED=()
declare -a FAILED=()
declare -a COLLECTED=()

TOTAL="${#SYS_DIRS[@]}"
echo "Scanning $TOTAL system/theme folder(s) in $SCRIPT_DIR..."

INDEX=0
for sys_dir in "${SYS_DIRS[@]}"; do
    INDEX=$((INDEX + 1))
    sys_name="$(basename "$sys_dir")"

    deb_script="$(find_first_script "$sys_dir" build_deb.sh build-deb.sh || true)"
    theme_script="$(find_first_script "$sys_dir" build-theme.sh build_theme.sh || true)"
    apply_script="$(find_first_script "$sys_dir" apply-settings.sh apply_settings.sh || true)"
    install_script="$(find_first_script "$sys_dir" install.sh setup.sh || true)"

    if [ -z "$deb_script" ] && [ -z "$theme_script" ] && [ -z "$install_script" ]; then
        echo "[$INDEX/$TOTAL] SKIP  $sys_name (no build_deb.sh, build-deb.sh, build-theme.sh, or install.sh found)"
        SKIPPED+=("$sys_name")
        continue
    fi

    if [ "$DRY_RUN" -eq 1 ]; then
        if [ -n "$deb_script" ]; then
            echo "[$INDEX/$TOTAL] FOUND $sys_name [deb]     -> ${deb_script#"$SCRIPT_DIR"/}"
            SUCCEEDED+=("$sys_name (deb: ${deb_script#"$SCRIPT_DIR"/})")
        fi
        if [ "$BUILD_ONLY" -eq 1 ]; then
            if [ -n "$theme_script" ]; then
                echo "[$INDEX/$TOTAL] FOUND $sys_name [theme]   -> ${theme_script#"$SCRIPT_DIR"/}"
                SUCCEEDED+=("$sys_name (theme: ${theme_script#"$SCRIPT_DIR"/})")
            fi
        elif [ -n "$install_script" ]; then
            echo "[$INDEX/$TOTAL] FOUND $sys_name [install] -> ${install_script#"$SCRIPT_DIR"/}"
            SUCCEEDED+=("$sys_name (install: ${install_script#"$SCRIPT_DIR"/})")
        elif [ -n "$theme_script" ]; then
            echo "[$INDEX/$TOTAL] FOUND $sys_name [theme]   -> ${theme_script#"$SCRIPT_DIR"/}"
            SUCCEEDED+=("$sys_name (theme: ${theme_script#"$SCRIPT_DIR"/})")
            if [ -n "$apply_script" ]; then
                echo "[$INDEX/$TOTAL] FOUND $sys_name [apply]   -> ${apply_script#"$SCRIPT_DIR"/}"
                SUCCEEDED+=("$sys_name (apply: ${apply_script#"$SCRIPT_DIR"/})")
            fi
        fi
        continue
    fi

    if [ -n "$deb_script" ]; then
        rel_script="${deb_script#"$SCRIPT_DIR"/}"
        script_dir="$(dirname "$deb_script")"
        echo ""
        echo "==> [$INDEX/$TOTAL] Building .deb for $sys_name ($rel_script)..."
        if ! command -v dpkg-deb >/dev/null 2>&1; then
            echo "    ERROR: dpkg-deb is required but not installed." >&2
            FAILED+=("$sys_name (dpkg-deb missing)")
            [ "$FAIL_FAST" -eq 1 ] && exit 1
        else
            touch "$MARKER_FILE"
            if (cd "$script_dir" && bash "$deb_script"); then
                mapfile -t debs < <(find_built_debs "$script_dir" "$sys_dir" "$MARKER_FILE" || true)
                if [ "${#debs[@]}" -eq 0 ]; then
                    echo "    ERROR: $rel_script exited 0, but no .deb file was found." >&2
                    FAILED+=("$sys_name (no .deb produced)")
                    [ "$FAIL_FAST" -eq 1 ] && exit 1
                else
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
                            DEB_OUTPUT_REAL="$(mkdir -p "$DEB_OUTPUT_DIR" && cd "$DEB_OUTPUT_DIR" && pwd -P)"
                            cp -f "$deb" "$DEB_OUTPUT_REAL/$(basename "$deb")"
                            COLLECTED+=("$DEB_OUTPUT_REAL/$(basename "$deb")")
                        fi
                    done
                    if [ "$deb_ok" -eq 1 ]; then
                        SUCCEEDED+=("$sys_name -> $(basename "${debs[0]}")")
                    else
                        FAILED+=("$sys_name (invalid .deb)")
                        [ "$FAIL_FAST" -eq 1 ] && exit 1
                    fi
                fi
            else
                echo "    ERROR: .deb build failed for $sys_name ($rel_script)" >&2
                FAILED+=("$sys_name ($rel_script)")
                [ "$FAIL_FAST" -eq 1 ] && exit 1
            fi
        fi
    fi

    if [ "$BUILD_ONLY" -eq 1 ]; then
        if [ -n "$theme_script" ]; then
            rel_script="${theme_script#"$SCRIPT_DIR"/}"
            script_dir="$(dirname "$theme_script")"
            echo ""
            echo "==> [$INDEX/$TOTAL] Building theme for $sys_name ($rel_script)..."
            if (cd "$script_dir" && bash "$theme_script"); then
                echo "    OK: built theme $sys_name"
                SUCCEEDED+=("$sys_name (theme built)")
            else
                echo "    ERROR: theme build failed for $sys_name ($rel_script)" >&2
                FAILED+=("$sys_name ($rel_script)")
                [ "$FAIL_FAST" -eq 1 ] && exit 1
            fi
        fi
    elif [ -n "$install_script" ]; then
        rel_script="${install_script#"$SCRIPT_DIR"/}"
        script_dir="$(dirname "$install_script")"
        echo ""
        echo "==> [$INDEX/$TOTAL] Installing $sys_name ($rel_script)..."
        if (cd "$script_dir" && bash "$install_script"); then
            echo "    OK: installed $sys_name"
            SUCCEEDED+=("$sys_name (installed)")
        else
            echo "    ERROR: install failed for $sys_name ($rel_script)" >&2
            FAILED+=("$sys_name ($rel_script)")
            [ "$FAIL_FAST" -eq 1 ] && exit 1
        fi
    elif [ -n "$theme_script" ]; then
        rel_script="${theme_script#"$SCRIPT_DIR"/}"
        script_dir="$(dirname "$theme_script")"
        echo ""
        echo "==> [$INDEX/$TOTAL] Building theme for $sys_name ($rel_script)..."
        if (cd "$script_dir" && bash "$theme_script"); then
            echo "    OK: built theme $sys_name"
            SUCCEEDED+=("$sys_name (theme built)")
            if [ -n "$apply_script" ]; then
                rel_apply="${apply_script#"$SCRIPT_DIR"/}"
                apply_dir="$(dirname "$apply_script")"
                echo "==> [$INDEX/$TOTAL] Applying settings for $sys_name ($rel_apply)..."
                if (cd "$apply_dir" && bash "$apply_script"); then
                    echo "    OK: applied settings for $sys_name"
                    SUCCEEDED+=("$sys_name (settings applied)")
                else
                    echo "    ERROR: apply failed for $sys_name ($rel_apply)" >&2
                    FAILED+=("$sys_name ($rel_apply)")
                    [ "$FAIL_FAST" -eq 1 ] && exit 1
                fi
            fi
        else
            echo "    ERROR: theme build failed for $sys_name ($rel_script)" >&2
            FAILED+=("$sys_name ($rel_script)")
            [ "$FAIL_FAST" -eq 1 ] && exit 1
        fi
    fi
done

echo ""
echo "========================================"
if [ "$DRY_RUN" -eq 1 ]; then
    echo "Dry-run summary: ${#SUCCEEDED[@]} action(s) found, ${#SKIPPED[@]} skipped"
else
    echo "System/theme summary: ${#SUCCEEDED[@]} succeeded, ${#SKIPPED[@]} skipped, ${#FAILED[@]} failed"
fi
echo "========================================"

if [ "${#SUCCEEDED[@]}" -gt 0 ]; then
    echo "Succeeded / Matched:"
    for item in "${SUCCEEDED[@]}"; do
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
    echo "Collected ${#COLLECTED[@]} .deb file(s) in: $DEB_OUTPUT_REAL"
fi

if [ "${#FAILED[@]}" -gt 0 ]; then
    exit 1
fi
