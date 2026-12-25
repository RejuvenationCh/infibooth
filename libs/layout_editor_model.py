"""Testable core of the in-app InfiBooth layered layout editor (layout v3).

Pure Python (no Kivy widgets): owns the layered ``layout_document.LayoutDocument``,
undo/redo history, selection, layer commands, recovery drafts, save/backup
semantics, rendering through the real layered renderer, and event assignment.
The Kivy screen in ``libs/layout_editor.py`` is a thin view over this model.

Key contracts (docs/contracts/LAYOUT-V3.md section 3):
* New documents are v3; v1/v2 files convert in memory and are never rewritten
  until the operator saves, at which point the original legacy file is backed
  up under ``data_root/editor-recovery/legacy-backups/`` and v3 is written.
* One undo entry per continuous gesture, revision advances only on real
  mutations, and ``dirty`` means "current content differs from last saved".
* Inspector edits are batched/validated before Save/Save As/Duplicate/
  activation (the view registers a pending-edit flusher).
* Drafts are atomic, debounced and keyed by document id + source filename.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import tempfile
import threading
import uuid
from pathlib import Path

from libs import app_paths
from libs import editor_geometry
from libs import layout_document
from libs import layout_schema
from libs.editor_recovery import (
    DEFAULT_DEBOUNCE_INTERVAL,
    DEFAULT_MAX_DELAY,
    DebouncedDraftWriter,
    EditorRecovery,
)

PAGE_PRESETS = {
    'strip': (600, 1800),
    'fullpage': (1800, 1200),
}

HISTORY_LIMIT = 60
# Interactive previews render through the real renderer; refuse absurd canvases so the
# booth UI cannot be frozen by a 10000x10000 custom page. Saving/final rendering is
# still allowed at the validated page size.
PREVIEW_MAX_PIXELS = 12_000_000
MIN_LAYER_SIZE = 1
MAX_CROP_ZOOM = 8.0
MAX_LAYER_NAME = 200
MAX_TEXT_LENGTH = layout_document.MAX_TEXT_LENGTH
MAX_ARTWORK_LENGTH = layout_document.MAX_ASSET_LENGTH

_FILENAME_RE = re.compile(r'[^A-Za-z0-9._-]')
_COLOR_RE = re.compile(r'^#[0-9A-Fa-f]{6}$')
_TEXT_ALIGNS = ('left', 'center', 'right')
_IMAGE_FITS = ('contain', 'cover', 'stretch')
_LAYER_TYPES = ('photo', 'image', 'text')
_COMMON_FIELDS = ('name', 'x', 'y', 'width', 'height', 'rotation', 'opacity',
                 'visible', 'locked')
_TYPE_FIELDS = {
    'photo': ('source', 'crop'),
    'image': ('asset', 'fit'),
    'text': ('text', 'font', 'font_size', 'color', 'align', 'line_spacing',
             'bold', 'italic'),
}


class LayoutEditorError(ValueError):
    """A user-actionable editor error (validation, artwork, preview limits)."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _sanitize_filename(name, fallback='layout'):
    stem = os.path.basename(str(name or '')).strip()
    if stem.lower().endswith('.json'):
        stem = stem[:-5]
    stem = stem.replace(' ', '_')
    stem = _FILENAME_RE.sub('', stem).strip('._-')
    return (stem or fallback) + '.json'


def _unique_filename(directory, filename):
    candidate = filename
    stem, ext = os.path.splitext(filename)
    index = 1
    while (Path(directory) / candidate).exists():
        candidate = f'{stem}_{index}{ext}'
        index += 1
    return candidate


def _as_number(value, label):
    if isinstance(value, bool):
        raise LayoutEditorError(f'{label} must be a number')
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise LayoutEditorError(f'{label} must be a number') from exc
    if not math.isfinite(number):
        raise LayoutEditorError(f'{label} must be a finite number')
    return number


def _as_int(value, label, low=None, high=None):
    number = _as_number(value, label)
    result = int(round(number))
    if low is not None and result < low:
        raise LayoutEditorError(f'{label} must be at least {low}')
    if high is not None and result > high:
        raise LayoutEditorError(f'{label} must be at most {high}')
    return result


def _normalise_rotation(value):
    number = _as_number(value, 'rotation')
    wrapped = math.fmod(number, 360.0)
    if wrapped > 180.0:
        wrapped -= 360.0
    elif wrapped <= -180.0:
        wrapped += 360.0
    return wrapped


def _clamp(value, low, high):
    return max(low, min(high, value))


def _layer_type_fields(layer_type):
    return _COMMON_FIELDS + _TYPE_FIELDS.get(layer_type, ())


