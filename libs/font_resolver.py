"""Font resolution for the layered renderer.

The renderer contract (``docs/contracts/LAYOUT-V3.md`` section 2) requires:

* a bundled default font that always works, so proof and packaged export never
  disagree because a host font is missing;
* aliases for the bundled font family;
* resolution of installed macOS fonts when a document references one, with an
  explicit bundled fallback and a *visible warning* when that reference cannot be
  honoured (never a silent substitution);
* no downloads and no network access, ever.

The bundled family is Montserrat (``assets/fonts/Montserrat-Regular.ttf`` and
``Montserrat-SemiBold.ttf``).  Bold lookups select the bundled SemiBold face;
italic is synthesised by the renderer (there is no bundled italic face), and the
resolution says so through ``synthetic_italic`` plus a warning.

``FontResolution.path`` is the absolute font file to load with Pillow,
``size_scaler`` is a multiplier the renderer applies to the document font size
(1.0 for every face today; reserved for faces whose design metrics would
otherwise be noticeably off), and ``warnings`` is an immutable tuple of
human-readable messages.  Extra attributes are advisory for the renderer.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass

from PIL import ImageFont

try:  # Kivy is present in the app; tests run without a Kivy window.
    from kivy.logger import Logger
except Exception:  # pragma: no cover - defensive for tooling without Kivy
    import logging

    Logger = logging.getLogger(__name__)


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUNDLED_FONT_DIR = os.path.join(REPO_ROOT, 'assets', 'fonts')

#: Directories scanned, lazily, when a document references an installed font.
INSTALLED_FONT_DIRS = (
    '/System/Library/Fonts',
    '/System/Library/Fonts/Supplemental',
    '/Library/Fonts',
    os.path.expanduser('~/Library/Fonts'),
    '/Network/Library/Fonts',
)

_FONT_EXTENSIONS = ('.ttf', '.otf', '.ttc')

#: Bundled families and their faces.  ``None`` means "not bundled".
BUNDLED_FAMILIES = {
    'Montserrat': {
        'regular': 'Montserrat-Regular.ttf',
        'bold': 'Montserrat-SemiBold.ttf',
        'italic': None,
        'bold_italic': None,
    },
}

#: Generic names that mean "the bundled default" (CSS-like conveniences).
_BUNDLED_ALIASES = {
    '': 'Montserrat',
    'default': 'Montserrat',
    'sans': 'Montserrat',
    'sans serif': 'Montserrat',
    'sans-serif': 'Montserrat',
    'system': 'Montserrat',
    'system-ui': 'Montserrat',
    'ui': 'Montserrat',
    'ui-sans-serif': 'Montserrat',
    # frequent spelling of the bundled family
    'monserrat': 'Montserrat',
}

#: Style tokens that count as a bold face; checked on FreeType style strings.
_BOLD_TOKENS = ('bold', 'black', 'heavy', 'extrabold', 'demibold')
_ITALIC_TOKENS = ('italic', 'oblique')
_REGULAR_TOKENS = ('regular', 'book', 'normal', 'roman', 'plain')

_FONT_INDEX = None
_FONT_INDEX_LOCK = threading.Lock()


@dataclass(frozen=True)
class FontResolution:
    """The face the renderer should use for one text layer."""

    path: str
    size_scaler: float = 1.0
    warnings: tuple = ()
    family: str = ''
    bold: bool = False
    italic: bool = False
    bundled: bool = False
    synthetic_bold: bool = False
    synthetic_italic: bool = False


def bundled_font_names():
    """Return the canonical names of the fonts shipped with the application."""
    return sorted(BUNDLED_FAMILIES)


def reset_font_cache():
    """Forget the cached installed-font index (used by tests and font installs)."""
    global _FONT_INDEX
    with _FONT_INDEX_LOCK:
        _FONT_INDEX = None


def _warn(message):
    Logger.warning('FontResolver: %s', message)


# ---------------------------------------------------------------------------
# Installed-font discovery
# ---------------------------------------------------------------------------

def _normalize_family(value):
    """Collapse a family/PostScript name to a comparable key."""
    text = str(value or '').strip().lower()
    for character in ('"', "'", '_'):
        text = text.replace(character, ' ')
    text = text.replace('-', ' ')
    return ' '.join(text.split())


def _base_family(value):
    """Drop trailing style suffixes from a family key (``Arial Bold`` -> ``arial``)."""
    tokens = _normalize_family(value).split()
    suffixes = set(_BOLD_TOKENS) | set(_ITALIC_TOKENS) | set(_REGULAR_TOKENS)
    suffixes.update({'mt', 'ps', 'it'})
    while tokens and tokens[-1] in suffixes:
        tokens.pop()
    return ' '.join(tokens)


def _iter_installed_font_files():
    seen = set()
    for directory in INSTALLED_FONT_DIRS:
        if not isinstance(directory, str) or not os.path.isdir(directory):
            continue
        for root, subdirectories, filenames in os.walk(directory):
            subdirectories[:] = sorted(
                name for name in subdirectories if not name.startswith('.')
            )
            for filename in sorted(filenames):
                if not filename.lower().endswith(_FONT_EXTENSIONS):
                    continue
                path = os.path.join(root, filename)
                if path in seen:
                    continue
                seen.add(path)
                yield path


def _load_face_metadata(path):
    """Return ``(family, style)`` for a font file, or ``None`` when unreadable."""
    try:
        font = ImageFont.truetype(path, 8)
        family, style = font.getname()
    except Exception:
        return None
    if not family:
        return None
    return str(family).strip(), str(style or '').strip()


def _installed_font_index():
    """Lazily build ``{family_key: [(style, path), ...]}`` for installed fonts."""
    global _FONT_INDEX
    with _FONT_INDEX_LOCK:
        if _FONT_INDEX is not None:
            return _FONT_INDEX
        index = {}
        for path in _iter_installed_font_files():
            metadata = _load_face_metadata(path)
            if metadata is None:
                continue
            family, style = metadata
            key = _normalize_family(family)
            index.setdefault(key, []).append((style, path))
        _FONT_INDEX = index
        return index


def _style_kind(style):
    lowered = str(style or '').lower()
    bold = any(token in lowered for token in _BOLD_TOKENS)
    italic = any(token in lowered for token in _ITALIC_TOKENS)
    return bold, italic


def _choose_face(entries, bold, italic):
    """Choose the closest installed face and report synthesis needs."""
    if not entries:
        return None, False, False

    def flags(entry):
        return _style_kind(entry[0])

    exact = [entry for entry in entries if flags(entry) == (bold, italic)]
    if exact:
        return exact[0], False, False

    if bold and italic:
        pair = [entry for entry in entries if flags(entry) == (False, True)]
        if pair:
            return pair[0], True, False
        pair = [entry for entry in entries if flags(entry) == (True, False)]
        if pair:
            return pair[0], False, True
        plain = [entry for entry in entries if flags(entry) == (False, False)]
        if plain:
            return plain[0], True, True
        return entries[0], True, True

    if bold:
        candidates = [entry for entry in entries if flags(entry)[0]]
        if candidates:
            return candidates[0], False, False
        plain = [entry for entry in entries if not flags(entry)[1]]
        return (plain[0] if plain else entries[0]), True, False

    if italic:
        candidates = [entry for entry in entries if flags(entry)[1]]
        if candidates:
            return candidates[0], False, False
        plain = [entry for entry in entries if not flags(entry)[1]]
        return (plain[0] if plain else entries[0]), False, True

    plain = [entry for entry in entries if not flags(entry)[1]]
    if plain:
        return plain[0], False, False
    return entries[0], False, False


def _installed_lookup(name):
    index = _installed_font_index()
    if not index:
        return None
    key = _normalize_family(name)
    entries = index.get(key)
    if entries:
        return entries
    base = _base_family(name)
    entries = index.get(base)
    if entries:
        return entries
    return None


# ---------------------------------------------------------------------------
# Bundled-family handling
# ---------------------------------------------------------------------------

def _match_bundled_family(name):
    """Return the canonical bundled family for a name, or ``None``."""
    key = _normalize_family(name)
    if key in _BUNDLED_ALIASES:
        return _BUNDLED_ALIASES[key]
    for family in BUNDLED_FAMILIES:
        if key == _normalize_family(family):
            return family
    # Tolerate "Montserrat SemiBold"-style references.
    for family in BUNDLED_FAMILIES:
        if key.startswith(_normalize_family(family) + ' '):
            return family
    return None


def _bundled_resolution(family, bold, italic, warnings, requested):
    faces = BUNDLED_FAMILIES[family]
    synthetic_bold = False
    synthetic_italic = False
    if italic:
        italic_face = faces.get('bold_italic' if bold else 'italic')
        if italic_face is None:
            synthetic_italic = True
            warnings.append(
                f"Font '{requested}' has no bundled italic face; "
                f'synthesising an oblique rendering'
            )
    if bold:
        face = faces.get('bold_italic' if italic else 'bold')
        if face is None:
            face = faces.get('bold')
        if face is None:
            synthetic_bold = True
            warnings.append(
                f"Font '{requested}' has no bundled bold face; "
                f'synthesising a bolder rendering'
            )
    else:
        face = faces.get('italic' if italic and not synthetic_italic else 'regular')
    if face is None:
        face = faces['regular']
    path = os.path.join(BUNDLED_FONT_DIR, face)
    resolution = FontResolution(
        path=path,
        size_scaler=1.0,
        warnings=tuple(warnings),
        family=family,
        bold=bool(bold),
        italic=bool(italic),
        bundled=True,
        synthetic_bold=synthetic_bold,
        synthetic_italic=synthetic_italic,
    )
    for warning in resolution.warnings:
        _warn(warning)
    return resolution


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def resolve_font(name, bold=False, italic=False):
    """Resolve a font reference to a usable font file.

    Args:
        name: Family name from the document (``"Montserrat"``, an installed
            family such as ``"Arial"``, a generic alias such as ``"sans"``, or
            ``None``/blank for the bundled default).
        bold: Request a bold face (bundled SemiBold or installed bold face;
            synthesised with a warning when no bold face exists).
        italic: Request an italic face (installed italic/oblique when present,
            otherwise synthesised with a warning).

    Returns:
        :class:`FontResolution` with an absolute ``path`` that exists whenever
        the return is used for rendering (bundled assets ship with the app).
    """
    name_is_text = isinstance(name, str)
    requested = name.strip() if name_is_text else ('' if name is None else repr(name))

    bundled_family = _match_bundled_family(name) if name_is_text or name is None else None
    if bundled_family:
        return _bundled_resolution(bundled_family, bold, italic, [], requested or bundled_family)

    if name is None or (name_is_text and not requested):
        return _bundled_resolution('Montserrat', bold, italic, [], 'Montserrat')

    warnings = []
    if not name_is_text:
        warnings.append(
            f'Font reference {requested} is not a text name; using bundled Montserrat'
        )
        return _bundled_resolution('Montserrat', bold, italic, warnings, requested)

    entries = _installed_lookup(requested)
    if entries:
        chosen, synthetic_bold, synthetic_italic = _choose_face(entries, bold, italic)
        style, path = chosen
        if synthetic_bold:
            warnings.append(
                f"Font '{requested}' has no bold variant installed; "
                f'synthesising a bolder rendering'
            )
        if synthetic_italic:
            warnings.append(
                f"Font '{requested}' has no italic variant installed; "
                f'synthesising an oblique rendering'
            )
        resolution = FontResolution(
            path=path,
            size_scaler=1.0,
            warnings=tuple(warnings),
            family=requested,
            bold=bool(bold),
            italic=bool(italic),
            bundled=False,
            synthetic_bold=synthetic_bold,
            synthetic_italic=synthetic_italic,
        )
        for warning in resolution.warnings:
            _warn(warning)
        return resolution

    warnings.append(
        f"Font '{requested}' is not installed; using the bundled Montserrat font instead"
    )
    return _bundled_resolution('Montserrat', bold, italic, warnings, requested)
