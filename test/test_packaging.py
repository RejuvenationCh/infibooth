"""Static and (when built) release-artifact checks for the macOS distribution.

The build/DMG steps are manual and slow; these tests keep the spec and scripts
honest without building, and inspect real release artifacts once the Lead signals
GO and `dist/build-metadata.json` exists. Artifact tests skip until then, so a
stale local `dist/` cannot make the suite lie.
"""

import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from libs import version  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGING = REPO_ROOT / 'packaging'
SPEC = PACKAGING / 'PhotoBooth.spec'
BUILD_SCRIPT = PACKAGING / 'build_app.sh'
DMG_SCRIPT = PACKAGING / 'build_dmg.sh'
SIGN_SCRIPT = PACKAGING / 'sign_app.sh'
ICON_SCRIPT = PACKAGING / 'make_icon.py'
RUNTIME_HOOK = PACKAGING / 'rthook_frozen_cwd.py'
VERSION_MODULE = REPO_ROOT / 'libs' / 'version.py'
REQUIREMENTS = REPO_ROOT / 'requirements-packaging.txt'
RELEASE_NOTES = REPO_ROOT / 'docs' / 'RELEASE_NOTES.md'
SOURCE_ICON = REPO_ROOT / 'assets' / 'icons' / 'InfiBooth-source.png'
ICNS_ICON = REPO_ROOT / 'assets' / 'icons' / 'InfiBooth.icns'

DIST = REPO_ROOT / 'dist'
RELEASE_MARKER = DIST / 'build-metadata.json'
APP = DIST / f'{version.APP_NAME}.app'
APP_BINARY = APP / 'Contents' / 'MacOS' / version.APP_NAME
FRAMEWORKS = APP / 'Contents' / 'Frameworks'
DMG = DIST / f'{version.APP_NAME}-{version.APP_VERSION}-arm64.dmg'
ZIP = DIST / f'{version.APP_NAME}-{version.APP_VERSION}-arm64.zip'
SUMS = DIST / f'{version.APP_NAME}-{version.APP_VERSION}-arm64-SHA256SUMS.txt'
SIGNING_STATUS = DIST / f'{version.APP_NAME}-{version.APP_VERSION}-arm64-signing.txt'

def _release_artifact_matches_version():
    """Artifact tests only run for a build of the current libs.version release."""
    if not RELEASE_MARKER.is_file():
        return False
    try:
        metadata = json.loads(RELEASE_MARKER.read_text())
    except (OSError, ValueError):
        return False
    return metadata.get('version') == version.APP_VERSION


needs_release_artifact = pytest.mark.skipif(
    not _release_artifact_matches_version(),
    reason='release artifact for the current version not built yet '
           '(Lead GO + bash packaging/build_app.sh)',
)


