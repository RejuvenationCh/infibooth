"""Minimal in-app camera setup overlay (native Kivy, no terminal)."""

from __future__ import annotations

import subprocess
import threading

from kivy.clock import Clock
from kivy.graphics import Color, Rectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput

import libs.screens as screens
from libs import app_paths
from libs.camera_setup import read_camera_settings, validate_setup_values
from libs.kivywidgets import RoundedButton

TEXT_COLOR = (0.93, 0.93, 0.93, 1)
PANEL_COLOR = (0.10, 0.16, 0.22, 1)


def _button(text, callback, color=None, width=dp(170), height=dp(38)):
    button = RoundedButton(
        text=text, size_hint=(None, None), size=(width, height),
        background_color=color or screens.CONFIRM_COLOR,
        font_size=screens.SMALL_FONT(), bold=True,
        halign='center', valign='middle')
    button.bind(size=button.setter('text_size'))
    button.bind(on_release=callback)
    return button


def _label(text, height=dp(24), color=TEXT_COLOR, bold=False, halign='left'):
    label = Label(text=text, size_hint=(1, None), height=height, color=color,
                  bold=bold, font_size=screens.SMALL_FONT(), halign=halign,
                  valign='middle')
    label.bind(size=label.setter('text_size'))
    return label


def _input(text='', width=None):
    return TextInput(text=str(text or ''), multiline=False, size_hint_x=1 if width is None else None,
                     width=width or 0, height=dp(32), size_hint_y=None,
                     font_size=screens.SMALL_FONT(), padding=(dp(6), dp(6)))


class CameraSetupOverlay(FloatLayout):
    """Select the existing supported camera backend/device and reconnect."""

    def __init__(self, screen, app, **kwargs):
        super().__init__(**kwargs)
        self.screen = screen
        self.app = app
        self._closed = False
        with self.canvas.before:
            Color(0, 0, 0, 0.72)
            self._bg = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._update_bg, size=self._update_bg)

        card = BoxLayout(orientation='vertical', size_hint=(0.86, 0.78),
                         pos_hint={'center_x': 0.5, 'center_y': 0.5},
                         padding=dp(16), spacing=dp(8))
        with card.canvas.before:
            Color(*PANEL_COLOR)
            self._card_rect = Rectangle(pos=card.pos, size=card.size)
        card.bind(pos=self._update_card, size=self._update_card)

        card.add_widget(_label('CAMERA SETUP', height=dp(30), bold=True,
                               color=screens.hex_to_rgba('#f0b84b'), halign='center'))
        status = self.app.get_camera_status() if hasattr(self.app, 'get_camera_status') else {}
        card.add_widget(_label(
            'gphoto2 = USB tethering for DSLR/mirrorless (full-res sensor stills, real flash). '
            'opencv = webcam/capture card (video frames). auto = tethered camera if plugged in, '
            'otherwise webcam.', height=dp(58), color=TEXT_COLOR))

        values = read_camera_settings(app_paths.config_path())
        current = getattr(self.app, '_camera_settings', None)
        if current is not None:
            values = {'backend': current.backend, 'model': current.model,
                      'port': current.port, 'opencv_index': current.opencv_index}
        form = GridLayout(cols=2, size_hint=(1, None), height=dp(160), spacing=dp(6))
        form.add_widget(_label('Backend', height=dp(30)))
        self.backend_spinner = Spinner(
            text=values.get('backend') or 'gphoto2',
            values=['gphoto2', 'auto', 'opencv'],
            size_hint=(1, None), height=dp(32), font_size=screens.SMALL_FONT())
        form.add_widget(self.backend_spinner)
        self._field(form, 'Model', 'model_input', values.get('model') or '')
        self._field(form, 'USB port', 'port_input', values.get('port') or '')
        self._field(form, 'Webcam index', 'opencv_input', values.get('opencv_index', -1))
        card.add_widget(form)

        self.status_label = _label('', height=dp(44), color=screens.hex_to_rgba('#f0b84b'))
        card.add_widget(self.status_label)
        self.set_status(status.get('message') or 'Camera status unavailable; check USB/camera mode.')

        buttons = BoxLayout(size_hint=(1, None), height=dp(44), spacing=dp(8))
        buttons.add_widget(_button('SAVE + RECONNECT', self.on_apply,
                                   color=screens.CONFIRM_COLOR, width=dp(190)))
        buttons.add_widget(_button('DATA FOLDER', lambda *_: self._open_folder(app_paths.data_root()),
                                   color=screens.SHARE_COLOR, width=dp(140)))
        buttons.add_widget(_button('LOGS', lambda *_: self._open_folder(app_paths.logs_dir()),
                                   color=screens.SHARE_COLOR, width=dp(100)))
        buttons.add_widget(_button('CLOSE', self.close, color=screens.CANCEL_COLOR, width=dp(100)))
        card.add_widget(buttons)
        self.add_widget(card)

    def _field(self, form, label, attribute, value):
        form.add_widget(_label(label, height=dp(30)))
        field = _input(value)
        setattr(self, attribute, field)
        form.add_widget(field)

    def _update_bg(self, *args):
        self._bg.pos = self.pos
        self._bg.size = self.size

    def _update_card(self, instance, *args):
        self._card_rect.pos = instance.pos
        self._card_rect.size = instance.size

    def set_status(self, message, error=False):
        self.status_label.text = str(message)
        self.status_label.color = (screens.hex_to_rgba('#ff6b6b') if error
                                   else TEXT_COLOR)

    def _open_folder(self, path):
        try:
            subprocess.Popen(['open', str(path)])
            self.set_status(f'Opened {path}')
        except Exception as exc:
            self.set_status(f'Could not open {path}: {exc}', error=True)

    def on_apply(self, *args):
        try:
            settings = validate_setup_values(
                self.backend_spinner.text.strip(),
                self.model_input.text.strip(),
                self.port_input.text.strip(),
                self.opencv_input.text.strip() or -1,
            )
        except Exception as exc:
            self.set_status(str(exc), error=True)
            return
        self.set_status('Saving camera selection and reconnecting...')
        app = self.app

        def work():
            try:
                ok, message = app.apply_camera_settings(settings)
            except Exception as exc:  # never let setup crash the kiosk
                ok, message = False, str(exc)
            Clock.schedule_once(lambda dt: self._finish(ok, message), 0)

        threading.Thread(target=work, name='camera-setup-reconnect', daemon=True).start()

    def _finish(self, ok, message):
        if self._closed:
            return
        if ok:
            self.set_status(message or 'Camera ready.')
            refresh = getattr(self.screen, 'refresh', None)
            if callable(refresh):
                refresh()
            Clock.schedule_once(lambda dt: self.close(), 1.2)
        else:
            self.set_status(message or 'Camera selected but unavailable.', error=True)
            refresh = getattr(self.screen, 'refresh', None)
            if callable(refresh):
                refresh()

    def close(self, *args):
        if self._closed:
            return
        self._closed = True
        if self.parent is not None:
            self.parent.remove_widget(self)
