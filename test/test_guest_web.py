"""Guest share page + token-scoped routes (Phase H1).

Everything runs through the Flask test client with fake stores and tmp_path; no
real network, filesystem outside tmp_path, email, WhatsApp or CDN is touched.
"""

import sys
from pathlib import Path
from urllib.parse import unquote

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEST_DIR = Path(__file__).resolve().parent
sys.path.append(str(PROJECT_ROOT))
sys.path.append(str(TEST_DIR))

from libs.web_server import WebServer  # noqa: E402

EVENT_ID = 'a' * 32
OTHER_EVENT_ID = 'c' * 32
SESSION_ID = 'b' * 32
OTHER_SESSION_ID = 'd' * 32
TOKEN = 'guest-token-aaaaaaaaaa'
OTHER_TOKEN = 'guest-token-bbbbbbbbbb'
UNKNOWN_TOKEN = 'guest-token-cccccccccc'

JPEG_A = b'\xff\xd8\xff\xe0RENDERED_A\xff\xd9'
JPEG_B = b'\xff\xd8\xff\xe0RENDERED_B\xff\xd9'
ORIGINAL_A = b'\xff\xd8\xff\xe0ORIGINAL_A\xff\xd9'
EXPIRES_AT = '2035-01-01T00:00:00+00:00'


def make_event(event_id=EVENT_ID, name='Wedding', title='Alex & Sam', accent='#123456'):
    return {
        'schema_version': 1,
        'id': event_id,
        'name': name,
        'created_at': '2026-01-01T00:00:00+00:00',
        'updated_at': '2026-01-01T00:00:00+00:00',
        'settings': {
            'templates': ['strip_4.json'],
            'countdown': 3,
            'filters': True,
            'share_enabled': True,
            'print_enabled': False,
            'public_gallery': False,
        },
        'branding': {
            'title': title,
            'subtitle': 'Wedding reception',
            'accent_color': accent,
            'logo': '',
        },
        'assets': {},
    }


class FakeSession:
    def __init__(self, session_id, event_id, directory, snapshot, status='completed', outputs=None):
        self.id = session_id
        self.event_id = event_id
        self.directory = Path(directory)
        self.event_snapshot = snapshot
        self.status = status
        self.data = {
            'id': session_id,
            'event_id': event_id,
            'status': status,
            'event_snapshot': snapshot,
            'outputs': list(outputs or []),
        }

    def output_path(self, name):
        return self.directory / 'outputs' / name


class FakeSessionStore:
    def __init__(self, sessions=None):
        self.sessions = {session.id: session for session in sessions or []}
        self.find_calls = []

    def find(self, session_id):
        self.find_calls.append(session_id)
        return self.sessions.get(session_id)


class FakeGuestAccess:
    """Mirror of GuestAccessStore: resolve() None, status() classification."""

    def __init__(self, records=None):
        self.records = dict(records or {})
        self.resolved = []

    def resolve(self, token):
        self.resolved.append(token)
        record = self.records.get(token)
        if record is None:
            return None
        if record.get('expired') or record.get('revoked'):
            return None
        return dict(record)

    def status(self, token):
        record = self.records.get(token)
        if record is None:
            return 'unknown'
        if record.get('revoked'):
            return 'revoked'
        if record.get('expired'):
            return 'expired'
        return 'active'


class MinimalGuestAccess:
    """Store without the optional status() helper (older/fake implementation)."""

    def __init__(self, records=None):
        self.records = dict(records or {})
        self.resolved = []

    def resolve(self, token):
        self.resolved.append(token)
        record = self.records.get(token)
        if record is None or record.get('expired') or record.get('revoked'):
            return None
        return dict(record)


class FakeOutbox:
    def __init__(self):
        self.jobs = []

    def enqueue(self, channel, session_id, output_path, **kwargs):
        job = {
            'id': f'job-{len(self.jobs) + 1}',
            'channel': channel,
            'session_id': session_id,
            'output_path': output_path,
            'state': 'queued',
        }
        job.update(kwargs)
        self.jobs.append(job)
        return job


class FakeEmailAdapter:
    def __init__(self, available):
        self._available = available

    def available(self):
        return self._available


class FakeDeliveryWorker:
    def __init__(self, email_available=True):
        self.adapters = {'email': FakeEmailAdapter(email_available)}


