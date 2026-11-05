"""Real Kivy screen lifecycle regression for the guest capture flow.

Audit 49b5771 finding 1: ConfirmCaptureScreen/ReviewScreen callers used
``_stop_home_timeout`` while the method had been deleted, so the first normal
post-capture/review timer path raised AttributeError. This module drives the
REAL screens with a fake app/fake camera under Kivy mock GL, without opening a
camera, sending anything or printing:

    countdown -> capture -> ConfirmCapture keep/retake (repeated entry/exit)
    -> processing -> Review share/dismiss/done + inactivity timeout
    -> Success -> home

It also asserts the screens' timeout/progress Clock events are actually
cancelled (not just dropped from an attribute) and that cleanup is idempotent.

Opt-in only: real Kivy widgets are slow and need a mock GL window, so automated
collection skips this module unless explicitly requested:

    PHOTOBOOTH_KIVY_WIDGET_TESTS=1 .venv/bin/python -m pytest \
        test/test_session_lifecycle_kivy.py -q

The standard ``pytest`` suite keeps it skipped and unaffected.
"""

import os
import sys
import threading
import time
import traceback
from pathlib import Path

import pytest

OPT_IN_ENV = 'PHOTOBOOTH_KIVY_WIDGET_TESTS'
_ENABLED = os.environ.get(OPT_IN_ENV) == '1'

