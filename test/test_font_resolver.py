"""Tests for ``libs.font_resolver``: bundled fonts, aliases, installed fallbacks.

The renderer contract (docs/contracts/LAYOUT-V3.md section 2) requires that a
bundled default font always works with no network access, that installed-font
references are resolved when available, and that a missing installed font
produces an explicit bundled fallback plus a visible warning instead of a silent
proof/export divergence.
"""

import os
import shutil

import pytest
from PIL import ImageFont

from libs import font_resolver
from libs.font_resolver import FontResolution, bundled_font_names, resolve_font


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONTS_DIR = os.path.join(REPO_ROOT, 'assets', 'fonts')


def _font_mask_ink(path, character, size=48):
    """Return the rendered pixel mask for one character (L mode)."""
    font = ImageFont.truetype(path, size)
    mask = font.getmask(character, mode='L')
    return bytes(mask), mask.size


def _missing_glyph_mask_ink(path, size=48):
    """Mask of a non-character guaranteed to be missing from normal fonts."""
    font = ImageFont.truetype(path, size)
    mask = font.getmask('\U0010fffd', mode='L')
    return bytes(mask), mask.size


# ---------------------------------------------------------------------------
# Bundled font discovery / defaults
# ---------------------------------------------------------------------------

def test_bundled_font_names_are_available():
    names = bundled_font_names()
    assert isinstance(names, list)
    assert names, 'at least one bundled font must be advertised'
    assert 'Montserrat' in names
    # Every advertised bundled font must actually resolve for plain/bold.
    for name in names:
        regular = resolve_font(name)
        assert os.path.isfile(regular.path), regular.path
        assert regular.bundled is True
        assert regular.warnings == ()
        bold = resolve_font(name, bold=True)
        assert os.path.isfile(bold.path), bold.path


def test_default_and_aliases_use_bundled_montserrat():
    default = resolve_font(None)
    assert default.bundled is True
    assert default.path.endswith('Montserrat-Regular.ttf')
    assert default.size_scaler == 1.0

    for alias in ('Montserrat', 'montserrat', 'Monserrat', 'sans', 'Sans-Serif', 'DEFAULT'):
        resolved = resolve_font(alias)
        assert resolved.path.endswith('Montserrat-Regular.ttf'), (alias, resolved)
        assert resolved.bundled is True
        assert resolved.warnings == (), (alias, resolved.warnings)


def test_bundled_bold_uses_semibold_face_without_warning():
    resolved = resolve_font('Montserrat', bold=True)
    assert resolved.path.endswith('Montserrat-SemiBold.ttf')
    assert resolved.bold is True
    assert resolved.synthetic_bold is False
    assert resolved.warnings == ()


def test_bundled_italic_is_synthesized_with_visible_warning():
    resolved = resolve_font('Montserrat', italic=True)
    assert resolved.path.endswith('Montserrat-Regular.ttf')
    assert resolved.italic is True
    assert resolved.synthetic_italic is True
    assert any('italic' in warning.lower() for warning in resolved.warnings)

    bold_italic = resolve_font('Montserrat', bold=True, italic=True)
    assert bold_italic.path.endswith('Montserrat-SemiBold.ttf')
    assert bold_italic.synthetic_italic is True
    assert bold_italic.warnings


# ---------------------------------------------------------------------------
# Missing installed fonts fall back to the bundled font, visibly
# ---------------------------------------------------------------------------

def test_missing_installed_font_falls_back_with_warning():
    missing = 'Definitely-Not-Installed Font 12345'
    resolved = resolve_font(missing)
    assert resolved.bundled is True
    assert resolved.path.endswith('Montserrat-Regular.ttf')
    assert resolved.warnings
    assert missing in '; '.join(resolved.warnings)

    fallback_bold = resolve_font(missing, bold=True)
    assert fallback_bold.path.endswith('Montserrat-SemiBold.ttf')
    assert fallback_bold.warnings


