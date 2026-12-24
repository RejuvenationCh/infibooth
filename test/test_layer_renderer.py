"""Renderer contract tests for ``libs.layer_renderer`` (LAYOUT-V3 section 2).

Synthetic fixtures only: no camera, no browser, no user templates.  Documents are
built with the *documented* LayoutDocument shape from docs/contracts/LAYOUT-V3.md
(page object, ordered layers, embedded assets) so these tests exercise the same
interface ``libs/layout_document.py`` exposes.  A dict-shaped variant is also
covered because storage documents arrive as JSON objects.
"""

import base64
import hashlib
import json
import os
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from libs import layer_renderer, layout_document, layout_schema
from libs.file_utils import FileUtils
from libs.layer_renderer import last_render_warnings, render_document
from libs.template_collage import TemplateCollage


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES_DIR = os.path.join(REPO_ROOT, 'templates')


# ---------------------------------------------------------------------------
# Document / layer builders (documented LayoutDocument shape)
# ---------------------------------------------------------------------------

DEFAULT_LAYER = {
    'id': 'layer', 'type': 'image', 'name': 'Layer',
    'x': 0, 'y': 0, 'width': 100, 'height': 100,
    'rotation': 0.0, 'opacity': 1.0, 'visible': True, 'locked': False,
}


def make_layer(**overrides):
    values = dict(DEFAULT_LAYER)
    values.update(overrides)
    return SimpleNamespace(**values)


def make_document(layers, width=600, height=1800, dpi=300, assets=None):
    return SimpleNamespace(
        id='doc-id',
        name='Test Document',
        description='',
        page=SimpleNamespace(width=width, height=height, dpi=dpi),
        print_options={},
        assets=dict(assets or {}),
        layers=list(layers),
        source_version=3,
        converted_from_legacy=False,
        source_filename=None,
    )


def photo_layer(source=0, crop=None, **overrides):
    values = {
        'type': 'photo', 'name': f'Photo {source}',
        'x': 0, 'y': 0, 'width': 200, 'height': 200,
        'source': source, 'crop': crop if crop is not None else {'x': 0.5, 'y': 0.5, 'zoom': 1.0},
    }
    values.update(overrides)
    return make_layer(**values)


def image_layer(asset, fit='stretch', **overrides):
    values = {
        'type': 'image', 'name': f'Image {asset}',
        'x': 0, 'y': 0, 'width': 200, 'height': 200,
        'asset': asset, 'fit': fit,
    }
    values.update(overrides)
    return make_layer(**values)


def text_layer(text='Halo', **overrides):
    values = {
        'type': 'text', 'name': 'Text',
        'x': 50, 'y': 50, 'width': 400, 'height': 300,
        'text': text, 'font': 'Montserrat', 'font_size': 48,
        'color': '#FF0000', 'align': 'left', 'line_spacing': 1.15,
        'bold': False, 'italic': False,
    }
    values.update(overrides)
    return make_layer(**values)


# ---------------------------------------------------------------------------
# Image helpers (BGR throughout, matching the booth pipeline)
# ---------------------------------------------------------------------------

def write_image(path, image):
    path = str(path)
    assert cv2.imwrite(path, image), f'cv2.imwrite failed for {path}'
    return path


def solid_bgr(width, height, colour):
    return np.full((height, width, 3), colour, dtype=np.uint8)


def gradient_bgr(width=400, height=300):
    """Red channel encodes source x, green encodes source y (crop probes)."""
    x = np.linspace(0, 255, width).astype(np.uint8)
    y = np.linspace(0, 255, height).astype(np.uint8)
    image = np.zeros((height, width, 3), dtype=np.uint8)
    image[:, :, 2] = x
    image[:, :, 1] = y[:, None]
    image[:, :, 0] = 255 - x
    return image


def quadrant_bgr(width=200, height=200, marker=40):
    image = np.zeros((height, width, 3), dtype=np.uint8)
    half_w, half_h = width // 2, height // 2
    image[:half_h, :half_w] = (0, 0, 255)       # red
    image[:half_h, half_w:] = (0, 255, 0)       # green
    image[half_h:, :half_w] = (255, 0, 0)       # blue
    image[half_h:, half_w:] = (0, 255, 255)     # yellow
    top = half_h - marker // 2
    left = half_w - marker // 2
    image[top:top + marker, left:left + marker] = (255, 255, 255)
    return image


def encoded_image_bytes(image_uint8):
    ok, buffer = cv2.imencode('.png', image_uint8)
    assert ok
    return buffer.tobytes()


def data_uri(image_uint8):
    return 'data:image/png;base64,' + base64.b64encode(encoded_image_bytes(image_uint8)).decode('ascii')


def transparent_frame_bgra(width=200, height=200, border=20, colour=(255, 0, 0, 255)):
    """Opaque border, transparent middle, BGRA order as decoded by OpenCV."""
    frame = np.zeros((height, width, 4), dtype=np.uint8)
    frame[:] = (colour[0], colour[1], colour[2], 0)
    frame[:border, :] = colour
    frame[-border:, :] = colour
    frame[:, :border] = colour
    frame[:, -border:] = colour
    return frame


def add_asset(document, asset_id, image_uint8, filename='asset.png'):
    value = {'filename': filename, 'data': data_uri(image_uint8)}
    document.assets[asset_id] = value
    return value


@pytest.fixture()
def capture_path(tmp_path):
    return write_image(tmp_path / 'capture.jpg', gradient_bgr())


# ---------------------------------------------------------------------------
# Page geometry, empty documents, BGR conventions
# ---------------------------------------------------------------------------

