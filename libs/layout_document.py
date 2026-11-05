"""Layered layout document v3 adapter: loading, validation, storage and conversion.

Authoritative contract: ``docs/contracts/LAYOUT-V3.md`` section 1. This module is
the single document model shared by the native editor, the layer renderer and the
event/preflight code. It is pure Python (stdlib only): no Kivy, OpenCV, Pillow,
filesystem access or network access.

Storage shape (``to_storage`` output, see contract)::

    {
      "schema_version": 3,
      "id": "uuid4-hex",
      "name": "My Layout", "description": "",
      "page": {"width": 600, "height": 1800, "dpi": 300},
      "print_options": {"print_params": {...}, "duplicate_horizontal": false,
                        "duplicate_vertical": false},
      "assets": {"a1b2c3d4e5f6a7b8": {"filename": "frame.png",
                                       "data": "data:image/png;base64,..."}},
      "layers": [{"id": "uuid4-hex", "type": "photo|image|text", "name": "Photo 1",
                  "x": 20, "y": 20, "width": 260, "height": 540, "rotation": 0.0,
                  "opacity": 1.0, "visible": true, "locked": false,
                  "source": 0, "crop": {"x": 0.5, "y": 0.5, "zoom": 1.0}}]
    }

API NOTE (stable interface for renderer/editor consumers)
=========================================================

Canonical object access is **attributes**, not dicts:

- ``LayoutDocument``: ``.id`` (str), ``.name`` (str), ``.description`` (str),
  ``.page`` (``Page`` with ``.width``, ``.height``, ``.dpi``), ``.print_options``
  (dict ``{"print_params": dict, "duplicate_horizontal": bool,
  "duplicate_vertical": bool}`` plus convenience properties ``.print_params``,
  ``.duplicate_horizontal``, ``.duplicate_vertical``), ``.assets``
  (``dict[asset_id -> {"filename": str, "data": data_uri}`` or
  ``{"kind": "reference", "filename": str}`` for unconverted legacy files]),
  ``.layers`` (``list[Layer]``, bottom -> top order), ``.source_version``
  (1/2/3), ``.converted_from_legacy`` (bool), ``.source_filename`` (str|None,
  not persisted; where the legacy file came from, for reference-artwork
  resolution by the consumer).
- ``Page``: ``.width``, ``.height``, ``.dpi`` (DPI is metadata only; output
  geometry is always ``page.width x page.height`` pixels).
- ``Layer``: ``.id .type .name .x .y .width .height .rotation .opacity .visible
  .locked``; photo layers add ``.source`` (int capture index) and ``.crop``
  (``{"x": 0.5, "y": 0.5, "zoom": 1.0}``); image layers add ``.asset`` (asset id)
  and ``.fit`` ('contain'|'cover'|'stretch'); text layers add ``.text .font
  .font_size .color .align .line_spacing .bold .italic``. Layers are dataclass
  objects; ``layer.to_dict()`` returns the storage dict, ``layer.get(name,
  default)``/``layer[name]`` are tolerant dict-style lookups. ``.rotation`` is
  degrees clockwise about the unrotated rectangle centre; origin is top-left,
  +x right, +y down.

Functions (exact contract signatures):

- ``detect_version(data) -> int``: 1 when ``schema_version`` is absent, else the
  parsed declared version. Raises ``LayoutDocumentError`` for non-object data or
  a malformed ``schema_version``.
- ``load_document(data, *, source_filename=None) -> LayoutDocument``: accepts an
  already-parsed ``Mapping`` (normal case), or JSON ``str``/``bytes``. v1/v2
  convert in memory (``converted_from_legacy=True``); unknown versions raise
  ``UnsupportedLayoutVersion`` (a ``LayoutDocumentError``/``ValueError`` with
  ``.version``); structurally unusable documents raise ``LayoutDocumentError``.
- ``validate_document(doc) -> list[str]``: empty list = valid, never raises on
  malformed values (bad values are preserved by ``load_document`` so they can be
  reported here). Also accepts raw v3/v1/v2 mappings for convenience.
- ``to_storage(doc) -> dict``: canonical v3 JSON-ready dict.
- ``capture_sources(doc) -> list[int]``: sources of **all** photo layers in
  layer order, hidden layers included; decorative layers contribute nothing.
  Invalid photo layers contribute no source (``validate_document`` reports them).
- ``capture_count(doc) -> int``: dense ``max(source)+1``, bounded by
  ``MAX_CAPTURES`` so a hostile source can never reach a preview/dummy loop.
- ``visible_photo_layers(doc) -> list[Layer]``: photo layers with
  ``visible`` truthy, in layer order. Activation readiness is
  ``bool(visible_photo_layers(doc)) and capture_count(doc) > 0`` (callers
  enforce it; empty drafts are still saveable/valid).
- ``new_document(width, height, name) -> LayoutDocument``: blank v3 document
  (dpi 300, empty layers/assets, default print options).
- ``add_asset(doc, data_bytes, filename) -> str``: embeds PNG/JPEG bytes as a
  data URI asset and returns its 16-hex content id (mutates ``doc``). Raises
  ``LayoutDocumentError`` past the asset count/size limits.
- ``resolve_asset(doc, asset_id) -> bytes | None``: decodes an embedded data URI
  to bytes; ``None`` for missing ids, legacy reference assets, or malformed data
  URIs. Never touches the filesystem or network.

Renderer integration: ``capture_paths`` stays a dense list indexed by capture
source ``0..capture_count-1`` (a photo layer with ``source == s`` uses
``capture_paths[s]``); print duplication is in
``document.print_options['duplicate_horizontal'/'duplicate_vertical']``.

Limits: page 100..10000 px, dpi 72..1200, MAX_LAYERS=128, MAX_ASSETS=64,
MAX_ASSET_LENGTH=16 MiB, font_size 4..1000, text <= 4000 chars, opacity 0..1,
rotation -360..360, dense capture sources 0..MAX_CAPTURES-1 (128). Legacy v1/v2
files are never rewritten by this module; only ``to_storage`` produces v3 JSON
and the editor decides when to save it.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import itertools
import json
import math
import os
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Mapping

from libs import layout_schema


# ---------------------------------------------------------------------------
# Constants / limits (contract section 1)
# ---------------------------------------------------------------------------

SCHEMA_VERSION = 3
LEGACY_SCHEMA_VERSION = 1
SUPPORTED_VERSIONS = (1, 2, 3)

DEFAULT_DPI = 300
MIN_DPI = 72
MAX_DPI = 1200

MIN_PAGE_DIMENSION = layout_schema.MIN_PAGE_DIMENSION
MAX_PAGE_DIMENSION = layout_schema.MAX_PAGE_DIMENSION

MAX_LAYERS = 128
MAX_ASSETS = 64
MAX_ASSET_LENGTH = 16 * 1024 * 1024

MIN_FONT_SIZE = 4
MAX_FONT_SIZE = 1000
MAX_TEXT_LENGTH = 4000

MIN_OPACITY = 0.0
MAX_OPACITY = 1.0
MIN_ROTATION = -360.0
MAX_ROTATION = 360.0
MIN_CROP_ZOOM = 1.0

#: Dense capture sources are bounded by the maximum number of authored layers:
#: a dense set can never need more unique captures than photo layers.
MAX_CAPTURES = MAX_LAYERS

LAYER_TYPES = ('photo', 'image', 'text')
IMAGE_FITS = ('contain', 'cover', 'stretch')
TEXT_ALIGNS = ('left', 'center', 'right')

DEFAULT_CROP = {'x': 0.5, 'y': 0.5, 'zoom': 1.0}
DEFAULT_FONT = 'Montserrat'
DEFAULT_FONT_SIZE = 48
DEFAULT_COLOR = '#FFFFFF'
DEFAULT_ALIGN = 'left'
DEFAULT_LINE_SPACING = 1.15

_COLOR_PATTERN = re.compile(r'^#[0-9a-fA-F]{6}$')


class LayoutDocumentError(ValueError):
    """Raised when a layout document cannot be loaded/used at all."""


class UnsupportedLayoutVersion(LayoutDocumentError):
    """Raised by ``load_document`` for a layout schema version we cannot handle."""

    def __init__(self, version, supported=SUPPORTED_VERSIONS):
        self.version = version
        self.supported = tuple(supported)
        super().__init__(
            f'unsupported layout schema version {version!r}; supported versions: '
            f'{", ".join(str(item) for item in self.supported)}'
        )


# ---------------------------------------------------------------------------
# Small value helpers
# ---------------------------------------------------------------------------

def _number(value):
    """Return a finite float for numeric values, else None. Bool is not numeric."""
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _integer(value):
    """Return an int for numeric values with no fractional part, else None."""
    number = _number(value)
    if number is None or not number.is_integer():
        return None
    return int(number)


def _compact(value):
    """JSON-friendly number: integral floats become ints; other values unchanged."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return 0
        return int(value) if value.is_integer() else value
    return value