def test_blank_and_non_string_names_do_not_raise():
    for value in ('', '   ', 123, object()):
        resolved = resolve_font(value)
        assert os.path.isfile(resolved.path)
        assert resolved.bundled is True


def test_resolution_result_is_immutable_and_repeatable():
    first = resolve_font('Montserrat')
    second = resolve_font('Montserrat')
    assert first == second
    assert isinstance(first, FontResolution)
    path, scaler, warnings = first.path, first.size_scaler, first.warnings
    assert path and scaler > 0
    assert isinstance(warnings, tuple)


# ---------------------------------------------------------------------------
# Installed fonts (hermetic: a private font directory built from a repo font)
# ---------------------------------------------------------------------------

@pytest.fixture()
def private_font_dir(tmp_path, monkeypatch):
    """A temporary "installed fonts" directory with one known family.

    ``hugeicons.ttf`` is an ordinary TrueType file with an embedded family name
    (``hgi-stroke-rounded``); copying it here exercises real FreeType metadata
    lookup without depending on the host's installed fonts.  It has one face
    only, which also lets tests cover missing bold/italic variants.
    """
    font_dir = tmp_path / 'fonts'
    font_dir.mkdir()
    shutil.copy(os.path.join(FONTS_DIR, 'hugeicons.ttf'), font_dir / 'icon-font.ttf')
    monkeypatch.setattr(font_resolver, 'INSTALLED_FONT_DIRS', (str(font_dir),))
    font_resolver.reset_font_cache()
    yield str(font_dir)
    font_resolver.reset_font_cache()


def test_installed_font_is_resolved_by_family_name(private_font_dir):
    resolved = resolve_font('hgi-stroke-rounded')
    assert resolved.bundled is False
    assert os.path.isfile(resolved.path)
    assert os.path.dirname(resolved.path) == private_font_dir
    assert resolved.warnings == ()
    assert resolved.size_scaler == 1.0


def test_installed_font_missing_bold_is_synthesized_with_warning(private_font_dir):
    resolved = resolve_font('hgi-stroke-rounded', bold=True)
    assert os.path.dirname(resolved.path) == private_font_dir
    assert resolved.synthetic_bold is True
    assert any('bold' in warning.lower() for warning in resolved.warnings)


def test_installed_font_missing_italic_is_synthesized_with_warning(private_font_dir):
    resolved = resolve_font('hgi-stroke-rounded', italic=True)
    assert os.path.dirname(resolved.path) == private_font_dir
    assert resolved.synthetic_italic is True
    assert any('italic' in warning.lower() for warning in resolved.warnings)


def test_font_cache_is_reused(private_font_dir):
    first = resolve_font('hgi-stroke-rounded')
    second = resolve_font('hgi-stroke-rounded')
    assert first == second


# ---------------------------------------------------------------------------
# Unicode / Indonesian text coverage of the bundled default font
# ---------------------------------------------------------------------------

def test_bundled_font_covers_indonesian_and_common_unicode():
    """Every character in a realistic Indonesian/UI sample has real glyphs."""
    path = resolve_font('Montserrat').path
    notdef, _ = _missing_glyph_mask_ink(path)
    sample = (
        'Selamat datang di InfiBooth! '
        'Silakan pilih acara, atur foto, lalu cetak. '
        'Café naïve déjà-vu — “terima kasih” • ½ × ± °'
    )
    missing = []
    for character in sorted(set(sample)):
        if character.isspace():
            continue
        mask, size = _font_mask_ink(path, character)
        if size == (0, 0) or not any(mask) or mask == notdef:
            missing.append(character)
    assert missing == [], f'bundled Montserrat lacks glyphs: {missing!r}'


def test_no_network_or_download_dependencies():
    """The resolver must never rely on downloads: stdlib file access only."""
    with open(os.path.join(REPO_ROOT, 'libs', 'font_resolver.py'), encoding='utf-8') as handle:
        source = handle.read()
    for forbidden in ('urllib', 'requests', 'http.client', 'socket'):
        assert forbidden not in source
