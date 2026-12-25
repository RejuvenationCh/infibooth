"""Durable delivery outbox, worker and provider adapters for guest sharing.

The outbox is a single atomically-written JSON file keyed by
``session_id + output + channel + recipient`` so duplicate guest requests never
create duplicate sends. Jobs survive restarts; a job interrupted mid-attempt is
recovered as ``uncertain`` and is never blindly resent. Only an explicit
operator ``retry()`` moves failed/uncertain jobs back to the queue.

No provider is contacted at import time. Tests and the application inject
``smtplib``/``urllib`` fakes; secrets are read from environment variables at
send time and are never stored in the outbox or written to logs.
"""

from __future__ import annotations

import copy
import json
import logging
import mimetypes
import os
import smtplib
import socket
import ssl
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

from libs.sharing import session_share_url, validate_base_url

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
CHANNELS = ('email', 'whatsapp', 'public_link', 'gdrive')
STATES = ('queued', 'attempting', 'accepted', 'delivered', 'failed', 'uncertain', 'cancelled')

DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_BASE_DELAY = 5.0
DEFAULT_MAX_DELAY = 300.0
DEFAULT_WORKER_INTERVAL = 5.0

DEFAULT_EMAIL_SUBJECT = 'Your InfiBooth photo'
DEFAULT_EMAIL_BODY = 'Thank you for visiting InfiBooth!\n\nYour photo is attached.'
DEFAULT_WHATSAPP_MESSAGE = 'Here is your InfiBooth photo:'


# ---------------------------------------------------------------------------
# Time helpers (injectable clock keeps tests deterministic)
# ---------------------------------------------------------------------------

def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime | None) -> datetime:
    if value is None:
        return _utcnow()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, timezone.utc)
    if not isinstance(value, datetime):
        raise ValueError('clock must return a datetime or epoch seconds')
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


def _setting(settings, key, default=None):
    if settings is None:
        return default
    if isinstance(settings, Mapping) or hasattr(settings, 'get'):
        try:
            return settings.get(key, default)
        except TypeError:
            return default
    return getattr(settings, key, default)


def _setting_text(settings, key, default=''):
    value = _setting(settings, key, default)
    if value is None:
        return default
    return str(value).strip()


# ---------------------------------------------------------------------------
# Adapter contract
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DeliveryResult:
    """Adapter outcome: ``accepted`` by a provider or ``delivered``/confirmed."""

    state: str = 'accepted'
    provider_ref: str | None = None


class DeliveryError(Exception):
    """Provider failure with an honest retry classification."""

    def __init__(self, message, *, permanent=False, uncertain=False):
        super().__init__(message)
        self.permanent = bool(permanent)
        self.uncertain = bool(uncertain)


# ---------------------------------------------------------------------------
# Durable outbox
# ---------------------------------------------------------------------------

