"""Events store tests: versioned atomic JSON, isolation, validation.

All storage lives in pytest tmp_path; never touch DCIM/.
"""

import copy
import json
import os
from datetime import datetime, timezone

import pytest

from libs.events import (
    EVENT_ID_PATTERN,
    EventStore,
    is_valid_event_id,
    validate_event,
)


def make_store(tmp_path):
    return EventStore(tmp_path / 'events')


def iso_utc(value):
    parsed = datetime.fromisoformat(value)
    return parsed.tzinfo is not None and parsed.utcoffset() == timezone.utc.utcoffset(None)


# ---------------------------------------------------------------------------
# creation and persistence
# ---------------------------------------------------------------------------

def test_create_event_writes_versioned_json_with_defaults(tmp_path):
    store = make_store(tmp_path)
    assert store.root.is_dir()

    event = store.create_event('Summer Party')

    assert event['schema_version'] == 1
    assert is_valid_event_id(event['id'])
    assert event['name'] == 'Summer Party'
    assert iso_utc(event['created_at'])
    assert iso_utc(event['updated_at'])
    assert event['settings'] == {
        'templates': [],
        'countdown': 5,
        'filters': True,
        'share_enabled': True,
        'print_enabled': True,
        'public_gallery': False,
    }
    assert event['branding'] == {
        'title': 'Summer Party',
        'subtitle': '',
        'accent_color': '#007bff',
        'logo': None,
    }
    assert event['assets'] == {}

    on_disk = json.loads((store.root / event['id'] / 'event.json').read_text(encoding='utf-8'))
    assert on_disk == event

    # A fresh store instance (app relaunch) reads the same event back.
    assert EventStore(tmp_path / 'events').get_event(event['id']) == event


def test_two_events_keep_different_settings_and_assets(tmp_path):
    store = make_store(tmp_path)
    first = store.create_event(
        'First',
        settings={'countdown': 3, 'templates': ['strip.json']},
        branding={'title': 'First title', 'accent_color': '#112233'},
    )
    second = store.create_event(
        'Second',
        settings={'countdown': 10, 'filters': False, 'public_gallery': True},
        branding={'title': 'Second title'},
    )

    first['assets'] = {'logo': 'brand/logo.png'}
    store.save_event(first)

    reloaded_first = store.get_event(first['id'])
    reloaded_second = store.get_event(second['id'])
    assert reloaded_first['id'] != reloaded_second['id']
    assert reloaded_first['settings']['countdown'] == 3
    assert reloaded_first['settings']['templates'] == ['strip.json']
    assert reloaded_first['assets'] == {'logo': 'brand/logo.png'}
    assert reloaded_second['settings']['countdown'] == 10
    assert reloaded_second['settings']['filters'] is False
    assert reloaded_second['settings']['public_gallery'] is True
    assert reloaded_second['assets'] == {}
    assert reloaded_first['branding']['title'] == 'First title'
    assert reloaded_second['branding']['title'] == 'Second title'


def test_save_event_preserves_unknown_keys_and_refreshes_updated_at(tmp_path):
    store = make_store(tmp_path)
    event = store.create_event('Keep extras')
    event['future_top_level'] = {'nested': [1, 2]}
    event['settings']['future_setting'] = 'kept'
    event['branding']['future_branding'] = ['kept']

    saved = store.save_event(event)
    reloaded = store.get_event(event['id'])

    assert reloaded['future_top_level'] == {'nested': [1, 2]}
    assert reloaded['settings']['future_setting'] == 'kept'
    assert reloaded['branding']['future_branding'] == ['kept']
    assert reloaded['updated_at'] == saved['updated_at']


# ---------------------------------------------------------------------------
# duplication isolation
# ---------------------------------------------------------------------------

def test_duplicate_copies_settings_and_assets_then_edits_isolate(tmp_path):
    store = make_store(tmp_path)
    source = store.create_event(
        'Gala',
        settings={'countdown': 7, 'templates': ['fullpage.json'], 'custom': {'levels': [1, 2]}},
        branding={'title': 'Gala', 'subtitle': 'Night', 'accent_color': '#123456'},
    )
    assets_dir = store.assets_dir(source['id'])
    (assets_dir / 'logo.txt').write_text('asset-bytes', encoding='utf-8')
    source['assets'] = {'logo': 'logo.txt'}
    store.save_event(source)

    duplicate = store.duplicate_event(source['id'])

    assert duplicate['id'] != source['id']
    assert duplicate['name'] == 'Gala (copy)'
    assert duplicate['settings'] == source['settings']
    assert duplicate['branding'] == source['branding']
    assert duplicate['assets'] == source['assets']
    assert (store.assets_dir(duplicate['id']) / 'logo.txt').read_text(encoding='utf-8') == 'asset-bytes'

    # Editing the duplicate must not leak into the source (and vice versa).
    duplicate['settings']['countdown'] = 1
    duplicate['settings']['custom']['levels'].append(3)
    duplicate['branding']['title'] = 'Changed'
    store.save_event(duplicate)

    source_after = store.get_event(source['id'])
    assert source_after['settings']['countdown'] == 7
    assert source_after['settings']['custom']['levels'] == [1, 2]
    assert source_after['branding']['title'] == 'Gala'

    named = store.duplicate_event(source['id'], name='Custom name')
    assert named['name'] == 'Custom name'

    with pytest.raises(FileNotFoundError):
        store.duplicate_event('f' * 32)


