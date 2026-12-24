"""Selected-history sharing uses existing durable tokens without issuing any."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.append(str(Path(__file__).resolve().parents[1]))

from libs.events import EventStore
from libs.guest_access import GuestAccessStore
from libs.sessions import SessionStore


@pytest.fixture
def history(tmp_path):
    clock = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    events = EventStore(tmp_path / 'events')
    sessions = SessionStore(tmp_path / 'events')
    event = events.create_event('Disposable sharing history')
    guests = GuestAccessStore(tmp_path / 'guest-access.json', clock=lambda: clock[0])
    records = []
    for _ in range(2):
        session = sessions.start(event, 'strip', {'backend': 'fake'})
        session.complete()
        token = guests.create(session.id, session.event_id, ttl_seconds=60)
        session.data['share'] = {'token': token, 'revoked': False}
        session.save()
        records.append(session)
    app = SimpleNamespace(
        event_store=events, session_store=sessions, guest_access=guests,
        save_directory=str(tmp_path / 'save'), SHARE=True,
        web_server=SimpleNamespace(is_running=lambda: True),
        _resolved_share_base=lambda: 'https://photos.example.test/booth',
        # This unrelated kiosk state must never be used for history sharing.
        get_share_state=lambda: {'url': 'https://wrong.example.test/s/last-session'},
    )
    return app, records, clock


def tree_bytes(root):
    return {str(path.relative_to(root)): path.read_bytes()
            for path in root.rglob('*') if path.is_file()}


def test_archive_gallery_requires_delivered_job_for_that_session(history, tmp_path):
    from libs.delivery import Outbox
    from libs.operator_sharing import selected_session_share_status
    app, records, _ = history
    app.FRAMEDAYS_SHARE_URL = 'https://example.test/album'
    app.delivery_outbox = Outbox(tmp_path / 'outbox.json')
    session = records[0]
    job = app.delivery_outbox.enqueue(
        'public_link', session.id, str(session.output_path('collage_web.jpg')),
        link=app.FRAMEDAYS_SHARE_URL, event_id=session.event_id)
    assert not selected_session_share_status(app, session)['available']
    app.delivery_outbox.mark_delivered(job['id'])
    assert selected_session_share_status(app, session)['url'] == app.FRAMEDAYS_SHARE_URL
    assert not selected_session_share_status(app, records[1])['available']


def test_selected_session_uses_saved_authorized_token_without_writes(history, tmp_path):
    from libs.operator_sharing import selected_session_share_status

    app, records, _ = history
    before = tree_bytes(tmp_path)
    for session in records:
        result = selected_session_share_status(app, session)
        assert result['available'] is True
        assert result['url'] == 'https://photos.example.test/booth/s/' + session.data['share']['token']
        assert result['session_id'] == session.id
        assert result['event_id'] == session.event_id
        assert result['kind'] == 'public'
    assert tree_bytes(tmp_path) == before


def test_local_guest_url_is_labelled_same_wifi(history):
    from libs.operator_sharing import selected_session_share_status

    app, records, _ = history
    app._resolved_share_base = lambda: 'http://192.168.1.23:8080'
    result = selected_session_share_status(app, records[0])
    assert result['available'] is True
    assert result['url'] == 'http://192.168.1.23:8080/s/' + records[0].data['share']['token']
    assert result['kind'] == 'local'
    assert 'same wi-fi' in result['label'].lower()


@pytest.mark.parametrize('failure,reason', [
    ('missing', 'no saved'), ('malformed', 'unknown'), ('unknown', 'unknown'),
    ('wrong_session', 'match'), ('wrong_event', 'match'),
    ('expired', 'expired'), ('revoked', 'revoked'),
    ('disabled', 'disabled'), ('server_stopped', 'server'),
    ('server_missing', 'server'), ('unconfigured', 'configured'),
    ('invalid_base', 'unavailable'), ('no_store', 'unavailable'),
    ('active', 'completed'), ('abandoned', 'completed'), ('no_selection', 'select'),
])
def test_sharing_fails_closed_for_unusable_selected_session(history, tmp_path, failure, reason):
    from libs.operator_sharing import selected_session_share_status

    app, records, clock = history
    session = records[0]
    if failure == 'missing':
        session.data.pop('share')
    elif failure == 'malformed':
        session.data['share']['token'] = '../not-a-token'
    elif failure == 'unknown':
        session.data['share']['token'] = 'UnknownToken1234567890'
    elif failure == 'wrong_session':
        session.data['share']['token'] = records[1].data['share']['token']
    elif failure == 'wrong_event':
        session.data['share']['token'] = app.guest_access.create(session.id, 'other-event')
    elif failure == 'expired':
        clock[0] += timedelta(seconds=60)
    elif failure == 'revoked':
        app.guest_access.revoke(session.data['share']['token'])
    elif failure == 'disabled':
        app.SHARE = False
    elif failure == 'server_stopped':
        app.web_server.is_running = lambda: False
    elif failure == 'server_missing':
        app.web_server = None
    elif failure == 'unconfigured':
        app._resolved_share_base = lambda: None
    elif failure == 'invalid_base':
        app._resolved_share_base = lambda: 'javascript:alert(1)'
    elif failure == 'no_store':
        app.guest_access = None
    elif failure in ('active', 'abandoned'):
        session = app.session_store.start(session.data['event_snapshot'], 'strip', {})
        if failure == 'abandoned':
            session.abandon()
    elif failure == 'no_selection':
        session = None
    before = tree_bytes(tmp_path)
    result = selected_session_share_status(app, session)
    assert result['available'] is False
    assert not result.get('url')
    assert reason in result['label'].lower()
    assert tree_bytes(tmp_path) == before


def require_widgets():
    if os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1':
        pytest.skip('set PHOTOBOOTH_KIVY_WIDGET_TESTS=1 for real widget checks')
    os.environ.setdefault('KIVY_NO_FILELOG', '1')
    os.environ.setdefault('KIVY_NO_ARGS', '1')


def test_history_selection_opens_real_qr_for_each_selected_token(history, tmp_path):
    require_widgets()
    from kivy.clock import Clock
    from libs.operator_views import SessionsView
    from libs.screens import QRCodePopup

    app, records, _ = history
    before = tree_bytes(tmp_path)
    view = SessionsView(app)
    try:
        previous_popup = None
        for session in records:
            index = next(i for i, row in enumerate(view._rows) if row['id'] == session.id)
            view.select_row(index)
            if previous_popup is not None:
                assert previous_popup.parent is None
            assert view.share_button.disabled is False
            assert view.on_share_action() is True
            popup = view.qr_popup
            assert isinstance(popup, QRCodePopup)
            expected_url = 'https://photos.example.test/booth/s/' + session.data['share']['token']
            assert popup._url == expected_url
            assert popup.hint_label.text == expected_url
            deadline = time.monotonic() + 3
            while popup.qr_image.texture is None and time.monotonic() < deadline:
                Clock.tick()
                time.sleep(0.01)
            assert popup.qr_image.texture is not None
            assert QRCodePopup._png_cache[expected_url].startswith(b'\x89PNG\r\n\x1a\n')
            previous_popup = popup
        assert tree_bytes(tmp_path) == before
        app.guest_access.revoke(records[-1].data['share']['token'])
        assert view.on_share_action() is False
        assert view.share_button.disabled is True
        assert 'revoked' in view.sharing_label.text.lower()
        assert view.qr_popup is None
    finally:
        if getattr(view, 'qr_popup', None) is not None:
            view._dismiss_share_popup()
        view.clear_widgets()


def test_default_history_sharing_disables_for_invalid_rows_and_config(history):
    require_widgets()
    from libs.operator_views import SessionsView

    app, records, clock = history
    view = SessionsView(app)
    try:
        for failure, reason in [('missing', 'no saved'), ('wrong', 'match'),
                                ('revoked', 'revoked'), ('expired', 'expired'),
                                ('disabled', 'disabled'), ('server', 'server')]:
            session = records[0]
            token = app.guest_access.create(session.id, session.event_id, ttl_seconds=60)
            session.data['share'] = {'token': token}
            app.SHARE = True
            app.web_server.is_running = lambda: True
            if failure == 'missing':
                session.data.pop('share')
            elif failure == 'wrong':
                session.data['share']['token'] = records[1].data['share']['token']
            elif failure == 'revoked':
                app.guest_access.revoke(token)
            elif failure == 'expired':
                clock[0] += timedelta(seconds=60)
            elif failure == 'disabled':
                app.SHARE = False
            elif failure == 'server':
                app.web_server.is_running = lambda: False
            session.save()
            view.refresh()
            index = next(i for i, row in enumerate(view._rows) if row['id'] == session.id)
            view.select_row(index)
            assert view.share_button.disabled is True
            assert reason in view.sharing_label.text.lower()
            assert view.on_share_action() is False
    finally:
        view.clear_widgets()