def _coerce_number(value, default=None):
    """Preserve ints/floats, parse numeric strings, keep invalid values for validation."""
    if value is None:
        return default
    if isinstance(value, bool) or isinstance(value, (int, float)):
        return value
    number = _number(value)
    return number if number is not None else value


def _coerce_source(value, default=0):
    """Coerce a capture source to int when possible; preserve invalid values."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    number = _number(value)
    if number is None:
        return value
    return int(number) if number.is_integer() else value


def _coerce_bool(value, default=False):
    """Preserve booleans; missing values use the default; other types stay invalid."""
    if value is None:
        return default
    return value


def _source_int(value):
    """Return the capture source as a non-negative int, or None when invalid."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            number = float(value.strip())
        except (TypeError, ValueError):
            return None
        return int(number) if number.is_integer() else None
    return None


def _default_print_options():
    return {
        'print_params': {},
        'duplicate_horizontal': False,
        'duplicate_vertical': False,
    }


def _copy_default_crop():
    return dict(DEFAULT_CROP)


def _crop_dict(crop):
    """Canonical crop mapping for storage (defaults filled in)."""
    normalized = dict(DEFAULT_CROP)
    if isinstance(crop, Mapping):
        for key in ('x', 'y', 'zoom'):
            if crop.get(key) is not None:
                normalized[key] = _compact(_coerce_number(crop.get(key), DEFAULT_CROP[key]))
    return normalized


def _parse_crop(value):
    """Tolerant crop dict for load; missing crop yields the v2 default."""
    if value is None:
        return _copy_default_crop()
    if not isinstance(value, Mapping):
        return value  # preserved so validate_document can report it
    return {
        'x': _coerce_number(value.get('x'), DEFAULT_CROP['x']),
        'y': _coerce_number(value.get('y'), DEFAULT_CROP['y']),
        'zoom': _coerce_number(value.get('zoom'), DEFAULT_CROP['zoom']),
    }