class Outbox:
    """Restart-safe, thread-safe JSON delivery queue."""

    def __init__(
        self,
        path: str | Path,
        *,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        base_delay: float = DEFAULT_BASE_DELAY,
        max_delay: float = DEFAULT_MAX_DELAY,
        clock=None,
    ):
        self.path = Path(path)
        self.max_attempts = max(1, int(max_attempts))
        self.base_delay = max(0.0, float(base_delay))
        self.max_delay = max(self.base_delay, float(max_delay))
        self._clock = clock or _utcnow
        self._lock = threading.RLock()
        self._jobs: list[dict] = []
        self._load()

    # -- persistence --------------------------------------------------------

    def _load(self) -> None:
        if not self.path.exists():
            self._jobs = []
            return
        try:
            payload = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise ValueError(f'cannot read delivery outbox {self.path}: {exc}') from exc
        if not isinstance(payload, dict) or not isinstance(payload.get('jobs'), list):
            raise ValueError('delivery outbox has an invalid structure')
        version = payload.get('schema_version', SCHEMA_VERSION)
        if version != SCHEMA_VERSION:
            raise ValueError(f'unsupported delivery outbox version: {version!r}')

        jobs = []
        for raw_job in payload['jobs']:
            if not isinstance(raw_job, dict):
                raise ValueError('delivery outbox contains an invalid job')
            for required in ('id', 'channel', 'session_id', 'output_path', 'state'):
                if required not in raw_job:
                    raise ValueError(f'delivery outbox job is missing {required!r}')
            if raw_job['channel'] not in CHANNELS or raw_job['state'] not in STATES:
                raise ValueError('delivery outbox contains an unknown channel or state')
            job = dict(raw_job)
            job.setdefault('recipient', None)
            job.setdefault('link', None)
            job.setdefault('payload', None)
            job.setdefault('session_token', None)
            job.setdefault('event_id', None)
            job.setdefault('attempts', 0)
            job.setdefault('retries', 0)
            job.setdefault('permanent', False)
            job.setdefault('provider_ref', None)
            job.setdefault('last_error', None)
            job.setdefault('next_attempt_at', None)
            jobs.append(job)

        recovered = False
        for job in jobs:
            if job['state'] == 'attempting':
                # The previous process stopped mid-attempt: the provider may or
                # may not have accepted it. Never resend blindly.
                job['state'] = 'uncertain'
                job['last_error'] = (
                    'delivery interrupted by application restart; state is uncertain, '
                    'operator retry required'
                )
                job['updated_at'] = _iso(self._clock())
                job['next_attempt_at'] = None
                job['permanent'] = False
                recovered = True

        self._jobs = jobs
        if recovered:
            self._save(self._jobs)

    def _save(self, jobs: list[dict]) -> None:
        _atomic_write_json(self.path, {'schema_version': SCHEMA_VERSION, 'jobs': jobs})

    # -- helpers ------------------------------------------------------------

    def _index(self, job_id: str) -> int:
        for index, job in enumerate(self._jobs):
            if job['id'] == job_id:
                return index
        raise KeyError(job_id)

    def _mutate(self, job_id: str, mutate) -> dict:
        with self._lock:
            index = self._index(job_id)
            jobs = list(self._jobs)
            jobs[index] = copy.deepcopy(self._jobs[index])
            mutate(jobs[index])
            self._save(jobs)
            self._jobs = jobs
            return copy.deepcopy(jobs[index])

    @staticmethod
    def _enqueue_key(job: dict) -> tuple:
        recipient = job.get('recipient')
        if job.get('channel') == 'email' and isinstance(recipient, str):
            recipient = recipient.strip().lower()
        return (job.get('session_id'), job.get('output_path'), job.get('channel'), recipient)

    def _is_due(self, job: dict, now: datetime) -> bool:
        if job.get('permanent'):
            return False
        next_attempt = job.get('next_attempt_at')
        if next_attempt is None:
            return True
        return _parse_iso(next_attempt) <= now

    # -- public API ---------------------------------------------------------

    def enqueue(
        self,
        channel: str,
        session_id: str,
        output_path: str,
        *,
        recipient=None,
        link=None,
        payload=None,
        session_token=None,
        event_id=None,
    ) -> dict:
        """Queue one delivery idempotently for session+output+channel+recipient."""
        if channel not in CHANNELS:
            raise ValueError(f'unknown delivery channel: {channel!r}')
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError('session_id must be a non-empty string')
        if not isinstance(output_path, str) or not output_path.strip():
            raise ValueError('output_path must be a non-empty string')

        normalized_recipient = None
        if recipient is not None:
            if not isinstance(recipient, str):
                raise ValueError('recipient must be a string or None')
            normalized_recipient = recipient.strip() or None
        if channel == 'email' and not normalized_recipient:
            raise ValueError('email delivery requires a recipient')

        key = (session_id.strip(), output_path.strip(), channel, normalized_recipient)
        if channel == 'email' and normalized_recipient:
            key = (key[0], key[1], channel, normalized_recipient.lower())

        with self._lock:
            for existing in self._jobs:
                if existing['state'] == 'cancelled':
                    continue
                if self._enqueue_key(existing) == key:
                    return copy.deepcopy(existing)

            now = _as_utc(self._clock())
            job = {
                'id': uuid.uuid4().hex,
                'channel': channel,
                'session_id': key[0],
                'output_path': key[1],
                'recipient': normalized_recipient,
                'link': link,
                'payload': payload,
                'session_token': session_token,
                'event_id': event_id,
                'state': 'queued',
                'attempts': 0,
                'retries': 0,
                'permanent': False,
                'provider_ref': None,
                'last_error': None,
                'created_at': _iso(now),
                'updated_at': _iso(now),
                'next_attempt_at': _iso(now),
            }
            cutoff = now - timedelta(seconds=30 * 86400)
            jobs = [
                existing for existing in self._jobs
                if not (
                    (existing.get('state') in ('delivered', 'cancelled') or existing.get('permanent'))
                    and _parse_iso(existing.get('updated_at') or existing['created_at']) < cutoff
                )
            ]
            jobs.append(job)
            self._save(jobs)
            self._jobs = jobs
            return copy.deepcopy(job)

    def jobs(self) -> list[dict]:
        with self._lock:
            return copy.deepcopy(self._jobs)

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            try:
                return copy.deepcopy(self._jobs[self._index(job_id)])
            except KeyError:
                return None

    def pending(self) -> list[dict]:
        """Jobs still needing attention (queued/attempting/retryable failed)."""
        with self._lock:
            return [
                copy.deepcopy(job)
                for job in self._jobs
                if job['state'] in ('queued', 'attempting', 'failed') and not job.get('permanent')
            ]

    def claim_next(self, now=None) -> dict | None:
        """Claim the oldest due job for one attempt; ``None`` when nothing is due."""
        now_dt = _as_utc(now) if now is not None else _as_utc(self._clock())
        with self._lock:
            candidates = [
                job
                for job in self._jobs
                if job['state'] in ('queued', 'failed') and self._is_due(job, now_dt)
            ]
            if not candidates:
                return None
            claimed = min(candidates, key=lambda job: (job.get('created_at') or '', job['id']))
            index = self._index(claimed['id'])
            jobs = copy.deepcopy(self._jobs)
            target = jobs[index]
            target['state'] = 'attempting'
            target['attempts'] = int(target.get('attempts', 0)) + 1
            target['updated_at'] = _iso(now_dt)
            target['next_attempt_at'] = None
            self._save(jobs)
            self._jobs = jobs
            return copy.deepcopy(target)

    def mark_accepted(self, job_id: str, provider_ref=None) -> dict:
        def mutate(job):
            job['updated_at'] = _iso(self._clock())
            if provider_ref is not None:
                job['provider_ref'] = str(provider_ref)
            if job['state'] in ('accepted', 'delivered'):
                return
            job['state'] = 'accepted'
            job['next_attempt_at'] = None
            job['permanent'] = False

        return self._mutate(job_id, mutate)

    def mark_delivered(self, job_id: str, provider_ref=None) -> dict:
        def mutate(job):
            job['updated_at'] = _iso(self._clock())
            if provider_ref is not None:
                job['provider_ref'] = str(provider_ref)
            if job['state'] == 'delivered':
                return
            job['state'] = 'delivered'
            job['last_error'] = None
            job['next_attempt_at'] = None
            job['permanent'] = False

        return self._mutate(job_id, mutate)

    def mark_failed(self, job_id: str, error, permanent=False) -> dict:
        now = _as_utc(self._clock())
        message = str(error)[:1000] if error else 'delivery failed'

        def mutate(job):
            attempts = int(job.get('attempts', 0))
            terminal = bool(permanent) or attempts >= self.max_attempts
            job['updated_at'] = _iso(now)
            job['last_error'] = message
            job['state'] = 'failed'
            job['permanent'] = terminal
            if terminal:
                job['next_attempt_at'] = None
                return
            exponent = max(0, attempts - 1)
            delay = min(self.base_delay * (2 ** exponent), self.max_delay)
            job['next_attempt_at'] = _iso(now + timedelta(seconds=delay))

        return self._mutate(job_id, mutate)

    def mark_uncertain(self, job_id: str, error) -> dict:
        def mutate(job):
            job['updated_at'] = _iso(self._clock())
            job['state'] = 'uncertain'
            job['last_error'] = str(error)[:1000] if error else 'provider outcome is uncertain'
            job['next_attempt_at'] = None
            job['permanent'] = False

        return self._mutate(job_id, mutate)

    def cancel(self, job_id: str) -> dict:
        def mutate(job):
            if job['state'] == 'cancelled':
                return
            if job['state'] == 'delivered':
                raise ValueError('a delivered job cannot be cancelled')
            job['state'] = 'cancelled'
            job['updated_at'] = _iso(self._clock())
            job['next_attempt_at'] = None

        return self._mutate(job_id, mutate)

    def retry(self, job_id: str) -> dict:
        """Explicit operator retry for failed/uncertain jobs only."""
        def mutate(job):
            if job['state'] not in ('failed', 'uncertain'):
                raise ValueError('only failed or uncertain jobs can be retried')
            now = _as_utc(self._clock())
            job['state'] = 'queued'
            job['attempts'] = 0
            job['retries'] = int(job.get('retries', 0)) + 1
            job['permanent'] = False
            job['last_error'] = None
            job['provider_ref'] = None
            job['updated_at'] = _iso(now)
            job['next_attempt_at'] = _iso(now)

        return self._mutate(job_id, mutate)


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------

