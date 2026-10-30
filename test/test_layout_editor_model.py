"""Tests for the in-app layout editor model (no Kivy widgets, no camera)."""
import copy
import hashlib
import json
import os

import cv2
import numpy as np
import pytest

from libs.events import EventStore
from libs.layout_editor_model import LayoutEditorError, LayoutEditorModel, PAGE_PRESETS
from libs.layout_schema import validate_layout


def _samples(tmp_path, count=4, size=(320, 480)):
    paths = []
    for index in range(count):
        image = np.zeros((size[1], size[0], 3), dtype=np.uint8)
        image[:, :, index % 3] = 60 + index * 40
        cv2.putText(image, f'SAMPLE {index}', (20, size[1] // 2), cv2.FONT_HERSHEY_SIMPLEX,
                    1.0, (255, 255, 255), 2)
        path = tmp_path / f'sample{index}.png'
        cv2.imwrite(str(path), image)
        paths.append(str(path))
    return paths


def _model(tmp_path, **kwargs):
    samples = _samples(tmp_path)
    return LayoutEditorModel(templates_dir=tmp_path / 'templates', sample_images=samples, **kwargs)


def test_new_layout_presets_and_custom_dimensions(tmp_path):
    model = _model(tmp_path)
    layout = model.new_layout(*PAGE_PRESETS['strip'], name='Strip Test')
    assert layout['page'] == {'width': 600, 'height': 1800}
    assert layout['schema_version'] == 2
    model.new_layout(321, 257, name='Odd')
    assert model.layout['page'] == {'width': 321, 'height': 257}
    model.apply_page_preset('fullpage')
    assert model.layout['page'] == {'width': 1800, 'height': 1200}


def test_add_slots_assigns_dense_new_captures_and_repeated_sources_keep_three(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    for _ in range(3):
        model.add_slot()
    assert model.get_slot_sources() == [0, 1, 2]
    assert model.get_capture_count() == 3
    # Reuse the three captures in six slots without adding captures.
    model.duplicate_slot(0)
    model.duplicate_slot(2)
    model.duplicate_slot(4)
    assert model.get_capture_count() == 3
    assert sorted(model.get_slot_sources()) == [0, 0, 1, 1, 2, 2]
    errors = validate_layout({**model.layout, 'schema_version': 2})
    assert errors == []


def test_delete_sole_source_compacts_references(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    for _ in range(3):
        model.add_slot()
    model.delete_slot(0)  # removes the only slot with source 0 => references [1,2]
    assert model.get_slot_sources() == [0, 1]
    assert model.get_capture_count() == 2
    assert validate_layout(model.layout) == []


def test_add_slot_after_reuse_uses_next_capture_not_slot_count(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    for _ in range(3):
        model.add_slot()
    model.duplicate_slot(0); model.duplicate_slot(2); model.duplicate_slot(4)
    assert len(model.layout['photos']) == 6 and model.get_capture_count() == 3
    model.add_slot()
    assert model.get_slot_sources()[-1] == 3
    assert validate_layout(model.layout) == []


def test_duplicate_slot_reuses_source_and_moves_within_page(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    index = model.add_slot()
    model.set_slot_source(index, 0)
    duplicate = model.duplicate_slot(index)
    assert model.layout['photos'][duplicate]['source'] == 0
    assert model.get_capture_count() == 1
    assert model.layout['photos'][duplicate]['x'] <= 600 - model.layout['photos'][duplicate]['width']


def test_geometry_and_crop_are_clamped(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    index = model.add_slot(x=-50, y=9999, width=10000, height=0)
    slot = model.layout['photos'][index]
    assert slot['x'] >= 0 and slot['y'] >= 0 and slot['width'] >= 1 and slot['height'] >= 1
    assert slot['x'] + slot['width'] <= 600
    assert slot['y'] + slot['height'] <= 1800
    model.set_slot_crop(index, crop_x=-1, crop_y=2, zoom=0.1)
    crop = model.layout['photos'][index]['crop']
    assert crop['x'] == 0.0 and crop['y'] == 1.0 and crop['zoom'] == 1.0


def test_undo_redo_for_drag_geometry_and_new_edit_clears_redo(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    index = model.add_slot()
    before = model.layout['photos'][index]['x']
    model.move_slot(index, before + 100, 40)
    assert model.layout['photos'][index]['x'] == before + 100
    assert model.undo() is True
    assert model.layout['photos'][index]['x'] == before
    assert model.redo() is True
    assert model.layout['photos'][index]['x'] == before + 100
    model.undo()
    model.resize_slot(index, 200, 100)
    assert model.can_redo() is False


def test_history_is_bounded(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800)
    index = model.add_slot()
    for step in range(80):
        model.move_slot(index, step, step)
    assert len(model._undo) <= 60


def test_artwork_is_embedded_and_survives_source_file_removal(tmp_path):
    from PIL import Image

    model = _model(tmp_path)
    model.new_layout(600, 1800)
    art = tmp_path / 'frame.png'
    image = Image.new('RGBA', (200, 200), (0, 0, 0, 0))
    image.paste((230, 180, 60, 255), (0, 0, 200, 20))  # opaque frame strip
    image.save(art)
    info = model.import_artwork(art, 'foreground')
    assert info['mode'] == 'RGBA' and info['format'] == 'PNG'
    assert model.artwork_info('foreground')['embedded'] is True
    os.remove(art)
    filename = model.save()
    data = json.loads((tmp_path / 'templates' / filename).read_text())
    assert data['foreground'].startswith('data:image/png;base64,')
    reopened = _model(tmp_path)
    reopened.load(filename)
    canvas = reopened.render_with_images([])
    assert canvas.shape[0] == 1800 and canvas.shape[1] == 600
    assert canvas[5, 5].tolist() != [255, 255, 255]  # foreground composited over white


def test_background_jpeg_and_oversized_artwork_limit(tmp_path):
    from PIL import Image

    model = _model(tmp_path, max_artwork_length=2000)
    model.new_layout(600, 1800)
    jpeg = tmp_path / 'bg.jpg'
    Image.new('RGB', (100, 100), (20, 90, 160)).save(jpeg)
    model.import_artwork(jpeg, 'background')
    assert model.artwork_info('background')['embedded'] is True

    big = tmp_path / 'big.png'
    Image.new('RGB', (120, 120), (0, 190, 0)).save(big, compress_level=0)
    with pytest.raises(LayoutEditorError):
        model.import_artwork(big, 'foreground')


def test_preview_matches_final_render_and_hidden_foreground(tmp_path):
    from PIL import Image

    model = _model(tmp_path)
    model.new_layout(600, 1800)
    for _ in range(3):
        model.add_slot()
    art = tmp_path / 'fg.png'
    Image.new('RGBA', (600, 1800), (30, 90, 160, 160)).save(art)
    model.import_artwork(art, 'foreground')

    preview = model.render_preview().copy()
    final = model.render_with_images(model.sample_image_paths())
    assert preview.shape == (1800, 600, 3)
    assert np.array_equal(preview, final)

    model.set_foreground_visible(False)
    hidden = model.render_preview().copy()
    assert not np.array_equal(hidden, final)
    model.set_foreground_visible(True)
    assert np.array_equal(model.render_preview(), final)


def test_preview_guard_for_absurd_custom_page(tmp_path):
    model = _model(tmp_path)
    model.new_layout(4000, 4000, name='Huge')
    with pytest.raises(LayoutEditorError):
        model.render_preview()


def test_save_reopen_roundtrip_and_v2_file(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Round Trip')
    index = model.add_slot()
    model.set_slot_crop(index, 0.25, 0.75, 1.5)
    model.set_slot_source(index, 0)
    filename = model.save()
    assert filename.endswith('.json')
    raw = json.loads((tmp_path / 'templates' / filename).read_text())
    assert raw['schema_version'] == 2 and raw['name'] == 'Round Trip'
    assert raw['photos'][0]['crop'] == {'x': 0.25, 'y': 0.75, 'zoom': 1.5}

    reopened = _model(tmp_path)
    reopened.load(filename)
    assert reopened.layout['photos'] == model.layout['photos']
    assert reopened.layout['page'] == model.layout['page']


def test_legacy_template_loads_as_editable_v2_without_rewriting(tmp_path):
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
    assert model.layout['schema_version'] == 2
    assert [slot['source'] for slot in model.layout['photos']] == [0, 1]
    assert path.read_bytes() == original_bytes  # not rewritten until save
    filename = model.save()
    saved = json.loads((tmp_path / 'templates' / filename).read_text())
    assert saved['schema_version'] == 2


def test_duplicate_layout_keeps_current_edits_and_original(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Original')
    index = model.add_slot()
    model.set_slot_geometry(index, x=12, y=34, width=200, height=100)
    original_filename = model.save()
    original_bytes = (tmp_path / 'templates' / original_filename).read_bytes()

    model.set_name('Unsaved Rename')
    model.set_slot_crop(index, 0.3, 0.6, 1.4)
    copy_filename = model.duplicate_layout()
    assert copy_filename != original_filename
    copy_data = json.loads((tmp_path / 'templates' / copy_filename).read_text())
    assert copy_data['name'] == 'Unsaved Rename (copy)'
    assert copy_data['photos'][0]['crop'] == {'x': 0.3, 'y': 0.6, 'zoom': 1.4}
    assert (tmp_path / 'templates' / original_filename).read_bytes() == original_bytes
    assert model.filename == copy_filename


def test_enable_for_active_event_adds_layout(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Event Layout')
    model.add_slot()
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
    bad = {'schema_version': 2, 'name': 'Bad', 'page': {'width': 50, 'height': 50}, 'photos': []}
    path = tmp_path / 'templates' / 'bad.json'
    path.write_text(json.dumps(bad))
    with pytest.raises(LayoutEditorError):
        model.load('bad.json')


# --- Audit 27ba673 regressions -------------------------------------------------

def test_page_size_change_marks_dirty_advances_revision_and_undoes(tmp_path):
    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Page Dirty')
    model.save()
    revision_before = model.revision
    assert model.dirty is False

    model.set_page_size(1200, 1800)

    assert model.layout['page'] == {'width': 1200, 'height': 1800}
    assert model.dirty is True
    assert model.revision > revision_before
    assert model.can_undo() is True
    assert model.undo() is True
    assert model.layout['page'] == {'width': 600, 'height': 1800}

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
    model.add_slot()
    model.save()
    assert model.dirty is False
    model.apply_page_preset('fullpage')
    assert model.dirty is True
    assert model.layout['page'] == {'width': 1800, 'height': 1200}
    assert model.undo() is True
    assert model.layout['page'] == {'width': 600, 'height': 1800}


def test_enable_for_event_saves_pending_edits_first(tmp_path):
    from libs.events import EventStore

    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Activate Edits')
    index = model.add_slot(x=20, y=20)
    filename = model.save()
    model.set_slot_geometry(index, x=88, y=20, width=100, height=100)
    assert model.dirty is True

    store = EventStore(tmp_path / 'events')
    event = store.create_event('Activation Event')
    store.set_active_event_id(event['id'])
    result = model.enable_for_active_event(store)

    assert result['filename'] == filename
    on_disk = json.loads((tmp_path / 'templates' / filename).read_text())
    assert on_disk['photos'][0]['x'] == 88
    assert filename in store.get_event(event['id'])['settings']['templates']
    assert model.dirty is False


def test_enable_failure_preserves_event_and_reports_error(tmp_path, monkeypatch):
    from libs.events import EventStore

    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Save Failure')
    model.add_slot()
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
    assert 'photo slot' in str(error.value).lower()
    assert store.get_event(event['id'])['settings']['templates'] == []


def test_deleting_every_slot_blocks_activation(tmp_path):
    from libs.events import EventStore

    model = _model(tmp_path)
    model.new_layout(600, 1800, name='Delete All')
    model.add_slot()
    model.save()
    model.delete_slot(0)
    store = EventStore(tmp_path / 'events')
    event = store.create_event('Event')
    store.set_active_event_id(event['id'])
    with pytest.raises(LayoutEditorError):
        model.enable_for_active_event(store)
