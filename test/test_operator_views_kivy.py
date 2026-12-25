"""Real-Kivy-widget checks for the operator Sessions/Camera views + guard modal.

Opt-in: ``PHOTOBOOTH_KIVY_WIDGET_TESTS=1``. Uses disposable real
EventStore/SessionStore data under pytest tmp_path and a fake app for camera
status/apply/reconnect; no real camera, network, Finder or user library.
"""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(PROJECT_ROOT))

from libs.events import EventStore  # noqa: E402
from libs.sessions import SessionStore  # noqa: E402


def _require_widget_checks():
    if os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1':
        pytest.skip('set PHOTOBOOTH_KIVY_WIDGET_TESTS=1 to run the real Kivy widget checks')
    os.environ.setdefault('KIVY_NO_FILELOG', '1')
    os.environ.setdefault('KIVY_NO_ARGS', '1')


def make_history(tmp_path, session_count=3):
    """Create a disposable real EventStore + SessionStore history."""
    events_root = Path(tmp_path) / 'events'
    event_store = EventStore(events_root)
    session_store = SessionStore(events_root)
    event = event_store.create_event('History event')
    created = []
    for index in range(session_count):
        session = session_store.start(event, 'strip', {'backend': 'fake', 'index': index})
        original = session.next_original_path(0)
        original.write_bytes(b'\xff\xd8\xff\xe0original-%d' % index)
        session.add_capture(original)
        output = session.output_path('collage.jpg')
        output.write_bytes(b'\xff\xd8\xff\xe0collage-%d' % index)
        session.add_output('collage', output)
        if index % 2:
            session.abandon()
        else:
            session.complete()
        created.append(session.id)
    return event_store, session_store, event, created


class FakeOperatorApp:
    def __init__(self, tmp_path, event_store=None, session_store=None, camera_status=None):
        self.event_store = event_store
        self.session_store = session_store
        self.save_directory = str(Path(tmp_path) / 'save')
        Path(self.save_directory).mkdir(parents=True, exist_ok=True)
        self._camera_settings = SimpleNamespace(
            backend='gphoto2', model='Sony ZV-E10 (Control)', port='usb:001,004',
            opencv_index=-1)
        self.camera_status = camera_status or {
            'available': False,
            'backend': 'gphoto2',
            'model': 'Sony ZV-E10 (Control)',
            'message': 'Selected Sony camera is not connected.',
        }
        self.reconnect_calls = 0
        self.applied_settings = []
        self.apply_result = (True, 'Camera ready.')
        self.share_status = {'available': False, 'label': 'Sharing not configured on this booth.'}

    def get_camera_status(self):
        return dict(self.camera_status)

    def request_camera_reconnect(self):
        self.reconnect_calls += 1

    def apply_camera_settings(self, settings):
        self.applied_settings.append(settings)
        return self.apply_result

    def get_share_status(self):
        return dict(self.share_status)


def snapshot_tree(root):
    """Read-only snapshot of every file under root (bytes) for mutation checks."""
    root = Path(root)
    if not root.exists():
        return {}
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob('*'))
        if path.is_file()
    }


# ---------------------------------------------------------------------------
# SessionsView
# ---------------------------------------------------------------------------

def test_sessions_view_empty_store_is_honest(tmp_path):
    _require_widget_checks()
    from libs.operator_views import SessionsView

    event_store, session_store, event, _ = make_history(tmp_path, session_count=0)
    app = FakeOperatorApp(tmp_path, event_store, session_store)
    view = SessionsView(app)
    try:
        snapshot = view.status_snapshot()
        assert snapshot['rows'] == 0
        assert snapshot['total'] == 0
        assert 'No sessions' in snapshot['status_text']
        assert snapshot['finder_enabled'] is False
        assert snapshot['share_enabled'] is False
        assert 'select a completed session' in snapshot['sharing_label'].lower()
    finally:
        view.clear_widgets()


