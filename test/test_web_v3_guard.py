"""The legacy browser editor must never flatten/corrupt layered v3 documents."""
import json
import os

import pytest

from libs.web_server import WebServer


def _v3_document():
    return {
        'schema_version': 3,
        'id': 'a' * 32,
        'name': 'Layered Layout',
        'page': {'width': 600, 'height': 1800, 'dpi': 300},
        'print_options': {},
        'assets': {},
        'layers': [{
            'id': 'b' * 32, 'type': 'photo', 'name': 'Photo 1',
            'x': 20, 'y': 20, 'width': 200, 'height': 300, 'rotation': 0.0,
            'opacity': 1.0, 'visible': True, 'locked': False,
            'source': 0, 'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0},
        }],
    }


@pytest.fixture()
def server(tmp_path):
    templates = tmp_path / 'templates'
    templates.mkdir()
    save = tmp_path / 'save'
    save.mkdir()
    instance = WebServer(str(save), host='127.0.0.1', port=0, admin_password='audit-pass')
    instance.templates_directory = str(templates)
    client = instance.app.test_client()
    client.post('/admin/login', data={'password': 'audit-pass'})
    (templates / 'layered.json').write_text(json.dumps(_v3_document()), encoding='utf-8')
    return client, templates


def test_v3_layouts_are_listed_read_only(server):
    client, _templates = server
    listing = client.get('/api/templates').get_json()['templates']
    entry = next(item for item in listing if item['filename'] == 'layered.json')
    assert entry['schema_version'] == 3
    assert entry['editable'] is False


def test_browser_save_cannot_overwrite_or_create_v3(server):
    client, templates = server
    before = (templates / 'layered.json').read_bytes()
    overwrite = client.post('/api/templates', json={
        'filename': 'layered.json', 'template': _v3_document()})
    assert overwrite.status_code == 409
    assert (templates / 'layered.json').read_bytes() == before

    create_v3 = client.post('/api/templates', json={'template': _v3_document()})
    assert create_v3.status_code == 409
    assert sorted(os.listdir(templates)) == ['layered.json']


def test_browser_cannot_delete_or_duplicate_v3(server):
    client, templates = server
    before = (templates / 'layered.json').read_bytes()
    assert client.delete('/api/templates/layered.json').status_code == 409
    assert client.post('/api/templates/layered.json/duplicate').status_code == 409
    assert (templates / 'layered.json').read_bytes() == before
    assert sorted(os.listdir(templates)) == ['layered.json']
