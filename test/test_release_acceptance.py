"""Release acceptance: mock capture -> originals -> real layout render -> save ->
session-scoped guest link -> real Flask guest page -> durable delivery queue.

This exercises the actual production modules and the app integration methods with fake
camera hardware only. It is the mock end-to-end gate; physical Sony capture and a real
phone download remain hardware checks.
"""
import hashlib
import os
import threading
from pathlib import Path

import cv2
import numpy as np
import pytest

import photoboothapp
from libs.camera_settings import CameraSettings
from libs.delivery import Outbox
from libs.events import EventStore
from libs.guest_access import GuestAccessStore
from libs.sessions import SessionStore
from libs.template_collage import load_templates
from libs.web_server import WebServer as RealWebServer
from photoboothapp import PhotoboothApp


class FakeI18n:
    def t(self, key, default=None, **kwargs):
        return default if default is not None else key


class FakeStats:
    def __init__(self):
        self.tracked = []
        self.events = []

    def track_photo_taken(self, session_id=None):
        self.tracked.append(session_id)

    def track_event(self, event_type):
        self.events.append(event_type)


class FakeCameras:
    """Camera fake: writes exact raw camera bytes as the original, then a working image."""

    def __init__(self, raw_jpeg):
        self.raw_jpeg = raw_jpeg
        self.capture_calls = []

    def get_diagnostic_status(self):
        return {'backend': 'gphoto2', 'model': 'Sony ZV-E10 (Control)', 'port': ''}

    def capture(self, output_name, aspect_ratio=None, flash_fn=None, preserve_original_path=None):
        self.capture_calls.append((output_name, preserve_original_path))
        if preserve_original_path:
            os.makedirs(os.path.dirname(preserve_original_path), exist_ok=True)
            with open(preserve_original_path, 'wb') as handle:
                handle.write(self.raw_jpeg)
        image = cv2.imdecode(np.frombuffer(self.raw_jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise IOError('fake camera frame is not decodable')
        cv2.imwrite(output_name, image)


def make_camera_frame(text='SONY ZV-E10 STILL'):
    image = np.zeros((1080, 1440, 3), dtype=np.uint8)
    image[:, :] = (40, 90, 140)
    cv2.putText(image, text, (120, 560), cv2.FONT_HERSHEY_SIMPLEX, 2.4, (255, 255, 255), 6)
    ok, buffer = cv2.imencode('.jpg', image)
    assert ok
    return buffer.tobytes()


class NoStartWebServer(RealWebServer):
    def start(self, *args, **kwargs):
        return True


class FakeConfig:
    def get_admin_password(self):
        return 'admin'


def build_app(tmp_path, monkeypatch):
    events_root = tmp_path / 'DCIM' / 'events'
    event_store = EventStore(events_root)
    event = event_store.create_event(
        'Release Gala',
        settings={'templates': ['strip.json', 'fullpage.json'], 'countdown': 0, 'share_enabled': True},
        branding={'title': 'Release Gala', 'subtitle': 'Photo Booth'},
    )
    event_store.set_active_event_id(event['id'])
    app = PhotoboothApp.__new__(PhotoboothApp)
    app.i18n = FakeI18n()
    app.print_formats = load_templates('templates')
    app.tmp_directory = str(tmp_path / 'DCIM' / 'tmp')
    app.save_directory = str(tmp_path / 'DCIM' / 'save')
    os.makedirs(app.tmp_directory)
    os.makedirs(app.save_directory)
    app.stats_store = FakeStats()
    app.event_store = event_store
    app.session_store = SessionStore(events_root)
    app.guest_access = GuestAccessStore(events_root / 'guest_tokens.json')
    app.delivery_outbox = Outbox(events_root / 'delivery_outbox.json')
    app.delivery_worker = None
    app.active_event = event
    app.EVENTS_DIRECTORY = str(events_root)
    app.ACTIVE_EVENT_OVERRIDE = None
    app._camera_settings = CameraSettings(backend='gphoto2', model='Sony ZV-E10 (Control)')
    app.devices = FakeCameras(make_camera_frame())
    app.ringled = None
    app._capture_serial = 0
    app._active_session = None
    app._session_tmp_directory = None
    app._share_state = None
    app.last_saved_session_directory = None
    app.SHARE = True
    app.FILTERS = False
    app.COUNTDOWN = 0
    app.WEB_PORT = 5098
    app.SHARING_MODE = 'lan'
    app.SHARE_BASE_URL = 'https://booth.example.com'
    app.PUBLIC_GALLERY = False
    app.TOKEN_TTL_HOURS = 24
    app.WHATSAPP_ENABLED = True
    app.EMAIL_ENABLED = False
    app.EMAIL_SETTINGS = {}
    app.PUBLIC_UPLOAD_SETTINGS = {}
    app.ensure_disk_space_or_maintenance = lambda: True
    app._log_disk_space = lambda context: None
    app._Resolved = True

    def run_synchronously(kind, target, *args, **kwargs):
        target(*args, **kwargs)

    app._start_background_process = run_synchronously
    monkeypatch.setattr(photoboothapp, 'WebServer', NoStartWebServer)
    return app, load_templates('templates')


def _raw_photo_count(session):
    originals = session.directory / 'originals'
    if not originals.is_dir():
        return 0
    return len([name for name in os.listdir(originals) if not name.startswith('.')])


def _sha256(path):
    with open(path, 'rb') as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def test_resume_after_restart_continues_at_next_source(tmp_path, monkeypatch):
    from libs.operator_session import interrupted_sessions
    from libs.operator_capture import OperatorCaptureController
    from test_operator_capture import FakeClock
    app, formats = build_app(tmp_path, monkeypatch)
    monkeypatch.setenv('PHOTOBOOTH_DATA_ROOT', str(tmp_path))
    monkeypatch.setattr(photoboothapp.app_paths, 'templates_dir', lambda: Path('templates'))
    app.processes = []
    app._process_lock = threading.Lock()
    app._last_operator_capture = {}
    app._process_state = {}
    app.get_camera_status = lambda: {'available': True}
    index = next(i for i, fmt in enumerate(formats) if fmt.get_filename() == 'strip.json')
    session = app.operator_begin_session(index)
    app.operator_capture(session, 0)
    app._active_session = None
    app.session_store = SessionStore(app.EVENTS_DIRECTORY)
    app.interrupted_sessions = interrupted_sessions(app.session_store)
    monkeypatch.setenv('PHOTOBOOTH_RESUME_SESSION', session.id)
    clock = FakeClock()
    controller = OperatorCaptureController(app, clock)
    controller.begin(index, mode='manual')
    assert controller.session.id == session.id
    assert controller.session.source_selection == [0]
    controller.capture_next()
    clock.advance(0.2)
    assert controller.session.source_selection == [0, 1]
    assert len(app.devices.capture_calls) == 2


def test_full_mock_release_flow(tmp_path, monkeypatch):
    app, formats = build_app(tmp_path, monkeypatch)
    strip = next(fmt for fmt in formats if fmt.get_filename() == 'strip.json')
    raw_bytes = app.devices.raw_jpeg
    raw_hash = hashlib.sha256(raw_bytes).hexdigest()

    # 1. Guest session starts from the active event snapshot and layout whitelist.
    session = app.start_session(formats.index(strip))
    assert session is not None
    assert session.event_snapshot['id'] == app.active_event['id']
    assert session.format == 'strip.json'
    assert sorted(app.get_available_format_indices()) == sorted(range(len(formats)))

    # 2. Capture the layout's three shots; each original is the exact camera bytes.
    for shot_idx in range(strip.get_photos_required()):
        app.trigger_shot(shot_idx, formats.index(strip))
    assert _raw_photo_count(session) == 3
    for name in sorted(os.listdir(session.directory / 'originals')):
        assert _sha256(session.directory / 'originals' / name) == raw_hash
    assert len(app.devices.capture_calls) == 3
    assert app._capture_serial == 3
    # Every capture is registered in the durable session manifest (original+working).
    captures = session.data['captures']
    assert len(captures) == 3
    for entry in captures:
        assert os.path.isfile(session.directory / entry['original'])
        assert entry['working'] and os.path.isfile(session.directory / entry['working'])

    # 3. Render with the real layout engine, then save through the production path.
    app.trigger_collage(formats.index(strip))
    rendered_path = app.get_collage()
    assert os.path.isfile(rendered_path)
    rendered = cv2.imread(rendered_path)
    assert rendered is not None and rendered.shape == (1800, 600, 3)
    app.save_collage()

    # 4. Originals survive cropping/filtering/rendering untouched.
    for name in os.listdir(session.directory / 'originals'):
        assert _sha256(session.directory / 'originals' / name) == raw_hash
    assert session.status == 'completed'
    assert app.last_saved_session_directory
    assert os.path.isfile(os.path.join(app.last_saved_session_directory, 'collage.jpg'))
    assert any(entry['kind'] == 'collage' for entry in session.data['outputs'])

    # 5. Session-scoped guest link is generated and resolvable from disk.
    share = app.get_share_state()
    assert share['kind'] == 'public'
    assert share['url'].startswith('https://booth.example.com/s/')
    record = app.guest_access.resolve(share['token'])
    assert record['session_id'] == session.id

    # 6. The real Flask app serves only that session's rendered output.
    app._init_web_server(FakeConfig())
    client = app.web_server.app.test_client()
    page = client.get(f'/s/{share["token"]}')
    assert page.status_code == 200
    photo = client.get(f'/s/{share["token"]}/photo')
    assert photo.status_code == 200
    assert hashlib.sha256(photo.data).hexdigest() == _sha256(os.path.join(session.directory, 'outputs', 'collage.jpg'))
    download = client.get(f'/s/{share["token"]}/download')
    assert download.status_code == 200
    assert 'attachment' in download.headers['Content-Disposition'].lower()

    # 7. A failed/unconfigured online delivery keeps the photo and queued state.
    output_path = str(session.directory / 'outputs' / 'collage.jpg')
    job = app.delivery_outbox.enqueue(
        'email', session.id, output_path, recipient='guest@example.com',
    )
    reloaded = Outbox(os.path.join(app.EVENTS_DIRECTORY, 'delivery_outbox.json'))
    assert any(entry['id'] == job['id'] for entry in reloaded.jobs())
    email_response = client.post(f'/s/{share["token"]}/email', data={'email': 'guest@example.com'})
    assert email_response.status_code in (200, 400, 429, 503)
    assert b'sent' not in email_response.data.lower() or b'not' in email_response.data.lower()
    assert os.path.isfile(output_path)

    # 8. Revocation closes guest access without deleting the photo.
    app.guest_access.revoke(share['token'])
    assert client.get(f'/s/{share["token"]}').status_code in (404, 410)
    assert os.path.isfile(output_path)


def test_second_guest_cannot_see_previous_session(tmp_path, monkeypatch):
    app, formats = build_app(tmp_path, monkeypatch)
    fullpage = next(fmt for fmt in formats if fmt.get_filename() == 'fullpage.json')

    first = app.start_session(formats.index(fullpage))
    app.trigger_shot(0, formats.index(fullpage))
    app.trigger_collage(formats.index(fullpage))
    app.save_collage()
    first_share = app.get_share_state()
    first_output = open(first.directory / 'outputs' / 'collage.jpg', 'rb').read()

    # A different physical frame for the second guest so a leak would be visible.
    app.devices.raw_jpeg = make_camera_frame('SECOND GUEST FRAME')
    second = app.start_session(formats.index(fullpage))
    app.trigger_shot(0, formats.index(fullpage))
    app.trigger_collage(formats.index(fullpage))
    app.save_collage()
    second_share = app.get_share_state()
    second_output = open(second.directory / 'outputs' / 'collage.jpg', 'rb').read()
    assert first_output != second_output

    assert first.id != second.id
    assert first_share['token'] != second_share['token']
    assert app.guest_access.resolve(first_share['token'])['session_id'] == first.id
    assert app.guest_access.resolve(second_share['token'])['session_id'] == second.id

    app._init_web_server(FakeConfig())
    client = app.web_server.app.test_client()
    first_photo = client.get(f'/s/{first_share["token"]}/photo')
    second_photo = client.get(f'/s/{second_share["token"]}/photo')
    assert first_photo.status_code == 200 and second_photo.status_code == 200
    assert first_photo.data == first_output
    assert second_photo.data == second_output
    assert first_photo.data != second_photo.data
    first_token = first_share['token']
    app.guest_access.revoke(first_token)
    assert client.get(f'/s/{first_token}/photo').status_code in (404, 410)
    assert client.get(f'/s/{second_share["token"]}/photo').status_code == 200
