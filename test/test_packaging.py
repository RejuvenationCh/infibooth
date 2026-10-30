"""Static and (when present) artifact checks for the packaged macOS .app.

The build itself is a manual, slow step (`bash packaging/build_app.sh`); these
tests keep the spec/script honest without building, and inspect the artifact when
one exists locally. Tests that need the built app skip when it is absent.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGING = REPO_ROOT / 'packaging'
SPEC = PACKAGING / 'PhotoBooth.spec'
BUILD_SCRIPT = PACKAGING / 'build_app.sh'
RUNTIME_HOOK = PACKAGING / 'rthook_frozen_cwd.py'
REQUIREMENTS = REPO_ROOT / 'requirements-packaging.txt'
DOCS = REPO_ROOT / 'docs' / 'PACKAGING.md'
APP = REPO_ROOT / 'dist' / 'InfiBooth.app'
APP_BINARY = APP / 'Contents' / 'MacOS' / 'InfiBooth'
FRAMEWORKS = APP / 'Contents' / 'Frameworks'

needs_built_app = pytest.mark.skipif(
    not APP_BINARY.is_file(),
    reason='dist/InfiBooth.app not built (run bash packaging/build_app.sh)',
)


def test_packaging_files_exist():
    for path in (SPEC, BUILD_SCRIPT, RUNTIME_HOOK, REQUIREMENTS, DOCS):
        assert path.is_file(), f'missing packaging file: {path}'


def test_build_script_is_valid_bash_and_executable():
    assert os.access(BUILD_SCRIPT, os.X_OK), 'packaging/build_app.sh must be executable'
    result = subprocess.run(
        ['bash', '-n', str(BUILD_SCRIPT)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr


def test_requirements_packaging_pins_verified_versions():
    text = REQUIREMENTS.read_text()
    assert 'pyinstaller==6.22.3' in text
    assert 'pyinstaller-hooks-contrib==2026.9' in text


def test_spec_bundles_required_read_only_resources():
    text = SPEC.read_text()
    for resource in ("'assets'", "'web'", "'translations'", "'templates'", "'config.ini'"):
        assert resource in text, f'spec must bundle {resource}'
    # Writable user data must not be baked into the bundle.
    for writable in ("'DCIM'", "'logs'"):
        assert f'ROOT / {writable}' not in text, f'spec must not bundle {writable}'


def test_spec_is_a_windowed_arm64_macos_bundle():
    text = SPEC.read_text()
    assert 'console=False' in text
    assert "target_arch='arm64'" in text
    assert "name='InfiBooth.app'" in text
    assert 'BUNDLE(' in text
    assert 'NSCameraUsageDescription' in text
    assert 'NSLocalNetworkUsageDescription' in text


def test_spec_bundles_gphoto2_native_libraries_when_available():
    text = SPEC.read_text()
    assert "import gphoto2" in text
    assert "includes=['libgphoto2/locale/**']" in text
    for driver_dir in ('libgphoto2/camlibs', 'libgphoto2/iolibs', 'libgphoto2/vusb'):
        assert driver_dir in text, f'spec must bundle the {driver_dir} drivers'


def test_spec_changes_working_directory_for_kivy_relative_resources():
    assert RUNTIME_HOOK.is_file()
    hook = RUNTIME_HOOK.read_text()
    assert 'os.chdir' in hook and '_MEIPASS' in hook
    assert "rthook_frozen_cwd.py" in SPEC.read_text()
    # Legacy package-relative data paths (libs/../assets) need a physical dir.
    assert "os.path.join(bundle_root, 'libs')" in hook


def test_gitignore_ignores_build_outputs():
    entries = {line.strip() for line in (REPO_ROOT / '.gitignore').read_text().splitlines()}
    assert 'dist/' in entries
    assert 'packaging/build/' in entries


@needs_built_app
def test_built_app_is_an_arm64_macos_bundle():
    result = subprocess.run(
        ['file', str(APP_BINARY)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert 'Mach-O 64-bit executable arm64' in result.stdout
    plist = APP / 'Contents' / 'Info.plist'
    assert plist.is_file()
    import plistlib

    info = plistlib.loads(plist.read_bytes())
    assert info['CFBundleIdentifier'] == 'local.photobooth.app'
    assert info['CFBundleExecutable'] == 'InfiBooth'
    assert info.get('CFBundleName') == 'InfiBooth'
    assert info.get('CFBundleDisplayName') == 'InfiBooth'
    # Stable app identity must be preserved across the display-name rename.
    assert info.get('CFBundleIdentifier') == 'local.photobooth.app'
    assert info.get('NSCameraUsageDescription')


@needs_built_app
def test_built_app_contains_read_only_resources():
    for relative in ('assets', 'web', 'translations', 'templates'):
        assert (FRAMEWORKS / relative).is_dir(), f'bundle missing {relative}'
    assert (FRAMEWORKS / 'config.ini').is_file(), 'bundle missing config.ini'
    assert (FRAMEWORKS / 'web' / 'editor' / 'template_editor.html').is_file()
    assert (FRAMEWORKS / 'translations' / 'en.json').is_file()
    assert (FRAMEWORKS / 'translations' / 'fr.json').is_file()


@needs_built_app
def test_built_app_does_not_bake_in_writable_user_dirs():
    assert not (FRAMEWORKS / 'DCIM').exists()
    assert not (FRAMEWORKS / 'logs').exists()


@needs_built_app
def test_built_app_includes_gphoto2_native_libraries():
    package = FRAMEWORKS / 'gphoto2'
    assert package.is_dir(), 'optional gphoto2 binding should be bundled'
    dylibs = list(package.rglob('*.dylib'))
    assert any('libgphoto2' in path.name for path in dylibs), dylibs[:10]
    assert any(path.name.startswith('libusb') for path in dylibs), dylibs[:10]
    camlibs = list((package / 'libgphoto2' / 'camlibs').glob('*.so'))
    assert camlibs, 'bundled libgphoto2 camlibs missing'
    assert list((package / 'libgphoto2' / 'iolibs').glob('*.so')), 'bundled libgphoto2 iolibs missing'


@needs_built_app
def test_built_mach_o_binaries_have_no_source_checkout_dependency():
    """No Mach-O load command may point at the source checkout."""
    binaries = [APP_BINARY]
    binaries += list(FRAMEWORKS.rglob('*.dylib'))[:200]
    binaries += list(FRAMEWORKS.rglob('*.so'))[:200]
    offender = None
    for binary in binaries:
        result = subprocess.run(
            ['otool', '-L', str(binary)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        # Line 0 is otool's header (the binary path itself, which lives inside
        # the checkout while it is being tested); inspect load commands only.
        load_commands = result.stdout.splitlines()[1:]
        if any(str(REPO_ROOT) in line for line in load_commands):
            offender = (binary, result.stdout)
            break
    assert offender is None, f'{offender[0]} links to the source checkout'
