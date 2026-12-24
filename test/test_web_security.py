"""Security tests: guest token scoping, legacy gating, admin isolation, no leaks.

Flask test client + fake stores + tmp_path only. No network/filesystem outside
tmp_path. These tests prove the properties required by Phase H1:

- a guest token cannot enumerate or read another session,
- a guest token cannot reach the admin area or event API,
- guest responses never expose filesystem paths or unshared originals,
- legacy gallery/image/collage/download stay admin-only unless explicitly public,
- existing admin/logs/editor/stats behavior is preserved.
"""

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))
sys.path.append(str(Path(__file__).resolve().parent))

from libs.web_server import WebServer  # noqa: E402
from test_guest_web import (  # noqa: E402
    EVENT_ID,
    JPEG_A,
    JPEG_B,
    ORIGINAL_A,
    OTHER_EVENT_ID,
    OTHER_SESSION_ID,
    OTHER_TOKEN,
    SESSION_ID,
    TOKEN,
    UNKNOWN_TOKEN,
    FakeGuestAccess,
    FakeOutbox,
    FakeSessionStore,
    make_booth,
    make_event,
    make_session,
    write_original,
)

LEGACY_SESSION = '20240101_120000'
LEGACY_JPEG = b'\xff\xd8\xff\xe0LEGACY\xff\xd9'


def write_legacy_collage(tmp_path):
    directory = Path(tmp_path) / 'DCIM' / 'save' / LEGACY_SESSION
    directory.mkdir(parents=True, exist_ok=True)
    collage_path = directory / 'collage.jpg'
    collage_path.write_bytes(LEGACY_JPEG)
    return collage_path


def login(client):
    response = client.post('/admin/login', data={'password': 'secret'})
    assert response.status_code == 302


def test_admin_rotation_invalidates_independent_clients(tmp_path):
    server = make_booth(tmp_path)['server']
    first, second = server.app.test_client(), server.app.test_client()
    login(first)
    login(second)
    server._refresh_admin_password_from_config('ADMIN_PASSWORD = changed')
    assert first.get('/admin').status_code == 302
    assert second.get('/admin').status_code == 302
    assert first.post('/admin/login', data={'password': 'changed'}).status_code == 302
    server._refresh_admin_password_from_config('ADMIN_PASSWORD =\n')
    assert first.get('/admin').status_code == 302


def test_private_gallery_routes_require_admin_login_by_default(tmp_path):
    write_legacy_collage(tmp_path)
    booth = make_booth(tmp_path, public_gallery=False)
    client = booth['client']

    for path in (
        '/',
        '/gallery',
        f'/collage/{LEGACY_SESSION}',
        f'/image/{LEGACY_SESSION}/collage.jpg',
        f'/download/{LEGACY_SESSION}/collage.jpg',
        '/download/all-photos',
    ):
        response = client.get(path)
        assert response.status_code == 302, path
        assert '/admin/login' in response.headers['Location'], path
        assert LEGACY_JPEG not in response.get_data()


def test_private_gallery_is_accessible_after_admin_login(tmp_path):
    write_legacy_collage(tmp_path)
    booth = make_booth(tmp_path, public_gallery=False)
    client = booth['client']
    login(client)

    assert client.get('/gallery').status_code == 200
    assert client.get(f'/collage/{LEGACY_SESSION}').status_code == 200
    image = client.get(f'/image/{LEGACY_SESSION}/collage.jpg')
    assert image.status_code == 200
    assert image.get_data() == LEGACY_JPEG
    download = client.get(f'/download/{LEGACY_SESSION}/collage.jpg')
    assert download.status_code == 200
    assert 'attachment' in download.headers['Content-Disposition']


def test_public_gallery_flag_enables_legacy_routes_without_login(tmp_path):
    write_legacy_collage(tmp_path)
    booth = make_booth(tmp_path, public_gallery=True)
    client = booth['client']

    assert client.get('/gallery').status_code == 200
    image = client.get(f'/image/{LEGACY_SESSION}/collage.jpg')
    assert image.status_code == 200
    assert image.get_data() == LEGACY_JPEG


