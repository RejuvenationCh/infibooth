"""Layer renderer for LAYOUT-V3 layered documents.

Contract: ``docs/contracts/LAYOUT-V3.md`` section 2.  ``render_document`` composes
an ordered stack of photo/image/text layers onto a page-sized BGR uint8 canvas
(the same pixel/colour convention as the existing booth pipeline):

* page geometry is exactly ``document.page.width x page.height`` pixels; DPI is
  metadata only and never changes pixel geometry;
* layers are composited bottom -> top with per-layer opacity and PNG alpha;
* photo layers crop their capture source per layer (v2 crop semantics, using the
  same :class:`libs.file_utils.FileUtils` crop maths as the legacy renderer);
* image layers fit their embedded asset with ``contain``/``cover``/``stretch``;
* text layers are rasterised with Pillow at document pixel scale (Unicode,
  multiline, alignment, colour, font size, line spacing, bold/italic);
* rotation is clockwise about the centre of the *unrotated* rectangle, without
  moving that centre or stretching the layer; result is clipped at page edges;
* hidden layers are skipped; ``locked`` only matters to the editor;
* missing/invalid captures and assets produce explicit warnings and are skipped
  deterministically, so proof and export can never silently diverge.  A font
  that cannot be loaded raises instead of silently rendering with another face.

``proof`` is advisory only: proof and export deliberately share the exact same
pixel path (the contract requires lossless proof == export).  Print duplication
is the caller's job (``TemplateCollage.assemble(for_print=True)``).

Warnings for the most recent render are available through
:func:`last_render_warnings` (also logged through Kivy's ``Logger``).
"""

from __future__ import annotations

import base64
import binascii
import io
import math
import os
import threading

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from libs import font_resolver
from libs.file_utils import FileUtils

try:  # Kivy is present in the app; the renderer also works from plain tests.
    from kivy.logger import Logger
except Exception:  # pragma: no cover - defensive for tooling without Kivy
    import logging

    Logger = logging.getLogger(__name__)

try:  # Avoid a hard import cycle if the document module ever imports us.
    from collections.abc import Mapping as _Mapping
except Exception:  # pragma: no cover - Python 3 always has it
    _Mapping = dict

MAX_PAGE_DIMENSION = 10000
MAX_TEXT_LENGTH = 4000
MAX_LAYER_DIMENSION = 20000
MAX_PAGE_PIXELS = 32_000_000
MAX_LAYER_PIXELS = 24_000_000
MAX_IMAGE_PIXELS = 64_000_000
MAX_CACHE_BYTES = 512 * 1024**2

DEFAULT_FONT = 'Montserrat'
DEFAULT_FONT_SIZE = 48.0
DEFAULT_COLOR = '#FFFFFF'
DEFAULT_ALIGN = 'left'
DEFAULT_LINE_SPACING = 1.15
DEFAULT_CROP = {'x': 0.5, 'y': 0.5, 'zoom': 1.0}
IMAGE_FITS = ('contain', 'cover', 'stretch')
TEXT_ALIGNS = ('left', 'center', 'right')

_STATE = threading.local()
_MISSING = object()


# ---------------------------------------------------------------------------
# Small tolerant accessors (LayoutDocument/Layer expose attributes; storage
# documents are mappings)
# ---------------------------------------------------------------------------

def _attr(obj, key, default=None):
    if obj is None:
        return default
    if isinstance(obj, _Mapping):
        return obj.get(key, default)
    value = getattr(obj, key, _MISSING)
    return default if value is _MISSING else value


def _as_float(value, default=None):
    if value is None or isinstance(value, bool):
        return default
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(result):
        return default
    return result


def _as_int(value, default=None):
    number = _as_float(value)
    if number is None:
        return default
    return int(round(number))


def _round_half_up(value):
    """Deterministic rounding of a (possibly negative) pixel coordinate."""
    return int(math.floor(float(value) + 0.5))


def _clamp(value, minimum, maximum):
    return max(minimum, min(maximum, value))


def last_render_warnings():
    """Warnings collected by the most recent ``render_document`` call."""
    return list(getattr(_STATE, 'warnings', ()) or ())


