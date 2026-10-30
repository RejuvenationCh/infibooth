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
        return not self.closed

    def has_physical_flash(self):
        return False

    def has_printer(self):
        return False

    def get_printer_status(self):
        return {'ok': False, 'state': 'unavailable', 'reasons': ['unavailable']}

    def get_diagnostic_status(self):
        return {
            'camera_ok': not self.closed,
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
        state = {'started': False, 'retake_started': False, 'finish_attempted': False,
                 'originals_before': None, 'first_originals': None}
        deadline = time.time() + 90

        def fail(message):
            results['error'] = message
            results['traceback'] = traceback.format_exc()
            print('OPERATOR_CHECK_ERROR ' + message, flush=True)
            _finish()

        def tick(_dt):
            try:
                if time.time() > deadline:
                    fail('operator check timed out')
                    return
                snapshot = controller.snapshot()
                phase = snapshot.get('phase')
                if phase == 'save_error':
                    fail('save error was not retried successfully: ' + str(snapshot.get('save_error')))
                    return
                if not state['started']:
                    # Drive the real widget handler, not the controller directly.
                    view.mode_spinner.text = 'Automatic sequence'
                    view._primary()
                    state['started'] = True
                    started = controller.snapshot()
                    step('session_started', event_id=started.get('event_id'),
                         required_captures=started.get('required_captures'),
                         mode=started.get('mode'))
                    return
                taken = list(snapshot.get('taken') or [])
                if (not state['retake_started'] and phase == 'review'
                        and taken and all(taken)):
                    session = controller.session
                    originals = sorted(glob.glob(os.path.join(session.directory, 'originals', '*.jpg')))
                    state['originals_before'] = _hash_files(originals)
                    state['first_originals'] = list(originals)
                    view._select_source(1)
                    view._retake()
                    state['retake_started'] = True
                    step('retake_started', source=1, previous_originals=len(originals))
                    return
                if (state['retake_started'] and not state['finish_attempted'] and phase == 'review'
                        and taken and all(taken)):
                    session = controller.session
                    originals = sorted(glob.glob(os.path.join(session.directory, 'originals', '*.jpg')))
                    after = _hash_files(originals)
                    old_unchanged = all(after.get(name) == digest
                                        for name, digest in (state['originals_before'] or {}).items())
                    selection = list(session.source_selection)
                    step('retake_registered', originals=len(originals),
                         old_originals_unchanged=old_unchanged,
                         source_selection=selection)
                    assert len(originals) == 4
                    assert old_unchanged
                    assert selection[1] == 3
                    # Completed photos must save with the camera disconnected.
                    app.devices = None
                    assert app.get_camera_status().get('available') is False
                    original_finish = app.operator_finish_session

                    def injected_failure(session_arg, paths=None):
                        raise RuntimeError('injected render/save failure')

                    app.operator_finish_session = injected_failure
                    view._primary()
                    snapshot = controller.snapshot()
                    assert snapshot.get('phase') == 'save_error', snapshot
                    assert controller.session is session and session.status == 'active'
                    app.operator_finish_session = original_finish
                    view._primary()
                    snapshot = controller.snapshot()
                    assert snapshot.get('phase') == 'idle', snapshot
                    assert session.status == 'completed'
                    assert session.data.get('outputs')
                    output_paths = [session.resolve(entry['path'])
                                    for entry in session.data.get('outputs') or []]
                    assert output_paths and all(os.path.isfile(path) for path in output_paths)
                    image = cv2.imread(output_paths[0])
                    assert image is not None and image.shape == (1800, 600, 3)
                    session_json = json.loads((session.directory / 'session.json').read_text())
                    assert session_json['status'] == 'completed'
                    step('save_failure_retry_offline', same_session=True, status='completed',
                         outputs=len(output_paths), output_shape=list(image.shape),
                         camera_disconnected=True)
                    state['finish_attempted'] = True
                    state['auto_session_id'] = session.id
                    state['selection'] = selection
                    # Manual mode: each operator command takes exactly one photo.
                    app.devices = fake
                    fake.closed = False
                    view.mode_spinner.text = 'One photo at a time'
                    view._primary()
                    state['manual_started'] = True
                    step('manual_session_started', phase=controller.snapshot().get('phase'),
                         mode=controller.snapshot().get('mode'))
                    return
                if state.get('manual_started'):
                    taken = list(snapshot.get('taken') or [])
                    if phase == 'manual_wait' and sum(1 for flag in taken if flag) < 3:
                        view._primary()
                        return
                    if phase == 'review' and taken and all(taken):
                        manual_session = controller.session
                        view._primary()
                        manual_snapshot = controller.snapshot()
                        assert manual_snapshot.get('phase') == 'idle', manual_snapshot
                        assert manual_session.status == 'completed'
                        manual_outputs = [manual_session.resolve(entry['path'])
                                          for entry in manual_session.data.get('outputs') or []]
                        assert manual_outputs and all(os.path.isfile(path) for path in manual_outputs)
                        step('manual_mode_completed', session_id=manual_session.id,
                             captures=len(manual_session.data.get('captures') or []),
                             outputs=len(manual_outputs))
                        # A fresh session starts cleanly after completion and can be
                        # cancelled through the real widget modal.
                        state['manual_started'] = False
                        view.mode_spinner.text = 'One photo at a time'
                        view._primary()
                        view._cancel()
                        if view._overlay is not None:
                            view._confirm_cancel()
                        state['third_cancel_started'] = True
                        state['manual_session_id'] = manual_session.id
                        return
                    return
                if state.get('third_cancel_started'):
                    if phase == 'idle':
                        step('third_session_cancelled', phase=phase)
                        results['layout_filename'] = filename
                        results['saved_session_id'] = state.get('auto_session_id')
                        results['selection'] = state.get('selection')
                        results['manual_session_id'] = state.get('manual_session_id')
                        results['ok'] = True
                        _finish()
                    elif phase in ('cancelling', 'countdown', 'capturing'):
                        return
                    else:
                        fail('third session did not cancel cleanly: ' + str(phase))
                    return
            except Exception as exc:
                results['error'] = f'{type(exc).__name__}: {exc}'
                results['traceback'] = traceback.format_exc()
                print('OPERATOR_CHECK_ERROR ' + results['traceback'], flush=True)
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
