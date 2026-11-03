"""InfiBooth v2 operator design system: paper, ink, chinagraph red.

This module is deliberately presentation-only.  It registers the bundled OFL
fonts, exposes the palette, and provides a handful of native Kivy primitives
used by the operator workspace, the frame editor and the event editor.
"""
from __future__ import annotations

from pathlib import Path

from kivy.core.text import LabelBase
from kivy.graphics import Color, Line, Rectangle
from kivy.metrics import dp, sp
from kivy.properties import BooleanProperty, ListProperty, NumericProperty
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.label import Label
from kivy.uix.widget import Widget


def hex_rgba(value, alpha=1.0):
    value = str(value).lstrip('#')
    return (int(value[0:2], 16) / 255.0, int(value[2:4], 16) / 255.0,
            int(value[4:6], 16) / 255.0, alpha)


# Paper / ink palette (approved v2 mockup).
PAPER = hex_rgba('#eae4d7')
PAPER_2 = hex_rgba('#f4efe3')
PAPER_3 = hex_rgba('#ded5c3')
PAPER_4 = hex_rgba('#d1c7b3')
INK = hex_rgba('#1a1814')
INK_2 = hex_rgba('#5c5548')
INK_3 = hex_rgba('#8e8574')
RULE = hex_rgba('#c6bcaa')
RULE_STRONG = hex_rgba('#a99d88')
RED = hex_rgba('#c23c22')
RED_DEEP = hex_rgba('#8e2a17')
GREEN = hex_rgba('#2e6a4b')
AMBER = hex_rgba('#a86a1e')
MONITOR = hex_rgba('#0b0c0b')
MONITOR_INK = hex_rgba('#ece5d6')
MONITOR_MUTED = hex_rgba('#9b9487')
WHITE = (1, 1, 1, 1)
TRANSPARENT = (0, 0, 0, 0)

try:
    from libs.app_paths import assets_dir as _assets_dir
    FONT_DIR = _assets_dir() / 'fonts'
except Exception:  # bundled/partial environments fall back to package-relative data
    FONT_DIR = Path(__file__).resolve().parent.parent / 'assets' / 'fonts'

FONT_BODY = 'V2Barlow'
FONT_MEDIUM = 'V2BarlowMedium'
FONT_STRONG = 'V2BarlowSemiBold'
FONT_DISPLAY = 'V2BarlowCondensed'
FONT_DISPLAY_MEDIUM = 'V2BarlowCondensedMedium'
FONT_DISPLAY_STRONG = 'V2BarlowCondensedSemiBold'
FONT_DISPLAY_BOLD = 'V2BarlowCondensedBold'
FONT_MONO = 'V2PlexMono'
FONT_MONO_MEDIUM = 'V2PlexMonoMedium'
FONT_MONO_STRONG = 'V2PlexMonoSemiBold'


def _register():
    fonts = {
        FONT_BODY: 'Barlow-Regular.ttf',
        FONT_MEDIUM: 'Barlow-Medium.ttf',
        FONT_STRONG: 'Barlow-SemiBold.ttf',
        FONT_DISPLAY: 'BarlowCondensed-Regular.ttf',
        FONT_DISPLAY_MEDIUM: 'BarlowCondensed-Medium.ttf',
        FONT_DISPLAY_STRONG: 'BarlowCondensed-SemiBold.ttf',
        FONT_DISPLAY_BOLD: 'BarlowCondensed-Bold.ttf',
        FONT_MONO: 'IBMPlexMono-Regular.ttf',
        FONT_MONO_MEDIUM: 'IBMPlexMono-Medium.ttf',
        FONT_MONO_STRONG: 'IBMPlexMono-SemiBold.ttf',
    }
    for name, filename in fonts.items():
        path = FONT_DIR / filename
        if path.is_file():
            LabelBase.register(name=name, fn_regular=str(path))


_register()


