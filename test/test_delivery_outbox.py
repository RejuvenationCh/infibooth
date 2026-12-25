"""Tests for libs/delivery.py — durable outbox, worker and provider adapters.

No real SMTP connection, HTTP upload or WhatsApp send happens: smtplib and
urllib are replaced with fakes and every time source is injected.
"""
import json
import socket
import threading
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone

import pytest

from libs import delivery
from libs.delivery import (
    CHANNELS,
    STATES,
    DeliveryError,
    DeliveryResult,
    DeliveryWorker,
    EmailAdapter,
    Outbox,
    PublicLink,
    WhatsAppHandoff,
)

SESSION_ID = 'a' * 32
EVENT_ID = 'e' * 32
OUTPUT = '/photos/session/outputs/collage.jpg'
RECIPIENT = 'guest@example.com'


class FakeClock:
    def __init__(self):
        self.now = datetime(2026, 10, 30, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now = self.now + timedelta(seconds=seconds)


class FakeAdapter:
    """Adapter double: returns/raises the configured outcomes in order."""

    def __init__(self, outcomes=None, available=True):
        self.outcomes = list(outcomes or [])
        self.calls = []
        self._available = available

    def available(self):
        return self._available

    def deliver(self, job):
        self.calls.append(dict(job))
        if not self.outcomes:
            return DeliveryResult('accepted')
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def make_outbox(tmp_path, clock=None, **kwargs):
    return Outbox(tmp_path / 'outbox.json', clock=clock or FakeClock(), **kwargs)


def delta_seconds(clock, outbox, job_id):
    job = outbox.get(job_id)
    assert job['next_attempt_at'] is not None
    return (datetime.fromisoformat(job['next_attempt_at']) - clock.now).total_seconds()


# ---------------------------------------------------------------------------
# Enqueue + durable storage
# ---------------------------------------------------------------------------

def test_enqueue_creates_durable_queued_job(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)

    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT, event_id=EVENT_ID)

    assert len(job['id']) == 32
    assert job['channel'] == 'email'
    assert job['session_id'] == SESSION_ID
    assert job['output_path'] == OUTPUT
    assert job['recipient'] == RECIPIENT
    assert job['event_id'] == EVENT_ID
    assert job['state'] == 'queued'
    assert job['attempts'] == 0
    assert job['permanent'] is False
    assert job['created_at'] == '2026-10-30T12:00:00+00:00'
    assert job['next_attempt_at'] == job['created_at']

    reloaded = Outbox(outbox.path, clock=clock)
    assert reloaded.get(job['id'])['state'] == 'queued'


def test_enqueue_is_idempotent_per_session_output_channel_recipient(tmp_path):
    outbox = make_outbox(tmp_path)

    first = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient='Guest@Example.com')
    second = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=' guest@example.com ')

    assert first['id'] == second['id']
    assert len(outbox.jobs()) == 1


def test_enqueue_creates_new_job_for_different_recipient(tmp_path):
    outbox = make_outbox(tmp_path)
    first = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient='one@example.com')
    second = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient='two@example.com')
    assert first['id'] != second['id']
    assert len(outbox.jobs()) == 2


def test_enqueue_creates_new_job_for_different_output(tmp_path):
    outbox = make_outbox(tmp_path)
    first = outbox.enqueue('email', SESSION_ID, '/a.jpg', recipient=RECIPIENT)
    second = outbox.enqueue('email', SESSION_ID, '/b.jpg', recipient=RECIPIENT)
    assert first['id'] != second['id']


def test_enqueue_creates_new_job_for_different_channel(tmp_path):
    outbox = make_outbox(tmp_path)
    first = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)
    second = outbox.enqueue('public_link', SESSION_ID, OUTPUT, session_token='t' * 24)
    assert first['id'] != second['id']


def test_enqueue_creates_new_job_for_different_session(tmp_path):
    outbox = make_outbox(tmp_path)
    first = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)
    second = outbox.enqueue('email', 'b' * 32, OUTPUT, recipient=RECIPIENT)
    assert first['id'] != second['id']


def test_enqueue_after_cancellation_creates_fresh_job(tmp_path):
    outbox = make_outbox(tmp_path)
    first = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)
    outbox.cancel(first['id'])

    second = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)

    assert second['id'] != first['id']
    assert outbox.get(first['id'])['state'] == 'cancelled'
    assert outbox.get(second['id'])['state'] == 'queued'


@pytest.mark.parametrize('channel', ['sms', '', None, 'EMAIL'])
def test_enqueue_rejects_unknown_channel(tmp_path, channel):
    outbox = make_outbox(tmp_path)
    with pytest.raises(ValueError):
        outbox.enqueue(channel, SESSION_ID, OUTPUT)


@pytest.mark.parametrize('session_id', ['', None, 123])
def test_enqueue_rejects_invalid_session_id(tmp_path, session_id):
    outbox = make_outbox(tmp_path)
    with pytest.raises(ValueError):
        outbox.enqueue('email', session_id, OUTPUT, recipient=RECIPIENT)