def _content_signature(document):
    """Cheap canonical signature for dirty tracking (asset data by id only)."""
    assets = {}
    for asset_id, asset in document.assets.items():
        if isinstance(asset, dict):
            assets[str(asset_id)] = [asset.get('filename'), asset.get('kind')]
        else:  # tolerated only transiently; validation catches it before save
            assets[str(asset_id)] = str(asset)
    page = document.page
    return json.dumps({
        'id': document.id,
        'name': document.name,
        'description': document.description,
        'page': [page.width, page.height, page.dpi],
        'print_options': document.print_options,
        'assets': assets,
        'layers': [layer.to_dict() for layer in document.layers],
    }, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


class PreviewJobManager:
    """Bounded preview render jobs: one active worker + one latest pending snapshot.

    The UI calls :meth:`request` on every change; rapid edits coalesce into a
    single pending snapshot, and at most one render worker is ever alive. Worker
    results are dispatched back on the UI thread (Kivy ``Clock`` in the screen)
    and stale tokens are rejected by :meth:`is_current`. A failing render is
    delivered as the exception object so the screen can show it visibly without
    blocking further editing.
    """

    def __init__(self, worker, spawn=None):
        self.worker = worker
        # ``spawn`` runs a zero-argument callable; the screen passes a daemon-thread
        # starter. Tests inject a deterministic scheduler.
        self._spawn = spawn or self._spawn_thread
        self._lock = threading.Lock()
        self._generation = 0
        self._active = False
        self._pending = None
        self._closed = False
        self._dispatcher = None

    @staticmethod
    def _spawn_thread(run):
        thread = threading.Thread(target=run, name='layout-editor-preview', daemon=True)
        thread.start()

    def set_dispatcher(self, dispatcher):
        """Dispatcher receives ``(token, result)`` on the UI thread."""
        self._dispatcher = dispatcher

    @property
    def generation(self):
        return self._generation

    @property
    def active(self):
        with self._lock:
            return self._active

    @property
    def pending(self):
        with self._lock:
            return self._pending is not None

    def request(self, snapshot, image_paths, include_foreground=True):
        """Queue a snapshot; returns its generation token."""
        with self._lock:
            if self._closed:
                return None
            self._generation += 1
            token = self._generation
            self._pending = (token, snapshot, list(image_paths), bool(include_foreground))
        self._maybe_start()
        return token

    def is_current(self, token):
        return token is not None and token == self._generation

    def _maybe_start(self):
        with self._lock:
            if self._closed or self._active or self._pending is None:
                return
            job = self._pending
            self._pending = None
            self._active = True
        self._spawn(lambda: self._run(job))

    def _run(self, job):
        token, snapshot, image_paths, include_foreground = job
        try:
            result = self.worker(snapshot, image_paths, include_foreground)
        except Exception as exc:  # deliver visibly, never kill the editor
            result = exc
        with self._lock:
            self._active = False
            closed = self._closed
        dispatcher = self._dispatcher
        if not closed and dispatcher is not None:
            dispatcher(token, result)
        self._maybe_start()

    def close(self):
        with self._lock:
            self._closed = True
            self._pending = None
            self._generation += 1


class LayoutEditorModel:
    """Editable layered layout document with history, rendering and persistence."""

    def __init__(self, templates_dir=None, sample_images=None, max_artwork_length=None,
                 recovery_dir=None, draft_interval=DEFAULT_DEBOUNCE_INTERVAL,
                 draft_max_delay=DEFAULT_MAX_DELAY):
        self.templates_dir = Path(templates_dir or app_paths.templates_dir())
        self.templates_dir.mkdir(parents=True, exist_ok=True)
        # ``None`` means "only the layout_document 16 MiB asset limit"; an explicit
        # value additionally bounds the base64 data-URI length (used by tests/UI).
        self.max_artwork_length = (
            None if max_artwork_length is None else int(max_artwork_length))
        assets = app_paths.assets_dir() / 'icons'
        self.sample_images = list(sample_images or [
            str(assets / f'dummy{index}.png') for index in range(4)
        ])
        self.recovery = EditorRecovery(recovery_dir)
        self.draft_writer = DebouncedDraftWriter(
            self.recovery, interval=draft_interval, max_delay=draft_max_delay)
        self.document = layout_document.new_document(600, 1800, 'Untitled Layout')
        self.filename = None
        self.revision = 0
        self.foreground_visible = True  # preview "peek" state, never saved
        self._undo = []
        self._redo = []
        self._gesture_snapshot = None
        self._gesture_signature = None
        self._selected_ids = []
        self._pending_edit_flusher = None
        self._saved_content_hash = self.content_hash()
        self._preview_cache = None
        self._preview_signature = None

    # -- document access ----------------------------------------------------

    @property
    def layout(self):
        """A fresh v3 storage snapshot of the current document (read-only use)."""
        return layout_document.to_storage(self.document)

    @property
    def layers(self):
        return list(self.document.layers)

    def content_hash(self):
        return hashlib.sha256(_content_signature(self.document).encode('utf-8')).hexdigest()

    @property
    def saved_content_hash(self):
        return self._saved_content_hash

    @property
    def dirty(self):
        return self.content_hash() != self._saved_content_hash

    def get_layer(self, layer_id):
        return self.document.layer_by_id(layer_id)

    def layer_index(self, layer_id):
        for index, layer in enumerate(self.document.layers):
            if layer.id == layer_id:
                return index
        return -1

    def _require_layer(self, layer_id):
        layer = self.get_layer(layer_id)
        if layer is None:
            raise LayoutEditorError(f'No layer with id {layer_id!r}')
        return layer

    def _page(self):
        return self.document.page

    def _runtime_source_path(self, filename):
        """Absolute runtime path of a layout file for legacy reference artwork.

        ``document.source_filename`` is never persisted (``to_storage`` omits it),
        so this is a runtime-only base: the renderer resolves relative reference
        assets against its directory. The path is validated to live inside the
        writable templates directory; a portable basename (``model.filename``,
        recovery keys, stored JSON) is unaffected. Returns ``None`` when the
        name is missing/outside the templates directory, which makes the
        renderer emit an explicit missing-reference warning instead of silently
        resolving against the process CWD.
        """
        if not filename:
            return None
        try:
            templates = self.templates_dir.resolve()
        except OSError:
            templates = self.templates_dir.absolute()
        text = str(filename)
        name = os.path.basename(text)
        if not name or name != text:
            # Only a plain portable basename may be rebased into templates_dir;
            # separators/absolute paths are rejected rather than silently
            # re-rooted (missing artwork then warns explicitly).
            return None
        candidate = templates / name
        try:
            resolved = candidate.resolve()
        except OSError:
            return None
        try:
            resolved.relative_to(templates)
        except ValueError:
            return None
        return str(resolved)

    # -- lifecycle ----------------------------------------------------------

    def new_layout(self, width=None, height=None, name='Untitled Layout'):
        if width is None or height is None:
            width, height = PAGE_PRESETS['strip']
        width = self._validate_dimension(width, 'width')
        height = self._validate_dimension(height, 'height')
        name = str(name or 'Untitled Layout').strip() or 'Untitled Layout'
        self.document = layout_document.new_document(width, height, name[:MAX_LAYER_NAME])
        self.filename = None
        self.foreground_visible = True
        self.revision += 1
        self._undo.clear()
        self._redo.clear()
        self._gesture_snapshot = None
        self._selected_ids = []
        self._saved_content_hash = self.content_hash()
        self._invalidate_preview()
        return self.document

    def apply_page_preset(self, preset):
        if preset not in PAGE_PRESETS:
            raise LayoutEditorError(f'Unknown page preset: {preset}')
        self.set_page_size(*PAGE_PRESETS[preset])

    def set_page_size(self, width, height, scale_layers=True):
        width = self._validate_dimension(width, 'width')
        height = self._validate_dimension(height, 'height')
        if self.document.page.width == width and self.document.page.height == height:
            return False
        old_width = float(self.document.page.width)
        old_height = float(self.document.page.height)
        scale_x = width / old_width if old_width else 1.0
        scale_y = height / old_height if old_height else 1.0

        def mutate(document):
            document.page.width = width
            document.page.height = height
            for layer in document.layers:
                if scale_layers:
                    layer.x = float(layer.x) * scale_x
                    layer.y = float(layer.y) * scale_y
                    layer.width = float(layer.width) * scale_x
                    layer.height = float(layer.height) * scale_y
                self._normalise_layer_box(document, layer)

        return self._apply(mutate)

    def set_page_dpi(self, dpi):
        dpi = self._validate_dpi(dpi)

        def mutate(document):
            document.page.dpi = dpi

        return self._apply(mutate)

    def set_name(self, name):
        name = str(name or '').strip()
        if not name:
            raise LayoutEditorError('Layout name must not be empty')
        if len(name) > MAX_LAYER_NAME:
            raise LayoutEditorError(f'Layout name is too long (limit {MAX_LAYER_NAME})')
        if name == self.document.name:
            return False

        def mutate(document):
            document.name = name

        return self._apply(mutate)

    def set_description(self, description=''):
        description = str(description or '')
        if len(description) > 2000:
            raise LayoutEditorError('Layout description is too long (limit 2000)')
        if description == self.document.description:
            return False

        def mutate(document):
            document.description = description

        return self._apply(mutate)

    def set_duplicate_flags(self, horizontal=None, vertical=None):
        horizontal = None if horizontal is None else bool(horizontal)
        vertical = None if vertical is None else bool(vertical)
        if horizontal is None and vertical is None:
            return False
        options = self.document.print_options
        if ((horizontal is None or horizontal == options.get('duplicate_horizontal'))
                and (vertical is None or vertical == options.get('duplicate_vertical'))):
            return False

        def mutate(document):
            options = document.print_options
            if horizontal is not None:
                options['duplicate_horizontal'] = horizontal
            if vertical is not None:
                options['duplicate_vertical'] = vertical

        return self._apply(mutate)

    # -- layout library -----------------------------------------------------

    def list_layouts(self):
        layouts = []
        for path in sorted(self.templates_dir.glob('*.json'), key=lambda p: p.name.lower()):
            entry = {'filename': path.name, 'name': path.stem, 'error': None,
                     'schema_version': None}
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(data, dict):
                    if isinstance(data.get('name'), str):
                        entry['name'] = data['name']
                    try:
                        entry['schema_version'] = layout_document.detect_version(data)
                    except Exception:
                        entry['schema_version'] = None
                else:
                    entry['error'] = 'not a JSON object'
            except Exception as exc:
                entry['error'] = str(exc)
            layouts.append(entry)
        return layouts

    def load(self, filename):
        safe_name = os.path.basename(str(filename or ''))
        if not safe_name or safe_name != str(filename) or not safe_name.lower().endswith('.json'):
            raise LayoutEditorError('Invalid layout filename')
        path = self.templates_dir / safe_name
        if not path.is_file():
            raise LayoutEditorError(f'Layout not found: {safe_name}')
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except Exception as exc:
            raise LayoutEditorError(f'Cannot read layout {safe_name}: {exc}') from exc
        try:
            document = layout_document.load_document(
                data, source_filename=self._runtime_source_path(safe_name))
        except Exception as exc:
            raise LayoutEditorError(f'Cannot open layout {safe_name}: {exc}') from exc
        errors = layout_document.validate_document(document)
        if errors:
            raise LayoutEditorError('Layout is invalid: ' + '; '.join(errors[:5]))
        self.document = document
        self.filename = safe_name
        self.foreground_visible = True
        self.revision += 1
        self._undo.clear()
        self._redo.clear()
        self._gesture_snapshot = None
        self._selected_ids = []
        self._saved_content_hash = self.content_hash()
        self._invalidate_preview()
        return self.document

    # -- save / duplicate ---------------------------------------------------

    def save(self, filename=None):
        self.flush_pending_edits()
        errors = layout_document.validate_document(self.document)
        if errors:
            raise LayoutEditorError('Layout is not valid: ' + '; '.join(errors[:6]))
        explicit = filename is not None
        if filename is None:
            filename = self.filename or _sanitize_filename(self.document.name, 'layout')
            if not self.filename:
                filename = _unique_filename(self.templates_dir, filename)
        else:
            filename = _sanitize_filename(filename, self.document.name or 'layout')
        target = self.templates_dir / filename
        if target.exists():
            self._backup_before_overwrite(target)
        data = layout_document.to_storage(self.document)
        payload = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
        self._write_atomic(target, payload)
        self.filename = filename
        self.document.source_version = layout_document.SCHEMA_VERSION
        self.document.converted_from_legacy = False
        # Runtime-only base for relative legacy reference artwork; not serialized.
        self.document.source_filename = self._runtime_source_path(filename)
        self._saved_content_hash = self.content_hash()
        self.draft_writer.clear()
        self._discard_current_drafts()
        self._invalidate_preview()
        return filename

    def save_as_copy(self, filename=None):
        """Save the current document under a new filename and switch to it."""
        self.flush_pending_edits()
        errors = layout_document.validate_document(self.document)
        if errors:
            raise LayoutEditorError('Layout is not valid: ' + '; '.join(errors[:6]))
        if filename is None:
            filename = _unique_filename(
                self.templates_dir, _sanitize_filename(self.document.name, 'layout'))
        else:
            filename = _sanitize_filename(filename, self.document.name or 'layout')
            if (self.templates_dir / filename).exists() and filename == self.filename:
                filename = _unique_filename(
                    self.templates_dir, _sanitize_filename(self.document.name, 'layout'))
        target = self.templates_dir / filename
        if target.exists():
            self._backup_before_overwrite(target)
        data = layout_document.to_storage(self.document)
        self._write_atomic(target, json.dumps(data, ensure_ascii=False, indent=2) + '\n')
        self.filename = filename
        self.document.source_filename = self._runtime_source_path(filename)
        self._saved_content_hash = self.content_hash()
        self.draft_writer.clear()
        self._discard_current_drafts()
        self._invalidate_preview()
        return filename

    def duplicate_layout(self, switch=True):
        """Save a v3 copy of the current document under a new unique filename.

        The copy is a new document: it gets a fresh document id and fresh layer
        ids so recovery drafts/undo history can never leak between the original
        and the copy. The original file (if any) is left untouched.
        """
        self.flush_pending_edits()
        errors = layout_document.validate_document(self.document)
        if errors:
            raise LayoutEditorError('Layout is not valid: ' + '; '.join(errors[:6]))
        data = layout_document.to_storage(self.document)
        data['id'] = uuid.uuid4().hex
        for layer in data['layers']:
            layer['id'] = uuid.uuid4().hex
        base_name = str(data.get('name') or 'Layout').strip() or 'Layout'
        data['name'] = f'{base_name} (copy)'[:MAX_LAYER_NAME]
        filename = _unique_filename(
            self.templates_dir, _sanitize_filename(data['name'], 'layout'))
        target = self.templates_dir / filename
        self._write_atomic(target, json.dumps(data, ensure_ascii=False, indent=2) + '\n')
        if switch:
            old_document_id = self.document.id
            self.document = layout_document.load_document(
                data, source_filename=self._runtime_source_path(filename))
            self.filename = filename
            self.revision += 1
            self._undo.clear()
            self._redo.clear()
            self._gesture_snapshot = None
            self._selected_ids = []
            self._saved_content_hash = self.content_hash()
            self.draft_writer.clear()
            self._discard_drafts_for_document_id(old_document_id)
            self._invalidate_preview()
        return filename

    def _backup_before_overwrite(self, target):
        """Back up a legacy (or unreadable) layout before an explicit v3 save."""
        legacy = False
        try:
            existing = json.loads(Path(target).read_text(encoding='utf-8'))
            version = layout_document.detect_version(existing)
            legacy = version < layout_document.SCHEMA_VERSION
        except Exception:
            legacy = True  # never destroy a file we cannot understand
        if not legacy:
            return None
        try:
            return self.recovery.backup_legacy(target)
        except Exception as exc:
            raise LayoutEditorError(
                f'Could not back up the original layout before saving: {exc}') from exc

    def _write_atomic(self, target, payload):
        target = Path(target)
        fd, temporary = tempfile.mkstemp(prefix='.layout-', suffix='.json.tmp',
                                         dir=str(target.parent))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                handle.write(payload)
            os.replace(temporary, target)
        except Exception:
            try:
                os.remove(temporary)
            except OSError:
                pass
            raise

    # -- pending inspector edits -------------------------------------------

    def set_pending_edit_flusher(self, callback):
        """Register the view callback that applies/validates pending inspector fields.

        The callback must raise :class:`LayoutEditorError` for invalid input and
        must not mutate the document before its validation succeeds.
        """
        if callback is not None and not callable(callback):
            raise TypeError('pending edit flusher must be callable or None')
        self._pending_edit_flusher = callback

    def flush_pending_edits(self):
        """Apply/validate any pending inspector edits before a durable action."""
        callback = self._pending_edit_flusher
        if callback is None:
            return False
        callback()
        return True

    # -- history / mutation plumbing ---------------------------------------

    @staticmethod
    def _clone_document(doc):
        """Clone a LayoutDocument while sharing immutable asset payload dicts by reference."""
        return layout_document.LayoutDocument(
            id=doc.id,
            name=doc.name,
            description=doc.description,
            page=copy.deepcopy(doc.page),
            print_options=copy.deepcopy(doc.print_options),
            assets=dict(doc.assets),
            layers=copy.deepcopy(doc.layers),
            source_version=doc.source_version,
            converted_from_legacy=doc.converted_from_legacy,
            source_filename=doc.source_filename,
        )

    def begin_gesture(self):
        """Start a continuous drag/resize/rotate/crop gesture (one undo entry)."""
        if self._gesture_snapshot is not None:
            return False
        self._gesture_snapshot = self._clone_document(self.document)
        self._gesture_signature = _content_signature(self.document)
        return True

    def end_gesture(self):
        """Finish a gesture; adds exactly one undo entry when content changed."""
        snapshot = self._gesture_snapshot
        signature = self._gesture_signature
        self._gesture_snapshot = None
        self._gesture_signature = None
        if snapshot is None:
            return False
        if _content_signature(self.document) == signature:
            return False
        self._undo.append(snapshot)
        if len(self._undo) > HISTORY_LIMIT:
            self._undo.pop(0)
        self._redo.clear()
        return True

    def cancel_gesture(self):
        """Abandon a gesture and restore the document it started from."""
        snapshot = self._gesture_snapshot
        self._gesture_snapshot = None
        self._gesture_signature = None
        if snapshot is None:
            return False
        self.document = snapshot
        self.revision += 1
        self._invalidate_preview()
        return True

    def _apply(self, mutator, record=True):
        """Mutate the document, tracking dirty/revision/history exactly once.

        No-ops (same content signature) change nothing at all: no undo entry,
        no revision bump, no preview invalidation. Invalid mutations that raise
        mid-way restore the previous document.
        """
        before = self._clone_document(self.document)
        before_signature = _content_signature(self.document)
        try:
            mutator(self.document)
        except Exception:
            self.document = before
            raise
        after_signature = _content_signature(self.document)
        if after_signature == before_signature:
            return False
        if self._gesture_snapshot is None and record:
            self._undo.append(before)
            if len(self._undo) > HISTORY_LIMIT:
                self._undo.pop(0)
            self._redo.clear()
        self.revision += 1
        self._invalidate_preview()
        self._request_recovery_draft()
        return True

    def _push_undo_snapshot(self, snapshot):
        self._undo.append(snapshot)
        if len(self._undo) > HISTORY_LIMIT:
            self._undo.pop(0)
        self._redo.clear()

    def can_undo(self):
        return bool(self._undo)

    def can_redo(self):
        return bool(self._redo)

    def undo(self):
        if not self._undo:
            return False
        current = copy.deepcopy(self.document)
        self.document = self._undo.pop()
        self._redo.append(current)
        self.revision += 1
        self._invalidate_preview()
        self._prune_selection()
        self._request_recovery_draft()
        return True

    def redo(self):
        if not self._redo:
            return False
        current = copy.deepcopy(self.document)
        self.document = self._redo.pop()
        self._undo.append(current)
        self.revision += 1
        self._invalidate_preview()
        self._prune_selection()
        self._request_recovery_draft()
        return True

    # -- selection ----------------------------------------------------------

    @property
    def selected_ids(self):
        return list(self._selected_ids)

    @property
    def selection(self):
        return list(self._selected_ids)

    def selected_layers(self):
        layers = []
        for layer_id in self._selected_ids:
            layer = self.get_layer(layer_id)
            if layer is not None:
                layers.append(layer)
        return layers

    def _prune_selection(self):
        existing = {layer.id for layer in self.document.layers}
        self._selected_ids = [layer_id for layer_id in self._selected_ids
                              if layer_id in existing]

    def select_only(self, layer_id):
        self._require_layer(layer_id)
        self._selected_ids = [layer_id]
        return self._selected_ids

    def toggle_selected(self, layer_id):
        self._require_layer(layer_id)
        if layer_id in self._selected_ids:
            self._selected_ids.remove(layer_id)
        else:
            self._selected_ids.append(layer_id)
        return self._selected_ids

    def set_selection(self, layer_ids):
        selected = []
        for layer_id in layer_ids or ():
            self._require_layer(layer_id)
            if layer_id not in selected:
                selected.append(layer_id)
        self._selected_ids = selected
        return self._selected_ids

    def select_all(self):
        self._selected_ids = [layer.id for layer in self.document.layers]
        return self._selected_ids

    def clear_selection(self):
        self._selected_ids = []
        return self._selected_ids

    def _require_selection(self, minimum=1):
        layers = self.selected_layers()
        if len(layers) < minimum:
            raise LayoutEditorError(
                f'Select at least {minimum} layer{"s" if minimum != 1 else ""} first')
        return layers

    # -- layer creation -----------------------------------------------------

    def _default_layer_box(self, width_ratio=0.42, height_ratio=0.18,
                           fixed_width=None, fixed_height=None):
        page = self._page()
        width = fixed_width if fixed_width is not None else int(page.width * width_ratio)
        height = fixed_height if fixed_height is not None else int(page.height * height_ratio)
        width = max(1, min(int(page.width), int(width)))
        height = max(1, min(int(page.height), int(height)))
        x = (int(page.width) - width) // 2
        y = (int(page.height) - height) // 2
        return float(x), float(y), float(width), float(height)

    def _next_layer_name(self, prefix):
        count = sum(1 for layer in self.document.layers
                    if str(layer.name).startswith(prefix))
        return f'{prefix} {count + 1}'

    def _check_layer_capacity(self):
        if len(self.document.layers) >= layout_document.MAX_LAYERS:
            raise LayoutEditorError(
                f'A layout can contain at most {layout_document.MAX_LAYERS} layers')

    def add_photo_layer(self, x=None, y=None, width=None, height=None, source=None,
                        name=None):
        self._check_layer_capacity()
        capture_count = layout_document.capture_count(self.document)
        if source is None:
            source = capture_count
        source = _as_int(source, 'capture source', 0, layout_document.MAX_CAPTURES - 1)
        if source > capture_count:
            source = capture_count
        default_x, default_y, default_w, default_h = self._default_layer_box()
        layer = layout_document.Layer(
            id=uuid.uuid4().hex,
            type='photo',
            name=str(name or self._next_layer_name('Photo'))[:MAX_LAYER_NAME],
            x=default_x if x is None else _as_number(x, 'X'),
            y=default_y if y is None else _as_number(y, 'Y'),
            width=default_w if width is None else _as_number(width, 'width'),
            height=default_h if height is None else _as_number(height, 'height'),
            rotation=0.0,
            opacity=1.0,
            visible=True,
            locked=False,
            source=source,
            crop=dict(layout_document.DEFAULT_CROP),
        )
        self._clamp_layer(layer)

        def mutate(document):
            document.layers.append(layer)

        self._apply(mutate)
        return layer.id

    def add_text_layer(self, text='Hello', x=None, y=None, width=None, height=None,
                       font_size=None, name=None):
        self._check_layer_capacity()
        page = self._page()
        size = _as_int(font_size if font_size is not None
                       else layout_document.DEFAULT_FONT_SIZE, 'font size',
                       layout_document.MIN_FONT_SIZE, layout_document.MAX_FONT_SIZE)
        default_w = int(page.width * 0.7)
        default_h = max(40, int(size * 1.6))
        default_x, default_y, _, _ = self._default_layer_box(
            fixed_width=default_w, fixed_height=default_h)
        layer = layout_document.Layer(
            id=uuid.uuid4().hex,
            type='text',
            name=str(name or self._next_layer_name('Text'))[:MAX_LAYER_NAME],
            x=default_x if x is None else _as_number(x, 'X'),
            y=default_y if y is None else _as_number(y, 'Y'),
            width=default_w if width is None else _as_number(width, 'width'),
            height=default_h if height is None else _as_number(height, 'height'),
            rotation=0.0,
            opacity=1.0,
            visible=True,
            locked=False,
            text=str(text if text is not None else 'Hello'),
            font=layout_document.DEFAULT_FONT,
            font_size=float(size),
            color=layout_document.DEFAULT_COLOR,
            align=layout_document.DEFAULT_ALIGN,
            line_spacing=float(layout_document.DEFAULT_LINE_SPACING),
            bold=False,
            italic=False,
        )
        if len(layer.text) > MAX_TEXT_LENGTH:
            raise LayoutEditorError(f'Text is too long (limit {MAX_TEXT_LENGTH} characters)')
        self._clamp_layer(layer)

        def mutate(document):
            document.layers.append(layer)

        self._apply(mutate)
        return layer.id

    def add_image_layer(self, asset_id, x=None, y=None, width=None, height=None,
                        fit='contain', name=None):
        self._check_layer_capacity()
        if not isinstance(asset_id, str) or asset_id not in self.document.assets:
            raise LayoutEditorError(f'Unknown image asset: {asset_id!r}')
        fit = str(fit or 'contain')
        if fit not in _IMAGE_FITS:
            raise LayoutEditorError(f'Image fit must be one of: {", ".join(_IMAGE_FITS)}')
        page = self._page()
        size = min(int(page.width), int(page.height) // 2)
        default_x, default_y, default_w, default_h = self._default_layer_box(
            fixed_width=size, fixed_height=size)
        layer = layout_document.Layer(
            id=uuid.uuid4().hex,
            type='image',
            name=str(name or self._next_layer_name('Image'))[:MAX_LAYER_NAME],
            x=default_x if x is None else _as_number(x, 'X'),
            y=default_y if y is None else _as_number(y, 'Y'),
            width=default_w if width is None else _as_number(width, 'width'),
            height=default_h if height is None else _as_number(height, 'height'),
            rotation=0.0,
            opacity=1.0,
            visible=True,
            locked=False,
            asset=asset_id,
            fit=fit,
        )
        self._clamp_layer(layer)

        def mutate(document):
            document.layers.append(layer)

        self._apply(mutate)
        return layer.id

    def import_asset(self, source_path):
        """Embed a PNG/JPEG file as a document asset; returns the asset id."""
        raw, image_format, size = self._read_artwork(source_path)
        self._check_artwork_limit(raw)
        captured = {}

        def mutate(document):
            asset_id = layout_document.add_asset(document, raw, os.path.basename(
                str(source_path)))
            captured['asset_id'] = asset_id
            captured['format'] = image_format
            captured['size'] = size

        self._apply(mutate)
        if 'asset_id' not in captured:  # pragma: no cover - add_asset returns an id
            raise LayoutEditorError('Could not embed artwork')
        captured.pop('format', None)
        captured.pop('size', None)
        self._last_artwork_info = {'format': image_format, 'size': list(size)}
        return captured['asset_id']

    def import_frame_artwork(self, source_path):
        """Fit embedded frame artwork to its page without losing photo areas."""
        raw, _, (width, height) = self._read_artwork(source_path)
        width = self._validate_dimension(width, 'frame width')
        height = self._validate_dimension(height, 'frame height')
        if width * height > PREVIEW_MAX_PIXELS:
            raise LayoutEditorError('Frame image is too large for editing; use an image up to 12 megapixels.')
        self._check_artwork_limit(raw)
        try:
            import io
            from PIL import Image
            with Image.open(io.BytesIO(raw)) as image:
                image.verify()
            with Image.open(io.BytesIO(raw)) as image:
                transparent = ('A' in image.getbands() or 'transparency' in image.info)
                transparent = transparent and image.convert('RGBA').getchannel('A').getextrema()[0] < 255
        except Exception as exc:
            raise LayoutEditorError(f'Cannot read frame image: {exc}') from exc

        old_page = self.document.page
        frames = [layer for layer in self.document.layers
                  if layer.type == 'image' and layer.locked and layer.x == 0
                  and layer.y == 0 and layer.width == old_page.width
                  and layer.height == old_page.height]
        existing = frames[-1 if transparent else 0] if frames else None
        if existing is None:
            self._check_layer_capacity()
        layer_id = existing.id if existing else uuid.uuid4().hex
        scale_x, scale_y = width / old_page.width, height / old_page.height

        def mutate(document):
            document.page.width, document.page.height = width, height
            for layer in document.layers:
                layer.x *= scale_x
                layer.y *= scale_y
                layer.width *= scale_x
                layer.height *= scale_y
                self._normalise_layer_box(document, layer)
            frame = next((layer for layer in document.layers if layer.id == layer_id), None)
            if frame is not None:
                document.layers.remove(frame)
                if not any(layer.type == 'image' and layer.asset == frame.asset
                           for layer in document.layers):
                    document.assets.pop(frame.asset, None)
            asset = layout_document.add_asset(document, raw, Path(source_path).name)
            frame = layout_document.Layer(
                id=layer_id, type='image', name='Frame artwork', x=0, y=0,
                width=width, height=height, rotation=0, opacity=1,
                visible=True, locked=True, asset=asset, fit='stretch')
            if transparent:
                document.layers.append(frame)
            else:
                document.layers.insert(0, frame)
            if document.name == 'Untitled Layout':
                document.name = Path(source_path).stem[:MAX_LAYER_NAME]

        self._apply(mutate)
        return {'layer_id': layer_id,
                'placement': 'overlay' if transparent else 'background'}

    def import_image_layer(self, source_path, x=None, y=None, width=None, height=None,
                           fit='contain', name=None):
        """Embed an in-app-picked PNG/JPEG and add it as an image layer atomically."""
        self._check_layer_capacity()
        raw, image_format, image_size = self._read_artwork(source_path)
        self._check_artwork_limit(raw)
        page = self._page()
        size = min(int(page.width), int(page.height) // 2)
        default_x, default_y, default_w, default_h = self._default_layer_box(
            fixed_width=size, fixed_height=size)
        created = {}

        def mutate(document):
            asset_id = layout_document.add_asset(document, raw, os.path.basename(
                str(source_path)))
            layer = layout_document.Layer(
                id=uuid.uuid4().hex,
                type='image',
                name=str(name or self._next_layer_name('Image'))[:MAX_LAYER_NAME],
                x=default_x if x is None else _as_number(x, 'X'),
                y=default_y if y is None else _as_number(y, 'Y'),
                width=default_w if width is None else _as_number(width, 'width'),
                height=default_h if height is None else _as_number(height, 'height'),
                rotation=0.0,
                opacity=1.0,
                visible=True,
                locked=False,
                asset=asset_id,
                fit=fit,
            )
            self._clamp_layer(layer)
            document.layers.append(layer)
            created['layer_id'] = layer.id

        self._apply(mutate)
        if 'layer_id' not in created:  # pragma: no cover - insertion always changes
            raise LayoutEditorError('Could not add the image layer')
        self._last_artwork_info = {'format': image_format, 'size': list(image_size)}
        return created['layer_id']

    def import_image_asset(self, layer_id, source_path):
        """Embed a replacement image file into an existing image layer."""
        layer = self._require_layer(layer_id)
        if layer.type != 'image':
            raise LayoutEditorError('Only image layers have an image asset')
        self._ensure_editable(layer)
        raw, image_format, image_size = self._read_artwork(source_path)
        self._check_artwork_limit(raw)
        captured = {}

        def mutate(document):
            asset_id = layout_document.add_asset(document, raw, os.path.basename(
                str(source_path)))
            target = document.layer_by_id(layer_id)
            target.asset = asset_id
            captured['asset_id'] = asset_id

        self._apply(mutate)
        self._last_artwork_info = {'format': image_format, 'size': list(image_size)}
        return captured.get('asset_id')

    # -- artwork helpers ----------------------------------------------------

    def _read_artwork(self, source_path):
        path = Path(str(source_path or ''))
        if not path.is_file():
            raise LayoutEditorError(f'Artwork file not found: {path}')
        try:
            with path.open('rb') as stream:
                raw = stream.read(layout_document.MAX_ASSET_LENGTH + 1)
        except OSError as exc:
            raise LayoutEditorError(f'Cannot read artwork: {exc}') from exc
        if len(raw) > layout_document.MAX_ASSET_LENGTH:
            raise LayoutEditorError('Artwork is too large (maximum 16 MiB).')
        self._check_artwork_limit(raw)
        try:
            import io
            from PIL import Image
            with Image.open(io.BytesIO(raw)) as image:
                image_format, size = image.format, image.size
        except Exception as exc:
            raise LayoutEditorError(f'Unsupported image file: {exc}') from exc
        normalized = str(image_format or '').upper()
        if normalized not in ('PNG', 'JPEG', 'JPG'):
            raise LayoutEditorError(
                f'Unsupported artwork format: {image_format} (use PNG or JPEG)')
        return raw, normalized, size

    def _check_artwork_limit(self, raw):
        if self.max_artwork_length is None:
            return
        prefix_length = len('data:image/png;base64,')
        encoded_length = 4 * ((len(raw) + 2) // 3) + prefix_length
        if encoded_length > self.max_artwork_length:
            raise LayoutEditorError(
                f'Artwork is too large ({encoded_length} base64 chars; '
                f'limit {self.max_artwork_length})')

    # -- layer mutation commands -------------------------------------------

    def _ensure_editable(self, layer):
        if layer.locked:
            raise LayoutEditorError(f'Layer {layer.name!r} is locked; unlock it to edit.')

    def _ensure_selection_editable(self, layers):
        for layer in layers:
            self._ensure_editable(layer)

    def _normalise_layer_box(self, document, layer):
        page = self._page()
        layer.width = max(1.0, min(float(layer.width), float(page.width)))
        layer.height = max(1.0, min(float(layer.height), float(page.height)))
        layer.x = _clamp(float(layer.x), 0.0, float(page.width) - layer.width)
        layer.y = _clamp(float(layer.y), 0.0, float(page.height) - layer.height)
        layer.width = float(int(round(layer.width)))
        layer.height = float(int(round(layer.height)))
        layer.x = float(int(round(layer.x)))
        layer.y = float(int(round(layer.y)))

    def _clamp_layer(self, layer):
        page = self._page()
        layer.width = max(1.0, min(float(layer.width), float(page.width)))
        layer.height = max(1.0, min(float(layer.height), float(page.height)))
        layer.x = _clamp(float(layer.x), 0.0, float(page.width) - layer.width)
        layer.y = _clamp(float(layer.y), 0.0, float(page.height) - layer.height)

    def _compact_sources(self, document):
        """Remap photo references to dense 0..n-1 preserving order and repeats."""
        photos = [layer for layer in document.layers if layer.type == 'photo']
        if not photos:
            return False
        sources = []
        for layer in photos:
            try:
                source = int(layer.source)
            except (TypeError, ValueError):
                source = 0
            sources.append(max(0, source))
        unique = sorted(set(sources))
        mapping = {value: index for index, value in enumerate(unique)}
        if all(mapping[value] == value for value in unique):
            return False
        for layer, source in zip(photos, sources):
            layer.source = mapping[source]
        return True

    def _commit_document(self, mutator, record=True, compact_sources=False):
        def wrapped(document):
            mutator(document)
            if compact_sources:
                self._compact_sources(document)

        return self._apply(wrapped, record=record)

    # -- generic validated layer update ------------------------------------

    def _validate_layer_fields(self, layer, fields):
        unknown = [key for key in fields if key not in _layer_type_fields(layer.type)]
        if unknown:
            raise LayoutEditorError(
                f'Unknown {layer.type} layer field(s): {", ".join(sorted(unknown))}')
        validated = {}
        for key, raw in fields.items():
            if key == 'name':
                name = str(raw or '').strip()
                if not name:
                    raise LayoutEditorError('Layer name must not be empty')
                validated['name'] = name[:MAX_LAYER_NAME]
            elif key in ('x', 'y', 'width', 'height'):
                number = _as_number(raw, key.upper())
                if key in ('width', 'height') and number <= 0:
                    raise LayoutEditorError(f'{key.title()} must be greater than 0')
                validated[key] = number
            elif key == 'rotation':
                validated['rotation'] = _normalise_rotation(raw)
            elif key == 'opacity':
                opacity = _as_number(raw, 'opacity')
                if not 0.0 <= opacity <= 1.0:
                    raise LayoutEditorError('Opacity must be between 0 and 1')
                validated['opacity'] = opacity
            elif key in ('visible', 'locked'):
                if not isinstance(raw, bool):
                    raise LayoutEditorError(f'{key.title()} must be true or false')
                validated[key] = raw
            elif key == 'source':
                if layer.type != 'photo':
                    raise LayoutEditorError('Only photo layers have a capture source')
                capture_count = layout_document.capture_count(self.document)
                source = _as_int(raw, 'capture source', 0,
                                 layout_document.MAX_CAPTURES - 1)
                if capture_count and source >= capture_count:
                    raise LayoutEditorError(
                        f'Capture source must be between 0 and {capture_count - 1}')
                validated['source'] = source
            elif key == 'crop':
                if layer.type != 'photo':
                    raise LayoutEditorError('Only photo layers have a crop')
                validated['crop'] = self._validate_crop(raw)
            elif key == 'asset':
                if not isinstance(raw, str) or raw not in self.document.assets:
                    raise LayoutEditorError(f'Unknown image asset: {raw!r}')
                validated['asset'] = raw
            elif key == 'fit':
                fit = str(raw or '')
                if fit not in _IMAGE_FITS:
                    raise LayoutEditorError(
                        f'Image fit must be one of: {", ".join(_IMAGE_FITS)}')
                validated['fit'] = fit
            elif key == 'text':
                if not isinstance(raw, str):
                    raise LayoutEditorError('Text must be a string')
                if len(raw) > MAX_TEXT_LENGTH:
                    raise LayoutEditorError(
                        f'Text is too long (limit {MAX_TEXT_LENGTH} characters)')
                validated['text'] = raw
            elif key == 'font':
                if not isinstance(raw, str) or not raw.strip():
                    raise LayoutEditorError('Font must not be empty')
                validated['font'] = raw.strip()[:120]
            elif key == 'font_size':
                validated['font_size'] = float(_as_int(
                    raw, 'font size', layout_document.MIN_FONT_SIZE,
                    layout_document.MAX_FONT_SIZE))
            elif key == 'color':
                if not isinstance(raw, str) or not _COLOR_RE.match(raw):
                    raise LayoutEditorError('Color must be #RRGGBB')
                validated['color'] = raw
            elif key == 'align':
                if raw not in _TEXT_ALIGNS:
                    raise LayoutEditorError(
                        f'Alignment must be one of: {", ".join(_TEXT_ALIGNS)}')
                validated['align'] = raw
            elif key == 'line_spacing':
                spacing = _as_number(raw, 'line spacing')
                if spacing <= 0:
                    raise LayoutEditorError('Line spacing must be positive')
                validated['line_spacing'] = spacing
            elif key in ('bold', 'italic'):
                if not isinstance(raw, bool):
                    raise LayoutEditorError(f'{key.title()} must be true or false')
                validated[key] = raw
        return validated

    def _validate_crop(self, raw):
        if not isinstance(raw, dict):
            raise LayoutEditorError('Crop must be an object with x, y and zoom')
        crop = dict(layout_document.DEFAULT_CROP)
        for axis in ('x', 'y'):
            if axis in raw:
                value = _as_number(raw[axis], f'crop {axis}')
                crop[axis] = _clamp(value, 0.0, 1.0)
        if 'zoom' in raw:
            zoom = _as_number(raw['zoom'], 'crop zoom')
            if not 1.0 <= zoom <= MAX_CROP_ZOOM:
                raise LayoutEditorError(
                    f'Crop zoom must be between 1 and {MAX_CROP_ZOOM:g}')
            crop['zoom'] = zoom
        return crop

    def update_layer(self, layer_id, record=True, **fields):
        """Validate + batch-update one layer (inspector flush entry point)."""
        layer = self._require_layer(layer_id)
        validated = self._validate_layer_fields(layer, fields)
        if not validated:
            return False
        editable = {key for key in validated if key not in ('visible', 'locked')}
        if editable:
            self._ensure_editable(layer)
        compact = 'source' in validated

        def mutate(document):
            target = document.layer_by_id(layer_id)
            for key, value in validated.items():
                setattr(target, key, value)
            self._normalise_layer_box(document, target)

        return self._commit_document(mutate, record=record, compact_sources=compact)

    # -- specific layer commands -------------------------------------------

    def rename_layer(self, layer_id, name):
        return self.update_layer(layer_id, name=name)

    def set_layer_visible(self, layer_id, visible):
        return self.update_layer(layer_id, visible=bool(visible))

    def set_layer_locked(self, layer_id, locked):
        return self.update_layer(layer_id, locked=bool(locked))

    def set_layer_opacity(self, layer_id, opacity):
        return self.update_layer(layer_id, opacity=opacity)

    def set_layer_geometry(self, layer_id, x=None, y=None, width=None, height=None,
                           record=True):
        fields = {}
        for key, value in (('x', x), ('y', y), ('width', width), ('height', height)):
            if value is not None:
                fields[key] = value
        if not fields:
            return False
        return self.update_layer(layer_id, record=record, **fields)

    def move_layer(self, layer_id, x, y, record=True):
        return self.set_layer_geometry(layer_id, x=x, y=y, record=record)

    def set_layer_rotation(self, layer_id, rotation, record=True):
        return self.update_layer(layer_id, record=record, rotation=rotation)

    def set_layer_type_field(self, layer_id, **fields):
        return self.update_layer(layer_id, **fields)

    def set_photo_source(self, layer_id, source, create_new=False, record=True):
        layer = self._require_layer(layer_id)
        if layer.type != 'photo':
            raise LayoutEditorError('Only photo layers have a capture source')
        self._ensure_editable(layer)
        capture_count = layout_document.capture_count(self.document)
        if create_new:
            source = min(capture_count, layout_document.MAX_CAPTURES - 1)
        source = _as_int(source, 'capture source', 0, layout_document.MAX_CAPTURES - 1)
        if not create_new and source >= capture_count:
            raise LayoutEditorError(
                f'Capture source must be between 0 and {max(0, capture_count - 1)}')

        def mutate(document):
            target = document.layer_by_id(layer_id)
            if target.source == source:
                return
            target.source = source
            self._compact_sources(document)

        return self._apply(mutate, record=record)

    def add_capture_source(self, layer_id):
        return self.set_photo_source(layer_id, None, create_new=True)

    def set_photo_crop(self, layer_id, crop_x=None, crop_y=None, zoom=None,
                       record=True):
        layer = self._require_layer(layer_id)
        if layer.type != 'photo':
            raise LayoutEditorError('Only photo layers have a crop')
        current = dict(layer.crop or layout_document.DEFAULT_CROP)
        crop = dict(current)
        if crop_x is not None:
            crop['x'] = _clamp(_as_number(crop_x, 'crop X'), 0.0, 1.0)
        if crop_y is not None:
            crop['y'] = _clamp(_as_number(crop_y, 'crop Y'), 0.0, 1.0)
        if zoom is not None:
            zoom_value = _as_number(zoom, 'crop zoom')
            crop['zoom'] = _clamp(zoom_value, 1.0, MAX_CROP_ZOOM)
        if crop == current:
            return False
        return self.update_layer(layer_id, record=record, crop=crop)

    def reset_photo_crop(self, layer_id, record=True):
        return self.set_photo_crop(layer_id, 0.5, 0.5, 1.0, record=record)

    def set_image_asset(self, layer_id, asset_id):
        return self.update_layer(layer_id, asset=asset_id)

    def set_image_fit(self, layer_id, fit):
        return self.update_layer(layer_id, fit=fit)

    def set_text_content(self, layer_id, text):
        return self.update_layer(layer_id, text=text)

    def set_text_font(self, layer_id, font):
        return self.update_layer(layer_id, font=font)

    def set_text_size(self, layer_id, font_size):
        return self.update_layer(layer_id, font_size=font_size)

    def set_text_color(self, layer_id, color):
        return self.update_layer(layer_id, color=color)

    def set_text_alignment(self, layer_id, align):
        return self.update_layer(layer_id, align=align)

    def set_text_line_spacing(self, layer_id, line_spacing):
        return self.update_layer(layer_id, line_spacing=line_spacing)

    def set_text_style(self, layer_id, bold=None, italic=None):
        fields = {}
        if bold is not None:
            fields['bold'] = bool(bold)
        if italic is not None:
            fields['italic'] = bool(italic)
        return self.update_layer(layer_id, **fields)

    def delete_layer(self, layer_id):
        layer = self._require_layer(layer_id)
        self._ensure_editable(layer)

        def mutate(document):
            document.layers = [item for item in document.layers if item.id != layer_id]
            self._compact_sources(document)

        changed = self._commit_document(mutate)
        if changed:
            self._prune_selection()
        return changed

    def delete_selected(self):
        layers = self._require_selection(1)
        self._ensure_selection_editable(layers)
        doomed = {layer.id for layer in layers}

        def mutate(document):
            document.layers = [item for item in document.layers if item.id not in doomed]
            self._compact_sources(document)

        changed = self._commit_document(mutate)
        if changed:
            self._prune_selection()
        return len(doomed) if changed else 0

    def duplicate_layer(self, layer_id):
        layer = self._require_layer(layer_id)
        self._ensure_editable(layer)
        duplicate = self._duplicated_layer(layer)

        def mutate(document):
            index = next(index for index, item in enumerate(document.layers)
                         if item.id == layer_id)
            document.layers.insert(index + 1, duplicate)
            self._compact_sources(document)

        self._commit_document(mutate)
        return duplicate.id

    def duplicate_selected(self):
        layers = self._require_selection(1)
        self._ensure_selection_editable(layers)
        duplicates = [self._duplicated_layer(layer) for layer in layers]
        identifiers = [layer.id for layer in layers]

        def mutate(document):
            for original_id, duplicate in zip(identifiers, duplicates):
                index = next(index for index, item in enumerate(document.layers)
                             if item.id == original_id)
                document.layers.insert(index + 1, duplicate)
            self._compact_sources(document)

        self._commit_document(mutate)
        self._selected_ids = [layer.id for layer in duplicates]
        return self._selected_ids

    def _duplicated_layer(self, layer):
        duplicate = copy.deepcopy(layer)
        duplicate.id = uuid.uuid4().hex
        duplicate.name = f'{layer.name} copy'[:MAX_LAYER_NAME]
        duplicate.x = float(layer.x) + 10.0
        duplicate.y = float(layer.y) + 10.0
        self._clamp_layer(duplicate)
        return duplicate

    def copy_selected(self):
        """Deep copies of the selected layers for the editor clipboard (Cmd+C)."""
        layers = self._require_selection(1)
        return [copy.deepcopy(layer) for layer in layers]

    def paste_layers(self, layers):
        """Insert copied layers above the current top layer with fresh ids (Cmd+V)."""
        if not layers:
            return []
        self._check_layer_capacity()
        if len(self.document.layers) + len(layers) > layout_document.MAX_LAYERS:
            raise LayoutEditorError(
                f'A layout can contain at most {layout_document.MAX_LAYERS} layers')
        created = []
        for layer in layers:
            if isinstance(layer, layout_document.Layer):
                duplicate = copy.deepcopy(layer)
            elif isinstance(layer, dict):
                try:
                    duplicate = layout_document.Layer(**layer)
                except TypeError as exc:
                    raise LayoutEditorError(f'Cannot paste layer: {exc}') from exc
            else:
                raise LayoutEditorError('Cannot paste this clipboard content')
            duplicate.id = uuid.uuid4().hex
            duplicate.x = float(duplicate.x) + 10.0
            duplicate.y = float(duplicate.y) + 10.0
            self._clamp_layer(duplicate)
            created.append(duplicate)

        def mutate(document):
            document.layers.extend(created)
            self._compact_sources(document)

        self._commit_document(mutate)
        self._selected_ids = [layer.id for layer in created]
        return list(self._selected_ids)

    def reorder_layer(self, layer_id, delta):
        self._require_layer(layer_id)
        index = self.layer_index(layer_id)
        if index < 0:
            return False
        target = int(_clamp(index + int(delta), 0, len(self.document.layers) - 1))
        if target == index:
            return False
        return self.move_layer_to(layer_id, target)

    def set_layers_geometry(self, updates, record=True):
        """Batch geometry update ``{layer_id: {x/y/width/height fields}}``.

        Used by canvas drags so one gesture step is a single revision/apply (and
        one undo entry overall via ``begin_gesture``/``end_gesture``).
        """
        if not updates:
            return False
        validated = {}
        for layer_id, fields in updates.items():
            layer = self._require_layer(layer_id)
            self._ensure_editable(layer)
            item = {}
            for key in ('x', 'y', 'width', 'height'):
                if key in fields and fields[key] is not None:
                    number = _as_number(fields[key], key.upper())
                    if key in ('width', 'height') and number <= 0:
                        raise LayoutEditorError(f'{key.title()} must be greater than 0')
                    item[key] = number
            if item:
                validated[layer_id] = item
        if not validated:
            return False

        def mutate(document):
            for layer_id, fields in validated.items():
                target = document.layer_by_id(layer_id)
                for key, value in fields.items():
                    setattr(target, key, value)
                self._normalise_layer_box(document, target)

        return self._apply(mutate, record=record)

    def move_layer_to(self, layer_id, index):
        self._require_layer(layer_id)
        current = self.layer_index(layer_id)
        target = int(_clamp(int(index), 0, len(self.document.layers) - 1))
        if current < 0 or target == current:
            return False

        def mutate(document):
            layer = document.layer_by_id(layer_id)
            document.layers.pop(current)
            document.layers.insert(target, layer)

        return self._apply(mutate)

    # -- multi-selection commands ------------------------------------------

    def _selection_bounds(self, layers):
        bounds = editor_geometry.selection_bounds(layers)
        if bounds is None:
            raise LayoutEditorError('Selection has no geometry')
        return bounds

    def _layer_bounds(self, layer):
        bounds = editor_geometry.selection_bounds([layer])
        return bounds if bounds is not None else (layer.x, layer.y, layer.width, layer.height)

    def align_selected(self, edge):
        if edge not in ('left', 'center', 'right', 'top', 'middle', 'bottom'):
            raise LayoutEditorError(
                'Alignment must be left/center/right/top/middle/bottom')
        layers = self._require_selection(1)
        self._ensure_selection_editable(layers)
        page = self._page()
        union = (
            (0.0, 0.0, float(page.width), float(page.height))
            if len(layers) == 1
            else self._selection_bounds(layers)
        )
        moves = []
        for layer in layers:
            bounds = self._layer_bounds(layer)
            if edge == 'left':
                delta_x = union[0] - bounds[0]
                delta_y = 0.0
            elif edge == 'center':
                delta_x = (union[0] + union[2] / 2.0) - (bounds[0] + bounds[2] / 2.0)
                delta_y = 0.0
            elif edge == 'right':
                delta_x = (union[0] + union[2]) - (bounds[0] + bounds[2])
                delta_y = 0.0
            elif edge == 'top':
                delta_x = 0.0
                delta_y = union[1] - bounds[1]
            elif edge == 'middle':
                delta_x = 0.0
                delta_y = (union[1] + union[3] / 2.0) - (bounds[1] + bounds[3] / 2.0)
            else:  # bottom
                delta_x = 0.0
                delta_y = (union[1] + union[3]) - (bounds[1] + bounds[3])
            moves.append((layer.id, delta_x, delta_y))

        def mutate(document):
            for layer_id, delta_x, delta_y in moves:
                target = document.layer_by_id(layer_id)
                target.x = _clamp(float(target.x) + delta_x, 0.0,
                                  float(page.width) - float(target.width))
                target.y = _clamp(float(target.y) + delta_y, 0.0,
                                  float(page.height) - float(target.height))
                self._normalise_layer_box(document, target)

        return self._apply(mutate)

    def distribute_selected(self, axis='horizontal'):
        if axis not in ('horizontal', 'vertical'):
            raise LayoutEditorError('Distribution axis must be horizontal or vertical')
        layers = self._require_selection(3)
        self._ensure_selection_editable(layers)
        if axis == 'horizontal':
            ordered = sorted(layers, key=lambda layer: self._layer_bounds(layer)[0])
            first_bounds = self._layer_bounds(ordered[0])
            last_bounds = self._layer_bounds(ordered[-1])
            total_span = (last_bounds[0] + last_bounds[2]) - first_bounds[0]
            total_size = sum(self._layer_bounds(layer)[2] for layer in ordered)
            gap = (total_span - total_size) / (len(ordered) - 1)
            targets = []
            cursor = first_bounds[0]
            for layer in ordered:
                bounds = self._layer_bounds(layer)
                targets.append((layer.id, cursor - bounds[0], 0.0))
                cursor += bounds[2] + gap
        else:
            ordered = sorted(layers, key=lambda layer: self._layer_bounds(layer)[1])
            first_bounds = self._layer_bounds(ordered[0])
            last_bounds = self._layer_bounds(ordered[-1])
            total_span = (last_bounds[1] + last_bounds[3]) - first_bounds[1]
            total_size = sum(self._layer_bounds(layer)[3] for layer in ordered)
            gap = (total_span - total_size) / (len(ordered) - 1)
            targets = []
            cursor = first_bounds[1]
            for layer in ordered:
                bounds = self._layer_bounds(layer)
                targets.append((layer.id, 0.0, cursor - bounds[1]))
                cursor += bounds[3] + gap
        page = self._page()

        def mutate(document):
            for layer_id, delta_x, delta_y in targets:
                target = document.layer_by_id(layer_id)
                target.x = _clamp(float(target.x) + delta_x, 0.0,
                                  float(page.width) - float(target.width))
                target.y = _clamp(float(target.y) + delta_y, 0.0,
                                  float(page.height) - float(target.height))
                self._normalise_layer_box(document, target)

        return self._apply(mutate)

    def nudge_selected(self, delta_x, delta_y):
        layers = self._require_selection(1)
        self._ensure_selection_editable(layers)
        delta_x = _as_int(delta_x, 'nudge X')
        delta_y = _as_int(delta_y, 'nudge Y')
        bounds = self._selection_bounds(layers)
        page = self._page()
        # Clamp each direction independently: a right/down nudge at the page edge
        # is a no-op, it must not "wrap" to the opposite edge.
        if delta_x > 0:
            delta_x = int(min(delta_x, float(page.width) - (bounds[0] + bounds[2])))
        elif delta_x < 0:
            delta_x = int(max(delta_x, -bounds[0]))
        if delta_y > 0:
            delta_y = int(min(delta_y, float(page.height) - (bounds[1] + bounds[3])))
        elif delta_y < 0:
            delta_y = int(max(delta_y, -bounds[1]))
        if delta_x == 0 and delta_y == 0:
            return False

        def mutate(document):
            for layer in layers:
                target = document.layer_by_id(layer.id)
                target.x = float(target.x) + delta_x
                target.y = float(target.y) + delta_y
                self._normalise_layer_box(document, target)

        return self._apply(mutate)

    move_selected = nudge_selected

    # -- preview / rendering ------------------------------------------------

    def _invalidate_preview(self):
        self._preview_cache = None
        self._preview_signature = None

    def _preview_signature_value(self):
        return (self.revision, self.foreground_visible, self.content_hash())

    def snapshot_document(self):
        """Clone of the document safe for a render worker thread (shares immutable assets)."""
        return self._clone_document(self.document)

    def render_document_snapshot(self, document, image_paths, include_foreground=True,
                                 preview_guard=False):
        """Render a document snapshot (safe to call off the UI thread)."""
        if isinstance(document, dict):
            document = layout_document.load_document(document)
        elif not isinstance(document, layout_document.LayoutDocument):
            raise LayoutEditorError('render_document_snapshot expects a LayoutDocument')
        render_document = document if include_foreground else copy.deepcopy(document)
        page = render_document.page
        if preview_guard and int(page.width) * int(page.height) > PREVIEW_MAX_PIXELS:
            raise LayoutEditorError(
                f'Page is too large for an interactive preview '
                f'({page.width}x{page.height}); reduce the dimensions or save and '
                f'render from the booth.')
        if not include_foreground:
            visible = [layer for layer in render_document.layers if layer.visible]
            if visible:
                visible[-1].visible = False
        from libs.layer_renderer import render_document as rasterize
        return rasterize(render_document, list(image_paths), proof=True)

    def sample_image_paths(self):
        count = layout_document.capture_count(self.document)
        if not self.sample_images or count <= 0:
            return []
        return [self.sample_images[index % len(self.sample_images)]
                for index in range(count)]

    def render_preview(self, force=False):
        signature = self._preview_signature_value()
        if not force and self._preview_cache is not None and self._preview_signature == signature:
            return self._preview_cache
        document = self.snapshot_document()
        canvas = self.render_document_snapshot(
            document, self.sample_image_paths(),
            include_foreground=self.foreground_visible, preview_guard=True)
        self._preview_cache = canvas
        self._preview_signature = signature
        return canvas

    def render_with_images(self, image_paths, output_path=None):
        """Final render of the current document (foreground peek never applies)."""
        document = self.snapshot_document()
        canvas = self.render_document_snapshot(
            document, list(image_paths), include_foreground=True)
        if output_path:
            from libs.file_utils import FileUtils
            FileUtils.write_image(output_path, canvas)
        return canvas

    def set_foreground_visible(self, visible):
        """Temporary preview-only 'peek under foreground' toggle (never saved)."""
        visible = bool(visible)
        if visible == self.foreground_visible:
            return False
        self.foreground_visible = visible
        self._invalidate_preview()
        return True

    # -- recovery drafts ----------------------------------------------------

    def _request_recovery_draft(self):
        if not self.dirty:
            return False
        try:
            return self.draft_writer.request(
                self.document.id, self.filename, self.layout,
                saved_content_hash=self._saved_content_hash,
                revision=self.revision)
        except (OSError, ValueError):
            return False

    def request_recovery_draft(self):
        return self._request_recovery_draft()

    def tick_recovery(self, now=None):
        """Write the debounced draft when due (driven by the screen's Clock)."""
        return self.draft_writer.tick(now)

    def flush_recovery(self, now=None):
        return self.draft_writer.flush(now)

    def find_recovery_draft(self):
        """Newest draft for the *current* document identity, or ``None``."""
        for entry in self.recovery.list_drafts():
            if entry.get('document_id') != self.document.id:
                continue
            if entry.get('source_filename') not in (None, self.filename):
                continue
            if self.filename is None and entry.get('source_filename') is not None:
                continue
            try:
                payload = self.recovery.load_draft(
                    entry.get('document_id'), entry.get('source_filename'))
            except ValueError:
                continue
            if payload is not None:
                return payload
        return None

    def list_recovery_drafts(self, include_corrupt=False):
        return self.recovery.list_drafts(include_corrupt=include_corrupt)

    @staticmethod
    def _draft_payload(entry):
        if isinstance(entry, dict) and isinstance(entry.get('document'), dict):
            return entry
        if isinstance(entry, dict) and entry.get('path'):
            payload = None
            try:
                payload = json.loads(Path(entry['path']).read_text(encoding='utf-8'))
            except (OSError, ValueError):
                payload = None
            if isinstance(payload, dict) and isinstance(payload.get('document'), dict):
                payload.setdefault('document_id', entry.get('document_id'))
                payload.setdefault('source_filename', entry.get('source_filename'))
                payload['path'] = entry['path']
                return payload
        return None

    def recover_draft(self, entry):
        """Restore a draft for the current document identity (strict isolation)."""
        payload = self._draft_payload(entry)
        if payload is None:
            raise LayoutEditorError('Draft is missing or unreadable')
        if str(payload.get('document_id') or '') != str(self.document.id):
            raise LayoutEditorError('This draft belongs to another layout document')
        source_filename = payload.get('source_filename')
        if source_filename not in (None, self.filename):
            raise LayoutEditorError('This draft belongs to another layout file')
        runtime_source = self._runtime_source_path(source_filename)
        try:
            document = layout_document.load_document(
                payload['document'], source_filename=runtime_source)
        except Exception as exc:
            raise LayoutEditorError(f'Draft could not be opened: {exc}') from exc
        errors = layout_document.validate_document(document)
        if errors:
            raise LayoutEditorError('Draft is invalid: ' + '; '.join(errors[:5]))
        self.document = document
        if (self.filename is None and source_filename
                and (self.templates_dir / source_filename).is_file()):
            self.filename = source_filename
        self.revision += 1
        self._undo.clear()
        self._redo.clear()
        self._gesture_snapshot = None
        self._selected_ids = []
        self.draft_writer.clear()
        self._invalidate_preview()
        return True

    def load_recovery_draft(self, entry):
        """Crash-recovery entry point: restore a draft into a pristine editor."""
        if self.filename is not None or self.document.layers or self.dirty:
            raise LayoutEditorError(
                'Finish or discard the current changes before recovering a draft')
        payload = self._draft_payload(entry)
        if payload is None:
            raise LayoutEditorError('Draft is missing or unreadable')
        source_filename = payload.get('source_filename')
        runtime_source = self._runtime_source_path(source_filename)
        try:
            document = layout_document.load_document(
                payload['document'], source_filename=runtime_source)
        except Exception as exc:
            raise LayoutEditorError(f'Draft could not be opened: {exc}') from exc
        errors = layout_document.validate_document(document)
        if errors:
            raise LayoutEditorError('Draft is invalid: ' + '; '.join(errors[:5]))
        filename = None
        if source_filename and (self.templates_dir / source_filename).is_file():
            try:
                saved = layout_document.load_document(
                    json.loads((self.templates_dir / source_filename).read_text(
                        encoding='utf-8')), source_filename=source_filename)
            except Exception:
                saved = None
            if saved is None or saved.id != document.id:
                raise LayoutEditorError(
                    'This draft belongs to a different layout file that now exists')
            filename = source_filename
        self.document = document
        self.filename = filename
        self.revision += 1
        self._undo.clear()
        self._redo.clear()
        self._gesture_snapshot = None
        self._selected_ids = []
        self.draft_writer.clear()
        self._invalidate_preview()
        return True

    def discard_recovery_draft(self, entry=None):
        """Discard one draft or all drafts belonging to the current document."""
        if entry is not None:
            payload = self._draft_payload(entry)
            path = entry.get('path') if isinstance(entry, dict) else entry
            if payload is None and path is None:
                return False
            try:
                if isinstance(path, Path) or path:
                    removed = self.recovery.discard_path(path)
                else:
                    removed = self.recovery.discard(
                        payload.get('document_id'), payload.get('source_filename'))
            except (OSError, ValueError):
                removed = False
            if removed and (payload is None
                            or str(payload.get('document_id')) == str(self.document.id)):
                self.draft_writer.clear()
            return bool(removed)
        removed = self._discard_drafts_for_document_id(self.document.id)
        self.draft_writer.clear()
        return bool(removed)

    def _discard_drafts_for_document_id(self, document_id):
        removed = False
        try:
            entries = self.recovery.list_drafts(include_corrupt=False)
        except OSError:
            return False
        for entry in entries:
            if str(entry.get('document_id')) != str(document_id):
                continue
            try:
                if self.recovery.discard_path(entry.get('path')):
                    removed = True
            except (OSError, ValueError):
                continue
        return removed

    def _discard_current_drafts(self):
        removed = self._discard_drafts_for_document_id(self.document.id)
        if self.filename:
            try:
                entries = self.recovery.list_drafts(include_corrupt=False)
            except OSError:
                entries = []
            for entry in entries:
                if entry.get('source_filename') != self.filename:
                    continue
                try:
                    if self.recovery.discard_path(entry.get('path')):
                        removed = True
                except (OSError, ValueError):
                    continue
        return removed

    # -- event integration --------------------------------------------------

    def capture_ready(self):
        """True only with a visible photo layer that needs at least one capture."""
        return (bool(layout_document.visible_photo_layers(self.document))
                and layout_document.capture_count(self.document) > 0)

    def enable_for_active_event(self, event_store, event_id=None):
        self.flush_pending_edits()
        if not self.capture_ready():
            raise LayoutEditorError(
                'Add at least one visible photo layer before enabling this layout '
                'for capture.')
        try:
            self.save()
        except LayoutEditorError:
            raise
        except Exception as exc:
            raise LayoutEditorError(
                f'Could not save the layout before enabling it for capture: {exc}') from exc
        if not self.filename:
            raise LayoutEditorError('The layout could not be saved; it was not enabled.')
        event_id = event_id or event_store.get_active_event_id()
        if not event_id:
            events = event_store.list_events()
            if not events:
                raise LayoutEditorError('No event exists to assign this layout to')
            event_id = events[0]['id']
        event = event_store.get_event(event_id)
        settings = event.setdefault('settings', {})
        templates = settings.setdefault('templates', [])
        if self.filename not in templates:
            templates.append(self.filename)
        event_store.save_event(event)
        return {'event_id': event_id, 'filename': self.filename,
                'templates': list(templates)}

    # -- capture metadata ---------------------------------------------------

    def get_capture_count(self):
        return layout_document.capture_count(self.document)

    def get_slot_sources(self):
        return layout_document.capture_sources(self.document)

    # -- helpers ------------------------------------------------------------

    @staticmethod
    def _validate_dimension(value, label):
        return _as_int(value, label, layout_document.MIN_PAGE_DIMENSION,
                       layout_schema.MAX_PAGE_DIMENSION)

    @staticmethod
    def _validate_dpi(value):
        return _as_int(value, 'DPI', layout_document.MIN_DPI, layout_document.MAX_DPI)

    def status_summary(self):
        photos = [layer for layer in self.document.layers if layer.type == 'photo']
        return {
            'filename': self.filename,
            'name': self.document.name,
            'document_id': self.document.id,
            'dirty': self.dirty,
            'layers': len(self.document.layers),
            'photos': len(photos),
            'captures': layout_document.capture_count(self.document),
            'page': self.document.page.to_dict(),
            'selection': list(self._selected_ids),
            'converted_from_legacy': bool(self.document.converted_from_legacy),
            'foreground_visible': self.foreground_visible,
            'can_undo': self.can_undo(),
            'can_redo': self.can_redo(),
        }
