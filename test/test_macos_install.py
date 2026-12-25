"""Behavioral tests for the macOS install/launch path.

The installer scripts are exercised with a fake PATH: ``uname``, ``brew``,
``python3.12`` and the project ``.venv/bin/python`` are shims that only record
what the scripts ask them to do.  Nothing here installs packages, touches
Homebrew, writes to the system, or opens hardware.

Run with ``bash`` from a copied scratch repository so the real checkout's
``.venv``/``config.ini``/``DCIM`` are never modified.
"""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

INSTALLER_SCRIPTS = (
    'install.sh',
    'install-macos.sh',
    'run-photobooth.command',
    'bootstrap.sh',
)

# Manual hardware scripts that must never be collected by automated pytest.
HARDWARE_SCRIPTS = (
    'test_camera_cv2.py',
    'test_camera_gphoto2.py',
    'test_camera_pi2.py',
    'test_gphoto2.py',
    'test_ringled.py',
    'test_collage_strip.py',
    'test_countdown_stress.py',
)

UNIX_PATH = '/usr/bin:/bin:/usr/sbin:/sbin'

UNAME_SHIM = """#!/bin/bash
case "${1:-}" in
  -s|--kernel-name) printf '%s\\n' "${FAKE_UNAME:-Darwin}" ;;
  -m|--machine) printf '%s\\n' "${FAKE_HOST_ARCH:-arm64}" ;;
  *) printf '%s\\n' "${FAKE_UNAME:-Darwin}" ;;
esac
"""

BREW_SHIM = """#!/bin/bash
log="${FAKE_CALL_LOG:-/dev/null}"
printf 'brew %s\\n' "$*" >> "$log"
case "${1:-}" in
  --prefix)
    if [ "${2:-}" = "python@3.12" ]; then exit 1; fi
    printf '%s\\n' "${FAKE_BREW_PREFIX:-/opt/homebrew}"
    exit 0 ;;
  install) exit "${FAKE_BREW_INSTALL_EXIT:-0}" ;;
esac
exit 0
"""

RECORDER_SHIM = """#!/bin/bash
log="${FAKE_CALL_LOG:-/dev/null}"
printf 'FORBIDDEN NAME %s\\n' "$*" >> "$log"
exit 1
"""

# Stands in for both the discovered python3.12 and the venv's python.  All the
# answers the installer can ask for are environment-controlled.
PYTHON_SHIM = """#!/bin/bash
log="${FAKE_CALL_LOG:-/dev/null}"
printf 'python %s\\n' "$*" >> "$log"
if [ "${1:-}" = "-m" ] && [ "${2:-}" = "venv" ]; then
    target="${3:-}"
    [ -n "$target" ] || exit 2
    mkdir -p "$target/bin" || exit 1
    self="$(cd -- "$(dirname -- "$0")" && pwd)/$(basename -- "$0")"
    cp "$self" "$target/bin/python" || exit 1
    chmod +x "$target/bin/python" || exit 1
    printf 'version = %s\\n' "${FAKE_PY_VERSION:-3.12}" > "$target/pyvenv.cfg"
    exit 0
fi
if [ "${1:-}" = "-c" ]; then
    code="${2:-}"
    case "$code" in
        *version_info*) printf '%s\\n' "${FAKE_PY_VERSION:-3.12}"; exit 0 ;;
        *platform.machine*) printf '%s\\n' "${FAKE_ARCH:-arm64}"; exit 0 ;;
        *import*gphoto2*) exit "${FAKE_GPHOTO2_IMPORT_EXIT:-0}" ;;
        *import*cups*) exit "${FAKE_CUPS_IMPORT_EXIT:-0}" ;;
        *) exit 0 ;;
    esac
fi
if [ "${1:-}" = "-m" ] && [ "${2:-}" = "pip" ]; then
    printf 'pip-install %s\\n' "$*" >> "$log"
    case "${3:-}" in
        install) exit "${FAKE_PIP_EXIT:-0}" ;;
        *) exit 0 ;;
    esac
fi
if [ "${1:-}" = "-VV" ] || [ "${1:-}" = "-V" ] || [ "${1:-}" = "--version" ]; then
    printf 'Python %s.14\\n' "${FAKE_PY_VERSION:-3.12}"
    exit 0
fi
exit 0
"""