class DeliveryWorker:
    """Background worker that delivers due jobs through injected adapters."""

    def __init__(self, outbox: Outbox, adapters, interval: float = DEFAULT_WORKER_INTERVAL, *, clock=None, sleep=None, authorize=None):
        self.outbox = outbox
        self.adapters = dict(adapters or {})
        self.authorize = authorize
        self.interval = max(0.01, float(interval))
        self._clock = clock or _utcnow
        self._sleep = sleep
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._loop, name='photobooth-delivery', daemon=True
            )
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        with self._lock:
            thread = self._thread
            self._thread = None
            self._stop_event.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.run_once()
            except Exception:  # keep the worker alive; job state is already honest
                logger.exception('DeliveryWorker: pass failed')
            if self._sleep is not None:
                self._sleep(self.interval)
            else:
                self._stop_event.wait(self.interval)

    def run_once(self, now=None) -> list[dict]:
        """Deliver every job that is currently due; return the processed jobs."""
        now_dt = _as_utc(now) if now is not None else _as_utc(self._clock())
        processed = []
        while True:
            job = self.outbox.claim_next(now=now_dt)
            if job is None:
                return processed
            processed.append(self._process(job))

    def _process(self, job: dict) -> dict:
        if self.authorize is not None:
            try:
                allowed = self.authorize(job)
            except Exception:
                allowed = False
            if not allowed:
                return self.outbox.mark_failed(job['id'], 'Session sharing unavailable or disabled',
                                               permanent=True)
        channel = job.get('channel')
        adapter = self.adapters.get(channel)
        if adapter is None or not hasattr(adapter, 'deliver'):
            return self.outbox.mark_failed(
                job['id'],
                f'no automatic delivery adapter for channel {channel!r}; '
                'guest handoff is not a delivery',
                permanent=True,
            )

        try:
            available = adapter.available() if hasattr(adapter, 'available') else True
        except Exception:
            available = False
        if not available:
            return self.outbox.mark_failed(
                job['id'], 'provider is not configured', permanent=True
            )

        try:
            result = adapter.deliver(job)
        except DeliveryError as exc:
            message = str(exc) or 'delivery failed'
            if exc.uncertain:
                return self.outbox.mark_uncertain(job['id'], message)
            return self.outbox.mark_failed(job['id'], message, permanent=exc.permanent)
        except (TimeoutError, socket.timeout) as exc:
            return self.outbox.mark_uncertain(job['id'], f'provider timeout: {exc}')
        except Exception as exc:
            return self.outbox.mark_failed(
                job['id'], f'{type(exc).__name__}: {exc}', permanent=False
            )

        state = getattr(result, 'state', 'accepted')
        provider_ref = getattr(result, 'provider_ref', None)
        if state == 'delivered':
            return self.outbox.mark_delivered(job['id'], provider_ref=provider_ref)
        return self.outbox.mark_accepted(job['id'], provider_ref=provider_ref)