def _bash_syntax(path):
    assert os.access(path, os.X_OK), f'{path.name} must be executable'
    result = subprocess.run(['bash', '-n', str(path)], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, f'{path.name}: {result.stderr}'


def test_packaging_files_exist():
    for path in (
        SPEC, BUILD_SCRIPT, DMG_SCRIPT, SIGN_SCRIPT, ICON_SCRIPT,
        RUNTIME_HOOK, VERSION_MODULE, REQUIREMENTS, RELEASE_NOTES,
        SOURCE_ICON, ICNS_ICON,
    ):
        assert path.is_file(), f'missing packaging file: {path}'


def test_shell_scripts_are_valid_bash_and_executable():
    _bash_syntax(BUILD_SCRIPT)
    _bash_syntax(DMG_SCRIPT)
    _bash_syntax(SIGN_SCRIPT)


def test_python_packaging_helpers_compile():
    for path in (RUNTIME_HOOK, ICON_SCRIPT, VERSION_MODULE):
        compile(path.read_text(), str(path), 'exec')


def test_requirements_packaging_pins_verified_versions():
    text = REQUIREMENTS.read_text()
    assert 'pyinstaller==6.22.3' in text
    assert 'pyinstaller-hooks-contrib==2026.9' in text


def test_version_is_single_sourced_semver_and_build_id_env_wins(monkeypatch):
    assert re.fullmatch(r'\d+\.\d+\.\d+', version.APP_VERSION), version.APP_VERSION
    # 1.3.0 is the operator-workspace release; the runtime imports this same value.
    assert version.APP_VERSION == '1.3.4', version.APP_VERSION
    error = ''
    monkeypatch.setenv(version.BUILD_ID_ENV, 'test-build-123')
    try:
        assert version.default_build_id() == 'test-build-123'
    finally:
        monkeypatch.delenv(version.BUILD_ID_ENV, raising=False)
    assert version.APP_NAME == 'InfiBooth'
    assert version.BUNDLE_ID == 'local.photobooth.app'
    # Product rename must not move the user data root.
    assert version.DATA_DIR_NAME == 'PhotoBooth'
    assert error == ''


def test_spec_uses_version_module_and_build_id_not_hardcoded_versions():
    text = SPEC.read_text()
    assert 'from libs.version import' in text
    assert 'APP_VERSION' in text and 'BUILD_ID' in text
    assert '0.1.0' not in text
    assert 'CFBundleShortVersionString' in text
    assert 'CFBundleVersion' in text
    assert 'InfiBoothBuildID' in text
    assert 'CFBundleIdentifier' not in text or version.BUNDLE_ID in text or 'BUNDLE_ID' in text


def test_spec_bundles_required_read_only_resources_only():
    text = SPEC.read_text()
    for resource in ("ROOT / 'assets'", "ROOT / 'web'", "ROOT / 'translations'",
                     "ROOT / 'templates'", "ROOT / 'config.ini'"):
        assert resource in text, f'spec must bundle {resource}'
    # Writable user data / checkout-only trees must never be datas sources.
    for forbidden in ("ROOT / 'DCIM'", "ROOT / 'logs'", "ROOT / '.venv'",
                      "ROOT / 'docs'", "ROOT / 'test'", "ROOT / 'dist'",
                      "ROOT / 'prototype'", "ROOT / 'screenshots'",
                      "ROOT / 'references'", "ROOT / 'fixtures'",
                      "ROOT / 'tmp'", "ROOT / 'artifacts'"):
        assert forbidden not in text, f'spec must not bundle {forbidden}'
    # The disposable handoff prototype and private user paths must never leak in.
    for forbidden in ('infibooth-deepseek-handoff', '/Users/', 'UX-DESIGN'):
        assert forbidden not in text, f'spec must not reference {forbidden}'


def test_spec_is_a_windowed_arm64_bundle_with_new_modules():
    text = SPEC.read_text()
    assert 'console=False' in text
    assert "target_arch='arm64'" in text
    assert 'BUNDLE(' in text
    assert 'NSCameraUsageDescription' in text
    assert 'NSLocalNetworkUsageDescription' in text
    for module in ('libs.instance_lock', 'libs.camera_setup', 'libs.camera_setup_ui',
                   'libs.camera_check_mode', 'libs.recovery_check_mode',
                   'libs.live_session_check'):
        assert module in text, f'spec hiddenimports missing {module}'


def test_packaging_targets_operator_workspace_130():
    assert version.APP_VERSION == '1.3.4'
    spec = SPEC.read_text()
    operator_modules = (
        'libs.operator_workspace',
        'libs.operator_capture_screen',
        'libs.operator_capture',
        'libs.operator_session',
        'libs.operator_views',
        'libs.operator_preferences',
    )
    for module in operator_modules:
        assert module in spec, f'spec operator hiddenimports missing {module}'
    # Modules are added only when present at build time, with an explicit warning.
    assert 'OPERATOR_MODULES' in spec
    assert 'importlib.util.find_spec' in spec
    assert 'operator module missing at build time' in spec
    # Any future operator_*.py module is picked up automatically at build time.
    assert "glob('operator_*.py')" in spec
    # Version/checksum/DMG names are derived from libs.version, never hardcoded.
    build = BUILD_SCRIPT.read_text()
    dmg = DMG_SCRIPT.read_text()
    assert 'from libs.version import APP_VERSION' in build
    assert 'from libs.version import APP_VERSION' in dmg
    assert 'InfiBooth-1.3.0' not in build and 'InfiBooth-1.3.0' not in dmg
    for doc in (RELEASE_NOTES.read_text(), (REPO_ROOT / 'docs' / 'PACKAGING.md').read_text()):
        assert '1.3.0' in doc, 'release/packaging docs must describe 1.3.0'
        lowered = doc.lower()
        assert 'operator workspace' in lowered or 'operator-workspace' in lowered, (
            'docs must describe the operator workspace')


def test_spec_bundles_gphoto2_native_libraries_when_available():
    text = SPEC.read_text()
    assert "import gphoto2" in text
    assert "includes=['libgphoto2/locale/**']" in text
    for driver_dir in ('libgphoto2/camlibs', 'libgphoto2/iolibs', 'libgphoto2/vusb'):
        assert driver_dir in text, f'spec must bundle the {driver_dir} drivers'


def test_spec_provides_bundle_time_anchor_and_runtime_hook_is_write_free():
    spec = SPEC.read_text()
    hook = RUNTIME_HOOK.read_text()
    assert 'BUNDLE_LIBS_ANCHOR' in spec
    # The frozen app bundle is read-only: the startup hook must not write into it.
    for forbidden in ('makedirs', 'mkdir(', 'open(', 'copy', 'write_text'):
        assert forbidden not in hook, f'rthook must stay write-free (found {forbidden})'
    assert 'os.chdir' in hook


def test_original_icon_assets_exist_and_are_wired():
    assert SOURCE_ICON.stat().st_size > 5000
    assert ICNS_ICON.stat().st_size > 50000
    spec = SPEC.read_text()
    assert "assets' / 'icons' / 'InfiBooth.icns'" in spec
    assert 'icon=' in spec
    if shutil.which('sips'):
        result = subprocess.run(
            ['sips', '-g', 'pixelWidth', '-g', 'pixelHeight', str(SOURCE_ICON)],
            capture_output=True, text=True, timeout=60,
        )
        assert result.returncode == 0, result.stderr
        assert 'pixelWidth: 1024' in result.stdout
        assert 'pixelHeight: 1024' in result.stdout


def test_dmg_script_structure_and_naming():
    text = DMG_SCRIPT.read_text()
    assert 'hdiutil create' in text
    assert 'UDZO' in text
    assert 'InfiBooth-${VERSION}-arm64.dmg' in text or 'InfiBooth-${VERSION}-arm64.dmg' in text
    assert 'ln -s /Applications' in text
    assert 'shasum -a 256' in text
    assert 'SHA256SUMS' in text
    assert 'hdiutil attach -nobrowse -readonly' in text
    assert '--self-test' in text or '--skip-selftest' in text
    # Never bypass Gatekeeper as an installation strategy.
    for forbidden in ('xattr', 'spctl --master-disable', 'sudo '):
        assert forbidden not in text, f'DMG script must not use {forbidden}'


def test_signing_script_is_honest_and_has_no_gatekeeper_bypass():
    text = SIGN_SCRIPT.read_text()
    for expected in ('security find-identity', 'codesign', '--verify',
                     'spctl --assess', 'notarytool submit', 'stapler',
                     'PHOTOBOOTH_NOTARY_PROFILE', 'pending'):
        assert expected in text, f'signing script missing {expected}'
    commands = '\n'.join(
        line for line in text.splitlines() if not line.lstrip().startswith('#')
    )
    for forbidden in ('spctl --master-disable', 'xattr', '--no-quarantine',
                      'codesign --remove-signature', 'sudo '):
        assert forbidden not in commands, f'signing script must not use {forbidden}'


def test_release_notes_cover_install_version_and_signing_status():
    text = RELEASE_NOTES.read_text()
    for expected in ('InfiBooth', 'Applications', 'SHA-256', 'sign', 'notariz',
                     'operator workspace'):
        assert expected.lower() in text.lower(), f'release notes missing {expected}'
    assert version.APP_VERSION in text


def test_gitignore_ignores_build_outputs():
    entries = {line.strip() for line in (REPO_ROOT / '.gitignore').read_text().splitlines()}
    assert 'dist/' in entries
    assert 'packaging/build/' in entries


def test_bundled_config_has_no_private_paths_or_secrets():
    config_text = (REPO_ROOT / 'config.ini').read_text()
    assert '/Users/' not in config_text and '/home/' not in config_text
    # Only env-var *names* may be configured for secrets, never values.
    assert not re.search(r'^(SMTP_PASSWORD|PUBLIC_UPLOAD_TOKEN|.*_SECRET)\s*=\s*\S', config_text, re.M)
    assert not re.search(r'^ADMIN_PASSWORD\s*=\s*(?!admin\s*$)\S', config_text, re.M)


def _repo_dcim_digests(limit=200):
    dcim = REPO_ROOT / 'DCIM'
    if not dcim.is_dir():
        return {}
    digests = {}
    for path in sorted(dcim.rglob('*')):
        if len(digests) >= limit:
            break
        if path.is_file() and not path.name.startswith('.'):
            digests[hashlib.sha256(path.read_bytes()).hexdigest()] = str(path)
    return digests


@needs_release_artifact
def test_release_metadata_is_traceable():
    data = json.loads(RELEASE_MARKER.read_text())
    assert data['product'] == version.APP_NAME
    assert data['version'] == version.APP_VERSION
    assert data['build_id']
    assert re.fullmatch(r'[0-9a-f]{40}', data['git_commit']), data['git_commit']
    assert data['machine'] == 'arm64'
    assert data['pyinstaller_version']
    assert data['build_time_utc']
    for dependency in ('kivy', 'numpy', 'opencv-contrib-python'):
        assert dependency in data['dependency_versions'], dependency


@needs_release_artifact
def test_release_app_metadata_matches_version_module():
    assert APP_BINARY.is_file()
    result = subprocess.run(['file', str(APP_BINARY)], capture_output=True, text=True, timeout=60)
    assert 'Mach-O 64-bit executable arm64' in result.stdout
    info = plistlib.loads((APP / 'Contents' / 'Info.plist').read_bytes())
    assert info['CFBundleIdentifier'] == version.BUNDLE_ID
    assert info['CFBundleExecutable'] == version.APP_NAME
    assert info['CFBundleName'] == version.APP_NAME
    assert info['CFBundleDisplayName'] == version.APP_NAME
    assert info['CFBundleShortVersionString'] == version.APP_VERSION
    assert info['CFBundleVersion'] == version.APP_VERSION
    metadata = json.loads(RELEASE_MARKER.read_text())
    assert info['InfiBoothBuildID'] == metadata['build_id']
    icon_name = info.get('CFBundleIconFile')
    assert icon_name and (APP / 'Contents' / 'Resources' / icon_name).is_file()
    assert (FRAMEWORKS / 'build-metadata.json').is_file()


@needs_release_artifact
def test_release_app_contains_resources_and_no_user_data():
    for relative in ('assets', 'web', 'translations', 'templates'):
        assert (FRAMEWORKS / relative).is_dir(), f'bundle missing {relative}'
    assert (FRAMEWORKS / 'config.ini').is_file()
    assert (FRAMEWORKS / 'web' / 'editor' / 'template_editor.html').is_file()
    assert (FRAMEWORKS / 'translations' / 'en.json').is_file()
    assert not (FRAMEWORKS / 'DCIM').exists()
    assert not (FRAMEWORKS / 'logs').exists()
    forbidden_parts = {'DCIM', 'logs', 'prototype', 'screenshots',
                      'references', 'fixtures', 'infibooth-deepseek-handoff'}
    for path in FRAMEWORKS.rglob('*'):
        rel = path.relative_to(FRAMEWORKS)
        assert not (forbidden_parts & set(rel.parts)), f'user/prototype data in bundle: {rel}'


@needs_release_artifact
def test_release_app_contains_no_real_photo_hashes():
    dcim_digests = _repo_dcim_digests()
    if not dcim_digests:
        pytest.skip('no local DCIM library to compare against')
    bundled = {}
    for path in FRAMEWORKS.rglob('*'):
        if path.is_file() and path.suffix.lower() in {'.jpg', '.jpeg', '.png'}:
            bundled[hashlib.sha256(path.read_bytes()).hexdigest()] = path
    leaked = {digest: (bundled[digest], dcim_digests[digest])
              for digest in bundled.keys() & dcim_digests.keys()}
    assert not leaked, f'real user photo(s) leaked into the bundle: {leaked}'


@needs_release_artifact
def test_release_app_signing_status_is_recorded_honestly():
    assert SIGNING_STATUS.is_file(), 'run bash packaging/sign_app.sh before the release package'
    text = SIGNING_STATUS.read_text()
    mode = re.search(r'^signing_mode: (.*)$', text, re.M).group(1).strip()
    gatekeeper = re.search(r'^gatekeeper_assessment: (.*)$', text, re.M).group(1).strip()
    notarization = re.search(r'^notarization: (.*)$', text, re.M).group(1).strip()
    assert 'codesign_verify: pass' in text
    if mode.startswith('ad-hoc'):
        # Honesty: an ad-hoc build must not be reported as Gatekeeper-accepted.
        assert gatekeeper.startswith('rejected'), gatekeeper
        assert notarization.startswith('pending'), notarization
    assert 'sudo' not in text.lower()


@needs_release_artifact
def test_release_dmg_zip_and_checksums_are_present_and_correct():
    for artifact in (DMG, ZIP, SUMS):
        assert artifact.is_file(), f'missing release artifact: {artifact}'
    lines = [line for line in SUMS.read_text().splitlines() if line.strip()]
    assert len(lines) >= 2
    expected = {'InfiBooth-{}-arm64.dmg'.format(version.APP_VERSION),
                'InfiBooth-{}-arm64.zip'.format(version.APP_VERSION)}
    seen = set()
    for line in lines:
        match = re.fullmatch(r'([0-9a-f]{64})  (\S+)', line)
        assert match, f'bad checksum line: {line}'
        digest, name = match.groups()
        seen.add(name)
        assert hashlib.sha256((DIST / name).read_bytes()).hexdigest() == digest, name
    assert seen == expected
    verify = subprocess.run(['hdiutil', 'verify', str(DMG)], capture_output=True, text=True, timeout=300)
    assert verify.returncode == 0, verify.stdout + verify.stderr


@needs_release_artifact
def test_release_binaries_have_no_source_checkout_dependency():
    binaries = [APP_BINARY]
    binaries += list(FRAMEWORKS.rglob('*.dylib'))[:200]
    binaries += list(FRAMEWORKS.rglob('*.so'))[:200]
    offender = None
    for binary in binaries:
        result = subprocess.run(['otool', '-L', str(binary)], capture_output=True, text=True, timeout=60)
        if any(str(REPO_ROOT) in line for line in result.stdout.splitlines()[1:]):
            offender = binary
            break
    assert offender is None, f'{offender} links to the source checkout'
