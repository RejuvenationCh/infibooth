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
from kivy.graphics import Color, Line, Rectangle
from kivy.metrics import dp, sp
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

import libs.screens as screens
from libs import app_paths, ui_v2
from libs.event_editor_model import EventEditorError, EventEditorModel

# Dark workspace aliases.  The palette itself lives in ``libs.ui_v2``; these
# names keep the event editor readable while the theme can still be switched.
TEXT_COLOR = ui_v2.INK
ACCENT_COLOR = ui_v2.RED
PANEL_COLOR = ui_v2.PAPER_2
FONT_TINY = ui_v2.fs_panel(12)
FONT_SMALL = ui_v2.fs_panel(12.5)
FONT_NORMAL = ui_v2.fs_panel(13.5)
FONT_TITLE = ui_v2.fs_panel(20)
FONT_SECTION = ui_v2.fs_panel(15)
FONT_META = ui_v2.fs_panel(12)
INPUT_FONT = sp(13)

SELECTION_FILL = getattr(ui_v2, 'SELECTED', ui_v2.hex_rgba('#3a2a24'))
FIELD_FILL = ui_v2.PAPER if ui_v2.IS_DARK else ui_v2.hex_rgba('#fbf7ee')
FIELD_BORDER = ui_v2.RULE
FOCUS_RING = getattr(ui_v2, 'FOCUS', ui_v2.RED)
DANGER = getattr(ui_v2, 'ERROR', ui_v2.RED)


def _contrast_text(fill):
    """Return dark or light type for a solid fill."""
    try:
        r, g, b = fill[0], fill[1], fill[2]
    except (TypeError, IndexError):
        return ui_v2.INK
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return ui_v2.PAPER if luminance < 0.62 else ui_v2.INK


def _paint(widget, fill, line=None):
    """Paint a flat surface fill (and optional hairline border) behind content."""
    with widget.canvas.before:
        Color(*fill)
        background = Rectangle(pos=widget.pos, size=widget.size)
    widget.bind(pos=lambda _w, value: setattr(background, 'pos', value),
                size=lambda _w, value: setattr(background, 'size', value))
    if line is not None:
        with widget.canvas.after:
            Color(*line)
            border = Line(rectangle=(widget.x, widget.y, widget.width, widget.height),
                          width=1)

        def _sync_border(instance, _value):
            border.rectangle = (instance.x, instance.y,
                                instance.width, instance.height)

        widget.bind(pos=_sync_border, size=_sync_border)
    return widget


def _bottom_rule(widget, color=ui_v2.RULE):
    with widget.canvas.after:
        Color(*color)
        rule_line = Line(points=[widget.x, widget.y, widget.right, widget.y], width=1)

    def _sync_rule(instance, _value):
        rule_line.points = [instance.x, instance.y,
                            instance.right, instance.y]

    widget.bind(pos=_sync_rule, size=_sync_rule)
    return widget


def _vrule(color=ui_v2.RULE, height=None):
    """A one-pixel vertical rule that stretches to its row's height."""
    rule = Widget(size_hint=(None, 1) if height is None else (None, None),
                  width=dp(1))
    if height is not None:
        rule.height = height
    with rule.canvas:
        Color(*color)
        rect = Rectangle(pos=rule.pos, size=rule.size)
    rule.bind(pos=lambda _w, value: setattr(rect, 'pos', value),
              size=lambda _w, value: setattr(rect, 'size', value))
    return rule


def _label(text='', size_hint=(1, None), height=dp(22), font_size=None, bold=False,
           color=TEXT_COLOR, halign='left', width=None, font=None, valign='middle',
           markup=False, shorten=False, max_lines=None):
    if width:
        size_hint = (None, 1)
    label = Label(
        text=text,
        size_hint=size_hint,
        width=width or 0,
        height=height,
        color=color,
        bold=bold,
        font_name=font or (ui_v2.FONT_STRONG if bold else ui_v2.FONT_BODY),
        font_size=font_size or FONT_SMALL,
        halign=halign,
        valign=valign,
        markup=markup,
    )
    if shorten:
        label.shorten = True
    if max_lines:
        label.max_lines = max_lines
    label.bind(size=label.setter('text_size'))
    return label


