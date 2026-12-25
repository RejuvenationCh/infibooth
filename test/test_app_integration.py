import os

import pytest

import photoboothapp
from photoboothapp import PhotoboothApp


class FakeFormat:
    def __init__(self, filename, photos=2):
        self._template_path = os.path.join('templates', filename)
        self._photos = photos

    def get_filename(self):
        return os.path.basename(self._template_path)

    def get_photos_required(self):
        return self._photos

    def get_aspect_ratio(self):
        return 1.0


class FakeI18n:
    def t(self, key, default=None, **kwargs):
        return default if default is not None else key


def make_app(**attrs):
    app = PhotoboothApp.__new__(PhotoboothApp)
    app.i18n = FakeI18n()
    app._capture_serial = 0
    app._active_session = None
    app._session_tmp_directory = None
    app._share_state = None
    for key, value in attrs.items():
        setattr(app, key, value)
    return app


def test_available_formats_default_to_all_templates():
    app = make_app(
        print_formats=[FakeFormat('strip.json'), FakeFormat('fullpage.json')],
        active_event=None,
    )
    assert app.get_available_format_indices() == [0, 1]


def test_available_formats_follow_event_whitelist():
    app = make_app(
        print_formats=[FakeFormat('strip.json'), FakeFormat('fullpage.json'), FakeFormat('grid.json')],
        active_event={'settings': {'templates': ['fullpage.json', 'grid.json']}},
    )
    assert app.get_available_format_indices() == [1, 2]


def test_available_formats_fall_back_when_event_templates_are_missing():
    app = make_app(
        print_formats=[FakeFormat('strip.json')],
        active_event={'settings': {'templates': ['removed.json']}},
    )
    assert app.get_available_format_indices() == [0]


def test_event_branding_reads_snapshot_values():
    app = make_app(active_event={'branding': {'title': 'Winter Gala', 'subtitle': 'Photo Booth'}})
    branding = app.get_event_branding()
    assert branding['title'] == 'Winter Gala'
    assert branding['subtitle'] == 'Photo Booth'


def test_event_branding_defaults_are_empty():
    app = make_app(active_event={})
    branding = app.get_event_branding()
    assert branding['title'] is None
    assert branding['subtitle'] is None


