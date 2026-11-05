"""Packaged camera check: prove the bundled Sony backend opens/releases without user data."""

from __future__ import annotations

import json
import os
import tempfile
import time
import traceback

import cv2

from libs import app_paths


def run_camera_check(app, output_dir):
    results = {
        'product': 'InfiBooth',
        'kind': 'packaged-camera-check',
        'output_dir': os.path.abspath(output_dir),
        'data_root': str(app_paths.data_root()),
        'frozen': app_paths.is_frozen(),
        'steps': [],
        'ok': False,
    }

    def step(name, **data):
        entry = {'step': name, **data}
        results['steps'].append(entry)
        print('CAMERA_STEP ' + json.dumps(entry, default=str), flush=True)

    try:
        os.makedirs(output_dir, exist_ok=True)
        status = app.get_camera_status()
        results['camera_status'] = status
        if not status.get('available'):
            results['error'] = status.get('message') or 'Camera unavailable'
            step('camera_unavailable', **{k: status.get(k) for k in
                                          ('available', 'message', 'backend', 'model', 'port')})
            return 1

        devices = app.devices
        preview = None
        deadline = time.time() + 8.0
        while preview is None and time.time() < deadline:
            preview = devices.get_preview()
            if preview is None:
                time.sleep(0.15)
        if preview is None:
            raise RuntimeError('Camera opened but returned no preview frame within 8s')
        preview_path = os.path.join(output_dir, 'camera-preview.png')
        cv2.imwrite(preview_path, preview)
        step('preview', shape=list(preview.shape), preview=preview_path,
             backend=status.get('backend'), model=status.get('model'), port=status.get('port'))

        still_dir = tempfile.mkdtemp(prefix='infibooth-camera-check-')
        still_path = os.path.join(still_dir, 'still.jpg')
        devices.capture(still_path)
        if not os.path.isfile(still_path):
            raise RuntimeError('Camera capture did not write a still')
        image = cv2.imread(still_path)
        if image is None:
            raise RuntimeError('Captured still is not a readable image')
        still_copy = os.path.join(output_dir, 'camera-still.jpg')
        try:
            os.replace(still_path, still_copy)
        except OSError:
            still_copy = still_path
        step('capture', shape=list(image.shape), bytes=os.path.getsize(still_copy),
             output=still_copy, selected_camera=status.get('model'))

        diagnostics = devices.get_diagnostic_status()
        results['diagnostics'] = diagnostics
        step('diagnostics', camera_ok=diagnostics.get('camera_ok'),
             camera_name=diagnostics.get('camera_name'),
             backend=diagnostics.get('backend'), model=diagnostics.get('model'),
             port=diagnostics.get('port'))
        results['ok'] = True
    except Exception as exc:
        results['error'] = f'{type(exc).__name__}: {exc}'
        results['traceback'] = traceback.format_exc()
        print('CAMERA_CHECK_ERROR ' + results['traceback'], flush=True)
    finally:
        try:
            devices = getattr(app, 'devices', None)
            if devices is not None:
                devices.close()
                app.devices = None
                results['released'] = True
        except Exception as exc:
            results['release_error'] = str(exc)
        report_path = os.path.join(output_dir, 'camera-check.json')
        with open(report_path, 'w', encoding='utf-8') as handle:
            json.dump(results, handle, indent=2, default=str)
        results['report_path'] = report_path
        print('CAMERA_CHECK_JSON ' + json.dumps(results, default=str), flush=True)
    return 0 if results.get('ok') else 1
