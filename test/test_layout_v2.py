"""Layout v2 schema + renderer behaviour with synthetic images only.

Authoritative spec: docs/contracts/LAYOUT-V2.md section A. The legacy v1 pixel
equivalence suite lives in ``test_layout_backcompat.py``; this module covers the
new per-slot ``source``/``crop`` model, repeated captures, backgrounds,
transparent foregrounds and exact page-resolution rendering.
"""

import base64
import json
import os

import cv2
import numpy as np
import pytest

from libs import layout_schema
from libs.file_utils import FileUtils
from libs.template_collage import TemplateCollage


# ---------------------------------------------------------------------------
# Synthetic image helpers (no external fixtures on disk)
# ---------------------------------------------------------------------------

def write_image(path, image):
    path = str(path)
    assert cv2.imwrite(path, image), f'cv2.imwrite failed for {path}'
    return path


def write_layout(tmp_path, layout, filename='layout.json'):
    path = tmp_path / filename
    path.write_text(json.dumps(layout), encoding='utf-8')
    return str(path)


def solid_image(width, height, colour):
    return np.full((height, width, 3), colour, dtype=np.uint8)


def gradient_image(width=400, height=300):
    """Horizontal red gradient, vertical green gradient (blue is the inverse).

    The red channel encodes the source x coordinate, so the average red value of
    a rendered slot reveals which horizontal source region was cropped.
    """
    x = np.linspace(0, 255, width).astype(np.uint8)
    y = np.linspace(0, 255, height).astype(np.uint8)
    image = np.zeros((height, width, 3), dtype=np.uint8)
    image[:, :, 2] = x
    image[:, :, 1] = y[:, None]
    image[:, :, 0] = 255 - x
    return image


def quadrant_image(width=400, height=300, marker=100):
    """Four distinct colour quadrants plus a white centre marker (zoom probe)."""
    image = np.zeros((height, width, 3), dtype=np.uint8)
    half_w, half_h = width // 2, height // 2
    image[:half_h, :half_w] = (0, 0, 255)       # red top-left
    image[:half_h, half_w:] = (0, 255, 0)       # green top-right
    image[half_h:, :half_w] = (255, 0, 0)       # blue bottom-left
    image[half_h:, half_w:] = (0, 255, 255)     # yellow bottom-right
    top = half_h - marker // 2
    left = half_w - marker // 2
    image[top:top + marker, left:left + marker] = (255, 255, 255)
    return image


def png_data_uri(image):
    ok, buffer = cv2.imencode('.png', image)
    assert ok
    return 'data:image/png;base64,' + base64.b64encode(buffer.tobytes()).decode('ascii')


def transparent_foreground(width=120, height=80, box=(30, 20, 90, 60), colour=(0, 255, 0)):
    """RGBA foreground: opaque box, transparent everywhere else."""
    image = np.zeros((height, width, 4), dtype=np.uint8)
    x0, y0, x1, y1 = box
    image[y0:y1, x0:x1] = (colour[0], colour[1], colour[2], 255)
    return image


def slot_patch(canvas, slot):
    return canvas[slot['y']:slot['y'] + slot['height'], slot['x']:slot['x'] + slot['width']]


def render(tmp_path, layout, image_paths, filename='layout.json'):
    template = TemplateCollage(write_layout(tmp_path, layout, filename))
    return template.assemble(image_paths)


# ---------------------------------------------------------------------------
# Layout documents
# ---------------------------------------------------------------------------

def legacy_document():
    return {
        'name': 'Legacy Strip',
        'description': 'legacy v1 document without schema_version',
        'page': {'width': 600, 'height': 1800},
        'photos': [
            {'x': 30, 'y': 30, 'width': 540, 'height': 520},
            {'x': 30, 'y': 583, 'width': 540, 'height': 520},
            {'x': 30, 'y': 1135, 'width': 540, 'height': 520},
        ],
        'print_params': {'PageSize': 'w288h432-div2', 'print-scaling': 'fit'},
        'duplicate_horizontal': True,
    }