def test_save_reconnect_retains_unsafe_owner(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from libs.camera_settings import CameraSettings
    monkeypatch.setenv('PHOTOBOOTH_DATA_ROOT', str(tmp_path))
    owner = SimpleNamespace(close=lambda: None, restart_required=True)
    app = make_app(devices=owner)
    builds = []
    app._build_devices = lambda: builds.append(True)
    ok, message = app.apply_camera_settings(CameraSettings(backend='gphoto2'))
    assert not ok and 'restart' in message
    assert app.devices is owner and not builds


def test_share_state_is_honest_when_unconfigured():
    app = make_app(_share_state=None)
    state = app.get_share_state()
    assert state['url'] is None
    assert state['kind'] == 'unconfigured'


def test_share_state_returns_last_computed_state():
    app = make_app(_share_state={'url': 'http://10.0.0.5:5000/s/token', 'kind': 'local', 'session_id': 'abc'})
    assert app.get_share_state()['kind'] == 'local'


def test_failed_construction_latches_restart(monkeypatch):
    calls = []
    def fail(**kwargs):
        calls.append(True)
        raise photoboothapp.CameraReleaseError('unsafe release')
    monkeypatch.setattr(photoboothapp, 'DeviceUtils', fail)
    app = make_app(PRINTER=None, CALIBRATION=None, _dslr_liveview_params={}, _dslr_capture_params={})
    for _ in range(2):
        with pytest.raises(photoboothapp.CameraReleaseError):
            app._build_devices()
    assert calls == [True]


def test_build_devices_forwards_camera_settings(monkeypatch):
    sentinel = object()
    captured = {}

    class FakeDeviceUtils:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(photoboothapp, 'DeviceUtils', FakeDeviceUtils)
    app = make_app(
        PRINTER=None,
        CALIBRATION=None,
        _dslr_liveview_params={'ISO': '100'},
        _dslr_capture_params={'ISO': '200'},
        _camera_settings=sentinel,
    )
    app._build_devices()

    assert captured['camera_settings'] is sentinel
    assert captured['printer_name'] is None
    assert captured['dslr_liveview_params'] == {'ISO': '100'}
    assert captured['dslr_capture_params'] == {'ISO': '200'}


# --- Guest session lifecycle -------------------------------------------------

import sys
import types


class FakeDevices:
    def __init__(self):
        self.captured = {}

    def get_diagnostic_status(self):
        return {'backend': 'gphoto2', 'model': 'Sony ZV-E10 (Control)', 'port': ''}

    def capture(self, output_name, aspect_ratio=None, flash_fn=None, preserve_original_path=None):
        self.captured = {
            'output_name': output_name,
            'aspect_ratio': aspect_ratio,
            'flash_fn': flash_fn,
            'preserve_original_path': preserve_original_path,
        }
        os.makedirs(os.path.dirname(os.path.abspath(output_name)), exist_ok=True)
        with open(output_name, 'wb') as handle:
            handle.write(b'fake-jpeg')


class FakeSession:
    def __init__(self, session_id='a' * 32, event_id='b' * 32):
        self.id = session_id
        self.event_id = event_id
        self.generation = 0
        self.status = 'active'
        self.calls = []
        self.outputs = []
        self.output_dir = None

    def next_original_path(self, index, ext='jpg'):
        self.calls.append(('original', index))
        return os.path.join('/originals', f'{index:02d}.{ext}')

    def next_working_path(self, index, ext='jpg'):
        self.calls.append(('working', index))
        base = getattr(self, 'working_dir', '/working')
        return os.path.join(base, f'{index:02d}.{ext}')

    def add_capture(self, original, working=None, source=None, take=None):
        self.calls.append(('capture', original, working, source, take))

    def output_path(self, name):
        return os.path.join(self.output_dir, name)

    def add_output(self, kind, path):
        self.outputs.append((kind, os.fspath(path)))

    def complete(self):
        self.status = 'completed'
        self.calls.append(('complete',))

    def abandon(self):
        self.status = 'abandoned'
        self.calls.append(('abandon',))

    def guard(self, generation):
        if generation != self.generation or self.status != 'active':
            raise RuntimeError('stale session generation')


class FakeSessionStore:
    def __init__(self, session=None):
        self.session = session or FakeSession()
        self.starts = []

    def start(self, event, format_name, device):
        self.starts.append({'event': event, 'format': format_name, 'device': device})
        return self.session


class FakeGuestAccess:
    def __init__(self, token='guest-token-123456'):
        self.token = token
        self.created = []
        self.revoked = []

    def create(self, session_id, event_id, ttl_seconds=86400):
        self.created.append((session_id, event_id, ttl_seconds))
        return self.token

    def revoke(self, token):
        self.revoked.append(token)


class FakeStats:
    def __init__(self):
        self.tracked = []
        self.events = []

    def track_photo_taken(self, session_id=None):
        self.tracked.append(session_id)

    def track_event(self, event_type):
        self.events.append(event_type)


def fake_sharing_module(monkeypatch, base, kind):
    module = types.ModuleType('libs.sharing')
    module.resolve_share_base = lambda port, mode, configured: base
    module.classify_share_url = lambda url: kind
    module.session_share_url = lambda base_url, token: f'{base_url}/s/{token}'
    monkeypatch.setitem(sys.modules, 'libs.sharing', module)
    return module


def _session_app(tmp_path, store, **attrs):
    defaults = dict(
        print_formats=[FakeFormat('strip.json', photos=1)],
        session_store=store,
        tmp_directory=os.path.join(str(tmp_path), 'tmp'),
        devices=FakeDevices(),
    )
    defaults.update(attrs)
    app = make_app(**defaults)
    os.makedirs(app.tmp_directory)
    app.ensure_disk_space_or_maintenance = lambda: True
    app._log_disk_space = lambda context: None
    return app


def test_start_session_snapshots_event_and_isolates_tmp(tmp_path):
    event = {
        'id': 'e' * 32,
        'settings': {'templates': ['strip.json'], 'countdown': 3, 'filters': True, 'share_enabled': False},
    }
    store = FakeSessionStore()
    app = _session_app(
        tmp_path, store,
        active_event=event, COUNTDOWN=5, FILTERS=False, SHARE=True, _camera_settings=None,
    )

    session = app.start_session(0)

    assert session is store.session
    assert store.starts[0]['event'] is event
    assert store.starts[0]['format'] == 'strip.json'
    assert store.starts[0]['device']['backend'] == 'gphoto2'
    assert app.COUNTDOWN == 3
    assert app.FILTERS is True
    assert app.SHARE is False
    assert app._capture_serial == 0
    assert app._session_tmp_directory == os.path.join(app.tmp_directory, 'session_' + 'a' * 8)
    assert os.path.isdir(app._session_tmp_directory)


def test_start_session_without_store_is_legacy_noop(tmp_path):
    app = _session_app(tmp_path, store=None, active_event={'id': 'e' * 32})
    assert app.start_session(0) is None
    assert app._active_session is None


def test_trigger_shot_preserves_original_and_increments_serial(tmp_path):
    session = FakeSession()
    session.working_dir = str(tmp_path / 'working')
    os.makedirs(session.working_dir)
    app = _session_app(tmp_path, FakeSessionStore(), _active_session=session, ringled=None)
    app._session_tmp_directory = os.path.join(app.tmp_directory, 'session_aaaaaaaa')
    os.makedirs(app._session_tmp_directory)
    captured_targets = []

    def run_now(kind, target, *args, **kwargs):
        captured_targets.append((kind, target, args, kwargs))
        target(*args, **kwargs)

    app._start_background_process = run_now

    app.trigger_shot(0, 0)

    assert session.calls[0] == ('original', 0)
    assert app.devices.captured['preserve_original_path'] == os.path.join('/originals', '00.jpg')
    assert app.devices.captured['output_name'].endswith('capture-0.jpg')
    assert app._capture_serial == 1


def test_stale_capture_generation_never_reaches_camera(tmp_path):
    session = FakeSession()
    session.generation = 4
    app = _session_app(tmp_path, FakeSessionStore(), _active_session=session)

    with pytest.raises(RuntimeError):
        app._capture_shot(session, 3, 0, '/tmp/out.jpg', 1.0, None, '/tmp/orig.jpg')

    assert app.devices.captured == {}


def test_same_second_legacy_saves_keep_both_collages(tmp_path, monkeypatch):
    from datetime import datetime
    from PIL import Image
    class FixedTime(datetime):
        @classmethod
        def now(cls):
            return cls(2026, 12, 24, 10, 0, 0)
    monkeypatch.setattr(photoboothapp, 'datetime', FixedTime)
    app = _session_app(tmp_path, FakeSessionStore(), save_directory=str(tmp_path / 'save'),
                       stats_store=FakeStats())
    for value in (10, 200):
        Image.new('L', (16, 16), value).save(os.path.join(app.tmp_directory, 'collage.jpg'))
        app.save_collage()
    from pathlib import Path
    files = sorted(Path(app.save_directory).glob('*/collage.jpg'))
    assert [Image.open(path).getpixel((0, 0)) for path in files] == [10, 200]


def test_save_collage_completes_session_and_builds_local_share(tmp_path, monkeypatch):
    fake_sharing_module(monkeypatch, 'http://192.168.1.25:5050', 'local')
    guest_access = FakeGuestAccess()
    session = FakeSession()
    session.output_dir = os.path.join(str(tmp_path), 'session-out')
    os.makedirs(session.output_dir)
    app = _session_app(
        tmp_path, FakeSessionStore(session),
        save_directory=os.path.join(str(tmp_path), 'save'),
        stats_store=FakeStats(),
        _active_session=session,
        guest_access=guest_access,
        SHARE=True,
        WEB_PORT=5050,
        SHARING_MODE='auto',
        SHARE_BASE_URL=None,
        TOKEN_TTL_HOURS=12,
        last_saved_session_directory=None,
    )
    os.makedirs(app.save_directory)
    tmp_session = os.path.join(app.tmp_directory, 'session_aaaaaaaa')
    os.makedirs(tmp_session)
    from PIL import Image
    Image.new('RGB', (16, 16)).save(os.path.join(tmp_session, 'collage.jpg'))
    with open(os.path.join(tmp_session, 'capture-0.jpg'), 'wb') as handle:
        handle.write(b'capture-bytes')
    app._session_tmp_directory = tmp_session

    app.save_collage()

    assert session.status == 'completed'
    assert session.outputs[0][0] == 'collage'
    assert session.outputs[0][1].endswith('collage.jpg')
    assert guest_access.created[0][0] == session.id
    assert guest_access.created[0][2] == 12 * 3600
    state = app.get_share_state()
    assert state['kind'] == 'local'
    assert state['url'] == 'http://192.168.1.25:5050/s/guest-token-123456'
    assert os.path.isfile(os.path.join(app.last_saved_session_directory, 'collage.jpg'))
    assert app.stats_store.tracked
    assert app._active_session is None
    assert not os.path.exists(tmp_session)


def test_save_collage_without_usable_lan_reports_unconfigured(tmp_path, monkeypatch):
    fake_sharing_module(monkeypatch, None, 'unconfigured')
    session = FakeSession()
    session.output_dir = os.path.join(str(tmp_path), 'session-out')
    os.makedirs(session.output_dir)
    app = _session_app(
        tmp_path, FakeSessionStore(session),
        save_directory=os.path.join(str(tmp_path), 'save'),
        stats_store=FakeStats(),
        _active_session=session,
        guest_access=FakeGuestAccess(),
        SHARE=True,
        WEB_PORT=5000,
        SHARING_MODE='lan',
        SHARE_BASE_URL=None,
    )
    os.makedirs(app.save_directory)
    tmp_session = os.path.join(app.tmp_directory, 'session_aaaaaaaa')
    os.makedirs(tmp_session)
    from PIL import Image
    Image.new('RGB', (16, 16)).save(os.path.join(tmp_session, 'collage.jpg'))
    app._session_tmp_directory = tmp_session

    app.save_collage()

    state = app.get_share_state()
    assert state['url'] is None
    assert state['kind'] == 'unconfigured'
    assert state['reason']


def test_retake_revokes_old_token_and_starts_fresh_session(tmp_path, monkeypatch):
    fake_sharing_module(monkeypatch, 'http://10.0.0.5:5000', 'local')
    old_session = FakeSession()
    old_session.status = 'completed'
    store = FakeSessionStore(old_session)
    old_session.output_dir = os.path.join(str(tmp_path), 'old-out')
    guest_access = FakeGuestAccess()
    app = _session_app(
        tmp_path, store,
        active_event={'id': 'e' * 32, 'settings': {'templates': ['strip.json']}},
        _active_session=old_session,
        _share_state={'url': 'http://10.0.0.5:5000/s/old', 'kind': 'local', 'token': 'old-token'},
        guest_access=guest_access,
    )

    new_session = app.retake_session(0)

    assert guest_access.revoked == ['old-token']
    assert new_session is old_session  # the fake store returns its single session
    assert len(store.starts) == 1
    assert app._share_state is None


def test_abandon_active_session_keeps_original_files(tmp_path):
    session = FakeSession()
    app = _session_app(tmp_path, FakeSessionStore(session), _active_session=session)
    app._session_tmp_directory = None

    app.abandon_active_session()

    assert session.status == 'abandoned'
    assert app._active_session is None


# --- Event store wiring ------------------------------------------------------

from libs.events import EventStore


def _event_app(tmp_path, **attrs):
    defaults = dict(
        print_formats=[FakeFormat('strip.json', photos=4), FakeFormat('fullpage.json', photos=1)],
        EVENTS_DIRECTORY=os.path.join(str(tmp_path), 'events'),
        COUNTDOWN=7,
        FILTERS=True,
        SHARE=True,
        PRINTER=None,
        PUBLIC_GALLERY=False,
        ACTIVE_EVENT_OVERRIDE=None,
        active_event=None,
        event_store=None,
        session_store=None,
        guest_access=None,
        delivery_outbox=None,
        delivery_worker=None,
        WEB_PORT=5000,
        SHARING_MODE='auto',
        SHARE_BASE_URL=None,
        WHATSAPP_ENABLED=True,
        EMAIL_ENABLED=False,
        EMAIL_SETTINGS={},
        PUBLIC_UPLOAD_SETTINGS={},
    )
    defaults.update(attrs)
    return make_app(**defaults)


def test_event_store_wiring_creates_one_default_event(tmp_path):
    app = _event_app(tmp_path)
    app._init_event_session_stores(None)

    assert isinstance(app.event_store, EventStore)
    events = app.event_store.list_events()
    assert len(events) == 1
    assert events[0]['name'] == 'InfiBooth'
    assert app.active_event['id'] == events[0]['id']
    assert events[0]['settings']['templates'] == ['strip.json', 'fullpage.json']
    assert events[0]['settings']['countdown'] == 7

    # Re-running wiring must not duplicate the event.
    app._init_event_session_stores(None)
    assert len(app.event_store.list_events()) == 1


def test_refresh_active_event_picks_up_operator_selection(tmp_path):
    app = _event_app(tmp_path)
    app._init_event_session_stores(None)
    first = app.active_event
    second = app.event_store.create_event('Second Event', settings={'templates': ['fullpage.json']})

    app.event_store.set_active_event_id(second['id'])
    refreshed = app.refresh_active_event()

    assert refreshed['id'] == second['id']
    assert refreshed['id'] != first['id']


def test_active_event_override_wins(tmp_path):
    app = _event_app(tmp_path)
    app._init_event_session_stores(None)
    explicit = app.event_store.create_event('Explicit Event')
    app.ACTIVE_EVENT_OVERRIDE = explicit['id']

    refreshed = app.refresh_active_event()

    assert refreshed['id'] == explicit['id']


def test_invalid_active_event_override_is_ignored(tmp_path):
    app = _event_app(tmp_path)
    app._init_event_session_stores(None)
    app.ACTIVE_EVENT_OVERRIDE = 'f' * 32

    refreshed = app.refresh_active_event()

    assert refreshed is not None
    assert refreshed['id'] != 'f' * 32


# --- Web server injection -----------------------------------------------------

class FakeConfig:
    def get_admin_password(self):
        return 'admin'


def test_web_server_receives_stores_and_sharing_config(tmp_path, monkeypatch):
    captured = {}

    class FakeWebServer:
        def __init__(self, save_directory, **kwargs):
            captured['save_directory'] = save_directory
            captured.update(kwargs)

        def start(self):
            return True

    monkeypatch.setattr(photoboothapp, 'WebServer', FakeWebServer)
    events_store = object()
    sessions_store = object()
    guest_access = object()
    outbox = object()
    worker = object()
    app = _event_app(
        tmp_path,
        save_directory=os.path.join(str(tmp_path), 'save'),
        stats_store=FakeStats(),
        event_store=events_store,
        session_store=sessions_store,
        guest_access=guest_access,
        delivery_outbox=outbox,
        delivery_worker=worker,
        SHARE_BASE_URL='https://booth.example.com',
        TOKEN_TTL_HOURS=6,
        _resolved_share_base=lambda: 'https://booth.example.com',
    )

    app._init_web_server(FakeConfig())

    assert captured['port'] == 5000
    assert captured['events_store'] is events_store
    assert captured['sessions_store'] is sessions_store
    assert captured['guest_access'] is guest_access
    assert captured['outbox'] is outbox
    assert captured['delivery_worker'] is worker
    assert captured['public_gallery'] is False
    sharing = captured['sharing_config']
    assert sharing['base_url'] == 'https://booth.example.com'
    assert sharing['public_base_url'] == 'https://booth.example.com'
    assert sharing['token_ttl_seconds'] == 6 * 3600
    assert sharing['whatsapp_enabled'] is True
    assert sharing['email_enabled'] is False


def test_build_share_state_uses_real_stores_and_public_configured_url(tmp_path):
    from libs.events import EventStore
    from libs.guest_access import GuestAccessStore
    from libs.sessions import SessionStore

    events_root = tmp_path / 'events'
    event_store = EventStore(events_root)
    event = event_store.create_event('Winter Gala', branding={'title': 'Winter Gala'})
    event_store.set_active_event_id(event['id'])
    sessions = SessionStore(events_root)
    session = sessions.start(event, 'strip.json', {'backend': 'gphoto2'})
    output = session.output_path('collage.jpg')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b'rendered-collage')
    session.add_output('collage', output)
    session.complete()
    guest_access = GuestAccessStore(events_root / 'guest_tokens.json')

    app = _event_app(
        tmp_path,
        SHARE=True,
        WEB_PORT=5050,
        SHARING_MODE='lan',
        SHARE_BASE_URL='https://booth.example.com',
        TOKEN_TTL_HOURS=24,
        guest_access=guest_access,
    )
    state = app._build_share_state(session)

    assert state['kind'] == 'public'
    assert state['url'].startswith('https://booth.example.com/s/')
    record = guest_access.resolve(state['token'])
    assert record is not None
    assert record['session_id'] == session.id
    assert session.data['share']['token'] == state['token']
    # The link is scoped to this session and resolves through the durable manifest.
    resolved = sessions.find(record['session_id'])
    assert resolved.id == session.id
    assert resolved.data['outputs'][0]['kind'] == 'collage'


