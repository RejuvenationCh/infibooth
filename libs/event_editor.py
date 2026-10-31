"""InfiBooth in-app desktop event setup screen (Kivy).

Native (no browser/webview) operator screen over ``libs.event_editor_model`` and the
existing ``libs.events.EventStore``: event list/create/duplicate/rename/activate,
timing + branding settings, layout whitelist with capture-readiness markers, a
preflight panel, save/apply and launch-booth actions.

Integration points for the Lead (``photoboothapp.py`` / ``libs/screens.py``):
- register ``ScreenMgr.EVENT_EDITOR = 'event_editor'`` and add
  ``EventEditorScreen(app, name=ScreenMgr.EVENT_EDITOR)`` to ``ScreenMgr.pb_screens``;
- the screen uses ``app.event_store`` (EventStore) when present and
  ``libs.app_paths.templates_dir()`` for layouts;
- optional injectable hooks (set attributes after construction or pass kwargs):
  ``edit_layout_callback(filename)``, ``launch_callback()``,
  ``camera_status_provider()``, ``printer_status_provider()``,
  ``storage_status_provider()``;
- session safety: the screen reads the running session from
  ``app.get_active_session()`` / ``app.active_session`` (Lead wires) and passes it
  to the model, which blocks edits/activation while a guest session is active;
- runtime timing: ``libs.events.effective_timing(event_snapshot['settings'])``
  yields ``countdown_first``/``countdown_next``/``confirm_timeout_seconds``/
  ``review_timeout_seconds`` for the capture screens;
- packaged check hook: ``screen.scripted_check()`` (no user input required).
"""

from __future__ import annotations

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Rectangle
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

import libs.screens as screens
from libs import app_paths
from libs.event_editor_model import EventEditorError, EventEditorModel
from libs.kivywidgets import RoundedButton

TEXT_COLOR = (0.93, 0.93, 0.93, 1)
ACCENT_COLOR = screens.hex_to_rgba('#f0b84b')
PANEL_COLOR = (0.10, 0.16, 0.22, 1)
FONT_TINY = sp(11)
FONT_SMALL = sp(12.5)
FONT_NORMAL = sp(14)
FONT_TITLE = sp(20)


def _button(text, on_release, color=None, width=dp(112), height=dp(36), font_size=None):
    button = RoundedButton(
        text=text,
        size_hint=(None, None),
        size=(width, height),
        background_color=color or screens.CONFIRM_COLOR,
        corner_radius=dp(6),
        font_size=font_size or FONT_SMALL,
        bold=True,
        shorten=True, max_lines=1,
        halign='center',
        valign='middle',
    )
    button.bind(size=button.setter('text_size'))
    button.bind(on_release=on_release)
    return button


def _label(text='', size_hint=(1, None), height=dp(22), font_size=None, bold=False,
           color=TEXT_COLOR, halign='left', width=None):
    if width:
        size_hint = (None, 1)
    label = Label(
        text=text,
        size_hint=size_hint,
        width=width or 0,
        height=height,
        color=color,
        bold=bold,
        font_size=font_size or FONT_SMALL,
        halign=halign,
        valign='middle',
    )
    label.bind(size=label.setter('text_size'))
    return label


def _input(text='', width=None, height=dp(32), multiline=False):
    return TextInput(
        text=str(text or ''),
        multiline=multiline,
        size_hint_x=None if width else 1,
        width=width or 0,
        height=height,
        size_hint_y=None,
        font_size=FONT_SMALL,
        padding=(dp(6), dp(4)),
    )


