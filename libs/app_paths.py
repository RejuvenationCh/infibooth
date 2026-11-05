"""Filesystem locations for the PhotoBooth app in development and frozen .app.

Read-only resources (``assets/``, ``web/``, ``translations/``, default
``templates/``, default ``config.ini``) live next to the source checkout in
development and inside the PyInstaller bundle (``sys._MEIPASS`` or
``PhotoBooth.app/Contents/Resources``) when frozen.

Writable user data (``config.ini``, ``templates/``, ``logs/``, ``DCIM/``) lives
in the repository in development and in ``~/Library/Application Support/
PhotoBooth`` when frozen. ``PHOTOBOOTH_DATA_ROOT`` overrides the writable root
for tests and portable installs.

Standard library only: this module is imported early by the app and by the
packaged executable, so it must never pull in Kivy, Flask or native libraries.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_NAME = 'PhotoBooth'
_APPLICATION_SUPPORT = Path('Library') / 'Application Support'

#: Source checkout root (development resource and data root).
REPO_ROOT = Path(__file__).resolve().parents[1]


def is_frozen() -> bool:
    """True when running inside a PyInstaller-built app bundle."""
    return bool(getattr(sys, 'frozen', False))


def resource_root() -> Path:
    """Directory holding the bundled read-only resources."""
    if not is_frozen():
        return REPO_ROOT
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        return Path(meipass)
    # Windowed .app bundle: Contents/MacOS/<exe> -> Contents/Resources.
    executable = Path(getattr(sys, 'executable', '')).resolve()
    resources = executable.parent.parent / 'Resources'
    if resources.is_dir():
        return resources
    return executable.parent


def photo_exports_dir() -> Path:
    """Visible Mac photo library; explicit test/portable roots remain isolated."""
    if is_frozen() and not os.environ.get('PHOTOBOOTH_DATA_ROOT', '').strip():
        return Path.home() / 'Pictures' / 'InfiBooth'
    return data_root() / 'Photos'


def data_root() -> Path:
    """Directory holding writable user data (config, templates, logs, DCIM)."""
    override = os.environ.get('PHOTOBOOTH_DATA_ROOT', '').strip()
    if override:
        return Path(override).expanduser()
    if is_frozen():
        return Path.home() / _APPLICATION_SUPPORT / APP_NAME
    return REPO_ROOT


def config_path() -> Path:
    """Path to the writable ``config.ini``."""
    return data_root() / 'config.ini'


def templates_dir() -> Path:
    """Writable directory with the user's template JSON files."""
    return data_root() / 'templates'


def logs_dir() -> Path:
    """Writable application log directory."""
    return data_root() / 'logs'


def dcim_dir() -> Path:
    """Writable photo/session directory."""
    return data_root() / 'DCIM'


def assets_dir() -> Path:
    """Read-only bundled ``assets/`` directory."""
    return resource_root() / 'assets'


def web_dir() -> Path:
    """Read-only bundled ``web/`` directory (Flask templates/static)."""
    return resource_root() / 'web'


def translations_dir() -> Path:
    """Read-only bundled ``translations/`` directory."""
    return resource_root() / 'translations'


def _ensure_writable(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    if not os.access(directory, os.W_OK):
        raise PermissionError(
            f'InfiBooth data directory is not writable: {directory}'
        )


def seed_user_data() -> Path:
    """Create writable directories and copy default config/templates if missing.

    Never overwrites existing files, so user edits survive upgrades and repeated
    launches. Returns the writable data root. Idempotent.
    """
    root = data_root()
    sources = resource_root()

    for directory in (root, templates_dir(), logs_dir(), dcim_dir()):
        _ensure_writable(directory)

    default_config = sources / 'config.ini'
    target_config = config_path()
    if not target_config.exists() and default_config.is_file():
        target_config.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(default_config, target_config)

    default_templates = sources / 'templates'
    target_templates = templates_dir()
    if default_templates.is_dir():
        for source in sorted(default_templates.glob('*.json')):
            target = target_templates / source.name
            if not target.exists():
                shutil.copy2(source, target)

    return root