def _button(text, on_release, color=None, width=dp(112), height=dp(38), font_size=None,
            font=None, fill=None, line=None, text_color=None, halign='center'):
    """Flat dark button: outline by default, solid fill when a colour is given."""
    if color is None:
        default_fill = ui_v2.TRANSPARENT
        default_line = ui_v2.RULE_STRONG
        default_text = ui_v2.INK
    else:
        default_fill = color
        default_line = color
        default_text = _contrast_text(color)
    points = font_size if font_size is not None else 10.4
    button = ui_v2.PaperButton(
        text=text,
        size_hint=(None, None),
        size=(width, height),
        fill=fill if fill is not None else default_fill,
        line=line if line is not None else default_line,
        color=text_color if text_color is not None else default_text,
        font=font or ui_v2.FONT_DISPLAY_STRONG,
        font_size=points,
        shorten=True, max_lines=1,
        halign=halign,
        valign='middle',
    )
    button.bind(on_release=on_release)
    return button


def _mono_label(text='', height=dp(20), size=FONT_META, color=ui_v2.INK_3,
                halign='left', strong=False, width=None, shorten=False,
                max_lines=None, valign='middle'):
    return _label(text, height=height, font_size=size,
                  font=ui_v2.FONT_MONO_STRONG if strong else ui_v2.FONT_MONO,
                  color=color, halign=halign, width=width, shorten=shorten,
                  max_lines=max_lines, valign=valign)


class EventField(TextInput):
    """Text field sized for the dark workspace: 40 pt, 13 pt mono, focus ring."""

    def __init__(self, text='', width=None, height=dp(40), multiline=False, **kwargs):
        super().__init__(
            text=str(text or ''),
            multiline=multiline,
            size_hint_x=None if width else 1,
            width=width or 0,
            height=height,
            size_hint_y=None,
            font_name=ui_v2.FONT_MONO,
            font_size=INPUT_FONT,
            foreground_color=ui_v2.INK,
            background_color=FIELD_FILL,
            cursor_color=ui_v2.RED,
            padding=(dp(10), dp(9), dp(10), dp(9)),
            **kwargs,
        )
        self.background_normal = ''
        self.background_active = ''
        with self.canvas.after:
            self._border_color = Color(*FIELD_BORDER)
            self._border = Line(rectangle=(self.x, self.y, self.width, self.height),
                                width=1)
        self.bind(pos=self._sync_border, size=self._sync_border, focus=self._sync_border)
        self._sync_border()

    def _sync_border(self, *args):
        self._border.rectangle = (self.x, self.y, self.width, self.height)
        self._border_color.rgba = FOCUS_RING if self.focus else FIELD_BORDER


def _input(text='', width=None, height=dp(40), multiline=False):
    return EventField(text=text, width=width, height=height, multiline=multiline)


class StatusBadge(Label):
    """Small word badge.  Status is always spelled out, never colour-only."""

    def __init__(self, text='', active=False, width=dp(76), **kwargs):
        super().__init__(
            text=text,
            size_hint=(None, None),
            size=(width, dp(24)),
            color=ui_v2.INK_3,
            font_name=ui_v2.FONT_MONO_STRONG,
            font_size=sp(12),
            halign='center',
            valign='middle',
            **kwargs,
        )
        with self.canvas.before:
            self._bg_color = Color(*ui_v2.TRANSPARENT)
            self._bg = Rectangle(pos=self.pos, size=self.size)
            self._line_color = Color(*ui_v2.RULE_STRONG)
            self._line = Line(rectangle=(self.x, self.y, self.width, self.height),
                              width=1)
        self.bind(pos=self._sync_badge, size=self._sync_badge)
        self.bind(size=self.setter('text_size'))
        self.set_state(text, active)

    def _sync_badge(self, *args):
        self._bg.pos = self.pos
        self._bg.size = self.size
        self._line.rectangle = (self.x, self.y, self.width, self.height)

    def set_state(self, text, active):
        self.text = text
        self._bg_color.rgba = ui_v2.RED if active else ui_v2.TRANSPARENT
        self._line_color.rgba = ui_v2.RED if active else ui_v2.RULE_STRONG
        self.color = _contrast_text(ui_v2.RED) if active else ui_v2.INK_2


def _format_stamp(value):
    if not value:
        return '—'
    try:
        return str(value).replace('T', ' ')[:16]
    except Exception:
        return str(value)