@pytest.mark.parametrize('output_path', ['', None, 123])
def test_enqueue_rejects_invalid_output_path(tmp_path, output_path):
    outbox = make_outbox(tmp_path)
    with pytest.raises(ValueError):
        outbox.enqueue('email', SESSION_ID, output_path, recipient=RECIPIENT)


@pytest.mark.parametrize('recipient', [None, '', '   '])
def test_enqueue_email_requires_recipient(tmp_path, recipient):
    outbox = make_outbox(tmp_path)
    with pytest.raises(ValueError):
        outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=recipient)


def test_enqueue_persists_link_payload_token_and_unicode_path(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    path = '/photos/Événement photos/collage.jpg'

    job = outbox.enqueue(
        'public_link',
        SESSION_ID,
        path,
        link='https://photos.example.com/s/' + 't' * 24,
        payload={'caption': 'é'},
        session_token='t' * 24,
        event_id=EVENT_ID,
    )

    reloaded = Outbox(outbox.path, clock=clock).get(job['id'])
    assert reloaded['output_path'] == path
    assert reloaded['link'] == 'https://photos.example.com/s/' + 't' * 24
    assert reloaded['payload'] == {'caption': 'é'}
    assert reloaded['session_token'] == 't' * 24


def test_failed_atomic_write_keeps_previous_outbox(tmp_path, monkeypatch):
    outbox = make_outbox(tmp_path)
    first = outbox.enqueue('email', SESSION_ID, '/a.jpg', recipient='a@example.com')

    def boom(*args, **kwargs):
        raise OSError('disk full')

    monkeypatch.setattr('libs.delivery.os.replace', boom)
    with pytest.raises(OSError):
        outbox.enqueue('email', SESSION_ID, '/b.jpg', recipient='b@example.com')

    reloaded = Outbox(outbox.path, clock=FakeClock())
    assert [job['id'] for job in reloaded.jobs()] == [first['id']]
    assert not list(tmp_path.glob('*.tmp'))


def test_corrupt_outbox_file_raises_value_error(tmp_path):
    path = tmp_path / 'outbox.json'
    path.write_text('{not valid json', encoding='utf-8')
    with pytest.raises(ValueError):
        Outbox(path)


def test_concurrent_enqueues_are_thread_safe(tmp_path):
    outbox = make_outbox(tmp_path)
    errors = []

    def worker(index):
        try:
            for item in range(5):
                outbox.enqueue(
                    'email',
                    f'{index:032x}',
                    f'/photos/{index}-{item}.jpg',
                    recipient=f'guest{index}-{item}@example.com',
                )
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(outbox.jobs()) == 40
    assert len(Outbox(outbox.path, clock=FakeClock()).jobs()) == 40


# ---------------------------------------------------------------------------
# Claiming, restart recovery and backoff
# ---------------------------------------------------------------------------

def test_claim_next_marks_job_attempting_and_increments_attempts(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)

    claimed = outbox.claim_next()

    assert claimed['id'] == job['id']
    assert claimed['state'] == 'attempting'
    assert claimed['attempts'] == 1
    stored = outbox.get(job['id'])
    assert stored['state'] == 'attempting'
    assert stored['next_attempt_at'] is None
    assert outbox.claim_next() is None


def test_claim_next_returns_none_when_outbox_is_empty(tmp_path):
    outbox = make_outbox(tmp_path)
    assert outbox.claim_next() is None


def test_claim_next_claims_jobs_in_creation_order(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    first = outbox.enqueue('email', SESSION_ID, '/a.jpg', recipient='a@example.com')
    clock.advance(1)
    outbox.enqueue('email', SESSION_ID, '/b.jpg', recipient='b@example.com')

    assert outbox.claim_next()['id'] == first['id']


def test_restart_keeps_queued_jobs_claimable(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)

    reloaded = Outbox(outbox.path, clock=clock)

    assert reloaded.claim_next()['id'] == job['id']


def test_restart_marks_in_flight_jobs_uncertain_without_blind_resend(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)
    outbox.claim_next()

    reloaded = Outbox(outbox.path, clock=clock)

    stored = reloaded.get(job['id'])
    assert stored['state'] == 'uncertain'
    assert 'restart' in stored['last_error'].lower()
    assert reloaded.claim_next() is None


def test_transient_failure_schedules_bounded_exponential_backoff(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock, max_attempts=5, base_delay=10.0, max_delay=25.0)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)

    expected_delays = [10.0, 20.0, 25.0, 25.0]
    for expected in expected_delays:
        outbox.claim_next()
        outbox.mark_failed(job['id'], 'temporary provider outage', permanent=False)
        assert delta_seconds(clock, outbox, job['id']) == expected
        clock.advance(expected)

    outbox.claim_next()
    outbox.mark_failed(job['id'], 'still down', permanent=False)
    stored = outbox.get(job['id'])
    assert stored['state'] == 'failed'
    assert stored['permanent'] is True
    assert stored['next_attempt_at'] is None
    assert stored['attempts'] == 5
    assert outbox.claim_next() is None


# ---------------------------------------------------------------------------
# Explicit state transitions
# ---------------------------------------------------------------------------

def test_mark_accepted_records_provider_reference(tmp_path):
    outbox = make_outbox(tmp_path)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)
    outbox.claim_next()

    outbox.mark_accepted(job['id'], provider_ref='smtp-accepted')

    stored = outbox.get(job['id'])
    assert stored['state'] == 'accepted'
    assert stored['provider_ref'] == 'smtp-accepted'
    assert stored['next_attempt_at'] is None


