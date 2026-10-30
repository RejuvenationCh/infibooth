"""Layout v2 document schema: detection, defaults/migration and validation.

Standard library only: this module is imported by both the renderer
(``libs.template_collage``) and the Flask template-editor routes, which must not
pull in Kivy or OpenCV just to validate or normalize a layout.

A layout is the JSON stored in ``templates/*.json`` (see
``docs/contracts/LAYOUT-V2.md`` section A)::

    {
      "schema_version": 2,
      "name": "My Layout",
      "description": "...",
      "page": {"width": 600, "height": 1800},        # output pixels, 100..10000
      "photos": [
        {"x": 30, "y": 30, "width": 540, "height": 520,
         "source": 0,                                   # capture index, default slot index
         "crop": {"x": 0.5, "y": 0.5, "zoom": 1.0}},    # normalized centre + zoom >= 1
        ...
      ],
      "background": "data:image/png;base64,...",        # optional
      "foreground": "data:image/png;base64,...",        # optional, alpha blended
      "duplicate_horizontal": false,
      "print_params": {"PageSize": "w288h432", "print-scaling": "fit"}
    }

A document without ``schema_version`` is the legacy v1 layout. Legacy slots
behave exactly as before: ``source`` defaults to the slot index and the crop is
centred at zoom 1.0 (the existing ``FileUtils.resize_and_crop`` cover crop).

Public API (safe to import from web/Flask code):

- ``detect_schema_version(data) -> int``: 1 when absent, otherwise the parsed
  declared version. Raises ``ValueError`` for a malformed version field.
- ``is_layout_v2(data) -> bool``: ``detect_schema_version(data) >= 2``.
- ``validate_layout(data) -> list[str]``: empty list means valid; human-readable
  errors otherwise (never raises for malformed JSON values).
- ``normalize_layout(data) -> dict``: new dict with defaults/migrations filled in
  (never mutates ``data``). Raises ``ValueError`` only when the document is so
  broken that it cannot be rendered (missing/non-numeric page, non-list photos).
- ``require_valid_layout(data) -> dict``: validates, returns ``normalize_layout``
  or raises ``LayoutValidationError`` (a ``ValueError`` with ``.errors``).
- ``get_capture_count(data) -> int``, ``get_slot_count(data) -> int``,
  ``get_slot_sources(data) -> list[int]``.
"""

from __future__ import annotations

import math

SCHEMA_VERSION = 2
LEGACY_SCHEMA_VERSION = 1

MIN_PAGE_DIMENSION = 100
MAX_PAGE_DIMENSION = 10000

DEFAULT_CROP = {'x': 0.5, 'y': 0.5, 'zoom': 1.0}
MIN_CROP_ZOOM = 1.0

_CREDIT_SLOT_KEYS = ('x', 'y', 'width', 'height')


class LayoutValidationError(ValueError):
    """Raised by :func:`require_valid_layout` when a layout is invalid."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__('Invalid layout: ' + '; '.join(self.errors))


# ---------------------------------------------------------------------------
# Small coercion helpers (tolerant: the renderer must not crash on bad values)
# ---------------------------------------------------------------------------

def _number(value):
    """Return a finite float for numeric JSON values, else None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(result):
        return None
    return result


def _integer(value):
    """Return a rounded int for numeric JSON values, else None."""
    number = _number(value)
    if number is None:
        return None
    return int(round(number))


# ---------------------------------------------------------------------------
# Version detection / defaults
# ---------------------------------------------------------------------------

def detect_schema_version(data):
    """Return the declared schema version; absent ``schema_version`` means v1."""
    if not isinstance(data, dict):
        raise TypeError('layout must be a JSON object')
    raw_version = data.get('schema_version')
    if raw_version is None:
        return LEGACY_SCHEMA_VERSION
    if isinstance(raw_version, bool):
        raise ValueError(f'unsupported schema_version {raw_version!r} (expected 2)')
    if isinstance(raw_version, int):
        version = raw_version
    else:
        try:
            version = int(str(raw_version).strip())
        except (TypeError, ValueError):
            raise ValueError(f'unsupported schema_version {raw_version!r} (expected 2)') from None
    return version


def is_layout_v2(data):
    """True when the document declares layout schema version 2 or newer."""
    return detect_schema_version(data) >= SCHEMA_VERSION


def normalize_crop(crop=None):
    """Return a ``crop`` dict with defaults applied, clamped to valid ranges."""
    normalized = dict(DEFAULT_CROP)
    if isinstance(crop, dict):
        x = _number(crop.get('x'))
        y = _number(crop.get('y'))
        zoom = _number(crop.get('zoom'))
        if x is not None:
            normalized['x'] = min(1.0, max(0.0, x))
        if y is not None:
            normalized['y'] = min(1.0, max(0.0, y))
        if zoom is not None:
            normalized['zoom'] = max(MIN_CROP_ZOOM, zoom)
    return normalized