def _warn(warnings, message):
    warnings.append(message)
    Logger.warning('LayerRenderer: %s', message)


def _validate_document(document, warnings):
    """Surface document validation problems as warnings (never raise).

    Renderer contract: malformed but renderable documents render with visible
    warnings; structural problems (unusable page, unloadable font) raise.  Only
    real ``LayoutDocument`` instances are validated here so storage mappings and
    test doubles stay usable.
    """
    try:
        from libs import layout_document

        if not isinstance(document, layout_document.LayoutDocument):
            return
        errors = layout_document.validate_document(document)
    except Exception:  # pragma: no cover - adapter absent/broken: render anyway
        return
    for error in errors:
        _warn(warnings, f'document validation: {error}')


# ---------------------------------------------------------------------------
# Page / layer geometry
# ---------------------------------------------------------------------------

def _page_size(document):
    if document is None:
        raise ValueError('render_document requires a LayoutDocument')
    page = _attr(document, 'page')
    width = _as_int(_attr(page, 'width'))
    height = _as_int(_attr(page, 'height'))
    if width is None or height is None or width < 1 or height < 1:
        raise ValueError(
            f'layout document has an invalid page size: '
            f'{_attr(page, "width")!r} x {_attr(page, "height")!r}'
        )
    if width > MAX_PAGE_DIMENSION or height > MAX_PAGE_DIMENSION:
        raise ValueError(
            f'layout page {width}x{height} exceeds the supported maximum '
            f'{MAX_PAGE_DIMENSION} px'
        )
    if width * height > MAX_PAGE_PIXELS:
        raise ValueError(f'Layout exceeds the {MAX_PAGE_PIXELS} pixel page limit')
    return width, height


def _layer_label(layer, index):
    name = _attr(layer, 'name')
    if isinstance(name, str) and name.strip():
        return f"'{name}'"
    layer_type = _attr(layer, 'type')
    return f'#{index} ({layer_type!r})'


def _layer_geometry(layer, warnings, label):
    x = _as_float(_attr(layer, 'x'))
    y = _as_float(_attr(layer, 'y'))
    width = _as_float(_attr(layer, 'width'))
    height = _as_float(_attr(layer, 'height'))
    if x is None or y is None or width is None or height is None:
        _warn(warnings, f'Layer {label}: invalid geometry; layer skipped')
        return None
    x = int(round(x))
    y = int(round(y))
    width = int(round(width))
    height = int(round(height))
    if width <= 0 or height <= 0:
        _warn(warnings, f'Layer {label}: zero/negative size {width}x{height}; layer skipped')
        return None
    if (
        width > MAX_LAYER_DIMENSION
        or height > MAX_LAYER_DIMENSION
        or width * height > MAX_LAYER_PIXELS
    ):
        _warn(warnings, f'Layer {label}: raster size {width}x{height} is too large; layer skipped')
        return None
    return x, y, width, height


def _iter_layers(document):
    layers = _attr(document, 'layers', [])
    if layers is None:
        return []
    try:
        return list(layers)
    except TypeError:
        return []


def _is_visible(layer):
    value = _attr(layer, 'visible', True)
    if value is None:
        return True
    return bool(value)


def _layer_opacity(layer):
    value = _as_float(_attr(layer, 'opacity'), 1.0)
    if value is None:
        return 1.0
    return _clamp(value, 0.0, 1.0)


def _layer_rotation(layer):
    value = _as_float(_attr(layer, 'rotation'), 0.0) or 0.0
    angle = math.fmod(value, 360.0)
    if angle < 0.0:
        angle += 360.0
    return angle


# ---------------------------------------------------------------------------
# Assets / captures
# ---------------------------------------------------------------------------

