"""Native InfiBooth operator workspace: Capture, Frames, Events, Sessions, Camera.

One stable operator shell replaces the guest kiosk procession. All camera/renderer/
session work stays in the existing app/DeviceUtils/controller subsystems.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Rectangle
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

import libs.screens as screens
from libs import app_paths
from libs.kivywidgets import KivyCamera, RoundedButton

BG = screens.BACKGROUND_COLOR
PANEL = (0.10, 0.16, 0.22, 1)
PANEL_ALT = (0.13, 0.20, 0.27, 1)
TEXT = (0.93, 0.93, 0.93, 1)
MUTED = (0.66, 0.72, 0.77, 1)
ACCENT = screens.hex_to_rgba('#f0b84b')
GOOD = screens.hex_to_rgba('#63c174')
BAD = screens.hex_to_rgba('#ff7676')
PRIMARY = screens.CONFIRM_COLOR
SECONDARY = screens.HOME_COLOR
DANGER = screens.CANCEL_COLOR


def _label(text='', height=dp(22), size=(1, None), color=TEXT, bold=False, halign='left',
           font_size=None, markup=False):
    label = Label(text=text, size_hint=size, height=height, color=color, bold=bold,
                  font_size=font_size or sp(13), halign=halign, valign='middle',
                  markup=markup)
    label.bind(size=label.setter('text_size'))
    return label


def _button(text, callback, color=SECONDARY, width=None, height=dp(34), size_hint=(None, None),
            font_size=None):
    button = RoundedButton(
        text=text, size_hint=size_hint, size=(width or dp(120), height),
        background_color=color, font_size=font_size or sp(13), bold=True,
        halign='center', valign='middle', corner_radius=dp(6))
    button.bind(size=button.setter('text_size'))
    button.bind(on_release=callback)
    return button


def _input(text=''):
    return TextInput(text=str(text or ''), multiline=False, size_hint=(1, None),
                     height=dp(32), font_size=sp(13), padding=(dp(6), dp(6)))


class ShotTile(ButtonBehavior, BoxLayout):
    def __init__(self, index, on_select, **kwargs):
        super().__init__(orientation='vertical', spacing=dp(2), padding=dp(3), **kwargs)
        self.index = index
        self.on_select = on_select
        self.background_normal = ''
        with self.canvas.before:
            self._bg_color = Color(*PANEL_ALT)
            self._bg = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._sync_bg, size=self._sync_bg)
        self.image = Image(fit_mode='contain', size_hint=(1, 1))
        self.caption = _label(f'Photo {index + 1}', height=dp(20), size=(1, None),
                              color=MUTED, halign='center', font_size=sp(11))
        self.caption.shorten = True
        self.caption.shorten_from = 'right'
        self.caption.max_lines = 1
        self.add_widget(self.image)
        self.add_widget(self.caption)

    def _sync_bg(self, *args):
        self._bg.pos = self.pos
        self._bg.size = self.size

    def set_state(self, path=None, selected=False, taken=False):
        self.image.source = path or ''
        self.caption.text = f'Photo {self.index + 1}'
        self.caption.color = GOOD if taken else MUTED
        self._bg_color.rgba = ACCENT if selected else PANEL_ALT

    def on_release(self):
        self.on_select(self.index)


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
                               color=ACCENT, font_size=sp(17)))
        card.add_widget(_label(body, height=dp(70), size=(1, None), color=TEXT,
                               font_size=sp(13)))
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
        self._clock = Clock.schedule_interval(self._refresh, 0.12)

    # -- construction ------------------------------------------------------
    def _build(self):
        setup = GridLayout(cols=3, size_hint=(1, None), height=dp(54), spacing=dp(10))
        self.event_spinner = Spinner(text='No events', values=[], size_hint=(1, 1),
                                     font_size=sp(13))
        self.event_spinner.bind(text=self._on_event_changed)
        self.frame_spinner = Spinner(text='No frames', values=[], size_hint=(1, 1),
                                     font_size=sp(13))
        self.frame_spinner.bind(text=self._on_frame_changed)
        self.mode_spinner = Spinner(text='Automatic sequence', values=[
            'Automatic sequence', 'One photo at a time'], size_hint=(1, 1), font_size=sp(13))
        self.mode_spinner.bind(text=self._on_mode_changed)
        for caption, widget in (('Event', self.event_spinner),
                                ('Frame', self.frame_spinner),
                                ('Capture mode', self.mode_spinner)):
            widget.shorten = True
            widget.shorten_from = 'right'
            widget.max_lines = 1
            widget.bind(size=lambda field, size: setattr(
                field, 'text_size', (max(dp(1), size[0] - dp(16)), size[1])))
            column = BoxLayout(orientation='vertical', spacing=dp(2))
            column.add_widget(_label(caption, height=dp(18), size=(1, None), color=MUTED,
                                     font_size=sp(11)))
            column.add_widget(widget)
            setup.add_widget(column)
        self.add_widget(setup)

        body = BoxLayout(orientation='horizontal', spacing=dp(10), size_hint=(1, 1))
        self.add_widget(body)

        # Preview column.
        preview_panel = BoxLayout(orientation='vertical', size_hint=(1, 1), spacing=dp(4))
        with preview_panel.canvas.before:
            Color(*PANEL)
            self._preview_bg = Rectangle(pos=preview_panel.pos, size=preview_panel.size)
        preview_panel.bind(pos=self._sync_rect(self._preview_bg),
                           size=self._sync_rect(self._preview_bg))
        status_row = BoxLayout(size_hint=(1, None), height=dp(34), spacing=dp(8),
                               padding=(dp(6), 0))
        self.camera_status = _label('Camera status unknown', height=dp(30), size=(1, 1),
                                    color=MUTED, font_size=sp(12))
        self.camera_status.shorten = True
        self.camera_status.shorten_from = 'right'
        self.camera_status.max_lines = 1
        status_row.add_widget(self.camera_status)
        status_row.add_widget(_button('Camera setup', lambda *_: self.workspace.show_page('camera'),
                                      color=SECONDARY, width=dp(120), height=dp(30),
                                      font_size=sp(12)))
        preview_panel.add_widget(status_row)
        self.preview_area = FloatLayout(size_hint=(1, 1))
        self.camera = KivyCamera(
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
        self.review_image = Image(fit_mode='contain', opacity=0,
                                  pos_hint={'x': 0, 'y': 0})
        self.preview_area.add_widget(self.review_image)
        self.preview_placeholder = _label(
            'Camera unavailable\nOpen Camera setup to connect your camera.',
            height=dp(90), size=(1, 1), color=MUTED, halign='center',
            font_size=sp(14))
        self.preview_placeholder.pos_hint = {'x': 0, 'y': 0}
        self.preview_area.add_widget(self.preview_placeholder)
        self.overlay_label = _label('', height=dp(90), size=(1, None), color=(1, 1, 1, 1),
                                    bold=True, halign='center', font_size=sp(36),
                                    markup=True)
        self.overlay_label.pos_hint = {'center_x': 0.5, 'center_y': 0.5}
        self.overlay_label.opacity = 0
        self.preview_area.add_widget(self.overlay_label)
        preview_panel.add_widget(self.preview_area)
        bottom = BoxLayout(size_hint=(1, None), height=dp(32), padding=(dp(6), 0))
        self.preview_caption = _label('Live camera preview', height=dp(30), size=(1, 1),
                                      color=MUTED, font_size=sp(12))
        bottom.add_widget(self.preview_caption)
        self.live_button = _button('Show live preview', lambda *_: self._show_live(),
                                   color=SECONDARY, width=dp(140), height=dp(28),
                                   font_size=sp(12))
        bottom.add_widget(self.live_button)
        preview_panel.add_widget(bottom)
        body.add_widget(preview_panel)

        # Session column.
        side = BoxLayout(orientation='vertical', size_hint=(None, 1), width=dp(320),
                         spacing=dp(8))
        session_box = BoxLayout(orientation='vertical', spacing=dp(6), padding=dp(12))
        with session_box.canvas.before:
            Color(*PANEL)
            self._session_bg = Rectangle(pos=session_box.pos, size=session_box.size)
        session_box.bind(pos=self._sync_rect(self._session_bg),
                         size=self._sync_rect(self._session_bg))
        header = BoxLayout(size_hint=(1, None), height=dp(26))
        header.add_widget(_label('Current session', height=dp(24), size=(1, 1), bold=True,
                                 font_size=sp(15)))
        self.count_label = _label('0 / 0', height=dp(24), size=(None, 1), color=MUTED,
                                  halign='right', font_size=sp(12))
        self.count_label.width = dp(44)
        header.add_widget(self.count_label)
        session_box.add_widget(header)
        self.thumbs_scroll = ScrollView(size_hint=(1, None), height=dp(104),
                                         do_scroll_x=False, bar_width=dp(4))
        self.thumbs_grid = GridLayout(cols=3, size_hint=(1, None), height=dp(104),
                                      spacing=dp(6), row_default_height=dp(104),
                                      row_force_default=True)
        self.thumb_tiles = []
        self._thumb_selected = None
        self.thumbs_scroll.add_widget(self.thumbs_grid)
        session_box.add_widget(self.thumbs_scroll)
        self.retake_button = _button('Retake selected photo', self._retake, color=SECONDARY,
                                     width=dp(200), height=dp(32), size_hint=(1, None),
                                     font_size=sp(13))
        session_box.add_widget(self.retake_button)
        self.note_label = _label('', height=dp(48), size=(1, None), color=MUTED,
                                 font_size=sp(12))
        session_box.add_widget(self.note_label)
        self.notice_scroll = ScrollView(size_hint=(1, None), height=0,
                                         do_scroll_x=False, bar_width=dp(4))
        self.notice_label = Label(text='', size_hint=(1, None), color=ACCENT,
                                   font_size=sp(12), markup=True, halign='left',
                                   valign='top', padding=(0, dp(2)))
        self.notice_label.bind(
            width=lambda label, width: setattr(label, 'text_size', (max(1, width), None)),
            texture_size=lambda label, size: setattr(label, 'height', max(1, size[1])),
            text=lambda label, value: setattr(self.notice_scroll, 'height', dp(56) if value else 0))
        self.notice_scroll.add_widget(self.notice_label)
        session_box.add_widget(self.notice_scroll)
        session_box.add_widget(BoxLayout(size_hint=(1, 1)))
        self.primary_button = _button('Start sequence', self._primary, color=PRIMARY,
                                      width=dp(240), height=dp(42), size_hint=(1, None),
                                      font_size=sp(16))
        session_box.add_widget(self.primary_button)
        self.cancel_button = _button('Cancel session', self._cancel, color=DANGER,
                                     width=dp(200), height=dp(30), size_hint=(1, None),
                                     font_size=sp(12))
        session_box.add_widget(self.cancel_button)
        side.add_widget(session_box)
        proof = BoxLayout(orientation='horizontal', size_hint=(1, None), height=dp(106),
                          spacing=dp(8), padding=dp(8))
        with proof.canvas.before:
            Color(*PANEL)
            self._proof_bg = Rectangle(pos=proof.pos, size=proof.size)
        proof.bind(pos=self._sync_rect(self._proof_bg),
                   size=self._sync_rect(self._proof_bg))
        self.proof_image = Image(size_hint=(None, 1), width=dp(52), fit_mode='contain')
        proof.add_widget(self.proof_image)
        info = BoxLayout(orientation='vertical', size_hint=(1, 1))
        self.proof_title = _label('Frame', height=dp(22), size=(1, 1), bold=True,
                                  font_size=sp(13))
        self.proof_title.shorten = True
        self.proof_title.shorten_from = 'right'
        self.proof_title.max_lines = 1
        self.proof_detail = _label('', height=dp(22), size=(1, 1), color=MUTED,
                                   font_size=sp(11))
        self.proof_detail.shorten = True
        self.proof_detail.shorten_from = 'right'
        self.proof_detail.max_lines = 1
        info.add_widget(self.proof_title)
        info.add_widget(self.proof_detail)
        info.add_widget(_button('Edit frame', self._edit_frame, color=SECONDARY,
                                width=dp(90), height=dp(24), font_size=sp(11)))
        proof.add_widget(info)
        side.add_widget(proof)
        body.add_widget(side)

    @staticmethod
    def _sync_rect(rect):
        def sync(instance, *args):
            rect.pos = instance.pos
            rect.size = instance.size
        return sync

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
        return str(name or os.path.basename(str(template.get_filename())))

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
        try:
            preview = template.get_preview()
            self.proof_image.source = preview or ''
        except Exception:
            self.proof_image.source = ''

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
                except Exception:
                    pass

    def _on_mode_changed(self, spinner, text):
        if self._syncing:
            return
        mode = 'auto' if text == 'Automatic sequence' else 'manual'
        controller = self.workspace.controller
        if controller is not None and not self._session_unfinished():
            controller.set_mode(mode)
        try:
            self.app.set_operator_capture_mode(mode)
        except Exception:
            pass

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
            self.camera_status.text = f'{model} · connecting…'
            self.camera_status.color = ACCENT
            self.preview_placeholder.text = f'Connecting to\n{model}…'
            self.preview_placeholder.color = ACCENT
            self.preview_placeholder.opacity = 1
            self.preview_caption.text = 'Connecting to the selected camera…'
        elif camera_ready:
            self.camera_status.text = f'{model} · connected' + (f' · {backend}' if backend else '')
            self.camera_status.color = GOOD
            self.preview_placeholder.opacity = 0
            self.preview_caption.text = 'Live camera preview'
        else:
            self.camera_status.text = f'{model} · unavailable'
            self.camera_status.color = BAD
            detail = str(camera.get('message') or '').strip()
            if len(detail) > 140:
                detail = detail[:137] + '…'
            self.preview_placeholder.text = ('Camera unavailable\nOpen Camera setup to connect your camera.'
                                             + (f'\n{detail}' if detail else ''))
            self.preview_placeholder.color = BAD
            self.preview_placeholder.opacity = 1
            self.preview_caption.text = 'Camera unavailable'

        required = int(snapshot.get('required_captures') or 0)
        if required <= 0 and not snapshot.get('saved_session_id'):
            required = self._frame_required_captures()
        taken = list(snapshot.get('taken') or [])
        selection = list(snapshot.get('source_selection') or [])
        selected = snapshot.get('selected_source')
        if selected is None or selected < 0:
            selected = 0
        self.count_label.text = f'{sum(1 for flag in taken if flag)} / {required}'
        self._sync_tiles(required, taken, selection, selected)
        self.retake_button.disabled = not (camera_ready and taken and selected < len(taken)
                                           and taken[selected] and not snapshot.get('busy'))
        self.primary_button.disabled = not self._primary_enabled(snapshot, camera_ready)
        self.cancel_button.disabled = not snapshot.get('can_cancel')
        self.primary_button.text = self._primary_text(snapshot)
        self.cancel_button.disabled = not snapshot.get('can_cancel')
        phase = snapshot.get('phase')
        busy = phase in ('countdown', 'capturing', 'saving')
        countdown = snapshot.get('countdown')
        if phase == 'countdown' and countdown is not None:
            self.overlay_label.text = f'{snapshot.get("retaking") and "Retaking" or "Photo"} {selected + 1}\n{countdown}'
            self.overlay_label.opacity = 1
            self.review_image.opacity = 0
            self.camera.opacity = 1
        elif busy:
            self.overlay_label.text = 'Saving…' if phase == 'saving' else 'Capturing…'
            self.overlay_label.opacity = 1
            self.review_image.opacity = 0
            self.camera.opacity = 0
        else:
            self.overlay_label.opacity = 0
            self.camera.opacity = 1
            selected_path = snapshot.get('selected_path')
            if selected_path and os.path.isfile(selected_path):
                self.review_image.source = selected_path
                self.review_image.opacity = 1
                self.camera.opacity = 0
                self.preview_caption.text = f'Review · Photo {selected + 1}'
                self.live_button.opacity = 1
            else:
                self.review_image.opacity = 0
                self.camera.opacity = 1 if camera_ready else 0
                self.preview_placeholder.opacity = 0 if camera_ready else 1
                self.preview_caption.text = 'Live camera preview' if camera_ready else 'No camera preview'
                self.live_button.opacity = 0

        note = self._note_text(snapshot, camera_ready)
        self.note_label.text = note
        error = snapshot.get('error') or snapshot.get('save_error')
        if error:
            self._set_notice(str(error), error=True)
        elif phase == 'save_error':
            self._set_notice('Session could not be saved. Your photos are still here; Retry save.', error=True)
        else:
            self._set_notice('')
        self._refresh_event_locks(snapshot)
        self._refresh_frame_detail()
        if phase == 'idle' and snapshot.get('saved_session_id'):
            self._set_notice('Saved: framed photo + camera originals.\nUse Open photos above.', error=False)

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
            tile = ShotTile(index, self._select_source, size_hint=(1, 1))
            self.thumb_tiles.append(tile)
            self.thumbs_grid.add_widget(tile)
        while len(self.thumb_tiles) > required:
            tile = self.thumb_tiles.pop()
            self.thumbs_grid.remove_widget(tile)
        rows = max(1, (required + 2) // 3)
        self.thumbs_grid.height = dp(104) * rows + dp(6) * (rows - 1)
        paths = self._selection_paths()
        for index, tile in enumerate(self.thumb_tiles):
            path = paths[index] if index < len(paths) else None
            tile.set_state(path=path, selected=(index == selected),
                           taken=bool(index < len(taken) and taken[index]))
        if selected != self._thumb_selected and 0 <= selected < len(self.thumb_tiles):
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
                               font_size=sp(20)))
        self.status = _label('', height=dp(22), size=(1, None), color=MUTED,
                             font_size=sp(12))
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
            row.bind(pos=lambda inst: setattr(inst._bg, 'pos', inst.pos),
                     size=lambda inst: setattr(inst._bg, 'size', inst.size))
            created = str(session.get('created_at') or '').replace('T', ' ')[:19]
            row.add_widget(_label(created, height=dp(40), size=(dp(150), 1), color=MUTED,
                                  font_size=sp(11)))
            row.add_widget(_label(session.get('event_name') or '', height=dp(40), size=(1, 1),
                                  font_size=sp(13)))
            status = session.get('status') or 'unknown'
            row.add_widget(_label(status, height=dp(40), size=(dp(90), 1),
                                  color=GOOD if status == 'completed' else MUTED,
                                  font_size=sp(12)))
            captures = len(session.get('captures') or [])
            row.add_widget(_label(f'{captures} photos', height=dp(40), size=(dp(80), 1),
                                  font_size=sp(12)))
            if status == 'completed':
                row.add_widget(_button('Open folder', lambda _b, s=session: self._open_session(s),
                                       color=SECONDARY, width=dp(110), height=dp(30),
                                       font_size=sp(12)))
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
                               font_size=sp(20)))
        self.status_label = _label('', height=dp(54), size=(1, None), color=TEXT,
                                   font_size=sp(14))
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
                               height=dp(70), size=(1, None), color=MUTED, font_size=sp(12)))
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
        root = BoxLayout(orientation='vertical', size_hint=(1, 1), pos=(0, 0),
                         size=(Window.width, Window.height), padding=dp(8), spacing=dp(6))
        self.root_layout = root
        self.add_widget(root)
        header = BoxLayout(size_hint=(1, None), height=dp(44), spacing=dp(6),
                           padding=(dp(6), 0))
        header.add_widget(_label('InfiBooth', height=dp(40), size=(dp(132), 1), bold=True,
                                 color=ACCENT, font_size=sp(20)))
        self.nav_buttons = {}
        for key, label in (('capture', 'Capture'), ('frames', 'Frames'),
                           ('events', 'Events'), ('sessions', 'Sessions'),
                           ('camera', 'Camera')):
            button = _button(label, lambda _b, p=key: self.show_page(p), color=SECONDARY,
                             width=dp(86), height=dp(34), font_size=sp(13))
            self.nav_buttons[key] = button
            header.add_widget(button)
        header.add_widget(_label('', height=dp(42), size=(1, 1)))
        self.photos_button = _button('Open photos', self.open_photo_folder,
                                     color=SECONDARY, width=dp(104), height=dp(36),
                                     font_size=sp(12))
        header.add_widget(self.photos_button)
        root.add_widget(header)
        self.status_label = _label('', height=0, size=(1, None), color=MUTED,
                                   font_size=sp(12))
        self.status_label.bind(text=lambda label, value: setattr(
            label, 'height', dp(22) if value else 0))
        root.add_widget(self.status_label)
        self.content = BoxLayout(orientation='vertical', size_hint=(1, 1))
        root.add_widget(self.content)
        Window.bind(size=self._on_window_resize)

    # -- layout ------------------------------------------------------------
    def _on_window_resize(self, _window, size):
        if getattr(self, 'root_layout', None) is not None:
            self.root_layout.size = size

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
        self._page = 'capture'
        self._show_capture()

    def on_exit(self, kwargs={}):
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
                view.refresh()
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
            button.background_color = PRIMARY if key == self._page else SECONDARY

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

    # -- keyboard / close --------------------------------------------------
    def handle_key(self, keycode):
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
        if keycode == 114 and not self._capture_view.retake_button.disabled:
            self._capture_view._retake()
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
