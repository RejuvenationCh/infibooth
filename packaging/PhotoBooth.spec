# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the self-contained InfiBooth macOS app (.app, arm64).

Read-only resources are bundled into the app; writable user data (config.ini,
templates/, logs/, DCIM/) is created under ``~/Library/Application Support/
PhotoBooth`` at first launch by ``libs.app_paths.seed_user_data()``. The data
root name is deliberately preserved from before the product rename.

Build with ``bash packaging/build_app.sh`` (uses ``.venv/bin/python``).
"""

import importlib.util
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

sys.path.insert(0, str(Path(SPECPATH).resolve().parent))
from libs.version import APP_NAME, APP_VERSION, BUNDLE_ID, default_build_id  # noqa: E402

SPEC_DIR = Path(SPECPATH).resolve()
ROOT = SPEC_DIR.parent
BUILD_ID = os.environ.get('PHOTOBOOTH_BUILD_ID', '').strip() or default_build_id(ROOT)
ICON = ROOT / 'assets' / 'icons' / 'InfiBooth.icns'
METADATA_JSON = ROOT / 'packaging' / 'build' / 'build-metadata.json'

# Read-only resources copied to the bundle root (sys._MEIPASS at runtime).
# Exclude dev-only generator scripts and unused web/source assets from the bundle.
_EXCLUDED_ASSET_FILES = {
    'hugeicons.css',
    'hugeicons.map',
    'hugeicons-data.js',
    'hugeicons.html',
    'generate.py',
    'generate_dummies.py',
    'InfiBooth-source.png',
    'bg_instructions.jpeg',
}

def _collect_runtime_assets(assets_root):
    entries = []
    for path in sorted(assets_root.rglob('*')):
        if not path.is_file():
            continue
        if path.name in _EXCLUDED_ASSET_FILES or path.name.startswith('.'):
            continue
        rel_parent = path.relative_to(assets_root).parent
        dest = str(Path('assets') / rel_parent) if str(rel_parent) != '.' else 'assets'
        entries.append((str(path), dest))
    return entries

datas = _collect_runtime_assets(ROOT / 'assets') + [
    (str(ROOT / 'web'), 'web'),
    (str(ROOT / 'translations'), 'translations'),
    (str(ROOT / 'templates'), 'templates'),
    (str(ROOT / 'config.ini'), '.'),
]

if METADATA_JSON.is_file():
    datas.append((str(METADATA_JSON), '.'))

# Some legacy modules resolve bundled data relative to their own package
# directory (``<package>/../assets/...``). Pure-Python packages live in the PYZ
# archive, so a physical ``libs`` directory is provided at build time; the
# running app never writes inside the bundle (read-only bundle support).
BUNDLE_LIBS_ANCHOR = ROOT / 'packaging' / 'build' / 'bundle-libs'
BUNDLE_LIBS_ANCHOR.mkdir(parents=True, exist_ok=True)
(BUNDLE_LIBS_ANCHOR / 'bundle-resource-root.txt').write_text(
    'Anchor for legacy package-relative resource lookups; generated at build time.\n'
)
datas.append((str(BUNDLE_LIBS_ANCHOR), 'libs'))

binaries = []
hiddenimports = [
    'libs.app_paths', 'libs.version', 'libs.ui_v2',
    'libs.layout_editor', 'libs.layout_editor_model', 'libs.layout_editor_check',
    'libs.layout_document', 'libs.layer_renderer', 'libs.font_resolver',
    'libs.editor_geometry', 'libs.editor_recovery',
    'libs.event_editor', 'libs.event_editor_model',
    # Single-instance/camera-setup/headless-check modules: some are lazy-imported
    # by the app entry point, so declare them explicitly for PyInstaller.
    'libs.instance_lock', 'libs.camera_setup', 'libs.camera_setup_ui',
    'libs.camera_check_mode', 'libs.recovery_check_mode', 'libs.live_session_check',
    'libs.gdrive_delivery',
]

# Operator-workspace modules (1.3.0). Declared explicitly because the app imports
# them lazily; added only when present so a partial integration tree still builds,
# and a missing module is reported at build time instead of being silently dropped.
OPERATOR_MODULES = [
    'libs.operator_workspace',
    'libs.operator_capture',
    'libs.operator_session',
    'libs.operator_views',
    'libs.operator_preferences',
]
# Also pick up any operator_*.py module that lands during the integration window.
_operator_on_disk = sorted(
    f'libs.{_path.stem}'
    for _path in (ROOT / 'libs').glob('operator_*.py')
    if _path.name != '__init__.py'
)
for _module in sorted(set(OPERATOR_MODULES) | set(_operator_on_disk)):
    try:
        _module_spec = importlib.util.find_spec(_module)
    except (ImportError, ModuleNotFoundError):
        _module_spec = None
    if _module_spec is None:
        print(f'[spec] WARNING: operator module missing at build time: {_module}')
        continue
    hiddenimports.append(_module)

# Optional tethered-camera binding: bundle python-gphoto2, its bundled
# libgphoto2/libusb dylibs and the libgphoto2 camlibs/iolibs drivers. PyInstaller's
# dependency analysis rewrites the extension-module rpaths and ships the linked
# .dylibs automatically; the driver .so files and translations are plain package
# data and are collected explicitly here. The app still runs webcam-only when
# this dependency is not installed.
try:
    import gphoto2  # noqa: F401
except Exception:  # pragma: no cover - optional dependency
    pass
else:
    gphoto2_dir = Path(gphoto2.__file__).resolve().parent
    for data_subdir in ('libgphoto2/camlibs', 'libgphoto2/iolibs', 'libgphoto2/vusb'):
        driver_dir = gphoto2_dir / data_subdir
        if driver_dir.is_dir():
            binaries += [
                (str(driver), f'gphoto2/{data_subdir}')
                for driver in sorted(driver_dir.glob('*.so'))
            ]

a = Analysis(
    [str(ROOT / 'photoboothapp.py')],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(SPEC_DIR / 'rthook_frozen_cwd.py')],
    excludes=[
        'pytest', '_pytest', 'tkinter', 'docutils', 'pygments',
        'setuptools', 'pkg_resources', 'unittest', 'pydoc', 'doctest', 'lib2to3',
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch='arm64',
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=APP_NAME,
)

app = BUNDLE(
    coll,
    name=f'{APP_NAME}.app',
    icon=str(ICON) if ICON.is_file() else None,
    bundle_identifier=BUNDLE_ID,
    info_plist={
        'CFBundleName': APP_NAME,
        'CFBundleDisplayName': APP_NAME,
        'CFBundleShortVersionString': APP_VERSION,
        'CFBundleVersion': APP_VERSION,
        'InfiBoothBuildID': BUILD_ID,
        'CFBundleGetInfoString': f'{APP_NAME} {APP_VERSION} ({BUILD_ID})',
        'LSApplicationCategoryType': 'public.app-category.photography',
        'LSMinimumSystemVersion': '13.0',
        'NSHighResolutionCapable': True,
        'NSCameraUsageDescription': (
            'InfiBooth uses the camera for the live preview and photo capture.'
        ),
        'NSLocalNetworkUsageDescription': (
            'InfiBooth shares photos with phones on the same local network.'
        ),
        'NSRequiresAquaSystemAppearance': False,
    },
)
