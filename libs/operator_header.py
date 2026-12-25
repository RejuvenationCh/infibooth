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
                 on_photos=None, on_customize=None, **kwargs):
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
        self.on_customize = on_customize

        from kivy.graphics import Color, Line, Rectangle, RoundedRectangle
        with self.canvas.before:
            Color(*ui_v2.BG_PANEL)
            self._background = Rectangle(pos=self.pos, size=self.size)
        with self.canvas.after:
            self._rule_color = ui_v2.RULE
            self._rule_color_obj = Color(*self._rule_color)
            self._rule = Rectangle(pos=self.pos, size=(self.width, dp(1)))
        self.bind(pos=self._sync_rule, size=self._sync_rule)

        brand = FloatLayout(size_hint=(None, None), width=dp(120),
                            height=dp(32), pos_hint={'center_y': 0.5})
        self.brand_box = brand
        # Keep brand_mark attribute for test compatibility without decorative accent square.
        self.brand_mark = ui_v2.Panel(
            fill=ui_v2.TRANSPARENT, line=ui_v2.TRANSPARENT, size_hint=(None, None),
            size=(0, 0), pos_hint={'x': 0, 'center_y': 0.5})
        brand.add_widget(self.brand_mark)
        brand.add_widget(Label(
            text='InfiBooth', size_hint=(None, None), size=(dp(116), dp(34)),
            pos_hint={'x': 0, 'center_y': 0.5}, color=ui_v2.INK,
            font_name=ui_v2.FONT_DISPLAY_BOLD, font_size=ui_v2.fs(17),
            halign='left', valign='middle', shorten=True, max_lines=1))
        self.add_widget(brand)

        nav = BoxLayout(size_hint=(None, None), width=dp(410), height=dp(34),
                        spacing=dp(2), padding=(dp(3), dp(3), dp(3), dp(3)),
                        pos_hint={'center_y': 0.5})
        with nav.canvas.before:
            self._nav_tray_color = Color(*ui_v2.BG_RAISED)
            self._nav_tray = RoundedRectangle(pos=nav.pos, size=nav.size, radius=[dp(8)])
        nav.bind(pos=lambda inst, *_: setattr(self._nav_tray, 'pos', inst.pos),
                 size=lambda inst, *_: setattr(self._nav_tray, 'size', inst.size))
        self.nav_buttons = {}
        for key, text in NAV_ITEMS:
            button = ui_v2.TabButton(text, size_hint=(1, 1), active=(key == active))
            button.bind(on_release=lambda _b, p=key: self._navigate(p))
            self.nav_buttons[key] = button
            nav.add_widget(button)
        self.nav = nav
        self.add_widget(nav)
        self.add_widget(Widget(size_hint=(1, 1)))

        camera_box = BoxLayout(size_hint=(None, None), width=dp(210),
                               height=dp(30), spacing=dp(7),
                               padding=(dp(10), 0, dp(10), 0),
                               pos_hint={'center_y': 0.5})
        with camera_box.canvas.before:
            self._camera_pill_bg_color = Color(*ui_v2.BG_RAISED)
            self._camera_pill_rect = RoundedRectangle(
                pos=camera_box.pos, size=camera_box.size, radius=[dp(7)])
            self._camera_pill_border_color = Color(*ui_v2.TRANSPARENT)
            self._camera_pill_line = Line(
                rounded_rectangle=(camera_box.x, camera_box.y,
                                   camera_box.width, camera_box.height, dp(7)),
                width=1)
        camera_box.bind(pos=self._sync_camera_pill, size=self._sync_camera_pill)
        camera_box.bind(on_touch_down=self._on_camera_pill_touch)
        self.camera_dot = ui_v2.Panel(
            fill=ui_v2.INK_3, line=ui_v2.INK_3, size_hint=(None, None),
            size=(dp(7), dp(7)), pos_hint={'center_y': 0.5})
        camera_box.add_widget(self.camera_dot)
        self.camera_badge = Label(
            text='', size_hint=(1, 1), color=ui_v2.INK_2,
            font_name=ui_v2.FONT_BODY, font_size=ui_v2.fs(12.5),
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
            size=(dp(48), dp(30)), pos_hint={'center_y': 0.5},
            color=ui_v2.INK_3, font_name=ui_v2.FONT_MONO,
            font_size=ui_v2.fs(10.5), halign='right', valign='middle',
            shorten=True, max_lines=1, text_size=(dp(46), dp(30)))
        self.add_widget(self.version_label)

        self.clock_label = Label(
            text='', size_hint=(None, None), size=(0, dp(32)),
            pos_hint={'center_y': 0.5}, color=ui_v2.INK_2,
            font_name=ui_v2.FONT_MONO, font_size=ui_v2.fs(11.5),
            halign='right', valign='middle')
        self.clock_label.opacity = 0
        self.add_widget(self.clock_label)

        self.customize_button = ui_v2.PaperButton(
            '', size_hint=(None, None), size=(dp(32), dp(32)),
            fill=ui_v2.BG_RAISED, line=ui_v2.TRANSPARENT,
            color=ui_v2.INK, font=ui_v2.FONT_BODY, font_size=12)
        self.customize_button.bind(on_release=self._customize)
        self.customize_button.pos_hint = {'center_y': 0.5}
        self._draw_settings_gear(self.customize_button)
        self.customize_button.bind(pos=self._draw_settings_gear,
                                   size=self._draw_settings_gear)
        self.add_widget(self.customize_button)

        self.photos_button = ui_v2.PaperButton(
            'Open photos', size_hint=(None, None), size=(dp(106), dp(32)),
            fill=ui_v2.TRANSPARENT, line=ui_v2.TRANSPARENT,
            color=ui_v2.INK_2, font=ui_v2.FONT_BODY, font_size=12)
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

    def _sync_camera_pill(self, inst, *_args):
        radius = dp(7)
        self._camera_pill_rect.pos = inst.pos
        self._camera_pill_rect.size = inst.size
        self._camera_pill_rect.radius = [radius]
        self._camera_pill_line.rounded_rectangle = (
            inst.x, inst.y, inst.width, inst.height, radius)

    def _on_camera_pill_touch(self, inst, touch):
        if inst.collide_point(*touch.pos):
            self._navigate('camera')
            return True
        return False

    @staticmethod
    def _draw_settings_gear(btn, *_args):
        import math
        from kivy.graphics import Color, Line
        btn.canvas.after.clear()
        cx, cy = btn.center_x, btn.center_y
        r_inner = dp(3.0)
        r_outer = dp(6.2)
        r_tip = dp(8.2)
        with btn.canvas.after:
            Color(*ui_v2.INK)
            Line(circle=(cx, cy, r_inner), width=1.3)
            Line(circle=(cx, cy, r_outer), width=1.3)
            for i in range(8):
                ang = i * (math.pi / 4.0)
                x1 = cx + math.cos(ang) * r_outer
                y1 = cy + math.sin(ang) * r_outer
                x2 = cx + math.cos(ang) * r_tip
                y2 = cy + math.sin(ang) * r_tip
                Line(points=[x1, y1, x2, y2], width=1.5)

    def _customize(self, *_args):
        if callable(self.on_customize):
            self.on_customize()
            return
        try:
            from libs.workspace_dock import StudioCustomizeModal
            StudioCustomizeModal().open()
        except Exception:
            pass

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
        self.padding = (dp(10 if compact else 16), 0,
                        dp(10 if compact else 16), 0)
        self.spacing = dp(6 if compact else 10)
        self.brand_box.width = dp(110 if compact else 130)
        self.nav.width = dp(335 if compact else 400)
        for button in self.nav_buttons.values():
            button.font_size = ui_v2.fs(12 if compact else 13)
        self.camera_box.width = dp(164 if compact else 210)
        self.camera_badge.font_size = ui_v2.fs(11.5 if compact else 12.5)
        self.clock_label.width = 0
        self.clock_label.font_size = ui_v2.fs(11.5 if compact else 12)
        self.version_label.width = dp(44 if compact else 52)
        self.version_label.font_size = ui_v2.fs(9.5 if compact else 10.5)
        self.customize_button.width = dp(32)
        self.customize_button.height = dp(32)
        self.photos_button.width = dp(98 if compact else 108)
        self.photos_button.font_size = ui_v2.fs(11.5 if compact else 12)


def build_global_header(app, active, on_navigate, on_photos=None,
                        on_customize=None):
    return OperatorHeader(app, active=active, on_navigate=on_navigate,
                          on_photos=on_photos, on_customize=on_customize)
