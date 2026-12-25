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


def _write_token(path: Path, *, access_token='tok-live', expires_at=None, refresh_token='ref-1'):
    data = {
        'client_id': 'cid.apps.googleusercontent.com',
        'client_secret': 'csec',
        'refresh_token': refresh_token,
        'access_token': access_token,
        'expires_at': time.time() + 3600 if expires_at is None else expires_at,
    }
    path.write_text(json.dumps(data), encoding='utf-8')
    os.chmod(path, 0o600)
    return path


def test_gdrive_token_refresh_persists_0600_and_classifies_expired_grant(tmp_path):
    from libs.delivery import DeliveryError
    from libs.gdrive_delivery import GDriveTokenStore

    tok_path = _write_token(tmp_path / 'gdrive_token.json', access_token='old', expires_at=time.time() - 10)
    calls = []

    def fake_open(req, timeout=30):
        calls.append(req.full_url)
        return _FakeResponse({'access_token': 'new-access', 'expires_in': 3600})

    store = GDriveTokenStore(tok_path, urlopen=fake_open)
    token = store.get_access_token()
    assert token == 'new-access'
    assert calls == ['https://oauth2.googleapis.com/token']
    mode = stat.S_IMODE(tok_path.stat().st_mode)
    assert mode == 0o600

    # Expired 7-day Testing grant -> permanent DeliveryError
    _write_token(tok_path, access_token='old', expires_at=time.time() - 10)

    def fail_grant(req, timeout=30):
        raise urllib.error.HTTPError(
            req.full_url, 400, 'Bad Request', {}, io.BytesIO(b'{"error":"invalid_grant"}')
        )

    store_bad = GDriveTokenStore(tok_path, urlopen=fail_grant)
    with pytest.raises(DeliveryError) as exc_info:
        store_bad.get_access_token()
    assert exc_info.value.permanent is True


def test_gdrive_adapter_uploads_sets_per_file_permission_and_deduplicates_retries(tmp_path):
    from libs.gdrive_delivery import GoogleDriveAdapter

    tok_path = _write_token(tmp_path / 'gdrive_token.json')
    photo = tmp_path / 'collage.jpg'
    photo.write_bytes(b'\xff\xd8\xff\xd9')

    requests_seen = []

    def fake_open(req, timeout=30):
        requests_seen.append((req.get_method(), req.full_url))
        if req.get_method() == 'GET' and '/drive/v3/files?' in req.full_url:
            return _FakeResponse({'files': []})
        if req.get_method() == 'POST' and '/upload/drive/v3/files' in req.full_url:
            return _FakeResponse({'id': 'file-123', 'webViewLink': 'https://drive.google.com/file/d/file-123/view'})
        if req.get_method() == 'POST' and '/drive/v3/files/file-123/permissions' in req.full_url:
            body = json.loads(req.data.decode('utf-8'))
            assert body == {'type': 'anyone', 'role': 'reader', 'allowFileDiscovery': False}
            return _FakeResponse({'id': 'perm-1'})
        raise AssertionError(f'Unexpected request: {req.get_method()} {req.full_url}')

    adapter = GoogleDriveAdapter(
        {
            'enabled': True,
            'token_file': str(tok_path),
            'folder_id': 'folder-abc',
            'public_file_link': True,
        },
        urlopen=fake_open,
    )
    assert adapter.available() is True

    job = {
        'id': 'job-1',
        'event_id': 'ev-1',
        'session_id': 'sess-1',
        'output_path': str(photo),
        'channel': 'gdrive',
    }
    res = adapter.deliver(job)
    assert res.state == 'delivered'
    assert res.provider_ref == 'https://drive.google.com/file/d/file-123/view'
    assert len(requests_seen) == 3

    # Retry after uncertain failure finds existing file via appProperties and skips re-upload
    dedup_calls = []

    def fake_open_existing(req, timeout=30):
        dedup_calls.append((req.get_method(), req.full_url))
        if req.get_method() == 'GET' and '/drive/v3/files?' in req.full_url:
            return _FakeResponse({
                'files': [{'id': 'file-123', 'webViewLink': 'https://drive.google.com/file/d/file-123/view'}]
            })
        if req.get_method() == 'POST' and '/permissions' in req.full_url:
            return _FakeResponse({'id': 'perm-1'})
        raise AssertionError('Should not upload duplicate file when appProperties match exists')

    adapter2 = GoogleDriveAdapter(
        {'enabled': True, 'token_file': str(tok_path), 'public_file_link': True},
        urlopen=fake_open_existing,
    )
    res2 = adapter2.deliver(job)
    assert res2.state == 'delivered'
    assert res2.provider_ref == 'https://drive.google.com/file/d/file-123/view'
    assert all('/upload/drive/v3/files' not in url for _, url in dedup_calls)


