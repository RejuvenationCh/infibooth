"""Model-level command tests for the layered (v3) in-app layout editor.

Covers layer commands, multi-selection/alignment, geometry/rotation/crop/source,
text/image/photo attributes, dirty-vs-saved tracking, revision/undo/gesture
semantics, pending-inspector flushing, v3 save with legacy backup, duplication
and recovery-draft integration. No Kivy widgets and no camera.
"""

import json
import os
import time

import numpy as np
import pytest
from PIL import Image

from libs import layout_document
from libs.editor_recovery import EditorRecovery
from libs.layout_editor_model import (LayoutEditorError, LayoutEditorModel,
                                      PAGE_PRESETS, PreviewJobManager)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _samples(tmp_path, count=4, size=(320, 480)):
    paths = []
    for index in range(count):
        image = np.zeros((size[1], size[0], 3), dtype=np.uint8)
        image[:, :, index % 3] = 60 + index * 40
        path = tmp_path / f'sample{index}.png'
        Image.fromarray(image[:, :, ::-1]).save(path)
        paths.append(str(path))
    return paths


def _model(tmp_path, **kwargs):
    samples = kwargs.pop('sample_images', None) or _samples(tmp_path)
    return LayoutEditorModel(
        templates_dir=tmp_path / 'templates',
        sample_images=samples,
        recovery_dir=tmp_path / 'editor-recovery',
        **kwargs,
    )


def _save_artwork(tmp_path, name='art.png', size=(120, 60), color=(200, 40, 40, 255)):
    path = tmp_path / name
    Image.new('RGBA', size, color).save(path)
    return path


def _photo_layer(model, x=20, y=20, width=260, height=540):
    return model.add_photo_layer(x=x, y=y, width=width, height=height)


def _layer(model, layer_id):
    layer = model.get_layer(layer_id)
    assert layer is not None
    return layer


def _ids(model):
    return [layer.id for layer in model.layers]


# ---------------------------------------------------------------------------
# Document factory / v3 identity
# ---------------------------------------------------------------------------

def test_new_document_is_v3_with_stable_id(tmp_path):
    model = _model(tmp_path)
    document = model.document
    assert layout_document.detect_version(model.layout) == 3
    assert document.source_version == 3
    assert document.converted_from_legacy is False
    assert len(document.id) == 32 and int(document.id, 16) >= 0
    assert model.filename is None
    assert model.dirty is False
    assert model.layers == []
    stored = json.loads(json.dumps(model.layout))
    assert stored['schema_version'] == 3
    assert stored['page']['width'] == 600
    assert stored['layers'] == []
    # The id survives page renames (document identity, not filename).
    document_id = document.id
    model.set_name('Renamed')
    model.set_page_size(1200, 1800)
    assert model.document.id == document_id


def test_page_presets_custom_dimensions_and_dpi(tmp_path):
    model = _model(tmp_path)
    model.new_layout(*PAGE_PRESETS['strip'], name='Strip Test')
    assert (model.document.page.width, model.document.page.height) == (600, 1800)
    model.apply_page_preset('fullpage')
    assert (model.document.page.width, model.document.page.height) == (1800, 1200)
    model.set_page_size(721, 1081)
    assert (model.document.page.width, model.document.page.height) == (721, 1081)
    assert model.document.page.dpi == layout_document.DEFAULT_DPI
    model.set_page_dpi(600)
    assert model.document.page.dpi == 600
    with pytest.raises(LayoutEditorError):
        model.set_page_size(50, 1800)
    with pytest.raises(LayoutEditorError):
        model.set_page_dpi(10)
    assert (model.document.page.width, model.document.page.dpi) == (721, 600)


