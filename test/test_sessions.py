"""Session store tests: UUID sessions, frozen snapshots, stale-result guard,
per-session directories, manifest persistence, legacy adapter.

Everything lives under pytest tmp_path; never touch DCIM/ or a real camera.
"""

import copy
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import pytest

import libs.sessions as sessions_module
from libs.events import EventStore
from libs.sessions import (
    SESSION_ID_PATTERN,
    SessionStore,
    StaleSessionError,
    is_valid_session_id,
)


def make_booth(tmp_path):
    events_root = tmp_path / 'events'
    event_store = EventStore(events_root)
    event = event_store.create_event(
        'Party',
        settings={'countdown': 3, 'templates': ['strip.json']},
        branding={'title': 'Party Title', 'subtitle': 'Have fun'},
    )
    return event_store, SessionStore(events_root), event


def write_bytes(path, payload=b'jpeg-bytes'):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


def parse_iso(value):
    parsed = datetime.fromisoformat(value)
    assert parsed.tzinfo is not None
    return parsed


# ---------------------------------------------------------------------------
# session start / frozen event snapshot
# ---------------------------------------------------------------------------

def test_start_creates_manifest_directories_and_frozen_snapshot(tmp_path):
    events, sessions, event = make_booth(tmp_path)
    device = {'backend': 'gphoto2', 'model': 'Sony ZV-E10 (Control)', 'port': None}

    session = sessions.start(event, 'strip', device)

    assert is_valid_session_id(session.id)
    assert SESSION_ID_PATTERN.fullmatch(session.id)
    assert session.event_id == event['id']
    assert session.status == 'active'
    assert session.format == 'strip'
    assert session.generation >= 1
    assert isinstance(session.directory, Path)
    assert session.directory == events.root / event['id'] / 'sessions' / session.id
    assert session.directory.is_dir()
    for subdirectory in ('originals', 'working', 'outputs'):
        assert (session.directory / subdirectory).is_dir()

    manifest = json.loads((session.directory / 'session.json').read_text(encoding='utf-8'))
    assert manifest == session.data
    assert manifest['schema_version'] == 1
    assert manifest['id'] == session.id
    assert manifest['event_id'] == event['id']
    assert manifest['event_snapshot'] == event
    assert manifest['device'] == device
    assert manifest['captures'] == []
    assert manifest['outputs'] == []
    assert manifest['deliveries'] == []
    assert manifest['share'] == {
        'token': None,
        'created_at': None,
        'expires_at': None,
        'revoked': False,
    }
    parse_iso(manifest['created_at'])
    parse_iso(manifest['updated_at'])

    # Event edits after the session started never change its frozen snapshot.
    event['settings']['countdown'] = 99
    event['branding']['title'] = 'Changed event'
    events.save_event(event)

    reloaded = sessions.get(event['id'], session.id)
    assert reloaded.event_snapshot['settings']['countdown'] == 3
    assert reloaded.data['event_snapshot']['branding']['title'] == 'Party Title'

    # The exposed snapshot is a defensive copy; callers cannot unfreeze it.
    snapshot = session.event_snapshot
    snapshot['settings']['countdown'] = 42
    assert session.event_snapshot['settings']['countdown'] == 3
    assert session.data['event_snapshot']['settings']['countdown'] == 3


def test_sessions_started_within_same_second_never_collide(tmp_path, monkeypatch):
    _, sessions, event = make_booth(tmp_path)
    fixed_time = '2026-10-30T08:00:00.000001+00:00'
    monkeypatch.setattr(sessions_module, 'utc_now_iso', lambda: fixed_time)

    first = sessions.start(event, 'strip', {'backend': 'auto'})
    second = sessions.start(event, 'strip', {'backend': 'auto'})

    assert first.id != second.id
    assert first.directory != second.directory
    assert first.data['created_at'] == second.data['created_at'] == fixed_time
    assert (first.directory / 'session.json').is_file()
    assert (second.directory / 'session.json').is_file()