def test_duplicate_success_callbacks_are_idempotent(tmp_path):
    outbox = make_outbox(tmp_path)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)
    outbox.claim_next()

    outbox.mark_accepted(job['id'], provider_ref='ref-1')
    outbox.mark_accepted(job['id'], provider_ref='ref-1')
    outbox.mark_delivered(job['id'])
    outbox.mark_delivered(job['id'])

    stored = outbox.get(job['id'])
    assert stored['state'] == 'delivered'
    assert stored['provider_ref'] == 'ref-1'


def test_mark_failed_permanent_is_terminal(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)
    outbox.claim_next()

    outbox.mark_failed(job['id'], 'invalid recipient', permanent=True)

    stored = outbox.get(job['id'])
    assert stored['state'] == 'failed'
    assert stored['permanent'] is True
    assert stored['next_attempt_at'] is None
    clock.advance(86400)
    assert outbox.claim_next() is None


def test_mark_uncertain_never_auto_retries(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)
    outbox.claim_next()

    outbox.mark_uncertain(job['id'], 'provider timeout after send')

    stored = outbox.get(job['id'])
    assert stored['state'] == 'uncertain'
    assert stored['next_attempt_at'] is None
    clock.advance(86400)
    assert outbox.claim_next() is None


def test_cancel_prevents_delivery_and_is_idempotent(tmp_path):
    outbox = make_outbox(tmp_path)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)

    outbox.cancel(job['id'])
    outbox.cancel(job['id'])

    assert outbox.get(job['id'])['state'] == 'cancelled'
    assert outbox.claim_next() is None
    assert outbox.get(job['id'])['state'] == 'cancelled'


def test_cancel_delivered_job_is_rejected(tmp_path):
    outbox = make_outbox(tmp_path)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)
    outbox.claim_next()
    outbox.mark_delivered(job['id'])

    with pytest.raises(ValueError):
        outbox.cancel(job['id'])


def test_retry_only_allowed_for_failed_or_uncertain_jobs(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    queued = outbox.enqueue('email', SESSION_ID, '/a.jpg', recipient='a@example.com')
    with pytest.raises(ValueError):
        outbox.retry(queued['id'])

    delivered = outbox.enqueue('email', SESSION_ID, '/b.jpg', recipient='b@example.com')
    outbox.claim_next()
    outbox.mark_delivered(delivered['id'])
    with pytest.raises(ValueError):
        outbox.retry(delivered['id'])

    failed = outbox.enqueue('email', SESSION_ID, '/c.jpg', recipient='c@example.com')
    outbox.claim_next()
    outbox.mark_failed(failed['id'], 'down')
    outbox.retry(failed['id'])
    stored = outbox.get(failed['id'])
    assert stored['state'] == 'queued'
    assert stored['attempts'] == 0
    assert stored['retries'] == 1
    assert stored['last_error'] is None


def test_retry_uncertain_job_requeues_it(tmp_path):
    outbox = make_outbox(tmp_path)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)
    outbox.claim_next()
    outbox.mark_uncertain(job['id'], 'ambiguous timeout')

    outbox.retry(job['id'])

    assert outbox.get(job['id'])['state'] == 'queued'
    assert outbox.claim_next()['id'] == job['id']


def test_pending_lists_work_that_still_needs_attention(tmp_path):
    outbox = make_outbox(tmp_path)
    first = outbox.enqueue('email', SESSION_ID, '/a.jpg', recipient='a@example.com')
    second = outbox.enqueue('email', SESSION_ID, '/b.jpg', recipient='b@example.com')
    outbox.claim_next()

    assert {job['id'] for job in outbox.pending()} == {first['id'], second['id']}

    outbox.mark_delivered(first['id'])
    outbox.cancel(second['id'])

    assert outbox.pending() == []


def test_unknown_job_ids(tmp_path):
    outbox = make_outbox(tmp_path)
    assert outbox.get('0' * 32) is None
    with pytest.raises(KeyError):
        outbox.mark_delivered('0' * 32)


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------

