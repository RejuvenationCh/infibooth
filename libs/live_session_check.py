"""Packaged live-camera layered-layout session acceptance.

Drives a real guest session through the app's actual capture/collage/save methods
(not fake devices) using the connected Sony and a freshly authored layered v3 layout:
3 photo layers, 3 captures, full-frame originals preserved, final output rendered.
"""

from __future__ import annotations

import glob
import json
import os
import time
import traceback

import cv2
import numpy as np

from libs import app_paths

CAPTURES = 3


def _layout_document(app):
    from libs.layout_editor_model import LayoutEditorModel
    from libs.layout_document import load_document

    model = LayoutEditorModel(templates_dir=app_paths.templates_dir())
    model.new_layout(600, 1800, name='Live Session Layered Check')
    slots = [(20, 20), (310, 20), (20, 620)]
    for index, (x, y) in enumerate(slots):
        model.add_photo_layer(x=x, y=y, width=270, height=560, source=index)
    text_id = model.add_text_layer(text='Live session', x=20, y=1500, width=560,
                                   height=120, font_size=80)
    model.update_layer(text_id, color='#f0b84b', align='center')
    filename = model.save()
    document = load_document(
        json.loads((app_paths.templates_dir() / filename).read_text(encoding='utf-8')),
        source_filename=str(app_paths.templates_dir() / filename))
    return filename, document


def _wait_idle(app, timeout=90):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if app.has_process_failed('shot'):
            raise RuntimeError('shot failed: ' + str(app.get_process_error('shot')))
        if app.has_process_failed('collage'):
            raise RuntimeError('collage failed: ' + str(app.get_process_error('collage')))
        if not app.has_background_processes():
            return True
        time.sleep(0.15)
    raise RuntimeError('capture/collage timed out')


def run_live_session_check(app, output_dir):
    results = {
        'product': 'InfiBooth',
        'kind': 'packaged-live-session-check',
        'output_dir': os.path.abspath(output_dir),
        'data_root': str(app_paths.data_root()),
        'frozen': app_paths.is_frozen(),
        'steps': [],
        'ok': False,
    }

    def step(name, **data):
        entry = {'step': name, **data}
        results['steps'].append(entry)
        print('LIVE_SESSION_STEP ' + json.dumps(entry, default=str), flush=True)

    try:
        os.makedirs(output_dir, exist_ok=True)
        status = app.get_camera_status()
        results['camera_status'] = status
        assert status.get('available'), status.get('message')
        step('camera_ready', backend=status.get('backend'), model=status.get('model'),
             port=status.get('port'))

        filename, document = _layout_document(app)
        results['layout_filename'] = filename
        active_id = app.event_store.get_active_event_id()
        event = app.event_store.get_event(active_id)
        templates = list((event.get('settings') or {}).get('templates') or [])
        if filename not in templates:
            templates.append(filename)
            event.setdefault('settings', {})['templates'] = templates
            app.event_store.save_event(event)
        app.reload_layouts()
        index = next((i for i, template in enumerate(app.print_formats)
                      if os.path.basename(str(template.get_filename())) == filename), None)
        assert index is not None
        step('layered_layout_assigned', filename=filename, event_id=active_id,
             page=dict(document.page.__dict__) if hasattr(document, 'page') else None,
             captures=CAPTURES)

        session = app.start_session(index)
        assert session is not None
        snapshot = session.event_snapshot
        assert filename in ((snapshot.get('settings') or {}).get('templates') or [])
        results['session_id'] = session.id
        step('session_started', session_id=session.id, event_id=session.event_id,
             frozen_snapshot_has_layout=True)

        capture_paths = []
        for shot in range(CAPTURES):
            app.trigger_shot(shot, index)
            _wait_idle(app)
            path = app.get_shot(shot)
            assert os.path.isfile(path) and os.path.getsize(path) > 0
            image = cv2.imread(path)
            assert image is not None
            capture_paths.append(path)
            step(f'capture_{shot}', path=path, shape=list(image.shape),
                 bytes=os.path.getsize(path))

        originals = sorted(glob.glob(os.path.join(session.directory, 'originals', '*.jpg')))
        originals += sorted(glob.glob(os.path.join(session.directory, 'originals', '*.JPG')))
        assert len(originals) == CAPTURES, originals
        original_shapes = []
        for original in originals:
            image = cv2.imread(original)
            assert image is not None
            original_shapes.append(list(image.shape))
        step('originals_preserved', count=len(originals), shapes=original_shapes,
             full_frame=all(shape[0] >= 1500 and shape[1] >= 2500 for shape in original_shapes))

        app.trigger_collage(index)
        _wait_idle(app)
        collage_path = app.get_collage()
        assert os.path.isfile(collage_path)
        collage = cv2.imread(collage_path)
        assert collage is not None
        assert collage.shape == (document.page.height, document.page.width, 3)
        # Compare against the same layered renderer using the exact captured frames.
        from libs.layer_renderer import render_document
        expected = render_document(document, capture_paths)
        mean_diff = float(np.mean(np.abs(collage.astype(np.int16) - expected.astype(np.int16))))
        assert mean_diff < 8.0
        output_png = os.path.join(output_dir, 'live-collage-render.png')
        cv2.imwrite(output_png, expected)
        step('layered_collage_rendered', shape=list(collage.shape),
             mean_abs_diff_vs_proof=round(mean_diff, 3), proof_png=output_png)

        app.save_collage()
        saved = app.get_saved_collage()
        assert saved and os.path.isfile(saved)
        saved_image = cv2.imread(saved)
        assert saved_image is not None and saved_image.shape == collage.shape
        assert len(glob.glob(os.path.join(session.directory, 'originals', '*.jpg'))) == CAPTURES
        assert os.path.isfile(os.path.join(session.directory, 'session.json'))
        step('session_saved', saved=saved, shape=list(saved_image.shape),
             session_status=session.status, originals_still_present=True)

        # Software release/reopen of the selected camera (physical unplug not performed).
        old = app.devices
        old.close()
        app.devices = None
        app.devices = app._build_devices()
        reopened = app.get_camera_status()
        assert reopened.get('available'), reopened.get('message')
        step('camera_released_and_reopened', available=True,
             model=reopened.get('model'), backend=reopened.get('backend'),
             physical_unplug=False)
        results['ok'] = True
    except Exception as exc:
        results['error'] = f'{type(exc).__name__}: {exc}'
        results['traceback'] = traceback.format_exc()
        print('LIVE_SESSION_ERROR ' + results['traceback'], flush=True)
    finally:
        report_path = os.path.join(output_dir, 'live-session-check.json')
        with open(report_path, 'w', encoding='utf-8') as handle:
            json.dump(results, handle, indent=2, default=str)
        results['report_path'] = report_path
        print('LIVE_SESSION_JSON ' + json.dumps(results, default=str), flush=True)
    return 0 if results.get('ok') else 1
