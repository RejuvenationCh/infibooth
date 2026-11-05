"""Versioned event storage for the photo booth.

Storage layout (``root`` is the configured ``DCIM/events`` directory)::

    <root>/active_event.json
    <root>/<event_id>/event.json
    <root>/<event_id>/assets/...

Writes are atomic (UTF-8 temp file in the same directory + ``os.replace``), so an
interrupted save always leaves the previous document in place. IDs are
``uuid4().hex``; every path built from an id or asset reference is validated and
may never escape the event directory.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

EVENT_SCHEMA_VERSION = 1
EVENT_ID_PATTERN = re.compile(r'^[0-9a-f]{32}$')
ASSET_NAME_PATTERN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$')
_SAFE_SEGMENT_PATTERN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._ -]{0,127}$')
_ACCENT_COLOR_PATTERN = re.compile(r'^#[0-9A-Fa-f]{6}$')
_MAX_EVENT_NAME_LENGTH = 120
_MAX_BRANDING_TEXT_LENGTH = 200
_MAX_ASSET_REFERENCE_LENGTH = 255
_ACTIVE_EVENT_FILENAME = 'active_event.json'

DEFAULT_SETTINGS = {
    'templates': [],
    'countdown': 5,
    'filters': True,
    'share_enabled': True,
    'print_enabled': True,
    'public_gallery': False,
}

DEFAULT_BRANDING = {
    'title': '',
    'subtitle': '',
    'accent_color': '#007bff',
    'logo': None,
}

# Optional timing settings (added after the first event schema). Absence must keep
# working for old events: ``effective_timing`` applies the documented fallbacks.
# ``countdown_first``/``countdown_next`` fall back to the event's existing
# ``countdown`` (default 5); confirm/review timeouts fall back to 30/60 seconds.
TIMING_BOUNDS = {
    'countdown_first': (0, 60),
    'countdown_next': (0, 60),
    'confirm_timeout_seconds': (1, 300),
    'review_timeout_seconds': (1, 300),
}
TIMING_DEFAULTS = {
    'countdown_first': None,  # falls back to the event's ``countdown``
    'countdown_next': None,
    'confirm_timeout_seconds': 30,
    'review_timeout_seconds': 60,
}
DEFAULT_COUNTDOWN = DEFAULT_SETTINGS['countdown']

logger = logging.getLogger(__name__)


def effective_timing(settings=None):
    """Return the runtime timing values for an event settings dict.

    Backward compatible: missing/invalid optional timing keys fall back to the
    event's existing ``countdown`` (default 5) for countdowns and to 30/60
    seconds for the confirm/review inactivity timeouts. This never mutates the
    stored settings document.
    """
    if not isinstance(settings, dict):
        settings = {}

    countdown = settings.get('countdown', DEFAULT_COUNTDOWN)
    if isinstance(countdown, bool) or not isinstance(countdown, int) or countdown < 0:
        countdown = DEFAULT_COUNTDOWN

    def bounded(value, field, fallback):
        if field in TIMING_BOUNDS:
            minimum, maximum = TIMING_BOUNDS[field]
            if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
                return fallback
        return value

    countdown_first = bounded(settings.get('countdown_first'), 'countdown_first', countdown)
    countdown_next = bounded(settings.get('countdown_next'), 'countdown_next', countdown)
    confirm_timeout = bounded(
        settings.get('confirm_timeout_seconds'), 'confirm_timeout_seconds',
        TIMING_DEFAULTS['confirm_timeout_seconds'],
    )
    review_timeout = bounded(
        settings.get('review_timeout_seconds'), 'review_timeout_seconds',
        TIMING_DEFAULTS['review_timeout_seconds'],
    )
    return {
        'countdown': countdown,
        'countdown_first': countdown_first,
        'countdown_next': countdown_next,
        'confirm_timeout_seconds': confirm_timeout,
        'review_timeout_seconds': review_timeout,
    }


# ---------------------------------------------------------------------------
# shared storage helpers (also used by libs.sessions)
# ---------------------------------------------------------------------------

def utc_now_iso():
    """Return the current UTC time as an ISO-8601 string with microseconds."""
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def atomic_write_json(path, data):
    """Write ``data`` as UTF-8 JSON at ``path`` atomically.

    A temp file in the destination directory is written and fsynced first; the
    previous file is only replaced at the final ``os.replace``. Any failure
    before that point leaves the existing document untouched.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False) + '\n'

    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=f'.{target.name}.',
        suffix='.tmp',
        dir=str(target.parent),
    )
    try:
        with os.fdopen(file_descriptor, 'w', encoding='utf-8') as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, target)
    except BaseException:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def read_json_object(path):
    """Read a JSON object or raise ``ValueError`` for corrupt/non-object data."""
    path = Path(path)
    text = path.read_text(encoding='utf-8')
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f'Corrupt JSON document: {path.name}') from exc

    if not isinstance(data, dict):
        raise ValueError(f'Expected a JSON object: {path.name}')
    return data