def _load_reference_asset(document, entry, warnings, label, asset_id):
    filename = entry.get('filename') if isinstance(entry, _Mapping) else None
    source_filename = _attr(document, 'source_filename')
    if not isinstance(filename, str) or not filename:
        _warn(warnings, f'Image layer {label}: asset {asset_id!r} has no usable reference filename')
        return None
    if not isinstance(source_filename, str) or not source_filename:
        _warn(
            warnings,
            f"Image layer {label}: legacy reference asset {asset_id!r} cannot be "
            f"resolved without the source layout filename",
        )
        return None
    path = filename
    if not os.path.isabs(path):
        path = os.path.join(os.path.dirname(os.path.abspath(source_filename)), filename)
    try:
        with open(path, 'rb') as handle:
            return handle.read()
    except OSError:
        _warn(warnings, f'Image layer {label}: reference asset file not found: {path}')
        return None


def _resolve_asset_bytes(document, asset_id, warnings, label):
    """Return embedded asset bytes using the document adapter, then storage shape."""
    try:
        from libs import layout_document

        data = layout_document.resolve_asset(document, asset_id)
        if data is not None:
            return data
    except Exception:  # pragma: no cover - adapter absent/broken: storage fallback
        pass

    assets = _attr(document, 'assets', {})
    if not isinstance(assets, _Mapping) or asset_id not in assets:
        return None
    entry = assets[asset_id]
    if isinstance(entry, str):
        data_uri = entry
    elif isinstance(entry, _Mapping):
        data_uri = entry.get('data')
        if data_uri is None or (entry.get('kind') == 'reference'):
            return _load_reference_asset(document, entry, warnings, label, asset_id)
    else:
        return None
    if not isinstance(data_uri, str) or not data_uri.startswith('data:') or ',' not in data_uri:
        return None
    encoded = data_uri.split(',', 1)[1]
    try:
        return base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return None


def check_image_size(image, cache=None, channels=3):
    pixels = image.width * image.height
    if pixels > MAX_IMAGE_PIXELS:
        raise ValueError(f'Image exceeds the {MAX_IMAGE_PIXELS} pixel limit')
    used = sum(item.nbytes for item in (cache or {}).values() if item is not None)
    if used + pixels * channels > MAX_CACHE_BYTES:
        raise ValueError('Decoded images exceed the render cache budget')


def _decode_bgra(data, cache=None):
    if not isinstance(data, (bytes, bytearray)) or not data:
        return None
    with Image.open(io.BytesIO(data)) as header:
        check_image_size(header, cache, channels=8)
    buffer = np.frombuffer(bytes(data), np.uint8)
    image = cv2.imdecode(buffer, cv2.IMREAD_UNCHANGED)
    if image is None:
        return None
    if image.ndim == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGRA)
    if image.shape[2] == 3:
        return cv2.cvtColor(image, cv2.COLOR_BGR2BGRA)
    if image.shape[2] == 4:
        return image
    return None


def _load_capture(path, cache, warnings, label):
    if path is None:
        _warn(warnings, f'Photo layer {label}: capture path is missing; layer skipped')
        return None
    try:
        key = os.fspath(path)
    except TypeError:
        _warn(warnings, f'Photo layer {label}: capture reference {path!r} is not a path')
        return None
    if isinstance(key, bytes):
        key = key.decode('utf-8', 'replace')
    if not isinstance(key, str):
        _warn(warnings, f'Photo layer {label}: capture reference {path!r} is not a path')
        return None
    if key in cache:
        return cache[key]
    try:
        with Image.open(key) as header:
            check_image_size(header, cache)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        _warn(warnings, f'Photo layer {label}: capture file could not be read: {exc}')
        return None
    image = cv2.imread(key, cv2.IMREAD_COLOR)
    cache[key] = image
    if image is None:
        _warn(warnings, f'Photo layer {label}: capture file could not be read: {key}')
    return image


# ---------------------------------------------------------------------------
# Layer tiles: (premultiplied BGR float32, alpha float32 in 0..1)
# ---------------------------------------------------------------------------

