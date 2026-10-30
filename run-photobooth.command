#!/bin/bash
#
# Simple PhotoBooth - macOS launcher.
# Double-click this file in Finder (or run "bash run-photobooth.command").
# It only starts the already-installed project virtual environment: it never
# installs or updates anything on launch.

set -u

REPO_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_DIR" || {
    echo "Unable to enter the PhotoBooth directory: $REPO_DIR" >&2
    exit 1
}

if [ ! -x "$REPO_DIR/.venv/bin/python" ]; then
    echo "Simple PhotoBooth is not installed in this checkout." >&2
    echo "Missing: $REPO_DIR/.venv/bin/python" >&2
    echo "Run the installer first: cd \"$REPO_DIR\" && bash install.sh" >&2
    exit 1
fi

if [ ! -f "$REPO_DIR/photoboothapp.py" ]; then
    echo "photoboothapp.py was not found in $REPO_DIR" >&2
    exit 1
fi

exec "$REPO_DIR/.venv/bin/python" "$REPO_DIR/photoboothapp.py"