def test_gdrive_adapter_classifies_429_timeout_and_quota_errors(tmp_path):
    from libs.delivery import DeliveryError
    from libs.gdrive_delivery import GoogleDriveAdapter

    tok_path = _write_token(tmp_path / 'gdrive_token.json')
    photo = tmp_path / 'collage.jpg'
    photo.write_bytes(b'\xff\xd8\xff\xd9')
    job = {'event_id': 'ev-1', 'session_id': 'sess-1', 'output_path': str(photo), 'channel': 'gdrive'}

    # 429 -> retryable (not permanent)
    def open_429(req, timeout=30):
        if req.get_method() == 'GET':
            return _FakeResponse({'files': []})
        raise urllib.error.HTTPError(req.full_url, 429, 'Too Many Requests', {}, io.BytesIO(b'{}'))

    with pytest.raises(DeliveryError) as e429:
        GoogleDriveAdapter({'enabled': True, 'token_file': str(tok_path)}, urlopen=open_429).deliver(job)
    assert e429.value.permanent is False
    assert e429.value.uncertain is False

    # Timeout during upload -> uncertain
    def open_timeout(req, timeout=30):
        if req.get_method() == 'GET':
            return _FakeResponse({'files': []})
        raise TimeoutError('timed out')

    with pytest.raises(DeliveryError) as eto:
        GoogleDriveAdapter({'enabled': True, 'token_file': str(tok_path)}, urlopen=open_timeout).deliver(job)
    assert eto.value.uncertain is True

    # 403 storageQuotaExceeded -> permanent
    def open_quota(req, timeout=30):
        if req.get_method() == 'GET':
            return _FakeResponse({'files': []})
        raise urllib.error.HTTPError(
            req.full_url, 403, 'Forbidden', {},
            io.BytesIO(b'{"error":{"errors":[{"reason":"storageQuotaExceeded"}]}}')
        )

    with pytest.raises(DeliveryError) as equota:
        GoogleDriveAdapter({'enabled': True, 'token_file': str(tok_path)}, urlopen=open_quota).deliver(job)
    assert equota.value.permanent is True


def test_delivery_outbox_and_config_wire_gdrive_channel(tmp_path):
    from libs.config import Config
    from libs.delivery import CHANNELS, Outbox, build_adapters

    assert 'gdrive' in CHANNELS
    adapters = build_adapters(gdrive_settings={'enabled': False})
    assert 'gdrive' in adapters
    assert adapters['gdrive'].available() is False

    outbox = Outbox(tmp_path / 'outbox.json')
    job = outbox.enqueue(
        session_id='sess-1',
        event_id='ev-1',
        output_path=str(tmp_path / 'collage.jpg'),
        channel='gdrive',
    )
    assert job['channel'] == 'gdrive'

    cfg_path = tmp_path / 'config.ini'
    cfg_path.write_text('[GoogleDrive]\nENABLED = True\nFOLDER_ID = fld123\nPUBLIC_FILE_LINK = True\n', encoding='utf-8')
    settings = Config(str(cfg_path)).get_gdrive_settings()
    assert settings['enabled'] is True
    assert settings['folder_id'] == 'fld123'
    assert settings['public_file_link'] is True
    assert settings['upload_originals'] is False