def test_worker_marks_smtp_acceptance_as_accepted(tmp_path, monkeypatch):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    adapter = FakeAdapter([DeliveryResult('accepted')])
    worker = DeliveryWorker(outbox, {'email': adapter}, clock=clock)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)

    processed = worker.run_once()

    assert [item['id'] for item in processed] == [job['id']]
    assert outbox.get(job['id'])['state'] == 'accepted'
    assert adapter.calls[0]['recipient'] == RECIPIENT


def test_worker_marks_confirmed_delivery(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    adapter = FakeAdapter([DeliveryResult('delivered', provider_ref='upload-1')])
    worker = DeliveryWorker(outbox, {'public_link': adapter}, clock=clock)
    job = outbox.enqueue('public_link', SESSION_ID, OUTPUT, session_token='t' * 24)

    worker.run_once()

    stored = outbox.get(job['id'])
    assert stored['state'] == 'delivered'
    assert stored['provider_ref'] == 'upload-1'


def test_worker_missing_adapter_fails_honestly(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    worker = DeliveryWorker(outbox, {}, clock=clock)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)

    worker.run_once()

    stored = outbox.get(job['id'])
    assert stored['state'] == 'failed'
    assert stored['permanent'] is True
    assert 'adapter' in stored['last_error'].lower()


def test_worker_unconfigured_provider_never_fakes_success(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    adapter = FakeAdapter(available=False)
    worker = DeliveryWorker(outbox, {'email': adapter}, clock=clock)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)

    worker.run_once()

    stored = outbox.get(job['id'])
    assert stored['state'] == 'failed'
    assert stored['permanent'] is True
    assert 'not configured' in stored['last_error'].lower()
    assert adapter.calls == []


def test_worker_offline_then_online_retries_after_backoff(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    adapter = FakeAdapter([DeliveryError('network unreachable'), DeliveryResult('accepted')])
    worker = DeliveryWorker(outbox, {'email': adapter}, clock=clock)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)

    worker.run_once()
    assert outbox.get(job['id'])['state'] == 'failed'
    assert len(adapter.calls) == 1

    clock.advance(5)
    worker.run_once()

    assert outbox.get(job['id'])['state'] == 'accepted'
    assert len(adapter.calls) == 2


def test_worker_does_not_resend_after_ambiguous_timeout(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    adapter = FakeAdapter([DeliveryError('provider timed out after send', uncertain=True)])
    worker = DeliveryWorker(outbox, {'email': adapter}, clock=clock)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)

    worker.run_once()
    assert outbox.get(job['id'])['state'] == 'uncertain'

    clock.advance(86400)
    worker.run_once()
    assert len(adapter.calls) == 1

    outbox.retry(job['id'])
    adapter.outcomes.append(DeliveryResult('accepted'))
    worker.run_once()
    assert outbox.get(job['id'])['state'] == 'accepted'
    assert len(adapter.calls) == 2


def test_worker_respects_provider_rate_limit_backoff(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    adapter = FakeAdapter(
        [DeliveryError('429 too many requests', permanent=False), DeliveryResult('accepted')]
    )
    worker = DeliveryWorker(outbox, {'email': adapter}, clock=clock)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)

    worker.run_once()
    clock.advance(4.9)
    worker.run_once()
    assert len(adapter.calls) == 1

    clock.advance(0.2)
    worker.run_once()
    assert len(adapter.calls) == 2
    assert outbox.get(job['id'])['state'] == 'accepted'


def test_worker_gives_up_after_max_attempts(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock, max_attempts=3)
    adapter = FakeAdapter([DeliveryError('offline') for _ in range(10)])
    worker = DeliveryWorker(outbox, {'email': adapter}, clock=clock)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)

    for _ in range(10):
        worker.run_once()
        clock.advance(3600)

    stored = outbox.get(job['id'])
    assert stored['state'] == 'failed'
    assert stored['permanent'] is True
    assert stored['attempts'] == 3
    assert len(adapter.calls) == 3


def test_worker_unexpected_exception_is_transient_not_fatal(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)

    class ExplodingAdapter(FakeAdapter):
        def deliver(self, job):
            raise RuntimeError('unexpected adapter bug')

    worker = DeliveryWorker(outbox, {'email': ExplodingAdapter()}, clock=clock)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)

    worker.run_once()

    stored = outbox.get(job['id'])
    assert stored['state'] == 'failed'
    assert stored['permanent'] is False
    assert 'unexpected adapter bug' in stored['last_error']


def test_worker_start_and_stop(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    adapter = FakeAdapter([DeliveryResult('accepted')])
    outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)
    entered = threading.Event()

    def fake_sleep(interval):
        entered.set()
        worker._stop_event.wait(1.0)

    worker = DeliveryWorker(outbox, {'email': adapter}, interval=0.01, clock=clock, sleep=fake_sleep)
    worker.start()
    try:
        assert entered.wait(2.0)
        assert worker.running is True
        assert len(adapter.calls) == 1
    finally:
        worker.stop()

    assert worker.running is False