LAUNCHER_PYTHON_SHIM = """#!/bin/bash
log="${FAKE_CALL_LOG:-/dev/null}"
printf 'launcher-cwd %s\\n' "$PWD" >> "$log"
printf 'launcher-target %s\\n' "${1:-}" >> "$log"
printf 'launcher-argv %s\\n' "$*" >> "$log"
if [ "${1:-}" = "-m" ]; then
    printf 'FORBIDDEN launcher-install %s\\n' "$*" >> "$log"
    exit 1
fi
exit 0
"""


def _write(path, text, mode=0o755):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    os.chmod(path, mode)
    return path


class FakeHost:
    """Fake Darwin command environment built on PATH shims."""

    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.bin = tmp_path / 'fakebin'
        self.bin.mkdir(parents=True)
        self.log = tmp_path / 'calls.log'
        self.log.write_text('')
        self.env = {
            'PATH': f'{self.bin}:{UNIX_PATH}',
            'HOME': str(tmp_path / 'home'),
            'LANG': 'C',
            'LC_ALL': 'C',
            'TERM': 'dumb',
            'FAKE_CALL_LOG': str(self.log),
            'FAKE_UNAME': 'Darwin',
            'FAKE_HOST_ARCH': 'arm64',
            'FAKE_PY_VERSION': '3.12',
            'FAKE_ARCH': 'arm64',
        }
        (tmp_path / 'home').mkdir(parents=True)
        _write(self.bin / 'uname', UNAME_SHIM)
        _write(self.bin / 'brew', BREW_SHIM)
        _write(self.bin / 'python3.12', PYTHON_SHIM)
        for name in ('apt-get', 'systemctl', 'sudo'):
            _write(self.bin / name, RECORDER_SHIM.replace('NAME', name))

    # -- shim helpers -----------------------------------------------------
    def remove_shim(self, name):
        (self.bin / name).unlink()

    def add_venv_python(self, venv):
        _write(venv / 'bin' / 'python', LAUNCHER_PYTHON_SHIM)
        (venv / 'pyvenv.cfg').write_text('version = 3.12.14\n')

    def add_fake_venv(self, repo):
        """Create a valid-looking existing project venv (records pip calls)."""
        venv = repo / '.venv'
        _write(venv / 'bin' / 'python', PYTHON_SHIM)
        (venv / 'pyvenv.cfg').write_text('version = 3.12.14\n')
        return venv

    # -- execution --------------------------------------------------------
    def run(self, args, cwd, stdin_text='', env_extra=None, timeout=120):
        env = dict(self.env)
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            args,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            input=stdin_text,
            timeout=timeout,
        )

    def calls(self):
        return [line for line in self.log.read_text().splitlines() if line.strip()]

    def forbidden_calls(self):
        return [line for line in self.calls() if line.startswith('FORBIDDEN')]


def _copy_installer_files(repo, names=('install.sh', 'install-macos.sh', 'bootstrap.sh')):
    repo.mkdir(parents=True, exist_ok=True)
    for name in names:
        source = REPO_ROOT / name
        assert source.is_file(), f'{name} is missing from the repository'
        shutil.copy2(source, repo / name)
    return repo


def make_repo(tmp_path, name='photobooth-repo'):
    """Scratch copy of the installer scripts plus the data files they read."""
    repo = _copy_installer_files(tmp_path / name)
    (repo / 'requirements.txt').write_text('numpy\nkivy\n')
    (repo / 'requirements-camera.txt').write_text('gphoto2==2.6.4\n')
    (repo / 'requirements-print.txt').write_text('pycups\n')
    (repo / 'config.ini').write_text('[Global]\nFULLSCREEN = False\n')
    (repo / 'photoboothapp.py').write_text('print("photobooth")\n')
    photo = repo / 'DCIM' / 'save' / '20260101_120000' / 'photo.jpg'
    photo.parent.mkdir(parents=True)
    photo.write_bytes(b'not-a-real-jpeg')
    return repo


