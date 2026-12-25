"""OperatorCaptureController tests: phases, auto/manual, retake, finish/retry.

Fake app/clock only: no camera, network, real user data or Kivy Clock. The fake
adapter uses the real EventStore/SessionStore/operator_session renderer where
that is safe, so the controller is tested against the real session contract.
"""

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from libs import operator_session
from libs.events import EventStore
from libs.operator_capture import OperatorCaptureController, OperatorCaptureError
from libs.sessions import SessionStore


# ---------------------------------------------------------------------------
# deterministic fake clock
# ---------------------------------------------------------------------------

class FakeClockEvent:
    def __init__(self, callback, due, order):
        self.callback = callback
        self.due = due
        self.order = order
        self.cancelled = False


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.events = []
        self._order = 0

    def schedule_once(self, callback, delay=0):
        self._order += 1
        event = FakeClockEvent(callback, self.now + max(0.0, float(delay)), self._order)
        self.events.append(event)
        return event

    def unschedule(self, event):
        if event is None:
            return
        event.cancelled = True
        if event in self.events:
            self.events.remove(event)

    def pending(self):
        return sorted(
            [event for event in self.events if not event.cancelled],
            key=lambda event: (event.due, event.order),
        )

    def advance(self, seconds):
        target = self.now + float(seconds)
        while True:
            due = [event for event in self.pending() if event.due <= target + 1e-9]
            if not due:
                break
            event = due[0]
            self.events.remove(event)
            self.now = max(self.now, event.due)
            event.callback(0)
        self.now = target

    def advance_in_steps(self, seconds, step=0.1):
        remaining = float(seconds)
        while remaining > 1e-9:
            self.advance(min(step, remaining))
            remaining -= step


# ---------------------------------------------------------------------------
# fake app adapter (real stores + real renderer, fake camera)
# ---------------------------------------------------------------------------

def v3_layout(sources, page=(300, 300), name='Three sources'):
    layers = []
    for index, source in enumerate(sources):
        column = index % 3
        row = index // 3
        layers.append({
            'id': f'photo-{index}', 'type': 'photo', 'name': f'Photo {index + 1}',
            'x': column * 90, 'y': row * 140, 'width': 80, 'height': 120,
            'rotation': 0, 'opacity': 1, 'visible': True, 'locked': False,
            'source': source, 'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0},
        })
    return {
        'schema_version': 3, 'id': 'layout-three', 'name': name,
        'description': '', 'page': {'width': page[0], 'height': page[1], 'dpi': 300},
        'print_options': {'print_params': {}, 'duplicate_horizontal': False,
                          'duplicate_vertical': False},
        'assets': {}, 'layers': layers,
    }