def test_page_budget_rejects_before_allocating(monkeypatch):
    monkeypatch.setattr(layer_renderer.np, 'full', lambda *a, **kw: pytest.fail('allocated'))
    with pytest.raises(ValueError, match='pixel'):
        render_document(make_document([], width=10000, height=10000), [])


def test_compressed_image_budget_checked_before_decode(tmp_path, monkeypatch):
    from PIL import Image
    path = tmp_path / 'large.png'
    Image.new('RGB', (128, 128)).save(path)
    monkeypatch.setattr(layer_renderer, 'MAX_IMAGE_PIXELS', 10000, raising=False)
    monkeypatch.setattr(cv2, 'imread', lambda *a, **kw: pytest.fail('decoded'))
    render_document(make_document([photo_layer()]), [path])
    assert any('pixel' in warning for warning in last_render_warnings())


def test_empty_document_renders_white_bgr_page_at_exact_size():
    canvas = render_document(make_document([], width=1200, height=1800), [])
    assert canvas.shape == (1800, 1200, 3)
    assert canvas.dtype == np.uint8
    assert np.all(canvas == 255)


@pytest.mark.parametrize('width,height', [(1200, 1800), (600, 1800), (321, 457)])
def test_page_pixel_sizes_are_exact(width, height, capture_path):
    document = make_document([photo_layer(width=min(width, 200), height=min(height, 200))],
                             width=width, height=height)
    canvas = render_document(document, [capture_path])
    assert canvas.shape == (height, width, 3)


def test_dpi_never_changes_pixel_geometry(capture_path):
    layers = [photo_layer()]
    low = render_document(make_document(layers, width=600, height=1800, dpi=72), [capture_path])
    high = render_document(make_document(layers, width=600, height=1800, dpi=300), [capture_path])
    assert np.array_equal(low, high)


def test_dict_shaped_storage_document_renders_like_object_document(capture_path):
    object_doc = make_document([photo_layer()], width=200, height=200)
    storage_doc = {
        'schema_version': 3,
        'id': 'doc-id',
        'name': 'Stored',
        'page': {'width': 200, 'height': 200, 'dpi': 300},
        'print_options': {},
        'assets': {},
        'layers': [dict(vars(photo_layer()))],
    }
    assert np.array_equal(
        render_document(object_doc, [capture_path]),
        render_document(storage_doc, [capture_path]),
    )


# ---------------------------------------------------------------------------
# Layer order, visibility, opacity, independent image/logo layers
# ---------------------------------------------------------------------------

def test_layers_compose_bottom_to_top():
    blue = solid_bgr(200, 200, (255, 0, 0))
    green = solid_bgr(200, 200, (0, 255, 0))
    document = make_document([
        image_layer('bottom', x=0, y=0, width=200, height=200),
        image_layer('top', x=100, y=100, width=200, height=200),
    ], width=300, height=300)
    add_asset(document, 'bottom', blue)
    add_asset(document, 'top', green)

    canvas = render_document(document, [])
    assert canvas.shape == (300, 300, 3)
    assert tuple(canvas[50, 50]) == (255, 0, 0)      # bottom only
    assert tuple(canvas[150, 150]) == (0, 255, 0)    # top wins in the overlap
    assert tuple(canvas[50, 290]) == (255, 255, 255)  # neither layer covers this corner


def test_layer_reorder_changes_result():
    red = solid_bgr(100, 100, (0, 0, 255))
    green = solid_bgr(100, 100, (0, 255, 0))
    first = make_document([image_layer('a'), image_layer('b')], width=100, height=100)
    second = make_document([image_layer('b'), image_layer('a')], width=100, height=100)
    for document in (first, second):
        add_asset(document, 'a', red)
        add_asset(document, 'b', green)
    first_canvas = render_document(first, [])
    second_canvas = render_document(second, [])
    assert tuple(first_canvas[50, 50]) == (0, 255, 0)
    assert tuple(second_canvas[50, 50]) == (0, 0, 255)
    assert not np.array_equal(first_canvas, second_canvas)


def test_hidden_layers_are_skipped_without_warnings():
    document = make_document([
        image_layer('logo', visible=False, source='missing-source-id'),
    ], width=200, height=200)
    canvas = render_document(document, [])
    assert np.all(canvas == 255)
    assert last_render_warnings() == []


def test_two_independent_image_layers_both_render():
    red = solid_bgr(100, 50, (0, 0, 255))
    green = solid_bgr(50, 100, (0, 255, 0))
    document = make_document([
        image_layer('logo-a', x=20, y=30, width=100, height=50),
        image_layer('logo-b', x=300, y=200, width=50, height=100),
    ], width=600, height=1800)
    add_asset(document, 'logo-a', red)
    add_asset(document, 'logo-b', green)
    canvas = render_document(document, [])
    assert tuple(canvas[50, 50]) == (0, 0, 255)
    assert tuple(canvas[250, 320]) == (0, 255, 0)
    assert tuple(canvas[50, 320]) == (255, 255, 255)


def test_opacity_blends_towards_the_page():
    blue = solid_bgr(100, 100, (255, 0, 0))
    document = make_document([image_layer('logo', x=0, y=0, width=100, height=100,
                                          opacity=0.5)], width=100, height=100)
    add_asset(document, 'logo', blue)
    canvas = render_document(document, [])
    b, g, r = (int(value) for value in canvas[50, 50])
    assert b == 255
    assert 126 <= g <= 128
    assert 126 <= r <= 128


def test_zero_opacity_is_invisible():
    blue = solid_bgr(100, 100, (255, 0, 0))
    document = make_document([image_layer('logo', opacity=0.0)], width=100, height=100)
    add_asset(document, 'logo', blue)
    assert np.all(render_document(document, []) == 255)


# ---------------------------------------------------------------------------
# Photos: source routing and per-layer crops
# ---------------------------------------------------------------------------