# ---------------------------------------------------------------------------
# lookup after restart / across events
# ---------------------------------------------------------------------------

def test_get_and_find_work_after_restart(tmp_path):
    events, sessions, event = make_booth(tmp_path)
    session = sessions.start(event, 'strip', {'backend': 'auto'})

    restarted = SessionStore(events.root)
    found = restarted.find(session.id)
    assert found is not None
    assert found.id == session.id
    assert found.event_id == event['id']
    assert found.status == 'active'
    assert found.data == session.data
    assert restarted.get(event['id'], session.id).data == session.data

    # Unknown ids are simply not found for token resolution.
    assert restarted.find('f' * 32) is None
    assert restarted.find('../../etc/passwd') is None
    assert restarted.find('') is None
    assert restarted.find(None) is None

    with pytest.raises(FileNotFoundError):
        restarted.get(event['id'], 'f' * 32)
    for bad_event_id in ('../../x', 'A' * 32, '', None):
        with pytest.raises(ValueError):
            restarted.get(bad_event_id, session.id)
    for bad_session_id in ('../../x', 'A' * 32, '', None):
        with pytest.raises(ValueError):
            restarted.get(event['id'], bad_session_id)


def test_find_scans_every_event(tmp_path):
    events, sessions, first_event = make_booth(tmp_path)
    second_event = events.create_event('Second event')
    first_session = sessions.start(first_event, 'strip', {'backend': 'auto'})
    second_session = sessions.start(second_event, 'fullpage', {'backend': 'opencv'})

    restarted = SessionStore(events.root)
    assert restarted.find(first_session.id).event_id == first_event['id']
    assert restarted.find(second_session.id).event_id == second_event['id']


def test_list_sessions_returns_summary_fields_and_honours_limit(tmp_path):
    events, sessions, event = make_booth(tmp_path)
    started = [sessions.start(event, 'strip', {'backend': 'auto'}) for _ in range(3)]

    items = sessions.list_sessions(event['id'])
    assert len(items) == 3
    assert {item['id'] for item in items} == {session.id for session in started}
    for item in items:
        assert item['id'] in {session.id for session in started}
        assert item['created_at']
        assert item['status'] == 'active'
        assert item['format'] == 'strip'
        assert item['event_id'] == event['id']
        parse_iso(item['created_at'])
    created_values = [item['created_at'] for item in items]
    assert created_values == sorted(created_values, reverse=True)

    assert len(sessions.list_sessions(event['id'], limit=2)) == 2
    assert sessions.list_sessions(event['id'], limit=0) == []

    started[0].complete()
    refreshed = {item['id']: item for item in sessions.list_sessions(event['id'])}
    assert refreshed[started[0].id]['status'] == 'completed'
    assert refreshed[started[1].id]['status'] == 'active'

    corrupt_directory = events.root / event['id'] / 'sessions' / ('d' * 32)
    corrupt_directory.mkdir(parents=True)
    (corrupt_directory / 'session.json').write_text('{"not": "a session"}', encoding='utf-8')
    assert len(sessions.list_sessions(event['id'])) == 3

    with pytest.raises(ValueError):
        sessions.list_sessions('../bad')
    with pytest.raises(FileNotFoundError):
        sessions.list_sessions('f' * 32)


# ---------------------------------------------------------------------------
# per-session path helpers
# ---------------------------------------------------------------------------

def test_next_path_helpers_never_reuse_an_existing_original(tmp_path):
    _, sessions, event = make_booth(tmp_path)
    session = sessions.start(event, 'strip', {'backend': 'auto'})

    first = session.next_original_path(1)
    assert first == session.directory / 'originals' / '01.jpg'
    write_bytes(first, b'first')
    assert session.next_original_path(1) == session.directory / 'originals' / '02.jpg'
    assert session.next_original_path(10) == session.directory / 'originals' / '10.jpg'
    assert session.next_original_path(101) == session.directory / 'originals' / '101.jpg'

    working = session.next_working_path(1)
    assert working == session.directory / 'working' / '01.jpg'
    png = session.next_working_path(3, ext='.PNG')
    assert png.parent == session.directory / 'working'
    assert png.name == '03.png'

    for bad_index in (-1, '1', 1.5, True):
        with pytest.raises(ValueError):
            session.next_original_path(bad_index)
    for bad_ext in ('', '../jpg', 'jpg/../../x', None, 123):
        with pytest.raises(ValueError):
            session.next_original_path(1, ext=bad_ext)