# --- Real web layer + delivery integration ------------------------------------

def _real_stack(tmp_path):
    from libs.events import EventStore
    from libs.guest_access import GuestAccessStore
    from libs.sessions import SessionStore

    events_root = tmp_path / 'events'
    event_store = EventStore(events_root)
    event = event_store.create_event('Gala Night', branding={'title': 'Gala Night'})
    event_store.set_active_event_id(event['id'])
    sessions = SessionStore(events_root)
    session = sessions.start(event, 'strip.json', {'backend': 'gphoto2', 'model': 'Sony ZV-E10 (Control)'})
    output = session.output_path('collage.jpg')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b'guest-collage-bytes')
    session.add_output('collage', output)
    session.complete()
    guest_access = GuestAccessStore(events_root / 'guest_tokens.json')
    return event_store, sessions, session, guest_access


def test_real_web_server_serves_only_the_token_session(tmp_path, monkeypatch):
    from libs.web_server import WebServer as RealWebServer

    class NoStartWebServer(RealWebServer):
        def start(self, *args, **kwargs):
            return True

    monkeypatch.setattr(photoboothapp, 'WebServer', NoStartWebServer)
    event_store, sessions, session, guest_access = _real_stack(tmp_path)
    save_directory = tmp_path / 'save'
    save_directory.mkdir()
    app = _event_app(
        tmp_path,
        save_directory=str(save_directory),
        stats_store=FakeStats(),
        event_store=event_store,
        session_store=sessions,
        guest_access=guest_access,
        SHARE=True,
        WEB_PORT=5099,
        SHARING_MODE='lan',
        SHARE_BASE_URL='https://booth.example.com',
        TOKEN_TTL_HOURS=24,
    )
    app._init_web_server(FakeConfig())
    token = guest_access.create(session.id, session.event_id, ttl_seconds=3600)
    client = app.web_server.app.test_client()

    page = client.get(f'/s/{token}')
    assert page.status_code == 200
    assert b'collage' in page.data or b'Gala' in page.data

    photo = client.get(f'/s/{token}/photo')
    assert photo.status_code == 200
    assert photo.data == b'guest-collage-bytes'
    assert photo.headers['Content-Type'].startswith('image/')

    download = client.get(f'/s/{token}/download')
    assert download.status_code == 200
    assert 'attachment' in download.headers['Content-Disposition'].lower()

    # Unknown or revoked tokens never expose a session.
    assert client.get('/s/unknown-token-xyz').status_code in (404, 410)
    guest_access.revoke(token)
    assert client.get(f'/s/{token}').status_code in (404, 410)