def combined(result):
    return result.stdout + result.stderr


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Safe, hardware-free pytest collection
# ---------------------------------------------------------------------------
def test_safe_collection_ignores_all_hardware_scripts():
    conftest_text = (REPO_ROOT / 'test' / 'conftest.py').read_text()
    for name in HARDWARE_SCRIPTS:
        assert name in conftest_text, f'{name} is not ignored by test/conftest.py'
        path = REPO_ROOT / 'test' / name
        assert path.is_file(), f'{name} should stay in the repo for manual runs'
        compile(path.read_text(), str(path), 'exec')


def test_pytest_ini_restricts_collection_to_test_directory():
    text = (REPO_ROOT / 'pytest.ini').read_text()
    assert 'testpaths' in text
    assert 'test' in text


def test_collect_only_does_not_collect_hardware_scripts():
    result = subprocess.run(
        [sys.executable, '-m', 'pytest', '--collect-only', '-q', '-p', 'no:cacheprovider'],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=180,
    )
    output = combined(result)
    assert result.returncode == 0, output
    for name in HARDWARE_SCRIPTS:
        assert name[:-3] not in output, f'{name} was collected by pytest'


# ---------------------------------------------------------------------------
# Static packaging files
# ---------------------------------------------------------------------------
def test_requirements_are_split_and_pinned_to_verified_versions():
    base = (REPO_ROOT / 'requirements.txt').read_text()
    camera = (REPO_ROOT / 'requirements-camera.txt').read_text()
    printing = (REPO_ROOT / 'requirements-print.txt').read_text()
    dev = (REPO_ROOT / 'requirements-dev.txt').read_text()

    assert 'gphoto2' not in base and 'pycups' not in base
    assert 'gphoto2==2.6.4' in camera
    assert 'pycups' in printing
    assert 'pytest==9.2.0' in dev


def test_gitignore_covers_generated_artifacts_but_keeps_photos():
    text = (REPO_ROOT / '.gitignore').read_text().splitlines()
    entries = {line.strip() for line in text}
    assert '.venv/' in entries
    assert '.team/' in entries
    assert 'logs/' in entries
    assert 'DCIM/' in entries


# ---------------------------------------------------------------------------
# Linux path is preserved
# ---------------------------------------------------------------------------
def test_install_sh_dispatches_to_macos_installer_on_darwin(tmp_path):
    host = FakeHost(tmp_path)
    repo = make_repo(tmp_path, name='photo booth repo')
    result = host.run(['bash', str(repo / 'install.sh')], cwd=repo)

    assert result.returncode == 0, combined(result)
    output = combined(result)
    assert 'macOS' in output
    assert (repo / '.venv' / 'bin' / 'python').is_file()
    installs = [line for line in host.calls() if line.startswith('pip-install')]
    assert any('requirements.txt' in line for line in installs), host.calls()
    assert host.forbidden_calls() == []
    assert 'run-photobooth.command' in output


def test_install_sh_keeps_linux_install_path(tmp_path):
    host = FakeHost(tmp_path, )
    host.env['FAKE_UNAME'] = 'Linux'
    repo = _copy_installer_files(tmp_path / 'linux-repo', names=('install.sh',))
    result = host.run(['bash', str(repo / 'install.sh')], cwd=repo, stdin_text='n\n')

    assert result.returncode == 0, combined(result)
    output = combined(result)
    assert 'InfiBooth Installation Script' in output
    assert 'Installation cancelled' in output
    assert 'macOS' not in output
    assert not any(line.startswith('pip-install') for line in host.calls())
    assert not any(' -m venv ' in line for line in host.calls())


# ---------------------------------------------------------------------------
# macOS installer behavior
# ---------------------------------------------------------------------------
def test_macos_installer_creates_venv_and_installs_base_requirements(tmp_path):
    host = FakeHost(tmp_path)
    repo = make_repo(tmp_path)
    result = host.run(['bash', str(repo / 'install-macos.sh')], cwd=repo)

    assert result.returncode == 0, combined(result)
    output = combined(result)
    assert 'Using Python 3.12' in output
    assert 'requirements.txt' in output
    assert (repo / '.venv' / 'bin' / 'python').is_file()
    installs = [line for line in host.calls() if line.startswith('pip-install')]
    assert any('requirements.txt' in line for line in installs), host.calls()
    assert host.forbidden_calls() == []
    assert 'run-photobooth.command' in output