def test_retake_originals_and_captures_survive_relaunch(tmp_path):
    events, sessions, event = make_booth(tmp_path)
    session = sessions.start(event, 'strip', {'backend': 'auto'})

    first_original = session.next_original_path(1)
    write_bytes(first_original, b'first-original')
    first_working = session.next_working_path(1)
    write_bytes(first_working, b'first-working')
    session.add_capture(first_original, first_working)

    retake_original = session.next_original_path(2)
    write_bytes(retake_original, b'retake-original')
    session.add_capture(retake_original)

    reloaded = SessionStore(events.root).find(session.id)
    captures = reloaded.data['captures']
    assert len(captures) == 2
    assert captures[0] == {
        'original': 'originals/01.jpg',
        'working': 'working/01.jpg',
    }
    assert captures[1] == {'original': 'originals/02.jpg', 'working': None}
    assert first_original.read_bytes() == b'first-original'
    assert retake_original.read_bytes() == b'retake-original'
    assert reloaded.data['outputs'] == []

    with pytest.raises(ValueError):
        session.add_capture(tmp_path / 'outside.jpg')
    with pytest.raises(ValueError):
        session.add_capture('../escape.jpg')
    with pytest.raises(ValueError):
        session.add_capture('originals/01.jpg', '/etc/passwd')


def test_output_registration_and_resolution(tmp_path):
    _, sessions, event = make_booth(tmp_path)
    session = sessions.start(event, 'strip', {'backend': 'auto'})

    output = session.output_path('collage.jpg')
    assert output == session.directory / 'outputs' / 'collage.jpg'
    assert output.parent.is_dir()
    write_bytes(output, b'collage-bytes')
    session.add_output('collage', output)

    reloaded = SessionStore(session.directory.parents[2]).find(session.id)
    assert reloaded.data['outputs'] == [{'kind': 'collage', 'path': 'outputs/collage.jpg'}]
    assert reloaded.resolve('outputs/collage.jpg') == output
    assert output.read_bytes() == b'collage-bytes'

    # Re-registering the same output is idempotent, absolute or relative form.
    session.add_output('collage', output)
    session.add_output('collage', 'outputs/collage.jpg')
    assert session.data['outputs'] == [{'kind': 'collage', 'path': 'outputs/collage.jpg'}]

    for bad_name in ('../evil.jpg', 'sub/dir.jpg', '/abs.jpg', '', '.', '..'):
        with pytest.raises(ValueError):
            session.output_path(bad_name)
    for bad_kind in ('', '   ', None, 123):
        with pytest.raises(ValueError):
            session.add_output(bad_kind, output)
    with pytest.raises(ValueError):
        session.add_output('collage', tmp_path / 'outside.jpg')
    with pytest.raises(ValueError):
        session.add_output('collage', '../escape.jpg')
    for bad_reference in ('../x', '/etc/passwd', ''):
        with pytest.raises(ValueError):
            session.resolve(bad_reference)

    # Deleting the outputs directory is repaired by output_path().
    import shutil
    shutil.rmtree(session.directory / 'outputs')
    assert session.output_path('next.jpg').parent.is_dir()


# ---------------------------------------------------------------------------
# stale-result guard
# ---------------------------------------------------------------------------

