"""In-app camera setup preserves config and validates the selected device."""
import os

import pytest

from libs.camera_setup import read_camera_settings, save_camera_settings, validate_setup_values
from libs.camera_settings import CameraBackendError


CONFIG = """[UI]
LANGUAGE = en

[Camera]
# keep this comment
BACKEND = gphoto2
MODEL = Sony ZV-E10 (Control)
PORT =
OPENCV_INDEX = -1

[Sharing]
WEB_PORT = 5000
"""


def _write(tmp_path):
    path = tmp_path / 'config.ini'
    path.write_text(CONFIG, encoding='utf-8')
    return path


def test_read_current_camera_selection(tmp_path):
    values = read_camera_settings(_write(tmp_path))
    assert values == {'backend': 'gphoto2', 'model': 'Sony ZV-E10 (Control)',
                      'port': None, 'opencv_index': -1}


def test_save_preserves_other_sections_and_updates_only_camera(tmp_path):
    path = _write(tmp_path)
    saved = save_camera_settings(path, validate_setup_values('gphoto2', 'Sony ZV-E10 (Control)', '/dev/usb001', -1))
    assert saved['port'] == '/dev/usb001'
    text = path.read_text(encoding='utf-8')
    assert '[Sharing]\nWEB_PORT = 5000' in text
    assert '[UI]\nLANGUAGE = en' in text
    values = read_camera_settings(path)
    assert values['backend'] == 'gphoto2'
    assert values['model'] == 'Sony ZV-E10 (Control)'
    assert values['port'] == '/dev/usb001'


def test_save_preserves_advanced_camera_options(tmp_path):
    path = tmp_path / 'config.ini'
    path.write_text('[Camera]\nCAPTURE_ONLY = True\nPREVIEW_ROTATION = 90\n'
                    'FOLLOW_CAMERA_EXPOSURE = True\nRECLAIM_PTP_DAEMON = False\n')
    save_camera_settings(path, validate_setup_values('gphoto2', 'Nikon Z6'))
    assert 'CAPTURE_ONLY = True' in path.read_text()
    assert 'PREVIEW_ROTATION = 90' in path.read_text()
    assert 'RECLAIM_PTP_DAEMON = False' in path.read_text()


def test_invalid_backend_rejected_and_file_unchanged(tmp_path):
    path = _write(tmp_path)
    before = path.read_bytes()
    with pytest.raises(CameraBackendError):
        save_camera_settings(path, type('S', (), {
            'backend': 'builtin', 'model': None, 'port': None, 'opencv_index': -1})())
    assert path.read_bytes() == before


def test_invalid_index_and_negative_index(tmp_path):
    with pytest.raises(CameraBackendError):
        validate_setup_values('opencv', None, None, -2)
    with pytest.raises(CameraBackendError):
        validate_setup_values('opencv', None, None, 'abc')


def test_write_failure_preserves_original(tmp_path, monkeypatch):
    path = _write(tmp_path)
    before = path.read_bytes()

    def fail(*_args, **_kwargs):
        raise OSError('disk full')

    monkeypatch.setattr(os, 'replace', fail)
    with pytest.raises(OSError):
        save_camera_settings(path, validate_setup_values('gphoto2', 'Sony', None, -1))
    assert path.read_bytes() == before


def test_missing_camera_section_is_added_without_losing_config(tmp_path):
    path = tmp_path / 'config.ini'
    path.write_text('[Sharing]\nWEB_PORT = 5000\n', encoding='utf-8')
    save_camera_settings(path, validate_setup_values('auto', None, None, -1))
    text = path.read_text(encoding='utf-8')
    assert text.startswith('[Sharing]')
    assert '[Camera]' in text
    assert read_camera_settings(path)['backend'] == 'auto'
