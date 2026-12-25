"""Camera lifecycle tests: serialization, close safety and preserved originals.

No camera is opened: the optional binding is faked with gated native calls so
races are proved with events/barriers rather than sleeps.
"""

import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

sys.path.append(str(Path(__file__).resolve().parents[1]))

import libs.device_utils as device_utils
from libs.camera_settings import CameraBackendError


def _jpeg_bytes(height=64, width=48, value=120):
    ok, encoded = cv2.imencode(
        '.jpg', np.full((height, width, 3), value, dtype=np.uint8))
    assert ok
    return encoded.tobytes()


def _wait_until(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


class Tracker:
    """Records overlapping native camera calls."""

    def __init__(self):
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0

    def enter(self):
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            assert self.active == 1, 'native camera operations overlapped'

    def exit(self):
        with self.lock:
            self.active -= 1


class FakeNativeFile:
    def __init__(self, data, data_gate=None, data_entered=None):
        self.data = data
        self.released = False
        self.data_gate = data_gate
        self.data_entered = data_entered

    def get_data(self, auto_clean=True):
        if self.data_entered is not None:
            self.data_entered.set()
        if self.data_gate is not None:
            self.data_gate.wait(5)
        data = bytes(self.data)
        self.released = True
        return data


class SimpleConfig:
    def get_path(self, path):
        return None


class FakeAdapterCamera:
    def __init__(self):
        self.tracker = Tracker()
        self.jpeg_bytes = _jpeg_bytes()
        self.closed = 0
        self.commit_error = None
        self.preview_gate = None
        self.preview_started = threading.Event()
        self.capture_gate = None
        self.capture_entered = threading.Event()
        self.data_gate = None
        self.data_entered = threading.Event()
        self.preview_error = None
        self.config = SimpleConfig()
        self.summary_text = None

    def summary(self):
        if self.summary_text is None:
            raise AttributeError('summary not configured on fake')
        return self.summary_text

    def _assert_open(self):
        assert self.closed == 0, 'native camera used after close'

    def get_config(self):
        self._assert_open()
        return self.config

    def commit_config(self, config):
        self._assert_open()

    def capture_image(self):
        self._assert_open()
        self.tracker.enter()
        try:
            self.capture_entered.set()
            if self.capture_gate is not None:
                self.capture_gate.wait(5)
            return FakeNativeFile(
                self.jpeg_bytes,
                data_gate=self.data_gate,
                data_entered=self.data_entered,
            )
        finally:
            self.tracker.exit()

    def capture_preview(self):
        self._assert_open()
        self.tracker.enter()
        try:
            if self.preview_error is not None:
                raise self.preview_error
            self.preview_started.set()
            if self.preview_gate is not None:
                self.preview_gate.wait(5)
            return FakeNativeFile(self.jpeg_bytes)
        finally:
            self.tracker.exit()

    def close(self):
        self._assert_open()
        self.closed += 1


class FakeAdapterModule:
    class libgphoto2error(RuntimeError):
        pass

    class GPhoto2DependencyError(RuntimeError):
        pass

    def __init__(self, adapter_camera):
        self._camera = adapter_camera

    def binding_available(self):
        return True

    def dependency_error(self):
        return None

    def camera(self, model=None, port=None):
        return self._camera


@pytest.fixture
def lifecycle(monkeypatch):
    adapter_camera = FakeAdapterCamera()
    adapter = FakeAdapterModule(adapter_camera)
    monkeypatch.setattr(device_utils, 'gp', adapter)
    return adapter_camera


def _camera(lifecycle):
    return device_utils.Gphoto2Camera()


def test_preview_and_capture_are_serialized(lifecycle, tmp_path):
    lifecycle.preview_gate = threading.Event()
    camera = _camera(lifecycle)
    output = tmp_path / 'out.jpg'

    camera.get_preview()
    assert lifecycle.preview_started.wait(2)
    errors = []

    def do_capture():
        try:
            camera.capture(str(output))
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    capture_thread = threading.Thread(target=do_capture)
    capture_thread.start()
    # The preview native call holds the camera; the shutter must wait for it.
    assert not lifecycle.capture_entered.wait(0.2)
    lifecycle.preview_gate.set()
    capture_thread.join(5)

    camera.close()

    assert errors == []
    assert output.is_file()
    assert lifecycle.tracker.max_active == 1


def test_close_waits_for_inflight_capture_and_never_frees_the_handle(lifecycle, tmp_path):
    lifecycle.capture_gate = threading.Event()
    camera = _camera(lifecycle)
    camera._CLOSE_WAIT_TIMEOUT = 0.05
    output = tmp_path / 'out.jpg'
    results = []

    def do_capture():
        try:
            camera.capture(str(output))
        except Exception as exc:
            results.append(exc)

    capture_thread = threading.Thread(target=do_capture)
    capture_thread.start()
    assert lifecycle.capture_entered.wait(2)

    with pytest.raises(CameraBackendError) as error:
        camera.close()

    assert 'busy' in str(error.value).lower()
    assert lifecycle.closed == 0
    assert lifecycle.tracker.active == 1

    lifecycle.capture_gate.set()
    capture_thread.join(5)

    assert results and isinstance(results[0], CameraBackendError)
    assert 'discard' in str(results[0]).lower()
    assert not output.exists()

    camera._CLOSE_WAIT_TIMEOUT = 1.0
    camera.close()
    assert lifecycle.closed == 1


def test_late_capture_result_after_close_is_discarded(lifecycle, tmp_path):
    lifecycle.data_gate = threading.Event()
    camera = _camera(lifecycle)
    output = tmp_path / 'out.jpg'
    results = []

    def do_capture():
        try:
            camera.capture(str(output))
        except Exception as exc:
            results.append(exc)

    capture_thread = threading.Thread(target=do_capture)
    capture_thread.start()
    assert lifecycle.data_entered.wait(2)

    camera.close()
    assert lifecycle.closed == 1

    lifecycle.data_gate.set()
    capture_thread.join(5)

    assert results and isinstance(results[0], CameraBackendError)
    assert 'discard' in str(results[0]).lower()
    assert not output.exists()


def test_close_is_idempotent_for_shared_preview_and_capture(lifecycle):
    camera = _camera(lifecycle)

    camera.close()
    camera.close()

    assert lifecycle.closed == 1


def test_preview_thread_stops_and_publishes_no_frame_after_close(lifecycle):
    camera = _camera(lifecycle)

    camera.get_preview()
    assert _wait_until(lambda: camera.get_preview_frame_id() > 0)

    camera.close()
    thread = camera._preview_thread
    if thread is not None:
        thread.join(timeout=1)
    frame_id = camera.get_preview_frame_id()
    assert not thread.is_alive()
    assert camera.get_preview_frame_id() == frame_id
    assert camera.get_preview() is None


def test_capture_after_close_raises(lifecycle, tmp_path):
    camera = _camera(lifecycle)
    camera.close()

    with pytest.raises(CameraBackendError):
        camera.capture(str(tmp_path / 'out.jpg'))


def test_original_disk_failure_and_collision(tmp_path, monkeypatch):
    import errno
    import os
    from libs.device_utils import _preserve_original_bytes
    path = tmp_path / 'original.jpg'
    with monkeypatch.context() as patch:
        def full(fd):
            raise OSError(errno.ENOSPC, 'disk full')
        patch.setattr(os, 'fsync', full)
        with pytest.raises(OSError, match='disk full'):
            _preserve_original_bytes(path, b'first')
    assert not path.exists()
    _preserve_original_bytes(path, b'first')
    with pytest.raises(OSError):
        _preserve_original_bytes(path, b'second')
    assert path.read_bytes() == b'first'


def test_gphoto_preserve_original_is_exact_downloaded_jpeg(lifecycle, tmp_path):
    lifecycle.jpeg_bytes = _jpeg_bytes(height=64, width=48)
    camera = _camera(lifecycle)
    output = tmp_path / 'working' / '00.jpg'
    original = tmp_path / 'originals' / '00.jpg'

    camera.capture(
        str(output), aspect_ratio=1.0, preserve_original_path=str(original))

    assert original.read_bytes() == lifecycle.jpeg_bytes
    original_image = cv2.imread(str(original))
    output_image = cv2.imread(str(output))
    assert original_image.shape[:2] == (64, 48)
    assert output_image.shape[:2] == (48, 48)
    camera.close()


class FakePicamera2:
    def __init__(self, camera_num=0):
        self.camera_num = camera_num
        self.modes = []
        self.frame = np.full((120, 160, 3), 180, dtype=np.uint8)
        self.stopped = False
        self.closed = False

    def create_preview_configuration(self, **kwargs):
        return 'preview'

    def create_still_configuration(self, **kwargs):
        return 'still'

    def configure(self, configuration):
        self.configured = configuration

    def set_controls(self, controls):
        self.controlled = controls

    def start(self):
        self.started = True

    def capture_array(self):
        return self.frame.copy()

    def switch_mode(self, mode):
        self.modes.append(mode)

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True


def test_picamera2_preserve_original_is_raw_frame_before_crop(monkeypatch, tmp_path):
    monkeypatch.setattr(device_utils, 'Picamera2', FakePicamera2)
    monkeypatch.setattr(device_utils, 'controls', SimpleNamespace(
        AfModeEnum=SimpleNamespace(Continuous=1),
        AfSpeedEnum=SimpleNamespace(Fast=2),
    ))
    monkeypatch.setattr(device_utils, 'Transform', lambda **kwargs: kwargs)
    camera = device_utils.Picamera2Camera(0)
    raw_frame = camera._instance.frame
    output = tmp_path / 'working' / '00.jpg'
    original = tmp_path / 'originals' / '00.jpg'

    camera.capture(
        str(output), aspect_ratio=1.0, preserve_original_path=str(original))

    preserved = cv2.imread(str(original))
    working = cv2.imread(str(output))
    assert preserved.shape[:2] == (120, 160)
    assert np.array_equal(preserved, raw_frame)
    assert working.shape[:2] == (120, 120)
    camera.close()
    assert camera._instance is None


# --- preview-failure health detection (M3) -----------------------------------


def test_gphoto_preview_failures_mark_camera_unhealthy(lifecycle):
    lifecycle.preview_error = RuntimeError('camera unplugged')
    camera = _camera(lifecycle)

    camera.get_preview()

    assert _wait_until(lambda: camera.is_healthy() is False)
    camera.close()


def test_gphoto_health_recovers_after_successful_preview(lifecycle):
    lifecycle.preview_error = RuntimeError('camera unplugged')
    camera = _camera(lifecycle)
    camera.get_preview()
    assert _wait_until(lambda: camera.is_healthy() is False)

    lifecycle.preview_error = None

    assert _wait_until(lambda: camera.is_healthy() is True)
    camera.close()


def test_gphoto_transient_preview_failures_stay_healthy_below_threshold(lifecycle):
    lifecycle.preview_error = RuntimeError('transient USB error')
    camera = _camera(lifecycle)
    camera._PREVIEW_FAILURE_THRESHOLD = 50

    camera.get_preview()

    assert _wait_until(lambda: camera._preview_failures >= 2)
    assert camera.is_healthy() is True
    camera.close()


def test_serial_and_writable_controls_use_actual_widgets(lifecycle):
    from types import SimpleNamespace
    widgets = {}
    for name, value, readonly in [('iso', '100', False), ('focusmode', 'AF', True),
                                  ('capturetarget', 'card', False), ('batterylevel', '80%', True),
                                  ('serialnumber', 'A123', True)]:
        widgets['/main/status/' + name] = SimpleNamespace(
            is_readonly=lambda flag=readonly: flag, get_value=lambda v=value: v)
    lifecycle.config = SimpleNamespace(list_paths=lambda: list(widgets), get_path=widgets.get)
    camera = device_utils.Gphoto2Camera(serial='A123')
    assert camera.capabilities['storage']
    assert camera.capabilities['exposure'] == ['iso']
    assert not camera.capabilities['focus']
    assert camera.capabilities['battery'] == '80%'
    camera.close()
    lifecycle.closed = 0
    with pytest.raises(CameraBackendError, match='serial mismatch'):
        device_utils.Gphoto2Camera(serial='B123')
    assert lifecycle.closed == 1


def test_capture_only_disconnection_invalidates_camera(lifecycle, tmp_path):
    camera = device_utils.Gphoto2Camera(capture_only=True)
    def disconnected():
        raise OSError('USB disconnected')
    lifecycle.capture_image = disconnected
    try:
        with pytest.raises(OSError, match='disconnected'):
            camera.capture(str(tmp_path / 'capture.jpg'))
        assert not camera.is_healthy()
    finally:
        camera.close()


def test_truncated_jpeg_never_becomes_an_original(lifecycle, tmp_path):
    lifecycle.jpeg_bytes = lifecycle.jpeg_bytes[:-2]
    camera = _camera(lifecycle)
    try:
        with pytest.raises(CameraBackendError, match='JPEG'):
            camera.capture(str(tmp_path / 'working.jpg'), preserve_original_path=tmp_path / 'original.jpg')
        assert not (tmp_path / 'original.jpg').exists()
        assert camera.capabilities['jpeg'] is False
    finally:
        camera.close()


def test_capture_only_requires_explicit_mode_and_skips_preview(lifecycle, tmp_path):
    lifecycle.capabilities = {'still': True, 'preview': False}
    with pytest.raises(CameraBackendError, match='CAPTURE_ONLY'):
        _camera(lifecycle)
    assert lifecycle.closed == 1
    lifecycle.closed = 0
    camera = device_utils.Gphoto2Camera(capture_only=True)
    try:
        assert camera.get_preview() is None and camera._preview_thread is None
        camera.capture(str(tmp_path / 'working.jpg'), preserve_original_path=tmp_path / 'original.jpg')
        assert camera.capabilities['jpeg'] is True
    finally:
        camera.close()


@pytest.mark.parametrize('preview', [True, False])
def test_unsupported_still_releases_device(lifecycle, preview):
    lifecycle.capabilities = {'still': False, 'preview': preview}
    with pytest.raises(CameraBackendError, match='still'):
        _camera(lifecycle)
    assert lifecycle.closed == 1


def test_sony_preview_is_not_rotated_180(lifecycle):
    """Physical ZV-E10 preview frames are upright; legacy 180 would flip them."""
    lifecycle.summary_text = 'Manufacturer: Sony Corporation\nModel: ZV-E10'
    camera = _camera(lifecycle)
    try:
        assert camera._manufacturer_hint == 'Sony Corporation'
        assert camera.get_preview_rotation() == 0
    finally:
        camera.close()


def test_non_sony_preview_uses_configured_orientation(lifecycle):
    lifecycle.summary_text = 'Manufacturer: Canon Inc.\nModel: EOS 2000D'
    camera = _camera(lifecycle)
    try:
        assert camera.get_preview_rotation() == 0
    finally:
        camera.close()


def test_unknown_manufacturer_preview_uses_explicit_rotation(lifecycle):
    camera = device_utils.Gphoto2Camera(preview_rotation=180)
    try:
        assert camera._manufacturer_hint is None
        assert camera.get_preview_rotation() == 180
    finally:
        camera.close()