def valid_v2_document():
    return {
        'schema_version': 2,
        'name': 'Two Up',
        'description': 'two slots sharing one capture',
        'page': {'width': 600, 'height': 400},
        'photos': [
            {
                'x': 20, 'y': 20, 'width': 260, 'height': 360,
                'source': 0, 'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0},
            },
            {
                'x': 320, 'y': 20, 'width': 260, 'height': 360,
                'source': 0, 'crop': {'x': 0.25, 'y': 0.75, 'zoom': 2.0},
            },
        ],
        'print_params': {'PageSize': 'w288h432', 'print-scaling': 'fit'},
    }


def six_slot_document():
    """Six slots sharing three captures: sources 0, 1, 2, 0, 1, 2."""
    sources = [0, 1, 2, 0, 1, 2]
    photos = []
    for index, source in enumerate(sources):
        row, column = divmod(index, 2)
        photos.append({
            'x': 10 + column * 290,
            'y': 10 + row * 590,
            'width': 290,
            'height': 560,
            'source': source,
            'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0},
        })
    return {
        'schema_version': 2,
        'name': 'Six Up',
        'description': 'six slots, three unique captures',
        'page': {'width': 600, 'height': 1800},
        'photos': photos,
    }


# ---------------------------------------------------------------------------
# Schema detection / defaults / validation
# ---------------------------------------------------------------------------

class TestSchemaDetection:
    def test_absent_schema_version_is_legacy(self):
        assert layout_schema.detect_schema_version(legacy_document()) == 1
        assert layout_schema.is_layout_v2(legacy_document()) is False

    def test_schema_version_2_is_v2(self):
        assert layout_schema.detect_schema_version(valid_v2_document()) == 2
        assert layout_schema.is_layout_v2(valid_v2_document()) is True

    def test_schema_version_string_digit_is_accepted(self):
        document = valid_v2_document()
        document['schema_version'] = '2'
        assert layout_schema.detect_schema_version(document) == 2
        assert layout_schema.validate_layout(document) == []

    def test_unsupported_schema_version_is_reported(self):
        document = valid_v2_document()
        document['schema_version'] = 3
        errors = layout_schema.validate_layout(document)
        assert any('schema_version' in error for error in errors), errors


class TestNormalizeDefaults:
    def test_legacy_slots_default_source_to_index_and_crop_to_centre(self):
        normalized = layout_schema.normalize_layout(legacy_document())

        assert normalized['schema_version'] == 1
        assert [slot['source'] for slot in normalized['photos']] == [0, 1, 2]
        for slot in normalized['photos']:
            assert slot['crop'] == {'x': 0.5, 'y': 0.5, 'zoom': 1.0}

    def test_v2_slot_without_crop_or_source_is_migrated(self):
        document = valid_v2_document()
        for slot in document['photos']:
            slot.pop('crop', None)
            slot.pop('source', None)

        normalized = layout_schema.normalize_layout(document)

        assert normalized['schema_version'] == 2
        assert [slot['source'] for slot in normalized['photos']] == [0, 1]
        assert normalized['photos'][1]['crop'] == {'x': 0.5, 'y': 0.5, 'zoom': 1.0}

    def test_normalize_does_not_mutate_input(self):
        document = legacy_document()
        before = json.loads(json.dumps(document))
        layout_schema.normalize_layout(document)
        assert document == before

    def test_normalize_keeps_page_and_geometry(self):
        normalized = layout_schema.normalize_layout(legacy_document())
        assert normalized['page'] == {'width': 600, 'height': 1800}
        assert normalized['photos'][0]['x'] == 30
        assert normalized['photos'][0]['width'] == 540

    def test_normalize_rejects_missing_page_with_clear_error(self):
        with pytest.raises(ValueError) as excinfo:
            layout_schema.normalize_layout({'name': 'Broken', 'photos': []})
        assert 'page' in str(excinfo.value)


class TestCaptureSources:
    def test_six_slots_three_sources_need_three_captures(self):
        document = six_slot_document()
        assert layout_schema.get_capture_count(document) == 3
        assert layout_schema.get_slot_count(document) == 6
        assert layout_schema.get_slot_sources(document) == [0, 1, 2, 0, 1, 2]

    def test_legacy_capture_count_is_slot_count(self):
        document = legacy_document()
        assert layout_schema.get_capture_count(document) == 3
        assert layout_schema.get_slot_sources(document) == [0, 1, 2]

    def test_normalized_sources_are_used_for_capture_count(self):
        document = valid_v2_document()
        document['photos'][1]['source'] = 4
        assert layout_schema.get_capture_count(document) == 5


