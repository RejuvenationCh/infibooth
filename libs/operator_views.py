"""Native operator Sessions/Camera views + one shared navigation/close guard.

Reusable Kivy widgets for the InfiBooth operator workspace (Task 6). They are
deliberately self-contained: the Lead embeds them in the workspace shell and
supplies the app; nothing here edits app/screens/editor/session-domain files.

Public API (embedding):

    SessionsView(app, session_store=None, save_directory=None,
                 finder_opener=None, share_status_provider=None, limit=200)
        .refresh()                     re-read real stores (read-only)
        .select_row(index)             browse a session (never mutates)
        .open_selected_in_finder()     only for existing paths
        .status_snapshot()             plain dict for checks/tests

    CameraView(app, camera_status_provider=None, settings_reader=None,
               apply_callback=None, reconnect_callback=None)
        .refresh()                     read app.get_camera_status()
        .on_retry()                    app.request_camera_reconnect() / injected
        .on_apply()                    validate + app.apply_camera_settings(...)
        .status_snapshot()             plain dict for checks/tests

    NavigationGuard(prompt_handler=None)
        .decide(dirty_document=..., unfinished_session=...) -> NavigationDecision
        .apply(decision, on_save=..., on_discard=..., on_finish=...,
               on_cancel_session=...) -> bool
    NavigationGuardOverlay(request, on_decision)   optional modal (no key roots)
    show_navigation_guard_overlay(parent, request, on_decision)

Plain helpers (unit-testable without a window): ``session_status_label``,
``normalize_session_summary``, ``existing_path``, ``describe_camera_status``.

Read-only guarantees: SessionsView only calls SessionStore.list_sessions/get and
legacy listing; it never renames, deletes, recaptures or rewrites originals.
CameraView never substitutes a webcam: a failed explicit selection reports the
error and keeps the previous configuration/selection semantics.
"""

from __future__ import annotations

import dataclasses
import subprocess
from pathlib import Path

from kivy.graphics import Color, Rectangle
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner, SpinnerOption
from kivy.uix.textinput import TextInput

import libs.screens as screens
from libs.kivywidgets import RoundedButton
from libs.operator_sharing import selected_session_share_status

TEXT_COLOR = (0.93, 0.93, 0.93, 1)
MUTED_COLOR = (0.70, 0.74, 0.78, 1)
ACCENT_COLOR = screens.hex_to_rgba('#f0b84b')
PANEL_COLOR = (0.10, 0.16, 0.22, 1)
ERROR_COLOR = screens.hex_to_rgba('#ff6b6b')

SESSION_STATUS_LABELS = {
    'active': 'Active',
    'completed': 'Completed',
    'abandoned': 'Abandoned (interrupted)',
}
DOCUMENT_OPTIONS = ('save', 'discard', 'cancel')
SESSION_OPTIONS = ('finish', 'cancel_session', 'stay')
OPTION_LABELS = {
    'save': 'SAVE',
    'discard': 'DISCARD',
    'cancel': 'CANCEL',
    'finish': 'FINISH',
    'cancel_session': 'CANCEL SESSION',
    'stay': 'STAY',
}
CAMERA_BACKENDS = ('gphoto2', 'auto', 'opencv', 'picamera2')


# ---------------------------------------------------------------------------
# plain helpers
# ---------------------------------------------------------------------------

def session_status_label(status):
    """Honest display label for a stored session status; never invents a state."""
    if not isinstance(status, str) or not status.strip():
        return 'Unknown status'
    return SESSION_STATUS_LABELS.get(status.strip(), f'Unknown status: {status.strip()}')


def existing_path(path):
    """Return ``Path`` only when the path exists; otherwise ``None``."""
    if path is None:
        return None
    try:
        candidate = Path(path)
        return candidate if candidate.exists() else None
    except (TypeError, ValueError, OSError):
        return None


def normalize_session_summary(summary, legacy=False):
    """Return a display-safe dict for one session summary (never raises)."""
    summary = summary if isinstance(summary, dict) else {}
    if legacy:
        return {
            'id': summary.get('id'),
            'event_id': None,
            'created_at': summary.get('created_at'),
            'status': 'legacy',
            'status_label': 'Legacy session (read-only)',
            'capture_count': None,
            'output_count': 0,
            'legacy': True,
            'path': summary.get('path'),
        }
    outputs = summary.get('outputs')
    return {
        'id': summary.get('id'),
        'event_id': summary.get('event_id'),
        'created_at': summary.get('created_at'),
        'status': summary.get('status'),
        'status_label': session_status_label(summary.get('status')),
        'capture_count': summary.get('capture_count'),
        'output_count': len(outputs) if isinstance(outputs, list) else 0,
        'legacy': False,
        'path': None,
    }


