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