class OperatorFakeApp:
    """Fake PhotoboothApp adapter using real stores/renderer and fake camera."""

    CAPTURE_TIMEOUT = 5.0
    COUNTDOWN = 0

    def __init__(self, root):
        self.root = Path(root)
        self.templates = self.root / 'templates'
        self.templates.mkdir(parents=True, exist_ok=True)
        self.template_name = 'three.json'
        (self.templates / self.template_name).write_text(
            json.dumps(v3_layout([0, 0, 1, 1, 2, 2])), encoding='utf-8'
        )
        events_root = self.root / 'events'
        self.event_store = EventStore(events_root)
        self.event = self.event_store.create_event(
            'Operator Event',
            settings={'templates': [self.template_name], 'countdown': 0},
            branding={'title': 'Operator Event'},
        )
        self.active_event = self.event
        self.sessions = SessionStore(events_root)
        self.active_session = None
        self.capture_serial = 0

        self.camera_available = True
        self.camera_message = ''

        self.countdown_values = {}
        self.countdown_default = 0
        self.countdown_calls = []

        self.capture_running = False
        self.capture_error = None
        self.capture_index = None
        self.pending_source = None
        self.captures_started = []
        self.fail_registration = None  # None | 'before' | 'after'

        self.finish_calls = 0
        self.finish_failures_remaining = 0
        self.finish_failure_stage = 'before'
        self.cancel_calls = 0
        self.reload_calls = 0
        self.mode_written = []
        self.capture_original_hashes = []

    # -- session begin -------------------------------------------------

    def operator_begin_session(self, format_idx):
        session = self.sessions.start(
            self.active_event, self.template_name, {'backend': 'fake'},
        )
        operator_session.freeze_layout_for_session(
            session, self.templates / self.template_name,
        )
        self.active_session = session
        return session

    # -- capture -------------------------------------------------------

    def operator_capture(self, session, source):
        if session is not self.active_session or session.status != 'active':
            raise RuntimeError('No active operator session owns this capture.')
        if self.capture_running:
            raise RuntimeError('A capture operation is already running.')
        self.capture_running = True
        self.capture_error = None
        self.capture_index = None
        self.pending_source = int(source)
        self.captures_started.append(int(source))

    def operator_capture_state(self):
        return {
            'running': self.capture_running,
            'error': self.capture_error,
            'capture_index': self.capture_index,
            'source': self.pending_source,
        }

    def complete_capture(self, *, success=True, error=None):
        """Settle the fake async capture (called by the test)."""
        if not self.capture_running:
            return
        self.capture_running = False
        if not success:
            self.capture_error = error or 'Synthetic capture failure'
            return
        session = self.active_session
        if session is None or session.status != 'active':
            self.capture_error = 'stale session'
            return
        if self.fail_registration == 'before':
            self.capture_error = 'manifest write failed'
            return
        source = self.pending_source
        serial = self.capture_serial
        self.capture_serial += 1
        original = session.next_original_path(serial)
        working = session.next_working_path(serial)
        original.parent.mkdir(parents=True, exist_ok=True)
        working.parent.mkdir(parents=True, exist_ok=True)
        image = np.full((120, 80, 3), 30 + serial * 35, dtype=np.uint8)
        cv2.imwrite(str(original), image)
        cv2.imwrite(str(working), image)
        session.add_capture(original, working, source=source, take=serial + 1)
        if self.fail_registration == 'after':
            self.capture_error = 'manifest selection write failed'
            return
        self.capture_index = len(session.data['captures']) - 1
        session.set_source_selection(source, self.capture_index)

    def operator_select_paths(self, session):
        return [str(path) for path in session.selection_paths()]

    # -- finish --------------------------------------------------------

    def operator_finish_session(self, session, output_paths=None):
        self.finish_calls += 1
        if self.finish_failures_remaining > 0:
            self.finish_failures_remaining -= 1
            if self.finish_failure_stage == 'after_output':
                target = session.output_path('collage.jpg')
                operator_session.render_frozen_collage(session, target, for_print=False)
                session.add_output('collage', target)
            raise RuntimeError('Simulated disk-full during save')
        target = session.output_path('collage.jpg')
        operator_session.render_frozen_collage(session, target, for_print=False)
        session.add_output('collage', target)
        session.complete()
        if self.active_session is session:
            self.active_session = None
        return {
            'session_id': session.id,
            'outputs': [dict(entry) for entry in session.data.get('outputs') or []],
        }

    def operator_cancel_session(self, session):
        self.cancel_calls += 1
        if self.capture_running:
            raise RuntimeError('Settle the running capture before cancelling.')
        session.abandon()
        if self.active_session is session:
            self.active_session = None
        return True

    def operator_reload_layouts(self):
        self.reload_calls += 1

    # -- misc adapters -------------------------------------------------

    def get_countdown(self, shot_idx=0):
        self.countdown_calls.append(int(shot_idx))
        return self.countdown_values.get(int(shot_idx), self.countdown_default)

    def get_camera_status(self):
        return {'available': self.camera_available, 'message': self.camera_message}

    def get_operator_capture_mode(self):
        return 'auto'

    def set_operator_capture_mode(self, mode):
        self.mode_written.append(mode)


@pytest.fixture()
def controller(tmp_path):
    app = OperatorFakeApp(tmp_path)
    clock = FakeClock()
    return app, clock, OperatorCaptureController(app, clock)


def drive_until(app, clock, controller, phase, steps=300):
    for _ in range(steps):
        state = controller.snapshot()
        if state['phase'] == phase:
            return state
        if app.capture_running:
            app.complete_capture()
        clock.advance(0.1)
    raise AssertionError(
        f'controller did not reach {phase!r}; state={controller.snapshot()!r}'
    )


