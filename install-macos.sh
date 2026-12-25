#!/bin/bash
#
# InfiBooth - macOS installer.
#
# Creates or updates the project-local .venv with the verified Homebrew
# Python 3.12, installs the base (webcam-compatible) Python dependencies and,
# only when explicitly requested, the optional tethered-camera or CUPS-printing
# dependencies.
#
# This installer never modifies config.ini or the stored photos, never asks for
# administrator rights and never changes system or privacy settings.
#
# Usage: bash install-macos.sh [--with-camera] [--with-print] [--gphoto2-cli]

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

REQUIRED_PYTHON='3.12'
WITH_CAMERA=false
WITH_PRINT=false
WITH_GPHOTO2_CLI=false

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

print_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

print_success() {
    echo -e "${GREEN}[OK]${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

print_error() {
    echo -e "${RED}[ERROR]${NC} $1" >&2
}

command_exists() {
    command -v "$1" >/dev/null 2>&1
}

usage() {
    cat <<'EOF'
InfiBooth - macOS installer

Usage: bash install-macos.sh [options]

Options:
  --with-camera     Also install the optional tethered-camera support
                    (python-gphoto2 / bundled libgphoto2). Webcam-only
                    installation does not need it.
  --with-print      Also install the optional CUPS printing support (pycups).
                    Printing stays disabled in config.ini until configured.
  --gphoto2-cli     Also install the optional gphoto2 command-line tool with
                    Homebrew. Only useful for manual camera diagnostics.
  -h, --help        Show this help and exit.

Environment:
  PHOTOBOOTH_PYTHON  Explicit path to the Python 3.12 interpreter to use
                     instead of searching PATH and the standard Homebrew
                     prefixes.

The installer never runs as root, never edits config.ini or DCIM, and keeps
existing files on reinstall.
EOF
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --with-camera|--camera)
            WITH_CAMERA=true
            ;;
        --with-print|--print)
            WITH_PRINT=true
            ;;
        --gphoto2-cli|--with-gphoto2-cli)
            WITH_GPHOTO2_CLI=true
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            print_error "Unknown option: $1"
            usage >&2
            exit 2
            ;;
    esac
    shift
done

VENV_DIR="$SCRIPT_DIR/.venv"
VENV_PYTHON="$VENV_DIR/bin/python"
PYTHON_BIN=''

find_python() {
    local candidate
    local prefix

    if [ -n "${PHOTOBOOTH_PYTHON:-}" ]; then
        printf '%s\n' "$PHOTOBOOTH_PYTHON"
        return 0
    fi

    candidate="$(command -v python3.12 2>/dev/null || true)"
    if [ -n "$candidate" ]; then
        printf '%s\n' "$candidate"
        return 0
    fi

    for candidate in '/opt/homebrew/bin/python3.12' '/usr/local/bin/python3.12'; do
        if [ -x "$candidate" ]; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done

    if command_exists brew; then
        prefix="$(brew --prefix 2>/dev/null || true)"
        if [ -n "$prefix" ] && [ -x "$prefix/bin/python3.12" ]; then
            printf '%s\n' "$prefix/bin/python3.12"
            return 0
        fi
    fi

    return 1
}

# Verify version and CPU architecture (a Rosetta/x86_64 interpreter would pull
# x86_64 native extension wheels into an arm64 booth).
check_python() {
    local python="$1"
    local version=''
    local arch=''
    local host_arch=''

    if [ ! -x "$python" ]; then
        print_error "Python $REQUIRED_PYTHON was not found at: $python"
        print_info "Install it with: brew install python@3.12"
        print_info "Or point PHOTOBOOTH_PYTHON at a Python $REQUIRED_PYTHON interpreter."
        return 1
    fi

    version="$("$python" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || true)"
    if [ "$version" != "$REQUIRED_PYTHON" ]; then
        print_error "Found Python ${version:-unknown} at $python, but InfiBooth requires Python $REQUIRED_PYTHON."
        print_info "Install it with: brew install python@3.12"
        print_info "Or point PHOTOBOOTH_PYTHON at a Python $REQUIRED_PYTHON interpreter."
        return 1
    fi

    arch="$("$python" -c 'import platform; print(platform.machine())' 2>/dev/null || true)"
    host_arch="$(uname -m)"
    if [ -n "$arch" ] && [ "$arch" != "$host_arch" ]; then
        print_error "Python at $python is built for $arch, but this Mac is $host_arch (Rosetta/universal mismatch)."
        print_info "Install the native arm64 Homebrew Python: brew install python@3.12"
        return 1
    fi

    print_info "Using Python $version ($arch): $python"
    return 0
}

ensure_venv() {
    if [ -e "$VENV_DIR" ] && [ ! -x "$VENV_PYTHON" ]; then
        print_error "Found $VENV_DIR, but there is no working interpreter at $VENV_PYTHON."
        print_info "Move it aside (for example: mv .venv .venv.bak), then run this installer again."
        return 1
    fi

    if [ -x "$VENV_PYTHON" ]; then
        print_info "Reusing existing virtual environment: $VENV_DIR"
        if ! check_python "$VENV_PYTHON"; then
            print_error "The existing virtual environment in $VENV_DIR cannot be reused."
            print_info "Move it aside (for example: mv .venv .venv.bak), then run this installer again."
            return 1
        fi
        return 0
    fi

    if ! PYTHON_BIN="$(find_python)"; then
        print_error "Python $REQUIRED_PYTHON was not found on this Mac."
        print_info "Install it with: brew install python@3.12"
        print_info "Then run this installer again."
        return 1
    fi

    if ! check_python "$PYTHON_BIN"; then
        return 1
    fi

    print_info "Creating virtual environment: $VENV_DIR"
    if ! "$PYTHON_BIN" -m venv "$VENV_DIR"; then
        print_error "Could not create the virtual environment in $VENV_DIR."
        print_info "Check the Python installation above, then run this installer again."
        return 1
    fi

    if [ ! -x "$VENV_PYTHON" ]; then
        print_error "Virtual environment creation did not produce $VENV_PYTHON."
        return 1
    fi

    return 0
}

