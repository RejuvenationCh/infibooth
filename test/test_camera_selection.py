"""Camera selection policy tests: no real camera or webcam is opened.

Camera classes and the optional gPhoto2 module are faked so the tests pin the
policy (same physical camera for preview and capture, explicit selection never
falls back, auto only uses OpenCV when no tethered camera is present).
"""

import sys
import threading
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.append(str(Path(__file__).resolve().parents[1]))

import libs.device_utils as device_utils
from libs.camera_settings import CameraBackendError, CameraSettings


class FakeGpList:
    def __init__(self, pairs):
        self._pairs = list(pairs)

    def get(self):
        return list(self._pairs)

    def count(self):
        return len(self._pairs)


class FakeGphotoModule:
    def __init__(self):
        self.detected = []
        self.available = True
        self.discovery_error = None

    def binding_available(self):
        return self.available

    def dependency_error(self):
        return None if self.available else 'python-gphoto2 is not installed'

    def cameraList(self):
        if self.discovery_error is not None:
            raise self.discovery_error
        return FakeGpList(self.detected)


class FakeGphotoError(RuntimeError):
    pass


FakeGphotoModule.libgphoto2error = FakeGphotoError
FakeGphotoModule.GPhoto2DependencyError = type(
    'GPhoto2DependencyError', (RuntimeError,), {})


class FakeDevice:
    instances = []
    close_error = None

    def __init__(self, *args, **kwargs):
        self.init_args = args
        self.init_kwargs = kwargs
        self.closed = 0
        self.preview_calls = 0
        type(self).instances.append(self)

    def is_healthy(self):
        return True

    def get_preview_fps(self):
        return 15

    def get_preview_frame_id(self):
        return 0

    def get_preview(self, aspect_ratio=None, zoom=None):
        self.preview_calls += 1
        return None

    def has_physical_flash(self):
        return False

    def capture(self, output_name, aspect_ratio=None, zoom=None, flash_fn=None,
                preserve_original_path=None):
        return output_name

    def close(self):
        self.closed += 1
        if type(self).close_error is not None:
            raise type(self).close_error


class FakeGphoto2Camera(FakeDevice):
    fail_with = None

    def __init__(self, dslr_liveview_params=None, dslr_capture_params=None,
                 model=None, port=None):
        super().__init__(dslr_liveview_params=dslr_liveview_params,
                         dslr_capture_params=dslr_capture_params,
                         model=model, port=port)
        if FakeGphoto2Camera.fail_with is not None:
            raise FakeGphoto2Camera.fail_with
        self.model = model
        self.port = port


class FakeCv2Camera(FakeDevice):
    fail_with = None

    def __init__(self, port=-1):
        super().__init__(port=port)
        if FakeCv2Camera.fail_with is not None:
            raise FakeCv2Camera.fail_with
        self.port = port


class FakePicamera2Camera(FakeDevice):
    def __init__(self, port=0):
        super().__init__(port=port)
        self.port = port


@pytest.fixture
def cameras(monkeypatch):
    fakes = {
        'gphoto2': FakeGphoto2Camera,
        'cv2': FakeCv2Camera,
        'picamera2': FakePicamera2Camera,
    }
    for fake in fakes.values():
        fake.instances = []
    FakeGphoto2Camera.fail_with = None
    FakeGphoto2Camera.close_error = None
    FakeCv2Camera.fail_with = None
    FakeCv2Camera.close_error = None
    FakePicamera2Camera.close_error = None
    fake_gp = FakeGphotoModule()

    monkeypatch.setattr(device_utils, 'gp', fake_gp)
    monkeypatch.setattr(device_utils, 'Gphoto2Camera', FakeGphoto2Camera)
    monkeypatch.setattr(device_utils, 'Cv2Camera', FakeCv2Camera)
    monkeypatch.setattr(device_utils, 'Picamera2Camera', FakePicamera2Camera)
    monkeypatch.setattr(device_utils, '_is_darwin', lambda: True)
    return fake_gp, fakes


def _build(**kwargs):
    return device_utils.DeviceUtils(printer_name=None, **kwargs)


