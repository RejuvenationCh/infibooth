"""Opaque session-scoped guest access tokens.

Tokens are random URL-safe strings that never encode a path or ID. They are
stored in one atomically-written UTF-8 JSON file (temp file + ``os.replace``)
guarded by a re-entrant lock, so a crash or failed write keeps the previous
file and a restart keeps issued links valid.
"""

from __future__ import annotations

import copy
import json
import os
import re
import secrets
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA_VERSION = 1
DEFAULT_TTL_SECONDS = 86400
TOKEN_BYTES = 24

TOKEN_PATTERN = re.compile(r'^[A-Za-z0-9_-]{16,64}$')
_ID_PATTERN = re.compile(r'^[A-Za-z0-9_-]{1,64}$')


def sharing_allowed(session):
    """The frozen event policy follows the session even after switching events."""
    snapshot = getattr(session, 'event_snapshot', None) or {}
    return (snapshot.get('settings') or {}).get('share_enabled', True) is True


def is_valid_token(token: object) -> bool:
    return isinstance(token, str) and bool(TOKEN_PATTERN.fullmatch(token))


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime | None) -> datetime:
    if value is None:
        return _utcnow()
    if not isinstance(value, datetime):
        raise ValueError('clock must return a datetime')
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso(value: datetime | None) -> str:
    return _as_utc(value).isoformat()


def _parse_iso(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError('timestamp must be an ISO-8601 string')
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f'invalid timestamp: {value!r}') from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _validate_id(value: object, label: str) -> str:
    if not isinstance(value, str) or not _ID_PATTERN.fullmatch(value):
        raise ValueError(f'{label} must match [A-Za-z0-9_-]{{1,64}}')
    return value


def _validate_ttl(ttl_seconds: object) -> int:
    if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or ttl_seconds <= 0:
        raise ValueError('ttl_seconds must be a positive integer')
    return ttl_seconds


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_path = tempfile.mkstemp(
        dir=str(path.parent), prefix=f'{path.name}.', suffix='.tmp'
    )
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
    except BaseException:
        try:
            os.unlink(temporary_path)
        except OSError:
            pass
        raise


