"""Operator event management: /admin/events page and /api/events CRUD.

Fake EventStore only; Flask test client; no filesystem writes outside tmp_path.
"""

import sys
import uuid
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEST_DIR = Path(__file__).resolve().parent
sys.path.append(str(PROJECT_ROOT))
sys.path.append(str(TEST_DIR))

from libs.web_server import WebServer  # noqa: E402
from test_guest_web import make_booth  # noqa: E402

EVENT_ID = 'a' * 32
OTHER_EVENT_ID = 'c' * 32


def make_event(event_id=EVENT_ID, name='Wedding', settings=None, branding=None):
    return {
        'schema_version': 1,
        'id': event_id,
        'name': name,
        'created_at': '2026-01-01T00:00:00+00:00',
        'updated_at': '2026-01-01T00:00:00+00:00',
        'settings': settings or {'countdown': 3, 'share_enabled': True, 'public_gallery': False},
        'branding': branding or {'title': name, 'subtitle': '', 'accent_color': '#123456', 'logo': ''},
        'assets': {},
    }


class FakeEventStore:
    def __init__(self, events=None, active_event_id=None):
        self.events = {event['id']: dict(event) for event in events or []}
        self.active_event_id = active_event_id
        self.created = []
        self.saved = []

    def list_events(self):
        return [dict(event) for event in self.events.values()]

    def get_event(self, event_id):
        if event_id not in self.events:
            raise FileNotFoundError(event_id)
        return dict(self.events[event_id])

    def create_event(self, name, settings=None, branding=None):
        event = make_event(event_id=uuid.uuid4().hex, name=name, settings=settings, branding=branding)
        self.events[event['id']] = event
        self.created.append(dict(event))
        return dict(event)

    def duplicate_event(self, event_id, name=None):
        source = self.get_event(event_id)
        duplicate = dict(source)
        duplicate['id'] = uuid.uuid4().hex
        duplicate['name'] = name or f"{source['name']} copy"
        self.events[duplicate['id']] = duplicate
        return dict(duplicate)

    def save_event(self, event):
        if event.get('id') not in self.events:
            raise FileNotFoundError(event.get('id'))
        self.events[event['id']] = dict(event)
        self.saved.append(dict(event))
        return dict(event)

    def get_active_event_id(self):
        return self.active_event_id

    def set_active_event_id(self, event_id):
        if event_id is not None and event_id not in self.events:
            raise FileNotFoundError(event_id)
        self.active_event_id = event_id


def make_admin_booth(tmp_path, events=None, active_event_id=None, events_store=None):
    if events_store is None:
        events_store = FakeEventStore(events=events or [make_event()], active_event_id=active_event_id)
    booth = make_booth(tmp_path, events_store=events_store)
    client = booth['client']
    login_response = client.post('/admin/login', data={'password': 'secret'})
    assert login_response.status_code == 302
    booth['events_store'] = events_store
    return booth


def test_admin_events_page_requires_login(tmp_path):
    booth = make_booth(tmp_path, events_store=FakeEventStore(events=[make_event()]))

    response = booth['client'].get('/admin/events')

    assert response.status_code == 302
    assert '/admin/login' in response.headers['Location']


def test_admin_events_page_lists_events_after_login(tmp_path):
    booth = make_admin_booth(tmp_path)

    response = booth['client'].get('/admin/events')

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'Wedding' in html
    assert '/api/events' in html


def test_admin_events_page_is_honest_when_store_missing(tmp_path):
    booth = make_booth(tmp_path, events_store=None)
    booth['client'].post('/admin/login', data={'password': 'secret'})

    response = booth['client'].get('/admin/events')

    assert response.status_code == 200
    assert 'not configured' in response.get_data(as_text=True).lower()


def test_events_api_requires_admin_auth(tmp_path):
    booth = make_booth(tmp_path, events_store=FakeEventStore(events=[make_event()]))

    for method, path in (
        ('get', '/api/events'),
        ('get', f'/api/events/{EVENT_ID}'),
        ('post', '/api/events'),
        ('put', f'/api/events/{EVENT_ID}'),
        ('post', f'/api/events/{EVENT_ID}/duplicate'),
        ('post', f'/api/events/{EVENT_ID}/activate'),
    ):
        response = getattr(booth['client'], method)(path, json={})
        assert response.status_code == 401, (method, path)
        assert 'Wedding' not in response.get_data(as_text=True)