def test_init_delivery_uses_durable_outbox_across_restarts(tmp_path, monkeypatch):
    started = []

    class FakeWorker:
        def __init__(self, outbox, adapters, *, authorize):
            assert callable(authorize)
            self.outbox = outbox
            self.adapters = adapters

        def start(self):
            started.append('start')

        def stop(self):
            started.append('stop')

    monkeypatch.setattr('libs.delivery.DeliveryWorker', FakeWorker)
    app = _event_app(tmp_path, EMAIL_ENABLED=False)

    app._init_delivery(None)
    assert started == ['start']
    job = app.delivery_outbox.enqueue(
        'email', 'c' * 32, '/tmp/rendered.jpg', recipient='guest@example.com',
    )
    assert set(app.delivery_worker.adapters) == {'email', 'whatsapp', 'public_link', 'gdrive'}

    # Simulate an app restart: a new Outbox instance reloads the persisted queue.
    app._init_delivery(None)
    jobs = app.delivery_outbox.jobs()
    assert any(job['id'] == entry['id'] for entry in jobs)
    assert any(state == 'queued' for entry in jobs for state in [entry.get('state')])


def test_share_state_refreshes_stale_lan_address(monkeypatch):
    import libs.sharing

    monkeypatch.setattr(libs.sharing, 'build_lan_share_url', lambda port: 'http://10.0.0.99:5000')
    app = make_app(
        WEB_PORT=5000,
        _share_state={
            'url': 'http://10.0.0.10:5000/s/token123456789ABCDEF',
            'kind': 'local',
            'token': 'token123456789ABCDEF',
            'session_id': 'a' * 32,
        },
    )

    state = app.get_share_state()

    assert state['url'] == 'http://10.0.0.99:5000/s/token123456789ABCDEF'
    assert state['kind'] == 'local'
    assert app._share_state['url'] == state['url']


