"""Tests for tools/camera_check.py (no hardware access)."""

import sys
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).resolve().parents[1]))

import tools.camera_check as camera_check
from libs.camera_settings import CameraBackendError

JPEG = b'\xff\xd8fake-jpeg\xff\xd9'


class FakeCameraList:
    def __init__(self, pairs):
        self._pairs = list(pairs)

    def get(self):
        return list(self._pairs)


class FakeAdapter:
    class libgphoto2error(RuntimeError):
        pass

    class GPhoto2DependencyError(RuntimeError):
        pass

    def __init__(self, available=True, cameras=(), error=None):
        self.available = available
        self.cameras = list(cameras)
        self.error = error

    def binding_available(self):
        return self.available

    def dependency_error(self):
        return None if self.available else 'python-gphoto2 is not installed'

    def library_version(self):
        return '2.5.34' if self.available else None

    def cameraList(self):
        if self.error is not None:
            raise self.error
        return FakeCameraList(self.cameras)


class FakeDevices:
    instances = []
    capture_error = None

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.closed = False
        self.captured = []
        self.diagnostic_status = {'backend': 'gphoto2', 'model': 'Sony ZV-E10 (Control)'}
        type(self).instances.append(self)

    def capture(self, output_name, **kwargs):
        self.captured.append(output_name)
        if FakeDevices.capture_error is not None:
            raise FakeDevices.capture_error
        Path(output_name).write_bytes(JPEG)

    def get_diagnostic_status(self):
        return dict(self.diagnostic_status)

    def close(self):
        self.closed = True


class FakeCv2Camera:
    instances = []
    error = None

    def __init__(self, index):
        self.index = index
        self.closed = False
        type(self).instances.append(self)
        if FakeCv2Camera.error is not None:
            raise FakeCv2Camera.error

    def get_negotiated_frame_size(self):
        return (1280, 720)

    def get_negotiated_fps(self):
        return 30.0

    def close(self):
        self.closed = True


@pytest.fixture
def fakes(monkeypatch):
    adapter = FakeAdapter()
    monkeypatch.setattr(camera_check, 'gphoto2_adapter', adapter)
    FakeDevices.instances = []
    FakeDevices.capture_error = None
    FakeCv2Camera.instances = []
    FakeCv2Camera.error = None
    monkeypatch.setattr(camera_check, 'DeviceUtils', FakeDevices)
    monkeypatch.setattr(camera_check, 'Cv2Camera', FakeCv2Camera)
    return adapter


def _run(capsys, argv):
    code = camera_check.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_list_gphoto_candidates_without_opening_a_camera(fakes, capsys):
    fakes.cameras = [('Sony ZV-E10 (Control)', 'usb:001,004')]

    code, out, err = _run(capsys, ['--backend', 'gphoto2'])

    assert code == 0
    assert 'Sony ZV-E10 (Control)' in out
    assert 'usb:001,004' in out
    assert '2.5.34' in out
    assert 'PC Remote' in out or 'JPEG' in out
    assert FakeDevices.instances == []
    assert FakeCv2Camera.instances == []


def test_auto_lists_candidates_without_opening_a_camera(fakes, capsys):
    fakes.cameras = [('Sony ZV-E10 (Control)', 'usb:001,004')]

    code, out, err = _run(capsys, ['--backend', 'auto'])

    assert code == 0
    assert 'Sony ZV-E10 (Control)' in out
    assert FakeDevices.instances == []


def test_absent_gphoto_dependency_is_honest(monkeypatch, capsys):
    monkeypatch.setattr(camera_check, 'gphoto2_adapter', FakeAdapter(available=False))

    code, out, err = _run(capsys, ['--backend', 'gphoto2'])

    assert code == 1
    assert 'python-gphoto2' in (out + err)
    assert 'opencv' in (out + err).lower()


def test_auto_with_absent_gphoto_dependency_still_reports_webcam_option(monkeypatch, capsys):
    monkeypatch.setattr(camera_check, 'gphoto2_adapter', FakeAdapter(available=False))

    code, out, err = _run(capsys, ['--backend', 'auto'])

    assert code == 0
    assert 'python-gphoto2' in out
    assert 'opencv' in out.lower()