def test_photo_layer_uses_its_capture_source(tmp_path):
    first = write_image(tmp_path / 'a.png', solid_bgr(300, 200, (255, 0, 0)))
    second = write_image(tmp_path / 'b.png', solid_bgr(300, 200, (0, 255, 0)))
    document = make_document([
        photo_layer(source=1, x=0, y=0),
        photo_layer(source=0, x=200, y=0),
    ], width=400, height=200)
    canvas = render_document(document, [first, second])
    assert tuple(canvas[100, 100]) == (0, 255, 0)
    assert tuple(canvas[100, 300]) == (255, 0, 0)


def test_photo_crop_matches_v2_reference_pixels(capture_path):
    source = cv2.imread(capture_path, cv2.IMREAD_COLOR)
    crop = {'x': 0.25, 'y': 0.75, 'zoom': 1.7}
    document = make_document([photo_layer(source=0, crop=crop, x=40, y=60,
                                          width=260, height=300)], width=600, height=400)
    canvas = render_document(document, [capture_path])
    expected = FileUtils.resize_and_crop_zoom(
        source, (300, 260), centre=(0.25, 0.75), zoom=1.7
    )
    assert np.array_equal(canvas[60:360, 40:300], expected)


def test_repeated_source_with_different_crops(capture_path):
    source = cv2.imread(capture_path, cv2.IMREAD_COLOR)
    left_crop = {'x': 0.2, 'y': 0.5, 'zoom': 1.0}
    right_crop = {'x': 0.8, 'y': 0.5, 'zoom': 2.0}
    document = make_document([
        photo_layer(source=0, crop=left_crop, x=0, y=0, width=200, height=200),
        photo_layer(source=0, crop=right_crop, x=200, y=0, width=200, height=200),
    ], width=400, height=200)
    canvas = render_document(document, [capture_path])
    left_expected = FileUtils.resize_and_crop_zoom(source, (200, 200), (0.2, 0.5), 1.0)
    right_expected = FileUtils.resize_and_crop_zoom(source, (200, 200), (0.8, 0.5), 2.0)
    assert np.array_equal(canvas[0:200, 0:200], left_expected)
    assert np.array_equal(canvas[0:200, 200:400], right_expected)
    assert not np.array_equal(left_expected, right_expected)


def test_missing_capture_warns_and_skips_layer(tmp_path):
    document = make_document([photo_layer(source=3)], width=200, height=200)
    canvas = render_document(document, [write_image(tmp_path / 'only.png',
                                                   solid_bgr(10, 10, (0, 0, 255)))])
    assert canvas.shape == (200, 200, 3)
    assert np.all(canvas == 255)
    warnings = last_render_warnings()
    assert any('capture' in warning.lower() for warning in warnings)


def test_photo_layer_with_missing_file_warns_and_skips(tmp_path):
    document = make_document([photo_layer(source=0)], width=200, height=200)
    canvas = render_document(document, [str(tmp_path / 'nope.jpg')])
    assert np.all(canvas == 255)
    assert any('capture' in warning.lower() for warning in last_render_warnings())


# ---------------------------------------------------------------------------
# Image layers: fit modes, transparency, missing assets
# ---------------------------------------------------------------------------

def test_transparent_frame_over_photograph(tmp_path):
    capture = write_image(tmp_path / 'frame-shot.png', solid_bgr(200, 200, (0, 0, 255)))
    document = make_document([
        photo_layer(source=0, x=0, y=0, width=200, height=200),
        image_layer('frame', fit='stretch', x=0, y=0, width=200, height=200),
    ], width=200, height=200)
    add_asset(document, 'frame', transparent_frame_bgra(200, 200, border=20))
    canvas = render_document(document, [capture])
    assert tuple(canvas[0, 0]) == (255, 0, 0)       # opaque frame border (BGR blue)
    assert tuple(canvas[100, 100]) == (0, 0, 255)   # photo visible through the hole
    assert tuple(canvas[10, 100]) == (255, 0, 0)


def test_image_fit_contain_letterboxes_transparently():
    logo = solid_bgr(200, 100, (0, 255, 0))
    document = make_document([image_layer('logo', fit='contain', x=20, y=30,
                                          width=100, height=100)], width=200, height=200)
    add_asset(document, 'logo', logo)
    canvas = render_document(document, [])
    # 200x100 logo contained in a 100x100 box -> 100x50, vertically centred.
    assert tuple(canvas[35, 25]) == (255, 255, 255)  # letterbox top
    assert tuple(canvas[55, 25]) == (0, 255, 0)      # logo content
    assert tuple(canvas[80, 25]) == (0, 255, 0)
    assert tuple(canvas[110, 25]) == (255, 255, 255)  # letterbox bottom


def test_image_fit_cover_center_crops():
    logo = gradient_bgr(300, 120)
    document = make_document([image_layer('logo', fit='cover', x=0, y=0,
                                          width=100, height=100)], width=100, height=100)
    add_asset(document, 'logo', logo)
    canvas = render_document(document, [])
    expected = FileUtils.resize_and_crop(logo, (100, 100))
    assert np.array_equal(canvas, expected)


def test_image_fit_stretch_fills_layer_box():
    logo = solid_bgr(100, 40, (0, 0, 255))
    document = make_document([image_layer('logo', fit='stretch', x=10, y=20,
                                          width=200, height=100)], width=300, height=300)
    add_asset(document, 'logo', logo)
    canvas = render_document(document, [])
    assert np.all(canvas[20:120, 10:210] == np.array([0, 0, 255], dtype=np.uint8))