class TestValidateLayout:
    def test_valid_v2_document_has_no_errors(self):
        assert layout_schema.validate_layout(valid_v2_document()) == []

    def test_legacy_document_has_no_errors(self):
        assert layout_schema.validate_layout(legacy_document()) == []

    def test_legacy_document_without_name_is_still_accepted(self):
        document = legacy_document()
        document.pop('name')
        assert layout_schema.validate_layout(document) == []

    def test_non_object_layout_is_rejected(self):
        assert layout_schema.validate_layout(['not', 'a', 'layout'])

    def test_v2_missing_name_is_rejected(self):
        document = valid_v2_document()
        document.pop('name')
        errors = layout_schema.validate_layout(document)
        assert any('name' in error for error in errors), errors

    def test_missing_page_is_rejected(self):
        document = valid_v2_document()
        document.pop('page')
        errors = layout_schema.validate_layout(document)
        assert any('page' in error for error in errors), errors

    def test_page_width_below_minimum_is_rejected(self):
        document = valid_v2_document()
        document['page']['width'] = 99
        errors = layout_schema.validate_layout(document)
        assert any('page.width' in error for error in errors), errors

    def test_page_height_above_maximum_is_rejected(self):
        document = valid_v2_document()
        document['page']['height'] = 10001
        errors = layout_schema.validate_layout(document)
        assert any('page.height' in error for error in errors), errors

    def test_slot_outside_page_is_rejected(self):
        document = valid_v2_document()
        document['photos'][0]['x'] = 500
        errors = layout_schema.validate_layout(document)
        assert any('outside the page' in error for error in errors), errors

    def test_zero_width_slot_is_rejected(self):
        document = valid_v2_document()
        document['photos'][0]['width'] = 0
        errors = layout_schema.validate_layout(document)
        assert any('width must be greater than 0' in error for error in errors), errors

    def test_non_numeric_geometry_is_rejected(self):
        document = valid_v2_document()
        document['photos'][0]['x'] = 'left'
        errors = layout_schema.validate_layout(document)
        assert any('x must be a number' in error for error in errors), errors

    def test_non_dense_sources_are_rejected(self):
        document = valid_v2_document()
        document['photos'][1]['source'] = 2  # capture index 1 is never referenced
        errors = layout_schema.validate_layout(document)
        assert any('missing capture indices' in error for error in errors), errors

    def test_negative_source_is_rejected(self):
        document = valid_v2_document()
        document['photos'][0]['source'] = -1
        errors = layout_schema.validate_layout(document)
        assert any('source must be a non-negative integer' in error for error in errors), errors

    def test_crop_outside_unit_range_is_rejected(self):
        document = valid_v2_document()
        document['photos'][0]['crop']['x'] = 1.5
        errors = layout_schema.validate_layout(document)
        assert any('crop.x' in error for error in errors), errors

    def test_zoom_below_one_is_rejected(self):
        document = valid_v2_document()
        document['photos'][0]['crop']['zoom'] = 0.5
        errors = layout_schema.validate_layout(document)
        assert any('crop.zoom' in error for error in errors), errors

    def test_crop_not_an_object_is_rejected(self):
        document = valid_v2_document()
        document['photos'][0]['crop'] = 1.0
        errors = layout_schema.validate_layout(document)
        assert any('crop must be an object' in error for error in errors), errors

    def test_bad_background_type_is_rejected(self):
        document = valid_v2_document()
        document['background'] = 42
        errors = layout_schema.validate_layout(document)
        assert any('background' in error for error in errors), errors

    def test_bad_duplicate_flag_is_rejected(self):
        document = valid_v2_document()
        document['duplicate_horizontal'] = 'yes'
        errors = layout_schema.validate_layout(document)
        assert any('duplicate_horizontal' in error for error in errors), errors

    def test_bad_print_params_is_rejected(self):
        document = valid_v2_document()
        document['print_params'] = []
        errors = layout_schema.validate_layout(document)
        assert any('print_params' in error for error in errors), errors

    def test_require_valid_layout_raises_with_all_errors(self):
        document = valid_v2_document()
        document['page']['width'] = 10
        with pytest.raises(layout_schema.LayoutValidationError) as excinfo:
            layout_schema.require_valid_layout(document)
        assert excinfo.value.errors
        assert any('page.width' in error for error in excinfo.value.errors)


