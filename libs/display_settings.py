"""Small, comment-preserving operator display preferences.

Only two hand-edited values live here: the operator theme and whether the
window starts fullscreen.  The rest of config.ini is left byte-for-byte alone
so comments and ordering survive a save.
"""

from __future__ import annotations

import os

from libs import app_paths

THEMES = ('light', 'dark')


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


def _get(section, key, default):
    lines = _read_text().splitlines()
    start, end = _find_section(lines, section)
    if start is None:
        return default
    for line in lines[start + 1:end]:
        compact = line.split('#', 1)[0].strip()
        if '=' not in compact:
            continue
        name, value = compact.split('=', 1)
        if name.strip().upper() == key.upper():
            value = value.strip()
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
            compact = lines[index].split('#', 1)[0].strip()
            if '=' not in compact:
                continue
            name, _value = compact.split('=', 1)
            if name.strip().upper() == key.upper():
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
    value = _get('Operator', 'THEME', 'dark').strip().lower()
    return value if value in THEMES else 'dark'


def set_theme(value):
    value = str(value or '').strip().lower()
    if value not in THEMES:
        return False
    return _set('Operator', 'THEME', value)


def fullscreen():
    # A brand-new config starts windowed; the legacy key is honoured when set.
    value = _get('Global', 'FULLSCREEN', 'True').strip().lower()
    return value in ('1', 'true', 'yes', 'on')


def set_fullscreen(value):
    return _set('Global', 'FULLSCREEN', 'True' if bool(value) else 'False')