def write_rendered_output(tmp_path, event_id=EVENT_ID, session_id=SESSION_ID, data=JPEG_A):
    output_directory = Path(tmp_path) / 'DCIM' / 'events' / event_id / 'sessions' / session_id / 'outputs'
    output_directory.mkdir(parents=True, exist_ok=True)
    output_path = output_directory / 'collage.jpg'
    output_path.write_bytes(data)
    return output_path


def write_original(tmp_path, event_id=EVENT_ID, session_id=SESSION_ID, data=ORIGINAL_A):
    original_directory = Path(tmp_path) / 'DCIM' / 'events' / event_id / 'sessions' / session_id / 'originals'
    original_directory.mkdir(parents=True, exist_ok=True)
    original_path = original_directory / '00.jpg'
    original_path.write_bytes(data)
    return original_path


def make_session(tmp_path, event=None, session_id=SESSION_ID, status='completed', outputs=True, data=JPEG_A):
    event = event or make_event()
    directory = Path(tmp_path) / 'DCIM' / 'events' / event['id'] / 'sessions' / session_id
    directory.mkdir(parents=True, exist_ok=True)
    output_entries = []
    if outputs:
        write_rendered_output(tmp_path, event['id'], session_id, data)
        output_entries = [{'kind': 'collage', 'path': 'outputs/collage.jpg'}]
    return FakeSession(session_id, event['id'], directory, event, status=status, outputs=output_entries)


def make_booth(
    tmp_path,
    *,
    sessions=None,
    records=None,
    guest_access=None,
    events_store=None,
    sessions_store=None,
    outbox=None,
    delivery_worker=None,
    sharing_config=None,
    public_gallery=False,
    admin_password='secret',
    session_status='completed',
):
    event = make_event()
    if sessions is None:
        sessions = [make_session(tmp_path, event=event, status=session_status)]
    if records is None:
        records = {TOKEN: {'session_id': SESSION_ID, 'event_id': EVENT_ID, 'expires_at': EXPIRES_AT}}
    if guest_access is None:
        guest_access = FakeGuestAccess(records)
    if sessions_store is None:
        sessions_store = FakeSessionStore(sessions)
    if sharing_config is None:
        sharing_config = {
            'public_gallery': public_gallery,
            'email_enabled': False,
            'whatsapp_enabled': True,
            'public_base_url': None,
        }
    server = WebServer(
        save_directory=str(Path(tmp_path) / 'DCIM' / 'save'),
        admin_password=admin_password,
        events_store=events_store,
        sessions_store=sessions_store,
        guest_access=guest_access,
        outbox=outbox,
        delivery_worker=delivery_worker,
        sharing_config=sharing_config,
        public_gallery=public_gallery,
    )
    return {
        'server': server,
        'client': server.app.test_client(),
        'event': event,
        'sessions_store': sessions_store,
        'guest_access': guest_access,
    }


def test_share_page_renders_event_branding_and_actions(tmp_path):
    booth = make_booth(tmp_path)
    response = booth['client'].get(f'/s/{TOKEN}')

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'Alex &amp; Sam' in html
    assert 'Wedding reception' in html
    assert '#123456' in html
    assert f'/s/{TOKEN}/photo' in html
    assert f'/s/{TOKEN}/download' in html
    assert 'Share on WhatsApp' in html
    assert 'theme.css' in html


def test_share_page_works_offline_without_cdn(tmp_path):
    booth = make_booth(tmp_path)
    html = booth['client'].get(f'/s/{TOKEN}').get_data(as_text=True).lower()

    assert 'cdn' not in html
    assert 'fonts.googleapis' not in html
    assert '<script src="http' not in html
    assert '<link rel="stylesheet" href="http' not in html


def test_disabled_snapshot_denies_existing_token(tmp_path):
    session = make_session(tmp_path)
    session.event_snapshot['settings']['share_enabled'] = False
    client = make_booth(tmp_path, sessions=[session])['client']
    assert client.get(f'/s/{TOKEN}/photo').status_code == 410


def test_share_page_does_not_require_admin_login(tmp_path):
    booth = make_booth(tmp_path)
    response = booth['client'].get(f'/s/{TOKEN}')

    assert response.status_code == 200
    assert 'Set-Cookie' not in response.headers