def describe_camera_status(status):
    """Friendly, honest camera readiness from ``app.get_camera_status()``."""
    status = status if isinstance(status, dict) else {}
    available = bool(status.get('available'))
    model = status.get('model') or status.get('name') or ''
    backend = status.get('backend') or ''
    port = status.get('port') or ''
    message = status.get('message') or ''
    if available:
        selected = model or 'selected camera'
        label = f'Camera ready: {selected}'
        if backend:
            label += f' ({backend})'
        if port:
            label += f' on {port}'
        detail = 'Preview and still capture use this selected camera. No webcam substitution.'
    else:
        label = 'Camera not available'
        guidance = ('Authoring, sessions and saving existing photos remain available; '
                    'connect/select the camera and retry for new captures.')
        detail = f'{message} {guidance}'.strip() if message else guidance
    return {
        'available': available,
        'model': model,
        'backend': backend,
        'port': port,
        'message': message,
        'label': label,
        'detail': detail,
    }


def _safe_text(value, limit=400):
    text = '' if value is None else str(value)
    if len(text) > limit:
        return text[:limit] + '...'
    return text


def _make_button(text, on_release, color=None, width=dp(130), height=dp(34),
                 font_size=None, halign='center'):
    button = RoundedButton(
        text=text,
        size_hint=(None, None),
        size=(width, height),
        background_color=color or screens.HOME_COLOR,
        font_size=font_size or sp(12.5),
        corner_radius=dp(6),
        bold=True,
        halign=halign,
        valign='middle',
    )
    button.bind(size=button.setter('text_size'))
    button.text_size = button.size
    button.bind(on_release=on_release)
    return button


def _label(text='', height=dp(22), font_size=None, bold=False, color=TEXT_COLOR,
           halign='left', width=None, size_hint=None):
    if size_hint is None:
        size_hint = (None, 1) if width else (1, None)
    label = Label(
        text=str(text),
        size_hint=size_hint,
        width=width or 0,
        height=height,
        color=color,
        bold=bold,
        font_size=font_size or sp(12.5),
        halign=halign,
        valign='middle',
    )
    label.bind(size=label.setter('text_size'))
    return label


def _flow_label(text='', font_size=None, bold=False, color=TEXT_COLOR):
    label = Label(text=str(text), size_hint=(1, None),
                  font_size=font_size or sp(12.5), color=color, bold=bold,
                  halign='left', valign='top')
    label.bind(width=lambda instance, width: setattr(instance, 'text_size', (width, None)))
    label.bind(texture_size=lambda instance, size: setattr(instance, 'height', size[1] + dp(4)))
    return label


def _input(text='', width=None, height=dp(34)):
    return TextInput(
        text=str(text or ''),
        multiline=False,
        size_hint_x=None if width else 1,
        width=width or 0,
        height=height,
        size_hint_y=None,
        font_size=sp(12.5),
        padding=(dp(5), dp(5)),
    )


class _EventFilterOption(SpinnerOption):
    def __init__(self, **kwargs):
        super().__init__(font_size=sp(12.5), height=dp(34),
                         shorten=True, shorten_from='right', **kwargs)
        self.bind(size=self.setter('text_size'))
        self.text_size = self.size


# ---------------------------------------------------------------------------
# Sessions view (read-only)
# ---------------------------------------------------------------------------

