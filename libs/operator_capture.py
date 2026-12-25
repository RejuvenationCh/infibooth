"""Single-owner operator capture workflow controller.

One ordinary class drives the approved operator Capture workspace: session
begin (with a frozen event/layout), automatic or manual countdown sequences,
single-source retakes that preserve every physical original, and a retryable
durable finish. All slow/native work belongs to the app adapters documented in
``docs/contracts/OPERATOR-WORKSPACE.md``; this controller owns phases, guards,
countdown scheduling and snapshot state only. It never opens a camera, renders,
saves or deletes photos itself.

``clock`` is the Kivy Clock in production and a deterministic scheduler in
tests: any object with ``schedule_once(callback, delay) -> event`` and
``unschedule(event)`` works. Scheduling must accept calls from a save worker;
completion callbacks always run on the clock's owning thread.
"""

from __future__ import annotations

import logging
import threading

from libs import layout_document

logger = logging.getLogger(__name__)

CAPTURE_MODES = ('auto', 'manual')
DEFAULT_MODE = 'auto'

PHASES = (
    'idle',
    'countdown',
    'capturing',
    'manual_wait',
    'review',
    'reconnecting',
    'saving',
    'save_error',
    'cancelling',
)

_BUSY_PHASES = ('countdown', 'capturing', 'saving', 'cancelling')


class OperatorCaptureError(RuntimeError):
    """Raised when an operator capture command is invalid for the current state."""