def label(text='', *, font=FONT_BODY, size=12, color=INK, halign='left',
          valign='middle', bold=False, markup=False, height=None, **kwargs):
    """A compact label with the v2 font stack and sane wrapping defaults."""
    widget = Label(text=text, font_name=font, font_size=sp(size), color=color,
                   halign=halign, valign=valign, bold=bold, markup=markup,
                   **kwargs)
    if height is not None:
        widget.size_hint_y = None
        widget.height = dp(height)
    widget.bind(size=lambda w, s: setattr(w, 'text_size', (max(1, s[0]), max(1, s[1]))))
    return widget


def display(text='', *, size=20, color=INK, halign='left', **kwargs):
    return label(text, font=FONT_DISPLAY_STRONG, size=size, color=color,
                 halign=halign, **kwargs)


def mono(text='', *, size=8.5, color=INK_2, halign='left', **kwargs):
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
    """Flat printed button: solid fill or hairline outline, no rounded corners."""

    fill_color = ListProperty(list(TRANSPARENT))
    line_color = ListProperty(list(RULE))
    text_color = ListProperty(list(INK))
    active = BooleanProperty(False)
    active_color = ListProperty(list(RED))

    def __init__(self, text='', *, fill=TRANSPARENT, line=TRANSPARENT, color=INK,
                 font=FONT_DISPLAY_STRONG, font_size=13, active=False, **kwargs):
        kwargs.setdefault('halign', 'center')
        kwargs.setdefault('valign', 'middle')
        kwargs.setdefault('font_name', font)
        kwargs.setdefault('font_size', sp(font_size))
        super().__init__(text=text, color=color, **kwargs)
        self.fill_color = list(fill)
        self.line_color = list(line)
        self.text_color = list(color)
        self.active = active
        with self.canvas.before:
            self._fill_color = Color(*self.fill_color)
            self._fill = Rectangle(pos=self.pos, size=self.size)
            self._line_color = Color(*self.line_color)
            self._line = Line(rectangle=(self.x, self.y, self.width, self.height),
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
        self._fill_color.rgba = self.fill_color if not self.disabled else (
            *self.fill_color[:3], self.fill_color[3] * 0.45)
        self._line.rectangle = (self.x, self.y, self.width, self.height)
        self._line_color.rgba = self.line_color if not self.disabled else (
            *self.line_color[:3], self.line_color[3] * 0.45)
        self.color = self.text_color if not self.disabled else (
            *self.text_color[:3], self.text_color[3] * 0.45)
        self._active_color.rgba = (self.active_color if self.active
                                   else TRANSPARENT)
        self._active_line.pos = (self.x, self.y)
        self._active_line.size = (self.width, dp(2))
        self.text_size = (max(1, self.width), max(1, self.height))

    def _on_state(self, *args):
        self.opacity = 0.72 if self.state == 'down' else 1.0


class TabButton(PaperButton):
    """Top workbench navigation tab with a chinagraph active underline."""

    def __init__(self, text='', **kwargs):
        kwargs.setdefault('fill', TRANSPARENT)
        kwargs.setdefault('line', TRANSPARENT)
        kwargs.setdefault('font', FONT_DISPLAY_MEDIUM)
        kwargs.setdefault('font_size', 15)
        super().__init__(text, **kwargs)
        self.height = dp(30)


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
    spinner.background_normal = ''
    spinner.background_down = ''
    spinner.background_color = PAPER_2
    spinner.color = INK
    spinner.disabled_color = INK_2
    spinner.background_disabled_normal = ''
    spinner.background_disabled_down = ''
    spinner.font_name = FONT_STRONG
    spinner.font_size = sp(font_size)
    spinner.height = dp(height)
    spinner.size_hint_y = None
    return spinner


def style_input(field, *, height=30, font_size=12):
    field.background_normal = ''
    field.background_active = ''
    field.background_color = PAPER_2
    field.foreground_color = INK
    field.cursor_color = RED
    field.font_name = FONT_MONO
    field.font_size = sp(font_size)
    field.padding = (dp(7), dp(7))
    field.height = dp(height)
    field.size_hint_y = None
    return field
