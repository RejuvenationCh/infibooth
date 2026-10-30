"""Native operator Capture workspace screenshots at the required desktop sizes.

Uses a synthetic camera so the preview/proof/state are visible; the screenshot report
labels the camera as synthetic. No physical hardware or user library is used.
"""
from __future__ import annotations

import glob
import json
import os

from kivy.clock import Clock
from kivy.core.window import Window

from libs.operator_check_mode import FakeOperatorCamera, _prepare_layout


def run_operator_screenshots(app, output_dir):
    results = {'kind': 'operator-workspace-screenshots', 'output_dir': os.path.abspath(output_dir),
               'sizes': [], 'files': [], 'camera': 'synthetic fake-camera acceptance',
               'ok': False}
    os.makedirs(output_dir, exist_ok=True)
    app.devices = FakeOperatorCamera()
    app._camera_init_error = None
    app._camera_settings_error = None
    app._camera_settings = None
    filename, index = _prepare_layout(app)
    results['layout_filename'] = filename
    app.transition_to('operator_workspace')
    screen = app.sm.get_screen('operator_workspace')
    screen._capture_view._refresh_options()
    sizes = [(1280, 800), (1024, 700)]
    state = {'index': 0}

    def normalize():
        files = []
        for width, height in sizes:
            base = f'operator-capture-{width}x{height}'
            matches = sorted(glob.glob(os.path.join(output_dir, base + '*.png')))
            if not matches:
                continue
            target = os.path.join(output_dir, base + '.png')
            if matches[0] != target:
                try:
                    os.replace(matches[0], target)
                except OSError:
                    target = matches[0]
            files.append(target)
        results['files'] = files

    def finish():
        normalize()
        path = os.path.join(output_dir, 'operator-screenshots.json')
        with open(path, 'w', encoding='utf-8') as handle:
            json.dump(results, handle, indent=2, default=str)
        results['report_path'] = path
        print('OPERATOR_SCREENSHOTS_JSON ' + json.dumps(results, default=str), flush=True)
        app.exit_code = 0 if results.get('ok') else 1
        Clock.schedule_once(lambda _dt: app.stop(), 0.3)

    def next_size(_dt=None):
        if state['index'] >= len(sizes):
            results['ok'] = True
            finish()
            return
        width, height = sizes[state['index']]
        Window.size = (width, height)
        Clock.schedule_once(lambda dt: take(width, height), 1.0)

    def take(width, height):
        try:
            Window.screenshot(name=os.path.join(output_dir, f'operator-capture-{width}x{height}.png'))
            results['sizes'].append([width, height])
        except Exception as exc:
            results['error'] = f'screenshot failed: {exc}'
            finish()
            return
        state['index'] += 1
        Clock.schedule_once(next_size, 0.8)

    Clock.schedule_once(next_size, 0.6)
    return 0
