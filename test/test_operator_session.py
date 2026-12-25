"""Operator session domain tests: source selection, frozen layout, rendering.

Audit/plan Tasks 1 and 3 (session invariants + retryable durable finish support).
All storage is pytest tmp_path; no camera, network, live library or real data.
"""

import copy
import hashlib
import json
import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from libs import layout_document, operator_session
from libs.events import EventStore
from libs.sessions import SessionStore


# ---------------------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------------------

def make_operator_session(tmp_path, format_name='six.json'):
    events_root = tmp_path / 'events'
    event_store = EventStore(events_root)
    event = event_store.create_event(
        'Operator Event',
        settings={'templates': [format_name], 'countdown': 0},
        branding={'title': 'Operator Event'},
    )
    sessions = SessionStore(events_root)
    session = sessions.start(event, format_name, {'backend': 'gphoto2', 'model': 'Sony ZV-E10'})
    return sessions, event, session


def v3_layout(sources, *, assets=None, page=(600, 1800), name='Six sources'):
    layers = []
    for index, source in enumerate(sources):
        layers.append({
            'id': f'photo-{index}',
            'type': 'photo',
            'name': f'Photo {index + 1}',
            'x': 0, 'y': index * 10, 'width': 100, 'height': 100,
            'rotation': 0, 'opacity': 1, 'visible': True, 'locked': False,
            'source': source,
            'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0},
        })
    return {
        'schema_version': 3,
        'id': 'layout-six',
        'name': name,
        'description': '',
        'page': {'width': page[0], 'height': page[1], 'dpi': 300},
        'print_options': {'print_params': {}, 'duplicate_horizontal': False,
                          'duplicate_vertical': False},
        'assets': assets or {},
        'layers': layers,
    }


def write_template(directory, filename, payload, artwork=None):
    directory.mkdir(parents=True, exist_ok=True)
    if artwork:
        for relative, color in artwork.items():
            target = directory / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            image = np.zeros((240, 360, 3), dtype=np.uint8)
            image[:] = color
            cv2.imwrite(str(target), image)
    path = directory / filename
    path.write_text(json.dumps(payload), encoding='utf-8')
    return path


def capture(session, serial, source, take=None, payload=None):
    """Simulate one durable physical capture; returns (original, working)."""
    original = session.next_original_path(serial)
    working = session.next_working_path(serial)
    original.parent.mkdir(parents=True, exist_ok=True)
    working.parent.mkdir(parents=True, exist_ok=True)
    data = payload or f'original-{serial}'.encode()
    original.write_bytes(data)
    working.write_bytes(b'working-' + data)
    session.add_capture(original, working, source=source, take=serial + 1 if take is None else take)
    return original, working


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def legacy_layout_with_artwork(prefix='art/frame.png'):
    return {
        'schema_version': 2,
        'name': 'Framed',
        'page': {'width': 600, 'height': 1800},
        'background': prefix,
        'photos': [
            {'x': 30, 'y': 30, 'width': 540, 'height': 520},
            {'x': 30, 'y': 583, 'width': 540, 'height': 520},
            {'x': 30, 'y': 1135, 'width': 540, 'height': 520},
        ],
        'print_params': {'PageSize': 'w288h432-div2'},
    }


# ---------------------------------------------------------------------------
# source selection / capture metadata (Task 1)
# ---------------------------------------------------------------------------

def test_six_placements_three_sources_need_three_captures(tmp_path):
    document = layout_document.load_document(v3_layout([0, 0, 1, 1, 2, 2]))
    assert layout_document.capture_count(document) == 3
    assert layout_document.capture_sources(document) == [0, 0, 1, 1, 2, 2]
    assert len(document.photo_layers()) == 6