class SessionsView(BoxLayout):
    """Event-filtered, newest-first, read-only session history."""

    def __init__(self, app, session_store=None, save_directory=None,
                 finder_opener=None, share_status_provider=None, limit=200, **kwargs):
        super().__init__(orientation='vertical', spacing=dp(6), **kwargs)
        self.app = app
        self.session_store = session_store if session_store is not None else getattr(app, 'session_store', None)
        self.event_store = getattr(app, 'event_store', None)
        self.save_directory = save_directory or getattr(app, 'save_directory', None)
        self.finder_opener = finder_opener
        self.share_status_provider = share_status_provider
        self.limit = max(1, int(limit))
        # Collect a bounded window larger than the display limit so the header can
        # honestly say "N shown of M" without loading an unbounded history.
        self._collection_limit = max(self.limit, 200)
        self._rows = []
        self._total_rows = 0
        self._selected_index = -1
        self._selected_session = None
        self._selected_target = None
        self.qr_popup = None
        self._share_modal = None
        self._diagnostics = []
        self._build()
        self.refresh()

    # -- construction --------------------------------------------------

    def _build(self):
        toolbar = BoxLayout(orientation='horizontal', size_hint=(1, None),
                            height=dp(40), spacing=dp(8))
        toolbar.add_widget(_label('Sessions', height=dp(40), bold=True,
                                  color=ACCENT_COLOR, width=dp(120), font_size=sp(20)))
        self.event_filter = Spinner(
            text='All events', values=['All events'], size_hint=(None, None),
            size=(dp(220), dp(32)), font_size=sp(12.5),
            shorten=True, shorten_from='right', option_cls=_EventFilterOption)
        self.event_filter.bind(size=self.event_filter.setter('text_size'))
        self.event_filter.text_size = self.event_filter.size
        self.event_filter.bind(text=self._on_event_filter_changed)
        toolbar.add_widget(self.event_filter)
        toolbar.add_widget(_make_button('REFRESH', self.on_refresh,
                                        color=screens.SHARE_COLOR, width=dp(100)))
        self.status_label = _label('Loading sessions...', height=dp(40),
                                   font_size=sp(12.5), color=ACCENT_COLOR)
        toolbar.add_widget(self.status_label)
        self.add_widget(toolbar)

        body = BoxLayout(orientation='horizontal', size_hint=(1, 1), spacing=dp(8))
        list_scroll = ScrollView(size_hint=(0.48, 1), do_scroll_x=False)
        self.rows_grid = GridLayout(cols=1, size_hint_y=None, spacing=dp(3),
                                    padding=(0, dp(2)))
        self.rows_grid.bind(minimum_height=self.rows_grid.setter('height'))
        list_scroll.add_widget(self.rows_grid)
        body.add_widget(list_scroll)

        details = BoxLayout(orientation='vertical', size_hint=(0.52, 1),
                            spacing=dp(6), padding=(dp(8), dp(4)))
        self.details_scroll = ScrollView(size_hint=(1, 1), do_scroll_x=False)
        self.details_label = _flow_label('Select a session to inspect it (read-only).')
        self.details_scroll.add_widget(self.details_label)
        details.add_widget(self.details_scroll)
        self.sharing_label = _flow_label('Sharing not configured',
                                         font_size=sp(11), color=MUTED_COLOR)
        details.add_widget(self.sharing_label)
        actions = BoxLayout(size_hint=(1, None), height=dp(38), spacing=dp(8))
        self.finder_button = _make_button('OPEN IN FINDER', self.open_selected_in_finder,
                                          color=screens.CONFIRM_COLOR, width=dp(170))
        self.finder_button.disabled = True
        self.finder_button.size_hint_x = 1
        actions.add_widget(self.finder_button)
        self.share_button = _make_button('SHOW QR / SHARING', self.on_share_action,
                                         color=screens.SHARE_COLOR, width=dp(190))
        self.share_button.disabled = True
        self.share_button.size_hint_x = 1
        actions.add_widget(self.share_button)
        details.add_widget(actions)
        self.details_status = _flow_label('', font_size=sp(11), color=ACCENT_COLOR)
        details.add_widget(self.details_status)
        body.add_widget(details)
        self.add_widget(body)

    # -- data ----------------------------------------------------------

    def _event_options(self):
        options = ['All events']
        try:
            events = self.event_store.list_events() if self.event_store is not None else []
        except Exception as exc:
            self._diagnostics.append(f'Event list unavailable: {exc}')
            return options
        for event in events:
            if isinstance(event, dict) and event.get('id') and event.get('name'):
                options.append(event['name'])
        return options

    def _event_id_for_filter(self):
        text = (self.event_filter.text or '').strip()
        if text in ('', 'All events'):
            return None
        try:
            events = self.event_store.list_events() if self.event_store is not None else []
        except Exception:
            return None
        for event in events:
            if isinstance(event, dict) and event.get('name') == text:
                return event.get('id')
        return None

    def collect_sessions(self):
        """Return (rows, diagnostics) using real stores; never mutates anything."""
        rows = []
        diagnostics = []
        store = self.session_store
        if store is None:
            diagnostics.append('Session storage is unavailable; no history can be shown.')
            return rows, diagnostics

        event_id = self._event_id_for_filter()
        if event_id is not None:
            try:
                summaries = store.list_sessions(event_id, limit=self._collection_limit)
                rows.extend(normalize_session_summary(item) for item in summaries)
            except FileNotFoundError:
                diagnostics.append('That event no longer exists.')
            except (ValueError, OSError) as exc:
                diagnostics.append(f'Could not read sessions for this event: {exc}')
        else:
            try:
                events = self.event_store.list_events() if self.event_store is not None else []
            except Exception as exc:
                diagnostics.append(f'Event list unavailable: {exc}')
                events = []
            for event in events:
                if not isinstance(event, dict) or not event.get('id'):
                    continue
                try:
                    summaries = store.list_sessions(event['id'], limit=self._collection_limit)
                except (FileNotFoundError, ValueError, OSError) as exc:
                    diagnostics.append(f"Could not read sessions for {event.get('name') or event['id']}: {exc}")
                    continue
                rows.extend(normalize_session_summary(item) for item in summaries)

        legacy_reader = getattr(store, 'legacy_sessions', None)
        if callable(legacy_reader) and self.save_directory:
            try:
                legacy_rows = legacy_reader(self.save_directory)
            except (ValueError, OSError) as exc:
                diagnostics.append(f'Could not read legacy sessions: {exc}')
                legacy_rows = []
            rows.extend(normalize_session_summary(item, legacy=True) for item in legacy_rows)

        def sort_key(row):
            return (str(row.get('created_at') or ''), str(row.get('id') or ''))

        rows.sort(key=sort_key, reverse=True)
        return rows, diagnostics

    def refresh(self):
        self._dismiss_share_popup()
        self._diagnostics = []
        options = self._event_options()
        current = self.event_filter.text if self.event_filter.text in options else 'All events'
        self._suppress_filter_refresh = True
        try:
            self.event_filter.values = options
            self.event_filter.text = current
        finally:
            self._suppress_filter_refresh = False
        rows, diagnostics = self.collect_sessions()
        self._diagnostics.extend(diagnostics)
        self._total_rows = len(rows)
        self._rows = rows[: self.limit]
        self._selected_index = -1
        self._selected_session = None
        self._selected_target = None
        self._render_rows()
        if self._rows:
            self.select_row(0)
        else:
            self._render_empty_state()
        self._refresh_sharing_status()
        self.status_label.text = self._status_text()
        self.status_label.color = ERROR_COLOR if self._diagnostics else ACCENT_COLOR

    def _status_text(self):
        if self._diagnostics and not self._rows:
            return self._diagnostics[0]
        if not self._rows:
            return 'No sessions yet.'
        text = f'{len(self._rows)} shown'
        if self._total_rows > len(self._rows):
            text += f' of {self._total_rows}'
        if self._diagnostics:
            text += f' - {len(self._diagnostics)} read problem(s)'
        return text

    def _render_rows(self):
        self.rows_grid.clear_widgets()
        for index, row in enumerate(self._rows):
            created = _safe_text(row.get('created_at') or row.get('id'), 19)
            captures = row.get('capture_count')
            capture_text = f'{captures} capture(s)' if captures is not None else 'legacy'
            label = f"{created}  |  {row.get('status_label')}\n{capture_text}"
            button = _make_button(
                label,
                lambda *_args, row_index=index: self.select_row(row_index),
                color=screens.SHARE_COLOR if index == self._selected_index else screens.HOME_COLOR,
                height=dp(36), font_size=sp(11), halign='left')
            button.size_hint_x = 1
            button.padding = (dp(8), 0)
            self.rows_grid.add_widget(button)

    def _render_empty_state(self):
        self.rows_grid.clear_widgets()
        message = self._diagnostics[0] if self._diagnostics else 'No sessions recorded yet.'
        self.details_label.text = message
        self.details_status.text = ''
        self.finder_button.disabled = True
        self.share_button.disabled = True

    def _on_event_filter_changed(self, *_args):
        if getattr(self, '_suppress_filter_refresh', False):
            return
        self.refresh()

    # -- selection / details ------------------------------------------

    def select_row(self, index):
        if not isinstance(index, int) or index < 0 or index >= len(self._rows):
            return
        self._dismiss_share_popup()
        self._selected_index = index
        self._render_rows()
        row = self._rows[index]
        self._selected_target = None
        self._selected_session = None
        lines = [
            f"Session: {row.get('id')}",
            f"Created: {row.get('created_at') or 'unknown'}",
            f"Status: {row.get('status_label')}",
        ]
        if row.get('legacy'):
            path = existing_path(row.get('path'))
            lines.append('Legacy session (read-only). Browsing never renames or deletes files.')
            lines.append(f"Folder: {Path(path).name if path else 'missing'}")
            if path is not None:
                self._selected_target = path
        else:
            lines.append(f"Event: {row.get('event_id') or 'unknown'}")
            lines.append(f"Captures: {row.get('capture_count') if row.get('capture_count') is not None else 'unknown'}")
            lines.append(f"Recorded outputs: {row.get('output_count')}")
            self._load_session_details(row, lines)
        self.details_label.text = '\n'.join(lines)
        self.details_status.text = '' if self._diagnostics else 'Read-only history view.'
        self.finder_button.disabled = self._selected_target is None
        self._refresh_sharing_status()

    def _load_session_details(self, row, lines):
        store = self.session_store
        if store is None:
            lines.append('Session details unavailable: storage is not configured.')
            return
        try:
            session = store.get(row.get('event_id'), row.get('id'))
        except FileNotFoundError:
            lines.append('This session manifest is missing; only the list entry remains.')
            return
        except (ValueError, OSError) as exc:
            lines.append(f'This session cannot be read ({_safe_text(exc, 160)}); it was not modified.')
            return
        self._selected_session = session
        data = getattr(session, 'data', {}) or {}
        directory = Path(getattr(session, 'directory', ''))
        outputs = data.get('outputs') if isinstance(data.get('outputs'), list) else []
        output_paths = []
        for output in outputs:
            relative = output.get('path') if isinstance(output, dict) else None
            if isinstance(relative, str):
                candidate = existing_path(directory / relative)
                output_paths.append(candidate or (directory / relative))
        collage = existing_path(directory / 'outputs' / 'collage.jpg')
        if collage is None:
            for candidate in output_paths:
                if candidate.name.lower().endswith(('.jpg', '.jpeg', '.png')) and existing_path(candidate):
                    collage = existing_path(candidate)
                    break
        if output_paths:
            lines.append('Outputs: ' + ', '.join(path.name for path in output_paths[:6]))
        else:
            lines.append('Outputs: none recorded for this session.')
        if collage is not None:
            lines.append(f'Final collage: {collage.name} (available)')
            self._selected_target = collage
        else:
            lines.append('Final collage: not recorded (no completed output claimed).')
            if existing_path(directory) is not None:
                self._selected_target = existing_path(directory)
        selection_reader = getattr(session, 'selection_paths', None)
        if callable(selection_reader):
            try:
                selection = selection_reader()
                lines.append(f'Source selection: {len(selection)} photo(s)')
            except Exception:
                pass
        layout_reader = getattr(session, 'layout_path', None)
        if callable(layout_reader):
            try:
                layout_path = layout_reader()
            except Exception:
                layout_path = None
            if layout_path is not None:
                lines.append(f'Frozen layout: {Path(layout_path).name}')

    # -- actions --------------------------------------------------------

    def open_selected_in_finder(self):
        target = existing_path(self._selected_target)
        if target is None:
            self.details_status.text = 'Nothing existing to reveal for this session.'
            self.details_status.color = ERROR_COLOR
            return False
        if callable(self.finder_opener):
            try:
                self.finder_opener(target)
            except Exception as exc:
                self.details_status.text = f'Could not open Finder: {exc}'
                self.details_status.color = ERROR_COLOR
                return False
        else:
            try:
                subprocess.Popen(['open', '-R', str(target)])
            except Exception as exc:
                self.details_status.text = f'Could not open Finder: {exc}'
                self.details_status.color = ERROR_COLOR
                return False
        self.details_status.text = f'Revealed {target.name} in Finder.'
        self.details_status.color = ACCENT_COLOR
        return True

    def _share_status(self):
        provider = self.share_status_provider
        if callable(provider):
            try:
                status = provider()
            except Exception as exc:
                return {'available': False, 'label': f'Sharing status unavailable: {_safe_text(exc, 120)}'}
        else:
            getter = getattr(self.app, 'get_share_status', None)
            if callable(getter):
                try:
                    status = getter()
                except Exception as exc:
                    return {'available': False, 'label': f'Sharing status unavailable: {_safe_text(exc, 120)}'}
            else:
                status = selected_session_share_status(self.app, self._selected_session)
                if status.get('available'):
                    status['action'] = self._show_selected_share_popup
        if not isinstance(status, dict):
            return {'available': False, 'label': 'Sharing not configured on this booth.'}
        available = bool(status.get('available'))
        label = status.get('label') or ('Sharing available' if available else 'Sharing not configured on this booth.')
        action = status.get('action')
        return dict(status, available=available, label=label,
                    action=action if callable(action) else None)

    def _refresh_sharing_status(self):
        status = self._share_status()
        self.sharing_label.text = status['label']
        self.share_button.disabled = not (status['available'] and status['action'] is not None)
        self._share_action = status.get('action')
        if not status['available']:
            self._dismiss_share_popup()

    def _show_selected_share_popup(self):
        # Revalidate immediately before revealing a URL, including expiry/revocation
        # since the row was selected. Never reuse the kiosk's last-session state.
        state = selected_session_share_status(self.app, self._selected_session)
        if not state['available']:
            raise ValueError(state['label'])
        self._dismiss_share_popup()
        self.qr_popup = screens.QRCodePopup(
            share_state=state, on_dismiss=self._dismiss_share_popup)
        self._share_modal = ModalView(size_hint=(1, 1), auto_dismiss=False,
                                     background_color=(0, 0, 0, 0))
        self._share_modal.add_widget(self.qr_popup)
        self._share_modal.open()

    def _dismiss_share_popup(self, *args):
        modal = getattr(self, '_share_modal', None)
        self.qr_popup = None
        self._share_modal = None
        if modal is not None:
            modal.dismiss(animation=False)
            modal.clear_widgets()

    def on_parent(self, _instance, parent):
        if parent is None:
            self._dismiss_share_popup()

    def on_share_action(self, *args):
        self._refresh_sharing_status()
        action = getattr(self, '_share_action', None)
        if not callable(action):
            self.details_status.text = self.sharing_label.text
            self.details_status.color = ERROR_COLOR
            return False
        try:
            action()
        except Exception as exc:
            self.details_status.text = f'Sharing action failed: {_safe_text(exc, 160)}'
            self.details_status.color = ERROR_COLOR
            return False
        self.details_status.text = 'Opened existing sharing action.'
        self.details_status.color = ACCENT_COLOR
        return True

    def on_refresh(self, *args):
        self.refresh()

    # -- checks ---------------------------------------------------------

    def status_snapshot(self):
        return {
            'rows': len(self._rows),
            'total': self._total_rows,
            'selected_index': self._selected_index,
            'selected_id': self._rows[self._selected_index].get('id') if self._selected_index >= 0 else None,
            'diagnostics': list(self._diagnostics),
            'details_text': self.details_label.text,
            'finder_enabled': not self.finder_button.disabled,
            'sharing_label': self.sharing_label.text,
            'share_enabled': not self.share_button.disabled,
            'status_text': self.status_label.text,
        }


