# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the self-contained InfiBooth macOS app (.app, arm64).

Read-only resources are bundled into the app; writable user data (config.ini,
templates/, logs/, DCIM/) is created under ``~/Library/Application Support/
InfiBooth`` at first launch by ``libs.app_paths.seed_user_data()``.

Build with ``bash packaging/build_app.sh`` (uses ``.venv/bin/python``).
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

SPEC_DIR = Path(SPECPATH).resolve()
ROOT = SPEC_DIR.parent

# Read-only resources copied to the bundle root (sys._MEIPASS at runtime).
datas = [
    (str(ROOT / 'assets'), 'assets'),
    (str(ROOT / 'web'), 'web'),
    (str(ROOT / 'translations'), 'translations'),
    (str(ROOT / 'templates'), 'templates'),
    (str(ROOT / 'config.ini'), '.'),
]

binaries = []
hiddenimports = [
    'libs.app_paths', 'libs.layout_editor', 'libs.layout_editor_model', 'libs.layout_editor_check',
    'libs.layout_document', 'libs.layer_renderer', 'libs.font_resolver',
    'libs.editor_geometry', 'libs.editor_recovery',
    'libs.event_editor', 'libs.event_editor_model',
]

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
    datas += collect_data_files('gphoto2', includes=['libgphoto2/locale/**'])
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
    excludes=['pytest', '_pytest', 'tkinter'],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='InfiBooth',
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
    name='InfiBooth',
)

app = BUNDLE(
    coll,
    name='InfiBooth.app',
    icon=None,
    bundle_identifier='local.photobooth.app',
    info_plist={
        'CFBundleName': 'InfiBooth',
        'CFBundleDisplayName': 'InfiBooth',
        'CFBundleShortVersionString': '0.1.0',
        'CFBundleVersion': '0.1.0',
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