# --- Camera-review hardening (H1/M1/M2/L1/L2/L3/L4/L7) -----------------------

def test_diagnostic_status_is_safe_without_devices():
    app = make_app(
        devices=None,
        stats_store=FakeStats(),
        get_print_limit_info=lambda: {},
        PRINTER=None,
        web_server=type('W', (), {'is_running': lambda self: False})(),
        WEB_PORT=5000,
        get_disk_usage=lambda: {'free_gb': 10, 'total_gb': 100, 'used_percent': 10},
        is_disk_space_critical=lambda: False,
        _device_reconnecting=False,
        request_camera_reconnect=lambda: None,
    )

    status = app.get_diagnostic_status()

    assert status['camera_ok'] is False
    assert status['printer_ok'] is False
    assert status['web_ok'] is False


def test_reset_devices_refuses_second_owner_when_close_fails(monkeypatch):
    built = []

    def fake_build():
        built.append(1)
        return object()

    class StuckDevices:
        restart_required = False

        def close(self):
            raise RuntimeError('native close blocked')

    app = make_app(devices=StuckDevices(), _build_devices=fake_build)
    app._log_runtime_snapshot = lambda *args, **kwargs: None

    with pytest.raises(RuntimeError):
        app.reset_devices(reason='test')

    assert built == []


