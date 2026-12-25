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
import io
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from kivy.clock import Clock
from kivy.core.image import Image as CoreImage
from kivy.core.window import Window
from kivy.graphics import Color, Ellipse, Line, Rectangle
from kivy.graphics.texture import Texture
from kivy.metrics import dp, sp
from kivy.properties import (AliasProperty, BooleanProperty, ListProperty,
                             NumericProperty)
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.image import Image as ImageWidget
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner, SpinnerOption
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

import libs.screens as screens
from libs import ui_v2
from libs.ui_layout import field_row, page_bar
from libs.operator_sharing import selected_session_share_status

# InfiBooth 2.0 dark shell aliases. The workspace paints the dark app canvas;
# these names stay so the rest of the module keeps one palette vocabulary.
TEXT_COLOR = ui_v2.INK
MUTED_COLOR = ui_v2.INK_2
ACCENT_COLOR = ui_v2.RED
PANEL_COLOR = ui_v2.PAPER_2
ERROR_COLOR = getattr(ui_v2, 'ERROR', ui_v2.RED)

# The camera stage is the app canvas, not a second colour system.
MONITOR_STAGE = ui_v2.BG_CANVAS
MONITOR_STAGE_DEEP = ui_v2.BG_APP
MONITOR_BODY = ui_v2.BG_PANEL
MONITOR_RULE = ui_v2.BORDER
MONITOR_OUTLINE = ui_v2.BORDER_STRONG
MONITOR_RING = ui_v2.TEXT_3
MONITOR_LENS = ui_v2.BG_APP
MONITOR_GRIP = ui_v2.BG_CHROME
MONITOR_LABEL = ui_v2.TEXT_3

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
CAMERA_BACKEND_HELP = {
    'gphoto2': (
        'gPhoto2 (USB tethering for DSLR & mirrorless): connects directly to Sony, '
        'Canon, Nikon, or Fujifilm bodies over USB. Best photo quality: captures '
        'full-resolution stills from the camera sensor with real flash and lens depth '
        'of field. Never switches to a webcam if unplugged.'
    ),
    'auto': (
        'Auto (recommended): automatically connects to any plugged-in DSLR or '
        'mirrorless camera over USB (gPhoto2). Never switches to the built-in webcam; '
        'pick OpenCV explicitly if you want a webcam or capture card.'
    ),
    'opencv': (
        'OpenCV (webcam & HDMI capture card): uses the built-in Mac camera, a USB '
        'webcam, or a capture card. Easy plug-and-play, but captures lower-resolution '
        'video frames instead of full-resolution DSLR stills.'
    ),
    'picamera2': (
        'Picamera2 (Raspberry Pi camera module): only for Raspberry Pi hardware; '
        'use gPhoto2, Auto, or OpenCV on macOS.'
    ),
}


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


def _readable_image(path):
    """True only when Kivy can safely open this file as a preview.

    The archive must never claim a preview for a missing, truncated or
    non-image output; validating here also keeps Kivy from logging texture
    errors for incomplete records.
    """
    try:
        candidate = Path(path)
        if not candidate.is_file() or candidate.stat().st_size <= 0:
            return False
        from PIL import Image as _PILImage
        with _PILImage.open(str(candidate)) as image:
            image.verify()
        return True
    except Exception:
        return False


def _fmt_when(value):
    """Compact proof-table date (never invent a time that was not recorded)."""
    if not value:
        return '—'
    text = str(value)
    try:
        moment = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return text[:19]
    try:
        moment = moment.astimezone()
    except (TypeError, ValueError, OSError):
        pass
    return moment.strftime('%d %b · %H:%M').upper()


def _short_code(value):
    text = Path(str(value or '').strip()).name
    return text[:8].upper() if text else '—'


def _tint(color, alpha):
    return (color[0], color[1], color[2], alpha)


def _stamp_for(row):
    if row.get('legacy'):
        return 'LEGACY', ui_v2.INK_3
    status = str(row.get('status') or '').strip().lower()
    if status == 'completed':
        return 'COMPLETED', ui_v2.GREEN
    if status == 'abandoned':
        return 'ABANDONED', ui_v2.RED
    if status == 'active':
        return 'ACTIVE', ui_v2.INK_2
    return str(row.get('status_label') or 'Unknown').upper(), ui_v2.INK_3


def _font_for(font, bold=False):
    if not bold:
        return font
    return {
        ui_v2.FONT_MONO: ui_v2.FONT_MONO_STRONG,
        ui_v2.FONT_BODY: ui_v2.FONT_STRONG,
        ui_v2.FONT_DISPLAY: ui_v2.FONT_DISPLAY_STRONG,
    }.get(font, font)


def _line(text='', *, size=12.5, color=ui_v2.INK, font=ui_v2.FONT_BODY,
          bold=False, halign='left', width=None, height=20, shorten=False):
    """One fixed-height line that never wraps (toolbars, tags, rows)."""
    widget = Label(
        text=str(text),
        font_name=_font_for(font, bold),
        font_size=ui_v2.fs_panel(size),
        color=color,
        halign=halign,
        valign='middle',
        shorten=shorten,
        shorten_from='right',
        size_hint=(None if width is not None else 1, None),
        width=dp(width) if width is not None else 0,
        height=dp(height),
    )
    widget.bind(size=lambda inst, size: setattr(
        inst, 'text_size', (max(1, size[0]), max(1, size[1]))))
    return widget


def _flow(text='', *, size=12.5, color=ui_v2.INK, font=ui_v2.FONT_BODY,
          bold=False, halign='left', width=None, markup=False):
    """Wrapping copy: height follows the texture, width follows the parent."""
    widget = Label(
        text=str(text),
        font_name=_font_for(font, bold),
        font_size=ui_v2.fs_panel(size),
        color=color,
        halign=halign,
        valign='top',
        markup=markup,
        size_hint=(1, None),
        height=dp(20),
    )
    if width is not None:
        widget.size_hint_x = None
        widget.width = dp(width)
        # Wrap immediately: without an initial text_size the first texture is
        # measured on one line and the copy overflows its column.
        widget.text_size = (dp(width), None)
    else:
        widget.text_size = (max(1, widget.width), None)
    widget.bind(width=lambda inst, width: setattr(
        inst, 'text_size', (max(1, width), None)))
    widget.bind(texture_size=lambda inst, size: setattr(
        inst, 'height', size[1] + dp(3)))
    return widget


def _make_button(text, on_release=None, *, fill=None,
                 line=None, color=None, width=140,
                 height=36, font_size=12.5, halign='center',
                 font=ui_v2.FONT_DISPLAY_STRONG):
    button = ui_v2.PaperButton(
        str(text),
        fill=ui_v2.BG_RAISED if fill is None else fill,
        line=ui_v2.TRANSPARENT if line is None else line,
        color=ui_v2.INK if color is None else color,
        font=font,
        font_size=font_size, size_hint=(None, None),
        size=(dp(width), dp(height)), halign=halign)
    if on_release is not None:
        button.bind(on_release=on_release)
    return button


def _input(text='', *, height=36, font_size=13):
    field = TextInput(
        text=str(text or ''),
        multiline=False,
        size_hint=(1, None),
        height=dp(height),
        font_size=ui_v2.fs_panel(font_size),
        padding=(dp(8), dp(8)),
    )
    ui_v2.style_input(field, height=height, font_size=font_size)
    return field


def _framed(control, *, width=None, height=34):
    frame = BoxLayout(orientation='horizontal',
                      size_hint=(None if width is not None else 1, None),
                      width=dp(width) if width is not None else 0,
                      height=dp(height), padding=(dp(2), dp(1)))
    with frame.canvas.before:
        Color(*ui_v2.PAPER_4)
        frame_bg = Rectangle(pos=frame.pos, size=frame.size)
        Color(*ui_v2.RULE_STRONG)
        frame_line = Line(rectangle=(frame.x, frame.y, frame.width, frame.height),
                          width=1)

    def _sync_frame(instance, *_args):
        frame_bg.pos = instance.pos
        frame_bg.size = instance.size
        frame_line.rectangle = (instance.x, instance.y,
                                instance.width, instance.height)

    frame.bind(pos=_sync_frame, size=_sync_frame)
    if hasattr(control, 'background_color'):
        try:
            control.background_color = ui_v2.PAPER_4
        except Exception:
            pass
    control.size_hint_x = 1
    control.size_hint_y = 1
    frame.add_widget(control)
    return frame


