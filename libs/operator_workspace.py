"""Native InfiBooth operator workspace: Capture, Frames, Events, Sessions, Camera.

One stable operator shell replaces the guest kiosk procession. All camera/renderer/
session work stays in the existing app/DeviceUtils/controller subsystems.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, InstructionGroup, Line, Rectangle, RoundedRectangle
from kivy.logger import Logger
from kivy.metrics import dp, sp
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

import libs.screens as screens
from libs import app_paths, ui_v2
from libs.version import APP_VERSION
from libs.kivywidgets import KivyCamera, RoundedButton

BG = ui_v2.PAPER
PANEL = ui_v2.PAPER_2
PANEL_ALT = ui_v2.PAPER_3
TEXT = ui_v2.INK
MUTED = ui_v2.INK_2
ACCENT = ui_v2.RED
GOOD = ui_v2.GREEN
BAD = getattr(ui_v2, 'ERROR', ui_v2.RED)
PRIMARY = ui_v2.INK
SECONDARY = ui_v2.PAPER_2
DANGER = BAD


def _contrast_text(fill):
    try:
        r, g, b = fill[0], fill[1], fill[2]
        light_fill = (0.299 * r + 0.587 * g + 0.114 * b) >= 0.48
        if ui_v2.IS_DARK:
            return ui_v2.MONITOR if light_fill else ui_v2.INK
        return ui_v2.INK if light_fill else ui_v2.PAPER
    except Exception:
        return ui_v2.INK


def _label(text='', height=dp(22), size=(1, None), color=TEXT, bold=False, halign='left',
           font_size=None, markup=False, font=None, **kwargs):
    resolved_size = font_size or ui_v2.fs(13)
    resolved_size = max(resolved_size, ui_v2.fs(8.6))
    label = Label(
        text=text, size_hint=size, color=color,
        font_name=font or (ui_v2.FONT_STRONG if bold else ui_v2.FONT_BODY),
        font_size=resolved_size, halign=halign, valign='middle',
        markup=markup, **kwargs)
    if size[0] is not None and size[0] > 1:
        label.size_hint_x = None
        label.width = size[0]
    if size[1] is not None and size[1] > 1:
        label.size_hint_y = None
    label.height = height
    label.bind(size=label.setter('text_size'))
    return label


def _button(text, callback, color=None, width=None, height=dp(34), size_hint=(None, None),
            font_size=None, font=None, outline=False):
    if color is None:
        color = ui_v2.BG_RAISED
    fill = ui_v2.BG_RAISED if outline else color
    line = ui_v2.TRANSPARENT
    text_color = ui_v2.INK if outline else _contrast_text(color)
    button = ui_v2.PaperButton(
        text=text, size_hint=size_hint, size=(width or dp(120), height),
        fill=fill, line=line, color=text_color,
        font=font or ui_v2.FONT_DISPLAY_STRONG,
        font_size=ui_v2.fs(13),
        halign='center', valign='middle')
    button.font_size = ui_v2.fs(font_size) if font_size else ui_v2.fs(13)
    button.bind(on_release=callback)
    return button


def _input(text=''):
    return TextInput(text=str(text or ''), multiline=False, size_hint=(1, None),
                     height=dp(32), font_size=ui_v2.fs(13), padding=(dp(6), dp(6)))


class FillCamera(KivyCamera):
    """Camera preview that fits the full frame and letterboxes (never distorts)."""

    def _get_display_size(self, frame_width, frame_height):
        parent = self.parent
        if parent is not None and parent.width > 1 and parent.height > 1 and frame_width and frame_height:
            ratio = min(parent.width / float(frame_width), parent.height / float(frame_height))
            return (max(1, int(frame_width * ratio)), max(1, int(frame_height * ratio)))
        return (int(frame_width), int(frame_height))


class ShotTile(ButtonBehavior, BoxLayout):
    """One take in the filmstrip: image, take number, state label."""

    def __init__(self, index, on_select, **kwargs):
        super().__init__(orientation='vertical', spacing=0, padding=0, **kwargs)
        self.index = index
        self.on_select = on_select
        self.background_normal = ''
        with self.canvas.before:
            self._bg_color = Color(*ui_v2.BG_RAISED)
            self._bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(7)])
            self._border_color = Color(*ui_v2.TRANSPARENT)
            self._border = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, dp(7)),
                                width=dp(1.4))
        self.bind(pos=self._sync_bg, size=self._sync_bg)
        media = FloatLayout(size_hint=(1, 1))
        self.image = Image(fit_mode='cover', size_hint=(1, 1), opacity=0)
        self.ghost = Label(
            text=f'0{index + 1}', size_hint=(None, None),
            size=(dp(90), dp(72)), pos_hint={'center_x': 0.5, 'center_y': 0.5},
            color=ui_v2.INK_3, font_name=ui_v2.FONT_DISPLAY_BOLD,
            font_size=ui_v2.fs(24), halign='center', valign='middle', opacity=0.48)
        self.ghost.bind(size=lambda w, val: setattr(w, 'text_size', val))
        media.add_widget(self.image)
        media.add_widget(self.ghost)
        self.caption = _label(f'Photo {index + 1}', height=dp(20), size=(1, None),
                              color=ui_v2.INK_2, font=ui_v2.FONT_BODY,
                              font_size=ui_v2.fs(11), halign='left')
        self.caption.padding = (dp(4), 0)
        self.status = _label('READY', height=dp(18), size=(1, None),
                             color=ui_v2.INK_3, font=ui_v2.FONT_MONO,
                             font_size=ui_v2.fs(10), halign='right')
        self.status.padding = (0, 0)
        self.add_widget(media)
        foot = BoxLayout(size_hint=(1, None), height=dp(22), padding=(dp(5), 0),
                         spacing=dp(3))
        foot.add_widget(self.caption)
        foot.add_widget(self.status)
        self.add_widget(foot)

    def _sync_bg(self, *args):
        self._bg.pos = self.pos
        self._bg.size = self.size
        self._border.rounded_rectangle = (self.x, self.y, self.width, self.height, dp(7))

    def set_state(self, path=None, selected=False, taken=False):
        target = path or ''
        if self.image.source != target:
            self.image.source = target
        self.image.opacity = 1 if path else 0
        self.ghost.opacity = 0 if path else 0.26
        self.caption.text = f'Photo {self.index + 1}'
        self.caption.color = ui_v2.RED if selected else ui_v2.INK_2
        self.status.color = ui_v2.RED if selected else (
            ui_v2.GREEN if taken else ui_v2.INK_3)
        self._bg_color.rgba = ui_v2.PAPER_2 if selected else ui_v2.PAPER_3
        self._border_color.rgba = ui_v2.RED if selected else ui_v2.TRANSPARENT
        if not taken:
            self.status.text = 'READY'

    def set_status(self, text, color=None):
        self.status.text = text
        if color is not None:
            self.status.color = color

    def on_release(self):
        self.on_select(self.index)


class ProofOverlay(Widget):
    """Red chinagraph selection around the active photo window."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._slots = []
        self._selected = None
        self._outline_group = InstructionGroup()
        self.canvas.add(self._outline_group)
        with self.canvas:
            self._color = Color(*ui_v2.RED)
            self._line = Line(width=dp(2.2))
            self._tag_bg = Color(*ui_v2.RED)
            self._tag = Rectangle()
            self._tag_text = Label(text='', font_name=ui_v2.FONT_MONO,
                                   font_size=ui_v2.fs(7), color=ui_v2.PAPER,
                                   halign='center', valign='middle',
                                   size_hint=(None, None), size=(dp(14), dp(14)))
        self.bind(pos=self._sync, size=self._sync)

    def set_slots(self, slots, selected):
        self._slots = list(slots or [])
        self._selected = selected
        self._sync()

    def _sync(self, *args):
        self._outline_group.clear()
        self._line.points = []
        self._tag.size = (0, 0)
        self._tag_text.size = (0, 0)
        if not self._slots or self.width <= 1:
            return
        for x, y, w, h, source in self._slots:
            self._outline_group.add(Color(*ui_v2.INK_3[:3], 0.55))
            self._outline_group.add(Line(rectangle=(self.x + x * self.width,
                                                    self.y + y * self.height,
                                                    w * self.width,
                                                    h * self.height),
                                         width=dp(0.9)))
        if self._selected is None:
            return
        for x, y, w, h, source in self._slots:
            if source != self._selected:
                continue
            px = self.x + x * self.width
            py = self.y + y * self.height
            pw = w * self.width
            ph = h * self.height
            self._line.rectangle = (px, py, pw, ph)
            size = dp(15)
            self._tag.pos = (px, py + ph - size)
            self._tag.size = (size, size)
            self._tag_bg.rgba = ui_v2.RED
            self._tag_text.text = str(source + 1)
            self._tag_text.size = (size, size)
            self._tag_text.pos = (px, py + ph - size)
            self._tag_text.texture_update()