def test_sessions_view_lists_real_records_newest_first_and_read_only(tmp_path):
    _require_widget_checks()
    from libs.operator_views import SessionsView

    event_store, session_store, event, created = make_history(tmp_path, session_count=3)
    app = FakeOperatorApp(tmp_path, event_store, session_store)
    before = snapshot_tree(Path(tmp_path) / 'events')
    opened = []
    view = SessionsView(app, finder_opener=opened.append)
    try:
        snapshot = view.status_snapshot()
        assert snapshot['rows'] == 3
        assert snapshot['total'] == 3
        assert snapshot['selected_id'] == created[2], 'newest session should be selected first'

        view.select_row(1)
        details = view.status_snapshot()['details_text']
        assert 'Captures: 1' in details
        assert 'Final collage: collage.jpg (available)' in details
        assert 'Completed' in details or 'Abandoned (interrupted)' in details
        assert view.status_snapshot()['finder_enabled'] is True

        assert view.open_selected_in_finder() is True
        assert opened and Path(opened[0]).name == 'collage.jpg'

        # Browsing/refresh/selecting must not mutate any session file.
        view.refresh()
        view.select_row(0)
        assert snapshot_tree(Path(tmp_path) / 'events') == before
    finally:
        view.clear_widgets()


def test_sessions_view_isolates_corrupt_and_missing_records(tmp_path):
    _require_widget_checks()
    from libs.operator_views import SessionsView

    event_store, session_store, event, created = make_history(tmp_path, session_count=2)
    sessions_dir = Path(session_store.root) / event['id'] / 'sessions'
    corrupt = sessions_dir / ('c' * 32)
    corrupt.mkdir()
    (corrupt / 'session.json').write_text('{not valid json', encoding='utf-8')
    missing = sessions_dir / ('d' * 32)
    missing.mkdir()  # no manifest at all

    app = FakeOperatorApp(tmp_path, event_store, session_store)
    view = SessionsView(app)
    try:
        snapshot = view.status_snapshot()
        assert snapshot['rows'] == 2, 'only readable sessions may be listed'
        assert all(row_id in created for row_id in (snapshot['selected_id'],))
        view.select_row(0)
        assert 'Final collage' in view.status_snapshot()['details_text']
        assert not any('c' * 32 in (row.get('id') or '') for row in view._rows)
    finally:
        view.clear_widgets()


def test_sessions_view_bounds_large_event_lists(tmp_path):
    _require_widget_checks()
    from libs.operator_views import SessionsView

    event_store, session_store, event, created = make_history(tmp_path, session_count=30)
    app = FakeOperatorApp(tmp_path, event_store, session_store)
    view = SessionsView(app, limit=12)
    try:
        snapshot = view.status_snapshot()
        assert snapshot['rows'] == 12
        assert snapshot['total'] == 30
        assert '12 shown of 30' in snapshot['status_text']
    finally:
        view.clear_widgets()


def test_sessions_view_reads_legacy_sessions_without_inventing_status(tmp_path):
    _require_widget_checks()
    from libs.operator_views import SessionsView

    save_directory = Path(tmp_path) / 'save'
    legacy_dir = save_directory / '20240101_120000'
    legacy_dir.mkdir(parents=True)
    (legacy_dir / 'collage.jpg').write_bytes(b'\xff\xd8\xff\xe0legacy')
    event_store = EventStore(Path(tmp_path) / 'events')
    session_store = SessionStore(Path(tmp_path) / 'events')
    app = FakeOperatorApp(tmp_path, event_store, session_store)

    view = SessionsView(app, save_directory=str(save_directory))
    try:
        snapshot = view.status_snapshot()
        assert snapshot['rows'] == 1
        view.select_row(0)
        details = view.status_snapshot()['details_text']
        assert 'Legacy session (read-only)' in details
        assert 'Status: Legacy session (read-only)' in details
        assert '20240101_120000' in details
    finally:
        view.clear_widgets()


def test_sessions_view_sharing_state_is_honest_and_optional(tmp_path):
    _require_widget_checks()
    from libs.operator_views import SessionsView

    event_store, session_store, event, created = make_history(tmp_path, session_count=1)
    app = FakeOperatorApp(tmp_path, event_store, session_store)
    view = SessionsView(app)
    try:
        snapshot = view.status_snapshot()
        assert snapshot['share_enabled'] is False
        assert 'disabled' in snapshot['sharing_label'].lower()
        assert view.on_share_action() is False

        calls = []
        app.share_status = {
            'available': True,
            'label': 'Sharing configured (QR available)',
            'action': lambda: calls.append('qr'),
        }
        view.share_status_provider = app.get_share_status
        view.refresh()
        snapshot = view.status_snapshot()
        assert snapshot['share_enabled'] is True
        assert 'QR available' in snapshot['sharing_label']
        assert view.on_share_action() is True
        assert calls == ['qr']
    finally:
        view.clear_widgets()


# ---------------------------------------------------------------------------
# CameraView
# ---------------------------------------------------------------------------

