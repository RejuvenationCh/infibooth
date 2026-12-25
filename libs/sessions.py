"""Isolated booth sessions with frozen event snapshots and stale-result guards.

Storage layout (``events_root`` is the configured ``DCIM/events`` directory)::

    <events_root>/<event_id>/sessions/<session_id>/session.json
    <events_root>/<event_id>/sessions/<session_id>/originals/NN.<ext>
    <events_root>/<event_id>/sessions/<session_id>/working/NN.jpg
    <events_root>/<event_id>/sessions/<session_id>/outputs/<name>

Session ids are ``uuid4().hex``, so two sessions started in the same second can
never collide. A session keeps a frozen copy of its event snapshot: operator
edits after the session starts never change the running session. Every write is
atomic, and all stored file references are validated relative paths that may not
escape the session directory.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import shutil
import threading
import uuid
from datetime import datetime
from pathlib import Path, PurePosixPath

from libs.events import (
    EVENT_ID_PATTERN,
    atomic_write_json,
    read_json_object,
    utc_now_iso,
    validate_asset_reference,
    validate_event,
    validate_event_id,
)

SESSION_SCHEMA_VERSION = 1
SESSION_ID_PATTERN = re.compile(r'^[0-9a-f]{32}$')
_LEGACY_SESSION_PATTERN = re.compile(r'^\d{8}_\d{6}$')
_SAFE_FILE_NAME_PATTERN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')
_EXTENSION_PATTERN = re.compile(r'^[A-Za-z0-9]{1,8}$')

SESSION_STATUSES = ('active', 'completed', 'abandoned')

# Layered layouts support dense capture sources 0..MAX_CAPTURES-1 (128). Bound
# manifest validation work so a hostile/legacy document cannot loop forever.
_MAX_CAPTURE_SOURCES = 128

logger = logging.getLogger(__name__)

# Generations are allocated process-wide so a late result carrying a generation
# from an older session cannot pass a different session's guard either.
_generation_lock = threading.Lock()
_generation_value = 0


def _allocate_generation():
    global _generation_value
    with _generation_lock:
        _generation_value += 1
        return _generation_value


class StaleSessionError(RuntimeError):
    """Raised when an async result no longer belongs to a live session run."""


def is_valid_session_id(value):
    """Return True when ``value`` is a canonical 32-hex session UUID."""
    return isinstance(value, str) and bool(SESSION_ID_PATTERN.fullmatch(value))


def validate_session_id(session_id):
    """Return the session id or raise ``ValueError`` when it is malformed."""
    if not is_valid_session_id(session_id):
        raise ValueError('session_id must be 32 lowercase hex characters')
    return session_id


# ---------------------------------------------------------------------------
# validation helpers
# ---------------------------------------------------------------------------

def _validate_timestamp(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} must be an ISO-8601 timestamp string')
    try:
        datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f'{field} must be an ISO-8601 timestamp') from exc
    return value


def _validate_format(format_name):
    if not isinstance(format_name, str):
        raise ValueError('format must be a string')
    stripped = format_name.strip()
    if not stripped or len(stripped) > 64:
        raise ValueError('format must be a non-empty string of at most 64 characters')
    return stripped


def _validate_index(index):
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise ValueError('capture index must be a non-negative integer')
    return index


def _validate_extension(extension):
    if not isinstance(extension, str):
        raise ValueError('extension must be a string')
    normalised = extension.strip().lstrip('.').lower()
    if not normalised or not _EXTENSION_PATTERN.fullmatch(normalised):
        raise ValueError('extension must be 1-8 alphanumeric characters')
    return normalised


def _validate_flat_file_name(name):
    if not isinstance(name, str) or not name or name in ('.', '..'):
        raise ValueError('file name must be a non-empty bare file name')
    if '/' in name or '\\' in name or not _SAFE_FILE_NAME_PATTERN.fullmatch(name):
        raise ValueError('file name must be a bare, safe file name')
    return name


def _validate_output_kind(kind):
    if not isinstance(kind, str):
        raise ValueError('output kind must be a string')
    stripped = kind.strip()
    if not stripped or len(stripped) > 64:
        raise ValueError('output kind must be a non-empty string of at most 64 characters')
    return stripped


def _validate_share(share):
    if share is None:
        share = {}
    if not isinstance(share, dict):
        raise ValueError('share must be an object')

    normalised = copy.deepcopy(share)
    for field in ('token', 'created_at', 'expires_at'):
        value = share.get(field)
        if value is not None and not isinstance(value, str):
            raise ValueError(f'share.{field} must be a string or null')
        if field == 'token' and value is not None and len(value) > 256:
            raise ValueError('share.token is too long')
        normalised[field] = value

    revoked = share.get('revoked', False)
    if not isinstance(revoked, bool):
        raise ValueError('share.revoked must be a boolean')
    normalised['revoked'] = revoked
    return normalised


def _validate_deliveries(deliveries):
    if deliveries is None:
        deliveries = []
    if not isinstance(deliveries, list):
        raise ValueError('deliveries must be a list of job ids')
    normalised = []
    for job_id in deliveries:
        if not isinstance(job_id, str) or not job_id.strip() or len(job_id) > 128:
            raise ValueError('deliveries entries must be non-empty job id strings')
        normalised.append(job_id)
    return normalised


def _validate_capture_source(source):
    """Validate a logical capture source index (0..127, dense layout sources)."""
    if isinstance(source, bool) or not isinstance(source, int):
        raise ValueError('capture source must be a non-negative integer')
    if source < 0 or source > _MAX_CAPTURE_SOURCES - 1:
        raise ValueError(
            f'capture source must be between 0 and {_MAX_CAPTURE_SOURCES - 1}'
        )
    return source


def _validate_take(take):
    """Validate a physical take number (1-based append-only capture history)."""
    if isinstance(take, bool) or not isinstance(take, int) or take < 1:
        raise ValueError('capture take must be a positive integer')
    return take


def _validate_captures(captures):
    if captures is None:
        captures = []
    if not isinstance(captures, list):
        raise ValueError('captures must be a list')

    normalised = []
    for entry in captures:
        if not isinstance(entry, dict):
            raise ValueError('captures entries must be objects')
        capture = copy.deepcopy(entry)
        capture['original'] = validate_asset_reference(entry.get('original'), 'captures.original')
        # Only add/preserve the optional keys that exist; old manifests stay unchanged.
        if 'working' in entry:
            working = entry.get('working')
            capture['working'] = (
                None if working is None else validate_asset_reference(working, 'captures.working')
            )
        if 'source' in entry:
            capture['source'] = _validate_capture_source(entry.get('source'))
        if 'take' in entry:
            capture['take'] = _validate_take(entry.get('take'))
        normalised.append(capture)
    return normalised


def _validate_source_selection(selection, capture_count):
    """Validate the logical source -> physical capture selection mapping.

    ``None`` means the field is absent (legacy manifest; identity selection is
    derived by :attr:`Session.source_selection`). Each value must index an
    existing capture; the mapping never changes the required capture count.
    """
    if selection is None:
        return None
    if not isinstance(selection, list):
        raise ValueError('source_selection must be a list of capture indexes')
    if len(selection) > _MAX_CAPTURE_SOURCES:
        raise ValueError(
            f'source_selection must contain at most {_MAX_CAPTURE_SOURCES} entries'
        )
    normalised = []
    for index in selection:
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise ValueError('source_selection entries must be non-negative integers')
        if index >= capture_count:
            raise ValueError(
                f'source_selection refers to capture {index} but only '
                f'{capture_count} capture(s) exist'
            )
        normalised.append(index)
    return normalised


def _validate_layout_file(layout_file):
    """Validate the optional session-relative frozen layout filename."""
    if layout_file is None:
        return None
    if not isinstance(layout_file, str):
        raise ValueError('layout_file must be a relative filename string')
    return validate_asset_reference(layout_file, 'layout_file')



def _validate_outputs(outputs):
    if outputs is None:
        outputs = []
    if not isinstance(outputs, list):
        raise ValueError('outputs must be a list')

    normalised = []
    for entry in outputs:
        if not isinstance(entry, dict):
            raise ValueError('outputs entries must be objects')
        output = copy.deepcopy(entry)
        output['kind'] = _validate_output_kind(entry.get('kind'))
        output['path'] = validate_asset_reference(entry.get('path'), 'outputs.path')
        normalised.append(output)
    return normalised


def _validate_manifest(data, directory, expected_session_id=None, expected_event_id=None):
    """Validate and normalise a session manifest; returns a deep copy."""
    directory = Path(directory)
    if not isinstance(data, dict):
        raise ValueError('session manifest must be a JSON object')

    if data.get('schema_version') != SESSION_SCHEMA_VERSION:
        raise ValueError(
            f'unsupported session schema_version (expected {SESSION_SCHEMA_VERSION})'
        )

    session_id = validate_session_id(data.get('id'))
    if expected_session_id is not None and session_id != expected_session_id:
        raise ValueError('session id does not match its storage directory')

    event_id = validate_event_id(data.get('event_id'))
    if expected_event_id is not None and event_id != expected_event_id:
        raise ValueError('session event_id does not match its event directory')

    created_at = _validate_timestamp(data.get('created_at'), 'created_at')
    updated_at = _validate_timestamp(data.get('updated_at'), 'updated_at')

    status = data.get('status')
    if status not in SESSION_STATUSES:
        raise ValueError(f'status must be one of {SESSION_STATUSES}')

    format_name = _validate_format(data.get('format'))

    generation = data.get('generation')
    if isinstance(generation, bool) or not isinstance(generation, int) or generation < 1:
        raise ValueError('generation must be a positive integer')

    device = data.get('device')
    if device is None:
        device = {}
    if not isinstance(device, dict):
        raise ValueError('device must be an object')

    event_snapshot = validate_event(data.get('event_snapshot'), expected_id=event_id)
    captures = _validate_captures(data.get('captures'))
    source_selection = _validate_source_selection(
        data.get('source_selection'), len(captures)
    )
    layout_file = _validate_layout_file(data.get('layout_file'))

    normalised = copy.deepcopy(data)
    normalised.update({
        'schema_version': SESSION_SCHEMA_VERSION,
        'id': session_id,
        'event_id': event_id,
        'event_snapshot': event_snapshot,
        'created_at': created_at,
        'updated_at': updated_at,
        'status': status,
        'format': format_name,
        'generation': generation,
        'device': copy.deepcopy(device),
        'captures': captures,
        'outputs': _validate_outputs(data.get('outputs')),
        'share': _validate_share(data.get('share')),
        'deliveries': _validate_deliveries(data.get('deliveries')),
    })
    # Optional operator fields stay absent on old manifests: loading/saving them
    # for another reason must not silently migrate or rewrite history.
    if source_selection is None:
        normalised.pop('source_selection', None)
    else:
        normalised['source_selection'] = source_selection
    if layout_file is None:
        normalised.pop('layout_file', None)
    else:
        normalised['layout_file'] = layout_file

    try:
        json.dumps(normalised, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise ValueError('session manifest contains values that are not JSON serialisable') from exc

    return normalised


# ---------------------------------------------------------------------------
# session handle
# ---------------------------------------------------------------------------

class Session:
    """Live handle for one guest session plus its ``session.json`` manifest."""

    def __init__(self, directory, data):
        self._directory = Path(directory)
        self._data = data
        self._lock = threading.RLock()

    # -- attributes ----------------------------------------------------

    @property
    def id(self):
        return self._data['id']

    @property
    def event_id(self):
        return self._data['event_id']

    @property
    def directory(self):
        return self._directory

    @property
    def status(self):
        return self._data['status']

    @property
    def format(self):
        return self._data['format']

    @property
    def generation(self):
        return self._data['generation']

    @property
    def data(self):
        """The live manifest dict; call save() after direct edits."""
        return self._data

    @property
    def event_snapshot(self):
        """Frozen copy of the event document captured at session start."""
        return copy.deepcopy(self._data['event_snapshot'])

    @property
    def source_selection(self):
        """Logical source -> physical capture index, ordered by logical source.

        Legacy manifests without the optional field use the identity selection
        over the captures that exist; the property never mutates the manifest.
        """
        with self._lock:
            selection = self._data.get('source_selection')
            if selection is None:
                return list(range(len(self._data.get('captures') or [])))
            return list(selection)

    # -- persistence ---------------------------------------------------

    def set_share(self, updates):
        """Atomically merge ``updates`` into ``share`` under the session lock and persist."""
        if not isinstance(updates, dict):
            raise ValueError('share updates must be a dict')
        with self._lock:
            def _apply(data):
                share = data.setdefault('share', {})
                share.update(updates)
            self._mutate_and_save(_apply)
            return self

    def save(self):
        """Validate and atomically persist the manifest; returns the session."""
        with self._lock:
            validated = _validate_manifest(
                self._data,
                self._directory,
                expected_session_id=self._directory.name,
                expected_event_id=self._directory.parent.parent.name,
            )
            validated['updated_at'] = utc_now_iso()
            atomic_write_json(self._directory / 'session.json', validated)
            self._data = validated
            return self

    def _mutate_and_save(self, mutator):
        previous = copy.deepcopy(self._data)
        mutator(self._data)
        try:
            self.save()
        except BaseException:
            self._data = previous
            raise

    # -- per-session paths --------------------------------------------

    def _next_path(self, subdirectory, index, extension):
        index = _validate_index(index)
        extension = _validate_extension(extension)
        target_directory = self._directory / subdirectory
        target_directory.mkdir(parents=True, exist_ok=True)
        candidate = index
        while True:
            candidate_path = target_directory / f'{candidate:02d}.{extension}'
            if not candidate_path.exists():
                return candidate_path
            candidate += 1

    def next_original_path(self, index, ext='jpg'):
        """Return a fresh, never-reused ``originals/NN.ext`` path.

        ``index`` is an arbitrary monotonic capture serial (retakes may skip or
        exceed the template photo count); an existing file is never returned.
        """
        return self._next_path('originals', index, ext)

    def next_working_path(self, index, ext='jpg'):
        """Return a fresh, never-reused ``working/NN.ext`` path."""
        return self._next_path('working', index, ext)

    def output_path(self, name):
        """Return a validated ``outputs/<name>`` path; creates the directory."""
        name = _validate_flat_file_name(name)
        target_directory = self._directory / 'outputs'
        target_directory.mkdir(parents=True, exist_ok=True)
        return target_directory / name

    def _relative_reference(self, value):
        try:
            candidate = Path(os.fspath(value))
        except TypeError as exc:
            raise ValueError('path must be a filesystem path') from exc

        base = self._directory.resolve(strict=False)
        if candidate.is_absolute():
            resolved = candidate.resolve(strict=False)
        else:
            resolved = (base / candidate).resolve(strict=False)

        try:
            relative = resolved.relative_to(base)
        except ValueError:
            raise ValueError('path must stay inside the session directory') from None

        reference = relative.as_posix()
        if reference in ('', '.'):
            raise ValueError('path must point to a file inside the session directory')
        return validate_asset_reference(reference, 'session path')

    def resolve(self, reference):
        """Resolve a stored relative reference to an absolute path inside the session."""
        validated = validate_asset_reference(reference, 'session path')
        resolved = (self._directory / PurePosixPath(validated)).resolve(strict=False)
        base = self._directory.resolve(strict=False)
        try:
            resolved.relative_to(base)
        except ValueError:
            raise ValueError('path must stay inside the session directory') from None
        return resolved

    # -- capture / output registration ---------------------------------

    def add_capture(self, original, working=None, source=None, take=None, *, select=False):
        """Record one append-only physical capture; paths may be absolute.

        ``source``/``take`` are optional operator-workspace metadata. They are
        only stored when provided, so legacy manifests keep their old shape.
        """
        with self._lock:
            original_reference = self._relative_reference(original)
            working_reference = None if working is None else self._relative_reference(working)
            capture = {'original': original_reference, 'working': working_reference}
            if source is not None:
                capture['source'] = _validate_capture_source(source)
            if take is not None:
                capture['take'] = _validate_take(take)
            if any(item['original'] == original_reference for item in self._data['captures']):
                raise ValueError('Original capture is already registered')
            selection = self.source_selection
            if select:
                if source is None or source > len(selection):
                    raise ValueError('source selections must be assigned in order')
                selection[source:source + 1] = [len(self._data['captures'])]

            def register(data):
                data['captures'].append(capture)
                if select:
                    data['source_selection'] = selection

            self._mutate_and_save(register)

    def set_source_selection(self, source, capture_index):
        """Point one logical source at an existing physical capture.

        Selections are assigned in order (source 0..n-1); existing sources can
        be replaced by a retake. Persists atomically through :meth:`save`.
        """
        with self._lock:
            source = _validate_capture_source(source)
            capture_index = _validate_index(capture_index)
            captures = self._data.get('captures') or []
            if capture_index >= len(captures):
                raise ValueError(
                    f'capture index {capture_index} is out of range for '
                    f'{len(captures)} capture(s)'
                )
            current = self.source_selection
            if source > len(current):
                raise ValueError('source selections must be assigned in order')
            updated = list(current)
            if source == len(updated):
                updated.append(capture_index)
            else:
                updated[source] = capture_index
            self._mutate_and_save(
                lambda data: data.__setitem__('source_selection', updated)
            )

    def selected_capture(self, source):
        """Return the capture dict selected for one logical source, or None."""
        with self._lock:
            source = _validate_capture_source(source)
            selection = self.source_selection
            if source >= len(selection):
                return None
            capture_index = selection[source]
            captures = self._data.get('captures') or []
            if capture_index < 0 or capture_index >= len(captures):
                return None
            return copy.deepcopy(captures[capture_index])

    def selection_paths(self):
        """Absolute working-image paths in logical source order for rendering."""
        with self._lock:
            captures = self._data.get('captures') or []
            paths = []
            for capture_index in self.source_selection:
                if capture_index < 0 or capture_index >= len(captures):
                    raise ValueError(
                        f'selection refers to missing capture {capture_index}'
                    )
                capture = captures[capture_index]
                reference = capture.get('working') or capture.get('original')
                if not reference:
                    raise ValueError(
                        f'capture {capture_index} has no registered image path'
                    )
                paths.append(str(self.resolve(reference)))
            return paths

    # -- frozen layout -------------------------------------------------

    def set_layout_file(self, filename):
        """Persist the session-relative frozen layout filename."""
        with self._lock:
            reference = _validate_layout_file(filename)
            if reference is None:
                raise ValueError('layout_file must be a relative filename')
            self._mutate_and_save(
                lambda data: data.__setitem__('layout_file', reference)
            )

    def layout_path(self):
        """Absolute path to the frozen layout inside the session, or None."""
        with self._lock:
            reference = self._data.get('layout_file')
            if reference is None:
                return None
            return self.resolve(reference)

    def add_output(self, kind, path):
        """Register a rendered output; paths may be absolute inside the session dir."""
        with self._lock:
            kind = _validate_output_kind(kind)
            reference = self._relative_reference(path)
            entry = {'kind': kind, 'path': reference}
            if entry in self._data['outputs']:
                return
            self._mutate_and_save(lambda data: data['outputs'].append(entry))

    # -- generation guard / lifecycle ----------------------------------

    def guard(self, generation):
        """Reject a result produced for a stale generation or closed session."""
        with self._lock:
            if self._data['status'] != 'active':
                raise StaleSessionError(
                    f'session {self._data["id"]} is {self._data["status"]}'
                )
            if generation != self._data['generation']:
                raise StaleSessionError(
                    f'session {self._data["id"]} advanced to generation '
                    f'{self._data["generation"]}'
                )

    def begin_generation(self):
        """Advance the capture/render generation and return the new value."""
        with self._lock:
            if self._data['status'] != 'active':
                raise StaleSessionError(
                    f'session {self._data["id"]} is {self._data["status"]}'
                )
            generation = _allocate_generation()
            self._mutate_and_save(
                lambda data: data.__setitem__('generation', generation)
            )
            return generation

    def complete(self):
        """Mark the session completed (idempotent); persists immediately."""
        with self._lock:
            if self._data['status'] == 'completed':
                return self
            if self._data['status'] != 'active':
                raise StaleSessionError(
                    f'session {self._data["id"]} is {self._data["status"]}'
                )
            self._mutate_and_save(lambda data: data.__setitem__('status', 'completed'))
            return self

    def abandon(self):
        """Mark the session abandoned (idempotent); persists immediately."""
        with self._lock:
            if self._data['status'] == 'abandoned':
                return self
            if self._data['status'] != 'active':
                raise StaleSessionError(
                    f'session {self._data["id"]} is {self._data["status"]}'
                )
            self._mutate_and_save(lambda data: data.__setitem__('status', 'abandoned'))
            return self


# ---------------------------------------------------------------------------
# store
# ---------------------------------------------------------------------------

class SessionStore:
    """Creates, loads, lists and resolves isolated sessions under ``DCIM/events``."""

    def __init__(self, events_root):
        self.root = Path(events_root).expanduser()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def start(self, event, format_name, device):
        """Start an isolated session with a frozen snapshot of ``event``."""
        with self._lock:
            event_snapshot = validate_event(event)
            event_id = event_snapshot['id']
            if not (self.root / event_id / 'event.json').is_file():
                raise FileNotFoundError(f'Event not found: {event_id}')

            format_name = _validate_format(format_name)
            if not isinstance(device, dict):
                raise ValueError('device must be an object')
            try:
                json.dumps(device, ensure_ascii=False)
            except (TypeError, ValueError) as exc:
                raise ValueError('device must be JSON serialisable') from exc

            session_id = uuid.uuid4().hex
            now = utc_now_iso()
            directory = self.root / event_id / 'sessions' / session_id
            manifest = _validate_manifest(
                {
                    'schema_version': SESSION_SCHEMA_VERSION,
                    'id': session_id,
                    'event_id': event_id,
                    'event_snapshot': event_snapshot,
                    'created_at': now,
                    'updated_at': now,
                    'status': 'active',
                    'format': format_name,
                    'device': copy.deepcopy(device),
                    'captures': [],
                    'outputs': [],
                    'generation': _allocate_generation(),
                    'share': {
                        'token': None,
                        'created_at': None,
                        'expires_at': None,
                        'revoked': False,
                    },
                    'deliveries': [],
                },
                directory,
                expected_event_id=event_id,
                expected_session_id=session_id,
            )

            session = Session(directory, manifest)
            directory.mkdir(parents=True, exist_ok=False)
            try:
                for subdirectory in ('originals', 'working', 'outputs'):
                    (directory / subdirectory).mkdir()
                session.save()
            except BaseException:
                shutil.rmtree(directory, ignore_errors=True)
                raise
            return session

    def get(self, event_id, session_id):
        """Load one session; raises ValueError (malformed) / FileNotFoundError."""
        event_id = validate_event_id(event_id)
        session_id = validate_session_id(session_id)
        directory = self.root / event_id / 'sessions' / session_id
        try:
            data = read_json_object(directory / 'session.json')
        except FileNotFoundError:
            raise FileNotFoundError(f'Session not found: {session_id}') from None
        data = _validate_manifest(
            data,
            directory,
            expected_session_id=session_id,
            expected_event_id=event_id,
        )
        return Session(directory, data)

    def find(self, session_id):
        """Find a session across every event (token resolution); None if unknown."""
        if not is_valid_session_id(session_id):
            return None

        try:
            entries = sorted(self.root.iterdir(), key=lambda item: item.name)
        except FileNotFoundError:
            return None

        for event_directory in entries:
            if not event_directory.is_dir() or not EVENT_ID_PATTERN.fullmatch(event_directory.name):
                continue
            if not (event_directory / 'sessions' / session_id / 'session.json').is_file():
                continue
            try:
                return self.get(event_directory.name, session_id)
            except (FileNotFoundError, ValueError) as exc:
                logger.warning('SessionStore: unreadable session %s: %s', session_id, exc)
                return None
        return None

    def list_sessions(self, event_id, limit=50):
        """Return session summaries for one event, newest first."""
        event_id = validate_event_id(event_id)
        if not (self.root / event_id / 'event.json').is_file():
            raise FileNotFoundError(f'Event not found: {event_id}')
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            raise ValueError('limit must be a non-negative integer')

        if limit == 0:
            return []

        sessions_directory = self.root / event_id / 'sessions'
        summaries = []
        if sessions_directory.is_dir():
            candidates = []
            for entry in sessions_directory.iterdir():
                if not entry.is_dir() or not SESSION_ID_PATTERN.fullmatch(entry.name):
                    continue
                manifest_path = entry / 'session.json'
                try:
                    mtime_ns = manifest_path.stat().st_mtime_ns
                except OSError:
                    mtime_ns = -1
                candidates.append((mtime_ns, entry.name))
            candidates.sort(reverse=True)
            for _mtime_ns, session_name in candidates:
                if len(summaries) >= limit:
                    break
                try:
                    manifest = self.get(event_id, session_name).data
                except (FileNotFoundError, ValueError) as exc:
                    logger.warning(
                        'SessionStore: skipping unreadable session %s: %s', session_name, exc
                    )
                    continue
                summaries.append({
                    'id': manifest['id'],
                    'event_id': manifest['event_id'],
                    'created_at': manifest['created_at'],
                    'updated_at': manifest['updated_at'],
                    'status': manifest['status'],
                    'format': manifest['format'],
                    'generation': manifest['generation'],
                    'capture_count': len(manifest['captures']),
                    'outputs': copy.deepcopy(manifest['outputs']),
                })

        summaries.sort(key=lambda item: (item['created_at'], item['id']), reverse=True)
        return summaries[:limit]

    def legacy_sessions(self, save_directory):
        """Read-only adapter for legacy timestamp sessions in ``DCIM/save``.

        Files are discovered in place; nothing is created, moved or rewritten.
        """
        directory = Path(save_directory).expanduser()
        sessions = []
        if not directory.is_dir():
            return sessions

        for entry in directory.iterdir():
            if not entry.is_dir() or not _LEGACY_SESSION_PATTERN.fullmatch(entry.name):
                continue
            try:
                created_at = datetime.strptime(entry.name, '%Y%m%d_%H%M%S')
            except ValueError:
                continue
            sessions.append({
                'id': entry.name,
                'path': str(entry),
                'created_at': created_at.astimezone().isoformat(),
                'legacy': True,
            })

        sessions.sort(key=lambda item: item['id'], reverse=True)
        return sessions