def _photo_tile(layer, capture_paths, capture_cache, box, warnings, label):
    _, _, width, height = box
    source = _as_int(_attr(layer, 'source'))
    if source is None or source < 0:
        _warn(warnings, f'Photo layer {label}: invalid capture source; layer skipped')
        return None
    if source >= len(capture_paths):
        _warn(
            warnings,
            f'Photo layer {label}: references capture {source} but only '
            f'{len(capture_paths)} capture path(s) were provided; layer skipped',
        )
        return None
    image = _load_capture(capture_paths[source], capture_cache, warnings, label)
    if image is None:
        return None

    crop = _attr(layer, 'crop', None)
    if not isinstance(crop, _Mapping):
        crop = DEFAULT_CROP
    centre_x = _as_float(crop.get('x'), 0.5)
    centre_y = _as_float(crop.get('y'), 0.5)
    zoom = _as_float(crop.get('zoom'), 1.0)
    centre_x = _clamp(0.5 if centre_x is None else centre_x, 0.0, 1.0)
    centre_y = _clamp(0.5 if centre_y is None else centre_y, 0.0, 1.0)
    zoom = max(1.0, 1.0 if zoom is None else zoom)
    try:
        resized = FileUtils.resize_and_crop_zoom(
            image, (height, width), centre=(centre_x, centre_y), zoom=zoom
        )
    except (ValueError, cv2.error) as exc:
        _warn(warnings, f'Photo layer {label}: crop failed ({exc}); layer skipped')
        return None

    # Opaque layer tile: premultiplied colour == colour, alpha 1.
    return resized.astype(np.float32), np.ones((height, width), dtype=np.float32)


def _fit_bgra(image, width, height, fit):
    image_height, image_width = image.shape[:2]
    if image_width <= 0 or image_height <= 0:
        return None
    if fit == 'stretch':
        return cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
    if fit == 'cover':
        return FileUtils.resize_and_crop(image, (height, width))
    # contain: preserve aspect, centre, transparent letterbox.
    scale = min(width / float(image_width), height / float(image_height))
    new_width = max(1, min(width, int(round(image_width * scale))))
    new_height = max(1, min(height, int(round(image_height * scale))))
    resized = cv2.resize(image, (new_width, new_height), interpolation=cv2.INTER_AREA)
    tile = np.zeros((height, width, 4), dtype=np.uint8)
    left = (width - new_width) // 2
    top = (height - new_height) // 2
    tile[top:top + new_height, left:left + new_width] = resized
    return tile


def _image_tile(layer, document, box, warnings, label, asset_cache=None):
    _, _, width, height = box
    asset_id = _attr(layer, 'asset')
    if not isinstance(asset_id, str) or not asset_id:
        _warn(warnings, f'Image layer {label}: no asset id; layer skipped')
        return None
    if asset_cache is not None and asset_id in asset_cache:
        bgra = asset_cache[asset_id]
    else:
        data = _resolve_asset_bytes(document, asset_id, warnings, label)
        if data is None:
            _warn(warnings, f'Image layer {label}: asset {asset_id!r} is missing or unreadable; layer skipped')
            return None
        try:
            bgra = _decode_bgra(data, asset_cache)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            _warn(warnings, f'Image layer {label}: asset is not a decodable image: {exc}')
            return None
        if asset_cache is not None:
            asset_cache[asset_id] = bgra
    if bgra is None:
        _warn(warnings, f'Image layer {label}: asset {asset_id!r} is not a decodable image; layer skipped')
        return None

    fit = _attr(layer, 'fit', 'contain')
    if not isinstance(fit, str):
        fit = 'contain'
    fit = fit.strip().lower()
    if fit not in IMAGE_FITS:
        _warn(warnings, f'Image layer {label}: unknown fit {fit!r}; using contain')
        fit = 'contain'
    tile = _fit_bgra(bgra, width, height, fit)
    if tile is None:
        _warn(warnings, f'Image layer {label}: asset has no pixels; layer skipped')
        return None
    alpha = tile[:, :, 3].astype(np.float32) / 255.0
    pm = tile[:, :, :3].astype(np.float32) * alpha[:, :, None]
    return pm, alpha