def test_camera_view_unavailable_keeps_authoring_and_retry(tmp_path):
    _require_widget_checks()
    from libs.operator_views import CameraView

    app = FakeOperatorApp(tmp_path)
    view = CameraView(app)
    try:
        snapshot = view.status_snapshot()
        assert snapshot['available'] is False
        assert 'not selected' in snapshot['selected_text'].lower() or 'Sony' in snapshot['selected_text']
        assert 'Authoring' in snapshot['detail_text']
        assert 'webcam' not in snapshot['detail_text'].lower().replace('no webcam substitution', '')

        assert view.on_retry() is True
        assert app.reconnect_calls == 1
        assert 'Retrying' in view.status_label.text
    finally:
        view.clear_widgets()


def test_camera_view_ready_state_names_selected_device(tmp_path):
    _require_widget_checks()
    from libs.operator_views import CameraView

    app = FakeOperatorApp(tmp_path, camera_status={
        'available': True,
        'backend': 'gphoto2',
        'model': 'Sony ZV-E10 (Control)',
        'port': 'usb:001,004',
    })
    view = CameraView(app)
    try:
        snapshot = view.status_snapshot()
        assert snapshot['available'] is True
        assert 'Sony ZV-E10 (Control)' in snapshot['selected_text']
        assert 'Camera ready' in view.status_label.text
    finally:
        view.clear_widgets()


def test_camera_view_advanced_apply_and_invalid_input(tmp_path):
    _require_widget_checks()
    from libs.operator_views import CameraView

    app = FakeOperatorApp(tmp_path)
    view = CameraView(app)
    try:
        assert view.status_snapshot()['advanced_visible'] is False
        assert view.toggle_advanced() is True
        snapshot = view.status_snapshot()
        assert snapshot['advanced_visible'] is True
        assert snapshot['advanced_values']['backend'] == 'gphoto2'
        assert snapshot['advanced_values']['model'] == 'Sony ZV-E10 (Control)'

        view.model_input.text = 'Sony ZV-E10 (Control)'
        view.port_input.text = 'usb:001,004'
        assert view.on_apply() is True
        assert len(app.applied_settings) == 1
        assert app.applied_settings[0].backend == 'gphoto2'
        assert 'Camera ready' in view.advanced_status.text

        view.opencv_input.text = 'not-a-number'
        assert view.on_apply() is False
        assert len(app.applied_settings) == 1, 'invalid input must not apply'
        assert 'Invalid camera selection' in view.advanced_status.text

        # A failed explicit selection reports the error; it never claims a webcam fallback.
        app.apply_result = (False, 'Camera selected but unavailable: busy')
        view.opencv_input.text = '-1'
        assert view.on_apply() is False
        assert 'busy' in view.advanced_status.text
        assert 'webcam' not in view.advanced_status.text.lower()
    finally:
        view.clear_widgets()


def test_camera_typing_does_not_trigger_apply_or_reconnect(tmp_path):
    _require_widget_checks()
    from libs.operator_views import CameraView

    app = FakeOperatorApp(tmp_path)
    view = CameraView(app)
    try:
        view.toggle_advanced()
        view.model_input.text = 'Typing a model name'
        view.port_input.text = 'usb:002'
        view.opencv_input.text = '3'
        assert app.reconnect_calls == 0
        assert app.applied_settings == []
    finally:
        view.clear_widgets()


# ---------------------------------------------------------------------------
# NavigationGuard modal overlay
# ---------------------------------------------------------------------------

def test_navigation_guard_overlay_returns_the_chosen_action():
    _require_widget_checks()
    from libs.operator_views import NavigationGuardOverlay

    decisions = []
    request = {
        'kind': 'document',
        'options': ('save', 'discard', 'cancel'),
        'message': 'Unsaved changes.',
    }
    overlay = NavigationGuardOverlay(request, decisions.append)
    try:
        assert overlay.decision is None
        overlay.choose('discard')
        assert overlay.decision == 'discard'
        assert decisions == ['discard']
    finally:
        overlay.close()


def test_navigation_guard_overlay_session_options():
    _require_widget_checks()
    from libs.operator_views import NavigationGuardOverlay

    decisions = []
    overlay = NavigationGuardOverlay(
        {'kind': 'session', 'options': ('finish', 'cancel_session', 'stay'),
         'message': 'Unfinished session.'},
        decisions.append,
    )
    try:
        overlay.choose('cancel_session')
        assert decisions == ['cancel_session']
    finally:
        overlay.close()