def test_duplicate_does_not_copy_sessions(tmp_path):
    store = make_store(tmp_path)
    source = store.create_event('With sessions')
    session_dir = store.event_dir(source['id']) / 'sessions' / ('a' * 32)
    session_dir.mkdir(parents=True)
    (session_dir / 'session.json').write_text('{}', encoding='utf-8')

    duplicate = store.duplicate_event(source['id'])

    assert not (store.event_dir(duplicate['id']) / 'sessions').exists()


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------

def test_get_event_rejects_malformed_ids_and_missing_events(tmp_path):
    store = make_store(tmp_path)

    for bad_id in ('../../etc/passwd', '../x', 'A' * 32, 'a' * 31, '', None, 123):
        with pytest.raises(ValueError):
            store.get_event(bad_id)

    with pytest.raises(FileNotFoundError):
        store.get_event('f' * 32)


def test_create_event_rejects_invalid_input(tmp_path):
    store = make_store(tmp_path)

    for bad_name in (None, '', '   ', 123):
        with pytest.raises(ValueError):
            store.create_event(bad_name)

    with pytest.raises(ValueError):
        store.create_event('X', settings='not-a-dict')
    with pytest.raises(ValueError):
        store.create_event('X', branding='not-a-dict')
    with pytest.raises(ValueError):
        store.create_event('X', settings={'countdown': -1})
    with pytest.raises(ValueError):
        store.create_event('X', settings={'templates': ['../escape.json']})


def test_save_event_rejects_invalid_documents(tmp_path):
    store = make_store(tmp_path)
    base = store.create_event('Base')

    def invalid(mutator):
        event = copy.deepcopy(base)
        mutator(event)
        with pytest.raises(ValueError):
            store.save_event(event)

    invalid(lambda e: e.pop('schema_version'))
    invalid(lambda e: e.__setitem__('schema_version', 2))
    invalid(lambda e: e.__setitem__('id', 'not-hex'))
    invalid(lambda e: e.__setitem__('name', ''))
    invalid(lambda e: e.__setitem__('settings', 'nope'))
    invalid(lambda e: e['settings'].__setitem__('countdown', '5'))
    invalid(lambda e: e['settings'].__setitem__('filters', 1))
    invalid(lambda e: e['settings'].__setitem__('templates', ['x/../../evil.json']))
    invalid(lambda e: e['settings'].__setitem__('templates', 'fullpage.json'))
    invalid(lambda e: e['branding'].__setitem__('accent_color', 'red'))
    invalid(lambda e: e['branding'].__setitem__('logo', '../secret.png'))
    invalid(lambda e: e['branding'].__setitem__('logo', '/etc/passwd'))
    invalid(lambda e: e.__setitem__('assets', {'logo': '/etc/passwd'}))
    invalid(lambda e: e.__setitem__('assets', {'../name': 'logo.png'}))
    invalid(lambda e: e['settings'].__setitem__('not_json', object()))


def test_corrupt_event_files_are_rejected(tmp_path):
    store = make_store(tmp_path)
    event = store.create_event('Corrupt me')
    path = store.root / event['id'] / 'event.json'

    path.write_text('{not json', encoding='utf-8')
    with pytest.raises(ValueError):
        store.get_event(event['id'])

    path.write_text(json.dumps({'schema_version': 99, 'id': event['id']}), encoding='utf-8')
    with pytest.raises(ValueError):
        store.get_event(event['id'])

    other_id = 'e' * 32
    path.write_text(json.dumps(dict(event, id=other_id)), encoding='utf-8')
    with pytest.raises(ValueError):
        store.get_event(event['id'])


