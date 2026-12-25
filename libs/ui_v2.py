"""InfiBooth 2.0 operator design system: dark neutral precision surfaces.

This module is deliberately presentation-only.  It registers the bundled OFL
fonts, exposes the palette, and provides a handful of native Kivy primitives
used by the operator workspace, the frame editor and the event editor.
"""
from __future__ import annotations

import os
from pathlib import Path

from kivy.core.text import LabelBase
from kivy.core.window import Window
from kivy.graphics import Color, Line, Rectangle, RoundedRectangle
from kivy.metrics import dp, sp
from kivy.properties import BooleanProperty, ListProperty, NumericProperty
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.label import Label
from kivy.uix.widget import Widget

from libs import display_settings


def hex_rgba(value, alpha=1.0):
    value = str(value).lstrip('#')
    return (int(value[0:2], 16) / 255.0, int(value[2:4], 16) / 255.0,
            int(value[4:6], 16) / 255.0, alpha)


THEME_PRESETS = {
    'obsidian': {
        'label': 'Obsidian (Pro Studio)',
        'dark': True,
        'BG_CANVAS': '#0d0e11',
        'BG_APP': '#121316',
        'BG_CHROME': '#16181c',
        'BG_PANEL': '#1b1d22',
        'BG_RAISED': '#24272e',
        'BORDER': '#2a2e38',
        'BORDER_STRONG': '#5c6375',
        'TEXT': '#f4f5f7',
        'TEXT_2': '#a9b0be',
        'TEXT_3': '#8890a0',
        'ACCENT': '#e5a93b',
        'ACCENT_HOVER': '#f0bc59',
        'SELECTED': '#2b2619',
        'SUCCESS': '#4cc38a',
        'WARNING': '#e5a93b',
        'ERROR': '#f28482',
        'FOCUS': '#e5a93b',
    },
    'midnight': {
        'label': 'Midnight (macOS Pro)',
        'dark': True,
        'BG_CANVAS': '#0b0d12',
        'BG_APP': '#12151d',
        'BG_CHROME': '#161a24',
        'BG_PANEL': '#1c212e',
        'BG_RAISED': '#252c3d',
        'BORDER': '#2d3548',
        'BORDER_STRONG': '#5e6880',
        'TEXT': '#f2f4f8',
        'TEXT_2': '#a7b0c2',
        'TEXT_3': '#8893a8',
        'ACCENT': '#7aa2f7',
        'ACCENT_HOVER': '#99b8ff',
        'SELECTED': '#25314d',
        'SUCCESS': '#56c795',
        'WARNING': '#e7b35f',
        'ERROR': '#f28b86',
        'FOCUS': '#7aa2f7',
    },
    'espresso': {
        'label': 'Espresso (Warm Studio)',
        'dark': True,
        'BG_CANVAS': '#0f0d0c',
        'BG_APP': '#161311',
        'BG_CHROME': '#1c1815',
        'BG_PANEL': '#231e1b',
        'BG_RAISED': '#2d2723',
        'BORDER': '#38302b',
        'BORDER_STRONG': '#6d625a',
        'TEXT': '#f5f1ec',
        'TEXT_2': '#b8afa6',
        'TEXT_3': '#998f86',
        'ACCENT': '#e07a5f',
        'ACCENT_HOVER': '#eb927a',
        'SELECTED': '#35241e',
        'SUCCESS': '#65c493',
        'WARNING': '#e7b35f',
        'ERROR': '#f28b86',
        'FOCUS': '#e07a5f',
    },
    'daylight': {
        'label': 'Daylight (Bright Venue)',
        'dark': False,
        'BG_CANVAS': '#e2e0da',
        'BG_APP': '#efede8',
        'BG_CHROME': '#e6e4de',
        'BG_PANEL': '#faf9f6',
        'BG_RAISED': '#f0eee9',
        'BORDER': '#d0cdc5',
        'BORDER_STRONG': '#736f66',
        'TEXT': '#181a1f',
        'TEXT_2': '#4b4f58',
        'TEXT_3': '#666a73',
        'ACCENT': '#b45309',
        'ACCENT_HOVER': '#92400e',
        'SELECTED': '#f5e6d3',
        'SUCCESS': '#1e6f43',
        'WARNING': '#9a5a12',
        'ERROR': '#a82820',
        'FOCUS': '#b45309',
    },
}