def _field_block(label, control):
    wrap = BoxLayout(orientation='vertical', size_hint=(1, None), spacing=dp(6))
    wrap.add_widget(_line(label, size=12, color=ui_v2.INK_3, height=18,
                          bold=True))
    frame = BoxLayout(orientation='horizontal', size_hint=(1, None),
                      height=dp(38), padding=(dp(2), dp(1)))
    with frame.canvas.before:
        Color(*ui_v2.PAPER_4)
        frame_bg = Rectangle(pos=frame.pos, size=frame.size)
        Color(*ui_v2.RULE_STRONG)
        frame_line = Line(rectangle=(frame.x, frame.y, frame.width, frame.height),
                          width=1)

    def _sync_frame(instance, *_args):
        frame_bg.pos = instance.pos
        frame_bg.size = instance.size
        frame_line.rectangle = (instance.x, instance.y,
                                instance.width, instance.height)

    frame.bind(pos=_sync_frame, size=_sync_frame)
    if hasattr(control, 'background_color'):
        try:
            control.background_color = ui_v2.PAPER_4
        except Exception:
            pass
    control.size_hint_x = 1
    control.size_hint_y = None
    control.height = dp(36)
    frame.add_widget(control)
    wrap.add_widget(frame)
    wrap.bind(minimum_height=wrap.setter('height'))
    return wrap


def _diag_row(label, width=110, stack=False):
    if stack:
        row = BoxLayout(orientation='vertical', size_hint=(1, None),
                        spacing=dp(2))
        row.add_widget(_line(label, size=11, color=ui_v2.INK_3, height=16,
                             bold=True))
        value = _flow('', size=12, color=ui_v2.INK_2)
        row.add_widget(value)
        row.bind(minimum_height=row.setter('height'))
        return row, value
    row = BoxLayout(orientation='horizontal', size_hint=(1, None),
                    height=dp(24), spacing=dp(8))
    row.add_widget(_line(label, size=12, color=ui_v2.INK_3, width=width,
                         height=24))
    value = _line('', size=12, color=ui_v2.INK_2, height=24,
                  halign='right', shorten=True)
    row.add_widget(value)
    return row, value


class _EventFilterOption(SpinnerOption):
    def __init__(self, **kwargs):
        super().__init__(
            background_normal='', background_down='',
            background_color=ui_v2.PAPER_2, color=ui_v2.INK,
            font_name=ui_v2.FONT_MONO, font_size=ui_v2.fs_panel(12.5),
            height=dp(34), shorten=True, shorten_from='right', **kwargs)
        self.bind(size=self.setter('text_size'))
        self.text_size = self.size


class _Tag(Label):
    """Flat printed status tag: hairline outline, optional wash fill."""

    line_color = ListProperty(list(ui_v2.RULE_STRONG))
    fill_color = ListProperty(list(ui_v2.TRANSPARENT))
    text_color = ListProperty(list(ui_v2.INK_3))

    def __init__(self, text='', *, line=ui_v2.RULE_STRONG,
                 fill=ui_v2.TRANSPARENT, color=ui_v2.INK_3,
                 width=dp(104), height=dp(22), size=12, **kwargs):
        kwargs.setdefault('font_name', ui_v2.FONT_MONO_STRONG)
        kwargs.setdefault('font_size', ui_v2.fs_panel(size))
        kwargs.setdefault('halign', 'center')
        kwargs.setdefault('valign', 'middle')
        super().__init__(text=str(text), color=color, size_hint=(None, None),
                         size=(width, height), **kwargs)
        self.line_color = list(line)
        self.fill_color = list(fill)
        self.text_color = list(color)
        with self.canvas.before:
            self._fill_color = Color(*self.fill_color)
            self._fill = Rectangle(pos=self.pos, size=self.size)
            self._line_color = Color(*self.line_color)
            self._line = Line(rectangle=(self.x, self.y, self.width, self.height),
                              width=1)
        self.bind(pos=self._sync, size=self._sync, line_color=self._sync,
                  fill_color=self._sync, text_color=self._sync)
        self._sync()

    def _sync(self, *args):
        self._fill.pos = self.pos
        self._fill.size = self.size
        self._fill_color.rgba = self.fill_color
        self._line.rectangle = (self.x, self.y, self.width, self.height)
        self._line_color.rgba = self.line_color
        self.color = self.text_color
        self.text_size = (max(1, self.width), max(1, self.height))

    def restyle(self, *, text=None, color=None, line=None, fill=None):
        if text is not None:
            self.text = str(text)
        if color is not None:
            self.text_color = list(color)
        if line is not None:
            self.line_color = list(line)
        if fill is not None:
            self.fill_color = list(fill)
        return self


class _ProofStrip(Widget):
    """Three proof slots: filled slots echo the real capture count."""

    filled = NumericProperty(0)
    vertical = BooleanProperty(False)

    def __init__(self, filled=0, vertical=False, **kwargs):
        super().__init__(**kwargs)
        self.filled = max(0, min(3, int(filled or 0)))
        self.vertical = bool(vertical)
        self.bind(pos=self._redraw, size=self._redraw, filled=self._redraw)
        self._redraw()

    def _redraw(self, *args):
        self.canvas.before.clear()
        if self.width <= 0 or self.height <= 0:
            return
        gap = dp(3)
        with self.canvas.before:
            for index in range(3):
                if self.vertical:
                    slot_w = self.width
                    slot_h = (self.height - gap * 2) / 3.0
                    x = self.x
                    y = self.y + self.height - (index + 1) * slot_h - index * gap
                else:
                    slot_w = (self.width - gap * 2) / 3.0
                    slot_h = self.height
                    x = self.x + index * (slot_w + gap)
                    y = self.y
                filled = index < int(self.filled)
                Color(*(ui_v2.BG_RAISED if filled else ui_v2.BG_CANVAS))
                Rectangle(pos=(x, y), size=(slot_w, slot_h))
                Color(*(ui_v2.BORDER_STRONG if filled else ui_v2.BORDER))
                Line(rectangle=(x, y, slot_w, slot_h), width=1)
                if filled:
                    Color(*ui_v2.RULE)
                    Line(points=[x + dp(2), y + slot_h * 0.34,
                                 x + slot_w - dp(2), y + slot_h * 0.34],
                         width=1)


class _SessionRow(ButtonBehavior, BoxLayout):
    """A real saved-output contact-sheet card; no synthetic photo slots."""

    font_size = AliasProperty(lambda self: self._primary.font_size, None)

    def __init__(self, **kwargs):
        super().__init__(orientation='vertical', size_hint=(1, None),
                         height=dp(260), padding=dp(8), spacing=dp(4), **kwargs)
        self._selected = False
        media = FloatLayout(size_hint=(1, 1))
        self.preview = ImageWidget(fit_mode='contain', mipmap=True,
                                   pos_hint={'x': 0, 'y': 0})
        media.add_widget(self.preview)
        self.placeholder = _line('No saved output', size=13, color=ui_v2.INK_3,
                                  height=34, halign='center')
        self.placeholder.size_hint = (1, 1)
        self.placeholder.pos_hint = {'x': 0, 'y': 0}
        media.add_widget(self.placeholder)
        self.add_widget(media)
        self._primary = _line('', size=13, bold=True, height=22, shorten=True)
        self._secondary = _line('', size=12, color=ui_v2.INK_2,
                                height=20, shorten=True)
        self.add_widget(self._primary)
        self.add_widget(self._secondary)
        with self.canvas.after:
            self._select_color = Color(*ui_v2.TRANSPARENT)
            self._select = Line(rounded_rectangle=(self.x, self.y, self.width,
                                                   self.height, dp(5)), width=1.2)
        self.bind(pos=self._sync, size=self._sync)

    def _sync(self, *_args):
        self._select.rounded_rectangle = (self.x + 1, self.y + 1,
                                          max(1, self.width - 2),
                                          max(1, self.height - 2), dp(5))
        self._select_color.rgba = ui_v2.RED if self._selected else ui_v2.TRANSPARENT

    def apply(self, index, row, selected, texture=None):
        self._primary.text = f"Session {_short_code(row.get('id'))}"
        self._secondary.text = f"{_fmt_when(row.get('created_at'))} · {row.get('status_label')}"
        self.set_thumbnail(texture, legacy=bool(row.get('legacy')))
        self.set_selected(selected)

    def set_thumbnail(self, texture, legacy=False):
        self.preview.texture = texture
        self.placeholder.opacity = 0 if texture is not None else 1
        if legacy and texture is None:
            self.placeholder.text = 'Legacy folder'

    def set_selected(self, selected):
        self._selected = bool(selected)
        self._sync()