def test_missing_asset_warns_and_skips():
    document = make_document([image_layer('does-not-exist')], width=200, height=200)
    canvas = render_document(document, [])
    assert np.all(canvas == 255)
    warnings = last_render_warnings()
    assert any('asset' in warning.lower() for warning in warnings)


def test_invalid_asset_bytes_warn_and_skip():
    document = make_document([image_layer('broken')], width=200, height=200)
    document.assets['broken'] = {'filename': 'broken.png', 'data': 'data:image/png;base64,bm90LWFuLWltYWdl'}
    canvas = render_document(document, [])
    assert np.all(canvas == 255)
    assert any('asset' in warning.lower() for warning in last_render_warnings())


def test_asset_value_may_be_a_plain_data_uri():
    logo = solid_bgr(50, 50, (0, 255, 0))
    document = make_document([image_layer('inline', fit='stretch', width=50, height=50)],
                             width=50, height=50)
    document.assets['inline'] = data_uri(logo)
    canvas = render_document(document, [])
    assert tuple(canvas[25, 25]) == (0, 255, 0)


# ---------------------------------------------------------------------------
# Text layers: Unicode, multiline alignment, font attributes, warnings
# ---------------------------------------------------------------------------

def _ink_mask(canvas):
    return np.any(canvas != 255, axis=2)


def _ink_bbox(canvas):
    mask = _ink_mask(canvas)
    ys, xs = np.nonzero(mask)
    assert xs.size, 'expected rendered text ink'
    return xs.min(), ys.min(), xs.max(), ys.max()


def _has_colour(canvas, bgr, tolerance=40):
    target = np.array(bgr, dtype=np.int16)
    delta = np.abs(canvas.astype(np.int16) - target).max(axis=2)
    return bool(np.any(delta <= tolerance))


def test_text_renders_unicode_indonesian_multiline():
    document = make_document([text_layer(
        text='Selamat datang di InfiBooth!\nCafé naïve — “terima kasih”',
    )], width=600, height=400)
    canvas = render_document(document, [])
    mask = _ink_mask(canvas)
    assert mask.sum() > 500
    assert _has_colour(canvas, (0, 0, 255))  # '#FF0000' in BGR
    # Two lines produce ink in separated horizontal bands.
    rows = np.nonzero(mask.any(axis=1))[0]
    bands = np.split(rows, np.where(np.diff(rows) > 1)[0] + 1)
    assert len(bands) >= 2


def test_text_alignment_left_center_right():
    lines = 'Halo\nSelamat datang di InfiBooth'
    results = {}
    for align in ('left', 'center', 'right'):
        document = make_document([text_layer(text=lines, align=align, x=100, y=50,
                                             width=400, height=300)], width=600, height=400)
        results[align] = _ink_bbox(render_document(document, []))

    left_x0 = results['left'][0]
    right_x1 = results['right'][2]
    center_mid = (results['center'][0] + results['center'][2]) / 2.0

    assert abs(left_x0 - 100) <= 4, results
    assert abs(right_x1 - 500) <= 4, results
    assert abs(center_mid - 300) <= 5, results


def test_text_alignment_applies_to_shorter_lines_too():
    text = 'Halo\nSelamat datang di InfiBooth'
    document = make_document([text_layer(text=text, align='center', x=100, y=50,
                                         width=400, height=300)], width=600, height=400)
    canvas = render_document(document, [])
    mask = _ink_mask(canvas)
    rows = np.nonzero(mask.any(axis=1))[0]
    bands = np.split(rows, np.where(np.diff(rows) > 1)[0] + 1)
    assert len(bands) >= 2
    first_band = mask[bands[0][0]:bands[0][-1] + 1]
    xs = np.nonzero(first_band.any(axis=0))[0]
    first_line_mid = (xs.min() + xs.max()) / 2.0
    assert abs(first_line_mid - 300) <= 6


def test_text_colour_hex_is_rgb_not_bgr():
    # '#FF7F00' is orange in RGB -> BGR (0, 127, 255); the reverse would be blue-ish.
    document = make_document([text_layer(color='#FF7F00')], width=300, height=200)
    canvas = render_document(document, [])
    assert _has_colour(canvas, (0, 127, 255), tolerance=30)
    assert not _has_colour(canvas, (255, 127, 0), tolerance=10)


def test_text_font_size_and_bold_and_italic_change_rendering():
    small = render_document(make_document([text_layer(font_size=24)], width=600, height=400), [])
    large = render_document(make_document([text_layer(font_size=72)], width=600, height=400), [])
    regular = render_document(make_document([text_layer(bold=False, italic=False)],
                                            width=600, height=400), [])
    bold = render_document(make_document([text_layer(bold=True)], width=600, height=400), [])
    italic = render_document(make_document([text_layer(italic=True)], width=600, height=400), [])

    assert _ink_mask(large).sum() > _ink_mask(small).sum()
    assert not np.array_equal(regular, bold)
    assert not np.array_equal(regular, italic)
    assert any('italic' in warning.lower() for warning in last_render_warnings())


def test_text_line_spacing_increases_block_height():
    text = 'Halo dunia\nSelamat datang'
    tight = render_document(make_document([text_layer(text=text, line_spacing=1.0)],
                                          width=600, height=400), [])
    loose = render_document(make_document([text_layer(text=text, line_spacing=2.2)],
                                          width=600, height=400), [])
    tight_bbox = _ink_bbox(tight)
    loose_bbox = _ink_bbox(loose)
    assert (loose_bbox[3] - loose_bbox[1]) > (tight_bbox[3] - tight_bbox[1])