# ---------------------------------------------------------------------------
# validation helpers
# ---------------------------------------------------------------------------

def is_valid_event_id(value):
    """Return True when ``value`` is a canonical 32-hex event UUID."""
    return isinstance(value, str) and bool(EVENT_ID_PATTERN.fullmatch(value))


def validate_event_id(event_id):
    """Return the event id or raise ``ValueError`` when it is malformed."""
    if not is_valid_event_id(event_id):
        raise ValueError('event_id must be 32 lowercase hex characters')
    return event_id


def _validate_name(name):
    if not isinstance(name, str):
        raise ValueError('name must be a string')

    stripped = name.strip()
    if not stripped:
        raise ValueError('name must not be empty')
    if len(stripped) > _MAX_EVENT_NAME_LENGTH:
        raise ValueError(f'name must be at most {_MAX_EVENT_NAME_LENGTH} characters')
    return stripped


def _validate_text(value, field, max_length=_MAX_BRANDING_TEXT_LENGTH):
    if not isinstance(value, str):
        raise ValueError(f'{field} must be a string')
    if len(value) > max_length:
        raise ValueError(f'{field} must be at most {max_length} characters')
    return value


def _validate_timestamp(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} must be an ISO-8601 timestamp string')
    try:
        datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f'{field} must be an ISO-8601 timestamp') from exc
    return value


def _validate_safe_file_name(value, field):
    """Validate one flat, safe file name (no directories, no traversal)."""
    if not isinstance(value, str) or not value:
        raise ValueError(f'{field} must be a non-empty file name')
    if value in ('.', '..') or '/' in value or '\\' in value:
        raise ValueError(f'{field} must be a bare file name')
    if len(value) > 128 or not _SAFE_SEGMENT_PATTERN.fullmatch(value):
        raise ValueError(f'{field} contains unsupported characters')
    return value


def validate_asset_reference(reference, field='asset path'):
    """Validate a relative path inside an event/session assets directory."""
    if not isinstance(reference, str) or not reference:
        raise ValueError(f'{field} must be a non-empty relative path')
    if reference != reference.strip():
        raise ValueError(f'{field} must not have leading/trailing whitespace')
    if len(reference) > _MAX_ASSET_REFERENCE_LENGTH:
        raise ValueError(f'{field} is too long')
    if '\\' in reference:
        raise ValueError(f'{field} must use forward slashes')
    if PurePosixPath(reference).is_absolute():
        raise ValueError(f'{field} must be relative')

    parts = reference.split('/')
    if any(part in ('', '.', '..') for part in parts):
        raise ValueError(f'{field} must not contain empty or traversal segments')
    for part in parts:
        if not _SAFE_SEGMENT_PATTERN.fullmatch(part):
            raise ValueError(f'{field} contains unsupported characters')
    return reference


def _validate_settings(settings):
    if settings is None:
        settings = {}
    if not isinstance(settings, dict):
        raise ValueError('settings must be an object')

    normalised = copy.deepcopy(settings)

    templates = settings.get('templates', DEFAULT_SETTINGS['templates'])
    if not isinstance(templates, list):
        raise ValueError('settings.templates must be a list of file names')
    normalised['templates'] = [
        _validate_safe_file_name(name, 'settings.templates entry') for name in templates
    ]

    countdown = settings.get('countdown', DEFAULT_SETTINGS['countdown'])
    if isinstance(countdown, bool) or not isinstance(countdown, int) or countdown < 0:
        raise ValueError('settings.countdown must be a non-negative integer')
    normalised['countdown'] = countdown

    # Optional timing fields: validate only when present so old event documents
    # stay byte-identical (no silent schema rewrite on load/save).
    for field, (minimum, maximum) in TIMING_BOUNDS.items():
        if field not in settings:
            continue
        value = settings[field]
        if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
            raise ValueError(
                f'settings.{field} must be an integer between {minimum} and {maximum}')
        normalised[field] = value

    for field in ('filters', 'share_enabled', 'print_enabled', 'public_gallery'):
        value = settings.get(field, DEFAULT_SETTINGS[field])
        if not isinstance(value, bool):
            raise ValueError(f'settings.{field} must be a boolean')
        normalised[field] = value

    return normalised


