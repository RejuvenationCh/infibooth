"""Tests for explicit camera selection settings (no hardware access)."""

import dataclasses
import sys
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).resolve().parents[1]))

from libs.camera_settings import (
    BACKENDS,
    CameraBackendError,
    CameraSettings,
    validate_camera_settings,
)


def test_camera_settings_defaults_are_auto():
    settings = CameraSettings()

    assert settings.backend == 'auto'
    assert settings.model is None
    assert settings.port is None
    assert settings.opencv_index == -1


def test_camera_settings_are_immutable():
    settings = CameraSettings()

    with pytest.raises(dataclasses.FrozenInstanceError):
        settings.backend = 'opencv'


def test_validate_normalizes_backend_and_empty_selection():
    settings = validate_camera_settings(
        CameraSettings(backend=' OpenCV ', model='  ', port='', opencv_index=3)
    )

    assert settings.backend == 'opencv'
    assert settings.model is None
    assert settings.port is None
    assert settings.opencv_index == 3


def test_validate_preserves_model_and_port():
    settings = validate_camera_settings(
        CameraSettings(backend='gphoto2', model='Sony ZV-E10 (Control)', port='usb:001,004')
    )

    assert settings.model == 'Sony ZV-E10 (Control)'
    assert settings.port == 'usb:001,004'


def test_validate_rejects_unknown_backend():
    with pytest.raises(CameraBackendError) as error:
        validate_camera_settings(CameraSettings(backend='magic'))

    assert 'magic' in str(error.value)


def test_validate_rejects_unknown_backend_even_when_unavailable():
    # Unknown names are configuration errors, not "not installed" errors.
    with pytest.raises(CameraBackendError):
        validate_camera_settings(CameraSettings(backend='magic'), available_backends=BACKENDS)


@pytest.mark.parametrize('index', [-2, -100])
def test_validate_rejects_opencv_index_below_minus_one(index):
    with pytest.raises(CameraBackendError):
        validate_camera_settings(CameraSettings(backend='opencv', opencv_index=index))


def test_validate_rejects_backend_missing_from_available_list():
    with pytest.raises(CameraBackendError) as error:
        validate_camera_settings(
            CameraSettings(backend='picamera2'),
            available_backends=('auto', 'gphoto2', 'opencv'),
        )

    assert 'picamera2' in str(error.value)


def test_validate_none_settings_returns_auto_defaults():
    assert validate_camera_settings(None) == CameraSettings()


# --- capability-safe per-setting application (Sony/Canon/Nikon fixtures) -----

import cv2
import numpy as np

import libs.device_utils as device_utils


class FakeNode:
    def __init__(self, name, value, choices=(), readonly=False):
        self.name = name
        self.value = value
        self.choices = tuple(choices)
        self.readonly = readonly
        self.set_values = []

    def get_value(self):
        return self.value

    def set_value(self, value):
        self.value = value
        self.set_values.append(value)

    def get_choices(self):
        return tuple(self.choices)

    def is_readonly(self):
        return self.readonly


class FakeConfig:
    def __init__(self, nodes):
        self.nodes = dict(nodes)

    def get_path(self, path):
        return self.nodes.get(path)


class FakeCapturedFile:
    def __init__(self, data):
        self.data = data
        self.released = False

    def get_data(self, auto_clean=True):
        data = bytes(self.data)
        self.released = True
        return data


class FakeAdapterCamera:
    def __init__(self, config, jpeg_bytes=None):
        self.config = config
        self.jpeg_bytes = jpeg_bytes
        self.commits = 0
        self.closed = 0
        self.config_error = None

    def get_config(self):
        if self.config_error is not None:
            raise self.config_error
        return self.config

    def commit_config(self, config):
        self.commits += 1
        if self.commit_error is not None:
            raise self.commit_error

    commit_error = None

    def capture_image(self):
        return FakeCapturedFile(self.jpeg_bytes)

    def capture_preview(self):
        return FakeCapturedFile(self.jpeg_bytes)

    def close(self):
        self.closed += 1