ACCENT_SWATCHES = (
    ('Amber', '#E5A93B'),
    ('Cobalt', '#7AA2F7'),
    ('Coral', '#E07A5F'),
    ('Emerald', '#4CC38A'),
    ('Cyan', '#38BDF8'),
    ('Rose', '#F472B6'),
)

_THEME_ALIASES = {'dark': 'obsidian', 'light': 'daylight'}


def _canonical_theme(name):
    raw = str(name or 'obsidian').strip().lower()
    raw = _THEME_ALIASES.get(raw, raw)
    return raw if raw in THEME_PRESETS else 'obsidian'


def apply_theme(name=None, accent=None):
    """Apply a built-in studio theme (and optional custom #RRGGBB accent) to ui_v2 tokens."""
    global THEME, IS_DARK
    global BG_APP, BG_CHROME, BG_PANEL, BG_RAISED, BG_CANVAS
    global BORDER, BORDER_STRONG, TEXT, TEXT_2, TEXT_3
    global ACCENT, ACCENT_HOVER, SELECTED, SUCCESS, WARNING, ERROR, FOCUS
    global PAPER, PAPER_2, PAPER_3, PAPER_4, INK, INK_2, INK_3
    global RULE, RULE_STRONG, RED, RED_DEEP, GREEN, AMBER
    global MONITOR, MONITOR_INK, MONITOR_MUTED

    resolved = _canonical_theme(name if name is not None else display_settings.theme())
    spec = THEME_PRESETS[resolved]
    THEME = resolved
    IS_DARK = bool(spec['dark'])

    custom_accent = accent if accent is not None else display_settings.accent()
    accent_hex = (custom_accent if isinstance(custom_accent, str)
                  and len(custom_accent.strip()) == 7 and custom_accent.strip().startswith('#')
                  else spec['ACCENT'])

    BG_CANVAS = hex_rgba(spec['BG_CANVAS'])
    BG_APP = hex_rgba(spec['BG_APP'])
    BG_CHROME = hex_rgba(spec['BG_CHROME'])
    BG_PANEL = hex_rgba(spec['BG_PANEL'])
    BG_RAISED = hex_rgba(spec['BG_RAISED'])
    BORDER = hex_rgba(spec['BORDER'])
    BORDER_STRONG = hex_rgba(spec['BORDER_STRONG'])
    TEXT = hex_rgba(spec['TEXT'])
    TEXT_2 = hex_rgba(spec['TEXT_2'])
    TEXT_3 = hex_rgba(spec['TEXT_3'])
    ACCENT = hex_rgba(accent_hex)
    ACCENT_HOVER = hex_rgba(spec['ACCENT_HOVER']) if accent_hex == spec['ACCENT'] else ACCENT
    SELECTED = hex_rgba(spec['SELECTED'])
    SUCCESS = hex_rgba(spec['SUCCESS'])
    WARNING = hex_rgba(spec['WARNING'])
    ERROR = hex_rgba(spec['ERROR'])
    FOCUS = ACCENT

    PAPER, PAPER_2, PAPER_3, PAPER_4 = BG_APP, BG_PANEL, BG_RAISED, BG_CHROME
    INK, INK_2, INK_3 = TEXT, TEXT_2, TEXT_3
    RULE, RULE_STRONG = BORDER, BORDER_STRONG
    RED, RED_DEEP, GREEN, AMBER = ACCENT, ACCENT_HOVER, SUCCESS, WARNING
    MONITOR = BG_CANVAS if IS_DARK else hex_rgba('#0d0e11')
    MONITOR_INK = hex_rgba('#f4f5f7')
    MONITOR_MUTED = hex_rgba('#9aa1b0')
    return resolved


apply_theme()
WHITE = (1, 1, 1, 1)
TRANSPARENT = (0, 0, 0, 0)


def _display_font_scale():
    """Use logical UI sizes; retain the explicit accessibility scale override."""
    override = os.environ.get('INFIBOOTH_FONT_SCALE', '').strip()
    if override:
        try:
            return max(1.0, min(2.0, float(override)))
        except ValueError:
            pass
    return 1.0