class EventEditorOverlay(FloatLayout):
    """Simple modal overlay in the existing editor style."""

    def __init__(self, screen, title, body, actions, **kwargs):
        super().__init__(**kwargs)
        self.screen = screen
        with self.canvas.before:
            Color(0, 0, 0, 0.55)
            self._backdrop = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._sync_backdrop, size=self._sync_backdrop)

        panel = BoxLayout(
            orientation='vertical',
            size_hint=(0.6, None),
            height=dp(240),
            pos_hint={'center_x': 0.5, 'center_y': 0.5},
            padding=(dp(16), dp(12), dp(16), dp(12)),
            spacing=dp(10),
        )
        with panel.canvas.before:
            Color(*PANEL_COLOR)
            panel_background = Rectangle(pos=panel.pos, size=panel.size)
        panel.bind(
            pos=lambda instance, value: setattr(panel_background, 'pos', value),
            size=lambda instance, value: setattr(panel_background, 'size', value),
        )
        panel.add_widget(_label(title, height=dp(34), font_size=FONT_TITLE,
                                bold=True, color=ACCENT_COLOR))
        panel.add_widget(body)
        row = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(8))
        for text, callback, color in actions:
            row.add_widget(_button(text, callback, color=color))
        panel.add_widget(row)
        self.add_widget(panel)

    def _sync_backdrop(self, *args):
        self._backdrop.pos = self.pos
        self._backdrop.size = self.size


