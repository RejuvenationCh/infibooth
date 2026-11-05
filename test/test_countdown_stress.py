#!/usr/bin/env python3
"""Legacy manual countdown/capture screen-flow stress harness.

This is a deliberate screen-flow check, not an automated pytest module (it is
excluded from collection by test/conftest.py). It drives the real
CountdownScreen/ConfirmCaptureScreen with fake devices under Kivy's mock GL and
asserts that each fake-device scenario produces the expected screen transition
or restart/recovery outcome.

Run:
    .venv/bin/python test/test_countdown_stress.py --iterations 50
"""
import argparse
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

# Ponytail: this stays a focused screen-flow stress test with fake devices.
# If we ever need to reproduce hardware-specific DSLR bugs, extend the fake
# device scenarios instead of booting the full application here.
os.environ.setdefault('KIVY_NO_ARGS', '1')
os.environ.setdefault('KIVY_GL_BACKEND', 'mock')

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from kivy.config import Config as KivyConfig

KivyConfig.set('kivy', 'window', 'sdl2')
KivyConfig.set('graphics', 'fullscreen', '0')
KivyConfig.set('graphics', 'width', '800')
KivyConfig.set('graphics', 'height', '600')

from kivy.base import EventLoop
from kivy.clock import Clock

from libs.file_utils import FileUtils
from libs.screens import ConfirmCaptureScreen, CountdownScreen, ScreenMgr


class DummyFormat:
    def get_aspect_ratio(self):
        return 1.0

    def get_photos_required(self):
        return 1

    def get_filename(self):
        return 'dummy.json'


class FakeDevices:
    """Fake capture device with the legacy scenario matrix (no real hardware)."""

    def __init__(self, hang_time=2.0):
        self.hang_time = hang_time
        self.current_scenario = 'ok_fast'
        self.preview = np.zeros((720, 720, 3), dtype=np.uint8)
        self._preview_frame_id = 0

    def get_preview_fps(self):
        return 30

    def get_preview_frame_id(self):
        self._preview_frame_id += 1
        return self._preview_frame_id

    def get_preview(self, aspect_ratio=None):
        return self.preview.copy()

    def capture(self, output_name, aspect_ratio=None, flash_fn=None):
        scenario = self.current_scenario
        image = np.full((960, 960, 3), 180, dtype=np.uint8)
        small_path = FileUtils.get_small_path(output_name)

        if scenario == 'exception':
            raise RuntimeError('Synthetic capture failure at countdown end')

        if scenario == 'hang':
            time.sleep(self.hang_time)
            return

        if scenario == 'slow_full':
            time.sleep(0.15)

        if scenario != 'missing_full':
            cv2.imwrite(output_name, image)

        if scenario == 'delayed_small':
            def write_small_later():
                time.sleep(0.2)
                cv2.imwrite(small_path, FileUtils.resize(image))

            threading.Thread(target=write_small_later, daemon=True).start()
        elif scenario == 'corrupt_small':
            Path(small_path).write_bytes(b'not-a-jpeg')
        elif scenario not in {'missing_small', 'missing_full'}:
            cv2.imwrite(small_path, FileUtils.resize(image))


