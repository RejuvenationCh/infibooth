"""Crash-safe draft recovery for the in-app InfiBooth layout editor.

Pure Python (no Kivy, no I/O beyond the recovery directory): the Kivy screen
feeds it document snapshots while the operator edits, and on reopen it offers
to recover or discard a draft. Drafts live in
``<data_root>/editor-recovery/drafts`` — *outside* the ``templates/*.json``
glob — as atomically-replaced JSON files keyed by document id + source
filename. Legacy v1/v2 files that are upgraded to v3 keep a byte-for-byte
backup under ``<data_root>/editor-recovery/legacy-backups`` before the
explicit save rewrites them.

The recovery store never writes to ``templates/``: only the editor model saves
layouts, and only after explicit operator action, so a crash cannot replace or
corrupt a saved layout.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from libs import app_paths

DRAFT_VERSION = 1
DEFAULT_DEBOUNCE_INTERVAL = 0.75
DEFAULT_MAX_DELAY = 3.0
RECOVERY_DIR_NAME = 'editor-recovery'


def _safe_name(value):
    text = os.path.basename(str(value or '')).strip()
    return ''.join(character if character.isalnum() or character in '._-' else '_'
                   for character in text) or 'document'


def _timestamp(value, *, default=None):
    """Return an epoch float for a number/ISO string/None."""
    if value is None:
        return time.time() if default is None else float(default)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value).strip()
    if not text:
        raise ValueError('timestamp must not be empty')
    try:
        return float(text)
    except ValueError:
        pass
    try:
        parsed = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError as exc:
        raise ValueError(f'invalid timestamp: {value!r}') from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _iso_time(epoch):
    return datetime.fromtimestamp(float(epoch), tz=timezone.utc).isoformat()


class EditorRecovery:
    """Atomic draft store + legacy-file backups under ``data_root/editor-recovery``."""

    def __init__(self, root=None):
        self.root = Path(root) if root is not None else (
            app_paths.data_root() / RECOVERY_DIR_NAME)
        self.drafts_dir = self.root / 'drafts'
        self.legacy_backups_dir = self.root / 'legacy-backups'
        # Directories are created lazily on the first write: merely constructing
        # a model must not touch the data root (tests/builds often never edit).

    # -- keys ---------------------------------------------------------------

    @staticmethod
    def draft_key(document_id, source_filename):
        """Stable key from document id + source filename (both may be absent once)."""
        document_id = '' if document_id is None else str(document_id)
        source_filename = '' if source_filename is None else os.path.basename(
            str(source_filename))
        if not document_id and not source_filename:
            raise ValueError('a draft needs a document id or a source filename')
        digest = hashlib.sha1(
            json.dumps([document_id, source_filename], ensure_ascii=False).encode('utf-8')
        ).hexdigest()
        return f'draft-{digest[:24]}.draft.json'

    def draft_path(self, document_id=None, source_filename=None):
        """Path of the draft file for one document identity."""
        return self.drafts_dir / self.draft_key(document_id, source_filename)

    # -- drafts -------------------------------------------------------------

    def save_draft(self, document_id, source_filename, document, *,
                   saved_content_hash=None, revision=0, updated_at=None,
                   extra=None):
        """Atomically write/replace the draft for one document.

        ``document`` is the v3 storage-shaped dict (no Path/bytes). The previous
        draft stays valid if the write fails; a temporary file is cleaned up.
        Returns the draft metadata (including ``path``).
        """
        if not isinstance(document, dict):
            raise TypeError('draft document must be a dict')
        key = self.draft_key(document_id, source_filename)
        self._ensure_dirs()
        epoch = _timestamp(updated_at)
        payload = {
            'draft_version': DRAFT_VERSION,
            'document_id': None if document_id is None else str(document_id),
            'source_filename': None if source_filename is None else os.path.basename(
                str(source_filename)),
            'document': document,
            'saved_content_hash': saved_content_hash,
            'revision': int(revision or 0),
            'updated_at': epoch,
            'updated_at_iso': _iso_time(epoch),
        }
        if extra:
            payload['extra'] = dict(extra)
        path = self.drafts_dir / key
        self._atomic_write_json(path, payload)
        entry = dict(payload)
        entry['path'] = path
        return entry

    def load_draft(self, document_id=None, source_filename=None):
        """Read one draft; returns ``None`` when missing, corrupt or mismatched."""
        try:
            path = self.draft_path(document_id, source_filename)
        except ValueError:
            raise
        if not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        if not isinstance(payload, dict) or not isinstance(payload.get('document'), dict):
            return None
        expected_id = None if document_id is None else str(document_id)
        expected_source = None if source_filename is None else os.path.basename(
            str(source_filename))
        stored_id = payload.get('document_id')
        stored_source = payload.get('source_filename')
        if document_id is not None and str(stored_id) != expected_id:
            return None
        if source_filename is not None and stored_source != expected_source:
            return None
        payload['updated_at'] = _timestamp(payload.get('updated_at'))
        payload.setdefault('draft_version', DRAFT_VERSION)
        payload['path'] = path
        return payload

    def list_drafts(self, include_corrupt=False):
        """Draft metadata, newest first; corrupt files are skipped by default."""
        entries = []
        for path in sorted(self.drafts_dir.glob('*.json')):
            try:
                payload = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError) as exc:
                if include_corrupt:
                    entries.append({'path': path, 'error': str(exc) or 'unreadable draft',
                                    'updated_at': self._mtime(path)})
                continue
            if not isinstance(payload, dict) or not isinstance(payload.get('document'), dict):
                if include_corrupt:
                    entries.append({'path': path, 'error': 'not a draft document',
                                    'updated_at': self._mtime(path)})
                continue
            try:
                updated_at = _timestamp(payload.get('updated_at'))
            except ValueError:
                if include_corrupt:
                    entries.append({'path': path, 'error': 'invalid timestamp',
                                    'updated_at': self._mtime(path)})
                continue
            entry = {
                'draft_version': payload.get('draft_version', DRAFT_VERSION),
                'document_id': payload.get('document_id'),
                'source_filename': payload.get('source_filename'),
                'saved_content_hash': payload.get('saved_content_hash'),
                'revision': payload.get('revision', 0),
                'updated_at': updated_at,
                'updated_at_iso': payload.get('updated_at_iso', _iso_time(updated_at)),
                'path': path,
                'error': None,
            }
            entries.append(entry)
        entries.sort(key=lambda entry: entry.get('updated_at') or 0.0, reverse=True)
        return entries

    def discard(self, document_id=None, source_filename=None):
        """Remove the draft for one document identity; ``False`` when absent."""
        try:
            path = self.draft_path(document_id, source_filename)
        except ValueError:
            return False
        return self.discard_path(path)

    def discard_path(self, path):
        """Remove a draft file by path (guarded to the drafts directory)."""
        candidate = Path(path).resolve()
        try:
            candidate.relative_to(self.drafts_dir.resolve())
        except ValueError as exc:
            raise ValueError(f'refusing to discard a file outside drafts: {path}') from exc
        try:
            candidate.unlink()
            return True
        except FileNotFoundError:
            return False

    # -- legacy backups -----------------------------------------------------

    def backup_legacy(self, source_path):
        """Copy a v1/v2 layout into ``legacy-backups`` before the v3 rewrite.

        Backups are content-addressed, so identical content yields the same
        backup (no duplicate) while distinct historical versions are all kept.
        The source file is never modified. Raises ``OSError`` on write failure;
        a failed backup leaves no partial file and the original intact.
        """
        source = Path(source_path)
        if not source.is_file():
            raise FileNotFoundError(f'layout file not found: {source}')
        raw = source.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        stem = _safe_name(source.stem) or 'legacy'
        target = self.legacy_backups_dir / f'{stem}-{digest[:16]}.json.bak'
        self._ensure_dirs()
        if target.is_file():
            return target
        fd, temporary = tempfile.mkstemp(prefix='.legacy-backup-', suffix='.tmp',
                                         dir=str(self.legacy_backups_dir))
        try:
            with os.fdopen(fd, 'wb') as handle:
                handle.write(raw)
            os.replace(temporary, target)
        except Exception:
            try:
                os.remove(temporary)
            except OSError:
                pass
            raise
        return target

    # -- internals ----------------------------------------------------------

    def _ensure_dirs(self):
        self.drafts_dir.mkdir(parents=True, exist_ok=True)
        self.legacy_backups_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _mtime(path):
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    def _atomic_write_json(self, path, payload):
        path = Path(path)
        text = json.dumps(payload, ensure_ascii=False)
        fd, temporary = tempfile.mkstemp(prefix='.draft-', suffix='.tmp',
                                         dir=str(path.parent))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                handle.write(text)
            os.replace(temporary, path)
        except Exception:
            try:
                os.remove(temporary)
            except OSError:
                pass
            raise


class DebouncedDraftWriter:
    """Coalesce rapid edits into at most one atomic draft write per interval.

    The Kivy editor calls :meth:`request` on every mutation and drives
    :meth:`tick` from ``Clock``; :meth:`flush` writes immediately (e.g. before
    save/close). The class is clock-injected for deterministic tests and does
    no threading or sleeping itself.
    """

    def __init__(self, recovery, *, interval=DEFAULT_DEBOUNCE_INTERVAL,
                 max_delay=DEFAULT_MAX_DELAY):
        self.recovery = recovery
        self.interval = max(0.0, float(interval))
        self.max_delay = max(0.0, float(max_delay)) if max_delay else 0.0
        self._pending = None
        self._first_request = 0.0
        self._last_request = 0.0

    @property
    def pending(self):
        return self._pending is not None

    def request(self, document_id, source_filename, document, *,
                saved_content_hash=None, revision=0, now=None):
        """Queue the latest snapshot; only the newest one is ever written."""
        if not isinstance(document, dict):
            raise TypeError('draft document must be a dict')
        moment = time.time() if now is None else float(now)
        if not self.pending:
            self._first_request = moment
        self._last_request = moment
        self._pending = {
            'document_id': document_id,
            'source_filename': source_filename,
            'document': document,
            'saved_content_hash': saved_content_hash,
            'revision': revision,
        }
        return True

    def _write_pending(self, now):
        pending = self._pending
        if pending is None:
            return False
        entry = self.recovery.save_draft(
            pending['document_id'], pending['source_filename'], pending['document'],
            saved_content_hash=pending.get('saved_content_hash'),
            revision=pending.get('revision') or 0,
            updated_at=now,
        )
        self._pending = None
        return entry is not None

    def tick(self, now=None):
        """Write when the debounce interval (or max delay) has elapsed."""
        if not self.pending:
            return False
        moment = time.time() if now is None else float(now)
        elapsed = moment - self._last_request
        total = moment - self._first_request
        due = elapsed >= self.interval
        if not due and self.max_delay and total >= self.max_delay:
            due = True
        if not due:
            return False
        self._write_pending(moment)
        return True

    def flush(self, now=None):
        """Write pending edits immediately (save/close); returns whether it wrote."""
        if not self.pending:
            return False
        moment = time.time() if now is None else float(now)
        self._write_pending(moment)
        return True

    def clear(self):
        """Drop pending edits without writing (draft discarded/clean close)."""
        self._pending = None
        self._first_request = 0.0
        self._last_request = 0.0
