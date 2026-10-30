"""Packaged fake-camera acceptance for the operator workspace.

Drives the real Kivy workspace + OperatorCaptureController + real session/renderer
stores with a synthetic camera only. Never touches a physical camera or user library.
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import time
import threading
import traceback

import cv2
import numpy as np

from libs import app_paths


class FakeOperatorCamera:
    """Synthetic camera used only by --operator-check; explicitly labelled fake."""

    def __init__(self):
        self.frame_id = 0
        self.closed = False
        self.captures = 0
        self.failure_attempts = set()
        self.offline_after = None
        self.offline = False

    def get_preview(self, aspect_ratio=None, zoom=None):
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        frame[:, :, 0] = 40 + self.frame_id % 100
        frame[:, :, 1] = 110
        frame[:, :, 2] = 60
        cv2.putText(frame, 'SYNTHETIC CAMERA', (20, 240), cv2.FONT_HERSHEY_SIMPLEX,
                    1.0, (255, 255, 255), 2)
        return frame

    def get_preview_frame_id(self):
        self.frame_id += 1
        return self.frame_id

    def get_preview_fps(self):
        return 15

    def get_preview_rotation(self):
        return 0

    def is_healthy(self):
        return not self.closed and not self.offline

    def has_physical_flash(self):
        return False

    def has_printer(self):
        return False

    def get_printer_status(self):
        return {'ok': False, 'state': 'unavailable', 'reasons': ['unavailable']}

    def get_diagnostic_status(self):
        return {
            'camera_ok': not self.closed and not self.offline,
            'camera_name': 'FakeOperatorCamera',
            'backend': 'fake',
            'model': 'Synthetic operator camera',
            'port': 'test',
            'printer_ok': False,
            'printer_name': None,
            'printer_state': 'unavailable',
            'printer_reasons': ['unavailable'],
        }

    def capture(self, output_name, aspect_ratio=None, flash_fn=None,
                preserve_original_path=None):
        self.captures += 1
        if self.captures in self.failure_attempts:
            raise RuntimeError('injected capture failure')
        width, height = 1200, 1800
        image = np.zeros((height, width, 3), dtype=np.uint8)
        image[:, :, 0] = 40 + self.captures * 20
        image[:, :, 1] = 90
        image[:, :, 2] = 140
        cv2.putText(image, f'SYNTHETIC TAKE {self.captures}', (80, height // 2),
                    cv2.FONT_HERSHEY_SIMPLEX, 2.0, (255, 255, 255), 4)
        os.makedirs(os.path.dirname(os.path.abspath(output_name)), exist_ok=True)
        cv2.imwrite(output_name, image)
        if preserve_original_path:
            os.makedirs(os.path.dirname(os.path.abspath(preserve_original_path)), exist_ok=True)
            cv2.imwrite(preserve_original_path, image)
        if self.captures == self.offline_after:
            self.offline = True

    def close(self):
        self.closed = True


def _prepare_layout(app):
    from libs.layout_editor_model import LayoutEditorModel

    model = LayoutEditorModel(templates_dir=app_paths.templates_dir())
    model.new_layout(600, 1800, name='Operator Check Layered Frame')
    for source, (x, y) in enumerate(((20, 20), (310, 20), (20, 620))):
        model.add_photo_layer(x=x, y=y, width=270, height=560, source=source)
    text_id = model.add_text_layer(text='Operator check', x=20, y=1500, width=560,
                                   height=120, font_size=72)
    model.update_layer(text_id, color='#f0b84b', align='center')
    filename = model.save()
    active_id = app.event_store.get_active_event_id()
    event = app.event_store.get_event(active_id)
    templates = list((event.get('settings') or {}).get('templates') or [])
    if filename not in templates:
        templates.append(filename)
    event.setdefault('settings', {})['templates'] = templates
    event['settings']['templates'] = [filename]
    event['settings']['countdown_first'] = 0
    event['settings']['countdown_next'] = 0
    app.event_store.save_event(event)
    app.refresh_active_event()
    app.reload_layouts()
    index = next((i for i, template in enumerate(app.print_formats)
                  if os.path.basename(str(template.get_filename())) == filename), None)
    if index is None:
        raise RuntimeError('operator check layout was not loaded')
    return filename, index


def _hash_files(paths):
    return {os.path.basename(path): hashlib.sha256(open(path, 'rb').read()).hexdigest()
            for path in paths}


def run_operator_check(app, output_dir):
    results = {
        'product': 'InfiBooth',
        'kind': 'operator-workspace-fake-camera-check',
        'output_dir': os.path.abspath(output_dir),
        'data_root': str(app_paths.data_root()),
        'frozen': app_paths.is_frozen(),
        'steps': [],
        'ok': False,
    }

    app.exit_code = 1

    def step(name, **data):
        entry = {'step': name, **data}
        results['steps'].append(entry)
        print('OPERATOR_STEP ' + json.dumps(entry, default=str), flush=True)

    try:
        from kivy.clock import Clock
        from libs.screens import ScreenMgr

        os.makedirs(output_dir, exist_ok=True)
        fake = FakeOperatorCamera()
        app.devices = fake
        app._camera_init_error = None
        app._camera_settings_error = None
        app._camera_settings = None
        filename, index = _prepare_layout(app)
        screen = app.sm.get_screen(ScreenMgr.OPERATOR_WORKSPACE)
        app.transition_to(ScreenMgr.OPERATOR_WORKSPACE)
        assert screen.controller is not None, 'workspace controller missing'
        screen._capture_view._refresh_options()
        view = screen._capture_view
        controller = screen.controller
        state = {'stage': 'start_auto'}
        deadline = time.time() + 90
        fake.failure_attempts = {2}
        fake.offline_after = 4

        def tick(_dt):
            try:
                assert time.time() < deadline, 'operator check timed out'
                snapshot = controller.snapshot()
                phase, stage = snapshot['phase'], state['stage']
                if stage == 'start_auto':
                    assert view._current_frame_index() == index
                    assert len(view.frame_spinner.values) == 1
                    view.mode_spinner.text = 'Automatic sequence'
                    view._primary()
                    state['stage'] = 'resume_auto'
                    step('session_started', required_captures=controller.required_captures,
                         mode=controller.mode, filtered_frames=len(view.frame_spinner.values))
                elif stage == 'resume_auto':
                    if phase != 'review' or sum(snapshot['taken']) != 1:
                        return
                    assert snapshot['can_start'], snapshot
                    screen.show_page('sessions')
                    assert screen._page == 'capture' and screen._guard_overlay is not None
                    assert app._on_request_close() is True
                    screen._dismiss_guard()
                    view._primary()
                    state['stage'] = 'final_offline'
                    step('auto_resumed_after_failure', earlier_photos_kept=True,
                         navigation_and_quit_guarded=True)
                elif stage == 'final_offline':
                    if phase != 'review' or not all(snapshot['taken']):
                        return
                    assert not snapshot['camera_ready'] and snapshot['can_finish'], snapshot
                    session = controller.session
                    originals = sorted(glob.glob(str(session.directory / 'originals' / '*.jpg')))
                    assert len(originals) == 3
                    state['session'] = session
                    state['originals_before'] = _hash_files(originals)
                    fake.offline = False
                    view._select_source(1)
                    view._retake()
                    state['stage'] = 'retake'
                    step('final_capture_offline_review', can_finish=True, photos=3)
                elif stage == 'retake':
                    if phase != 'review':
                        return
                    session = state['session']
                    originals = sorted(glob.glob(str(session.directory / 'originals' / '*.jpg')))
                    after = _hash_files(originals)
                    assert len(originals) == 4
                    assert all(after.get(name) == digest for name, digest in state['originals_before'].items())
                    assert session.source_selection == [0, 3, 2]
                    state['selection'] = list(session.source_selection)
                    step('retake_registered', originals=4, old_originals_unchanged=True,
                         source_selection=session.source_selection)
                    app.devices = None
                    state['original_finish'] = app.operator_finish_session
                    state['save_entered'] = threading.Event()
                    state['save_release'] = threading.Event()

                    def injected_failure(session_arg, paths=None):
                        state['save_entered'].set()
                        assert state['save_release'].wait(10), 'save heartbeat timed out'
                        raise RuntimeError('injected render/save failure')

                    app.operator_finish_session = injected_failure
                    view._primary()
                    assert controller.phase == 'saving'
                    state['stage'] = 'saving_heartbeat'
                elif stage == 'saving_heartbeat':
                    if not state['save_entered'].is_set():
                        return
                    assert phase == 'saving' and view.primary_button.disabled
                    screen.show_page('camera')
                    assert screen._page == 'capture' and app._on_request_close() is True
                    state['save_release'].set()
                    state['stage'] = 'save_failure'
                    step('saving_ui_responsive', navigation_and_quit_guarded=True)
                elif stage == 'save_failure':
                    if phase == 'saving':
                        return
                    assert phase == 'save_error', snapshot
                    assert controller.session is state['session'] and controller.session.status == 'active'
                    app.operator_finish_session = state['original_finish']
                    view._primary()
                    state['stage'] = 'offline_retry'
                elif stage == 'offline_retry':
                    if phase == 'saving':
                        return
                    assert phase == 'idle', snapshot
                    session = state['session']
                    assert session.status == 'completed' and app._active_session is None
                    paths = [session.resolve(entry['path']) for entry in session.data['outputs']]
                    assert paths and all(path.is_file() for path in paths)
                    image = cv2.imread(str(paths[0]))
                    assert image is not None and image.shape == (1800, 600, 3)
                    assert json.loads((session.directory / 'session.json').read_text())['status'] == 'completed'
                    step('save_failure_retry_offline', same_session=True, status='completed',
                         outputs=len(paths), output_shape=list(image.shape), camera_disconnected=True)
                    state['auto_session_id'] = session.id
                    app.devices = fake
                    fake.closed = False
                    view.mode_spinner.text = 'One photo at a time'
                    view._primary()
                    state['stage'] = 'manual'
                    step('manual_session_started', mode=controller.mode)
                elif stage == 'manual':
                    if phase == 'manual_wait':
                        view._primary()
                    elif phase == 'review' and all(snapshot['taken']):
                        state['manual_session'] = controller.session
                        view._primary()
                        state['stage'] = 'manual_save'
                elif stage == 'manual_save':
                    if phase == 'saving':
                        return
                    assert phase == 'idle', snapshot
                    manual = state['manual_session']
                    assert manual.status == 'completed' and len(manual.data['captures']) == 3
                    step('manual_mode_completed', session_id=manual.id, captures=3,
                         outputs=len(manual.data['outputs']))
                    state['manual_session_id'] = manual.id
                    view._primary()
                    view._cancel()
                    assert view._overlay is not None
                    view._confirm_cancel()
                    state['stage'] = 'cancel'
                elif stage == 'cancel':
                    if phase != 'idle':
                        assert phase in ('cancelling', 'countdown', 'capturing'), snapshot
                        return
                    step('third_session_cancelled', phase=phase)
                    results.update(layout_filename=filename, saved_session_id=state['auto_session_id'],
                                   selection=state['selection'], manual_session_id=state['manual_session_id'], ok=True)
                    _finish()
            except Exception as exc:
                results['error'] = f'{type(exc).__name__}: {exc}'
                results['traceback'] = traceback.format_exc()
                print('OPERATOR_CHECK_ERROR ' + results['traceback'], flush=True)
                if state.get('save_release'):
                    state['save_release'].set()
                _finish()

        event = None

        def _finish():
            nonlocal event
            if event is not None:
                Clock.unschedule(event)
            report_path = os.path.join(output_dir, 'operator-check.json')
            with open(report_path, 'w', encoding='utf-8') as handle:
                json.dump(results, handle, indent=2, default=str)
            results['report_path'] = report_path
            app.exit_code = 0 if results.get('ok') else 1
            print('OPERATOR_CHECK_JSON ' + json.dumps(results, default=str), flush=True)
            Clock.schedule_once(lambda _dt: app.stop(), 0.3)

        event = Clock.schedule_interval(tick, 0.1)
        return 0 if results.get('ok') else 1
    except Exception as exc:
        results['error'] = f'{type(exc).__name__}: {exc}'
        results['traceback'] = traceback.format_exc()
        print('OPERATOR_CHECK_ERROR ' + results['traceback'], flush=True)
        report_path = os.path.join(output_dir, 'operator-check.json')
        with open(report_path, 'w', encoding='utf-8') as handle:
            json.dump(results, handle, indent=2, default=str)
        app.exit_code = 1
        print('OPERATOR_CHECK_JSON ' + json.dumps(results, default=str), flush=True)
        try:
            app.stop()
        except Exception:
            pass
        return 1
