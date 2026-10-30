"""Save worker lifecycle with barriers and the real isolated session adapter."""

import threading

import pytest

from libs.operator_capture import OperatorCaptureController, OperatorCaptureError
from test_operator_capture import FakeClock, OperatorFakeApp, take_all_auto, sha256


class SaveApp(OperatorFakeApp):
    def __init__(self, root):
        super().__init__(root)
        self.save_entered = threading.Event()
        self.release_save = threading.Event()
        self.save_threads = []
        self.reload_threads = []
        self.applied_sessions = []

    def operator_finish_session(self, session, output_paths=None):
        self.save_threads.append(threading.get_ident())
        self.save_entered.set()
        if not self.release_save.wait(3):
            raise RuntimeError('Test save barrier was not released')
        return super().operator_finish_session(session, output_paths)

    def operator_finish_applied(self, session, result):
        self.applied_sessions.append((session, threading.get_ident()))

    def operator_reload_layouts(self):
        self.reload_threads.append(threading.get_ident())
        super().operator_reload_layouts()


def ready_save(tmp_path):
    app = SaveApp(tmp_path)
    clock = FakeClock()
    controller = OperatorCaptureController(app, clock)
    controller.begin(0)
    take_all_auto(app, clock, controller)
    return app, clock, controller


def settle_save(controller, clock):
    # Joining is test-only: production never blocks the UI waiting for saves.
    assert controller.wait_for_save_worker(3), 'save worker did not settle'
    clock.advance(0)
    return controller.snapshot()


def test_finish_returns_saving_while_worker_is_blocked_and_clock_keeps_ticking(tmp_path):
    app, clock, controller = ready_save(tmp_path)
    session = controller.session
    try:
        state = controller.finish()
        assert state['phase'] == 'saving'
        assert state['busy'] is True
        assert app.save_entered.wait(3)
        assert app.save_threads[0] != threading.get_ident()
        assert controller.session is session
        heartbeat = []
        clock.schedule_once(lambda _dt: heartbeat.append('tick'), 0)
        clock.advance(0)
        assert heartbeat == ['tick']
        assert controller.snapshot()['phase'] == 'saving'
        assert controller.has_active_save_worker()
        for command in (controller.finish, controller.retry_save, controller.cancel):
            with pytest.raises(OperatorCaptureError):
                command()
        assert app.finish_calls == 0
    finally:
        app.release_save.set()
    state = settle_save(controller, clock)
    assert state['phase'] == 'idle'
    assert app.finish_calls == 1
    assert app.reload_threads == [threading.get_ident()]
    assert app.applied_sessions == [(session, threading.get_ident())]
    assert not controller.has_active_save_worker()


@pytest.mark.parametrize('stage', ['before', 'after_output'])
def test_save_failure_and_retry_keep_same_session_and_every_original(tmp_path, stage):
    app, clock, controller = ready_save(tmp_path)
    session = controller.session
    originals = [session.resolve(entry['original']) for entry in session.data['captures']]
    original_hashes = [sha256(path) for path in originals]
    selection = session.source_selection
    app.finish_failures_remaining = 1
    app.finish_failure_stage = stage
    app.camera_available = False
    app.release_save.set()
    assert controller.finish()['phase'] == 'saving'
    state = settle_save(controller, clock)
    assert state['phase'] == 'save_error'
    assert state['can_retry'] is True
    assert 'disk-full' in state['save_error']
    assert controller.session is session
    assert session.source_selection == selection
    assert [sha256(path) for path in originals] == original_hashes
    assert not app.applied_sessions
    assert not app.reload_threads
    assert controller.retry_save()['phase'] == 'saving'
    assert settle_save(controller, clock)['phase'] == 'idle'
    assert app.finish_calls == 2
    assert app.captures_started == [0, 1, 2]
    assert session.status == 'completed'
    assert len(session.data['outputs']) == 1
    assert [sha256(path) for path in originals] == original_hashes


@pytest.mark.parametrize('invalidate', ['close', 'session', 'generation', 'token'])
def test_save_completion_ignores_closed_or_stale_controller_state(tmp_path, invalidate):
    app, clock, controller = ready_save(tmp_path)
    old_session = controller.session
    try:
        assert controller.finish()['phase'] == 'saving'
        assert app.save_entered.wait(3)
        if invalidate == 'close':
            controller.close()
        elif invalidate == 'session':
            # Simulate app replacing the owning state before a queued completion.
            controller.session = app.operator_begin_session(0)
            controller.phase = 'review'
        elif invalidate == 'generation':
            old_session.begin_generation()
        else:
            controller._save_token += 1
        current_session = controller.session
        assert controller.has_active_save_worker()
    finally:
        app.release_save.set()
    settle_save(controller, clock)
    assert controller.session is current_session
    assert controller.saved_session_id is None
    assert controller.outputs == []
    assert not app.reload_threads
    assert not app.applied_sessions


@pytest.mark.parametrize('failure', [False, True])
def test_worker_result_is_not_published_until_clock_dispatch(tmp_path, failure):
    app, clock, controller = ready_save(tmp_path)
    session = controller.session
    if failure:
        app.finish_failures_remaining = 1
    app.release_save.set()
    assert controller.finish()['phase'] == 'saving'
    assert controller.wait_for_save_worker(3)
    # Neither a success nor an exception may publish from the worker thread.
    assert controller.phase == 'saving'
    assert controller.save_error is None
    assert controller.session is session
    assert not app.applied_sessions
    assert not app.reload_threads
    clock.advance(0)
    assert controller.phase == ('save_error' if failure else 'idle')


def test_failed_success_callback_keeps_durable_save_and_reports_cleanup_warning(tmp_path):
    app, clock, controller = ready_save(tmp_path)
    session = controller.session

    def fail_cleanup(session, result):
        raise RuntimeError('layout refresh failed')

    app.operator_finish_applied = fail_cleanup
    app.release_save.set()
    assert controller.finish()['phase'] == 'saving'
    state = settle_save(controller, clock)
    assert state['phase'] == 'idle'
    assert session.status == 'completed'
    assert state['saved_session_id'] == session.id
    assert state['can_retry'] is False
    assert 'was saved' in state['error']
    assert 'layout refresh failed' in state['error']
    assert app.finish_calls == 1