def test_share_page_has_no_filesystem_paths(tmp_path):
    booth = make_booth(tmp_path)
    response = booth['client'].get(f'/s/{TOKEN}')
    body = response.get_data(as_text=True)

    assert str(tmp_path) not in body
    assert 'originals' not in body
    assert 'DCIM' not in body


def test_photo_route_serves_rendered_output_with_safe_headers(tmp_path):
    booth = make_booth(tmp_path)
    response = booth['client'].get(f'/s/{TOKEN}/photo')

    assert response.status_code == 200
    assert response.mimetype == 'image/jpeg'
    assert response.get_data() == JPEG_A
    assert 'no-store' in response.headers['Cache-Control']
    assert response.headers['X-Content-Type-Options'] == 'nosniff'
    assert str(tmp_path) not in response.headers.get('Content-Disposition', '')
    assert str(tmp_path).encode() not in response.get_data()


def test_download_route_is_an_attachment_without_paths(tmp_path):
    booth = make_booth(tmp_path)
    response = booth['client'].get(f'/s/{TOKEN}/download')

    assert response.status_code == 200
    assert response.mimetype == 'image/jpeg'
    assert response.get_data() == JPEG_A
    disposition = response.headers['Content-Disposition']
    assert disposition.startswith('attachment')
    assert 'filename=' in disposition
    assert str(tmp_path) not in disposition
    assert '/sessions/' not in disposition


def test_unknown_token_returns_404_without_session_data(tmp_path):
    booth = make_booth(tmp_path)
    response = booth['client'].get(f'/s/{UNKNOWN_TOKEN}')

    assert response.status_code == 404
    body = response.get_data(as_text=True)
    assert 'Alex' not in body
    assert SESSION_ID not in body
    assert str(tmp_path) not in body


def test_revoked_token_returns_410_without_session_data(tmp_path):
    records = {
        TOKEN: {'session_id': SESSION_ID, 'event_id': EVENT_ID, 'expires_at': EXPIRES_AT, 'revoked': True},
    }
    booth = make_booth(tmp_path, guest_access=FakeGuestAccess(records))

    response = booth['client'].get(f'/s/{TOKEN}')

    # status() distinguishes revoked links: 410, still zero session data.
    assert response.status_code == 410
    body = response.get_data(as_text=True)
    assert 'Alex' not in body
    assert SESSION_ID not in body


def test_expired_token_returns_410(tmp_path):
    records = {
        TOKEN: {'session_id': SESSION_ID, 'event_id': EVENT_ID, 'expires_at': EXPIRES_AT, 'expired': True},
    }
    booth = make_booth(tmp_path, guest_access=FakeGuestAccess(records))

    response = booth['client'].get(f'/s/{TOKEN}')

    assert response.status_code == 410


def test_unknown_token_returns_404_without_status_helper(tmp_path):
    booth = make_booth(tmp_path, guest_access=MinimalGuestAccess({}))
    response = booth['client'].get(f'/s/{UNKNOWN_TOKEN}')

    assert response.status_code == 404
    assert 'Alex' not in response.get_data(as_text=True)


def test_processing_state_when_rendered_output_is_missing(tmp_path):
    session = make_session(tmp_path, outputs=False)
    booth = make_booth(tmp_path, sessions=[session])

    page = booth['client'].get(f'/s/{TOKEN}')
    photo = booth['client'].get(f'/s/{TOKEN}/photo')
    download = booth['client'].get(f'/s/{TOKEN}/download')

    assert page.status_code == 200
    page_body = page.get_data(as_text=True).lower()
    assert 'processing' in page_body
    assert 'not ready' in page_body or 'still' in page_body
    assert photo.status_code in (404, 409)
    assert download.status_code in (404, 409)
    assert str(tmp_path) not in page.get_data(as_text=True)


def test_abandoned_session_is_410_without_data(tmp_path):
    session = make_session(tmp_path, status='abandoned')
    booth = make_booth(tmp_path, sessions=[session])

    response = booth['client'].get(f'/s/{TOKEN}')

    assert response.status_code == 410
    assert 'Alex' not in response.get_data(as_text=True)


