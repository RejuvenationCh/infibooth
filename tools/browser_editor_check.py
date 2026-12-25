"""Real-browser check for the PhotoBooth/InfiBooth template editor.

Runs the production editor JavaScript in headless Google Chrome or Playwright's
Chromium shell against a disposable real ``WebServer`` on
127.0.0.1 with temporary templates/save directories and an admin session.

This exists to prove audit findings 3 and 4 (source coherence after normal slot
edits, duplicate of the current in-memory document) plus the preview parity
path. It never touches the repository templates, real DCIM photos, camera,
network beyond loopback, or any real email/WhatsApp service.

Usage:
    .venv/bin/python tools/browser_editor_check.py

Exit code 0 = every check passed; 1 = at least one check failed (details on
stdout). If Chrome/Playwright is unavailable the script reports the blocker and
exits 2 instead of pretending the flows were verified.
"""

import base64
import json
import os
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import cv2
import numpy as np

ADMIN_PASSWORD = 'browser-editor-check'


def _slot(x, y, width, height, source, crop=None):
    return {
        'x': x,
        'y': y,
        'width': width,
        'height': height,
        'source': source,
        'crop': crop or {'x': 0.5, 'y': 0.5, 'zoom': 1.0},
    }


def _layout(name, slots, page=(300, 600), background=None):
    return {
        'schema_version': 2,
        'name': name,
        'description': 'browser editor check fixture',
        'page': {'width': page[0], 'height': page[1]},
        'photos': slots,
        'background': background,
        'foreground': None,
        'print_params': {'PageSize': 'w288h432', 'print-scaling': 'fit'},
    }


def _write_solid_png(path, color_bgr=(0, 190, 0), size=60):
    image = np.zeros((size, size, 3), dtype=np.uint8)
    image[:, :] = color_bgr
    assert cv2.imwrite(str(path), image)
    return path


def seed_templates(templates_directory):
    """Write disposable v2 layouts + relative artwork into the temp templates dir."""
    templates_directory.mkdir(parents=True, exist_ok=True)
    _write_solid_png(templates_directory / 'audit-art.png')
    seeds = {
        'coherence.json': _layout(
            'Coherence layout',
            [
                _slot(10, 10, 280, 180, 0),
                _slot(10, 210, 280, 180, 1),
                _slot(10, 410, 280, 180, 2),
            ],
        ),
        'six_slots.json': _layout(
            'Six slot layout',
            [
                _slot(10, 10, 130, 180, 0),
                _slot(160, 10, 130, 180, 1),
                _slot(10, 210, 130, 180, 2),
                _slot(160, 210, 130, 180, 0),
                _slot(10, 410, 130, 180, 1),
                _slot(160, 410, 130, 180, 2),
            ],
        ),
        'repeated_sources.json': _layout(
            'Repeated sources layout',
            [
                _slot(10, 10, 280, 140, 0),
                _slot(10, 160, 280, 140, 1),
                _slot(10, 310, 280, 140, 0),
                _slot(10, 460, 280, 140, 1),
            ],
        ),
        'artwork.json': _layout(
            'Artwork layout',
            [],
            background='audit-art.png',
        ),
    }
    for filename, layout in seeds.items():
        (templates_directory / filename).write_text(
            json.dumps(layout, indent=2) + '\n',
            encoding='utf-8',
        )
    return seeds


