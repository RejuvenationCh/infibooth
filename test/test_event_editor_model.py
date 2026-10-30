"""Event editor model + backward-compatible event timing settings.

Pure-Python tests (no Kivy screen, no camera, no network). Event storage and
templates live in pytest ``tmp_path`` only; no DCIM/ or real template files are
touched.
"""

import copy
import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(PROJECT_ROOT))

from libs import layout_schema  # noqa: E402
from libs.events import (  # noqa: E402
    EventStore,
    effective_timing,
    validate_event,
)
from libs.event_editor_model import (  # noqa: E402
    EventEditorError,
    EventEditorModel,
)


# ---------------------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------------------

def make_model(tmp_path, templates=None, event_store=None):
    templates_dir = Path(tmp_path) / 'templates'
    templates_dir.mkdir(parents=True, exist_ok=True)
    store = event_store or EventStore(Path(tmp_path) / 'events')
    return EventEditorModel(event_store=store, templates_dir=templates_dir), store, templates_dir


def v2_layout(name='Test layout', slots=2, page=(600, 1800), background=None):
    width, height = page
    margin = max(10, min(width, height) // 20)
    slot_width = width - 2 * margin
    slot_height = max(50, (height - 3 * margin) // max(1, slots))
    photos = []
    for index in range(slots):
        photos.append({
            'x': margin,
            'y': margin + index * (slot_height + margin),
            'width': slot_width,
            'height': slot_height,
            'source': index,
            'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0},
        })
    return {
        'schema_version': 2,
        'name': name,
        'description': '',
        'page': {'width': width, 'height': height},
        'photos': photos,
        'background': background,
        'foreground': None,
        'print_params': {'PageSize': 'w288h432', 'print-scaling': 'fit'},
    }


def legacy_layout(name='Legacy layout'):
    return {
        'name': name,
        'description': '',
        'page': {'width': 600, 'height': 1800},
        'photos': [
            {'x': 30, 'y': 30, 'width': 540, 'height': 540},
            {'x': 30, 'y': 600, 'width': 540, 'height': 540},
        ],
        'background': None,
        'foreground': None,
        'print_params': {'PageSize': 'w288h432', 'print-scaling': 'fit'},
    }


def write_layout(templates_dir, filename, data):
    path = Path(templates_dir) / filename
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    return path


def write_solid_png(path, color_bgr=(0, 190, 0), size=40):
    import cv2
    import numpy as np

    image = np.zeros((size, size, 3), dtype=np.uint8)
    image[:, :] = color_bgr
    assert cv2.imwrite(str(path), image)
    return path


def good_camera():
    return {
        'available': True,
        'backend': 'gphoto2',
        'model': 'Sony ZV-E10 (Control)',
        'message': 'Camera ready',
    }


def good_storage():
    return {'ok': True, 'free_gb': 100.0, 'message': 'Storage ready'}


# ---------------------------------------------------------------------------
# timing settings in libs.events (backward compatible)
# ---------------------------------------------------------------------------

def test_effective_timing_defaults_follow_existing_countdown():
    assert effective_timing({'countdown': 7}) == {
        'countdown': 7,
        'countdown_first': 7,
        'countdown_next': 7,
        'confirm_timeout_seconds': 30,
        'review_timeout_seconds': 60,
    }
    assert effective_timing({})['countdown_first'] == 5
    assert effective_timing(None)['countdown_next'] == 5


def test_effective_timing_honours_explicit_values_and_ignores_invalid():
    timing = effective_timing({
        'countdown': 5,
        'countdown_first': 0,
        'countdown_next': 12,
        'confirm_timeout_seconds': 45,
        'review_timeout_seconds': 90,
    })
    assert timing['countdown_first'] == 0
    assert timing['countdown_next'] == 12
    assert timing['confirm_timeout_seconds'] == 45
    assert timing['review_timeout_seconds'] == 90

    invalid = effective_timing({'countdown': 4, 'countdown_first': 99, 'confirm_timeout_seconds': 0})
    assert invalid['countdown_first'] == 4
    assert invalid['confirm_timeout_seconds'] == 30


def test_timing_settings_validate_and_persist(tmp_path):
    model, store, _ = make_model(tmp_path)
    event = model.create_event('Timed event')
    model.select_event(event['id'])

    model.set_timing(
        countdown_first=0,
        countdown_next=9,
        confirm_timeout_seconds=15,
        review_timeout_seconds=120,
    )
    saved = model.save()

    reloaded = store.get_event(event['id'])
    assert saved['id'] == event['id']
    assert reloaded['settings']['countdown_first'] == 0
    assert reloaded['settings']['countdown_next'] == 9
    assert reloaded['settings']['confirm_timeout_seconds'] == 15
    assert reloaded['settings']['review_timeout_seconds'] == 120
    assert effective_timing(reloaded['settings']) == {
        'countdown': 5,
        'countdown_first': 0,
        'countdown_next': 9,
        'confirm_timeout_seconds': 15,
        'review_timeout_seconds': 120,
    }


@pytest.mark.parametrize(
    ('field', 'value'),
    [
        ('countdown_first', -1),
        ('countdown_first', 61),
        ('countdown_next', 61),
        ('countdown_next', '5'),
        ('confirm_timeout_seconds', 0),
        ('confirm_timeout_seconds', 301),
        ('review_timeout_seconds', 0),
        ('review_timeout_seconds', 301),
        ('countdown_first', True),
    ],
)
def test_timing_settings_reject_out_of_range_values(tmp_path, field, value):
    model, _, _ = make_model(tmp_path)
    event = model.create_event('Bad timing')
    model.select_event(event['id'])

    with pytest.raises(EventEditorError):
        model.set_timing(**{field: value})


def test_old_event_without_timing_keys_keeps_working(tmp_path):
    model, store, _ = make_model(tmp_path)
    event = model.create_event('Old event')
    path = store.root / event['id'] / 'event.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    for key in ('countdown_first', 'countdown_next', 'confirm_timeout_seconds', 'review_timeout_seconds'):
        data['settings'].pop(key, None)
    data['settings']['countdown'] = 8
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')

    model.select_event(event['id'])
    timing = model.effective_timing()

    assert timing['countdown_first'] == 8
    assert timing['countdown_next'] == 8
    assert timing['confirm_timeout_seconds'] == 30
    assert timing['review_timeout_seconds'] == 60

    # An unrelated save must not invent/rewrite timing keys on the old document.
    model.set_filters(False)
    saved = model.save()
    assert 'countdown_first' not in saved['settings']
    assert 'confirm_timeout_seconds' not in saved['settings']


def test_validate_event_accepts_valid_timing_and_rejects_invalid():
    store_dir = Path
    valid = {
        'schema_version': 1,
        'id': 'a' * 32,
        'name': 'Valid',
        'created_at': '2026-01-01T00:00:00+00:00',
        'updated_at': '2026-01-01T00:00:00+00:00',
        'settings': {
            'templates': [],
            'countdown': 5,
            'filters': True,
            'share_enabled': True,
            'print_enabled': True,
            'public_gallery': False,
            'countdown_first': 0,
            'countdown_next': 60,
            'confirm_timeout_seconds': 1,
            'review_timeout_seconds': 300,
        },
        'branding': {'title': 'Valid', 'subtitle': '', 'accent_color': '#007bff', 'logo': None},
        'assets': {},
    }
    assert validate_event(valid)['settings']['countdown_first'] == 0

    for field, value in (
        ('countdown_first', 61),
        ('countdown_next', -1),
        ('confirm_timeout_seconds', 0),
        ('review_timeout_seconds', 301),
    ):
        broken = copy.deepcopy(valid)
        broken['settings'][field] = value
        with pytest.raises(ValueError):
            validate_event(broken)


# ---------------------------------------------------------------------------
# event list / active / create / duplicate / rename / activate
# ---------------------------------------------------------------------------

def test_model_lists_events_and_active_pointer(tmp_path):
    model, store, _ = make_model(tmp_path)
    first = model.create_event('First')
    second = model.create_event('Second')
    store.set_active_event_id(first['id'])

    names = [event['name'] for event in model.list_events()]
    assert names == ['Second', 'First']
    assert model.active_event_id() == first['id']
    assert model.active_event()['id'] == first['id']

    model.activate_event(second['id'])
    assert store.get_active_event_id() == second['id']


def test_two_events_keep_different_settings_and_layouts(tmp_path):
    model, store, templates_dir = make_model(tmp_path)
    write_layout(templates_dir, 'one.json', v2_layout('One'))
    write_layout(templates_dir, 'two.json', v2_layout('Two'))
    first = model.create_event('First')
    second = model.create_event('Second')

    model.select_event(first['id'])
    model.set_timing(countdown_first=1)
    model.assign_layout('one.json')
    model.save()

    model.select_event(second['id'])
    model.set_timing(countdown_first=12)
    model.assign_layout('two.json')
    model.save()

    first_saved = store.get_event(first['id'])
    second_saved = store.get_event(second['id'])
    assert first_saved['settings']['countdown_first'] == 1
    assert first_saved['settings']['templates'] == ['one.json']
    assert second_saved['settings']['countdown_first'] == 12
    assert second_saved['settings']['templates'] == ['two.json']


def test_duplicate_event_is_independent_copy(tmp_path):
    model, store, templates_dir = make_model(tmp_path)
    write_layout(templates_dir, 'one.json', v2_layout('One'))
    source = model.create_event('Source event')
    model.select_event(source['id'])
    model.set_timing(countdown_next=7)
    model.assign_layout('one.json')
    model.set_branding(title='Source title')
    model.save()

    duplicate = model.duplicate_event()

    assert duplicate['id'] != source['id']
    assert duplicate['name'] == 'Source event (copy)'
    assert duplicate['settings'] == store.get_event(source['id'])['settings']
    assert duplicate['branding']['title'] == 'Source title'
    assert model.current_event_id == duplicate['id']

    model.set_timing(countdown_next=2)
    model.set_branding(title='Duplicate title')
    model.assign_layout('two.json')
    model.save()

    source_saved = store.get_event(source['id'])
    duplicate_saved = store.get_event(duplicate['id'])
    assert source_saved['settings']['countdown_next'] == 7
    assert duplicate_saved['settings']['countdown_next'] == 2
    assert source_saved['settings']['templates'] == ['one.json']
    assert duplicate_saved['settings']['templates'] == ['one.json', 'two.json']
    assert source_saved['branding']['title'] == 'Source title'
    assert duplicate_saved['branding']['title'] == 'Duplicate title'


def test_rename_event_and_validate_name(tmp_path):
    model, store, _ = make_model(tmp_path)
    event = model.create_event('Before')
    model.select_event(event['id'])

    model.set_name('  After  ')
    saved = model.save()
    assert saved['name'] == 'After'
    assert store.get_event(event['id'])['name'] == 'After'

    with pytest.raises(EventEditorError):
        model.set_name('   ')

    renamed = model.rename_event(event['id'], 'Renamed elsewhere')
    assert renamed['name'] == 'Renamed elsewhere'
    assert store.get_event(event['id'])['name'] == 'Renamed elsewhere'


def test_activate_saves_pending_changes_before_switching(tmp_path):
    model, store, _ = make_model(tmp_path)
    first = model.create_event('First')
    second = model.create_event('Second')
    model.select_event(second['id'])
    model.set_timing(review_timeout_seconds=45)

    activated = model.activate_event(second['id'])

    assert activated['id'] == second['id']
    assert store.get_active_event_id() == second['id']
    assert store.get_event(second['id'])['settings']['review_timeout_seconds'] == 45
    assert store.get_active_event_id() != first['id']


def test_activation_rejects_invalid_draft_without_changing_active_pointer(tmp_path):
    model, store, _ = make_model(tmp_path)
    event = model.create_event('Valid event')
    store.set_active_event_id(event['id'])
    model.select_event(event['id'])
    model.draft['settings']['templates'] = ['../escape.json']

    with pytest.raises(EventEditorError):
        model.activate_event(event['id'])
    assert store.get_active_event_id() == event['id']
    assert store.get_event(event['id'])['settings']['templates'] == []


def test_model_reports_unavailable_store(tmp_path):
    model = EventEditorModel(event_store=None, templates_dir=Path(tmp_path) / 'templates')

    with pytest.raises(EventEditorError):
        model.list_events()


# ---------------------------------------------------------------------------
# layouts / branding / filters
# ---------------------------------------------------------------------------

def test_layout_assignment_add_remove_and_available_layouts(tmp_path):
    model, store, templates_dir = make_model(tmp_path)
    write_layout(templates_dir, 'one.json', v2_layout('One'))
    write_layout(templates_dir, 'two.json', v2_layout('Two'))
    event = model.create_event('Layouts')
    model.select_event(event['id'])

    model.assign_layout('one.json')
    model.assign_layout('one.json')
    model.assign_layout('two.json')
    assert model.draft['settings']['templates'] == ['one.json', 'two.json']
    assert [item['filename'] for item in model.available_layouts()] == ['one.json', 'two.json']

    model.unassign_layout('one.json')
    saved = model.save()
    assert saved['settings']['templates'] == ['two.json']

    with pytest.raises(EventEditorError):
        model.assign_layout('../escape.json')
    with pytest.raises(EventEditorError):
        model.assign_layout('')


def test_branding_and_filters_update(tmp_path):
    model, store, _ = make_model(tmp_path)
    event = model.create_event('Branding')
    model.select_event(event['id'])

    model.set_branding(title='Gala', subtitle='Welcome', accent_color='#123456', logo=None)
    model.set_filters(False)
    saved = model.save()

    assert saved['branding'] == {
        'title': 'Gala',
        'subtitle': 'Welcome',
        'accent_color': '#123456',
        'logo': None,
    }
    assert saved['settings']['filters'] is False
    assert store.get_event(event['id'])['branding']['title'] == 'Gala'

    with pytest.raises(EventEditorError):
        model.set_branding(accent_color='red')
    with pytest.raises(EventEditorError):
        model.set_branding(logo='../secret.png')


# ---------------------------------------------------------------------------
# preflight
# ---------------------------------------------------------------------------

def preflight_with(model, **kwargs):
    kwargs.setdefault('camera_status', good_camera())
    kwargs.setdefault('storage_status', good_storage())
    return model.preflight(**kwargs)


def test_preflight_ready_event_can_launch(tmp_path):
    model, store, templates_dir = make_model(tmp_path)
    write_layout(templates_dir, 'ready.json', v2_layout('Ready'))
    event = model.create_event('Ready event')
    model.select_event(event['id'])
    model.assign_layout('ready.json')

    result = preflight_with(model)

    assert result['can_author'] is True
    assert result['can_launch'] is True
    assert result['issues'] == []
    assert result['launch_blockers'] == []
    assert result['layouts'][0]['filename'] == 'ready.json'
    assert result['layouts'][0]['ok'] is True
    assert result['layouts'][0]['captures'] == 2
    assert result['layouts'][0]['visible_photos'] == 2


def test_preflight_missing_layout_file_blocks_launch_but_not_authoring(tmp_path):
    model, _, _ = make_model(tmp_path)
    event = model.create_event('Missing layout')
    model.select_event(event['id'])
    model.assign_layout('missing.json')

    result = preflight_with(model)

    assert result['can_author'] is True
    assert result['can_launch'] is False
    assert any(issue['code'] == 'layout_missing' for issue in result['issues'])
    assert result['launch_blockers']


def test_preflight_unreadable_and_invalid_layout(tmp_path):
    model, _, templates_dir = make_model(tmp_path)
    (templates_dir / 'broken.json').write_text('{not json', encoding='utf-8')
    write_layout(templates_dir, 'invalid.json', {**v2_layout('Invalid'), 'page': {'width': 0, 'height': 1800}})
    event = model.create_event('Broken layouts')
    model.select_event(event['id'])
    model.assign_layout('broken.json')
    model.assign_layout('invalid.json')

    result = preflight_with(model)

    codes = {issue['code'] for issue in result['issues']}
    assert 'layout_unreadable' in codes
    assert 'layout_invalid' in codes
    assert result['can_launch'] is False


def test_preflight_empty_layout_and_zero_captures(tmp_path):
    model, _, templates_dir = make_model(tmp_path)
    write_layout(templates_dir, 'empty.json', v2_layout('Empty', slots=0))
    event = model.create_event('Empty layout')
    model.select_event(event['id'])
    model.assign_layout('empty.json')

    result = preflight_with(model)

    codes = {issue['code'] for issue in result['issues']}
    assert 'layout_empty' in codes
    assert result['can_launch'] is False
    assert any('photo' in blocker.lower() for blocker in result['launch_blockers'])


def test_preflight_missing_relative_artwork(tmp_path):
    model, _, templates_dir = make_model(tmp_path)
    write_layout(templates_dir, 'art.json', v2_layout('Art', background='missing-art.png'))
    event = model.create_event('Artwork')
    model.select_event(event['id'])
    model.assign_layout('art.json')

    result = preflight_with(model)

    assert any(issue['code'] == 'layout_artwork_missing' for issue in result['issues'])
    assert result['can_launch'] is False

    write_solid_png(templates_dir / 'missing-art.png')
    result_after = preflight_with(model)
    assert not any(issue['code'] == 'layout_artwork_missing' for issue in result_after['issues'])
    assert result_after['can_launch'] is True


def test_preflight_camera_absence_blocks_launch_only(tmp_path):
    model, _, templates_dir = make_model(tmp_path)
    write_layout(templates_dir, 'ready.json', v2_layout('Ready'))
    event = model.create_event('Camera missing')
    model.select_event(event['id'])
    model.assign_layout('ready.json')

    result = preflight_with(
        model,
        camera_status={'available': False, 'message': 'Sony camera not connected'},
    )

    assert result['can_author'] is True
    assert result['can_launch'] is False
    camera_issue = next(issue for issue in result['issues'] if issue['code'] == 'camera_unavailable')
    assert camera_issue['blocks_launch'] is True
    assert camera_issue['blocks_authoring'] is False
    assert 'Sony camera not connected' in camera_issue['message']
    assert any('Sony camera not connected' in blocker for blocker in result['launch_blockers'])


def test_preflight_storage_low_blocks_launch(tmp_path):
    model, _, templates_dir = make_model(tmp_path)
    write_layout(templates_dir, 'ready.json', v2_layout('Ready'))
    event = model.create_event('Storage')
    model.select_event(event['id'])
    model.assign_layout('ready.json')

    result = preflight_with(model, storage_status={'ok': False, 'free_gb': 0.1, 'message': 'Only 0.1 GB free'})

    assert result['can_launch'] is False
    assert any(issue['code'] == 'storage_low' for issue in result['issues'])


def test_preflight_printer_is_optional_warning_only(tmp_path):
    model, _, templates_dir = make_model(tmp_path)
    write_layout(templates_dir, 'ready.json', v2_layout('Ready'))
    event = model.create_event('Printing')
    model.select_event(event['id'])
    model.assign_layout('ready.json')
    model.set_print_enabled(True)

    result = preflight_with(model, printer_status={'available': False, 'message': 'No printer configured'})

    assert result['can_launch'] is True
    printer_issue = next(issue for issue in result['issues'] if issue['code'] == 'printer_unavailable')
    assert printer_issue['severity'] == 'warning'
    assert printer_issue['blocks_launch'] is False


def test_preflight_without_assigned_layout_blocks_launch(tmp_path):
    model, _, _ = make_model(tmp_path)
    event = model.create_event('No layouts')
    model.select_event(event['id'])

    result = preflight_with(model)

    assert result['can_author'] is True
    assert result['can_launch'] is False
    assert any(issue['code'] == 'no_layouts' for issue in result['issues'])


# ---------------------------------------------------------------------------
# session safety / atomic saves
# ---------------------------------------------------------------------------

def test_change_blocked_reason_for_running_session():
    class FakeSession:
        status = 'active'

    assert 'running' in EventEditorModel.change_blocked_reason({'status': 'active'}).lower()
    assert 'running' in EventEditorModel.change_blocked_reason(FakeSession()).lower()
    assert EventEditorModel.change_blocked_reason(None) is None
    assert EventEditorModel.change_blocked_reason({'status': 'completed'}) is None
    assert EventEditorModel.change_blocked_reason({'status': 'abandoned'}) is None


def test_model_blocks_save_and_activate_while_session_running(tmp_path):
    model, store, _ = make_model(tmp_path)
    event = model.create_event('Busy')
    model.select_event(event['id'])
    model.set_timing(countdown_first=3)
    running_session = {'status': 'active'}

    with pytest.raises(EventEditorError):
        model.save(active_session=running_session)
    with pytest.raises(EventEditorError):
        model.activate_event(event['id'], active_session=running_session)

    assert store.get_event(event['id'])['settings']['countdown_first'] == 5
    assert store.get_active_event_id() is None


def test_failed_save_leaves_previous_document_and_draft_intact(tmp_path, monkeypatch):
    model, store, _ = make_model(tmp_path)
    event = model.create_event('Atomic')
    model.select_event(event['id'])
    event_path = store.root / event['id'] / 'event.json'
    before_bytes = event_path.read_bytes()
    before_event = store.get_event(event['id'])

    model.set_timing(countdown_next=11)

    def exploding_save(_event):
        raise RuntimeError('disk full')

    monkeypatch.setattr(store, 'save_event', exploding_save)
    with pytest.raises(EventEditorError):
        model.save()

    assert event_path.read_bytes() == before_bytes
    assert store.get_event(event['id']) == before_event
    assert model.draft['settings']['countdown_next'] == 11
    assert model.dirty is True

    monkeypatch.undo()
    saved = model.save()
    assert saved['settings']['countdown_next'] == 11
    assert model.dirty is False


def test_status_summary_for_packaged_check(tmp_path):
    model, _, templates_dir = make_model(tmp_path)
    write_layout(templates_dir, 'ready.json', v2_layout('Ready'))
    event = model.create_event('Summary')
    model.select_event(event['id'])
    model.assign_layout('ready.json')
    model.save()

    summary = model.status_summary()
    assert summary['event_id'] == event['id']
    assert summary['name'] == 'Summary'
    assert summary['dirty'] is False
    assert summary['templates'] == ['ready.json']
    assert summary['timing']['countdown_first'] == 5
    assert summary['layout_readiness'][0]['ok'] is True


def test_scripted_model_check_hook(tmp_path):
    model, _, templates_dir = make_model(tmp_path)
    write_layout(templates_dir, 'ready.json', v2_layout('Ready'))
    result = model.scripted_check()
    assert result['ok'] is True
    assert result['steps']['create'] is True
    assert result['steps']['save'] is True
    assert result['steps']['preflight'] is True


# ---------------------------------------------------------------------------
# real Kivy widget smoke check (opt-in; needs a working desktop window)
# ---------------------------------------------------------------------------

def test_event_editor_screen_scripted_check_with_real_widgets(tmp_path, monkeypatch):
    """Instantiate the real Kivy screen and run its packaged-check hook.

    Opt-in (``PHOTOBOOTH_KIVY_WIDGET_TESTS=1``) because it creates a desktop
    window; the regular suite stays headless/fast. Skipped honestly when Kivy
    cannot create a window on this host.
    """
    import os

    if os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1':
        pytest.skip('set PHOTOBOOTH_KIVY_WIDGET_TESTS=1 to run the real Kivy widget check')

    monkeypatch.setenv('KIVY_NO_FILELOG', '1')
    monkeypatch.setenv('KIVY_NO_ARGS', '1')
    templates_dir = Path(tmp_path) / 'templates'
    templates_dir.mkdir(parents=True, exist_ok=True)
    write_layout(templates_dir, 'widget.json', v2_layout('Widget layout'))
    store = EventStore(Path(tmp_path) / 'events')

    try:
        from libs.event_editor import EventEditorScreen
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f'Kivy screen import unavailable: {exc}')

    class FakeApp:
        event_store = store

        def __init__(self):
            self.last_transition = None

        def transition_to(self, name, **kwargs):
            self.last_transition = name

    try:
        screen = EventEditorScreen(FakeApp(), templates_dir=templates_dir)
    except Exception as exc:  # pragma: no cover - headless host dependent
        pytest.skip(f'Kivy window unavailable: {exc}')

    try:
        result = screen.scripted_check()
    finally:
        screen.on_exit()

    assert result['ok'] is True, result
    assert result['steps'] == {
        'model': True,
        'refresh': True,
        'form_load': True,
        'form_apply': True,
        'preflight': True,
        'summary': True,
    }
    assert result['summary']['templates'] == ['widget.json']


# ---------------------------------------------------------------------------
# layered v3 layouts (available once libs.layout_document ships)
# ---------------------------------------------------------------------------

def v3_layout(name='V3 layout', photos=2, visible=True, assets=None, extra_layers=None):
    layers = []
    for index in range(photos):
        layers.append({
            'id': f'{index + 1:032x}',
            'type': 'photo',
            'name': f'Photo {index + 1}',
            'x': 10,
            'y': 10 + index * 200,
            'width': 580,
            'height': 180,
            'rotation': 0,
            'opacity': 1,
            'visible': visible,
            'locked': False,
            'source': index,
            'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0},
        })
    layers.extend(extra_layers or [])
    return {
        'schema_version': 3,
        'id': 'a' * 32,
        'name': name,
        'description': '',
        'page': {'width': 600, 'height': 1800, 'dpi': 300},
        'print_options': {
            'print_params': {},
            'duplicate_horizontal': False,
            'duplicate_vertical': False,
        },
        'assets': dict(assets or {}),
        'layers': layers,
    }


def test_preflight_layered_v3_layout_ready(tmp_path):
    pytest.importorskip('libs.layout_document')
    model, _, templates_dir = make_model(tmp_path)
    write_layout(templates_dir, 'v3.json', v3_layout())
    event = model.create_event('V3 event')
    model.select_event(event['id'])
    model.assign_layout('v3.json')

    result = preflight_with(model)

    assert result['can_launch'] is True, result['issues']
    layout = result['layouts'][0]
    assert layout['version'] == 3
    assert layout['captures'] == 2
    assert layout['visible_photos'] == 2
    assert layout['ok'] is True


def test_preflight_layered_v3_hidden_photos_block_launch(tmp_path):
    pytest.importorskip('libs.layout_document')
    model, _, templates_dir = make_model(tmp_path)
    write_layout(templates_dir, 'hidden.json', v3_layout(visible=False))
    event = model.create_event('Hidden layers')
    model.select_event(event['id'])
    model.assign_layout('hidden.json')

    result = preflight_with(model)

    assert result['can_launch'] is False
    assert any(issue['code'] == 'layout_empty' for issue in result['issues'])


def test_preflight_layered_v3_empty_document(tmp_path):
    pytest.importorskip('libs.layout_document')
    model, _, templates_dir = make_model(tmp_path)
    write_layout(templates_dir, 'empty-v3.json', v3_layout(photos=0))
    event = model.create_event('Empty v3')
    model.select_event(event['id'])
    model.assign_layout('empty-v3.json')

    result = preflight_with(model)

    codes = {issue['code'] for issue in result['issues']}
    assert 'layout_empty' in codes
    assert 'layout_zero_captures' in codes
    assert result['can_launch'] is False


def test_preflight_layered_v3_missing_referenced_artwork(tmp_path):
    pytest.importorskip('libs.layout_document')
    model, _, templates_dir = make_model(tmp_path)
    assets = {'deadbeefdeadbeef': {'kind': 'reference', 'filename': 'missing-logo.png'}}
    image_layer = {
        'id': 'f' * 32,
        'type': 'image',
        'name': 'Logo',
        'x': 10,
        'y': 1500,
        'width': 200,
        'height': 200,
        'rotation': 0,
        'opacity': 1,
        'visible': True,
        'locked': False,
        'asset': 'deadbeefdeadbeef',
        'fit': 'contain',
    }
    write_layout(templates_dir, 'v3-art.json', v3_layout(assets=assets, extra_layers=[image_layer]))
    event = model.create_event('V3 artwork')
    model.select_event(event['id'])
    model.assign_layout('v3-art.json')

    result = preflight_with(model)

    assert any(issue['code'] == 'layout_artwork_missing' for issue in result['issues'])
    assert result['can_launch'] is False


# ---------------------------------------------------------------------------
# audit #2/#3 regressions: Edit Layout target + pending event form edits
# ---------------------------------------------------------------------------

def test_resolve_edit_layout_target_handles_missing_layouts():
    from libs.event_editor import resolve_edit_layout_target

    assert resolve_edit_layout_target({'settings': {'templates': []}}, None) == (None, None)
    assert resolve_edit_layout_target({'settings': {}}, None) == (None, None)
    assert resolve_edit_layout_target({'settings': {'templates': None}}, None) == (None, None)
    assert resolve_edit_layout_target(None, None) == (
        None, 'Select or create an event before editing its layout.')
    assert resolve_edit_layout_target(
        {'settings': {'templates': ['one.json', 'two.json']}}, None) == ('one.json', None)
    assert resolve_edit_layout_target(
        {'settings': {'templates': ['one.json']}}, 'two.json') == ('two.json', None)
    # A malformed templates value must not raise (the audited crash path).
    assert resolve_edit_layout_target({'settings': {'templates': 'not-a-list'}}, None) == (None, None)


def _require_widget_checks():
    import os

    if os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1':
        pytest.skip('set PHOTOBOOTH_KIVY_WIDGET_TESTS=1 to run the real Kivy widget checks')
    os.environ.setdefault('KIVY_NO_FILELOG', '1')
    os.environ.setdefault('KIVY_NO_ARGS', '1')


def make_event_screen(tmp_path, layouts=('one.json',), event_name='Widget event',
                      templates=('one.json',)):
    """Create a real EventEditorScreen over a disposable EventStore/templates dir."""
    _require_widget_checks()
    templates_dir = Path(tmp_path) / 'templates'
    templates_dir.mkdir(parents=True, exist_ok=True)
    for filename in layouts:
        write_layout(templates_dir, filename, v2_layout(filename))
    store = EventStore(Path(tmp_path) / 'events')
    event = store.create_event(event_name, settings={'templates': list(templates)})

    from libs.event_editor import EventEditorScreen

    class FakeApp:
        def __init__(self):
            self.event_store = store
            self.last_transition = None
            self.active_session = None

        def transition_to(self, name, **kwargs):
            self.last_transition = name

    app = FakeApp()
    screen = EventEditorScreen(app, templates_dir=templates_dir)
    screen.model.select_event(event['id'])
    screen._refresh_all()
    return screen, store, event, templates_dir


def test_edit_layout_without_assigned_layout_does_not_crash(tmp_path):
    _require_widget_checks()
    templates_dir = Path(tmp_path) / 'templates'
    templates_dir.mkdir(parents=True, exist_ok=True)
    store = EventStore(Path(tmp_path) / 'events')
    event = store.create_event('New event without layout', settings={'templates': []})

    from libs.event_editor import EventEditorScreen

    class FakeApp:
        def __init__(self):
            self.event_store = store
            self.last_transition = None

        def transition_to(self, name, **kwargs):
            self.last_transition = name

    screen = EventEditorScreen(FakeApp(), templates_dir=templates_dir)
    calls = []
    screen.edit_layout_callback = lambda filename: calls.append(filename)
    try:
        screen.model.select_event(event['id'])
        screen._refresh_all()
        screen.on_edit_layout()  # audited AttributeError path
    finally:
        screen.on_exit()

    assert calls == [None], 'a new event with no layout must request a blank editor'
    assert 'new layout' in screen.status_label.text.lower()
    assert 'not configured' not in screen.status_label.text.lower()


def test_edit_layout_preserves_pending_timing_and_branding(tmp_path):
    screen, store, event, _ = make_event_screen(tmp_path)
    calls = []
    screen.edit_layout_callback = lambda filename: calls.append(filename)
    try:
        screen.timing_inputs['countdown_first'].text = '11'
        screen.branding_inputs['title'].text = 'Pending title'
        assert screen.has_unsaved_changes() is True

        screen.on_edit_layout()

        assert calls == ['one.json']
        assert screen.model.draft['settings']['countdown_first'] == 11
        assert screen.model.draft['branding']['title'] == 'Pending title'
        assert screen.model.dirty is True

        # Simulate the layout-editor round trip (screen exit -> re-entry).
        screen.on_exit()
        screen.on_entry()

        assert screen.timing_inputs['countdown_first'].text == '11'
        assert screen.branding_inputs['title'].text == 'Pending title'
        assert screen.model.draft['settings']['countdown_first'] == 11
        assert screen.has_unsaved_changes() is True
    finally:
        screen.on_exit()


def test_edit_layout_invalid_field_blocks_navigation_without_data_loss(tmp_path):
    screen, store, event, _ = make_event_screen(tmp_path)
    calls = []
    screen.edit_layout_callback = lambda filename: calls.append(filename)
    try:
        before = copy.deepcopy(screen.model.draft)
        screen.timing_inputs['countdown_first'].text = 'not-a-number'

        screen.on_edit_layout()

        assert calls == [], 'invalid pending input must not navigate away'
        assert 'whole number' in screen.status_label.text.lower()
        assert screen.model.draft == before
        assert screen.timing_inputs['countdown_first'].text == 'not-a-number'
        assert store.get_event(event['id']) == before
    finally:
        screen.on_exit()


def test_rename_persists_pending_settings_without_loss(tmp_path):
    screen, store, event, _ = make_event_screen(tmp_path)
    try:
        screen.timing_inputs['countdown_first'].text = '11'
        screen.branding_inputs['title'].text = 'Pending title'
        screen.name_input.text = 'Renamed widget event'

        screen.on_rename_event()

        stored = store.get_event(event['id'])
        assert stored['name'] == 'Renamed widget event'
        assert stored['settings']['countdown_first'] == 11
        assert stored['branding']['title'] == 'Pending title'
        assert screen.model.dirty is False
    finally:
        screen.on_exit()


def test_duplicate_persists_pending_settings_in_the_copy(tmp_path):
    screen, store, event, _ = make_event_screen(tmp_path)
    try:
        screen.timing_inputs['countdown_first'].text = '11'
        screen.branding_inputs['title'].text = 'Pending title'

        screen.on_duplicate_event()

        duplicate_id = screen.model.current_event_id
        assert duplicate_id != event['id']
        duplicate = store.get_event(duplicate_id)
        assert duplicate['settings']['countdown_first'] == 11
        assert duplicate['branding']['title'] == 'Pending title'
        assert store.get_event(event['id'])['settings']['countdown_first'] == 11
    finally:
        screen.on_exit()


def test_new_event_with_dirty_form_requires_confirmation(tmp_path):
    screen, store, event, _ = make_event_screen(tmp_path)
    try:
        screen.timing_inputs['countdown_first'].text = '11'
        before_events = len(store.list_events())

        screen.on_new_event()

        assert len(store.list_events()) == before_events, 'dirty form must not silently create a new event'
        assert screen._overlays, 'the existing unsaved-change confirmation should be shown'
        assert screen.model.draft['settings']['countdown_first'] == 11
    finally:
        screen.on_exit()


# ---------------------------------------------------------------------------
# External frame assignment reconciliation (frame editor Save & use)
# ---------------------------------------------------------------------------

def _two_events(tmp_path):
    model, store, templates = make_model(tmp_path)
    first = store.create_event('Gala One')
    second = store.create_event('Gala Two')
    store.set_active_event_id(first['id'])
    write_layout(templates, 'frame-a.json', v2_layout(name='Frame A'))
    write_layout(templates, 'frame-b.json', v2_layout(name='Frame B'))
    return model, store, templates, first, second


def test_reconcile_layout_assignment_keeps_open_draft_pending_fields(tmp_path):
    model, store, _templates, first, _second = _two_events(tmp_path)
    model.select_event(first['id'])
    model.set_timing(countdown_first=11)
    model.set_branding(title='Draft Title')
    assert model.dirty is True

    result = model.reconcile_layout_assignment(first['id'], 'frame-a.json')
    assert result['draft_updated'] is True
    assert result['event_name'] == 'Gala One'
    # Assignment is in the draft AND in the stored event.
    assert 'frame-a.json' in model.draft['settings']['templates']
    stored = store.get_event(first['id'])
    assert 'frame-a.json' in stored['settings']['templates']
    # Unrelated pending draft fields survived; the stored event keeps the old
    # values until the operator saves the draft.
    assert model.draft['settings']['countdown_first'] == 11
    assert model.draft['branding']['title'] == 'Draft Title'
    assert effective_timing(stored['settings'])['countdown_first'] == 5
    assert model.dirty is True  # unrelated pending edits still unsaved

    assert model.save() is not None
    saved = store.get_event(first['id'])
    assert saved['settings']['countdown_first'] == 11
    assert saved['branding']['title'] == 'Draft Title'
    assert 'frame-a.json' in saved['settings']['templates']
    assert model.dirty is False


def test_reconcile_layout_assignment_can_target_another_event(tmp_path):
    model, store, _templates, first, second = _two_events(tmp_path)
    model.select_event(first['id'])
    model.set_timing(countdown_first=9)
    draft_before = copy.deepcopy(model.draft)
    baseline_before = copy.deepcopy(model.baseline)

    result = model.reconcile_layout_assignment(second['id'], 'frame-b.json')
    assert result['draft_updated'] is False
    assert 'frame-b.json' in store.get_event(second['id'])['settings']['templates']
    assert 'frame-b.json' not in store.get_event(first['id'])['settings']['templates']
    # The open draft for the other event is completely untouched.
    assert model.draft == draft_before
    assert model.baseline == baseline_before


def test_reconcile_assignment_is_clean_when_draft_has_no_other_edits(tmp_path):
    model, _store, _templates, first, _second = _two_events(tmp_path)
    model.select_event(first['id'])
    assert model.dirty is False
    model.reconcile_layout_assignment(first['id'], 'frame-a.json')
    assert model.dirty is False
    assert model.draft['settings']['templates'] == ['frame-a.json']


def test_older_draft_save_does_not_revert_external_assignment(tmp_path):
    model, store, _templates, first, _second = _two_events(tmp_path)
    model.select_event(first['id'])
    model.set_timing(countdown_first=12)
    assert model.dirty is True
    # Frame editor / another operator path assigns a frame to the stored event
    # while this older draft is still open (no reconciliation call on this model).
    other = EventEditorModel(event_store=store, templates_dir=model.templates_dir)
    other.reconcile_layout_assignment(first['id'], 'frame-a.json')
    assert 'frame-a.json' in store.get_event(first['id'])['settings']['templates']

    model.save()
    saved = store.get_event(first['id'])
    assert 'frame-a.json' in saved['settings']['templates']
    assert saved['settings']['countdown_first'] == 12


def test_reconcile_preserves_pending_assignment_adds_and_removals(tmp_path):
    model, store, _templates, first, _second = _two_events(tmp_path)
    # Saved event already has frame-a; operator drafts its removal plus frame-b.
    other = EventEditorModel(event_store=store, templates_dir=model.templates_dir)
    other.reconcile_layout_assignment(first['id'], 'frame-a.json')
    model.select_event(first['id'])
    model.unassign_layout('frame-a.json')
    model.assign_layout('frame-b.json')
    assert model.draft['settings']['templates'] == ['frame-b.json']

    model.reconcile_layout_assignment(first['id'], 'frame-b.json')
    # Draft removals stay removed; the explicit target and pending add survive.
    assert model.draft['settings']['templates'] == ['frame-b.json']
    assert 'frame-a.json' in store.get_event(first['id'])['settings']['templates']

    model.save()
    saved = store.get_event(first['id'])
    assert saved['settings']['templates'] == ['frame-b.json']


def test_reconcile_rejects_invalid_filename_and_missing_event(tmp_path):
    model, _store, _templates, first, _second = _two_events(tmp_path)
    model.select_event(first['id'])
    with pytest.raises(EventEditorError):
        model.reconcile_layout_assignment(first['id'], '../escape.json')
    with pytest.raises(EventEditorError):
        model.reconcile_layout_assignment('missing-event-id', 'frame-a.json')
    assert model.draft['settings']['templates'] == []