def test_reset_devices_refuses_second_owner_when_restart_required(monkeypatch):
    built = []

    class RestartDevices:
        restart_required = True

        def close(self):
            return None

    app = make_app(devices=RestartDevices(), _build_devices=lambda: built.append(1) or object())
    app._log_runtime_snapshot = lambda *args, **kwargs: None

    with pytest.raises(RuntimeError):
        app.reset_devices(reason='test')

    assert built == []


def test_reset_devices_rebuilds_after_clean_close(monkeypatch):
    built = []

    class CleanDevices:
        restart_required = False

        def close(self):
            return None

    app = make_app(devices=CleanDevices(), _build_devices=lambda: built.append(1) or object())
    app._log_runtime_snapshot = lambda *args, **kwargs: None

    app.reset_devices(reason='test')

    assert built == [1]
    assert app.devices is not None


def test_start_session_abandons_previous_active_session(tmp_path):
    previous = FakeSession()
    store = FakeSessionStore()
    app = _session_app(
        tmp_path, store,
        active_event={'id': 'e' * 32, 'settings': {'templates': ['strip.json']}},
        _active_session=previous,
    )

    app.start_session(0)

    assert previous.status == 'abandoned'
    assert store.starts  # a new session was started


def test_session_device_info_records_detected_port(tmp_path):
    class DevicesWithPort(FakeDevices):
        def get_diagnostic_status(self):
            return {'backend': 'gphoto2', 'model': 'Sony ZV-E10 (Control)', 'port': 'usb:001,004'}

    app = _session_app(tmp_path, FakeSessionStore(), devices=DevicesWithPort())

    info = app._session_device_info()

    assert info['port'] == 'usb:001,004'
    assert info['model'] == 'Sony ZV-E10 (Control)'


def test_request_camera_reconnect_refuses_restart_required_handle(monkeypatch):
    import threading
    import time

    built = []

    class StuckPrevious:
        restart_required = True

        def close(self):
            return None

    app = make_app(
        devices=StuckPrevious(),
        _build_devices=lambda: built.append(1) or object(),
        _device_reconnect_lock=threading.Lock(),
        _device_reconnecting=False,
        _device_reconnect_last_attempt=0,
    )

    app.request_camera_reconnect()
    deadline = time.monotonic() + 5
    while app._device_reconnecting and time.monotonic() < deadline:
        time.sleep(0.02)

    assert app._device_reconnecting is False
    assert built == []
    assert app.devices is not None


# --- Layout v2 capture-flow hooks (fallback + v2 template) -------------------

class FakeV2Format(FakeFormat):
    def __init__(self, filename, photos=6, capture_count=3, capture_aspect=None):
        super().__init__(filename, photos=photos)
        self._capture_count = capture_count
        self._capture_aspect = capture_aspect

    def get_capture_count(self):
        return self._capture_count

    def get_capture_aspect_ratio(self):
        return self._capture_aspect


def test_shots_to_take_uses_unique_capture_count():
    app = make_app(print_formats=[FakeV2Format('six_slots.json', photos=6, capture_count=3)])
    assert app.get_shots_to_take(0) == 3


def test_shots_to_take_falls_back_to_legacy_slot_count():
    app = make_app(print_formats=[FakeFormat('legacy.json', photos=3)])
    assert app.get_shots_to_take(0) == 3


def test_capture_aspect_is_none_for_v2_and_legacy_float_otherwise():
    app = make_app(
        print_formats=[
            FakeV2Format('v2.json', capture_aspect=None),
            FakeFormat('legacy.json'),
        ],
    )
    assert app.get_format_aspect_ratio(0) is None
    assert app.get_format_aspect_ratio(1) == 1.0


def test_headless_self_test_passes_in_development(tmp_path):
    """`photoboothapp.py --self-test` is the packaged-app verification entry point."""
    import os
    import subprocess
    import sys

    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, PHOTOBOOTH_DATA_ROOT=str(tmp_path))
    env.pop('KIVY_NO_ARGS', None)
    result = subprocess.run(
        [sys.executable, os.path.join(project_root, 'photoboothapp.py'), '--self-test'],
        cwd=project_root, env=env, capture_output=True, text=True, timeout=180,
    )
    assert result.returncode == 0, (result.stdout[-2000:], result.stderr[-2000:])
    payload = [line for line in result.stdout.splitlines() if line.startswith('SELFTEST_JSON ')][-1]
    data = __import__('json').loads(payload[len('SELFTEST_JSON '):])
    assert data['ok'] is True, data
    assert data['product_name'] == 'InfiBooth'
    assert data['capture_count'] == 2
    assert data['render_shape'] == [900, 300, 3]
    assert data['data_root'] == str(tmp_path)
    assert data['events'] == 0
    assert data['sessions'] == 0