def normalize_slot(slot, index=0):
    """Return one photo slot with geometry ints and default source/crop filled in.

    Tolerant by design: a malformed value falls back to the legacy default so a
    render never crashes; ``validate_layout`` is the strict entry point used by
    editors and API routes.
    """
    if not isinstance(slot, dict):
        raise ValueError(f'photo slot {index} must be a JSON object')
    normalized = dict(slot)
    for key in _CREDIT_SLOT_KEYS:
        value = _integer(slot.get(key))
        normalized[key] = 0 if value is None else value

    source = _integer(slot.get('source'))
    if source is None or source < 0:
        source = index
    normalized['source'] = source

    crop = normalize_crop(slot.get('crop'))
    normalized['crop'] = crop
    return normalized


def normalize_layout(data):
    """Return a copy of ``data`` with schema version, page and slots normalized."""
    if not isinstance(data, dict):
        raise ValueError('layout must be a JSON object')

    try:
        version = detect_schema_version(data)
    except (TypeError, ValueError):
        version = SCHEMA_VERSION

    page = data.get('page')
    if not isinstance(page, dict):
        raise ValueError("layout is missing a 'page' object with width and height")
    page_width = _integer(page.get('width'))
    page_height = _integer(page.get('height'))
    if page_width is None or page_height is None:
        raise ValueError("layout page must define numeric 'width' and 'height'")

    raw_photos = data.get('photos')
    if raw_photos is None:
        raw_photos = []
    if not isinstance(raw_photos, list):
        raise ValueError("layout 'photos' must be a list")

    normalized = dict(data)
    normalized['schema_version'] = (
        SCHEMA_VERSION if version >= SCHEMA_VERSION else LEGACY_SCHEMA_VERSION
    )
    normalized['page'] = dict(page)
    normalized['page']['width'] = page_width
    normalized['page']['height'] = page_height
    normalized['photos'] = [
        normalize_slot(slot, index) for index, slot in enumerate(raw_photos)
    ]
    return normalized


# ---------------------------------------------------------------------------
# Capture count helpers
# ---------------------------------------------------------------------------

def get_slot_sources(data):
    """Per-slot capture indices; legacy slots without ``source`` use their index."""
    if not isinstance(data, dict):
        return []
    raw_photos = data.get('photos')
    if not isinstance(raw_photos, list):
        return []
    sources = []
    for index, slot in enumerate(raw_photos):
        source = _integer(slot.get('source')) if isinstance(slot, dict) else None
        if source is None or source < 0:
            source = index
        sources.append(source)
    return sources


def get_slot_count(data):
    """Number of photo slots in the layout."""
    if not isinstance(data, dict):
        return 0
    raw_photos = data.get('photos')
    return len(raw_photos) if isinstance(raw_photos, list) else 0


def get_capture_count(data):
    """Unique camera captures needed: ``max(source) + 1`` over the slots."""
    sources = get_slot_sources(data)
    return max(sources) + 1 if sources else 0


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _validate_page(errors, data):
    """Validate ``page`` and return ``(width, height)`` when usable."""
    page = data.get('page')
    if not isinstance(page, dict):
        errors.append('page must be an object with numeric width and height')
        return None, None

    dimensions = {}
    for key in ('width', 'height'):
        raw = page.get(key)
        value = _number(raw)
        if value is None:
            errors.append(f'page.{key} must be a number between '
                          f'{MIN_PAGE_DIMENSION} and {MAX_PAGE_DIMENSION}')
            dimensions[key] = None
        elif not MIN_PAGE_DIMENSION <= value <= MAX_PAGE_DIMENSION:
            errors.append(f'page.{key} must be between {MIN_PAGE_DIMENSION} and '
                          f'{MAX_PAGE_DIMENSION} pixels (got {raw!r})')
            dimensions[key] = None
        elif not float(value).is_integer():
            errors.append(f'page.{key} must be a whole number of pixels (got {raw!r})')
            dimensions[key] = None
        else:
            dimensions[key] = int(value)
    return dimensions['width'], dimensions['height']


def _validate_slot_geometry(errors, index, slot, page_width, page_height):
    geometry = {}
    for key in _CREDIT_SLOT_KEYS:
        raw = slot.get(key)
        value = _number(raw)
        if value is None:
            errors.append(f'photo slot {index}: {key} must be a number')
        else:
            geometry[key] = value

    if 'width' in geometry and geometry['width'] <= 0:
        errors.append(f'photo slot {index}: width must be greater than 0')
    if 'height' in geometry and geometry['height'] <= 0:
        errors.append(f'photo slot {index}: height must be greater than 0')

    if len(geometry) == 4 and page_width is not None and page_height is not None:
        x, y = geometry['x'], geometry['y']
        width, height = geometry['width'], geometry['height']
        if x < 0 or y < 0:
            errors.append(f'photo slot {index}: slot is outside the page '
                          f'(x={x:g}, y={y:g}; page {page_width}x{page_height})')
        elif x + width > page_width or y + height > page_height:
            errors.append(
                f'photo slot {index}: slot is outside the page '
                f'(x+width={x:g}+{width:g}, y+height={y:g}+{height:g}; '
                f'page {page_width}x{page_height})'
            )


