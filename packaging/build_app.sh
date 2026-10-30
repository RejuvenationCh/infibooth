#!/bin/bash
#
# Build the self-contained, unsigned PhotoBooth.app (PyInstaller, arm64).
#
# Usage: bash packaging/build_app.sh
#
# Prerequisites: the project .venv created by `bash install.sh`, plus the
# build-only packages from requirements-packaging.txt.
#
# Output: dist/PhotoBooth.app  (git-ignored; copy it anywhere to run it).

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
PYTHON="${PHOTOBOOTH_PYTHON:-$ROOT/.venv/bin/python}"
APP="$ROOT/dist/PhotoBooth.app"
SPEC="$SCRIPT_DIR/PhotoBooth.spec"

cd "$ROOT"

if [ "$(uname -s)" != 'Darwin' ]; then
    echo "ERROR: the PhotoBooth .app can only be built on macOS." >&2
    exit 1
fi

if [ "$(uname -m)" != 'arm64' ]; then
    echo "WARNING: this spec targets arm64; the host is $(uname -m)." >&2
fi

if [ ! -x "$PYTHON" ]; then
    echo "ERROR: no Python interpreter at $PYTHON" >&2
    echo "Run the project installer first: bash install.sh" >&2
    exit 1
fi

if ! "$PYTHON" -c 'import PyInstaller' >/dev/null 2>&1; then
    echo "ERROR: PyInstaller is not installed in $PYTHON" >&2
    echo "Install the build-only packages with:" >&2
    echo "  $PYTHON -m pip install -r requirements-packaging.txt" >&2
    exit 1
fi

if [ ! -f "$SPEC" ]; then
    echo "ERROR: missing spec file: $SPEC" >&2
    exit 1
fi

rm -rf "$ROOT/packaging/build" "$APP"

echo "[INFO] Building PhotoBooth.app with $("$PYTHON" -m PyInstaller --version)..."
"$PYTHON" -m PyInstaller \
    --noconfirm \
    --clean \
    --workpath "$ROOT/packaging/build" \
    --distpath "$ROOT/dist" \
    "$SPEC"

if [ ! -d "$APP" ]; then
    echo "ERROR: build finished but $APP is missing." >&2
    exit 1
fi

if [ ! -x "$APP/Contents/MacOS/PhotoBooth" ]; then
    echo "ERROR: bundle has no executable at $APP/Contents/MacOS/PhotoBooth" >&2
    exit 1
fi

echo "[INFO] Built: $APP"
file "$APP/Contents/MacOS/PhotoBooth"
echo "[INFO] Bundle size: $(du -sh "$APP" | awk '{print $1}')"
echo "[INFO] Unsigned local build (no notarization). Launch with:"
echo "  open \"$APP\""