FONT_SCALE = _display_font_scale()


def refresh_font_scale():
    """Recompute the pixel scale once the real display/window size is known."""
    global FONT_SCALE
    FONT_SCALE = _display_font_scale()
    return FONT_SCALE


def fs(size):
    """Scale a typographic size for the current physical display."""
    return sp(float(size) * FONT_SCALE)


def fs_panel(size):
    """Panel pages (editor/events/sessions/camera) need more room per row."""
    scale = 1.0 if Window.width < dp(1120) else min(FONT_SCALE, 1.25)
    return sp(max(12.0, float(size) * scale))


def fs_editor(size):
    """The three-pane editor has fixed panes; cap the type growth."""
    scale = 1.0 if Window.width < dp(1120) else min(FONT_SCALE, 1.2)
    return sp(max(12.0, float(size) * scale))

try:
    from libs.app_paths import assets_dir as _assets_dir
    FONT_DIR = _assets_dir() / 'fonts'
except Exception:  # bundled/partial environments fall back to package-relative data
    FONT_DIR = Path(__file__).resolve().parent.parent / 'assets' / 'fonts'

FONT_BODY = 'V2UI'
FONT_MEDIUM = 'V2UI'
FONT_STRONG = 'V2UISemiBold'
FONT_DISPLAY = 'V2UISemiBold'
FONT_DISPLAY_MEDIUM = 'V2UISemiBold'
FONT_DISPLAY_STRONG = 'V2UISemiBold'
FONT_DISPLAY_BOLD = 'V2UISemiBold'
FONT_MONO = 'V2PlexMono'
FONT_MONO_MEDIUM = 'V2PlexMonoMedium'
FONT_MONO_STRONG = 'V2PlexMonoSemiBold'


def _register():
    fonts = {
        'V2UI': 'Barlow-Regular.ttf',
        'V2UISemiBold': 'Barlow-SemiBold.ttf',
        FONT_MONO: 'IBMPlexMono-Regular.ttf',
        FONT_MONO_MEDIUM: 'IBMPlexMono-Medium.ttf',
        FONT_MONO_STRONG: 'IBMPlexMono-SemiBold.ttf',
    }
    for name, filename in fonts.items():
        path = FONT_DIR / filename
        if path.is_file():
            LabelBase.register(name=name, fn_regular=str(path))


_register()


def label(text='', *, font=FONT_BODY, size=13, color=INK, halign='left',
          valign='middle', bold=False, markup=False, height=None, **kwargs):
    """A compact label with the v2 font stack and sane wrapping defaults."""
    widget = Label(text=text, font_name=font, font_size=fs(size), color=color,
                   halign=halign, valign=valign, bold=bold, markup=markup,
                   **kwargs)
    if height is not None:
        widget.size_hint_y = None
        widget.height = dp(height)
    widget.bind(size=lambda w, s: setattr(w, 'text_size', (max(1, s[0]), max(1, s[1]))))
    return widget


def display(text='', *, size=22, color=INK, halign='left', **kwargs):
    return label(text, font=FONT_DISPLAY_STRONG, size=size, color=color,
                 halign=halign, **kwargs)


def mono(text='', *, size=11.5, color=INK_2, halign='left', **kwargs):
    return label(text, font=FONT_MONO, size=size, color=color, halign=halign, **kwargs)


def rule(color=RULE, height=1, **kwargs):
    return Rule(color=color, thickness=height, **kwargs)


class Rule(Widget):
    """A one-pixel (or thicker) printed rule."""

    def __init__(self, color=RULE, thickness=1, **kwargs):
        super().__init__(**kwargs)
        self.size_hint_y = None
        self.height = dp(thickness)
        with self.canvas:
            self._color = Color(*color)
            self._rect = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._sync, size=self._sync)

    def _sync(self, *args):
        self._rect.pos = self.pos
        self._rect.size = self.size