class FakeAdapterModule:
    class libgphoto2error(RuntimeError):
        pass

    class GPhoto2DependencyError(RuntimeError):
        pass

    def __init__(self, adapter_camera):
        self._camera = adapter_camera
        self.selection = None

    def binding_available(self):
        return True

    def dependency_error(self):
        return None

    def camera(self, model=None, port=None):
        self.selection = (model, port)
        return self._camera


def _jpeg_bytes():
    ok, encoded = cv2.imencode('.jpg', np.full((36, 48, 3), 100, dtype=np.uint8))
    assert ok
    return encoded.tobytes()


def _node(path, name, value, choices=(), readonly=False):
    return path, FakeNode(name, value, choices=choices, readonly=readonly)


def _config(manufacturer='Sony Corporation', overrides=None, removed=()):
    nodes = dict([
        _node('/main/status/manufacturer', 'manufacturer', manufacturer),
        _node('/main/capturesettings/expprogram', 'expprogram', 'M',
              choices=('M', 'S', 'A', 'P')),
        _node('/main/capturesettings/autoexposuremode', 'autoexposuremode', 'Manual',
              choices=('Manual', 'TV', 'AV', 'P')),
        _node('/main/capturesettings/shutterspeed', 'shutterspeed', '1/125',
              choices=('1/125', '1/250', '1/500')),
        _node('/main/capturesettings/f-number', 'f-number', 'f/4',
              choices=('f/2.8', 'f/4', 'f/8')),
        _node('/main/capturesettings/aperture', 'aperture', '4',
              choices=('2.8', '4', '8')),
        _node('/main/capturesettings/focusmode', 'focusmode', 'AF-S',
              choices=('AF-S', 'AF-C', 'MF')),
        _node('/main/imgsettings/iso', 'iso', '100',
              choices=('100', '200', '400')),
    ])
    if overrides:
        for path, updates in overrides.items():
            node = nodes[path]
            for name, value in updates.items():
                setattr(node, name, value)
    for path in removed:
        nodes.pop(path, None)
    return FakeConfig(nodes)


def _build_camera(monkeypatch, config, jpeg_bytes=None, **kwargs):
    adapter_camera = FakeAdapterCamera(config, jpeg_bytes or _jpeg_bytes())
    adapter = FakeAdapterModule(adapter_camera)
    monkeypatch.setattr(device_utils, 'gp', adapter)
    camera = device_utils.Gphoto2Camera(**kwargs)
    return camera, adapter_camera, adapter


def test_sony_capture_settings_apply_once_and_commit_once(monkeypatch, tmp_path):
    config = _config()
    camera, adapter_camera, adapter = _build_camera(
        monkeypatch, config,
        dslr_capture_params={
            'SHUTTERSPEED': '1/250', 'APERTURE': 'f/2.8', 'ISO': '400'})

    camera.capture(str(tmp_path / 'out.jpg'))

    assert config.get_path('/main/capturesettings/shutterspeed').value == '1/250'
    assert config.get_path('/main/capturesettings/f-number').value == 'f/2.8'
    assert config.get_path('/main/imgsettings/iso').value == '400'
    assert adapter_camera.commits == 1
    assert camera.setting_diagnostics == []


def test_missing_widget_reports_diagnostic_but_other_settings_apply(monkeypatch, tmp_path):
    config = _config(removed=('/main/imgsettings/iso',))
    camera, adapter_camera, adapter = _build_camera(
        monkeypatch, config,
        dslr_capture_params={'SHUTTERSPEED': '1/250', 'ISO': '400'})

    camera.capture(str(tmp_path / 'out.jpg'))

    assert config.get_path('/main/capturesettings/shutterspeed').value == '1/250'
    assert adapter_camera.commits == 1
    assert any('ISO' in message and 'not supported' in message
               for message in camera.setting_diagnostics)