def test_macos_installer_runs_no_linux_privileged_or_pi_commands(tmp_path):
    host = FakeHost(tmp_path)
    repo = make_repo(tmp_path)
    result = host.run(['bash', str(repo / 'install-macos.sh')], cwd=repo)

    assert result.returncode == 0, combined(result)
    assert host.forbidden_calls() == []
    source = (REPO_ROOT / 'install-macos.sh').read_text()
    for token in ('apt-get', 'systemctl', 'sudo', '/boot/firmware', 'raspi-config'):
        assert token not in source, f'install-macos.sh must not reference {token}'


def test_macos_installer_reuses_existing_venv(tmp_path):
    host = FakeHost(tmp_path)
    repo = make_repo(tmp_path)
    host.add_fake_venv(repo)
    result = host.run(['bash', str(repo / 'install-macos.sh')], cwd=repo)

    assert result.returncode == 0, combined(result)
    output = combined(result)
    assert 'existing' in output.lower()
    calls = host.calls()
    assert not any(' -m venv ' in line for line in calls), calls
    assert any(line.startswith('pip-install') and 'requirements.txt' in line for line in calls)


def test_macos_installer_rejects_incompatible_existing_venv(tmp_path):
    host = FakeHost(tmp_path)
    repo = make_repo(tmp_path)
    host.add_fake_venv(repo)
    result = host.run(
        ['bash', str(repo / 'install-macos.sh')],
        cwd=repo,
        env_extra={'FAKE_PY_VERSION': '3.11'},
    )

    assert result.returncode != 0
    output = combined(result)
    assert '.venv' in output
    assert '3.12' in output
    assert not any(' -m venv ' in line for line in host.calls())


def test_macos_installer_reports_missing_python(tmp_path):
    host = FakeHost(tmp_path)
    repo = make_repo(tmp_path)
    missing = tmp_path / 'no-python' / 'python3.12'
    result = host.run(
        ['bash', str(repo / 'install-macos.sh')],
        cwd=repo,
        env_extra={'PHOTOBOOTH_PYTHON': str(missing)},
    )

    assert result.returncode != 0
    output = combined(result)
    assert '3.12' in output
    assert 'brew install python@3.12' in output
    assert not (repo / '.venv').exists()
    assert not any(line.startswith('pip-install') for line in host.calls())


def test_macos_installer_rejects_wrong_python_version(tmp_path):
    host = FakeHost(tmp_path)
    repo = make_repo(tmp_path)
    wrong = host.bin / 'python3.11'
    _write(wrong, PYTHON_SHIM)
    result = host.run(
        ['bash', str(repo / 'install-macos.sh')],
        cwd=repo,
        env_extra={'PHOTOBOOTH_PYTHON': str(wrong), 'FAKE_PY_VERSION': '3.11'},
    )

    assert result.returncode != 0
    output = combined(result)
    assert '3.11' in output and '3.12' in output
    assert not (repo / '.venv').exists()


def test_macos_installer_rejects_rosetta_arch_mismatch(tmp_path):
    host = FakeHost(tmp_path)
    repo = make_repo(tmp_path)
    result = host.run(
        ['bash', str(repo / 'install-macos.sh')],
        cwd=repo,
        env_extra={'FAKE_ARCH': 'x86_64', 'FAKE_HOST_ARCH': 'arm64'},
    )

    assert result.returncode != 0
    output = combined(result)
    assert 'x86_64' in output and 'arm64' in output
    assert not (repo / '.venv').exists()


def test_macos_installer_handles_repo_path_with_spaces(tmp_path):
    host = FakeHost(tmp_path)
    repo = make_repo(tmp_path, name='photo booth repo with spaces')
    result = host.run(['bash', str(repo / 'install-macos.sh')], cwd=repo)

    assert result.returncode == 0, combined(result)
    assert (repo / '.venv' / 'bin' / 'python').is_file()
    installs = [line for line in host.calls() if line.startswith('pip-install')]
    assert any('requirements.txt' in line for line in installs), host.calls()


def test_macos_installer_fails_when_pip_fails(tmp_path):
    host = FakeHost(tmp_path)
    repo = make_repo(tmp_path)
    result = host.run(
        ['bash', str(repo / 'install-macos.sh')],
        cwd=repo,
        env_extra={'FAKE_PIP_EXIT': '1'},
    )

    assert result.returncode != 0
    output = combined(result)
    assert 'requirements.txt' in output
    assert 'pip' in output.lower()