class EventCard(ButtonBehavior, BoxLayout):
    """One real event in the project launcher."""

    def __init__(self, event, index, selected, active, on_select, **kwargs):
        super().__init__(
            orientation='horizontal',
            size_hint_y=None,
            height=dp(96),
            padding=(dp(8), dp(8), dp(8), dp(8)),
            spacing=dp(6),
            **kwargs,
        )
        self._selected = selected
        self._on_select = on_select
        _paint(self, SELECTION_FILL if selected else ui_v2.PAPER_2,
               ui_v2.RED if selected else ui_v2.RULE)
        if selected:
            with self.canvas.after:
                Color(*ui_v2.RED)
                self._bar = Rectangle(pos=(self.x, self.y),
                                      size=(dp(3), self.height))
            self.bind(pos=lambda _w, value: setattr(
                self._bar, 'pos', (value[0], value[1])))
            self.bind(size=lambda _w, value: setattr(
                self._bar, 'size', (dp(3), value[1])))

        self.add_widget(_mono_label(
            f'{index:02d}', height=dp(76), size=FONT_META,
            color=ui_v2.INK_2 if selected else ui_v2.INK_3,
            halign='center', width=dp(18), valign='top'))

        body = BoxLayout(orientation='vertical', size_hint=(1, 1),
                         spacing=dp(2), padding=(0, dp(2)))
        body.add_widget(_label(
            str(event.get('name') or 'Untitled event'), height=dp(52),
            font_size=ui_v2.fs_panel(15), font=ui_v2.FONT_DISPLAY_STRONG,
            color=ui_v2.INK, shorten=False, max_lines=2))
        body.add_widget(_mono_label(
            'Updated ' + _format_stamp(event.get('updated_at'))[:10],
            height=dp(20), size=FONT_META,
            color=ui_v2.INK_2 if selected else ui_v2.INK_3,
            shorten=True, max_lines=1))
        self.add_widget(body)

        badge_anchor = AnchorLayout(anchor_x='center', anchor_y='center',
                                    size_hint=(None, 1), width=dp(52))
        badge_anchor.add_widget(StatusBadge(
            'ACTIVE' if active else 'IDLE', active, width=dp(50)))
        self.add_widget(badge_anchor)
        self.bind(state=self._on_state)

    def _on_state(self, *args):
        self.opacity = 0.82 if self.state == 'down' else 1.0

    def on_release(self):
        self._on_select()


class LayoutRow(ButtonBehavior, BoxLayout):
    """One real layout file; clicking toggles assignment through the model."""

    def __init__(self, filename, info, assigned, on_toggle, **kwargs):
        super().__init__(
            orientation='horizontal',
            size_hint_y=None,
            height=dp(64),
            padding=(dp(12), dp(7), dp(12), dp(7)),
            spacing=dp(10),
            **kwargs,
        )
        self._on_toggle = on_toggle
        _paint(self, SELECTION_FILL if assigned else ui_v2.PAPER_2,
               ui_v2.RED if assigned else ui_v2.RULE_STRONG)

        body = BoxLayout(orientation='vertical', size_hint=(1, 1),
                         spacing=dp(2), padding=(0, dp(1)))
        body.add_widget(_label(
            filename, height=dp(26), font_size=FONT_NORMAL,
            font=ui_v2.FONT_MONO, color=ui_v2.INK, shorten=True, max_lines=1))
        status = 'OK' if info.get('ok') else 'ISSUE'
        captures = int(info.get('captures') or 0)
        marker = 'ASSIGNED' if assigned else 'AVAILABLE'
        body.add_widget(_mono_label(
            f'{marker} · {status} · {captures} capture' + ('' if captures == 1 else 's'),
            height=dp(20), size=FONT_META,
            color=(DANGER if not assigned else ui_v2.INK_2)
            if status == 'ISSUE' else (
                ui_v2.INK_2 if assigned else ui_v2.INK_3),
            shorten=True, max_lines=1))
        self.add_widget(body)
        self.bind(state=self._on_state)

    def _on_state(self, *args):
        self.opacity = 0.82 if self.state == 'down' else 1.0

    def on_release(self):
        self._on_toggle()