def test_gphoto_discovery_error_is_reported(fakes, capsys):
    fakes.error = FakeAdapter.libgphoto2error('cannot enumerate USB')

    code, out, err = _run(capsys, ['--backend', 'gphoto2'])

    assert code == 1
    assert 'cannot enumerate USB' in (out + err)


def test_existing_output_is_refused_before_opening_any_device(fakes, capsys, tmp_path):
    output = tmp_path / 'existing.jpg'
    output.write_bytes(b'keep-me')

    code, out, err = _run(
        capsys, ['--backend', 'gphoto2', '--capture-output', str(output)])

    assert code == 3
    assert output.read_bytes() == b'keep-me'
    assert FakeDevices.instances == []


def test_busy_camera_capture_raises_actionable_error(fakes, capsys, tmp_path):
    FakeDevices.capture_error = CameraBackendError(
        'device busy; close other applications')
    output = tmp_path / 'out.jpg'

    code, out, err = _run(
        capsys, ['--backend', 'gphoto2', '--capture-output', str(output)])

    assert code == 1
    assert 'busy' in (out + err).lower()
    assert not output.exists()
    assert FakeDevices.instances[0].closed is True


def test_capture_output_writes_unicode_path_and_releases_device(fakes, capsys, tmp_path):
    output = tmp_path / 'originals' / '日本語' / 'capture.jpg'

    code, out, err = _run(
        capsys, ['--backend', 'opencv', '--index', '2', '--capture-output', str(output)])

    assert code == 0
    assert output.read_bytes() == JPEG
    assert FakeDevices.instances[0].kwargs['camera_settings'].opencv_index == 2
    assert FakeDevices.instances[0].closed is True
    assert FakeCv2Camera.instances == []


def test_opencv_check_opens_configured_index_and_releases(fakes, capsys):
    code, out, err = _run(capsys, ['--backend', 'opencv', '--index', '5'])

    assert code == 0
    assert FakeCv2Camera.instances[0].index == 5
    assert FakeCv2Camera.instances[0].closed is True
    assert '1280x720' in out or '1280' in out


def test_opencv_check_failure_returns_nonzero(fakes, capsys):
    FakeCv2Camera.error = CameraBackendError('no video input at index 5')

    code, out, err = _run(capsys, ['--backend', 'opencv', '--index', '5'])

    assert code == 1
    assert 'no video input' in (out + err)


def test_capture_failure_still_releases_device(fakes, capsys, tmp_path):
    FakeDevices.capture_error = RuntimeError('capture exploded')
    output = tmp_path / 'out.jpg'

    code, out, err = _run(
        capsys, ['--backend', 'gphoto2', '--capture-output', str(output)])

    assert code == 1
    assert 'capture exploded' in (out + err)
    assert FakeDevices.instances[0].closed is True


def test_invalid_index_is_rejected(fakes, capfd):
    # Operator errors are written to the original stderr (fd level), not to the
    # Kivy-replaced sys.stderr, so capture the file descriptor.
    code, out, err = _run(capfd, ['--backend', 'opencv', '--index', '-2'])

    assert code == 2
    assert 'OPENCV_INDEX' in (out + err)


def test_missing_capture_output_is_not_written(fakes, capsys, tmp_path):
    FakeDevices.capture_error = CameraBackendError('no camera configured')
    output = tmp_path / 'nothing.jpg'

    code, out, err = _run(
        capsys, ['--backend', 'gphoto2', '--capture-output', str(output)])

    assert code == 1
    assert not output.exists()


def test_error_messages_reach_the_original_stderr_even_when_kivy_replaces_it(
        fakes, monkeypatch, capfd, tmp_path):
    import io

    output = tmp_path / 'existing.jpg'
    output.write_bytes(b'keep-me')
    # Importing the camera stack (Kivy) replaces sys.stderr at import time; a
    # caller/test that also replaces it must not swallow operator errors.
    monkeypatch.setattr(sys, 'stderr', io.StringIO())

    code = camera_check.main(
        ['--backend', 'gphoto2', '--capture-output', str(output)])

    captured = capfd.readouterr()
    assert code == 3
    assert 'refusing to overwrite existing file' in captured.err
    assert output.read_bytes() == b'keep-me'