def test_macos_installer_preserves_config_and_photos_on_reinstall(tmp_path):
    host = FakeHost(tmp_path)
    repo = make_repo(tmp_path)
    config = repo / 'config.ini'
    photo = repo / 'DCIM' / 'save' / '20260101_120000' / 'photo.jpg'
    before = (sha(config), sha(photo))

    for _ in range(2):
        result = host.run(['bash', str(repo / 'install-macos.sh')], cwd=repo)
        assert result.returncode == 0, combined(result)
        assert (sha(config), sha(photo)) == before


def test_macos_installer_tethering_is_optional_and_pinned(tmp_path):
    host = FakeHost(tmp_path)
    repo = make_repo(tmp_path)
    base_run = host.run(['bash', str(repo / 'install-macos.sh')], cwd=repo)
    assert base_run.returncode == 0, combined(base_run)
    assert not any('requirements-camera.txt' in line for line in host.calls())

    host.log.write_text('')
    camera_run = host.run(['bash', str(repo / 'install-macos.sh'), '--with-camera'], cwd=repo)
    assert camera_run.returncode == 0, combined(camera_run)
    calls = host.calls()
    assert any('requirements-camera.txt' in line for line in calls), calls
    assert any('import gphoto2' in line for line in calls), calls
    assert not any(line.startswith('brew install') for line in calls), calls


def test_macos_installer_gphoto2_cli_requires_explicit_flag(tmp_path):
    host = FakeHost(tmp_path)
    repo = make_repo(tmp_path)
    result = host.run(['bash', str(repo / 'install-macos.sh'), '--gphoto2-cli'], cwd=repo)

    assert result.returncode == 0, combined(result)
    assert any(line.startswith('brew install gphoto2') for line in host.calls()), host.calls()

    host.log.write_text('')
    host2 = FakeHost(tmp_path / 'second')
    repo2 = make_repo(tmp_path / 'second')
    result2 = host2.run(['bash', str(repo2 / 'install-macos.sh')], cwd=repo2)
    assert result2.returncode == 0, combined(result2)
    assert not any(line.startswith('brew install') for line in host2.calls())


def test_macos_installer_gphoto2_cli_reports_missing_homebrew(tmp_path):
    host = FakeHost(tmp_path)
    host.remove_shim('brew')
    repo = make_repo(tmp_path)
    result = host.run(['bash', str(repo / 'install-macos.sh'), '--gphoto2-cli'], cwd=repo)

    assert result.returncode != 0
    assert 'Homebrew' in combined(result)


def test_macos_installer_printing_is_optional(tmp_path):
    host = FakeHost(tmp_path)
    repo = make_repo(tmp_path)
    result = host.run(['bash', str(repo / 'install-macos.sh'), '--with-print'], cwd=repo)

    assert result.returncode == 0, combined(result)
    assert any('requirements-print.txt' in line for line in host.calls())
    assert 'disabled' in combined(result).lower()


def test_macos_installer_help_lists_optional_flags(tmp_path):
    host = FakeHost(tmp_path)
    repo = make_repo(tmp_path)
    result = host.run(['bash', str(repo / 'install-macos.sh'), '--help'], cwd=repo)

    assert result.returncode == 0, combined(result)
    output = combined(result)
    for flag in ('--with-camera', '--with-print', '--gphoto2-cli'):
        assert flag in output


# ---------------------------------------------------------------------------
# Launcher
# ---------------------------------------------------------------------------
def _make_launcher_repo(tmp_path, name='photo booth repo'):
    repo = tmp_path / name
    repo.mkdir(parents=True)
    source = REPO_ROOT / 'run-photobooth.command'
    assert source.is_file(), 'run-photobooth.command is missing from the repository'
    shutil.copy2(source, repo / 'run-photobooth.command')
    (repo / 'photoboothapp.py').write_text('print("photobooth")\n')
    return repo


