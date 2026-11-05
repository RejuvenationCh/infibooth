"""The real app save adapter must not publish UI changes from its worker."""
from types import SimpleNamespace
from test_operator_capture import OperatorFakeApp, FakeClock, drive_until
from libs.operator_capture import OperatorCaptureController
from photoboothapp import PhotoboothApp


def test_worker_commit_keeps_app_ownership_until_clock_applies_success(tmp_path):
    app = OperatorFakeApp(tmp_path)
    clock = FakeClock()
    controller = OperatorCaptureController(app, clock)
    controller.begin(0)
    controller.start_sequence()
    drive_until(app, clock, controller, 'review')
    session = controller.session
    app._active_session = session
    app._session_tmp_directory = 'owned-session-tmp'
    app._operator_format_idx = 0
    app._capture_serial = 3
    app._share_state = None
    app._build_share_state = lambda session: {'url': None, 'session_id': session.id}
    app.ui_reload_calls = []
    app._apply_pending_layout_reload = lambda: app.ui_reload_calls.append('reload')
    result = PhotoboothApp.operator_finish_session(app, session)
    assert session.status == 'completed'
    assert app._active_session is session
    assert app.ui_reload_calls == []
    PhotoboothApp.operator_finish_applied(app, session, result)
    assert app._active_session is None
    assert app._session_tmp_directory is None
    assert app._share_state['session_id'] == session.id
    assert app.last_saved_session_directory == str(session.directory)
    assert app.ui_reload_calls == ['reload']


def test_shutdown_does_not_abandon_session_while_save_worker_owns_it():
    abandoned = []
    fake = SimpleNamespace(_operator_save_in_progress_on_shutdown=True,
                           abandon_active_session=lambda: abandoned.append(True))
    PhotoboothApp._abandon_session_on_shutdown(fake)
    assert abandoned == []
    fake._operator_save_in_progress_on_shutdown = False
    PhotoboothApp._abandon_session_on_shutdown(fake)
    assert abandoned == [True]
