"""Testable core of the desktop InfiBooth event setup screen.

Pure Python (no Kivy widgets): wraps the existing :class:`libs.events.EventStore`
so the native event screen can list/create/duplicate/rename/activate events,
edit their settings/branding/layout whitelist atomically, and run a preflight
that separates "cannot author" from "cannot launch the capture booth".

No HTTP API, no camera access, no filesystem outside the configured event store
and templates directory. The Kivy screen in ``libs/event_editor.py`` is a thin
view over this model.
"""

from __future__ import annotations

import copy
import json
import re
import shutil
from pathlib import Path

from libs import app_paths, layout_schema
from libs.events import (
    DEFAULT_BRANDING,
    DEFAULT_SETTINGS,
    EventStore,
    TIMING_BOUNDS,
    effective_timing,
    validate_event,
)

LAYOUT_FILENAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._ -]{0,127}\.json$')
DATA_URI_PREFIXES = ('data:image/png;base64,', 'data:image/jpeg;base64,', 'data:image/jpg;base64,')
MIN_FREE_STORAGE_GB = 1.0
_UNSET = object()

SEVERITY_ERROR = 'error'
SEVERITY_WARNING = 'warning'


class EventEditorError(ValueError):
    """A user-actionable event setup error (validation, storage, session safety)."""


def _issue(code, message, *, severity=SEVERITY_ERROR, blocks_launch=True,
           blocks_authoring=False, context=None):
    return {
        'code': code,
        'message': message,
        'severity': severity,
        'blocks_launch': bool(blocks_launch),
        'blocks_authoring': bool(blocks_authoring),
        'context': dict(context or {}),
    }


def _is_data_uri(value):
    if not isinstance(value, str):
        return False
    lowered = value.strip().lower()
    return any(lowered.startswith(prefix) for prefix in DATA_URI_PREFIXES)


def validate_layout_filename(filename):
    """Validate a bare layout JSON file name (no directories/traversal)."""
    if not isinstance(filename, str) or not filename:
        raise EventEditorError('Choose a layout file name.')
    if filename != filename.strip():
        raise EventEditorError('Layout file names must not have leading/trailing spaces.')
    if '/' in filename or '\\' in filename or filename in ('.', '..'):
        raise EventEditorError('Layout file names must be bare file names, not paths.')
    if len(filename) > 128 or not LAYOUT_FILENAME_RE.fullmatch(filename):
        raise EventEditorError('Layout file names may only use letters, numbers, ".", "_", "-" and spaces.')
    return filename