def test_selection_maps_sources_and_is_persisted(tmp_path):
    sessions, event, session = make_operator_session(tmp_path)
    originals = []
    for serial in range(3):
        original, _ = capture(session, serial, source=serial)
        originals.append(original)
        session.set_source_selection(serial, serial)

    assert session.source_selection == [0, 1, 2]
    assert session.selected_capture(1)['working'] == 'working/01.jpg'
    paths = session.selection_paths()
    assert len(paths) == 3
    assert all(os.path.isabs(path) for path in paths)

    reloaded = SessionStore(sessions.root).find(session.id)
    assert reloaded.source_selection == [0, 1, 2]
    assert [entry['source'] for entry in reloaded.data['captures']] == [0, 1, 2]
    assert [entry['take'] for entry in reloaded.data['captures']] == [1, 2, 3]
    assert all(Path(path).is_file() for path in originals)


def test_retake_updates_only_its_source_and_preserves_every_original(tmp_path):
    sessions, event, session = make_operator_session(tmp_path)
    originals = []
    for serial in range(3):
        original, _ = capture(session, serial, source=serial)
        originals.append(original)
        session.set_source_selection(serial, serial)
    hashes_before = [sha256(path) for path in originals]

    # Retake logical source 1: a fourth physical capture is appended; only the
    # source-1 selection changes, and every old original stays byte-identical.
    retake_original, retake_working = capture(session, 3, source=1)
    session.set_source_selection(1, 3)

    assert session.source_selection == [0, 3, 2]
    assert [sha256(path) for path in originals] == hashes_before
    assert session.selected_capture(1)['original'] == 'originals/03.jpg'
    assert session.data['captures'][3]['take'] == 4
    reloaded = SessionStore(sessions.root).find(session.id)
    assert reloaded.source_selection == [0, 3, 2]
    working_paths = reloaded.selection_paths()
    assert len(working_paths) == 3


def test_failed_selection_update_keeps_previous_selection(tmp_path):
    sessions, event, session = make_operator_session(tmp_path)
    capture(session, 0, source=0)
    session.set_source_selection(0, 0)

    with pytest.raises(ValueError):
        session.set_source_selection(1, 99)  # out-of-range capture index
    assert session.source_selection == [0]

    with pytest.raises(ValueError):
        session.set_source_selection(-1, 0)
    assert session.source_selection == [0]

    with pytest.raises(ValueError):
        session.set_source_selection(2, 0)  # sources must be assigned in order
    assert session.source_selection == [0]


def test_add_capture_validates_optional_source_and_take(tmp_path):
    sessions, event, session = make_operator_session(tmp_path)

    with pytest.raises(ValueError):
        session.add_capture(session.directory / 'originals' / 'bad.jpg',
                            session.directory / 'working' / 'bad.jpg',
                            source=-1, take=1)
    with pytest.raises(ValueError):
        session.add_capture(session.directory / 'originals' / 'bad.jpg',
                            session.directory / 'working' / 'bad.jpg',
                            source=0, take=0)

    original, working = capture(session, 0, source=2, take=7)
    assert session.data['captures'][0]['source'] == 2
    assert session.data['captures'][0]['take'] == 7
    reloaded = SessionStore(sessions.root).find(session.id)
    assert reloaded.data['captures'][0]['take'] == 7


def test_legacy_manifest_without_operator_fields_is_unchanged(tmp_path):
    sessions, event, session = make_operator_session(tmp_path)
    capture(session, 0, source=0)
    manifest_path = session.directory / 'session.json'
    raw = json.loads(manifest_path.read_text(encoding='utf-8'))
    for entry in raw['captures']:
        entry.pop('source', None)
        entry.pop('take', None)
    raw.pop('source_selection', None)
    raw.pop('layout_file', None)
    manifest_path.write_text(json.dumps(raw), encoding='utf-8')

    legacy = SessionStore(sessions.root).get(event['id'], session.id)
    assert legacy.source_selection == [0]  # identity over existing captures
    assert legacy.layout_path() is None
    assert 'source_selection' not in legacy.data
    assert 'layout_file' not in legacy.data

    legacy.save()
    after = json.loads(manifest_path.read_text(encoding='utf-8'))
    assert 'source_selection' not in after
    assert 'layout_file' not in after
    assert 'source' not in after['captures'][0]
    assert 'take' not in after['captures'][0]


