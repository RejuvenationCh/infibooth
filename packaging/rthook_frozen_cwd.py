"""Run at startup inside the frozen app only.

Bundled read-only resources (``assets/``, ``web/``, ``translations/``, default
``templates/`` and ``config.ini``) are extracted to ``sys._MEIPASS``. Kivy and
some legacy relative resource paths (for example ``./assets/fonts/...``) resolve
against the current working directory, so make the bundle root the working
directory. Writable user data is addressed absolutely through ``libs.app_paths``
and is not affected by this change.

This hook must remain write-free: the app bundle is expected to be immutable and
may be mounted read-only. Legacy package-relative lookups get their physical
``libs`` anchor directory at build time from the PyInstaller spec.
"""

import os
import sys


def _use_bundle_as_cwd() -> None:
    if not getattr(sys, 'frozen', False):
        return
    bundle_root = getattr(sys, '_MEIPASS', None)
    if bundle_root and os.path.isdir(bundle_root):
        os.chdir(bundle_root)


_use_bundle_as_cwd()
