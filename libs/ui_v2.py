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
from kivy.graphics import Color, Line, Rectangle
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
    BG_APP = hex_rgba('#17191c')
    BG_CHROME = hex_rgba('#202226')
    BG_PANEL = hex_rgba('#25282d')
    BG_RAISED = hex_rgba('#2f3339')
    BG_CANVAS = hex_rgba('#111316')
    BORDER = hex_rgba('#3c4148')
    BORDER_STRONG = hex_rgba('#585f69')
    TEXT = hex_rgba('#f2f3f5')
    TEXT_2 = hex_rgba('#bec3cb')
    TEXT_3 = hex_rgba('#939ba6')
    ACCENT = hex_rgba('#ef6448')
    ACCENT_HOVER = hex_rgba('#f47a61')
    SELECTED = hex_rgba('#39333a')
    SUCCESS = hex_rgba('#51ad83')
    WARNING = hex_rgba('#e7b35f')
    ERROR = hex_rgba('#e36b65')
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
    RED = hex_rgba('#c23c22')
    RED_DEEP = hex_rgba('#8e2a17')
    GREEN = hex_rgba('#2e6a4b')
    AMBER = hex_rgba('#a86a1e')
    MONITOR = hex_rgba('#0b0c0b')
    MONITOR_INK = hex_rgba('#ece5d6')
    MONITOR_MUTED = hex_rgba('#9b9487')
WHITE = (1, 1, 1, 1)
TRANSPARENT = (0, 0, 0, 0)


def _display_font_scale():
    """Type grows with the physical display, not with window chrome.

    The approved mockup was drawn for 1280x800.  A 1512x982 MacBook panel or a
    1920x1080 booth screen needs noticeably larger type; 1024x700 keeps 1.0.
    """
    override = os.environ.get('INFIBOOTH_FONT_SCALE', '').strip()
    if override:
        try:
            return max(1.0, min(2.0, float(override)))
        except ValueError:
            pass
    try:
        _w, h = Window.system_size
    except Exception:
        h = 0
    if not h:
        try:
            h = Window.height
        except Exception:
            h = 700
    return max(1.25, min(1.6, float(h) / 700.0))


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
        'V2UI': 'Montserrat-Regular.ttf',
        'V2UISemiBold': 'Montserrat-SemiBold.ttf',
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
    """Flat printed button: solid fill or hairline outline, no rounded corners."""

    fill_color = ListProperty(list(TRANSPARENT))
    line_color = ListProperty(list(RULE))
    text_color = ListProperty(list(INK))
    active = BooleanProperty(False)
    active_color = ListProperty(list(RED))

    def __init__(self, text='', *, fill=TRANSPARENT, line=TRANSPARENT, color=INK,
                 font=FONT_DISPLAY_STRONG, font_size=13.5, active=False, **kwargs):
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
            *self.fill_color[:3], self.fill_color[3] * 0.75)
        self._line.rectangle = (self.x, self.y, self.width, self.height)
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
    spinner.font_name = FONT_STRONG
    spinner.font_size = fs(font_size)
    spinner.height = dp(height)
    spinner.size_hint_y = None

    if not getattr(spinner, '_v2_spinner_bg', None):
        spinner.canvas.before.clear()
        with spinner.canvas.before:
            fill_color = Color(*(PAPER_3 if not spinner.disabled else PAPER_4))
            rect = Rectangle(pos=spinner.pos, size=spinner.size)
            edge_color = Color(*RULE)
            edge = Line(rectangle=(spinner.x, spinner.y, spinner.width, spinner.height),
                        width=1)
        spinner._v2_spinner_bg = (fill_color, rect, edge_color, edge)

        def sync(*_args):
            rect.pos = spinner.pos
            rect.size = spinner.size
            edge.rectangle = (spinner.x, spinner.y, spinner.width, spinner.height)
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