def test_text_wraps_within_layer_width():
    long_text = 'Selamat datang di InfiBooth silakan pilih acara dan cetak foto'
    narrow = render_document(make_document([text_layer(text=long_text, width=200,
                                                       align='left')],
                                           width=300, height=600), [])
    xs = np.nonzero(_ink_mask(narrow).any(axis=0))[0]
    assert xs.max() <= 250  # layer x=50 + width 200
    rows = np.nonzero(_ink_mask(narrow).any(axis=1))[0]
    bands = np.split(rows, np.where(np.diff(rows) > 1)[0] + 1)
    assert len(bands) >= 3


def test_missing_font_falls_back_with_visible_warning():
    document = make_document([text_layer(font='Some Font That Is Not Installed 123')],
                             width=600, height=400)
    canvas = render_document(document, [])
    assert _ink_mask(canvas).sum() > 200
    warnings = last_render_warnings()
    assert any('font' in warning.lower() for warning in warnings)
    assert any('not installed' in warning.lower() for warning in warnings)


def test_unreadable_font_is_an_explicit_error(monkeypatch):
    monkeypatch.setattr('libs.font_resolver.BUNDLED_FONT_DIR', '/nonexistent/fonts')
    document = make_document([text_layer(font='Montserrat')], width=300, height=200)
    with pytest.raises(RuntimeError):
        render_document(document, [])


# ---------------------------------------------------------------------------
# Rotation: clockwise, about the unrotated centre, no stretch/shift
# ---------------------------------------------------------------------------

def test_rotation_90_clockwise_exact_and_centred(tmp_path):
    capture = write_image(tmp_path / 'quadrant.png', quadrant_bgr(200, 200))
    document = make_document([photo_layer(source=0, x=100, y=300, width=200, height=200,
                                          rotation=90.0)], width=600, height=1800)
    canvas = render_document(document, [capture])
    unrotated = FileUtils.resize_and_crop_zoom(
        cv2.imread(capture, cv2.IMREAD_COLOR), (200, 200)
    )
    expected = np.rot90(unrotated, k=3)  # clockwise
    assert np.array_equal(canvas[300:500, 100:300], expected)


def test_rotation_90_non_square_keeps_centre(tmp_path):
    capture = write_image(tmp_path / 'wide.png', gradient_bgr(400, 120))
    layer = photo_layer(source=0, x=100, y=300, width=300, height=100, rotation=90.0)
    canvas = render_document(make_document([layer], width=600, height=700), [capture])
    tile = FileUtils.resize_and_crop_zoom(cv2.imread(capture, cv2.IMREAD_COLOR), (100, 300))
    expected = np.rot90(tile, k=3)  # (300, 100)
    # Unrotated centre (250, 350) must stay: rotated rect is 100x300 at (200, 200).
    assert np.array_equal(canvas[200:500, 200:300], expected)
    assert tuple(canvas[199, 250]) == (255, 255, 255)
    assert tuple(canvas[500, 250]) == (255, 255, 255)


def test_rotation_arbitrary_is_clockwise_without_stretch_or_shift(tmp_path):
    tile = np.zeros((200, 200, 3), dtype=np.uint8)
    markers = {
        'red': (0, 0, 255),
        'green': (0, 255, 0),
        'blue': (255, 0, 0),
        'yellow': (0, 255, 255),
    }
    positions = {'red': (30, 30), 'green': (170, 30), 'blue': (30, 170), 'yellow': (170, 170)}
    for name, (x, y) in positions.items():
        tile[y - 6:y + 6, x - 6:x + 6] = markers[name]
    tile[94:106, 94:106] = (255, 0, 255)  # magenta centre marker
    capture = write_image(tmp_path / 'markers.png', tile)

    def marker_centroids(canvas):
        masks = {
            'red': (canvas[:, :, 2] > 180) & (canvas[:, :, 1] < 80) & (canvas[:, :, 0] < 80),
            'green': (canvas[:, :, 1] > 180) & (canvas[:, :, 2] < 80) & (canvas[:, :, 0] < 80),
            'blue': (canvas[:, :, 0] > 180) & (canvas[:, :, 1] < 80) & (canvas[:, :, 2] < 80),
            'yellow': (canvas[:, :, 2] > 180) & (canvas[:, :, 1] > 180) & (canvas[:, :, 0] < 80),
        }
        centroids = {}
        for name, mask in masks.items():
            ys, xs = np.nonzero(mask)
            assert xs.size, f'marker {name} missing'
            centroids[name] = (xs.mean(), ys.mean())
        return centroids

    layer_kwargs = dict(source=0, x=200, y=600, width=200, height=200)
    straight = render_document(make_document([photo_layer(**layer_kwargs)], width=600,
                                              height=1800), [capture])
    rotated = render_document(make_document([photo_layer(rotation=30.0, **layer_kwargs)],
                                            width=600, height=1800), [capture])

    before = marker_centroids(straight)
    after = marker_centroids(rotated)
    centre = (300.0, 700.0)

    assert tuple(rotated[700, 300]) == (255, 0, 255)  # centre pixel unmoved
    mean_after = np.mean(np.array(list(after.values())), axis=0)
    assert abs(mean_after[0] - centre[0]) <= 2.0
    assert abs(mean_after[1] - centre[1]) <= 2.0

    for name in markers:
        bx, by = before[name]
        ax, ay = after[name]
        before_radius = np.hypot(bx - centre[0], by - centre[1])
        after_radius = np.hypot(ax - centre[0], ay - centre[1])
        assert abs(after_radius - before_radius) <= 2.0, name  # no stretch
        before_angle = np.degrees(np.arctan2(by - centre[1], bx - centre[0]))
        after_angle = np.degrees(np.arctan2(ay - centre[1], ax - centre[0]))
        delta = (after_angle - before_angle + 180.0) % 360.0 - 180.0
        assert abs(delta - 30.0) <= 3.0, (name, delta)  # clockwise