class GuestAccessStore:
    """Durable token store; one opaque token per shared guest session."""

    def __init__(self, path: str | Path, *, clock=None):
        self.path = Path(path)
        self._clock = clock or _utcnow
        self._lock = threading.RLock()
        self._tokens: dict[str, dict] = {}
        self._load()

    # -- persistence --------------------------------------------------------

    def _load(self) -> None:
        if not self.path.exists():
            self._tokens = {}
            return
        try:
            raw = self.path.read_text(encoding='utf-8')
            payload = json.loads(raw)
        except (OSError, ValueError) as exc:
            raise ValueError(f'cannot read guest access store {self.path}: {exc}') from exc
        if not isinstance(payload, dict) or not isinstance(payload.get('tokens'), dict):
            raise ValueError('guest access store has an invalid structure')
        version = payload.get('schema_version', SCHEMA_VERSION)
        if version != SCHEMA_VERSION:
            raise ValueError(f'unsupported guest access store version: {version!r}')

        tokens: dict[str, dict] = {}
        for token, record in payload['tokens'].items():
            if not is_valid_token(token) or not isinstance(record, dict):
                raise ValueError('guest access store contains an invalid token record')
            try:
                tokens[token] = {
                    'session_id': _validate_id(record['session_id'], 'session_id'),
                    'event_id': _validate_id(record['event_id'], 'event_id'),
                    'created_at': _iso(_parse_iso(record['created_at'])),
                    'expires_at': _iso(_parse_iso(record['expires_at'])),
                    'revoked': bool(record.get('revoked', False)),
                }
            except (KeyError, ValueError) as exc:
                raise ValueError('guest access store contains an invalid token record') from exc
        self._tokens = tokens

    def _save(self, tokens: dict[str, dict]) -> None:
        payload = {'schema_version': SCHEMA_VERSION, 'tokens': tokens}
        _atomic_write_json(self.path, payload)

    # -- helpers ------------------------------------------------------------

    def _record(self, token: object) -> dict | None:
        if not is_valid_token(token):
            return None
        return self._tokens.get(token)

    def _is_expired(self, record: dict) -> bool:
        return _as_utc(self._clock()) >= _parse_iso(record['expires_at'])

    # -- public API ---------------------------------------------------------

    PRUNE_GRACE_SECONDS = 7 * 86400

    def _pruned_tokens(self, now: datetime) -> dict:
        cutoff = now - timedelta(seconds=self.PRUNE_GRACE_SECONDS)
        kept = {}
        for tok, rec in self._tokens.items():
            if not rec.get('revoked') and _parse_iso(rec['expires_at']) > cutoff:
                kept[tok] = rec
            elif rec.get('revoked') and _parse_iso(rec.get('expires_at') or rec['created_at']) > cutoff:
                kept[tok] = rec
        return kept

    def create(self, session_id: str, event_id: str, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> str:
        """Issue a new opaque token for a session and persist it atomically."""
        session_id = _validate_id(session_id, 'session_id')
        event_id = _validate_id(event_id, 'event_id')
        ttl_seconds = _validate_ttl(ttl_seconds)

        with self._lock:
            token = secrets.token_urlsafe(TOKEN_BYTES)
            while token in self._tokens:
                token = secrets.token_urlsafe(TOKEN_BYTES)
            now = _as_utc(self._clock())
            tokens = self._pruned_tokens(now)
            tokens[token] = {
                'session_id': session_id,
                'event_id': event_id,
                'created_at': _iso(now),
                'expires_at': _iso(now + timedelta(seconds=ttl_seconds)),
                'revoked': False,
            }
            self._save(tokens)
            self._tokens = tokens
            return token

    def resolve(self, token: str) -> dict | None:
        """Return ``{session_id, event_id, created_at, expires_at}`` or None.

        Unknown, expired and revoked tokens all return ``None``; use
        :meth:`status` only to choose a 404 vs 410 page.
        """
        with self._lock:
            record = self._record(token)
            if record is None or record['revoked'] or self._is_expired(record):
                return None
            return {
                'session_id': record['session_id'],
                'event_id': record['event_id'],
                'created_at': record['created_at'],
                'expires_at': record['expires_at'],
            }

    def status(self, token: str) -> str:
        """Classify a token without exposing session data.

        Returns ``active``, ``expired``, ``revoked`` or ``unknown``.
        """
        with self._lock:
            record = self._record(token)
            if record is None:
                return 'unknown'
            if record['revoked']:
                return 'revoked'
            if self._is_expired(record):
                return 'expired'
            return 'active'

    def revoke(self, token: str) -> None:
        """Revoke one token; unknown or malformed tokens are a no-op."""
        with self._lock:
            record = self._record(token)
            if record is None or record['revoked']:
                return
            tokens = dict(self._tokens)
            tokens[token] = dict(record, revoked=True)
            self._save(tokens)
            self._tokens = tokens

    def revoke_session(self, session_id: str) -> int:
        """Revoke every active token of a session; return how many were revoked."""
        with self._lock:
            tokens = copy.deepcopy(self._tokens)
            revoked = 0
            for record in tokens.values():
                if record['session_id'] == session_id and not record['revoked']:
                    record['revoked'] = True
                    revoked += 1
            if revoked:
                self._save(tokens)
                self._tokens = tokens
            return revoked

    def rotate(
        self,
        session_id: str,
        event_id: str,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ) -> str:
        """Revoke the session's previous tokens and issue a fresh one."""
        session_id = _validate_id(session_id, 'session_id')
        event_id = _validate_id(event_id, 'event_id')
        ttl_seconds = _validate_ttl(ttl_seconds)
        with self._lock:
            self.revoke_session(session_id)
            return self.create(session_id, event_id, ttl_seconds)