def test_guest_token_cannot_unlock_private_legacy_gallery(tmp_path):
    write_legacy_collage(tmp_path)
    booth = make_booth(tmp_path, public_gallery=False)
    client = booth['client']

    for path in (
        f'/gallery?token={TOKEN}',
        f'/image/{LEGACY_SESSION}/collage.jpg?token={TOKEN}',
        f'/download/{LEGACY_SESSION}/collage.jpg?token={TOKEN}',
        f'/collage/{LEGACY_SESSION}?token={TOKEN}',
    ):
        response = client.get(path)
        assert response.status_code == 302, path
        assert '/admin/login' in response.headers['Location'], path
        assert LEGACY_JPEG not in response.get_data()


def test_guest_token_cannot_reach_admin_area_or_event_api(tmp_path):
    booth = make_booth(tmp_path)
    client = booth['client']

    for path in ('/admin', '/admin/events', '/admin/logs', '/admin/editor', '/api/events'):
        response = client.get(path)
        assert response.status_code in (302, 401), path
        assert 'Admin menu' not in response.get_data(as_text=True)

    page = client.get(f'/s/{TOKEN}').get_data(as_text=True)
    assert 'Admin menu' not in page
    assert 'config.ini' not in page
    assert '/admin' not in page


def test_guest_photo_serves_only_rendered_output_never_originals(tmp_path):
    booth = make_booth(tmp_path)
    write_original(tmp_path, data=ORIGINAL_A)
    client = booth['client']

    for path in (
        f'/s/{TOKEN}/photo',
        f'/s/{TOKEN}/photo?file=originals/00.jpg',
        f'/s/{TOKEN}/photo?path=../../originals/00.jpg',
        f'/s/{TOKEN}/download?file=originals/00.jpg',
        f'/s/{TOKEN}/download?path=../../originals/00.jpg',
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        body = response.get_data()
        assert body == JPEG_A, path
        assert ORIGINAL_A not in body, path


def test_guest_cannot_fetch_original_by_guessing_a_route(tmp_path):
    booth = make_booth(tmp_path)
    write_original(tmp_path, data=ORIGINAL_A)
    client = booth['client']

    for path in (
        f'/s/{TOKEN}/originals/00.jpg',
        f'/s/{TOKEN}/outputs/../originals/00.jpg',
        f'/s/{TOKEN}/../{SESSION_ID}/photo',
        '/originals/00.jpg',
    ):
        response = client.get(path)
        assert response.status_code != 200, path
        assert ORIGINAL_A not in response.get_data(), path


def test_guest_token_cannot_read_another_session(tmp_path):
    event = make_event()
    other_event = make_event(event_id=OTHER_EVENT_ID, name='Other', title='Other title')
    session = make_session(tmp_path, event=event, data=JPEG_A)
    other_session = make_session(tmp_path, event=other_event, session_id=OTHER_SESSION_ID, data=JPEG_B)
    records = {
        TOKEN: {'session_id': SESSION_ID, 'event_id': EVENT_ID, 'expires_at': '2035-01-01T00:00:00+00:00'},
        OTHER_TOKEN: {
            'session_id': OTHER_SESSION_ID,
            'event_id': OTHER_EVENT_ID,
            'expires_at': '2035-01-01T00:00:00+00:00',
        },
    }
    booth = make_booth(tmp_path, sessions=[session, other_session], records=records)
    client = booth['client']

    page = client.get(f'/s/{TOKEN}').get_data(as_text=True)
    photo = client.get(f'/s/{TOKEN}/photo')
    download = client.get(f'/s/{TOKEN}/download')

    assert OTHER_SESSION_ID not in page
    assert 'Other title' not in page
    assert JPEG_B not in photo.get_data()
    assert JPEG_B not in download.get_data()
    assert set(booth['sessions_store'].find_calls) == {SESSION_ID}
    assert OTHER_SESSION_ID not in booth['sessions_store'].find_calls


def test_guest_responses_never_expose_filesystem_paths(tmp_path):
    booth = make_booth(tmp_path)
    client = booth['client']

    for path in (
        f'/s/{TOKEN}',
        f'/s/{TOKEN}/photo',
        f'/s/{TOKEN}/download',
        f'/s/{UNKNOWN_TOKEN}',
    ):
        response = client.get(path)
        body = response.get_data()
        assert str(tmp_path).encode() not in body, path
        assert b'originals' not in body, path
        assert b'DCIM' not in body, path
        assert b'/sessions/' not in body, path
        for value in response.headers.values():
            assert str(tmp_path) not in value, path


def test_guest_download_filename_has_no_path_separators(tmp_path):
    booth = make_booth(tmp_path)
    response = booth['client'].get(f'/s/{TOKEN}/download')
    disposition = response.headers['Content-Disposition']

    filename = disposition.split('filename=', 1)[1]
    assert '/' not in filename
    assert '\\' not in filename


def test_guest_routes_are_stateless_and_do_not_set_cookies(tmp_path):
    booth = make_booth(tmp_path)

    for path in (f'/s/{TOKEN}', f'/s/{TOKEN}/photo', f'/s/{TOKEN}/download'):
        response = booth['client'].get(path)
        assert 'Set-Cookie' not in response.headers, path


def test_error_pages_hide_exception_details(tmp_path):
    class ExplodingSessionStore:
        def __init__(self):
            self.find_calls = []

        def find(self, session_id):
            self.find_calls.append(session_id)
            raise RuntimeError(f'boom secret {tmp_path}/private/originals/00.jpg')

    booth = make_booth(tmp_path, sessions_store=ExplodingSessionStore())

    response = booth['client'].get(f'/s/{TOKEN}')

    assert response.status_code in (404, 500)
    body = response.get_data(as_text=True)
    assert 'boom' not in body
    assert str(tmp_path) not in body
    assert 'originals' not in body


def test_token_shape_rejects_traversal_and_never_reads_files(tmp_path):
    booth = make_booth(tmp_path)
    client = booth['client']
    config_file = Path(__file__).resolve().parents[1] / 'config.ini'
    assert config_file.is_file()

    for token in ('..', '../../config.ini', '%2e%2e%2f%2e%2e%2fconfig.ini', 'a' * 500):
        response = client.get(f'/s/{token}')
        assert response.status_code != 200, token
        body = response.get_data(as_text=True)
        assert '[Global]' not in body, token
        assert 'ADMIN_PASSWORD' not in body, token


def test_email_error_responses_do_not_leak_session_data(tmp_path):
    outbox = FakeOutbox()
    booth = make_booth(tmp_path, outbox=outbox)
    client = booth['client']

    invalid = client.post(f'/s/{TOKEN}/email', json={'email': 'nope'})
    assert invalid.status_code == 400
    assert 'Alex' not in invalid.get_data(as_text=True)
    assert str(tmp_path) not in invalid.get_data(as_text=True)

    unknown = client.post(f'/s/{UNKNOWN_TOKEN}/email', json={'email': 'guest@example.com'})
    assert unknown.status_code == 404
    assert 'Alex' not in unknown.get_data(as_text=True)
    assert outbox.jobs == []


def test_forged_admin_session_cookie_is_rejected(tmp_path):
    booth = make_booth(tmp_path)
    client = booth['client']
    with client.session_transaction() as session:
        session['is_admin_authenticated'] = False

    assert client.get('/api/events').status_code == 401
    response = client.get('/admin/events')
    assert response.status_code == 302
    assert '/admin/login' in response.headers['Location']


def test_existing_admin_logs_editor_and_stats_behavior_is_preserved(tmp_path):
    booth = make_booth(tmp_path)
    client = booth['client']

    for path in ('/admin', '/admin/logs', '/admin/editor', '/api/admin/logs', '/stats'):
        response = client.get(path)
        assert response.status_code == 302, path
        assert '/admin/login' in response.headers['Location'], path

    login(client)

    assert client.get('/admin').status_code == 200
    assert client.get('/admin/logs').status_code == 200
    assert client.get('/admin/editor').status_code == 200
    assert client.get('/api/admin/logs').status_code == 200
    assert client.get('/stats').status_code == 200


def test_guest_token_routes_stay_public_even_when_gallery_is_private(tmp_path):
    booth = make_booth(tmp_path, public_gallery=False)

    assert booth['client'].get(f'/s/{TOKEN}').status_code == 200
    assert booth['client'].get(f'/s/{TOKEN}/photo').status_code == 200