# ---------------------------------------------------------------------------
# Renderer: per-slot source, crop, zoom and repeated references
# ---------------------------------------------------------------------------

class TestRendererSources:
    def test_six_slots_three_sources_render_three_captures(self, tmp_path):
        template = TemplateCollage(write_layout(tmp_path, six_slot_document()))
        captures = [
            write_image(tmp_path / 'capture0.png', solid_image(300, 200, (0, 0, 255))),
            write_image(tmp_path / 'capture1.png', solid_image(300, 200, (0, 255, 0))),
            write_image(tmp_path / 'capture2.png', solid_image(300, 200, (255, 0, 0))),
        ]
        expected_colours = {0: (0, 0, 255), 1: (0, 255, 0), 2: (255, 0, 0)}

        canvas = template.assemble(captures)

        assert canvas.shape == (1800, 600, 3)
        document = six_slot_document()
        for slot in document['photos']:
            median = np.median(slot_patch(canvas, slot).reshape(-1, 3), axis=0)
            assert np.allclose(median, expected_colours[slot['source']], atol=2), (slot, median)

        # Repeated references draw the same pixels in both slots, no extra capture.
        assert np.array_equal(
            slot_patch(canvas, document['photos'][0]),
            slot_patch(canvas, document['photos'][3]),
        )
        assert np.array_equal(
            slot_patch(canvas, document['photos'][1]),
            slot_patch(canvas, document['photos'][4]),
        )
        assert template.get_capture_count() == 3
        assert template.get_photos_required() == 6
        assert template.get_slot_count() == 6
        assert template.get_slot_sources() == [0, 1, 2, 0, 1, 2]
        assert template.get_capture_aspect_ratio() is None

    def test_extra_image_paths_are_ignored(self, tmp_path):
        document = valid_v2_document()
        template = TemplateCollage(write_layout(tmp_path, document))
        red = write_image(tmp_path / 'red.png', solid_image(300, 200, (0, 0, 255)))
        green = write_image(tmp_path / 'green.png', solid_image(300, 200, (0, 255, 0)))
        blue = write_image(tmp_path / 'blue.png', solid_image(300, 200, (255, 0, 0)))

        without_extra = template.assemble([red])
        with_extra = template.assemble([red, green, blue])

        assert np.array_equal(without_extra, with_extra)

    def test_unavailable_capture_is_skipped_without_crashing(self, tmp_path):
        document = {
            'schema_version': 2,
            'name': 'Gap Rendering',
            'page': {'width': 200, 'height': 200},
            'photos': [
                {'x': 0, 'y': 0, 'width': 100, 'height': 200, 'source': 0},
                {'x': 100, 'y': 0, 'width': 100, 'height': 200, 'source': 2},
            ],
        }
        template = TemplateCollage(write_layout(tmp_path, document))
        red = write_image(tmp_path / 'red.png', solid_image(200, 200, (0, 0, 255)))

        canvas = template.assemble([red])  # capture index 2 is missing

        assert canvas.shape == (200, 200, 3)
        assert np.allclose(np.median(slot_patch(canvas, document['photos'][0]).reshape(-1, 3), axis=0),
                           (0, 0, 255), atol=2)
        # The missing capture leaves the slot on the white canvas, no exception.
        assert np.allclose(np.median(slot_patch(canvas, document['photos'][1]).reshape(-1, 3), axis=0),
                           (255, 255, 255), atol=2)