# ---------------------------------------------------------------------------
# Camera view
# ---------------------------------------------------------------------------

class CameraView(BoxLayout):
    """Friendly camera readiness + retry + Advanced selection fields."""

    def __init__(self, app, camera_status_provider=None, settings_reader=None,
                 apply_callback=None, reconnect_callback=None, **kwargs):
        super().__init__(orientation='vertical', spacing=dp(6), **kwargs)
        self.app = app
        self.camera_status_provider = camera_status_provider
        self.settings_reader = settings_reader
        self.apply_callback = apply_callback
        self.reconnect_callback = reconnect_callback
        self._status = {}
        self._build()
        self.refresh()

    def _build(self):
        toolbar = BoxLayout(orientation='horizontal', size_hint=(1, None),
                            height=dp(40), spacing=dp(8))
        toolbar.add_widget(_label('Camera', height=dp(40), bold=True,
                                  color=ACCENT_COLOR, width=dp(120), font_size=sp(20)))
        self.status_label = _label('', height=dp(40), font_size=sp(12.5),
                                   color=ACCENT_COLOR)
        toolbar.add_widget(self.status_label)
        toolbar.add_widget(_make_button('RETRY CONNECTION', self.on_retry,
                                        color=screens.CONFIRM_COLOR, width=dp(180)))
        toolbar.add_widget(_make_button('ADVANCED', self.toggle_advanced,
                                        color=screens.HOME_COLOR, width=dp(120)))
        self.add_widget(toolbar)

        self.body_scroll = ScrollView(size_hint=(1, 1), do_scroll_x=False)
        self.body = BoxLayout(orientation='vertical', size_hint=(1, None),
                              spacing=dp(16))
        self.body.bind(minimum_height=self.body.setter('height'))
        self.body_scroll.add_widget(self.body)
        self.add_widget(self.body_scroll)
        self.normal_panel = BoxLayout(orientation='vertical', size_hint=(1, None),
                                      spacing=dp(6))
        self.normal_panel.bind(minimum_height=self.normal_panel.setter('height'))
        self.selected_label = _flow_label('Selected camera: unknown',
                                          font_size=sp(14), bold=True)
        self.normal_panel.add_widget(self.selected_label)
        self.detail_label = _flow_label('')
        self.normal_panel.add_widget(self.detail_label)
        self.body.add_widget(self.normal_panel)

        self.advanced_panel = BoxLayout(orientation='vertical', size_hint=(1, None),
                                        spacing=dp(6), padding=(dp(6), dp(4)))
        self.advanced_panel.bind(minimum_height=self.advanced_panel.setter('height'))
        self.advanced_panel.add_widget(_flow_label('Advanced selection',
                                                    font_size=sp(14), bold=True))
        self.advanced_panel.add_widget(_flow_label(
            'Advanced selection (used for preview AND capture; never falls back to a webcam):',
            font_size=sp(11), color=MUTED_COLOR))
        form = GridLayout(cols=2, size_hint=(1, None), height=dp(160), spacing=dp(8))
        form.add_widget(_label('Backend', width=dp(120), height=dp(34)))
        self.backend_spinner = Spinner(
            text='gphoto2', values=list(CAMERA_BACKENDS), size_hint=(1, None),
            height=dp(34), font_size=sp(12.5))
        form.add_widget(self.backend_spinner)
        form.add_widget(_label('Model', width=dp(120), height=dp(34)))
        self.model_input = _input()
        form.add_widget(self.model_input)
        form.add_widget(_label('USB port', width=dp(120), height=dp(34)))
        self.port_input = _input()
        form.add_widget(self.port_input)
        form.add_widget(_label('Webcam index', width=dp(120), height=dp(34)))
        self.opencv_input = _input()
        form.add_widget(self.opencv_input)
        self.advanced_panel.add_widget(form)
        self.advanced_status = _flow_label('', font_size=sp(11), color=ACCENT_COLOR)
        self.advanced_panel.add_widget(self.advanced_status)
        self.advanced_panel.add_widget(_make_button('SAVE + RECONNECT', self.on_apply,
                                                    color=screens.CONFIRM_COLOR,
                                                    width=dp(200)))
        self.advanced_panel.opacity = 0
        self.advanced_panel.disabled = True
        self._advanced_visible = False

    # -- status ---------------------------------------------------------

    def _read_status(self):
        provider = self.camera_status_provider
        if callable(provider):
            try:
                return provider()
            except Exception as exc:
                return {'available': False, 'message': f'Camera status unavailable: {exc}'}
        getter = getattr(self.app, 'get_camera_status', None)
        if callable(getter):
            try:
                return getter()
            except Exception as exc:
                return {'available': False, 'message': f'Camera status unavailable: {exc}'}
        return {'available': False, 'message': 'Camera status is not available from the app.'}

    def _read_settings(self):
        reader = self.settings_reader
        if callable(reader):
            try:
                return reader() or {}
            except Exception:
                return {}
        current = getattr(self.app, '_camera_settings', None)
        if current is not None:
            return {
                'backend': getattr(current, 'backend', ''),
                'model': getattr(current, 'model', ''),
                'port': getattr(current, 'port', ''),
                'opencv_index': getattr(current, 'opencv_index', -1),
            }
        try:
            from libs import app_paths
            from libs.camera_setup import read_camera_settings
            return read_camera_settings(app_paths.config_path())
        except Exception:
            return {}

    def refresh(self):
        self._status = self._read_status()
        description = describe_camera_status(self._status)
        self.selected_label.text = f"Selected camera: {description['model'] or 'not selected'}"
        connection = ' · '.join(str(description[key]) for key in ('backend', 'port')
                                if description.get(key))
        self.detail_label.text = '\n'.join(part for part in
                                           (connection, description['detail']) if part)
        self.status_label.text = 'Camera ready' if description['available'] else 'Camera not available'
        self.status_label.color = ACCENT_COLOR if description['available'] else MUTED_COLOR
        settings = self._read_settings() or {}
        if not self._advanced_visible:
            backend = settings.get('backend') or description['backend']
            if backend:
                self.backend_spinner.text = str(backend)
            self.model_input.text = str(settings.get('model') or description['model'] or '')
            self.port_input.text = str(settings.get('port') or description['port'] or '')
            opencv_index = settings.get('opencv_index', -1)
            self.opencv_input.text = str('' if opencv_index is None else opencv_index)

    # -- actions --------------------------------------------------------

    def toggle_advanced(self, *args):
        self._advanced_visible = not self._advanced_visible
        self.advanced_panel.opacity = 1 if self._advanced_visible else 0
        self.advanced_panel.disabled = not self._advanced_visible
        if self._advanced_visible:
            self.body.add_widget(self.advanced_panel)
        else:
            self.body.remove_widget(self.advanced_panel)
        return self._advanced_visible

    def on_retry(self, *args):
        callback = self.reconnect_callback or getattr(self.app, 'request_camera_reconnect', None)
        if not callable(callback):
            self.status_label.text = 'Retry is not available from the app.'
            self.status_label.color = ERROR_COLOR
            return False
        try:
            callback()
        except Exception as exc:
            self.status_label.text = f'Retry failed: {_safe_text(exc, 160)}'
            self.status_label.color = ERROR_COLOR
            return False
        self.status_label.text = 'Retrying camera connection...'
        self.status_label.color = ACCENT_COLOR
        return True

    def _build_settings(self):
        from libs.camera_setup import validate_setup_values
        return validate_setup_values(
            (self.backend_spinner.text or '').strip(),
            (self.model_input.text or '').strip() or None,
            (self.port_input.text or '').strip() or None,
            (self.opencv_input.text or '').strip() or -1,
        )

    def on_apply(self, *args):
        try:
            settings = self._build_settings()
        except Exception as exc:
            self.advanced_status.text = f'Invalid camera selection: {_safe_text(exc, 180)}'
            self.advanced_status.color = ERROR_COLOR
            return False
        callback = self.apply_callback or getattr(self.app, 'apply_camera_settings', None)
        if not callable(callback):
            self.advanced_status.text = 'Applying camera settings is not available from the app.'
            self.advanced_status.color = ERROR_COLOR
            return False
        try:
            result = callback(settings)
        except Exception as exc:
            self.advanced_status.text = f'Camera selection failed: {_safe_text(exc, 180)}'
            self.advanced_status.color = ERROR_COLOR
            return False
        if isinstance(result, tuple) and len(result) == 2:
            ok, message = bool(result[0]), result[1]
        else:
            ok, message = bool(result), 'Camera selection applied.'
        self.advanced_status.text = str(message or ('Camera ready.' if ok else 'Camera unavailable.'))
        self.advanced_status.color = ACCENT_COLOR if ok else ERROR_COLOR
        self.refresh()
        return ok

    # -- checks ---------------------------------------------------------

    def status_snapshot(self):
        return {
            'status': dict(self._status),
            'available': bool(self._status.get('available')),
            'selected_text': self.selected_label.text,
            'detail_text': self.detail_label.text,
            'advanced_visible': self._advanced_visible,
            'advanced_values': {
                'backend': self.backend_spinner.text,
                'model': self.model_input.text,
                'port': self.port_input.text,
                'opencv_index': self.opencv_input.text,
            },
            'advanced_status': self.advanced_status.text,
        }