# ---------------------------------------------------------------------------
# Email adapter (stdlib smtplib; no fake success when unconfigured)
# ---------------------------------------------------------------------------

class EmailAdapter:
    """Send the rendered output as an email attachment via stdlib ``smtplib``."""

    def __init__(self, settings=None, *, smtp_factory=None):
        self.settings = settings
        self._smtp_factory = smtp_factory

    # -- configuration ------------------------------------------------------

    def _setting(self, key, default=None):
        return _setting(self.settings, key, default)

    def _text(self, key, default=''):
        return _setting_text(self.settings, key, default)

    def _password(self) -> str | None:
        env_name = self._text('password_env')
        if env_name:
            return os.environ.get(env_name) or None
        direct = self._setting('password')
        if direct:
            return str(direct)
        return None

    def available(self) -> bool:
        if not bool(self._setting('enabled', True)):
            return False
        host = self._text('host')
        from_address = self._text('from_address')
        if not host or not from_address:
            return False
        if self._text('user') and not self._password():
            return False
        return True

    # -- delivery -----------------------------------------------------------

    def _format_template(self, template: str, job: dict) -> str:
        placeholders = {
            'link': job.get('link') or '',
            'event_id': job.get('event_id') or '',
            'session_id': job.get('session_id') or '',
        }
        try:
            return template.format(**placeholders)
        except (KeyError, IndexError, ValueError):
            return template

    def _build_message(self, job: dict, output_path: Path) -> EmailMessage:
        message = EmailMessage()
        message['From'] = self._text('from_address')
        message['To'] = str(job.get('recipient') or '').strip()
        message['Subject'] = self._format_template(
            self._text('subject') or DEFAULT_EMAIL_SUBJECT, job
        )
        body = self._text('body') or DEFAULT_EMAIL_BODY
        message.set_content(self._format_template(body, job))

        content_type = mimetypes.guess_type(output_path.name)[0] or 'application/octet-stream'
        maintype, subtype = content_type.split('/', 1)
        message.add_attachment(
            output_path.read_bytes(),
            maintype=maintype,
            subtype=subtype,
            filename=output_path.name,
        )
        return message

    def deliver(self, job: dict) -> DeliveryResult:
        if not self.available():
            raise DeliveryError('email provider is not configured', permanent=True)

        recipient = str(job.get('recipient') or '').strip()
        if not recipient:
            raise DeliveryError('email recipient is missing', permanent=True)

        output_path = Path(str(job.get('output_path') or ''))
        if not output_path.is_file():
            raise DeliveryError('photo output is missing', permanent=True)

        message = self._build_message(job, output_path)
        host = self._text('host')
        try:
            port = int(self._setting('port', 587) or 587)
        except (TypeError, ValueError):
            raise DeliveryError('smtp port is invalid', permanent=True) from None
        timeout = float(self._setting('timeout', 10.0) or 10.0)
        use_tls = bool(self._setting('use_tls', True))
        user = self._text('user')
        password = self._password()

        factory = self._smtp_factory or smtplib.SMTP
        smtp = None
        try:
            smtp = factory(host, port, timeout=timeout)
            smtp.ehlo()
            if use_tls:
                smtp.starttls(context=ssl.create_default_context())
                smtp.ehlo()
            if user:
                smtp.login(user, password or '')
            refused = smtp.send_message(message)
            if refused:
                raise DeliveryError('smtp recipient refused the message', permanent=True)
        except DeliveryError:
            raise
        except (TimeoutError, socket.timeout) as exc:
            raise DeliveryError(f'smtp timeout: {exc}', uncertain=True) from exc
        except smtplib.SMTPRecipientsRefused as exc:
            raise DeliveryError('smtp recipient refused the message', permanent=True) from exc
        except smtplib.SMTPAuthenticationError as exc:
            raise DeliveryError('smtp authentication failed', permanent=True) from exc
        except smtplib.SMTPServerDisconnected as exc:
            raise DeliveryError(f'smtp disconnected mid-send: {exc}', uncertain=True) from exc
        except smtplib.SMTPDataError as exc:
            code = int(getattr(exc, 'smtp_code', 0) or 0)
            raise DeliveryError(
                f'smtp rejected the message ({code})', permanent=code >= 500
            ) from exc
        except (smtplib.SMTPConnectError, smtplib.SMTPHeloError, smtplib.SMTPException) as exc:
            raise DeliveryError(f'smtp failure: {exc}', permanent=False) from exc
        except OSError as exc:
            raise DeliveryError(f'smtp connection failed: {exc}', permanent=False) from exc
        finally:
            if smtp is not None:
                try:
                    smtp.quit()
                except Exception:
                    pass

        return DeliveryResult('accepted')