def test_page_resize_scales_layers_and_undoes(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    layer_id = _photo_layer(model, x=60, y=90, width=300, height=900)
    model.set_page_size(1200, 1800)
    layer = _layer(model, layer_id)
    assert (layer.x, layer.y, layer.width, layer.height) == (120, 90, 600, 900)
    assert model.undo() is True
    layer = _layer(model, layer_id)
    assert (layer.x, layer.y, layer.width, layer.height) == (60, 90, 300, 900)


def test_print_options_duplication_flags(tmp_path):
    model = _model(tmp_path)
    model.set_duplicate_flags(horizontal=True)
    assert model.document.duplicate_horizontal is True
    assert model.layout['print_options']['duplicate_horizontal'] is True
    model.set_duplicate_flags(vertical=True)
    assert model.document.duplicate_vertical is True
    assert model.layout['print_options']['duplicate_horizontal'] is True
    model.set_duplicate_flags(horizontal=False, vertical=False)
    assert model.document.duplicate_horizontal is False
    assert model.document.duplicate_vertical is False


# ---------------------------------------------------------------------------
# Layer creation
# ---------------------------------------------------------------------------

def test_add_photo_layer_assigns_dense_capture_and_defaults(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    first = _photo_layer(model)
    second = _photo_layer(model, x=320, y=20, width=260, height=540)
    assert [layer.source for layer in model.layers] == [0, 1]
    assert model.get_capture_count() == 2
    assert all(layer.type == 'photo' for layer in model.layers)
    assert _layer(model, first).crop == {'x': 0.5, 'y': 0.5, 'zoom': 1.0}
    assert _layer(model, first).opacity == 1.0
    assert _layer(model, first).visible is True
    assert _layer(model, first).locked is False
    assert _layer(model, first).rotation == 0.0


def test_add_text_layer_defaults_and_attributes(tmp_path):
    model = _model(tmp_path)
    layer_id = model.add_text_layer('Hello world', x=10, y=20, width=300, height=100)
    layer = _layer(model, layer_id)
    assert layer.type == 'text'
    assert layer.text == 'Hello world'
    assert layer.font == layout_document.DEFAULT_FONT
    assert layer.font_size == layout_document.DEFAULT_FONT_SIZE
    assert layer.color == layout_document.DEFAULT_COLOR
    assert layer.align == 'left'
    assert layer.line_spacing == pytest.approx(layout_document.DEFAULT_LINE_SPACING)
    assert layer.bold is False and layer.italic is False
    # Text layers never create captures.
    assert model.get_capture_count() == 0
    assert model.capture_ready() is False


def test_add_image_layer_embeds_asset_and_reports_metadata(tmp_path):
    model = _model(tmp_path)
    art = _save_artwork(tmp_path)
    asset_id = model.import_asset(art)
    layer_id = model.add_image_layer(asset_id, x=0, y=0, width=600, height=300)
    layer = _layer(model, layer_id)
    assert layer.type == 'image'
    assert layer.asset == asset_id
    assert layer.fit == 'contain'
    assert model.document.assets[asset_id]['data'].startswith('data:image/png;base64,')
    os.remove(art)
    # Embedded asset survives the external file going away.
    assert layout_document.resolve_asset(model.document, asset_id)
    assert model.get_capture_count() == 0


def test_import_image_layer_convenience(tmp_path):
    model = _model(tmp_path)
    art = tmp_path / 'logo.jpg'
    Image.new('RGB', (80, 40), (10, 20, 30)).save(art)
    layer_id = model.import_image_layer(art, x=30, y=40)
    layer = _layer(model, layer_id)
    assert layer.type == 'image'
    assert model.document.assets[layer.asset]['data'].startswith('data:image/jpeg;base64,')
    model.set_image_fit(layer_id, 'cover')
    assert _layer(model, layer_id).fit == 'cover'


def test_import_asset_rejects_oversized_artwork(tmp_path):
    model = _model(tmp_path, max_artwork_length=2000)
    big = tmp_path / 'big.png'
    Image.new('RGB', (200, 200), (0, 190, 0)).save(big, compress_level=0)
    with pytest.raises(LayoutEditorError):
        model.import_asset(big)
    assert model.document.assets == {}
    # A small image is accepted under the same limit.
    second_root = tmp_path / 'second'
    second_root.mkdir()
    model2 = _model(second_root)
    small = second_root / 'small.png'
    Image.new('RGB', (10, 10), (0, 190, 0)).save(small)
    assert model2.import_asset(small)


def test_max_layers_is_enforced(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    for index in range(layout_document.MAX_LAYERS):
        model.add_photo_layer(x=index % 500, y=index % 900, width=50, height=50)
    with pytest.raises(LayoutEditorError):
        model.add_photo_layer(x=0, y=0, width=50, height=50)
    assert len(model.layers) == layout_document.MAX_LAYERS


# ---------------------------------------------------------------------------
# Layer list commands
# ---------------------------------------------------------------------------

def test_rename_visible_lock_opacity(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model)
    model.rename_layer(layer_id, 'Background Photo')
    model.set_layer_visible(layer_id, False)
    model.set_layer_opacity(layer_id, 0.35)
    model.set_layer_locked(layer_id, True)
    layer = _layer(model, layer_id)
    assert layer.name == 'Background Photo'
    assert layer.visible is False
    assert layer.locked is True
    assert layer.opacity == pytest.approx(0.35)
    with pytest.raises(LayoutEditorError):
        model.set_layer_opacity(layer_id, 1.5)
    with pytest.raises(LayoutEditorError):
        model.rename_layer(layer_id, '')


def test_delete_layer_compacts_capture_sources(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    for index in range(3):
        model.add_photo_layer(x=10 + index * 190, y=10, width=180, height=400)
    assert model.get_capture_count() == 3
    model.delete_layer(model.layers[0].id)
    assert [layer.source for layer in model.layers] == [0, 1]
    assert model.get_capture_count() == 2
    assert len(model.layers) == 2


def test_delete_selected_deletes_all_and_keeps_photo_sources_dense(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    for index in range(3):
        model.add_photo_layer(x=10 + index * 190, y=10, width=180, height=400)
    ids = [layer.id for layer in model.layers]
    model.set_selection([ids[0], ids[2]])
    assert model.delete_selected() == 2
    assert _ids(model) == [ids[1]]
    assert model.layers[0].source == 0


def test_duplicate_layer_gets_new_id_and_offset(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model, x=20, y=20, width=200, height=300)
    duplicate_id = model.duplicate_layer(layer_id)
    assert duplicate_id != layer_id
    assert _ids(model) == [layer_id, duplicate_id]
    duplicate = _layer(model, duplicate_id)
    assert (duplicate.x, duplicate.y) == (30, 30)
    assert duplicate.source == 0  # same capture reused, no new source
    assert model.get_capture_count() == 1


def test_duplicate_selected_copies_every_selected_layer(tmp_path):
    model = _model(tmp_path)
    first = _photo_layer(model, x=0, y=0, width=100, height=100)
    second = _photo_layer(model, x=200, y=0, width=100, height=100)
    model.set_selection([first, second])
    assert len(model.duplicate_selected()) == 2
    assert len(model.layers) == 4
    assert len(set(_ids(model))) == 4


def test_reorder_layers_up_down_and_to_index(tmp_path):
    model = _model(tmp_path)
    first = _photo_layer(model, x=0, y=0, width=100, height=100)
    second = _photo_layer(model, x=50, y=0, width=100, height=100)
    third = _photo_layer(model, x=100, y=0, width=100, height=100)
    assert _ids(model) == [first, second, third]
    assert model.reorder_layer(first, +1) is True
    assert _ids(model) == [second, first, third]
    assert model.reorder_layer(third, -1) is True
    assert _ids(model) == [second, third, first]
    assert model.move_layer_to(first, 0) is True
    assert _ids(model) == [first, second, third]
    # No-ops are ignored.
    assert model.reorder_layer(third, +1) is False
    assert model.move_layer_to(first, 0) is False


def test_locked_layer_rejects_edits_but_not_selection(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model, x=10, y=10, width=100, height=100)
    model.set_layer_locked(layer_id, True)
    model.select_only(layer_id)
    assert model.selected_ids == [layer_id]
    for command in (
        lambda: model.set_layer_geometry(layer_id, x=50),
        lambda: model.set_layer_rotation(layer_id, 45),
        lambda: model.rename_layer(layer_id, 'x'),
        lambda: model.delete_layer(layer_id),
        lambda: model.duplicate_layer(layer_id),
        lambda: model.set_layer_opacity(layer_id, 0.5),
    ):
        with pytest.raises(LayoutEditorError):
            command()
    model.set_layer_visible(layer_id, False)  # visibility/lock toggles stay allowed
    model.set_layer_locked(layer_id, False)
    model.set_layer_geometry(layer_id, x=50)
    assert _layer(model, layer_id).x == 50


# ---------------------------------------------------------------------------
# Geometry / rotation / crop / source
# ---------------------------------------------------------------------------

def test_geometry_is_clamped_to_the_page(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    layer_id = _photo_layer(model)
    model.set_layer_geometry(layer_id, x=-50, y=9999, width=5000, height=5000)
    layer = _layer(model, layer_id)
    assert layer.x >= 0 and layer.y >= 0
    assert layer.width >= 1 and layer.height >= 1
    assert layer.x + layer.width <= 600
    assert layer.y + layer.height <= 1800
    model.set_layer_geometry(layer_id, width=100, height=100)
    model.set_layer_geometry(layer_id, x=10, y=20)
    layer = _layer(model, layer_id)
    assert (layer.x, layer.y) == (10, 20)


def test_rotation_is_normalised_and_undoable(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model)
    assert model.set_layer_rotation(layer_id, 450) is True
    assert _layer(model, layer_id).rotation == pytest.approx(90)
    model.set_layer_rotation(layer_id, -450)
    assert _layer(model, layer_id).rotation == pytest.approx(-90)
    model.set_layer_rotation(layer_id, 0)
    assert _layer(model, layer_id).rotation == pytest.approx(0)
    with pytest.raises(LayoutEditorError):
        model.set_layer_rotation(layer_id, 'sideways')
    assert model.undo() is True
    assert _layer(model, layer_id).rotation == pytest.approx(-90)


def test_photo_crop_and_reset(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model)
    model.set_photo_crop(layer_id, crop_x=-1, crop_y=2, zoom=0.1)
    crop = _layer(model, layer_id).crop
    assert crop == {'x': 0.0, 'y': 1.0, 'zoom': 1.0}
    model.set_photo_crop(layer_id, crop_x=0.25, crop_y=0.75, zoom=1.5)
    assert _layer(model, layer_id).crop == {'x': 0.25, 'y': 0.75, 'zoom': 1.5}
    model.reset_photo_crop(layer_id)
    assert _layer(model, layer_id).crop == {'x': 0.5, 'y': 0.5, 'zoom': 1.0}


def test_source_reassignment_and_new_capture(tmp_path):
    model = _model(tmp_path)
    first = _photo_layer(model)
    second = _photo_layer(model)
    third = _photo_layer(model)
    assert [layer.source for layer in model.layers] == [0, 1, 2]
    assert model.get_capture_count() == 3
    # Reusing an existing capture keeps reuse relations and drops the spare source.
    model.set_photo_source(third, 0)
    assert [layer.source for layer in model.layers] == [0, 1, 0]
    assert model.get_capture_count() == 2
    # Adding a capture appends the next dense source.
    model.add_capture_source(third)
    assert _layer(model, third).source == 2
    assert model.get_capture_count() == 3
    with pytest.raises(LayoutEditorError):
        model.set_photo_source(first, 99)
    # Repeating again keeps the capture count stable.
    model.set_photo_source(third, 0)
    assert model.get_capture_count() == 2
    assert sorted(layer.source for layer in model.layers) == [0, 0, 1]


def test_hidden_photo_layers_still_need_captures_but_not_activation(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model)
    model.set_layer_visible(layer_id, False)
    assert model.get_capture_count() == 1
    assert model.capture_ready() is False  # no visible photo layer
    assert model.document.photo_layers()[0].source == 0
    model.set_layer_visible(layer_id, True)
    assert model.capture_ready() is True


# ---------------------------------------------------------------------------
# Inspector batch update / validation
# ---------------------------------------------------------------------------

def test_update_layer_batch_geometry_and_rotation(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model)
    assert model.update_layer(layer_id, x=30, y=40, width=200, height=300,
                              rotation=12.5, opacity=0.8, visible=False,
                              locked=True, name='Inspected') is True
    layer = _layer(model, layer_id)
    assert (layer.x, layer.y, layer.width, layer.height) == (30, 40, 200, 300)
    assert layer.rotation == pytest.approx(12.5)
    assert layer.opacity == pytest.approx(0.8)
    assert layer.visible is False and layer.locked is True
    assert layer.name == 'Inspected'
    model.set_layer_locked(layer_id, False)
    # Re-applying the same values is a no-op: no revision, no history entry.
    revision = model.revision
    undo_depth = len(model._undo)
    assert model.update_layer(layer_id, x=30, y=40, width=200, height=300) is False
    assert model.revision == revision
    assert len(model._undo) == undo_depth


def test_invalid_inspector_values_raise_and_keep_document_unchanged(tmp_path):
    model = _model(tmp_path)
    text_id = model.add_text_layer('Hi')
    before = json.dumps(model.layout, sort_keys=True)
    revision = model.revision
    for fields in (
        {'font_size': 1},
        {'font_size': 'big'},
        {'color': 'red'},
        {'color': '#GGGGGG'},
        {'align': 'justify'},
        {'text': 123},
        {'text': 'x' * (layout_document.MAX_TEXT_LENGTH + 1)},
        {'line_spacing': 0},
        {'opacity': 2},
        {'rotation': 'up'},
        {'x': 'left'},
        {'width': 0},
    ):
        with pytest.raises(LayoutEditorError):
            model.update_layer(text_id, record=True, **fields)
    assert json.dumps(model.layout, sort_keys=True) == before
    assert model.revision == revision
    assert model.can_undo() is True  # the creation entry only


def test_text_attribute_updates(tmp_path):
    model = _model(tmp_path)
    layer_id = model.add_text_layer('Hello')
    model.set_text_content(layer_id, 'Halo dunia\nbaris dua')
    model.set_text_font(layer_id, 'Montserrat')
    model.set_text_size(layer_id, 72)
    model.set_text_color(layer_id, '#112233')
    model.set_text_alignment(layer_id, 'center')
    model.set_text_line_spacing(layer_id, 1.3)
    model.update_layer(layer_id, bold=True, italic=True)
    layer = _layer(model, layer_id)
    assert layer.text.startswith('Halo dunia')
    assert layer.font_size == 72
    assert layer.color == '#112233'
    assert layer.align == 'center'
    assert layer.line_spacing == pytest.approx(1.3)
    assert layer.bold is True and layer.italic is True
    with pytest.raises(LayoutEditorError):
        model.set_text_alignment(layer_id, 'justify')
    with pytest.raises(LayoutEditorError):
        model.set_text_color(layer_id, '#12345')


def test_image_asset_and_fit_updates(tmp_path):
    model = _model(tmp_path)
    asset_id = model.import_asset(_save_artwork(tmp_path))
    layer_id = model.add_image_layer(asset_id)
    model.update_layer(layer_id, fit='cover')
    assert _layer(model, layer_id).fit == 'cover'
    with pytest.raises(LayoutEditorError):
        model.update_layer(layer_id, fit='fill')
    other_asset = model.import_asset(_save_artwork(tmp_path, 'other.png', color=(0, 0, 255, 255)))
    model.set_image_asset(layer_id, other_asset)
    assert _layer(model, layer_id).asset == other_asset
    with pytest.raises(LayoutEditorError):
        model.set_image_asset(layer_id, 'missing-asset')
    # Re-importing an external file into an image layer embeds a new asset.
    replacement = _save_artwork(tmp_path, 'replacement.png', color=(0, 255, 0, 255))
    model.import_image_asset(layer_id, replacement)
    assert _layer(model, layer_id).asset != other_asset


# ---------------------------------------------------------------------------
# Selection / alignment / distribution / nudging
# ---------------------------------------------------------------------------

def test_selection_helpers(tmp_path):
    model = _model(tmp_path)
    first = _photo_layer(model)
    second = _photo_layer(model)
    third = _photo_layer(model)
    model.select_only(first)
    assert model.selected_ids == [first]
    model.toggle_selected(second)
    assert model.selected_ids == [first, second]
    model.toggle_selected(first)
    assert model.selected_ids == [second]
    model.select_all()
    assert model.selected_ids == [first, second, third]
    model.clear_selection()
    assert model.selected_ids == []
    model.set_selection([third, first])
    assert [layer.id for layer in model.selected_layers()] == [third, first]
    with pytest.raises(LayoutEditorError):
        model.select_only('missing')


def test_align_single_layer_aligns_to_canvas_bounds(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1000)
    layer_id = _photo_layer(model, x=120, y=200, width=200, height=300)
    model.set_selection([layer_id])
    model.align_selected('left')
    assert _layer(model, layer_id).x == 0
    model.align_selected('center')
    assert _layer(model, layer_id).x == 200
    model.align_selected('right')
    assert _layer(model, layer_id).x == 400
    model.align_selected('top')
    assert _layer(model, layer_id).y == 0
    model.align_selected('middle')
    assert _layer(model, layer_id).y == 350
    model.align_selected('bottom')
    assert _layer(model, layer_id).y == 700


def test_align_selected_moves_bounding_boxes(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 600)
    first = _photo_layer(model, x=10, y=10, width=100, height=100)
    second = _photo_layer(model, x=200, y=50, width=200, height=80)
    model.set_selection([first, second])
    model.align_selected('left')
    assert _layer(model, first).x == 10
    assert _layer(model, second).x == 10
    model.align_selected('right')
    assert _layer(model, first).x + _layer(model, first).width == 210
    assert _layer(model, second).x + _layer(model, second).width == 210
    model.align_selected('top')
    assert _layer(model, first).y == 10 and _layer(model, second).y == 10
    model.align_selected('bottom')
    assert _layer(model, first).y + _layer(model, first).height == 110
    assert _layer(model, second).y + _layer(model, second).height == 110
    # One undo entry per alignment command.
    undo_before = len(model._undo)
    model.align_selected('middle')
    assert len(model._undo) == undo_before + 1
    assert model.undo() is True


def test_align_rotated_layer_uses_visible_bounds(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 600)
    first = _photo_layer(model, x=10, y=10, width=100, height=100)
    rotated = _photo_layer(model, x=200, y=100, width=100, height=100)
    model.set_layer_rotation(rotated, 90)
    rotated_layer = _layer(model, rotated)
    # Rotating a square keeps its bounds; use a rectangle instead.
    model.set_layer_geometry(rotated, x=200, y=100, width=120, height=40)
    model.set_layer_rotation(rotated, 90)
    assert _layer(model, rotated).rotation == pytest.approx(90)
    # Rotated bbox is 40 wide: 200+60-20 = 240 .. 280
    model.set_selection([first, rotated])
    model.align_selected('left')
    # The already-leftmost layer does not move; the rotated layer is clamped at
    # the page edge because its visible bounds start at x=240.
    assert _layer(model, first).x == 10
    assert _layer(model, rotated).x == 0


def test_distribute_selected_evenly(tmp_path):
    model = _model(tmp_path)
    model.new_layout(1000, 1000)
    ids = []
    for x in (0, 100, 900):
        ids.append(model.add_photo_layer(x=x, y=0, width=100, height=100))
    model.set_selection(ids)
    model.distribute_selected('horizontal')
    xs = sorted(layer.x for layer in model.selected_layers())
    assert xs[0] == 0 and xs[-1] == 900
    gaps = [xs[1] - (xs[0] + 100), xs[2] - (xs[1] + 100)]
    assert gaps[0] == pytest.approx(gaps[1])
    with pytest.raises(LayoutEditorError):
        model.set_selection(ids[:2])
        model.distribute_selected('horizontal')
    ids_v = [model.add_photo_layer(x=0, y=y, width=100, height=100)
             for y in (0, 200, 700)]
    model.set_selection(ids_v)
    model.distribute_selected('vertical')
    ys = sorted(layer.y for layer in model.selected_layers())
    gaps = [ys[1] - (ys[0] + 100), ys[2] - (ys[1] + 100)]
    assert gaps[0] == pytest.approx(gaps[1])


def test_nudge_selected_and_clamping(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 600)
    layer_id = _photo_layer(model, x=10, y=10, width=100, height=100)
    model.select_only(layer_id)
    model.nudge_selected(1, 0)
    assert _layer(model, layer_id).x == 11
    model.nudge_selected(0, 10)
    assert _layer(model, layer_id).y == 20
    model.nudge_selected(-1000, -1000)
    assert (_layer(model, layer_id).x, _layer(model, layer_id).y) == (0, 0)
    model.nudge_selected(10000, 10000)
    assert _layer(model, layer_id).x + _layer(model, layer_id).width == 600
    # A nudge that cannot move is a no-op.
    revision = model.revision
    assert model.nudge_selected(1, 1) is False
    assert model.revision == revision
    # Locked layers are not nudged.
    model.set_layer_locked(layer_id, True)
    with pytest.raises(LayoutEditorError):
        model.nudge_selected(1, 0)


# ---------------------------------------------------------------------------
# Dirty state / revision / history / gestures
# ---------------------------------------------------------------------------

def test_dirty_tracks_content_and_undo_to_saved_is_clean(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Dirty Test')
    layer_id = _photo_layer(model)
    filename = model.save()
    assert model.dirty is False
    assert model.saved_content_hash == model.content_hash()
    model.set_layer_geometry(layer_id, x=123)
    assert model.dirty is True
    model.undo()
    assert model.dirty is False  # undo back to the saved content == clean
    model.redo()
    assert model.dirty is True
    model.set_name('Dirty Test')  # no-op does not add history/revision
    revision = model.revision
    model.set_name('Dirty Test')
    assert model.revision == revision
    saved = json.loads((model.templates_dir / filename).read_text(encoding='utf-8'))
    assert saved['id'] == model.document.id


def test_noop_mutations_do_not_advance_revision(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model, x=10, y=10, width=100, height=100)
    model.save()
    revision = model.revision
    undo_depth = len(model._undo)
    model.set_layer_geometry(layer_id, x=10, y=10, width=100, height=100)
    model.set_layer_rotation(layer_id, 0)
    model.set_layer_opacity(layer_id, 1.0)
    model.set_layer_visible(layer_id, True)
    model.set_layer_locked(layer_id, False)
    model.set_photo_crop(layer_id, 0.5, 0.5, 1.0)
    model.set_name('Untitled Layout')
    model.set_page_size(600, 1800)
    model.set_duplicate_flags(False, False)
    assert model.revision == revision
    assert len(model._undo) == undo_depth
    assert model.dirty is False


def test_one_undo_entry_per_continuous_gesture(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model, x=0, y=0, width=100, height=100)
    revision = model.revision
    undo_depth = len(model._undo)
    model.begin_gesture()
    for step in range(20):
        model.set_layer_geometry(layer_id, x=step + 1, record=False)
    model.end_gesture()
    assert _layer(model, layer_id).x == 20
    assert len(model._undo) == undo_depth + 1
    assert model.revision > revision
    assert model.undo() is True
    assert _layer(model, layer_id).x == 0
    assert model.redo() is True
    assert _layer(model, layer_id).x == 20


def test_noop_gesture_adds_no_history(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model, x=0, y=0, width=100, height=100)
    undo_depth = len(model._undo)
    revision = model.revision
    model.begin_gesture()
    model.set_layer_geometry(layer_id, x=0, record=False)
    model.set_layer_geometry(layer_id, x=0, record=False)
    model.end_gesture()
    assert len(model._undo) == undo_depth
    assert model.revision == revision


def test_history_bounded_and_new_edit_clears_redo(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model, x=0, y=0, width=100, height=100)
    for step in range(80):
        model.set_layer_geometry(layer_id, x=step)
    assert len(model._undo) <= 60
    model.undo()
    assert model.can_redo() is True
    model.set_layer_geometry(layer_id, x=5)
    assert model.can_redo() is False


# ---------------------------------------------------------------------------
# Pending inspector flush
# ---------------------------------------------------------------------------

def test_pending_inspector_edits_are_flushed_before_save(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model, x=10, y=10, width=100, height=100)
    filename = model.save()
    applied = {'count': 0}

    def flusher():
        applied['count'] += 1
        model.set_layer_geometry(layer_id, x=77)

    model.set_pending_edit_flusher(flusher)
    assert model.dirty is False
    model.save()
    assert applied['count'] == 1
    saved = json.loads((model.templates_dir / filename).read_text(encoding='utf-8'))
    assert saved['layers'][0]['x'] == 77
    assert model.dirty is False


def test_invalid_pending_edit_blocks_save_and_event_activation(tmp_path):
    from libs.events import EventStore

    model = _model(tmp_path)
    layer_id = _photo_layer(model, x=10, y=10, width=100, height=100)
    filename = model.save()
    original = (model.templates_dir / filename).read_bytes()

    def failing_flusher():
        raise LayoutEditorError('X must be a number')

    model.set_pending_edit_flusher(failing_flusher)
    with pytest.raises(LayoutEditorError):
        model.save()
    assert (model.templates_dir / filename).read_bytes() == original

    store = EventStore(tmp_path / 'events')
    event = store.create_event('Flush Failure')
    store.set_active_event_id(event['id'])
    with pytest.raises(LayoutEditorError):
        model.enable_for_active_event(store)
    assert store.get_event(event['id'])['settings']['templates'] == []
    # Editing the document is still possible; the editor stays open.
    model.set_layer_geometry(layer_id, x=50)
    assert _layer(model, layer_id).x == 50


def test_flush_before_duplicate_and_save_as(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model, x=10, y=10, width=100, height=100)
    filename = model.save()
    calls = []

    def flusher():
        calls.append('flush')
        model.set_name('Flushed Name')

    model.set_pending_edit_flusher(flusher)
    copy_filename = model.duplicate_layout(switch=True)
    assert calls == ['flush']
    copied = json.loads((model.templates_dir / copy_filename).read_text(encoding='utf-8'))
    assert copied['name'] == 'Flushed Name (copy)'
    assert model.filename == copy_filename
    model.save_as_copy()
    assert len(calls) >= 2


# ---------------------------------------------------------------------------
# Save / reopen / v1-v2 compatibility / backup
# ---------------------------------------------------------------------------

def test_save_writes_v3_explicitly_and_reopen_preserves_identity(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Round Trip')
    photo = _photo_layer(model, x=15, y=25, width=200, height=400)
    text = model.add_text_layer('Halo', x=20, y=500, width=300, height=80)
    model.set_layer_rotation(photo, 33.5)
    model.set_photo_crop(photo, 0.25, 0.75, 1.5)
    model.set_text_color(text, '#A1B2C3')
    filename = model.save()
    raw = json.loads((model.templates_dir / filename).read_text(encoding='utf-8'))
    assert raw['schema_version'] == 3
    assert raw['id'] == model.document.id
    assert [layer['id'] for layer in raw['layers']] == _ids(model)
    assert raw['layers'][0]['rotation'] == pytest.approx(33.5)
    assert raw['layers'][0]['crop'] == {'x': 0.25, 'y': 0.75, 'zoom': 1.5}

    reopened = _model(tmp_path)
    reopened.load(filename)
    assert reopened.document.id == model.document.id
    assert _ids(reopened) == _ids(model)
    assert reopened.dirty is False
    assert reopened.layout == model.layout
    assert reopened.get_capture_count() == 1


def test_save_reopen_preserves_hidden_locked_opacity_and_fit(tmp_path):
    model = _model(tmp_path)
    asset_id = model.import_asset(_save_artwork(tmp_path))
    image = model.add_image_layer(asset_id, x=0, y=0, width=100, height=100)
    model.update_layer(image, fit='stretch', opacity=0.4, visible=False, locked=True)
    filename = model.save()
    reopened = _model(tmp_path)
    reopened.load(filename)
    layer = reopened.layers[0]
    assert layer.fit == 'stretch'
    assert layer.opacity == pytest.approx(0.4)
    assert layer.visible is False and layer.locked is True
    assert layout_document.resolve_asset(reopened.document, layer.asset)


def test_legacy_v1_v2_conversion_is_in_memory_and_save_backs_up_original(tmp_path):
    model = _model(tmp_path)
    templates = tmp_path / 'templates'
    templates.mkdir(parents=True, exist_ok=True)
    legacy = {
        'name': 'Legacy Layout',
        'page': {'width': 600, 'height': 900},
        'photos': [
            {'x': 10, 'y': 10, 'width': 100, 'height': 100},
            {'x': 200, 'y': 10, 'width': 100, 'height': 100},
        ],
        'background': 'data:image/png;base64,' + 'A' * 40,
    }
    path = templates / 'legacy.json'
    path.write_text(json.dumps(legacy), encoding='utf-8')
    original = path.read_bytes()

    model.load('legacy.json')
    assert model.document.source_version == 1
    assert model.document.converted_from_legacy is True
    assert [layer.type for layer in model.layers] == ['image', 'photo', 'photo']
    assert model.get_capture_count() == 2
    assert path.read_bytes() == original  # untouched until an explicit save
    assert model.dirty is False

    filename = model.save()
    assert filename == 'legacy.json'
    saved = json.loads(path.read_text(encoding='utf-8'))
    assert saved['schema_version'] == 3
    assert saved['id'] == model.document.id
    assert [layer['type'] for layer in saved['layers']] == ['image', 'photo', 'photo']
    backups = list((tmp_path / 'editor-recovery' / 'legacy-backups').iterdir())
    assert len(backups) == 1
    assert backups[0].read_bytes() == original
    # Saving the v3 file again does not create more legacy backups.
    model.set_name('Legacy Updated')
    model.save()
    assert len(list((tmp_path / 'editor-recovery' / 'legacy-backups').iterdir())) == 1


def test_save_failure_keeps_previous_file_and_recovery_draft(tmp_path, monkeypatch):
    from libs import layout_editor_model as model_module

    model = _model(tmp_path)
    layer_id = _photo_layer(model, x=10, y=10, width=100, height=100)
    filename = model.save()
    original = (model.templates_dir / filename).read_bytes()
    model.set_layer_geometry(layer_id, x=88)
    model.request_recovery_draft()
    model.tick_recovery(now=time.time() + 10)
    assert model.find_recovery_draft() is not None

    def failing_replace(source, target):
        raise OSError('disk full')

    monkeypatch.setattr(model_module.os, 'replace', failing_replace)
    with pytest.raises(OSError):
        model.save()
    monkeypatch.undo()
    assert (model.templates_dir / filename).read_bytes() == original
    assert model.dirty is True
    assert model.find_recovery_draft() is not None
    # A later save succeeds and clears the draft.
    model.save()
    assert model.find_recovery_draft() is None


def test_duplicate_layout_keeps_original_and_current_unsaved_edits(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Original')
    layer_id = _photo_layer(model, x=12, y=34, width=200, height=100)
    original_filename = model.save()
    original_document_id = model.document.id
    original_bytes = (model.templates_dir / original_filename).read_bytes()
    model.set_name('Unsaved Rename')
    model.set_photo_crop(layer_id, 0.3, 0.6, 1.4)
    copy_filename = model.duplicate_layout(switch=True)
    assert copy_filename != original_filename
    copy_data = json.loads((model.templates_dir / copy_filename).read_text(encoding='utf-8'))
    assert copy_data['name'] == 'Unsaved Rename (copy)'
    assert copy_data['layers'][0]['crop'] == {'x': 0.3, 'y': 0.6, 'zoom': 1.4}
    assert copy_data['id'] != original_document_id
    assert (model.templates_dir / original_filename).read_bytes() == original_bytes
    assert model.filename == copy_filename
    assert model.dirty is False
    # Duplicating does not produce a legacy backup (no legacy file involved).
    backups = tmp_path / 'editor-recovery' / 'legacy-backups'
    assert not backups.exists() or list(backups.iterdir()) == []


def test_load_rejects_unknown_versions_and_invalid_documents(tmp_path):
    model = _model(tmp_path)
    templates = tmp_path / 'templates'
    templates.mkdir(parents=True, exist_ok=True)
    (templates / 'future.json').write_text(
        json.dumps({'schema_version': 99, 'name': 'Future', 'page': {},
                    'layers': []}), encoding='utf-8')
    with pytest.raises(LayoutEditorError):
        model.load('future.json')
    (templates / 'bad.json').write_text(
        json.dumps({'schema_version': 3, 'id': 'a' * 32, 'name': 'Bad',
                    'page': {'width': 50, 'height': 50, 'dpi': 300},
                    'layers': []}), encoding='utf-8')
    with pytest.raises(LayoutEditorError):
        model.load('bad.json')
    assert model.filename is None


# ---------------------------------------------------------------------------
# Recovery drafts at model level
# ---------------------------------------------------------------------------

def test_recovery_draft_roundtrip_for_unsaved_document(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model, x=10, y=10, width=100, height=100)
    model.set_layer_geometry(layer_id, x=44)
    assert model.request_recovery_draft() is True
    assert model.tick_recovery(now=time.time() + 10) is True
    entry = model.find_recovery_draft()
    assert entry is not None
    draft_document = entry['document']
    assert entry['document_id'] == model.document.id
    assert draft_document['layers'][0]['x'] == 44
    # Drafts never live inside the templates glob.
    assert list(model.templates_dir.glob('*.json')) == []
    # Simulate a crash: a fresh model has no matching draft (different document id).
    fresh = _model(tmp_path)
    assert fresh.find_recovery_draft() is None
    # Recover into the same document identity.
    recovered = model.recover_draft(entry)
    assert recovered is True
    assert model.document.id == entry['document_id']
    assert _layer(model, layer_id).x == 44
    assert model.dirty is True  # recovered content is not saved content
    # Draft is kept until an explicit save/discard.
    assert model.find_recovery_draft() is not None


def test_recovery_draft_isolation_between_documents(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model, x=10, y=10, width=100, height=100)
    model.set_layer_geometry(layer_id, x=66)
    model.request_recovery_draft()
    model.tick_recovery(now=time.time() + 10)
    document_id = model.document.id
    # A different document must never see or recover this draft.
    other = _model(tmp_path)
    other.new_layout(600, 1800, name='Other')
    assert other.find_recovery_draft() is None
    with pytest.raises(LayoutEditorError):
        other.recover_draft({'document_id': document_id,
                             'source_filename': None,
                             'document': model.layout})
    # Recovering a draft for another identity is rejected.
    assert other.document.id != document_id


def test_discard_recovery_draft(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model)
    model.set_layer_geometry(layer_id, x=77)
    model.request_recovery_draft()
    model.tick_recovery(now=time.time() + 10)
    assert model.find_recovery_draft() is not None
    assert model.discard_recovery_draft() is True
    assert model.find_recovery_draft() is None
    assert model.discard_recovery_draft() is False


def test_successful_save_removes_recovery_draft(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model)
    model.set_layer_geometry(layer_id, x=55)
    model.request_recovery_draft()
    model.tick_recovery(now=time.time() + 10)
    assert model.find_recovery_draft() is not None
    model.save()
    assert model.find_recovery_draft() is None
    assert model.draft_writer.pending is False


def test_clean_document_does_not_write_a_draft(tmp_path):
    model = _model(tmp_path)
    _photo_layer(model)
    model.save()
    assert model.request_recovery_draft() is False
    assert model.tick_recovery(now=time.time() + 10) is False
    assert model.recovery.list_drafts() == []


# ---------------------------------------------------------------------------
# Activation gate (Stage 1 regressions, v3 semantics)
# ---------------------------------------------------------------------------

def test_empty_draft_saves_but_cannot_be_enabled(tmp_path):
    from libs.events import EventStore

    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Empty Draft')
    filename = model.save()
    assert filename.endswith('.json')
    assert model.capture_ready() is False
    store = EventStore(tmp_path / 'events')
    event = store.create_event('Empty Draft Event')
    store.set_active_event_id(event['id'])
    with pytest.raises(LayoutEditorError) as error:
        model.enable_for_active_event(store)
    assert 'photo' in str(error.value).lower()
    assert store.get_event(event['id'])['settings']['templates'] == []


def test_enable_for_active_event_saves_pending_edits_first(tmp_path):
    from libs.events import EventStore

    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Activate Edits')
    layer_id = _photo_layer(model, x=20, y=20)
    filename = model.save()
    model.set_layer_geometry(layer_id, x=88)
    assert model.dirty is True
    store = EventStore(tmp_path / 'events')
    event = store.create_event('Activation Event')
    store.set_active_event_id(event['id'])
    result = model.enable_for_active_event(store)
    assert result['filename'] == filename
    on_disk = json.loads((model.templates_dir / filename).read_text(encoding='utf-8'))
    assert on_disk['layers'][0]['x'] == 88
    assert filename in store.get_event(event['id'])['settings']['templates']
    assert model.dirty is False


def test_enable_failure_preserves_event(tmp_path, monkeypatch):
    from libs.events import EventStore

    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Save Failure')
    _photo_layer(model)
    model.save()
    store = EventStore(tmp_path / 'events')
    event = store.create_event('Keep Me Clean')
    store.set_active_event_id(event['id'])
    before = store.get_event(event['id'])

    def failing_save(filename=None):
        raise OSError('disk full during activation')

    monkeypatch.setattr(model, 'save', failing_save)
    with pytest.raises(LayoutEditorError):
        model.enable_for_active_event(store)
    assert store.get_event(event['id']) == before


# ---------------------------------------------------------------------------
# Status / compatibility helpers
# ---------------------------------------------------------------------------

def test_status_summary_and_capture_helpers(tmp_path):
    model = _model(tmp_path)
    initial = model.status_summary()
    assert initial['can_undo'] is False and initial['layers'] == 0
    photo = _photo_layer(model)
    model.add_text_layer('Hi')
    model.select_only(photo)
    summary = model.status_summary()
    assert summary['filename'] is None
    assert summary['dirty'] is True  # added layers differ from the new-doc baseline
    assert summary['layers'] == 2
    assert summary['photos'] == 1
    assert summary['captures'] == 1
    assert summary['selection'] == [photo]
    assert summary['page'] == {'width': 600, 'height': 1800, 'dpi': 300}
    assert summary['can_undo'] is True
    assert model.get_slot_sources() == [0]
    assert [layer.source for layer in model.document.photo_layers()] == [0]
    model.set_layer_rotation(photo, 10)
    assert model.status_summary()['can_undo'] is True


def test_list_layouts_reads_v3_names(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800, name='V3 Layout')
    model.add_photo_layer(x=0, y=0, width=100, height=100)
    filename = model.save()
    entries = model.list_layouts()
    assert any(entry['filename'] == filename and entry['name'] == 'V3 Layout'
               for entry in entries)


def test_layout_property_is_a_snapshot_not_live_state(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model)
    snapshot = model.layout
    snapshot['layers'][0]['x'] = 999
    assert _layer(model, layer_id).x != 999
    assert model.document is not None


# ---------------------------------------------------------------------------
# Bounded preview job manager
# ---------------------------------------------------------------------------

def _manager(records, tasks):
    manager = PreviewJobManager(worker=lambda snapshot, paths, foreground:
                                records.append((snapshot, paths, foreground))
                                or f'rendered:{snapshot}',
                                spawn=tasks.append)
    dispatched = []
    manager.set_dispatcher(lambda token, result: dispatched.append((token, result)))
    return manager, dispatched


def test_preview_job_manager_one_active_and_latest_pending():
    records = []
    tasks = []
    manager, dispatched = _manager(records, tasks)
    token_a = manager.request('a', [])
    assert manager.active and len(tasks) == 1
    token_b = manager.request('b', [])
    token_c = manager.request('c', [])
    # Only the latest pending snapshot is retained; no extra workers spawn.
    assert manager.pending is True and len(tasks) == 1
    tasks.pop(0)()  # finish A
    assert dispatched[-1] == (token_a, 'rendered:a')
    assert manager.pending is False and len(tasks) == 1  # C starts immediately
    tasks.pop(0)()  # finish C
    assert dispatched[-1] == (token_c, 'rendered:c')
    assert len(tasks) == 0 and not manager.active
    assert manager.is_current(token_c) is True
    assert manager.is_current(token_b) is False
    assert manager.is_current(token_a) is False


def test_preview_job_manager_delivers_errors_without_blocking():
    records = []
    tasks = []

    def failing_worker(snapshot, paths, foreground):
        raise LayoutEditorError('render exploded')

    manager = PreviewJobManager(worker=failing_worker, spawn=tasks.append)
    dispatched = []
    manager.set_dispatcher(lambda token, result: dispatched.append((token, result)))
    token = manager.request('x', [])
    tasks.pop(0)()
    assert isinstance(dispatched[0][1], LayoutEditorError)
    assert manager.active is False
    # The manager still accepts new work after a failed render.
    token2 = manager.request('y', [])
    assert len(tasks) == 1
    assert token2 > token


def test_preview_job_manager_close_stops_new_work():
    tasks = []
    manager, _dispatched = _manager([], tasks)
    manager.request('a', [])
    manager.close()
    assert manager.request('b', []) is None
    assert manager.pending is False
    # A worker finishing after close does not dispatch or spawn more work.
    tasks.pop(0)()
    assert len(tasks) == 0


def test_copy_paste_layers_gets_fresh_ids_and_one_history_entry(tmp_path):
    model = _model(tmp_path)
    layer_id = _photo_layer(model, x=30, y=40, width=200, height=300)
    text_id = model.add_text_layer('Copy me', x=10, y=10, width=100, height=50)
    model.set_selection([layer_id, text_id])
    undo_depth = len(model._undo)
    clipboard = model.copy_selected()
    assert [layer.id for layer in clipboard] == [layer_id, text_id]
    pasted = model.paste_layers(clipboard)
    assert len(pasted) == 2
    assert len(model._undo) == undo_depth + 1
    assert all(new_id not in (layer_id, text_id) for new_id in pasted)
    assert model.selected_ids == pasted
    assert len(model.layers) == 4
    # Pasted copies keep type fields but are offset and independent.
    pasted_photo = model.get_layer(pasted[0])
    assert pasted_photo.type == 'photo'
    assert pasted_photo.x == 40
    model.set_layer_geometry(pasted[0], x=200)
    assert _layer(model, layer_id).x == 30


def test_set_layers_geometry_batch_is_one_revision_and_one_undo(tmp_path):
    model = _model(tmp_path)
    first = _photo_layer(model, x=0, y=0, width=100, height=100)
    second = _photo_layer(model, x=200, y=0, width=100, height=100)
    revision = model.revision
    undo_depth = len(model._undo)
    changed = model.set_layers_geometry({
        first: {'x': 50, 'y': 60},
        second: {'x': 250, 'y': 60},
    })
    assert changed is True
    assert model.revision == revision + 1
    assert len(model._undo) == undo_depth + 1
    assert (model.get_layer(first).x, model.get_layer(first).y) == (50, 60)
    assert (model.get_layer(second).x, model.get_layer(second).y) == (250, 60)
    assert model.undo() is True
    assert model.get_layer(first).x == 0 and model.get_layer(second).x == 200
    # Locked layers reject batch updates before any mutation.
    model.set_layer_locked(second, True)
    with pytest.raises(LayoutEditorError):
        model.set_layers_geometry({first: {'x': 11}, second: {'x': 12}})
    assert model.get_layer(first).x == 0
