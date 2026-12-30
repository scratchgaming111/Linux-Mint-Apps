#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
OUTPUT_DIR="$PROJECT_DIR/watch-output"
COLLECT_APKS=1
BUILD_ONLY=0
DRY_RUN=0
FAIL_FAST=0

export JAVA_HOME="${JAVA_HOME:-/home/linux/.local/jdks/jdk-17}"
export ANDROID_HOME="${ANDROID_HOME:-/home/linux/Android/Sdk}"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/platform-tools:$PATH"

usage() {
    cat <<EOF
Usage: ./setup-all-watch.sh [options]

Scans all immediate subfolders (including newly added folders) in:
  $SCRIPT_DIR

For each Wear OS app folder, it looks for deploy.sh (or deploy_watch.sh /
build-apk.sh / build_apk.sh) and/or a Gradle wrapper (gradlew), builds or
deploys every app found, and collects built .apk files into:
  $OUTPUT_DIR
(prefixed with the folder name so apps do not overwrite each other).

Options:
  --build-only       Build APKs via ./gradlew without deploying via ADB
  --output-dir DIR   Directory to copy built .apk files into
                     (default: $PROJECT_DIR/watch-output)
  --no-collect       Do not copy built .apk files into the output directory
  --dry-run, --list  Show discovered watch apps and actions without running them
  --fail-fast        Stop immediately on the first failure
  -h, --help         Show this help text
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --build-only)
            BUILD_ONLY=1
            shift
            ;;
        --output-dir)
            if [ "$#" -lt 2 ] || [ -z "${2:-}" ]; then
                echo "Error: --output-dir requires a directory path." >&2
                exit 1
            fi
            OUTPUT_DIR="$2"
            shift 2
            ;;
        --no-collect)
            COLLECT_APKS=0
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

OUTPUT_DIR_REAL=""
if [ "$COLLECT_APKS" -eq 1 ] && [ -d "$OUTPUT_DIR" ]; then
    OUTPUT_DIR_REAL="$(cd "$OUTPUT_DIR" && pwd -P)"
fi

MARKER_FILE="$(mktemp)"
cleanup() {
    rm -f "$MARKER_FILE"
}
trap cleanup EXIT

declare -a WATCH_DIRS=()
while IFS= read -r -d '' dir; do
    base="$(basename "$dir")"
    case "$base" in
        .*|dist|build|watch-output|__pycache__) continue ;;
    esac
    if [ -n "$OUTPUT_DIR_REAL" ]; then
        dir_real="$(cd "$dir" && pwd -P)"
        if [ "$dir_real" = "$OUTPUT_DIR_REAL" ]; then
            continue
        fi
    fi
    WATCH_DIRS+=("$dir")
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
                \( -name '.*' -o -name build -o -name dist -o -name gradle -o -name node_modules -o -name __pycache__ \) -prune \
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

detect_gradle_task() {
    local deploy_script="$1"
    if [ -n "$deploy_script" ] && [ -f "$deploy_script" ]; then
        if grep -qE 'gradlew[[:space:]]+assembleDebug' "$deploy_script"; then
            echo "assembleDebug"
            return 0
        fi
        if grep -qE 'gradlew[[:space:]]+assembleRelease' "$deploy_script"; then
            echo "assembleRelease"
            return 0
        fi
    fi
    echo "assembleRelease"
}

find_built_apks() {
    local app_dir="$1"
    local marker="$2"
    local -a found=()

    if [ -d "$app_dir" ]; then
        while IFS= read -r -d '' f; do
            found+=("$f")
        done < <(
            find "$app_dir" -type f -name '*.apk' -newer "$marker" \
                -not -path '*/.gradle/*' -print0 \
            | LC_ALL=C sort -z
        )
    fi

    if [ "${#found[@]}" -gt 0 ]; then
        printf '%s\n' "${found[@]}"
        return 0
    fi

    # Fallback: latest existing APK under app/build/outputs/apk or dist/
    local search_dirs=("$app_dir/app/build/outputs/apk" "$app_dir/dist")
    local d latest
    for d in "${search_dirs[@]}"; do
        [ -d "$d" ] || continue
        latest="$(find "$d" -type f -name '*.apk' | sort -V | tail -n 1 || true)"
        if [ -n "$latest" ]; then
            printf '%s\n' "$latest"
            return 0
        fi
    done

    return 1
}