def _parse_colour(value, warnings, label):
    """Parse '#RRGGBB' (also '#RGB' / '#RRGGBBAA') into an RGB tuple."""
    if isinstance(value, (tuple, list)) and len(value) >= 3:
        channels = [_as_int(channel, 0) for channel in value[:3]]
        return tuple(_clamp(int(channel), 0, 255) for channel in channels)
    text = value.strip() if isinstance(value, str) else ''
    if text.startswith('#'):
        text = text[1:]
    if len(text) == 3 and all(character in '0123456789abcdefABCDEF' for character in text):
        return tuple(int(character * 2, 16) for character in text)
    if len(text) in (6, 8) and all(character in '0123456789abcdefABCDEF' for character in text):
        return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    _warn(warnings, f'Text layer {label}: invalid colour {value!r}; using {DEFAULT_COLOR}')
    return 255, 255, 255


def _parse_align(value, warnings, label):
    if isinstance(value, str):
        align = value.strip().lower()
        if align in TEXT_ALIGNS:
            return align
    if value is not None:
        _warn(warnings, f'Text layer {label}: invalid alignment {value!r}; using left')
    return 'left'


def _wrap_line(line, font, max_width):
    """Greedy word wrap; a single over-long word is kept and clipped by the box."""
    if not line:
        return ['']
    words = line.split(' ')
    wrapped = []
    current = ''
    for word in words:
        candidate = word if not current else current + ' ' + word
        if current and font.getlength(candidate) > max_width:
            wrapped.append(current)
            current = word
        else:
            current = candidate
    wrapped.append(current)
    return wrapped


def _load_truetype_font(path, pixel_size):
    cache = getattr(_STATE, 'font_cache', None)
    if cache is None:
        cache = {}
        _STATE.font_cache = cache
    key = (path, pixel_size)
    font = cache.get(key)
    if font is None:
        if len(cache) >= 64:
            cache.clear()
        font = ImageFont.truetype(path, pixel_size)
        cache[key] = font
    return font


def _text_tile(layer, box, warnings, label):
    _, _, width, height = box

    text = _attr(layer, 'text')
    if text is None:
        text = ''
    if not isinstance(text, str):
        _warn(warnings, f'Text layer {label}: text is not a string; using its string form')
        text = str(text)
    if len(text) > MAX_TEXT_LENGTH:
        _warn(warnings, f'Text layer {label}: text truncated to {MAX_TEXT_LENGTH} characters')
        text = text[:MAX_TEXT_LENGTH]

    font_name = _attr(layer, 'font', DEFAULT_FONT)
    bold = bool(_attr(layer, 'bold', False))
    italic = bool(_attr(layer, 'italic', False))
    resolution = font_resolver.resolve_font(font_name, bold=bold, italic=italic)
    # The resolver already logged these; record them for the caller/test surfaces.
    warnings.extend(resolution.warnings)
    if not os.path.isfile(resolution.path):
        raise RuntimeError(
            f"Text layer {label}: font {font_name!r} resolved to a missing file: "
            f'{resolution.path}'
        )

    font_size = _as_float(_attr(layer, 'font_size'), DEFAULT_FONT_SIZE)
    if font_size is None or font_size <= 0:
        _warn(warnings, f'Text layer {label}: invalid font size; using {DEFAULT_FONT_SIZE:g}')
        font_size = DEFAULT_FONT_SIZE
    pixel_size = max(1, int(round(font_size * resolution.size_scaler)))
    try:
        font = _load_truetype_font(resolution.path, pixel_size)
    except Exception as exc:
        raise RuntimeError(
            f'Text layer {label}: font {font_name!r} could not be loaded from '
            f'{resolution.path}: {exc}'
        ) from exc

    colour = _parse_colour(_attr(layer, 'color', DEFAULT_COLOR), warnings, label)
    align = _parse_align(_attr(layer, 'align', DEFAULT_ALIGN), warnings, label)
    line_spacing = _as_float(_attr(layer, 'line_spacing'), DEFAULT_LINE_SPACING)
    if line_spacing is None or line_spacing <= 0:
        _warn(warnings, f'Text layer {label}: invalid line spacing; using '
                        f'{DEFAULT_LINE_SPACING:g}')
        line_spacing = DEFAULT_LINE_SPACING

    ascent, descent = font.getmetrics()
    ascent = max(0, int(ascent))
    descent = max(0, int(descent))
    line_height = max(1, ascent + descent)
    gap = int(round(line_height * (line_spacing - 1.0)))
    advance = max(1, line_height + gap)
    stroke = max(1, int(round(pixel_size / 32.0))) if resolution.synthetic_bold else 0
    margin = stroke + 2
    max_line_width = max(1, width - 2 * margin)

    lines = []
    for raw_line in text.split('\n'):
        lines.extend(_wrap_line(raw_line, font, max_line_width))

    canvas = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    fill = (colour[0], colour[1], colour[2], 255)
    direct_draw = None if resolution.synthetic_italic else ImageDraw.Draw(canvas)
    for row_index, line in enumerate(lines):
        top = row_index * advance
        if top >= height:
            break
        if not line:
            continue
        line_width = font.getlength(line)
        if align == 'center':
            x = (width - line_width) / 2.0
        elif align == 'right':
            x = width - line_width
        else:
            x = 0.0
        x = int(round(x))

        draw_kwargs = {'font': font, 'fill': fill, 'anchor': 'la'}
        if stroke:
            draw_kwargs['stroke_width'] = stroke
            draw_kwargs['stroke_fill'] = fill

        if direct_draw is not None:
            direct_draw.text((x, top), line, **draw_kwargs)
        else:
            line_height_px = line_height + 2 * margin
            line_image = Image.new('RGBA', (width, line_height_px), (0, 0, 0, 0))
            ImageDraw.Draw(line_image).text((x, margin), line, **draw_kwargs)
            # Shear each line about its baseline: top leans right, baseline fixed.
            shear = 0.2
            baseline = margin + ascent
            matrix = (1.0, shear, -shear * baseline, 0.0, 1.0, 0.0)
            line_image = line_image.transform(
                line_image.size,
                Image.Transform.AFFINE,
                matrix,
                resample=Image.Resampling.BICUBIC,
            )
            canvas.alpha_composite(line_image, dest=(0, top - margin))

    arr = np.asarray(canvas)
    alpha = arr[:, :, 3].astype(np.float32) / 255.0
    rgb_bgr = arr[:, :, [2, 1, 0]].astype(np.float32)
    return rgb_bgr * alpha[:, :, None], alpha