# ---------------------------------------------------------------------------
# renderable frozen layout (Task 1)
# ---------------------------------------------------------------------------

def test_freeze_embeds_legacy_relative_artwork_and_renders(tmp_path):
    sessions, event, session = make_operator_session(tmp_path)
    templates = tmp_path / 'templates'
    template = write_template(templates, 'legacy.json', legacy_layout_with_artwork(),
                              artwork={'art/frame.png': (0, 190, 0)})
    before = template.read_bytes()

    document = operator_session.freeze_layout_for_session(session, template)

    assert document.converted_from_legacy is True
    layout_path = session.layout_path()
    assert layout_path is not None and layout_path.is_file()
    stored = json.loads(layout_path.read_text(encoding='utf-8'))
    assert stored['schema_version'] == 3
    assert stored['assets'], 'legacy artwork must be embedded'
    for asset in stored['assets'].values():
        assert asset.get('data', '').startswith('data:image/')
        assert 'kind' not in asset
    serialised = layout_path.read_text(encoding='utf-8')
    assert str(template) not in serialised
    assert str(templates) not in serialised
    assert 'art/frame.png' not in serialised
    assert template.read_bytes() == before  # live template never rewritten

    # External template/artwork deletion cannot affect the running session.
    template.unlink()
    (templates / 'art' / 'frame.png').unlink()

    for serial in range(3):
        _, working = capture(session, serial, source=serial)
        assert cv2.imwrite(str(working), np.full((80, 80, 3), serial * 40, np.uint8))
        session.set_source_selection(serial, serial)
    output = session.output_path('collage.jpg')
    rendered = operator_session.render_frozen_collage(session, output, for_print=False)

    assert Path(rendered).is_file()
    image = cv2.imread(str(rendered))
    assert image is not None
    assert image.shape == (1800, 600, 3)
    # The frozen green frame artwork is visible through the real renderer.
    assert image[5, 5][1] > 100


def test_freeze_missing_artwork_raises_clear_error_and_leaves_session_clean(tmp_path):
    sessions, event, session = make_operator_session(tmp_path)
    templates = tmp_path / 'templates'
    template = write_template(templates, 'legacy.json', legacy_layout_with_artwork())

    with pytest.raises(operator_session.FrozenLayoutError) as excinfo:
        operator_session.freeze_layout_for_session(session, template)
    assert 'artwork' in str(excinfo.value).lower()
    assert 'frame.png' in str(excinfo.value) or 'art/frame.png' in str(excinfo.value)
    assert session.layout_path() is None
    assert not (session.directory / operator_session.FROZEN_LAYOUT_FILENAME).exists()
    assert 'layout_file' not in session.data


def test_freeze_rejects_invalid_template_json(tmp_path):
    sessions, event, session = make_operator_session(tmp_path)
    templates = tmp_path / 'templates'
    templates.mkdir()
    bad = templates / 'bad.json'
    bad.write_text('{not json', encoding='utf-8')
    with pytest.raises(operator_session.FrozenLayoutError):
        operator_session.freeze_layout_for_session(session, bad)
    with pytest.raises(operator_session.FrozenLayoutError):
        operator_session.freeze_layout_for_session(session, templates / 'missing.json')


def test_inventory_accepts_legacy_original_without_working_key(tmp_path):
    store, event, session = make_operator_session(tmp_path)
    original, _ = capture(session, 0, 0)
    session.data['captures'][0].pop('working')
    session.save()
    assert operator_session.interrupted_sessions(store)[session.id]['status'] == 'incomplete'