def test_self_test_discovers_existing_data_root(tmp_path):
    """InfiBooth must still find photos/events/templates from a pre-existing data root."""
    import hashlib
    import os
    import shutil
    import subprocess
    import sys
    import json

    from libs.events import EventStore
    from libs.sessions import SessionStore

    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data_root = tmp_path / 'existing-data'
    (data_root / 'DCIM').mkdir(parents=True)
    shutil.copy(os.path.join(project_root, 'config.ini'), data_root / 'config.ini')
    shutil.copytree(os.path.join(project_root, 'templates'), data_root / 'templates')

    event_store = EventStore(data_root / 'DCIM' / 'events')
    event = event_store.create_event('Existing Event')
    event_store.set_active_event_id(event['id'])
    sessions = SessionStore(data_root / 'DCIM' / 'events')
    session = sessions.start(event, 'strip.json', {'backend': 'gphoto2'})
    original = session.next_original_path(0)
    original.parent.mkdir(parents=True, exist_ok=True)
    original.write_bytes(b'existing-original-bytes')
    session.complete()
    session_manifest = session.directory / 'session.json'
    before = hashlib.sha256(session_manifest.read_bytes()).hexdigest()

    env = dict(os.environ, PHOTOBOOTH_DATA_ROOT=str(data_root))
    env.pop('KIVY_NO_ARGS', None)
    result = subprocess.run(
        [sys.executable, os.path.join(project_root, 'photoboothapp.py'), '--self-test'],
        cwd=project_root, env=env, capture_output=True, text=True, timeout=180,
    )
    assert result.returncode == 0, (result.stdout[-2000:], result.stderr[-2000:])
    payload = [line for line in result.stdout.splitlines() if line.startswith('SELFTEST_JSON ')][-1]
    data = json.loads(payload[len('SELFTEST_JSON '):])
    assert data['ok'] is True, data
    assert data['product_name'] == 'InfiBooth'
    assert data['data_root'] == str(data_root)
    assert data['events'] == 1
    assert data['sessions'] == 1
    assert set(data['templates']) >= {'fullpage.json', 'strip.json'}
    # Read-only scan: the existing session manifest must be untouched.
    assert hashlib.sha256(session_manifest.read_bytes()).hexdigest() == before


def test_product_name_is_infibooth_in_visible_ui_strings():
    from libs.i18n import I18n

    assert PhotoboothApp.title == 'InfiBooth'
    assert I18n('en').t('start.title') == 'InfiBooth'
    assert I18n('fr').t('start.title') == 'InfiBooth'


# --- Audit 27ba673: empty layouts cannot start capture -----------------------

class FakeZeroCaptureFormat(FakeFormat):
    def __init__(self):
        super().__init__('empty.json', photos=0)

    def get_capture_count(self):
        return 0


def test_start_session_rejects_empty_layout_without_touching_camera(tmp_path):
    store = FakeSessionStore()
    app = _session_app(
        tmp_path, store,
        print_formats=[FakeZeroCaptureFormat()],
        active_event={'id': 'e' * 32, 'settings': {'templates': ['empty.json']}},
    )

    assert app.layout_capture_ready(0) is False
    with pytest.raises(RuntimeError) as error:
        app.start_session(0)

    assert 'photo slot' in str(error.value).lower()
    assert store.starts == []          # no session / no shutter
    assert app._active_session is None


def test_start_session_accepts_layout_with_photo_slots(tmp_path):
    store = FakeSessionStore()
    app = _session_app(
        tmp_path, store,
        active_event={'id': 'e' * 32, 'settings': {'templates': ['strip.json']}},
    )
    assert app.layout_capture_ready(0) is True
    session = app.start_session(0)
    assert session is store.session
    assert store.starts


# --- Session timing snapshot (event settings -> frozen session consumers) -----

def test_session_timings_are_computed_from_event_settings(tmp_path):
    app = make_app()
    event = {'settings': {
        'countdown': 7,
        'countdown_first': 0,
        'countdown_next': 3,
        'confirm_timeout_seconds': 45,
        'review_timeout_seconds': 90,
    }}
    app._apply_event_runtime_settings(event)
    assert app.get_countdown(0) == 0
    assert app.get_countdown(1) == 3
    assert app.get_confirm_timeout() == 45
    assert app.get_review_timeout() == 90


def test_session_timings_old_events_fall_back_to_countdown(tmp_path):
    app = make_app(COUNTDOWN=5)
    app._apply_event_runtime_settings({'settings': {'countdown': 8}})
    assert app.get_countdown(0) == 8
    assert app.get_countdown(1) == 8
    assert app.get_confirm_timeout() == 30
    assert app.get_review_timeout() == 60

    app._apply_event_runtime_settings({'settings': {}})
    assert app.get_countdown(0) == 5
    assert app.get_confirm_timeout() == 30
    assert app.get_review_timeout() == 60


def test_session_timings_fall_back_for_invalid_values():
    app = make_app()
    app._apply_event_runtime_settings({'settings': {
        'countdown': 5, 'countdown_first': 999, 'countdown_next': 'bad',
        'confirm_timeout_seconds': 0, 'review_timeout_seconds': 9999,
    }})
    # Invalid optional timing values fall back to the documented event defaults.
    assert app.get_countdown(0) == 5
    assert app.get_countdown(1) == 5
    assert app.get_confirm_timeout() == 30
    assert app.get_review_timeout() == 60

    app._apply_event_runtime_settings({'settings': {
        'countdown_first': 60, 'countdown_next': 0,
        'confirm_timeout_seconds': 300, 'review_timeout_seconds': 1,
    }})
    assert app.get_countdown(0) == 60
    assert app.get_countdown(1) == 0
    assert app.get_confirm_timeout() == 300
    assert app.get_review_timeout() == 1