def take_all_auto(app, clock, controller):
    controller.start_sequence()
    return drive_until(app, clock, controller, 'review')


def settle_save(controller, clock):
    assert controller.wait_for_save_worker(3), 'save worker did not settle'
    clock.advance(0)
    return controller.snapshot()


def finish_and_wait(controller, clock, *, retry=False):
    state = controller.retry_save() if retry else controller.finish()
    assert state['phase'] == 'saving'
    return settle_save(controller, clock)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# begin / snapshot contract
# ---------------------------------------------------------------------------

def test_begin_builds_contract_snapshot(controller):
    app, clock, controller = controller
    state = controller.begin(0, mode='auto')

    expected_keys = {
        'phase', 'mode', 'retaking', 'event_id', 'event_name', 'format_idx', 'format_filename',
        'required_captures', 'source_selection', 'taken', 'selected_source',
        'selected_path', 'countdown', 'camera_ready', 'camera_message', 'error',
        'save_error', 'saved_session_id', 'outputs', 'can_start', 'can_capture',
        'can_retake', 'can_finish', 'can_retry', 'can_cancel', 'busy',
    }
    assert set(state) == expected_keys
    assert state['phase'] == 'review'
    assert state['mode'] == 'auto'
    assert state['event_id'] == app.event['id']
    assert state['event_name'] == 'Operator Event'
    assert state['format_idx'] == 0
    assert state['format_filename'] == app.template_name
    assert state['required_captures'] == 3
    assert state['source_selection'] == []
    assert state['taken'] == [False, False, False]
    assert state['selected_source'] is None
    assert state['camera_ready'] is True
    assert state['busy'] is False
    assert state['can_start'] is True
    assert state['can_capture'] is False
    assert state['can_finish'] is False
    assert state['can_cancel'] is True


def test_begin_rejects_duplicate_and_invalid_input(controller):
    app, clock, controller = controller
    controller.begin(0)
    with pytest.raises(OperatorCaptureError):
        controller.begin(0)
    controller.cancel()

    with pytest.raises(OperatorCaptureError):
        controller.begin(0, mode='burst')
    with pytest.raises(OperatorCaptureError):
        controller.begin('nope')
    with pytest.raises(OperatorCaptureError):
        controller.begin(-1)


def test_begin_rejects_frame_without_photo_placements(controller, tmp_path):
    app, clock, controller = controller
    empty = v3_layout([])
    (app.templates / app.template_name).write_text(json.dumps(empty), encoding='utf-8')
    with pytest.raises(OperatorCaptureError) as excinfo:
        controller.begin(0)
    assert 'photo' in str(excinfo.value).lower()
    assert controller.session is None
    assert app.active_session is None  # failed begin abandons its session


# ---------------------------------------------------------------------------
# automatic sequence / countdown semantics
# ---------------------------------------------------------------------------