class TestRendererCropAndZoom:
    def test_crop_centre_selects_different_source_region(self, tmp_path):
        source = write_image(tmp_path / 'gradient.png', gradient_image())
        base = {
            'schema_version': 2,
            'name': 'Crop Probe',
            'page': {'width': 100, 'height': 100},
        }
        left_layout = json.loads(json.dumps(base))
        left_layout['photos'] = [{
            'x': 0, 'y': 0, 'width': 100, 'height': 100,
            'source': 0, 'crop': {'x': 0.2, 'y': 0.5, 'zoom': 1.0},
        }]
        right_layout = json.loads(json.dumps(base))
        right_layout['photos'] = [{
            'x': 0, 'y': 0, 'width': 100, 'height': 100,
            'source': 0, 'crop': {'x': 0.8, 'y': 0.5, 'zoom': 1.0},
        }]

        left_mean = render(tmp_path, left_layout, [source], 'left.json')[:, :, 2].mean()
        right_mean = render(tmp_path, right_layout, [source], 'right.json')[:, :, 2].mean()

        assert right_mean > left_mean + 30, (left_mean, right_mean)

    def test_zoom_changes_rendered_content(self, tmp_path):
        source = write_image(tmp_path / 'quadrants.png', quadrant_image())
        base = {
            'schema_version': 2,
            'name': 'Zoom Probe',
            'page': {'width': 100, 'height': 100},
            'photos': [{
                'x': 0, 'y': 0, 'width': 100, 'height': 100,
                'source': 0, 'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0},
            }],
        }
        zoomed = json.loads(json.dumps(base))
        zoomed['photos'][0]['crop']['zoom'] = 2.0

        unzoomed_canvas = render(tmp_path, base, [source], 'unzoomed.json')
        zoomed_canvas = render(tmp_path, zoomed, [source], 'zoomed.json')

        unzoomed_white = int(np.count_nonzero(np.all(unzoomed_canvas >= 245, axis=2)))
        zoomed_white = int(np.count_nonzero(np.all(zoomed_canvas >= 245, axis=2)))

        assert unzoomed_white > 300
        assert zoomed_white > unzoomed_white * 2, (unzoomed_white, zoomed_white)

    def test_slot_without_crop_renders_cover_crop_for_its_own_aspect(self, tmp_path):
        source_image = gradient_image(640, 480)
        source = write_image(tmp_path / 'source.png', source_image)
        document = {
            'schema_version': 2,
            'name': 'Aspect Slots',
            'page': {'width': 420, 'height': 300},
            'photos': [
                {'x': 10, 'y': 10, 'width': 80, 'height': 180, 'source': 0},   # portrait
                {'x': 120, 'y': 10, 'width': 260, 'height': 100, 'source': 0},  # landscape
            ],
        }

        canvas = render(tmp_path, document, [source])

        for slot in document['photos']:
            expected = FileUtils.resize_and_crop(source_image, (slot['height'], slot['width']))
            assert np.array_equal(slot_patch(canvas, slot), expected), slot

    def test_explicit_default_crop_matches_legacy_cover_crop(self, tmp_path):
        source_image = gradient_image(640, 480)
        source = write_image(tmp_path / 'source.png', source_image)
        document = {
            'schema_version': 2,
            'name': 'Default Crop',
            'page': {'width': 300, 'height': 200},
            'photos': [{
                'x': 10, 'y': 10, 'width': 280, 'height': 180,
                'source': 0, 'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0},
            }],
        }

        canvas = render(tmp_path, document, [source])

        expected = FileUtils.resize_and_crop(source_image, (180, 280))
        assert np.array_equal(slot_patch(canvas, document['photos'][0]), expected)


# ---------------------------------------------------------------------------
# Renderer: page geometry, background, foreground and output files
# ---------------------------------------------------------------------------