# ---------------------------------------------------------------------------
# Rotation and composition
# ---------------------------------------------------------------------------

def _rotate_tile(premultiplied, alpha, angle_degrees):
    """Rotate a premultiplied tile clockwise with Pillow, expanding the bounds."""
    height, width = alpha.shape
    angle = math.radians(angle_degrees)
    sine, cosine = abs(math.sin(angle)), abs(math.cos(angle))
    rotated_width = math.ceil(width * cosine + height * sine)
    rotated_height = math.ceil(height * cosine + width * sine)
    if rotated_width * rotated_height > MAX_LAYER_PIXELS:
        raise ValueError('Rotated tile exceeds the pixel limit')
    rgb_u8 = np.clip(np.rint(premultiplied), 0.0, 255.0).astype(np.uint8)
    alpha_u8 = np.clip(np.rint(alpha * 255.0), 0.0, 255.0).astype(np.uint8)
    packed = np.dstack([rgb_u8[:, :, 0], rgb_u8[:, :, 1], rgb_u8[:, :, 2], alpha_u8])
    rotated = Image.fromarray(packed, 'RGBA').rotate(
        -float(angle_degrees),
        resample=Image.Resampling.BICUBIC,
        expand=True,
    )
    rotated = np.asarray(rotated)
    premultiplied_out = np.dstack(
        [rotated[:, :, 0], rotated[:, :, 1], rotated[:, :, 2]]
    ).astype(np.float32)
    alpha_out = rotated[:, :, 3].astype(np.float32) / 255.0
    return np.ascontiguousarray(premultiplied_out), np.ascontiguousarray(alpha_out)