def test_guard_rejects_stale_completed_and_cross_session_results(tmp_path):
    events, sessions, event = make_booth(tmp_path)
    session = sessions.start(event, 'strip', {'backend': 'auto'})
    generation = session.generation
    session.guard(generation)

    next_generation = session.begin_generation()
    assert next_generation > generation
    assert session.data['generation'] == next_generation
    with pytest.raises(StaleSessionError):
        session.guard(generation)
    session.guard(next_generation)
    assert SessionStore(events.root).find(session.id).data['generation'] == next_generation

    other = sessions.start(event, 'strip', {'backend': 'auto'})
    assert other.generation > next_generation
    with pytest.raises(StaleSessionError):
        session.guard(other.generation)
    with pytest.raises(StaleSessionError):
        other.guard(next_generation)

    session.complete()
    assert session.status == 'completed'
    with pytest.raises(StaleSessionError):
        session.guard(next_generation)
    session.complete()  # idempotent
    with pytest.raises(StaleSessionError):
        session.begin_generation()

    abandoned = sessions.start(event, 'strip', {'backend': 'auto'})
    abandoned.abandon()
    assert abandoned.status == 'abandoned'
    with pytest.raises(StaleSessionError):
        abandoned.guard(abandoned.generation)
    with pytest.raises(StaleSessionError):
        abandoned.complete()
    abandoned.abandon()  # idempotent


def test_complete_and_abandon_persist_through_reload(tmp_path):
    events, sessions, event = make_booth(tmp_path)
    completed = sessions.start(event, 'strip', {'backend': 'auto'})
    abandoned = sessions.start(event, 'strip', {'backend': 'auto'})

    completed.complete()
    abandoned.abandon()

    restarted = SessionStore(events.root)
    assert restarted.find(completed.id).status == 'completed'
    assert restarted.find(abandoned.id).status == 'abandoned'
    statuses = {item['id']: item['status'] for item in restarted.list_sessions(event['id'])}
    assert statuses[completed.id] == 'completed'
    assert statuses[abandoned.id] == 'abandoned'


# ---------------------------------------------------------------------------
# validation / traversal / atomicity
# ---------------------------------------------------------------------------

def test_start_validates_event_format_and_device(tmp_path):
    events, sessions, event = make_booth(tmp_path)

    for bad_format in (None, '', 123):
        with pytest.raises(ValueError):
            sessions.start(event, bad_format, {})
    with pytest.raises(ValueError):
        sessions.start(event, 'strip', 'not-a-dict')
    with pytest.raises(ValueError):
        sessions.start({'id': 'not-valid'}, 'strip', {})

    bad_event = copy.deepcopy(event)
    bad_event['settings']['countdown'] = 'not-an-int'
    with pytest.raises(ValueError):
        sessions.start(bad_event, 'strip', {})

    unknown_event = copy.deepcopy(event)
    unknown_event['id'] = 'f' * 32
    with pytest.raises(FileNotFoundError):
        sessions.start(unknown_event, 'strip', {})

    deleted_event = copy.deepcopy(event)
    (events.root / event['id'] / 'event.json').unlink()
    with pytest.raises(FileNotFoundError):
        sessions.start(deleted_event, 'strip', {})


def test_tampered_manifests_are_rejected(tmp_path):
    events, sessions, event = make_booth(tmp_path)
    session = sessions.start(event, 'strip', {'backend': 'auto'})
    manifest_path = session.directory / 'session.json'
    base = json.loads(manifest_path.read_text(encoding='utf-8'))

    def reload_after(mutator):
        data = copy.deepcopy(base)
        mutator(data)
        manifest_path.write_text(json.dumps(data), encoding='utf-8')
        with pytest.raises(ValueError):
            sessions.get(event['id'], session.id)

    reload_after(lambda data: data.__setitem__('schema_version', 2))
    reload_after(lambda data: data.__setitem__('id', 'e' * 32))
    reload_after(lambda data: data.__setitem__('event_id', 'e' * 32))
    reload_after(lambda data: data.__setitem__('outputs', [{'kind': 'collage', 'path': '../../evil.jpg'}]))
    reload_after(lambda data: data.__setitem__('outputs', [{'kind': 'collage', 'path': '/etc/passwd'}]))
    reload_after(lambda data: data.__setitem__('captures', [{'original': '../escape.jpg', 'working': None}]))
    reload_after(lambda data: data.__setitem__('status', 'running'))
    reload_after(lambda data: data.__setitem__('generation', 0))
    reload_after(lambda data: data.__setitem__('event_snapshot', {'id': 'broken'}))

    manifest_path.write_text('{not json', encoding='utf-8')
    with pytest.raises(ValueError):
        sessions.get(event['id'], session.id)