class TestRendererPage:
    def test_custom_portrait_page_dimensions(self, tmp_path):
        document = {
            'schema_version': 2,
            'name': 'Portrait Page',
            'page': {'width': 720, 'height': 1280},
            'photos': [{'x': 40, 'y': 60, 'width': 640, 'height': 1000}],
        }
        red = write_image(tmp_path / 'red.png', solid_image(400, 300, (0, 0, 255)))

        canvas = render(tmp_path, document, [red])

        assert canvas.shape == (1280, 720, 3)
        median = np.median(slot_patch(canvas, document['photos'][0]).reshape(-1, 3), axis=0)
        assert np.allclose(median, (0, 0, 255), atol=2)

    def test_custom_landscape_page_dimensions(self, tmp_path):
        document = {
            'schema_version': 2,
            'name': 'Landscape Page',
            'page': {'width': 1280, 'height': 720},
            'photos': [
                {'x': 20, 'y': 20, 'width': 600, 'height': 680},
                {'x': 660, 'y': 20, 'width': 600, 'height': 680, 'source': 0},
            ],
        }
        blue = write_image(tmp_path / 'blue.png', solid_image(400, 300, (255, 0, 0)))

        canvas = render(tmp_path, document, [blue])

        assert canvas.shape == (720, 1280, 3)

    def test_output_is_exact_page_resolution_for_odd_sizes(self, tmp_path):
        document = {
            'schema_version': 2,
            'name': 'Odd Page',
            'page': {'width': 321, 'height': 257},
            'photos': [{'x': 3, 'y': 5, 'width': 300, 'height': 200}],
        }
        source = write_image(tmp_path / 'source.png', gradient_image(400, 300))

        canvas = render(tmp_path, document, [source])

        assert canvas.shape == (257, 321, 3)
        assert canvas.dtype == np.uint8

    def test_background_renders_under_photos(self, tmp_path):
        background = png_data_uri(solid_image(120, 80, (255, 0, 0)))  # blue page
        document = {
            'schema_version': 2,
            'name': 'Background Under',
            'page': {'width': 120, 'height': 80},
            'background': background,
            'photos': [{'x': 20, 'y': 10, 'width': 80, 'height': 60}],
        }
        red = write_image(tmp_path / 'red.png', solid_image(200, 200, (0, 0, 255)))

        canvas = render(tmp_path, document, [red])

        assert np.allclose(canvas[2, 2], (255, 0, 0))      # background blue shows
        assert np.allclose(canvas[40, 60], (0, 0, 255))    # photo covers background

    def test_transparent_foreground_alpha_blends_over_photos(self, tmp_path):
        document = {
            'schema_version': 2,
            'name': 'Foreground Over',
            'page': {'width': 120, 'height': 80},
            'photos': [{'x': 0, 'y': 0, 'width': 120, 'height': 80}],
        }
        red = write_image(tmp_path / 'red.png', solid_image(200, 200, (0, 0, 255)))
        foreground = transparent_foreground(120, 80)
        # One half-transparent blue pixel to prove real alpha compositing.
        foreground[2, 2] = (255, 0, 0, 128)
        document['foreground'] = png_data_uri(foreground)

        canvas = render(tmp_path, document, [red])

        assert np.allclose(canvas[40, 60], (0, 255, 0))    # opaque foreground box
        assert np.allclose(canvas[70, 110], (0, 0, 255))   # transparent area keeps photo
        blended = canvas[2, 2].astype(int)
        assert abs(blended[2] - 128) <= 2, blended         # blue overlay ~50 %
        assert abs(blended[0] - 127) <= 2, blended         # red photo ~50 %

    def test_foreground_file_path_is_supported(self, tmp_path):
        fg_path = tmp_path / 'foreground.png'
        write_image(fg_path, transparent_foreground(120, 80))
        document = {
            'schema_version': 2,
            'name': 'Foreground Path',
            'page': {'width': 120, 'height': 80},
            'foreground': 'foreground.png',
            'photos': [{'x': 0, 'y': 0, 'width': 120, 'height': 80}],
        }
        red = write_image(tmp_path / 'red.png', solid_image(200, 200, (0, 0, 255)))

        canvas = render(tmp_path, document, [red])

        assert np.allclose(canvas[40, 60], (0, 255, 0))
        assert np.allclose(canvas[70, 110], (0, 0, 255))

    def test_assemble_writes_page_sized_output_and_small_preview(self, tmp_path):
        document = six_slot_document()
        template = TemplateCollage(write_layout(tmp_path, document))
        captures = [
            write_image(tmp_path / 'c0.png', solid_image(100, 100, (0, 0, 255))),
            write_image(tmp_path / 'c1.png', solid_image(100, 100, (0, 255, 0))),
            write_image(tmp_path / 'c2.png', solid_image(100, 100, (255, 0, 0))),
        ]
        output_path = str(tmp_path / 'outputs' / 'collage.jpg')

        canvas = template.assemble(captures, output_path=output_path)

        assert canvas.shape == (1800, 600, 3)
        saved = cv2.imread(output_path)
        assert saved is not None and saved.shape == (1800, 600, 3)
        small_path = FileUtils.get_small_path(output_path)
        assert os.path.isfile(small_path)
        small = cv2.imread(small_path)
        assert small.shape == FileUtils.resize(canvas).shape

    def test_for_print_horizontal_duplication_keeps_legacy_behaviour(self, tmp_path):
        document = {
            'name': 'Duplicate Legacy',
            'page': {'width': 150, 'height': 200},
            'duplicate_horizontal': True,
            'photos': [{'x': 10, 'y': 10, 'width': 130, 'height': 180}],
        }
        template = TemplateCollage(write_layout(tmp_path, document))
        source = write_image(tmp_path / 'source.png', solid_image(300, 300, (0, 0, 255)))
        output_path = str(tmp_path / 'dup' / 'collage.jpg')

        doubled = template.assemble([source], output_path=output_path, for_print=True)
        single = template.assemble([source])

        assert doubled.shape == (200, 300, 3)
        assert np.array_equal(doubled, cv2.hconcat([single, single]))
        assert cv2.imread(output_path).shape == (200, 150, 3)
        assert cv2.imread(output_path.replace('.jpg', '_print.jpg')).shape == (200, 300, 3)


