"""Testable core of the in-app desktop layout editor.

Pure Python (no Kivy widgets): owns the layout-v2 document, undo/redo history,
artwork embedding, capture-source coherence, sample-photo preview through the real
``TemplateCollage`` renderer, save/reopen, duplication and event assignment. The Kivy
screen in ``libs/layout_editor.py`` is a thin view over this model.
"""

from __future__ import annotations

import base64
import copy
import json
import os
import re
import tempfile
from pathlib import Path

from libs import app_paths
from libs import layout_schema
from libs.template_collage import TemplateCollage

PAGE_PRESETS = {
    'strip': (600, 1800),
    'fullpage': (1800, 1200),
}
HISTORY_LIMIT = 60
# Interactive previews render through the real renderer; refuse absurd canvases so the
# booth UI cannot be frozen by a 10000x10000 custom page. Saving/final rendering is
# still allowed at the validated page size.
PREVIEW_MAX_PIXELS = 12_000_000
MIN_SLOT_SIZE = 1
_FILENAME_RE = re.compile(r'[^A-Za-z0-9._-]')
_DATA_URI_RE = re.compile(r'^data:image/(png|jpeg|jpg);base64,', re.IGNORECASE)
_MIME_BY_FORMAT = {'PNG': 'image/png', 'JPEG': 'image/jpeg', 'JPG': 'image/jpeg'}


class LayoutEditorError(ValueError):
    """A user-actionable editor error (validation, artwork, preview limits)."""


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


def _clamp_int(value, low, high, label):
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError) as exc:
        raise LayoutEditorError(f'{label} must be a number') from exc
    return max(low, min(high, number))


