"""Single source of InfiBooth product identity and build metadata (stdlib only).

Imported by the PyInstaller spec and the build/DMG/signing scripts so the app
bundle, DMG filename and release notes all derive from one place. The runtime app
imports ``APP_VERSION`` from this module as well.

``DATA_DIR_NAME`` intentionally stays ``PhotoBooth``: the product rename must not
create a new empty library or abandon existing user data.

``photoboothapp`` imports ``APP_VERSION`` from here at runtime, so this module is the
single source for both the app and the packaging scripts.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

APP_NAME = 'InfiBooth'
DATA_DIR_NAME = 'PhotoBooth'
BUNDLE_ID = 'local.photobooth.app'
APP_VERSION = '2.1.1'

BUILD_ID_ENV = 'PHOTOBOOTH_BUILD_ID'
_REPO_ROOT = Path(__file__).resolve().parents[1]


def _git_output(repo_root, args):
    try:
        result = subprocess.run(
            ['git', *args],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return ''
    if result.returncode != 0:
        return ''
    return result.stdout.strip()


def git_commit(repo_root=None):
    """Full HEAD commit, or empty string outside a git checkout."""
    root = Path(repo_root) if repo_root is not None else _REPO_ROOT
    return _git_output(root, ['rev-parse', 'HEAD'])


def git_describe(repo_root=None):
    """`git describe --tags --always --dirty` (or short HEAD) for build identity."""
    root = Path(repo_root) if repo_root is not None else _REPO_ROOT
    return _git_output(root, ['describe', '--tags', '--always', '--dirty'])


def default_build_id(repo_root=None):
    """Build identity: PHOTOBOOTH_BUILD_ID, else git describe/short HEAD, else unknown."""
    override = os.environ.get(BUILD_ID_ENV, '').strip()
    if override:
        return override
    return git_describe(repo_root) or 'unknown'


def metadata(repo_root=None):
    """Structured build metadata recorded next to the release artifacts."""
    root = Path(repo_root) if repo_root is not None else _REPO_ROOT
    describe = git_describe(root)
    commit = git_commit(root)
    return {
        'product': APP_NAME,
        'version': APP_VERSION,
        'build_id': default_build_id(root),
        'git_commit': commit,
        'git_describe': describe,
        'git_dirty': describe.endswith('-dirty'),
        'bundle_id': BUNDLE_ID,
        'data_root_name': DATA_DIR_NAME,
    }