class _Dot(Widget):
    """Small filled state dot for the camera stage."""

    def __init__(self, color=ui_v2.RED, size=dp(6), **kwargs):
        super().__init__(size_hint=(None, None), size=(size, size), **kwargs)
        self._dot_color = list(color)
        with self.canvas:
            self._color = Color(*self._dot_color)
            self._ellipse = Ellipse(pos=self.pos, size=self.size)
        self.bind(pos=self._sync, size=self._sync)
        self._sync()

    def _sync(self, *args):
        self._ellipse.pos = self.pos
        self._ellipse.size = self.size

    def set_color(self, color):
        self._dot_color = list(color)
        self._color.rgba = self._dot_color


class _CameraGlyph(Widget):
    """Line-drawn camera rig for the no-signal stage."""

    def __init__(self, **kwargs):
        super().__init__(size_hint=(None, None), **kwargs)
        self.bind(pos=self._redraw, size=self._redraw)
        self._redraw()

    def _redraw(self, *args):
        self.canvas.before.clear()
        width, height = self.width, self.height
        if width <= 0 or height <= 0:
            return
        x, y = self.x, self.y
        body = (x + width * 0.04, y + height * 0.08,
                width * 0.92, height * 0.76)
        hump = (x + width * 0.33, y + height * 0.82,
                width * 0.2, height * 0.12)
        grip = (x + width * 0.8, y + height * 0.2,
                width * 0.11, height * 0.5)
        center_x = x + width * 0.46
        center_y = y + height * 0.46
        radius = min(width, height) * 0.26
        with self.canvas.before:
            Color(*MONITOR_BODY)
            Rectangle(pos=body[:2], size=body[2:])
            Color(*MONITOR_OUTLINE)
            Line(rectangle=body, width=1)
            Color(*MONITOR_STAGE_DEEP)
            Rectangle(pos=hump[:2], size=hump[2:])
            Color(*MONITOR_OUTLINE)
            Line(rectangle=hump, width=1)
            Color(*MONITOR_GRIP)
            Rectangle(pos=grip[:2], size=grip[2:])
            Color(*MONITOR_OUTLINE)
            Line(rectangle=grip, width=1)
            Color(*MONITOR_RING)
            Line(circle=(center_x, center_y, radius + dp(9)), width=1)
            Color(*MONITOR_LENS)
            Ellipse(pos=(center_x - radius, center_y - radius),
                    size=(radius * 2, radius * 2))
            Color(*MONITOR_RING)
            Line(circle=(center_x, center_y, radius), width=1)
            Line(circle=(center_x, center_y, radius * 0.55), width=1)
            Color(*MONITOR_STAGE_DEEP)
            Ellipse(pos=(center_x - radius * 0.3, center_y - radius * 0.3),
                    size=(radius * 0.6, radius * 0.6))
            Color(*ui_v2.RED)
            Rectangle(pos=(x + width * 0.1, y + height * 0.6),
                      size=(dp(6), dp(6)))


class _Monitor(BoxLayout):
    """Dark camera stage: the app canvas, no decorative texture."""

    def __init__(self, **kwargs):
        kwargs.setdefault('orientation', 'vertical')
        kwargs.setdefault('padding', (dp(20), dp(16), dp(20), dp(14)))
        kwargs.setdefault('spacing', dp(10))
        super().__init__(**kwargs)
        self.bind(pos=self._redraw, size=self._redraw)
        self._redraw()

    def _redraw(self, *args):
        self.canvas.before.clear()
        with self.canvas.before:
            Color(*ui_v2.MONITOR)
            Rectangle(pos=self.pos, size=self.size)


class _StatusWash(BoxLayout):
    """Paper status block with a tinted wash and a 2 dp state bar."""

    def __init__(self, **kwargs):
        kwargs.setdefault('orientation', 'vertical')
        kwargs.setdefault('size_hint', (1, None))
        kwargs.setdefault('spacing', dp(6))
        kwargs.setdefault('padding', (dp(14), dp(12), dp(14), dp(12)))
        super().__init__(**kwargs)
        self._tone = list(ui_v2.RED)
        with self.canvas.before:
            self._wash_color = Color(*_tint(self._tone, 0.10))
            self._wash = Rectangle(pos=self.pos, size=self.size)
            self._bar_color = Color(*self._tone)
            self._bar = Rectangle(pos=self.pos, size=(dp(2), self.height))
        self.bind(pos=self._sync, size=self._sync)
        self.bind(minimum_height=self.setter('height'))
        self._sync()

    def set_tone(self, color):
        self._tone = list(color)
        self._sync()

    def _sync(self, *args):
        self._wash.pos = self.pos
        self._wash.size = self.size
        self._wash_color.rgba = ui_v2.BG_PANEL
        self._bar.pos = self.pos
        self._bar.size = (dp(3), self.height)
        self._bar_color.rgba = self._tone


class _PaperColumn(BoxLayout):
    """Flat paper column with a hairline left edge (inspector / form)."""

    def __init__(self, **kwargs):
        kwargs.setdefault('orientation', 'vertical')
        super().__init__(**kwargs)
        with self.canvas.before:
            self._bg_color = Color(*ui_v2.PAPER_2)
            self._bg = Rectangle(pos=self.pos, size=self.size)
            self._edge_color = Color(*ui_v2.RULE)
            self._edge = Rectangle(pos=self.pos, size=(1, self.height))
        self.bind(pos=self._sync, size=self._sync)
        self._sync()

    def _sync(self, *args):
        self._bg.pos = self.pos
        self._bg.size = self.size
        self._edge.pos = self.pos
        self._edge.size = (1, self.height)


class _PolicyBox(BoxLayout):
    """Raised policy note with a bold lead line."""

    def __init__(self, **kwargs):
        kwargs.setdefault('orientation', 'vertical')
        kwargs.setdefault('size_hint', (1, None))
        kwargs.setdefault('padding', (dp(12), dp(8)))
        kwargs.setdefault('spacing', dp(5))
        super().__init__(**kwargs)
        with self.canvas.before:
            self._bg_color = Color(*ui_v2.PAPER_3)
            self._bg = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._sync, size=self._sync)
        self.bind(minimum_height=self.setter('height'))
        self._sync()

    def _sync(self, *args):
        self._bg.pos = self.pos
        self._bg.size = self.size



class _PreviewStage(BoxLayout):
    """Large, real final-collage preview with an honest placeholder."""

    def __init__(self, **kwargs):
        kwargs.setdefault('orientation', 'vertical')
        kwargs.setdefault('size_hint', (1, 1))
        kwargs.setdefault('padding', (dp(16), dp(12), dp(16), dp(12)))
        kwargs.setdefault('spacing', dp(12))
        super().__init__(**kwargs)
        with self.canvas.before:
            self._bg_color = Color(*ui_v2.BG_CANVAS)
            self._bg = Rectangle(pos=self.pos, size=self.size)
            self._edge_color = Color(*ui_v2.BORDER)
            self._edge = Line(rectangle=(self.x, self.y,
                                         self.width, self.height), width=1)
        self.bind(pos=self._sync, size=self._sync)
        self._sync()

        head = BoxLayout(orientation='horizontal', size_hint=(1, None),
                         height=dp(34), spacing=dp(10))
        self.collage_header = _line('FINAL COLLAGE', size=12, color=ui_v2.INK_3,
                                    height=34, bold=True)
        head.add_widget(self.collage_header)
        self.caption = _line('', size=12, color=ui_v2.INK_3, height=34,
                             halign='right', shorten=True)
        head.add_widget(self.caption)
        self.header_row = head
        self.add_widget(head)

        self._content = BoxLayout(orientation='horizontal', size_hint=(1, 1))
        self.add_widget(self._content)
        self._placeholder = Label(
            text='', font_name=ui_v2.FONT_BODY,
            font_size=ui_v2.fs_panel(13), color=ui_v2.INK_3,
            halign='center', valign='middle', size_hint=(1, 1))
        self._placeholder.bind(size=lambda inst, size: setattr(
            inst, 'text_size', (max(1, size[0]), max(1, size[1]))))
        self._content.add_widget(self._placeholder)

    def _sync(self, *args):
        self._bg.pos = self.pos
        self._bg.size = self.size
        self._edge.rectangle = (self.x, self.y, self.width, self.height)

    def show(self, path, caption='', message='No final collage recorded yet.'):
        self.caption.text = str(caption or '')
        self._content.clear_widgets()
        if path is not None and _readable_image(path):
            self._content.add_widget(ImageWidget(
                source=str(path), allow_stretch=True, keep_ratio=True,
                mipmap=True))
            return
        self._placeholder.text = str(message)
        self._content.add_widget(self._placeholder)