def test_auto_sequence_takes_exactly_required_captures(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    state = take_all_auto(app, clock, controller)

    assert app.captures_started == [0, 1, 2]
    assert controller.snapshot()['source_selection'] == [0, 1, 2]
    assert state['taken'] == [True, True, True]
    assert state['phase'] == 'review'
    assert state['can_finish'] is True
    assert state['can_capture'] is False
    assert app.countdown_calls == [0, 1, 2]
    assert len(controller.session.data['captures']) == 3


def test_auto_uses_first_and_next_countdown_bounds(controller):
    app, clock, controller = controller
    app.countdown_values = {0: 2, 1: 1, 2: 3}
    controller.begin(0, mode='auto')
    controller.start_sequence()

    assert controller.snapshot()['phase'] == 'countdown'
    assert controller.snapshot()['countdown'] == 2
    clock.advance(1.0)
    assert controller.snapshot()['countdown'] == 1
    assert not app.capture_running
    clock.advance(1.0)
    assert app.capture_running and app.captures_started == [0]

    app.complete_capture()
    clock.advance(0.1)
    assert controller.snapshot()['phase'] == 'countdown'
    assert controller.snapshot()['countdown'] == 1
    clock.advance(1.0)
    assert app.captures_started == [0, 1]

    app.complete_capture()
    clock.advance(0.1)
    assert controller.snapshot()['countdown'] == 3
    clock.advance(3.0)
    assert app.captures_started == [0, 1, 2]
    app.complete_capture()
    clock.advance(0.1)
    state = controller.snapshot()
    assert state['phase'] == 'review'
    assert app.countdown_calls == [0, 1, 2]


def test_start_sequence_rejects_duplicates_and_wrong_mode(controller):
    app, clock, controller = controller
    controller.begin(0, mode='manual')
    with pytest.raises(OperatorCaptureError):
        controller.start_sequence()
    assert not app.capture_running
    controller.cancel()

    controller.begin(0, mode='auto')
    app.countdown_values = {0: 2}
    controller.start_sequence()
    with pytest.raises(OperatorCaptureError):
        controller.start_sequence()
    with pytest.raises(OperatorCaptureError):
        controller.capture_next()
    assert app.captures_started == []


# ---------------------------------------------------------------------------
# manual mode
# ---------------------------------------------------------------------------

def test_manual_mode_takes_one_shot_per_command(controller):
    app, clock, controller = controller
    controller.begin(0, mode='manual')
    state = controller.snapshot()
    assert state['phase'] == 'manual_wait'
    assert state['can_capture'] is True and state['can_start'] is False

    for expected in range(3):
        controller.capture_next()
        with pytest.raises(OperatorCaptureError):
            controller.capture_next()  # duplicate while capturing
        app.complete_capture()
        clock.advance(0.1)
        state = controller.snapshot()
        assert app.captures_started == list(range(expected + 1))
        if expected < 2:
            assert state['phase'] == 'manual_wait'
            assert state['taken'] == [True] * (expected + 1) + [False] * (2 - expected)
    state = controller.snapshot()
    assert state['phase'] == 'review'
    assert state['can_finish'] is True
    assert app.countdown_calls == [0, 1, 2]


# ---------------------------------------------------------------------------
# selected-source retake
# ---------------------------------------------------------------------------

def test_retake_replaces_only_selected_source_and_preserves_originals(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    take_all_auto(app, clock, controller)
    session = controller.session
    originals = [session.resolve(entry['original']) for entry in session.data['captures']]
    hashes = [sha256(path) for path in originals]

    controller.select_source(1)
    state = controller.retake(1)
    # Frozen countdown is 0 here, so the retake capture starts immediately.
    assert state['phase'] == 'capturing'
    assert app.capture_running
    app.complete_capture()
    clock.advance(0.1)

    state = controller.snapshot()
    assert state['source_selection'] == [0, 3, 2]
    assert state['selected_source'] == 1
    assert len(session.data['captures']) == 4
    assert [sha256(path) for path in originals] == hashes
    assert session.data['captures'][3]['source'] == 1
    assert session.data['captures'][3]['take'] == 4
    reloaded = SessionStore(app.sessions.root).find(session.id)
    assert reloaded.source_selection == [0, 3, 2]


def test_retake_failure_keeps_previous_selection(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    take_all_auto(app, clock, controller)
    before = list(controller.snapshot()['source_selection'])

    controller.select_source(1)
    controller.retake(1)
    if not app.capture_running:
        clock.advance(0.1)
    app.complete_capture(success=False, error='camera disconnected')
    clock.advance(0.1)

    state = controller.snapshot()
    assert state['source_selection'] == before
    assert 'camera disconnected' in (state['error'] or '')
    assert len(controller.session.data['captures']) == 3
    assert state['can_retake'] is True


def test_retake_registration_failure_keeps_previous_selection(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    take_all_auto(app, clock, controller)
    app.fail_registration = 'after'

    controller.select_source(2)
    controller.retake(2)
    if not app.capture_running:
        clock.advance(0.1)
    app.complete_capture()
    clock.advance(0.1)

    state = controller.snapshot()
    assert state['source_selection'] == [0, 1, 2]
    assert 'manifest selection write failed' in (state['error'] or '')
    # The physical take is append-only history, but it is not promoted.
    assert len(controller.session.data['captures']) == 4
    assert controller.session.source_selection == [0, 1, 2]


def test_retake_requires_captured_source_and_camera(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    with pytest.raises(OperatorCaptureError):
        controller.retake(0)
    take_all_auto(app, clock, controller)
    with pytest.raises(OperatorCaptureError):
        controller.retake(99)
    app.camera_available = False
    app.camera_message = 'camera disconnected'
    with pytest.raises(OperatorCaptureError):
        controller.retake(0)
    state = controller.snapshot()
    assert state['camera_ready'] is False
    assert state['can_retake'] is False
    assert state['can_finish'] is True  # saving never needs the camera


# ---------------------------------------------------------------------------
# disconnect / stale / timeout handling
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('mode', ['manual', 'auto'])
def test_timeout_blocks_duplicate_and_accepts_late_take_once(controller, mode):
    app, clock, controller = controller
    app.CAPTURE_TIMEOUT = 0.1
    controller.begin(0, mode=mode)
    resume = controller.capture_next if mode == 'manual' else controller.start_sequence
    resume()
    clock.advance(0.3)
    state = controller.snapshot()
    assert not state['can_capture'] and not state['can_start']
    with pytest.raises(OperatorCaptureError):
        resume()
    app.complete_capture()
    clock.advance(0.2)
    assert controller.session.source_selection == [0]
    assert app.captures_started == [0]
    resume()
    assert app.captures_started == [0, 1]


def test_disconnect_during_countdown_preserves_session_and_can_resume(controller):
    app, clock, controller = controller
    app.countdown_values = {0: 2}
    controller.begin(0, mode='auto')
    controller.start_sequence()
    assert controller.snapshot()['phase'] == 'countdown'

    app.camera_available = False
    app.camera_message = 'Sony disconnected'
    clock.advance(2.0)

    state = controller.snapshot()
    assert state['phase'] == 'reconnecting'
    assert 'Sony disconnected' in (state['error'] or '')
    assert app.captures_started == []
    assert controller.session is not None
    assert state['can_cancel'] is True
    assert state['can_start'] is False

    app.camera_available = True
    app.camera_message = ''
    controller.start_sequence()
    clock.advance(2.0)
    assert app.captures_started == [0]


def test_disconnect_during_capture_settles_without_promoting(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    controller.start_sequence()
    assert app.capture_running

    app.camera_available = False
    app.camera_message = 'camera unplugged'
    app.complete_capture(success=False, error='camera unplugged')
    clock.advance(0.1)

    state = controller.snapshot()
    assert state['phase'] == 'reconnecting'
    assert state['source_selection'] == []
    assert controller.session is not None
    assert state['can_start'] is False

    app.camera_available = True
    app.camera_message = ''
    controller.start_sequence()
    clock.advance(1.0)
    assert app.captures_started == [0, 0]


def test_abandoned_session_result_is_discarded(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    controller.start_sequence()
    session = controller.session
    session.abandon()  # simulates app-side shutdown/invalidated session
    app.complete_capture()
    clock.advance(0.1)

    state = controller.snapshot()
    assert state['phase'] == 'idle'
    assert controller.session is None
    assert state['source_selection'] == []
    assert 'closed' in (state['error'] or '').lower()


def test_stale_generation_result_is_discarded(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    controller.start_sequence()
    session = controller.session
    session.begin_generation()
    app.complete_capture()
    clock.advance(0.1)

    state = controller.snapshot()
    assert state['phase'] == 'idle'
    assert controller.session is None
    assert 'advanced' in (state['error'] or '').lower()


def test_stuck_capture_times_out_with_restart_guidance(controller):
    app, clock, controller = controller
    app.CAPTURE_TIMEOUT = 0.3
    controller.begin(0, mode='auto')
    controller.start_sequence()
    assert app.capture_running

    clock.advance(0.5)
    state = controller.snapshot()
    assert state['phase'] == 'reconnecting'
    assert 'did not finish' in (state['error'] or '')
    assert controller.session is not None
    assert controller.session.source_selection == []


# ---------------------------------------------------------------------------
# retryable durable finish
# ---------------------------------------------------------------------------

def test_finish_commits_once_and_clears_only_after_success(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    take_all_auto(app, clock, controller)
    session = controller.session
    session_id = session.id

    state = finish_and_wait(controller, clock)
    assert state['phase'] == 'idle'
    assert state['saved_session_id'] == session_id
    assert state['outputs']
    assert app.finish_calls == 1
    assert app.reload_calls == 1
    assert controller.session is None
    assert session.status == 'completed'
    assert len(session.data['outputs']) == 1
    output_path = session.resolve(session.data['outputs'][0]['path'])
    assert output_path.is_file()
    assert cv2.imread(str(output_path)).shape == (300, 300, 3)


def test_finish_failure_keeps_session_then_retry_succeeds_without_recapture(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    take_all_auto(app, clock, controller)
    session = controller.session
    selection_before = list(controller.snapshot()['source_selection'])
    captures_before = len(session.data['captures'])
    app.finish_failures_remaining = 1  # fail before output registration

    state = finish_and_wait(controller, clock)
    assert state['phase'] == 'save_error'
    assert state['can_retry'] is True
    assert 'disk-full' in (state['save_error'] or '')
    assert controller.session is session
    assert state['source_selection'] == selection_before
    assert len(session.data['captures']) == captures_before

    with pytest.raises(OperatorCaptureError):
        controller.finish()  # not a normal finish while in save_error

    state = finish_and_wait(controller, clock, retry=True)
    assert state['phase'] == 'idle'
    assert state['saved_session_id'] == session.id
    assert app.finish_calls == 2
    assert app.captures_started == [0, 1, 2]  # retry never recaptures
    assert session.status == 'completed'
    assert len(session.data['outputs']) == 1


def test_finish_partial_failure_retry_registers_one_output(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    take_all_auto(app, clock, controller)
    app.finish_failures_remaining = 1
    app.finish_failure_stage = 'after_output'

    state = finish_and_wait(controller, clock)
    assert state['phase'] == 'save_error'
    session = controller.session
    assert len(session.data['outputs']) == 1  # partial durable output remains

    state = finish_and_wait(controller, clock, retry=True)
    assert state['phase'] == 'idle'
    assert len(session.data['outputs']) == 1  # deduplicated, exactly one output
    assert session.status == 'completed'
    assert state['outputs'] == [dict(entry) for entry in session.data['outputs']]


def test_finish_works_without_camera(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    take_all_auto(app, clock, controller)
    app.camera_available = False
    app.camera_message = 'disconnected'

    state = controller.snapshot()
    assert state['camera_ready'] is False
    assert state['can_finish'] is True
    state = finish_and_wait(controller, clock)
    assert state['phase'] == 'idle'
    assert state['saved_session_id']


def test_finish_requires_all_captures(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    controller.start_sequence()
    app.complete_capture()
    clock.advance(0.1)
    state = controller.snapshot()
    assert state['phase'] != 'review'  # auto sequence is still running
    assert state['can_finish'] is False
    with pytest.raises(OperatorCaptureError):
        controller.finish()


# ---------------------------------------------------------------------------
# cancel / close / mode preference
# ---------------------------------------------------------------------------

def test_cancel_preserves_originals_and_abandons_session(controller):
    app, clock, controller = controller
    controller.begin(0, mode='manual')
    controller.capture_next()
    app.complete_capture()
    clock.advance(0.1)
    assert controller.snapshot()['phase'] == 'manual_wait'
    session = controller.session
    original = session.resolve(session.data['captures'][0]['original'])
    data_before = original.read_bytes()

    state = controller.cancel()
    assert state['phase'] == 'idle'
    assert controller.session is None
    assert app.cancel_calls == 1
    assert session.status == 'abandoned'
    assert original.read_bytes() == data_before
    assert state['saved_session_id'] is None


def test_cancel_waits_for_in_flight_capture_to_settle(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    controller.start_sequence()
    assert app.capture_running

    state = controller.cancel()
    assert state['phase'] == 'cancelling'
    assert app.cancel_calls == 0  # settle the native operation first

    app.complete_capture()
    clock.advance(0.1)
    state = controller.snapshot()
    assert state['phase'] == 'idle'
    assert app.cancel_calls == 1
    assert controller.session is None


def test_cancel_stuck_native_operation_requires_restart(controller):
    app, clock, controller = controller
    app.CAPTURE_TIMEOUT = 0.3
    controller.begin(0, mode='auto')
    controller.start_sequence()
    controller.cancel()
    assert controller.snapshot()['phase'] == 'cancelling'

    clock.advance(0.5)
    state = controller.snapshot()
    assert state['phase'] == 'cancelling'
    assert 'restart' in (state['error'] or '').lower()
    assert controller.session is not None
    app.complete_capture()
    clock.advance(0.2)
    assert controller.phase == 'idle'
    assert app.cancel_calls == 1


def test_close_cancels_pending_clock_work(controller):
    app, clock, controller = controller
    app.countdown_values = {0: 5}
    controller.begin(0, mode='auto')
    controller.start_sequence()
    assert controller.snapshot()['phase'] == 'countdown'
    controller.close()
    clock.advance(10.0)
    assert app.captures_started == []
    with pytest.raises(OperatorCaptureError):
        controller.capture_next()
    with pytest.raises(OperatorCaptureError):
        controller.finish()


def test_set_mode_persists_only_when_idle_and_is_frozen_for_session(controller):
    app, clock, controller = controller
    controller.set_mode('manual')
    assert controller.snapshot()['mode'] == 'manual'
    assert app.mode_written == ['manual']

    controller.begin(0, mode='manual')
    with pytest.raises(OperatorCaptureError):
        controller.set_mode('auto')
    assert app.mode_written == ['manual']
    with pytest.raises(OperatorCaptureError):
        controller.set_mode('burst')


def test_new_begin_after_finish_resets_saved_session_fields(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    take_all_auto(app, clock, controller)
    state = finish_and_wait(controller, clock)
    assert state['saved_session_id']

    state = controller.begin(0, mode='auto')
    assert state['saved_session_id'] is None
    assert state['outputs'] == []
    assert state['phase'] == 'review'


def test_select_source_clear_and_bounds(controller):
    app, clock, controller = controller
    controller.begin(0, mode='auto')
    controller.select_source(-1)  # clears (live preview)
    assert controller.snapshot()['selected_source'] is None
    with pytest.raises(OperatorCaptureError):
        controller.select_source(99)
    take_all_auto(app, clock, controller)
    controller.select_source(2)
    state = controller.snapshot()
    assert state['selected_source'] == 2
    assert state['selected_path']
    controller.select_source(-1)
    assert controller.snapshot()['selected_source'] is None


@pytest.mark.parametrize('mode', ['auto', 'manual'])
def test_final_capture_disconnect_before_poll_still_reaches_review(controller, mode):
    app, clock, controller = controller
    controller.begin(0, mode=mode)
    if mode == 'auto':
        controller.start_sequence()
    for source in range(3):
        if mode == 'manual':
            controller.capture_next()
        app.complete_capture()
        if source == 2:
            # Manifest registration happened before camera status changed, but the
            # controller has not consumed the final result yet.
            app.camera_available = False
        clock.advance(0.1)
    state = controller.snapshot()
    assert state['taken'] == [True, True, True]
    assert state['phase'] == 'review'
    assert state['can_finish'] is True


def test_timed_out_final_capture_cannot_save_until_native_operation_settles(controller):
    app, clock, controller = controller
    controller.begin(0)
    controller.start_sequence()
    for _ in range(2):
        app.complete_capture()
        clock.advance(0.1)
    # Registration can precede the native adapter reporting that it has settled.
    app.complete_capture()
    app.capture_running = True
    app.camera_available = False
    app.CAPTURE_TIMEOUT = 0.2
    clock.advance(0.3)
    assert controller.snapshot()['phase'] == 'reconnecting'
    assert controller.snapshot()['can_finish'] is False
    with pytest.raises(OperatorCaptureError):
        controller.finish()
    app.capture_running = False
    clock.advance(0.1)
    assert controller.snapshot()['phase'] == 'review'
    assert controller.snapshot()['can_finish'] is True


def test_failed_offline_retake_keeps_completed_photos_saveable(controller):
    app, clock, controller = controller
    controller.begin(0)
    take_all_auto(app, clock, controller)
    controller.retake(1)
    app.camera_available = False
    app.complete_capture(success=False, error='camera disconnected')
    clock.advance(0.1)
    state = controller.snapshot()
    assert state['source_selection'] == [0, 1, 2]
    assert state['phase'] == 'review'
    assert state['can_finish'] is True