def test_failed_delivery_keeps_photo_and_queue_across_restart(tmp_path):
    clock = FakeClock()
    output = tmp_path / 'collage.jpg'
    output.write_bytes(b'original-photo-bytes')
    outbox = make_outbox(tmp_path, clock)
    adapter = FakeAdapter([DeliveryError('smtp down')])
    worker = DeliveryWorker(outbox, {'email': adapter}, clock=clock)
    job = outbox.enqueue('email', SESSION_ID, str(output), recipient=RECIPIENT)

    worker.run_once()

    assert output.read_bytes() == b'original-photo-bytes'
    reloaded = Outbox(outbox.path, clock=clock)
    stored = reloaded.get(job['id'])
    assert stored['state'] == 'failed'
    assert stored['last_error'] == 'smtp down'
    assert output.read_bytes() == b'original-photo-bytes'


# ---------------------------------------------------------------------------
# Email adapter (stdlib smtplib, fully mocked)
# ---------------------------------------------------------------------------

class FakeSMTP:
    instances = []

    def __init__(self, host, port=0, timeout=None, **kwargs):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.ehlo_calls = 0
        self.starttls_called = False
        self.login_args = None
        self.messages = []
        self.quit_called = False
        FakeSMTP.instances.append(self)

    def ehlo(self):
        self.ehlo_calls += 1

    def starttls(self, context=None):
        self.starttls_called = True

    def login(self, user, password):
        self.login_args = (user, password)

    def send_message(self, message):
        self.messages.append(message)
        return {}

    def quit(self):
        self.quit_called = True


class TimeoutSMTP(FakeSMTP):
    def send_message(self, message):
        raise socket.timeout('timed out')


class RefusedSMTP(FakeSMTP):
    def send_message(self, message):
        raise delivery.smtplib.SMTPRecipientsRefused({'guest@example.com': (550, b'no such user')})


class DownSMTP:
    def __init__(self, *args, **kwargs):
        raise ConnectionRefusedError('connection refused')


class NeverCalledSMTP:
    def __init__(self, *args, **kwargs):
        raise AssertionError('SMTP must not be contacted when email is unconfigured')


def email_settings(**overrides):
    settings = {
        'host': 'smtp.example.com',
        'port': 587,
        'user': 'booth',
        'password_env': 'BOOTH_SMTP_PASSWORD',
        'from_address': 'booth@example.com',
        'use_tls': True,
        'subject': 'Your InfiBooth photo',
        'timeout': 5.0,
    }
    settings.update(overrides)
    return settings


def email_job(output_path, **overrides):
    job = {
        'id': '1' * 32,
        'channel': 'email',
        'session_id': SESSION_ID,
        'output_path': str(output_path),
        'recipient': RECIPIENT,
        'link': None,
        'payload': None,
    }
    job.update(overrides)
    return job


@pytest.mark.parametrize(
    'settings',
    [
        {},
        {'host': 'smtp.example.com'},
        {'from_address': 'booth@example.com'},
        {'host': 'smtp.example.com', 'from_address': 'booth@example.com', 'user': 'booth'},
    ],
)
def test_email_adapter_unconfigured_is_not_available(settings, monkeypatch):
    monkeypatch.delenv('BOOTH_SMTP_PASSWORD', raising=False)
    assert EmailAdapter(settings).available() is False


def test_email_adapter_never_fakes_success_when_unconfigured(tmp_path, monkeypatch):
    monkeypatch.setattr(delivery.smtplib, 'SMTP', NeverCalledSMTP)
    output = tmp_path / 'collage.jpg'
    output.write_bytes(b'jpeg')

    with pytest.raises(DeliveryError) as excinfo:
        EmailAdapter({}).deliver(email_job(output))

    assert excinfo.value.permanent is True
    assert 'not configured' in str(excinfo.value).lower()


def test_email_adapter_sends_rendered_output_as_attachment(tmp_path, monkeypatch):
    FakeSMTP.instances.clear()
    monkeypatch.setenv('BOOTH_SMTP_PASSWORD', 's3cret-value')
    monkeypatch.setattr(delivery.smtplib, 'SMTP', FakeSMTP)
    output = tmp_path / 'collage.jpg'
    output.write_bytes(b'jpeg-bytes')
    adapter = EmailAdapter(email_settings())

    result = adapter.deliver(email_job(output))

    assert result.state == 'accepted'
    smtp = FakeSMTP.instances[-1]
    assert (smtp.host, smtp.port) == ('smtp.example.com', 587)
    assert smtp.starttls_called is True
    assert smtp.login_args == ('booth', 's3cret-value')
    assert smtp.quit_called is True
    message = smtp.messages[0]
    assert message['To'] == RECIPIENT
    assert message['From'] == 'booth@example.com'
    assert message['Subject'] == 'Your InfiBooth photo'
    attachments = [part for part in message.walk() if part.get_filename()]
    assert len(attachments) == 1
    assert attachments[0].get_filename() == 'collage.jpg'
    assert attachments[0].get_payload(decode=True) == b'jpeg-bytes'


