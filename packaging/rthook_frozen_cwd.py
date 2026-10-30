"""Run at startup inside the frozen app only.

Bundled read-only resources (``assets/``, ``web/``, ``translations/``, default
``templates/`` and ``config.ini``) are extracted to ``sys._MEIPASS``. Kivy and
some legacy relative resource paths (for example ``./assets/fonts/...``) resolve
against the current working directory, so make the bundle root the working
directory. Writable user data is addressed absolutely through ``libs.app_paths``
and is not affected by this change.
"""

import os
import sys


def _use_bundle_as_cwd() -> None:
    if not getattr(sys, 'frozen', False):
        return
    bundle_root = getattr(sys, '_MEIPASS', None)
    if not bundle_root or not os.path.isdir(bundle_root):
        return
    os.chdir(bundle_root)
    # Some legacy modules resolve bundled data relative to their own package
    # directory (e.g. ``libs/template_collage.py`` loads
    # ``<package>/../assets/icons/dummy*.png``). Pure-Python packages live in the
    # PYZ archive, so create a physical ``libs`` directory to keep the ``..``
    # traversal working inside the bundle.
    try:
        os.makedirs(os.path.join(bundle_root, 'libs'), exist_ok=True)
    except OSError:
        pass


_use_bundle_as_cwd()