class EditorBrowserCheck:
    def __init__(self):
        self.results = []
        self.temp_directory = tempfile.TemporaryDirectory(prefix='photobooth-editor-browser-')
        self.root = Path(self.temp_directory.name)
        self.templates_directory = self.root / 'templates'
        self.save_directory = self.root / 'DCIM'
        self.data_root = self.root / 'userdata'
        self.data_root.mkdir(parents=True, exist_ok=True)
        self.seeds = seed_templates(self.templates_directory)
        self.server = None
        self.server_thread = None
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None

    # -- lifecycle -----------------------------------------------------

    def start(self):
        from libs.web_server import GuestSafeRequestHandler, WebServer
        from werkzeug.serving import make_server

        booth = WebServer(
            save_directory=str(self.save_directory),
            host='127.0.0.1',
            port=0,
            admin_password=ADMIN_PASSWORD,
        )
        booth.templates_directory = str(self.templates_directory)
        # Bind once and keep the socket open. A separate port probe can race
        # another process, and the production watchdog is unnecessary here.
        self.server = make_server(booth.host, booth.port, booth.app, threaded=True,
                                  request_handler=GuestSafeRequestHandler)
        self.base_url = f'http://127.0.0.1:{self.server.server_port}'
        self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.server_thread.start()

        from playwright.sync_api import sync_playwright

        self.playwright = sync_playwright().start()
        channel = None if os.environ.get('PHOTOBOOTH_USE_BUNDLED_CHROMIUM') == '1' else 'chrome'
        self.browser = self.playwright.chromium.launch(channel=channel, headless=True)
        self.context = self.browser.new_context()
        self.page = self.context.new_page()
        self.page.on('dialog', lambda dialog: dialog.accept())
        self.page.set_default_timeout(15000)

    def stop(self):
        for closer in (
            lambda: self.browser.close() if self.browser else None,
            lambda: self.playwright.stop() if self.playwright else None,
            lambda: self.server.shutdown() if self.server_thread and self.server_thread.is_alive() else None,
            lambda: self.server.server_close() if self.server else None,
        ):
            try:
                closer()
            except Exception:
                pass
        self.temp_directory.cleanup()

    # -- helpers -------------------------------------------------------

    def record(self, name, ok, detail=''):
        self.results.append({'name': name, 'ok': bool(ok), 'detail': detail})
        status = 'PASS' if ok else 'FAIL'
        print(f'[{status}] {name}' + (f' - {detail}' if detail else ''))

    def login_and_open_editor(self):
        page = self.page
        page.goto(f'{self.base_url}/admin/login', wait_until='domcontentloaded')
        page.fill('#password', ADMIN_PASSWORD)
        page.click('button[type="submit"]')
        page.wait_for_load_state('domcontentloaded')
        page.goto(f'{self.base_url}/admin/editor', wait_until='domcontentloaded')
        page.wait_for_function("typeof templates !== 'undefined' && templates.length > 0")
        page.wait_for_function("typeof selectTemplate === 'function'")

    def select_template_by_name(self, name):
        index = self.page.evaluate(
            """(name) => {
                const index = templates.findIndex((template) => template.name === name);
                if (index < 0) throw new Error('template not found: ' + name);
                selectTemplate(index);
                return index;
            }""",
            name,
        )
        self.page.wait_for_timeout(120)
        return index

    def current_template(self):
        return self.page.evaluate('JSON.parse(JSON.stringify(templates[currentTemplateIndex]))')

    def click_slot(self, slot_index):
        coordinates = self.page.evaluate(
            """(slotIndex) => {
                const template = templates[currentTemplateIndex];
                const photo = template.photos[slotIndex];
                const rect = canvas.getBoundingClientRect();
                return {
                    x: rect.left + (photo.x + (photo.width / 2)) * scale,
                    y: rect.top + (photo.y + (photo.height / 2)) * scale
                };
            }""",
            slot_index,
        )
        self.page.mouse.click(coordinates['x'], coordinates['y'])
        self.page.wait_for_timeout(80)

    def click_save(self):
        with self.page.expect_response(
            lambda response: response.url.endswith('/api/templates')
            and response.request.method == 'POST'
        ) as response_info:
            self.page.locator('button:has-text("Save to server")').click()
        response = response_info.value
        return response, response.json()

    def saved_template(self, filename):
        return json.loads((self.templates_directory / filename).read_text(encoding='utf-8'))

    # -- checks --------------------------------------------------------

    def check_anonymous_template_apis_rejected(self):
        name = 'anonymous browser cannot list/create/delete templates'
        context = self.browser.new_context()
        try:
            page = context.new_page()
            page.goto(f'{self.base_url}/admin/editor', wait_until='domcontentloaded')
            redirected = '/admin/login' in page.url
            statuses = page.evaluate(
                """async () => {
                    const headers = { 'Content-Type': 'application/json' };
                    const listStatus = (await fetch('/api/templates')).status;
                    const createStatus = (await fetch('/api/templates', {
                        method: 'POST', headers,
                        body: JSON.stringify({ template: { schema_version: 2, name: 'anon', page: { width: 300, height: 400 }, photos: [] } })
                    })).status;
                    const deleteStatus = (await fetch('/api/templates/coherence.json', { method: 'DELETE' })).status;
                    return { listStatus, createStatus, deleteStatus };
                }"""
            )
            template_names = sorted(path.name for path in self.templates_directory.glob('*.json'))
            self.record(
                name,
                redirected
                and statuses['listStatus'] == 401
                and statuses['createStatus'] == 401
                and statuses['deleteStatus'] == 401
                and 'coherence.json' in template_names
                and 'anon.json' not in template_names,
                f'redirected={redirected} statuses={statuses}',
            )
        except Exception:
            self.record(name, False, traceback.format_exc(limit=2).replace('\n', ' | '))
        finally:
            context.close()

    def check_delete_sole_source(self):
        name = 'delete sole source 0 then save'
        try:
            self.select_template_by_name('Coherence layout')
            self.click_slot(0)  # slot 0 is the only reference to capture source 0
            self.page.locator('#frameProperties button.btn-danger').click()
            self.page.wait_for_timeout(80)
            response, payload = self.click_save()
            if response.status != 200:
                self.record(name, False, f'HTTP {response.status}: {payload}')
                return
            saved = self.saved_template(payload['filename'])
            sources = [slot.get('source') for slot in saved['photos']]
            self.record(
                name,
                response.status == 200 and sorted(set(sources)) == [0, 1],
                f'saved sources={sources}',
            )
        except Exception:
            self.record(name, False, traceback.format_exc(limit=2).replace('\n', ' | '))

    def check_add_slot_after_reuse(self):
        name = 'add slot on 6-slot/3-capture then save'
        try:
            self.select_template_by_name('Six slot layout')
            self.page.locator('button:has-text("Add Photo Frame")').click()
            self.page.wait_for_timeout(80)
            response, payload = self.click_save()
            if response.status != 200:
                self.record(name, False, f'HTTP {response.status}: {payload}')
                return
            saved = self.saved_template(payload['filename'])
            sources = [slot.get('source') for slot in saved['photos']]
            expected = [0, 1, 2, 0, 1, 2, 3]
            self.record(
                name,
                sorted(set(sources)) == [0, 1, 2, 3] and sources == expected,
                f'saved sources={sources}',
            )
        except Exception:
            self.record(name, False, traceback.format_exc(limit=2).replace('\n', ' | '))

    def check_repeated_source_mapping_preserved(self):
        name = 'repeated-source mapping preserved after add'
        try:
            self.select_template_by_name('Repeated sources layout')
            before = [slot.get('source') for slot in self.current_template()['photos']]
            self.page.locator('button:has-text("Add Photo Frame")').click()
            self.page.wait_for_timeout(80)
            response, payload = self.click_save()
            if response.status != 200:
                self.record(name, False, f'HTTP {response.status}: {payload}')
                return
            saved = self.saved_template(payload['filename'])
            after = [slot.get('source') for slot in saved['photos']]
            self.record(
                name,
                after[: len(before)] == before and sorted(set(after)) == [0, 1, 2],
                f'before={before} after={after}',
            )
        except Exception:
            self.record(name, False, traceback.format_exc(limit=2).replace('\n', ' | '))

    def check_duplicate_keeps_unsaved_edits(self):
        name = 'duplicate keeps unsaved title/geometry/crop edits'
        try:
            self.select_template_by_name('Coherence layout')
            original_path = self.templates_directory / 'coherence.json'
            original_bytes = original_path.read_bytes()

            self.page.fill('#templateName', 'Innsbruck unsaved name')
            self.click_slot(1)
            self.page.fill('#frameX', '12')
            self.page.dispatch_event('#frameX', 'change')
            self.page.fill('#frameCropX', '0.25')
            self.page.dispatch_event('#frameCropX', 'change')
            self.page.fill('#frameCropY', '0.75')
            self.page.dispatch_event('#frameCropY', 'change')
            self.page.wait_for_timeout(80)
            expected = self.current_template()

            with self.page.expect_response(
                lambda response: response.url.endswith('/api/templates')
                and response.request.method == 'POST'
            ) as response_info:
                self.page.locator('.template-item.active button[title="Duplicate template"]').click()
            response = response_info.value
            payload = response.json()
            if response.status != 200:
                self.record(name, False, f'HTTP {response.status}: {payload}')
                return

            duplicate = self.saved_template(payload['filename'])
            edited_slot = duplicate['photos'][1]
            self.record(
                name,
                duplicate['name'] == 'Innsbruck unsaved name (copy)'
                and edited_slot['x'] == 12
                and edited_slot['crop'] == {'x': 0.25, 'y': 0.75, 'zoom': 1.0}
                and original_path.read_bytes() == original_bytes
                and expected['photos'][1]['x'] == 12,
                f"duplicate name={duplicate['name']!r} slot1={edited_slot}",
            )
        except Exception:
            self.record(name, False, traceback.format_exc(limit=2).replace('\n', ' | '))

    def check_preview_matches_saved_render(self):
        name = 'browser preview matches saved TemplateCollage render (relative artwork)'
        try:
            self.select_template_by_name('Artwork layout')
            with self.page.expect_response(
                lambda response: response.url.endswith('/api/templates/preview')
                and response.request.method == 'POST'
            ) as response_info:
                self.page.locator('#renderPreview').click()
            response = response_info.value
            if response.status != 200:
                self.record(name, False, f'HTTP {response.status}')
                return

            self.page.wait_for_function(
                "() => { const img = document.getElementById('previewImage');"
                " return img && img.complete && img.naturalWidth > 0; }"
            )
            preview_data_url = self.page.evaluate(
                """() => {
                    const img = document.getElementById('previewImage');
                    const canvas = document.createElement('canvas');
                    canvas.width = img.naturalWidth;
                    canvas.height = img.naturalHeight;
                    canvas.getContext('2d').drawImage(img, 0, 0);
                    return canvas.toDataURL('image/png');
                }"""
            )
            encoded = preview_data_url.split(',', 1)[1]
            preview_png = base64.b64decode(encoded)
            preview = cv2.imdecode(np.frombuffer(preview_png, np.uint8), cv2.IMREAD_UNCHANGED)
            saved_response, saved_payload = self.click_save()
            if saved_response.status != 200:
                self.record(name, False, f'save HTTP {saved_response.status}: {saved_payload}')
                return

            from libs.template_collage import TemplateCollage

            final_render = TemplateCollage(
                str(self.templates_directory / saved_payload['filename'])
            ).assemble([])
            preview_bgr = None if preview is None else preview[:, :, :3]
            self.record(
                name,
                preview_bgr is not None
                and preview_bgr.shape == final_render.shape
                and np.array_equal(preview_bgr, final_render),
                f'preview shape={None if preview is None else preview.shape} final={final_render.shape}',
            )
        except Exception:
            self.record(name, False, traceback.format_exc(limit=2).replace('\n', ' | '))

    # -- runner --------------------------------------------------------

    def run(self):
        try:
            self.start()
            self.login_and_open_editor()
            self.check_anonymous_template_apis_rejected()
            self.check_delete_sole_source()
            self.check_add_slot_after_reuse()
            self.check_repeated_source_mapping_preserved()
            self.check_duplicate_keeps_unsaved_edits()
            self.check_preview_matches_saved_render()
        finally:
            self.stop()

        failed = [result for result in self.results if not result['ok']]
        print(f"\n{len(self.results) - len(failed)}/{len(self.results)} browser editor checks passed")
        return 0 if not failed else 1


def main():
    try:
        check = EditorBrowserCheck()
    except Exception:
        print('BROWSER CHECK UNAVAILABLE: could not prepare the disposable server/browser')
        traceback.print_exc(file=sys.__stderr__)
        return 2
    try:
        return check.run()
    except Exception:
        print('BROWSER CHECK UNAVAILABLE: Playwright could not drive the editor')
        traceback.print_exc(file=sys.__stderr__)
        return 2


if __name__ == '__main__':
    sys.exit(main())