# ---------------------------------------------------------------------------
# Public link adapter (configured base URL + optional urllib PUT upload)
# ---------------------------------------------------------------------------

_STDLIB_URLOPEN = urllib.request.urlopen


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PublicLink:
    """Off-venue public link; optionally upload the file to configured hosting."""

    def __init__(self, settings=None, *, urlopen=None):
        self.settings = settings
        self._urlopen = urlopen

    def _setting(self, key, default=None):
        return _setting(self.settings, key, default)

    def _text(self, key, default=''):
        return _setting_text(self.settings, key, default)

    def base_url(self) -> str | None:
        try:
            return validate_base_url(self._text('base_url'))
        except ValueError:
            return None

    def available(self) -> bool:
        return self.base_url() is not None or self._upload_endpoint() is not None

    def upload_available(self) -> bool:
        return self._upload_endpoint() is not None

    def build_link(self, session_token: str) -> str:
        base = self.base_url()
        if not base:
            raise DeliveryError('public base URL is not configured', permanent=True)
        try:
            return session_share_url(base, session_token)
        except ValueError as exc:
            raise DeliveryError('public link session token is invalid', permanent=True) from exc

    def _upload_endpoint(self) -> str | None:
        raw = self._text('upload_url')
        if not raw:
            return None
        try:
            parts = urllib.parse.urlsplit(raw)
        except ValueError:
            return None
        if parts.scheme.lower() not in ('http', 'https') or not parts.netloc:
            return None
        if parts.username is not None or parts.password is not None:
            return None
        return raw

    def _get_opener(self):
        if urllib.request.urlopen is not _STDLIB_URLOPEN:
            return urllib.request.urlopen
        opener = getattr(self, '_no_redirect_opener', None)
        if opener is None:
            opener = urllib.request.build_opener(_NoRedirectHandler())
            self._no_redirect_opener = opener
        return opener.open

    def upload_file(
        self,
        path: str,
        *,
        object_name: str | None = None,
        share_token: str | None = None,
        folder: str | None = None,
    ) -> str:
        """PUT one rendered file to ``PUBLIC_UPLOAD_URL`` using the env token."""
        endpoint = self._upload_endpoint()
        if endpoint is None:
            raise DeliveryError('public upload URL is not configured or invalid', permanent=True)

        token_env = self._text('upload_token_env')
        token = os.environ.get(token_env) if token_env else None
        if not token:
            raise DeliveryError('public upload token is not configured', permanent=True)

        file_path = Path(str(path or ''))
        if not file_path.is_file():
            raise DeliveryError('photo output is missing', permanent=True)
        data = file_path.read_bytes()
        content_type = mimetypes.guess_type(file_path.name)[0] or 'application/octet-stream'

        request = urllib.request.Request(endpoint, data=data, method='PUT')
        request.add_header('Content-Type', content_type)
        request.add_header('Authorization', f'Bearer {token}')
        request.add_header('X-Photo-Filename', object_name or file_path.name)
        if share_token:
            request.add_header('X-Share-Token', str(share_token))
        if folder:
            request.add_header('X-Photo-Folder', str(folder))
        timeout = float(self._setting('timeout', 30.0) or 30.0)
        opener = self._urlopen or self._get_opener()
        try:
            with opener(request, timeout=timeout) as response:
                status = getattr(response, 'status', None)
                if status is None:
                    status = response.getcode()
        except urllib.error.HTTPError as exc:
            code = int(getattr(exc, 'code', 0) or 0)
            if 400 <= code < 500 and code != 429:
                raise DeliveryError(f'public upload rejected ({code})', permanent=True) from exc
            raise DeliveryError(f'public upload failed ({code})', permanent=False) from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise DeliveryError('public upload timed out', uncertain=True) from exc
            raise DeliveryError(f'public upload unreachable: {exc.reason}', permanent=False) from exc
        except (TimeoutError, socket.timeout, ConnectionResetError, BrokenPipeError) as exc:
            raise DeliveryError('public upload outcome is uncertain', uncertain=True) from exc

        if status is None or not 200 <= int(status) < 300:
            raise DeliveryError(f'public upload failed ({status})', permanent=False)
        return None if int(status) == 202 else endpoint

    def deliver(self, job: dict) -> DeliveryResult:
        if not self.available():
            raise DeliveryError('public base URL is not configured', permanent=True)

        session_token = job.get('session_token')
        link = str(job.get('link') or '') or None
        if session_token:
            link = self.build_link(str(session_token))
        if link is None:
            raise DeliveryError('public link requires a session token or link', permanent=True)

        if not self._text('upload_url'):
            # The booth's own server serves the public link through the
            # configured base URL; reachability is not independently verified.
            return DeliveryResult('accepted', provider_ref=link)

        payload = job.get('payload') if isinstance(job.get('payload'), dict) else {}
        uploaded = self.upload_file(
            str(job.get('output_path') or ''),
            object_name=payload.get('filename') or None,
            share_token=payload.get('share_token') or None,
            folder=payload.get('folder') or None,
        )
        return DeliveryResult('delivered' if uploaded else 'accepted', provider_ref=link)