def _validate_branding(branding, default_title):
    if branding is None:
        branding = {}
    if not isinstance(branding, dict):
        raise ValueError('branding must be an object')

    normalised = copy.deepcopy(branding)
    normalised['title'] = _validate_text(
        branding.get('title', default_title), 'branding.title'
    )
    normalised['subtitle'] = _validate_text(
        branding.get('subtitle', DEFAULT_BRANDING['subtitle']), 'branding.subtitle'
    )

    accent_color = branding.get('accent_color', DEFAULT_BRANDING['accent_color'])
    if not isinstance(accent_color, str) or not _ACCENT_COLOR_PATTERN.fullmatch(accent_color):
        raise ValueError('branding.accent_color must look like #RRGGBB')
    normalised['accent_color'] = accent_color

    logo = branding.get('logo', DEFAULT_BRANDING['logo'])
    if logo is not None:
        logo = validate_asset_reference(logo, 'branding.logo')
    normalised['logo'] = logo
    return normalised


def _validate_assets(assets):
    if assets is None:
        assets = {}
    if not isinstance(assets, dict):
        raise ValueError('assets must be an object mapping names to relative paths')

    normalised = {}
    for name, reference in assets.items():
        if not isinstance(name, str) or not ASSET_NAME_PATTERN.fullmatch(name):
            raise ValueError('assets keys must be simple asset names')
        normalised[name] = validate_asset_reference(reference, f'assets.{name}')
    return normalised


