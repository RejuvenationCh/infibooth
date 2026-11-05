"""Native operator Capture workspace screenshots at the required desktop sizes.

Uses a synthetic camera so the preview/proof/state are visible; the screenshot report
labels the camera as synthetic. No physical hardware or user library is used.
"""
from __future__ import annotations

import glob
import json
import os
import shutil
from pathlib import Path

from kivy.clock import Clock
from kivy.core.window import Window

from libs.operator_check_mode import FakeOperatorCamera, _prepare_layout
from libs import app_paths


def _prefer_production_frame(app):
    """Use the real Halloween frame when available; it contains no personal photos."""
    source = (Path.home() / 'Library' / 'Application Support' / 'PhotoBooth' /
              'templates' / 'Halloween_Twisted_Grin.json')
    if not source.is_file():
        return None
    try:
        target = Path(app_paths.templates_dir()) / source.name
        if not target.is_file():
            shutil.copy2(source, target)
        active_id = app.event_store.get_active_event_id()
        event = app.event_store.get_event(active_id)
        settings = dict(event.get('settings') or {})
        settings['templates'] = [source.name]
        settings.setdefault('countdown_first', 5)
        settings.setdefault('countdown_next', 5)
        event['settings'] = settings
        event['name'] = 'Halloween 2026 - Twisted Grin'
        app.event_store.save_event(event)
        app.refresh_active_event()
        app.reload_layouts()
        for index, template in enumerate(app.print_formats):
            if os.path.basename(str(template.get_filename())) == source.name:
                return source.name, index
    except Exception:
        return None
    return None


def run_operator_screenshots(app, output_dir):
    results = {'kind': 'operator-workspace-screenshots', 'output_dir': os.path.abspath(output_dir),
               'sizes': [], 'files': [], 'camera': 'synthetic fake-camera acceptance',
               'ok': False}
    os.makedirs(output_dir, exist_ok=True)
    if os.environ.get('INFIBOOTH_SHOW_WINDOW') != '1':
        try:
            Window.hide()
        except Exception:
            pass
    app.devices = FakeOperatorCamera()
    app._camera_init_error = None
    app._camera_settings_error = None
    app._camera_settings = None
    frame_info = _prefer_production_frame(app)
    filename, index = frame_info if frame_info else _prepare_layout(app)
    results['layout_filename'] = filename
    app.transition_to('operator_workspace')
    screen = app.sm.get_screen('operator_workspace')
    # Screenshot mode must start from a clean Capture state, never a session
    # left behind by an earlier check run in the same data root.
    from libs.operator_capture import OperatorCaptureController
    app._active_session = None
    screen.controller = OperatorCaptureController(app, Clock)
    screen._capture_view._refresh_options()
    screen._capture_view._refresh()
    sizes = [(1280, 800), (1024, 700)]
    pages = [part.strip() for part in
             os.environ.get('INFIBOOTH_SCREENSHOT_PAGES', '').split(',') if part.strip()]
    results['pages'] = []
    state = {'index': 0, 'page': 0, 'size': 0}

    def page_file_path(page, width, height):
        return os.path.join(output_dir, f'operator-{page}-{width}x{height}.png')

    def capture_page():
        page = pages[state['page']]
        width, height = sizes[state['size']]
        name = page_file_path(page, width, height)
        try:
            screen.show_page(page)
            Window.size = (width, height)
        except Exception as exc:
            results['error'] = f'page {page} failed: {exc}'
            finish()
            return
        Clock.schedule_once(lambda dt: take_page(page, width, height, name), 1.2)

    def take_page(page, width, height, name):
        try:
            Window.screenshot(name=name)
            matches = sorted(glob.glob(os.path.splitext(name)[0] + '*.png'))
            actual = matches[0] if matches else name
            if actual != name:
                try:
                    os.replace(actual, name)
                except OSError:
                    name = actual
            results['pages'].append(name)
        except Exception as exc:
            results['error'] = f'page screenshot failed: {exc}'
            finish()
            return
        state['size'] += 1
        if state['size'] >= len(sizes):
            state['size'] = 0
            state['page'] += 1
        if state['page'] >= len(pages):
            finish()
        else:
            Clock.schedule_once(lambda dt: capture_page(), 0.5)

    def start_pages(_dt=None):
        if not pages:
            finish()
            return
        capture_page()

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
        results['files'].extend(results.get('pages') or [])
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
            Clock.schedule_once(start_pages, 0.4)
            return
        width, height = sizes[state['index']]
        try:
            Window.fullscreen = False
        except Exception:
            pass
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
