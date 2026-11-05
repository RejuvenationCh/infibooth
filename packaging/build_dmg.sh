#!/bin/bash
#
# Package the signed InfiBooth.app into a versioned DMG with a copy-to-
# Applications install flow, an app ZIP, and SHA-256 checksums.
#
# Usage: bash packaging/build_dmg.sh [--skip-selftest]
#
# Requires an already-built dist/InfiBooth.app (bash packaging/build_app.sh).
# Runs packaging/sign_app.sh when no signing status file exists yet. The final
# app is never modified: only dist/ release artifacts and packaging/build/
# staging directories owned by this script are cleaned/replaced.
#
# The mounted DMG is inspected read-only; when not skipped, the app inside the
# mounted DMG runs its headless self-test with a fresh temporary data root,
# which also proves the bundle works from a read-only location.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
PYTHON="${PHOTOBOOTH_PYTHON:-$ROOT/.venv/bin/python}"
APP="$ROOT/dist/InfiBooth.app"
WORK_DIR="$ROOT/packaging/build"
STAGING="$WORK_DIR/dmg-staging"
MOUNT_DIR="$WORK_DIR/dmg-mount"
RUN_SELFTEST=true
if [ "${1:-}" = '--skip-selftest' ]; then
    RUN_SELFTEST=false
fi

cd "$ROOT"

if [ ! -d "$APP" ]; then
    echo "ERROR: $APP is missing. Run: bash packaging/build_app.sh" >&2
    exit 1
fi
if [ ! -x "$APP/Contents/MacOS/InfiBooth" ]; then
    echo "ERROR: $APP has no InfiBooth executable." >&2
    exit 1
fi

VERSION="$("$PYTHON" -c 'from libs.version import APP_VERSION; print(APP_VERSION)')"
DMG="$ROOT/dist/InfiBooth-${VERSION}-arm64.dmg"
ZIP="$ROOT/dist/InfiBooth-${VERSION}-arm64.zip"
SUMS_VERSIONED="$ROOT/dist/InfiBooth-${VERSION}-arm64-SHA256SUMS.txt"
SUMS_STABLE="$ROOT/dist/SHA256SUMS"
SIGNING_STATUS="$ROOT/dist/InfiBooth-${VERSION}-arm64-signing.txt"

if [ ! -f "$SIGNING_STATUS" ]; then
    echo "[INFO] No signing status recorded yet; running packaging/sign_app.sh..."
    bash "$SCRIPT_DIR/sign_app.sh"
fi

if ! codesign --verify --deep --strict "$APP" 2>/dev/null; then
    echo "ERROR: $APP does not pass codesign verification. Run: bash packaging/sign_app.sh" >&2
    exit 1
fi

# Clean only this script's own staging/artifacts.
rm -rf "$STAGING" "$MOUNT_DIR"
rm -f "$DMG" "$ZIP" "$SUMS_VERSIONED" "$SUMS_STABLE" \
      "$ROOT/dist/InfiBooth-${VERSION}-arm64-notarize.zip"
mkdir -p "$STAGING"

echo "[INFO] Staging InfiBooth.app, /Applications link and Read Me..."
ditto "$APP" "$STAGING/InfiBooth.app"
ln -s /Applications "$STAGING/Applications"
{
    echo "InfiBooth ${VERSION}"
    echo "=================="
    echo ""
    echo "Install: drag InfiBooth into the Applications folder, then launch it"
    echo "from Applications (or Finder). No Terminal, Homebrew, source checkout or"
    echo "development virtual environment is required."
    echo ""
    echo "User data (config, templates, logs, photos) is stored in"
    echo "~/Library/Application Support/PhotoBooth/ and is preserved on upgrade."
    echo "PHOTOBOOTH_DATA_ROOT can override that location."
    if [ -f "$SIGNING_STATUS" ]; then
        signing_mode="$(sed -n 's/^signing_mode: //p' "$SIGNING_STATUS" | head -1)"
        notarized="$(sed -n 's/^notarization: //p' "$SIGNING_STATUS" | head -1)"
        echo ""
        echo "Signing: ${signing_mode:-unknown} / notarization: ${notarized:-pending}"
        echo "This build is not notarized for distribution unless the status above"
        echo "says so. Gatekeeper remains enabled; do not disable it or remove"
        echo "quarantine attributes to install this build."
    fi
    echo ""
    echo "Verify the download: shasum -a 256 -c InfiBooth-${VERSION}-arm64-SHA256SUMS.txt"
} > "$STAGING/Read Me.txt"