class CameraGlyph(Widget):
    """A quiet line-drawn camera body for the honest no-signal state."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        with self.canvas:
            Color(*ui_v2.MONITOR_MUTED[:3], 0.34)
            Line(width=dp(1.1))
            self._body = Line(rounded_rectangle=(0, 0, 0, 0, dp(4)))
            self._hump = Line(rounded_rectangle=(0, 0, 0, 0, dp(2)))
            self._lens_color = Color(*ui_v2.MONITOR_MUTED[:3], 0.42)
            self._lens = Line(circle=(0, 0, 1))
            self._lens2 = Line(circle=(0, 0, 1))
            self._grip = Line(points=[])
        self.bind(pos=self._sync, size=self._sync)

    def _sync(self, *args):
        w, h = self.width, self.height
        if w <= 2 or h <= 2:
            return
        cw, ch = w * 0.56, h * 0.40
        cx, cy = self.center_x, self.center_y + h * 0.02
        self._body.rounded_rectangle = (cx - cw / 2, cy - ch / 2, cw, ch, dp(5))
        self._hump.rounded_rectangle = (cx - cw * 0.18, cy + ch / 2 - dp(2),
                                        cw * 0.36, ch * 0.13, dp(2))
        self._lens.circle = (cx, cy, min(cw, ch) * 0.29)
        self._lens2.circle = (cx, cy, min(cw, ch) * 0.18)


class WorkspaceOverlay(FloatLayout):
    """Small native confirmation card."""

    def __init__(self, title, body, actions, on_close, **kwargs):
        super().__init__(**kwargs)
        self.on_close = on_close
        with self.canvas.before:
            Color(0, 0, 0, 0.72)
            self._bg = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._sync, size=self._sync)
        card = BoxLayout(orientation='vertical', size_hint=(0.64, 0.42),
                         pos_hint={'center_x': 0.5, 'center_y': 0.5},
                         padding=dp(18), spacing=dp(10))
        with card.canvas.before:
            Color(*PANEL)
            self._card = Rectangle(pos=card.pos, size=card.size)
        card.bind(pos=self._sync_card, size=self._sync_card)
        card.add_widget(_label(title, height=dp(30), size=(1, None), bold=True,
                               color=ACCENT, font_size=ui_v2.fs(17)))
        card.add_widget(_label(body, height=dp(70), size=(1, None), color=TEXT,
                               font_size=ui_v2.fs(13)))
        row = BoxLayout(size_hint=(1, None), height=dp(40), spacing=dp(8))
        for label, callback, color in actions:
            row.add_widget(_button(label, callback, color=color or SECONDARY, width=dp(150),
                                   size_hint=(1, 1)))
        card.add_widget(row)
        self.add_widget(card)

    def _sync(self, *args):
        self._bg.pos = self.pos
        self._bg.size = self.size

    def _sync_card(self, instance, *args):
        self._card.pos = instance.pos
        self._card.size = instance.size

    def close(self):
        self.on_close(self)

    def on_touch_down(self, touch):
        super().on_touch_down(touch)
        return True

    def on_touch_move(self, touch):
        super().on_touch_move(touch)
        return True

    def on_touch_up(self, touch):
        super().on_touch_up(touch)
        return True


class CaptureWorkspaceView(BoxLayout):
    def __init__(self, workspace, **kwargs):
        super().__init__(orientation='vertical', spacing=dp(8), padding=dp(10), **kwargs)
        self.workspace = workspace
        self.app = workspace.app
        self._overlay = None
        self._last_snapshot = {}
        self._events = []
        self._frames = []
        self._syncing = False
        self._build()
        self.bind(size=self._layout_proof)
        self._layout_proof()
        self._clock_interval = 0.5
        self._clock = Clock.schedule_interval(self._refresh, self._clock_interval)

    # -- construction ------------------------------------------------------
    def _build(self):
        self.padding = dp(12)
        self.spacing = dp(10)
        self._build_job_strip()
        from libs.workspace_dock import DockPanel, DockWorkspace
        monitor_host = BoxLayout(orientation='vertical', size_hint=(1, 1))
        rail_host = BoxLayout(orientation='vertical', size_hint=(1, 1))
        self._build_monitor(monitor_host)
        self._build_rail(rail_host)
        self.dock = DockWorkspace(
            'capture',
            [
                DockPanel('stage', 'Live Monitor', monitor_host),
                DockPanel('rail', 'Session Rail', rail_host),
            ],
            default_ratio=0.66,
        )
        self.add_widget(self.dock)

    def _build_job_strip(self):
        large = ui_v2.FONT_SCALE > 1.2
        job_height = dp(64)
        caption_height = dp(18)
        field_height = 34
        field_font = 13
        job = BoxLayout(size_hint=(1, None), height=job_height, spacing=dp(16),
                        padding=(dp(14), 0))
        with job.canvas.before:
            Color(*ui_v2.PAPER_2)
            self._job_bg = Rectangle(pos=job.pos, size=job.size)
            Color(*ui_v2.RULE)
            self._job_rule = Rectangle(pos=job.pos, size=(job.width, dp(1)))
        job.bind(pos=self._sync_rect(self._job_bg), size=self._sync_rect(self._job_bg))
        job.bind(pos=self._sync_rect(self._job_rule, height=dp(1)),
                 size=self._sync_rect(self._job_rule, height=dp(1)))

        self.event_spinner = Spinner(text='No events', values=[], size_hint=(1, None))
        self.event_spinner.bind(text=self._on_event_changed)
        self.frame_spinner = Spinner(text='No frames', values=[], size_hint=(1, None))
        self.frame_spinner.bind(text=self._on_frame_changed)
        self.mode_spinner = Spinner(text='Automatic sequence', values=[
            'Automatic sequence', 'One photo at a time'], size_hint=(1, None))
        self.mode_spinner.bind(text=self._on_mode_changed)
        fields = (('Event', self.event_spinner),
                  ('Frame', self.frame_spinner),
                  ('Capture mode', self.mode_spinner))
        self.job_columns = []
        self.job_field_rows = []
        for caption, widget in fields:
            column = BoxLayout(orientation='vertical', spacing=dp(2),
                               size_hint=(1, 1))
            caption_label = _label(caption, height=caption_height, size=(1, None),
                                   color=ui_v2.INK_2, font=ui_v2.FONT_BODY,
                                   font_size=ui_v2.fs(10.5))
            column.add_widget(caption_label)
            ui_v2.style_spinner(widget, height=field_height, font_size=field_font)
            column.add_widget(widget)
            column.add_widget(Widget(size_hint=(1, 1)))
            self.job_columns.append(column)
            self.job_field_rows.append((caption_label, widget))
            job.add_widget(column)

        session = BoxLayout(orientation='vertical', size_hint=(None, 1), width=dp(120),
                            spacing=dp(1))
        session.add_widget(_label('SESSION', height=caption_height, size=(1, None),
                                  color=ui_v2.INK_3, font=ui_v2.FONT_MONO,
                                  font_size=ui_v2.fs(10.5), halign='right'))
        self.session_marker = _label('NEW', height=dp(30), size=(1, None),
                                     color=ui_v2.INK, font=ui_v2.FONT_MONO_STRONG,
                                     font_size=ui_v2.fs(13), halign='right')
        session.add_widget(self.session_marker)
        session.add_widget(Widget(size_hint=(1, 1)))
        session.opacity = 0
        self.add_widget(job)

    def _build_monitor(self, body):
        column = BoxLayout(orientation='vertical', spacing=dp(7), size_hint=(1, 1))
        monitor = BoxLayout(orientation='vertical', size_hint=(1, 1), spacing=0)
        with monitor.canvas.before:
            Color(*ui_v2.MONITOR)
            self._monitor_bg = Rectangle(pos=monitor.pos, size=monitor.size)
        monitor.bind(pos=self._sync_rect(self._monitor_bg),
                     size=self._sync_rect(self._monitor_bg))
        self.preview_area = FloatLayout(size_hint=(1, 1))
        self.camera = FillCamera(
            app=self.app,
            fps=getattr(getattr(self.app, 'devices', None), 'get_preview_fps',
                        lambda: 30)() if getattr(self.app, 'devices', None) else 30,
            blur=getattr(self.app, 'BLUR_CAMERA', False),
            blur_refresh_frames=getattr(self.app, 'PREVIEW_BLUR_REFRESH_FRAMES', 1),
            fit_mode='contain', pos_hint={'center_x': 0.5, 'center_y': 0.5})
        self.preview_area.add_widget(self.camera)
        try:
            self.camera.start()
        except Exception:
            pass
        self.camera_glyph = CameraGlyph(opacity=0.85,
                                        size_hint=(0.62, 0.62),
                                        pos_hint={'center_x': 0.5, 'center_y': 0.5})
        self.preview_area.add_widget(self.camera_glyph)
        self.review_image = Image(fit_mode='contain', opacity=0,
                                  pos_hint={'x': 0, 'y': 0})
        self.preview_area.add_widget(self.review_image)
        self.preview_placeholder = _label(
            'Camera unavailable\nOpen Camera setup to connect your camera.',
            height=dp(64), size=(1, 1), color=ui_v2.MONITOR_MUTED, halign='center',
            font=ui_v2.FONT_BODY, font_size=ui_v2.fs(12))
        self.preview_placeholder.pos_hint = {'x': 0, 'y': 0}
        self.preview_area.add_widget(self.preview_placeholder)
        self.dim = Widget(size_hint=(1, 1), opacity=0,
                          pos_hint={'x': 0, 'y': 0})
        with self.dim.canvas.before:
            Color(0, 0, 0, 0.42)
            self._dim_rect = Rectangle(pos=self.dim.pos, size=self.dim.size)
        self.dim.bind(pos=self._sync_rect(self._dim_rect),
                      size=self._sync_rect(self._dim_rect))
        self.preview_area.add_widget(self.dim)
        self.overlay_label = _label('', height=dp(170), size=(1, None),
                                    color=ui_v2.MONITOR_INK, halign='center',
                                    font=ui_v2.FONT_DISPLAY_BOLD, font_size=ui_v2.fs(42),
                                    markup=True)
        self.overlay_label.pos_hint = {'center_x': 0.5, 'center_y': 0.5}
        self.overlay_label.opacity = 0
        self.preview_area.add_widget(self.overlay_label)

        top = BoxLayout(size_hint=(1, None), height=dp(28), padding=(dp(10), 0),
                        spacing=dp(8), pos_hint={'x': 0, 'top': 1})
        with top.canvas.before:
            Color(0.04, 0.04, 0.035, 0.86)
            self._top_bg = Rectangle(pos=top.pos, size=top.size)
        top.bind(pos=self._sync_rect(self._top_bg), size=self._sync_rect(self._top_bg))
        self.monitor_state = _label('Live view', height=dp(24), size=(1, 1),
                                    color=ui_v2.GREEN, font=ui_v2.FONT_STRONG,
                                    font_size=ui_v2.fs(13))
        self.monitor_camera = _label('', height=dp(24), size=(1, 1),
                                     color=ui_v2.MONITOR_MUTED, font=ui_v2.FONT_BODY,
                                     font_size=ui_v2.fs(12))
        self.monitor_camera.shorten = True
        self.monitor_camera.shorten_from = 'right'
        self.monitor_camera.max_lines = 1
        top.add_widget(self.monitor_state)
        top.add_widget(self.monitor_camera)
        self.monitor_count = _label('', height=dp(24), size=(dp(48), 1),
                                    color=ui_v2.MONITOR_INK, font=ui_v2.FONT_MONO,
                                    font_size=ui_v2.fs(11), halign='right')
        self.monitor_count.opacity = 0
        self.preview_area.add_widget(top)
        monitor.add_widget(self.preview_area)

        self.monitor_banner = BoxLayout(size_hint=(1, None), height=0,
                                        padding=(dp(10), 0), spacing=dp(8))
        with self.monitor_banner.canvas.before:
            Color(*BAD)
            self._banner_bg = Rectangle(pos=self.monitor_banner.pos,
                                        size=self.monitor_banner.size)
        self.monitor_banner.bind(pos=self._sync_rect(self._banner_bg),
                                 size=self._sync_rect(self._banner_bg))
        self.banner_label = _label('', height=dp(28), size=(1, 1),
                                   color=ui_v2.PAPER, font=ui_v2.FONT_MONO,
                                   font_size=ui_v2.fs(11))
        self.banner_label.shorten = True
        self.banner_label.shorten_from = 'right'
        self.monitor_banner.add_widget(self.banner_label)
        monitor.add_widget(self.monitor_banner)

        bar_height = dp(38) if ui_v2.FONT_SCALE > 1.2 else dp(30)
        bar = BoxLayout(size_hint=(1, None), height=bar_height, padding=(dp(10), 0),
                        spacing=dp(8))
        with bar.canvas.before:
            Color(*ui_v2.MONITOR)
            self._bar_bg = Rectangle(pos=bar.pos, size=bar.size)
        bar.bind(pos=self._sync_rect(self._bar_bg), size=self._sync_rect(self._bar_bg))
        self.preview_caption = _label('Live camera preview', height=dp(26), size=(1, 1),
                                      color=ui_v2.MONITOR_MUTED, font=ui_v2.FONT_MONO,
                                      font_size=ui_v2.fs(11.5))
        self.preview_caption.shorten = True
        self.preview_caption.shorten_from = 'right'
        bar.add_widget(self.preview_caption)
        self.live_button = ui_v2.PaperButton(
            'Show live preview', size_hint=(None, None), size=(dp(146), dp(28)),
            fill=(1, 1, 1, 0.10), line=ui_v2.TRANSPARENT,
            color=ui_v2.MONITOR_INK, font=ui_v2.FONT_BODY, font_size=11.5)
        self.live_button.bind(on_release=lambda *_: self._show_live())
        bar.add_widget(self.live_button)
        camera_button = ui_v2.PaperButton(
            'Camera setup', size_hint=(None, None), size=(dp(124), dp(28)),
            fill=(1, 1, 1, 0.10), line=ui_v2.TRANSPARENT,
            color=ui_v2.MONITOR_INK, font=ui_v2.FONT_BODY, font_size=11.5)
        camera_button.bind(on_release=lambda *_: self.workspace.show_page('camera'))
        bar.add_widget(camera_button)
        monitor.add_widget(bar)
        column.add_widget(monitor)

        takes = BoxLayout(orientation='vertical', size_hint=(1, None), height=dp(114),
                          spacing=dp(5), padding=(dp(10), dp(6), dp(10), dp(6)))
        with takes.canvas.before:
            Color(*ui_v2.BG_PANEL)
            self._takes_bg = Rectangle(pos=takes.pos, size=takes.size)
        takes.bind(pos=self._sync_rect(self._takes_bg), size=self._sync_rect(self._takes_bg))
        head = BoxLayout(size_hint=(1, None), height=dp(18), spacing=dp(6))
        takes_kicker = _label('Photos', height=dp(16), size=(dp(48), 1),
                              color=ui_v2.INK_2, font=ui_v2.FONT_STRONG,
                              font_size=ui_v2.fs(11))
        head.add_widget(takes_kicker)
        self.takes_count = _label('0 / 3', height=dp(16), size=(dp(64), 1),
                                  color=ui_v2.INK, font=ui_v2.FONT_MONO_STRONG,
                                  font_size=ui_v2.fs(11.5))
        self.takes_count.opacity = 0
        takes_hint = _label('Click a take to review · R retake', height=dp(16),
                            size=(1, 1), color=ui_v2.INK_3,
                            font=ui_v2.FONT_BODY, font_size=ui_v2.fs(10.5),
                            halign='right')
        head.add_widget(takes_hint)
        takes.add_widget(head)
        self.thumbs_scroll = ScrollView(size_hint=(1, 1), do_scroll_x=True,
                                        do_scroll_y=False, bar_width=dp(3))
        self.thumbs_grid = BoxLayout(size_hint=(None, 1), width=0, spacing=dp(10))
        self.thumbs_grid.bind(minimum_width=self.thumbs_grid.setter('width'))
        self.thumb_tiles = []
        self._thumb_selected = None
        self.thumbs_scroll.add_widget(self.thumbs_grid)
        takes.add_widget(self.thumbs_scroll)
        column.add_widget(takes)
        body.add_widget(column)

    def _build_rail(self, body):
        side = BoxLayout(orientation='vertical', size_hint=(1, 1),
                         spacing=dp(0))
        session_box = BoxLayout(orientation='vertical', spacing=dp(5), padding=dp(12))
        with session_box.canvas.before:
            Color(*ui_v2.PAPER_2)
            self._session_bg = Rectangle(pos=session_box.pos, size=session_box.size)
            Color(*ui_v2.RULE)
            self._session_rule = Rectangle(pos=session_box.pos, size=(session_box.width, dp(1)))
        session_box.bind(pos=self._sync_rect(self._session_bg),
                         size=self._sync_rect(self._session_bg))
        session_box.bind(pos=self._sync_rect(self._session_rule, height=dp(1)),
                         size=self._sync_rect(self._session_rule, height=dp(1)))

        header = BoxLayout(size_hint=(1, None), height=dp(22), spacing=dp(6))
        heading = _label('Current session', height=dp(20), size=(1, 1),
                         color=ui_v2.INK, font=ui_v2.FONT_DISPLAY_STRONG,
                         font_size=16)
        heading.shorten = True
        header.add_widget(heading)
        self.count_label = _label('0 / 0', height=dp(20), size=(None, 1),
                                  color=ui_v2.INK_2, font=ui_v2.FONT_MONO,
                                  font_size=ui_v2.fs(11), halign='right')
        self.count_label.width = dp(46)
        header.add_widget(self.count_label)
        self.rail_header = header
        session_box.add_widget(header)

        counter = BoxLayout(size_hint=(1, None), height=dp(64), spacing=dp(8))
        self.count_big = _label('0', height=dp(64), size=(None, 1),
                                color=ui_v2.INK, font=ui_v2.FONT_DISPLAY_BOLD,
                                font_size=ui_v2.fs(44))
        self.count_big.width = dp(48)
        counter.add_widget(self.count_big)
        self.count_meta = _label('/ 3 taken', height=dp(64), size=(1, 1),
                                 color=ui_v2.INK_3, font=ui_v2.FONT_MONO,
                                 font_size=ui_v2.fs(11))
        self.count_meta.valign = 'middle'
        counter.add_widget(self.count_meta)
        self.rail_count_row = counter
        counter.opacity = 0

        self.proof_wrap = FloatLayout(size_hint=(1, None), height=dp(205))
        with self.proof_wrap.canvas.before:
            Color(*ui_v2.BG_CANVAS)
            self._proof_bg = RoundedRectangle(pos=self.proof_wrap.pos, size=self.proof_wrap.size, radius=[dp(8)])
        self.proof_wrap.bind(
            pos=lambda inst, *_: setattr(self._proof_bg, 'pos', inst.pos),
            size=lambda inst, *_: setattr(self._proof_bg, 'size', inst.size))
        self.proof_image = Image(size_hint=(None, None), fit_mode='contain',
                                 allow_stretch=True, keep_ratio=True,
                                 pos_hint={'center_x': 0.5, 'center_y': 0.5})
        self.proof_overlay = ProofOverlay(size_hint=(None, None))
        self.proof_wrap.add_widget(self.proof_image)
        self.proof_wrap.add_widget(self.proof_overlay)
        self.proof_wrap.bind(pos=self._position_proof, size=self._position_proof)
        self.proof_image.bind(texture=self._layout_proof)
        session_box.add_widget(self.proof_wrap)

        self.proof_title = _label('Frame', height=dp(21), size=(1, None),
                                  color=ui_v2.INK, font=ui_v2.FONT_STRONG,
                                  font_size=ui_v2.fs(12))
        self.proof_title.shorten = True
        self.proof_title.shorten_from = 'right'
        self.proof_title.max_lines = 1
        session_box.add_widget(self.proof_title)
        self.proof_detail = _label('', height=dp(17), size=(1, None),
                                   color=ui_v2.INK_3, font=ui_v2.FONT_MONO,
                                   font_size=ui_v2.fs(11))
        session_box.add_widget(self.proof_detail)
        self.edit_frame_button = ui_v2.PaperButton(
            'Edit frame', size_hint=(1, None), height=dp(21),
            fill=ui_v2.TRANSPARENT, line=ui_v2.TRANSPARENT,
            color=ui_v2.INK_2, font=ui_v2.FONT_MONO, font_size=11,
            halign='left')
        self.edit_frame_button.bind(on_release=self._edit_frame)
        session_box.add_widget(self.edit_frame_button)
        session_box.add_widget(Widget(size_hint=(1, 1)))

        self.primary_button = _button('Start sequence', self._primary,
                                      color=ui_v2.RED, width=dp(280),
                                      height=dp(48), size_hint=(1, None),
                                      font_size=15)
        session_box.add_widget(self.primary_button)
        self.rail_primary = self.primary_button
        self.retake_button = _button('Retake selected photo', self._retake,
                                     color=ui_v2.PAPER_2, width=dp(280),
                                     height=dp(34), size_hint=(1, None),
                                     font_size=13, outline=True)
        session_box.add_widget(self.retake_button)
        self.note_label = _label('', height=dp(36), size=(1, None),
                                 color=ui_v2.INK_2, font=ui_v2.FONT_BODY,
                                 font_size=ui_v2.fs(13))
        self.note_label.valign = 'top'
        session_box.add_widget(self.note_label)
        self.notice_scroll = ScrollView(size_hint=(1, None), height=0,
                                        do_scroll_x=False, bar_width=dp(3))
        self.notice_label = Label(text='', size_hint=(1, None), color=ui_v2.RED,
                                  font_name=ui_v2.FONT_BODY, font_size=ui_v2.fs(11),
                                  markup=True, halign='left', valign='top',
                                  padding=(0, dp(2)))
        self.notice_label.bind(
            width=lambda label, width: setattr(label, 'text_size', (max(1, width), None)),
            texture_size=lambda label, size: setattr(label, 'height', max(1, size[1])),
            text=lambda label, value: setattr(self.notice_scroll, 'height',
                                              dp(56) if value else 0))
        self.notice_scroll.add_widget(self.notice_label)
        session_box.add_widget(self.notice_scroll)
        self.cancel_button = ui_v2.PaperButton(
            'Cancel session  ·  Esc', size_hint=(1, None), height=dp(24),
            fill=ui_v2.TRANSPARENT, line=ui_v2.TRANSPARENT,
            color=ui_v2.INK_2, font=ui_v2.FONT_BODY, font_size=12)
        self.cancel_button.bind(on_release=self._cancel)
        session_box.add_widget(self.cancel_button)
        # BoxLayout anchors fixed children at the bottom; this spacer keeps the
        # session content top-aligned while absorbing spare height.
        side.add_widget(session_box)
        self._session_box = session_box
        self._side = side
        body.add_widget(side)
    @staticmethod
    def _sync_rect(rect, height=None):
        def sync(instance, *args):
            rect.pos = instance.pos
            rect.size = (instance.width, instance.height if height is None else height)
        return sync

    def _layout_proof(self, *args):
        compact = bool(self.width and self.width < dp(1120))
        if getattr(self, '_session_box', None) is not None:
            self._session_box.spacing = dp(3 if compact else 6)
        proof_height = dp(214 if compact else 280)
        if getattr(self, '_notice_open', False):
            proof_height -= dp(56)
        if getattr(self, 'proof_wrap', None) is not None:
            self.proof_wrap.height = proof_height
            texture = self.proof_image.texture
            aspect = texture.width / texture.height if texture and texture.height else 1080.0 / 1920.0
            height = min(proof_height, max(dp(1), self.proof_wrap.width) / aspect)
            width = height * aspect
            self.proof_image.size = (width, height)
            self._position_proof(width, proof_height)

    def _position_proof(self, *args):
        if getattr(self, 'proof_wrap', None) is None:
            return
        width = self.proof_image.width
        height = self.proof_image.height
        self.proof_overlay.size = (width, height)
        self.proof_overlay.pos = (self.proof_wrap.center_x - width / 2.0,
                                  self.proof_wrap.center_y - height / 2.0)

    # -- lifecycle/options -------------------------------------------------
    def on_entry(self):
        self._refresh_options()
        self._refresh()
        if hasattr(self.app, 'get_operator_capture_mode'):
            mode = self.app.get_operator_capture_mode()
            self.mode_spinner.text = ('Automatic sequence' if mode == 'auto'
                                      else 'One photo at a time')

    def _refresh_options(self):
        self._syncing = True
        try:
            events = []
            if getattr(self.app, 'event_store', None) is not None:
                try:
                    events = self.app.event_store.list_events()
                except Exception:
                    events = []
            self._events = events
            self.event_spinner.values = [event.get('name') or event.get('id')
                                         for event in events]
            active = getattr(self.app, 'active_event', None) or {}
            active_id = active.get('id')
            selected = next((event for event in events if event.get('id') == active_id), None)
            selected_event_id = None
            if selected is not None:
                self.event_spinner.text = selected.get('name') or selected.get('id')
                self.app._operator_selected_event_id = selected.get('id')
                selected_event_id = selected.get('id')
            elif events:
                self.event_spinner.text = events[0].get('name') or events[0].get('id')
                self.app._operator_selected_event_id = events[0].get('id')
                selected_event_id = events[0].get('id')
            else:
                self.event_spinner.text = 'No events'
            self._selected_event_id = selected_event_id
            previous = self._current_frame_index()
            previous_filename = (self._frames[previous].get_filename()
                                 if 0 <= previous < len(self._frames) else None)
            self._frames = list(getattr(self.app, 'print_formats', []) or [])
            getter = getattr(self.app, 'get_available_format_indices', None)
            indices = list(getter()) if callable(getter) else list(range(len(self._frames)))
            indices = [i for i in indices if 0 <= i < len(self._frames)]
            names = [self._frame_name(self._frames[i]) for i in indices]
            # Labels may collide; the identity used for capture remains the app index.
            labels = [f'{name} ({self._frames[i].get_filename()})' if names.count(name) > 1
                      else name for name, i in zip(names, indices)]
            self._frame_indices = dict(zip(labels, indices))
            names = labels
            self.frame_spinner.values = names
            if names:
                saved_filename = None
                loader = getattr(self.app, 'get_operator_frame_selection', None)
                if callable(loader):
                    try:
                        saved_filename = loader(selected_event_id)
                    except Exception:
                        saved_filename = None
                # 1) Remembered frame for this event, 2) the frame already shown,
                # 3) the event's first assigned frame (names[0]).
                restored = None
                for filename in (saved_filename, previous_filename):
                    if not filename:
                        continue
                    restored = next((label for label, i in self._frame_indices.items()
                                     if self._frames[i].get_filename() == filename), None)
                    if restored:
                        break
                self.frame_spinner.text = restored or names[0]
            else:
                self.frame_spinner.text = 'No frames'
        finally:
            self._syncing = False
        self._refresh_frame_detail()

    @staticmethod
    def _frame_name(template):
        getter = getattr(template, 'get_name', None)
        try:
            name = getter() if callable(getter) else None
        except Exception:
            name = None
        value = str(name or os.path.basename(str(template.get_filename())))
        for suffix in ('.json', ' (built-in)', ' (background)'):
            if value.endswith(suffix):
                value = value[:-len(suffix)]
        return value

    def _current_frame_index(self):
        return getattr(self, '_frame_indices', {}).get(self.frame_spinner.text, -1)

    def _current_event(self):
        text = self.event_spinner.text
        for event in self._events:
            if (event.get('name') or event.get('id')) == text:
                return event
        return None

    def _refresh_frame_detail(self):
        index = self._current_frame_index()
        if index < 0:
            self.proof_title.text = 'No frame selected'
            self.proof_detail.text = ''
            self.proof_image.source = ''
            return
        template = self._frames[index]
        try:
            captures = int(template.get_capture_count())
        except Exception:
            captures = 0
        try:
            placements = len(template.get_slot_sources())
        except Exception:
            placements = captures
        name = self._frame_name(template)
        if len(name) > 26:
            name = name[:23] + '…'
        self.proof_title.text = name
        self.proof_detail.text = f'{captures} photos · {placements} placements'

    def _on_event_changed(self, spinner, text):
        if self._syncing or not text or text == 'No events':
            return
        snapshot = self._snapshot()
        if snapshot.get('busy') or self._session_unfinished():
            self._revert_selection()
            return
        event = self._current_event()
        if event is None:
            return
        try:
            self.app.operator_select_event(event.get('id'))
            self.app._operator_selected_event_id = event.get('id')
        except Exception as exc:
            self._set_notice(f'Could not select event: {exc}', error=True)
            self._revert_selection()
            return
        self._refresh_options()

    def _on_frame_changed(self, spinner, text):
        if self._syncing:
            return
        if self._snapshot().get('busy') or self._session_unfinished():
            self._revert_selection()
            return
        self._refresh_frame_detail()
        index = self._current_frame_index()
        if 0 <= index < len(self._frames):
            saver = getattr(self.app, 'set_operator_frame_selection', None)
            if callable(saver):
                try:
                    saver(self._frames[index].get_filename(),
                          getattr(self, '_selected_event_id', None))
                except Exception as exc:
                    Logger.warning('CaptureWorkspaceView: could not save frame selection: %s', exc)

    def _on_mode_changed(self, spinner, text):
        if self._syncing:
            return
        mode = 'auto' if text == 'Automatic sequence' else 'manual'
        controller = self.workspace.controller
        if controller is not None and not self._session_unfinished():
            controller.set_mode(mode)
        try:
            self.app.set_operator_capture_mode(mode)
        except Exception as exc:
            Logger.warning('CaptureWorkspaceView: could not save capture mode: %s', exc)

    def _revert_selection(self):
        self._refresh_options()

    # -- controller/state --------------------------------------------------
    def _snapshot(self):
        controller = self.workspace.controller
        if controller is None:
            return {}
        try:
            snapshot = controller.snapshot() or {}
        except Exception as exc:
            self._set_notice(f'Capture state unavailable: {exc}', error=True)
            return {}
        self._last_snapshot = snapshot
        return snapshot

    def _session_unfinished(self):
        snapshot = self._snapshot()
        phase = snapshot.get('phase')
        return phase not in (None, 'idle') or bool(snapshot.get('saved_session_id') is None and
                                                    any(snapshot.get('taken') or []))

    def _refresh(self, *args):
        snapshot = self._snapshot()
        if not snapshot:
            return
        self._refresh_options_if_needed(snapshot)
        camera = {}
        try:
            camera = self.app.get_camera_status() or {}
        except Exception as exc:
            camera = {'available': False, 'message': str(exc)}
        camera_ready = bool(camera.get('available'))
        connecting = bool(camera.get('connecting')) or camera.get('state') == 'connecting'
        model = camera.get('model') or camera.get('name') or 'Selected camera'
        backend = camera.get('backend') or ''
        if connecting:
            self.preview_placeholder.text = f'Connecting to\n{model}…'
            self.preview_placeholder.color = ui_v2.AMBER
            self.preview_placeholder.opacity = 1
            self.preview_caption.text = 'Connecting to the selected camera…'
        elif camera_ready:
            self.preview_placeholder.opacity = 0
            self.preview_caption.text = 'Live camera preview'
        else:
            detail = str(camera.get('message') or '').strip()
            if len(detail) > 120:
                detail = detail[:117] + '…'
            self.preview_placeholder.text = ('Camera unavailable\nOpen Camera setup to connect your camera.'
                                             + (f'\n{detail}' if detail else ''))
            self.preview_placeholder.color = ui_v2.MONITOR_MUTED
            self.preview_placeholder.opacity = 1
            self.preview_caption.text = 'Camera unavailable'
        self.monitor_camera.text = model or 'Camera'
        try:
            self.workspace._refresh_shell_camera(camera)
        except Exception as exc:
            Logger.debug('CaptureWorkspaceView: shell camera refresh failed: %s', exc)

        required = int(snapshot.get('required_captures') or 0)
        if required <= 0 and not snapshot.get('saved_session_id'):
            required = self._frame_required_captures()
        taken = list(snapshot.get('taken') or [])
        selection = list(snapshot.get('source_selection') or [])
        raw_selected = snapshot.get('selected_source')
        selected = raw_selected
        if selected is None or selected < 0:
            selected = 0
        taken_count = sum(1 for flag in taken if flag)
        self.count_label.text = f'{taken_count} / {required}'
        self.count_big.text = str(taken_count)
        self.count_meta.text = f'/ {required} taken'
        self.takes_count.text = f'{taken_count} / {required}'
        saved_id = str(snapshot.get('saved_session_id') or '')
        active = getattr(self.workspace.controller, 'session', None)
        active_id = str(getattr(active, 'id', '') or '') if active is not None else ''
        marker = saved_id or active_id
        self.session_marker.text = marker[-4:].upper() if marker else 'NEW'
        self._sync_tiles(required, taken, selection, raw_selected)
        self.retake_button.disabled = not snapshot.get('can_retake')
        self.primary_button.disabled = not self._primary_enabled(snapshot, camera_ready)
        self.cancel_button.disabled = not snapshot.get('can_cancel')
        self.primary_button.text = self._primary_text(snapshot)
        phase = snapshot.get('phase')
        busy = phase in ('countdown', 'capturing', 'saving')
        desired_interval = 0.12 if (busy or phase == 'cancelling' or connecting) else 0.5
        if getattr(self, '_clock', None) is not None and desired_interval != getattr(self, '_clock_interval', None):
            self._clock.cancel()
            self._clock_interval = desired_interval
            self._clock = Clock.schedule_interval(self._refresh, desired_interval)
        countdown = snapshot.get('countdown')
        if phase == 'save_error':
            self.monitor_state.text = 'Save failed'
            self.monitor_state.color = BAD
        elif phase == 'countdown':
            self.monitor_state.text = 'Capturing'
            self.monitor_state.color = ui_v2.RED
        elif phase == 'saving':
            self.monitor_state.text = 'Saving'
            self.monitor_state.color = ui_v2.RED
        elif camera_ready:
            self.monitor_state.text = 'Live view'
            self.monitor_state.color = ui_v2.GREEN
        else:
            self.monitor_state.text = 'No signal'
            self.monitor_state.color = BAD
        self.monitor_count.text = f'{taken_count} / {required}'
        error_text = ''
        if phase == 'save_error':
            error_text = str(snapshot.get('save_error') or snapshot.get('error') or
                             'The framed collage could not be written. Your photos are intact.')
        elif snapshot.get('error'):
            error_text = str(snapshot.get('error'))
        if phase == 'save_error':
            self.banner_label.text = 'Save failed · Your photos are intact. Retry saving this session.'
            self.monitor_banner.height = dp(30)
        elif error_text:
            self.banner_label.text = f'Capture paused · {error_text}'
            self.monitor_banner.height = dp(30)
        else:
            self.monitor_banner.height = 0

        if phase == 'countdown' and countdown is not None:
            self.overlay_label.text = (f'Retaking\n[size=92]{countdown}[/size]' if snapshot.get('retaking')
                                       else f'Photo {selected + 1}\n[size=92]{countdown}[/size]')
            self.overlay_label.opacity = 1
            self.dim.opacity = 1
            self.review_image.opacity = 0
            self.camera.opacity = 1 if camera_ready else 0
            self.camera_glyph.opacity = 0 if camera_ready else 0.85
            self.preview_caption.text = f'Capturing · Photo {selected + 1}'
            self.live_button.opacity = 0
        elif busy:
            self.overlay_label.text = 'Saving…' if phase == 'saving' else 'Hold still'
            self.overlay_label.opacity = 1
            self.dim.opacity = 1
            self.review_image.opacity = 0
            self.camera.opacity = 0
            self.camera_glyph.opacity = 0
            self.preview_caption.text = 'Saving the framed collage…' if phase == 'saving' else f'Capturing · Photo {selected + 1}'
            self.live_button.opacity = 0
        else:
            self.overlay_label.opacity = 0
            self.dim.opacity = 0
            selected_path = snapshot.get('selected_path')
            if selected_path and os.path.isfile(selected_path):
                self.review_image.source = selected_path
                self.review_image.opacity = 1
                self.camera.opacity = 0
                self.camera_glyph.opacity = 0
                self.preview_placeholder.opacity = 0
                self.monitor_state.text = 'Review'
                self.monitor_state.color = ui_v2.MONITOR_INK
                self.preview_caption.text = f'Review · Photo {selected + 1}'
                self.live_button.opacity = 1
            else:
                self.review_image.opacity = 0
                self.camera.opacity = 1 if camera_ready else 0
                self.camera_glyph.opacity = 0 if camera_ready else 0.85
                self.preview_placeholder.opacity = 0 if camera_ready else 1
                self.preview_caption.text = 'Live camera preview' if camera_ready else 'Camera unavailable'
                self.live_button.opacity = 0

        for index, tile in enumerate(self.thumb_tiles):
            if raw_selected is not None and index == raw_selected and index < len(taken) and taken[index]:
                tile.set_status('SELECTED', ui_v2.RED)
            elif index < len(taken) and taken[index]:
                tile.set_status('SHOT', ui_v2.GREEN)
            elif phase in ('countdown', 'capturing') and index == selected:
                tile.set_status('CAPTURING', ui_v2.RED)
            else:
                tile.set_status('READY', ui_v2.INK_3)
            if phase == 'save_error' and index < len(taken) and taken[index]:
                tile.set_status('SAVE FAILED', BAD)
        self._refresh_proof(snapshot)
        note = self._note_text(snapshot, camera_ready)
        self.note_label.text = note
        error = snapshot.get('error') or snapshot.get('save_error')
        notice_text = ''
        notice_is_error = False
        if error:
            notice_text = str(error)
            notice_is_error = True
        elif phase == 'save_error':
            notice_text = 'Session could not be saved. Your photos are still here; Retry save.'
            notice_is_error = True
        elif phase == 'idle' and snapshot.get('saved_session_id'):
            notice_text = 'Saved: framed photo + camera originals.\nUse Open photos above.'
        if (notice_text, notice_is_error) != getattr(self, '_last_notice', (None, None)):
            self._last_notice = (notice_text, notice_is_error)
            self._set_notice(notice_text, error=notice_is_error)
        self._refresh_event_locks(snapshot)
        self._refresh_frame_detail()
        try:
            if phase == 'save_error':
                status = 'Save failed · photos intact · retry preserves every take'
            elif phase in ('countdown', 'capturing'):
                status = 'Capturing · hold still · Esc to cancel'
            elif phase == 'saving':
                status = 'Saving the framed collage · keep this session open'
            elif taken_count and raw_selected is not None and raw_selected < len(taken) and taken[raw_selected]:
                status = 'Review · select a take to retake, or finish the session'
            elif camera_ready:
                status = f'Ready · {required} photos · selected frame ready'
            else:
                status = 'Camera unavailable · previously captured photos stay available'
            self.workspace.status_label.text = status
        except Exception:
            pass

    def _refresh_options_if_needed(self, snapshot):
        if snapshot.get('busy'):
            return

    def _refresh_event_locks(self, snapshot):
        locked = bool(snapshot.get('busy') or self._session_unfinished())
        self.event_spinner.disabled = locked
        self.frame_spinner.disabled = locked
        self.mode_spinner.disabled = locked

    def _sync_tiles(self, required, taken, selection, selected):
        while len(self.thumb_tiles) < required:
            index = len(self.thumb_tiles)
            tile = ShotTile(index, self._select_source, size_hint=(None, 1), width=dp(132))
            self.thumb_tiles.append(tile)
            self.thumbs_grid.add_widget(tile)
        while len(self.thumb_tiles) > required:
            tile = self.thumb_tiles.pop()
            self.thumbs_grid.remove_widget(tile)
        paths = self._selection_paths()
        for index, tile in enumerate(self.thumb_tiles):
            path = paths[index] if index < len(paths) else None
            tile.set_state(path=path,
                           selected=(selected is not None and index == selected),
                           taken=bool(index < len(taken) and taken[index]))
        if (selected is not None and selected != self._thumb_selected
                and 0 <= selected < len(self.thumb_tiles)):
            tile = self.thumb_tiles[selected]
            Clock.schedule_once(lambda _dt: self.thumbs_scroll.scroll_to(
                tile, padding=dp(4), animate=False) if tile.parent is self.thumbs_grid else None, 0)
        self._thumb_selected = selected

    def _frame_required_captures(self):
        index = self._current_frame_index()
        if index < 0 or index >= len(self._frames):
            return 0
        try:
            return int(self._frames[index].get_capture_count())
        except Exception:
            return 0

    def _selection_paths(self):
        session = getattr(self.app, '_active_session', None)
        if session is None:
            return []
        try:
            return [str(path) for path in session.selection_paths()]
        except Exception:
            return []

    def _proof_placeholder(self):
        directory = Path(tempfile.gettempdir()) / 'infibooth-v2-proof'
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / 'empty-slot.png'
        if not path.is_file():
            from PIL import Image as PILImage
            PILImage.new('RGB', (900, 600), (244, 239, 227)).save(path)
        return str(path)

    @staticmethod
    def _proof_slots(template):
        document = getattr(template, '_document', None)
        if document is None:
            return []
        page = getattr(document, 'page', None)
        pw = float(getattr(page, 'width', 0) or 0)
        ph = float(getattr(page, 'height', 0) or 0)
        if pw <= 0 or ph <= 0:
            return []
        slots = []
        for layer in getattr(document, 'layers', []) or []:
            if getattr(layer, 'type', '') != 'photo':
                continue
            try:
                x = float(layer.x) / pw
                y = float(layer.y) / ph
                w = float(layer.width) / pw
                h = float(layer.height) / ph
                source = int(layer.source if layer.source is not None else 0)
            except (TypeError, ValueError, ZeroDivisionError):
                continue
            slots.append((x, 1.0 - y - h, w, h, source))
        slots.sort(key=lambda item: item[4])
        return slots

    def _refresh_proof(self, snapshot):
        index = self._current_frame_index()
        if index < 0 or index >= len(self._frames):
            self.proof_image.source = ''
            self.proof_overlay.set_slots([], None)
            return
        template = self._frames[index]
        captures = self._frame_required_captures() or 0
        session = getattr(self.app, '_active_session', None)
        if session is not None and session.layout_path() is not None:
            from libs.template_collage import TemplateCollage
            frozen_path = str(session.layout_path())
            if getattr(self, '_proof_layout_path', None) != frozen_path:
                self._proof_layout = TemplateCollage(frozen_path)
                self._proof_layout_path = frozen_path
            template = self._proof_layout
            captures = template.get_capture_count()
        paths = self._selection_paths()
        key = (getattr(template, '_template_path', template.get_filename()), tuple(paths[:captures]))
        if getattr(self, '_proof_key', None) == key and self.proof_image.source:
            selected = snapshot.get('selected_source')
            self.proof_overlay.set_slots(self._proof_slot_cache, selected)
            return
        self._proof_key = key
        placeholder = self._proof_placeholder()
        images = []
        for i in range(captures):
            candidate = paths[i] if i < len(paths) else ''
            images.append(candidate if candidate and os.path.isfile(candidate) else placeholder)
        self._proof_slot_cache = self._proof_slots(template)
        self.proof_overlay.set_slots(self._proof_slot_cache, snapshot.get('selected_source'))
        self._proof_seq = getattr(self, '_proof_seq', 0) + 1
        seq = self._proof_seq
        lock = getattr(self, '_proof_lock', None)
        if lock is None:
            lock = threading.Lock()
            self._proof_lock = lock
        with lock:
            self._proof_pending = (seq, key, template, list(images))
            if not getattr(self, '_proof_worker_running', False):
                self._proof_worker_running = True
                threading.Thread(
                    target=self._run_proof_worker,
                    name='infibooth-proof-worker',
                    daemon=True,
                ).start()

    def _run_proof_worker(self):
        from PIL import Image as PILImage
        directory = Path(tempfile.gettempdir()) / 'infibooth-v2-proof'
        directory.mkdir(parents=True, exist_ok=True)
        lock = self._proof_lock
        while True:
            with lock:
                job = getattr(self, '_proof_pending', None)
                self._proof_pending = None
                if job is None:
                    self._proof_worker_running = False
                    return
            seq, key, template, images = job
            path = None
            error = None
            try:
                output = template.assemble(images)
                path = directory / f'proof-{os.getpid()}-{seq}.png'
                PILImage.fromarray(output[:, :, ::-1]).save(path)
            except Exception as exc:
                error = exc
            Clock.schedule_once(
                lambda _dt, s=seq, k=key, t=template, p=path, e=error: self._apply_proof_result(s, k, t, p, e),
                0,
            )

    def _apply_proof_result(self, seq, key, template, path, error):
        if seq != getattr(self, '_proof_seq', 0):
            if path is not None:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            return
        prev_path = getattr(self, '_proof_last_path', None)
        if error is None and path is not None:
            self._proof_last_path = path
            self.proof_image.source = str(path)
            self.proof_image.reload()
            if prev_path is not None and prev_path != path:
                try:
                    prev_path.unlink(missing_ok=True)
                except OSError:
                    pass
        else:
            self._proof_key = None
            Logger.warning('CaptureWorkspaceView: proof render failed: %s', error)
        self._proof_slot_cache = self._proof_slots(template)
        snapshot = getattr(self, '_last_snapshot', None) or {}
        self.proof_overlay.set_slots(self._proof_slot_cache, snapshot.get('selected_source'))

    @staticmethod
    def _all_taken(snapshot):
        taken = snapshot.get('taken') or []
        required = int(snapshot.get('required_captures') or 0)
        return required > 0 and len(taken) >= required and all(taken)

    def _primary_enabled(self, snapshot, camera_ready):
        phase = snapshot.get('phase')
        if phase in ('countdown', 'capturing', 'saving', 'cancelling'):
            return False
        if phase == 'save_error':
            return bool(snapshot.get('can_retry'))
        if self._all_taken(snapshot):
            return bool(snapshot.get('can_finish'))
        if phase in (None, 'idle'):
            index = self._current_frame_index()
            return bool(camera_ready and index >= 0 and self.app.layout_capture_ready(index))
        return camera_ready and bool(snapshot.get('can_capture') or snapshot.get('can_start'))

    def _primary_text(self, snapshot):
        phase = snapshot.get('phase')
        if phase == 'saving':
            return 'Saving…'
        if phase == 'save_error':
            return 'Retry save'
        if self._all_taken(snapshot):
            return 'Finish & next'
        mode = snapshot.get('mode') or 'auto'
        if phase in ('idle', None):
            return 'Start sequence' if mode == 'auto' else 'Capture first photo'
        return 'Capture next'

    def _note_text(self, snapshot, camera_ready):
        phase = snapshot.get('phase')
        if phase == 'saving':
            return 'Keep this session open until saving finishes.'
        if phase == 'save_error':
            return 'Your captured photos are intact. Retry save; no recapture needed.'
        if self._all_taken(snapshot):
            return 'Select a photo to retake, or finish and prepare the next session.'
        if not camera_ready:
            return 'Connect your camera to start. Previously captured photos stay available.'
        if phase in ('countdown', 'capturing'):
            return 'Settings are locked while capturing.'
        mode = snapshot.get('mode') or 'auto'
        required = int(snapshot.get('required_captures') or 0) or self._frame_required_captures()
        if mode == 'auto':
            return f'One press takes {required} photos with countdowns. Review afterwards.'
        return 'Trigger each photo when everyone is ready. A countdown runs before each capture.'

    def _select_source(self, index):
        controller = self.workspace.controller
        if controller is None:
            return
        try:
            controller.select_source(index)
        except Exception:
            pass
        self._refresh()

    def _retake(self, *_args):
        snapshot = self._snapshot()
        selected = snapshot.get('selected_source')
        controller = self.workspace.controller
        if controller is None:
            return
        try:
            controller.retake(selected)
        except Exception as exc:
            self._set_notice(f'Retake unavailable: {exc}', error=True)

    def _primary(self, *args):
        try:
            self._primary_command()
        except Exception as exc:
            self._set_notice(f'Action unavailable: {exc}', error=True)
        self._refresh()

    def _primary_command(self):
        snapshot = self._snapshot()
        controller = self.workspace.controller
        if controller is None:
            self._set_notice('Capture controller unavailable.', error=True)
            return
        phase = snapshot.get('phase')
        if phase == 'save_error':
            controller.retry_save()
            return
        if self._all_taken(snapshot):
            controller.finish()
            return
        if phase in ('idle', None):
            index = self._current_frame_index()
            if index < 0:
                self._set_notice('Select a frame before starting a session.', error=True)
                return
            if not self.app.layout_capture_ready(index):
                self._set_notice('This frame is not ready for capture. Add a visible photo placement first.', error=True)
                return
            mode = 'auto' if self.mode_spinner.text == 'Automatic sequence' else 'manual'
            try:
                if not controller.begin(index, mode=mode):
                    self._set_notice('Could not start the session.', error=True)
                    return
            except Exception as exc:
                self._set_notice(f'Could not start the session: {exc}', error=True)
                return
            if mode == 'auto':
                controller.start_sequence()
            else:
                controller.capture_next()
            return
        if snapshot.get('mode') == 'auto':
            controller.start_sequence()
        else:
            controller.capture_next()

    def cycle_take(self, delta):
        snapshot = self._snapshot()
        taken = list(snapshot.get('taken') or [])
        indices = [i for i, flag in enumerate(taken) if flag]
        if not indices or snapshot.get('busy'):
            return False
        current = snapshot.get('selected_source')
        if current in indices:
            next_index = indices[(indices.index(current) + delta) % len(indices)]
        else:
            next_index = indices[0] if delta >= 0 else indices[-1]
        controller = self.workspace.controller
        if controller is None:
            return False
        try:
            controller.select_source(next_index)
            self._refresh()
            return True
        except Exception:
            return False

    def _show_live(self):
        snapshot = self._snapshot()
        controller = self.workspace.controller
        if controller is not None:
            try:
                controller.select_source(-1)
            except Exception:
                pass
        self.review_image.opacity = 0
        self.camera.opacity = 1
        self.preview_caption.text = 'Live camera preview'
        self.live_button.opacity = 0

    def _edit_frame(self, *_args):
        self.workspace.open_editor('frames')

    def _cancel(self, *_args):
        if self._overlay is not None:
            return
        controller = self.workspace.controller
        if controller is None or not self._snapshot().get('can_cancel'):
            return
        body = ('Cancel this session? Camera originals are preserved; no completed '
                'collage will be saved for this cancelled session.')
        actions = (('Cancel session', self._confirm_cancel, DANGER),
                   ('Keep session', lambda *_: self._close_overlay(), SECONDARY))
        self._overlay = WorkspaceOverlay('Cancel this session?', body, actions,
                                         lambda overlay: self._close_overlay())
        self.workspace.show_overlay(self._overlay)

    def _confirm_cancel(self, *args):
        controller = self.workspace.controller
        self._close_overlay()
        if controller is not None:
            try:
                controller.cancel()
            except Exception as exc:
                self._set_notice(f'Could not cancel session: {exc}', error=True)

    def _close_overlay(self):
        if self._overlay is not None:
            self.workspace.remove_overlay(self._overlay)
            self._overlay = None

    def _set_notice(self, text, error=False):
        self.notice_label.text = text or ''
        self.notice_label.color = BAD if error else ACCENT
        self._notice_open = bool(text)
        self._layout_proof()

    def on_exit(self):
        Clock.unschedule(self._clock)
        try:
            self.camera.stop()
        except Exception:
            pass


class SessionsWorkspaceView(BoxLayout):
    def __init__(self, workspace, **kwargs):
        super().__init__(orientation='vertical', spacing=dp(8), padding=dp(12), **kwargs)
        self.workspace = workspace
        self.app = workspace.app
        self._build()

    def _build(self):
        self.add_widget(_label('Sessions', height=dp(30), size=(1, None), bold=True,
                               font_size=ui_v2.fs(20)))
        self.status = _label('', height=dp(22), size=(1, None), color=MUTED,
                             font_size=ui_v2.fs(12))
        self.add_widget(self.status)
        self.scroll = ScrollView(size_hint=(1, 1), do_scroll_x=False)
        self.list = GridLayout(cols=1, size_hint_y=None, spacing=dp(6))
        self.list.bind(minimum_height=self.list.setter('height'))
        self.scroll.add_widget(self.list)
        self.add_widget(self.scroll)

    def refresh(self):
        self.list.clear_widgets()
        sessions = []
        try:
            events = self.app.event_store.list_events() if self.app.event_store else []
            for event in events:
                for summary in self.app.session_store.list_sessions(event['id'], limit=100):
                    summary = dict(summary)
                    summary['event_name'] = event.get('name') or event.get('id')
                    sessions.append(summary)
        except Exception as exc:
            self.status.text = f'Could not read sessions: {exc}'
            return
        sessions.sort(key=lambda item: item.get('created_at') or '', reverse=True)
        self.status.text = f'{len(sessions)} session(s) in the library'
        if not sessions:
            self.list.add_widget(_label('No sessions yet. Run a session from Capture.',
                                        height=dp(40), size=(1, None), color=MUTED))
            return
        for session in sessions[:200]:
            row = BoxLayout(size_hint=(1, None), height=dp(46), spacing=dp(8),
                            padding=(dp(8), dp(2)))
            with row.canvas.before:
                Color(*PANEL)
                row._bg = Rectangle(pos=row.pos, size=row.size)
            row.bind(pos=lambda inst, *_: setattr(inst._bg, 'pos', inst.pos),
                     size=lambda inst, *_: setattr(inst._bg, 'size', inst.size))
            created = str(session.get('created_at') or '').replace('T', ' ')[:19]
            row.add_widget(_label(created, height=dp(40), size=(dp(150), 1), color=MUTED,
                                  font_size=ui_v2.fs(11)))
            row.add_widget(_label(session.get('event_name') or '', height=dp(40), size=(1, 1),
                                  font_size=ui_v2.fs(13)))
            status = session.get('status') or 'unknown'
            row.add_widget(_label(status, height=dp(40), size=(dp(90), 1),
                                  color=GOOD if status == 'completed' else MUTED,
                                  font_size=ui_v2.fs(12)))
            captures = len(session.get('captures') or [])
            row.add_widget(_label(f'{captures} photos', height=dp(40), size=(dp(80), 1),
                                  font_size=ui_v2.fs(12)))
            if status == 'completed':
                row.add_widget(_button('Open folder', lambda _b, s=session: self._open_session(s),
                                       color=SECONDARY, width=dp(110), height=dp(30),
                                       font_size=ui_v2.fs(12)))
            self.list.add_widget(row)

    def _open_session(self, summary):
        try:
            directory = self.app.session_store.root / summary['event_id'] / 'sessions' / summary['id']
            if directory.is_dir():
                subprocess.Popen(['open', str(directory)])
        except Exception as exc:
            self.status.text = f'Could not open session folder: {exc}'


class CameraWorkspaceView(BoxLayout):
    def __init__(self, workspace, **kwargs):
        super().__init__(orientation='vertical', spacing=dp(8), padding=dp(12), **kwargs)
        self.workspace = workspace
        self.app = workspace.app
        self._build()

    def _build(self):
        self.add_widget(_label('Camera', height=dp(30), size=(1, None), bold=True,
                               font_size=ui_v2.fs(20)))
        self.status_label = _label('', height=dp(54), size=(1, None), color=TEXT,
                                   font_size=ui_v2.fs(14))
        self.add_widget(self.status_label)
        row = BoxLayout(size_hint=(1, None), height=dp(40), spacing=dp(8))
        row.add_widget(_button('Retry connection', self._retry, color=PRIMARY,
                               width=dp(170), height=dp(36)))
        row.add_widget(_button('Camera setup (Advanced)', self._advanced, color=SECONDARY,
                               width=dp(220), height=dp(36)))
        self.add_widget(row)
        self.add_widget(_label('The selected camera is used for both preview and still capture. '
                               'It is never silently replaced by the built-in camera. '
                               'Camera absence blocks new captures, not editing, history or saving.',
                               height=dp(70), size=(1, None), color=MUTED, font_size=ui_v2.fs(12)))
        self.refresh()

    def refresh(self):
        try:
            status = self.app.get_camera_status()
        except Exception as exc:
            status = {'available': False, 'message': str(exc)}
        model = status.get('model') or status.get('name') or 'No camera selected'
        backend = status.get('backend') or ''
        port = status.get('port') or ''
        connecting = bool(status.get('connecting')) or status.get('state') == 'connecting'
        if connecting:
            state = 'Connecting…'
        else:
            state = 'Ready' if status.get('available') else 'Unavailable'
        detail = f'{model}\n{state} · {backend}' + (f' · {port}' if port else '')
        if status.get('message'):
            detail += f'\n{status["message"]}'
        self.status_label.text = detail
        self.status_label.color = (ACCENT if connecting else
                                   (GOOD if status.get('available') else BAD))

    def _retry(self, *args):
        try:
            self.app.request_camera_reconnect()
            self.status_label.text = 'Reconnecting the selected camera…'
        except Exception as exc:
            self.status_label.text = f'Reconnect failed: {exc}'

    def _advanced(self, *args):
        try:
            from libs.camera_setup_ui import CameraSetupOverlay
            self.workspace.show_overlay(CameraSetupOverlay(self.workspace, self.app))
        except Exception as exc:
            self.status_label.text = f'Camera setup unavailable: {exc}'


class OperatorWorkspaceScreen(screens.ColorScreen):
    """Default operator shell. One controller/view instance per app."""

    background_color = ui_v2.PAPER

    def __init__(self, app, **kwargs):
        super().__init__(**kwargs)
        self.app = app
        self._overlays = []
        self.controller = None
        self._content = None
        self._capture_view = None
        self._page = 'capture'
        self._editor_return_pending = False
        self._guard_overlay = None
        self._pending_action = None
        self._guard_clock = None
        self._header = None
        self._brand_box = None
        root = BoxLayout(orientation='vertical', size_hint=(1, 1), pos=(0, 0),
                         size=(Window.width, Window.height), padding=0, spacing=0)
        self.root_layout = root
        self.add_widget(root)

        from libs.operator_header import build_global_header
        header = build_global_header(self.app, 'capture', self.show_page,
                                     self.open_photo_folder,
                                     on_customize=self.open_customize_modal)
        self._header = header
        self._brand_box = header.brand_box
        self._brand_mark = header.brand_mark
        self._nav = header.nav
        self.nav_buttons = header.nav_buttons
        self._camera_box = header.camera_box
        self._camera_dot = header.camera_dot
        self.camera_badge = header.camera_badge
        self.clock_label = header.clock_label
        self.version_label = header.version_label
        self.photos_button = header.photos_button
        root.add_widget(header)

        self.content = BoxLayout(orientation='vertical', size_hint=(1, 1))
        root.add_widget(self.content)

        status_wrap = BoxLayout(size_hint=(1, None), height=dp(26), padding=(dp(16), 0))
        with status_wrap.canvas.before:
            self._status_rule_color = Color(*ui_v2.RULE)
            self._status_rule = Rectangle(pos=status_wrap.pos, size=(status_wrap.width, dp(1)))
        status_wrap.bind(pos=self._sync_status_rule, size=self._sync_status_rule)
        self.status_label = _label('', height=dp(24), size=(1, 1), color=ui_v2.INK_2,
                                   font=ui_v2.FONT_BODY, font_size=ui_v2.fs(12))
        self.status_label.shorten = True
        self.status_label.shorten_from = 'right'
        self.status_label.max_lines = 1
        status_wrap.add_widget(self.status_label)
        root.add_widget(status_wrap)
        self._status_wrap = status_wrap
        self._clock_event = Clock.schedule_interval(self._tick_clock, 1.0)
        self._tick_clock(0)
        self._refresh_shell_camera()
        self._on_window_resize(Window, Window.size)
        Window.bind(size=self._on_window_resize)
        self.bind(size=lambda _screen, size: self._on_window_resize(None, size))

    def _sync_header_rule(self, instance, *args):
        self._header_rule.pos = (instance.x, instance.y)
        self._header_rule.size = (instance.width, dp(1))

    def _sync_status_rule(self, instance, *args):
        self._status_rule.pos = (instance.x, instance.top - dp(1))
        self._status_rule.size = (instance.width, dp(1))

    def _tick_clock(self, *args):
        self.clock_label.text = time.strftime('%H:%M:%S')

    def _refresh_shell_camera(self, camera=None):
        self._header.refresh_camera(camera)

    # -- layout ------------------------------------------------------------
    def _on_window_resize(self, _window, size):
        if getattr(self, 'root_layout', None) is not None:
            self.root_layout.size = size
        if self._header is not None:
            self._header._resize(None, size)

    # -- lifecycle ---------------------------------------------------------
    def on_entry(self, kwargs={}):
        # The operator controls are designed and verified at 1024x700 or larger.
        # Kivy's 800x600 default otherwise lets the session column overlap setup.
        Window.minimum_width = 1024
        Window.minimum_height = 700
        # Kivy's size getter uses drawable pixels on Retina, but its setter
        # accepts native window points. Preserve the native units on re-entry.
        width, height = Window.system_size
        Window.size = (max(width, 1024), max(height, 700))
        from libs.operator_capture import OperatorCaptureController
        if self.controller is None:
            self.controller = OperatorCaptureController(self.app, Clock)
        if getattr(self, '_clock_event', None) is None:
            self._clock_event = Clock.schedule_interval(self._tick_clock, 1.0)
            self._tick_clock(0)
        Window.unbind(size=self._on_window_resize)
        Window.bind(size=self._on_window_resize)
        self._on_window_resize(Window, Window.size)
        self._page = 'capture'
        self._show_capture()

    def on_exit(self, kwargs={}):
        if getattr(self, '_clock_event', None) is not None:
            self._clock_event.cancel()
            self._clock_event = None
        self._teardown_view()
        Window.unbind(size=self._on_window_resize)

    def _teardown_view(self):
        if self._content is not None:
            self.content.clear_widgets()
            self._content = None
        if self._capture_view is not None:
            try:
                self._capture_view.on_exit()
            except Exception:
                pass
            self._capture_view = None

    def open_customize_modal(self, *_args):
        from libs.workspace_dock import StudioCustomizeModal
        modal = StudioCustomizeModal(
            on_apply=self._on_theme_applied,
            on_preset=self._on_layout_preset,
        )
        modal.open()

    def _on_theme_applied(self, _theme_name, _accent):
        self.background_color = ui_v2.PAPER
        self._status_rule_color.rgba = ui_v2.RULE
        self.status_label.color = ui_v2.INK_2
        from libs.operator_header import build_global_header
        old_header = self._header
        new_header = build_global_header(
            self.app, self._page, self.show_page,
            self.open_photo_folder, on_customize=self.open_customize_modal)
        self._header = new_header
        self._brand_box = new_header.brand_box
        self._brand_mark = new_header.brand_mark
        self._nav = new_header.nav
        self.nav_buttons = new_header.nav_buttons
        self._camera_box = new_header.camera_box
        self._camera_dot = new_header.camera_dot
        self.camera_badge = new_header.camera_badge
        self.clock_label = new_header.clock_label
        self.version_label = new_header.version_label
        self.photos_button = new_header.photos_button
        if old_header is not None and old_header.parent is self.root_layout:
            idx = self.root_layout.children.index(old_header)
            self.root_layout.remove_widget(old_header)
            self.root_layout.add_widget(new_header, index=idx)
        self._on_window_resize(Window, Window.size)
        current = self._page
        if current == 'capture':
            self._show_capture()
        elif current in ('sessions', 'camera'):
            self._show_page(current)
        self.status_label.text = f'Theme updated to {ui_v2.THEME_PRESETS.get(ui_v2.THEME, {}).get("label", ui_v2.THEME)}.'

    def _on_layout_preset(self, preset_key):
        dock = getattr(self._content, 'dock', None)
        if dock is not None and hasattr(dock, 'apply_preset'):
            dock.apply_preset(preset_key)
            self.status_label.text = f'Workspace layout preset applied: {preset_key}.'

    # -- navigation --------------------------------------------------------
    def open_photo_folder(self, *args):
        try:
            directory = Path(getattr(self.app, 'PHOTO_EXPORT_DIRECTORY',
                                     app_paths.photo_exports_dir()))
            directory.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(['open', str(directory)])
            self.status_label.text = 'Photos: Framed photos + Camera originals, grouped by event.'
        except Exception as exc:
            self.status_label.text = f'Could not open photos: {exc}'

    def show_page(self, page):
        if page == self._page and self._content is not None:
            return
        return self._guard_action(lambda: self._show_page(page))

    def _show_page(self, page):
        if page in ('frames', 'events'):
            self.open_editor(page)
            return
        self._teardown_view()
        self._page = page
        if page == 'capture':
            self._show_capture()
        elif page == 'sessions':
            try:
                from libs.operator_views import SessionsView
                view = SessionsView(self.app, size_hint=(1, 1))
            except Exception as exc:
                self.status_label.text = f'Session history unavailable: {exc}'
                view = SessionsWorkspaceView(self, size_hint=(1, 1))
                view.refresh()
            self._content = view
            self.content.add_widget(view)
        elif page == 'camera':
            try:
                from libs.operator_views import CameraView
                view = CameraView(self.app, size_hint=(1, 1))
                view.refresh()
            except Exception as exc:
                self.status_label.text = f'Camera view unavailable: {exc}'
                view = CameraWorkspaceView(self, size_hint=(1, 1))
            self._content = view
            self.content.add_widget(view)
        self._update_nav()
        event_name = ''
        try:
            event_name = str((self.app.active_event or {}).get('name') or '').strip()
        except Exception:
            pass
        prefix = f'{event_name} · ' if event_name else ''
        if page == 'sessions' and not self.status_label.text.startswith('Session history unavailable'):
            self.status_label.text = prefix + 'Session history is read-only.'
        elif page == 'camera' and not self.status_label.text.startswith('Camera view unavailable'):
            self.status_label.text = prefix + 'Camera health and configuration.'

    def _show_capture(self):
        self._teardown_view()
        view = CaptureWorkspaceView(self, size_hint=(1, 1))
        self._capture_view = view
        self._content = view
        self.content.add_widget(view)
        view.on_entry()
        self._page = 'capture'
        self._update_nav()

    def _update_nav(self):
        for key, button in self.nav_buttons.items():
            active = key == self._page
            button.active = active
            button.text_color = ui_v2.INK if active else ui_v2.INK_2
            button._sync()

    def open_editor(self, page):
        return self._guard_action(lambda: self._open_editor(page))

    def _open_editor(self, page):
        self._editor_return_pending = True
        self.app._operator_return_screen = screens.ScreenMgr.OPERATOR_WORKSPACE
        if page == 'frames':
            self.app.transition_to(screens.ScreenMgr.LAYOUT_EDITOR)
        else:
            self.app.transition_to(screens.ScreenMgr.EVENT_EDITOR)

    def return_from_editor(self):
        self.app.transition_to(screens.ScreenMgr.OPERATOR_WORKSPACE)

    # -- overlays ----------------------------------------------------------
    def show_overlay(self, overlay):
        self._overlays.append(overlay)
        self.add_widget(overlay)
        return overlay

    def remove_overlay(self, overlay):
        if overlay in self._overlays:
            self._overlays.remove(overlay)
        if overlay.parent is not None:
            self.remove_widget(overlay)

    def _toggle_fullscreen(self, *_args):
        from libs import display_settings
        try:
            state = not bool(Window.fullscreen)
            Window.fullscreen = state
            display_settings.set_fullscreen(state)
            if getattr(self, 'fullscreen_button', None) is not None:
                self.fullscreen_button.text = 'Windowed' if state else 'Fullscreen'
        except Exception as exc:
            if getattr(self, 'status_label', None) is not None:
                self.status_label.text = f'Fullscreen unavailable: {exc}'

    # -- keyboard / close --------------------------------------------------
    def handle_key(self, keycode):
        if keycode == 292:
            self._toggle_fullscreen()
            return True
        if self._overlays:
            if keycode == 27:
                self._overlays[-1].close()
                return True
            return False
        if any((isinstance(widget, TextInput) and widget.focus) or
               (isinstance(widget, Spinner) and widget.is_open)
               for widget in self.walk()):
            return False
        if self._page != 'capture' or self._capture_view is None:
            return False
        if keycode in (13, 32):
            return self.on_keyboard_action()
        if keycode in (114, 82) and not self._capture_view.retake_button.disabled:
            self._capture_view._retake()
            return True
        if keycode == 275:
            return self._capture_view.cycle_take(1)
        if keycode == 276:
            return self._capture_view.cycle_take(-1)
        if keycode in (108, 76):
            self._capture_view._show_live()
            return True
        if keycode == 27 and self.has_unfinished_session():
            self._capture_view._cancel()
            return True
        return False

    def has_unfinished_session(self):
        controller = self.controller
        return bool(controller is not None and (
            controller.session is not None or controller.phase not in ('idle', None)))

    def _guard_action(self, action):
        if not self.has_unfinished_session():
            action()
            return True
        snapshot = self.controller.snapshot()
        if snapshot.get('phase') in ('saving', 'cancelling') or self._pending_action:
            self.status_label.text = 'Wait for the current operation to finish before leaving.'
            return False
        if self._guard_overlay is not None:
            return False
        actions = []
        if snapshot.get('can_finish') or snapshot.get('can_retry'):
            actions.append(('Finish session', lambda *_: self._resolve_guard('finish', action), PRIMARY))
        actions.extend((('Cancel session', lambda *_: self._resolve_guard('cancel', action), DANGER),
                        ('Stay', lambda *_: self._dismiss_guard(), SECONDARY)))
        self._guard_overlay = WorkspaceOverlay(
            'Session in progress',
            'Finish or cancel this session before leaving. Camera originals are kept.',
            actions, lambda *_: self._dismiss_guard())
        self.show_overlay(self._guard_overlay)
        return False

    def _dismiss_guard(self):
        if self._guard_overlay is not None:
            self.remove_overlay(self._guard_overlay)
            self._guard_overlay = None

    def _resolve_guard(self, command, action):
        self._dismiss_guard()
        try:
            if command == 'cancel':
                self.controller.cancel()
            elif self.controller.phase == 'save_error':
                self.controller.retry_save()
            else:
                self.controller.finish()
        except Exception as exc:
            self.status_label.text = f'Could not leave session: {exc}'
            return
        self._pending_action = action
        self._guard_clock = Clock.schedule_interval(self._settle_guard, 0.1)
        self._settle_guard()

    def _settle_guard(self, *_args):
        if not self._pending_action:
            return False
        if not self.has_unfinished_session():
            action, self._pending_action = self._pending_action, None
            if self._guard_clock is not None:
                Clock.unschedule(self._guard_clock)
                self._guard_clock = None
            action()
            return False
        if self.controller.phase == 'save_error' or (
                self.controller.phase == 'cancelling' and self.controller.error):
            self.status_label.text = 'Operation failed; the session is kept. Return to Capture to retry.'
            self._pending_action = None
            self._guard_clock = None
            return False
        return True

    def on_keyboard_action(self):
        if self._page != 'capture' or self._capture_view is None or self._overlays:
            return False
        if any((isinstance(widget, TextInput) and widget.focus) or
               (isinstance(widget, Spinner) and widget.is_open)
               for widget in self.walk()):
            return False
        snapshot = self._capture_view._snapshot()
        if snapshot.get('busy') or snapshot.get('can_cancel') is False and not snapshot:
            return False
        button = self._capture_view.primary_button
        if button.disabled:
            return False
        self._capture_view._primary()
        return True

    def _on_request_close(self, *args):
        if self.has_unfinished_session():
            self._guard_action(lambda: self.app.stop())
            return True
        return False