def test_readonly_widget_reports_diagnostic_and_is_not_written(monkeypatch, tmp_path):
    config = _config(overrides={
        '/main/capturesettings/focusmode': {'readonly': True}})
    camera, adapter_camera, adapter = _build_camera(
        monkeypatch, config,
        dslr_capture_params={'FOCUSMODE': 'AF-C', 'ISO': '200'})

    camera.capture(str(tmp_path / 'out.jpg'))

    focusmode = config.get_path('/main/capturesettings/focusmode')
    assert focusmode.set_values == []
    assert config.get_path('/main/imgsettings/iso').value == '200'
    assert any('FOCUSMODE' in message and 'read-only' in message
               for message in camera.setting_diagnostics)


def test_canon_focus_value_is_not_forced_onto_sony(monkeypatch, tmp_path):
    config = _config()
    camera, adapter_camera, adapter = _build_camera(
        monkeypatch, config, dslr_capture_params={'FOCUSMODE': 'One Shot'})

    camera.capture(str(tmp_path / 'out.jpg'))

    focusmode = config.get_path('/main/capturesettings/focusmode')
    assert focusmode.set_values == []
    assert any('FOCUSMODE' in message and 'not an allowed choice' in message
               for message in camera.setting_diagnostics)
    assert camera.setting_diagnostics


def test_exposure_mode_gate_skips_dependent_setting(monkeypatch, tmp_path):
    config = _config(overrides={
        '/main/capturesettings/expprogram': {'value': 'P'}})
    camera, adapter_camera, adapter = _build_camera(
        monkeypatch, config,
        dslr_capture_params={'SHUTTERSPEED': '1/250', 'ISO': '200'})

    camera.capture(str(tmp_path / 'out.jpg'))

    shutterspeed = config.get_path('/main/capturesettings/shutterspeed')
    assert shutterspeed.set_values == []
    assert config.get_path('/main/imgsettings/iso').value == '200'
    assert any('SHUTTERSPEED' in message and 'exposure mode' in message
               for message in camera.setting_diagnostics)


def test_missing_exposure_mode_widget_skips_setting(monkeypatch, tmp_path):
    config = _config(removed=('/main/capturesettings/expprogram',))
    camera, adapter_camera, adapter = _build_camera(
        monkeypatch, config, dslr_capture_params={'SHUTTERSPEED': '1/250'})

    camera.capture(str(tmp_path / 'out.jpg'))

    assert config.get_path('/main/capturesettings/shutterspeed').set_values == []
    assert any('exposure mode setting is missing' in message
               for message in camera.setting_diagnostics)


def test_empty_parameters_leave_settings_unchanged_and_do_not_commit(monkeypatch, tmp_path):
    config = _config()
    camera, adapter_camera, adapter = _build_camera(
        monkeypatch, config, dslr_capture_params={})

    assert camera._apply_parameters({}) == []
    camera.capture(str(tmp_path / 'out.jpg'))

    assert adapter_camera.commits == 0
    assert config.get_path('/main/capturesettings/shutterspeed').set_values == []


def test_canon_settings_use_its_own_widget_paths_and_values(monkeypatch, tmp_path):
    config = _config(manufacturer='Canon Inc.', overrides={
        '/main/capturesettings/aperture': {'choices': ('2.8', '4', '8', '13')},
        '/main/capturesettings/focusmode': {
            'choices': ('One Shot', 'AI Servo', 'Manual Focus')},
    })
    camera, adapter_camera, adapter = _build_camera(
        monkeypatch, config,
        dslr_capture_params={
            'SHUTTERSPEED': '1/250', 'APERTURE': '13',
            'FOCUSMODE': 'One Shot', 'ISO': '200'})

    camera.capture(str(tmp_path / 'out.jpg'))

    assert config.get_path('/main/capturesettings/shutterspeed').value == '1/250'
    assert config.get_path('/main/capturesettings/aperture').value == '13'
    assert config.get_path('/main/capturesettings/focusmode').value == 'One Shot'
    assert config.get_path('/main/imgsettings/iso').value == '200'
    assert adapter_camera.commits == 1