def _stable_id(seed):
    """Deterministic uuid-shaped id for in-memory legacy conversions."""
    return uuid.uuid5(uuid.NAMESPACE_URL, str(seed)).hex


def _new_id():
    return uuid.uuid4().hex


def _mapping_or_error(data):
    """Accept Mapping/JSON text/bytes and return a Mapping (raises on garbage)."""
    if isinstance(data, Mapping):
        return data
    if isinstance(data, (bytes, bytearray)):
        try:
            data = bytes(data).decode('utf-8')
        except Exception as exc:  # noqa: BLE001 - report clearly to the user
            raise LayoutDocumentError(f'layout document is not valid UTF-8: {exc}') from None
    if isinstance(data, str):
        try:
            parsed = json.loads(data)
        except Exception as exc:  # noqa: BLE001
            raise LayoutDocumentError(f'layout document is not valid JSON: {exc}') from None
        if not isinstance(parsed, Mapping):
            raise LayoutDocumentError('layout document must be a JSON object')
        return parsed
    raise LayoutDocumentError('layout document must be a JSON object')


# ---------------------------------------------------------------------------
# Document model
# ---------------------------------------------------------------------------

@dataclass
class Page:
    """Pixel page geometry plus DPI metadata (DPI never changes pixel geometry)."""

    width: int = 600
    height: int = 1800
    dpi: int = DEFAULT_DPI

    def to_dict(self):
        return {
            'width': _compact(self.width),
            'height': _compact(self.height),
            'dpi': _compact(self.dpi),
        }


@dataclass
class Layer:
    """One ordered layer (bottom -> top) of a layered document.

    Canonical access is by attribute. ``to_dict()`` returns the storage shape and
    ``get()``/``layer[key]`` provide tolerant dict-style reads for consumers.
    Type-specific fields are populated for their layer type only.
    """

    id: str = ''
    type: str = 'photo'
    name: str = ''
    x: Any = 0
    y: Any = 0
    width: Any = 0
    height: Any = 0
    rotation: Any = 0.0
    opacity: Any = 1.0
    visible: Any = True
    locked: Any = False
    # photo
    source: Any = None
    crop: Any = None
    # image
    asset: Any = None
    fit: Any = None
    # text
    text: Any = None
    font: Any = None
    font_size: Any = None
    color: Any = None
    align: Any = None
    line_spacing: Any = None
    bold: Any = None
    italic: Any = None

    def get(self, key, default=None):
        return getattr(self, key, default)

    def __getitem__(self, key):
        try:
            return getattr(self, key)
        except AttributeError:
            raise KeyError(key) from None

    def to_dict(self):
        data = {
            'id': self.id if isinstance(self.id, str) else str(self.id),
            'type': self.type if isinstance(self.type, str) else str(self.type),
            'name': self.name if isinstance(self.name, str) else '',
            'x': _compact(self.x),
            'y': _compact(self.y),
            'width': _compact(self.width),
            'height': _compact(self.height),
            'rotation': _compact(self.rotation),
            'opacity': _compact(self.opacity),
            'visible': self.visible if isinstance(self.visible, bool) else bool(self.visible),
            'locked': self.locked if isinstance(self.locked, bool) else bool(self.locked),
        }
        if self.type == 'photo':
            data['source'] = _compact(_coerce_source(self.source, 0))
            data['crop'] = _crop_dict(self.crop)
        elif self.type == 'image':
            data['asset'] = self.asset if isinstance(self.asset, str) else ''
            data['fit'] = self.fit if isinstance(self.fit, str) else 'contain'
        elif self.type == 'text':
            data.update({
                'text': self.text if isinstance(self.text, str) else '',
                'font': self.font if isinstance(self.font, str) else DEFAULT_FONT,
                'font_size': _compact(_coerce_number(self.font_size, DEFAULT_FONT_SIZE)),
                'color': self.color if isinstance(self.color, str) else DEFAULT_COLOR,
                'align': self.align if isinstance(self.align, str) else DEFAULT_ALIGN,
                'line_spacing': _compact(
                    _coerce_number(self.line_spacing, DEFAULT_LINE_SPACING)
                ),
                'bold': self.bold if isinstance(self.bold, bool) else bool(self.bold),
                'italic': self.italic if isinstance(self.italic, bool) else bool(self.italic),
            })
        return data


@dataclass
class LayoutDocument:
    """In-memory layered layout document (v3) or converted legacy (v1/v2) document."""

    id: str
    name: str = ''
    description: str = ''
    page: Page = field(default_factory=lambda: Page(600, 1800, DEFAULT_DPI))
    print_options: dict = field(default_factory=_default_print_options)
    assets: dict = field(default_factory=dict)
    layers: list = field(default_factory=list)
    source_version: int = SCHEMA_VERSION
    converted_from_legacy: bool = False
    source_filename: str | None = None

    @property
    def print_params(self):
        options = self.print_options if isinstance(self.print_options, Mapping) else {}
        params = options.get('print_params')
        return dict(params) if isinstance(params, Mapping) else {}

    @property
    def duplicate_horizontal(self):
        options = self.print_options if isinstance(self.print_options, Mapping) else {}
        return bool(options.get('duplicate_horizontal', False))

    @property
    def duplicate_vertical(self):
        options = self.print_options if isinstance(self.print_options, Mapping) else {}
        return bool(options.get('duplicate_vertical', False))

    def layer_by_id(self, layer_id):
        """Return the layer with ``layer_id`` or None."""
        for layer in self.layers:
            if isinstance(layer, Layer) and layer.id == layer_id:
                return layer
        return None

    def photo_layers(self):
        """All photo layers in layer order (visible and hidden)."""
        return [layer for layer in self.layers
                if isinstance(layer, Layer) and layer.type == 'photo']


