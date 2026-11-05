"""Tests for the in-app layered (v3) layout editor model (no Kivy, no camera).

These cover the document/renderer integration and the Stage-1 audit regressions
on top of the v3 command API. New layer/selection/history/recovery behaviour is
tested in test_editor_commands.py; pure math in test_editor_geometry.py; draft
storage in test_editor_recovery.py.
"""

import json
import os

import numpy as np
import pytest
from PIL import Image

from libs import layout_document
from libs.events import EventStore
from libs.layout_editor_model import LayoutEditorError, LayoutEditorModel, PAGE_PRESETS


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


def _photo(model, x=20, y=20, width=260, height=540):
    return model.add_photo_layer(x=x, y=y, width=width, height=height)


def _layer(model, layer_id):
    layer = model.get_layer(layer_id)
    assert layer is not None
    return layer


# ---------------------------------------------------------------------------
# New document / page presets
# ---------------------------------------------------------------------------

def test_new_layout_presets_and_custom_dimensions(tmp_path):
    model = _model(tmp_path)
    layout = model.new_layout(*PAGE_PRESETS['strip'], name='Strip Test')
    assert layout is model.document
    assert (model.document.page.width, model.document.page.height) == (600, 1800)
    assert model.layout['schema_version'] == 3
    assert model.document.converted_from_legacy is False
    model.new_layout(321, 257, name='Odd')
    assert (model.document.page.width, model.document.page.height) == (321, 257)
    model.apply_page_preset('fullpage')
    assert (model.document.page.width, model.document.page.height) == (1800, 1200)
    # Editing an unsaved new document makes it differ from its new-doc baseline.
    assert model.dirty is True


# ---------------------------------------------------------------------------
# Photo layers / capture-source coherence (Stage 1 data semantics, v3)
# ---------------------------------------------------------------------------

