"""Layered document v3 adapter tests (audit/plan stage 2).

Covers docs/contracts/LAYOUT-V3.md section 1: version detection, v1/v2 in-memory
conversion (layer order/meaning preserved, files never rewritten, deterministic
ids), save/reopen preservation, unknown-version rejection, capture semantics
(repeated/hidden/decorative layers), limits, embedded asset round-trips and
legacy compatibility through the existing TemplateCollage consumer.
"""

import base64
import json
import os

import cv2
import numpy as np
import pytest

from libs import layout_document as ld
from libs import layout_schema
from libs.template_collage import TemplateCollage


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES_DIR = os.path.join(REPO_ROOT, 'templates')


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def png_bytes(width=8, height=8, colour=(0, 0, 255)):
    image = np.zeros((height, width, 3), np.uint8)
    image[:] = colour
    ok, buffer = cv2.imencode('.png', image)
    assert ok
    return buffer.tobytes()


def data_uri(payload, mime='image/png'):
    return 'data:' + mime + ';base64,' + base64.b64encode(payload).decode('ascii')


def photo_layer(layer_id='p1', source=0, **overrides):
    layer = {
        'id': layer_id,
        'type': 'photo',
        'name': 'Photo %s' % layer_id,
        'x': 10, 'y': 20, 'width': 200, 'height': 300,
        'rotation': 0.0, 'opacity': 1.0, 'visible': True, 'locked': False,
        'source': source,
        'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0},
    }
    layer.update(overrides)
    return layer


def image_layer(layer_id='i1', asset='', **overrides):
    layer = {
        'id': layer_id,
        'type': 'image',
        'name': 'Image %s' % layer_id,
        'x': 0, 'y': 0, 'width': 600, 'height': 1800,
        'rotation': 0.0, 'opacity': 1.0, 'visible': True, 'locked': False,
        'asset': asset,
        'fit': 'stretch',
    }
    layer.update(overrides)
    return layer


def text_layer(layer_id='t1', text='Hello', **overrides):
    layer = {
        'id': layer_id,
        'type': 'text',
        'name': 'Text %s' % layer_id,
        'x': 20, 'y': 20, 'width': 300, 'height': 80,
        'rotation': 0.0, 'opacity': 1.0, 'visible': True, 'locked': False,
        'text': text, 'font': 'Montserrat', 'font_size': 48, 'color': '#FFFFFF',
        'align': 'left', 'line_spacing': 1.15, 'bold': False, 'italic': False,
    }
    layer.update(overrides)
    return layer


def v3_storage(layers=None, assets=None, width=600, height=1800, name='Layered',
               document_id='a' * 32, print_params=None, duplicate_horizontal=False,
               duplicate_vertical=False):
    return {
        'schema_version': 3,
        'id': document_id,
        'name': name,
        'description': 'test document',
        'page': {'width': width, 'height': height, 'dpi': 300},
        'print_options': {
            'print_params': print_params or {},
            'duplicate_horizontal': duplicate_horizontal,
            'duplicate_vertical': duplicate_vertical,
        },
        'assets': assets or {},
        'layers': layers or [],
    }


def load_real_template(name):
    with open(os.path.join(TEMPLATES_DIR, name), 'r') as handle:
        return json.load(handle)