class EventEditorModel:
    """Event list + draft editing + preflight on top of the existing EventStore."""

    def __init__(self, event_store=None, templates_dir=None):
        self.event_store = event_store
        self.templates_dir = Path(templates_dir) if templates_dir is not None else Path(app_paths.templates_dir())
        self.current_event_id = None
        self.draft = None
        self.baseline = None

    # -- event list / selection -------------------------------------------

    def _require_store(self):
        if self.event_store is None:
            raise EventEditorError('Event storage is unavailable; check the events data directory.')
        return self.event_store

    def list_events(self):
        store = self._require_store()
        try:
            return store.list_events()
        except Exception as exc:
            raise EventEditorError(f'Could not load events: {exc}') from exc

    def active_event_id(self):
        store = self._require_store()
        try:
            return store.get_active_event_id()
        except Exception as exc:
            raise EventEditorError(f'Could not read the active event: {exc}') from exc

    def active_event(self):
        event_id = self.active_event_id()
        if event_id is None:
            return None
        return self._require_store().get_event(event_id)

    def select_event(self, event_id):
        store = self._require_store()
        try:
            event = store.get_event(event_id)
        except FileNotFoundError as exc:
            raise EventEditorError('That event no longer exists.') from exc
        except ValueError as exc:
            raise EventEditorError(f'That event file is invalid: {exc}') from exc
        self.current_event_id = event['id']
        self.draft = copy.deepcopy(event)
        self.baseline = copy.deepcopy(event)
        return event

    def _select_after_store_change(self, event):
        self.current_event_id = event['id']
        self.draft = copy.deepcopy(event)
        self.baseline = copy.deepcopy(event)
        return event

    @property
    def dirty(self):
        return self.draft is not None and self.baseline is not None and self.draft != self.baseline

    def discard(self):
        if self.current_event_id is None:
            return None
        return self.select_event(self.current_event_id)

    def reload(self):
        return self.discard()

    # -- create / duplicate / rename / activate ---------------------------

    def _default_new_settings(self, settings=None):
        merged = copy.deepcopy(DEFAULT_SETTINGS)
        merged.update(copy.deepcopy(settings or {}))
        timing = effective_timing(merged)
        for field, value in timing.items():
            if field != 'countdown' and field in TIMING_BOUNDS:
                merged.setdefault(field, value)
        return merged

    def create_event(self, name, settings=None, branding=None, active_session=None):
        self._raise_if_change_blocked(active_session)
        store = self._require_store()
        try:
            event = store.create_event(
                name,
                settings=self._default_new_settings(settings),
                branding=branding,
            )
        except ValueError as exc:
            raise EventEditorError(str(exc)) from exc
        except Exception as exc:
            raise EventEditorError(f'Could not create the event: {exc}') from exc
        return self._select_after_store_change(event)

    def duplicate_event(self, event_id=None, name=None, active_session=None):
        self._raise_if_change_blocked(active_session)
        store = self._require_store()
        event_id = event_id or self.current_event_id
        if event_id is None:
            raise EventEditorError('Select an event to duplicate first.')
        try:
            duplicate = store.duplicate_event(event_id, name=name)
        except FileNotFoundError as exc:
            raise EventEditorError('That event no longer exists.') from exc
        except ValueError as exc:
            raise EventEditorError(str(exc)) from exc
        except Exception as exc:
            raise EventEditorError(f'Could not duplicate the event: {exc}') from exc
        return self._select_after_store_change(duplicate)

    def rename_event(self, event_id, name, active_session=None):
        self._raise_if_change_blocked(active_session)
        store = self._require_store()
        try:
            event = store.get_event(event_id)
            candidate = copy.deepcopy(event)
            candidate['name'] = name
            validated = validate_event(candidate)
            saved = store.save_event(validated)
        except FileNotFoundError as exc:
            raise EventEditorError('That event no longer exists.') from exc
        except ValueError as exc:
            raise EventEditorError(str(exc)) from exc
        except Exception as exc:
            raise EventEditorError(f'Could not rename the event: {exc}') from exc
        if event_id == self.current_event_id:
            self.draft = copy.deepcopy(saved)
            self.baseline = copy.deepcopy(saved)
        return saved

    def activate_event(self, event_id, active_session=None):
        self._raise_if_change_blocked(active_session)
        store = self._require_store()
        # Persist pending edits of the currently edited event before switching,
        # so an unsaved draft is never silently lost or activated stale.
        if self.current_event_id is not None and self.dirty:
            self.save(active_session=active_session)
        try:
            store.get_event(event_id)
            store.set_active_event_id(event_id)
            event = store.get_event(event_id)
        except FileNotFoundError as exc:
            raise EventEditorError('That event no longer exists.') from exc
        except ValueError as exc:
            raise EventEditorError(str(exc)) from exc
        except Exception as exc:
            raise EventEditorError(f'Could not activate the event: {exc}') from exc
        self.current_event_id = event['id']
        self.draft = copy.deepcopy(event)
        self.baseline = copy.deepcopy(event)
        return event

    # -- draft edits -------------------------------------------------------

    def _apply_draft_change(self, mutator, error_prefix='Invalid event settings'):
        if self.draft is None:
            raise EventEditorError('Select or create an event first.')
        candidate = copy.deepcopy(self.draft)
        mutator(candidate)
        try:
            validated = validate_event(candidate)
        except ValueError as exc:
            raise EventEditorError(f'{error_prefix}: {exc}') from exc
        self.draft = validated
        return self.draft

    def set_name(self, name):
        return self._apply_draft_change(lambda event: event.__setitem__('name', name))

    def set_timing(self, countdown=None, countdown_first=None, countdown_next=None,
                   confirm_timeout_seconds=None, review_timeout_seconds=None):
        values = {
            'countdown': countdown,
            'countdown_first': countdown_first,
            'countdown_next': countdown_next,
            'confirm_timeout_seconds': confirm_timeout_seconds,
            'review_timeout_seconds': review_timeout_seconds,
        }

        def mutate(event):
            settings = event.setdefault('settings', {})
            for field, value in values.items():
                if value is None:
                    continue
                if field == 'countdown':
                    settings[field] = value
                else:
                    minimum, maximum = TIMING_BOUNDS[field]
                    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
                        raise EventEditorError(
                            f'{field.replace("_", " ").title()} must be a whole number between '
                            f'{minimum} and {maximum}.')
                    settings[field] = value

        return self._apply_draft_change(mutate, error_prefix='Invalid timing settings')

    def set_branding(self, title=None, subtitle=None, accent_color=None, logo=_UNSET):
        # ``logo=None`` explicitly clears the logo; omitting it keeps the value.

        def mutate(event):
            branding = event.setdefault('branding', copy.deepcopy(DEFAULT_BRANDING))
            if title is not None:
                branding['title'] = title
            if subtitle is not None:
                branding['subtitle'] = subtitle
            if accent_color is not None:
                branding['accent_color'] = accent_color
            if logo is not _UNSET:
                branding['logo'] = logo

        return self._apply_draft_change(mutate, error_prefix='Invalid branding')

    def set_filters(self, enabled):
        return self._apply_draft_change(
            lambda event: event.setdefault('settings', {}).__setitem__('filters', bool(enabled)),
            error_prefix='Invalid filter setting',
        )

    def set_print_enabled(self, enabled):
        return self._apply_draft_change(
            lambda event: event.setdefault('settings', {}).__setitem__('print_enabled', bool(enabled)),
            error_prefix='Invalid print setting',
        )

    def set_share_enabled(self, enabled):
        return self._apply_draft_change(
            lambda event: event.setdefault('settings', {}).__setitem__('share_enabled', bool(enabled)),
            error_prefix='Invalid sharing setting',
        )

    def set_public_gallery(self, enabled):
        return self._apply_draft_change(
            lambda event: event.setdefault('settings', {}).__setitem__('public_gallery', bool(enabled)),
            error_prefix='Invalid public gallery setting',
        )

    def assign_layout(self, filename):
        filename = validate_layout_filename(filename)

        def mutate(event):
            templates = event.setdefault('settings', {}).setdefault('templates', [])
            if filename not in templates:
                templates.append(filename)

        return self._apply_draft_change(mutate, error_prefix='Invalid layout assignment')

    def unassign_layout(self, filename):
        def mutate(event):
            templates = event.setdefault('settings', {}).setdefault('templates', [])
            if filename in templates:
                templates.remove(filename)

        return self._apply_draft_change(mutate, error_prefix='Invalid layout assignment')

    # -- external frame-assignment reconciliation -------------------------

    def reconcile_layout_assignment(self, event_id, filename):
        """Persist a frame assignment and merge it into an open event draft.

        Used by the frame editor's *Save & use for event*: the stored event
        receives the assignment immediately. When this model holds an open draft
        for the same event, only ``settings.templates`` is reconciled (draft and
        baseline); all unrelated pending fields are preserved and later saving
        that draft cannot revert the assignment. Drafts for other events are
        untouched. Pending unsaved assignment edits in the draft are kept (a
        frame the operator removed is not silently re-added unless it is the
        explicit target of this call or was assigned externally after the
        baseline).
        """
        store = self._require_store()
        filename = validate_layout_filename(filename)
        try:
            stored = store.get_event(event_id)
        except FileNotFoundError as exc:
            raise EventEditorError('That event no longer exists.') from exc
        except ValueError as exc:
            raise EventEditorError(f'That event file is invalid: {exc}') from exc

        candidate = copy.deepcopy(stored)
        templates = candidate.setdefault('settings', {}).setdefault('templates', [])
        if filename not in templates:
            templates.append(filename)
        try:
            validated = validate_event(candidate)
        except ValueError as exc:
            raise EventEditorError(f'Invalid layout assignment: {exc}') from exc
        try:
            saved = store.save_event(validated)
        except FileNotFoundError as exc:
            raise EventEditorError('That event no longer exists.') from exc
        except ValueError as exc:
            raise EventEditorError(f'Invalid event settings: {exc}') from exc
        except Exception as exc:
            raise EventEditorError(f'Could not assign the layout: {exc}') from exc

        saved_templates = list((saved.get('settings') or {}).get('templates') or [])
        draft_updated = (self.draft is not None
                         and self.current_event_id == saved.get('id'))
        if draft_updated:
            baseline = self.baseline if isinstance(self.baseline, dict) else {}
            baseline_templates = list(
                ((baseline.get('settings') or {}).get('templates')) or [])
            draft_templates = list(
                ((self.draft.get('settings') or {}).get('templates')) or [])
            merged = list(draft_templates)
            for item in saved_templates:
                # External additions since the draft baseline are merged; frames
                # the operator removed only in the draft stay removed.
                if item in baseline_templates:
                    continue
                if item not in merged:
                    merged.append(item)
            if filename not in merged:
                merged.append(filename)
            self.draft.setdefault('settings', {})['templates'] = merged
            baseline_merged = list(baseline_templates)
            for item in saved_templates:
                if item not in baseline_merged:
                    baseline_merged.append(item)
            if filename not in baseline_merged:
                baseline_merged.append(filename)
            if isinstance(self.baseline, dict):
                self.baseline.setdefault('settings', {})['templates'] = baseline_merged
        return {
            'event_id': saved.get('id'),
            'event_name': saved.get('name') or saved.get('id'),
            'filename': filename,
            'templates': saved_templates,
            'draft_updated': draft_updated,
        }

    def _merge_external_assignments(self):
        """Merge frame assignments made elsewhere after this draft was loaded.

        Prevents saving an older draft from silently reverting a frame assigned
        from the editor or another path; only external *additions* are merged,
        so an operator's deliberate pending removal is not resurrected.
        """
        if self.draft is None or self.current_event_id is None:
            return False
        try:
            stored = self._require_store().get_event(self.current_event_id)
        except Exception:
            return False
        baseline = self.baseline if isinstance(self.baseline, dict) else {}
        baseline_templates = list(((baseline.get('settings') or {}).get('templates')) or [])
        stored_templates = list(((stored.get('settings') or {}).get('templates')) or [])
        draft_templates = list(((self.draft.get('settings') or {}).get('templates')) or [])
        changed = False
        for item in stored_templates:
            if item in baseline_templates or item in draft_templates:
                continue
            draft_templates.append(item)
            changed = True
        if changed:
            self.draft.setdefault('settings', {})['templates'] = draft_templates
        return changed

    def effective_timing(self, event=None):
        event = event if isinstance(event, dict) else self.draft
        settings = (event or {}).get('settings') or {}
        return effective_timing(settings)

    # -- save --------------------------------------------------------------

    def save(self, active_session=None):
        self._raise_if_change_blocked(active_session)
        if self.draft is None:
            raise EventEditorError('Select or create an event first.')
        store = self._require_store()
        self._merge_external_assignments()
        try:
            validated = validate_event(self.draft)
        except ValueError as exc:
            raise EventEditorError(f'Invalid event settings: {exc}') from exc
        try:
            saved = store.save_event(validated)
        except FileNotFoundError as exc:
            raise EventEditorError('That event no longer exists.') from exc
        except ValueError as exc:
            raise EventEditorError(f'Invalid event settings: {exc}') from exc
        except Exception as exc:
            raise EventEditorError(f'Could not save the event: {exc}') from exc
        self.draft = copy.deepcopy(saved)
        self.baseline = copy.deepcopy(saved)
        return saved

    # -- session safety ----------------------------------------------------

    @staticmethod
    def change_blocked_reason(active_session):
        """Return why editing/activating is blocked, or None when allowed."""
        if active_session is None:
            return None
        if isinstance(active_session, dict):
            status = active_session.get('status')
        else:
            status = getattr(active_session, 'status', None)
        if status == 'active':
            return ('A guest session is running. Finish it before editing or activating '
                    'another event; the running session keeps its frozen snapshot.')
        return None

    def _raise_if_change_blocked(self, active_session):
        reason = self.change_blocked_reason(active_session)
        if reason is not None:
            raise EventEditorError(reason)

    # -- layout inspection / preflight ------------------------------------

    def _resolve_artwork_reference(self, reference):
        """Return the artwork file path when it exists, else None."""
        if _is_data_uri(reference):
            return None
        if not isinstance(reference, str) or not reference.strip():
            return None
        candidate = Path(reference.strip())
        if candidate.is_absolute():
            return candidate if candidate.is_file() else None
        resolved = (self.templates_dir / candidate).resolve()
        try:
            resolved.relative_to(self.templates_dir.resolve())
        except ValueError:
            return None
        return resolved if resolved.is_file() else None

    def _inspect_v3_layout(self, filename, data, issues):
        try:
            from libs import layout_document
        except Exception:
            issues.append(_issue(
                'layout_v3_unavailable',
                f'{filename}: this layered (v3) layout needs the v3 layout module, which is unavailable.',
                context={'filename': filename},
            ))
            return {'captures': None, 'visible_photos': None, 'version': 3}
        try:
            document = layout_document.load_document(data, source_filename=filename)
        except Exception as exc:
            issues.append(_issue(
                'layout_invalid',
                f'{filename}: could not be read as a layered layout ({exc}).',
                context={'filename': filename},
            ))
            return {'captures': None, 'visible_photos': None, 'version': 3}

        validation_errors = list(layout_document.validate_document(document))
        for message in validation_errors:
            issues.append(_issue(
                'layout_invalid',
                f'{filename}: {message}',
                context={'filename': filename},
            ))
        try:
            captures = int(layout_document.capture_count(document))
        except Exception:
            captures = 0
        try:
            visible_photos = len(layout_document.visible_photo_layers(document))
        except Exception:
            visible_photos = 0

        # Missing external artwork references (legacy assets only; embedded
        # data-URI assets never need a file).
        assets = getattr(document, 'assets', {}) or {}
        for asset_id, asset in assets.items():
            if isinstance(asset, dict) and asset.get('kind') == 'reference':
                reference = asset.get('filename') or asset.get('path')
                if self._resolve_artwork_reference(reference) is None:
                    issues.append(_issue(
                        'layout_artwork_missing',
                        f'{filename}: artwork "{reference}" referenced by asset {asset_id} was not found.',
                        context={'filename': filename, 'asset': asset_id},
                    ))

        # Missing installed fonts: the renderer falls back, so this is a warning.
        try:
            from libs import font_resolver
        except Exception:
            font_resolver = None
        if font_resolver is not None:
            for layer in getattr(document, 'layers', []) or []:
                layer_type = layer.get('type') if isinstance(layer, dict) else getattr(layer, 'type', None)
                if layer_type != 'text':
                    continue
                font_name = layer.get('font') if isinstance(layer, dict) else getattr(layer, 'font', None)
                if not font_name:
                    continue
                try:
                    resolution = font_resolver.resolve_font(font_name)
                except Exception as exc:
                    issues.append(_issue(
                        'layout_font_unresolved',
                        f'{filename}: font "{font_name}" could not be resolved ({exc}); the default font will be used.',
                        severity=SEVERITY_WARNING,
                        blocks_launch=False,
                        context={'filename': filename, 'font': font_name},
                    ))
                    continue
                for warning in getattr(resolution, 'warnings', ()) or ():
                    issues.append(_issue(
                        'layout_font_fallback',
                        f'{filename}: {warning}',
                        severity=SEVERITY_WARNING,
                        blocks_launch=False,
                        context={'filename': filename, 'font': font_name},
                    ))
        return {'captures': captures, 'visible_photos': visible_photos, 'version': 3}

    def inspect_layout(self, filename):
        """Inspect one assigned layout file for capture readiness."""
        issues = []
        result = {
            'filename': filename,
            'ok': False,
            'version': None,
            'captures': 0,
            'visible_photos': 0,
            'issues': issues,
        }
        try:
            filename = validate_layout_filename(filename)
        except EventEditorError as exc:
            issues.append(_issue('layout_invalid_name', str(exc), context={'filename': str(filename)}))
            return result

        path = Path(self.templates_dir) / filename
        if not path.is_file():
            issues.append(_issue(
                'layout_missing',
                f'Layout "{filename}" was not found in the templates folder. Open the layout editor and save it first.',
                context={'filename': filename},
            ))
            return result

        try:
            text = path.read_text(encoding='utf-8')
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError('layout file is not a JSON object')
        except Exception as exc:
            issues.append(_issue(
                'layout_unreadable',
                f'Layout "{filename}" could not be read ({exc}). Re-save it from the layout editor.',
                context={'filename': filename},
            ))
            return result

        version = data.get('schema_version')
        result['version'] = version if isinstance(version, int) else 1
        if version == 3:
            details = self._inspect_v3_layout(filename, data, issues)
            result.update(details)
        else:
            for message in layout_schema.validate_layout(data):
                issues.append(_issue(
                    'layout_invalid',
                    f'{filename}: {message}',
                    context={'filename': filename},
                ))
            result['captures'] = int(layout_schema.get_capture_count(data))
            photos = data.get('photos')
            result['visible_photos'] = len(photos) if isinstance(photos, list) else 0
            for layer in ('background', 'foreground'):
                reference = data.get(layer)
                if reference and not _is_data_uri(reference):
                    if self._resolve_artwork_reference(reference) is None:
                        issues.append(_issue(
                            'layout_artwork_missing',
                            f'{filename}: {layer} artwork "{reference}" was not found next to the layout.',
                            context={'filename': filename, 'layer': layer},
                        ))

        if not issues:
            if result['visible_photos'] <= 0:
                issues.append(_issue(
                    'layout_empty',
                    f'{filename}: add at least one visible photo slot before using it for capture.',
                    context={'filename': filename},
                ))
            if result['captures'] <= 0:
                issues.append(_issue(
                    'layout_zero_captures',
                    f'{filename}: the layout needs at least one photo capture.',
                    context={'filename': filename},
                ))
        elif result['captures'] <= 0 and not any(
            issue['code'] in ('layout_missing', 'layout_unreadable', 'layout_v3_unavailable')
            for issue in issues
        ):
            issues.append(_issue(
                'layout_zero_captures',
                f'{filename}: the layout needs at least one photo capture.',
                context={'filename': filename},
            ))

        result['ok'] = not any(issue['severity'] == SEVERITY_ERROR for issue in issues)
        return result

    def available_layouts(self):
        """List layout files with capture-readiness markers for the screen."""
        layouts = []
        try:
            paths = sorted(Path(self.templates_dir).glob('*.json'))
        except OSError:
            paths = []
        for path in paths:
            layouts.append(self.inspect_layout(path.name))
        return layouts

    def layout_readiness(self, filename):
        return self.inspect_layout(filename)

    def _default_storage_status(self):
        try:
            usage = shutil.disk_usage(self.templates_dir if self.templates_dir.exists() else Path('.'))
        except OSError:
            return None
        free_gb = usage.free / (1024 ** 3)
        if free_gb < MIN_FREE_STORAGE_GB:
            return {'ok': False, 'free_gb': free_gb, 'message': f'Only {free_gb:.1f} GB free on the booth disk.'}
        return {'ok': True, 'free_gb': free_gb, 'message': f'{free_gb:.1f} GB free.'}

    def preflight(self, camera_status=None, printer_status=None, storage_status=None):
        """Structured authoring/launch preflight for the current draft event."""
        issues = []
        layouts = []
        event = self.draft

        if self.event_store is None:
            issues.append(_issue(
                'store_unavailable',
                'Event storage is unavailable; check the events data directory.',
                blocks_authoring=True,
            ))
        if not isinstance(event, dict):
            issues.append(_issue(
                'no_events',
                'Create or select an event before launching the booth.',
            ))
        else:
            try:
                validate_event(event)
            except ValueError as exc:
                issues.append(_issue(
                    'event_invalid',
                    f'The event settings are not valid yet: {exc}',
                ))

            templates = ((event.get('settings') or {}).get('templates')) or []
            if not templates:
                issues.append(_issue(
                    'no_layouts',
                    'Assign at least one layout before launching the booth.',
                ))
            for filename in templates:
                layout_result = self.inspect_layout(filename)
                layouts.append(layout_result)
                issues.extend(layout_result['issues'])

            storage = storage_status if storage_status is not None else self._default_storage_status()
            if isinstance(storage, dict) and not storage.get('ok', True):
                issues.append(_issue(
                    'storage_low',
                    storage.get('message') or 'The booth disk is low on free space.',
                ))

            if isinstance(camera_status, dict):
                if not camera_status.get('available'):
                    issues.append(_issue(
                        'camera_unavailable',
                        camera_status.get('message') or 'No camera is ready for capture.',
                        blocks_authoring=False,
                    ))
            elif camera_status is None:
                issues.append(_issue(
                    'camera_status_unknown',
                    'Camera readiness was not checked; connect/select the Sony camera before launching capture.',
                    severity=SEVERITY_WARNING,
                    blocks_launch=False,
                ))

            print_enabled = bool((event.get('settings') or {}).get('print_enabled'))
            if print_enabled and isinstance(printer_status, dict) and not printer_status.get('available'):
                issues.append(_issue(
                    'printer_unavailable',
                    printer_status.get('message') or 'Printing is enabled but no printer is available.',
                    severity=SEVERITY_WARNING,
                    blocks_launch=False,
                ))

        can_author = not any(issue['blocks_authoring'] for issue in issues)
        can_launch = can_author and not any(issue['blocks_launch'] for issue in issues)
        return {
            'can_author': can_author,
            'can_launch': can_launch,
            'issues': issues,
            'launch_blockers': [issue['message'] for issue in issues if issue['blocks_launch']],
            'warnings': [issue['message'] for issue in issues if issue['severity'] == SEVERITY_WARNING],
            'layouts': layouts,
            'timing': self.effective_timing(event),
        }

    # -- summaries / packaged-check hooks ---------------------------------

    def status_summary(self):
        event = self.draft or {}
        settings = event.get('settings') or {}
        templates = list(settings.get('templates') or [])
        return {
            'event_id': self.current_event_id,
            'name': event.get('name'),
            'dirty': self.dirty,
            'active_event_id': self.active_event_id() if self.event_store is not None else None,
            'templates': templates,
            'timing': self.effective_timing(event),
            'filters': bool(settings.get('filters', True)),
            'print_enabled': bool(settings.get('print_enabled', True)),
            'branding': copy.deepcopy(event.get('branding') or {}),
            'layout_readiness': [self.inspect_layout(filename) for filename in templates],
        }

    def scripted_check(self):
        """Small headless smoke hook for the packaged desktop check."""
        steps = {'create': False, 'assign_layout': False, 'save': False, 'preflight': False}
        created = None
        try:
            layouts = [layout for layout in self.available_layouts() if layout['ok']]
            created = self.create_event('Scripted check event')
            steps['create'] = created.get('id') is not None
            if layouts:
                self.assign_layout(layouts[0]['filename'])
                steps['assign_layout'] = True
            else:
                steps['assign_layout'] = True  # no layouts available: nothing to assign
            saved = self.save()
            steps['save'] = saved.get('id') == created.get('id')
            result = self.preflight(
                camera_status={'available': True, 'message': 'Scripted camera ready'},
                storage_status={'ok': True, 'free_gb': 100.0, 'message': 'Scripted storage ready'},
            )
            steps['preflight'] = result['can_author'] and result['can_launch']
        except EventEditorError as exc:
            return {'ok': False, 'steps': steps, 'error': str(exc)}
        return {
            'ok': all(steps.values()),
            'steps': steps,
            'event_id': (created or {}).get('id'),
        }
