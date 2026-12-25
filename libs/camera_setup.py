"""In-app camera setup: read/validate/write the existing [Camera] config section.

Stdlib-only so it can be tested and used before Kivy/native camera imports. The
selection is explicit: an absent configured camera raises an actionable error and is
never replaced by the built-in webcam.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from libs.camera_settings import CameraSettings, validate_camera_settings

CAMERA_FIELDS = ('BACKEND', 'MODEL', 'PORT', 'OPENCV_INDEX', 'SERIAL', 'CAPTURE_ONLY', 'PREVIEW_ROTATION')
DEFAULT_BACKEND = 'gphoto2'


def _camera_section_bounds(lines):
    start = None
    end = len(lines)
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.lower() == '[camera]':
            start = index
            continue
        if start is not None and stripped.startswith('[') and stripped.endswith(']'):
            end = index
            break
    return start, end


def read_camera_settings(config_path):
    """Read the current [Camera] values without importing a camera library."""
    path = Path(config_path)
    values = {}
    try:
        lines = path.read_text(encoding='utf-8').splitlines(keepends=True)
    except OSError:
        lines = []
    start, end = _camera_section_bounds(lines)
    if start is not None:
        for line in lines[start + 1:end]:
            stripped = line.strip()
            if not stripped or stripped.startswith(('#', ';')) or '=' not in stripped:
                continue
            key, value = stripped.split('=', 1)
            key = key.strip().upper()
            if key in CAMERA_FIELDS:
                values[key] = value.strip()
    backend = (values.get('BACKEND') or DEFAULT_BACKEND).lower()
    model = values.get('MODEL') or None
    port = values.get('PORT') or None
    try:
        opencv_index = int(values.get('OPENCV_INDEX') or -1)
    except ValueError:
        opencv_index = -1
    serial = values.get('SERIAL') or ''
    capture_only = (values.get('CAPTURE_ONLY') or '').lower() in ('1', 'true', 'yes', 'on')
    try:
        preview_rotation = int(values.get('PREVIEW_ROTATION') or 0)
    except ValueError:
        preview_rotation = 0
    return {
        'backend': backend,
        'model': model,
        'port': port,
        'opencv_index': opencv_index,
        'serial': serial,
        'capture_only': capture_only,
        'preview_rotation': preview_rotation,
    }


def _format_value(value):
    return '' if value is None else str(value).strip()


def _serialize_camera_section(settings):
    return [
        '[Camera]\n',
        '# Use auto for tethered cameras or opencv for a webcam or capture card.\n',
        f'BACKEND = {_format_value(settings.backend)}\n',
        '# Optional libgphoto2 model, e.g. "Sony ILCE-7M4" or "Sony ZV-E1". Leave empty to use the only camera.\n',
        f'MODEL = {_format_value(settings.model)}\n',
        '# Optional libgphoto2 USB port. Leave empty: a replugged camera may appear on a new port.\n',
        f'PORT = {_format_value(settings.port)}\n',
        f'SERIAL = {_format_value(settings.serial)}\n',
        '# OpenCV/AVFoundation device index for explicit webcam mode (-1 = automatic).\n',
        f'OPENCV_INDEX = {int(settings.opencv_index)}\n',
    ]


def validate_setup_values(backend, model=None, port=None, opencv_index=-1):
    """Validate UI values and return a frozen CameraSettings; raises CameraBackendError."""
    return validate_camera_settings(CameraSettings(
        backend=(backend or DEFAULT_BACKEND).strip().lower(),
        model=model,
        port=port,
        opencv_index=opencv_index,
    ))


def save_camera_settings(config_path, settings):
    """Atomically rewrite only the [Camera] section, preserving other sections/comments.

    The original file is left untouched on any validation/write failure. The returned
    dict is the normalized selection that should be applied at runtime.
    """
    settings = validate_camera_settings(settings)
    path = Path(config_path)
    try:
        original = path.read_text(encoding='utf-8')
    except FileNotFoundError:
        original = ''
    lines = original.splitlines(keepends=True)
    start, end = _camera_section_bounds(lines)
    replacement = _serialize_camera_section(settings)
    if start is None:
        if lines and not lines[-1].endswith('\n'):
            lines[-1] += '\n'
        lines.append('\n')
        lines.extend(replacement)
    else:
        for line in lines[start + 1:end]:
            key, separator, _ = line.partition('=')
            if separator and key.strip().upper() not in (*CAMERA_FIELDS, 'SERIAL'):
                if key.strip().upper() == 'CAPTURE_ONLY' and settings.backend == 'opencv':
                    replacement.append('CAPTURE_ONLY = False\n')
                else:
                    replacement.append(line.rstrip('\r\n') + '\n')
        lines = lines[:start] + replacement + lines[end:]
    new_text = ''.join(lines)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(new_text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return {
        'backend': settings.backend,
        'model': settings.model,
        'port': settings.port,
        'opencv_index': settings.opencv_index,
    }
