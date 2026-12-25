"""Small, comment-preserving operator display preferences.

Only two hand-edited values live here: the operator theme and whether the
window starts fullscreen.  The rest of config.ini is left byte-for-byte alone
so comments and ordering survive a save.
"""

from __future__ import annotations

import os
import re

from libs import app_paths

THEMES = (
    'studio_stone', 'archival_print', 'darkroom_olive', 'smoked_graphite',
    'light', 'dark', 'obsidian', 'midnight', 'espresso', 'daylight',
)
_HEX_COLOR_RE = re.compile(r'^#[0-9a-fA-F]{6}$')


def _path():
    return app_paths.config_path()


def _read_text():
    path = _path()
    try:
        return path.read_text(encoding='utf-8')
    except OSError:
        return ''


def _find_section(lines, section):
    header = f'[{section}]'
    start = None
    for index, line in enumerate(lines):
        if line.strip() == header:
            start = index
            break
    if start is None:
        return None, None
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if lines[index].strip().startswith('[') and lines[index].strip().endswith(']'):
            end = index
            break
    return start, end


def _parse_key_value(line):
    stripped = line.strip()
    if not stripped or stripped.startswith('#') or stripped.startswith(';'):
        return None, None
    if '=' not in stripped:
        return None, None
    name, raw_val = stripped.split('=', 1)
    # Strip inline comments preceded by whitespace, but preserve hex colors like #E5A93B.
    val = re.sub(r'\s+#(?!([0-9a-fA-F]{6})\b).*$', '', raw_val).strip()
    return name.strip(), val


def _get(section, key, default):
    lines = _read_text().splitlines()
    start, end = _find_section(lines, section)
    if start is None:
        return default
    for line in lines[start + 1:end]:
        name, value = _parse_key_value(line)
        if name is not None and name.upper() == key.upper():
            return value if value else default
    return default


def _set(section, key, value):
    path = _path()
    lines = _read_text().splitlines()
    start, end = _find_section(lines, section)
    replacement = f'{key} = {value}'
    if start is None:
        if lines and lines[-1].strip():
            lines.append('')
        lines.extend([f'[{section}]', replacement])
    else:
        replaced = False
        for index in range(start + 1, end):
            name, _value = _parse_key_value(lines[index])
            if name is not None and name.upper() == key.upper():
                lines[index] = replacement
                replaced = True
                break
        if not replaced:
            insert_at = end
            while insert_at > start + 1 and not lines[insert_at - 1].strip():
                insert_at -= 1
            lines.insert(insert_at, replacement)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        return True
    except OSError:
        return False


def theme():
    override = os.environ.get('INFIBOOTH_THEME', '').strip().lower()
    if override in THEMES:
        return override
    value = _get('Operator', 'THEME', 'studio_stone').strip().lower()
    return value if value in THEMES else 'studio_stone'


def set_theme(value):
    value = str(value or '').strip().lower()
    if value not in THEMES:
        return False
    return _set('Operator', 'THEME', value)


def accent():
    override = os.environ.get('INFIBOOTH_ACCENT', '').strip()
    if _HEX_COLOR_RE.match(override):
        return override.upper()
    value = _get('Operator', 'ACCENT', '').strip()
    return value.upper() if _HEX_COLOR_RE.match(value) else ''


def set_accent(value):
    raw = str(value or '').strip()
    if raw == '':
        return _set('Operator', 'ACCENT', '')
    if not _HEX_COLOR_RE.match(raw):
        return False
    return _set('Operator', 'ACCENT', raw.upper())


def fullscreen():
    # A brand-new config starts windowed; the legacy key is honoured when set.
    value = _get('Global', 'FULLSCREEN', 'True').strip().lower()
    return value in ('1', 'true', 'yes', 'on')


def set_fullscreen(value):
    return _set('Global', 'FULLSCREEN', 'True' if bool(value) else 'False')