def test_auto_uses_one_tethered_camera_for_preview_and_capture(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = [('Sony ZV-E10 (Control)', 'usb:001,004')]

    devices = _build(camera_settings=CameraSettings(backend='auto'))

    assert devices._preview is devices._capture
    assert isinstance(devices._preview, FakeGphoto2Camera)
    assert devices._preview.model == 'Sony ZV-E10 (Control)'
    assert devices._preview.port == 'usb:001,004'
    assert fakes['cv2'].instances == []
    status = devices.get_diagnostic_status()
    assert status['backend'] == 'gphoto2'
    assert status['model'] == 'Sony ZV-E10 (Control)'
    assert status['port'] == 'usb:001,004'


@pytest.mark.parametrize('model,detected', [
    ('ILCE-7M2', 'Sony ILCE-7M2 (Control)'),
    ('Sony A7C', 'Sony ILCE-7C (Control)'),
    ('Sony ZV-E10', 'Sony ZV-E10 (Control)'),
    ('Canon EOS 5D Mark IV', 'Canon EOS 5D Mark IV'),
    ('canon eos r6', 'Canon EOS R6'),
    ('Nikon D850', 'Nikon DSC D850'),
    ('Nikon Z6', 'Nikon Z6'),
    ('Fujifilm X-T3', 'Fuji Fujifilm X-T3'),
    ('Panasonic DC-GH5', 'Panasonic DC-GH5'),
    ('Olympus E-M1', 'Olympus E-M1'),
    ('OM System OM-1', 'Olympus OM-1'),
    ('Generic PTP Camera', 'Generic PTP Camera'),
])
def test_model_selection_across_brands(cameras, model, detected):
    fake_gp, _ = cameras
    fake_gp.detected = [(detected, 'usb:001,003'), ('Canon EOS R5', 'usb:001,005')]
    devices = _build(camera_settings=CameraSettings(backend='gphoto2', model=model,
                                                   port='usb:001,002'))
    assert devices._model == detected and devices._port == 'usb:001,003'


@pytest.mark.parametrize('binding', [True, False])
def test_auto_never_substitutes_webcam(cameras, binding):
    fake_gp, fakes = cameras
    fake_gp.detected = []
    fake_gp.available = binding
    with pytest.raises(CameraBackendError, match='opencv'):
        _build(camera_settings=CameraSettings(backend='auto'))
    assert fakes['cv2'].instances == []


def test_auto_with_busy_tethered_camera_never_falls_back_to_webcam(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = [('Sony ZV-E10 (Control)', 'usb:001,004')]
    FakeGphoto2Camera.fail_with = CameraBackendError('device busy')

    with pytest.raises(CameraBackendError) as error:
        _build(camera_settings=CameraSettings(backend='auto'))

    message = str(error.value)
    assert 'usb:001,004' in message or 'Sony ZV-E10' in message
    assert 'never' in message.lower() or 'not used' in message.lower()
    assert fakes['cv2'].instances == []


def test_auto_with_failed_gphoto_discovery_does_not_fall_back(cameras):
    fake_gp, fakes = cameras
    fake_gp.discovery_error = FakeGphotoError('cannot enumerate USB')
    FakeGphoto2Camera.fail_with = None

    with pytest.raises(CameraBackendError) as error:
        _build(camera_settings=CameraSettings(backend='auto'))

    assert 'cannot enumerate USB' in str(error.value)
    assert fakes['cv2'].instances == []


def test_auto_with_multiple_tethered_cameras_requires_selection(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = [
        ('Sony ZV-E10 (Control)', 'usb:001,004'),
        ('Canon EOS 2000D', 'usb:002,005'),
    ]

    with pytest.raises(CameraBackendError) as error:
        _build(camera_settings=CameraSettings(backend='auto'))

    message = str(error.value)
    assert 'Sony ZV-E10 (Control)' in message and 'Canon EOS 2000D' in message
    assert 'MODEL' in message
    assert fakes['cv2'].instances == []
    assert fakes['gphoto2'].instances == []


def test_auto_model_selection_disambiguates_multiple_cameras(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = [
        ('Sony ZV-E10 (Control)', 'usb:001,004'),
        ('Canon EOS 2000D', 'usb:002,005'),
    ]

    devices = _build(camera_settings=CameraSettings(
        backend='auto', model='Sony ZV-E10 (Control)'))

    assert devices._preview.model == 'Sony ZV-E10 (Control)'
    assert devices._preview.port == 'usb:001,004'


def test_model_selection_tracks_replugged_port(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = [('Sony ZV-E10 (Control)', 'usb:009,012')]

    devices = _build(camera_settings=CameraSettings(
        backend='gphoto2', model='Sony ZV-E10 (Control)'))

    assert devices._preview.port == 'usb:009,012'
    assert devices.get_diagnostic_status()['port'] == 'usb:009,012'


def test_explicit_missing_camera_never_opens_webcam(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = []
    FakeGphoto2Camera.fail_with = CameraBackendError('no camera detected')

    with pytest.raises(CameraBackendError):
        _build(camera_settings=CameraSettings(
            backend='gphoto2', model='Sony ZV-E10 (Control)'))

    assert fakes['cv2'].instances == []


def test_explicit_gphoto2_selection_without_model_picks_single_camera(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = [('Sony ZV-E10 (Control)', 'usb:001,004')]

    devices = _build(camera_settings=CameraSettings(backend='gphoto2'))

    assert devices._preview is devices._capture
    assert devices._preview.model == 'Sony ZV-E10 (Control)'
    assert fakes['cv2'].instances == []


def test_explicit_gphoto2_selection_without_model_rejects_multiple(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = [
        ('Sony ZV-E10 (Control)', 'usb:001,004'),
        ('Canon EOS 2000D', 'usb:002,005'),
    ]

    with pytest.raises(CameraBackendError):
        _build(camera_settings=CameraSettings(backend='gphoto2'))

    assert fakes['cv2'].instances == []
    assert fakes['gphoto2'].instances == []


def test_explicit_opencv_index_opens_only_that_backend(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = [('Sony ZV-E10 (Control)', 'usb:001,004')]

    devices = _build(camera_settings=CameraSettings(backend='opencv', opencv_index=5))

    assert devices._preview is devices._capture
    assert isinstance(devices._preview, FakeCv2Camera)
    assert devices._preview.port == 5
    assert fakes['gphoto2'].instances == []
    status = devices.get_diagnostic_status()
    assert status['backend'] == 'opencv'
    assert status['model'] is None


def test_legacy_linux_without_settings_keeps_hybrid_operation(cameras, monkeypatch):
    fake_gp, fakes = cameras
    monkeypatch.setattr(device_utils, '_is_darwin', lambda: False)

    devices = _build()

    assert isinstance(devices._preview, FakePicamera2Camera)
    assert isinstance(devices._capture, FakeGphoto2Camera)


def test_legacy_linux_auto_settings_keep_hybrid_operation(cameras, monkeypatch):
    fake_gp, fakes = cameras
    monkeypatch.setattr(device_utils, '_is_darwin', lambda: False)

    devices = _build(camera_settings=CameraSettings(backend='auto'))

    assert isinstance(devices._preview, FakePicamera2Camera)
    assert isinstance(devices._capture, FakeGphoto2Camera)


def test_auto_on_linux_with_explicit_opencv_index_uses_opencv_only(cameras, monkeypatch):
    fake_gp, fakes = cameras
    monkeypatch.setattr(device_utils, '_is_darwin', lambda: False)

    devices = _build(camera_settings=CameraSettings(backend='auto', opencv_index=4))

    assert isinstance(devices._preview, FakeCv2Camera)
    assert fakes['gphoto2'].instances == []


def test_no_camera_at_all_raises_actionable_error(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = []
    FakeCv2Camera.fail_with = CameraBackendError('no OpenCV device')

    with pytest.raises(CameraBackendError) as error:
        _build(camera_settings=CameraSettings(backend='auto'))

    assert 'OpenCV' in str(error.value) or 'camera' in str(error.value).lower()


def test_diagnostics_preserve_existing_keys(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = []
    devices = _build(camera_settings=CameraSettings(backend='opencv'))

    status = devices.get_diagnostic_status()

    assert set(status) >= {
        'camera_ok', 'camera_name', 'printer_ok', 'printer_name',
        'printer_state', 'printer_reasons', 'backend', 'model',
    }
    assert status['camera_ok'] is True


def test_close_closes_shared_camera_once(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = []

    devices = _build(camera_settings=CameraSettings(backend='opencv'))
    shared = devices._preview

    devices.close()

    assert shared.closed == 1


def test_device_capture_forwards_preserve_original_path():
    class CaptureStub:
        def __init__(self):
            self.kwargs = None

        def capture(self, output_name, **kwargs):
            self.kwargs = kwargs
            return output_name

    stub = CaptureStub()
    devices = object.__new__(device_utils.DeviceUtils)
    devices._capture = stub
    devices._zoom = (0.8, 0.5)

    devices.capture('out.jpg', aspect_ratio=1.0, preserve_original_path='raw.jpg')

    assert stub.kwargs['zoom'] == (0.8, 0.5)
    assert stub.kwargs['aspect_ratio'] == 1.0
    assert stub.kwargs['preserve_original_path'] == 'raw.jpg'


# --- explicit OpenCV/AVFoundation opening -------------------------------------


class FakeVideoCapture:
    open_ok = True
    last_args = None

    def __init__(self, *args):
        type(self).last_args = args
        self.released = False
        self.set_values = {}
        self.frame = np.full((40, 60, 3), 90, dtype=np.uint8)

    def isOpened(self):
        return type(self).open_ok

    def set(self, prop, value):
        self.set_values[prop] = value
        return True

    def get(self, prop):
        return {
            cv2.CAP_PROP_FRAME_WIDTH: 1280,
            cv2.CAP_PROP_FRAME_HEIGHT: 720,
            cv2.CAP_PROP_FPS: 30,
        }.get(prop, 0)

    def read(self):
        return True, self.frame.copy()

    def grab(self):
        return True

    def release(self):
        self.released = True


@pytest.fixture
def fake_video_capture(monkeypatch):
    FakeVideoCapture.open_ok = True
    FakeVideoCapture.last_args = None
    monkeypatch.setattr(device_utils.cv2, 'VideoCapture', FakeVideoCapture)
    return FakeVideoCapture


def test_explicit_opencv_index_uses_avfoundation_on_darwin(monkeypatch, fake_video_capture):
    monkeypatch.setattr(device_utils, '_is_darwin', lambda: True)

    camera = device_utils.Cv2Camera(5)

    assert fake_video_capture.last_args == (5, cv2.CAP_AVFOUNDATION)
    camera.close()
    assert camera._instance is None


def test_explicit_opencv_index_above_two_is_honored(fake_video_capture):
    device_utils.Cv2Camera(7)
    assert fake_video_capture.last_args[0] == 7


def test_auto_opencv_uses_default_index(fake_video_capture):
    device_utils.Cv2Camera(-1)
    assert fake_video_capture.last_args == (0, cv2.CAP_AVFOUNDATION)


def test_explicit_opencv_on_linux_keeps_default_backend(fake_video_capture, monkeypatch):
    monkeypatch.setattr(device_utils, '_is_darwin', lambda: False)

    device_utils.Cv2Camera(3)

    assert fake_video_capture.last_args == (3,)


def test_failed_opencv_handle_is_released(fake_video_capture):
    opened = []

    class ClosedCapture(FakeVideoCapture):
        def __init__(self, *args):
            super().__init__(*args)
            opened.append(self)

    fake_video_capture.open_ok = False
    fake_video_capture.last_args = None
    device_utils.cv2.VideoCapture = ClosedCapture

    with pytest.raises(CameraBackendError):
        device_utils.Cv2Camera(9)

    assert opened and opened[0].released is True


def test_opencv_negotiated_dimensions_and_fps_are_read_back(fake_video_capture):
    camera = device_utils.Cv2Camera(0)

    assert camera.get_negotiated_frame_size() == (1280, 720)
    assert camera.get_negotiated_fps() == 30
    assert camera.get_preview_fps() == 30


def test_opencv_capture_preserves_raw_frame_before_crop(tmp_path, fake_video_capture):
    camera = device_utils.Cv2Camera(0)
    output = tmp_path / 'working' / 'capture.jpg'
    original = tmp_path / 'originals' / '00.jpg'

    camera.capture(str(output), aspect_ratio=1.0,
                   preserve_original_path=str(original))

    raw = cv2.imread(str(original))
    working = cv2.imread(str(output))
    assert raw.shape[:2] == (40, 60)
    assert working.shape[:2] == (40, 40)
    camera.close()


# --- device release reporting (M2) -------------------------------------------


def test_device_close_reports_handle_released(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = []
    devices = _build(camera_settings=CameraSettings(backend='opencv'))

    assert devices.released is False
    assert devices.restart_required is False

    devices.close()

    assert devices.released is True
    assert devices.restart_required is False


def test_device_close_reports_restart_required_when_handle_is_not_released(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = []
    FakeCv2Camera.close_error = device_utils.CameraReleaseError(
        'camera is still busy in a native operation; restart required')
    devices = _build(camera_settings=CameraSettings(backend='opencv'))

    devices.close()  # best effort: must not raise

    assert devices.released is False
    assert devices.restart_required is True


def test_device_close_plain_error_is_not_a_restart_requirement(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = []
    FakeCv2Camera.close_error = RuntimeError('release bug')
    devices = _build(camera_settings=CameraSettings(backend='opencv'))

    devices.close()

    assert devices.released is False
    assert devices.restart_required is False


def test_device_restart_required_stays_sticky_after_retry(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = []
    FakeCv2Camera.close_error = device_utils.CameraReleaseError('busy')
    devices = _build(camera_settings=CameraSettings(backend='opencv'))
    devices.close()
    assert devices.restart_required is True

    FakeCv2Camera.close_error = None
    devices.close()

    assert devices.restart_required is True
    assert devices.released is False


def test_camera_release_error_is_a_camera_backend_error():
    error = device_utils.CameraReleaseError('camera busy')

    assert isinstance(error, CameraBackendError)
    assert error.restart_required is True
    assert device_utils.CameraReleaseError('x', restart_required=False).restart_required is False


def test_blank_port_duplicate_same_model_ports_resolved_by_opening(cameras, monkeypatch):
    """macOS libgphoto2 can list one Sony under several USB port aliases."""
    fake_gp, _fakes = cameras
    fake_gp.detected = [
        ('Sony ZV-E10 (Control)', 'usb:000,001'),
        ('Sony ZV-E10 (Control)', 'usb:001,001'),
    ]
    attempts = []

    class PortFlakyCamera:
        def __init__(self, dslr_liveview_params=None, dslr_capture_params=None,
                     model=None, port=None):
            attempts.append(port)
            if port == 'usb:000,001':
                raise CameraBackendError('Could not claim the USB device (-53)')
            self.model = model
            self.port = port

        def is_healthy(self):
            return True

        def close(self):
            pass

    monkeypatch.setattr(device_utils, 'Gphoto2Camera', PortFlakyCamera)
    devices = _build(camera_settings=CameraSettings(backend='auto'))

    assert attempts == ['usb:000,001', 'usb:001,001']
    assert devices._preview is devices._capture
    assert devices._port == 'usb:001,001'
    assert devices._model == 'Sony ZV-E10 (Control)'


def test_blank_port_duplicate_same_model_all_ports_fail_actionably(cameras, monkeypatch):
    fake_gp, fakes = cameras
    fake_gp.detected = [
        ('Sony ZV-E10 (Control)', 'usb:000,001'),
        ('Sony ZV-E10 (Control)', 'usb:001,001'),
    ]
    attempts = []

    class AlwaysBusyCamera:
        def __init__(self, dslr_liveview_params=None, dslr_capture_params=None,
                     model=None, port=None):
            attempts.append(port)
            raise CameraBackendError('Could not claim the USB device (-53)')

    monkeypatch.setattr(device_utils, 'Gphoto2Camera', AlwaysBusyCamera)
    with pytest.raises(CameraBackendError) as error:
        _build(camera_settings=CameraSettings(backend='auto'))

    message = str(error.value)
    assert attempts == ['usb:000,001', 'usb:001,001']
    assert 'usb:000,001' in message and 'usb:001,001' in message
    assert 'built-in webcam is not used' in message or 'never' in message.lower()
    assert fakes['cv2'].instances == []


def test_explicit_model_duplicate_ports_tries_same_model_candidates(cameras, monkeypatch):
    fake_gp, _fakes = cameras
    fake_gp.detected = [
        ('Sony ZV-E10 (Control)', 'usb:000,001'),
        ('Sony ZV-E10 (Control)', 'usb:001,001'),
    ]
    attempts = []

    class SecondPortCamera:
        def __init__(self, dslr_liveview_params=None, dslr_capture_params=None,
                     model=None, port=None):
            attempts.append(port)
            if port != 'usb:001,001':
                raise CameraBackendError('stale port alias')
            self.model = model
            self.port = port

        def is_healthy(self):
            return True

        def close(self):
            pass

    monkeypatch.setattr(device_utils, 'Gphoto2Camera', SecondPortCamera)
    devices = _build(camera_settings=CameraSettings(
        backend='gphoto2', model='Sony ZV-E10 (Control)'))
    assert devices._port == 'usb:001,001'
    assert attempts == ['usb:000,001', 'usb:001,001']


def test_stale_explicit_port_resolves_configured_model(cameras):
    """A saved USB port that no longer exists must not break a replugged camera."""
    fake_gp, fakes = cameras
    fake_gp.detected = [('Sony ZV-E10 (Control)', 'usb:000,001')]

    devices = _build(camera_settings=CameraSettings(
        backend='gphoto2', model='Sony ZV-E10 (Control)', port='usb:001,001'))

    assert devices._preview is devices._capture
    assert devices._model == 'Sony ZV-E10 (Control)'
    assert devices._port == 'usb:000,001'
    assert fakes['cv2'].instances == []


def test_stale_explicit_port_checks_all_same_model_ports(cameras, monkeypatch):
    fake_gp, fakes = cameras
    fake_gp.detected = [
        ('Sony ZV-E10 (Control)', 'usb:000,001'),
        ('Sony ZV-E10 (Control)', 'usb:001,001'),
    ]
    attempts = []

    class SecondPortCamera:
        def __init__(self, dslr_liveview_params=None, dslr_capture_params=None,
                     model=None, port=None):
            attempts.append(port)
            if port != 'usb:001,001':
                raise CameraBackendError('stale port')
            self.model = model
            self.port = port

        def is_healthy(self):
            return True

        def close(self):
            pass

    monkeypatch.setattr(device_utils, 'Gphoto2Camera', SecondPortCamera)
    devices = _build(camera_settings=CameraSettings(
        backend='gphoto2', model='Sony ZV-E10 (Control)', port='usb:009,009'))

    assert attempts == ['usb:000,001', 'usb:001,001']
    assert devices._port == 'usb:001,001'


def test_stale_port_never_substitutes_a_different_camera(cameras):
    fake_gp, fakes = cameras
    fake_gp.detected = [('Canon EOS 2000D', 'usb:000,001')]

    with pytest.raises(CameraBackendError) as error:
        _build(camera_settings=CameraSettings(
            backend='gphoto2', model='Sony ZV-E10 (Control)', port='usb:001,001'))

    assert 'Sony ZV-E10 (Control)' in str(error.value)
    assert fakes['cv2'].instances == []


def test_claim_failure_releases_macos_ptp_and_retries(cameras, monkeypatch):
    fake_gp, fakes = cameras
    fake_gp.detected = [('Sony ZV-E10 (Control)', 'usb:000,001')]
    attempts = []
    released = []

    class ClaimBlockedCamera:
        def __init__(self, dslr_liveview_params=None, dslr_capture_params=None,
                     model=None, port=None):
            attempts.append(port)
            if len(attempts) == 1:
                raise CameraBackendError('Could not claim the USB device (-53)')
            self.model = model
            self.port = port

        def is_healthy(self):
            return True

        def close(self):
            pass

    monkeypatch.setattr(device_utils, 'Gphoto2Camera', ClaimBlockedCamera)
    monkeypatch.setattr(device_utils, '_is_darwin', lambda: True)
    monkeypatch.setattr(
        device_utils.DeviceUtils, '_reclaim_macos_ptp_claim',
        lambda self: released.append(True) or True, raising=False)

    devices = _build(camera_settings=CameraSettings(
        backend='gphoto2', model='Sony ZV-E10 (Control)'), reclaim_ptp_daemon=True)

    assert attempts == ['usb:000,001', 'usb:000,001']
    assert released == [True]
    assert devices._port == 'usb:000,001'


def test_claim_recovery_is_opt_in(cameras, monkeypatch):
    fake_gp, _fakes = cameras
    fake_gp.detected = [('Sony ZV-E10 (Control)', 'usb:000,001')]
    released = []

    class ClaimBlockedCamera:
        def __init__(self, dslr_liveview_params=None, dslr_capture_params=None,
                     model=None, port=None):
            raise CameraBackendError('Could not claim the USB device (-53)')

    monkeypatch.setattr(device_utils, 'Gphoto2Camera', ClaimBlockedCamera)
    monkeypatch.setattr(device_utils, '_is_darwin', lambda: True)
    monkeypatch.setattr(
        device_utils.DeviceUtils, '_reclaim_macos_ptp_claim',
        lambda self: released.append(True) or True, raising=False)

    with pytest.raises(CameraBackendError):
        _build(camera_settings=CameraSettings(
            backend='gphoto2', model='Sony ZV-E10 (Control)'))

    assert released == []