def test_layout_reload_is_deferred_until_session_ends(tmp_path, monkeypatch):
    app = make_app(sm=None)
    app._pending_layout_reload = False
    fake_session = type('S', (), {'status': 'active'})()
    app._active_session = fake_session
    loaded = []
    monkeypatch.setattr('photoboothapp.load_templates', lambda: loaded.append(1) or [])
    app.reload_layouts()
    assert app._pending_layout_reload is True
    assert loaded == []
    app._active_session = None
    app._apply_pending_layout_reload()
    assert loaded == [1]
    assert app._pending_layout_reload is False


# --- Capture preflight (event launch / camera / storage) ---------------------

def test_preflight_reports_camera_and_storage_issues(tmp_path):
    app = _session_app(
        tmp_path, FakeSessionStore(),
        active_event={'id': 'e' * 32, 'settings': {}},
        print_formats=[FakeFormat('strip.json', photos=0)],
        devices=None,
        is_disk_space_critical=lambda: True,
    )
    issues = {issue['code']: issue['message'] for issue in app.preflight_capture(0)}
    assert 'layout_empty' in issues
    assert 'camera_unavailable' in issues
    assert 'storage_low' in issues


def test_preflight_ready_layout_with_camera_has_no_issues(tmp_path):
    app = _session_app(
        tmp_path, FakeSessionStore(),
        active_event={'id': 'e' * 32, 'settings': {}},
        is_disk_space_critical=lambda: False,
    )
    assert app.preflight_capture(0) == []


def test_start_session_raises_preflight_messages_without_camera(tmp_path):
    store = FakeSessionStore()
    app = _session_app(
        tmp_path, store,
        active_event={'id': 'e' * 32, 'settings': {}},
        devices=None,
        is_disk_space_critical=lambda: False,
    )
    with pytest.raises(RuntimeError) as error:
        app.start_session(0)
    assert 'camera' in str(error.value).lower()
    assert store.starts == []


# --- Event setup status providers (native event screen integration) ----------

def test_event_status_providers_report_missing_camera_printer(tmp_path):
    app = make_app()
    app.devices = None
    camera = app.get_camera_status()
    assert camera['available'] is False
    assert 'sony' in camera['message'].lower() or 'camera' in camera['message'].lower()
    printer = app.get_printer_status()
    assert printer['available'] is False
    assert printer['ok'] is False


def test_event_status_providers_storage_shape(tmp_path):
    app = make_app()
    app.get_disk_usage = lambda: {'free_gb': 42.0, 'total_gb': 100.0, 'used_percent': 58.0}
    app.is_disk_space_critical = lambda: False
    storage = app.get_storage_status()
    assert storage['ok'] is True and storage['free_gb'] == 42.0
    app.is_disk_space_critical = lambda: True
    assert app.get_storage_status()['ok'] is False


def test_event_active_session_getter_only_returns_running_sessions(tmp_path):
    app = make_app()
    assert app.get_active_session() is None
    app._active_session = type('S', (), {'status': 'active'})()
    assert app.get_active_session() is not None
    app._active_session = type('S', (), {'status': 'completed'})()
    assert app.get_active_session() is None


def test_layout_readiness_reads_v3_visible_photo_layers(tmp_path, monkeypatch):
    import json
    from libs import app_paths

    templates = tmp_path / 'templates'
    templates.mkdir()
    monkeypatch.setattr(app_paths, 'templates_dir', lambda: templates)

    hidden = {
        'schema_version': 3, 'id': 'a' * 32, 'name': 'Hidden', 'page': {'width': 600, 'height': 1800},
        'print_options': {}, 'assets': {},
        'layers': [{
            'id': 'b' * 32, 'type': 'photo', 'name': 'Hidden photo', 'x': 10, 'y': 10,
            'width': 200, 'height': 300, 'visible': False, 'source': 0,
            'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0},
        }],
    }
    (templates / 'hidden.json').write_text(json.dumps(hidden), encoding='utf-8')

    class V3Format(FakeFormat):
        def get_capture_count(self):
            return 1

    app = make_app()
    app.print_formats = [V3Format('hidden.json', photos=1)]
    readiness = app.layout_readiness(0)
    assert readiness['version'] == 3
    assert readiness['captures'] == 1
    assert readiness['visible_photos'] == 0
    assert app.layout_capture_ready(0) is False
    codes = {issue['code'] for issue in app.preflight_capture(0)}
    assert 'layout_no_visible_photos' in codes

    hidden['layers'][0]['visible'] = True
    (templates / 'hidden.json').write_text(json.dumps(hidden), encoding='utf-8')
    assert app.layout_capture_ready(0) is True


def test_camera_status_surfaces_initialization_error(tmp_path):
    app = make_app()
    app.devices = None
    app._camera_init_error = 'Multiple cameras match MODEL=...; Set [Camera] PORT'
    status = app.get_camera_status()
    assert status['available'] is False
    assert 'Multiple cameras match' in status['message']
    assert 'built-in camera is never substituted' in status['message']