pytestmark = pytest.mark.skipif(
    not _ENABLED,
    reason=f'set {OPT_IN_ENV}=1 to run the real Kivy screen lifecycle tests',
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

if _ENABLED:
    # Must be set before Kivy's window/GL backend is initialised.
    os.environ.setdefault('KIVY_NO_ARGS', '1')
    os.environ.setdefault('KIVY_GL_BACKEND', 'mock')


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _is_scheduled(clock, event):
    return event is not None and event in clock.get_events() and bool(event.is_triggered)


def _assert_cancelled(clock, event, label):
    assert event is not None, f'{label}: no Clock event was recorded'
    assert event not in clock.get_events(), f'{label}: Clock event is still scheduled'
    assert not event.is_triggered, f'{label}: Clock event was not cancelled'


def _pump_until(clock, predicate, timeout=3.0, label='condition', details=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        clock.tick()
        if predicate():
            return
        time.sleep(0.005)
    extra = f' | {details()}' if details is not None else ''
    assert predicate(), f'timed out waiting for {label}{extra}'


def _scheduled_timeouts(screen):
    return screen._home_timeout_clock, screen._home_progress_clock


def _button_release_event():
    """Button-release stand-in: the screens only require a MouseMotionEvent touch."""
    from kivy.input.providers.mouse import MouseMotionEvent

    class _ReleasedButton:
        pass

    button = _ReleasedButton()
    button.last_touch = MouseMotionEvent.__new__(MouseMotionEvent)
    return button


# ---------------------------------------------------------------------------
# fake app / camera (no hardware)
# ---------------------------------------------------------------------------

class _ThreeShotFormat:
    """Multi-photo format, so the countdown hands off to ConfirmCapture."""

    def get_aspect_ratio(self):
        return 1.0

    def get_photos_required(self):
        return 3

    def get_filename(self):
        return 'three_shots.json'


class _FakeCamera:
    def __init__(self):
        import cv2
        import numpy as np

        self._cv2 = cv2
        self._np = np
        self.preview = np.zeros((240, 240, 3), dtype=np.uint8)
        self.capture_calls = 0
        self._frame_id = 0

    def get_preview_fps(self):
        return 10

    def get_preview_frame_id(self):
        self._frame_id += 1
        return self._frame_id

    def get_preview(self, aspect_ratio=None):
        return self.preview.copy()

    def capture(self, output_name, aspect_ratio=None, flash_fn=None, preserve_original_path=None):
        self.capture_calls += 1
        image = self._np.full((240, 240, 3), 180, dtype=self._np.uint8)
        raw_target = preserve_original_path or output_name
        Path(raw_target).parent.mkdir(parents=True, exist_ok=True)
        self._cv2.imwrite(raw_target, image)
        Path(output_name).parent.mkdir(parents=True, exist_ok=True)
        if os.path.abspath(output_name) != os.path.abspath(raw_target):
            self._cv2.imwrite(output_name, image)
        small_path = str(Path(output_name).with_name(
            Path(output_name).stem + '_small' + Path(output_name).suffix
        ))
        self._cv2.imwrite(small_path, self._cv2.resize(image, (96, 96)))


class _LifecycleFakeApp:
    """Fake PhotoboothApp surface for the real Countdown/Confirm/Processing/
    Review/Success/Start screens. No camera, share, network or print access."""

    FULLSCREEN = False
    SHARE = True
    FILTERS = False
    COUNTDOWN = 1
    CAPTURE_TIMEOUT = 2.0
    PROCESSING_TIMEOUT = 5.0
    SAVE_TIMEOUT = 5.0
    BLUR_CAMERA = False
    BLUR_IMAGES = False
    BLUR_COLLAGE = False
    PREVIEW_BLUR_REFRESH_FRAMES = 1
    ringled = None
    STARTSCREEN_TEXT_COLOR = '#FFFFFF'
    STARTSCREEN_BACKGROUND_IMAGE = str(PROJECT_ROOT / 'assets' / 'backgrounds' / 'bg_start.jpeg')
    STARTSCREEN_SHOW_TITLE = False
    STARTSCREEN_SHOW_INSTRUCTIONS = False
    APP_VERSION = 'lifecycle-test'

    def __init__(self, root):
        self.root = Path(root)
        self.capture_directory = str(self.root / 'captures')
        self.save_directory = str(self.root / 'save')
        os.makedirs(self.capture_directory, exist_ok=True)
        os.makedirs(self.save_directory, exist_ok=True)

        self.devices = _FakeCamera()
        # ConfirmCaptureScreen.__init__ probes format 1, and the real app always
        # ships at least two layouts; both are three-shot formats here.
        self.print_formats = [_ThreeShotFormat(), _ThreeShotFormat()]
        self.screens = {}
        self.current_screen = None
        self.current_screen_name = None
        self.transitions = []
        self.transition_kwargs = {}

        self.countdown_seconds = 0
        self.confirm_timeout = 1
        self.review_timeout = 1

        self.shot_count = 0
        self.restart_requests = []
        self.recovery_requests = []
        self.retake_calls = 0
        self.deleted_sessions = 0
        self.purged = 0
        self.saved_session_directory = None
        self.saved_files = []
        self.errors = []

        self.processes = []
        self._process_lock = threading.Lock()
        self._process_state = {
            'kind': None, 'token': None, 'error': None,
            'traceback': None, 'started_at': None, 'finished_at': None,
        }
        self._process_token = 0

        self._pending_photo_lock = threading.Lock()
        self.pending_photo_tasks = []
        self._pending_photo_started_at = None
        self._pending_photo_error = None

    # -- screen construction (real Kivy screens) ----------------------

    def build_screens(self):
        from libs.screens import (
            ConfirmCaptureScreen,
            CountdownScreen,
            ProcessingScreen,
            ReviewScreen,
            ScreenMgr,
            StartScreen,
            SuccessScreen,
        )

        self.screens = {
            ScreenMgr.START: StartScreen(self, name=ScreenMgr.START),
            ScreenMgr.COUNTDOWN: CountdownScreen(self, name=ScreenMgr.COUNTDOWN),
            ScreenMgr.CONFIRM_CAPTURE: ConfirmCaptureScreen(self, name=ScreenMgr.CONFIRM_CAPTURE),
            ScreenMgr.PROCESSING: ProcessingScreen(self, name=ScreenMgr.PROCESSING),
            ScreenMgr.REVIEW: ReviewScreen(self, name=ScreenMgr.REVIEW),
            ScreenMgr.SUCCESS: SuccessScreen(self, name=ScreenMgr.SUCCESS),
        }

    # -- i18n / branding / format helpers ----------------------------

    def t(self, key, default=None, **kwargs):
        return default if default is not None else key

    def get_current_screen_name(self):
        return self.current_screen_name

    def get_event_branding(self):
        return {'title': None, 'subtitle': None, 'accent_color': None}

    def get_available_format_indices(self):
        return list(range(len(self.print_formats)))

    def get_shots_to_take(self, format=0):
        return self.print_formats[format].get_photos_required()

    def get_format_aspect_ratio(self, format_idx):
        return self.print_formats[format_idx].get_aspect_ratio()

    def get_countdown(self, shot_index=0):
        return self.countdown_seconds

    def get_confirm_timeout(self):
        return self.confirm_timeout

    def get_review_timeout(self):
        return self.review_timeout

    def get_share_state(self):
        return {
            'url': None,
            'kind': 'unconfigured',
            'session_id': None,
            'reason': 'sharing is not configured in the lifecycle test',
        }

    # -- paths / capture ---------------------------------------------

    def get_shot(self, shot_idx):
        return os.path.join(self.capture_directory, f'capture-{shot_idx}.jpg')

    def get_collage(self):
        return os.path.join(self.capture_directory, 'collage.jpg')

    # -- background process state machine ----------------------------

    def _start_background_process(self, kind, target, *args, **kwargs):
        with self._process_lock:
            self._process_token += 1
            token = self._process_token
            self._process_state = {
                'kind': kind, 'token': token, 'error': None,
                'traceback': None, 'started_at': time.monotonic(), 'finished_at': None,
            }

        def run_target():
            error = None
            error_traceback = None
            try:
                target(*args, **kwargs)
            except Exception as exc:
                error = str(exc) or exc.__class__.__name__
                error_traceback = traceback.format_exc()
            finally:
                with self._process_lock:
                    if self._process_state.get('token') == token:
                        self._process_state['error'] = error
                        self._process_state['traceback'] = error_traceback
                        self._process_state['finished_at'] = time.monotonic()

        process = threading.Thread(target=run_target, name=f'lifecycle-{kind}', daemon=True)
        process.start()
        self.processes = [process]

    def _get_process_state(self):
        with self._process_lock:
            return dict(self._process_state)

    def has_process_failed(self, kind=None):
        state = self._get_process_state()
        if kind is not None and state.get('kind') != kind:
            return False
        return state.get('error') is not None

    def get_process_error(self, kind=None):
        state = self._get_process_state()
        if kind is not None and state.get('kind') != kind:
            return None
        return state.get('traceback') or state.get('error')

    def has_process_timed_out(self, kind, timeout_seconds):
        state = self._get_process_state()
        if state.get('kind') != kind or state.get('finished_at') is not None:
            return False
        started_at = state.get('started_at')
        if started_at is None:
            return False
        return (time.monotonic() - started_at) >= timeout_seconds

    def abandon_background_processes(self, kind=None, reason='unknown'):
        with self._process_lock:
            if kind is not None and self._process_state.get('kind') != kind:
                return
            self._process_token += 1
            self._process_state['error'] = reason
            self._process_state['finished_at'] = time.monotonic()
        self.processes = []

    def has_background_processes(self):
        return any(process.is_alive() for process in self.processes)

    def trigger_shot(self, shot_idx, format_idx):
        self.shot_count += 1
        aspect_ratio = self.get_format_aspect_ratio(format_idx)

        def capture():
            self.devices.capture(self.get_shot(shot_idx), aspect_ratio, None)

        self._start_background_process('shot', capture)

    def is_shot_completed(self, shot_idx):
        return not any(process.is_alive() for process in self.processes)

    def _assemble_collage(self, output_path, image_paths):
        import cv2

        for image_path in image_paths:
            if cv2.imread(image_path) is None:
                raise RuntimeError(f'missing capture {image_path}')
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        with open(image_paths[0], 'rb') as source:
            with open(output_path, 'wb') as destination:
                destination.write(source.read())

    def trigger_collage(self, format=0):
        photos = [self.get_shot(index) for index in range(self.get_shots_to_take(format))]
        self._start_background_process('collage', self._assemble_collage, self.get_collage(), photos)

    def is_collage_completed(self):
        return not any(process.is_alive() for process in self.processes)

    # -- pending photo tasks (saving) --------------------------------

    def start_photo_task(self, target, *args):
        def run_target():
            try:
                target(*args)
            except Exception:
                with self._pending_photo_lock:
                    self._pending_photo_error = traceback.format_exc()

        task = threading.Thread(target=run_target, name='lifecycle-photo-task', daemon=True)
        with self._pending_photo_lock:
            self._pending_photo_error = None
            self._pending_photo_started_at = time.monotonic()
            self.pending_photo_tasks = [item for item in self.pending_photo_tasks if item.is_alive()]
            self.pending_photo_tasks.append(task)
        task.start()

    def has_pending_photo_tasks(self):
        with self._pending_photo_lock:
            self.pending_photo_tasks = [item for item in self.pending_photo_tasks if item.is_alive()]
            if not self.pending_photo_tasks:
                self._pending_photo_started_at = None
            return bool(self.pending_photo_tasks)

    def has_pending_photo_tasks_timed_out(self, timeout_seconds=None):
        timeout = timeout_seconds or self.SAVE_TIMEOUT
        with self._pending_photo_lock:
            return bool(
                self._pending_photo_started_at is not None
                and any(item.is_alive() for item in self.pending_photo_tasks)
                and time.monotonic() - self._pending_photo_started_at >= timeout
            )

    def get_pending_photo_error(self):
        with self._pending_photo_lock:
            return self._pending_photo_error

    def clear_pending_photo_error(self):
        with self._pending_photo_lock:
            self._pending_photo_error = None

    def save_collage(self):
        if not os.path.isdir(self.capture_directory):
            return
        filenames = sorted(os.listdir(self.capture_directory))
        destination = os.path.join(self.save_directory, 'session-1')
        os.makedirs(destination, exist_ok=True)
        moved = []
        for filename in filenames:
            if '_small' in filename or '_print' in filename:
                continue
            source = os.path.join(self.capture_directory, filename)
            if not os.path.isfile(source):
                continue
            with open(source, 'rb') as source_handle:
                with open(os.path.join(destination, filename), 'wb') as destination_handle:
                    destination_handle.write(source_handle.read())
            moved.append(filename)
        if moved:
            self.saved_session_directory = destination
            self.saved_files = moved

    def purge_tmp(self):
        self.purged += 1
        if not os.path.isdir(self.capture_directory):
            return
        for filename in os.listdir(self.capture_directory):
            file_path = os.path.join(self.capture_directory, filename)
            if os.path.isfile(file_path):
                try:
                    os.remove(file_path)
                except OSError:
                    pass

    def delete_last_saved_session(self):
        self.deleted_sessions += 1
        if self.saved_session_directory and os.path.isdir(self.saved_session_directory):
            import shutil

            shutil.rmtree(self.saved_session_directory, ignore_errors=True)
        self.saved_session_directory = None
        self.saved_files = []

    def retake_session(self, format_idx):
        self.retake_calls += 1
        return None

    def start_session(self, format_idx):
        return None

    # -- printer / feedback (kept honestly unavailable) --------------

    def has_printer(self):
        return False

    def can_start_print(self):
        return False

    def track_feedback(self, positive):
        pass

    def request_restart(self):
        self.restart_requests.append(True)

    def recover_devices_and_return_home(self, reason='unknown'):
        self.recovery_requests.append(reason)
        self.abandon_background_processes(kind='shot', reason=reason)
        self.transition_to('start')

    # -- real-screen transition dispatch -----------------------------

    def transition_to(self, new_state, **kwargs):
        from libs.screens import ScreenMgr

        previous = self.current_screen
        if previous is not None:
            previous.on_exit()
        self.current_screen_name = new_state
        self.transition_kwargs = dict(kwargs)
        self.transitions.append((new_state, dict(kwargs)))
        target = self.screens.get(new_state)
        if target is None:
            raise AssertionError(f'fake app has no screen instance for {new_state}')
        self.current_screen = target
        target.on_entry(kwargs)
        assert self.current_screen_name == new_state


# ---------------------------------------------------------------------------
# flow helpers
# ---------------------------------------------------------------------------

def _new_app(tmp_path):
    app = _LifecycleFakeApp(tmp_path)
    app.build_screens()
    return app


def _capture_next_shot(clock, app):
    """Drive one countdown->capture->ConfirmCapture hand-off via real Clock events."""
    from libs.screens import ScreenMgr

    # Snapshot before the first Clock tick: a zero-second countdown schedules its
    # capture immediately, and the pump tick may run it before we look again.
    previous_shots = app.shot_count
    _pump_until(clock, lambda: app.current_screen_name == ScreenMgr.COUNTDOWN, label='countdown entry')
    countdown = app.current_screen
    if not countdown._timer_active:
        countdown.trigger_event(None)
    # The screen schedules the 1.2 s post-capture hand-off (and a 0.2 s flash
    # cleanup) itself; let the real Clock run them instead of fast-forwarding so
    # the flash widget is released before the next countdown entry.
    _pump_until(
        clock,
        lambda: app.current_screen_name != ScreenMgr.COUNTDOWN,
        timeout=4.0,
        label='countdown hand-off',
        details=lambda: (
            f'screen={app.current_screen_name!r} shot_count={app.shot_count} '
            f'timer_active={getattr(countdown, "_timer_active", None)!r} '
            f'scheduled_events={len(clock.get_events())} '
            f'transitions={app.transitions[-6:]!r}'
        ),
    )
    assert app.current_screen_name != ScreenMgr.ERROR, 'countdown flow reached the error screen'
    assert app.shot_count > previous_shots, 'countdown hand-off happened without a capture'


def _drive_to_first_confirm(clock, app):
    from libs.screens import ScreenMgr

    app.transition_to(ScreenMgr.COUNTDOWN, shot=0, format=0)
    countdown = app.current_screen
    assert countdown._timer_active is False
    _capture_next_shot(clock, app)
    assert app.current_screen_name == ScreenMgr.CONFIRM_CAPTURE
    return app.current_screen


def _drive_to_review(clock, app):
    from libs.screens import ScreenMgr

    confirm = _drive_to_first_confirm(clock, app)
    shot_index = 0
    while app.current_screen_name == ScreenMgr.CONFIRM_CAPTURE:
        confirm = app.current_screen
        if shot_index < app.get_shots_to_take(0) - 1:
            confirm.keep_event(_button_release_event())
            _capture_next_shot(clock, app)
            shot_index += 1
        else:
            confirm.keep_event(_button_release_event())
            _pump_until(
                clock,
                lambda: app.current_screen_name in (ScreenMgr.PROCESSING, ScreenMgr.REVIEW, ScreenMgr.ERROR),
                label='processing entry',
            )
            break
    _pump_until(
        clock,
        lambda: app.current_screen_name == ScreenMgr.REVIEW,
        timeout=5.0,
        label='review entry',
    )
    return app.current_screen


# ---------------------------------------------------------------------------
# module fixture: one mock-GL window per module, cancel leftover Clock events
# ---------------------------------------------------------------------------

@pytest.fixture(scope='module', autouse=True)
def kivy_mock_gl():
    if not _ENABLED:
        yield None
        return

    from kivy.base import EventLoop
    from kivy.clock import Clock

    EventLoop.ensure_window()
    yield Clock
    for event in list(Clock.get_events()):
        try:
            event.cancel()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# tests
# ---------------------------------------------------------------------------

def test_full_guest_lifecycle_with_real_screens_cancels_timeouts(kivy_mock_gl, tmp_path):
    from libs.screens import (
        ConfirmCaptureScreen,
        ReviewScreen,
        ScreenMgr,
        StartScreen,
        SuccessScreen,
    )

    clock = kivy_mock_gl
    app = _new_app(tmp_path)

    # Audit finding 1 guard: the cleanup helper must exist on the real classes.
    assert callable(getattr(ConfirmCaptureScreen, '_stop_home_timeout'))
    assert callable(getattr(ReviewScreen, '_stop_home_timeout'))

    confirm = _drive_to_first_confirm(clock, app)
    assert isinstance(confirm, ConfirmCaptureScreen)

    # -- repeated ConfirmCapture entry/exit: each entry schedules timeout +
    #    progress tick; each exit cancels them and never raises AttributeError.
    cancelled_events = []
    for _ in range(2):
        confirm.on_entry({'shot': 0, 'format': 0})
        timeout_event, progress_event = _scheduled_timeouts(confirm)
        assert _is_scheduled(clock, timeout_event)
        assert _is_scheduled(clock, progress_event)
        confirm.on_exit()
        assert confirm._home_timeout_clock is None
        assert confirm._home_progress_clock is None
        _assert_cancelled(clock, timeout_event, 'confirm timeout on exit')
        _assert_cancelled(clock, progress_event, 'confirm progress on exit')
        cancelled_events.extend([timeout_event, progress_event])

    # Cleanup must be idempotent (called after exit / called twice).
    confirm._stop_home_timeout()
    confirm._stop_home_timeout()
    assert confirm._home_timeout_clock is None
    assert confirm._home_progress_clock is None

    # -- normal completion path through all three shots -------------------
    confirm = _drive_to_first_confirm(clock, app)
    assert isinstance(confirm, ConfirmCaptureScreen)
    assert confirm._current_shot == 0

    # Keep shot 0 -> countdown shot 1 -> confirmation.
    timeout_event, progress_event = _scheduled_timeouts(confirm)
    confirm.keep_event(_button_release_event())
    assert confirm._home_timeout_clock is None
    _assert_cancelled(clock, timeout_event, 'confirm keep timeout')
    _assert_cancelled(clock, progress_event, 'confirm keep progress')
    cancelled_events.extend([timeout_event, progress_event])
    _capture_next_shot(clock, app)
    assert app.current_screen_name == ScreenMgr.CONFIRM_CAPTURE

    # Retake shot 1 -> countdown re-captures the same shot -> confirmation.
    confirm = app.current_screen
    timeout_event, progress_event = _scheduled_timeouts(confirm)
    confirm.no_event(_button_release_event())
    _assert_cancelled(clock, timeout_event, 'confirm retake timeout')
    _assert_cancelled(clock, progress_event, 'confirm retake progress')
    cancelled_events.extend([timeout_event, progress_event])
    _capture_next_shot(clock, app)
    assert app.current_screen_name == ScreenMgr.CONFIRM_CAPTURE
    assert app.current_screen._current_shot == 1

    # Keep shot 1 -> countdown shot 2 -> confirmation.
    confirm = app.current_screen
    timeout_event, progress_event = _scheduled_timeouts(confirm)
    confirm.keep_event(_button_release_event())
    _assert_cancelled(clock, timeout_event, 'confirm keep shot1 timeout')
    _assert_cancelled(clock, progress_event, 'confirm keep shot1 progress')
    cancelled_events.extend([timeout_event, progress_event])
    _capture_next_shot(clock, app)
    confirm = app.current_screen
    assert app.current_screen_name == ScreenMgr.CONFIRM_CAPTURE
    assert confirm._current_shot == 2

    # Keep the last shot -> processing -> review.
    timeout_event, progress_event = _scheduled_timeouts(confirm)
    confirm.keep_event(_button_release_event())
    _assert_cancelled(clock, timeout_event, 'confirm final keep timeout')
    _assert_cancelled(clock, progress_event, 'confirm final keep progress')
    cancelled_events.extend([timeout_event, progress_event])

    _pump_until(
        clock,
        lambda: app.current_screen_name in (ScreenMgr.PROCESSING, ScreenMgr.REVIEW, ScreenMgr.ERROR),
        label='processing entry after final shot',
    )
    assert app.current_screen_name != ScreenMgr.ERROR, app.current_screen_name
    _pump_until(clock, lambda: app.current_screen_name == ScreenMgr.REVIEW, timeout=5.0, label='review entry')

    review = app.current_screen
    assert isinstance(review, ReviewScreen)

    # -- Review share/dismiss resets the inactivity timeout and must cancel
    #    the previous timeout/progress pair instead of leaking callbacks.
    timeout_event, progress_event = _scheduled_timeouts(review)
    assert _is_scheduled(clock, timeout_event)
    assert _is_scheduled(clock, progress_event)
    review.share_event(_button_release_event())
    _assert_cancelled(clock, timeout_event, 'review share old timeout')
    _assert_cancelled(clock, progress_event, 'review share old progress')
    cancelled_events.extend([timeout_event, progress_event])
    share_timeout_event, share_progress_event = _scheduled_timeouts(review)
    assert share_timeout_event is not timeout_event
    assert _is_scheduled(clock, share_timeout_event)
    assert _is_scheduled(clock, share_progress_event)

    _pump_until(
        clock,
        lambda: getattr(review, 'qr_popup', None) is not None and review.qr_popup.parent is not None,
        label='share popup',
    )
    review._dismiss_qr_popup()
    assert review.qr_popup.parent is None
    _assert_cancelled(clock, share_timeout_event, 'review dismiss old timeout')
    _assert_cancelled(clock, share_progress_event, 'review dismiss old progress')
    cancelled_events.extend([share_timeout_event, share_progress_event])
    dismiss_timeout_event, dismiss_progress_event = _scheduled_timeouts(review)
    assert _is_scheduled(clock, dismiss_timeout_event)
    assert _is_scheduled(clock, dismiss_progress_event)

    # -- done: Review -> Success -> home (START), timers cancelled ---------
    review.home_event(_button_release_event())
    assert review._home_timeout_clock is None
    assert review._home_progress_clock is None
    _assert_cancelled(clock, dismiss_timeout_event, 'review done timeout')
    _assert_cancelled(clock, dismiss_progress_event, 'review done progress')
    cancelled_events.extend([dismiss_timeout_event, dismiss_progress_event])
    assert app.current_screen_name == ScreenMgr.SUCCESS

    success = app.current_screen
    assert isinstance(success, SuccessScreen)
    success.timer_event(None)
    assert app.current_screen_name == ScreenMgr.START
    assert isinstance(app.current_screen, StartScreen)

    # Idempotent cleanup after the guest is back home.
    review._stop_home_timeout()
    review._stop_home_timeout()
    confirm._stop_home_timeout()
    assert review._home_timeout_clock is None
    assert review._home_progress_clock is None
    assert confirm._home_timeout_clock is None
    assert confirm._home_progress_clock is None

    for event in cancelled_events:
        _assert_cancelled(clock, event, 'review/confirm lifecycle event')

    # No capture-flow Clock timeout/progress events remain scheduled.
    remaining = set(clock.get_events())
    for event in cancelled_events:
        assert event not in remaining


def test_confirm_inactivity_timeout_reaches_home_and_cancels(kivy_mock_gl, tmp_path):
    from libs.screens import ConfirmCaptureScreen, ScreenMgr, StartScreen

    clock = kivy_mock_gl
    app = _new_app(tmp_path)
    confirm = _drive_to_first_confirm(clock, app)
    assert isinstance(confirm, ConfirmCaptureScreen)

    timeout_event, progress_event = _scheduled_timeouts(confirm)
    assert _is_scheduled(clock, timeout_event)
    assert _is_scheduled(clock, progress_event)

    # Let the real inactivity Clock timeout fire (get_confirm_timeout -> 1 s).
    _pump_until(
        clock,
        lambda: app.current_screen_name == ScreenMgr.START,
        timeout=4.0,
        label='confirm inactivity timeout -> home',
    )
    assert isinstance(app.current_screen, StartScreen)
    assert confirm._home_timeout_clock is None
    assert confirm._home_progress_clock is None
    _assert_cancelled(clock, timeout_event, 'confirm timeout event')
    _assert_cancelled(clock, progress_event, 'confirm progress event')

    confirm._stop_home_timeout()
    confirm._stop_home_timeout()
    confirm.on_exit()
    assert not confirm._home_timeout_clock
    assert not confirm._home_progress_clock


def test_review_inactivity_timeout_and_retake_return_home_cleanly(kivy_mock_gl, tmp_path):
    from libs.screens import ReviewScreen, ScreenMgr, StartScreen

    clock = kivy_mock_gl
    app = _new_app(tmp_path)

    # -- timeout -> home path --------------------------------------------
    review = _drive_to_review(clock, app)
    assert isinstance(review, ReviewScreen)
    timeout_event, progress_event = _scheduled_timeouts(review)
    assert _is_scheduled(clock, timeout_event)
    assert _is_scheduled(clock, progress_event)

    _pump_until(
        clock,
        lambda: app.current_screen_name == ScreenMgr.START,
        timeout=4.0,
        label='review inactivity timeout -> home',
    )
    assert isinstance(app.current_screen, StartScreen)
    assert review._home_timeout_clock is None
    assert review._home_progress_clock is None
    _assert_cancelled(clock, timeout_event, 'review timeout event')
    _assert_cancelled(clock, progress_event, 'review progress event')
    review._stop_home_timeout()
    review._stop_home_timeout()
    assert not review._home_timeout_clock

    # -- retake -> countdown -> clean home path ---------------------------
    review = _drive_to_review(clock, app)
    timeout_event, progress_event = _scheduled_timeouts(review)
    assert _is_scheduled(clock, timeout_event)

    review.retake_event(_button_release_event())

    _assert_cancelled(clock, timeout_event, 'review retake timeout')
    _assert_cancelled(clock, progress_event, 'review retake progress')
    assert review._home_timeout_clock is None
    assert review._home_progress_clock is None
    assert app.retake_calls == 1
    assert app.deleted_sessions == 1
    assert app.current_screen_name == ScreenMgr.COUNTDOWN

    countdown = app.current_screen
    # Simulate the guest leaving from countdown: ScreenManager-style transition
    # (calls CountdownScreen.on_exit, which must cancel its own timers).
    app.transition_to(ScreenMgr.START)
    assert app.current_screen_name == ScreenMgr.START
    assert isinstance(app.current_screen, StartScreen)
    assert countdown._home_timeout_clock is None
    assert countdown._home_progress_clock is None
    assert not any(app.restart_requests)
    assert not app.recovery_requests