class LayoutEditorModel:
    """Editable layout document with history, rendering and persistence."""

    def __init__(self, templates_dir=None, sample_images=None, max_artwork_length=None):
        self.templates_dir = Path(templates_dir or app_paths.templates_dir())
        self.templates_dir.mkdir(parents=True, exist_ok=True)
        self.max_artwork_length = int(max_artwork_length or layout_schema.MAX_ARTWORK_LENGTH)
        assets = app_paths.assets_dir() / 'icons'
        self.sample_images = list(sample_images or [
            str(assets / f'dummy{index}.png') for index in range(4)
        ])
        self.layout = self._blank_layout()
        self.filename = None
        self.dirty = False
        self.foreground_visible = True
        self.revision = 0
        self._undo = []
        self._redo = []
        self._preview_cache = None
        self._preview_signature = None

    # -- document factories -------------------------------------------------

    @staticmethod
    def _blank_layout(width=600, height=1800, name='Untitled Layout'):
        return {
            'schema_version': layout_schema.SCHEMA_VERSION,
            'name': name,
            'description': '',
            'page': {'width': int(width), 'height': int(height)},
            'photos': [],
            'background': None,
            'foreground': None,
            'duplicate_horizontal': False,
            'duplicate_vertical': False,
            'print_params': {},
        }

    def new_layout(self, width=None, height=None, name='Untitled Layout'):
        if width is None or height is None:
            width, height = PAGE_PRESETS['strip']
        self.layout = self._blank_layout(
            self._validate_dimension(width, 'width'),
            self._validate_dimension(height, 'height'),
            str(name or 'Untitled Layout')[:200],
        )
        self.filename = None
        self.dirty = False
        self.foreground_visible = True
        self.revision += 1
        self._undo.clear()
        self._redo.clear()
        self._invalidate_preview()
        return self.layout

    def apply_page_preset(self, preset):
        if preset not in PAGE_PRESETS:
            raise LayoutEditorError(f'Unknown page preset: {preset}')
        self.set_page_size(*PAGE_PRESETS[preset])

    def set_page_size(self, width, height, scale_slots=True):
        width = self._validate_dimension(width, 'width')
        height = self._validate_dimension(height, 'height')
        if self.layout['page']['width'] == width and self.layout['page']['height'] == height:
            return
        old_width = self.layout['page']['width']
        old_height = self.layout['page']['height']
        self._record()
        self.layout['page'] = {'width': width, 'height': height}
        if scale_slots and old_width and old_height:
            scale_x = width / old_width
            scale_y = height / old_height
            for slot in self.layout.get('photos') or []:
                slot['x'] = _clamp_int(slot['x'] * scale_x, 0, max(0, width - 1), 'slot X')
                slot['y'] = _clamp_int(slot['y'] * scale_y, 0, max(0, height - 1), 'slot Y')
                slot['width'] = _clamp_int(slot['width'] * scale_x, 1, width - slot['x'], 'slot width')
                slot['height'] = _clamp_int(slot['height'] * scale_y, 1, height - slot['y'], 'slot height')
        self._layout_changed()

    # -- layout library -----------------------------------------------------

    def list_layouts(self):
        layouts = []
        for path in sorted(self.templates_dir.glob('*.json'), key=lambda p: p.name.lower()):
            entry = {'filename': path.name, 'name': path.stem, 'error': None}
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(data, dict) and isinstance(data.get('name'), str):
                    entry['name'] = data['name']
                if not isinstance(data, dict):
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
        if not isinstance(data, dict):
            raise LayoutEditorError(f'Layout {safe_name} is not a JSON object')
        try:
            normalized = layout_schema.normalize_layout(data)
        except ValueError as exc:
            raise LayoutEditorError(f'Cannot open layout {safe_name}: {exc}') from exc
        # Editing a legacy layout upgrades the in-memory copy to v2; the file is only
        # rewritten when the operator saves.
        normalized['schema_version'] = layout_schema.SCHEMA_VERSION
        errors = layout_schema.validate_layout(normalized)
        if errors:
            raise LayoutEditorError('Layout is invalid: ' + '; '.join(errors[:5]))
        self.layout = normalized
        self.filename = safe_name
        self.dirty = False
        self.foreground_visible = True
        self.revision += 1
        self._undo.clear()
        self._redo.clear()
        self._invalidate_preview()
        return self.layout

    def save(self, filename=None):
        self.compact_sources()
        data = copy.deepcopy(self.layout)
        data['schema_version'] = layout_schema.SCHEMA_VERSION
        errors = layout_schema.validate_layout(data)
        if errors:
            raise LayoutEditorError('Layout is not valid: ' + '; '.join(errors[:6]))
        if filename is None:
            filename = self.filename or _sanitize_filename(data.get('name'), 'layout')
            if not self.filename:
                filename = _unique_filename(self.templates_dir, filename)
        else:
            filename = _sanitize_filename(filename, data.get('name') or 'layout')
        target = self.templates_dir / filename
        payload = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
        fd, temporary = tempfile.mkstemp(prefix='.layout-', suffix='.json.tmp', dir=str(self.templates_dir))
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
        self.layout = data
        self.filename = filename
        self.dirty = False
        self._invalidate_preview()
        return filename

    def duplicate_layout(self, switch=True):
        """Save a copy of the current document under a new unique filename."""
        copy_data = copy.deepcopy(self.layout)
        copy_data['schema_version'] = layout_schema.SCHEMA_VERSION
        base_name = str(copy_data.get('name') or 'Layout').strip() or 'Layout'
        copy_data['name'] = f'{base_name} (copy)'[:200]
        errors = layout_schema.validate_layout(copy_data)
        if errors:
            raise LayoutEditorError('Layout is not valid: ' + '; '.join(errors[:6]))
        filename = _unique_filename(self.templates_dir, _sanitize_filename(copy_data['name'], 'layout'))
        target = self.templates_dir / filename
        temporary = target.with_name(target.name + '.tmp')
        with open(temporary, 'w', encoding='utf-8') as handle:
            json.dump(copy_data, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
        os.replace(temporary, target)
        if switch:
            self.layout = copy_data
            self.filename = filename
            self.dirty = False
            self.revision += 1
            self._undo.clear()
            self._redo.clear()
            self._invalidate_preview()
        return filename

    # -- history ------------------------------------------------------------

    def _record(self):
        self._undo.append(copy.deepcopy(self.layout))
        if len(self._undo) > HISTORY_LIMIT:
            self._undo.pop(0)
        self._redo.clear()

    def _layout_changed(self):
        self.dirty = True
        self.revision += 1
        self._invalidate_preview()

    def begin_gesture(self):
        """Push one undo snapshot at the start of a continuous drag/resize."""
        self._record()

    def snapshot_layout(self):
        return copy.deepcopy(self.layout)

    def can_undo(self):
        return bool(self._undo)

    def can_redo(self):
        return bool(self._redo)

    def undo(self):
        if not self._undo:
            return False
        self._redo.append(copy.deepcopy(self.layout))
        self.layout = self._undo.pop()
        self.dirty = True
        self.revision += 1
        self._invalidate_preview()
        return True

    def redo(self):
        if not self._redo:
            return False
        self._undo.append(copy.deepcopy(self.layout))
        self.layout = self._redo.pop()
        self.dirty = True
        self.revision += 1
        self._invalidate_preview()
        return True

    # -- page/name ----------------------------------------------------------

    def set_name(self, name):
        name = str(name or '').strip()
        if not name:
            raise LayoutEditorError('Layout name must not be empty')
        if name == self.layout.get('name'):
            return
        self._record()
        self.layout['name'] = name[:200]
        self._layout_changed()

    def set_duplicate_flags(self, horizontal=None, vertical=None):
        changed = False
        for key, value in (('duplicate_horizontal', horizontal), ('duplicate_vertical', vertical)):
            if value is not None and bool(value) != bool(self.layout.get(key)):
                if not changed:
                    self._record()
                    changed = True
                self.layout[key] = bool(value)
        if changed:
            self._layout_changed()

    # -- artwork ------------------------------------------------------------

    @staticmethod
    def _read_image_format(path):
        try:
            from PIL import Image
            with Image.open(path) as image:
                return image.format, image.size, image.mode
        except Exception as exc:
            raise LayoutEditorError(f'Unsupported image file: {exc}') from exc

    def import_artwork(self, source_path, layer):
        if layer not in ('background', 'foreground'):
            raise LayoutEditorError("Artwork layer must be 'background' or 'foreground'")
        path = Path(str(source_path or ''))
        if not path.is_file():
            raise LayoutEditorError(f'Artwork file not found: {path}')
        image_format, size, mode = self._read_image_format(path)
        mime = _MIME_BY_FORMAT.get(str(image_format or '').upper())
        if not mime:
            raise LayoutEditorError(f'Unsupported artwork format: {image_format} (use PNG or JPEG)')
        raw = path.read_bytes()
        encoded = base64.b64encode(raw).decode('ascii')
        length = len(encoded)
        if length > self.max_artwork_length:
            raise LayoutEditorError(
                f'Artwork is too large ({length} base64 chars; limit {self.max_artwork_length})')
        data_uri = f'data:{mime};base64,{encoded}'
        self._record()
        self.layout[layer] = data_uri
        self._layout_changed()
        return {'layer': layer, 'format': image_format, 'size': list(size),
                'mode': mode, 'data_uri_length': length}

    def clear_artwork(self, layer):
        if layer not in ('background', 'foreground'):
            raise LayoutEditorError("Artwork layer must be 'background' or 'foreground'")
        if self.layout.get(layer) is None:
            return
        self._record()
        self.layout[layer] = None
        self._layout_changed()

    def artwork_info(self, layer):
        value = self.layout.get(layer)
        if not value:
            return None
        if str(value).startswith('data:image/'):
            return {'embedded': True, 'length': len(str(value))}
        return {'embedded': False, 'reference': str(value)}

    def set_foreground_visible(self, visible):
        self.foreground_visible = bool(visible)
        self._invalidate_preview()

    # -- slots --------------------------------------------------------------

    def _slot(self, index):
        slots = self.layout.get('photos') or []
        if not isinstance(index, int) or index < 0 or index >= len(slots):
            raise LayoutEditorError(f'No photo slot selected (index {index!r})')
        return slots[index]

    def get_capture_count(self):
        return layout_schema.get_capture_count(self.layout)

    def get_slot_sources(self):
        return layout_schema.get_slot_sources(self.layout)

    def add_slot(self, x=None, y=None, width=None, height=None, source=None):
        page = self.layout['page']
        slot_width = _clamp_int(width if width is not None else int(page['width'] * 0.42),
                                MIN_SLOT_SIZE, page['width'], 'slot width')
        slot_height = _clamp_int(height if height is not None else int(page['height'] * 0.18),
                                 MIN_SLOT_SIZE, page['height'], 'slot height')
        slot_x = _clamp_int(x if x is not None else (page['width'] - slot_width) // 2,
                            0, max(0, page['width'] - slot_width), 'slot X')
        slot_y = _clamp_int(y if y is not None else (page['height'] - slot_height) // 2,
                            0, max(0, page['height'] - slot_height), 'slot Y')
        self._record()
        capture_count = self.get_capture_count()
        if source is None:
            source = capture_count
        source = _clamp_int(source, 0, layout_schema.MAX_CAPTURES - 1, 'capture source')
        self.layout.setdefault('photos', []).append({
            'x': slot_x, 'y': slot_y, 'width': slot_width, 'height': slot_height,
            'source': source, 'crop': dict(layout_schema.DEFAULT_CROP),
        })
        self.compact_sources(record=False)
        self._layout_changed()
        return len(self.layout['photos']) - 1

    def delete_slot(self, index):
        self._slot(index)
        self._record()
        del self.layout['photos'][index]
        self.compact_sources(record=False)
        self._layout_changed()

    def duplicate_slot(self, index):
        slot = self._slot(index)
        self._record()
        duplicate = copy.deepcopy(slot)
        page = self.layout['page']
        duplicate['x'] = _clamp_int(slot['x'] + 10, 0, max(0, page['width'] - slot['width']), 'slot X')
        duplicate['y'] = _clamp_int(slot['y'] + 10, 0, max(0, page['height'] - slot['height']), 'slot Y')
        self.layout['photos'].insert(index + 1, duplicate)
        self.compact_sources(record=False)
        self._layout_changed()
        return index + 1

    def set_slot_geometry(self, index, x=None, y=None, width=None, height=None, record=True):
        slot = self._slot(index)
        page = self.layout['page']
        current = {key: int(slot[key]) for key in ('x', 'y', 'width', 'height')}
        new_x = _clamp_int(x, 0, page['width'] - 1, 'slot X') if x is not None else current['x']
        new_y = _clamp_int(y, 0, page['height'] - 1, 'slot Y') if y is not None else current['y']
        new_width = (_clamp_int(width, MIN_SLOT_SIZE, page['width'] - new_x, 'slot width')
                     if width is not None else min(current['width'], page['width'] - new_x))
        new_height = (_clamp_int(height, MIN_SLOT_SIZE, page['height'] - new_y, 'slot height')
                      if height is not None else min(current['height'], page['height'] - new_y))
        new_x = min(new_x, page['width'] - new_width)
        new_y = min(new_y, page['height'] - new_height)
        updated = {'x': new_x, 'y': new_y, 'width': max(1, new_width), 'height': max(1, new_height)}
        if updated == current:
            return
        if record:
            self._record()
        slot.update(updated)
        self._layout_changed()

    def move_slot(self, index, x, y):
        slot = self._slot(index)
        self.set_slot_geometry(index, x=x, y=y, width=slot['width'], height=slot['height'])

    def resize_slot(self, index, width, height):
        slot = self._slot(index)
        self.set_slot_geometry(index, x=slot['x'], y=slot['y'], width=width, height=height)

    def set_slot_source(self, index, source, create_new=False):
        slot = self._slot(index)
        capture_count = self.get_capture_count()
        if create_new:
            source = min(capture_count, layout_schema.MAX_CAPTURES - 1)
        else:
            source = _clamp_int(source, 0, max(0, capture_count - 1), 'capture source')
        if slot.get('source') == source:
            return
        self._record()
        slot['source'] = source
        self.compact_sources(record=False)
        self._layout_changed()

    def add_capture_source(self, index):
        self.set_slot_source(index, self.get_capture_count(), create_new=True)

    def set_slot_crop(self, index, crop_x=None, crop_y=None, zoom=None, record=True):
        slot = self._slot(index)
        crop = layout_schema.normalize_crop(slot.get('crop'))
        updated = dict(crop)
        if crop_x is not None:
            updated['x'] = max(0.0, min(1.0, float(crop_x)))
        if crop_y is not None:
            updated['y'] = max(0.0, min(1.0, float(crop_y)))
        if zoom is not None:
            updated['zoom'] = max(layout_schema.MIN_CROP_ZOOM, min(8.0, float(zoom)))
        if updated == crop:
            return
        if record:
            self._record()
        slot['crop'] = updated
        self._layout_changed()

    def compact_sources(self, record=False):
        """Remap references to dense 0..n-1, preserving order and repeats."""
        slots = self.layout.get('photos') or []
        if not slots:
            return
        sources = [int(slot.get('source', index)) for index, slot in enumerate(slots)]
        unique = sorted(set(sources))
        mapping = {value: index for index, value in enumerate(unique)}
        if all(mapping[value] == value for value in unique):
            return
        if record:
            self._record()
        for slot, source in zip(slots, sources):
            slot['source'] = mapping[source]
        self._layout_changed()

    # -- preview / rendering ------------------------------------------------

    def _invalidate_preview(self):
        self._preview_cache = None
        self._preview_signature = None

    def _preview_signature_value(self):
        return (self.revision, self.foreground_visible)

    def _layout_for_render(self, include_foreground=True):
        data = copy.deepcopy(self.layout)
        data['schema_version'] = layout_schema.SCHEMA_VERSION
        if not include_foreground:
            data['foreground'] = None
        return data

    def _render_with_template(self, data, image_paths, with_preview_guard=False):
        width = data['page']['width']
        height = data['page']['height']
        if with_preview_guard and width * height > PREVIEW_MAX_PIXELS:
            raise LayoutEditorError(
                f'Page is too large for an interactive preview ({width}x{height}); '
                'reduce the dimensions or save and render from the booth.')
        fd, temporary = tempfile.mkstemp(prefix='.layout-render-', suffix='.json',
                                         dir=str(self.templates_dir))
        os.close(fd)
        try:
            with open(temporary, 'w', encoding='utf-8') as handle:
                json.dump(data, handle, ensure_ascii=False)
            collage = TemplateCollage(temporary)
            return collage.assemble(list(image_paths))
        finally:
            try:
                os.remove(temporary)
            except OSError:
                pass

    def sample_image_paths(self):
        count = self.get_capture_count()
        if not self.sample_images:
            return []
        return [self.sample_images[index % len(self.sample_images)] for index in range(count)]

    def render_layout_snapshot(self, data, image_paths, include_foreground=True, preview_guard=False):
        """Render a copied layout document (safe to call off the UI thread)."""
        snapshot = copy.deepcopy(data)
        snapshot['schema_version'] = layout_schema.SCHEMA_VERSION
        if not include_foreground:
            snapshot['foreground'] = None
        return self._render_with_template(
            snapshot, list(image_paths), with_preview_guard=preview_guard)

    def render_preview(self, force=False):
        signature = self._preview_signature_value()
        if not force and self._preview_cache is not None and self._preview_signature == signature:
            return self._preview_cache
        data = self._layout_for_render(include_foreground=self.foreground_visible)
        canvas = self._render_with_template(data, self.sample_image_paths(), with_preview_guard=True)
        self._preview_cache = canvas
        self._preview_signature = signature
        return canvas

    def render_with_images(self, image_paths, output_path=None):
        data = self._layout_for_render(include_foreground=True)
        canvas = self._render_with_template(data, image_paths)
        if output_path:
            from libs.file_utils import FileUtils
            FileUtils.write_image(output_path, canvas)
        return canvas

    # -- event integration --------------------------------------------------

    def capture_ready(self):
        """True only when the layout needs at least one photo and has photo content."""
        if not (self.layout.get('photos') or []):
            return False
        return self.get_capture_count() > 0

    def enable_for_active_event(self, event_store, event_id=None):
        if not self.capture_ready():
            raise LayoutEditorError(
                'Add at least one photo slot before enabling this layout for capture.')
        # Always persist the current composition first (including unsaved edits).
        # If saving fails, the exception propagates before the event is touched.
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

    # -- helpers ------------------------------------------------------------

    @staticmethod
    def _validate_dimension(value, label):
        value = _clamp_int(value, layout_schema.MIN_PAGE_DIMENSION,
                           layout_schema.MAX_PAGE_DIMENSION, label)
        return value

    def status_summary(self):
        slots = len(self.layout.get('photos') or [])
        return {
            'filename': self.filename,
            'name': self.layout.get('name'),
            'dirty': self.dirty,
            'slots': slots,
            'captures': self.get_capture_count(),
            'page': dict(self.layout.get('page') or {}),
            'background': self.artwork_info('background'),
            'foreground': self.artwork_info('foreground'),
            'foreground_visible': self.foreground_visible,
            'can_undo': self.can_undo(),
            'can_redo': self.can_redo(),
        }