def test_photo_layers_assign_dense_captures_and_repeated_sources_keep_three(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    for _ in range(3):
        _photo(model)
    assert model.get_slot_sources() == [0, 1, 2]
    assert model.get_capture_count() == 3
    # Reuse the three captures in six layers without adding captures.
    original_ids = [layer.id for layer in model.layers]
    for layer_id in original_ids:
        model.select_only(layer_id)
        model.duplicate_selected()
    assert len(model.layers) == 6
    assert model.get_capture_count() == 3
    assert sorted(model.get_slot_sources()) == [0, 0, 1, 1, 2, 2]
    assert layout_document.validate_document(model.document) == []


def test_delete_sole_source_compacts_references(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    for _ in range(3):
        _photo(model)
    model.delete_layer(model.layers[0].id)  # removes the only layer with source 0
    assert model.get_slot_sources() == [0, 1]
    assert model.get_capture_count() == 2
    assert layout_document.validate_document(model.document) == []


def test_add_layer_after_reuse_uses_next_capture_not_layer_count(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    for _ in range(3):
        _photo(model)
    for index in (0, 1, 2):
        model.select_only(model.layers[index].id)
        model.duplicate_selected()
    assert len(model.layers) == 6 and model.get_capture_count() == 3
    _photo(model)
    assert model.layers[-1].source == 3
    assert layout_document.validate_document(model.document) == []


def test_duplicate_photo_layer_reuses_source_and_moves_within_page(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    layer_id = _photo(model)
    duplicate_id = model.duplicate_layer(layer_id)
    duplicate = _layer(model, duplicate_id)
    assert duplicate.source == 0
    assert model.get_capture_count() == 1
    assert duplicate.x <= 600 - duplicate.width


def test_geometry_and_crop_are_clamped(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    layer_id = model.add_photo_layer(x=-50, y=9999, width=10000, height=0)
    layer = _layer(model, layer_id)
    assert layer.x >= 0 and layer.y >= 0 and layer.width >= 1 and layer.height >= 1
    assert layer.x + layer.width <= 600
    assert layer.y + layer.height <= 1800
    model.set_photo_crop(layer_id, crop_x=-1, crop_y=2, zoom=0.1)
    crop = _layer(model, layer_id).crop
    assert crop['x'] == 0.0 and crop['y'] == 1.0 and crop['zoom'] == 1.0


def test_undo_redo_for_drag_geometry_and_new_edit_clears_redo(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    layer_id = _photo(model)
    before = _layer(model, layer_id).x
    model.move_layer(layer_id, before + 100, 40)
    assert _layer(model, layer_id).x == before + 100
    assert model.undo() is True
    assert _layer(model, layer_id).x == before
    assert model.redo() is True
    assert _layer(model, layer_id).x == before + 100
    model.undo()
    model.set_layer_geometry(layer_id, width=200, height=100)
    assert model.can_redo() is False


def test_history_is_bounded(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    layer_id = _photo(model)
    for step in range(80):
        model.move_layer(layer_id, step, step)
    assert len(model._undo) <= 60


# ---------------------------------------------------------------------------
# Artwork / assets (v3 embedded image layers)
# ---------------------------------------------------------------------------

def test_artwork_is_embedded_and_survives_source_file_removal(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    art = tmp_path / 'frame.png'
    image = Image.new('RGBA', (200, 200), (0, 0, 0, 0))
    image.paste((230, 180, 60, 255), (0, 0, 200, 20))  # opaque frame strip
    image.save(art)
    asset_id = model.import_asset(art)
    layer_id = model.add_image_layer(asset_id, x=0, y=0, width=600, height=1800,
                                     fit='stretch')
    assert model.document.assets[asset_id]['data'].startswith('data:image/png;base64,')
    os.remove(art)
    filename = model.save()
    data = json.loads((tmp_path / 'templates' / filename).read_text(encoding='utf-8'))
    assert data['assets'][asset_id]['data'].startswith('data:image/png;base64,')
    reopened = _model(tmp_path)
    reopened.load(filename)
    assert layout_document.resolve_asset(reopened.document, asset_id)
    canvas = reopened.render_with_images([])
    assert canvas.shape[0] == 1800 and canvas.shape[1] == 600
    assert canvas[5, 5].tolist() != [255, 255, 255]  # frame strip composited over white
    assert _layer(reopened, layer_id).asset == asset_id


def test_background_jpeg_and_oversized_artwork_limit(tmp_path):
    model = _model(tmp_path, max_artwork_length=2000)
    model.new_layout(600, 1800)
    jpeg = tmp_path / 'bg.jpg'
    Image.new('RGB', (100, 100), (20, 90, 160)).save(jpeg)
    asset_id = model.import_asset(jpeg)
    assert model.document.assets[asset_id]['data'].startswith('data:image/jpeg;base64,')

    big = tmp_path / 'big.png'
    Image.new('RGB', (120, 120), (0, 190, 0)).save(big, compress_level=0)
    with pytest.raises(LayoutEditorError):
        model.import_asset(big)


# ---------------------------------------------------------------------------
# Rendering / preview
# ---------------------------------------------------------------------------

def _decorated_model(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    for _ in range(3):
        _photo(model)
    art = tmp_path / 'fg.png'
    Image.new('RGBA', (600, 1800), (30, 90, 160, 160)).save(art)
    asset_id = model.import_asset(art)
    model.add_image_layer(asset_id, x=0, y=0, width=600, height=1800, fit='stretch')
    model.add_text_layer('Halo dunia', x=40, y=40, width=520, height=90)
    return model


def test_preview_matches_final_render_and_uses_sample_photos(tmp_path):
    model = _decorated_model(tmp_path)
    preview = model.render_preview().copy()
    final = model.render_with_images(model.sample_image_paths())
    page = model.document.page
    assert preview.shape == (page.height, page.width, 3)
    assert np.array_equal(preview, final)
    # Second preview call is cached (no re-render needed for identical content).
    assert model.render_preview() is model._preview_cache


def test_hidden_layers_are_skipped_by_renderer_but_still_need_captures(tmp_path):
    model = _decorated_model(tmp_path)
    visible_render = model.render_preview(force=True).copy()
    # Hide the top photo layer (the three default photo layers overlap).
    hidden_id = [layer for layer in model.layers if layer.type == 'photo'][-1].id
    model.set_layer_visible(hidden_id, False)
    hidden_render = model.render_preview(force=True)
    assert not np.array_equal(visible_render, hidden_render)
    # Hidden photo layers keep their capture numbering/requirement.
    photo_ids = [layer.id for layer in model.layers if layer.type == 'photo']
    model.set_layer_visible(photo_ids[0], False)
    assert model.get_capture_count() == 3
    model.set_layer_visible(photo_ids[0], True)


def test_foreground_peek_affects_preview_only(tmp_path):
    model = _decorated_model(tmp_path)
    final = model.render_with_images(model.sample_image_paths()).copy()
    top_layer = [layer for layer in model.layers if layer.visible][-1]
    assert model.set_foreground_visible(False) is True
    peeked = model.render_preview(force=True).copy()
    assert not np.array_equal(peeked, final)
    # Saved visibility is untouched: final output still includes the top layer.
    assert _layer(model, top_layer.id).visible is True
    assert np.array_equal(model.render_with_images(model.sample_image_paths()), final)
    model.set_foreground_visible(True)
    assert np.array_equal(model.render_preview(force=True), final)


def test_preview_guard_for_absurd_custom_page(tmp_path):
    model = _model(tmp_path)
    model.new_layout(4000, 4000, name='Huge')
    with pytest.raises(LayoutEditorError):
        model.render_preview()
    # Saving is still possible for a validated page (it is just not previewable).
    model.set_name('Huge Saved')
    assert model.save().endswith('.json')


# ---------------------------------------------------------------------------
# Save / reopen / legacy conversion
# ---------------------------------------------------------------------------

def test_save_reopen_roundtrip_and_v3_file(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Round Trip')
    layer_id = _photo(model)
    model.set_photo_crop(layer_id, 0.25, 0.75, 1.5)
    model.set_photo_source(layer_id, 0)
    filename = model.save()
    assert filename.endswith('.json')
    raw = json.loads((tmp_path / 'templates' / filename).read_text(encoding='utf-8'))
    assert raw['schema_version'] == 3 and raw['name'] == 'Round Trip'
    assert raw['layers'][0]['crop'] == {'x': 0.25, 'y': 0.75, 'zoom': 1.5}

    reopened = _model(tmp_path)
    reopened.load(filename)
    assert reopened.layout == model.layout
    assert (reopened.document.page.width, reopened.document.page.height) == (600, 1800)
    assert reopened.document.id == model.document.id
    assert reopened.dirty is False


def test_legacy_template_loads_as_editable_v3_without_rewriting(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    legacy = {
        'name': 'Legacy', 'page': {'width': 600, 'height': 900},
        'photos': [{'x': 10, 'y': 10, 'width': 100, 'height': 100},
                   {'x': 200, 'y': 10, 'width': 100, 'height': 100}],
    }
    path = tmp_path / 'templates' / 'legacy.json'
    path.write_text(json.dumps(legacy))
    original_bytes = path.read_bytes()
    model.load('legacy.json')
    assert model.document.source_version == 1
    assert model.document.converted_from_legacy is True
    assert [layer.type for layer in model.layers] == ['photo', 'photo']
    assert [layer.source for layer in model.layers] == [0, 1]
    assert path.read_bytes() == original_bytes  # not rewritten until save
    filename = model.save()
    assert filename == 'legacy.json'
    saved = json.loads(path.read_text(encoding='utf-8'))
    assert saved['schema_version'] == 3
    # The original legacy bytes were backed up before the v3 rewrite.
    backups = list((tmp_path / 'editor-recovery' / 'legacy-backups').iterdir())
    assert len(backups) == 1 and backups[0].read_bytes() == original_bytes


def test_duplicate_layout_keeps_current_edits_and_original(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Original')
    layer_id = _photo(model)
    model.set_layer_geometry(layer_id, x=12, y=34, width=200, height=100)
    original_filename = model.save()
    original_bytes = (tmp_path / 'templates' / original_filename).read_bytes()

    model.set_name('Unsaved Rename')
    model.set_photo_crop(layer_id, 0.3, 0.6, 1.4)
    copy_filename = model.duplicate_layout()
    assert copy_filename != original_filename
    copy_data = json.loads((tmp_path / 'templates' / copy_filename).read_text(encoding='utf-8'))
    assert copy_data['name'] == 'Unsaved Rename (copy)'
    assert copy_data['layers'][0]['crop'] == {'x': 0.3, 'y': 0.6, 'zoom': 1.4}
    assert (tmp_path / 'templates' / original_filename).read_bytes() == original_bytes
    assert model.filename == copy_filename
    assert model.dirty is False
    # The copy is a new document: ids must not collide with the original.
    original_id = json.loads(original_bytes)['id']
    assert copy_data['id'] != original_id


def test_enable_for_active_event_adds_layout(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Event Layout')
    _photo(model)
    filename = model.save()
    store = EventStore(tmp_path / 'events')
    event = store.create_event('Gala')
    store.set_active_event_id(event['id'])
    result = model.enable_for_active_event(store)
    assert result['event_id'] == event['id']
    saved = store.get_event(event['id'])
    assert filename in saved['settings']['templates']


def test_invalid_layouts_are_rejected_on_load(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    bad = {'schema_version': 3, 'id': 'a' * 32, 'name': 'Bad',
           'page': {'width': 50, 'height': 50, 'dpi': 300}, 'layers': []}
    path = tmp_path / 'templates' / 'bad.json'
    path.write_text(json.dumps(bad))
    with pytest.raises(LayoutEditorError):
        model.load('bad.json')
    path.write_text(json.dumps({'schema_version': 99, 'name': 'Future',
                                'page': {'width': 600, 'height': 900}, 'layers': []}))
    with pytest.raises(LayoutEditorError):
        model.load('bad.json')


# ---------------------------------------------------------------------------
# Audit 27ba673 regressions (Stage 1 fixes must stay fixed under v3)
# ---------------------------------------------------------------------------

def test_page_size_change_marks_dirty_advances_revision_and_undoes(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Page Dirty')
    model.save()
    revision_before = model.revision
    assert model.dirty is False

    model.set_page_size(1200, 1800)

    assert (model.document.page.width, model.document.page.height) == (1200, 1800)
    assert model.dirty is True
    assert model.revision > revision_before
    assert model.can_undo() is True
    assert model.undo() is True
    assert (model.document.page.width, model.document.page.height) == (600, 1800)

    # Same-size changes stay clean and do not add history.
    model.save()
    clean_revision = model.revision
    model.set_page_size(600, 1800)
    model.apply_page_preset('strip')
    assert model.dirty is False
    assert model.revision == clean_revision


def test_page_preset_on_saved_document_marks_dirty(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    _photo(model)
    model.save()
    assert model.dirty is False
    model.apply_page_preset('fullpage')
    assert model.dirty is True
    assert (model.document.page.width, model.document.page.height) == (1800, 1200)
    assert model.undo() is True
    assert (model.document.page.width, model.document.page.height) == (600, 1800)


def test_enable_for_event_saves_pending_edits_first(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Activate Edits')
    layer_id = _photo(model, x=20, y=20)
    filename = model.save()
    model.set_layer_geometry(layer_id, x=88, y=20, width=100, height=100)
    assert model.dirty is True

    store = EventStore(tmp_path / 'events')
    event = store.create_event('Activation Event')
    store.set_active_event_id(event['id'])
    result = model.enable_for_active_event(store)

    assert result['filename'] == filename
    on_disk = json.loads((tmp_path / 'templates' / filename).read_text(encoding='utf-8'))
    assert on_disk['layers'][0]['x'] == 88
    assert filename in store.get_event(event['id'])['settings']['templates']
    assert model.dirty is False


def test_enable_failure_preserves_event_and_reports_error(tmp_path, monkeypatch):
    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Save Failure')
    _photo(model)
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

    after = store.get_event(event['id'])
    assert after == before
    assert model.filename is not None


def test_empty_draft_can_be_saved_but_cannot_be_enabled(tmp_path):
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
    assert 'visible photo layer' in str(error.value).lower()
    assert store.get_event(event['id'])['settings']['templates'] == []


def test_deleting_every_layer_blocks_activation(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Delete All')
    layer_id = _photo(model)
    model.save()
    model.delete_layer(layer_id)
    store = EventStore(tmp_path / 'events')
    event = store.create_event('Event')
    store.set_active_event_id(event['id'])
    with pytest.raises(LayoutEditorError):
        model.enable_for_active_event(store)
    assert model.capture_ready() is False
