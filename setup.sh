#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SWIFT_DIR="$ROOT_DIR/macos-swift"
APP_NAME="InfiBooth"
APP_BUNDLE="$SWIFT_DIR/dist/${APP_NAME}.app"

SKIP_TESTS=0
OPEN_APP=1
INSTALL_DIR="/Applications"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-tests)
      SKIP_TESTS=1
      shift
      ;;
    --no-open)
      OPEN_APP=0
      shift
      ;;
    --install-dir)
      if [[ $# -lt 2 ]]; then
        echo "[ERROR] --install-dir requires a directory path" >&2
        exit 1
      fi
      INSTALL_DIR="$2"
      shift 2
      ;;
    -h|--help)
      cat <<'HELP'
InfiBooth 1-command macOS setup

Usage:
  bash setup.sh [--skip-tests] [--no-open] [--install-dir <dir>]

What it does:
  1. Verifies macOS + Swift toolchain
  2. Ensures Homebrew and gphoto2 are installed (non-interactive)
  3. Runs Swift core tests (unless --skip-tests)
  4. Builds InfiBooth.app with gphoto2 bundled inside the app
  5. Installs InfiBooth.app to /Applications (preserving your event data) and opens it
HELP
      exit 0
      ;;
    *)
      echo "[ERROR] Unknown option: $1 (run 'bash setup.sh --help')" >&2
      exit 1
      ;;
  esac
done

export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "[ERROR] InfiBooth v3 requires macOS 14.0+ on Apple Silicon." >&2
  exit 1
fi

if [[ "$(uname -m)" != "arm64" ]]; then
  echo "[WARN] Detected $(uname -m). InfiBooth builds an arm64 Apple Silicon binary." >&2
fi

if ! swift --version >/dev/null 2>&1; then
  echo "[ERROR] Swift toolchain not found. Run 'xcode-select --install' first, then re-run 'bash setup.sh'." >&2
  exit 1
fi

if ! command -v gphoto2 >/dev/null 2>&1; then
  if ! command -v brew >/dev/null 2>&1; then
    if [[ -t 0 ]]; then
      echo "[INFO] Homebrew not found. Installing Homebrew so gphoto2 can be bundled..."
      /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
      if [[ -x /opt/homebrew/bin/brew ]]; then
        eval "$(/opt/homebrew/bin/brew shellenv)"
      elif [[ -x /usr/local/bin/brew ]]; then
        eval "$(/usr/local/bin/brew shellenv)"
      fi
    else
      echo "[ERROR] Homebrew is required to install gphoto2. Install Homebrew from https://brew.sh/ and re-run 'bash setup.sh'." >&2
      exit 1
    fi
  fi
  echo "[INFO] Installing required gphoto2 runtime via Homebrew..."
  HOMEBREW_ASK=0 HOMEBREW_NO_AUTO_UPDATE=1 NONINTERACTIVE=1 brew install gphoto2
fi

if [[ "$SKIP_TESTS" -eq 0 ]]; then
  echo "[INFO] Running Swift unit tests..."
  (cd "$SWIFT_DIR" && swift test -Xswiftc -warnings-as-errors)
fi

echo "[INFO] Building InfiBooth.app with bundled gphoto2..."
bash "$SWIFT_DIR/build_swift_app.sh"

# Fall back to ~/Applications if /Applications is not writable by this user.
if [[ "$INSTALL_DIR" == "/Applications" && ! -w "/Applications" ]]; then
  INSTALL_DIR="$HOME/Applications"
  mkdir -p "$INSTALL_DIR"
fi
INSTALL_TARGET="${INSTALL_DIR}/${APP_NAME}.app"

# Close any running InfiBooth instance gracefully before replacing the app bundle.
if pgrep -x "$APP_NAME" >/dev/null 2>&1; then
  echo "[INFO] Requesting running ${APP_NAME} instance to quit..."
  osascript -e "tell application \"${APP_NAME}\" to quit" >/dev/null 2>&1 || true
  for _ in 1 2 3 4 5 6 7 8; do
    if ! pgrep -x "$APP_NAME" >/dev/null 2>&1; then break; fi
    sleep 0.5
  done
  if pgrep -x "$APP_NAME" >/dev/null 2>&1; then
    echo "[ERROR] ${APP_NAME} is still running (it may be saving a session or waiting on review). Close it manually and re-run setup.sh." >&2
    exit 1
  fi
fi

# H4: Stage and verify the replacement bundle before removing the existing install.
STAGE_TARGET="${INSTALL_DIR}/.${APP_NAME}.app.staging"
BACKUP_TARGET="${INSTALL_DIR}/.${APP_NAME}.app.previous"
rm -rf "$STAGE_TARGET" "$BACKUP_TARGET"
cp -R "$APP_BUNDLE" "$STAGE_TARGET"
codesign --verify --deep --strict "$STAGE_TARGET"

INSTALLED_GPHOTO="$STAGE_TARGET/Contents/Resources/gphoto2"
CAMLIBS="$INSTALLED_GPHOTO/camlibs" IOLIBS="$INSTALLED_GPHOTO/iolibs" \
  "$INSTALLED_GPHOTO/bin/gphoto2" --quiet --auto-detect >/dev/null

echo "[INFO] Installing to $INSTALL_TARGET (existing data in ~/Library/Application Support/PhotoBooth is preserved)..."
if [[ -d "$INSTALL_TARGET" ]]; then
  mv "$INSTALL_TARGET" "$BACKUP_TARGET"
fi
if mv "$STAGE_TARGET" "$INSTALL_TARGET"; then
  rm -rf "$BACKUP_TARGET"
else
  if [[ -d "$BACKUP_TARGET" ]]; then
    mv "$BACKUP_TARGET" "$INSTALL_TARGET" || true
  fi
  rm -rf "$STAGE_TARGET"
  echo "[ERROR] Failed to move staged bundle into $INSTALL_TARGET" >&2
  exit 1
fi

echo "[INFO] Ready! Installed: $INSTALL_TARGET"
if [[ "$OPEN_APP" -eq 1 ]]; then
  echo "[INFO] Launching ${APP_NAME}..."
  open "$INSTALL_TARGET"
fi