class EventEditorScreen(screens.ColorScreen):
    """Operator event setup screen (list, settings, layouts, preflight)."""

    def __init__(self, app, event_store=None, templates_dir=None, **kwargs):
        super().__init__(**kwargs)
        self.app = app
        self.event_store = event_store if event_store is not None else getattr(app, 'event_store', None)
        self.model = EventEditorModel(
            event_store=self.event_store,
            templates_dir=templates_dir or app_paths.templates_dir(),
        )
        self.edit_layout_callback = None
        self.launch_callback = None
        self.camera_status_provider = None
        self.printer_status_provider = None
        self.storage_status_provider = None
        self._overlays = []
        self._selected_layout = None
        self._updating = False

        self.root_layout = BoxLayout(
            orientation='vertical',
            size_hint=(None, None),
            size=(Window.width, Window.height),
            pos=(0, 0),
            padding=(dp(12), dp(8), dp(12), dp(8)),
            spacing=dp(6),
        )
        self.add_widget(self.root_layout)
        Window.bind(size=self._on_window_resize)
        self._build_toolbar()
        self._build_body()
        Clock.schedule_once(self._force_layout, 0)

    # -- construction -------------------------------------------------------

    def _build_toolbar(self):
        toolbar = BoxLayout(orientation='horizontal', size_hint=(1, None),
                            height=dp(46), spacing=dp(8))
        toolbar.add_widget(_button('BACK', self.on_back, color=screens.HOME_COLOR))
        toolbar.add_widget(_label('EVENTS', height=dp(46), font_size=FONT_TITLE,
                                  bold=True, color=ACCENT_COLOR))
        self.state_label = _label('', height=dp(46), font_size=FONT_SMALL,
                                  halign='right')
        self.state_label.shorten = True
        self.state_label.max_lines = 1
        toolbar.add_widget(self.state_label)
        toolbar.add_widget(_button('SAVE', self.on_save, color=screens.CONFIRM_COLOR))
        toolbar.add_widget(_button('ACTIVATE', self.on_activate, color=screens.SHARE_COLOR))
        toolbar.add_widget(_button('LAUNCH BOOTH', self.on_launch_booth, color=_tint_home()))
        self.root_layout.add_widget(toolbar)

    def _build_body(self):
        body = BoxLayout(orientation='horizontal', size_hint=(1, 1), spacing=dp(10))
        body.add_widget(self._build_event_list_panel())
        body.add_widget(self._build_settings_panel())
        self.root_layout.add_widget(body)

    def _build_event_list_panel(self):
        panel = BoxLayout(orientation='vertical', size_hint=(0.34, 1), spacing=dp(6))
        panel.add_widget(_label('EVENTS', height=dp(28), font_size=FONT_NORMAL, bold=True, color=ACCENT_COLOR))
        scroll = ScrollView(size_hint=(1, 1), do_scroll_x=False)
        self.event_list = GridLayout(cols=1, size_hint_y=None, spacing=dp(5), padding=(0, dp(4)))
        self.event_list.bind(minimum_height=self.event_list.setter('height'))
        scroll.add_widget(self.event_list)
        panel.add_widget(scroll)
        actions = BoxLayout(size_hint=(1, None), height=dp(40), spacing=dp(6))
        actions.add_widget(_button('NEW', self.on_new_event, color=screens.CONFIRM_COLOR,
                                   width=dp(90), font_size=FONT_TINY))
        actions.add_widget(_button('DUPLICATE', self.on_duplicate_event, color=screens.HOME_COLOR,
                                   width=dp(110), font_size=FONT_TINY))
        actions.add_widget(_button('RENAME', self.on_rename_event, color=screens.HOME_COLOR,
                                   width=dp(100), font_size=FONT_TINY))
        panel.add_widget(actions)
        self.events_hint = _label('', height=dp(34), font_size=FONT_TINY,
                                  color=ACCENT_COLOR)
        panel.add_widget(self.events_hint)
        return panel

    def _build_settings_panel(self):
        panel = BoxLayout(orientation='vertical', size_hint=(0.66, 1), spacing=dp(6))
        scroll = ScrollView(size_hint=(1, 1), do_scroll_x=False)
        grid = GridLayout(cols=1, size_hint_y=None, spacing=dp(5), padding=(0, dp(4)))
        grid.bind(minimum_height=grid.setter('height'))
        scroll.add_widget(grid)
        panel.add_widget(scroll)

        grid.add_widget(_label('SETTINGS', height=dp(28), font_size=FONT_NORMAL, bold=True, color=ACCENT_COLOR))
        name_row = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
        name_row.add_widget(_label('Name', width=dp(110), size_hint=(None, 1)))
        self.name_input = _input()
        name_row.add_widget(self.name_input)
        grid.add_widget(name_row)

        grid.add_widget(_label('TIMING', height=dp(28), font_size=FONT_NORMAL, bold=True, color=ACCENT_COLOR))
        self.timing_inputs = {}
        for field, label in (
            ('countdown_first', 'First countdown (s)'),
            ('countdown_next', 'Next countdown (s)'),
            ('confirm_timeout_seconds', 'Confirm timeout (s)'),
            ('review_timeout_seconds', 'Review timeout (s)'),
        ):
            row = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
            row.add_widget(_label(label, width=dp(170), size_hint=(None, 1)))
            field_input = _input(width=dp(90))
            self.timing_inputs[field] = field_input
            row.add_widget(field_input)
            grid.add_widget(row)

        filters_row = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(8))
        filters_row.add_widget(_label('Filters', width=dp(110), size_hint=(None, 1)))
        self.filters_button = _button('FILTERS: ON', self.on_toggle_filters,
                                      color=screens.HOME_COLOR, width=dp(150), height=dp(32))
        filters_row.add_widget(self.filters_button)
        grid.add_widget(filters_row)

        grid.add_widget(_label('BRANDING', height=dp(28), font_size=FONT_NORMAL, bold=True, color=ACCENT_COLOR))
        self.branding_inputs = {}
        for field, label in (
            ('title', 'Title'),
            ('subtitle', 'Subtitle'),
            ('accent_color', 'Accent color'),
            ('logo', 'Logo asset'),
        ):
            row = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
            row.add_widget(_label(label, width=dp(110), size_hint=(None, 1)))
            field_input = _input()
            self.branding_inputs[field] = field_input
            row.add_widget(field_input)
            grid.add_widget(row)

        grid.add_widget(_label('LAYOUTS', height=dp(28), font_size=FONT_NORMAL, bold=True, color=ACCENT_COLOR))
        self.layouts_grid = GridLayout(cols=1, size_hint_y=None, spacing=dp(4))
        self.layouts_grid.bind(minimum_height=self.layouts_grid.setter('height'))
        grid.add_widget(self.layouts_grid)
        edit_row = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(8))
        edit_row.add_widget(_button('EDIT LAYOUT', self.on_edit_layout,
                                    color=screens.SHARE_COLOR, width=dp(150)))
        grid.add_widget(edit_row)

        grid.add_widget(_label('PREFLIGHT', height=dp(28), font_size=FONT_NORMAL, bold=True, color=ACCENT_COLOR))
        self.preflight_label = _label('', height=dp(190), font_size=FONT_TINY,
                                      color=TEXT_COLOR, halign='left')
        grid.add_widget(self.preflight_label)

        self.status_label = _label('Ready', height=dp(40), font_size=FONT_TINY,
                                   color=ACCENT_COLOR)
        panel.add_widget(self.status_label)
        return panel

    # -- helpers ------------------------------------------------------------

    def _on_window_resize(self, window, size):
        if getattr(self, 'root_layout', None) is not None:
            self.root_layout.size = size
            self._force_layout()

    def _force_layout(self, *args):
        if getattr(self, 'root_layout', None) is None:
            return
        self.root_layout.size = (Window.width, Window.height)
        self.root_layout.pos = (0, 0)

        def layout_tree(widget):
            if not isinstance(widget, (BoxLayout, FloatLayout, GridLayout)):
                return
            widget.do_layout()
            for child in widget.children:
                layout_tree(child)

        layout_tree(self.root_layout)

    def set_status(self, message, error=False):
        self.status_label.text = str(message)
        self.status_label.color = screens.hex_to_rgba('#ff6b6b') if error else ACCENT_COLOR

    def show_overlay(self, overlay):
        self._overlays.append(overlay)
        self.add_widget(overlay)
        return overlay

    def dismiss_overlay(self, overlay):
        if overlay in self._overlays:
            self._overlays.remove(overlay)
        if overlay.parent:
            self.remove_widget(overlay)

    def _active_session(self):
        getter = getattr(self.app, 'get_active_session', None)
        if callable(getter):
            try:
                return getter()
            except Exception:
                return None
        return getattr(self.app, 'active_session', None) or getattr(self.app, 'current_session', None)

    def _call_provider(self, provider_name, app_getter_names):
        provider = getattr(self, provider_name, None)
        if callable(provider):
            try:
                return provider()
            except Exception:
                return None
        for getter_name in app_getter_names:
            getter = getattr(self.app, getter_name, None)
            if callable(getter):
                try:
                    return getter()
                except Exception:
                    return None
        return None

    def camera_status(self):
        return self._call_provider('camera_status_provider', ('get_camera_status', 'camera_status'))

    def printer_status(self):
        return self._call_provider('printer_status_provider', ('get_printer_status', 'printer_status'))

    def storage_status(self):
        return self._call_provider('storage_status_provider', ('get_storage_status', 'storage_status'))

    # -- form <-> model -----------------------------------------------------

    def _load_form_from_model(self):
        self._updating = True
        try:
            event = self.model.draft or {}
            settings = event.get('settings') or {}
            branding = event.get('branding') or {}
            timing = self.model.effective_timing(event)
            self.name_input.text = str(event.get('name') or '')
            for field, widget in self.timing_inputs.items():
                widget.text = str(timing.get(field, ''))
            self.branding_inputs['title'].text = str(branding.get('title') or '')
            self.branding_inputs['subtitle'].text = str(branding.get('subtitle') or '')
            self.branding_inputs['accent_color'].text = str(branding.get('accent_color') or '')
            self.branding_inputs['logo'].text = str(branding.get('logo') or '')
            filters_on = bool(settings.get('filters', True))
            self.filters_button.text = 'FILTERS: ON' if filters_on else 'FILTERS: OFF'
            self._refresh_layouts()
        finally:
            self._updating = False

    def _parse_int(self, widget, label, errors):
        raw = (widget.text or '').strip()
        try:
            return int(raw)
        except (TypeError, ValueError):
            errors.append(f'{label} must be a whole number.')
            return None

    def apply_form_to_model(self):
        """Copy the native form into the draft model; returns a list of errors."""
        if self.model.draft is None:
            return ['Select or create an event first.']
        errors = []
        try:
            name = (self.name_input.text or '').strip()
            if name:
                self.model.set_name(name)
            timing_values = {}
            for field, label in (
                ('countdown_first', 'First countdown'),
                ('countdown_next', 'Next countdown'),
                ('confirm_timeout_seconds', 'Confirm timeout'),
                ('review_timeout_seconds', 'Review timeout'),
            ):
                parsed = self._parse_int(self.timing_inputs[field], label, errors)
                if parsed is not None:
                    timing_values[field] = parsed
            if not errors:
                self.model.set_timing(**timing_values)
            branding = {}
            for field in ('title', 'subtitle', 'accent_color'):
                branding[field] = (self.branding_inputs[field].text or '').strip()
            logo_text = (self.branding_inputs['logo'].text or '').strip()
            branding['logo'] = logo_text or None
            self.model.set_branding(**branding)
            self.model.set_filters(self.filters_button.text.endswith('ON'))
        except EventEditorError as exc:
            errors.append(str(exc))
        if errors:
            self.set_status(errors[0], error=True)
        return errors

    def _form_matches_model(self):
        if self.model.draft is None:
            return True
        event = self.model.draft
        settings = event.get('settings') or {}
        branding = event.get('branding') or {}
        timing = self.model.effective_timing(event)
        expected = {
            'name': str(event.get('name') or ''),
            'title': str(branding.get('title') or ''),
            'subtitle': str(branding.get('subtitle') or ''),
            'accent_color': str(branding.get('accent_color') or ''),
            'logo': str(branding.get('logo') or ''),
            'filters': 'FILTERS: ON' if settings.get('filters', True) else 'FILTERS: OFF',
        }
        actual = {
            'name': self.name_input.text,
            'title': self.branding_inputs['title'].text,
            'subtitle': self.branding_inputs['subtitle'].text,
            'accent_color': self.branding_inputs['accent_color'].text,
            'logo': self.branding_inputs['logo'].text,
            'filters': self.filters_button.text,
        }
        if any(str(expected[key]).strip() != str(actual[key]).strip() for key in expected):
            return False
        for field, widget in self.timing_inputs.items():
            try:
                if int((widget.text or '').strip()) != int(timing.get(field)):
                    return False
            except (TypeError, ValueError):
                return False
        return True

    def has_unsaved_changes(self):
        return self.model.dirty or not self._form_matches_model()

    # -- refresh ------------------------------------------------------------

    def _refresh_all(self):
        if self.event_store is None:
            self.events_hint.text = 'Event storage is unavailable.'
        self._refresh_events()
        self._load_form_from_model()
        self._refresh_preflight()
        self.state_label.text = 'Active: ' + self._active_event_name()

    def _active_event_name(self):
        try:
            event_id = self.model.active_event_id()
        except EventEditorError:
            return '(unavailable)'
        if not event_id:
            return '(none)'
        for event in self.model.list_events():
            if event['id'] == event_id:
                return event['name']
        return '(missing)'

    def _refresh_events(self):
        self.event_list.clear_widgets()
        if self.event_store is None:
            self.events_hint.text = 'Event storage is unavailable.'
            return
        try:
            events = self.model.list_events()
            active_id = self.model.active_event_id()
        except EventEditorError as exc:
            self.events_hint.text = str(exc)
            return
        if not events:
            self.events_hint.text = 'No events yet. Create one to begin.'
            return
        self.events_hint.text = ''
        for event in events:
            selected = event['id'] == self.model.current_event_id
            label = event['name'] + ('  [ACTIVE]' if event['id'] == active_id else '')
            if selected:
                label = '> ' + label
            button = _button(label, lambda *_args, event_id=event['id']: self.on_select_event(event_id),
                             color=screens.SHARE_COLOR if selected else screens.HOME_COLOR,
                             width=dp(300), height=dp(36), font_size=FONT_TINY)
            button.halign = 'left'
            button.size_hint_x = 1
            self.event_list.add_widget(button)

    def _refresh_layouts(self):
        self.layouts_grid.clear_widgets()
        assigned = list(((self.model.draft or {}).get('settings') or {}).get('templates') or [])
        try:
            available = self.model.available_layouts()
        except Exception:
            available = []
        readiness = {item['filename']: item for item in available}
        filenames = sorted(set(assigned) | set(readiness))
        if not filenames:
            self.layouts_grid.add_widget(_label('No layout files found. Create one in the layout editor.',
                                                height=dp(30), font_size=FONT_TINY))
            return
        for filename in filenames:
            info = readiness.get(filename) or self.model.inspect_layout(filename)
            assigned_now = filename in assigned
            marker = 'OK' if info['ok'] else 'ISSUE'
            text = f"{'[x]' if assigned_now else '[ ]'} {filename}  ({marker}, {info['captures']} capture(s))"
            color = screens.CONFIRM_COLOR if assigned_now else screens.HOME_COLOR
            button = _button(text, lambda *_args, name=filename: self.on_toggle_layout(name),
                             color=color, width=dp(520), height=dp(32),
                             font_size=FONT_TINY)
            button.halign = 'left'
            button.size_hint_x = 1
            self.layouts_grid.add_widget(button)
            if self._selected_layout is None and assigned_now:
                self._selected_layout = filename

    def _refresh_preflight(self):
        try:
            result = self.model.preflight(
                camera_status=self.camera_status(),
                printer_status=self.printer_status(),
                storage_status=self.storage_status(),
            )
        except EventEditorError as exc:
            self.preflight_label.text = str(exc)
            return
        lines = []
        if result['can_launch']:
            lines.append('READY TO LAUNCH')
        elif result['can_author']:
            lines.append('AUTHORING OK - fix launch blockers before capturing:')
        else:
            lines.append('NOT READY')
        for issue in result['issues']:
            prefix = 'ERROR' if issue['severity'] == 'error' else 'WARN'
            lines.append(f'{prefix}: {issue["message"]}')
        if not result['issues']:
            lines.append('All checks passed.')
        timing = result['timing']
        lines.append(
            f"Timing: first {timing['countdown_first']}s, next {timing['countdown_next']}s, "
            f"confirm {timing['confirm_timeout_seconds']}s, review {timing['review_timeout_seconds']}s")
        self.preflight_label.text = '\n'.join(lines)

    # -- event list actions -------------------------------------------------

    def _select_event(self, event_id):
        try:
            self.model.select_event(event_id)
        except EventEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        self._selected_layout = None
        self._refresh_all()
        self.set_status('Selected event')

    def _confirm_if_unsaved(self, on_confirm, message='Discard unsaved event changes?'):
        if not self.has_unsaved_changes():
            on_confirm()
            return
        body = _label(message, height=dp(60), font_size=FONT_SMALL)
        self.show_overlay(EventEditorOverlay(
            self, 'UNSAVED CHANGES', body,
            (('DISCARD', lambda *_args: self._overlay_confirm(on_confirm), screens.HOME_COLOR),
             ('CANCEL', self._dismiss_top_overlay, screens.CONFIRM_COLOR)),
        ))

    def _overlay_confirm(self, on_confirm):
        self._dismiss_top_overlay()
        on_confirm()

    def _dismiss_top_overlay(self, *args):
        if self._overlays:
            self.dismiss_overlay(self._overlays[-1])

    def on_select_event(self, event_id):
        if event_id == self.model.current_event_id and not self.has_unsaved_changes():
            return
        self._confirm_if_unsaved(lambda: self._select_event(event_id))

    def on_new_event(self, *args):
        if not self._flush_form():
            return
        self._confirm_if_unsaved(self._open_new_event_overlay,
                                 message='Discard unsaved changes to the current event and create a new one?')

    def _open_new_event_overlay(self):
        body = BoxLayout(orientation='vertical', size_hint_y=None, height=dp(72), spacing=dp(6))
        body.add_widget(_label('Event name', height=dp(24)))
        name_input = _input(height=dp(34))
        body.add_widget(name_input)
        self.show_overlay(EventEditorOverlay(
            self, 'NEW EVENT', body,
            (('CREATE', lambda *_args: self._create_event(name_input.text), screens.CONFIRM_COLOR),
             ('CANCEL', self._dismiss_top_overlay, screens.HOME_COLOR)),
        ))

    def _create_event(self, name):
        self._dismiss_top_overlay()
        try:
            self.model.create_event((name or '').strip() or 'New event',
                                    active_session=self._active_session())
        except EventEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        self._refresh_all()
        self.set_status('Event created')

    def on_duplicate_event(self, *args):
        if not self._flush_form():
            return
        # Duplicate must copy what the operator currently sees, so persist a dirty
        # draft first instead of silently duplicating the older stored document.
        if self.model.dirty and not self.save_current():
            return
        try:
            duplicate = self.model.duplicate_event(active_session=self._active_session())
        except EventEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        self._refresh_all()
        self.set_status(f"Duplicated as {duplicate['name']}")

    def on_rename_event(self, *args):
        name = (self.name_input.text or '').strip()
        if not name or self.model.current_event_id is None:
            self.set_status('Enter a name for the selected event.', error=True)
            return
        if not self._flush_form():
            return
        try:
            # Persist the new name together with the pending settings edits instead
            # of reloading the older stored document over a dirty draft.
            self.model.set_name(name)
            self.model.save(active_session=self._active_session())
        except EventEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        self._refresh_all()
        self.set_status('Event renamed and settings saved')

    # -- settings actions ---------------------------------------------------

    def on_toggle_filters(self, *args):
        self.filters_button.text = 'FILTERS: OFF' if self.filters_button.text.endswith('ON') else 'FILTERS: ON'
        self._refresh_preflight()

    def on_toggle_layout(self, filename):
        if self.model.draft is None:
            return
        assigned = list((self.model.draft.get('settings') or {}).get('templates') or [])
        try:
            if filename in assigned:
                self.model.unassign_layout(filename)
                if self._selected_layout == filename:
                    self._selected_layout = None
            else:
                self.model.assign_layout(filename)
                self._selected_layout = filename
        except EventEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        self._refresh_layouts()
        self._refresh_preflight()
        self.set_status('Layout assignment updated')

    def _flush_form(self):
        """Apply pending form edits to the event draft; invalid input stops navigation."""
        errors = self.apply_form_to_model()
        if errors:
            self.set_status(errors[0], error=True)
            return False
        return True

    def reconcile_layout_assignment(self, event_id, filename):
        """Frame editor Save & use: assign a saved frame without losing form edits.

        Only the assignment is reconciled; unrelated pending event fields in the
        draft/form stay untouched (the form is not reloaded), and saving this
        draft later keeps the assignment.
        """
        try:
            result = self.model.reconcile_layout_assignment(event_id, filename)
        except EventEditorError as exc:
            self.set_status(str(exc), error=True)
            raise
        if self.model.current_event_id == event_id:
            self._refresh_layouts()
            self._refresh_preflight()
            if self._selected_layout is None:
                self._selected_layout = filename
        self.set_status(
            f"Frame {filename} assigned to {result['event_name']}; pending event fields kept.")
        return result

    def on_edit_layout(self, *args):
        # Flush pending timing/branding edits first so the layout-editor round trip
        # keeps them; invalid fields block navigation with the value left intact.
        if not self._flush_form():
            return

        filename, target_error = resolve_edit_layout_target(
            self.model.draft, self._selected_layout)
        if target_error:
            self.set_status(target_error, error=True)
            return

        if callable(self.edit_layout_callback):
            try:
                self.edit_layout_callback(filename)
            except Exception as exc:
                self.set_status(f'Could not open the layout editor: {exc}', error=True)
                return
        else:
            transition = getattr(self.app, 'transition_to', None)
            if callable(transition):
                transition(screens.ScreenMgr.LAYOUT_EDITOR)
            else:
                self.set_status('Layout editor callback is not configured.', error=True)
                return

        if filename:
            self.set_status(f'Editing layout {filename}; event changes are kept.')
        else:
            self.set_status('Creating a new layout; event changes are kept.')

    def on_save(self, *args):
        self.save_current()
        return True

    def save_current(self):
        errors = self.apply_form_to_model()
        if errors:
            return False
        try:
            self.model.save(active_session=self._active_session())
        except EventEditorError as exc:
            self.set_status(str(exc), error=True)
            return False
        self._refresh_all()
        self.set_status('Event saved')
        return True

    def on_activate(self, *args):
        self.activate_current()
        return True

    def activate_current(self):
        if self.model.current_event_id is None:
            self.set_status('Select an event first.', error=True)
            return False
        errors = self.apply_form_to_model()
        if errors:
            return False
        try:
            event = self.model.activate_event(self.model.current_event_id,
                                              active_session=self._active_session())
        except EventEditorError as exc:
            self.set_status(str(exc), error=True)
            return False
        self._refresh_all()
        self.set_status(f"Active event: {event['name']}")
        return True

    def on_launch_booth(self, *args):
        self.launch_booth()
        return True

    def launch_booth(self):
        errors = self.apply_form_to_model()
        if errors:
            return False
        preflight = self.model.preflight(
            camera_status=self.camera_status(),
            printer_status=self.printer_status(),
            storage_status=self.storage_status(),
        )
        if not preflight['can_launch']:
            blocker = preflight['launch_blockers'][0] if preflight['launch_blockers'] else 'Preflight failed.'
            self.set_status(blocker, error=True)
            self._refresh_preflight()
            return False
        if not self.save_current():
            return False
        try:
            self.model.activate_event(self.model.current_event_id,
                                      active_session=self._active_session())
        except EventEditorError as exc:
            self.set_status(str(exc), error=True)
            return False
        if callable(self.launch_callback):
            self.launch_callback()
        else:
            transition = getattr(self.app, 'transition_to', None)
            if callable(transition):
                transition(screens.ScreenMgr.START)
        self.set_status('Launching booth')
        return True

    # -- lifecycle ----------------------------------------------------------

    def on_entry(self, kwargs={}):
        screens.Logger.info('EventEditorScreen: on_entry().')
        self._refresh_all()
        Clock.schedule_once(self._force_layout, 0)

    def on_exit(self, kwargs={}):
        screens.Logger.info('EventEditorScreen: on_exit().')
        for overlay in list(self._overlays):
            self.dismiss_overlay(overlay)

    def return_screen_id(self):
        """Back target: the operator workspace when the shell opened the editor."""
        workspace = getattr(screens.ScreenMgr, 'OPERATOR_WORKSPACE', None)
        if workspace is not None and getattr(
                self.app, '_operator_return_screen', None) == workspace:
            return workspace
        return screens.ScreenMgr.START

    @property
    def selected_event_id(self):
        """The event draft currently open in this screen (shell integration)."""
        return getattr(self.model, 'current_event_id', None)

    def on_back(self, *args):
        self._confirm_if_unsaved(
            lambda: self.app.transition_to(self.return_screen_id()),
            message='Discard unsaved event changes and return to the previous screen?',
        )

    def on_keyboard_action(self):
        return False

    # -- packaged-check hook ------------------------------------------------

    def scripted_check(self):
        """Headless smoke sequence for the packaged desktop check (no user input)."""
        steps = {}
        try:
            result = self.model.scripted_check()
            steps['model'] = bool(result.get('ok'))
            self._refresh_all()
            steps['refresh'] = True
            self._load_form_from_model()
            steps['form_load'] = True
            errors = self.apply_form_to_model()
            steps['form_apply'] = not errors
            preflight = self.model.preflight(
                camera_status={'available': True, 'message': 'Scripted camera ready'},
                storage_status={'ok': True, 'free_gb': 100.0, 'message': 'Scripted storage ready'},
            )
            steps['preflight'] = bool(preflight['can_author'] and preflight['can_launch'])
            steps['summary'] = bool(self.model.status_summary().get('event_id'))
        except Exception as exc:  # noqa: BLE001 - check hook reports failures
            return {'ok': False, 'steps': steps, 'error': str(exc)}
        return {'ok': all(steps.values()), 'steps': steps, 'summary': self.model.status_summary()}


def resolve_edit_layout_target(draft, selected_layout=None):
    """Return ``(filename, error)`` for the Edit Layout action.

    ``filename=None`` means "create a blank layout" (new event / no assignment).
    Never raises; the previous implementation called ``.get`` on a list and
    crashed for a new event with no templates.
    """
    if isinstance(selected_layout, str) and selected_layout.strip():
        return selected_layout.strip(), None
    if not isinstance(draft, dict):
        return None, 'Select or create an event before editing its layout.'
    settings = draft.get('settings')
    if not isinstance(settings, dict):
        return None, None
    templates = settings.get('templates')
    if isinstance(templates, list):
        for candidate in templates:
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip(), None
    return None, None


def _tint_home():
    return screens.hex_to_rgba('#6c5b9e')