def test_launcher_executes_venv_python_from_its_own_repository(tmp_path):
    host = FakeHost(tmp_path)
    repo = _make_launcher_repo(tmp_path)
    host.add_venv_python(repo / '.venv')
    elsewhere = tmp_path / 'some' / 'other' / 'directory'
    elsewhere.mkdir(parents=True)

    result = host.run(['bash', str(repo / 'run-photobooth.command')], cwd=elsewhere)

    assert result.returncode == 0, combined(result)
    calls = host.calls()
    cwd_lines = [line for line in calls if line.startswith('launcher-cwd ')]
    target_lines = [line for line in calls if line.startswith('launcher-target ')]
    assert len(cwd_lines) == 1 and len(target_lines) == 1, calls
    logged_cwd = Path(cwd_lines[0][len('launcher-cwd '):])
    logged_arg = Path(target_lines[0][len('launcher-target '):])
    assert logged_cwd.resolve() == repo.resolve()
    assert logged_arg.name == 'photoboothapp.py'
    assert logged_arg.parent.resolve() == repo.resolve()
    assert not any('FORBIDDEN' in line for line in calls)
    assert 'pip' not in ' '.join(calls).lower()


def test_launcher_forwards_self_test_from_another_directory(tmp_path):
    host = FakeHost(tmp_path)
    repo = _make_launcher_repo(tmp_path)
    host.add_venv_python(repo / '.venv')
    result = host.run(['bash', str(repo / 'run-photobooth.command'), '--self-test'], cwd=tmp_path)
    assert result.returncode == 0, combined(result)
    assert any(line.endswith('photoboothapp.py --self-test') for line in host.calls())


def test_launcher_never_installs_when_venv_is_missing(tmp_path):
    host = FakeHost(tmp_path)
    repo = _make_launcher_repo(tmp_path)
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()

    result = host.run(['bash', str(repo / 'run-photobooth.command')], cwd=elsewhere)

    assert result.returncode != 0
    output = combined(result)
    assert 'install.sh' in output
    assert not any(line.startswith('launcher-') for line in host.calls())
    assert not any('pip-install' in line for line in host.calls())


def test_launcher_script_is_executable():
    launcher = REPO_ROOT / 'run-photobooth.command'
    assert launcher.is_file()
    assert os.access(launcher, os.X_OK)


# ---------------------------------------------------------------------------
# bootstrap.sh platform-aware advice
# ---------------------------------------------------------------------------
def test_bootstrap_missing_git_on_darwin_gives_macos_advice(tmp_path):
    host = FakeHost(tmp_path)
    # Only the shims: no git anywhere, but bash builtins + uname shim are enough.
    host.env['PATH'] = f"{host.bin}:/bin"
    repo = _copy_installer_files(tmp_path / 'boot', names=('bootstrap.sh',))
    result = host.run(['bash', str(repo / 'bootstrap.sh')], cwd=repo)

    assert result.returncode != 0
    output = combined(result)
    assert 'xcode-select' in output or 'brew install git' in output
    assert 'apt-get' not in output


def test_bootstrap_missing_git_on_linux_keeps_apt_advice(tmp_path):
    host = FakeHost(tmp_path)
    host.env['PATH'] = f"{host.bin}:/bin"
    host.env['FAKE_UNAME'] = 'Linux'
    repo = _copy_installer_files(tmp_path / 'boot', names=('bootstrap.sh',))
    result = host.run(['bash', str(repo / 'bootstrap.sh')], cwd=repo)

    assert result.returncode != 0
    assert 'apt-get' in combined(result)


def test_bootstrap_existing_checkout_points_to_install_script(tmp_path):
    host = FakeHost(tmp_path)
    existing = tmp_path / 'existing-checkout'
    existing.mkdir()
    repo = _copy_installer_files(tmp_path / 'boot', names=('bootstrap.sh',))
    result = host.run(
        ['bash', str(repo / 'bootstrap.sh')],
        cwd=repo,
        env_extra={'PHOTOBOOTH_INSTALL_DIR': str(existing)},
    )

    assert result.returncode != 0
    output = combined(result)
    assert 'install.sh' in output
    assert 'bash' in output


# ---------------------------------------------------------------------------
# Shell syntax (behavior is covered above; this is the cheap structural gate)
# ---------------------------------------------------------------------------
def test_installer_scripts_pass_bash_syntax_check():
    for name in INSTALLER_SCRIPTS:
        path = REPO_ROOT / name
        assert path.is_file(), f'{name} is missing from the repository'
        result = subprocess.run(
            ['bash', '-n', str(path)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, f'{name}: {combined(result)}'