def test_asset_paths_validate_and_resolve(tmp_path):
    store = make_store(tmp_path)
    event = store.create_event('Branded', branding={'logo': 'brand/logo.png'})
    event['assets'] = {'hero': 'brand/hero.jpg'}
    store.save_event(event)

    reloaded = store.get_event(event['id'])
    assert reloaded['branding']['logo'] == 'brand/logo.png'
    assert reloaded['assets'] == {'hero': 'brand/hero.jpg'}
    assert store.asset_path(event['id'], 'brand/logo.png') == (
        store.root / event['id'] / 'assets' / 'brand' / 'logo.png'
    )

    for bad in ('../secret.png', '/etc/passwd', 'brand/../../secret.png', '', 'brand\\logo.png'):
        with pytest.raises(ValueError):
            store.asset_path(event['id'], bad)

    assert is_valid_event_id('a' * 32) is True
    assert is_valid_event_id('A' * 32) is False
    assert is_valid_event_id('a' * 31) is False
    assert is_valid_event_id(None) is False
    assert EVENT_ID_PATTERN.fullmatch('0' * 32)

    validated = validate_event(dict(event))
    assert validated == event


# ---------------------------------------------------------------------------
# atomic writes
# ---------------------------------------------------------------------------

def test_atomic_write_failure_leaves_previous_event_intact(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    event = store.create_event('Original')
    event_path = store.root / event['id'] / 'event.json'
    original_bytes = event_path.read_bytes()

    def disk_full(*args, **kwargs):
        raise OSError('simulated disk failure during replace')

    monkeypatch.setattr(os, 'replace', disk_full)

    changed = store.get_event(event['id'])
    changed['name'] = 'Changed'
    changed['settings']['countdown'] = 1
    with pytest.raises(OSError):
        store.save_event(changed)

    assert event_path.read_bytes() == original_bytes
    assert store.get_event(event['id'])['name'] == 'Original'
    leftovers = [item.name for item in event_path.parent.iterdir() if item.name != 'event.json']
    assert leftovers == []

    with pytest.raises(OSError):
        store.create_event('Never lands')
    assert [event['name'] for event in store.list_events()] == ['Original']


# ---------------------------------------------------------------------------
# active event pointer
# ---------------------------------------------------------------------------

def test_active_event_pointer_roundtrip_and_validation(tmp_path):
    store = make_store(tmp_path)
    assert store.get_active_event_id() is None

    first = store.create_event('First')
    second = store.create_event('Second')

    store.set_active_event_id(first['id'])
    assert store.get_active_event_id() == first['id']
    pointer = json.loads((store.root / 'active_event.json').read_text(encoding='utf-8'))
    assert pointer['event_id'] == first['id']

    store.set_active_event_id(second['id'])
    assert EventStore(tmp_path / 'events').get_active_event_id() == second['id']

    with pytest.raises(ValueError):
        store.set_active_event_id('not-an-id')
    with pytest.raises(FileNotFoundError):
        store.set_active_event_id('f' * 32)

    store.set_active_event_id(None)
    assert store.get_active_event_id() is None
    assert not (store.root / 'active_event.json').exists()


def test_active_event_pointer_to_missing_event_reads_as_none(tmp_path):
    store = make_store(tmp_path)
    event = store.create_event('Vanishing')
    store.set_active_event_id(event['id'])
    (store.root / event['id'] / 'event.json').unlink()

    assert store.get_active_event_id() is None


# ---------------------------------------------------------------------------
# listing / deleting
# ---------------------------------------------------------------------------

def test_list_events_returns_newest_first(tmp_path):
    store = make_store(tmp_path)
    created = [store.create_event(f'Event {index}') for index in range(3)]

    events = store.list_events()

    assert [item['id'] for item in events] == [item['id'] for item in reversed(created)]
    timestamps = [item['created_at'] for item in events]
    assert timestamps == sorted(timestamps, reverse=True)
    assert all(is_valid_event_id(item['id']) for item in events)


def test_delete_event_refuses_events_with_sessions_and_clears_pointer(tmp_path):
    store = make_store(tmp_path)
    empty = store.create_event('Empty')
    store.set_active_event_id(empty['id'])
    store.delete_event(empty['id'])
    assert store.get_active_event_id() is None
    with pytest.raises(FileNotFoundError):
        store.get_event(empty['id'])

    busy = store.create_event('Busy')
    session_dir = store.event_dir(busy['id']) / 'sessions' / ('b' * 32)
    session_dir.mkdir(parents=True)
    (session_dir / 'session.json').write_text('{}', encoding='utf-8')
    with pytest.raises(ValueError):
        store.delete_event(busy['id'])
    assert store.get_event(busy['id'])['id'] == busy['id']

    with pytest.raises(ValueError):
        store.delete_event('../bad')
    with pytest.raises(FileNotFoundError):
        store.delete_event('f' * 32)