class PaperButton(ButtonBehavior, Label):
    """Compact studio control with hover feedback, crisp outline, and visible selection."""

    fill_color = ListProperty(list(TRANSPARENT))
    line_color = ListProperty(list(RULE))
    text_color = ListProperty(list(INK))
    active = BooleanProperty(False)
    hovered = BooleanProperty(False)
    active_color = ListProperty(list(RED))

    def __init__(self, text='', *, fill=TRANSPARENT, line=TRANSPARENT, color=INK,
                 font=FONT_DISPLAY_STRONG, font_size=13.5, active=False, **kwargs):
        if IS_DARK and tuple(fill) == tuple(RED) and tuple(color) == tuple(INK):
            color = BG_APP
        kwargs.setdefault('halign', 'center')
        kwargs.setdefault('valign', 'middle')
        kwargs.setdefault('font_name', font)
        kwargs.setdefault('font_size', fs(font_size))
        super().__init__(text=text, color=color, **kwargs)
        self.fill_color = list(fill)
        self.line_color = list(line)
        self.text_color = list(color)
        self.active = active
        self._hover_bound = False
        with self.canvas.before:
            self._fill_color = Color(*self.fill_color)
            self._fill = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(8)])
            self._line_color = Color(*self.line_color)
            self._line = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, dp(8)),
                              width=1)
        with self.canvas.after:
            self._active_color = Color(*(self.active_color if self.active
                                         else TRANSPARENT))
            self._active_line = Rectangle(pos=(self.x, self.y),
                                          size=(self.width, dp(2)))
        self.bind(pos=self._sync, size=self._sync, state=self._on_state,
                  disabled=self._sync, active=self._sync, hovered=self._sync)
        self.bind(fill_color=self._sync, line_color=self._sync,
                  text_color=self._sync, active_color=self._sync)
        self._sync()

    def on_parent(self, _instance, parent):
        if parent is None:
            if self._hover_bound:
                Window.unbind(mouse_pos=self._on_mouse_pos)
                self._hover_bound = False
            self.hovered = False
        elif not self._hover_bound:
            Window.bind(mouse_pos=self._on_mouse_pos)
            self._hover_bound = True

    def _on_mouse_pos(self, _window, pos):
        if self.disabled or self.opacity <= 0 or not self.get_root_window():
            if self.hovered:
                self.hovered = False
            return
        inside = self.collide_point(*self.to_widget(*pos))
        if inside != self.hovered:
            self.hovered = inside

    def _sync(self, *args):
        self._fill.pos = self.pos
        self._fill.size = self.size
        base_fill = (PAPER_3 if self.active and self.fill_color[3] == 0
                     else self.fill_color)
        if self.hovered and not self.disabled:
            if base_fill[3] == 0:
                fill = (*PAPER_3[:3], 0.65)
            elif tuple(base_fill) == tuple(RED):
                fill = ACCENT_HOVER
            else:
                fill = (min(1.0, base_fill[0] + 0.05),
                        min(1.0, base_fill[1] + 0.05),
                        min(1.0, base_fill[2] + 0.05), base_fill[3])
        else:
            fill = base_fill
        self._fill_color.rgba = fill if not self.disabled else (
            *base_fill[:3], base_fill[3] * 0.6)
        self._line.rounded_rectangle = (self.x, self.y, self.width, self.height, dp(8))
        line = BORDER_STRONG if (self.hovered and not self.disabled and self.line_color[3] > 0) else self.line_color
        self._line_color.rgba = line if not self.disabled else (
            *self.line_color[:3], self.line_color[3] * 0.6)
        self.color = self.text_color if not self.disabled else (
            *self.text_color[:3], self.text_color[3] * 0.6)
        self._active_color.rgba = (self.active_color if self.active
                                   else TRANSPARENT)
        self._active_line.pos = (self.x + dp(8), self.y)
        self._active_line.size = (max(1, self.width - dp(16)), dp(2))
        self.shorten = True
        self.shorten_from = 'right'
        self.max_lines = 1
        self.text_size = (max(1, self.width - dp(10)), max(1, self.height))

    def _on_state(self, *args):
        self.opacity = 0.78 if self.state == 'down' else 1.0


