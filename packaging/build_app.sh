#!/bin/bash
#
# Build the self-contained InfiBooth.app (PyInstaller, arm64).
#
# Usage: bash packaging/build_app.sh
#
# Prerequisites: the project .venv created by `bash install.sh`, plus the
# build-only packages from requirements-packaging.txt.
#
# Output: dist/InfiBooth.app plus dist/build-metadata.json and a versioned
# metadata copy. The build is unsigned by this script; run
# `bash packaging/sign_app.sh` afterwards for the signing status.
#
# Version and build identity come from libs/version.py:
#   APP_VERSION (single source) and PHOTOBOOTH_BUILD_ID -> git describe.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
PYTHON="${PHOTOBOOTH_PYTHON:-$ROOT/.venv/bin/python}"
APP="$ROOT/dist/InfiBooth.app"
SPEC="$SCRIPT_DIR/PhotoBooth.spec"
WORK_DIR="$ROOT/packaging/build"
METADATA="$WORK_DIR/build-metadata.json"
ICON="$ROOT/assets/icons/InfiBooth.icns"

cd "$ROOT"

if [ "$(uname -s)" != 'Darwin' ]; then
    echo "ERROR: the InfiBooth .app can only be built on macOS." >&2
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

VERSION="$("$PYTHON" -c 'from libs.version import APP_VERSION; print(APP_VERSION)')"
if [ -z "$VERSION" ]; then
    echo "ERROR: could not read APP_VERSION from libs/version.py" >&2
    exit 1
fi

if [ -z "${PHOTOBOOTH_BUILD_ID:-}" ]; then
    PHOTOBOOTH_BUILD_ID="$("$PYTHON" -c 'from libs.version import default_build_id; print(default_build_id())')"
fi
export PHOTOBOOTH_BUILD_ID

# The icon is a committed asset; regenerate deterministically if it is missing.
if [ ! -f "$ICON" ]; then
    echo "[INFO] Icon missing, generating with packaging/make_icon.py..."
    "$PYTHON" "$SCRIPT_DIR/make_icon.py"
fi
if [ ! -f "$ICON" ]; then
    echo "ERROR: missing app icon: $ICON" >&2
    exit 1
fi

# Record traceable build metadata before PyInstaller so the spec bundles the JSON.
mkdir -p "$WORK_DIR"
"$PYTHON" - "$ROOT" "$METADATA" <<'PY'
import importlib.metadata
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

from libs.version import metadata


def _safe_version(distribution):
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


root = Path(sys.argv[1])
target = Path(sys.argv[2])
data = metadata(root)
data.update({
    'python_version': sys.version.split()[0],
    'python_executable': sys.executable,
    'pyinstaller_version': importlib.metadata.version('pyinstaller'),
    'pyinstaller_hooks_contrib_version': importlib.metadata.version('pyinstaller-hooks-contrib'),
    'platform': platform.platform(),
    'machine': platform.machine(),
    'build_time_utc': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    'dependency_versions': {
        name: _version
        for name in ('kivy', 'numpy', 'opencv-python-headless', 'opencv-contrib-python',
                     'flask', 'pillow', 'qrcode', 'psutil', 'gphoto2')
        if (_version := _safe_version(name))
    },
})
target.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n', encoding='utf-8')
print(f'[INFO] Build metadata: {target}')
PY

# Clean only this project's own build outputs (never another agent's files).
rm -rf "$WORK_DIR/InfiBooth" "$WORK_DIR/PhotoBooth" "$APP" \
       "$ROOT/dist/InfiBooth" "$ROOT/dist/PhotoBooth" "$ROOT/dist/PhotoBooth.app"

echo "[INFO] Building ${APP_NAME:-InfiBooth} ${VERSION} (build ${PHOTOBOOTH_BUILD_ID}) with $("$PYTHON" -m PyInstaller --version)..."
"$PYTHON" -m PyInstaller \
    --noconfirm \
    --clean \
    --workpath "$WORK_DIR" \
    --distpath "$ROOT/dist" \
    "$SPEC"

if [ ! -d "$APP" ]; then
    echo "ERROR: build finished but $APP is missing." >&2
    exit 1
fi

BINARY="$APP/Contents/MacOS/InfiBooth"
if [ ! -x "$BINARY" ]; then
    echo "ERROR: bundle has no executable at $BINARY" >&2
    exit 1
fi

PLIST="$APP/Contents/Info.plist"
BUILT_VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$PLIST" 2>/dev/null || true)"
if [ "$BUILT_VERSION" != "$VERSION" ]; then
    echo "ERROR: bundle version '$BUILT_VERSION' does not match libs/version.py '$VERSION'" >&2
    exit 1
fi
if ! /usr/libexec/PlistBuddy -c 'Print :InfiBoothBuildID' "$PLIST" >/dev/null 2>&1; then
    echo "ERROR: bundle Info.plist is missing InfiBoothBuildID" >&2
    exit 1
fi
BUNDLE_ICON="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIconFile' "$PLIST" 2>/dev/null || true)"
if [ -z "$BUNDLE_ICON" ] || [ ! -f "$APP/Contents/Resources/$BUNDLE_ICON" ]; then
    echo "ERROR: app icon is not present in the bundle (CFBundleIconFile=$BUNDLE_ICON)" >&2
    exit 1
fi

# Publish the same metadata next to the artifacts (stable + versioned names).
cp "$METADATA" "$ROOT/dist/build-metadata.json"
cp "$METADATA" "$ROOT/dist/InfiBooth-${VERSION}-arm64-build-metadata.json"

# Remove redundant unbundled PyInstaller COLLECT directory and workpath cache.
rm -rf "$ROOT/dist/InfiBooth" "$WORK_DIR/PhotoBooth"

echo "[INFO] Built: $APP"
file "$BINARY"
echo "[INFO] Version: $VERSION (build $PHOTOBOOTH_BUILD_ID)"
echo "[INFO] Bundle size: $(du -sh "$APP" | awk '{print $1}')"
echo "[INFO] Metadata: $ROOT/dist/build-metadata.json"
echo "[INFO] Next: bash packaging/sign_app.sh && bash packaging/build_dmg.sh"