def test_email_adapter_requires_existing_photo(tmp_path, monkeypatch):
    monkeypatch.setenv('BOOTH_SMTP_PASSWORD', 's3cret-value')
    monkeypatch.setattr(delivery.smtplib, 'SMTP', FakeSMTP)
    adapter = EmailAdapter(email_settings())

    with pytest.raises(DeliveryError) as excinfo:
        adapter.deliver(email_job(tmp_path / 'missing.jpg'))

    assert excinfo.value.permanent is True


def test_email_adapter_timeout_is_uncertain(tmp_path, monkeypatch):
    monkeypatch.setenv('BOOTH_SMTP_PASSWORD', 's3cret-value')
    monkeypatch.setattr(delivery.smtplib, 'SMTP', TimeoutSMTP)
    output = tmp_path / 'collage.jpg'
    output.write_bytes(b'jpeg')

    with pytest.raises(DeliveryError) as excinfo:
        EmailAdapter(email_settings()).deliver(email_job(output))

    assert excinfo.value.uncertain is True


def test_email_adapter_recipient_refusal_is_permanent(tmp_path, monkeypatch):
    monkeypatch.setenv('BOOTH_SMTP_PASSWORD', 's3cret-value')
    monkeypatch.setattr(delivery.smtplib, 'SMTP', RefusedSMTP)
    output = tmp_path / 'collage.jpg'
    output.write_bytes(b'jpeg')

    with pytest.raises(DeliveryError) as excinfo:
        EmailAdapter(email_settings()).deliver(email_job(output))

    assert excinfo.value.permanent is True


def test_email_adapter_connection_failure_is_transient(tmp_path, monkeypatch):
    monkeypatch.setenv('BOOTH_SMTP_PASSWORD', 's3cret-value')
    monkeypatch.setattr(delivery.smtplib, 'SMTP', DownSMTP)
    output = tmp_path / 'collage.jpg'
    output.write_bytes(b'jpeg')

    with pytest.raises(DeliveryError) as excinfo:
        EmailAdapter(email_settings()).deliver(email_job(output))

    assert excinfo.value.permanent is False
    assert excinfo.value.uncertain is False


def test_email_password_is_never_persisted_in_the_outbox(tmp_path, monkeypatch):
    monkeypatch.setenv('BOOTH_SMTP_PASSWORD', 'super-secret-password-value')
    monkeypatch.setattr(delivery.smtplib, 'SMTP', DownSMTP)
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    adapter = EmailAdapter(email_settings())
    worker = DeliveryWorker(outbox, {'email': adapter}, clock=clock)
    output = tmp_path / 'collage.jpg'
    output.write_bytes(b'jpeg')
    outbox.enqueue('email', SESSION_ID, str(output), recipient=RECIPIENT)

    worker.run_once()

    stored_text = outbox.path.read_text(encoding='utf-8')
    assert 'super-secret-password-value' not in stored_text
    for job in outbox.jobs():
        assert all('password' not in key.lower() for key in job)


# ---------------------------------------------------------------------------
# Public link adapter (optional urllib PUT upload, fully mocked)
# ---------------------------------------------------------------------------

class FakeResponse:
    def __init__(self, status=200):
        self.status = status

    def getcode(self):
        return self.status

    def read(self):
        return b''

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def install_fake_urlopen(monkeypatch, response=None, error=None):
    calls = []

    def fake_urlopen(request, timeout=None):
        calls.append((request, timeout))
        if error is not None:
            raise error
        return response or FakeResponse(201)

    monkeypatch.setattr(delivery.urllib.request, 'urlopen', fake_urlopen)
    return calls


def request_header(request, name):
    for key, value in request.header_items():
        if key.lower() == name.lower():
            return value
    return None


def public_link_settings(**overrides):
    settings = {
        'base_url': 'https://photos.example.com/booth',
        'upload_url': 'https://upload.example.com/photos',
        'upload_token_env': 'BOOTH_UPLOAD_TOKEN',
        'timeout': 5.0,
    }
    settings.update(overrides)
    return settings


def test_public_link_unavailable_without_base_url(monkeypatch):
    monkeypatch.setattr(delivery.urllib.request, 'urlopen', NeverCalledSMTP)
    assert PublicLink({}).available() is False
    assert PublicLink({'base_url': 'ftp://bad'}).available() is False


def test_public_link_builds_token_scoped_url():
    link = PublicLink(public_link_settings()).build_link('t' * 24)
    assert link == 'https://photos.example.com/booth/s/' + 't' * 24