def test_interrupted_manifest_write_keeps_previous_manifest(tmp_path, monkeypatch):
    events, sessions, event = make_booth(tmp_path)
    session = sessions.start(event, 'strip', {'backend': 'auto'})
    manifest_path = session.directory / 'session.json'
    original_bytes = manifest_path.read_bytes()
    output = session.output_path('collage.jpg')
    write_bytes(output, b'collage')

    def disk_full(*args, **kwargs):
        raise OSError('simulated disk failure during replace')

    monkeypatch.setattr(os, 'replace', disk_full)
    with pytest.raises(OSError):
        session.add_output('collage', output)

    assert manifest_path.read_bytes() == original_bytes
    assert session.data['outputs'] == []
    leftovers = [
        item.name for item in session.directory.iterdir()
        if item.is_file() and item.name != 'session.json'
    ]
    assert leftovers == []
    assert SessionStore(events.root).find(session.id).data['outputs'] == []


def test_direct_manifest_edits_need_explicit_save(tmp_path):
    events, sessions, event = make_booth(tmp_path)
    session = sessions.start(event, 'strip', {'backend': 'auto'})

    session.data['status'] = 'abandoned'
    assert SessionStore(events.root).find(session.id).status == 'active'
    session.save()
    assert SessionStore(events.root).find(session.id).status == 'abandoned'


def test_share_and_delivery_fields_persist_and_validate(tmp_path):
    events, sessions, event = make_booth(tmp_path)
    session = sessions.start(event, 'strip', {'backend': 'auto'})
    stamp = '2026-10-30T09:00:00+00:00'

    session.data['share'] = {
        'token': 'opaque-token-value',
        'created_at': stamp,
        'expires_at': stamp,
        'revoked': False,
    }
    session.data['deliveries'] = ['job-1']
    session.save()

    reloaded = SessionStore(events.root).find(session.id)
    assert reloaded.data['share'] == {
        'token': 'opaque-token-value',
        'created_at': stamp,
        'expires_at': stamp,
        'revoked': False,
    }
    assert reloaded.data['deliveries'] == ['job-1']

    reloaded.data['share']['revoked'] = True
    reloaded.save()
    assert SessionStore(events.root).find(session.id).data['share']['revoked'] is True

    def invalid(mutator):
        candidate = SessionStore(events.root).find(session.id)
        mutator(candidate)
        with pytest.raises(ValueError):
            candidate.save()

    invalid(lambda item: item.data.__setitem__('share', 'not-a-dict'))
    invalid(lambda item: item.data['share'].__setitem__('token', 123))
    invalid(lambda item: item.data['share'].__setitem__('revoked', 'yes'))
    invalid(lambda item: item.data.__setitem__('deliveries', 'job-1'))
    invalid(lambda item: item.data.__setitem__('deliveries', [123]))
    invalid(lambda item: item.data.__setitem__('status', 'running'))


# ---------------------------------------------------------------------------
# concurrency and legacy adapter
# ---------------------------------------------------------------------------

def test_concurrent_session_starts_are_unique_and_valid(tmp_path):
    events, sessions, event = make_booth(tmp_path)

    def start_one(_):
        return sessions.start(event, 'strip', {'backend': 'auto'}).id

    with ThreadPoolExecutor(max_workers=4) as executor:
        session_ids = list(executor.map(start_one, range(8)))

    assert len(set(session_ids)) == 8
    for session_id in session_ids:
        manifest_path = events.root / event['id'] / 'sessions' / session_id / 'session.json'
        assert manifest_path.is_file()
        assert json.loads(manifest_path.read_text(encoding='utf-8'))['id'] == session_id
    assert len(sessions.list_sessions(event['id'])) == 8