# ---------------------------------------------------------------------------
# Clipping at page edges
# ---------------------------------------------------------------------------

def test_layers_clip_at_page_edges():
    red = solid_bgr(200, 200, (0, 0, 255))
    document = make_document([
        image_layer('red', x=-50, y=-50, width=100, height=100),
    ], width=200, height=200)
    add_asset(document, 'red', red)
    canvas = render_document(document, [])
    assert canvas.shape == (200, 200, 3)
    assert tuple(canvas[0, 0]) == (0, 0, 255)
    assert tuple(canvas[49, 49]) == (0, 0, 255)
    assert tuple(canvas[51, 51]) == (255, 255, 255)


def test_layer_fully_outside_page_is_ignored():
    red = solid_bgr(50, 50, (0, 0, 255))
    document = make_document([image_layer('red', x=500, y=500, width=50, height=50)],
                             width=200, height=200)
    add_asset(document, 'red', red)
    assert np.all(render_document(document, []) == 255)


# ---------------------------------------------------------------------------
# Proof/export parity and non-destructive rendering
# ---------------------------------------------------------------------------

def _complex_document(capture_path, tmp_path):
    frame = transparent_frame_bgra(200, 200, border=20)
    document = make_document([
        photo_layer(source=0, x=20, y=20, width=200, height=200,
                    crop={'x': 0.3, 'y': 0.7, 'zoom': 1.4}),
        image_layer('frame', fit='stretch', x=20, y=20, width=200, height=200, opacity=0.85),
        text_layer(text='InfiBooth\nSelamat datang', x=40, y=260, width=400, height=200,
                   color='#FFFFFF', align='center', rotation=-12.5),
        photo_layer(source=0, x=250, y=20, width=120, height=120, rotation=33.0,
                    crop={'x': 0.6, 'y': 0.4, 'zoom': 1.1}),
        image_layer('frame', fit='contain', x=10, y=900, width=400, height=600),
    ], width=600, height=1800)
    add_asset(document, 'frame', frame)
    return document


def test_proof_and_export_use_identical_pixels(capture_path):
    document = _complex_document(capture_path, None)
    proof = render_document(document, [capture_path], proof=True)
    export = render_document(document, [capture_path], proof=False)
    assert np.array_equal(proof, export)


def test_lossless_png_export_equals_proof_exactly(capture_path, tmp_path):
    document = _complex_document(capture_path, tmp_path)
    proof = render_document(document, [capture_path])
    png_path = str(tmp_path / 'export.png')
    assert cv2.imwrite(png_path, proof)
    written = cv2.imread(png_path, cv2.IMREAD_UNCHANGED)
    assert written.shape == proof.shape
    assert np.array_equal(written, proof)


def test_jpeg_export_differs_only_by_compression(capture_path, tmp_path):
    document = _complex_document(capture_path, tmp_path)
    proof = render_document(document, [capture_path])
    jpeg_path = str(tmp_path / 'export.jpg')
    assert cv2.imwrite(jpeg_path, proof, [cv2.IMWRITE_JPEG_QUALITY, 95])
    written = cv2.imread(jpeg_path, cv2.IMREAD_COLOR)
    assert written.shape == proof.shape
    # Lossy JPEG cannot be bit-identical; the difference must stay compression-sized.
    assert not np.array_equal(written, proof)
    mean_abs_diff = np.abs(written.astype(np.int16) - proof.astype(np.int16)).mean()
    assert mean_abs_diff < 6.0


def test_render_does_not_modify_capture_files(capture_path):
    with open(capture_path, 'rb') as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    stat_before = os.stat(capture_path)

    document = _complex_document(capture_path, None)
    render_document(document, [capture_path])
    render_document(document, [capture_path], proof=False)

    with open(capture_path, 'rb') as handle:
        assert hashlib.sha256(handle.read()).hexdigest() == digest
    stat_after = os.stat(capture_path)
    assert stat_after.st_mtime_ns == stat_before.st_mtime_ns
    assert stat_after.st_size == stat_before.st_size


# ---------------------------------------------------------------------------
# Real layout_document integration (adapter b729286) + legacy pixel parity
# ---------------------------------------------------------------------------

