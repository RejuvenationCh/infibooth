import io
import json
import os
import stat
import time
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock

import pytest


class _FakeResponse:
    def __init__(self, body, status=200):
        self._body = json.dumps(body).encode('utf-8') if isinstance(body, (dict, list)) else body
        self.status = status

    def read(self):
        return self._body

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_gdrive_retries_once_with_forced_refresh_on_401_and_supports_shared_drives(tmp_path):
    from libs.gdrive_delivery import GoogleDriveAdapter

    tok = tmp_path / 'gdrive_token.json'
    tok.write_text(json.dumps({
        'client_id': 'cid',
        'client_secret': 'csec',
        'refresh_token': 'ref-old',
        'access_token': 'revoked-cached-token',
        'expires_at': time.time() + 3600,
    }), encoding='utf-8')
    os.chmod(tok, 0o600)

    photo = tmp_path / 'collage.jpg'
    photo.write_bytes(b'\xff\xd8\xff\xd9')

    urls = []
    lookup_attempts = [0]

    def fake_open(req, timeout=30):
        urls.append(req.full_url)
        if 'oauth2.googleapis.com/token' in req.full_url:
            return _FakeResponse({
                'access_token': 'fresh-token',
                'expires_in': 3600,
                'refresh_token': 'ref-rotated',
            })
        if req.get_method() == 'GET' and '/drive/v3/files?' in req.full_url:
            lookup_attempts[0] += 1
            if lookup_attempts[0] == 1:
                raise urllib.error.HTTPError(req.full_url, 401, 'Unauthorized', {}, io.BytesIO(b'{}'))
            assert 'supportsAllDrives=true' in req.full_url
            assert 'includeItemsFromAllDrives=true' in req.full_url
            return _FakeResponse({'files': []})
        if req.get_method() == 'POST' and '/upload/drive/v3/files' in req.full_url:
            assert 'supportsAllDrives=true' in req.full_url
            return _FakeResponse({'id': 'f-1', 'webViewLink': 'https://drive.google.com/file/d/f-1/view'})
        if req.get_method() == 'POST' and '/permissions' in req.full_url:
            assert 'supportsAllDrives=true' in req.full_url
            return _FakeResponse({'id': 'p-1'})
        raise AssertionError(f'Unexpected URL: {req.full_url}')

    adapter = GoogleDriveAdapter({'enabled': True, 'token_file': str(tok)}, urlopen=fake_open)
    res = adapter.deliver({
        'event_id': 'ev-1', 'session_id': 's-1',
        'output_path': str(photo), 'channel': 'gdrive',
    })
    assert res.state == 'delivered'
    assert res.provider_ref == 'https://drive.google.com/file/d/f-1/view'
    saved = json.loads(tok.read_text(encoding='utf-8'))
    assert saved['refresh_token'] == 'ref-rotated'


def test_operator_sharing_surfaces_delivered_gdrive_link(tmp_path):
    from libs.operator_sharing import selected_session_share_status

    outbox = MagicMock()
    outbox.jobs.return_value = [{
        'channel': 'gdrive',
        'session_id': 'sess-1',
        'event_id': 'ev-1',
        'output_path': str(tmp_path / 'collage.jpg'),
        'state': 'delivered',
        'provider_ref': 'https://drive.google.com/file/d/xyz/view',
    }]

    app = MagicMock()
    app.SHARE = True
    app.FRAMEDAYS_SHARE_URL = None
    app.GDRIVE_SETTINGS = {'enabled': True}
    app.delivery_outbox = outbox

    session = MagicMock()
    session.id = 'sess-1'
    session.event_id = 'ev-1'
    session.status = 'completed'
    session.event_snapshot = {'sharing': {'enabled': True}}
    session.data = {'share': {'revoked': False}, 'event_snapshot': {'sharing': {'enabled': True}}}

    status = selected_session_share_status(app, session)
    assert status['available'] is True
    assert status['url'] == 'https://drive.google.com/file/d/xyz/view'
    assert status['kind'] == 'public'


def test_gdrive_auth_tool_imports_rclone_conf(tmp_path):
    from tools.gdrive_auth import import_from_rclone_conf

    rconf = tmp_path / 'rclone.conf'
    rconf.write_text(
        '[gdrive]\n'
        'type = drive\n'
        'client_id = my-client-id\n'
        'client_secret = my-client-secret\n'
        'token = {"access_token":"at","refresh_token":"rt","expiry":"2026-12-25T12:00:00Z"}\n',
        encoding='utf-8',
    )
    out = tmp_path / 'gdrive_token.json'
    import_from_rclone_conf(rconf, remote='gdrive', output_path=out)
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    data = json.loads(out.read_text(encoding='utf-8'))
    assert data['client_id'] == 'my-client-id'
    assert data['client_secret'] == 'my-client-secret'
    assert data['refresh_token'] == 'rt'


def test_webserver_config_lock_and_ui_qol_guards():
    ws_src = Path('libs/web_server.py').read_text(encoding='utf-8')
    assert 'self._config_lock = threading.Lock()' in ws_src
    assert 'with self._config_lock:' in ws_src

    views_src = Path('libs/operator_views.py').read_text(encoding='utf-8')
    assert '_on_share_modal_key' in views_src
    assert '_retrying' in views_src

    ev_src = Path('libs/event_editor.py').read_text(encoding='utf-8')
    idx = ev_src.index('def on_exit(self, kwargs={}):')
    assert 'Window.unbind(size=self._on_window_resize)' in ev_src[idx:idx + 350]

    logs_src = Path('web/admin/logs.html').read_text(encoding='utf-8')
    assert 'data.truncated' in logs_src