def test_restart_inventory_preserves_orphans_and_recovers_selected_takes(tmp_path):
    store, event, session = make_operator_session(tmp_path)
    template = write_template(tmp_path, 'six.json', v3_layout([0, 1]))
    operator_session.freeze_layout_for_session(session, template)
    original, working = capture(session, 0, 0)
    assert cv2.imwrite(str(working), np.full((80, 80, 3), 77, np.uint8))
    original.write_bytes(working.read_bytes())
    session.set_source_selection(0, 0)
    orphan = session.next_original_path(1)
    orphan.write_bytes(original.read_bytes())
    temp = orphan.with_name('.infibooth-interrupted')
    temp.write_bytes(b'partial')
    restarted = SessionStore(store.root)
    record = operator_session.interrupted_sessions(restarted)[session.id]
    assert record['status'] == 'resumable'
    assert set(record['unregistered']) == {'originals/01.jpg', 'originals/.infibooth-interrupted'}
    assert record['serial'] == 2
    assert record['session'].source_selection == [0]
    assert orphan.read_bytes() == original.read_bytes()
    working.unlink()
    assert operator_session.interrupted_sessions(restarted)[session.id]['status'] == 'incomplete'


def test_atomic_registration_preserves_prior_take_on_manifest_failure(tmp_path, monkeypatch):
    from libs import sessions
    store, event, session = make_operator_session(tmp_path)
    original, working = capture(session, 0, 0)
    session.set_source_selection(0, 0)
    next_original = session.next_original_path(1)
    next_working = session.next_working_path(1)
    next_original.write_bytes(original.read_bytes())
    next_working.write_bytes(working.read_bytes())
    writes = []
    def fail(path, data):
        writes.append(data['source_selection'])
        raise OSError('disk full')
    monkeypatch.setattr(sessions, 'atomic_write_json', fail)
    with pytest.raises(OSError, match='disk full'):
        session.add_capture(next_original, next_working, source=0, take=2, select=True)
    assert writes == [[1]]
    assert session.source_selection == [0]
    assert store.get(event['id'], session.id).source_selection == [0]
    assert next_original.is_file()


def test_off_page_photo_cannot_be_published(tmp_path):
    _, _, session = make_operator_session(tmp_path)
    data = v3_layout([0])
    data['layers'][0]['x'] = 900
    operator_session.freeze_layout_for_session(session, write_template(tmp_path, 'six.json', data))
    _, working = capture(session, 0, 0)
    assert cv2.imwrite(str(working), np.full((80, 80, 3), 77, np.uint8))
    session.set_source_selection(0, 0)
    with pytest.raises(operator_session.FrozenLayoutError, match='outside'):
        operator_session.render_frozen_collage(session, session.output_path('collage.jpg'))


def test_corrupt_working_jpeg_blocks_publication_until_repaired(tmp_path):
    _, _, session = make_operator_session(tmp_path)
    template = write_template(tmp_path, 'six.json', v3_layout([0]))
    operator_session.freeze_layout_for_session(session, template)
    original, working = capture(session, 0, 0)
    assert cv2.imwrite(str(original), np.full((80, 80, 3), 42, np.uint8))
    digest = sha256(original)
    session.set_source_selection(0, 0)
    output = session.output_path('collage.jpg')
    with pytest.raises(operator_session.FrozenLayoutError, match='capture'):
        operator_session.render_frozen_collage(session, output)
    assert not output.exists()
    working.write_bytes(original.read_bytes())
    operator_session.render_frozen_collage(session, output)
    assert cv2.imread(str(output))[5, 5, 0] == 42
    assert sha256(original) == digest