def test_invalid_token_shapes_never_reach_the_store(tmp_path):
    booth = make_booth(tmp_path)
    client = booth['client']

    for token in ('short', '..', '..%2f..%2fadmin', 'x' * 65, 'bad token!'):
        response = client.get(f'/s/{token}')
        # Malformed shapes either fail the token guard (404/410) or never match
        # the route and fall through to the captive-portal redirect (302).
        assert response.status_code in (302, 404, 410), token
        assert response.status_code != 200

    assert booth['guest_access'].resolved == []


def test_email_enqueues_durable_job_once(tmp_path):
    outbox = FakeOutbox()
    sharing_config = {
        'public_gallery': False,
        'email_enabled': True,
        'whatsapp_enabled': True,
        'public_base_url': None,
    }
    booth = make_booth(tmp_path, outbox=outbox, sharing_config=sharing_config)

    response = booth['client'].post(f'/s/{TOKEN}/email', json={'email': 'guest@example.com'})

    assert response.status_code == 202
    payload = response.get_json()
    assert payload['state'] == 'queued'
    assert payload['job_id'] == 'job-1'
    assert len(outbox.jobs) == 1
    job = outbox.jobs[0]
    assert job['channel'] == 'email'
    assert job['session_id'] == SESSION_ID
    assert job['recipient'] == 'guest@example.com'
    assert job['event_id'] == EVENT_ID
    assert job['session_token'] == TOKEN
    assert job['output_path'] == str(write_rendered_output(tmp_path))


def test_email_page_label_is_honest_when_not_configured(tmp_path):
    booth = make_booth(tmp_path)
    html = booth['client'].get(f'/s/{TOKEN}').get_data(as_text=True).lower()

    assert 'not configured' in html
    assert 'name="email"' not in html


def test_email_page_shows_form_when_configured(tmp_path):
    outbox = FakeOutbox()
    sharing_config = {
        'public_gallery': False,
        'email_enabled': True,
        'whatsapp_enabled': True,
        'public_base_url': None,
    }
    booth = make_booth(tmp_path, outbox=outbox, sharing_config=sharing_config)
    html = booth['client'].get(f'/s/{TOKEN}').get_data(as_text=True).lower()

    assert 'name="email"' in html
    assert 'Email delivery is not configured' not in html


def test_email_not_configured_returns_honest_response(tmp_path):
    booth = make_booth(tmp_path, outbox=None)

    response = booth['client'].post(f'/s/{TOKEN}/email', json={'email': 'guest@example.com'})

    assert response.status_code == 200
    payload = response.get_json()
    assert payload['state'] == 'not_configured'
    assert 'job_id' not in payload


def test_email_disabled_by_config_does_not_enqueue(tmp_path):
    outbox = FakeOutbox()
    sharing_config = {
        'public_gallery': False,
        'email_enabled': False,
        'whatsapp_enabled': True,
        'public_base_url': None,
    }
    booth = make_booth(tmp_path, outbox=outbox, sharing_config=sharing_config)

    response = booth['client'].post(f'/s/{TOKEN}/email', json={'email': 'guest@example.com'})

    assert response.status_code == 200
    assert response.get_json()['state'] == 'not_configured'
    assert outbox.jobs == []


def test_email_adapter_unavailable_is_not_configured(tmp_path):
    outbox = FakeOutbox()
    sharing_config = {
        'public_gallery': False,
        'email_enabled': True,
        'whatsapp_enabled': True,
        'public_base_url': None,
    }
    booth = make_booth(
        tmp_path,
        outbox=outbox,
        delivery_worker=FakeDeliveryWorker(email_available=False),
        sharing_config=sharing_config,
    )

    response = booth['client'].post(f'/s/{TOKEN}/email', json={'email': 'guest@example.com'})

    assert response.status_code == 200
    assert response.get_json()['state'] == 'not_configured'
    assert outbox.jobs == []


@pytest.mark.parametrize('bad_email', ['', 'not-an-email', 'a@b', 'a@b.c ', 'a\nb@example.com', '@example.com'])
def test_email_rejects_invalid_address(tmp_path, bad_email):
    outbox = FakeOutbox()
    sharing_config = {
        'public_gallery': False,
        'email_enabled': True,
        'whatsapp_enabled': True,
        'public_base_url': None,
    }
    booth = make_booth(tmp_path, outbox=outbox, sharing_config=sharing_config)

    response = booth['client'].post(f'/s/{TOKEN}/email', json={'email': bad_email})

    assert response.status_code == 400
    assert 'error' in response.get_json()
    assert outbox.jobs == []


