"""Tests for libs/guest_access.py — opaque session-scoped guest tokens."""
import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from libs.guest_access import GuestAccessStore

SESSION_A = 'a' * 32
SESSION_B = 'b' * 32
EVENT_A = '1' * 32
EVENT_B = '2' * 32


class FakeClock:
    def __init__(self):
        self.now = datetime(2026, 10, 30, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now = self.now + timedelta(seconds=seconds)


def make_store(tmp_path, clock=None):
    return GuestAccessStore(tmp_path / 'guest_access.json', clock=clock)


def test_create_returns_opaque_token_and_resolve_returns_scope(tmp_path):
    clock = FakeClock()
    store = make_store(tmp_path, clock)

    token = store.create(SESSION_A, EVENT_A, ttl_seconds=3600)
    record = store.resolve(token)

    assert isinstance(token, str)
    assert 16 <= len(token) <= 64
    assert record is not None
    assert record['session_id'] == SESSION_A
    assert record['event_id'] == EVENT_A
    assert record['expires_at'] == '2026-10-30T13:00:00+00:00'
    assert record['created_at'] == '2026-10-30T12:00:00+00:00'


def test_tokens_are_unique_per_session(tmp_path):
    store = make_store(tmp_path)
    tokens = {store.create(SESSION_A, EVENT_A) for _ in range(20)}
    assert len(tokens) == 20


def test_resolve_unknown_token_returns_none(tmp_path):
    store = make_store(tmp_path)
    assert store.resolve('z' * 24) is None


@pytest.mark.parametrize(
    'token',
    [None, '', 'short', 'x' * 65, '../' + 'a' * 20, 'abc/def', 'abc def', 123],
)
def test_resolve_malformed_token_returns_none(tmp_path, token):
    store = make_store(tmp_path)
    assert store.resolve(token) is None
    assert store.status(token) == 'unknown'


def test_token_expires_after_ttl(tmp_path):
    clock = FakeClock()
    store = make_store(tmp_path, clock)
    token = store.create(SESSION_A, EVENT_A, ttl_seconds=60)

    clock.advance(59)
    assert store.resolve(token) is not None

    clock.advance(1)
    assert store.resolve(token) is None
    assert store.status(token) == 'expired'


def test_status_reports_active_revoked_expired_and_unknown(tmp_path):
    clock = FakeClock()
    store = make_store(tmp_path, clock)
    active = store.create(SESSION_A, EVENT_A, ttl_seconds=60)
    revoked = store.create(SESSION_B, EVENT_B, ttl_seconds=60)
    expired = store.create('c' * 32, EVENT_A, ttl_seconds=10)

    store.revoke(revoked)
    clock.advance(11)

    assert store.status(active) == 'active'
    assert store.status(revoked) == 'revoked'
    assert store.status(expired) == 'expired'
    assert store.status('z' * 24) == 'unknown'


def test_revoke_invalidates_token_and_is_idempotent(tmp_path):
    store = make_store(tmp_path)
    token = store.create(SESSION_A, EVENT_A)

    store.revoke(token)
    store.revoke(token)
    store.revoke('unknown-token-but-valid-format')
    store.revoke('../traversal')

    assert store.resolve(token) is None
    assert store.status(token) == 'revoked'


def test_revoke_session_revokes_only_that_session(tmp_path):
    store = make_store(tmp_path)
    first = store.create(SESSION_A, EVENT_A)
    second = store.create(SESSION_A, EVENT_A)
    other = store.create(SESSION_B, EVENT_B)

    assert store.revoke_session(SESSION_A) == 2
    assert store.resolve(first) is None
    assert store.resolve(second) is None
    assert store.resolve(other) is not None
    assert store.revoke_session(SESSION_A) == 0


def test_rotate_revokes_old_token_and_issues_new_one(tmp_path):
    store = make_store(tmp_path)
    old = store.create(SESSION_A, EVENT_A)

    new = store.rotate(SESSION_A, EVENT_A)

    assert new != old
    assert store.resolve(old) is None
    assert store.status(old) == 'revoked'
    record = store.resolve(new)
    assert record is not None
    assert record['session_id'] == SESSION_A


def test_rotate_does_not_affect_other_sessions(tmp_path):
    store = make_store(tmp_path)
    other = store.create(SESSION_B, EVENT_B)

    store.rotate(SESSION_A, EVENT_A)

    assert store.resolve(other) is not None


def test_tokens_survive_store_restart(tmp_path):
    path = tmp_path / 'guest_access.json'
    first = GuestAccessStore(path)
    token = first.create(SESSION_A, EVENT_A)

    reloaded = GuestAccessStore(path)

    assert reloaded.resolve(token)['session_id'] == SESSION_A
    payload = json.loads(path.read_text(encoding='utf-8'))
    assert payload['schema_version'] == 1
    assert token in payload['tokens']


def test_cross_session_isolation(tmp_path):
    store = make_store(tmp_path)
    token_a = store.create(SESSION_A, EVENT_A)
    token_b = store.create(SESSION_B, EVENT_B)

    assert store.resolve(token_a)['session_id'] == SESSION_A
    assert store.resolve(token_b)['session_id'] == SESSION_B


def test_resolve_returns_a_copy_not_internal_state(tmp_path):
    store = make_store(tmp_path)
    token = store.create(SESSION_A, EVENT_A)

    record = store.resolve(token)
    record['session_id'] = 'hacked'

    assert store.resolve(token)['session_id'] == SESSION_A


@pytest.mark.parametrize('session_id', ['', '../etc/passwd', 'a/b', 'a\\b', 'x' * 65, None, 123])
def test_create_rejects_invalid_session_ids(tmp_path, session_id):
    store = make_store(tmp_path)
    with pytest.raises(ValueError):
        store.create(session_id, EVENT_A)


@pytest.mark.parametrize('event_id', ['', '../event', 'a/b', 'x' * 65, None])
def test_create_rejects_invalid_event_ids(tmp_path, event_id):
    store = make_store(tmp_path)
    with pytest.raises(ValueError):
        store.create(SESSION_A, event_id)


@pytest.mark.parametrize('ttl', [0, -1, '3600', None, 1.5])
def test_create_rejects_invalid_ttl(tmp_path, ttl):
    store = make_store(tmp_path)
    with pytest.raises(ValueError):
        store.create(SESSION_A, EVENT_A, ttl_seconds=ttl)


def test_failed_atomic_write_keeps_previous_tokens(tmp_path, monkeypatch):
    path = tmp_path / 'guest_access.json'
    store = GuestAccessStore(path)
    token = store.create(SESSION_A, EVENT_A)

    def boom(*args, **kwargs):
        raise OSError('disk full')

    monkeypatch.setattr('libs.guest_access.os.replace', boom)
    with pytest.raises(OSError):
        store.create(SESSION_B, EVENT_B)

    # In-memory state and on-disk state both keep the previous token only.
    assert store.resolve(token) is not None
    reloaded = GuestAccessStore(path)
    assert reloaded.resolve(token) is not None
    assert not list(tmp_path.glob('*.tmp'))


def test_corrupt_store_file_raises_value_error(tmp_path):
    path = tmp_path / 'guest_access.json'
    path.write_text('{not valid json', encoding='utf-8')

    with pytest.raises(ValueError):
        GuestAccessStore(path)


def test_missing_store_file_is_created_on_first_write(tmp_path):
    path = tmp_path / 'nested' / 'guest_access.json'
    store = GuestAccessStore(path)

    token = store.create(SESSION_A, EVENT_A)

    assert path.is_file()
    assert store.resolve(token) is not None


def test_store_is_thread_safe(tmp_path):
    path = tmp_path / 'guest_access.json'
    store = GuestAccessStore(path)
    tokens = []
    errors = []
    lock = threading.Lock()

    def worker(index):
        try:
            local = [store.create(f'{index:032x}', f'{index:032x}') for _ in range(5)]
            with lock:
                tokens.extend(local)
        except Exception as exc:  # pragma: no cover - failure is reported below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(tokens) == 40
    assert len(set(tokens)) == 40

    reloaded = GuestAccessStore(path)
    assert all(reloaded.resolve(token) is not None for token in tokens)
