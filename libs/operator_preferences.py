"""Validated operator preferences stored in the existing config.ini conventions."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

CAPTURE_MODES = ('auto', 'manual')
DEFAULT_CAPTURE_MODE = 'auto'


def read_capture_mode(config_path):
    path = Path(config_path)
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except OSError:
        return DEFAULT_CAPTURE_MODE
    section = None
    for line in lines:
        stripped = line.strip()
        if stripped.lower() == '[operator]':
            section = 'operator'
            continue
        if section == 'operator' and stripped.startswith('['):
            break
        if section == 'operator' and stripped and not stripped.startswith(('#', ';')) and '=' in stripped:
            key, value = stripped.split('=', 1)
            if key.strip().upper() == 'CAPTURE_MODE':
                value = value.strip().lower()
                return value if value in CAPTURE_MODES else DEFAULT_CAPTURE_MODE
    return DEFAULT_CAPTURE_MODE


def write_capture_mode(config_path, mode):
    mode = str(mode or '').strip().lower()
    if mode not in CAPTURE_MODES:
        raise ValueError(f'capture mode must be one of {CAPTURE_MODES}')
    path = Path(config_path)
    try:
        lines = path.read_text(encoding='utf-8').splitlines(keepends=True)
    except OSError:
        lines = []
    start = None
    end = len(lines)
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.lower() == '[operator]':
            start = index
            continue
        if start is not None and stripped.startswith('[') and stripped.endswith(']'):
            end = index
            break
    if start is None:
        if lines and not lines[-1].endswith('\n'):
            lines[-1] += '\n'
        lines.append('\n[Operator]\nCAPTURE_MODE = ' + mode + '\n')
    else:
        found = False
        for index in range(start + 1, end):
            stripped = lines[index].strip()
            if stripped and not stripped.startswith(('#', ';')) and '=' in stripped:
                key = stripped.split('=', 1)[0].strip().upper()
                if key == 'CAPTURE_MODE':
                    lines[index] = 'CAPTURE_MODE = ' + mode + '\n'
                    found = True
                    break
        if not found:
            lines.insert(start + 1, 'CAPTURE_MODE = ' + mode + '\n')
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(''.join(lines))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return mode


FRAME_KEY_PREFIX = 'FRAME_'


def _event_key(event_id):
    value = str(event_id or '').strip()
    # Event ids are hex; keep the config key portable and readable.
    safe = ''.join(ch for ch in value if ch.isalnum() or ch in ('_', '-')).upper()
    return FRAME_KEY_PREFIX + (safe or 'DEFAULT')


def _read_operator_value(config_path, key):
    path = Path(config_path)
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except OSError:
        return ''
    section = None
    for line in lines:
        stripped = line.strip()
        if stripped.lower() == '[operator]':
            section = 'operator'
            continue
        if section == 'operator' and stripped.startswith('['):
            break
        if section == 'operator' and stripped and not stripped.startswith(('#', ';')) and '=' in stripped:
            option, value = stripped.split('=', 1)
            if option.strip().upper() == key:
                return value.strip()
    return ''


def _write_operator_value(config_path, key, value):
    path = Path(config_path)
    try:
        lines = path.read_text(encoding='utf-8').splitlines(keepends=True)
    except OSError:
        lines = []
    start = None
    end = len(lines)
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.lower() == '[operator]':
            start = index
            continue
        if start is not None and stripped.startswith('[') and stripped.endswith(']'):
            end = index
            break
    new_line = f'{key} = {value}\n'
    if start is None:
        if lines and not lines[-1].endswith('\n'):
            lines[-1] += '\n'
        lines.append('\n[Operator]\n' + new_line)
    else:
        found = False
        for index in range(start + 1, end):
            stripped = lines[index].strip()
            if stripped and not stripped.startswith(('#', ';')) and '=' in stripped:
                option = stripped.split('=', 1)[0].strip().upper()
                if option == key:
                    lines[index] = new_line
                    found = True
                    break
        if not found:
            lines.insert(start + 1, new_line)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(''.join(lines))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return value


def read_frame_selection(config_path, event_id=None):
    """Frame filename last selected for this event (empty when none saved)."""
    return _read_operator_value(config_path, _event_key(event_id))


def write_frame_selection(config_path, event_id, filename):
    value = str(filename or '').strip()
    return _write_operator_value(config_path, _event_key(event_id), value)