# ---------------------------------------------------------------------------
# Shared navigation / close guard
# ---------------------------------------------------------------------------

@dataclasses.dataclass
class NavigationDecision:
    """Result of :meth:`NavigationGuard.decide`."""

    allowed: bool
    action: str
    prompt_kind: str | None = None
    message: str = ''
    context: dict = dataclasses.field(default_factory=dict)


class NavigationGuard:
    """One loss-prevention decision API for navigation, window close and Cmd+Q.

    ``prompt_handler(request) -> action`` is supplied by the workspace (typically
    showing :class:`NavigationGuardOverlay`). Without a handler, a required prompt
    is answered with the safe blocking action (``cancel``/``stay``) instead of
    silently discarding work. The guard never binds global keys itself.
    """

    def __init__(self, prompt_handler=None):
        self.prompt_handler = prompt_handler

    @staticmethod
    def _message(kind):
        if kind == 'session':
            return ('A capture session is unfinished. Finish it, cancel the session, or stay '
                    'on the workspace.')
        return 'There are unsaved changes. Save them, discard them, or cancel this action.'

    def decide(self, *, dirty_document=False, unfinished_session=False, context=None):
        context = dict(context or {})
        if unfinished_session:
            kind = 'session'
            options = SESSION_OPTIONS
        elif dirty_document:
            kind = 'document'
            options = DOCUMENT_OPTIONS
        else:
            return NavigationDecision(True, 'proceed', None, '', context)

        request = {
            'kind': kind,
            'options': options,
            'message': self._message(kind),
            'context': context,
        }
        action = None
        if callable(self.prompt_handler):
            try:
                action = self.prompt_handler(dict(request))
            except Exception:
                action = None
        if action in options:
            return NavigationDecision(True, action, kind, request['message'], context)
        safe_action = 'stay' if kind == 'session' else 'cancel'
        return NavigationDecision(False, safe_action, kind, request['message'], context)

    def apply(self, decision, *, on_save=None, on_discard=None, on_finish=None,
              on_cancel_session=None):
        """Invoke the callback for an allowed decision; return success."""
        if not isinstance(decision, NavigationDecision) or not decision.allowed:
            return False
        if decision.action == 'proceed':
            return True
        callbacks = {
            'save': on_save,
            'discard': on_discard,
            'finish': on_finish,
            'cancel_session': on_cancel_session,
        }
        callback = callbacks.get(decision.action)
        if not callable(callback):
            return False
        try:
            result = callback()
        except Exception:
            return False
        return True if result is None else bool(result)