def test_frozen_layout_isolated_from_later_template_edit(tmp_path):
    sessions, event, session = make_operator_session(tmp_path)
    templates = tmp_path / 'templates'
    template = write_template(templates, 'six.json', v3_layout([0, 0, 1, 1, 2, 2]))
    operator_session.freeze_layout_for_session(session, template)
    for serial in range(3):
        _, working = capture(session, serial, source=serial)
        assert cv2.imwrite(str(working), np.full((80, 80, 3), serial * 40, np.uint8))
        session.set_source_selection(serial, serial)

    first_output = session.output_path('first.jpg')
    operator_session.render_frozen_collage(session, first_output, for_print=False)
    first_hash = sha256(first_output)

    # Edit the live template after the session started: the frozen session must
    # render identically (same renderer, exact captured definition).
    template.write_text(json.dumps(v3_layout([0, 1, 2], name='Edited later',
                                             page=(300, 300))), encoding='utf-8')
    second_output = session.output_path('second.jpg')
    operator_session.render_frozen_collage(session, second_output, for_print=False)

    assert sha256(second_output) == first_hash
    assert cv2.imread(str(second_output)).shape == (1800, 600, 3)


def test_v3_embedded_document_is_kept_except_canonical_storage(tmp_path):
    sessions, event, session = make_operator_session(tmp_path)
    png = cv2.imencode('.png', np.full((20, 20, 4), 120, np.uint8))[1].tobytes()
    import base64

    asset_id = 'abc123abc123abc1'
    data_uri = 'data:image/png;base64,' + base64.b64encode(png).decode('ascii')
    layout = v3_layout(
        [0, 1, 2],
        assets={asset_id: {'filename': 'frame.png', 'data': data_uri}},
    )
    layout['layers'].append({
        'id': 'art-layer', 'type': 'image', 'name': 'Frame artwork',
        'x': 0, 'y': 0, 'width': 600, 'height': 1800,
        'visible': True, 'asset': asset_id, 'fit': 'stretch',
    })
    templates = tmp_path / 'templates'
    template = write_template(templates, 'v3.json', layout)

    document = operator_session.freeze_layout_for_session(session, template)
    stored = json.loads(session.layout_path().read_text(encoding='utf-8'))
    assert stored['id'] == 'layout-six'
    assert stored['name'] == 'Six sources'
    assert stored['assets'][asset_id]['data'] == data_uri
    assert layout_document.capture_count(document) == 3


def test_render_requires_frozen_layout_and_selection(tmp_path):
    sessions, event, session = make_operator_session(tmp_path)
    with pytest.raises(operator_session.FrozenLayoutError):
        operator_session.render_frozen_collage(session, tmp_path / 'x.jpg')

    templates = tmp_path / 'templates'
    template = write_template(templates, 'six.json', v3_layout([0, 0, 1, 1, 2, 2]))
    operator_session.freeze_layout_for_session(session, template)
    with pytest.raises(operator_session.FrozenLayoutError):
        operator_session.render_frozen_collage(session, session.output_path('x.jpg'))


def test_layout_file_paths_are_validated(tmp_path):
    sessions, event, session = make_operator_session(tmp_path)
    for bad in ('../layout.json', '/tmp/layout.json', '', '..', None):
        with pytest.raises(ValueError):
            session.set_layout_file(bad)
    assert session.layout_path() is None

    session.set_layout_file('layout.json')
    assert session.layout_path() == session.directory / 'layout.json'
    reloaded = SessionStore(sessions.root).find(session.id)
    assert reloaded.data['layout_file'] == 'layout.json'
    assert reloaded.layout_path() == session.directory / 'layout.json'


def test_freeze_two_sessions_same_second_do_not_collide(tmp_path):
    sessions, event, first = make_operator_session(tmp_path)
    second = sessions.start(event, 'six.json', {'backend': 'gphoto2'})
    templates = tmp_path / 'templates'
    template = write_template(templates, 'six.json', v3_layout([0, 0, 1, 1, 2, 2]))

    operator_session.freeze_layout_for_session(first, template)
    operator_session.freeze_layout_for_session(second, template)

    assert first.id != second.id
    assert first.directory != second.directory
    assert first.layout_path() != second.layout_path()
    assert first.layout_path().is_file() and second.layout_path().is_file()
    assert first.layout_path().read_bytes() == second.layout_path().read_bytes()