ZIP_DIR="$(dirname "$ZIP")"
ZIP_NAME="$(basename "$ZIP")"
ditto -c -k --keepParent "$APP" "$ZIP"

echo "[INFO] Creating $DMG ..."
hdiutil create \
    -volname "InfiBooth ${VERSION}" \
    -srcfolder "$STAGING" \
    -ov -format UDZO \
    "$DMG" >/dev/null

echo "[INFO] Inspecting the DMG (read-only mount)..."
mkdir -p "$MOUNT_DIR"
hdiutil attach -nobrowse -readonly -mountpoint "$MOUNT_DIR" "$DMG" >/dev/null
DMG_APP="$MOUNT_DIR/InfiBooth.app"
DMG_OK=0
if [ -d "$DMG_APP" ] && [ -x "$DMG_APP/Contents/MacOS/InfiBooth" ] \
   && [ -L "$MOUNT_DIR/Applications" ] && [ -f "$MOUNT_DIR/Read Me.txt" ]; then
    DMG_OK=1
fi
if [ "$DMG_OK" -ne 1 ]; then
    echo "ERROR: DMG contents are incomplete (need InfiBooth.app, /Applications link, Read Me)." >&2
    hdiutil detach "$MOUNT_DIR" >/dev/null 2>&1 || true
    exit 1
fi
echo "[INFO] DMG contents verified: InfiBooth.app, Applications -> /Applications, Read Me.txt"

SELFTEST_JSON=''
if [ "$RUN_SELFTEST" = true ]; then
    FRESH_DATA="$(mktemp -d "${TMPDIR:-/tmp}/infibooth-dmg-data.XXXXXX")"
    echo "[INFO] Running read-only DMG self-test with fresh data root: $FRESH_DATA"
    set +e
    SELFTEST_OUTPUT="$(cd /tmp && KIVY_NO_ARGS=1 PHOTOBOOTH_DATA_ROOT="$FRESH_DATA" \
        "$DMG_APP/Contents/MacOS/InfiBooth" --self-test 2>&1)"
    SELFTEST_STATUS=$?
    set -e
    SELFTEST_JSON="$(printf '%s\n' "$SELFTEST_OUTPUT" | sed -n 's/^SELFTEST_JSON //p' | head -1)"
    if [ "$SELFTEST_STATUS" -ne 0 ] || [ -z "$SELFTEST_JSON" ]; then
        echo "ERROR: packaged app self-test failed from the mounted DMG (exit $SELFTEST_STATUS)." >&2
        printf '%s\n' "$SELFTEST_OUTPUT" | tail -20 >&2
        hdiutil detach "$MOUNT_DIR" >/dev/null 2>&1 || true
        exit 1
    fi
    echo "[INFO] DMG self-test OK: $SELFTEST_JSON"
    rm -rf "$FRESH_DATA"
fi

hdiutil detach "$MOUNT_DIR" >/dev/null
rmdir "$MOUNT_DIR" 2>/dev/null || true
rm -rf "$STAGING"

(
    cd "$ROOT/dist"
    shasum -a 256 "$(basename "$DMG")" "$ZIP_NAME" > "$(basename "$SUMS_VERSIONED")"
)
cp "$SUMS_VERSIONED" "$SUMS_STABLE"

echo "[INFO] Built: $DMG ($(du -sh "$DMG" | awk '{print $1}'))"
echo "[INFO] Built: $ZIP ($(du -sh "$ZIP" | awk '{print $1}'))"
echo "[INFO] Checksums: $SUMS_VERSIONED"
echo "[INFO] Checksums: $SUMS_STABLE"
cat "$SUMS_VERSIONED" | sed 's/^/  /'
if [ -n "$SELFTEST_JSON" ]; then
    echo "[INFO] Mounted-DMG self-test JSON: $SELFTEST_JSON"
fi
echo "[INFO] Signing status: $SIGNING_STATUS"