def test_nikon_aperture_is_normalized(monkeypatch, tmp_path):
    config = _config(manufacturer='Nikon Corporation')
    camera, adapter_camera, adapter = _build_camera(
        monkeypatch, config, dslr_capture_params={'APERTURE': '2.8'})

    camera.capture(str(tmp_path / 'out.jpg'))

    assert config.get_path('/main/capturesettings/f-number').value == 'f/2.8'
    assert adapter_camera.commits == 1


def test_unsupported_manufacturer_leaves_settings_unchanged(monkeypatch, tmp_path):
    config = _config(manufacturer='Fujifilm')
    camera, adapter_camera, adapter = _build_camera(
        monkeypatch, config, dslr_capture_params={'ISO': '200'})

    camera.capture(str(tmp_path / 'out.jpg'))

    assert adapter_camera.commits == 0
    assert any('unsupported camera manufacturer' in message
               for message in camera.setting_diagnostics)


def test_commit_failure_is_a_diagnostic_and_capture_proceeds(monkeypatch, tmp_path):
    config = _config()
    adapter_camera = FakeAdapterCamera(config, _jpeg_bytes())
    adapter_camera.commit_error = RuntimeError('USB write failed')
    adapter = FakeAdapterModule(adapter_camera)
    monkeypatch.setattr(device_utils, 'gp', adapter)
    camera = device_utils.Gphoto2Camera(
        dslr_capture_params={'ISO': '200'})
    output = tmp_path / 'out.jpg'

    camera.capture(str(output))

    assert output.is_file()
    assert any('commit_config' in message
               for message in camera.setting_diagnostics)


def test_config_unavailable_does_not_block_camera_construction(monkeypatch, tmp_path):
    config = _config()
    adapter_camera = FakeAdapterCamera(config, _jpeg_bytes())
    adapter_camera.config_error = RuntimeError('camera busy')
    adapter = FakeAdapterModule(adapter_camera)
    monkeypatch.setattr(device_utils, 'gp', adapter)

    camera = device_utils.Gphoto2Camera(dslr_liveview_params={'ISO': '100'})

    assert any('camera config unavailable' in message
               for message in camera.setting_diagnostics)
    assert camera.is_healthy() is True


def test_raw_only_transfer_raises_specific_jpeg_error(monkeypatch, tmp_path):
    config = _config()
    camera, adapter_camera, adapter = _build_camera(
        monkeypatch, config, jpeg_bytes=b'II*\x00raw-sensor-data')
    output = tmp_path / 'out.jpg'
    original = tmp_path / 'originals' / '00.jpg'

    with pytest.raises(CameraBackendError) as error:
        camera.capture(str(output), preserve_original_path=str(original))

    message = str(error.value)
    assert 'JPEG' in message
    assert 'RAW' in message
    assert not output.exists()
    assert not original.exists()


def test_corrupt_preview_data_is_skipped_not_published(monkeypatch):
    config = _config()
    adapter_camera = FakeAdapterCamera(config, b'not-an-image')
    adapter = FakeAdapterModule(adapter_camera)
    monkeypatch.setattr(device_utils, 'gp', adapter)
    camera = device_utils.Gphoto2Camera()
    camera._preview_fps = 100

    camera.get_preview()
    for _ in range(100):
        if camera._preview_failures:
            break
        import time
        time.sleep(0.01)

    assert camera._preview_failures > 0
    assert camera.get_preview() is None
    camera._preview_stop = True


def test_validate_treats_port_placeholders_as_automatic():
    for placeholder in ('0', 'auto', 'none', 'default', 'null', ' 0 '):
        settings = validate_camera_settings(CameraSettings(
            backend='gphoto2', model='Sony ZV-E10 (Control)', port=placeholder))
        assert settings.port is None, placeholder