class TabButton(PaperButton):
    """Top workbench navigation tab with a chinagraph active underline."""

    def __init__(self, text='', **kwargs):
        kwargs.setdefault('fill', TRANSPARENT)
        kwargs.setdefault('line', TRANSPARENT)
        kwargs.setdefault('font', FONT_DISPLAY_MEDIUM)
        kwargs.setdefault('font_size', 13.5)
        super().__init__(text, **kwargs)
        self.height = dp(32)


class Panel(Widget):
    """A flat paper panel with an optional hairline border."""

    def __init__(self, fill=PAPER_2, line=RULE, **kwargs):
        super().__init__(**kwargs)
        with self.canvas.before:
            self._fill_color = Color(*fill)
            self._fill = Rectangle(pos=self.pos, size=self.size)
            self._line_color = Color(*line)
            self._line = Line(rectangle=(self.x, self.y, self.width, self.height),
                              width=1)
        self.bind(pos=self._sync, size=self._sync)

    def _sync(self, *args):
        self._fill.pos = self.pos
        self._fill.size = self.size
        self._line.rectangle = (self.x, self.y, self.width, self.height)


def style_spinner(spinner, *, height=30, font_size=13):
    """Turn a native Spinner into a flat printed field.

    Kivy's Button background is an atlas image; merely tinting it leaves a white
    iOS-style capsule.  Clear that canvas and draw the paper field ourselves.
    """
    spinner.background_normal = ''
    spinner.background_down = ''
    spinner.background_color = TRANSPARENT
    spinner.background_disabled_normal = ''
    spinner.background_disabled_down = ''
    spinner.color = INK
    spinner.disabled_color = INK_2
    spinner.font_name = FONT_BODY
    spinner.font_size = fs(font_size)
    spinner.height = dp(height)
    spinner.size_hint_y = None
    spinner.halign = 'left'
    spinner.valign = 'middle'
    spinner.padding = (dp(10), 0)
    spinner.shorten = True
    spinner.shorten_from = 'right'
    spinner.max_lines = 1
    spinner.text_size = spinner.size

    if not getattr(spinner, '_v2_spinner_bg', None):
        spinner.bind(size=spinner.setter('text_size'))
        spinner.canvas.before.clear()
        with spinner.canvas.before:
            fill_color = Color(*(PAPER_3 if not spinner.disabled else PAPER_4))
            rect = RoundedRectangle(pos=spinner.pos, size=spinner.size, radius=[dp(5)])
            edge_color = Color(*RULE)
            edge = Line(rounded_rectangle=(spinner.x, spinner.y, spinner.width, spinner.height, dp(5)),
                        width=1)
        spinner._v2_spinner_bg = (fill_color, rect, edge_color, edge)

        def sync(*_args):
            rect.pos = spinner.pos
            rect.size = spinner.size
            edge.rounded_rectangle = (spinner.x, spinner.y, spinner.width, spinner.height, dp(5))
            fill_color.rgba = PAPER_4 if spinner.disabled else PAPER_3
            edge_color.rgba = RULE
        spinner.bind(pos=sync, size=sync, disabled=sync)
        sync()
    return spinner


def style_input(field, *, height=34, font_size=12.5):
    field.background_normal = ''
    field.background_active = ''
    field.background_color = TRANSPARENT
    field.foreground_color = INK
    field.cursor_color = RED
    field.font_name = FONT_MONO
    field.font_size = fs(font_size)
    field.padding = (dp(10), dp(8))
    field.height = dp(height)
    field.size_hint_y = None
    if not getattr(field, '_v2_input_bg', None):
        with field.canvas.before:
            fill_color = Color(*PAPER_3)
            rect = RoundedRectangle(pos=field.pos, size=field.size, radius=[dp(8)])
            edge_color = Color(*RULE)
            edge = Line(rounded_rectangle=(field.x, field.y, field.width, field.height, dp(8)),
                        width=1)
        field._v2_input_bg = (fill_color, rect, edge_color, edge)

        def sync(*_args):
            rect.pos = field.pos
            rect.size = field.size
            edge.rounded_rectangle = (field.x, field.y, field.width, field.height, dp(8))
            fill_color.rgba = PAPER_4 if field.disabled else PAPER_3
            edge_color.rgba = FOCUS if field.focus else RULE
        field.bind(pos=sync, size=sync, focus=sync, disabled=sync)
        sync()
    return field