def test_events_api_honest_when_store_missing(tmp_path):
    booth = make_booth(tmp_path, events_store=None)
    booth['client'].post('/admin/login', data={'password': 'secret'})

    response = booth['client'].get('/api/events')

    assert response.status_code == 503
    payload = response.get_json()
    assert payload['code'] == 'events_unavailable'
    assert 'not configured' in payload['error'].lower()


def test_list_events_returns_active_id(tmp_path):
    booth = make_admin_booth(tmp_path, events=[make_event()], active_event_id=EVENT_ID)

    response = booth['client'].get('/api/events')

    assert response.status_code == 200
    payload = response.get_json()
    assert payload['active_event_id'] == EVENT_ID
    assert [event['id'] for event in payload['events']] == [EVENT_ID]


def test_create_event_persists_name_settings_and_branding(tmp_path):
    booth = make_admin_booth(tmp_path, events=[])
    payload = {
        'name': '  Birthday  ',
        'settings': {'countdown': 5, 'share_enabled': True, 'public_gallery': False},
        'branding': {'title': 'Happy Birthday', 'subtitle': 'Party', 'accent_color': '#a1b2c3', 'logo': ''},
    }

    response = booth['client'].post('/api/events', json=payload)

    assert response.status_code == 201
    event = response.get_json()['event']
    assert event['name'] == 'Birthday'
    assert event['settings']['countdown'] == 5
    assert event['branding']['accent_color'] == '#a1b2c3'
    assert len(booth['events_store'].created) == 1


@pytest.mark.parametrize(
    'payload',
    [
        {},
        {'name': ''},
        {'name': '   '},
        {'name': 123},
        {'name': 'x' * 121},
        {'name': 'bad\x00name'},
        {'name': 'ok', 'settings': 'not-a-dict'},
        {'name': 'ok', 'settings': {'countdown': 'soon'}},
        {'name': 'ok', 'settings': {'public_gallery': 'yes'}},
        {'name': 'ok', 'settings': {'share_enabled': 1}},
        {'name': 'ok', 'branding': 'not-a-dict'},
        {'name': 'ok', 'branding': {'accent_color': 'red'}},
        {'name': 'ok', 'branding': {'accent_color': '#12345'}},
        {'name': 'ok', 'branding': {'title': 5}},
        {'name': 'ok', 'branding': {'logo': '../secret.png'}},
        {'name': 'ok', 'branding': {'logo': 'sub/dir/logo.png'}},
    ],
)
def test_create_event_rejects_invalid_input(tmp_path, payload):
    booth = make_admin_booth(tmp_path, events=[])

    response = booth['client'].post('/api/events', json=payload)

    assert response.status_code == 400, payload
    assert 'error' in response.get_json()
    assert booth['events_store'].created == []


def test_get_event_returns_event(tmp_path):
    booth = make_admin_booth(tmp_path)

    response = booth['client'].get(f'/api/events/{EVENT_ID}')

    assert response.status_code == 200
    assert response.get_json()['event']['name'] == 'Wedding'


def test_get_unknown_or_invalid_event_is_404(tmp_path):
    booth = make_admin_booth(tmp_path)
    client = booth['client']

    assert client.get(f'/api/events/{OTHER_EVENT_ID}').status_code == 404
    assert client.get('/api/events/' + 'A' * 32).status_code == 400
    traversal = client.get('/api/events/..%2F..%2Fconfig.ini')
    assert traversal.status_code in (302, 404)
    assert '[Global]' not in traversal.get_data(as_text=True)


def test_update_event_saves_changes(tmp_path):
    booth = make_admin_booth(tmp_path)
    event = booth['events_store'].get_event(EVENT_ID)
    event['name'] = 'Renamed'
    event['settings']['public_gallery'] = True

    response = booth['client'].put(f'/api/events/{EVENT_ID}', json=event)

    assert response.status_code == 200
    saved = booth['events_store'].get_event(EVENT_ID)
    assert saved['name'] == 'Renamed'
    assert saved['settings']['public_gallery'] is True


def test_update_event_ignores_server_managed_fields(tmp_path):
    booth = make_admin_booth(tmp_path)
    event = booth['events_store'].get_event(EVENT_ID)

    # booth-api.yaml: id/schema_version/timestamps are server-managed and ignored.
    response = booth['client'].put(
        f'/api/events/{EVENT_ID}',
        json={'id': OTHER_EVENT_ID, 'schema_version': 99, 'name': 'Managed fields ignored'},
    )

    assert response.status_code == 200
    assert booth['events_store'].get_event(EVENT_ID)['name'] == 'Managed fields ignored'