def validate_event(event, *, expected_id=None):
    """Validate and normalise an event document.

    Returns a deep copy with schema defaults filled in; unknown extra keys are
    preserved. Raises ``ValueError`` for an unsupported schema version, a
    malformed id, invalid settings/branding/assets or non-JSON data.
    """
    if not isinstance(event, dict):
        raise ValueError('event must be a JSON object')

    if event.get('schema_version') != EVENT_SCHEMA_VERSION:
        raise ValueError(f'unsupported event schema_version (expected {EVENT_SCHEMA_VERSION})')

    event_id = validate_event_id(event.get('id'))
    if expected_id is not None and event_id != expected_id:
        raise ValueError('event id does not match its storage directory')

    name = _validate_name(event.get('name'))
    created_at = _validate_timestamp(event.get('created_at'), 'created_at')
    updated_at = _validate_timestamp(event.get('updated_at'), 'updated_at')
    settings = _validate_settings(event.get('settings'))
    branding = _validate_branding(event.get('branding'), default_title=name)
    assets = _validate_assets(event.get('assets'))

    normalised = copy.deepcopy(event)
    normalised.update({
        'schema_version': EVENT_SCHEMA_VERSION,
        'id': event_id,
        'name': name,
        'created_at': created_at,
        'updated_at': updated_at,
        'settings': settings,
        'branding': branding,
        'assets': assets,
    })

    try:
        json.dumps(normalised, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise ValueError('event contains values that are not JSON serialisable') from exc

    return normalised


# ---------------------------------------------------------------------------
# store
# ---------------------------------------------------------------------------

class EventStore:
    """Versioned storage for independent booth events under ``DCIM/events``."""

    def __init__(self, root):
        self.root = Path(root).expanduser()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    # -- paths ---------------------------------------------------------

    def event_dir(self, event_id):
        """Return the event directory without creating it."""
        return self.root / validate_event_id(event_id)

    def assets_dir(self, event_id):
        """Return (and create) the event ``assets/`` directory."""
        directory = self.event_dir(event_id)
        if not (directory / 'event.json').is_file():
            raise FileNotFoundError(f'Event not found: {event_id}')
        assets = directory / 'assets'
        assets.mkdir(parents=True, exist_ok=True)
        return assets

    def asset_path(self, event_id, reference):
        """Resolve a validated relative asset reference to an absolute path."""
        assets = validate_asset_reference(reference)
        self.event_dir(event_id)
        return self.event_dir(event_id) / 'assets' / PurePosixPath(assets)

    # -- CRUD ----------------------------------------------------------

    def list_events(self):
        """Return every valid event, newest first."""
        events = []
        try:
            entries = sorted(self.root.iterdir(), key=lambda item: item.name)
        except FileNotFoundError:
            return events

        for entry in entries:
            if not entry.is_dir() or not EVENT_ID_PATTERN.fullmatch(entry.name):
                continue
            try:
                events.append(self.get_event(entry.name))
            except (FileNotFoundError, ValueError) as exc:
                logger.warning('EventStore: skipping invalid event directory %s: %s', entry.name, exc)

        events.sort(key=lambda event: (event['created_at'], event['id']), reverse=True)
        return events

    def get_event(self, event_id):
        """Load one event; raises ValueError (malformed) or FileNotFoundError."""
        event_id = validate_event_id(event_id)
        path = self.root / event_id / 'event.json'
        try:
            data = read_json_object(path)
        except FileNotFoundError:
            raise FileNotFoundError(f'Event not found: {event_id}') from None
        return validate_event(data, expected_id=event_id)

    def create_event(self, name, settings=None, branding=None):
        """Create an independent event with validated settings and branding."""
        name = _validate_name(name)
        created_at = utc_now_iso()
        event_id = uuid.uuid4().hex

        if settings is not None and not isinstance(settings, dict):
            raise ValueError('settings must be an object')
        if branding is not None and not isinstance(branding, dict):
            raise ValueError('branding must be an object')

        merged_settings = copy.deepcopy(DEFAULT_SETTINGS)
        merged_settings.update(copy.deepcopy(settings or {}))
        merged_branding = copy.deepcopy(DEFAULT_BRANDING)
        merged_branding['title'] = name
        merged_branding.update(copy.deepcopy(branding or {}))

        event = validate_event(
            {
                'schema_version': EVENT_SCHEMA_VERSION,
                'id': event_id,
                'name': name,
                'created_at': created_at,
                'updated_at': created_at,
                'settings': merged_settings,
                'branding': merged_branding,
                'assets': {},
            },
            expected_id=event_id,
        )

        directory = self.root / event_id
        with self._lock:
            directory.mkdir(parents=True, exist_ok=False)
            try:
                atomic_write_json(directory / 'event.json', event)
            except BaseException:
                shutil.rmtree(directory, ignore_errors=True)
                raise
        return event

    def save_event(self, event):
        """Validate and atomically save an event document; returns the saved dict."""
        validated = validate_event(event)
        validated['updated_at'] = utc_now_iso()

        with self._lock:
            directory = self.root / validated['id']
            directory.mkdir(parents=True, exist_ok=True)
            atomic_write_json(directory / 'event.json', validated)
        return validated

    def duplicate_event(self, event_id, name=None):
        """Copy an event (settings, branding, assets and asset files) into a new one."""
        source = self.get_event(event_id)
        if name is None:
            duplicate_name = f"{source['name']} (copy)"
            if len(duplicate_name) > _MAX_EVENT_NAME_LENGTH:
                duplicate_name = duplicate_name[:_MAX_EVENT_NAME_LENGTH].rstrip()
        else:
            duplicate_name = _validate_name(name)

        new_id = uuid.uuid4().hex
        created_at = utc_now_iso()
        duplicate = copy.deepcopy(source)
        duplicate.update({
            'id': new_id,
            'name': duplicate_name,
            'created_at': created_at,
            'updated_at': created_at,
        })
        duplicate = validate_event(duplicate, expected_id=new_id)

        directory = self.root / new_id
        with self._lock:
            directory.mkdir(parents=True, exist_ok=False)
            try:
                atomic_write_json(directory / 'event.json', duplicate)
                source_assets = self.root / source['id'] / 'assets'
                if source_assets.is_dir():
                    shutil.copytree(source_assets, directory / 'assets', dirs_exist_ok=True)
            except BaseException:
                shutil.rmtree(directory, ignore_errors=True)
                raise
        return duplicate

    def delete_event(self, event_id):
        """Delete an event that has no sessions; clears a matching active pointer."""
        event_id = validate_event_id(event_id)
        directory = self.root / event_id

        with self._lock:
            if not (directory / 'event.json').is_file():
                raise FileNotFoundError(f'Event not found: {event_id}')

            sessions_directory = directory / 'sessions'
            if sessions_directory.is_dir() and any(sessions_directory.iterdir()):
                raise ValueError('cannot delete an event that has sessions')

            shutil.rmtree(directory)
            active = self.root / _ACTIVE_EVENT_FILENAME
            try:
                pointer = read_json_object(active)
            except (FileNotFoundError, ValueError):
                pointer = None
            if pointer is not None and pointer.get('event_id') == event_id:
                try:
                    active.unlink()
                except FileNotFoundError:
                    pass

    # -- active event pointer ------------------------------------------

    def get_active_event_id(self):
        """Return the operator-selected active event id, or None."""
        pointer_path = self.root / _ACTIVE_EVENT_FILENAME
        with self._lock:
            try:
                pointer = read_json_object(pointer_path)
            except FileNotFoundError:
                return None

            event_id = pointer.get('event_id')
            if not is_valid_event_id(event_id):
                raise ValueError('active_event.json contains a malformed event id')
            if not (self.root / event_id / 'event.json').is_file():
                return None
            return event_id

    def set_active_event_id(self, event_id):
        """Set (or clear with None) the operator-selected active event."""
        pointer_path = self.root / _ACTIVE_EVENT_FILENAME
        with self._lock:
            if event_id is None:
                try:
                    pointer_path.unlink()
                except FileNotFoundError:
                    pass
                return

            event_id = validate_event_id(event_id)
            if not (self.root / event_id / 'event.json').is_file():
                raise FileNotFoundError(f'Event not found: {event_id}')
            atomic_write_json(
                pointer_path,
                {'event_id': event_id, 'updated_at': utc_now_iso()},
            )