# ---------------------------------------------------------------------------
# Detection / loading
# ---------------------------------------------------------------------------

def detect_version(data):
    """Return the declared layout schema version (1 when absent; 3 = layered)."""
    mapping = _mapping_or_error(data)
    try:
        version = layout_schema.detect_schema_version(mapping)
    except (TypeError, ValueError) as exc:
        raise LayoutDocumentError(str(exc)) from None
    return version


def load_document(data, *, source_filename=None):
    """Load a v3 document, or convert a v1/v2 legacy layout in memory.

    Missing optional fields get contract defaults; invalid values are preserved
    (``validate_document`` reports them). Unknown schema versions raise
    :class:`UnsupportedLayoutVersion` so old clients never misread new layers.
    """
    mapping = _mapping_or_error(data)
    version = detect_version(mapping)
    if version not in SUPPORTED_VERSIONS:
        raise UnsupportedLayoutVersion(version)
    if version == SCHEMA_VERSION:
        document = _load_v3(mapping, source_filename)
    else:
        document = _convert_legacy(mapping, version, source_filename)
    return document


def _load_v3(data, source_filename):
    page_data = data.get('page')
    if not isinstance(page_data, Mapping):
        raise LayoutDocumentError("layout v3 document is missing a 'page' object")

    document_id = data.get('id')
    if not isinstance(document_id, str) or not document_id.strip():
        document_id = _new_id()

    name = data.get('name')
    if not isinstance(name, str):
        name = 'Untitled Layout'
    description = data.get('description')
    if not isinstance(description, str):
        description = ''

    page = Page(
        width=_coerce_number(page_data.get('width'), 0),
        height=_coerce_number(page_data.get('height'), 0),
        dpi=_coerce_number(page_data.get('dpi'), DEFAULT_DPI),
    )

    raw_layers = data.get('layers')
    if raw_layers is None:
        raw_layers = []
    if not isinstance(raw_layers, list):
        raise LayoutDocumentError("layout v3 'layers' must be a JSON list")
    layers = []
    for index, raw_layer in enumerate(raw_layers):
        if not isinstance(raw_layer, Mapping):
            raise LayoutDocumentError(f'layout v3 layer {index} must be a JSON object')
        layers.append(_parse_layer(raw_layer, index))

    return LayoutDocument(
        id=document_id,
        name=name,
        description=description,
        page=page,
        print_options=_parse_print_options(data.get('print_options')),
        assets=_parse_assets(data.get('assets')),
        layers=layers,
        source_version=SCHEMA_VERSION,
        converted_from_legacy=False,
        source_filename=source_filename,
    )


def _parse_print_options(raw_options):
    if not isinstance(raw_options, Mapping):
        return _default_print_options()
    params = raw_options.get('print_params')
    if not isinstance(params, Mapping):
        params = {}
    return {
        'print_params': dict(params),
        'duplicate_horizontal': _coerce_bool(raw_options.get('duplicate_horizontal'), False),
        'duplicate_vertical': _coerce_bool(raw_options.get('duplicate_vertical'), False),
    }


def _parse_assets(raw_assets):
    assets = {}
    if raw_assets is None:
        return assets
    if not isinstance(raw_assets, Mapping):
        raise LayoutDocumentError("layout v3 'assets' must be a JSON object")
    for asset_id, value in raw_assets.items():
        key = asset_id if isinstance(asset_id, str) else str(asset_id)
        if isinstance(value, Mapping):
            assets[key] = dict(value)
        else:
            # Preserve the id but drop the unusable value; validation reports it.
            assets[key] = {'filename': f'{key}.png'}
    return assets


def _parse_layer(raw_layer, index):
    layer_type = raw_layer.get('type')
    if not isinstance(layer_type, str):
        layer_type = 'image'

    layer_id = raw_layer.get('id')
    if not isinstance(layer_id, str) or not layer_id.strip():
        layer_id = _new_id()

    name = raw_layer.get('name')
    if not isinstance(name, str):
        name = f'{layer_type.title()} {index + 1}'

    layer = Layer(
        id=layer_id,
        type=layer_type,
        name=name,
        x=_coerce_number(raw_layer.get('x'), 0),
        y=_coerce_number(raw_layer.get('y'), 0),
        width=_coerce_number(raw_layer.get('width'), 0),
        height=_coerce_number(raw_layer.get('height'), 0),
        rotation=_normalize_rotation(raw_layer.get('rotation')),
        opacity=_coerce_number(raw_layer.get('opacity'), 1.0),
        visible=_coerce_bool(raw_layer.get('visible'), True),
        locked=_coerce_bool(raw_layer.get('locked'), False),
    )

    if layer_type == 'photo':
        layer.source = _coerce_source(raw_layer.get('source'), 0)
        layer.crop = _parse_crop(raw_layer.get('crop'))
    elif layer_type == 'image':
        asset = raw_layer.get('asset')
        layer.asset = asset if isinstance(asset, str) else ''
        fit = raw_layer.get('fit')
        layer.fit = fit if isinstance(fit, str) else 'contain'
    elif layer_type == 'text':
        layer.text = raw_layer.get('text') if isinstance(raw_layer.get('text'), str) else ''
        layer.font = raw_layer.get('font') if isinstance(raw_layer.get('font'), str) else DEFAULT_FONT
        layer.font_size = _coerce_number(raw_layer.get('font_size'), DEFAULT_FONT_SIZE)
        layer.color = raw_layer.get('color') if isinstance(raw_layer.get('color'), str) else DEFAULT_COLOR
        layer.align = raw_layer.get('align') if isinstance(raw_layer.get('align'), str) else DEFAULT_ALIGN
        layer.line_spacing = _coerce_number(
            raw_layer.get('line_spacing'), DEFAULT_LINE_SPACING
        )
        layer.bold = _coerce_bool(raw_layer.get('bold'), False)
        layer.italic = _coerce_bool(raw_layer.get('italic'), False)
    return layer


