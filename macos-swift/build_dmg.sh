#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DIST_DIR="$SCRIPT_DIR/dist"
APP_BUNDLE="$DIST_DIR/InfiBooth.app"

SKIP_BUILD=0
ALLOW_EMBEDDED_OAUTH=0
BUILD_FLAGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-build)
      SKIP_BUILD=1
      shift
      ;;
    --no-bundle-gphoto2)
      BUILD_FLAGS+=("--no-bundle-gphoto2")
      shift
      ;;
    --allow-embedded-oauth)
      ALLOW_EMBEDDED_OAUTH=1
      shift
      ;;
    -h|--help)
      cat <<'HELP'
Usage: bash macos-swift/build_dmg.sh [--skip-build] [--no-bundle-gphoto2] [--allow-embedded-oauth]

Builds macos-swift/dist/InfiBooth.app (unless --skip-build is set) and packages
a compressed drag-to-Applications DMG, ZIP, and SHA256SUMS.txt in macos-swift/dist/.
Refuses to package an app containing local .oauth.env keys unless --allow-embedded-oauth is passed.
HELP
      exit 0
      ;;
    *)
      echo "[ERROR] Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

if [[ "$SKIP_BUILD" -eq 0 || ! -d "$APP_BUNDLE" ]]; then
  if [[ ${#BUILD_FLAGS[@]} -gt 0 ]]; then
    bash "$SCRIPT_DIR/build_swift_app.sh" "${BUILD_FLAGS[@]}"
  else
    bash "$SCRIPT_DIR/build_swift_app.sh"
  fi
fi

if [[ ! -x "$APP_BUNDLE/Contents/MacOS/InfiBooth" ]]; then
  echo "[ERROR] Built app missing at $APP_BUNDLE" >&2
  exit 1
fi

codesign --verify --deep --strict "$APP_BUNDLE"

if grep -Eq "InfiBoothGoogleClientID|InfiBoothGoogleClientSecret" "$APP_BUNDLE/Contents/Info.plist"; then
  if [[ "$ALLOW_EMBEDDED_OAUTH" -ne 1 ]]; then
    echo "[ERROR] Refusing to package DMG/ZIP with embedded .oauth.env credentials in Info.plist." >&2
    echo "        Move macos-swift/.oauth.env aside and rebuild, or pass --allow-embedded-oauth for a personal archive." >&2
    exit 1
  fi
  echo "[WARN] Packaging personal archive with embedded .oauth.env credentials (--allow-embedded-oauth)." >&2
fi

VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$APP_BUNDLE/Contents/Info.plist")"
DMG_PATH="$DIST_DIR/InfiBooth-${VERSION}-arm64.dmg"
ZIP_PATH="$DIST_DIR/InfiBooth-${VERSION}-arm64.zip"
SUMS_PATH="$DIST_DIR/SHA256SUMS.txt"

WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/infibooth-dmg.XXXXXX")"
STAGING_DIR="$WORK_DIR/staging"
MOUNT_DIR="$WORK_DIR/mount"
MOUNTED=0

cleanup() {
  if [[ "$MOUNTED" -eq 1 ]]; then
    hdiutil detach "$MOUNT_DIR" >/dev/null 2>&1 || true
  fi
  rm -rf "$WORK_DIR"
}
trap cleanup EXIT

mkdir -p "$STAGING_DIR" "$MOUNT_DIR"
rm -f "$DMG_PATH" "$ZIP_PATH" "$SUMS_PATH"

echo "[INFO] Staging InfiBooth ${VERSION} DMG..."
ditto "$APP_BUNDLE" "$STAGING_DIR/InfiBooth.app"
ln -s /Applications "$STAGING_DIR/Applications"

cat > "$STAGING_DIR/Read Me.txt" <<README
InfiBooth ${VERSION} (macOS Apple Silicon)
=======================================

Install:
  1. Drag InfiBooth.app into the Applications folder.
  2. Open InfiBooth from Applications.

Included runtime:
  - Native Swift / SwiftUI macOS photobooth app
  - Bundled gphoto2 + libgphoto2 drivers for USB DSLR/mirrorless cameras
  - Native AVFoundation support for webcams and HDMI capture cards

Data location:
  All events, frames, sessions, and settings are stored in:
    ~/Library/Application Support/PhotoBooth/
  Replacing InfiBooth.app preserves your existing data.
README

echo "[INFO] Creating ZIP archive..."
ditto -c -k --keepParent "$APP_BUNDLE" "$ZIP_PATH"

echo "[INFO] Creating compressed DMG..."
hdiutil create \
  -volname "InfiBooth ${VERSION}" \
  -srcfolder "$STAGING_DIR" \
  -ov -format UDZO \
  "$DMG_PATH" >/dev/null

echo "[INFO] Verifying mounted read-only DMG..."
hdiutil attach -nobrowse -readonly -mountpoint "$MOUNT_DIR" "$DMG_PATH" >/dev/null
MOUNTED=1

DMG_APP="$MOUNT_DIR/InfiBooth.app"
if [[ ! -x "$DMG_APP/Contents/MacOS/InfiBooth" || ! -L "$MOUNT_DIR/Applications" || ! -f "$MOUNT_DIR/Read Me.txt" ]]; then
  echo "[ERROR] Mounted DMG is missing required contents." >&2
  exit 1
fi
codesign --verify --deep --strict "$DMG_APP"

if [[ -x "$DMG_APP/Contents/Resources/gphoto2/bin/gphoto2" ]]; then
  DMG_GPHOTO="$DMG_APP/Contents/Resources/gphoto2"
  env -i PATH=/usr/bin:/bin \
    CAMLIBS="$DMG_GPHOTO/camlibs" \
    IOLIBS="$DMG_GPHOTO/iolibs" \
    "$DMG_GPHOTO/bin/gphoto2" --quiet --auto-detect >/dev/null
  echo "[INFO] Verified bundled gphoto2 directly from read-only mounted DMG."
fi

hdiutil detach "$MOUNT_DIR" >/dev/null
MOUNTED=0

(
  cd "$DIST_DIR"
  shasum -a 256 "$(basename "$DMG_PATH")" "$(basename "$ZIP_PATH")" > "$(basename "$SUMS_PATH")"
)

echo "[INFO] Built DMG: $DMG_PATH ($(du -sh "$DMG_PATH" | awk '{print $1}'))"
echo "[INFO] Built ZIP: $ZIP_PATH ($(du -sh "$ZIP_PATH" | awk '{print $1}'))"
echo "[INFO] Checksums: $SUMS_PATH"