# ---------------------------------------------------------------------------
# WhatsApp guest-initiated handoff (never an automatic delivery)
# ---------------------------------------------------------------------------

class WhatsAppHandoff:
    """Build a ``wa.me`` handoff URL; it deliberately has no ``deliver()``."""

    def __init__(self, enabled=True, message_template=None):
        if isinstance(enabled, Mapping):
            settings = enabled
            enabled_value = _setting(settings, 'enabled', True)
            template = _setting(settings, 'message_template', message_template)
            self.enabled = bool(enabled_value)
            self.message_template = template
        else:
            self.enabled = bool(enabled)
            self.message_template = message_template

    def available(self) -> bool:
        return self.enabled

    def build_url(self, link: str, message: str | None = None) -> str:
        if not self.available():
            raise DeliveryError('whatsapp handoff is disabled', permanent=True)
        if not isinstance(link, str) or not link.strip():
            raise ValueError('a share link is required for the whatsapp handoff')
        link = link.strip()

        text = message if message is not None else self.message_template
        if text:
            text = str(text)
            try:
                text = text.format(link=link)
            except (KeyError, IndexError, ValueError):
                pass
            if link not in text:
                text = f'{text} {link}'
        else:
            text = link
        return 'https://wa.me/?text=' + urllib.parse.quote(text, safe='')