def _patterned_bgr(width, height, seed):
    rng = np.random.default_rng(seed)
    image = rng.integers(0, 256, size=(height, width, 3), dtype=np.uint8)
    cv2.putText(image, f'CAPTURE {seed}', (30, height // 2),
                cv2.FONT_HERSHEY_SIMPLEX, 1.5, (255, 255, 255), 3, cv2.LINE_AA)
    return image


def _write_captures(tmp_path, count=3):
    return [
        write_image(tmp_path / f'parity-capture{index}.jpg',
                    _patterned_bgr(800, 600, index + 1))
        for index in range(count)
    ]


def test_real_layout_document_renders_photo_and_text(tmp_path):
    capture = write_image(tmp_path / 'real.png', gradient_bgr(400, 300))
    storage = {
        'schema_version': 3,
        'id': 'a' * 32,
        'name': 'Real Document',
        'description': '',
        'page': {'width': 400, 'height': 300, 'dpi': 300},
        'print_options': {'print_params': {}, 'duplicate_horizontal': False,
                          'duplicate_vertical': False},
        'assets': {},
        'layers': [
            {'id': 'b' * 32, 'type': 'photo', 'name': 'Photo',
             'x': 0, 'y': 0, 'width': 200, 'height': 200,
             'rotation': 0, 'opacity': 1, 'visible': True, 'locked': False,
             'source': 0, 'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0}},
            {'id': 'c' * 32, 'type': 'text', 'name': 'Caption',
             'x': 210, 'y': 20, 'width': 180, 'height': 200,
             'rotation': 0, 'opacity': 1, 'visible': True, 'locked': False,
             'text': 'Halo dunia', 'font': 'Montserrat', 'font_size': 32,
             'color': '#FF0000', 'align': 'left', 'line_spacing': 1.15,
             'bold': False, 'italic': False},
        ],
    }
    document = layout_document.load_document(storage)
    assert isinstance(document, layout_document.LayoutDocument)
    canvas = render_document(document, [capture])
    expected_photo = FileUtils.resize_and_crop_zoom(
        cv2.imread(capture, cv2.IMREAD_COLOR), (200, 200)
    )
    assert np.array_equal(canvas[0:200, 0:200], expected_photo)
    assert _ink_mask(canvas[:, 210:]).sum() > 100


@pytest.mark.parametrize('template_name', ['strip.json', 'fullpage.json'])
def test_legacy_template_conversion_is_pixel_identical(template_name, tmp_path):
    """v1 -> v3 in-memory conversion must not change a single rendered pixel."""
    captures = _write_captures(tmp_path)
    template_path = os.path.join(TEMPLATES_DIR, template_name)
    with open(template_path, encoding='utf-8') as handle:
        data = json.load(handle)

    legacy_canvas = TemplateCollage(template_path).assemble(list(captures))
    document = layout_document.load_document(data, source_filename=template_path)
    assert document.converted_from_legacy is True

    rendered = render_document(document, captures)
    assert rendered.shape == legacy_canvas.shape
    assert np.array_equal(rendered, legacy_canvas)


def test_v2_conversion_with_crops_and_alpha_is_pixel_identical(tmp_path):
    captures = _write_captures(tmp_path, count=2)
    background = gradient_bgr(600, 400)
    foreground = np.zeros((400, 600, 4), dtype=np.uint8)
    foreground[20:120, 40:560] = (255, 0, 0, 200)   # translucent BGRA band
    foreground[:, 280:320] = (0, 255, 0, 90)
    storage = {
        'schema_version': 2,
        'name': 'Converted v2',
        'page': {'width': 600, 'height': 400},
        'photos': [
            {'x': 20, 'y': 20, 'width': 260, 'height': 300, 'source': 1,
             'crop': {'x': 0.25, 'y': 0.6, 'zoom': 1.3}},
            {'x': 310, 'y': 20, 'width': 260, 'height': 300, 'source': 0,
             'crop': {'x': 0.75, 'y': 0.4, 'zoom': 2.0}},
        ],
        'background': data_uri(background),
        'foreground': data_uri(foreground),
    }
    template_path = tmp_path / 'converted_v2.json'
    template_path.write_text(json.dumps(storage), encoding='utf-8')

    legacy_canvas = TemplateCollage(str(template_path)).assemble(list(captures))
    document = layout_document.load_document(
        storage, source_filename=str(template_path)
    )
    rendered = render_document(document, captures)
    assert np.array_equal(rendered, legacy_canvas)


def test_legacy_reference_artwork_resolves_from_source_filename(tmp_path):
    captures = _write_captures(tmp_path, count=1)
    write_image(tmp_path / 'background.png', gradient_bgr(300, 200))
    storage = {
        'name': 'File Artwork',
        'page': {'width': 300, 'height': 200},
        'photos': [{'x': 10, 'y': 10, 'width': 120, 'height': 150}],
        'background': 'background.png',
    }
    template_path = tmp_path / 'file_artwork.json'
    template_path.write_text(json.dumps(storage), encoding='utf-8')

    legacy_canvas = TemplateCollage(str(template_path)).assemble(list(captures))
    document = layout_document.load_document(
        storage, source_filename=str(template_path)
    )
    assert [value.get('kind') for value in document.assets.values()] == ['reference']
    rendered = render_document(document, captures)
    assert np.array_equal(rendered, legacy_canvas)


# ---------------------------------------------------------------------------
# TemplateCollage v3 integration (public signatures + proof/export parity)
# ---------------------------------------------------------------------------

def _v3_storage(duplicate_horizontal=False):
    logo = solid_bgr(400, 100, (0, 255, 0))
    return {
        'schema_version': 3,
        'id': 'f' * 32,
        'name': 'Layered Three',
        'description': 'v3 integration test',
        'page': {'width': 400, 'height': 300, 'dpi': 300},
        'print_options': {
            'print_params': {'PageSize': 'w288h432'},
            'duplicate_horizontal': duplicate_horizontal,
            'duplicate_vertical': False,
        },
        'assets': {
            'logo': {'filename': 'logo.png', 'data': data_uri(logo)},
        },
        'layers': [
            {'id': 'a' * 32, 'type': 'photo', 'name': 'Photo A',
             'x': 0, 'y': 0, 'width': 200, 'height': 200,
             'rotation': 0, 'opacity': 1, 'visible': True, 'locked': False,
             'source': 0, 'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0}},
            {'id': 'b' * 32, 'type': 'photo', 'name': 'Photo B',
             'x': 200, 'y': 0, 'width': 200, 'height': 200,
             'rotation': 0, 'opacity': 1, 'visible': True, 'locked': False,
             'source': 0, 'crop': {'x': 0.25, 'y': 0.75, 'zoom': 1.5}},
            {'id': 'c' * 32, 'type': 'text', 'name': 'Title',
             'x': 200, 'y': 0, 'width': 200, 'height': 200,
             'rotation': 0, 'opacity': 1, 'visible': True, 'locked': False,
             'text': 'Halo dunia', 'font': 'Montserrat', 'font_size': 32,
             'color': '#FFFFFF', 'align': 'center', 'line_spacing': 1.15,
             'bold': False, 'italic': False},
            {'id': 'd' * 32, 'type': 'image', 'name': 'Logo',
             'x': 0, 'y': 200, 'width': 400, 'height': 100,
             'rotation': 0, 'opacity': 1, 'visible': True, 'locked': False,
             'asset': 'logo', 'fit': 'stretch'},
        ],
    }


def _write_v3_template(tmp_path, duplicate_horizontal=False):
    storage = _v3_storage(duplicate_horizontal=duplicate_horizontal)
    path = tmp_path / 'layered_v3.json'
    path.write_text(json.dumps(storage), encoding='utf-8')
    return str(path), storage


def test_template_collage_v3_metadata_and_shared_renderer(tmp_path):
    template_path, storage = _write_v3_template(tmp_path)
    collage = TemplateCollage(template_path)

    assert collage.get_name() == 'Layered Three'
    assert collage.get_description() == 'v3 integration test'
    assert collage.get_capture_count() == 1      # both photo layers share source 0
    assert collage.get_slot_count() == 2
    assert collage.get_photos_required() == 2
    assert collage.get_slot_sources() == [0, 0]
    assert collage.get_capture_aspect_ratio() is None
    assert abs(collage.get_aspect_ratio() - 1.0) < 1e-9
    assert collage.get_print_params() == {'PageSize': 'w288h432'}
    assert collage.uses_print_version() is False

    captures = _write_captures(tmp_path, count=1)
    canvas = collage.assemble(captures)
    expected = render_document(layout_document.load_document(storage), captures)
    assert canvas.shape == (300, 400, 3)
    assert np.array_equal(canvas, expected)


def test_template_collage_v3_output_files_and_print_duplication(tmp_path):
    template_path, _ = _write_v3_template(tmp_path, duplicate_horizontal=True)
    collage = TemplateCollage(template_path)
    assert collage.uses_print_version() is True
    captures = _write_captures(tmp_path, count=1)
    output_path = str(tmp_path / 'collage.jpg')

    base = collage.assemble(captures, output_path=output_path, for_print=False)
    assert os.path.isfile(output_path)
    assert os.path.isfile(FileUtils.get_small_path(output_path))

    printed = collage.assemble(captures, output_path=output_path, for_print=True)
    assert printed.shape == (base.shape[0], base.shape[1] * 2, 3)
    assert np.array_equal(printed[:, :base.shape[1]], base)
    assert np.array_equal(printed[:, base.shape[1]:], base)
    assert os.path.isfile(output_path.replace('.jpg', '_print.jpg'))


def test_template_collage_v3_preview_uses_dummy_renderer(tmp_path):
    template_path, _ = _write_v3_template(tmp_path)
    collage = TemplateCollage(template_path)
    preview_path = collage.get_preview()
    assert os.path.isfile(preview_path)
    preview = cv2.imread(preview_path)
    assert preview is not None
    assert preview.size > 0
    assert collage.get_preview() == preview_path  # cached


def test_template_collage_v3_hidden_photo_layers_still_need_captures(tmp_path):
    storage = _v3_storage()
    hidden = dict(storage['layers'][0])
    hidden['id'] = 'e' * 32
    hidden['visible'] = False
    hidden['source'] = 2
    storage['layers'].append(hidden)
    template_path = tmp_path / 'hidden.json'
    template_path.write_text(json.dumps(storage), encoding='utf-8')
    collage = TemplateCollage(str(template_path))
    assert collage.get_capture_count() == 3
    assert collage.get_slot_sources() == [0, 0, 2]
    # Hidden layer is not rendered but the document still requires three captures.
    captures = _write_captures(tmp_path, count=3)
    canvas = collage.assemble(captures)
    assert canvas.shape == (300, 400, 3)


def test_template_collage_unknown_future_version_fails_visibly(tmp_path):
    template_path = tmp_path / 'future.json'
    template_path.write_text(json.dumps({
        'schema_version': 4,
        'name': 'Future',
        'page': {'width': 100, 'height': 100},
        'layers': [],
    }), encoding='utf-8')
    with pytest.raises(layout_document.UnsupportedLayoutVersion):
        TemplateCollage(str(template_path))


def test_renderer_surfaces_document_validation_errors_as_warnings(tmp_path):
    capture = write_image(tmp_path / 'validation-capture.png', gradient_bgr(200, 200))
    storage = {
        'schema_version': 3,
        'id': '9' * 32,
        'name': 'Invalid Sources',
        'page': {'width': 200, 'height': 200, 'dpi': 300},
        'print_options': {'print_params': {}, 'duplicate_horizontal': False,
                          'duplicate_vertical': False},
        'assets': {},
        'layers': [
            {'id': '8' * 32, 'type': 'photo', 'name': 'Sparse Source',
             'x': 0, 'y': 0, 'width': 200, 'height': 200,
             'rotation': 0, 'opacity': 1, 'visible': True, 'locked': False,
             'source': 3, 'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0}},
        ],
    }
    document = layout_document.load_document(storage)
    canvas = render_document(document, [capture])
    assert canvas.shape == (200, 200, 3)
    warnings = last_render_warnings()
    assert any('document validation' in warning for warning in warnings)
    assert any('capture' in warning.lower() for warning in warnings)


def test_template_collage_v3_lossless_export_equals_proof(tmp_path):
    template_path, storage = _write_v3_template(tmp_path)
    collage = TemplateCollage(template_path)
    captures = _write_captures(tmp_path, count=1)
    document = layout_document.load_document(storage)

    proof = render_document(document, captures, proof=True)
    output_path = str(tmp_path / 'proof_export.png')
    exported = collage.assemble(captures, output_path=output_path)

    assert np.array_equal(exported, proof)
    on_disk = cv2.imread(output_path, cv2.IMREAD_UNCHANGED)
    assert on_disk.shape == proof.shape
    assert np.array_equal(on_disk, proof)