def test_email_rate_limit_is_per_token(tmp_path):
    outbox = FakeOutbox()
    sharing_config = {
        'public_gallery': False,
        'email_enabled': True,
        'whatsapp_enabled': True,
        'public_base_url': None,
    }
    booth = make_booth(tmp_path, outbox=outbox, sharing_config=sharing_config)
    client = booth['client']

    for index in range(3):
        response = client.post(f'/s/{TOKEN}/email', json={'email': f'guest{index}@example.com'})
        assert response.status_code == 202, response.get_json()

    limited = client.post(f'/s/{TOKEN}/email', json={'email': 'guest4@example.com'})

    assert limited.status_code == 429
    assert int(limited.headers['Retry-After']) >= 1
    assert len(outbox.jobs) == 3


def test_email_rejects_cross_origin_post(tmp_path):
    outbox = FakeOutbox()
    sharing_config = {
        'public_gallery': False,
        'email_enabled': True,
        'whatsapp_enabled': True,
        'public_base_url': None,
    }
    booth = make_booth(tmp_path, outbox=outbox, sharing_config=sharing_config)

    response = booth['client'].post(
        f'/s/{TOKEN}/email',
        json={'email': 'guest@example.com'},
        headers={'Origin': 'http://evil.example'},
    )

    assert response.status_code == 403
    assert outbox.jobs == []


def test_email_for_unknown_token_returns_404(tmp_path):
    outbox = FakeOutbox()
    booth = make_booth(tmp_path, outbox=outbox)

    response = booth['client'].post(f'/s/{UNKNOWN_TOKEN}/email', json={'email': 'guest@example.com'})

    assert response.status_code == 404
    assert outbox.jobs == []


def test_whatsapp_redirects_to_handoff_only_when_base_configured(tmp_path):
    sharing_config = {
        'public_gallery': False,
        'email_enabled': False,
        'whatsapp_enabled': True,
        'public_base_url': 'https://booth.example.com',
    }
    booth = make_booth(tmp_path, sharing_config=sharing_config)

    response = booth['client'].get(f'/s/{TOKEN}/whatsapp')

    assert response.status_code == 302
    location = response.headers['Location']
    assert location.startswith('https://wa.me/?text=')
    decoded = unquote(location)
    assert f'https://booth.example.com/s/{TOKEN}' in decoded


def test_whatsapp_unavailable_without_configured_base(tmp_path):
    booth = make_booth(tmp_path)

    response = booth['client'].get(f'/s/{TOKEN}/whatsapp')

    assert response.status_code == 200
    body = response.get_data(as_text=True).lower()
    assert 'not configured' in body or 'unavailable' in body
    assert 'wa.me' not in body


def test_whatsapp_unavailable_when_disabled(tmp_path):
    sharing_config = {
        'public_gallery': False,
        'email_enabled': False,
        'whatsapp_enabled': False,
        'public_base_url': 'https://booth.example.com',
    }
    booth = make_booth(tmp_path, sharing_config=sharing_config)

    response = booth['client'].get(f'/s/{TOKEN}/whatsapp')

    assert response.status_code == 200


@pytest.mark.parametrize(
    'bad_base',
    ['ftp://booth.example.com', 'javascript:alert(1)', 'https://user:pass@booth.example.com', 'booth.example.com'],
)
def test_whatsapp_rejects_unsafe_base_urls(tmp_path, bad_base):
    sharing_config = {
        'public_gallery': False,
        'email_enabled': False,
        'whatsapp_enabled': True,
        'public_base_url': bad_base,
    }
    booth = make_booth(tmp_path, sharing_config=sharing_config)

    response = booth['client'].get(f'/s/{TOKEN}/whatsapp')

    assert response.status_code == 200


def test_whatsapp_for_unknown_token_is_not_a_redirect(tmp_path):
    sharing_config = {
        'public_gallery': False,
        'email_enabled': False,
        'whatsapp_enabled': True,
        'public_base_url': 'https://booth.example.com',
    }
    booth = make_booth(tmp_path, sharing_config=sharing_config)

    response = booth['client'].get(f'/s/{UNKNOWN_TOKEN}/whatsapp')

    assert response.status_code == 404
    assert 'Location' not in response.headers