def _validate_slot_source(errors, index, slot):
    raw = slot.get('source')
    if raw is None:
        return index
    if isinstance(raw, bool) or _integer(raw) is None or _integer(raw) < 0:
        errors.append(f'photo slot {index}: source must be a non-negative integer')
        return None
    return _integer(raw)


def _validate_slot_crop(errors, index, slot):
    crop = slot.get('crop')
    if crop is None:
        return
    if not isinstance(crop, dict):
        errors.append(f'photo slot {index}: crop must be an object with x, y and zoom')
        return
    for axis in ('x', 'y'):
        value = _number(crop.get(axis))
        if value is None:
            errors.append(f'photo slot {index}: crop.{axis} must be a number between 0 and 1')
        elif not 0.0 <= value <= 1.0:
            errors.append(f'photo slot {index}: crop.{axis} must be between 0 and 1 '
                          f'(got {crop.get(axis)!r})')
    zoom = _number(crop.get('zoom'))
    if zoom is None:
        errors.append(f'photo slot {index}: crop.zoom must be a number >= {MIN_CROP_ZOOM}')
    elif zoom < MIN_CROP_ZOOM:
        errors.append(f'photo slot {index}: crop.zoom must be >= {MIN_CROP_ZOOM} '
                      f'(got {crop.get("zoom")!r})')


def _validate_optional_fields(errors, data):
    for layer in ('background', 'foreground'):
        value = data.get(layer)
        if value is None:
            continue
        if not isinstance(value, str):
            errors.append(f'{layer} must be a data URI or file path string')
        elif not value.strip():
            errors.append(f'{layer} must not be empty when present')

    for flag in ('duplicate_horizontal', 'duplicate_vertical'):
        value = data.get(flag)
        if value is not None and not isinstance(value, bool):
            errors.append(f'{flag} must be a boolean')

    print_params = data.get('print_params')
    if print_params is not None and not isinstance(print_params, dict):
        errors.append('print_params must be an object')

    margin = data.get('margin_percent')
    if margin is not None and _number(margin) is None:
        errors.append('margin_percent must be a number')


def validate_layout(data):
    """Validate a layout document; return a list of clear error strings.

    An empty list means the layout is valid. Legacy v1 documents (no
    ``schema_version``) are accepted unchanged; a ``name`` is only required for
    v2 documents so existing template files keep validating.
    """
    if not isinstance(data, dict):
        return ['layout must be a JSON object']

    errors = []

    declared_version = None
    raw_version = data.get('schema_version')
    if raw_version is not None:
        try:
            declared_version = detect_schema_version(data)
        except (TypeError, ValueError) as exc:
            errors.append(str(exc))
        else:
            if declared_version != SCHEMA_VERSION:
                errors.append(f'unsupported schema_version {raw_version!r} '
                              f'(expected {SCHEMA_VERSION})')
    version = declared_version if declared_version is not None else LEGACY_SCHEMA_VERSION

    name = data.get('name')
    if version >= SCHEMA_VERSION:
        if not isinstance(name, str) or not name.strip():
            errors.append('layout name is required')
    elif name is not None and not isinstance(name, str):
        errors.append('layout name must be a string')

    page_width, page_height = _validate_page(errors, data)

    raw_photos = data.get('photos')
    if not isinstance(raw_photos, list):
        errors.append('photos must be a list')
        raw_photos = []

    effective_sources = []
    for index, slot in enumerate(raw_photos):
        if not isinstance(slot, dict):
            errors.append(f'photo slot {index} must be an object')
            continue
        _validate_slot_geometry(errors, index, slot, page_width, page_height)
        source = _validate_slot_source(errors, index, slot)
        effective_sources.append(source if source is not None else index)
        _validate_slot_crop(errors, index, slot)

    if effective_sources:
        unique_sources = sorted(set(effective_sources))
        missing = [index for index in range(unique_sources[-1] + 1)
                   if index not in set(unique_sources)]
        if missing:
            errors.append('capture sources must be dense starting at 0; '
                          f'missing capture indices: {missing}')

    _validate_optional_fields(errors, data)
    return errors


def require_valid_layout(data):
    """Return the normalized layout, raising ``LayoutValidationError`` if invalid."""
    errors = validate_layout(data)
    if errors:
        raise LayoutValidationError(errors)
    return normalize_layout(data)