class OperatorCaptureController:
    """Owns one operator session's capture/finish state machine."""

    CAPTURE_POLL_INTERVAL = 0.1

    def __init__(self, app, clock):
        if app is None:
            raise OperatorCaptureError('OperatorCaptureController needs an app adapter')
        if clock is None or not hasattr(clock, 'schedule_once') or not hasattr(clock, 'unschedule'):
            raise OperatorCaptureError('OperatorCaptureController needs a Clock-like scheduler')
        self.app = app
        self.clock = clock

        self.phase = 'idle'
        self.mode = DEFAULT_MODE
        getter = getattr(app, 'get_operator_capture_mode', None)
        if callable(getter):
            try:
                stored = getter()
                if stored in CAPTURE_MODES:
                    self.mode = stored
            except Exception as exc:  # preference read must never block startup
                logger.warning('operator_capture: could not read capture mode: %s', exc)

        self.session = None
        self.format_idx = None
        self.format_filename = None
        self.required_captures = 0
        self.selected_source = None
        self.countdown = 0
        self.error = None
        self.save_error = None
        self.saved_session_id = None
        self.outputs = []

        self._layout_document = None
        self._clock_event = None
        self._poll_event = None
        self._closed = False
        self._save_worker = None
        self._save_token = 0

        self._capture_token = 0
        self._capture_session_id = None
        self._capture_generation = None
        self._capture_source = None
        self._capture_polls = 0
        self._pending_source = None
        self._retake_previous_selection = None
        self._retake_source = None

        self._cancel_polls = 0

        self._camera_ready = False
        self._camera_message = ''
        self._refresh_camera()

    # ------------------------------------------------------------------
    # camera / clock helpers
    # ------------------------------------------------------------------

    def _refresh_camera(self):
        getter = getattr(self.app, 'get_camera_status', None)
        status = None
        if callable(getter):
            try:
                status = getter()
            except Exception as exc:
                status = {'available': False, 'message': f'Camera status unavailable: {exc}'}
        if isinstance(status, dict):
            self._camera_ready = bool(status.get('available'))
            self._camera_message = str(status.get('message') or '').strip()
        else:
            # No adapter (or malformed status) must not silently claim readiness.
            self._camera_ready = False
            self._camera_message = 'Camera status is unavailable.'
        return self._camera_ready

    def _require_camera(self):
        if not self._refresh_camera():
            raise OperatorCaptureError(
                self._camera_message or 'The selected camera is not ready.'
            )

    def _cancel_timer(self):
        if self._clock_event is not None:
            try:
                self.clock.unschedule(self._clock_event)
            except Exception:
                pass
            self._clock_event = None

    def _cancel_poll(self):
        if self._poll_event is not None:
            try:
                self.clock.unschedule(self._poll_event)
            except Exception:
                pass
            self._poll_event = None

    def _schedule_timer(self, delay, callback):
        self._cancel_timer()
        self._clock_event = self.clock.schedule_once(callback, delay)
        return self._clock_event

    def _schedule_poll(self, delay, callback):
        self._cancel_poll()
        self._poll_event = self.clock.schedule_once(callback, delay)
        return self._poll_event

    # ------------------------------------------------------------------
    # small state helpers
    # ------------------------------------------------------------------

    def _selection(self):
        if self.session is None:
            return []
        return list(self.session.source_selection)

    def _all_taken(self):
        selection = self._selection()
        return len(selection) >= self.required_captures and all(
            bool(value) for value in self._taken(selection)
        )

    def _taken(self, selection=None):
        selection = self._selection() if selection is None else selection
        return [source < len(selection) for source in range(self.required_captures)]

    def _has_remaining(self):
        return len(self._selection()) < self.required_captures

    def _next_source(self):
        return len(self._selection())

    def _selected_path(self):
        if self.session is None or self.selected_source is None:
            return None
        capture = self.session.selected_capture(self.selected_source)
        if not isinstance(capture, dict):
            return None
        reference = capture.get('working') or capture.get('original')
        if not reference:
            return None
        try:
            return str(self.session.resolve(reference))
        except ValueError:
            return None

    def _event_info(self):
        event = None
        if self.session is not None:
            try:
                event = self.session.event_snapshot
            except Exception:
                event = None
        if not isinstance(event, dict):
            event = getattr(self.app, 'active_event', None)
        if not isinstance(event, dict):
            event = {}
        event_id = event.get('id')
        event_name = event.get('name')
        return (
            event_id if isinstance(event_id, str) else None,
            event_name if isinstance(event_name, str) else None,
        )

    def _countdown_seconds(self, source):
        getter = getattr(self.app, 'get_countdown', None)
        try:
            seconds = int(getter(source)) if callable(getter) else 0
        except Exception:
            seconds = int(getattr(self.app, 'COUNTDOWN', 0) or 0)
        return max(0, seconds)

    def _legacy_phase_after_failure(self):
        if self._all_taken():
            return 'review'
        if self.mode == 'manual':
            return 'manual_wait'
        return 'review'

    # ------------------------------------------------------------------
    # countdown
    # ------------------------------------------------------------------

    def _start_countdown(self, source):
        self._cancel_timer()
        self._pending_source = source
        self.selected_source = source
        self.error = None
        self.countdown = self._countdown_seconds(source)
        self.phase = 'countdown'
        if self.countdown <= 0:
            # Zero countdown triggers exactly one immediate capture.
            self.countdown = 0
            self._countdown_finished()
            return
        self._clock_event = self.clock.schedule_once(self._countdown_tick, 1.0)

    def _countdown_tick(self, *_args):
        self._clock_event = None
        if self._closed or self.phase != 'countdown':
            return
        self.countdown = max(0, self.countdown - 1)
        if self.countdown > 0:
            self._clock_event = self.clock.schedule_once(self._countdown_tick, 1.0)
        else:
            self._countdown_finished()

    def _countdown_finished(self):
        self._clock_event = None
        if self._closed or self.phase != 'countdown':
            return
        source = self._pending_source
        self._pending_source = None
        self.countdown = 0
        self._begin_capture(source)

    # ------------------------------------------------------------------
    # capture
    # ------------------------------------------------------------------

    def _begin_capture(self, source):
        if self.session is None:
            self._fail_command('No active operator session owns this capture.')
            return
        try:
            self._require_camera()
        except OperatorCaptureError as exc:
            self._capture_failed(str(exc))
            return

        try:
            self.app.operator_capture(self.session, int(source))
        except Exception as exc:
            self._handle_capture_start_failure(exc)
            return

        self._capture_token += 1
        self._capture_session_id = self.session.id
        self._capture_generation = self.session.generation
        self._capture_source = int(source)
        self._capture_polls = 0
        self.phase = 'capturing'
        self._schedule_poll(self.CAPTURE_POLL_INTERVAL, self._poll_capture)

    def _handle_capture_start_failure(self, exc):
        message = str(exc) or exc.__class__.__name__
        self.error = message
        self._restore_retake_selection()
        self._refresh_camera()
        self.phase = (self._legacy_phase_after_failure()
                      if self._camera_ready or self._all_taken() else 'reconnecting')
        self._clear_capture_identity()

    def _clear_capture_identity(self):
        self._capture_token += 1
        self._capture_session_id = None
        self._capture_generation = None
        self._capture_source = None

    def _capture_state(self):
        getter = getattr(self.app, 'operator_capture_state', None)
        if not callable(getter):
            return {'running': False, 'error': 'Capture state adapter is missing.', 'capture_index': None}
        try:
            state = getter()
        except Exception as exc:
            return {'running': False, 'error': f'Capture state unavailable: {exc}', 'capture_index': None}
        if not isinstance(state, dict):
            return {'running': False, 'error': 'Capture state is malformed.', 'capture_index': None}
        return state

    def _poll_capture(self, *_args):
        self._poll_event = None
        if self._closed or self.phase != 'capturing':
            return
        if self.session is None or self.session.id != self._capture_session_id:
            self._discard_stale_capture('The session changed before the capture finished.')
            return
        if self.session.status != 'active':
            self._discard_stale_capture('The session was closed before the capture finished.')
            return
        if self.session.generation != self._capture_generation:
            self._discard_stale_capture('The session advanced before the capture finished.')
            return

        state = self._capture_state()
        if state.get('running'):
            self._capture_polls += 1
            timeout = max(0.1, float(getattr(self.app, 'CAPTURE_TIMEOUT', 15) or 15))
            if self._capture_polls * self.CAPTURE_POLL_INTERVAL >= timeout:
                self.error = (
                    'The camera did not finish the capture in time. Reconnect the '
                    'camera or restart the booth; every captured photo is preserved.'
                )
                self.phase = 'reconnecting'
                self._schedule_poll(self.CAPTURE_POLL_INTERVAL, self._poll_capture_timeout)
                return
            self._schedule_poll(self.CAPTURE_POLL_INTERVAL, self._poll_capture)
            return

        error = state.get('error')
        if error:
            self._capture_failed(str(error))
            return
        self._capture_succeeded(state.get('capture_index'))

    def _poll_capture_timeout(self, *_args):
        """Keep reporting reconnect-required state while the native op may settle."""
        self._poll_event = None
        if self._closed or self.phase != 'reconnecting':
            return
        if self.session is None:
            return
        if (self.session.id != self._capture_session_id
                or self.session.generation != self._capture_generation
                or self.session.status != 'active'):
            self._discard_stale_capture('The session changed before the capture settled.')
            return
        state = self._capture_state()
        if state.get('running'):
            self._schedule_poll(self.CAPTURE_POLL_INTERVAL, self._poll_capture_timeout)
            return
        if state.get('error'):
            self._capture_failed(str(state['error']))
            return
        self._capture_succeeded(state.get('capture_index'), resume=False)

    def _capture_succeeded(self, capture_index, *, resume=True):
        source = self._capture_source
        was_retake = self._retake_source is not None
        self._clear_capture_identity()
        if self.session is None or source is None:
            self.error = 'Capture finished without an active session; the result was discarded.'
            self.phase = 'idle'
            return
        selection = self.session.source_selection
        if source >= len(selection):
            self._capture_failed('The capture was not registered in the session manifest.')
            return
        if isinstance(capture_index, bool) or not isinstance(capture_index, int):
            capture_index = selection[source]
        if selection[source] != capture_index:
            self._capture_failed(
                'The capture registered a different manifest entry than the adapter reported.'
            )
            return

        self.error = None
        self.selected_source = source
        self._retake_previous_selection = None
        self._retake_source = None

        if self._all_taken():
            self.phase = 'review'
            return
        if not self._refresh_camera():
            self.phase = 'reconnecting'
            return

        remaining = self._has_remaining()
        if resume and remaining and self.mode == 'auto' and not was_retake:
            next_source = self._next_source()
            self._start_countdown(next_source)
            return
        self.phase = 'manual_wait' if remaining and self.mode == 'manual' else 'review'

    def _capture_failed(self, message):
        self._clear_capture_identity()
        self.error = str(message) or 'The camera capture failed.'
        self._restore_retake_selection()
        self._retake_previous_selection = None
        self._retake_source = None
        self._refresh_camera()
        self.phase = (self._legacy_phase_after_failure()
                      if self._camera_ready or self._all_taken() else 'reconnecting')

    def _restore_retake_selection(self):
        previous = self._retake_previous_selection
        if previous is None or self.session is None:
            return
        try:
            current = self.session.source_selection
            for index, capture_index in enumerate(previous):
                if index >= len(current) or current[index] != capture_index:
                    self.session.set_source_selection(index, capture_index)
        except Exception as exc:
            logger.error('operator_capture: could not restore retake selection: %s', exc)
            self.error = (self.error + ' ' if self.error else '') + (
                'The previous photo selection could not be restored; finish or cancel '
                'carefully.'
            )

    def _discard_stale_capture(self, message):
        self._clear_capture_identity()
        self.error = message
        self._retake_previous_selection = None
        self._retake_source = None
        self.session = None
        self.phase = 'idle'
        self.selected_source = None

    # ------------------------------------------------------------------
    # public commands
    # ------------------------------------------------------------------

    def _ensure_open(self):
        if self._closed:
            raise OperatorCaptureError('The operator capture controller is closed.')

    def begin(self, format_idx, mode='auto'):
        """Start one operator session and freeze its event + exact layout."""
        self._ensure_open()
        if self.phase != 'idle' or self.session is not None:
            raise OperatorCaptureError('A session is already active.')
        if mode not in CAPTURE_MODES:
            raise OperatorCaptureError(f'capture mode must be one of {CAPTURE_MODES}')
        try:
            format_idx = int(format_idx)
        except (TypeError, ValueError):
            raise OperatorCaptureError('format index must be an integer') from None
        if format_idx < 0:
            raise OperatorCaptureError('format index must be non-negative')

        self.mode = mode
        self.error = None
        self.save_error = None
        self.saved_session_id = None
        self.outputs = []
        self.selected_source = None
        self.countdown = 0
        self._retake_previous_selection = None
        self._retake_source = None

        try:
            session = self.app.operator_begin_session(format_idx)
        except Exception as exc:
            raise OperatorCaptureError(
                str(exc) or 'The operator session could not be started.'
            ) from exc
        if session is None:
            raise OperatorCaptureError(
                'No session storage is configured for operator captures.'
            )

        try:
            from libs.operator_session import load_frozen_layout

            layout = load_frozen_layout(session)
            required = layout_document.capture_count(layout)
            if required <= 0:
                raise OperatorCaptureError(
                    'This frame has no photo placements to capture. Choose a frame '
                    'with at least one photo layer.'
                )
        except OperatorCaptureError:
            self._abandon_failed_begin(session)
            raise
        except Exception as exc:
            self._abandon_failed_begin(session)
            raise OperatorCaptureError(
                str(exc) or 'The session layout could not be frozen for capture.'
            ) from exc

        self.session = session
        self.format_idx = format_idx
        self.format_filename = getattr(session, 'format', None)
        self.required_captures = int(required)
        self._layout_document = layout
        self.phase = 'manual_wait' if self.mode == 'manual' else 'review'
        if session.source_selection:
            self.selected_source = len(session.source_selection) - 1
            if self._all_taken():
                self.phase = 'review'
        self._refresh_camera()
        return self.snapshot()

    def _abandon_failed_begin(self, session):
        cancel = getattr(self.app, 'operator_cancel_session', None)
        if callable(cancel):
            try:
                cancel(session)
            except Exception as exc:
                logger.warning('operator_capture: failed to abandon unfrozen session: %s', exc)
        self.session = None
        self.phase = 'idle'
        self.required_captures = 0
        self._layout_document = None

    def start_sequence(self):
        """Start/resume the automatic sequence (one command, no per-photo confirm)."""
        self._ensure_open()
        self._require_session_phase('start_sequence', ('review', 'reconnecting'))
        if self.mode != 'auto':
            raise OperatorCaptureError('Automatic sequence is only available in auto mode.')
        if not self._has_remaining():
            if self._all_taken() and self.phase == 'review':
                return self.snapshot()
            raise OperatorCaptureError('All required photos are already captured.')
        self._require_camera()
        self.error = None
        self._start_countdown(self._next_source())
        return self.snapshot()

    def capture_next(self):
        """Capture exactly one photo in manual mode."""
        self._ensure_open()
        self._require_session_phase('capture_next', ('manual_wait', 'review', 'reconnecting'))
        if self.mode != 'manual':
            raise OperatorCaptureError('Manual capture is only available in manual mode.')
        if not self._has_remaining():
            if self._all_taken() and self.phase == 'review':
                return self.snapshot()
            raise OperatorCaptureError('All required photos are already captured.')
        self._require_camera()
        self.error = None
        self._start_countdown(self._next_source())
        return self.snapshot()

    def retake(self, source):
        """Replace one captured logical source; the previous take stays on disk."""
        self._ensure_open()
        self._require_session_phase('retake', ('review', 'manual_wait'))
        try:
            source = int(source)
        except (TypeError, ValueError):
            raise OperatorCaptureError('retake source must be an integer') from None
        if source < 0 or source >= self.required_captures:
            raise OperatorCaptureError(
                f'retake source must be between 0 and {self.required_captures - 1}'
            )
        selection = self._selection()
        if source >= len(selection):
            raise OperatorCaptureError('That photo has not been captured yet.')
        if self.session.selected_capture(source) is None:
            raise OperatorCaptureError('That photo has no captured image to retake.')
        self._require_camera()
        self.error = None
        self.selected_source = source
        self._retake_source = source
        self._retake_previous_selection = list(selection)
        self._start_countdown(source)
        return self.snapshot()

    def select_source(self, source):
        """Select a captured source for review/retake; -1 clears the selection."""
        self._ensure_open()
        if self.session is None:
            raise OperatorCaptureError('No active operator session.')
        try:
            source = int(source)
        except (TypeError, ValueError):
            raise OperatorCaptureError('selected source must be an integer') from None
        if source == -1:
            self.selected_source = None
            return self.snapshot()
        if source < 0 or source >= self.required_captures:
            raise OperatorCaptureError(
                f'selected source must be between 0 and {self.required_captures - 1}'
            )
        self.selected_source = source
        return self.snapshot()

    def set_mode(self, mode):
        """Change the persisted auto/manual preference; frozen once a session starts."""
        self._ensure_open()
        if mode not in CAPTURE_MODES:
            raise OperatorCaptureError(f'capture mode must be one of {CAPTURE_MODES}')
        if self.session is not None:
            raise OperatorCaptureError(
                'Capture mode is frozen for the running session; finish or cancel it first.'
            )
        setter = getattr(self.app, 'set_operator_capture_mode', None)
        if callable(setter):
            try:
                setter(mode)
            except Exception as exc:
                raise OperatorCaptureError(
                    f'The capture mode preference could not be saved: {exc}'
                ) from exc
        self.mode = mode
        return self.snapshot()

    def finish(self):
        """Start a durable save and return ``saving`` without waiting for I/O."""
        self._ensure_open()
        if self.phase == 'saving':
            raise OperatorCaptureError('A save is already in progress.')
        self._require_session_phase('finish', ('review',))
        if not self._all_taken():
            raise OperatorCaptureError('Capture all required photos before finishing.')
        self.error = None
        return self._execute_finish()

    def retry_save(self):
        """Retry a save in the worker, keeping the same session and originals."""
        self._ensure_open()
        if self.phase != 'save_error':
            raise OperatorCaptureError('There is no failed save to retry.')
        return self._execute_finish()

    def _execute_finish(self):
        session = self.session
        if session is None:
            raise OperatorCaptureError('No active operator session to finish.')
        self.phase = 'saving'
        self.save_error = None
        self._save_token += 1
        token = self._save_token
        session_id = session.id
        generation = session.generation

        def save():
            result = None
            error = None
            try:
                paths = self._finish_paths(session)
                result = self.app.operator_finish_session(session, paths)
            except Exception as exc:
                error = str(exc) or 'Saving the session failed.'
            self.clock.schedule_once(
                lambda _dt: self._finish_complete(
                    session, session_id, generation, token, result, error,
                ), 0,
            )

        # Non-daemon ownership keeps durable writes alive through shutdown. The
        # app must keep its instance lock until this worker exits.
        self._save_worker = threading.Thread(
            target=save, name=f'operator-save-{session_id}', daemon=False,
        )
        try:
            self._save_worker.start()
        except Exception as exc:
            self.phase = 'save_error'
            self.save_error = str(exc) or 'Saving the session failed.'
        return self.snapshot()

    def _finish_complete(self, session, session_id, generation, token, result, error):
        """Publish worker results on the injected clock for the owning run only."""
        if (self._closed or token != self._save_token
                or self.session is not session or session.id != session_id
                or session.generation != generation or self.phase != 'saving'):
            return
        if error:
            self.phase = 'save_error'
            self.save_error = error
            return

        # A durable completion is the only success signal; never trust a message.
        if getattr(session, 'status', None) != 'completed':
            self.phase = 'save_error'
            self.save_error = (
                'The session was not durably completed; keep the review open and retry.'
            )
            return

        outputs = []
        saved_session_id = getattr(session, 'id', None)
        if isinstance(result, dict):
            if result.get('session_id'):
                saved_session_id = result['session_id']
            if isinstance(result.get('outputs'), list):
                outputs = [dict(entry) for entry in result['outputs'] if isinstance(entry, dict)]
        if not outputs:
            outputs = [dict(entry) for entry in session.data.get('outputs') or []
                       if isinstance(entry, dict)]

        applied = getattr(self.app, 'operator_finish_applied', None)
        if callable(applied):
            try:
                applied(session, result)
            except Exception as exc:
                # Storage already completed: retrying the durable write is unsafe.
                logger.warning('operator_capture: saved-session cleanup failed: %s', exc)
                self.error = f'The session was saved, but cleanup failed: {exc}'
        self._clear_session_state(keep_saved=True)
        self.saved_session_id = saved_session_id
        self.outputs = outputs
        self.phase = 'idle'
        self.save_error = None
        reload_layouts = getattr(self.app, 'operator_reload_layouts', None)
        if callable(reload_layouts):
            try:
                reload_layouts()
            except Exception as exc:
                logger.warning('operator_capture: layout reload after save failed: %s', exc)

    def has_active_save_worker(self):
        """Whether native rendering/storage still owns the session (even closed)."""
        return self._save_worker is not None and self._save_worker.is_alive()

    def wait_for_save_worker(self, timeout=None):
        """Shutdown-only join; never call this from an interactive save action."""
        worker = self._save_worker
        if worker is not None and worker.ident is not None:
            worker.join(timeout)
        return not self.has_active_save_worker()

    def _finish_paths(self, session):
        selector = getattr(self.app, 'operator_select_paths', None)
        if callable(selector):
            try:
                paths = selector(session)
                if isinstance(paths, (list, tuple)):
                    return [str(path) for path in paths]
            except Exception as exc:
                raise OperatorCaptureError(
                    f'Could not read the selected photos for rendering: {exc}'
                ) from exc
        return [str(path) for path in session.selection_paths()]

    def cancel(self):
        """Explicitly cancel: settle any native capture, preserve originals, abandon."""
        self._ensure_open()
        if self.session is None:
            self.phase = 'idle'
            self.error = None
            return self.snapshot()
        if self.phase == 'saving':
            raise OperatorCaptureError(
                'Wait for the save to finish before cancelling the session.'
            )
        if self.phase == 'cancelling':
            return self.snapshot()

        self.error = None
        self._cancel_timer()
        if self.phase == 'capturing' or self._poll_event is not None:
            # A native capture may still be running; settle it before abandoning.
            self._cancel_poll()
            self._capture_token += 1
            self.phase = 'cancelling'
            self._cancel_polls = 0
            self._schedule_poll(self.CAPTURE_POLL_INTERVAL, self._poll_cancel)
            return self.snapshot()

        self.phase = 'cancelling'
        self._cancel_polls = 0
        self._finish_cancel()
        return self.snapshot()

    def _poll_cancel(self, *_args):
        self._poll_event = None
        if self._closed or self.phase != 'cancelling':
            return
        if self.session is None:
            self.phase = 'idle'
            return
        state = self._capture_state()
        if state.get('running'):
            self._cancel_polls += 1
            timeout = max(0.1, float(getattr(self.app, 'CAPTURE_TIMEOUT', 15) or 15))
            if self._cancel_polls * self.CAPTURE_POLL_INTERVAL >= timeout:
                self.error = (
                    'The camera operation did not settle; restart the booth before '
                    'capturing again. The session and original photos are preserved.'
                )
            self._schedule_poll(self.CAPTURE_POLL_INTERVAL, self._poll_cancel)
            return
        self._finish_cancel()

    def _finish_cancel(self):
        session = self.session
        cancel = getattr(self.app, 'operator_cancel_session', None)
        if callable(cancel):
            try:
                cancel(session)
            except Exception as exc:
                self.error = str(exc) or 'The session could not be cancelled yet.'
                self._cancel_polls += 1
                timeout = max(0.1, float(getattr(self.app, 'CAPTURE_TIMEOUT', 15) or 15))
                if self._cancel_polls * self.CAPTURE_POLL_INTERVAL >= timeout:
                    self.error = (
                        'The camera could not be released; restart the booth. The '
                        'session and original photos are preserved.'
                    )
                    return
                self._schedule_poll(self.CAPTURE_POLL_INTERVAL, self._poll_cancel)
                return
        self._clear_session_state(keep_saved=False)
        self.phase = 'idle'
        self.error = None
        self.save_error = None

    def _clear_session_state(self, keep_saved):
        self.session = None
        self.format_idx = None
        self.format_filename = None
        self.required_captures = 0
        self.selected_source = None
        self.countdown = 0
        self._layout_document = None
        self._pending_source = None
        self._clear_capture_identity()
        self._cancel_timer()
        self._cancel_poll()
        self._retake_previous_selection = None
        self._retake_source = None
        if not keep_saved:
            self.saved_session_id = None
            self.outputs = []

    def close(self):
        """Stop clock work without releasing native workers or their sessions."""
        self._closed = True
        self._cancel_timer()
        self._cancel_poll()

    # ------------------------------------------------------------------
    # guards / snapshot
    # ------------------------------------------------------------------

    def _require_session_phase(self, command, allowed_phases):
        if self.session is None:
            raise OperatorCaptureError(f'Begin an operator session before {command}.')
        if self._capture_session_id is not None:
            raise OperatorCaptureError('Wait for the pending camera operation to settle.')
        if self.phase not in allowed_phases:
            raise OperatorCaptureError(
                f'{command} is not available in phase {self.phase!r}.'
            )

    def snapshot(self):
        """Plain-dict view of the controller state (exact contract keys)."""
        self._refresh_camera()
        selection = self._selection()
        taken = self._taken(selection)
        event_id, event_name = self._event_info()
        busy = self.phase in _BUSY_PHASES
        all_taken = bool(self.required_captures) and all(taken)
        has_remaining = len(selection) < self.required_captures and self._capture_session_id is None

        selected_source = self.selected_source
        if selected_source is not None and selected_source >= self.required_captures:
            selected_source = None

        can_start = (
            self.session is not None
            and self.mode == 'auto'
            and self.phase in ('review', 'reconnecting')
            and self._camera_ready
            and has_remaining
        )
        can_capture = (
            self.session is not None
            and self.mode == 'manual'
            and self.phase in ('manual_wait', 'review', 'reconnecting')
            and self._camera_ready
            and has_remaining
        )
        can_retake = (
            self.session is not None
            and self.phase in ('review', 'manual_wait')
            and selected_source is not None
            and selected_source < len(selection)
            and self._camera_ready
        )
        can_finish = (
            self.session is not None
            and self.phase == 'review'
            and all_taken
        )
        can_retry = self.phase == 'save_error'
        can_cancel = (
            self.session is not None
            and self.phase not in ('saving', 'cancelling')
        )

        return {
            'phase': self.phase,
            'mode': self.mode,
            'retaking': self._retake_source is not None,
            'event_id': event_id,
            'event_name': event_name,
            'format_idx': self.format_idx,
            'format_filename': self.format_filename,
            'required_captures': int(self.required_captures),
            'source_selection': list(selection),
            'taken': list(taken),
            'selected_source': selected_source,
            'selected_path': self._selected_path(),
            'countdown': int(self.countdown),
            'camera_ready': bool(self._camera_ready),
            'camera_message': self._camera_message,
            'error': self.error,
            'save_error': self.save_error,
            'saved_session_id': self.saved_session_id,
            'outputs': [dict(entry) for entry in self.outputs if isinstance(entry, dict)],
            'can_start': bool(can_start),
            'can_capture': bool(can_capture),
            'can_retake': bool(can_retake),
            'can_finish': bool(can_finish),
            'can_retry': bool(can_retry),
            'can_cancel': bool(can_cancel),
            'busy': bool(busy),
        }

    def _fail_command(self, message):
        self.error = message