def test_token_is_bound_to_its_own_event_snapshot(tmp_path):
    event = make_event()
    other_event = make_event(event_id=OTHER_EVENT_ID, name='Other event', title='Other title')
    session = make_session(tmp_path, event=event, data=JPEG_A)
    other_session = make_session(tmp_path, event=other_event, session_id=OTHER_SESSION_ID, data=JPEG_B)
    records = {
        TOKEN: {'session_id': SESSION_ID, 'event_id': EVENT_ID, 'expires_at': EXPIRES_AT},
        OTHER_TOKEN: {'session_id': OTHER_SESSION_ID, 'event_id': OTHER_EVENT_ID, 'expires_at': EXPIRES_AT},
    }
    booth = make_booth(tmp_path, sessions=[session, other_session], records=records)

    page_a = booth['client'].get(f'/s/{TOKEN}').get_data(as_text=True)
    page_b = booth['client'].get(f'/s/{OTHER_TOKEN}').get_data(as_text=True)
    photo_a = booth['client'].get(f'/s/{TOKEN}/photo')
    photo_b = booth['client'].get(f'/s/{OTHER_TOKEN}/photo')

    assert 'Alex &amp; Sam' in page_a
    assert 'Other title' not in page_a
    assert 'Other title' in page_b
    assert 'Alex &amp; Sam' not in page_b
    assert photo_a.get_data() == JPEG_A
    assert photo_b.get_data() == JPEG_B


def test_event_id_mismatch_between_token_and_session_is_404(tmp_path):
    session = make_session(tmp_path)
    records = {TOKEN: {'session_id': SESSION_ID, 'event_id': OTHER_EVENT_ID, 'expires_at': EXPIRES_AT}}
    booth = make_booth(tmp_path, sessions=[session], records=records)

    response = booth['client'].get(f'/s/{TOKEN}')

    assert response.status_code == 404
    assert 'Alex' not in response.get_data(as_text=True)


def test_real_event_and_session_stores_round_trip(tmp_path):
    """Route adapter works with the real libs.events / libs.sessions modules."""
    from libs.events import EventStore
    from libs.sessions import SessionStore

    events_root = tmp_path / 'DCIM' / 'events'
    events_store = EventStore(events_root)
    sessions_store = SessionStore(events_root)
    event = events_store.create_event(
        'Real event',
        settings={'countdown': 3, 'share_enabled': True, 'public_gallery': False},
        branding={'title': 'Real title', 'subtitle': 'Real subtitle', 'accent_color': '#654321'},
    )
    session = sessions_store.start(event, 'strip_4', {'backend': 'fake'})
    guest_access = FakeGuestAccess({
        TOKEN: {'session_id': session.id, 'event_id': event['id'], 'expires_at': EXPIRES_AT},
    })
    server = WebServer(
        save_directory=str(tmp_path / 'DCIM' / 'save'),
        admin_password='secret',
        events_store=events_store,
        sessions_store=sessions_store,
        guest_access=guest_access,
        sharing_config={
            'public_gallery': False,
            'email_enabled': False,
            'whatsapp_enabled': False,
            'base_url': None,
        },
        public_gallery=False,
    )
    client = server.app.test_client()

    # A started session without a rendered output is the processing state.
    processing_page = client.get(f'/s/{TOKEN}')
    assert processing_page.status_code == 200
    assert 'processing' in processing_page.get_data(as_text=True).lower()
    assert client.get(f'/s/{TOKEN}/photo').status_code == 404

    output_path = session.output_path('collage.jpg')
    output_path.write_bytes(JPEG_A)
    session.add_output('collage', output_path)

    assert client.get(f'/s/{TOKEN}/photo').status_code == 404
    session.complete()
    page = client.get(f'/s/{TOKEN}')
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert 'Real title' in html
    assert 'Real subtitle' in html
    assert '#654321' in html

    photo = client.get(f'/s/{TOKEN}/photo')
    assert photo.status_code == 200
    assert photo.get_data() == JPEG_A

    download = client.get(f'/s/{TOKEN}/download')
    assert download.status_code == 200
    assert download.get_data() == JPEG_A
    assert session.id[:8] in download.headers['Content-Disposition']