class EventEditorOverlay(FloatLayout):
    """Modal sheet on the dark workspace system."""

    def __init__(self, screen, title, body, actions, **kwargs):
        super().__init__(**kwargs)
        self.screen = screen
        with self.canvas.before:
            Color(0, 0, 0, 0.64)
            self._backdrop = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._sync_backdrop, size=self._sync_backdrop)

        panel = BoxLayout(
            orientation='vertical',
            size_hint=(None, None),
            width=min(Window.width * 0.64, dp(680)),
            height=body.height + dp(154),
            pos_hint={'center_x': 0.5, 'center_y': 0.5},
            padding=(dp(20), dp(16), dp(20), dp(16)),
            spacing=dp(10),
        )
        _paint(panel, ui_v2.PAPER_2, ui_v2.RULE_STRONG)
        with panel.canvas.after:
            Color(*ui_v2.RED)
            stamp = Rectangle(pos=(panel.x, panel.top - dp(3)),
                              size=(panel.width, dp(3)))
        panel.bind(pos=lambda _w, value: setattr(
            stamp, 'pos', (value[0], value[1] + panel.height - dp(3))))
        panel.bind(size=lambda _w, value: setattr(
            stamp, 'size', (value[0], dp(3))))

        heading = _label(title, height=dp(40), font_size=ui_v2.fs_panel(20),
                         font=ui_v2.FONT_DISPLAY_BOLD, color=ui_v2.INK,
                         shorten=True, max_lines=1)
        panel.add_widget(heading)
        panel.add_widget(body)
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        row.add_widget(Widget())
        for text, callback, color in actions:
            row.add_widget(_button(text, callback, color=color,
                                   width=dp(112), height=dp(40),
                                   font_size=10.2))
        panel.add_widget(row)
        self.add_widget(panel)

    def _sync_backdrop(self, *args):
        self._backdrop.pos = self.pos
        self._backdrop.size = self.size