# ---------------------------------------------------------------------------
# Preview must use the same assemble path and the capture count
# ---------------------------------------------------------------------------

class TestPreview:
    def test_preview_uses_capture_count_and_assemble_path(self, tmp_path, monkeypatch):
        template = TemplateCollage(write_layout(tmp_path, six_slot_document()))
        recorded = {}
        original_assemble = template.assemble

        def spy(image_paths, *args, **kwargs):
            recorded['paths'] = list(image_paths)
            recorded['result'] = original_assemble(image_paths, *args, **kwargs)
            return recorded['result']

        monkeypatch.setattr(template, 'assemble', spy)

        preview_path = template.get_preview()

        # Three unique captures, not six slots: the preview goes through assemble.
        assert len(recorded['paths']) == 3
        assert all(os.path.isfile(path) for path in recorded['paths'])
        preview = cv2.imread(preview_path, cv2.IMREAD_COLOR)
        expected = FileUtils.resize(recorded['result'])
        assert preview.shape == expected.shape

        # Same assemble path => byte-identical JPEG for the same canvas.
        expected_path = str(tmp_path / 'expected_preview.jpg')
        FileUtils.write_image(expected_path, expected)
        with open(preview_path, 'rb') as preview_file:
            preview_bytes = preview_file.read()
        with open(expected_path, 'rb') as expected_file:
            expected_bytes = expected_file.read()
        assert preview_bytes == expected_bytes

        # Cached like before: a second call reuses the rendered file.
        assert template.get_preview() == preview_path
        assert len(recorded['paths']) == 3

    def test_preview_for_legacy_template_uses_slot_count(self, tmp_path, monkeypatch):
        document = legacy_document()  # 3 slots, no schema_version
        template = TemplateCollage(write_layout(tmp_path, document))
        recorded = {}
        original_assemble = template.assemble

        def spy(image_paths, *args, **kwargs):
            recorded['paths'] = list(image_paths)
            return original_assemble(image_paths, *args, **kwargs)

        monkeypatch.setattr(template, 'assemble', spy)
        template.get_preview()

        assert len(recorded['paths']) == 3
        assert template.get_capture_aspect_ratio() == pytest.approx(540 / 520)


# ---------------------------------------------------------------------------
# Template loading / malformed documents stay actionable
# ---------------------------------------------------------------------------

class TestTemplateLoading:
    def test_missing_page_raises_clear_error(self, tmp_path):
        broken = write_layout(tmp_path, {'name': 'Broken', 'photos': []})
        with pytest.raises(ValueError) as excinfo:
            TemplateCollage(broken)
        assert 'page' in str(excinfo.value)

    def test_non_object_photo_slot_raises_clear_error(self, tmp_path):
        broken = write_layout(tmp_path, {
            'schema_version': 2,
            'name': 'Broken Slot',
            'page': {'width': 600, 'height': 600},
            'photos': ['not-a-slot'],
        })
        with pytest.raises(ValueError) as excinfo:
            TemplateCollage(broken)
        assert 'photo slot 0' in str(excinfo.value)