pip_install() {
    local requirements_file="$1"
    local label="$2"

    if [ ! -f "$requirements_file" ]; then
        print_error "Missing requirements file: $requirements_file"
        return 1
    fi

    print_info "Installing $label from $(basename "$requirements_file")..."
    if ! "$VENV_PYTHON" -m pip install -r "$requirements_file"; then
        print_error "pip failed while installing $label ($(basename "$requirements_file"))."
        print_info "Fix the error above and run this installer again; config.ini and photos were not modified."
        return 1
    fi
    print_success "$label installed"
    return 0
}

main() {
    local platform
    local gphoto2_path

    platform="$(uname -s 2>/dev/null || true)"
    if [ "$platform" != 'Darwin' ]; then
        print_error "This installer is for macOS only."
        print_info "On Linux or Raspberry Pi run: bash install.sh"
        return 1
    fi

    if [ "${EUID:-0}" -eq 0 ]; then
        print_error "Please run this installer as your normal user account, not as root."
        print_info "It installs only inside the project directory and needs no administrator rights."
        return 1
    fi

    echo ''
    echo '========================================================='
    echo '        InfiBooth - macOS installer'
    echo '========================================================='
    echo ''
    print_info "Project directory: $SCRIPT_DIR"
    print_info "Requested options: camera=$WITH_CAMERA print=$WITH_PRINT gphoto2_cli=$WITH_GPHOTO2_CLI"
    echo ''

    if ! ensure_venv; then
        return 1
    fi

    pip_install "$SCRIPT_DIR/requirements.txt" 'base Python dependencies' || return 1

    print_info "Verifying base Python imports (no camera is opened)..."
    if ! "$VENV_PYTHON" -c 'import numpy, cv2, kivy, flask, qrcode, psutil'; then
        print_error "The base Python packages were installed but cannot be imported."
        print_info "Run this installer again or inspect the pip output above."
        return 1
    fi
    print_success "Base install verified (webcam/OpenCV capture works without a tethered camera)"

    if [ "$WITH_CAMERA" = true ]; then
        echo ''
        pip_install "$SCRIPT_DIR/requirements-camera.txt" 'optional tethered-camera support (gphoto2)' || return 1
        print_info "Verifying the gphoto2 Python binding..."
        if ! "$VENV_PYTHON" -c 'import gphoto2; print("gphoto2", gphoto2.__version__)'; then
            print_error "gphoto2 was installed but cannot be imported."
            return 1
        fi
        print_info "Use a data-capable USB cable, enable the camera's USB tether mode and close competing apps."
        print_info "Camera setup and troubleshooting: docs/CAMERA.md"
        print_info "Optional CLI diagnostics: bash install-macos.sh --gphoto2-cli"
    fi

    if [ "$WITH_GPHOTO2_CLI" = true ]; then
        echo ''
        if ! command_exists brew; then
            print_error "Homebrew is required for the optional gphoto2 command-line tool."
            print_info "Install Homebrew from https://brew.sh, then run: bash install-macos.sh --gphoto2-cli"
            return 1
        fi
        gphoto2_path="$(command -v gphoto2 2>/dev/null || true)"
        if [ -n "$gphoto2_path" ]; then
            print_info "gphoto2 command-line tool already installed: $gphoto2_path"
        else
            print_info "Installing the optional gphoto2 command-line tool with Homebrew..."
            if ! brew install gphoto2; then
                print_error "Homebrew could not install the gphoto2 command-line tool."
                print_info "The Python tethering install is unaffected; see docs/MACOS.md."
                return 1
            fi
        fi
        print_success "Optional gphoto2 command-line tool available"
    fi

    if [ "$WITH_PRINT" = true ]; then
        echo ''
        pip_install "$SCRIPT_DIR/requirements-print.txt" 'optional CUPS printing support (pycups)' || return 1
        print_info "Verifying the CUPS Python binding..."
        if ! "$VENV_PYTHON" -c 'import cups'; then
            print_error "pycups was installed but cannot be imported."
            print_info "Printing stays disabled; install the Xcode command-line tools and retry, or omit --with-print."
            return 1
        fi
        print_success "Optional printing support installed (still disabled until a printer is configured)"
    fi

    # The launcher is committed executable; keep it that way if the checkout lost the bit.
    chmod +x "$SCRIPT_DIR/run-photobooth.command" 2>/dev/null || true

    echo ''
    print_success "InfiBooth is installed for macOS."
    echo ''
    print_info "Launch: double-click run-photobooth.command in Finder, or run: bash run-photobooth.command"
    print_info "Check the installation without opening a camera: bash run-photobooth.command --self-test"
    print_info "For a webcam or capture card, select BACKEND = opencv and set OPENCV_INDEX in config.ini [Camera]."
    print_info "For tethered stills, run bash install.sh --with-camera and select auto or gphoto2."
    print_info "Printing stays disabled by default; configure a printer in config.ini before enabling it."
    print_info "Sharing: phones on the same network use the URL shown on screen (config.ini [Sharing])."
    print_info "Documentation: INSTALLATION.md and docs/CAMERA-COMPATIBILITY.md."
    print_info "config.ini and existing photos were left unchanged."
    echo ''
    return 0
}

main