def test_update_event_rejects_unknown_fields_and_invalid_values(tmp_path):
    booth = make_admin_booth(tmp_path)

    assert booth['client'].put(f'/api/events/{EVENT_ID}', json={'surprise': 1}).status_code == 400
    assert booth['client'].put(f'/api/events/{EVENT_ID}', json={'name': ''}).status_code == 400
    assert booth['client'].put('/api/events/' + 'A' * 32, json={'name': 'x'}).status_code == 400
    assert booth['client'].put(f'/api/events/{OTHER_EVENT_ID}', json={'name': 'x'}).status_code == 404


def test_update_event_applies_partial_changes(tmp_path):
    booth = make_admin_booth(tmp_path)
    original = booth['events_store'].get_event(EVENT_ID)

    response = booth['client'].put(
        f'/api/events/{EVENT_ID}',
        json={'settings': {'countdown': 9, 'share_enabled': True, 'public_gallery': False}},
    )

    assert response.status_code == 200
    updated = booth['events_store'].get_event(EVENT_ID)
    assert updated['settings']['countdown'] == 9
    assert updated['name'] == original['name']
    assert updated['branding'] == original['branding']


def test_duplicate_event_creates_independent_copy(tmp_path):
    booth = make_admin_booth(tmp_path)

    response = booth['client'].post(f'/api/events/{EVENT_ID}/duplicate', json={})

    assert response.status_code == 201
    duplicate = response.get_json()['event']
    assert duplicate['id'] != EVENT_ID
    assert duplicate['settings'] == booth['events_store'].get_event(EVENT_ID)['settings']
    assert len(booth['events_store'].events) == 2


def test_duplicate_event_validates_optional_name_and_unknown_id(tmp_path):
    booth = make_admin_booth(tmp_path)
    client = booth['client']

    assert client.post(f'/api/events/{EVENT_ID}/duplicate', json={'name': ''}).status_code == 400
    assert client.post(f'/api/events/{OTHER_EVENT_ID}/duplicate', json={}).status_code == 404
    assert client.post('/api/events/' + 'A' * 32 + '/duplicate', json={}).status_code == 400


def test_activate_event_sets_active_pointer(tmp_path):
    booth = make_admin_booth(tmp_path, events=[make_event()], active_event_id=None)

    response = booth['client'].post(f'/api/events/{EVENT_ID}/activate', json={})

    assert response.status_code == 200
    assert response.get_json()['active_event_id'] == EVENT_ID
    assert booth['events_store'].active_event_id == EVENT_ID


def test_activate_unknown_event_is_404(tmp_path):
    booth = make_admin_booth(tmp_path)

    response = booth['client'].post(f'/api/events/{OTHER_EVENT_ID}/activate', json={})

    assert response.status_code == 404
    assert booth['events_store'].active_event_id is None


@pytest.mark.parametrize(
    ('method', 'path'),
    [
        ('post', '/api/events'),
        ('put', f'/api/events/{EVENT_ID}'),
        ('post', f'/api/events/{EVENT_ID}/duplicate'),
        ('post', f'/api/events/{EVENT_ID}/activate'),
    ],
)
def test_mutations_reject_cross_origin_requests(tmp_path, method, path):
    booth = make_admin_booth(tmp_path)
    payload = booth['events_store'].get_event(EVENT_ID)

    response = getattr(booth['client'], method)(
        path,
        json=payload,
        headers={'Origin': 'http://evil.example'},
    )

    assert response.status_code == 403
    assert booth['events_store'].saved == []
    assert booth['events_store'].created == []


def test_mutations_allow_same_origin_requests(tmp_path):
    booth = make_admin_booth(tmp_path, events=[])

    response = booth['client'].post(
        '/api/events',
        json={'name': 'Same origin'},
        headers={'Origin': 'http://localhost'},
    )

    assert response.status_code == 201


def test_events_api_never_returns_filesystem_paths(tmp_path):
    booth = make_admin_booth(tmp_path)

    for path in ('/api/events', f'/api/events/{EVENT_ID}'):
        body = booth['client'].get(path).get_data(as_text=True)
        assert str(tmp_path) not in body
        assert 'DCIM' not in body


