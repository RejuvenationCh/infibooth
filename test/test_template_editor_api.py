"""Template editor API: v2 save/reopen round-trip, validation, preview, duplicate.

Flask test client + tmp templates directory + synthetic 1x1 PNG data URIs only.
No browser is launched, no camera/network is touched, nothing is written outside
tmp_path. Preview pixels come from the real libs.template_collage.TemplateCollage.
"""

import base64
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(PROJECT_ROOT))

from libs.web_server import WebServer  # noqa: E402

EDITOR_PATH = PROJECT_ROOT / 'web' / 'editor' / 'template_editor.html'

# 1x1 opaque red PNG and 1x1 fully transparent PNG (synthetic artwork only).
RED_PIXEL_PNG = (
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='
)
TRANSPARENT_PIXEL_PNG = (
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='
)


def png_data_uri(encoded):
    return f'data:image/png;base64,{encoded}'


def v2_template(name='My Layout', page=(600, 1800)):
    width, height = page
    margin = max(10, min(width, height) // 20)
    slot_width = width - (2 * margin)
    slot_height = max(50, (height - (3 * margin)) // 2)
    return {
        'schema_version': 2,
        'name': name,
        'description': 'v2 layout',
        'page': {'width': width, 'height': height},
        'photos': [
            {
                'x': margin,
                'y': margin,
                'width': slot_width,
                'height': slot_height,
                'source': 0,
                'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0},
            },
            {
                'x': margin,
                'y': (2 * margin) + slot_height,
                'width': slot_width,
                'height': slot_height,
                'source': 1,
                'crop': {'x': 0.25, 'y': 0.75, 'zoom': 1.5},
            },
        ],
        'background': png_data_uri(RED_PIXEL_PNG),
        'foreground': png_data_uri(TRANSPARENT_PIXEL_PNG),
        'duplicate_horizontal': False,
        'duplicate_vertical': False,
        'print_params': {'PageSize': 'w288h432', 'print-scaling': 'fit'},
    }


def legacy_template(name='Legacy layout'):
    return {
        'name': name,
        'description': 'legacy layout',
        'page': {'width': 600, 'height': 1800},
        'photos': [
            {'x': 30, 'y': 30, 'width': 540, 'height': 540},
            {'x': 30, 'y': 600, 'width': 540, 'height': 540},
        ],
        'background': None,
        'foreground': None,
        'print_params': {'PageSize': 'w288h432', 'print-scaling': 'fit'},
    }


def make_server(tmp_path, admin_password='secret'):
    templates_directory = Path(tmp_path) / 'templates'
    templates_directory.mkdir(parents=True, exist_ok=True)
    server = WebServer(
        save_directory=str(Path(tmp_path) / 'DCIM'),
        admin_password=admin_password,
    )
    server.templates_directory = str(templates_directory)
    return server, templates_directory


def login(client):
    response = client.post('/admin/login', data={'password': 'secret'})
    assert response.status_code == 302


def decode_png(response):
    image = cv2.imdecode(np.frombuffer(response.get_data(), np.uint8), cv2.IMREAD_UNCHANGED)
    assert image is not None, 'response body is not a decodable PNG'
    return image


def test_preview_requires_admin_session(tmp_path):
    server, _ = make_server(tmp_path)

    response = server.app.test_client().post(
        '/api/templates/preview',
        json={'template': v2_template()},
    )

    assert response.status_code == 302
    assert '/admin/login' in response.headers['Location']


def test_preview_returns_png_at_exact_page_size(tmp_path):
    server, _ = make_server(tmp_path)
    client = server.app.test_client()
    login(client)

    response = client.post('/api/templates/preview', json={'template': v2_template()})

    assert response.status_code == 200
    assert response.mimetype == 'image/png'
    image = decode_png(response)
    assert image.shape[0] == 1800
    assert image.shape[1] == 600


def test_preview_supports_custom_landscape_dimensions(tmp_path):
    server, _ = make_server(tmp_path)
    client = server.app.test_client()
    login(client)

    response = client.post(
        '/api/templates/preview',
        json={'template': v2_template(page=(300, 400))},
    )

    assert response.status_code == 200
    image = decode_png(response)
    assert image.shape[0] == 400
    assert image.shape[1] == 300


def test_preview_renders_legacy_template(tmp_path):
    server, _ = make_server(tmp_path)
    client = server.app.test_client()
    login(client)

    response = client.post('/api/templates/preview', json={'template': legacy_template()})

    assert response.status_code == 200
    image = decode_png(response)
    assert image.shape[0] == 1800
    assert image.shape[1] == 600


def test_preview_rejects_invalid_json_and_missing_template(tmp_path):
    server, _ = make_server(tmp_path)
    client = server.app.test_client()
    login(client)

    assert client.post('/api/templates/preview', json={}).status_code == 400
    assert client.post('/api/templates/preview', data='not-json', content_type='application/json').status_code == 400


def test_preview_rejects_broken_layout(tmp_path):
    server, _ = make_server(tmp_path)
    client = server.app.test_client()
    login(client)
    broken = v2_template()
    broken['page']['width'] = 0

    response = client.post('/api/templates/preview', json={'template': broken})

    assert response.status_code == 400
    payload = response.get_json()
    assert payload['error']
    assert payload['errors']


def test_validate_layout_module_rejects_non_dense_sources(tmp_path):
    pytest.importorskip('libs.layout_schema')
    server, _ = make_server(tmp_path)
    client = server.app.test_client()
    login(client)
    layout = v2_template()
    layout['photos'][1]['source'] = 2  # gap: no slot uses source 1

    response = client.post('/api/templates/preview', json={'template': layout})

    assert response.status_code == 400
    assert response.get_json()['errors']


def test_save_and_reopen_v2_round_trip(tmp_path):
    server, templates_directory = make_server(tmp_path)
    client = server.app.test_client()
    login(client)
    template = v2_template()

    saved = client.post('/api/templates', json={'template': template})

    assert saved.status_code == 200
    filename = saved.get_json()['filename']
    stored = json.loads((templates_directory / filename).read_text(encoding='utf-8'))
    assert stored == template

    reopened = client.get('/api/templates').get_json()['templates']
    entry = next(item for item in reopened if item['filename'] == filename)
    assert entry['template'] == template
    assert entry['template']['schema_version'] == 2
    assert entry['template']['photos'][1]['source'] == 1
    assert entry['template']['photos'][1]['crop'] == {'x': 0.25, 'y': 0.75, 'zoom': 1.5}
    assert entry['template']['background'] == template['background']
    assert entry['template']['foreground'] == template['foreground']
    assert entry['template']['page'] == {'width': 600, 'height': 1800}


def test_save_legacy_template_is_not_rewritten(tmp_path):
    server, templates_directory = make_server(tmp_path)
    legacy_path = templates_directory / 'legacy.json'
    legacy = legacy_template()
    legacy_path.write_text(json.dumps(legacy, indent=2) + '\n', encoding='utf-8')
    original_text = legacy_path.read_text(encoding='utf-8')
    client = server.app.test_client()
    login(client)

    loaded = client.get('/api/templates').get_json()['templates']
    loaded_template = next(item['template'] for item in loaded if item['filename'] == 'legacy.json')
    response = client.post('/api/templates', json={'filename': 'legacy.json', 'template': loaded_template})

    assert response.status_code == 200
    assert response.get_json()['filename'] == 'legacy.json'
    stored = json.loads(legacy_path.read_text(encoding='utf-8'))
    assert stored == legacy
    assert 'schema_version' not in stored
    assert stored['photos'][0] == {'x': 30, 'y': 30, 'width': 540, 'height': 540}
    assert len(original_text) > 0


def test_save_rejects_invalid_layout_without_writing(tmp_path):
    server, templates_directory = make_server(tmp_path)
    client = server.app.test_client()
    login(client)
    broken = v2_template()
    broken['page']['height'] = 0

    response = client.post('/api/templates', json={'template': broken})

    assert response.status_code == 400
    payload = response.get_json()
    assert payload['error']
    assert payload['errors']
    assert list(templates_directory.glob('*.json')) == []


def test_save_without_filename_never_overwrites_an_existing_template(tmp_path):
    server, templates_directory = make_server(tmp_path)
    client = server.app.test_client()
    login(client)

    first = client.post('/api/templates', json={'template': v2_template(name='Same name')})
    second = client.post('/api/templates', json={'template': v2_template(name='Same name')})

    assert first.status_code == 200
    assert second.status_code == 200
    first_filename = first.get_json()['filename']
    second_filename = second.get_json()['filename']
    assert first_filename != second_filename
    assert len(list(templates_directory.glob('*.json'))) == 2


def test_duplicate_creates_a_unique_file_and_keeps_the_original(tmp_path):
    server, templates_directory = make_server(tmp_path)
    original_path = templates_directory / 'base.json'
    original = v2_template(name='Base layout')
    original_path.write_text(json.dumps(original, indent=2) + '\n', encoding='utf-8')
    original_bytes = original_path.read_bytes()
    client = server.app.test_client()
    login(client)

    response = client.post('/api/templates/base.json/duplicate')

    assert response.status_code == 201
    payload = response.get_json()
    assert payload['filename'] != 'base.json'
    assert (templates_directory / payload['filename']).is_file()
    assert payload['template']['schema_version'] == 2
    assert payload['template']['photos'][1]['source'] == 1
    assert payload['template']['background'] == original['background']
    assert original_path.read_bytes() == original_bytes

    again = client.post('/api/templates/base.json/duplicate')

    assert again.status_code == 201
    assert again.get_json()['filename'] not in ('base.json', payload['filename'])
    assert len(list(templates_directory.glob('*.json'))) == 3


def test_duplicate_requires_admin_and_rejects_unknown_or_traversal_names(tmp_path):
    server, templates_directory = make_server(tmp_path)
    (templates_directory / 'base.json').write_text(json.dumps(v2_template()), encoding='utf-8')
    client = server.app.test_client()

    assert client.post('/api/templates/base.json/duplicate').status_code == 302

    login(client)
    assert client.post('/api/templates/missing.json/duplicate').status_code == 404
    traversal = client.post('/api/templates/..%2F..%2Fconfig.ini/duplicate')
    assert traversal.status_code in (400, 404, 405)
    assert '[Global]' not in traversal.get_data(as_text=True)


def test_editor_html_has_v2_controls_and_preview_hooks():
    editor = EDITOR_PATH.read_text(encoding='utf-8')

    for marker in (
        'id="frameSource"',
        'id="frameCropX"',
        'id="frameCropY"',
        'id="frameZoom"',
        'id="resetCrop"',
        'updateFrameSource',
        'updateFrameCrop',
        'resetFrameCrop',
        'id="renderPreview"',
        'renderTemplatePreview',
        '/api/templates/preview',
        '/duplicate',
        'schema_version',
        'crop',
        'source',
    ):
        assert marker in editor, marker


def test_web_server_paths_use_app_paths_in_development(tmp_path):
    from libs import app_paths

    server = WebServer(save_directory=str(tmp_path / 'DCIM'))

    assert Path(server.project_root) == app_paths.resource_root()
    assert Path(server.data_root) == app_paths.data_root()
    assert Path(server.web_directory) == app_paths.web_dir()
    assert Path(server.web_assets_directory) == app_paths.web_dir() / 'assets'
    assert Path(server.templates_directory) == app_paths.templates_dir()
    assert Path(server.logs_directory) == app_paths.logs_dir()
    assert Path(server.config_file) == app_paths.config_path()
    assert Path(server.template_editor_path) == app_paths.web_dir() / 'editor' / 'template_editor.html'


def test_start_screen_background_upload_uses_writable_data_root(tmp_path, monkeypatch):
    data_root = Path(tmp_path) / 'userdata'
    monkeypatch.setenv('PHOTOBOOTH_DATA_ROOT', str(data_root))
    server = WebServer(save_directory=str(tmp_path / 'DCIM'))

    # The assertion fails before any upload if the path wiring regressed, so a
    # RED run never writes into the repository checkout.
    assert Path(server.data_root) == data_root

    class FakeUpload:
        filename = 'bg.png'

        def save(self, path):
            Path(path).write_bytes(b'synthetic-png')

    stored = server._save_start_screen_background_upload(FakeUpload())

    assert stored == './assets/backgrounds/bg_custom.png'
    uploaded_path = data_root / 'assets' / 'backgrounds' / 'bg_custom.png'
    assert uploaded_path.is_file()

    assert server._resolve_start_screen_background_path('./assets/backgrounds/bg_custom.png') == str(uploaded_path)

    server._delete_start_screen_background_upload()
    assert not uploaded_path.exists()


def test_preview_honours_repeated_sources_and_crop_centre(tmp_path):
    """The server render (same assemble path as the booth) reflects v2 fields."""
    server, _ = make_server(tmp_path)
    client = server.app.test_client()
    login(client)
    layout = v2_template(page=(300, 400))
    margin = 10
    slot_width = 280
    slot_height = 110
    layout['photos'] = [
        {'x': margin, 'y': margin, 'width': slot_width, 'height': slot_height,
         'source': 0, 'crop': {'x': 0.1, 'y': 0.5, 'zoom': 1.0}},
        {'x': margin, 'y': 130, 'width': slot_width, 'height': slot_height,
         'source': 1, 'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0}},
        {'x': margin, 'y': 250, 'width': slot_width, 'height': slot_height,
         'source': 0, 'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0}},
    ]

    first = client.post('/api/templates/preview', json={'template': layout})
    assert first.status_code == 200, first.get_json()
    image = decode_png(first)
    assert image.shape[0] == 400
    assert image.shape[1] == 300

    layout['photos'][0]['crop'] = {'x': 0.9, 'y': 0.5, 'zoom': 2.0}
    second = client.post('/api/templates/preview', json={'template': layout})
    assert second.status_code == 200
    assert second.get_data() != first.get_data(), 'crop/zoom change must alter the server render'