collect_apks() {
    local app_name="$1"
    local app_dir="$2"
    local marker="$3"
    local -a apks=()
    mapfile -t apks < <(find_built_apks "$app_dir" "$marker" || true)

    if [ "${#apks[@]}" -eq 0 ]; then
        return 1
    fi

    local apk dest_name
    for apk in "${apks[@]}"; do
        if [ "$COLLECT_APKS" -eq 1 ]; then
            OUTPUT_DIR_REAL="$(mkdir -p "$OUTPUT_DIR" && cd "$OUTPUT_DIR" && pwd -P)"
            dest_name="${app_name}_$(basename "$apk")"
            cp -f "$apk" "$OUTPUT_DIR_REAL/$dest_name"
            echo "    Collected: $OUTPUT_DIR_REAL/$dest_name"
            COLLECTED+=("$OUTPUT_DIR_REAL/$dest_name")
        else
            echo "    APK: $apk"
        fi
    done
    return 0
}

declare -a SUCCEEDED=()
declare -a SKIPPED=()
declare -a FAILED=()
declare -a COLLECTED=()

TOTAL="${#WATCH_DIRS[@]}"
echo "Scanning $TOTAL watch folder(s) in $SCRIPT_DIR..."

INDEX=0
for watch_dir in "${WATCH_DIRS[@]}"; do
    INDEX=$((INDEX + 1))
    watch_name="$(basename "$watch_dir")"

    deploy_script="$(find_first_script "$watch_dir" deploy_watch.sh deploy-watch.sh deploy.sh || true)"
    build_script="$(find_first_script "$watch_dir" build_apk.sh build-apk.sh || true)"
    has_gradlew=0
    if [ -f "$watch_dir/gradlew" ]; then
        has_gradlew=1
    fi

    if [ -z "$deploy_script" ] && [ -z "$build_script" ] && [ "$has_gradlew" -eq 0 ]; then
        echo "[$INDEX/$TOTAL] SKIP  $watch_name (no deploy.sh, build-apk.sh, or gradlew found)"
        SKIPPED+=("$watch_name")
        continue
    fi

    if [ "$DRY_RUN" -eq 1 ]; then
        if [ "$BUILD_ONLY" -eq 1 ]; then
            if [ -n "$build_script" ]; then
                echo "[$INDEX/$TOTAL] FOUND $watch_name [build]  -> ${build_script#"$SCRIPT_DIR"/}"
                SUCCEEDED+=("$watch_name (build: ${build_script#"$SCRIPT_DIR"/})")
            elif [ "$has_gradlew" -eq 1 ]; then
                task="$(detect_gradle_task "$deploy_script")"
                echo "[$INDEX/$TOTAL] FOUND $watch_name [gradle] -> gradlew $task"
                SUCCEEDED+=("$watch_name (gradle: $task)")
            else
                echo "[$INDEX/$TOTAL] SKIP  $watch_name (no build-apk.sh or gradlew for --build-only)"
                SKIPPED+=("$watch_name")
            fi
        elif [ -n "$deploy_script" ]; then
            echo "[$INDEX/$TOTAL] FOUND $watch_name [deploy] -> ${deploy_script#"$SCRIPT_DIR"/}"
            SUCCEEDED+=("$watch_name (deploy: ${deploy_script#"$SCRIPT_DIR"/})")
        elif [ -n "$build_script" ]; then
            echo "[$INDEX/$TOTAL] FOUND $watch_name [build]  -> ${build_script#"$SCRIPT_DIR"/}"
            SUCCEEDED+=("$watch_name (build: ${build_script#"$SCRIPT_DIR"/})")
        else
            task="$(detect_gradle_task "")"
            echo "[$INDEX/$TOTAL] FOUND $watch_name [gradle] -> gradlew $task"
            SUCCEEDED+=("$watch_name (gradle: $task)")
        fi
        continue
    fi

    echo ""
    touch "$MARKER_FILE"
    if [ "$BUILD_ONLY" -eq 1 ]; then
        if [ -n "$build_script" ]; then
            rel_script="${build_script#"$SCRIPT_DIR"/}"
            script_dir="$(dirname "$build_script")"
            echo "==> [$INDEX/$TOTAL] Building $watch_name ($rel_script)..."
            if (cd "$script_dir" && bash "$build_script"); then
                if collect_apks "$watch_name" "$watch_dir" "$MARKER_FILE"; then
                    SUCCEEDED+=("$watch_name (built)")
                else
                    echo "    ERROR: $rel_script exited 0, but no .apk file was found." >&2
                    FAILED+=("$watch_name (no .apk produced)")
                    [ "$FAIL_FAST" -eq 1 ] && exit 1
                fi
            else
                echo "    ERROR: build failed for $watch_name ($rel_script)" >&2
                FAILED+=("$watch_name ($rel_script)")
                [ "$FAIL_FAST" -eq 1 ] && exit 1
            fi
        elif [ "$has_gradlew" -eq 1 ]; then
            task="$(detect_gradle_task "$deploy_script")"
            echo "==> [$INDEX/$TOTAL] Building $watch_name (./gradlew $task)..."
            if (cd "$watch_dir" && bash ./gradlew "$task"); then
                if collect_apks "$watch_name" "$watch_dir" "$MARKER_FILE"; then
                    SUCCEEDED+=("$watch_name (gradlew $task)")
                else
                    echo "    ERROR: gradlew $task exited 0, but no .apk file was found." >&2
                    FAILED+=("$watch_name (no .apk produced)")
                    [ "$FAIL_FAST" -eq 1 ] && exit 1
                fi
            else
                echo "    ERROR: Gradle build failed for $watch_name (./gradlew $task)" >&2
                FAILED+=("$watch_name (gradlew $task)")
                [ "$FAIL_FAST" -eq 1 ] && exit 1
            fi
        else
            echo "[$INDEX/$TOTAL] SKIP  $watch_name (no build-apk.sh or gradlew for --build-only)"
            SKIPPED+=("$watch_name")
        fi
    elif [ -n "$deploy_script" ]; then
        rel_script="${deploy_script#"$SCRIPT_DIR"/}"
        script_dir="$(dirname "$deploy_script")"
        echo "==> [$INDEX/$TOTAL] Deploying $watch_name ($rel_script)..."
        if (cd "$script_dir" && bash "$deploy_script"); then
            collect_apks "$watch_name" "$watch_dir" "$MARKER_FILE" || true
            SUCCEEDED+=("$watch_name (deployed)")
        else
            echo "    ERROR: deploy failed for $watch_name ($rel_script)" >&2
            # Still collect any APK built before ADB deploy failed.
            collect_apks "$watch_name" "$watch_dir" "$MARKER_FILE" || true
            FAILED+=("$watch_name ($rel_script)")
            [ "$FAIL_FAST" -eq 1 ] && exit 1
        fi
    elif [ -n "$build_script" ]; then
        rel_script="${build_script#"$SCRIPT_DIR"/}"
        script_dir="$(dirname "$build_script")"
        echo "==> [$INDEX/$TOTAL] Building $watch_name ($rel_script)..."
        if (cd "$script_dir" && bash "$build_script"); then
            if collect_apks "$watch_name" "$watch_dir" "$MARKER_FILE"; then
                SUCCEEDED+=("$watch_name (built)")
            else
                echo "    ERROR: $rel_script exited 0, but no .apk file was found." >&2
                FAILED+=("$watch_name (no .apk produced)")
                [ "$FAIL_FAST" -eq 1 ] && exit 1
            fi
        else
            echo "    ERROR: build failed for $watch_name ($rel_script)" >&2
            FAILED+=("$watch_name ($rel_script)")
            [ "$FAIL_FAST" -eq 1 ] && exit 1
        fi
    else
        task="$(detect_gradle_task "")"
        echo "==> [$INDEX/$TOTAL] Building $watch_name (./gradlew $task)..."
        if (cd "$watch_dir" && bash ./gradlew "$task"); then
            if collect_apks "$watch_name" "$watch_dir" "$MARKER_FILE"; then
                SUCCEEDED+=("$watch_name (gradlew $task)")
            else
                echo "    ERROR: gradlew $task exited 0, but no .apk file was found." >&2
                FAILED+=("$watch_name (no .apk produced)")
                [ "$FAIL_FAST" -eq 1 ] && exit 1
            fi
        else
            echo "    ERROR: Gradle build failed for $watch_name (./gradlew $task)" >&2
            FAILED+=("$watch_name (gradlew $task)")
            [ "$FAIL_FAST" -eq 1 ] && exit 1
        fi
    fi
done

echo ""
echo "========================================"
if [ "$DRY_RUN" -eq 1 ]; then
    echo "Dry-run summary: ${#SUCCEEDED[@]} app(s) found, ${#SKIPPED[@]} skipped"
else
    echo "Watch setup summary: ${#SUCCEEDED[@]} succeeded, ${#SKIPPED[@]} skipped, ${#FAILED[@]} failed"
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

if [ "$DRY_RUN" -eq 0 ] && [ "$COLLECT_APKS" -eq 1 ] && [ "${#COLLECTED[@]}" -gt 0 ]; then
    echo "Collected ${#COLLECTED[@]} .apk file(s) in: $OUTPUT_DIR_REAL"
fi

if [ "${#FAILED[@]}" -gt 0 ]; then
    exit 1
fi