def test_real_event_store_crud_round_trip(tmp_path):
    """Operator routes work with the real libs.events.EventStore."""
    from libs.events import EventStore

    events_root = tmp_path / 'DCIM' / 'events'
    events_store = EventStore(events_root)
    booth = make_booth(tmp_path, events_store=events_store)
    client = booth['client']
    login_response = client.post('/admin/login', data={'password': 'secret'})
    assert login_response.status_code == 302

    created = client.post(
        '/api/events',
        json={
            'name': 'Real event',
            'settings': {'countdown': 4, 'share_enabled': True, 'public_gallery': False},
            'branding': {'title': 'Real branding', 'accent_color': '#0f766e'},
        },
    )
    assert created.status_code == 201
    event = created.get_json()['event']
    event_id = event['id']
    assert (events_root / event_id / 'event.json').is_file()

    listed = client.get('/api/events').get_json()
    assert [item['id'] for item in listed['events']] == [event_id]

    updated = client.put(f'/api/events/{event_id}', json={'settings': {'countdown': 8, 'share_enabled': False}})
    assert updated.status_code == 200
    assert updated.get_json()['event']['settings']['countdown'] == 8
    assert updated.get_json()['event']['name'] == 'Real event'

    duplicated = client.post(f'/api/events/{event_id}/duplicate', json={})
    assert duplicated.status_code == 201
    duplicate_id = duplicated.get_json()['event']['id']
    assert duplicate_id != event_id

    activated = client.post(f'/api/events/{event_id}/activate', json={})
    assert activated.status_code == 200
    assert events_store.get_active_event_id() == event_id


def test_create_and_duplicate_reject_unknown_fields(tmp_path):
    booth = make_admin_booth(tmp_path, events=[])

    assert booth['client'].post('/api/events', json={'name': 'ok', 'surprise': 1}).status_code == 400
    assert booth['events_store'].created == []
    assert booth['client'].post(f'/api/events/{EVENT_ID}/duplicate', json={'surprise': 1}).status_code == 400


class FakeDeliveryOutbox:
    def __init__(self, jobs=None, retry_error=None):
        self._jobs = [dict(job) for job in jobs or []]
        self.retried = []
        self.retry_error = retry_error

    def jobs(self):
        return [dict(job) for job in self._jobs]

    def retry(self, job_id):
        if self.retry_error is not None:
            raise self.retry_error
        for job in self._jobs:
            if job['id'] == job_id:
                job['state'] = 'queued'
                self.retried.append(job_id)
                return dict(job)
        raise KeyError(job_id)


def make_delivery_job(job_id='e' * 32, state='failed'):
    return {
        'id': job_id,
        'channel': 'email',
        'session_id': 'b' * 32,
        'recipient': 'guest@example.com',
        'state': state,
        'attempts': 3,
        'last_error': 'smtp timeout',
        'updated_at': '2026-01-01T00:00:00+00:00',
        'output_path': '/secret/path/outputs/collage.jpg',
        'session_token': 'guest-token-aaaaaaaaaa',
    }


def test_delivery_jobs_requires_admin_auth(tmp_path):
    booth = make_booth(tmp_path, outbox=FakeDeliveryOutbox([make_delivery_job()]))

    response = booth['client'].get('/api/delivery/jobs')

    assert response.status_code == 401
    assert 'guest@example.com' not in response.get_data(as_text=True)


def test_delivery_jobs_is_honest_without_outbox(tmp_path):
    booth = make_admin_booth(tmp_path, events=[])

    response = booth['client'].get('/api/delivery/jobs')

    assert response.status_code == 200
    payload = response.get_json()
    assert payload['available'] is False
    assert payload['jobs'] == []
    assert 'not configured' in payload['message'].lower()


def test_delivery_jobs_lists_compact_safe_fields(tmp_path):
    booth = make_booth(tmp_path, outbox=FakeDeliveryOutbox([make_delivery_job()]))
    booth['client'].post('/admin/login', data={'password': 'secret'})

    response = booth['client'].get('/api/delivery/jobs')

    assert response.status_code == 200
    payload = response.get_json()
    assert payload['available'] is True
    job = payload['jobs'][0]
    assert job['id'] == 'e' * 32
    assert job['channel'] == 'email'
    assert job['recipient'] == 'guest@example.com'
    assert job['state'] == 'failed'
    assert job['attempts'] == 3
    assert job['last_error'] == 'smtp timeout'
    assert 'updated_at' in job
    assert 'output_path' not in job
    assert 'session_token' not in job


def test_delivery_retry_requires_auth_and_same_origin(tmp_path):
    outbox = FakeDeliveryOutbox([make_delivery_job()])
    booth = make_booth(tmp_path, outbox=outbox)

    assert booth['client'].post(f'/api/delivery/jobs/{"e" * 32}/retry', json={}).status_code == 401

    booth['client'].post('/admin/login', data={'password': 'secret'})
    cross_origin = booth['client'].post(
        f'/api/delivery/jobs/{"e" * 32}/retry',
        json={},
        headers={'Origin': 'http://evil.example'},
    )
    assert cross_origin.status_code == 403
    assert outbox.retried == []


