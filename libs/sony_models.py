"""Camera model matching used by gPhoto2 candidate selection.

The camera is still opened with the exact model string reported by gPhoto2.
This module only decides whether a configured model names a detected camera.
It deliberately does not contain a model whitelist.
"""
from __future__ import annotations

import re

_CONTROL_SUFFIX = re.compile(
    r"\s*\((?:pc\s+control|control|ptp)\)\s*$", re.IGNORECASE)
_GENERIC = {'sony', 'sony camera', 'any sony'}
_SONY_PREFIXES = ('sony', 'ilce-', 'zv-', 'dsc-', 'alpha ')


def normalize_model_name(value: str | None) -> str:
    """Lowercase, collapse whitespace, and drop transport suffixes."""
    if value is None:
        return ''
    text = ' '.join(str(value).strip().lower().split())
    previous = None
    while text and text != previous:
        previous = text
        text = _CONTROL_SUFFIX.sub('', text).strip()
    if text.startswith('fuji fujifilm '):
        return text.removeprefix('fuji ')
    return text


def is_sony_model(value: str | None) -> bool:
    text = normalize_model_name(value)
    return bool(text) and text.startswith(_SONY_PREFIXES)


def camera_model_matches(configured: str | None, detected: str | None) -> bool:
    """Whether a configured value names the detected camera.

    Empty configuration and generic Sony values match any Sony candidate.
    Otherwise the normalized base names must be equal; this preserves the
    distinction between e.g. ILCE-7M4 and ILCE-7M4A.
    """
    configured_text = normalize_model_name(configured)
    detected_text = normalize_model_name(detected)
    if not detected_text:
        return False
    if not configured_text:
        return True
    if configured_text in _GENERIC:
        return is_sony_model(detected_text)
    aliases = {
        'sony a7c': 'sony ilce-7c',
        'sony a7 ii': 'sony ilce-7m2',
        'ilce-7m2': 'sony ilce-7m2',
        'ilce-7c': 'sony ilce-7c',
        'nikon d850': 'nikon dsc d850',
        'om system om-1': 'olympus om-1',
    }
    return aliases.get(configured_text, configured_text) == aliases.get(detected_text, detected_text)
