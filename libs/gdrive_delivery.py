"""Direct Google Drive v3 REST delivery adapter for InfiBooth.

Uses Python stdlib only (no rclone binary or external Google SDK) and plugs
into ``libs.delivery.Outbox`` / ``DeliveryWorker`` for offline-safe queuing.
Tokens are stored in a 0o600 JSON file outside config.ini and session logs.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import socket
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from libs import app_paths
from libs.delivery import DeliveryError, DeliveryResult

OAUTH_TOKEN_URL = 'https://oauth2.googleapis.com/token'
DRIVE_FILES_URL = 'https://www.googleapis.com/drive/v3/files'
DRIVE_UPLOAD_URL = 'https://www.googleapis.com/upload/drive/v3/files'
DRIVE_ABOUT_URL = 'https://www.googleapis.com/drive/v3/about'
TOKEN_EXPIRY_MARGIN_S = 300.0
DEFAULT_TIMEOUT_S = 30.0
_PERMANENT_403_REASONS = frozenset({
    'storageQuotaExceeded',
    'insufficientFilePermissions',
    'forbidden',
    'notFound',
    'teamDriveFileLimitExceeded',
})


def _atomic_write_secret(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=str(path.parent))
    try:
        os.chmod(tmp_name, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            json.dump(payload, handle, indent=2)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _error_body_json(exc: urllib.error.HTTPError) -> dict:
    try:
        raw = exc.read().decode('utf-8', errors='replace')
        parsed = json.loads(raw) if raw else {}
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


class GDriveTokenStore:
    """Thread-safe OAuth token store and refresher for Google Drive."""

    def __init__(self, token_path: str | os.PathLike, *, urlopen=None, timeout: float = DEFAULT_TIMEOUT_S):
        self.path = Path(token_path).expanduser()
        self._urlopen = urlopen or urllib.request.urlopen
        self._timeout = float(timeout or DEFAULT_TIMEOUT_S)
        self._lock = threading.Lock()

    def exists(self) -> bool:
        return self.path.is_file()

    def load(self) -> dict:
        if not self.path.is_file():
            raise DeliveryError('Google Drive token file is missing; connect account first', permanent=True)
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except Exception as exc:
            raise DeliveryError(f'Google Drive token file is unreadable: {exc}', permanent=True) from exc
        if not isinstance(data, dict):
            raise DeliveryError('Google Drive token file must be a JSON object', permanent=True)
        return data

    def get_access_token(self, *, force_refresh: bool = False) -> str:
        with self._lock:
            data = self.load()
            access = str(data.get('access_token') or '').strip()
            expires_at = float(data.get('expires_at') or 0.0)
            if not force_refresh and access and (expires_at - time.time()) > TOKEN_EXPIRY_MARGIN_S:
                return access
            return self._refresh_locked(data)

    def _refresh_locked(self, data: dict) -> str:
        client_id = str(data.get('client_id') or '').strip()
        client_secret = str(data.get('client_secret') or '').strip()
        refresh_token = str(data.get('refresh_token') or '').strip()
        if not (client_id and client_secret and refresh_token):
            raise DeliveryError('Google Drive OAuth credentials are incomplete; reconnect account', permanent=True)

        body = urllib.parse.urlencode({
            'client_id': client_id,
            'client_secret': client_secret,
            'refresh_token': refresh_token,
            'grant_type': 'refresh_token',
        }).encode('utf-8')
        req = urllib.request.Request(
            OAUTH_TOKEN_URL,
            data=body,
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            method='POST',
        )
        try:
            with self._urlopen(req, timeout=self._timeout) as resp:
                payload = json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as exc:
            err = _error_body_json(exc)
            code = int(getattr(exc, 'code', 0) or 0)
            if code in (400, 401) or err.get('error') == 'invalid_grant':
                raise DeliveryError(
                    'Google Drive authorization expired; reconnect your Google account',
                    permanent=True,
                ) from exc
            raise DeliveryError(f'Google Drive token refresh failed ({code})', permanent=False) from exc
        except urllib.error.URLError as exc:
            raise DeliveryError(f'Google Drive token endpoint unreachable: {exc.reason}', permanent=False) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise DeliveryError('Google Drive token refresh timed out', permanent=False) from exc

        new_token = str(payload.get('access_token') or '').strip()
        if not new_token:
            raise DeliveryError('Google Drive token refresh returned no access_token', permanent=True)
        expires_in = float(payload.get('expires_in') or 3600.0)
        updated = dict(data)
        updated['access_token'] = new_token
        updated['expires_at'] = time.time() + max(60.0, expires_in)
        if payload.get('refresh_token'):
            updated['refresh_token'] = str(payload['refresh_token']).strip()
        _atomic_write_secret(self.path, updated)
        return new_token


class GoogleDriveAdapter:
    """Outbox delivery adapter uploading finished outputs to Google Drive."""

    def __init__(self, settings=None, *, urlopen=None):
        self.settings = dict(settings or {})
        self._urlopen = urlopen or urllib.request.urlopen
        self._timeout = float(self.settings.get('timeout') or DEFAULT_TIMEOUT_S)
        token_file = str(self.settings.get('token_file') or '').strip()
        if not token_file:
            token_file = str(app_paths.data_root() / 'gdrive_token.json')
        self.token_store = GDriveTokenStore(token_file, urlopen=self._urlopen, timeout=self._timeout)

    def available(self) -> bool:
        return bool(self.settings.get('enabled')) and self.token_store.exists()

    @staticmethod
    def _idempotency_key(job: dict) -> str:
        raw = '|'.join((
            str(job.get('event_id') or ''),
            str(job.get('session_id') or ''),
            str(job.get('output_path') or ''),
        ))
        return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32]

    def _classify_http_error(self, exc: urllib.error.HTTPError, action: str) -> DeliveryError:
        code = int(getattr(exc, 'code', 0) or 0)
        body = _error_body_json(exc)
        errors = (body.get('error') or {}).get('errors') if isinstance(body.get('error'), dict) else []
        reasons = {e.get('reason') for e in (errors or []) if isinstance(e, dict)}
        if code == 401:
            return DeliveryError(f'Google Drive auth rejected during {action}; reconnect account', permanent=True)
        if code == 403 and reasons.intersection(_PERMANENT_403_REASONS):
            reason_str = ', '.join(sorted(reasons.intersection(_PERMANENT_403_REASONS)))
            return DeliveryError(f'Google Drive {action} rejected ({reason_str})', permanent=True)
        if code == 404:
            return DeliveryError(f'Google Drive target not found during {action}', permanent=True)
        if code in (403, 429) or code >= 500:
            return DeliveryError(f'Google Drive temporary error during {action} ({code})', permanent=False)
        return DeliveryError(f'Google Drive {action} rejected ({code})', permanent=True)

    def _find_existing(self, token: str, key: str) -> dict | None:
        query = f"appProperties has {{ key='infibooth_key' and value='{key}' }} and trashed=false"
        params = urllib.parse.urlencode({
            'q': query,
            'fields': 'files(id,webViewLink)',
            'pageSize': 1,
            'supportsAllDrives': 'true',
            'includeItemsFromAllDrives': 'true',
        })
        req = urllib.request.Request(
            f'{DRIVE_FILES_URL}?{params}',
            headers={'Authorization': f'Bearer {token}'},
            method='GET',
        )
        try:
            with self._urlopen(req, timeout=self._timeout) as resp:
                data = json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as exc:
            raise self._classify_http_error(exc, 'lookup') from exc
        except urllib.error.URLError as exc:
            raise DeliveryError(f'Google Drive unreachable: {exc.reason}', permanent=False) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise DeliveryError('Google Drive lookup timed out', permanent=False) from exc
        files = data.get('files') if isinstance(data, dict) else None
        return files[0] if files else None

    def _upload_multipart(self, token: str, file_path: Path, key: str, folder_id: str | None) -> dict:
        metadata: dict[str, object] = {
            'name': file_path.name,
            'appProperties': {'infibooth_key': key},
        }
        if folder_id:
            metadata['parents'] = [folder_id]
        content_type = mimetypes.guess_type(file_path.name)[0] or 'application/octet-stream'
        boundary = f'infibooth_{uuid.uuid4().hex}'
        body = (
            f'--{boundary}\r\n'
            'Content-Type: application/json; charset=UTF-8\r\n\r\n'
            f'{json.dumps(metadata)}\r\n'
            f'--{boundary}\r\n'
            f'Content-Type: {content_type}\r\n\r\n'
        ).encode('utf-8') + file_path.read_bytes() + f'\r\n--{boundary}--\r\n'.encode('utf-8')

        url = f'{DRIVE_UPLOAD_URL}?uploadType=multipart&fields=id,webViewLink&supportsAllDrives=true'
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                'Authorization': f'Bearer {token}',
                'Content-Type': f'multipart/related; boundary={boundary}',
            },
            method='POST',
        )
        try:
            with self._urlopen(req, timeout=self._timeout) as resp:
                data = json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as exc:
            raise self._classify_http_error(exc, 'upload') from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise DeliveryError('Google Drive upload timed out', uncertain=True) from exc
            raise DeliveryError(f'Google Drive upload unreachable: {exc.reason}', permanent=False) from exc
        except (TimeoutError, socket.timeout, ConnectionResetError, BrokenPipeError) as exc:
            raise DeliveryError('Google Drive upload outcome is uncertain', uncertain=True) from exc
        if not isinstance(data, dict) or not data.get('id'):
            raise DeliveryError('Google Drive upload returned no file id', permanent=False)
        return data

    def _ensure_file_public_reader(self, token: str, file_id: str) -> None:
        url = f'{DRIVE_FILES_URL}/{urllib.parse.quote(file_id, safe="")}/permissions?supportsAllDrives=true'
        body = json.dumps({
            'type': 'anyone',
            'role': 'reader',
            'allowFileDiscovery': False,
        }).encode('utf-8')
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                'Authorization': f'Bearer {token}',
                'Content-Type': 'application/json; charset=UTF-8',
            },
            method='POST',
        )
        try:
            with self._urlopen(req, timeout=self._timeout):
                return
        except urllib.error.HTTPError as exc:
            raise self._classify_http_error(exc, 'permission update') from exc
        except urllib.error.URLError as exc:
            raise DeliveryError(f'Google Drive permission endpoint unreachable: {exc.reason}', permanent=False) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise DeliveryError('Google Drive permission update timed out', permanent=False) from exc

    def check_health(self) -> dict:
        """Pre-event health check returning account and free storage quota."""
        if not self.available():
            return {'ok': False, 'message': 'Google Drive is not configured.'}
        try:
            token = self.token_store.get_access_token()
            req = urllib.request.Request(
                f'{DRIVE_ABOUT_URL}?fields=storageQuota,user',
                headers={'Authorization': f'Bearer {token}'},
                method='GET',
            )
            with self._urlopen(req, timeout=self._timeout) as resp:
                data = json.loads(resp.read().decode('utf-8'))
            quota = data.get('storageQuota') or {}
            limit = int(quota.get('limit') or 0)
            usage = int(quota.get('usage') or 0)
            return {
                'ok': True,
                'user': (data.get('user') or {}).get('emailAddress') or '',
                'free_bytes': max(0, limit - usage) if limit > 0 else None,
            }
        except Exception as exc:
            return {'ok': False, 'message': str(exc)}

    def _deliver_with_token(self, token: str, job: dict, file_path: Path) -> DeliveryResult:
        key = self._idempotency_key(job)
        existing = self._find_existing(token, key)
        if existing and existing.get('id'):
            file_info = existing
        else:
            folder_id = str(self.settings.get('folder_id') or '').strip() or None
            file_info = self._upload_multipart(token, file_path, key, folder_id)

        file_id = str(file_info['id'])
        if self.settings.get('public_file_link', True):
            self._ensure_file_public_reader(token, file_id)

        link = str(file_info.get('webViewLink') or f'https://drive.google.com/file/d/{file_id}/view')
        return DeliveryResult('delivered', provider_ref=link)

    def deliver(self, job: dict) -> DeliveryResult:
        if not self.available():
            raise DeliveryError('Google Drive delivery is not configured', permanent=True)

        file_path = Path(str(job.get('output_path') or ''))
        if not file_path.is_file():
            raise DeliveryError('photo output is missing', permanent=True)

        token = self.token_store.get_access_token()
        try:
            return self._deliver_with_token(token, job, file_path)
        except DeliveryError as exc:
            if not (exc.permanent and 'auth rejected' in str(exc).lower()):
                raise
            # Cached token may have been revoked early; force one refresh before failing permanently.
            refreshed = self.token_store.get_access_token(force_refresh=True)
            return self._deliver_with_token(refreshed, job, file_path)