def _composite(canvas, premultiplied, alpha, left, top):
    """Source-over a premultiplied tile onto the opaque BGR canvas (in place)."""
    page_height, page_width = canvas.shape[:2]
    tile_height, tile_width = alpha.shape
    x0 = max(0, left)
    y0 = max(0, top)
    x1 = min(page_width, left + tile_width)
    y1 = min(page_height, top + tile_height)
    if x1 <= x0 or y1 <= y0:
        return

    source_x = x0 - left
    source_y = y0 - top
    region_width = x1 - x0
    region_height = y1 - y0
    pm_sub = premultiplied[source_y:source_y + region_height,
                           source_x:source_x + region_width]
    alpha_sub = alpha[source_y:source_y + region_height,
                      source_x:source_x + region_width]

    if float(alpha_sub.min()) >= 1.0:
        # Fully opaque and unrotated: exact copy (legacy pixel parity path).
        canvas[y0:y1, x0:x1] = np.clip(pm_sub, 0.0, 255.0).astype(np.uint8)
        return

    destination = canvas[y0:y1, x0:x1].astype(np.float32)
    result = pm_sub + (1.0 - alpha_sub)[:, :, None] * destination
    np.clip(result, 0.0, 255.0, out=result)
    canvas[y0:y1, x0:x1] = result.astype(np.uint8)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def render_document(document, capture_paths, *, proof=True):
    """Render a layered document to a page-sized BGR uint8 image.

    Args:
        document: a ``LayoutDocument`` (or an equivalent object/storage mapping)
            as defined by ``libs.layout_document``.
        capture_paths: dense list indexed by capture source: a photo layer with
            ``source == s`` reads ``capture_paths[s]``.  Short/empty lists are
            tolerated with an explicit warning and skipped layers.
        proof: whether this render is the on-screen proof.  It does not change
            the pixel pipeline; lossless export must equal proof exactly.

    Returns:
        ``numpy.ndarray`` of shape ``(page.height, page.width, 3)``, dtype
        ``uint8``, BGR channel order, opaque white page background and all
        layers composited in order.
    """
    _ = proof  # advisory only: proof and export intentionally share one path
    warnings = []
    _STATE.warnings = warnings

    page_width, page_height = _page_size(document)
    _validate_document(document, warnings)
    canvas = np.full((page_height, page_width, 3), 255, dtype=np.uint8)
    capture_paths = list(capture_paths or [])
    capture_cache = {}
    asset_cache = {}

    for index, layer in enumerate(_iter_layers(document)):
        label = _layer_label(layer, index)
        try:
            if not _is_visible(layer):
                continue  # hidden layers are skipped, including their warnings
            opacity = _layer_opacity(layer)
            if opacity <= 0.0:
                continue
            geometry = _layer_geometry(layer, warnings, label)
            if geometry is None:
                continue
            x, y, width, height = geometry

            layer_type = _attr(layer, 'type')
            if layer_type == 'photo':
                tile = _photo_tile(layer, capture_paths, capture_cache, geometry,
                                   warnings, label)
            elif layer_type == 'image':
                tile = _image_tile(layer, document, geometry, warnings, label,
                                   asset_cache=asset_cache)
            elif layer_type == 'text':
                tile = _text_tile(layer, geometry, warnings, label)
            else:
                _warn(warnings, f'Layer {label}: unsupported layer type {layer_type!r}; skipped')
                continue
            if tile is None:
                continue

            premultiplied, alpha = tile
            if opacity < 1.0:
                primary = alpha.astype(np.float32, copy=True) * opacity
                premultiplied = premultiplied * opacity
                alpha = primary

            angle = _layer_rotation(layer)
            if angle > 1e-9:
                premultiplied, alpha = _rotate_tile(premultiplied, alpha, angle)
                centre_x = x + width / 2.0
                centre_y = y + height / 2.0
                left = _round_half_up(centre_x - premultiplied.shape[1] / 2.0)
                top = _round_half_up(centre_y - premultiplied.shape[0] / 2.0)
            else:
                left, top = x, y

            if layer_type == 'photo' and (left >= page_width or top >= page_height
                    or left + alpha.shape[1] <= 0 or top + alpha.shape[0] <= 0):
                _warn(warnings, f'Photo layer {label} is outside the page')
                continue
            _composite(canvas, premultiplied, alpha, left, top)
        except RuntimeError:
            raise
        except Exception as exc:  # never crash a preview on one malformed layer
            _warn(warnings, f'Layer {label}: unexpected render error ({exc}); skipped')

    return canvas