class NavigationGuardOverlay(FloatLayout):
    """Optional modal prompt for :class:`NavigationGuard` decisions.

    The workspace adds it to its own widget tree and passes the decision back to
    the guard's ``apply``/navigation logic. It deliberately does not bind Window
    keyboard handlers (one global dispatcher stays in the workspace).
    """

    def __init__(self, request, on_decision, **kwargs):
        super().__init__(**kwargs)
        self.request = dict(request or {})
        self.on_decision = on_decision
        self.decision = None
        with self.canvas.before:
            Color(0, 0, 0, 0.62)
            self._backdrop = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._sync_backdrop, size=self._sync_backdrop)

        panel = BoxLayout(orientation='vertical', size_hint=(0.62, None),
                          height=dp(220), pos_hint={'center_x': 0.5, 'center_y': 0.5},
                          padding=(dp(16), dp(12)), spacing=dp(10))
        with panel.canvas.before:
            Color(*PANEL_COLOR)
            self._panel_rect = Rectangle(pos=panel.pos, size=panel.size)
        panel.bind(pos=lambda _i, v: setattr(self._panel_rect, 'pos', v),
                   size=lambda _i, v: setattr(self._panel_rect, 'size', v))
        panel.add_widget(_label('UNSAVED WORK', height=dp(30), bold=True,
                                color=ACCENT_COLOR, font_size=sp(20)))
        self.message_scroll = ScrollView(size_hint=(1, 1), do_scroll_x=False)
        self.message_label = _flow_label(self.request.get('message') or 'Resolve before leaving.')
        self.message_scroll.add_widget(self.message_label)
        panel.add_widget(self.message_scroll)
        row = BoxLayout(size_hint=(1, None), height=dp(36), spacing=dp(8))
        for action in self.request.get('options') or DOCUMENT_OPTIONS:
            label = OPTION_LABELS.get(action, str(action).upper())
            color = (screens.CONFIRM_COLOR if action in ('save', 'finish')
                     else screens.CANCEL_COLOR if action in ('cancel', 'cancel_session', 'stay')
                     else screens.HOME_COLOR)
            button = _make_button(label, lambda *_a, choice=action: self.choose(choice),
                                  color=color, width=dp(140))
            button.size_hint_x = 1
            row.add_widget(button)
        panel.add_widget(row)
        self.add_widget(panel)

    def _sync_backdrop(self, *args):
        self._backdrop.pos = self.pos
        self._backdrop.size = self.size

    def choose(self, action):
        self.decision = action
        if callable(self.on_decision):
            try:
                self.on_decision(action)
            finally:
                self.close()
        else:
            self.close()
        return action

    def close(self, *args):
        if self.parent is not None:
            self.parent.remove_widget(self)


def show_navigation_guard_overlay(parent, request, on_decision):
    """Add a :class:`NavigationGuardOverlay` to ``parent`` and return it."""
    overlay = NavigationGuardOverlay(request, on_decision)
    parent.add_widget(overlay)
    return overlay


def make_overlay_prompt_handler(parent):
    """Return a ``prompt_handler`` that blocks via the modal overlay.

    The handler returns the safe blocking action immediately (the overlay resolves
    asynchronously); the workspace then calls ``guard.apply`` with the final
    decision when the operator picks an option. This keeps the guard synchronous
    and avoids a second keyboard root.
    """
    def handler(request):
        show_navigation_guard_overlay(parent, request, lambda action: None)
        return 'stay' if request.get('kind') == 'session' else 'cancel'
    return handler