# ---------------------------------------------------------------------------
# Sessions view (read-only)
# ---------------------------------------------------------------------------

class SessionsView(BoxLayout):
    """Event-filtered, newest-first, read-only session history."""

    def __init__(self, app, session_store=None, save_directory=None,
                 finder_opener=None, share_status_provider=None, limit=200, **kwargs):
        super().__init__(orientation='vertical', spacing=0, **kwargs)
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
        self._page_size = 24
        self._visible_count = self._page_size
        self._initial_event_selected = False
        self._thumb_generation = 0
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
        self._thumbnail_cache = {}
        self.readonly_tag = _Tag('Read-only', width=dp(88), height=dp(24))
        self.pagebar = page_bar(kicker='', title='Sessions', actions=[self.readonly_tag])
        self.pagebar.kicker_label.width = 0
        self.pagebar.kicker_label.opacity = 0
        self.pagebar_title = self.pagebar.title_block
        self.pagebar_actions = self.pagebar.actions
        self.page_meta = self.pagebar.meta_label
        self.add_widget(self.pagebar)
        self.add_widget(ui_v2.rule())

        toolbar = BoxLayout(size_hint=(1, None), height=dp(44),
                            spacing=dp(12), padding=(dp(16), 0))
        self.event_filter_row = toolbar
        self.event_label = _line('Event', size=13, width=48, height=34)
        self.event_label.pos_hint = {'center_y': 0.5}
        toolbar.add_widget(self.event_label)
        self.event_filter = Spinner(text='All events', values=['All events'],
                                     option_cls=_EventFilterOption)
        ui_v2.style_spinner(self.event_filter, height=32, font_size=13)
        self.event_filter.bind(text=self._on_event_filter_changed)
        self.event_filter_wrap = _framed(self.event_filter, width=220, height=34)
        self.event_filter_wrap.pos_hint = {'center_y': 0.5}
        toolbar.add_widget(self.event_filter_wrap)
        self.counts_label = _line('', size=12, color=ui_v2.INK_2, height=34,
                                  shorten=True)
        self.counts_label.pos_hint = {'center_y': 0.5}
        toolbar.add_widget(self.counts_label)
        refresh = _make_button('Refresh', self.on_refresh, width=84, height=34)
        refresh.pos_hint = {'center_y': 0.5}
        toolbar.add_widget(refresh)
        self.add_widget(toolbar)
        self.add_widget(ui_v2.rule())

        from libs.workspace_dock import DockPanel, DockWorkspace
        sheet = BoxLayout(orientation='vertical', size_hint=(1, 1),
                          padding=(dp(16), dp(12)), spacing=dp(8))
        with sheet.canvas.before:
            Color(*ui_v2.BG_CANVAS)
            sheet._bg = Rectangle(pos=sheet.pos, size=sheet.size)
        sheet.bind(pos=lambda i, *_: setattr(i._bg, 'pos', i.pos),
                   size=lambda i, *_: setattr(i._bg, 'size', i.size))
        caption = BoxLayout(size_hint=(1, None), height=dp(34))
        self.sessions_header_row = caption
        self.sessions_header = _line('Saved sessions', size=13, width=120,
                                     height=34, bold=True)
        self.list_hint = _line('', size=12, color=ui_v2.INK_3, height=34,
                               halign='right', shorten=True)
        caption.add_widget(self.sessions_header)
        caption.add_widget(self.list_hint)
        sheet.add_widget(caption)
        self.list_scroll = ScrollView(do_scroll_x=False, bar_width=dp(3))
        list_wrap = BoxLayout(orientation='vertical', size_hint_y=None, spacing=dp(10))
        list_wrap.bind(minimum_height=list_wrap.setter('height'))
        self.rows_grid = GridLayout(cols=3, size_hint_y=None, spacing=dp(12),
                                    padding=(0, dp(2)))
        self.rows_grid.bind(minimum_height=self.rows_grid.setter('height'))
        list_wrap.add_widget(self.rows_grid)
        self.load_more_button = _make_button(
            'Load more sessions', self.load_more_sessions, width=220, height=34,
            font_size=12.5, fill=ui_v2.TRANSPARENT, line=ui_v2.RULE_STRONG,
            color=ui_v2.INK)
        self.load_more_button.size_hint_x = 1
        self.load_more_button.opacity = 0
        self.load_more_button.disabled = True
        self.load_more_button.height = 0
        list_wrap.add_widget(self.load_more_button)
        self.list_scroll.add_widget(list_wrap)
        sheet.add_widget(self.list_scroll)

        inspector = _PaperColumn(size_hint=(1, 1),
                                 padding=(dp(16), dp(12)), spacing=dp(6))
        self.inspector_kicker = _line('Session', size=18, height=34, bold=True,
                                      shorten=True)
        inspector.add_widget(self.inspector_kicker)
        self.inspector_date = _line('—', size=12, color=ui_v2.INK_2, height=20)
        inspector.add_widget(self.inspector_date)
        self.preview = _PreviewStage(padding=0, spacing=dp(4), size_hint=(1, 1))
        self.collage_header = self.preview.collage_header
        self.preview.header_row.height = 0
        self.preview.header_row.opacity = 0
        inspector.add_widget(self.preview)

        # The full recorded metadata stays readable in a bounded scroll area.
        self.inspector_id_value = _line('—', size=12, height=34,
                                        font=ui_v2.FONT_MONO, shorten=True)
        self.inspector_id_row = field_row('Session', self.inspector_id_value)
        self.inspector_id_label = self.inspector_id_row.label_widget
        self.inspector_rows = [self.inspector_id_row]
        self.details_scroll = ScrollView(size_hint=(1, None), height=dp(112),
                                         do_scroll_x=False, bar_width=dp(3))
        self.details_label = _flow('Select a session to inspect it (read-only).',
                                   size=12.5, color=ui_v2.INK_2)
        self.details_scroll.add_widget(self.details_label)
        inspector.add_widget(self.details_scroll)
        self.sharing_label = _flow('Sharing not configured', size=12, color=ui_v2.INK_3)
        inspector.add_widget(self.sharing_label)
        actions = BoxLayout(size_hint=(1, None), height=dp(36), spacing=dp(8))
        self.finder_button = _make_button('Show in Finder', self.open_selected_in_finder,
                                          height=34, fill=ui_v2.RED)
        self.finder_button.size_hint_x = 1
        self.finder_button.disabled = True
        self.share_button = _make_button('Show QR code', self.on_share_action, height=34)
        self.share_button.size_hint_x = 1
        self.share_button.disabled = True
        actions.add_widget(self.finder_button)
        actions.add_widget(self.share_button)
        inspector.add_widget(actions)
        self.details_status = _flow('', size=12, color=ui_v2.INK_3)
        inspector.add_widget(self.details_status)
        inspector.add_widget(_line('Saved sessions are read-only.', size=12,
                                    color=ui_v2.INK_3, height=20))
        # Compatibility attributes for the existing selection/status methods.
        self.inspector_file = _line('', size=12, height=20)
        self.inspector_stamp = _Tag('', width=dp(88), height=dp(22))
        self.inspector_tag = self.readonly_tag
        self.inspector_proof = _ProofStrip()
        self.dock = DockWorkspace(
            'sessions',
            [
                DockPanel('sheet', 'Sessions', sheet),
                DockPanel('inspector', 'Preview & Details', inspector),
            ],
            default_ratio=0.61,
        )
        self.add_widget(self.dock)
        self.add_widget(ui_v2.rule())
        self.status_label = _line('Loading sessions...', size=12,
                                  color=ui_v2.INK_2, height=26, shorten=True)
        self.add_widget(self.status_label)
        self.bind(width=self._resize_contact_sheet)
        self._resize_contact_sheet()

    def _resize_contact_sheet(self, *_args):
        self.rows_grid.cols = 2 if self.width < dp(1120) else 3

    def _resolve_thumbnail_path(self, row):
        if row.get('legacy') or self.session_store is None:
            return None
        event_id = row.get('event_id')
        session_id = row.get('id')
        root = getattr(self.session_store, 'root', None)
        if not (root and event_id and session_id):
            return None
        directory = Path(root) / str(event_id) / 'sessions' / str(session_id)
        candidates = [
            directory / 'outputs' / 'collage_small.jpg',
            directory / 'outputs' / 'collage.jpg',
        ]
        for output in row.get('outputs') or []:
            if isinstance(output, dict) and isinstance(output.get('path'), str):
                candidates.append(directory / output['path'])
        return next((path for path in candidates if path.is_file()), None)

    def _cached_thumbnail(self, row):
        """Return (key, path, cached_texture) without blocking the UI thread."""
        path = self._resolve_thumbnail_path(row)
        if path is None:
            return None, None, None
        try:
            st = path.stat()
        except OSError:
            return None, None, None
        key = (str(path), st.st_mtime_ns, st.st_size)
        return key, path, self._thumbnail_cache.get(key)

    def _schedule_thumbnails(self, pending):
        if not pending:
            return
        generation = self._thumb_generation

        def worker():
            from PIL import Image
            for widget, key, path in pending:
                if generation != self._thumb_generation:
                    return
                try:
                    with Image.open(path) as original:
                        original.thumbnail((240, 360))
                        rgb = original.convert('RGB')
                        size = rgb.size
                        raw = rgb.tobytes()
                except Exception:
                    continue

                def _apply(_dt, w=widget, k=key, sz=size, buf=raw, gen=generation):
                    if gen != self._thumb_generation:
                        return
                    if len(self._thumbnail_cache) >= 256:
                        self._thumbnail_cache.pop(next(iter(self._thumbnail_cache)))
                    tex = Texture.create(size=sz, colorfmt='rgb')
                    tex.blit_buffer(buf, colorfmt='rgb', bufferfmt='ubyte')
                    tex.flip_vertical()
                    self._thumbnail_cache[k] = tex
                    if w.parent is self.rows_grid:
                        w.set_thumbnail(tex)

                Clock.schedule_once(_apply, 0)

        threading.Thread(
            target=worker, name='infibooth-session-thumbs', daemon=True
        ).start()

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
        if not self._initial_event_selected:
            self._initial_event_selected = True
            active_event = getattr(self.app, 'active_event', None)
            active_name = (active_event.get('name')
                           if isinstance(active_event, dict) else None)
            current = active_name if active_name in options else 'All events'
        else:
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
        self._visible_count = self._page_size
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
        self.status_label.color = ERROR_COLOR if self._diagnostics else ui_v2.INK_2
        self._update_chrome()

    def _update_chrome(self):
        event_name = self.event_filter.text or 'All events'
        complete = sum(1 for row in self._rows
                       if row.get('status') == 'completed' and not row.get('legacy'))
        abandoned = sum(1 for row in self._rows
                        if row.get('status') == 'abandoned' and not row.get('legacy'))
        count_text = f'{len(self._rows)} session' + ('' if len(self._rows) == 1 else 's')
        summary = f'{event_name}  ·  {count_text}'
        if complete or abandoned:
            summary += f'  ·  {complete} completed  ·  {abandoned} abandoned'
        self.counts_label.text = summary
        self.counts_label.color = ERROR_COLOR if self._diagnostics else ui_v2.INK_3
        self.page_meta.text = (f'{event_name}  ·  {self._total_rows} sessions'
                               '  ·  read-only')
        if self._rows:
            hint = f'{len(self._rows)} proof' + ('' if len(self._rows) == 1 else 's')
        else:
            hint = 'No sessions'
        if self._diagnostics:
            hint += f'  ·  {len(self._diagnostics)} read problem(s)'
            self.list_hint.color = ui_v2.RED
        else:
            self.list_hint.color = ui_v2.INK_3
        self.list_hint.text = hint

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

    def _sync_load_more(self):
        remaining = max(0, len(self._rows) - self._visible_count)
        if remaining > 0:
            self.load_more_button.text = f'Load more sessions ({remaining} remaining)'
            self.load_more_button.opacity = 1
            self.load_more_button.disabled = False
            self.load_more_button.height = dp(34)
        else:
            self.load_more_button.opacity = 0
            self.load_more_button.disabled = True
            self.load_more_button.height = 0

    def _append_rows(self, start, end):
        pending = []
        for index in range(start, min(end, len(self._rows))):
            row = self._rows[index]
            key, path, cached = self._cached_thumbnail(row)
            widget = _SessionRow()
            widget.apply(index, row, index == self._selected_index, cached)
            widget.bind(on_release=lambda _instance, row_index=index:
                        self.select_row(row_index))
            self.rows_grid.add_widget(widget)
            if cached is None and key is not None and path is not None:
                pending.append((widget, key, path))
        self._schedule_thumbnails(pending)
        self._sync_load_more()

    def _render_rows(self):
        self._thumb_generation += 1
        self.rows_grid.clear_widgets()
        self._append_rows(0, self._visible_count)

    def load_more_sessions(self, *_args):
        if self._visible_count >= len(self._rows):
            return
        start = self._visible_count
        self._visible_count = min(len(self._rows), self._visible_count + self._page_size)
        self._append_rows(start, self._visible_count)

    def _render_empty_state(self):
        self.rows_grid.clear_widgets()
        message = self._diagnostics[0] if self._diagnostics else 'No sessions recorded yet.'
        self.details_label.text = message
        self.details_status.text = ''
        self.inspector_kicker.text = 'SESSION'
        self.inspector_date.text = '—'
        self.inspector_file.text = ''
        self.inspector_id_value.text = '—'
        self.inspector_proof.filled = 0
        self.inspector_stamp.restyle(text='NO SESSION', color=ui_v2.INK_3,
                                     line=ui_v2.RULE_STRONG,
                                     fill=ui_v2.TRANSPARENT)
        self.finder_button.disabled = True
        self.share_button.disabled = True
        self._update_preview(None)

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
        row_widgets = list(reversed(self.rows_grid.children))
        if index < len(row_widgets):
            for i, widget in enumerate(row_widgets):
                if hasattr(widget, 'set_selected'):
                    widget.set_selected(i == index)
        else:
            self._visible_count = max(self._visible_count, index + 1)
            self._render_rows()
        row = self._rows[index]
        self._selected_target = None
        self._selected_session = None
        stamp_text, stamp_color = _stamp_for(row)
        self.inspector_kicker.text = f"Session {_short_code(row.get('id'))}"
        self.inspector_date.text = _fmt_when(row.get('created_at') or row.get('id'))
        self.inspector_stamp.restyle(
            text=stamp_text, color=stamp_color,
            line=_tint(stamp_color, 0.55), fill=_tint(stamp_color, 0.08))
        self.inspector_file.text = ''
        self.inspector_id_value.text = (_short_code(row.get('id'))
                                        if not row.get('legacy') else 'Legacy')
        self.inspector_proof.filled = (0 if row.get('legacy')
                                       else int(row.get('capture_count') or 0))
        session_id = row.get('id')
        lines = [
            f"Created: {_fmt_when(row.get('created_at')) if row.get('created_at') else 'unknown'}",
            f"Status: {row.get('status_label')}",
        ]
        if row.get('legacy'):
            path = existing_path(row.get('path'))
            lines.append('Legacy session (read-only). Browsing never renames or deletes files.')
            lines.append(f"Folder: {Path(path).name if path else 'missing'}")
            if path is not None:
                self._selected_target = path
                self.inspector_file.text = _safe_text(Path(path).name, 18)
        else:
            lines.append(f"Event: #{_short_code(row.get('event_id'))}"
                         if row.get('event_id') else 'Event: unknown')
            lines.append(f"Captures: {row.get('capture_count') if row.get('capture_count') is not None else 'unknown'}")
            self._load_session_details(row, lines)
            if (self._selected_target is not None
                    and self._selected_target.is_file()):
                self.inspector_file.text = _safe_text(
                    Path(self._selected_target).name, 18)
        self.details_label.text = '\n'.join(lines)
        self.details_status.text = '' if self._diagnostics else 'Read-only archive.'
        self.details_status.color = ui_v2.INK_3
        self.finder_button.disabled = self._selected_target is None
        self._refresh_sharing_status()
        self._update_preview(row)

    def _update_preview(self, row):
        if row is None:
            self.preview.show(
                None, '',
                'No sessions yet. New captures appear here once the first '
                'session is recorded.')
            return
        title = f"#{_short_code(row.get('id'))}"
        target = existing_path(self._selected_target)
        if target is not None and target.is_file():
            self.preview.show(target, target.name)
            return
        if row.get('legacy'):
            message = ('Legacy session folder. No saved collage preview is '
                       'available for this archive entry.')
        elif self._selected_session is None:
            message = ('Session metadata could not be read, so no output can '
                       'be shown for this entry.')
        else:
            message = ('No final collage is recorded for this session. '
                       'Existing captures stay untouched on disk.')
        self.preview.show(None, title, message)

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
            lines.append(f'Outputs: {len(output_paths)} file(s)')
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
        self.details_status.color = ui_v2.INK_3
        return True

    def _share_status(self):
        provider = self.share_status_provider
        if callable(provider):
            try:
                status = provider()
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
        selected = (self._rows[self._selected_index]
                    if 0 <= self._selected_index < len(self._rows) else None)
        ineligible = (selected is None or selected.get('legacy')
                      or selected.get('status') != 'completed'
                      or self._selected_session is None)
        if status['available'] and ineligible:
            if selected is None:
                label = 'Select a session to view sharing.'
            elif selected.get('legacy') or selected.get('status') != 'completed':
                label = 'Sharing is available only for completed sessions.'
            else:
                label = status['label']
            self.sharing_label.text = label
            self.sharing_label.color = ui_v2.INK_3
            self.share_button.disabled = True
            self._share_action = None
            self._dismiss_share_popup()
            return
        self.sharing_label.text = status['label']
        self.sharing_label.color = (ui_v2.GREEN if status['available']
                                    else ui_v2.INK_3)
        self.share_button.disabled = not (status['available'] and status['action'] is not None)
        self._share_action = status.get('action')
        if not status['available']:
            self._dismiss_share_popup()

    def _on_share_modal_key(self, _window, key, *_args):
        if key == 27:
            self._dismiss_share_popup()
            return True
        return False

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
        Window.bind(on_keyboard=self._on_share_modal_key)
        self._share_modal.open()

    def _dismiss_share_popup(self, *args):
        Window.unbind(on_keyboard=self._on_share_modal_key)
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
        self.details_status.color = ui_v2.INK_3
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
        super().__init__(orientation='vertical', spacing=0, **kwargs)
        self.app = app
        self.camera_status_provider = camera_status_provider
        self.settings_reader = settings_reader
        self.apply_callback = apply_callback
        self.reconnect_callback = reconnect_callback
        self._status = {}
        self._build()
        self.refresh()

    def _build(self):
        self.connection_tag = _Tag('', width=dp(112), height=dp(24), size=12)
        self.status_label = _line('', size=13, color=ui_v2.INK_2,
                                  width=230, height=34, halign='right',
                                  shorten=True)
        self.pagebar = page_bar(kicker='', title='Camera',
                                actions=[self.connection_tag, self.status_label])
        self.pagebar.kicker_label.width = 0
        self.pagebar.kicker_label.opacity = 0
        self.pagebar_title = self.pagebar.title_block
        self.pagebar_actions = self.pagebar.actions
        self.page_meta = self.pagebar.meta_label
        self.add_widget(self.pagebar)
        self.add_widget(ui_v2.rule())

        from libs.workspace_dock import DockPanel, DockWorkspace
        self.stage = _Monitor(size_hint=(1, 1))
        top = BoxLayout(orientation='horizontal', size_hint=(1, None),
                        height=dp(34), spacing=dp(10))
        self.connection_row = top
        self.signal_dot = _Dot(color=ui_v2.RED, size=dp(8))
        self.signal_dot.pos_hint = {'center_y': 0.5}
        top.add_widget(self.signal_dot)
        self.signal_label = _line('Camera unavailable', size=13,
                                  color=ui_v2.MONITOR_INK, width=170,
                                  height=34, bold=True)
        top.add_widget(self.signal_label)
        self.signal_meta = _line('', size=12, color=MONITOR_LABEL, height=34,
                                 shorten=True)
        top.add_widget(self.signal_meta)
        self.check_label = _line('', size=12, color=MONITOR_LABEL, width=170,
                                 height=34, halign='right', shorten=True)
        top.add_widget(self.check_label)
        self.stage.add_widget(top)
        self.stage.add_widget(ui_v2.rule(color=MONITOR_RULE))
        centre = FloatLayout(size_hint=(1, 1))
        from libs.kivywidgets import KivyCamera
        self.live_preview = KivyCamera(
            app=self.app, fit_mode='contain',
            pos_hint={'center_x': 0.5, 'center_y': 0.5})
        self.live_preview.opacity = 0
        self._preview_running = False
        self._preview_device = None
        centre.add_widget(self.live_preview)
        placeholder = BoxLayout(orientation='vertical', size_hint=(0.9, None),
                                 height=dp(220), spacing=dp(8),
                                 pos_hint={'center_x': 0.5, 'center_y': 0.5})
        self.preview_placeholder = placeholder
        self.live_preview.bind(texture=self._preview_received)
        self.glyph = _CameraGlyph(size=(dp(110), dp(64)))
        self.glyph.pos_hint = {'center_x': 0.5}
        placeholder.add_widget(self.glyph)
        self.glyph_caption = _line('', size=12, color=MONITOR_LABEL,
                                   height=20, halign='center', shorten=True)
        self.stage_kicker = _line('', size=12, height=20)
        self.stage_headline = _flow('Camera unavailable', size=22,
                                    font=ui_v2.FONT_DISPLAY_MEDIUM,
                                    color=ui_v2.MONITOR_INK, halign='center')
        placeholder.add_widget(self.stage_headline)
        self.stage_copy = _flow('', size=13, color=ui_v2.MONITOR_MUTED,
                                halign='center')
        placeholder.add_widget(self.stage_copy)
        centre.add_widget(placeholder)
        self.stage.add_widget(centre)
        self.stage.add_widget(ui_v2.rule(color=MONITOR_RULE))
        self.stage_message = _flow('', size=12.5, color=ui_v2.MONITOR_MUTED)
        self.stage.add_widget(self.stage_message)
        self.stage_check = _line('', size=12, color=MONITOR_LABEL, height=20,
                                 shorten=True)
        self.stage.add_widget(self.stage_check)

        form = _PaperColumn(size_hint=(1, 1), width=dp(360))
        form_head = BoxLayout(orientation='horizontal', size_hint=(1, None),
                              height=dp(40), padding=(dp(16), 0), spacing=dp(10))
        form_head.add_widget(_line('Selected camera', size=14, color=ui_v2.INK,
                                   width=130, height=40, bold=True))
        form_head.add_widget(_line('', size=12, color=ui_v2.INK_3,
                                   height=40, halign='right', shorten=True))
        form.add_widget(form_head)
        form.add_widget(ui_v2.rule(color=ui_v2.RULE_STRONG))

        self.body_scroll = ScrollView(size_hint=(1, 1), do_scroll_x=False,
                                      bar_width=dp(3),
                                      bar_color=(0.6, 0.65, 0.72, 0.45),
                                      bar_inactive_color=(0.6, 0.65, 0.72, 0.12))
        self.body = BoxLayout(orientation='vertical', size_hint=(1, None),
                              spacing=dp(10), padding=(dp(16), dp(10)))
        self.body.bind(minimum_height=self.body.setter('height'))
        self.body_scroll.add_widget(self.body)
        form.add_widget(self.body_scroll)
        self.dock = DockWorkspace(
            'camera',
            [
                DockPanel('preview', 'Camera Preview', self.stage),
                DockPanel('controls', 'Camera Settings', form),
            ],
            default_ratio=0.62,
        )
        self.add_widget(self.dock)

        self.normal_panel = _StatusWash()
        self.selected_label = _flow('Configured camera: any tethered camera', size=14,
                                    bold=True, color=ui_v2.INK)
        self.normal_panel.add_widget(self.selected_label)
        self.detail_label = _flow('', size=12.5, color=ui_v2.INK)
        self.detail_label.line_height = 1.28
        self.normal_panel.add_widget(self.detail_label)
        self.body.add_widget(self.normal_panel)

        self.retry_button = _make_button(
            'Retry connection', self.on_retry, width=200, height=40,
            font_size=13, fill=ui_v2.TRANSPARENT, line=ui_v2.RULE_STRONG,
            color=ui_v2.INK)
        self.retry_button.size_hint_x = 1

        self.backend_spinner = Spinner(
            text='gphoto2', values=list(CAMERA_BACKENDS),
            size_hint=(1, None), height=dp(34), shorten=True,
            shorten_from='right')
        ui_v2.style_spinner(self.backend_spinner, height=34, font_size=13)
        self.backend_spinner.font_name = ui_v2.FONT_MONO
        self.backend_spinner.bind(text=self._sync_backend_help)
        self.backend_row = field_row('Backend', self.backend_spinner, label_width=88)
        self.backend_help = _flow(
            CAMERA_BACKEND_HELP['gphoto2'], size=12, color=ui_v2.INK_2)

        self.model_input = _input(height=34, font_size=13)
        self.model_row = field_row('Model', self.model_input, label_width=88)
        self.body.add_widget(self.model_row)
        self.model_hint = _flow(
            'Works with gPhoto2-supported DSLR/mirrorless cameras (Sony, Canon, Nikon, Fuji). '
            'Leave Model blank to automatically use whichever tethered camera is plugged in.',
            size=12, color=ui_v2.INK_3)
        self.body.add_widget(self.model_hint)
        self.any_sony_button = _make_button(
            'Use any tethered camera', self._clear_model, width=200, height=30,
            font_size=12.5, fill=ui_v2.TRANSPARENT, line=ui_v2.RULE,
            color=ui_v2.INK_2)
        self.any_sony_button.size_hint_x = 1
        self.body.add_widget(self.any_sony_button)
        self.port_input = _input(height=34, font_size=13)
        self.port_row = field_row('USB port', self.port_input, label_width=88)
        self.form_rows = [(self.backend_row.label_widget, self.backend_spinner),
                          (self.model_row.label_widget, self.model_input),
                          (self.port_row.label_widget, self.port_input)]

        self.advanced_button = _make_button(
            'Advanced connection settings  +', self.toggle_advanced, width=120,
            height=38, font_size=13, fill=ui_v2.TRANSPARENT,
            line=ui_v2.RULE, color=ui_v2.INK_2, halign='left')
        self.advanced_button.size_hint_x = 1
        self.body.add_widget(self.advanced_button)

        self.advanced_panel = BoxLayout(orientation='vertical',
                                        size_hint=(1, None), spacing=dp(10),
                                        padding=(0, dp(2)))
        self.advanced_panel.bind(
            minimum_height=self.advanced_panel.setter('height'))
        self.advanced_panel.add_widget(self.backend_row)
        self.advanced_panel.add_widget(self.backend_help)
        self.advanced_panel.add_widget(self.port_row)
        self.advanced_panel.add_widget(_flow(
            'USB port: leave blank so replugging the camera into another port still connects.',
            size=11.5, color=ui_v2.INK_3))
        self.advanced_panel.add_widget(_line(
            'Diagnostics', size=13, color=ui_v2.INK, height=20,
            bold=True))
        self.opencv_input = _input(height=36, font_size=13)
        self.advanced_panel.add_widget(
            _field_block('Webcam index (OpenCV only)', self.opencv_input))
        self.advanced_panel.add_widget(_flow(
            'Only used in OpenCV/Auto webcam mode: -1 picks the first webcam automatically, '
            'or enter 0, 1, 2 to pick a specific webcam or capture card.',
            size=11.5, color=ui_v2.INK_3))
        error_row, self.diag_error = _diag_row('Last error', stack=True)
        self.advanced_panel.add_widget(error_row)
        port_row, self.diag_port = _diag_row('Configured port', width=140)
        self.advanced_panel.add_widget(port_row)
        self.advanced_status = _flow('', size=12.5, color=ui_v2.INK_3)
        self.body.add_widget(self.advanced_status)
        self.advanced_panel.opacity = 0
        self.advanced_panel.disabled = True
        self._advanced_visible = False

        self.policy_box = _PolicyBox()
        self.policy_box.add_widget(_line('One camera, one source', size=13,
                                         color=ui_v2.INK, height=20,
                                         bold=True))
        self.policy_box.add_widget(_flow(
            'Capture pauses if this camera disconnects; the booth never '
            'switches devices.', size=12, color=ui_v2.INK_3))
        self.body.add_widget(self.policy_box)

        self.actions_row = BoxLayout(orientation='horizontal',
                                     size_hint=(1, None), height=dp(40),
                                     spacing=dp(8))
        self.save_button = _make_button(
            'Save & reconnect', self.on_apply, width=160, height=40,
            font_size=13, fill=ui_v2.RED, line=ui_v2.RED)
        self.save_button.size_hint_x = 1
        self.actions_row.add_widget(self.save_button)
        self.actions_row.add_widget(self.retry_button)
        actions_wrap = BoxLayout(orientation='horizontal',
                                 size_hint=(1, None), height=dp(56),
                                 padding=(dp(16), dp(8)))
        actions_wrap.add_widget(self.actions_row)
        form.add_widget(ui_v2.rule(color=ui_v2.RULE))
        form.add_widget(actions_wrap)

    def on_parent(self, _instance, parent):
        if not hasattr(self, 'live_preview'):
            return
        event = getattr(self, '_poll_event', None)
        if event is not None:
            event.cancel()
            self._poll_event = None
        if parent is not None:
            self._poll_event = Clock.schedule_interval(self._poll_status, 0.5)
        self.refresh(update_fields=False)

    def _poll_status(self, _dt):
        self.refresh(update_fields=False)

    def _preview_received(self, _preview, texture):
        ready = (self._preview_running and texture is not None
                 and self._preview_device is getattr(self.app, 'devices', None))
        self.live_preview.opacity = 1 if ready else 0
        self.preview_placeholder.opacity = 0 if ready else 1

    def _sync_backend_help(self, _spinner, value):
        key = (value or '').strip().lower()
        self.backend_help.text = CAMERA_BACKEND_HELP.get(
            key, CAMERA_BACKEND_HELP['auto'])

    def _clear_model(self, *_args):
        self.model_input.text = ''
        self.model_input.focus = True
        self.detail_label.text = ('Model cleared. Save & reconnect to use any '
                                  'connected USB camera automatically.')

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

    def refresh(self, update_fields=True):
        self._status = self._read_status()
        description = describe_camera_status(self._status)
        available = bool(description['available'])
        settings = self._read_settings() or {}
        model = settings.get('model') or description['model'] or ''
        backend = settings.get('backend') or description.get('backend') or ''
        port = settings.get('port') or description.get('port') or ''
        self.selected_label.text = (f"Configured model: {model}" if model
                                    else 'Configured model: any connected camera')
        connection = ' · '.join(str(description[key]) for key in ('backend', 'port')
                                if description.get(key))
        summary_detail = str(description.get('detail') or '').strip()
        if not available and 'no tethered' in summary_detail.lower():
            summary_detail = (
                'No tethered USB camera detected.\n'
                'Plug in a DSLR/mirrorless camera and click Retry, or open '
                'Advanced connection settings and switch Backend to opencv '
                'to use a webcam or capture card.'
            )
        self.detail_label.text = '\n\n'.join(part for part in (
            connection, summary_detail) if part)
        self.status_label.text = 'Camera ready' if available else 'Camera not available'
        tone = ui_v2.GREEN if available else ERROR_COLOR
        self.status_label.color = tone
        self.normal_panel.set_tone(tone)
        self.connection_tag.restyle(
            text='Connected' if available else 'Unavailable', color=tone,
            line=_tint(tone, 0.55), fill=_tint(tone, 0.08))
        self.page_meta.text = '  ·  '.join(part for part in (
            backend or 'Backend not configured',
            'Connected' if available else 'Not connected') if part)
        self.signal_dot.set_color(tone)
        self.signal_label.text = ('Camera ready' if available
                                  else 'Camera unavailable')
        self.signal_label.color = tone
        self.signal_meta.text = '  ·  '.join(
            part for part in (backend or 'Backend', port or 'USB auto-detect')
            if part)
        checked = datetime.now().strftime('%H:%M:%S')
        self.check_label.text = 'Checked ' + checked
        device = getattr(self.app, 'devices', None)
        can_preview = available and callable(getattr(device, 'get_preview', None))
        self.stage_headline.text = ('Waiting for preview' if can_preview
                                    else 'Preview unavailable' if available
                                    else 'Camera unavailable')
        if (not can_preview or self.parent is None
                or device is not self._preview_device):
            if self._preview_running:
                self.live_preview.stop()
            self._preview_running = False
            self._preview_device = None
            self.live_preview.texture = None
        if can_preview and self.parent is not None and not self._preview_running:
            self._preview_device = device
            self._preview_running = True
            self.live_preview.start()
        self._preview_received(self.live_preview, self.live_preview.texture)
        self.glyph_caption.text = ('Camera  ·  ready' if available
                                   else 'Camera  ·  not detected')
        self.stage_copy.text = (
            f'Preview and stills come from {model or "this camera"}'
            f'{" on " + port if port else ""}. The booth never switches to a '
            'webcam.'
            if available else
            'Connect the selected camera by USB and power it on. The booth '
            'uses the same camera for preview and stills; there is no webcam '
            'fallback.')
        self.stage_message.text = description['detail']
        self.stage_check.text = f'Checked {checked}  ·  config.ini'
        self.diag_error.text = _safe_text(
            self._status.get('message') or self._status.get('state')
            or ('Camera matched' if available else 'No camera matched'), 64)
        self.diag_port.text = _safe_text(port or 'Auto-detect', 40)
        if update_fields and not self._advanced_visible:
            if backend:
                self.backend_spinner.text = str(backend)
            self.model_input.text = str(model)
            self.port_input.text = str(port)
            opencv_index = settings.get('opencv_index', -1)
            self.opencv_input.text = str('' if opencv_index is None else opencv_index)

    # -- actions --------------------------------------------------------

    def toggle_advanced(self, *args):
        self._advanced_visible = not self._advanced_visible
        self.advanced_panel.opacity = 1 if self._advanced_visible else 0
        self.advanced_panel.disabled = not self._advanced_visible
        if self._advanced_visible:
            if self.advanced_panel.parent is None:
                self.body.add_widget(self.advanced_panel)
            # Diagnostics above the one-camera policy when expanded.
            self.body.remove_widget(self.policy_box)
            self.body.add_widget(self.policy_box)
            # Bring the newly revealed diagnostics into view at short heights.
            Clock.schedule_once(self._scroll_diagnostics_into_view, 0.05)
        else:
            if self.advanced_panel.parent is not None:
                self.body.remove_widget(self.advanced_panel)
        if hasattr(self, 'advanced_button'):
            self.advanced_button.text = (
                'Advanced connection settings  −' if self._advanced_visible
                else 'Advanced connection settings  +')
        return self._advanced_visible

    def _scroll_diagnostics_into_view(self, *_args):
        if self._advanced_visible:
            self.body_scroll.scroll_y = 0

    def _clear_retrying(self, *_args):
        self._retrying = False
        if getattr(self, 'retry_button', None) is not None:
            self.retry_button.disabled = False

    def on_retry(self, *args):
        if getattr(self, '_retrying', False):
            return False
        callback = self.reconnect_callback or getattr(self.app, 'request_camera_reconnect', None)
        if not callable(callback):
            self.status_label.text = 'Retry is not available from the app.'
            self.status_label.color = ERROR_COLOR
            return False
        self._retrying = True
        if getattr(self, 'retry_button', None) is not None:
            self.retry_button.disabled = True
        try:
            callback()
        except Exception as exc:
            self._clear_retrying()
            self.status_label.text = f'Retry failed: {_safe_text(exc, 160)}'
            self.status_label.color = ERROR_COLOR
            return False
        Clock.schedule_once(self._clear_retrying, 2.0)
        self.status_label.text = 'Retrying camera connection...'
        self.status_label.color = ui_v2.INK_2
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
        def _finish(ok, message):
            self.advanced_status.text = str(message or ('Camera ready.' if ok else 'Camera unavailable.'))
            self.advanced_status.color = ui_v2.GREEN if ok else ERROR_COLOR
            self.refresh()

        try:
            import inspect
            sig = inspect.signature(callback)
            supports_async = 'on_complete' in sig.parameters
        except (TypeError, ValueError):
            supports_async = False

        if supports_async:
            self.advanced_status.text = 'Saving and reconnecting camera…'
            self.advanced_status.color = ui_v2.AMBER
            try:
                callback(settings, on_complete=_finish)
            except Exception as exc:
                self.advanced_status.text = f'Camera selection failed: {_safe_text(exc, 180)}'
                self.advanced_status.color = ERROR_COLOR
                return False
            return True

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
        _finish(ok, message)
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
                          height=dp(264), pos_hint={'center_x': 0.5, 'center_y': 0.5},
                          padding=(dp(18), dp(16)), spacing=dp(10))
        with panel.canvas.before:
            Color(*ui_v2.PAPER_2)
            self._panel_rect = Rectangle(pos=panel.pos, size=panel.size)
            Color(*ui_v2.RULE_STRONG)
            self._panel_line = Line(rectangle=(panel.x, panel.y, panel.width,
                                               panel.height), width=1)
        panel.bind(pos=self._sync_panel, size=self._sync_panel)
        self.title_label = Label(
            text='UNSAVED WORK', font_name=ui_v2.FONT_DISPLAY_STRONG,
            font_size=sp(20), color=ui_v2.RED, halign='left',
            valign='middle', size_hint=(1, None), height=dp(32))
        self.title_label.bind(size=lambda inst, size: setattr(
            inst, 'text_size', (max(1, size[0]), max(1, size[1]))))
        panel.add_widget(self.title_label)
        panel.add_widget(ui_v2.rule())
        self.message_scroll = ScrollView(size_hint=(1, 1), do_scroll_x=False)
        self.message_label = _flow(
            self.request.get('message') or 'Resolve before leaving.',
            size=12.5, color=ui_v2.INK_2)
        self.message_scroll.add_widget(self.message_label)
        panel.add_widget(self.message_scroll)
        row = BoxLayout(size_hint=(1, None), height=dp(36), spacing=dp(8))
        for action in self.request.get('options') or DOCUMENT_OPTIONS:
            label = OPTION_LABELS.get(action, str(action).upper())
            primary = action in ('save', 'finish')
            button = _make_button(
                label, lambda *_a, choice=action: self.choose(choice),
                width=140, height=34, font_size=13,
                fill=ui_v2.RED if primary else ui_v2.PAPER_4,
                line=ui_v2.RED if primary else ui_v2.RULE_STRONG,
                color=ui_v2.PAPER_2 if primary else ui_v2.INK)
            button.size_hint_x = 1
            row.add_widget(button)
        panel.add_widget(row)
        self.add_widget(panel)

    def _sync_backdrop(self, *args):
        self._backdrop.pos = self.pos
        self._backdrop.size = self.size

    def _sync_panel(self, panel, *args):
        self._panel_rect.pos = panel.pos
        self._panel_rect.size = panel.size
        self._panel_line.rectangle = (panel.x, panel.y, panel.width, panel.height)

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
