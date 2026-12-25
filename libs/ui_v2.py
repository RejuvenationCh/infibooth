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


# Paper / ink palette (approved v2 mockup) plus a high-contrast night preset.
THEME = display_settings.theme()
IS_DARK = THEME == 'dark'

if IS_DARK:
    # InfiBooth 2.0 required dark baseline (design.md section 3.2).
    BG_APP = hex_rgba('#242529')
    BG_CHROME = hex_rgba('#1d1e20')
    BG_PANEL = hex_rgba('#2a2b30')
    BG_RAISED = hex_rgba('#32343a')
    BG_CANVAS = hex_rgba('#191a1d')
    BORDER = hex_rgba('#3b3d43')
    BORDER_STRONG = hex_rgba('#6e737e')
    TEXT = hex_rgba('#f3f4f6')
    TEXT_2 = hex_rgba('#aeb2bc')
    TEXT_3 = hex_rgba('#a0a5b0')
    ACCENT = hex_rgba('#92a4ff')
    ACCENT_HOVER = hex_rgba('#b0bdff')
    SELECTED = hex_rgba('#3e4667')
    SUCCESS = hex_rgba('#7dc49c')
    WARNING = hex_rgba('#e7b35f')
    ERROR = hex_rgba('#f28b86')
    FOCUS = hex_rgba('#91b7ff')
    PAPER, PAPER_2, PAPER_3, PAPER_4 = BG_APP, BG_PANEL, BG_RAISED, BG_CHROME
    INK, INK_2, INK_3 = TEXT, TEXT_2, TEXT_3
    RULE, RULE_STRONG = BORDER, BORDER_STRONG
    RED, RED_DEEP, GREEN, AMBER = ACCENT, ACCENT_HOVER, SUCCESS, WARNING
    MONITOR = BG_CANVAS
    MONITOR_INK, MONITOR_MUTED = TEXT, TEXT_3
else:
    PAPER = hex_rgba('#eae4d7')
    PAPER_2 = hex_rgba('#f4efe3')
    PAPER_3 = hex_rgba('#ded5c3')
    PAPER_4 = hex_rgba('#d1c7b3')
    INK = hex_rgba('#1a1814')
    INK_2 = hex_rgba('#5c5548')
    INK_3 = hex_rgba('#8e8574')
    RULE = hex_rgba('#c6bcaa')
    RULE_STRONG = hex_rgba('#a99d88')
    RED = hex_rgba('#a8321b')
    RED_DEEP = hex_rgba('#8e2a17')
    GREEN = hex_rgba('#2e6a4b')
    AMBER = hex_rgba('#a86a1e')
    MONITOR = hex_rgba('#0b0c0b')
    MONITOR_INK = hex_rgba('#ece5d6')
    MONITOR_MUTED = hex_rgba('#9b9487')
    BG_APP, BG_CHROME, BG_PANEL, BG_RAISED, BG_CANVAS = PAPER, PAPER_4, PAPER_2, PAPER_3, MONITOR
    BORDER, BORDER_STRONG = RULE, RULE_STRONG
    TEXT, TEXT_2, TEXT_3 = INK, INK_2, INK_3
    ACCENT, ACCENT_HOVER = RED, RED_DEEP
    SELECTED = hex_rgba('#e0e3f0')
    SUCCESS, WARNING, ERROR, FOCUS = GREEN, AMBER, RED_DEEP, RED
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
    """Compact studio control with a quiet outline and visible selection."""

    fill_color = ListProperty(list(TRANSPARENT))
    line_color = ListProperty(list(RULE))
    text_color = ListProperty(list(INK))
    active = BooleanProperty(False)
    active_color = ListProperty(list(RED))

    def __init__(self, text='', *, fill=TRANSPARENT, line=TRANSPARENT, color=INK,
                 font=FONT_DISPLAY_STRONG, font_size=13.5, active=False, **kwargs):
        if IS_DARK and tuple(fill) == tuple(RED) and tuple(color) == tuple(INK):
            color = MONITOR
        kwargs.setdefault('halign', 'center')
        kwargs.setdefault('valign', 'middle')
        kwargs.setdefault('font_name', font)
        kwargs.setdefault('font_size', fs(font_size))
        super().__init__(text=text, color=color, **kwargs)
        self.fill_color = list(fill)
        self.line_color = list(line)
        self.text_color = list(color)
        self.active = active
        with self.canvas.before:
            self._fill_color = Color(*self.fill_color)
            self._fill = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(6)])
            self._line_color = Color(*self.line_color)
            self._line = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, dp(6)),
                              width=1)
        with self.canvas.after:
            self._active_color = Color(*(self.active_color if self.active
                                         else TRANSPARENT))
            self._active_line = Rectangle(pos=(self.x, self.y),
                                          size=(self.width, dp(2)))
        self.bind(pos=self._sync, size=self._sync, state=self._on_state,
                  disabled=self._sync, active=self._sync)
        self.bind(fill_color=self._sync, line_color=self._sync,
                  text_color=self._sync, active_color=self._sync)
        self._sync()

    def _sync(self, *args):
        self._fill.pos = self.pos
        self._fill.size = self.size
        fill = (PAPER_3 if self.active and self.fill_color[3] == 0
                else self.fill_color)
        self._fill_color.rgba = fill if not self.disabled else (
            *self.fill_color[:3], self.fill_color[3] * 0.75)
        self._line.rounded_rectangle = (self.x, self.y, self.width, self.height, dp(6))
        self._line_color.rgba = self.line_color if not self.disabled else (
            *self.line_color[:3], self.line_color[3] * 0.75)
        self.color = self.text_color if not self.disabled else (
            *self.text_color[:3], self.text_color[3] * 0.75)
        self._active_color.rgba = (self.active_color if self.active
                                   else TRANSPARENT)
        self._active_line.pos = (self.x, self.y)
        self._active_line.size = (self.width, dp(2))
        self.shorten = True
        self.shorten_from = 'right'
        self.max_lines = 1
        self.text_size = (max(1, self.width - dp(10)), max(1, self.height))

    def _on_state(self, *args):
        self.opacity = 0.72 if self.state == 'down' else 1.0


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


def style_input(field, *, height=30, font_size=12):
    field.background_normal = ''
    field.background_active = ''
    field.background_color = PAPER_2
    field.foreground_color = INK
    field.cursor_color = RED
    field.font_name = FONT_MONO
    field.font_size = fs(font_size)
    field.padding = (dp(7), dp(7))
    field.height = dp(height)
    field.size_hint_y = None
    return field
