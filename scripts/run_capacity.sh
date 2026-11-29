#!/usr/bin/env bash
# Device capacity benchmark on Linux, inside WSL, or on macOS.
# Full guide: docs/DEVICE_CAPACITY.md
#
#   scripts/run_capacity.sh                    quick run (a few minutes) on the built app
#   scripts/run_capacity.sh --profile full     the complete benchmark (up to 2 hours)
#   scripts/run_capacity.sh --app source       the source tree instead of the built app
#   scripts/run_capacity.sh --only compress,ocr --repeat 3
#   scripts/run_capacity.sh --resume capacity-results/<folder>
#
# Any option goes on to scripts/device_capacity.py (see its --help).
# Linux only, optional: PGSL_CAP=6G puts the whole run under a hard memory
# cap (systemd-run), on top of the benchmark's own memory checks.
set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v uv >/dev/null 2>&1; then
    echo "uv is not installed: https://docs.astral.sh/uv/" >&2
    exit 1
fi

app_args=()
if [[ " $* " != *" --app "* ]]; then
    if [[ "$(uname)" == "Darwin" ]]; then
        app="dist/PGSL PDF Toolkit.app"
    else
        app="dist/pgsl-pdf-toolkit"
    fi
    if [[ ! -e "$app" ]]; then
        echo "No built app in $app. Build it first (docs/BUILDING.md):" >&2
        echo "  uv run pyinstaller pdf-toolkit.spec --noconfirm" >&2
        exit 1
    fi
    app_args=(--app "$app")
fi

command=(uv run python scripts/device_capacity.py "${app_args[@]}" "$@")
if [[ -n "${PGSL_CAP:-}" ]] && command -v systemd-run >/dev/null 2>&1; then
    exec systemd-run --user --scope --quiet \
        -p MemoryMax="$PGSL_CAP" -p MemorySwapMax=0 "${command[@]}"
fi
exec "${command[@]}"
