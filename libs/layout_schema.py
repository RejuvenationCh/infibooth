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

Resource bounds (validation is bounded and O(number of slots), never
O(max source)): ``MAX_SLOTS = 64`` slots, ``MAX_CAPTURES = 64`` captures
(sources ``0..MAX_CAPTURES-1``), page dimension ``100..MAX_PAGE_DIMENSION``,
``MAX_ARTWORK_LENGTH`` for embedded background/foreground data URIs and
``MAX_ARTWORK_REFERENCE_LENGTH`` for relative file references. Web code can use
``slot_limit()``, ``capture_limit()``, ``artwork_limit()``, ``max_layout_bytes()``
or the ``limits()`` summary dict to bound requests/render work.
"""

from __future__ import annotations

import math

SCHEMA_VERSION = 2
LEGACY_SCHEMA_VERSION = 1

MIN_PAGE_DIMENSION = 100
MAX_PAGE_DIMENSION = 10000

# Bounded resource limits for validation. A layout is a small document: these
# caps reject hostile/absurd documents immediately instead of letting validation
# (or a later render/preview loop) allocate per-slot or per-capture work.
# Six-slot/three-source layouts and a realistic 50-slot strip stay well inside
# them, and the shipped strip/fullpage artwork (< 4.1 MB) is far below the
# artwork limit.
MAX_SLOTS = 64
MAX_CAPTURES = 64
MAX_ARTWORK_LENGTH = 16 * 1024 * 1024
MAX_ARTWORK_REFERENCE_LENGTH = 4096
MAX_LAYOUT_BYTES = (2 * MAX_ARTWORK_LENGTH) + (1024 * 1024)

DEFAULT_CROP = {'x': 0.5, 'y': 0.5, 'zoom': 1.0}
MIN_CROP_ZOOM = 1.0

_CREDIT_SLOT_KEYS = ('x', 'y', 'width', 'height')


def slot_limit():
    """Maximum number of photo slots accepted in a layout."""
    return MAX_SLOTS


def capture_limit():
    """Maximum number of unique captures accepted (sources are ``0..limit-1``)."""
    return MAX_CAPTURES


def artwork_limit():
    """Maximum length of an embedded background/foreground data URI string."""
    return MAX_ARTWORK_LENGTH


def max_layout_bytes():
    """Upper bound for a serialized layout request (two max artworks + overhead)."""
    return MAX_LAYOUT_BYTES


def limits():
    """Summary of the bounded layout limits, for web request/render guards."""
    return {
        'max_slots': MAX_SLOTS,
        'max_captures': MAX_CAPTURES,
        'max_page_dimension': MAX_PAGE_DIMENSION,
        'max_artwork_length': MAX_ARTWORK_LENGTH,
        'max_artwork_reference_length': MAX_ARTWORK_REFERENCE_LENGTH,
        'max_layout_bytes': MAX_LAYOUT_BYTES,
    }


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
    """Unique camera captures needed: ``max(source) + 1`` over the slots.

    The result is clamped to :data:`MAX_CAPTURES` so a hostile/oversized source
    index can never be handed to a caller that creates one image/dummy per
    capture (preview, format cards, capture flow). Callers that need strictness
    should run :func:`validate_layout` first; this helper never iterates toward
    ``max(source)`` and never raises for a hostile document.
    """
    sources = get_slot_sources(data)
    if not sources:
        return 0
    return min(max(sources) + 1, MAX_CAPTURES)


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


def _capture_source(raw):
    """Return the declared capture index as an int, or None when it is not one."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        if not math.isfinite(raw) or not raw.is_integer():
            return None
        return int(raw)
    return None


def _validate_slot_source(errors, index, slot):
    """Validate one slot's ``source``; bounded before any dense-index work.

    The index is rejected immediately when it is not an int or exceeds
    ``MAX_CAPTURES - 1``, so validation never iterates toward a hostile value.
    """
    raw = slot.get('source')
    if raw is None:
        return index
    source = _capture_source(raw)
    if source is None or source < 0:
        errors.append(f'photo slot {index}: source must be a non-negative integer')
        return None
    if source > MAX_CAPTURES - 1:
        errors.append(
            f'photo slot {index}: source must be between 0 and {MAX_CAPTURES - 1} '
            f'(got {raw!r}; layouts support at most {MAX_CAPTURES} captures)'
        )
        return None
    return source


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
            continue
        if not value.strip():
            errors.append(f'{layer} must not be empty when present')
            continue
        if value.startswith('data:'):
            if len(value) > MAX_ARTWORK_LENGTH:
                errors.append(
                    f'{layer} embedded artwork is too large ({len(value)} characters; '
                    f'limit {MAX_ARTWORK_LENGTH})'
                )
        elif len(value) > MAX_ARTWORK_REFERENCE_LENGTH:
            errors.append(
                f'{layer} reference is too long ({len(value)} characters; '
                f'limit {MAX_ARTWORK_REFERENCE_LENGTH})'
            )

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

    Validation work is bounded and proportional to the actual slot count: source
    indices are range-checked before any dense-index comparison (a hostile
    ``source: 10**12`` is rejected instead of iterated toward), at most
    ``MAX_SLOTS`` slots are inspected, and embedded artwork/reference strings are
    length-limited.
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
    elif len(raw_photos) > MAX_SLOTS:
        errors.append(f'photos must contain at most {MAX_SLOTS} slots '
                      f'(got {len(raw_photos)})')
        # Inspect at most MAX_SLOTS slots so validation work stays bounded.
        raw_photos = raw_photos[:MAX_SLOTS]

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
        # O(slot count) dense check: sources are already bounded to
        # 0..MAX_CAPTURES-1 by _validate_slot_source, and the expected dense
        # sequence has at most len(unique_sources) entries.
        unique_sources = sorted(set(effective_sources))
        expected_sources = list(range(len(unique_sources)))
        if unique_sources != expected_sources:
            known_sources = set(unique_sources)
            missing = [index for index in expected_sources if index not in known_sources]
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