# ---------------------------------------------------------------------------
# Factory used by the application integration
# ---------------------------------------------------------------------------

def build_adapters(
    *,
    email_settings: dict | None = None,
    public_base_url: str | None = None,
    public_upload_settings: dict | None = None,
    gdrive_settings: dict | None = None,
    whatsapp_enabled: bool = False,
    email_enabled: bool = False,
) -> dict[str, object]:
    """Build the channel -> adapter map without exposing constructors to the app.

    Unconfigured channels are still returned, with ``available()`` False, so the
    web/UI layer can label them honestly instead of pretending to be ready.
    """
    email_config = dict(email_settings or {})
    if not email_enabled:
        email_config['enabled'] = False
    else:
        email_config.setdefault('enabled', True)

    upload_config = dict(public_upload_settings or {})
    public_settings = {
        'base_url': public_base_url,
        'upload_url': upload_config.get('upload_url'),
        'upload_token_env': upload_config.get('token_env')
        or upload_config.get('upload_token_env'),
        'timeout': upload_config.get('timeout', 30.0),
    }

    from libs.gdrive_delivery import GoogleDriveAdapter

    return {
        'email': EmailAdapter(email_config),
        'whatsapp': WhatsAppHandoff(enabled=whatsapp_enabled),
        'public_link': PublicLink(public_settings),
        'gdrive': GoogleDriveAdapter(gdrive_settings),
    }