def test_legacy_timestamp_sessions_are_read_only(tmp_path):
    _, sessions, _ = make_booth(tmp_path)
    save_directory = tmp_path / 'save'
    old_session = save_directory / '20260101_120000'
    new_session = save_directory / '20260102_090000'
    write_bytes(old_session / 'collage.jpg', b'old-collage')
    write_bytes(new_session / 'collage.jpg', b'new-collage')
    write_bytes(new_session / 'capture-1.jpg', b'capture')
    (save_directory / 'notes').mkdir()
    (save_directory / 'stray.txt').write_text('ignore me', encoding='utf-8')
    before = sorted(str(path.relative_to(save_directory)) for path in save_directory.rglob('*'))

    items = sessions.legacy_sessions(save_directory)

    assert [item['id'] for item in items] == ['20260102_090000', '20260101_120000']
    for item in items:
        assert set(item) == {'id', 'path', 'created_at', 'legacy'}
        assert item['legacy'] is True
        assert Path(item['path']).is_dir()
        assert (Path(item['path']) / 'collage.jpg').is_file()
        parsed = datetime.fromisoformat(item['created_at'])
        assert parsed.strftime('%Y%m%d_%H%M%S') == item['id']
    after = sorted(str(path.relative_to(save_directory)) for path in save_directory.rglob('*'))
    assert before == after
    assert sessions.find('20260102_090000') is None

    missing_directory = tmp_path / 'missing-save'
    assert sessions.legacy_sessions(missing_directory) == []
    assert not missing_directory.exists()


# ---------------------------------------------------------------------------
# operator source-selection / frozen-layout fields (backward compatible)
# ---------------------------------------------------------------------------

def test_legacy_identity_selection_and_optional_fields_survive_reload(tmp_path):
    events, sessions, event = make_booth(tmp_path)
    session = sessions.start(event, 'strip', {'backend': 'auto'})
    session.add_capture(session.next_original_path(0), session.next_working_path(0))
    session.add_capture(session.next_original_path(1), session.next_working_path(1))

    # Old manifests have no selection/layout fields: identity over existing captures.
    assert session.source_selection == [0, 1]
    assert session.layout_path() is None
    session.save()
    reloaded = SessionStore(events.root).find(session.id)
    assert 'source_selection' not in reloaded.data
    assert 'layout_file' not in reloaded.data
    assert reloaded.source_selection == [0, 1]


def test_invalid_operator_manifest_fields_are_rejected(tmp_path):
    events, sessions, event = make_booth(tmp_path)
    session = sessions.start(event, 'strip', {'backend': 'auto'})
    manifest_path = session.directory / 'session.json'
    base = json.loads(manifest_path.read_text(encoding='utf-8'))
    session.add_capture(session.next_original_path(0), session.next_working_path(0))
    base = json.loads(manifest_path.read_text(encoding='utf-8'))

    def rejects(mutator):
        data = copy.deepcopy(base)
        mutator(data)
        manifest_path.write_text(json.dumps(data), encoding='utf-8')
        with pytest.raises(ValueError):
            sessions.get(event['id'], session.id)

    rejects(lambda data: data.__setitem__('source_selection', [5]))
    rejects(lambda data: data.__setitem__('source_selection', ['0']))
    rejects(lambda data: data.__setitem__('source_selection', [-1]))
    rejects(lambda data: data.__setitem__('layout_file', '../layout.json'))
    rejects(lambda data: data.__setitem__('layout_file', '/tmp/layout.json'))
    rejects(lambda data: data['captures'][0].__setitem__('source', -2))
    rejects(lambda data: data['captures'][0].__setitem__('take', 0))