def _normalize_rotation(value):
    number = _number(value)
    if number is None:
        return _coerce_number(value, 0.0)
    wrapped = math.fmod(number, 360.0)
    if wrapped > 180.0:
        wrapped -= 360.0
    elif wrapped <= -180.0:
        wrapped += 360.0
    return wrapped


def _canonical_json(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


# ---------------------------------------------------------------------------
# Legacy v1/v2 -> v3 conversion (in memory only; files are never rewritten)
# ---------------------------------------------------------------------------

def _convert_legacy(data, version, source_filename):
    try:
        normalized = layout_schema.normalize_layout(data)
    except ValueError as exc:
        raise LayoutDocumentError(
            f'legacy layout v{version} could not be converted: {exc}'
        ) from None

    page_data = normalized['page']
    page = Page(
        width=_integer(page_data.get('width')) or 0,
        height=_integer(page_data.get('height')) or 0,
        dpi=DEFAULT_DPI,
    )
    document_id = _stable_id(f'infibooth-layout-v{version}:{_canonical_json(data)}')

    assets = {}
    layers = []

    def add_artwork_layer(role, image_data):
        if not isinstance(image_data, str) or not image_data.strip():
            return
        asset_id = _legacy_asset(assets, role, image_data)
        if asset_id is None:
            return
        layers.append(Layer(
            id=_stable_id(f'{document_id}:{role.lower()}'),
            type='image',
            name=role,
            x=0,
            y=0,
            width=page.width,
            height=page.height,
            rotation=0.0,
            opacity=1.0,
            visible=True,
            locked=False,
            asset=asset_id,
            fit='stretch',
        ))

    add_artwork_layer('Background', data.get('background'))

    for index, slot in enumerate(normalized['photos']):
        layers.append(Layer(
            id=_stable_id(f'{document_id}:photo:{index}'),
            type='photo',
            name=f'Photo {index + 1}',
            x=slot['x'],
            y=slot['y'],
            width=slot['width'],
            height=slot['height'],
            rotation=0.0,
            opacity=1.0,
            visible=True,
            locked=False,
            source=slot['source'],
            crop=dict(slot['crop']),
        ))

    add_artwork_layer('Foreground', data.get('foreground'))

    name = data.get('name')
    if not isinstance(name, str) or not name.strip():
        name = 'Unnamed Template'
    description = data.get('description')
    if not isinstance(description, str):
        description = ''

    print_params = data.get('print_params')
    if not isinstance(print_params, Mapping):
        print_params = {}

    return LayoutDocument(
        id=document_id,
        name=name,
        description=description,
        page=page,
        print_options={
            'print_params': dict(print_params),
            'duplicate_horizontal': bool(data.get('duplicate_horizontal', False)),
            'duplicate_vertical': bool(data.get('duplicate_vertical', False)),
        },
        assets=assets,
        layers=layers,
        source_version=version,
        converted_from_legacy=True,
        source_filename=source_filename,
    )


def _legacy_asset(assets, role, image_data):
    """Embed legacy data-URI artwork, keep relative file paths as references."""
    if image_data.startswith('data:'):
        asset_id = hashlib.sha256(('legacy-data:' + image_data).encode('utf-8')).hexdigest()[:16]
        header = image_data[:64].lower()
        extension = 'jpg' if 'jpeg' in header or 'jpg' in header else 'png'
        assets[asset_id] = {
            'filename': f'{role.lower()}.{extension}',
            'data': image_data,
        }
        return asset_id
    asset_id = hashlib.sha256(
        f'legacy-reference:{role}\x00{image_data}'.encode('utf-8')
    ).hexdigest()[:16]
    assets[asset_id] = {'kind': 'reference', 'filename': image_data}
    return asset_id


# ---------------------------------------------------------------------------
# Capture metadata
# ---------------------------------------------------------------------------

def capture_sources(document):
    """Capture source of every photo layer in layer order (hidden included)."""
    if not isinstance(document, LayoutDocument) or not isinstance(document.layers, list):
        return []
    sources = []
    for layer in document.layers:
        if not isinstance(layer, Layer) or layer.type != 'photo':
            continue
        source = _source_int(layer.source)
        if source is not None and source >= 0:
            sources.append(source)
    return sources


def capture_count(document):
    """Dense unique capture count (max(source)+1), bounded by ``MAX_CAPTURES``."""
    sources = capture_sources(document)
    if not sources:
        return 0
    return min(max(sources) + 1, MAX_CAPTURES)


def visible_photo_layers(document):
    """Visible photo layers in layer order (hidden layers keep capture numbering)."""
    if not isinstance(document, LayoutDocument) or not isinstance(document.layers, list):
        return []
    return [
        layer for layer in document.layers
        if isinstance(layer, Layer) and layer.type == 'photo' and bool(layer.visible)
    ]


# ---------------------------------------------------------------------------
# Construction / assets
# ---------------------------------------------------------------------------

def new_document(width, height, name='Untitled Layout'):
    """Create a blank v3 document with the default page, print and asset settings."""
    page_width = _integer(width)
    page_height = _integer(height)
    if page_width is None or not MIN_PAGE_DIMENSION <= page_width <= MAX_PAGE_DIMENSION:
        raise LayoutDocumentError(
            f'page width must be a whole number between {MIN_PAGE_DIMENSION} and '
            f'{MAX_PAGE_DIMENSION} (got {width!r})'
        )
    if page_height is None or not MIN_PAGE_DIMENSION <= page_height <= MAX_PAGE_DIMENSION:
        raise LayoutDocumentError(
            f'page height must be a whole number between {MIN_PAGE_DIMENSION} and '
            f'{MAX_PAGE_DIMENSION} (got {height!r})'
        )
    document_name = name.strip() if isinstance(name, str) and name.strip() else 'Untitled Layout'
    return LayoutDocument(
        id=_new_id(),
        name=document_name,
        description='',
        page=Page(width=page_width, height=page_height, dpi=DEFAULT_DPI),
        print_options=_default_print_options(),
        assets={},
        layers=[],
        source_version=SCHEMA_VERSION,
        converted_from_legacy=False,
        source_filename=None,
    )


def _asset_mime_type(filename):
    extension = os.path.splitext(str(filename or ''))[1].lower()
    if extension in ('.jpg', '.jpeg'):
        return 'image/jpeg', 'jpg'
    return 'image/png', 'png'


def add_asset(document, data_bytes, filename):
    """Embed image bytes as a data-URI asset; returns the 16-hex asset id."""
    if not isinstance(document, LayoutDocument):
        raise LayoutDocumentError('add_asset expects a LayoutDocument')
    if not isinstance(data_bytes, (bytes, bytearray)):
        raise LayoutDocumentError('asset data must be bytes')
    payload = bytes(data_bytes)
    if len(payload) > MAX_ASSET_LENGTH:
        raise LayoutDocumentError(
            f'asset is too large ({len(payload)} bytes; limit {MAX_ASSET_LENGTH})'
        )
    if not isinstance(document.assets, dict):
        raise LayoutDocumentError('document assets must be a dict')
    asset_id = hashlib.sha256(payload).hexdigest()[:16]
    if asset_id in document.assets:
        return asset_id
    if len(document.assets) >= MAX_ASSETS:
        raise LayoutDocumentError(
            f'document already has {MAX_ASSETS} assets (limit reached)'
        )
    mime_type, extension = _asset_mime_type(filename)
    stored_name = os.path.basename(str(filename or '')).strip() or f'asset.{extension}'
    data_uri = 'data:' + mime_type + ';base64,' + base64.b64encode(payload).decode('ascii')
    document.assets[asset_id] = {'filename': stored_name, 'data': data_uri}
    return asset_id


def resolve_asset(document, asset_id):
    """Decode an embedded data-URI asset to bytes; None for missing/reference/bad."""
    if not isinstance(document, LayoutDocument):
        return None
    assets = document.assets if isinstance(document.assets, Mapping) else {}
    asset = assets.get(asset_id)
    if not isinstance(asset, Mapping):
        return None
    data = asset.get('data')
    if not isinstance(data, str) or not data.startswith('data:') or ',' not in data:
        return None
    encoded = data.split(',', 1)[1]
    try:
        return base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return None


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def to_storage(document):
    """Serialize a document to the canonical v3 storage dict (JSON ready)."""
    if not isinstance(document, LayoutDocument):
        raise LayoutDocumentError('to_storage expects a LayoutDocument')

    page = document.page if isinstance(document.page, Page) else Page()
    options = document.print_options if isinstance(document.print_options, Mapping) else {}
    params = options.get('print_params')
    if not isinstance(params, Mapping):
        params = {}

    assets = {}
    if isinstance(document.assets, Mapping):
        for asset_id, asset in document.assets.items():
            if isinstance(asset, Mapping):
                assets[str(asset_id)] = dict(asset)

    layers = []
    if isinstance(document.layers, list):
        for layer in document.layers:
            if isinstance(layer, Layer):
                layers.append(layer.to_dict())

    return {
        'schema_version': SCHEMA_VERSION,
        'id': document.id if isinstance(document.id, str) else str(document.id),
        'name': document.name if isinstance(document.name, str) else '',
        'description': document.description if isinstance(document.description, str) else '',
        'page': page.to_dict(),
        'print_options': {
            'print_params': dict(params),
            'duplicate_horizontal': bool(options.get('duplicate_horizontal', False)),
            'duplicate_vertical': bool(options.get('duplicate_vertical', False)),
        },
        'assets': assets,
        'layers': layers,
    }


# ---------------------------------------------------------------------------
# Validation (never raises on malformed values)
# ---------------------------------------------------------------------------

def validate_document(document):
    """Validate a layered document; returns clear error strings ([] == valid)."""
    try:
        return _validate_document_inner(document)
    except Exception as exc:  # noqa: BLE001 - contract: validation never raises
        return [f'document could not be validated: {exc}']


def _validate_page_size(errors, page):
    width = _number(getattr(page, 'width', None))
    height = _number(getattr(page, 'height', None))
    dpi = _number(getattr(page, 'dpi', None))

    for label, value, raw in (
        ('page.width', width, getattr(page, 'width', None)),
        ('page.height', height, getattr(page, 'height', None)),
    ):
        if value is None or not float(value).is_integer():
            errors.append(f'{label} must be a whole number between '
                          f'{MIN_PAGE_DIMENSION} and {MAX_PAGE_DIMENSION} (got {raw!r})')
        elif not MIN_PAGE_DIMENSION <= value <= MAX_PAGE_DIMENSION:
            errors.append(f'{label} must be between {MIN_PAGE_DIMENSION} and '
                          f'{MAX_PAGE_DIMENSION} pixels (got {raw!r})')

    if dpi is None or not float(dpi).is_integer():
        errors.append(f'page.dpi must be a whole number between {MIN_DPI} and '
                      f'{MAX_DPI} (got {getattr(page, "dpi", None)!r})')
    elif not MIN_DPI <= dpi <= MAX_DPI:
        errors.append(f'page.dpi must be between {MIN_DPI} and {MAX_DPI} '
                      f'(got {getattr(page, "dpi", None)!r})')


def _validate_assets(errors, assets):
    if not isinstance(assets, Mapping):
        errors.append('assets must be an object')
        return {}
    if len(assets) > MAX_ASSETS:
        errors.append(f'assets must contain at most {MAX_ASSETS} entries (got {len(assets)})')
    # Bound validation work: inspect at most the allowed number of entries.
    for asset_id, asset in itertools.islice(assets.items(), MAX_ASSETS):
        if not isinstance(asset_id, str) or not asset_id.strip():
            errors.append('asset ids must be non-empty strings')
        if not isinstance(asset, Mapping):
            errors.append(f'asset {asset_id!r} must be an object')
            continue
        filename = asset.get('filename')
        if not isinstance(filename, str) or not filename.strip():
            errors.append(f'asset {asset_id!r}: filename is required')
        kind = asset.get('kind')
        data = asset.get('data')
        if kind is not None and kind != 'reference':
            errors.append(f'asset {asset_id!r}: unsupported asset kind {kind!r}')
        elif kind == 'reference':
            continue
        elif data is None:
            errors.append(f'asset {asset_id!r} must embed a data URI '
                          f'(or be a legacy reference asset)')
        elif not isinstance(data, str):
            errors.append(f'asset {asset_id!r}: data must be a data URI string')
        elif not data.startswith('data:image/'):
            errors.append(f'asset {asset_id!r}: data URI must be image/png or image/jpeg')
        elif len(data) > MAX_ASSET_LENGTH:
            errors.append(f'asset {asset_id!r} is too large ({len(data)} characters; '
                          f'limit {MAX_ASSET_LENGTH})')
    return assets


def _validate_common_layer(errors, index, layer):
    label = f'layer {index}'
    if isinstance(layer.name, str) and layer.name:
        label = f'layer {index} ({layer.name!r})'

    if not isinstance(layer.id, str) or not layer.id.strip():
        errors.append(f'{label}: id must be a non-empty string')
    if layer.type not in LAYER_TYPES:
        errors.append(f'{label}: type must be one of {", ".join(LAYER_TYPES)} '
                      f'(got {layer.type!r})')
    if not isinstance(layer.name, str):
        errors.append(f'{label}: name must be a string')

    for key in ('x', 'y', 'width', 'height'):
        raw = getattr(layer, key, None)
        value = _number(raw)
        if value is None:
            errors.append(f'{label}: {key} must be a number')
        elif key in ('width', 'height') and value <= 0:
            errors.append(f'{label}: {key} must be greater than 0')

    rotation = _number(layer.rotation)
    if rotation is None:
        errors.append(f'{label}: rotation must be a number')
    elif not MIN_ROTATION <= rotation <= MAX_ROTATION:
        errors.append(f'{label}: rotation must be between {MIN_ROTATION:g} and '
                      f'{MAX_ROTATION:g} degrees (got {layer.rotation!r})')

    opacity = _number(layer.opacity)
    if opacity is None:
        errors.append(f'{label}: opacity must be a number')
    elif not MIN_OPACITY <= opacity <= MAX_OPACITY:
        errors.append(f'{label}: opacity must be between {MIN_OPACITY:g} and '
                      f'{MAX_OPACITY:g} (got {layer.opacity!r})')

    if not isinstance(layer.visible, bool):
        errors.append(f'{label}: visible must be a boolean')
    if not isinstance(layer.locked, bool):
        errors.append(f'{label}: locked must be a boolean')
    return label


def _validate_photo_layer(errors, label, layer):
    source = _source_int(layer.source)
    if source is None or source < 0:
        errors.append(f'{label}: source must be a non-negative integer')
    elif source > MAX_CAPTURES - 1:
        errors.append(
            f'{label}: source must be between 0 and {MAX_CAPTURES - 1} '
            f'(got {layer.source!r}; documents support at most {MAX_CAPTURES} captures)'
        )

    crop = layer.crop
    if not isinstance(crop, Mapping):
        errors.append(f'{label}: crop must be an object with x, y and zoom')
        return
    for axis in ('x', 'y'):
        value = _number(crop.get(axis))
        if value is None:
            errors.append(f'{label}: crop.{axis} must be a number between 0 and 1')
        elif not 0.0 <= value <= 1.0:
            errors.append(f'{label}: crop.{axis} must be between 0 and 1 '
                          f'(got {crop.get(axis)!r})')
    zoom = _number(crop.get('zoom'))
    if zoom is None:
        errors.append(f'{label}: crop.zoom must be a number >= {MIN_CROP_ZOOM}')
    elif zoom < MIN_CROP_ZOOM:
        errors.append(f'{label}: crop.zoom must be >= {MIN_CROP_ZOOM} '
                      f'(got {crop.get("zoom")!r})')


def _validate_image_layer(errors, label, layer, assets):
    asset = layer.asset
    if not isinstance(asset, str) or not asset.strip():
        errors.append(f'{label}: asset reference is required')
    elif isinstance(assets, Mapping) and asset not in assets:
        errors.append(f'{label}: asset {asset!r} is missing from document assets')
    if not isinstance(layer.fit, str) or layer.fit not in IMAGE_FITS:
        errors.append(f'{label}: fit must be one of {", ".join(IMAGE_FITS)} '
                      f'(got {layer.fit!r})')


def _validate_text_layer(errors, label, layer):
    text = layer.text
    if not isinstance(text, str):
        errors.append(f'{label}: text must be a string')
    elif len(text) > MAX_TEXT_LENGTH:
        errors.append(f'{label}: text is too long ({len(text)} characters; '
                      f'limit {MAX_TEXT_LENGTH})')
    if not isinstance(layer.font, str) or not layer.font.strip():
        errors.append(f'{label}: font is required')
    font_size = _number(layer.font_size)
    if font_size is None or not float(font_size).is_integer():
        errors.append(f'{label}: font_size must be a whole number between '
                      f'{MIN_FONT_SIZE} and {MAX_FONT_SIZE} (got {layer.font_size!r})')
    elif not MIN_FONT_SIZE <= font_size <= MAX_FONT_SIZE:
        errors.append(f'{label}: font_size must be between {MIN_FONT_SIZE} and '
                      f'{MAX_FONT_SIZE} (got {layer.font_size!r})')
    color = layer.color
    if not isinstance(color, str) or not _COLOR_PATTERN.match(color):
        errors.append(f'{label}: color must be #RRGGBB (got {color!r})')
    if not isinstance(layer.align, str) or layer.align not in TEXT_ALIGNS:
        errors.append(f'{label}: align must be one of {", ".join(TEXT_ALIGNS)} '
                      f'(got {layer.align!r})')
    line_spacing = _number(layer.line_spacing)
    if line_spacing is None or line_spacing <= 0:
        errors.append(f'{label}: line_spacing must be a positive number '
                      f'(got {layer.line_spacing!r})')
    if not isinstance(layer.bold, bool):
        errors.append(f'{label}: bold must be a boolean')
    if not isinstance(layer.italic, bool):
        errors.append(f'{label}: italic must be a boolean')


def _validate_document_inner(document):
    if not isinstance(document, LayoutDocument):
        if isinstance(document, (Mapping, str, bytes, bytearray)):
            try:
                document = load_document(document)
            except Exception as exc:  # noqa: BLE001
                return [str(exc)]
        else:
            return ['document must be a LayoutDocument']

    errors = []

    if not isinstance(document.id, str) or not document.id.strip():
        errors.append('document id must be a non-empty string')
    if not isinstance(document.name, str) or not document.name.strip():
        errors.append('document name is required')
    if not isinstance(document.description, str):
        errors.append('document description must be a string')

    page = document.page
    if not isinstance(page, Page):
        errors.append('page must be a Page with width, height and dpi')
    else:
        _validate_page_size(errors, page)

    options = document.print_options
    if not isinstance(options, Mapping):
        errors.append('print_options must be an object')
    else:
        params = options.get('print_params', {})
        if params is not None and not isinstance(params, Mapping):
            errors.append('print_options.print_params must be an object')
        for flag in ('duplicate_horizontal', 'duplicate_vertical'):
            if not isinstance(options.get(flag, False), bool):
                errors.append(f'print_options.{flag} must be a boolean')

    assets = document.assets
    _validate_assets(errors, assets)
    asset_lookup = assets if isinstance(assets, Mapping) else {}

    layers = document.layers
    photo_sources = []
    if not isinstance(layers, list):
        errors.append('layers must be a list')
        layers = []
    elif len(layers) > MAX_LAYERS:
        errors.append(f'layers must contain at most {MAX_LAYERS} entries (got {len(layers)})')
        # Bound validation work: inspect at most MAX_LAYERS entries.
        layers = layers[:MAX_LAYERS]

    seen_ids = set()
    for index, layer in enumerate(layers):
        if not isinstance(layer, Layer):
            errors.append(f'layer {index} must be a Layer object')
            continue
        label = _validate_common_layer(errors, index, layer)
        if isinstance(layer.id, str) and layer.id.strip():
            if layer.id in seen_ids:
                errors.append(f'{label}: duplicate layer id {layer.id!r}')
            seen_ids.add(layer.id)
        if layer.type == 'photo':
            source = _source_int(layer.source)
            if source is not None and 0 <= source <= MAX_CAPTURES - 1:
                photo_sources.append(source)
            _validate_photo_layer(errors, label, layer)
        elif layer.type == 'image':
            _validate_image_layer(errors, label, layer, asset_lookup)
        elif layer.type == 'text':
            _validate_text_layer(errors, label, layer)

    if photo_sources:
        unique_sources = sorted(set(photo_sources))
        expected_sources = list(range(len(unique_sources)))
        if unique_sources != expected_sources:
            known_sources = set(unique_sources)
            missing = [index for index in expected_sources if index not in known_sources]
            errors.append('capture sources must be dense starting at 0; '
                          f'missing capture indices: {missing}')

    return errors
