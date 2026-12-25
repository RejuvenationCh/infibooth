#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_NAME="InfiBooth"
APP_BUNDLE="$SCRIPT_DIR/dist/${APP_NAME}.app"
ICON_SRC="$ROOT_DIR/assets/icons/InfiBooth.icns"

echo "[INFO] Building native Swift release binary..."
cd "$SCRIPT_DIR"
swift build -c release --arch arm64

BIN_PATH="$(swift build -c release --arch arm64 --show-bin-path)/${APP_NAME}"
if [[ ! -x "$BIN_PATH" ]]; then
  echo "[ERROR] Built binary not found at $BIN_PATH"
  exit 1
fi

rm -rf "$APP_BUNDLE"
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"
cp "$BIN_PATH" "$APP_BUNDLE/Contents/MacOS/${APP_NAME}"
if [[ -f "$ICON_SRC" ]]; then
  cp "$ICON_SRC" "$APP_BUNDLE/Contents/Resources/InfiBooth.icns"
fi

cat > "$APP_BUNDLE/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>InfiBooth</string>
  <key>CFBundleDisplayName</key><string>InfiBooth</string>
  <key>CFBundleExecutable</key><string>InfiBooth</string>
  <key>CFBundleIdentifier</key><string>local.photobooth.app</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>3.0.0</string>
  <key>CFBundleVersion</key><string>3.0.0</string>
  <key>CFBundleIconFile</key><string>InfiBooth.icns</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSCameraUsageDescription</key><string>InfiBooth uses the camera for live preview and photo capture.</string>
</dict>
</plist>
PLIST

codesign --force --deep --sign - "$APP_BUNDLE"
echo "[INFO] Built native Swift app: $APP_BUNDLE ($(du -sh "$APP_BUNDLE" | awk '{print $1}'))"