def legacy_v2_document():
    """v2 layout with repeated sources, custom crop, background and foreground."""
    background = data_uri(png_bytes(4, 4, (255, 0, 0)))
    foreground = data_uri(png_bytes(4, 4, (0, 255, 0)))
    return {
        'schema_version': 2,
        'name': 'Repeated V2',
        'description': 'six slots, three captures',
        'page': {'width': 600, 'height': 1800},
        'background': background,
        'foreground': foreground,
        'photos': [
            {'x': 10, 'y': 10, 'width': 290, 'height': 560, 'source': 0,
             'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0}},
            {'x': 300, 'y': 10, 'width': 290, 'height': 560, 'source': 1,
             'crop': {'x': 0.25, 'y': 0.75, 'zoom': 2.0}},
            {'x': 10, 'y': 600, 'width': 290, 'height': 560, 'source': 2,
             'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.5}},
            {'x': 300, 'y': 600, 'width': 290, 'height': 560, 'source': 0,
             'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0}},
            {'x': 10, 'y': 1190, 'width': 290, 'height': 560, 'source': 1,
             'crop': {'x': 0.25, 'y': 0.75, 'zoom': 2.0}},
            {'x': 300, 'y': 1190, 'width': 290, 'height': 560, 'source': 2,
             'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.5}},
        ],
        'print_params': {'PageSize': 'w288h432', 'print-scaling': 'fit'},
        'duplicate_horizontal': True,
    }


# ---------------------------------------------------------------------------
# Version detection and unknown versions
# ---------------------------------------------------------------------------

class TestDetectVersion:
    def test_absent_schema_version_is_legacy_v1(self):
        assert ld.detect_version({'name': 'Legacy'}) == 1

    def test_declared_versions_detected(self):
        assert ld.detect_version({'schema_version': 2}) == 2
        assert ld.detect_version({'schema_version': 3}) == 3
        assert ld.detect_version({'schema_version': '3'}) == 3

    def test_json_text_is_accepted(self):
        assert ld.detect_version('{"schema_version": 3}') == 3
        assert ld.detect_version(b'{"schema_version": 2}') == 2

    def test_malformed_version_is_a_clear_error(self):
        with pytest.raises(ld.LayoutDocumentError):
            ld.detect_version({'schema_version': 'three'})

    def test_non_object_is_a_clear_error(self):
        with pytest.raises(ld.LayoutDocumentError):
            ld.detect_version(['not', 'a', 'document'])

    def test_unknown_version_fails_visibly(self):
        with pytest.raises(ld.UnsupportedLayoutVersion) as excinfo:
            ld.load_document({'schema_version': 4, 'name': 'Future'})
        assert excinfo.value.version == 4
        assert 'supported versions' in str(excinfo.value)

    def test_unknown_version_does_not_silently_reinterpret_layers(self):
        future = {'schema_version': 99, 'layers': [photo_layer()]}
        with pytest.raises(ld.UnsupportedLayoutVersion):
            ld.load_document(future)

    def test_invalid_json_text_is_a_clear_error(self):
        with pytest.raises(ld.LayoutDocumentError):
            ld.load_document('{not json')
        with pytest.raises(ld.LayoutDocumentError):
            ld.load_document(b'\xff\xfe\x00')


# ---------------------------------------------------------------------------
# v3 loading
# ---------------------------------------------------------------------------

class TestLoadV3:
    def test_minimal_v3_document_loads(self):
        payload = png_bytes()
        document = ld.load_document(v3_storage(
            assets={'asset1': {'filename': 'art.png', 'data': data_uri(payload)}},
            layers=[photo_layer(), image_layer(asset='asset1'), text_layer()],
            print_params={'PageSize': 'w288h432'},
            duplicate_horizontal=True,
        ))

        assert isinstance(document, ld.LayoutDocument)
        assert document.source_version == 3
        assert document.converted_from_legacy is False
        assert document.id == 'a' * 32
        assert document.name == 'Layered'
        assert document.description == 'test document'
        assert (document.page.width, document.page.height, document.page.dpi) == (600, 1800, 300)
        assert document.duplicate_horizontal is True
        assert document.duplicate_vertical is False
        assert document.print_params == {'PageSize': 'w288h432'}
        assert document.assets['asset1']['filename'] == 'art.png'
        assert ld.resolve_asset(document, 'asset1') == payload
        assert [layer.type for layer in document.layers] == ['photo', 'image', 'text']
        assert ld.validate_document(document) == []

    def test_missing_optional_fields_get_defaults(self):
        document = ld.load_document({
            'schema_version': 3,
            'id': 'b' * 32,
            'page': {'width': 600, 'height': 1800},
            'layers': [{'type': 'photo', 'name': 'P', 'width': 10, 'height': 10}],
        })

        assert document.page.dpi == ld.DEFAULT_DPI
        assert document.print_options == {
            'print_params': {}, 'duplicate_horizontal': False, 'duplicate_vertical': False,
        }
        assert document.assets == {}
        layer = document.layers[0]
        assert layer.id  # generated for missing layer id
        assert layer.x == 0 and layer.y == 0
        assert layer.source == 0
        assert layer.crop == {'x': 0.5, 'y': 0.5, 'zoom': 1.0}
        assert layer.visible is True and layer.locked is False
        assert layer.rotation == 0.0 and layer.opacity == 1.0

    def test_missing_layers_and_assets_lists_are_empty(self):
        document = ld.load_document({
            'schema_version': 3, 'id': 'c' * 32, 'name': 'Empty',
            'page': {'width': 600, 'height': 1800},
        })
        assert document.layers == []
        assert document.assets == {}
        assert ld.validate_document(document) == []
        assert ld.capture_count(document) == 0

    def test_source_filename_is_kept_but_not_stored(self):
        document = ld.load_document(v3_storage(), source_filename='templates/x.json')
        assert document.source_filename == 'templates/x.json'
        assert 'source_filename' not in ld.to_storage(document)

    def test_missing_page_raises_clear_error(self):
        with pytest.raises(ld.LayoutDocumentError) as excinfo:
            ld.load_document({'schema_version': 3, 'id': 'd' * 32, 'layers': []})
        assert 'page' in str(excinfo.value)

    def test_non_list_layers_raise_clear_error(self):
        with pytest.raises(ld.LayoutDocumentError):
            ld.load_document({'schema_version': 3, 'id': 'd' * 32,
                              'page': {'width': 600, 'height': 1800},
                              'layers': 'nope'})

    def test_non_object_layer_raises_clear_error(self):
        with pytest.raises(ld.LayoutDocumentError):
            ld.load_document({'schema_version': 3, 'id': 'd' * 32,
                              'page': {'width': 600, 'height': 1800},
                              'layers': ['not-a-layer']})

    def test_non_object_assets_raise_clear_error(self):
        with pytest.raises(ld.LayoutDocumentError):
            ld.load_document({'schema_version': 3, 'id': 'd' * 32,
                              'page': {'width': 600, 'height': 1800},
                              'assets': []})

    def test_rotation_is_normalized_on_load(self):
        document = ld.load_document(v3_storage(
            layers=[photo_layer(rotation=450.0), photo_layer(layer_id='p2', rotation=-450.0)],
        ))
        assert document.layers[0].rotation == pytest.approx(90.0)
        assert document.layers[1].rotation == pytest.approx(-90.0)

    def test_layer_dict_style_access_matches_attributes(self):
        document = ld.load_document(v3_storage(layers=[photo_layer()]))
        layer = document.layers[0]
        assert layer['x'] == layer.x == 10
        assert layer.get('width') == 200
        assert layer.get('missing', 'fallback') == 'fallback'
        assert layer.to_dict()['source'] == 0


# ---------------------------------------------------------------------------
# v1/v2 legacy conversion
# ---------------------------------------------------------------------------

class TestLegacyConversion:
    def test_real_strip_template_conversion(self):
        template = load_real_template('strip.json')
        document = ld.load_document(template)

        assert document.converted_from_legacy is True
        assert document.source_version == 1
        assert (document.page.width, document.page.height) == (600, 1800)
        assert (document.page.dpi,) == (300,)
        assert document.name == 'Photo Strip'
        assert document.description == 'Three photos strip format'

        # background (absent) -> photos in order -> foreground (top).
        assert [layer.type for layer in document.layers] == [
            'photo', 'photo', 'photo', 'image',
        ]
        assert [layer.source for layer in document.layers[:3]] == [0, 1, 2]
        assert [layer.name for layer in document.layers[:3]] == [
            'Photo 1', 'Photo 2', 'Photo 3',
        ]
        assert [(layer.x, layer.y, layer.width, layer.height)
                for layer in document.layers[:3]] == [
            (30, 30, 540, 520), (30, 583, 540, 520), (30, 1135, 540, 520),
        ]
        foreground = document.layers[-1]
        assert foreground.name == 'Foreground'
        assert (foreground.x, foreground.y, foreground.width, foreground.height) == (0, 0, 600, 1800)
        assert foreground.fit == 'stretch'
        assert document.assets[foreground.asset]['data'] == template['foreground']
        assert document.print_options['print_params'] == template['print_params']
        assert document.duplicate_horizontal is True
        assert document.duplicate_vertical is False
        assert ld.capture_sources(document) == [0, 1, 2]
        assert ld.capture_count(document) == 3
        assert ld.validate_document(document) == []

    def test_real_fullpage_template_conversion(self):
        template = load_real_template('fullpage.json')
        document = ld.load_document(template)

        assert document.source_version == 1
        assert (document.page.width, document.page.height) == (1800, 1200)
        assert [layer.type for layer in document.layers] == ['photo', 'image']
        assert document.layers[0].width == 1620
        assert document.layers[0].height == 1080
        assert document.layers[0].source == 0
        assert document.layers[1].name == 'Foreground'
        assert ld.capture_count(document) == 1
        assert document.duplicate_horizontal is False
        assert document.duplicate_vertical is False
        assert ld.validate_document(document) == []

    def test_v2_conversion_preserves_order_sources_and_crops(self):
        legacy = legacy_v2_document()
        document = ld.load_document(legacy)

        assert document.converted_from_legacy is True
        assert document.source_version == 2
        assert [layer.type for layer in document.layers] == [
            'image', 'photo', 'photo', 'photo', 'photo', 'photo', 'photo', 'image',
        ]
        assert document.layers[0].name == 'Background'
        assert document.layers[-1].name == 'Foreground'
        assert (document.layers[0].x, document.layers[0].y,
                document.layers[0].width, document.layers[0].height) == (0, 0, 600, 1800)

        photo_layers = document.layers[1:-1]
        assert [layer.source for layer in photo_layers] == [0, 1, 2, 0, 1, 2]
        assert [layer.crop for layer in photo_layers] == [
            photo['crop'] for photo in legacy['photos']
        ]
        assert [(layer.x, layer.y, layer.width, layer.height) for layer in photo_layers] == [
            (photo['x'], photo['y'], photo['width'], photo['height'])
            for photo in legacy['photos']
        ]
        assert document.print_params == legacy['print_params']
        assert document.duplicate_horizontal is True
        assert ld.capture_sources(document) == [0, 1, 2, 0, 1, 2]
        assert ld.capture_count(document) == 3
        assert ld.validate_document(document) == []

    def test_conversion_does_not_mutate_legacy_input(self):
        legacy = legacy_v2_document()
        before = json.loads(json.dumps(legacy))
        ld.load_document(legacy)
        assert legacy == before

    def test_conversion_ids_are_stable_across_opens(self):
        legacy = legacy_v2_document()
        first = ld.load_document(legacy)
        second = ld.load_document(legacy)

        assert first.id == second.id
        assert [layer.id for layer in first.layers] == [layer.id for layer in second.layers]
        assert len(set(layer.id for layer in first.layers)) == len(first.layers)

    def test_legacy_relative_artwork_becomes_reference_asset(self):
        legacy = {
            'name': 'Path Art',
            'page': {'width': 200, 'height': 300},
            'background': 'art/background.png',
            'foreground': 'art/frame.png',
            'photos': [{'x': 10, 'y': 10, 'width': 180, 'height': 280}],
        }
        document = ld.load_document(legacy, source_filename='templates/path-art.json')

        background, photo, foreground = document.layers
        assert background.type == 'image'
        assert document.assets[background.asset] == {
            'kind': 'reference', 'filename': 'art/background.png',
        }
        assert document.assets[foreground.asset] == {
            'kind': 'reference', 'filename': 'art/frame.png',
        }
        assert ld.resolve_asset(document, background.asset) is None
        assert ld.validate_document(document) == []

    def test_legacy_missing_name_gets_default(self):
        document = ld.load_document({
            'page': {'width': 200, 'height': 300},
            'photos': [{'x': 0, 'y': 0, 'width': 200, 'height': 300}],
        })
        assert document.name == 'Unnamed Template'

    def test_legacy_v2_blank_artwork_fields_convert_to_photos_only(self):
        document = ld.load_document({
            'schema_version': 2,
            'name': 'Blank Art',
            'page': {'width': 200, 'height': 300},
            'background': None,
            'foreground': None,
            'duplicate_horizontal': False,
            'duplicate_vertical': False,
            'print_params': {},
            'photos': [{'x': 0, 'y': 0, 'width': 200, 'height': 300, 'source': 0}],
        })
        assert [layer.type for layer in document.layers] == ['photo']
        assert document.assets == {}
        assert ld.validate_document(document) == []

    def test_malformed_legacy_layout_raises_visible_error(self):
        with pytest.raises(ld.LayoutDocumentError):
            ld.load_document({'name': 'Broken', 'photos': []})


# ---------------------------------------------------------------------------
# Save / reopen preservation
# ---------------------------------------------------------------------------

class TestSaveReopen:
    def test_converted_legacy_roundtrip_preserves_everything(self):
        document = ld.load_document(legacy_v2_document())
        storage = ld.to_storage(document)

        reopened = ld.load_document(storage)

        assert reopened.id == document.id
        assert reopened.source_version == 3
        assert reopened.converted_from_legacy is False
        assert [layer.id for layer in reopened.layers] == [layer.id for layer in document.layers]
        assert ld.to_storage(reopened) == storage
        assert ld.capture_sources(reopened) == ld.capture_sources(document)
        assert ld.validate_document(reopened) == []

    def test_v3_roundtrip_with_all_layer_types(self):
        payload = png_bytes()
        storage = v3_storage(
            assets={'logo1': {'filename': 'logo1.png', 'data': data_uri(payload)}},
            layers=[
                image_layer('bg', asset='logo1', fit='cover', opacity=0.5),
                photo_layer('p1', source=0, crop={'x': 0.25, 'y': 0.75, 'zoom': 2.0}),
                photo_layer('p2', source=1, rotation=90.0, opacity=0.75, visible=False),
                text_layer('t1', text='Halo, InfiBooth!\nBaris dua', align='center',
                           font_size=64, color='#12AB34', bold=True, italic=True,
                           line_spacing=1.3),
            ],
            print_params={'PageSize': 'w288h432'},
            duplicate_vertical=True,
        )
        document = ld.load_document(storage)
        reopened = ld.load_document(ld.to_storage(document))

        assert ld.to_storage(reopened) == ld.to_storage(document)
        assert [layer.type for layer in reopened.layers] == ['image', 'photo', 'photo', 'text']
        text = reopened.layers[3]
        assert text.text == 'Halo, InfiBooth!\nBaris dua'
        assert text.align == 'center' and text.bold is True and text.italic is True
        photo = reopened.layers[2]
        assert photo.rotation == 90.0 and photo.opacity == 0.75 and photo.visible is False
        assert reopened.duplicate_vertical is True
        assert ld.validate_document(reopened) == []

    def test_dpi_metadata_does_not_change_page_pixel_geometry(self):
        document = ld.load_document({
            'schema_version': 3, 'id': 'e' * 32, 'name': 'Dpi',
            'page': {'width': 1200, 'height': 1800, 'dpi': 600},
            'layers': [photo_layer('p0', source=0)],
        })
        assert (document.page.width, document.page.height) == (1200, 1800)
        storage = ld.to_storage(document)
        assert storage['page'] == {'width': 1200, 'height': 1800, 'dpi': 600}
        document.page.dpi = 72
        assert (document.page.width, document.page.height) == (1200, 1800)

    def test_storage_is_canonical_v3_shape_and_json_serializable(self):
        document = ld.load_document(legacy_v2_document())
        storage = ld.to_storage(document)

        assert sorted(storage) == [
            'assets', 'description', 'id', 'layers', 'name', 'page',
            'print_options', 'schema_version',
        ]
        assert storage['schema_version'] == 3
        assert sorted(storage['page']) == ['dpi', 'height', 'width']
        assert sorted(storage['print_options']) == [
            'duplicate_horizontal', 'duplicate_vertical', 'print_params',
        ]
        assert json.loads(json.dumps(storage)) == storage

    def test_storage_layer_fields_by_type(self):
        document = ld.load_document(v3_storage(layers=[
            photo_layer(), image_layer(asset='missing'), text_layer(),
        ]))
        storage = ld.to_storage(document)

        photo, image, text = storage['layers']
        assert {'source', 'crop'} <= set(photo)
        assert {'asset', 'fit'} <= set(image)
        assert {'text', 'font', 'font_size', 'color', 'align', 'line_spacing',
                'bold', 'italic'} <= set(text)
        assert photo['crop'] == {'x': 0.5, 'y': 0.5, 'zoom': 1.0}
        assert image['fit'] == 'stretch'
        assert not {'source', 'crop'} & set(image)


# ---------------------------------------------------------------------------
# Capture semantics
# ---------------------------------------------------------------------------

class TestCaptureSemantics:
    def test_repeated_sources_need_three_captures(self):
        document = ld.load_document(v3_storage(layers=[
            photo_layer('p%d' % index, source=source)
            for index, source in enumerate([0, 1, 2, 0, 1, 2])
        ]))
        assert ld.capture_sources(document) == [0, 1, 2, 0, 1, 2]
        assert ld.capture_count(document) == 3
        assert len(ld.visible_photo_layers(document)) == 6

    def test_hidden_photo_layers_keep_capture_numbering(self):
        document = ld.load_document(v3_storage(layers=[
            photo_layer('p0', source=0),
            photo_layer('p1', source=1, visible=False),
            photo_layer('p2', source=2),
        ]))
        assert ld.capture_sources(document) == [0, 1, 2]
        assert ld.capture_count(document) == 3
        assert [layer.id for layer in ld.visible_photo_layers(document)] == ['p0', 'p2']

    def test_decorative_layers_create_no_captures(self):
        payload = png_bytes()
        document = ld.load_document(v3_storage(
            assets={'logo': {'filename': 'logo.png', 'data': data_uri(payload)}},
            layers=[
                image_layer('bg', asset='logo'),
                text_layer('t1'),
                image_layer('overlay', asset='logo', fit='contain'),
            ],
        ))
        assert ld.capture_sources(document) == []
        assert ld.capture_count(document) == 0
        assert ld.visible_photo_layers(document) == []

    def test_activation_readiness_pattern(self):
        hidden_only = ld.load_document(v3_storage(layers=[
            photo_layer('p0', source=0, visible=False),
        ]))
        assert ld.capture_count(hidden_only) == 1
        assert ld.visible_photo_layers(hidden_only) == []
        assert not (ld.visible_photo_layers(hidden_only) and ld.capture_count(hidden_only) > 0)

        ready = ld.load_document(v3_storage(layers=[photo_layer('p0', source=0)]))
        assert ld.visible_photo_layers(ready) and ld.capture_count(ready) > 0

    def test_empty_photo_set_is_zero_captures(self):
        document = ld.new_document(600, 1800, 'Empty')
        assert ld.capture_sources(document) == []
        assert ld.capture_count(document) == 0

    def test_hostile_source_is_rejected_fast_and_count_bounded(self):
        document = ld.load_document(v3_storage(layers=[
            photo_layer('p0', source=10 ** 12),
        ]))
        import time
        started = time.perf_counter()
        errors = ld.validate_document(document)
        elapsed = time.perf_counter() - started

        assert elapsed < 0.25, elapsed
        assert any('source must be between 0 and' in error for error in errors), errors
        assert ld.capture_count(document) <= ld.MAX_CAPTURES

    def test_non_dense_sources_are_rejected(self):
        document = ld.load_document(v3_storage(layers=[
            photo_layer('p0', source=0), photo_layer('p1', source=2),
        ]))
        errors = ld.validate_document(document)
        assert any('missing capture indices' in error for error in errors), errors

    def test_invalid_source_types_are_rejected(self):
        for bad_source in (-1, 1.5, 'x', True):
            document = ld.load_document(v3_storage(layers=[photo_layer('p0', source=bad_source)]))
            errors = ld.validate_document(document)
            assert any('source must be a non-negative integer' in error for error in errors), (
                bad_source, errors,
            )


# ---------------------------------------------------------------------------
# new_document / assets
# ---------------------------------------------------------------------------

class TestNewDocument:
    def test_new_document_defaults(self):
        document = ld.new_document(1200, 1800, 'My Layout')

        assert isinstance(document, ld.LayoutDocument)
        assert document.source_version == 3
        assert document.converted_from_legacy is False
        assert len(document.id) == 32
        assert document.name == 'My Layout'
        assert document.description == ''
        assert (document.page.width, document.page.height, document.page.dpi) == (1200, 1800, 300)
        assert document.assets == {}
        assert document.layers == []
        assert document.print_options == {
            'print_params': {}, 'duplicate_horizontal': False, 'duplicate_vertical': False,
        }
        assert ld.validate_document(document) == []
        assert ld.capture_count(document) == 0

    def test_new_document_rejects_bad_page(self):
        with pytest.raises(ld.LayoutDocumentError):
            ld.new_document(99, 1800, 'Too Small')
        with pytest.raises(ld.LayoutDocumentError):
            ld.new_document(600, 10001, 'Too Big')
        with pytest.raises(ld.LayoutDocumentError):
            ld.new_document(600.5, 1800, 'Fractional')


class TestAssets:
    def test_add_and_resolve_png_asset(self):
        document = ld.new_document(600, 1800, 'Assets')
        payload = png_bytes(16, 16)

        asset_id = ld.add_asset(document, payload, 'frame.png')

        assert len(asset_id) == 16
        assert asset_id in document.assets
        stored = document.assets[asset_id]
        assert stored['filename'] == 'frame.png'
        assert stored['data'].startswith('data:image/png;base64,')
        assert ld.resolve_asset(document, asset_id) == payload
        assert ld.resolve_asset(document, 'missing') is None

    def test_jpeg_filename_uses_jpeg_mime(self):
        document = ld.new_document(600, 1800, 'Assets')
        ok, buffer = cv2.imencode('.jpg', np.zeros((8, 8, 3), np.uint8))
        assert ok
        asset_id = ld.add_asset(document, buffer.tobytes(), 'photo.jpg')
        assert document.assets[asset_id]['data'].startswith('data:image/jpeg;base64,')

    def test_duplicate_asset_bytes_reuse_the_same_id(self):
        document = ld.new_document(600, 1800, 'Assets')
        payload = png_bytes()
        first = ld.add_asset(document, payload, 'a.png')
        second = ld.add_asset(document, payload, 'b.png')
        assert first == second
        assert list(document.assets) == [first]

    def test_asset_count_limit(self):
        document = ld.new_document(600, 1800, 'Assets')
        for index in range(ld.MAX_ASSETS):
            ld.add_asset(document, b'asset-%d' % index, 'asset.png')
        assert len(document.assets) == ld.MAX_ASSETS
        assert ld.validate_document(document) == []
        with pytest.raises(ld.LayoutDocumentError):
            ld.add_asset(document, b'one-too-many', 'asset.png')

    def test_asset_size_limit(self):
        document = ld.new_document(600, 1800, 'Assets')
        with pytest.raises(ld.LayoutDocumentError):
            ld.add_asset(document, b'\x00' * (ld.MAX_ASSET_LENGTH + 1), 'huge.png')

    def test_add_asset_rejects_non_bytes(self):
        document = ld.new_document(600, 1800, 'Assets')
        with pytest.raises(ld.LayoutDocumentError):
            ld.add_asset(document, 'not-bytes', 'asset.png')

    def test_resolve_asset_handles_reference_and_corrupt_data(self):
        document = ld.new_document(600, 1800, 'Assets')
        document.assets['ref'] = {'kind': 'reference', 'filename': 'frame.png'}
        document.assets['broken'] = {'filename': 'broken.png',
                                     'data': 'data:image/png;base64,!!!not-base64!!!'}
        assert ld.resolve_asset(document, 'ref') is None
        assert ld.resolve_asset(document, 'broken') is None

    def test_image_layer_requires_existing_asset(self):
        document = ld.load_document(v3_storage(layers=[image_layer('i1', asset='missing')]))
        errors = ld.validate_document(document)
        assert any('missing from document assets' in error for error in errors), errors


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

class TestValidateDocument:
    def valid_all_types_document(self):
        payload = png_bytes()
        return ld.load_document(v3_storage(
            assets={'logo': {'filename': 'logo.png', 'data': data_uri(payload)}},
            layers=[image_layer('i1', asset='logo'), photo_layer('p1'), text_layer('t1')],
        ))

    def test_valid_document_has_no_errors(self):
        assert ld.validate_document(self.valid_all_types_document()) == []

    def test_non_document_input_returns_error(self):
        assert ld.validate_document(None)
        assert ld.validate_document(42)
        assert ld.validate_document(object())
        assert ld.validate_document([1, 2, 3])

    def test_raw_mapping_is_validated_without_raising(self):
        assert ld.validate_document(load_real_template('strip.json')) == []
        assert ld.validate_document({'schema_version': 3, 'id': 'x' * 32,
                                     'name': 'No page', 'layers': []})

    def test_never_raises_on_garbage_attributes(self):
        document = ld.new_document(600, 1800, 'Garbage')
        document.id = None
        document.name = 42
        document.page = object()
        document.layers = [object(), None]
        errors = ld.validate_document(document)
        assert errors
        assert all(isinstance(error, str) for error in errors)

    def test_page_limits(self):
        document = self.valid_all_types_document()
        document.page.width = 99
        assert any('page.width' in error for error in ld.validate_document(document))

        document = self.valid_all_types_document()
        document.page.height = 10001
        assert any('page.height' in error for error in ld.validate_document(document))

        document = self.valid_all_types_document()
        document.page.width = 600.5
        assert any('page.width' in error for error in ld.validate_document(document))

        document = self.valid_all_types_document()
        document.page.dpi = 71
        assert any('page.dpi' in error for error in ld.validate_document(document))

        document = self.valid_all_types_document()
        document.page.dpi = 1201
        assert any('page.dpi' in error for error in ld.validate_document(document))

    def test_layer_count_limit(self):
        document = ld.new_document(10000, 10000, 'Many')
        for index in range(ld.MAX_LAYERS + 1):
            document.layers.append(ld.Layer(id='l%d' % index, type='photo',
                                            name='P', x=0, y=0, width=10, height=10,
                                            source=0,
                                            crop={'x': 0.5, 'y': 0.5, 'zoom': 1.0}))
        errors = ld.validate_document(document)
        assert any('at most 128' in error for error in errors), errors

    def test_oversized_layer_list_validation_is_bounded(self):
        document = ld.new_document(10000, 10000, 'Huge Layers')
        document.layers = [
            ld.Layer(id='l%d' % index, type='photo', name='P', x=0, y=0,
                     width=10, height=10, source=0,
                     crop={'x': 0.5, 'y': 0.5, 'zoom': 1.0})
            for index in range(5000)
        ]
        import time
        started = time.perf_counter()
        errors = ld.validate_document(document)
        elapsed = time.perf_counter() - started

        assert elapsed < 0.5, elapsed
        assert any('at most 128' in error for error in errors), errors

    def test_oversized_asset_list_validation_is_bounded(self):
        document = ld.new_document(600, 1800, 'Huge Assets')
        payload = data_uri(png_bytes())
        document.assets = {
            'asset%d' % index: {'filename': 'asset.png', 'data': payload}
            for index in range(2000)
        }
        import time
        started = time.perf_counter()
        errors = ld.validate_document(document)
        elapsed = time.perf_counter() - started

        assert elapsed < 0.5, elapsed
        assert any('at most 64' in error for error in errors), errors

    def test_duplicate_layer_ids(self):
        document = ld.load_document(v3_storage(layers=[
            photo_layer('same'), photo_layer('same'),
        ]))
        errors = ld.validate_document(document)
        assert any('duplicate layer id' in error for error in errors), errors

    def test_invalid_layer_type_and_geometry(self):
        document = self.valid_all_types_document()
        document.layers[1].type = 'sticker'
        errors = ld.validate_document(document)
        assert any('type must be one of' in error for error in errors), errors

        document = self.valid_all_types_document()
        document.layers[1].width = 0
        assert any('width must be greater than 0' in error
                   for error in ld.validate_document(document))

        document = self.valid_all_types_document()
        document.layers[1].height = -10
        assert any('height must be greater than 0' in error
                   for error in ld.validate_document(document))

        document = self.valid_all_types_document()
        document.layers[1].x = 'left'
        assert any('x must be a number' in error for error in ld.validate_document(document))

    def test_invalid_rotation_opacity_visibility(self):
        document = self.valid_all_types_document()
        document.layers[1].rotation = 500
        assert any('rotation must be between' in error
                   for error in ld.validate_document(document))

        document = self.valid_all_types_document()
        document.layers[1].opacity = 1.5
        assert any('opacity must be between' in error
                   for error in ld.validate_document(document))

        document = self.valid_all_types_document()
        document.layers[1].visible = 'yes'
        assert any('visible must be a boolean' in error
                   for error in ld.validate_document(document))

    def test_invalid_photo_crop(self):
        document = self.valid_all_types_document()
        document.layers[1].crop = {'x': 1.5, 'y': 0.5, 'zoom': 0.5}
        errors = ld.validate_document(document)
        assert any('crop.x' in error for error in errors), errors
        assert any('crop.zoom' in error for error in errors), errors

        document = self.valid_all_types_document()
        document.layers[1].crop = 'centre'
        assert any('crop must be an object' in error
                   for error in ld.validate_document(document))

    def test_invalid_image_fit(self):
        document = self.valid_all_types_document()
        document.layers[0].fit = 'fill'
        assert any('fit must be one of' in error
                   for error in ld.validate_document(document))

    def test_invalid_text_fields(self):
        document = self.valid_all_types_document()
        text = document.layers[2]
        text.text = 'x' * (ld.MAX_TEXT_LENGTH + 1)
        text.font_size = 3
        text.color = 'white'
        text.align = 'justify'
        text.line_spacing = 0
        text.bold = 'yes'
        errors = ld.validate_document(document)
        assert any('text is too long' in error for error in errors)
        assert any('font_size must be between' in error for error in errors)
        assert any('color must be #RRGGBB' in error for error in errors)
        assert any('align must be one of' in error for error in errors)
        assert any('line_spacing must be a positive number' in error for error in errors)
        assert any('bold must be a boolean' in error for error in errors)

    def test_invalid_text_font_size_bounds(self):
        document = self.valid_all_types_document()
        document.layers[2].font_size = 1001
        assert any('font_size must be between' in error
                   for error in ld.validate_document(document))

    def test_invalid_asset_entries(self):
        document = self.valid_all_types_document()
        document.assets['bad'] = {'filename': 'bad.png', 'data': 'not-a-data-uri'}
        errors = ld.validate_document(document)
        assert any('data URI must be image/png or image/jpeg' in error for error in errors)

        document = self.valid_all_types_document()
        document.assets['bad'] = {'data': data_uri(png_bytes())}
        errors = ld.validate_document(document)
        assert any('filename is required' in error for error in errors)

        document = self.valid_all_types_document()
        document.assets['bad'] = {'filename': 'x.png', 'kind': 'remote',
                                  'data': data_uri(png_bytes())}
        errors = ld.validate_document(document)
        assert any('unsupported asset kind' in error for error in errors)

    def test_asset_limit_in_validation(self):
        document = self.valid_all_types_document()
        for index in range(ld.MAX_ASSETS):
            document.assets['extra%d' % index] = {
                'filename': 'extra.png', 'data': data_uri(png_bytes()),
            }
        errors = ld.validate_document(document)
        assert any('assets must contain at most 64' in error for error in errors), errors

    def test_document_identity_and_print_options(self):
        document = self.valid_all_types_document()
        document.id = ''
        document.name = '   '
        document.description = 5
        errors = ld.validate_document(document)
        assert any('document id' in error for error in errors)
        assert any('document name is required' in error for error in errors)
        assert any('description must be a string' in error for error in errors)

        document = self.valid_all_types_document()
        document.print_options['duplicate_horizontal'] = 'yes'
        assert any('duplicate_horizontal must be a boolean' in error
                   for error in ld.validate_document(document))


# ---------------------------------------------------------------------------
# Limits constants
# ---------------------------------------------------------------------------

def test_contract_limit_constants():
    assert ld.SCHEMA_VERSION == 3
    assert ld.SUPPORTED_VERSIONS == (1, 2, 3)
    assert ld.MAX_LAYERS == 128
    assert ld.MAX_ASSETS == 64
    assert ld.MAX_ASSET_LENGTH == 16 * 1024 * 1024
    assert ld.MAX_CAPTURES == 128
    assert ld.MAX_TEXT_LENGTH == 4000
    assert (ld.MIN_FONT_SIZE, ld.MAX_FONT_SIZE) == (4, 1000)
    assert (ld.MIN_PAGE_DIMENSION, ld.MAX_PAGE_DIMENSION) == (100, 10000)
    assert (ld.MIN_DPI, ld.MAX_DPI) == (72, 1200)
    assert (ld.MIN_OPACITY, ld.MAX_OPACITY) == (0.0, 1.0)
    assert (ld.MIN_ROTATION, ld.MAX_ROTATION) == (-360.0, 360.0)
    assert ld.IMAGE_FITS == ('contain', 'cover', 'stretch')


# ---------------------------------------------------------------------------
# Legacy files stay byte-identical and old consumers keep working
# ---------------------------------------------------------------------------

class TestLegacyByteCompatibility:
    @pytest.mark.parametrize('template_name', ['strip.json', 'fullpage.json'])
    def test_untouched_legacy_files_stay_byte_identical(self, template_name):
        path = os.path.join(TEMPLATES_DIR, template_name)
        with open(path, 'rb') as handle:
            before = handle.read()

        document = ld.load_document(json.loads(before))
        ld.to_storage(document)
        ld.validate_document(document)

        with open(path, 'rb') as handle:
            after = handle.read()
        assert after == before

    @pytest.mark.parametrize('template_name', ['strip.json', 'fullpage.json'])
    def test_converted_document_matches_template_collage_metadata(self, template_name):
        path = os.path.join(TEMPLATES_DIR, template_name)
        with open(path, 'r') as handle:
            template = json.load(handle)
        document = ld.load_document(template)
        collage = TemplateCollage(path)

        assert ld.capture_count(document) == collage.get_capture_count()
        assert ld.capture_sources(document) == collage.get_slot_sources()
        assert len(ld.visible_photo_layers(document)) == collage.get_slot_count()
        assert (document.page.width, document.page.height) == (
            collage._page_width, collage._page_height,
        )
        assert (document.duplicate_horizontal, document.duplicate_vertical) == (
            collage._duplicate_horizontal, collage._duplicate_vertical,
        )

    def test_converted_photo_layers_match_normalized_legacy_slots(self):
        for template_name in ('strip.json', 'fullpage.json'):
            template = load_real_template(template_name)
            document = ld.load_document(template)
            normalized = layout_schema.normalize_layout(template)

            photo_layers = document.photo_layers()
            assert len(photo_layers) == len(normalized['photos'])
            for layer, slot in zip(photo_layers, normalized['photos']):
                assert (layer.x, layer.y, layer.width, layer.height) == (
                    slot['x'], slot['y'], slot['width'], slot['height'],
                )
                assert layer.source == slot['source']
                assert layer.crop == slot['crop']

    def test_converted_legacy_can_be_saved_as_v3_and_reopened(self, tmp_path):
        template = load_real_template('strip.json')
        document = ld.load_document(template, source_filename=os.path.join(TEMPLATES_DIR, 'strip.json'))
        path = tmp_path / 'strip-v3.json'
        path.write_text(json.dumps(ld.to_storage(document)), encoding='utf-8')

        reopened = ld.load_document(json.loads(path.read_text(encoding='utf-8')))

        assert reopened.id == document.id
        assert reopened.source_version == 3
        assert ld.capture_count(reopened) == 3
        assert [layer.id for layer in reopened.layers] == [layer.id for layer in document.layers]
        assert ld.validate_document(reopened) == []

    def test_template_collage_still_renders_legacy_files(self):
        strip = TemplateCollage(os.path.join(TEMPLATES_DIR, 'strip.json'))
        canvas = strip.assemble(['missing-photo-0.jpg'])  # defensive: skip, still page-sized
        assert canvas.shape == (1800, 600, 3)


# ---------------------------------------------------------------------------
# JSON bytes/text load parity
# ---------------------------------------------------------------------------

def test_load_document_accepts_mapping_string_and_bytes():
    storage = v3_storage(layers=[photo_layer('p0', source=0)])
    from_mapping = ld.load_document(storage)
    from_text = ld.load_document(json.dumps(storage))
    from_bytes = ld.load_document(json.dumps(storage).encode('utf-8'))

    assert ld.to_storage(from_mapping) == ld.to_storage(from_text) == ld.to_storage(from_bytes)
    assert from_text.id == from_mapping.id