def test_public_link_without_upload_reports_link_accepted(tmp_path, monkeypatch):
    calls = install_fake_urlopen(monkeypatch)
    adapter = PublicLink(public_link_settings(upload_url=''))
    output = tmp_path / 'collage.jpg'
    output.write_bytes(b'jpeg')
    job = email_job(output, channel='public_link', session_token='t' * 24, recipient=None)

    result = adapter.deliver(job)

    assert result.state == 'accepted'
    assert result.provider_ref == 'https://photos.example.com/booth/s/' + 't' * 24
    assert calls == []


def test_public_link_upload_puts_photo_with_env_token(tmp_path, monkeypatch):
    monkeypatch.setenv('BOOTH_UPLOAD_TOKEN', 'upload-secret')
    calls = install_fake_urlopen(monkeypatch, FakeResponse(201))
    output = tmp_path / 'collage.jpg'
    output.write_bytes(b'jpeg-bytes')
    adapter = PublicLink(public_link_settings())
    job = email_job(output, channel='public_link', session_token='t' * 24, recipient=None)

    result = adapter.deliver(job)

    assert result.state == 'delivered'
    request, timeout = calls[0]
    assert request.get_method() == 'PUT'
    assert request.full_url == 'https://upload.example.com/photos'
    assert request.data == b'jpeg-bytes'
    assert request_header(request, 'Authorization') == 'Bearer upload-secret'
    assert request_header(request, 'X-Photo-Filename') == 'collage.jpg'
    assert timeout == 5.0
    assert output.read_bytes() == b'jpeg-bytes'


def test_upload_accepted_is_not_delivered(tmp_path, monkeypatch):
    monkeypatch.setenv('BOOTH_UPLOAD_TOKEN', 'upload-secret')
    install_fake_urlopen(monkeypatch, response=FakeResponse(202))
    output = tmp_path / 'collage.jpg'
    output.write_bytes(b'jpeg')
    result = PublicLink(public_link_settings()).deliver(
        email_job(output, channel='public_link', session_token='t' * 24))
    assert result.state == 'accepted'


def test_public_link_upload_requires_token_from_env(tmp_path, monkeypatch):
    monkeypatch.delenv('BOOTH_UPLOAD_TOKEN', raising=False)
    calls = install_fake_urlopen(monkeypatch)
    output = tmp_path / 'collage.jpg'
    output.write_bytes(b'jpeg')

    with pytest.raises(DeliveryError) as excinfo:
        PublicLink(public_link_settings()).deliver(
            email_job(output, channel='public_link', session_token='t' * 24)
        )

    assert excinfo.value.permanent is True
    assert calls == []


@pytest.mark.parametrize(
    ('error', 'permanent', 'uncertain'),
    [
        (urllib.error.HTTPError('https://upload.example.com/photos', 404, 'not found', {}, None), True, False),
        (urllib.error.HTTPError('https://upload.example.com/photos', 429, 'rate limited', {}, None), False, False),
        (urllib.error.HTTPError('https://upload.example.com/photos', 503, 'unavailable', {}, None), False, False),
        (urllib.error.URLError(TimeoutError('timed out')), False, True),
        (TimeoutError('timed out'), False, True),
        (ConnectionResetError('reset after send'), False, True),
        (urllib.error.URLError(ConnectionRefusedError('refused')), False, False),
    ],
)
def test_public_link_upload_error_classification(tmp_path, monkeypatch, error, permanent, uncertain):
    monkeypatch.setenv('BOOTH_UPLOAD_TOKEN', 'upload-secret')
    install_fake_urlopen(monkeypatch, error=error)
    output = tmp_path / 'collage.jpg'
    output.write_bytes(b'jpeg')

    with pytest.raises(DeliveryError) as excinfo:
        PublicLink(public_link_settings()).deliver(
            email_job(output, channel='public_link', session_token='t' * 24)
        )

    assert excinfo.value.permanent is permanent
    assert excinfo.value.uncertain is uncertain


def test_public_link_upload_invalid_url_is_permanent(tmp_path, monkeypatch):
    monkeypatch.setenv('BOOTH_UPLOAD_TOKEN', 'upload-secret')
    calls = install_fake_urlopen(monkeypatch)
    output = tmp_path / 'collage.jpg'
    output.write_bytes(b'jpeg')

    with pytest.raises(DeliveryError) as excinfo:
        PublicLink(public_link_settings(upload_url='not-a-url')).deliver(
            email_job(output, channel='public_link', session_token='t' * 24)
        )

    assert excinfo.value.permanent is True
    assert calls == []


# ---------------------------------------------------------------------------
# WhatsApp handoff (guest-initiated only, never a delivery claim)
# ---------------------------------------------------------------------------

def test_whatsapp_handoff_builds_encoded_wa_me_url():
    handoff = WhatsAppHandoff(enabled=True)
    link = 'https://photos.example.com/booth/s/' + 't' * 24

    url = handoff.build_url(link)

    assert url.startswith('https://wa.me/?text=')
    assert urllib.parse.quote(link, safe='') in url