class EventEditorScreen(screens.ColorScreen):
    """Dark project workspace: event launcher plus a structured event docket."""

    background_color = ui_v2.PAPER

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
            padding=(0, 0, 0, 0),
            spacing=0,
        )
        self.add_widget(self.root_layout)
        Window.bind(size=self._on_window_resize)
        self._build_toolbar()
        self._build_body()
        self.bind(size=lambda *_args: self._resize_columns())
        self._resize_columns()
        Clock.schedule_once(self._force_layout, 0)

    # -- construction -------------------------------------------------------

    def _build_toolbar(self):
        toolbar = BoxLayout(orientation='horizontal', size_hint=(1, None),
                            height=dp(72), spacing=dp(8),
                            padding=(dp(16), dp(8), dp(16), dp(8)))
        _paint(toolbar, ui_v2.PAPER_2)
        _bottom_rule(toolbar)
        toolbar.add_widget(_button(
            'BACK', self.on_back, width=dp(76), height=dp(36),
            font_size=10.0, font=ui_v2.FONT_MONO_MEDIUM))
        toolbar.add_widget(ui_v2.TabButton(
            text='EVENTS', active=True, size_hint=(None, None),
            size=(dp(98), dp(34)), font_size=11.2))
        toolbar.add_widget(_vrule(height=dp(24)))

        title_block = BoxLayout(orientation='vertical', size_hint_x=1,
                                spacing=dp(2), padding=(dp(2), 0))
        self.page_title = _label('EVENTS', height=dp(30), font_size=FONT_TITLE,
                                 font=ui_v2.FONT_DISPLAY_STRONG, color=ui_v2.INK,
                                 shorten=True, max_lines=1)
        self.state_label = _mono_label('', height=dp(20), size=FONT_META,
                                       color=ui_v2.INK_3, shorten=True, max_lines=1)
        title_block.add_widget(self.page_title)
        title_block.add_widget(self.state_label)
        toolbar.add_widget(title_block)

        toolbar.add_widget(_button('SAVE', self.on_save, width=dp(96),
                                   height=dp(38), font_size=10.2))
        toolbar.add_widget(_button('ACTIVATE', self.on_activate, width=dp(116),
                                   height=dp(38), font_size=10.2))
        toolbar.add_widget(_button('LAUNCH BOOTH', self.on_launch_booth,
                                   color=ui_v2.RED, width=dp(184), height=dp(44),
                                   font_size=10.6))
        self.root_layout.add_widget(toolbar)

    def _build_body(self):
        body = BoxLayout(orientation='horizontal', size_hint=(1, 1), spacing=0)
        self.list_panel = self._build_event_list_panel()
        self.list_panel.size_hint_x = None
        body.add_widget(self.list_panel)
        body.add_widget(_vrule(ui_v2.RULE_STRONG))
        body.add_widget(self._build_workspace())
        self.root_layout.add_widget(body)

    def _resize_columns(self, *args):
        if getattr(self, 'list_panel', None) is None:
            return
        width = self.width if self.width > 1 else Window.width
        density = dp(1) or 1
        logical_width = width / density
        list_width = max(272, min(340, logical_width * 0.26))
        self.list_panel.width = dp(list_width)

    def _build_event_list_panel(self):
        panel = BoxLayout(orientation='vertical', size_hint=(None, 1),
                          spacing=dp(8),
                          padding=(dp(16), dp(14), dp(16), dp(14)))
        _paint(panel, ui_v2.PAPER_2)

        head = BoxLayout(orientation='horizontal', size_hint_y=None,
                         height=dp(32), spacing=dp(8))
        head.add_widget(_label('Projects', height=dp(32), font_size=FONT_SECTION,
                               font=ui_v2.FONT_DISPLAY_STRONG, color=ui_v2.INK))
        self.event_count_label = _mono_label('', height=dp(32), size=FONT_META,
                                             color=ui_v2.INK_3, halign='right',
                                             width=dp(100))
        head.add_widget(self.event_count_label)
        panel.add_widget(head)

        new_button = _button('NEW EVENT', self.on_new_event, color=ui_v2.RED,
                             width=dp(10), height=dp(44), font_size=10.4)
        new_button.size_hint_x = 1
        panel.add_widget(new_button)

        scroll = ScrollView(size_hint=(1, 1), do_scroll_x=False,
                            bar_width=dp(3), bar_color=ui_v2.RULE_STRONG,
                            bar_inactive_color=ui_v2.RULE,
                            scroll_type=['bars', 'content'])
        self.event_list = GridLayout(cols=1, size_hint_y=None,
                                     spacing=dp(8), padding=(0, dp(2)))
        self.event_list.bind(minimum_height=self.event_list.setter('height'))
        scroll.add_widget(self.event_list)
        panel.add_widget(scroll)

        self.events_hint = _mono_label('', height=dp(44), size=FONT_META,
                                       color=ui_v2.INK_3, max_lines=2)
        panel.add_widget(self.events_hint)
        panel.add_widget(_label(
            'Select a project to open its docket. The active project is used '
            'for every new session.',
            height=dp(64), font_size=FONT_META, font=ui_v2.FONT_BODY,
            color=ui_v2.INK_3, max_lines=3))

        actions = BoxLayout(size_hint=(1, None), height=dp(40), spacing=dp(8))
        duplicate = _button('DUPLICATE', self.on_duplicate_event, width=dp(10),
                            height=dp(40), font_size=9.8)
        duplicate.size_hint_x = 1
        rename = _button('RENAME', self.on_rename_event, width=dp(10),
                         height=dp(40), font_size=9.8)
        rename.size_hint_x = 1
        actions.add_widget(duplicate)
        actions.add_widget(rename)
        panel.add_widget(actions)
        return panel

    def _build_workspace(self):
        panel = BoxLayout(orientation='vertical', size_hint=(1, 1), spacing=0)
        _paint(panel, ui_v2.PAPER)

        head = BoxLayout(orientation='horizontal', size_hint_y=None,
                         height=dp(56), spacing=dp(12),
                         padding=(dp(20), 0, dp(20), 0))
        head.add_widget(_mono_label('EVENT DOCKET', height=dp(56), size=FONT_META,
                                    color=ui_v2.INK_2, strong=True))
        self.docket_meta = _mono_label('', height=dp(56), size=FONT_META,
                                       color=ui_v2.INK_3, halign='right',
                                       shorten=True, max_lines=1)
        head.add_widget(self.docket_meta)
        panel.add_widget(head)
        panel.add_widget(ui_v2.rule())

        scroll = ScrollView(size_hint=(1, 1), do_scroll_x=False,
                            bar_width=dp(3), bar_color=ui_v2.RULE_STRONG,
                            bar_inactive_color=ui_v2.RULE,
                            scroll_type=['bars', 'content'])
        grid = GridLayout(cols=1, size_hint_y=None, spacing=dp(14),
                          padding=(dp(20), dp(16), dp(20), dp(20)))
        grid.bind(minimum_height=grid.setter('height'))
        scroll.add_widget(grid)
        panel.add_widget(scroll)

        identity, identity_body = self._section(
            '01', 'Event details', 'Name, ID and saved state')
        self.name_input = _input()
        identity_body.add_widget(self._field('Event name', self.name_input))
        state_row = BoxLayout(size_hint_y=None, height=dp(28), spacing=dp(10))
        self.active_state_badge = StatusBadge('NO PROJECT', False, width=dp(156))
        state_row.add_widget(self.active_state_badge)
        self.identity_meta = _mono_label('', height=dp(28), size=FONT_META,
                                         color=ui_v2.INK_3, halign='right',
                                         shorten=True, max_lines=1)
        state_row.add_widget(self.identity_meta)
        identity_body.add_widget(state_row)
        self.identity_id = _mono_label('', height=dp(20), size=FONT_META,
                                       color=ui_v2.INK_3, shorten=True,
                                       max_lines=1)
        identity_body.add_widget(self.identity_id)
        grid.add_widget(identity)

        timing, timing_body = self._section('02', 'Timing', 'Seconds')
        timing_grid = GridLayout(cols=2, size_hint_y=None,
                                 spacing=(dp(12), dp(12)))
        timing_grid.bind(minimum_height=timing_grid.setter('height'))
        self.timing_inputs = {}
        for field, field_label in (
            ('countdown_first', 'First countdown (s)'),
            ('countdown_next', 'Next countdown (s)'),
            ('confirm_timeout_seconds', 'Confirm timeout (s)'),
            ('review_timeout_seconds', 'Review timeout (s)'),
        ):
            field_input = _input()
            self.timing_inputs[field] = field_input
            timing_grid.add_widget(self._field(field_label, field_input))
        timing_body.add_widget(timing_grid)
        timing_body.add_widget(ui_v2.rule())
        self.timing_map_labels = {}
        strip = BoxLayout(orientation='horizontal', size_hint_y=None,
                          height=dp(68), spacing=0)
        timing_captions = (
            ('countdown_first', 'FIRST COUNTDOWN'),
            ('countdown_next', 'NEXT COUNTDOWN'),
            ('confirm_timeout_seconds', 'CONFIRM TIMEOUT'),
            ('review_timeout_seconds', 'REVIEW TIMEOUT'),
        )
        for index, (field, caption) in enumerate(timing_captions):
            if index:
                strip.add_widget(_vrule(height=dp(48)))
            cell = BoxLayout(orientation='vertical', spacing=dp(2),
                             padding=(dp(8), 0, dp(8), 0))
            value = _label('—', height=dp(38), font_size=ui_v2.fs_panel(20),
                           font=ui_v2.FONT_DISPLAY_BOLD, color=ui_v2.INK,
                           shorten=True, max_lines=1)
            cell.add_widget(value)
            cell.add_widget(_mono_label(caption, height=dp(20), size=FONT_META,
                                        color=ui_v2.INK_3, shorten=True,
                                        max_lines=1))
            self.timing_map_labels[field] = value
            strip.add_widget(cell)
        timing_body.add_widget(strip)
        for field_input in self.timing_inputs.values():
            field_input.bind(text=lambda *_args: self._sync_timing_map())
        grid.add_widget(timing)

        filters, filters_body = self._section('03', 'Booth filters', 'Guest-facing')
        filters_row = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(12))
        filters_copy = BoxLayout(orientation='vertical', spacing=dp(2))
        filters_copy.add_widget(_label('Guest filters', height=dp(24),
                                       font_size=FONT_NORMAL, color=ui_v2.INK))
        filters_copy.add_widget(_mono_label(
            'Shown on the guest confirm screen.', height=dp(20), size=FONT_META,
            color=ui_v2.INK_3, shorten=True, max_lines=1))
        filters_row.add_widget(filters_copy)
        self.filters_button = _button('FILTERS: ON', self.on_toggle_filters,
                                      width=dp(152), height=dp(40),
                                      font_size=9.8)
        filters_row.add_widget(self.filters_button)
        filters_body.add_widget(filters_row)
        grid.add_widget(filters)

        branding, branding_body = self._section(
            '04', 'Branding', 'Start and share screens')
        branding_grid = GridLayout(cols=2, size_hint_y=None,
                                   spacing=(dp(12), dp(12)))
        branding_grid.bind(minimum_height=branding_grid.setter('height'))
        self.branding_inputs = {}
        for field, field_label in (
            ('title', 'Title'),
            ('subtitle', 'Subtitle'),
            ('accent_color', 'Accent color'),
            ('logo', 'Logo asset'),
        ):
            field_input = _input()
            self.branding_inputs[field] = field_input
            branding_grid.add_widget(self._field(field_label, field_input))
        branding_body.add_widget(branding_grid)
        grid.add_widget(branding)

        layouts, layouts_body = self._section(
            '05', 'Assigned layouts', 'Real template files')
        layouts_head = BoxLayout(size_hint_y=None, height=dp(24), spacing=dp(8))
        layouts_head.add_widget(_mono_label('Capture frames', height=dp(24),
                                           size=FONT_META, color=ui_v2.INK_3))
        self.layouts_note = _mono_label('', height=dp(24), size=FONT_META,
                                        color=ui_v2.INK_3, halign='right',
                                        width=dp(160), shorten=True, max_lines=1)
        layouts_head.add_widget(self.layouts_note)
        layouts_body.add_widget(layouts_head)
        self.layouts_grid = GridLayout(cols=1, size_hint_y=None, spacing=dp(6))
        self.layouts_grid.bind(minimum_height=self.layouts_grid.setter('height'))
        layouts_body.add_widget(self.layouts_grid)
        edit_button = _button('EDIT LAYOUT', self.on_edit_layout, width=dp(10),
                              height=dp(40), font_size=9.8)
        edit_button.size_hint_x = 1
        layouts_body.add_widget(edit_button)
        grid.add_widget(layouts)

        preflight, preflight_body = self._section(
            '06', 'Preflight', 'Live readiness checks')
        self.preflight_label = _label('', height=dp(180),
                                      font_size=ui_v2.fs_panel(12.5),
                                      font=ui_v2.FONT_MONO, color=ui_v2.INK_2,
                                      halign='left', valign='top')
        self.preflight_label.bind(width=lambda *_args: self._queue_preflight_fit())
        preflight_body.add_widget(self.preflight_label)
        grid.add_widget(preflight)

        panel.add_widget(ui_v2.rule())
        footer = BoxLayout(orientation='horizontal', size_hint_y=None,
                           height=dp(60), padding=(dp(20), dp(8), dp(20), dp(8)))
        _paint(footer, ui_v2.PAPER_2)
        self.status_label = _label('Ready', height=dp(44),
                                   font_size=ui_v2.fs_panel(12.5),
                                   font=ui_v2.FONT_MONO, color=ui_v2.INK_2,
                                   shorten=True, max_lines=2)
        footer.add_widget(self.status_label)
        panel.add_widget(footer)
        return panel

    # -- docket composition -------------------------------------------------

    def _section(self, number, title, note=''):
        section = BoxLayout(orientation='vertical', size_hint_y=None,
                            spacing=dp(10),
                            padding=(dp(16), dp(14), dp(16), dp(16)))
        _paint(section, ui_v2.PAPER_2, ui_v2.RULE)
        header = BoxLayout(orientation='horizontal', size_hint_y=None,
                           height=dp(28), spacing=dp(8))
        header.add_widget(_mono_label(number, height=dp(28), size=FONT_META,
                                      color=ui_v2.INK_3, width=dp(28),
                                      strong=True))
        header.add_widget(_label(title, height=dp(28), font_size=FONT_SECTION,
                                 font=ui_v2.FONT_DISPLAY_STRONG, color=ui_v2.INK,
                                 shorten=True, max_lines=1))
        if note:
            header.add_widget(_mono_label(note, height=dp(28), size=FONT_META,
                                          color=ui_v2.INK_3, halign='right',
                                          width=dp(200), shorten=True,
                                          max_lines=1))
        section.add_widget(header)
        content = BoxLayout(orientation='vertical', size_hint_y=None,
                            spacing=dp(10))
        content.bind(minimum_height=content.setter('height'))
        section.add_widget(content)
        section.bind(minimum_height=section.setter('height'))
        return section, content

    def _field(self, text, field):
        cell = BoxLayout(orientation='vertical', size_hint_y=None,
                         height=dp(68), spacing=dp(4))
        cell.add_widget(_label(text, height=dp(22), font_size=FONT_SMALL,
                               color=ui_v2.INK_2))
        cell.add_widget(field)
        return cell

    def _sync_timing_map(self):
        for field, label in getattr(self, 'timing_map_labels', {}).items():
            raw = (self.timing_inputs[field].text or '').strip()
            label.text = f'{raw}s' if raw else '—'

    def _refresh_docket_meta(self):
        event = self.model.draft or {}
        event_id = event.get('id') or ''
        settings = event.get('settings') or {}
        frames = list(settings.get('templates') or [])
        if event_id:
            self.docket_meta.text = (
                f"SCHEMA V1 · {len(frames)} FRAME" + ('' if len(frames) == 1 else 'S'))
        else:
            self.docket_meta.text = 'NO PROJECT SELECTED'
        name = str(event.get('name') or 'Events')
        if getattr(self, 'page_title', None) is not None:
            self.page_title.text = name
        if getattr(self, 'identity_meta', None) is not None:
            self.identity_meta.text = (
                f"Created {_format_stamp(event.get('created_at'))} · "
                f"Updated {_format_stamp(event.get('updated_at'))}")
        if getattr(self, 'identity_id', None) is not None:
            self.identity_id.text = (f'ID {event_id}' if event_id
                                     else 'Select an event or create a new one.')
        if getattr(self, 'active_state_badge', None) is not None:
            try:
                active_id = self.model.active_event_id()
            except EventEditorError:
                active_id = None
            is_active = bool(event_id and event_id == active_id)
            self.active_state_badge.set_state(
                'ACTIVE PROJECT' if is_active else 'INACTIVE PROJECT', is_active)
        self._sync_timing_map()

    # -- helpers ------------------------------------------------------------

    def _on_window_resize(self, window, size):
        if getattr(self, 'root_layout', None) is not None:
            self.root_layout.size = size
            self._resize_columns()
            self._force_layout()
            Clock.schedule_once(self._fit_preflight_label, 0)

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
        self.status_label.color = DANGER if error else ui_v2.INK_2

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
            self._refresh_docket_meta()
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
        active_name = self._active_event_name()
        self.state_label.text = 'Active project: ' + active_name
        self.state_label.color = (
            ui_v2.INK_2 if active_name not in ('(none)', '(unavailable)', '(missing)')
            else ui_v2.INK_3)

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
        self.event_count_label.text = ''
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
        self.event_count_label.text = (
            f'{len(events)} project' + ('' if len(events) == 1 else 's'))
        for index, event in enumerate(events, start=1):
            selected = event['id'] == self.model.current_event_id
            active = event['id'] == active_id
            card = EventCard(
                event, index, selected, active,
                lambda event_id=event['id']: self.on_select_event(event_id),
            )
            self.event_list.add_widget(card)

    def _refresh_layouts(self):
        self.layouts_grid.clear_widgets()
        self.layouts_note.text = ''
        assigned = list(((self.model.draft or {}).get('settings') or {}).get('templates') or [])
        try:
            available = self.model.available_layouts()
        except Exception:
            available = []
        readiness = {item['filename']: item for item in available if item.get('filename')}
        filenames = sorted(set(assigned) | set(readiness))
        if not filenames:
            self.layouts_grid.add_widget(_label(
                'No layout files found. Create one in the layout editor.',
                height=dp(40), font_size=FONT_NORMAL, color=ui_v2.INK_3,
                max_lines=2))
            return
        assigned_count = len([name for name in filenames if name in assigned])
        self.layouts_note.text = f'{assigned_count} OF {len(filenames)} ASSIGNED'
        for filename in filenames:
            try:
                info = readiness.get(filename) or self.model.inspect_layout(filename)
            except Exception:
                info = {'ok': False, 'captures': 0}
            info = info or {'ok': False, 'captures': 0}
            assigned_now = filename in assigned
            self.layouts_grid.add_widget(LayoutRow(
                filename, info, assigned_now,
                lambda *_args, name=filename: self.on_toggle_layout(name)))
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
            self.preflight_label.color = DANGER
            self._queue_preflight_fit()
            return
        lines = []
        has_errors = any(
            str(issue.get('severity')) == 'error' for issue in result['issues'])
        if result['can_launch']:
            lines.append('READY TO LAUNCH')
            self.preflight_label.color = ui_v2.GREEN
        elif result['can_author']:
            lines.append('AUTHORING OK - fix launch blockers before capturing:')
            self.preflight_label.color = DANGER if has_errors else ui_v2.AMBER
        else:
            lines.append('NOT READY')
            self.preflight_label.color = DANGER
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
        self._queue_preflight_fit()

    def _queue_preflight_fit(self):
        Clock.schedule_once(self._fit_preflight_label, 0)

    def _fit_preflight_label(self, *_args):
        label = getattr(self, 'preflight_label', None)
        if label is None:
            return
        width = label.width or (label.parent.width if label.parent is not None else 0)
        if width <= 1:
            return
        label.text_size = (width, None)
        label.texture_update()
        needed = max(dp(28), label.texture_size[1] + dp(8))
        if abs(label.height - needed) > 0.5:
            label.height = needed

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
        body = _label(message, height=dp(64), font_size=ui_v2.fs_panel(13),
                      color=ui_v2.INK_2, max_lines=3)
        self.show_overlay(EventEditorOverlay(
            self, 'UNSAVED CHANGES', body,
            (('DISCARD', lambda *_args: self._overlay_confirm(on_confirm), DANGER),
             ('CANCEL', self._dismiss_top_overlay, None)),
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
        body = BoxLayout(orientation='vertical', size_hint_y=None, height=dp(88), spacing=dp(8))
        body.add_widget(_mono_label('EVENT NAME', height=dp(20), size=FONT_META,
                                    color=ui_v2.INK_3))
        name_input = _input()
        body.add_widget(name_input)
        self.show_overlay(EventEditorOverlay(
            self, 'NEW EVENT', body,
            (('CREATE', lambda *_args: self._create_event(name_input.text), ui_v2.RED),
             ('CANCEL', self._dismiss_top_overlay, None)),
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