class FakeApp:
    """Minimal fake of the current PhotoboothApp surface used by these screens."""

    FULLSCREEN = False
    SHARE = False
    FILTERS = False
    COUNTDOWN = 1
    CAPTURE_TIMEOUT = 0.5
    PROCESSING_TIMEOUT = 1.0
    SAVE_TIMEOUT = 1.0
    BLUR_CAMERA = False
    BLUR_IMAGES = False
    BLUR_COLLAGE = False
    PREVIEW_BLUR_REFRESH_FRAMES = 1
    ringled = None

    def __init__(self, tmp_dir, devices):
        self.tmp_directory = tmp_dir
        self.save_directory = os.path.join(tmp_dir, 'save')
        self.devices = devices
        self.print_formats = [DummyFormat(), DummyFormat()]
        self.processes = []
        self._process_lock = threading.Lock()
        self._process_state = {
            'kind': None,
            'token': None,
            'error': None,
            'traceback': None,
            'started_at': None,
            'finished_at': None,
        }
        self._process_token = 0
        self._pending_photo_lock = threading.Lock()
        self.pending_photo_tasks = []
        self._pending_photo_started_at = None
        self._pending_photo_error = None
        self.transitions = []
        self.transition_kwargs = {}
        self.current_screen_name = ScreenMgr.COUNTDOWN
        self.last_transition = None
        self.thread_errors = []
        self.confirm_screen = None
        self.restart_requested = False
        self.recovery_reasons = []
        self.session_starts = 0
        self.session_abandons = 0
        self.retakes = 0
        self.saved_session_directory = None
        self.saved_files = []

    # -- i18n / screen-facing helpers ---------------------------------

    def t(self, key, default=None, **kwargs):
        return default if default is not None else key

    def get_current_screen_name(self):
        return self.current_screen_name

    def get_event_branding(self):
        return {'title': None, 'subtitle': None, 'accent_color': None}

    def get_available_format_indices(self):
        return list(range(len(self.print_formats)))

    def get_share_state(self):
        return {'url': None, 'kind': 'unconfigured', 'session_id': None, 'reason': 'unavailable'}

    def start_session(self, format_idx):
        self.session_starts += 1
        return None

    def retake_session(self, format_idx):
        self.retakes += 1
        return self.start_session(format_idx)

    def abandon_active_session(self):
        self.session_abandons += 1

    # -- shots / formats ----------------------------------------------

    def get_shot(self, shot_idx):
        return os.path.join(self.tmp_directory, f'capture-{shot_idx}.jpg')

    def get_collage(self):
        return os.path.join(self.tmp_directory, 'collage.jpg')

    def get_shots_to_take(self, format=0):
        return self.print_formats[format].get_photos_required()

    def get_format_aspect_ratio(self, format_idx):
        return self.print_formats[format_idx].get_aspect_ratio()

    # -- background process state machine (mirrors PhotoboothApp) ------

    def _start_background_process(self, kind, target, *args, **kwargs):
        with self._process_lock:
            self._process_token += 1
            process_token = self._process_token
            self._process_state = {
                'kind': kind,
                'token': process_token,
                'error': None,
                'traceback': None,
                'started_at': time.monotonic(),
                'finished_at': None,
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
                    if self._process_state.get('token') == process_token:
                        self._process_state['error'] = error
                        self._process_state['traceback'] = error_traceback
                        self._process_state['finished_at'] = time.monotonic()

        process = threading.Thread(target=run_target, name=f'fake-{kind}', daemon=True)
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
        if state.get('kind') != kind:
            return False
        if state.get('finished_at') is not None:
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

    # -- capture / collage --------------------------------------------

    def _capture_with_stress_reporting(self, output_name, aspect_ratio):
        try:
            self.devices.capture(output_name, aspect_ratio, None)
        except Exception:
            self.thread_errors.append(traceback.format_exc())
            raise

    def trigger_shot(self, shot_idx, format_idx):
        aspect_ratio = self.get_format_aspect_ratio(format_idx)
        self._start_background_process(
            'shot', self._capture_with_stress_reporting, self.get_shot(shot_idx), aspect_ratio,
        )

    def is_shot_completed(self, shot_idx):
        return not any(process.is_alive() for process in self.processes)

    def _assemble_collage(self, output_path, image_paths):
        loaded = []
        for image_path in image_paths:
            image = cv2.imread(image_path)
            if image is None:
                raise RuntimeError(
                    f'Synthetic collage failure: missing capture {os.path.basename(image_path)}'
                )
            loaded.append(image)
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        shutil.copyfile(image_paths[0], output_path)

    def trigger_collage(self, format=0):
        photos = [self.get_shot(index) for index in range(self.get_shots_to_take(format))]
        self._start_background_process('collage', self._assemble_collage, self.get_collage(), photos)

    def is_collage_completed(self):
        return not any(process.is_alive() for process in self.processes)

    # -- pending photo tasks (save) -----------------------------------

    def start_photo_task(self, target, *args):
        def run_target():
            try:
                target(*args)
            except Exception:
                with self._pending_photo_lock:
                    self._pending_photo_error = traceback.format_exc()

        task = threading.Thread(target=run_target, name='fake-photo-task', daemon=True)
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
        if not os.path.isdir(self.tmp_directory):
            return
        all_files = sorted(os.listdir(self.tmp_directory))
        if not all_files:
            return
        destination = os.path.join(self.save_directory, 'saved-session')
        os.makedirs(destination, exist_ok=True)
        moved_files = []
        for filename in all_files:
            if '_small' in filename or '_print' in filename:
                continue
            source = os.path.join(self.tmp_directory, filename)
            if not os.path.isfile(source):
                continue
            FileUtils.move_file(source, os.path.join(destination, filename))
            moved_files.append(filename)
        if moved_files:
            self.saved_session_directory = destination
            self.saved_files = moved_files

    # -- lifecycle / transition ---------------------------------------

    def request_restart(self):
        self.restart_requested = True

    def recover_devices_and_return_home(self, reason='unknown'):
        self.recovery_reasons.append(reason)
        self.abandon_background_processes(kind='shot', reason=reason)
        self.transition_to(ScreenMgr.START)

    def transition_to(self, new_state, **kwargs):
        self.last_transition = new_state
        self.current_screen_name = new_state
        self.transition_kwargs = dict(kwargs)
        self.transitions.append((new_state, kwargs))
        if new_state == ScreenMgr.CONFIRM_CAPTURE and self.confirm_screen is not None:
            self.confirm_screen.on_entry(kwargs)


# Expected terminal outcome for each fake-device scenario. A success capture must
# reach the review screen with the collage saved; a broken capture must reach the
# error screen, recovery, or a restart request instead of looping or saving.
SCENARIO_EXPECTATIONS = {
    'ok_fast': {'transition': ScreenMgr.REVIEW},
    'slow_full': {'transition': ScreenMgr.REVIEW},
    'delayed_small': {'transition': ScreenMgr.REVIEW},
    'missing_small': {'transition': ScreenMgr.REVIEW},
    'corrupt_small': {'transition': ScreenMgr.REVIEW},
    'missing_full': {'transition': ScreenMgr.ERROR},
    'exception': {'transition': ScreenMgr.START, 'capture_exception': True},
    'hang': {'restart_requested': True},
}


def pump_clock(duration, step=0.01):
    deadline = time.perf_counter() + duration
    while time.perf_counter() < deadline:
        Clock.tick()
        time.sleep(step)


def cleanup_iteration(countdown_screen, confirm_screen, tmp_dir):
    for callback in (
        countdown_screen.timer_trigger,
        countdown_screen.timer_event,
        confirm_screen.timer_event,
    ):
        try:
            Clock.unschedule(callback)
        except Exception:
            pass

    try:
        countdown_screen.on_exit()
    except Exception:
        pass

    if hasattr(confirm_screen, 'auto_leave'):
        Clock.unschedule(confirm_screen.auto_leave)

    try:
        confirm_screen.on_exit()
    except Exception:
        pass

    for file_path in Path(tmp_dir).glob('*'):
        if file_path.is_file():
            file_path.unlink()

    pump_clock(0.02)


def evaluate_iteration(app, scenario):
    """Compare the observed terminal behavior with the scenario's expectation."""
    expected = SCENARIO_EXPECTATIONS[scenario]
    problems = []

    expected_transition = expected.get('transition')
    if expected_transition is not None and app.last_transition != expected_transition:
        problems.append(
            f'expected transition {expected_transition!r}, got {app.last_transition!r}'
        )

    expects_capture_exception = expected.get('capture_exception', False)
    if expects_capture_exception and not app.thread_errors:
        problems.append('expected the synthetic capture exception to be recorded')
    if not expects_capture_exception and app.thread_errors:
        last_line = app.thread_errors[0].strip().splitlines()[-1]
        problems.append(f'unexpected capture thread exception: {last_line}')

    expects_restart = expected.get('restart_requested', False)
    if app.restart_requested is not expects_restart:
        problems.append(
            f'restart_requested={app.restart_requested!r}, expected {expects_restart!r}'
        )

    if expected_transition == ScreenMgr.REVIEW:
        if not app.saved_session_directory:
            problems.append('reached review without saving a session')
        else:
            collage_path = os.path.join(app.saved_session_directory, 'collage.jpg')
            if not os.path.isfile(collage_path):
                problems.append('reached review without a saved collage.jpg')
    elif app.saved_session_directory:
        problems.append('fault scenario saved a session although capture was broken')

    status = 'ok' if not problems else 'mismatch'
    return {
        'scenario': scenario,
        'transition': app.last_transition,
        'restart_requested': app.restart_requested,
        'thread_errors': list(app.thread_errors),
        'problems': problems,
        'status': status,
    }


def run_iteration(app, countdown_screen, scenario, deadline):
    app.devices.current_scenario = scenario
    app.last_transition = None
    app.current_screen_name = ScreenMgr.COUNTDOWN
    app.transitions.clear()
    app.transition_kwargs.clear()
    app.thread_errors.clear()
    app.restart_requested = False
    app.saved_session_directory = None
    app.saved_files = []

    countdown_screen.on_entry({'shot': 0, 'format': 0})
    countdown_screen._timer_active = True
    countdown_screen.start_countdown()

    if countdown_screen._clock is not None:
        Clock.unschedule(countdown_screen._clock)
        countdown_screen._clock = None

    countdown_screen.timer_event(None)
    Clock.unschedule(countdown_screen.timer_trigger)
    countdown_screen._clock_trigger = None

    started_at = time.perf_counter()
    while time.perf_counter() - started_at < deadline:
        countdown_screen.timer_trigger(None)
        pump_clock(0.02)
        if app.restart_requested or app.last_transition is not None:
            break

    return evaluate_iteration(app, scenario)


def main():
    parser = argparse.ArgumentParser(description='Stress test the countdown end/capture handoff.')
    parser.add_argument('--iterations', type=int, default=200)
    parser.add_argument('--deadline', type=float, default=0.8, help='Max seconds allowed per countdown cycle')
    parser.add_argument('--hang-time', type=float, default=12.0, help='Synthetic capture stall duration')
    args = parser.parse_args()

    EventLoop.ensure_window()

    scenarios = list(SCENARIO_EXPECTATIONS)
    counts = Counter()
    failures = []

    for index in range(args.iterations):
        scenario = scenarios[index % len(scenarios)]

        with tempfile.TemporaryDirectory(prefix='countdown-stress-') as tmp_dir:
            app = FakeApp(tmp_dir=tmp_dir, devices=FakeDevices(hang_time=args.hang_time))
            countdown_screen = CountdownScreen(app, name=ScreenMgr.COUNTDOWN)
            confirm_screen = ConfirmCaptureScreen(app, name=ScreenMgr.CONFIRM_CAPTURE)
            app.confirm_screen = confirm_screen

            result = run_iteration(app, countdown_screen, scenario, args.deadline)
            counts[result['status']] += 1

            if result['status'] != 'ok':
                failures.append(result)

            cleanup_iteration(countdown_screen, confirm_screen, tmp_dir)

    print('Countdown stress test summary')
    print('=============================')
    print(f'Iterations: {args.iterations}')
    print(f'Deadline:   {args.deadline:.2f}s')
    print(f'Hang time:  {args.hang_time:.2f}s')
    print()
    print('Scenarios and expected terminal outcome:')
    for scenario, expectation in SCENARIO_EXPECTATIONS.items():
        if 'transition' in expectation:
            outcome = f"transition -> {expectation['transition']}"
        else:
            outcome = 'restart requested for a hung capture'
        suffix = ' (+ synthetic capture exception)' if expectation.get('capture_exception') else ''
        print(f'  {scenario:14} {outcome}{suffix}')
    print()

    for status in sorted(counts):
        print(f'{status:16} {counts[status]}')

    if failures:
        print()
        print('Sample mismatches')
        print('-----------------')
        for failure in failures[:10]:
            print(
                f"scenario={failure['scenario']} transition={failure['transition']} "
                f"restart_requested={failure['restart_requested']}"
            )
            for problem in failure['problems']:
                print(f'  - {problem}')
            for thread_error in failure['thread_errors']:
                print(thread_error.rstrip())
                print('---')
        raise SystemExit(1)


if __name__ == '__main__':
    main()