def test_delivery_retry_requeues_failed_job(tmp_path):
    outbox = FakeDeliveryOutbox([make_delivery_job()])
    booth = make_booth(tmp_path, outbox=outbox)
    booth['client'].post('/admin/login', data={'password': 'secret'})

    response = booth['client'].post(f'/api/delivery/jobs/{"e" * 32}/retry', json={})

    assert response.status_code == 200
    assert response.get_json()['job']['state'] == 'queued'
    assert outbox.retried == ['e' * 32]


def test_delivery_retry_unknown_job_is_404(tmp_path):
    outbox = FakeDeliveryOutbox([], retry_error=KeyError('missing'))
    booth = make_booth(tmp_path, outbox=outbox)
    booth['client'].post('/admin/login', data={'password': 'secret'})

    response = booth['client'].post(f'/api/delivery/jobs/{"e" * 32}/retry', json={})

    assert response.status_code == 404


def test_delivery_retry_not_retryable_is_409(tmp_path):
    outbox = FakeDeliveryOutbox([], retry_error=ValueError('only failed or uncertain jobs can be retried'))
    booth = make_booth(tmp_path, outbox=outbox)
    booth['client'].post('/admin/login', data={'password': 'secret'})

    response = booth['client'].post(f'/api/delivery/jobs/{"e" * 32}/retry', json={})

    assert response.status_code == 409


def test_delivery_retry_without_outbox_is_honest(tmp_path):
    booth = make_admin_booth(tmp_path, events=[])

    response = booth['client'].post(f'/api/delivery/jobs/{"e" * 32}/retry', json={})

    assert response.status_code == 503
    assert 'not configured' in response.get_json()['error'].lower()


def test_events_page_shows_honest_sharing_labels(tmp_path):
    sharing_config = {
        'public_gallery': False,
        'email_enabled': False,
        'whatsapp_enabled': True,
        'base_url': 'http://192.168.1.25:5000',
    }
    booth = make_booth(
        tmp_path,
        events_store=FakeEventStore(events=[make_event()]),
        sharing_config=sharing_config,
    )
    booth['client'].post('/admin/login', data={'password': 'secret'})

    html = booth['client'].get('/admin/events').get_data(as_text=True)

    assert 'Local network only' in html
    assert 'same Wi-Fi' in html
    assert 'WhatsApp handoff available' in html
    assert 'Email delivery not configured' in html
    assert 'Public link configured' not in html


def test_events_page_shows_public_link_label(tmp_path):
    sharing_config = {
        'public_gallery': True,
        'email_enabled': True,
        'whatsapp_enabled': True,
        'base_url': 'https://booth.example.com',
    }
    booth = make_booth(
        tmp_path,
        events_store=FakeEventStore(events=[make_event()]),
        outbox=FakeDeliveryOutbox([]),
        sharing_config=sharing_config,
        public_gallery=True,
    )
    booth['client'].post('/admin/login', data={'password': 'secret'})

    html = booth['client'].get('/admin/events').get_data(as_text=True)

    assert 'Public link configured' in html
    assert 'booth.example.com' in html
    assert 'Email delivery configured' in html
    assert 'Public gallery: enabled' in html


def test_events_page_shows_sharing_not_configured(tmp_path):
    sharing_config = {
        'public_gallery': False,
        'email_enabled': False,
        'whatsapp_enabled': True,
        'base_url': None,
    }
    booth = make_booth(
        tmp_path,
        events_store=FakeEventStore(events=[make_event()]),
        sharing_config=sharing_config,
    )
    booth['client'].post('/admin/login', data={'password': 'secret'})

    html = booth['client'].get('/admin/events').get_data(as_text=True)

    assert 'Sharing not configured' in html
    assert 'WhatsApp handoff not configured' in html


def test_events_page_has_delivery_queue_section(tmp_path):
    booth = make_booth(
        tmp_path,
        events_store=FakeEventStore(events=[make_event()]),
        outbox=FakeDeliveryOutbox([]),
    )
    booth['client'].post('/admin/login', data={'password': 'secret'})

    html = booth['client'].get('/admin/events').get_data(as_text=True)

    assert 'Delivery queue' in html
    assert '/api/delivery/jobs' in html
