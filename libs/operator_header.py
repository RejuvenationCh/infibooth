"""Shared global operator header used by the workspace, editor and Events."""
from __future__ import annotations

import time

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.label import Label
from kivy.uix.widget import Widget

from libs import ui_v2
from libs.version import APP_VERSION

NAV_ITEMS = (
    ('capture', 'Capture'),
    ('frames', 'Frames'),
    ('events', 'Events'),
    ('sessions', 'Sessions'),
    ('camera', 'Camera'),
)


class OperatorHeader(BoxLayout):
    """One identical top bar for every operator surface.

    The header owns no navigation policy: ``on_navigate(key)`` decides where a
    tab goes, so the workspace, editor and Events screen can each preserve their
    own leave/dirty guards.
    """

    def __init__(self, app, active='capture', on_navigate=None,
                 on_photos=None, **kwargs):
        kwargs.setdefault('orientation', 'horizontal')
        kwargs.setdefault('size_hint', (1, None))
        kwargs.setdefault('height', dp(52))
        kwargs.setdefault('spacing', dp(12))
        kwargs.setdefault('padding', (dp(16), 0, dp(16), 0))
        super().__init__(**kwargs)
        self.app = app
        self.active = active
        self.on_navigate = on_navigate
        self.on_photos = on_photos

        from kivy.graphics import Color, Rectangle
        with self.canvas.before:
            Color(*ui_v2.PAPER_4)
            self._background = Rectangle(pos=self.pos, size=self.size)
        with self.canvas.after:
            self._rule_color = ui_v2.RULE
            self._rule_color_obj = Color(*self._rule_color)
            self._rule = Rectangle(pos=self.pos, size=(self.width, dp(1)))
        self.bind(pos=self._sync_rule, size=self._sync_rule)

        brand = FloatLayout(size_hint=(None, None), width=dp(168),
                            height=dp(32), pos_hint={'center_y': 0.5})
        self.brand_box = brand
        self.brand_mark = ui_v2.Panel(
            fill=ui_v2.RED, line=ui_v2.RED, size_hint=(None, None),
            size=(dp(9), dp(9)), pos_hint={'x': 0, 'center_y': 0.5})
        brand.add_widget(self.brand_mark)
        brand.add_widget(Label(
            text='InfiBooth', size_hint=(None, None), size=(dp(110), dp(34)),
            pos_hint={'x': 0.12, 'center_y': 0.5}, color=ui_v2.INK,
            font_name=ui_v2.FONT_DISPLAY_BOLD, font_size=ui_v2.fs(18),
            halign='left', valign='middle', shorten=True, max_lines=1))
        self.add_widget(brand)

        nav = BoxLayout(size_hint=(None, None), width=dp(430), height=dp(32),
                        spacing=dp(2), pos_hint={'center_y': 0.5})
        self.nav_buttons = {}
        for key, text in NAV_ITEMS:
            button = ui_v2.TabButton(text, size_hint=(1, 1), active=(key == active))
            button.bind(on_release=lambda _b, p=key: self._navigate(p))
            self.nav_buttons[key] = button
            nav.add_widget(button)
        self.nav = nav
        self.add_widget(nav)
        self.add_widget(Widget(size_hint=(1, 1)))

        camera_box = BoxLayout(size_hint=(None, None), width=dp(250),
                               height=dp(32), spacing=dp(7),
                               pos_hint={'center_y': 0.5})
        self.camera_dot = ui_v2.Panel(
            fill=ui_v2.INK_3, line=ui_v2.INK_3, size_hint=(None, None),
            size=(dp(6), dp(6)), pos_hint={'center_y': 0.5})
        camera_box.add_widget(self.camera_dot)
        self.camera_badge = Label(
            text='', size_hint=(1, 1), color=ui_v2.INK_2,
            font_name=ui_v2.FONT_BODY, font_size=ui_v2.fs(13),
            halign='left', valign='middle', shorten=True,
            shorten_from='right', max_lines=1)
        self.camera_badge.bind(
            size=lambda inst, value: setattr(
                inst, 'text_size', (max(1, value[0]), max(1, value[1]))))
        camera_box.add_widget(self.camera_badge)
        self.camera_box = camera_box
        self.add_widget(camera_box)

        self.version_label = Label(
            text=f'v{APP_VERSION}', size_hint=(None, None),
            size=(dp(52), dp(30)), pos_hint={'center_y': 0.5},
            color=ui_v2.INK_3, font_name=ui_v2.FONT_MONO,
            font_size=ui_v2.fs(10.5), halign='right', valign='middle',
            shorten=True, max_lines=1, text_size=(dp(48), dp(30)))
        self.add_widget(self.version_label)

        self.clock_label = Label(
            text='', size_hint=(None, None), size=(dp(84), dp(32)),
            pos_hint={'center_y': 0.5}, color=ui_v2.INK_2,
            font_name=ui_v2.FONT_MONO, font_size=ui_v2.fs(11.5),
            halign='right', valign='middle')
        self.clock_label.opacity = 0
        self.add_widget(self.clock_label)

        self.photos_button = ui_v2.PaperButton(
            'Open photos', size_hint=(None, None), size=(dp(112), dp(32)),
            fill=ui_v2.TRANSPARENT, line=ui_v2.RULE_STRONG,
            color=ui_v2.INK, font=ui_v2.FONT_BODY, font_size=12)
        self.photos_button.bind(on_release=self._photos)
        self.photos_button.pos_hint = {'center_y': 0.5}
        self.add_widget(self.photos_button)

        self._clock = Clock.schedule_interval(self._tick, 1.0)
        self._tick(0)
        self.refresh_camera()
        Window.bind(size=self._resize)
        self.bind(size=self._resize)
        self._resize(None, self.size)

    def _sync_rule(self, *_args):
        self._background.pos = self.pos
        self._background.size = self.size
        self._rule.pos = (self.x, self.y)
        self._rule.size = (self.width, dp(1))

    def _tick(self, *_args):
        self.clock_label.text = time.strftime('%H:%M:%S')
        self.refresh_camera()

    def _navigate(self, key):
        if callable(self.on_navigate):
            self.on_navigate(key)

    def _photos(self, *_args):
        if callable(self.on_photos):
            self.on_photos()
        else:
            open_photos = getattr(self.app, 'open_photo_folder', None)
            if callable(open_photos):
                open_photos()

    def set_active(self, key):
        self.active = key
        for name, button in self.nav_buttons.items():
            button.active = (name == key)

    def on_parent(self, _instance, parent):
        if parent is None:
            Window.unbind(size=self._resize)
            if getattr(self, '_clock', None) is not None:
                self._clock.cancel()
                self._clock = None
        else:
            Window.unbind(size=self._resize)
            Window.bind(size=self._resize)
            if getattr(self, '_clock', None) is None:
                self._clock = Clock.schedule_interval(self._tick, 1.0)

    def refresh_camera(self, camera=None):
        if camera is None:
            try:
                camera = self.app.get_camera_status() or {}
            except Exception:
                camera = {}
        model = camera.get('model') or camera.get('name') or 'Camera'
        backend = camera.get('backend') or ''
        if camera.get('available'):
            colour, state = ui_v2.GREEN, 'connected'
        elif camera.get('connecting'):
            colour, state = ui_v2.AMBER, 'connecting…'
        else:
            colour, state = ui_v2.ERROR, 'unavailable'
        try:
            self.camera_dot._fill_color.rgba = colour
            self.camera_dot._line_color.rgba = colour
        except Exception:
            pass
        self.camera_badge.color = ui_v2.INK_2 if state == 'connected' else colour
        self.camera_badge.text = model if state == 'connected' else f'{model} · {state}'

    def _resize(self, _window, size):
        if not self.width:
            return
        compact = self.width < dp(1120)
        self.height = dp(44 if compact else 52)
        self.padding = (dp(12 if compact else 16), 0,
                        dp(12 if compact else 16), 0)
        self.spacing = dp(8 if compact else 12)
        self.brand_box.width = dp(116 if compact else 130)
        self.nav.width = dp(360 if compact else 410)
        for button in self.nav_buttons.values():
            button.font_size = ui_v2.fs(12 if compact else 13)
        self.camera_box.width = dp(180 if compact else 220)
        self.camera_badge.font_size = ui_v2.fs(12 if compact else 13)
        self.clock_label.width = 0
        self.clock_label.font_size = ui_v2.fs(11.5 if compact else 12)
        self.version_label.width = dp(48 if compact else 56)
        self.version_label.font_size = ui_v2.fs(9.5 if compact else 10.5)
        self.photos_button.width = dp(108 if compact else 112)
        self.photos_button.font_size = ui_v2.fs(11.5 if compact else 12)


def build_global_header(app, active, on_navigate, on_photos=None):
    return OperatorHeader(app, active=active, on_navigate=on_navigate,
                          on_photos=on_photos)