def test_real_guest_access_outbox_and_delivery_worker_round_trip(tmp_path):
    """Guest token + durable email outbox work with the real sharing modules."""
    from libs import delivery
    from libs.events import EventStore
    from libs.guest_access import GuestAccessStore
    from libs.sessions import SessionStore

    events_root = tmp_path / 'DCIM' / 'events'
    events_store = EventStore(events_root)
    sessions_store = SessionStore(events_root)
    event = events_store.create_event('Share event', branding={'title': 'Share title'})
    session = sessions_store.start(event, 'strip_4', {'backend': 'fake'})
    output_path = session.output_path('collage.jpg')
    output_path.write_bytes(JPEG_A)
    session.add_output('collage', output_path)
    session.complete()

    guest_access = GuestAccessStore(tmp_path / 'guest_tokens.json')
    token = guest_access.create(session.id, event['id'], ttl_seconds=3600)
    outbox = delivery.Outbox(tmp_path / 'delivery_outbox.json')
    adapters = delivery.build_adapters(
        email_settings={
            'enabled': True,
            'host': 'smtp.example.com',
            'port': 587,
            'user': '',
            'password_env': 'PHOTOBOOTH_SMTP_PASSWORD',
            'from_address': 'booth@example.com',
        },
        public_base_url='https://booth.example.com',
        whatsapp_enabled=True,
        email_enabled=True,
    )
    worker = delivery.DeliveryWorker(outbox, adapters)

    server = WebServer(
        save_directory=str(tmp_path / 'DCIM' / 'save'),
        admin_password='secret',
        events_store=events_store,
        sessions_store=sessions_store,
        guest_access=guest_access,
        outbox=outbox,
        delivery_worker=worker,
        sharing_config={
            'mode': 'lan',
            'base_url': 'https://booth.example.com',
            'whatsapp_enabled': True,
            'email_enabled': True,
            'public_gallery': False,
            'token_ttl_seconds': 3600,
        },
        public_gallery=False,
    )
    client = server.app.test_client()

    page = client.get(f'/s/{token}')
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert 'Share title' in html
    assert 'name="email"' in html
    assert 'Email delivery is not configured on this booth.</p>' not in html

    email = client.post(f'/s/{token}/email', json={'email': 'guest@example.com'})
    assert email.status_code == 202
    assert email.get_json()['state'] == 'queued'
    jobs = outbox.jobs()
    assert len(jobs) == 1
    job = jobs[0]
    assert job['channel'] == 'email'
    assert job['recipient'] == 'guest@example.com'
    assert job['session_id'] == session.id
    assert job['event_id'] == event['id']
    assert job['session_token'] == token
    assert job['output_path'] == str(output_path)

    whatsapp = client.get(f'/s/{token}/whatsapp')
    assert whatsapp.status_code == 302
    assert whatsapp.headers['Location'].startswith('https://wa.me/?text=')
    assert f'https://booth.example.com/s/{token}' in unquote(whatsapp.headers['Location'])

    guest_access.revoke(token)
    assert client.get(f'/s/{token}').status_code == 410
    assert client.get(f'/s/{token}/photo').status_code == 410
    assert client.post(f'/s/{token}/email', json={'email': 'guest@example.com'}).status_code == 410


def test_manifest_share_revoked_returns_410(tmp_path):
    session = make_session(tmp_path)
    session.data['share'] = {'token': TOKEN, 'revoked': True}
    booth = make_booth(tmp_path, sessions=[session])

    page = booth['client'].get(f'/s/{TOKEN}')
    photo = booth['client'].get(f'/s/{TOKEN}/photo')
    download = booth['client'].get(f'/s/{TOKEN}/download')

    assert page.status_code == 410
    assert photo.status_code == 410
    assert download.status_code == 410
    assert 'Alex' not in page.get_data(as_text=True)


def test_email_request_rejects_extra_fields(tmp_path):
    outbox = FakeOutbox()
    sharing_config = {
        'public_gallery': False,
        'email_enabled': True,
        'whatsapp_enabled': True,
        'public_base_url': None,
    }
    booth = make_booth(tmp_path, outbox=outbox, sharing_config=sharing_config)

    response = booth['client'].post(
        f'/s/{TOKEN}/email',
        json={'email': 'guest@example.com', 'cc': 'other@example.com'},
    )

    assert response.status_code == 400
    assert outbox.jobs == []