def test_whatsapp_handoff_appends_link_to_message():
    handoff = WhatsAppHandoff(enabled=True)
    link = 'https://photos.example.com/s/token'

    url = handoff.build_url(link, message='Here is your photo!')

    text = urllib.parse.unquote(url.split('text=', 1)[1])
    assert 'Here is your photo!' in text
    assert link in text


def test_whatsapp_handoff_disabled_is_unavailable():
    handoff = WhatsAppHandoff(enabled=False)
    assert handoff.available() is False
    with pytest.raises(DeliveryError):
        handoff.build_url('https://photos.example.com/s/token')


def test_whatsapp_handoff_never_claims_delivery(tmp_path):
    assert not hasattr(WhatsAppHandoff(enabled=True), 'deliver')
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    worker = DeliveryWorker(outbox, {'whatsapp': WhatsAppHandoff(enabled=True)}, clock=clock)
    job = outbox.enqueue(
        'whatsapp', SESSION_ID, OUTPUT, link='https://photos.example.com/s/token'
    )

    worker.run_once()

    stored = outbox.get(job['id'])
    assert stored['state'] == 'failed'
    assert stored['permanent'] is True
    assert 'handoff' in stored['last_error'].lower()
    assert stored['state'] not in ('accepted', 'delivered')


# ---------------------------------------------------------------------------
# Adapter factory used by the application integration (Lead contract)
# ---------------------------------------------------------------------------

def test_build_adapters_returns_all_channels_with_honest_availability(monkeypatch):
    monkeypatch.setenv('BOOTH_SMTP_PASSWORD', 's3cret')
    adapters = delivery.build_adapters(
        email_settings={
            'enabled': True,
            'host': 'smtp.example.com',
            'port': 587,
            'user': 'booth',
            'password_env': 'BOOTH_SMTP_PASSWORD',
            'from_address': 'booth@example.com',
        },
        public_base_url='https://photos.example.com/booth',
        public_upload_settings={'upload_url': 'https://upload.example.com/photos', 'token_env': 'BOOTH_UPLOAD_TOKEN'},
        whatsapp_enabled=True,
        email_enabled=True,
    )

    assert set(adapters) == {'email', 'whatsapp', 'public_link', 'gdrive'}
    assert adapters['email'].available() is True
    assert adapters['whatsapp'].available() is True
    assert adapters['public_link'].available() is True
    assert isinstance(adapters['email'], EmailAdapter)
    assert isinstance(adapters['whatsapp'], WhatsAppHandoff)
    assert isinstance(adapters['public_link'], PublicLink)


def test_build_adapters_unconfigured_channels_are_unavailable():
    adapters = delivery.build_adapters(
        email_settings={},
        public_base_url=None,
        public_upload_settings={},
        whatsapp_enabled=False,
        email_enabled=False,
    )

    assert adapters['email'].available() is False
    assert adapters['whatsapp'].available() is False
    assert adapters['public_link'].available() is False


def test_build_adapters_email_disabled_overrides_configured_settings(monkeypatch):
    monkeypatch.setenv('BOOTH_SMTP_PASSWORD', 's3cret')
    adapters = delivery.build_adapters(
        email_settings={
            'enabled': False,
            'host': 'smtp.example.com',
            'port': 587,
            'user': 'booth',
            'password_env': 'BOOTH_SMTP_PASSWORD',
            'from_address': 'booth@example.com',
        },
        public_base_url=None,
        public_upload_settings={},
        whatsapp_enabled=True,
        email_enabled=False,
    )
    assert adapters['email'].available() is False


def test_build_adapters_worker_reports_unconfigured_email_honestly(tmp_path):
    clock = FakeClock()
    outbox = make_outbox(tmp_path, clock)
    adapters = delivery.build_adapters(
        email_settings={},
        public_base_url=None,
        public_upload_settings={},
        whatsapp_enabled=True,
        email_enabled=True,
    )
    worker = DeliveryWorker(outbox, adapters, clock=clock)
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)

    worker.run_once()

    stored = outbox.get(job['id'])
    assert stored['state'] == 'failed'
    assert stored['permanent'] is True
    assert 'not configured' in stored['last_error'].lower()


def test_outbox_accepts_absolute_path_to_missing_file(tmp_path):
    path = tmp_path / 'nested' / 'outbox.json'
    assert not path.exists()
    outbox = Outbox(path, clock=FakeClock())
    job = outbox.enqueue('email', SESSION_ID, OUTPUT, recipient=RECIPIENT)
    assert path.is_file()
    assert Outbox(path, clock=FakeClock()).get(job['id'])['id'] == job['id']


def test_contract_constants_are_exact():
    assert CHANNELS == ('email', 'whatsapp', 'public_link', 'gdrive')
    assert STATES == (
        'queued',
        'attempting',
        'accepted',
        'delivered',
        'failed',
        'uncertain',
        'cancelled',
    )
