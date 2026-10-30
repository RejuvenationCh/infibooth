"""InfiBooth in-app desktop layout editor (Kivy).

Edits the existing layout-v2 document through ``libs.layout_editor_model`` and previews
with the real ``TemplateCollage`` renderer, so the on-screen preview and the booth output
share one rendering path. No browser/webview involved.
"""

from __future__ import annotations

import io
import os
import threading
import time
from pathlib import Path

import cv2
from kivy.clock import Clock
from kivy.core.image import Image as CoreImage
from kivy.core.window import Window
from kivy.graphics import Color, Line, Rectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.filechooser import FileChooserListView
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput

import libs.screens as screens
from libs import app_paths
from libs.kivywidgets import ResizeLabel, RoundedButton
from libs.layout_editor_model import LayoutEditorError, LayoutEditorModel

EDITOR_COLOR = screens.BACKGROUND_COLOR
PANEL_COLOR = (0.10, 0.16, 0.22, 1)
CANVAS_COLOR = (0.05, 0.08, 0.11, 1)
TEXT_COLOR = (0.93, 0.93, 0.93, 1)
HANDLE_SIZE = dp(9)
HANDLE_HIT = dp(16)
PREVIEW_DEBOUNCE = 0.12


def _tint(hex_color):
    return screens.hex_to_rgba(hex_color)


def _make_button(text, on_release, color=None, width=dp(112), height=dp(38), font_size=None):
    button = RoundedButton(
        text=text,
        size_hint=(None, None),
        size=(width, height),
        background_color=color or screens.CONFIRM_COLOR,
        font_size=font_size or screens.SMALL_FONT(),
        bold=True,
        halign='center',
        valign='middle',
    )
    button.bind(size=button.setter('text_size'))
    button.bind(on_release=on_release)
    return button


def _label(text, size_hint=(1, None), height=dp(22), font_size=None, bold=False,
           color=TEXT_COLOR, halign='left', width=None):
    if width:
        size_hint = (None, 1)
    label = Label(
        text=text,
        size_hint=size_hint,
        width=width or 0,
        height=height,
        color=color,
        bold=bold,
        font_size=font_size or screens.SMALL_FONT(),
        halign=halign,
        valign='middle',
    )
    label.bind(size=label.setter('text_size'))
    return label


def _text_input(text='', width=None, height=dp(32), multiline=False):
    widget = TextInput(
        text=str(text),
        multiline=multiline,
        size_hint_x=None if width else 1,
        width=width or 0,
        height=height,
        size_hint_y=None,
        font_size=screens.SMALL_FONT(),
        padding=(dp(6), dp(6)),
    )
    return widget


class SimpleTouch:
    """Minimal stand-in for a Kivy MotionEvent used by the scripted GUI check."""

    def __init__(self, x, y, button='left'):
        self.x = x
        self.y = y
        self.button = button
        self.ud = {}
        self.grab_current = None

    @property
    def pos(self):
        return (self.x, self.y)

    def grab(self, widget):
        self.grab_current = widget

    def ungrab(self, widget=None):
        self.grab_current = None

    def move(self, x, y):
        self.x, self.y = x, y


class ArtworkPickerOverlay(FloatLayout):
    """In-app desktop file picker for PNG/JPEG artwork."""

    def __init__(self, editor, layer, start_path=None, **kwargs):
        super().__init__(**kwargs)
        self.editor = editor
        self.layer = layer
        self._closed = False
        self._selected = None
        with self.canvas.before:
            Color(0, 0, 0, 0.72)
            self._bg = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._update_bg, size=self._update_bg)

        card = BoxLayout(
            orientation='vertical',
            size_hint=(0.86, 0.88),
            pos_hint={'center_x': 0.5, 'center_y': 0.5},
            padding=dp(14),
            spacing=dp(8),
        )
        with card.canvas.before:
            Color(1, 1, 1, 1)
            self._card_rect = Rectangle(pos=card.pos, size=card.size)
        card.bind(pos=self._update_card, size=self._update_card)

        card.add_widget(_label(
            f'IMPORT {layer.upper()} ARTWORK (PNG/JPEG)', height=dp(28),
            font_size=screens.NORMAL_FONT(), bold=True, color=(0, 0, 0, 1), halign='center'))
        chooser_path = str(start_path) if start_path and os.path.isdir(str(start_path)) else str(Path.home())
        self.chooser = FileChooserListView(
            path=chooser_path,
            filters=['*.png', '*.jpg', '*.jpeg', '*.PNG', '*.JPG', '*.JPEG'],
            dirselect=False,
            size_hint=(1, 1),
        )
        self.chooser.bind(selection=self._on_selection)
        card.add_widget(self.chooser)
        self.selection_label = _label('Select an image file', height=dp(22), color=(0.2, 0.2, 0.2, 1))
        card.add_widget(self.selection_label)
        actions = BoxLayout(orientation='horizontal', size_hint=(1, None), height=dp(42), spacing=dp(10))
        actions.add_widget(_make_button('CANCEL', self.close, color=screens.CANCEL_COLOR))
        actions.add_widget(_make_button('IMPORT', self.import_selected, color=screens.CONFIRM_COLOR))
        card.add_widget(actions)
        self.add_widget(card)

    def _update_bg(self, *args):
        self._bg.pos = self.pos
        self._bg.size = self.size

    def _update_card(self, instance, *args):
        self._card_rect.pos = instance.pos
        self._card_rect.size = instance.size

    def _on_selection(self, chooser, selection):
        self._selected = selection[0] if selection else None
        self.selection_label.text = os.path.basename(self._selected) if self._selected else 'Select an image file'

    def select_path(self, path):
        """Used by the scripted GUI check after navigating the real FileChooser."""
        self.chooser.path = os.path.dirname(path)
        self.chooser.selection = [path]
        self._on_selection(self.chooser, [path])
        return self._selected

    def import_selected(self, *args):
        if not self._selected:
            return False
        self.editor.import_artwork_path(self._selected, self.layer)
        self.close()
        return True

    def close(self, *args):
        if self._closed:
            return
        self._closed = True
        self.editor.dismiss_overlay(self)


class LayoutListOverlay(FloatLayout):
    """In-app list of saved layouts: open/duplicate existing ones."""

    def __init__(self, editor, **kwargs):
        super().__init__(**kwargs)
        self.editor = editor
        self._closed = False
        with self.canvas.before:
            Color(0, 0, 0, 0.72)
            self._bg = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._update_bg, size=self._update_bg)
        card = BoxLayout(
            orientation='vertical', size_hint=(0.72, 0.8),
            pos_hint={'center_x': 0.5, 'center_y': 0.5}, padding=dp(14), spacing=dp(8),
        )
        with card.canvas.before:
            Color(1, 1, 1, 1)
            self._card_rect = Rectangle(pos=card.pos, size=card.size)
        card.bind(pos=self._update_card, size=self._update_card)
        card.add_widget(_label('OPEN LAYOUT', height=dp(30), font_size=screens.NORMAL_FONT(),
                               bold=True, color=(0, 0, 0, 1), halign='center'))
        scroll = ScrollView(size_hint=(1, 1))
        grid = GridLayout(cols=1, spacing=dp(6), size_hint_y=None)
        grid.bind(minimum_height=grid.setter('height'))
        layouts = self.editor.model.list_layouts()
        if not layouts:
            grid.add_widget(_label('No saved layouts yet - create one with NEW.',
                                   height=dp(30), color=(0.2, 0.2, 0.2, 1)))
        for entry in layouts:
            label = entry['name'] or entry['filename']
            if entry.get('error'):
                label = f"{entry['filename']} (unreadable)"
            grid.add_widget(_make_button(
                f"OPEN  {label}", lambda _b, f=entry['filename']: self._open(f),
                color=screens.SHARE_COLOR, width=dp(420), height=dp(36),
                font_size=screens.TINY_FONT()))
        scroll.add_widget(grid)
        card.add_widget(scroll)
        card.add_widget(_make_button('CANCEL', self.close, color=screens.CANCEL_COLOR))
        self.add_widget(card)

    def _update_bg(self, *args):
        self._bg.pos = self.pos
        self._bg.size = self.size

    def _update_card(self, instance, *args):
        self._card_rect.pos = instance.pos
        self._card_rect.size = instance.size

    def _open(self, filename):
        self.editor.open_layout(filename)
        self.close()

    def close(self, *args):
        if self._closed:
            return
        self._closed = True
        self.editor.dismiss_overlay(self)


class ConfirmOverlay(FloatLayout):
    """Small unsaved-changes confirmation."""

    def __init__(self, editor, message, confirm_text, on_confirm, **kwargs):
        super().__init__(**kwargs)
        self.editor = editor
        self._on_confirm = on_confirm
        self._closed = False
        with self.canvas.before:
            Color(0, 0, 0, 0.72)
            self._bg = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._update_bg, size=self._update_bg)
        card = BoxLayout(
            orientation='vertical', size_hint=(0.62, 0.34),
            pos_hint={'center_x': 0.5, 'center_y': 0.5}, padding=dp(16), spacing=dp(12),
        )
        with card.canvas.before:
            Color(0.14, 0.2, 0.27, 1)
            self._card_rect = Rectangle(pos=card.pos, size=card.size)
        card.bind(pos=self._update_card, size=self._update_card)
        card.add_widget(_label(message, height=dp(60), font_size=screens.SMALL_FONT(),
                               bold=True, halign='center', color=TEXT_COLOR))
        actions = BoxLayout(size_hint=(1, None), height=dp(40), spacing=dp(12))
        actions.add_widget(_make_button('CANCEL', self.close, color=screens.CANCEL_COLOR))
        actions.add_widget(_make_button(confirm_text, self._confirm, color=screens.HOME_COLOR))
        card.add_widget(actions)
        self.add_widget(card)

    def _update_bg(self, *args):
        self._bg.pos = self.pos
        self._bg.size = self.size

    def _update_card(self, instance, *args):
        self._card_rect.pos = instance.pos
        self._card_rect.size = instance.size

    def _confirm(self, *args):
        callback = self._on_confirm
        self.close()
        if callback:
            callback()

    def close(self, *args):
        if self._closed:
            return
        self._closed = True
        self.editor.dismiss_overlay(self)


class EditorCanvas(FloatLayout):
    """Zoom-to-fit canvas: rendered composition underneath draggable slot overlays."""

    def __init__(self, editor, **kwargs):
        super().__init__(**kwargs)
        self.editor = editor
        self.preview = Image(fit_mode='fill', allow_stretch=True)
        self.preview.size_hint = (None, None)
        self.add_widget(self.preview)
        self._fit = None
        self._handles = []
        self._drag = None
        self._slot_labels = []
        self.bind(pos=self._layout_preview, size=self._layout_preview)

    # -- geometry -----------------------------------------------------------

    def _layout_preview(self, *args):
        page = self.editor.model.layout['page']
        page_w = max(1, int(page['width']))
        page_h = max(1, int(page['height']))
        padding = dp(14)
        width = max(dp(40), self.width - 2 * padding)
        height = max(dp(40), self.height - 2 * padding)
        scale = max(0.005, min(width / page_w, height / page_h))
        image_w, image_h = page_w * scale, page_h * scale
        x = (self.width - image_w) / 2
        y = (self.height - image_h) / 2
        self._fit = (x, y, image_w, image_h, scale)
        self.preview.pos = (x, y)
        self.preview.size = (image_w, image_h)
        self._redraw_overlay()

    def _doc_to_widget(self, x, y, width=0, height=0):
        if not self._fit:
            self._layout_preview()
        fx, fy, fw, fh, scale = self._fit
        return (fx + x * scale,
                fy + fh - (y + height) * scale,
                max(1, width * scale),
                max(1, height * scale))

    def _widget_to_doc(self, px, py):
        if not self._fit:
            self._layout_preview()
        fx, fy, fw, fh, scale = self._fit
        return ((px - fx) / scale, (fy + fh - py) / scale)

    def fit(self):
        self._layout_preview()

    def set_preview_texture(self, texture):
        self.preview.texture = texture
        self._redraw_overlay()

    # -- overlay ------------------------------------------------------------

    def _redraw_overlay(self):
        self.canvas.after.clear()
        if not self._fit:
            return
        fx, fy, fw, fh, scale = self._fit
        with self.canvas.after:
            Color(1, 1, 1, 0.9)
            Line(rectangle=(fx, fy, fw, fh), width=1.1)
        slots = self.editor.model.layout.get('photos') or []
        selected = self.editor.selected_slot
        self._handles = []
        for label in self._slot_labels:
            if label.parent is self:
                self.remove_widget(label)
        self._slot_labels = []
        for index, slot in enumerate(slots):
            color = screens.BORDER_COLOR if index != selected else _tint('#f0b84b')
            slot_x, slot_y, slot_w, slot_h = self._doc_to_widget(
                slot['x'], slot['y'], slot['width'], slot['height'])
            with self.canvas.after:
                Color(*color)
                Line(rectangle=(slot_x, slot_y, slot_w, slot_h), width=2 if index == selected else 1.2)
                Color(0, 0, 0, 0.25)
                Rectangle(pos=(slot_x, slot_y + slot_h - dp(18)),
                          size=(dp(64), dp(18)))
                Color(1, 1, 1, 1)
            label = Label(text=f"#{index + 1} photo {slot.get('source', index) + 1}",
                          font_size=screens.TINY_FONT(), color=(1, 1, 1, 1),
                          pos=(slot_x + dp(3), slot_y + slot_h - dp(17)), size=(dp(120), dp(16)))
            self.add_widget(label)
            self._slot_labels.append(label)
            if index == selected:
                handle = HANDLE_SIZE
                positions = [
                    ('nw', slot_x, slot_y + slot_h), ('n', slot_x + slot_w / 2, slot_y + slot_h),
                    ('ne', slot_x + slot_w, slot_y + slot_h), ('e', slot_x + slot_w, slot_y + slot_h / 2),
                    ('se', slot_x + slot_w, slot_y), ('s', slot_x + slot_w / 2, slot_y),
                    ('sw', slot_x, slot_y), ('w', slot_x, slot_y + slot_h / 2),
                ]
                with self.canvas.after:
                    for mode, hx, hy in positions:
                        Color(1, 1, 1, 1)
                        Rectangle(pos=(hx - handle / 2, hy - handle / 2), size=(handle, handle))
                        Color(0.1, 0.1, 0.1, 1)
                        Line(rectangle=(hx - handle / 2, hy - handle / 2, handle, handle), width=1)
                self._handles = [(mode, hx, hy) for mode, hx, hy in positions]

    # -- touch --------------------------------------------------------------

    def _slot_at(self, doc_x, doc_y):
        slots = self.editor.model.layout.get('photos') or []
        for index in range(len(slots) - 1, -1, -1):
            slot = slots[index]
            if (slot['x'] <= doc_x <= slot['x'] + slot['width']
                    and slot['y'] <= doc_y <= slot['y'] + slot['height']):
                return index
        return None

    def _local_touch_pos(self, touch):
        # Kivy delivers window coordinates; the canvas geometry is local.
        return self.to_local(touch.x, touch.y)

    def on_touch_down(self, touch):
        if not self._fit:
            return super().on_touch_down(touch)
        local_x, local_y = self._local_touch_pos(touch)
        if not (0 <= local_x <= self.width and 0 <= local_y <= self.height):
            return super().on_touch_down(touch)
        for mode, hx, hy in self._handles:
            if abs(local_x - hx) <= HANDLE_HIT and abs(local_y - hy) <= HANDLE_HIT:
                self._start_drag(touch, mode)
                return True
        doc_x, doc_y = self._widget_to_doc(local_x, local_y)
        index = self._slot_at(doc_x, doc_y)
        if index is not None:
            self.editor.select_slot(index)
            self._start_drag(touch, 'move')
            return True
        return False

    def _start_drag(self, touch, mode):
        slot = self.editor.model.layout['photos'][self.editor.selected_slot]
        self.editor.model.begin_gesture()
        local_x, local_y = self._local_touch_pos(touch)
        doc_x, doc_y = self._widget_to_doc(local_x, local_y)
        self._drag = {
            'mode': mode,
            'index': self.editor.selected_slot,
            'start_doc': (doc_x, doc_y),
            'start_slot': {key: int(slot[key]) for key in ('x', 'y', 'width', 'height')},
        }
        if hasattr(touch, 'grab'):
            touch.grab(self)

    def on_touch_move(self, touch):
        if self._drag is None or getattr(touch, 'grab_current', None) is not self:
            return super().on_touch_move(touch)
        local_x, local_y = self._local_touch_pos(touch)
        doc_x, doc_y = self._widget_to_doc(local_x, local_y)
        start_x, start_y = self._drag['start_doc']
        dx, dy = doc_x - start_x, doc_y - start_y
        slot = self._drag['start_slot']
        page = self.editor.model.layout['page']
        index = self._drag['index']
        mode = self._drag['mode']
        x, y, width, height = slot['x'], slot['y'], slot['width'], slot['height']
        if mode == 'move':
            x = int(round(max(0, min(page['width'] - width, slot['x'] + dx))))
            y = int(round(max(0, min(page['height'] - height, slot['y'] + dy))))
        else:
            right, bottom = slot['x'] + slot['width'], slot['y'] + slot['height']
            if 'w' in mode:
                x = int(round(min(right - 1, max(0, slot['x'] + dx))))
                width = right - x
            if 'e' in mode:
                width = int(round(max(1, min(page['width'] - slot['x'], slot['width'] + dx))))
            if 'n' in mode:
                y = int(round(min(bottom - 1, max(0, slot['y'] + dy))))
                height = bottom - y
            if 's' in mode:
                height = int(round(max(1, min(page['height'] - slot['y'], slot['height'] + dy))))
        self.editor.model.set_slot_geometry(
            index, x=x, y=y, width=width, height=height, record=False)
        self._layout_preview()
        self.editor.on_model_changed(preview=False, numeric=False)
        return True

    def on_touch_up(self, touch):
        if self._drag is not None and getattr(touch, 'grab_current', None) is self:
            if hasattr(touch, 'ungrab'):
                touch.ungrab(self)
            self._drag = None
            self.editor.on_model_changed()
            return True
        return super().on_touch_up(touch)


class LayoutEditorScreen(screens.ColorScreen):
    """Operator layout editor screen (add/delete slots, artwork, crops, save)."""

    def __init__(self, app, **kwargs):
        super().__init__(**kwargs)
        self.app = app
        self.model = LayoutEditorModel(templates_dir=app_paths.templates_dir())
        self.selected_slot = -1
        self._overlays = []
        self._preview_token = 0
        self._preview_clock = None
        self._preview_png = None
        self._status_clock = None
        self._updating = False

        # Explicit window-sized root: the editor must not depend on ScreenManager
        # layout timing (the kiosk screens size themselves from Window.*).
        self.root_layout = BoxLayout(
            orientation='vertical',
            size_hint=(None, None),
            size=(Window.width, Window.height),
            pos=(0, 0),
            padding=(dp(12), dp(8), dp(12), dp(8)),
            spacing=dp(6),
        )
        self.add_widget(self.root_layout)
        Window.bind(size=self._on_window_resize)
        self._build_toolbar()
        self._build_body()
        self._refresh_all()
        Clock.schedule_once(self._force_layout, 0)

    # -- construction -------------------------------------------------------

    def _build_toolbar(self):
        toolbar = BoxLayout(orientation='vertical', size_hint=(1, None), height=dp(92), spacing=dp(4))
        top = BoxLayout(orientation='horizontal', size_hint=(1, None), height=dp(42), spacing=dp(8))
        top.add_widget(_make_button('BACK', self.on_back, color=screens.HOME_COLOR))
        title = _label('EDIT LAYOUT', height=dp(42), font_size=screens.LARGE_FONT(),
                       bold=True, color=_tint('#f0b84b'))
        top.add_widget(title)
        self.state_label = _label('', height=dp(42), font_size=screens.SMALL_FONT(),
                                  color=TEXT_COLOR, halign='right')
        top.add_widget(self.state_label)
        top.add_widget(_make_button('UNDO', self.on_undo, color=screens.HOME_COLOR))
        top.add_widget(_make_button('REDO', self.on_redo, color=screens.HOME_COLOR))
        toolbar.add_widget(top)
        actions = BoxLayout(orientation='horizontal', size_hint=(1, None), height=dp(42), spacing=dp(8))
        for text, callback, color in (
            ('NEW', self.on_new, screens.SHARE_COLOR),
            ('OPEN', self.on_open_picker, screens.SHARE_COLOR),
            ('SAVE', self.on_save, screens.CONFIRM_COLOR),
            ('SAVE AS', self.on_save_as, screens.CONFIRM_COLOR),
            ('DUPLICATE', self.on_duplicate_layout, screens.HOME_COLOR),
            ('USE FOR EVENT', self.on_enable_for_event, _tint('#6c5b9e')),
            ('FIT', self.on_fit, screens.HOME_COLOR),
            ('FG ON/OFF', self.on_toggle_foreground, screens.HOME_COLOR),
        ):
            actions.add_widget(_make_button(text, callback, color=color))
        toolbar.add_widget(actions)
        self.root_layout.add_widget(toolbar)

    def _build_body(self):
        body = BoxLayout(orientation='horizontal', size_hint=(1, 1), spacing=dp(10))
        canvas_wrapper = FloatLayout(size_hint=(0.66, 1))
        self.canvas_widget = EditorCanvas(self, size_hint=(1, 1))
        canvas_wrapper.add_widget(self.canvas_widget)
        body.add_widget(canvas_wrapper)

        panel = BoxLayout(orientation='vertical', size_hint=(0.34, 1), spacing=dp(4))
        scroll = ScrollView(size_hint=(1, 1), do_scroll_x=False)
        grid = GridLayout(cols=1, size_hint_y=None, spacing=dp(5), padding=(0, dp(4)))
        grid.bind(minimum_height=grid.setter('height'))
        scroll.add_widget(grid)
        panel.add_widget(scroll)
        self.status_label = _label('Ready', height=dp(40), font_size=screens.TINY_FONT(),
                                   color=_tint('#f0b84b'))
        panel.add_widget(self.status_label)
        body.add_widget(panel)
        self.root_layout.add_widget(body)

        grid.add_widget(_label('LAYOUT', height=dp(24), bold=True, color=_tint('#f0b84b')))
        name_row = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
        name_row.add_widget(_label('Name', width=dp(58), size_hint=(None, 1)))
        self.name_input = _text_input()
        self.name_input.bind(on_text_validate=self.on_apply_name)
        name_row.add_widget(self.name_input)
        grid.add_widget(name_row)
        page_row = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
        page_row.add_widget(_label('Page W/H', width=dp(58), size_hint=(None, 1)))
        self.page_width_input = _text_input(width=dp(76))
        self.page_height_input = _text_input(width=dp(76))
        page_row.add_widget(self.page_width_input)
        page_row.add_widget(self.page_height_input)
        page_row.add_widget(_make_button('APPLY', self.on_apply_page, color=screens.HOME_COLOR,
                                         width=dp(70), height=dp(32), font_size=screens.TINY_FONT()))
        grid.add_widget(page_row)
        preset_row = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
        preset_row.add_widget(_make_button('STRIP 2x6', lambda *_: self.on_preset('strip'),
                                           color=screens.HOME_COLOR, width=dp(110), height=dp(32),
                                           font_size=screens.TINY_FONT()))
        preset_row.add_widget(_make_button('FULL PAGE', lambda *_: self.on_preset('fullpage'),
                                           color=screens.HOME_COLOR, width=dp(110), height=dp(32),
                                           font_size=screens.TINY_FONT()))
        grid.add_widget(preset_row)

        grid.add_widget(_label('SLOTS', height=dp(24), bold=True, color=_tint('#f0b84b')))
        slot_row = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
        self.slot_spinner = Spinner(
            text='No slots', values=[], size_hint=(1, 1), font_size=screens.TINY_FONT())
        self.slot_spinner.bind(text=self.on_slot_spinner)
        slot_row.add_widget(self.slot_spinner)
        grid.add_widget(slot_row)
        slot_actions = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
        for text, callback, color in (
            ('+ SLOT', self.on_add_slot, screens.CONFIRM_COLOR),
            ('DUPLICATE', self.on_duplicate_slot, screens.HOME_COLOR),
            ('DELETE', self.on_delete_slot, screens.CANCEL_COLOR),
        ):
            slot_actions.add_widget(_make_button(text, callback, color=color, width=dp(96),
                                                 height=dp(32), font_size=screens.TINY_FONT()))
        grid.add_widget(slot_actions)
        geometry = GridLayout(cols=2, size_hint_y=None, height=dp(104), spacing=dp(4))
        self.geometry_inputs = {}
        for key in ('x', 'y', 'width', 'height'):
            geometry.add_widget(_label(key.upper(), width=dp(52), size_hint=(None, 1)))
            field = _text_input()
            self.geometry_inputs[key] = field
            geometry.add_widget(field)
        grid.add_widget(geometry)
        grid.add_widget(_make_button('APPLY SLOT GEOMETRY', self.on_apply_geometry,
                                     color=screens.CONFIRM_COLOR, width=dp(220), height=dp(32),
                                     font_size=screens.TINY_FONT()))

        source_row = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
        source_row.add_widget(_label('Photo #', width=dp(58), size_hint=(None, 1)))
        self.source_spinner = Spinner(text='-', values=[], size_hint=(1, 1),
                                      font_size=screens.TINY_FONT())
        self.source_spinner.bind(text=self.on_source_spinner)
        source_row.add_widget(self.source_spinner)
        source_row.add_widget(_make_button('+ CAPTURE', self.on_new_capture,
                                           color=screens.HOME_COLOR, width=dp(96), height=dp(32),
                                           font_size=screens.TINY_FONT()))
        grid.add_widget(source_row)

        crop = GridLayout(cols=2, size_hint_y=None, height=dp(78), spacing=dp(4))
        self.crop_inputs = {}
        for key, label in (('crop_x', 'Crop X'), ('crop_y', 'Crop Y'), ('zoom', 'Zoom')):
            crop.add_widget(_label(label, width=dp(58), size_hint=(None, 1)))
            field = _text_input()
            self.crop_inputs[key] = field
            crop.add_widget(field)
        grid.add_widget(crop)
        crop_actions = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
        crop_actions.add_widget(_make_button('APPLY CROP', self.on_apply_crop,
                                             color=screens.CONFIRM_COLOR, width=dp(130),
                                             height=dp(32), font_size=screens.TINY_FONT()))
        crop_actions.add_widget(_make_button('RESET', self.on_reset_crop,
                                             color=screens.HOME_COLOR, width=dp(80),
                                             height=dp(32), font_size=screens.TINY_FONT()))
        grid.add_widget(crop_actions)

        grid.add_widget(_label('ARTWORK', height=dp(24), bold=True, color=_tint('#f0b84b')))
        self.background_label = _label('Background: none', height=dp(24), font_size=screens.TINY_FONT())
        self.foreground_label = _label('Foreground: none', height=dp(24), font_size=screens.TINY_FONT())
        grid.add_widget(self.background_label)
        bg_actions = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
        bg_actions.add_widget(_make_button('IMPORT BG', lambda *_: self.on_import('background'),
                                           color=screens.SHARE_COLOR, width=dp(120), height=dp(32),
                                           font_size=screens.TINY_FONT()))
        bg_actions.add_widget(_make_button('CLEAR BG', lambda *_: self.on_clear_artwork('background'),
                                           color=screens.CANCEL_COLOR, width=dp(100), height=dp(32),
                                           font_size=screens.TINY_FONT()))
        grid.add_widget(bg_actions)
        grid.add_widget(self.foreground_label)
        fg_actions = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
        fg_actions.add_widget(_make_button('IMPORT FG', lambda *_: self.on_import('foreground'),
                                           color=screens.SHARE_COLOR, width=dp(120), height=dp(32),
                                           font_size=screens.TINY_FONT()))
        fg_actions.add_widget(_make_button('CLEAR FG', lambda *_: self.on_clear_artwork('foreground'),
                                           color=screens.CANCEL_COLOR, width=dp(100), height=dp(32),
                                           font_size=screens.TINY_FONT()))
        grid.add_widget(fg_actions)
        self.grid = grid

    def _on_window_resize(self, window, size):
        if getattr(self, 'root_layout', None) is not None:
            self.root_layout.size = size
            self._force_layout()

    def _force_layout(self, *args):
        """Lay out the editor explicitly (independent of ScreenManager timing)."""
        if getattr(self, 'root_layout', None) is None:
            return
        self.root_layout.size = (Window.width, Window.height)
        self.root_layout.pos = (0, 0)

        def layout_tree(widget):
            if not isinstance(widget, BoxLayout) and not isinstance(widget, FloatLayout):
                return
            widget.do_layout()
            for child in widget.children:
                layout_tree(child)

        layout_tree(self.root_layout)
        canvas = getattr(self, 'canvas_widget', None)
        if canvas is not None:
            canvas.fit()

    # -- lifecycle ----------------------------------------------------------

    def on_entry(self, kwargs={}):
        screens.Logger.info('LayoutEditorScreen: on_entry().')
        self._refresh_all()
        Clock.schedule_once(self._force_layout, 0)
        self.schedule_preview()

    def on_exit(self, kwargs={}):
        screens.Logger.info('LayoutEditorScreen: on_exit().')
        self._preview_token += 1
        if self._preview_clock:
            Clock.unschedule(self._preview_clock)
            self._preview_clock = None
        for overlay in list(self._overlays):
            self.dismiss_overlay(overlay)
        self.app.reload_layouts()

    # -- overlays -----------------------------------------------------------

    def show_overlay(self, overlay):
        self._overlays.append(overlay)
        self.add_widget(overlay)
        return overlay

    def dismiss_overlay(self, overlay):
        if overlay in self._overlays:
            self._overlays.remove(overlay)
        if overlay.parent:
            self.remove_widget(overlay)

    def _confirm_if_dirty(self, on_confirm, message='Discard unsaved layout changes?'):
        if not self.model.dirty:
            on_confirm()
            return
        self.show_overlay(ConfirmOverlay(self, message, 'DISCARD', on_confirm))

    def on_back(self, *args):
        self._confirm_if_dirty(lambda: self.app.transition_to(screens.ScreenMgr.START))

    # -- toolbar actions ----------------------------------------------------

    def on_new(self, *args):
        self._confirm_if_dirty(self._new_layout)

    def _new_layout(self):
        self.model.new_layout(*self.model.layout['page'].values(), name='Untitled Layout')
        self.selected_slot = -1
        self._refresh_all()
        self.schedule_preview()
        self.set_status('New layout created')

    def on_open_picker(self, *args):
        self._confirm_if_dirty(lambda: self.show_overlay(LayoutListOverlay(self)))

    def open_layout(self, filename):
        try:
            self.model.load(filename)
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        self.selected_slot = -1
        self._refresh_all()
        self.schedule_preview()
        self.set_status(f'Opened {filename}')

    def on_duplicate_layout(self, *args):
        try:
            filename = self.model.duplicate_layout(switch=True)
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        self.selected_slot = -1
        self._refresh_all()
        self.schedule_preview()
        self.set_status(f'Duplicated to {filename}')

    def on_save(self, *args):
        self.save_layout()

    def on_apply_name(self, *args):
        if self._updating:
            return
        try:
            self.model.set_name(self.name_input.text)
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        self._refresh_state()
        self.set_status('Layout name updated')

    def save_layout(self, filename=None):
        if self.name_input.text.strip():
            try:
                self.model.set_name(self.name_input.text.strip())
            except LayoutEditorError as exc:
                self.set_status(str(exc), error=True)
                return None
        try:
            filename = self.model.save(filename)
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return None
        self.app.reload_layouts()
        self._refresh_all()
        self.set_status(f'Saved {filename}')
        return filename

    def on_save_as(self, *args):
        try:
            filename = self.model.save_as_copy() if hasattr(self.model, 'save_as_copy') else None
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        if filename is None:
            # Fallback: explicit name input as a new unique file.
            name = self.name_input.text.strip() or 'Layout'
            try:
                self.model.layout['name'] = name
                filename = self.model.duplicate_layout(switch=True)
            except LayoutEditorError as exc:
                self.set_status(str(exc), error=True)
                return
            self.app.reload_layouts()
            self._refresh_all()
        self.set_status(f'Saved copy {filename or ""}')

    def on_enable_for_event(self, *args):
        store = getattr(self.app, 'event_store', None)
        if store is None:
            self.set_status('No event store available', error=True)
            return
        # Apply any pending name edit, then persist+validate before touching the event.
        if self.name_input.text.strip():
            try:
                self.model.set_name(self.name_input.text.strip())
            except LayoutEditorError as exc:
                self.set_status(str(exc), error=True)
                return
        try:
            result = self.model.enable_for_active_event(store)
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        except Exception as exc:
            self.set_status(f'Could not enable layout for event: {exc}', error=True)
            return
        self.app.reload_layouts()
        self._refresh_all()
        self.set_status(f"Enabled {result['filename']} for the active event")

    def on_fit(self, *args):
        self.canvas_widget.fit()

    def on_toggle_foreground(self, *args):
        self.model.set_foreground_visible(not self.model.foreground_visible)
        self._refresh_artwork_labels()
        self.schedule_preview()

    def on_undo(self, *args):
        if self.model.undo():
            self._refresh_all()
            self.schedule_preview()
            self.set_status('Undo')

    def on_redo(self, *args):
        if self.model.redo():
            self._refresh_all()
            self.schedule_preview()
            self.set_status('Redo')

    # -- page/slot actions --------------------------------------------------

    def on_preset(self, preset):
        self.model.apply_page_preset(preset)
        self._refresh_all()
        self.schedule_preview()
        self.set_status(f'Page preset: {preset}')

    def on_apply_page(self, *args):
        try:
            width = int(float(self.page_width_input.text))
            height = int(float(self.page_height_input.text))
            self.model.set_page_size(width, height)
        except (TypeError, ValueError, LayoutEditorError) as exc:
            self.set_status(str(exc), error=True)
            return
        self._refresh_all()
        self.schedule_preview()
        self.set_status('Page size updated')

    def on_add_slot(self, *args):
        index = self.model.add_slot()
        self.select_slot(index)
        self.schedule_preview()
        self.set_status(f'Added slot {index + 1}')

    def on_duplicate_slot(self, *args):
        if self.selected_slot < 0:
            self.set_status('Select a slot first', error=True)
            return
        index = self.model.duplicate_slot(self.selected_slot)
        self.select_slot(index)
        self.schedule_preview()
        self.set_status('Slot duplicated (same photo source)')

    def on_delete_slot(self, *args):
        if self.selected_slot < 0:
            self.set_status('Select a slot first', error=True)
            return
        index = self.selected_slot
        self.model.delete_slot(index)
        self.selected_slot = min(index, len(self.model.layout.get('photos') or []) - 1)
        self._refresh_all()
        self.schedule_preview()
        self.set_status('Slot deleted')

    def select_slot(self, index):
        slots = self.model.layout.get('photos') or []
        if index < 0 or index >= len(slots):
            index = -1
        self.selected_slot = index
        self._refresh_slot_controls()
        self.canvas_widget._redraw_overlay()

    def on_slot_spinner(self, spinner, text):
        if self._updating:
            return
        try:
            index = int(text.split()[1]) - 1
        except Exception:
            return
        self.select_slot(index)

    def on_apply_geometry(self, *args):
        if self.selected_slot < 0:
            self.set_status('Select a slot first', error=True)
            return
        try:
            values = {key: int(float(field.text)) for key, field in self.geometry_inputs.items()}
            self.model.set_slot_geometry(
                self.selected_slot, x=values['x'], y=values['y'],
                width=values['width'], height=values['height'])
        except (TypeError, ValueError, KeyError, LayoutEditorError) as exc:
            self.set_status(str(exc), error=True)
            return
        self._refresh_slot_controls()
        self.canvas_widget._layout_preview()
        self.schedule_preview()
        self.set_status('Slot geometry updated')

    def on_source_spinner(self, spinner, text):
        if self._updating or self.selected_slot < 0:
            return
        try:
            source = int(text.split()[-1]) - 1
        except Exception:
            return
        self.model.set_slot_source(self.selected_slot, source)
        self._refresh_slot_controls()
        self._refresh_state()
        self.canvas_widget._layout_preview()
        self.schedule_preview()

    def on_new_capture(self, *args):
        if self.selected_slot < 0:
            self.set_status('Select a slot first', error=True)
            return
        try:
            self.model.add_capture_source(self.selected_slot)
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        self._refresh_slot_controls()
        self._refresh_state()
        self.canvas_widget._layout_preview()
        self.schedule_preview()

    def on_apply_crop(self, *args):
        if self.selected_slot < 0:
            self.set_status('Select a slot first', error=True)
            return
        try:
            self.model.set_slot_crop(
                self.selected_slot,
                crop_x=float(self.crop_inputs['crop_x'].text),
                crop_y=float(self.crop_inputs['crop_y'].text),
                zoom=float(self.crop_inputs['zoom'].text),
            )
        except (TypeError, ValueError, LayoutEditorError) as exc:
            self.set_status(str(exc), error=True)
            return
        self._refresh_slot_controls()
        self.schedule_preview()
        self.set_status('Crop updated')

    def on_reset_crop(self, *args):
        if self.selected_slot < 0:
            return
        self.model.set_slot_crop(self.selected_slot, 0.5, 0.5, 1.0)
        self._refresh_slot_controls()
        self.schedule_preview()
        self.set_status('Crop reset')

    # -- artwork ------------------------------------------------------------

    def on_import(self, layer):
        self.show_overlay(ArtworkPickerOverlay(self, layer))

    def import_artwork_path(self, path, layer):
        try:
            info = self.model.import_artwork(path, layer)
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return False
        self._refresh_artwork_labels()
        self.schedule_preview()
        self.set_status(f'Imported {layer} artwork ({info["format"]}, {info["size"][0]}x{info["size"][1]})')
        return True

    def on_clear_artwork(self, layer):
        self.model.clear_artwork(layer)
        self._refresh_artwork_labels()
        self.schedule_preview()
        self.set_status(f'Cleared {layer} artwork')

    # -- preview ------------------------------------------------------------

    def on_model_changed(self, preview=True, numeric=True):
        self._refresh_state()
        if numeric:
            self._refresh_slot_controls()
        self.canvas_widget._redraw_overlay()
        if preview:
            self.schedule_preview()

    def schedule_preview(self):
        self._preview_token += 1
        if self._preview_clock is not None:
            Clock.unschedule(self._preview_clock)
        self._preview_clock = Clock.schedule_once(self._render_preview_async, PREVIEW_DEBOUNCE)

    def _render_preview_async(self, _dt):
        self._preview_clock = None
        token = self._preview_token
        model = self.model
        snapshot = model.snapshot_layout()
        samples = model.sample_image_paths()
        foreground = model.foreground_visible

        def work():
            try:
                canvas = model.render_layout_snapshot(
                    snapshot, samples, include_foreground=foreground, preview_guard=True)
                ok, encoded = cv2.imencode('.png', canvas)
                result = encoded.tobytes() if ok else None
            except Exception as exc:  # report visibly, never crash the editor
                result = exc
            Clock.schedule_once(lambda dt: self._apply_preview(token, result), 0)

        threading.Thread(target=work, name='layout-editor-preview', daemon=True).start()

    def _apply_preview(self, token, result):
        if token != self._preview_token:
            return
        if isinstance(result, Exception):
            self.canvas_widget.set_preview_texture(None)
            self.set_status(f'Preview unavailable: {result}', error=True)
            return
        if not result:
            self.canvas_widget.set_preview_texture(None)
            self.set_status('Preview unavailable', error=True)
            return
        self._preview_png = result
        texture = CoreImage(io.BytesIO(result), ext='png').texture
        self.canvas_widget.set_preview_texture(texture)
        self.set_status('Preview updated')

    def render_preview_now(self):
        """Synchronous render for the scripted packaged-app GUI check."""
        canvas = self.model.render_preview(force=True)
        ok, encoded = cv2.imencode('.png', canvas)
        if ok:
            self._preview_png = encoded.tobytes()
            texture = CoreImage(io.BytesIO(self._preview_png), ext='png').texture
            self.canvas_widget.set_preview_texture(texture)
        return canvas

    # -- refresh ------------------------------------------------------------

    def _refresh_all(self):
        self._updating = True
        try:
            layout = self.model.layout
            self.name_input.text = str(layout.get('name') or '')
            self.page_width_input.text = str(layout['page']['width'])
            self.page_height_input.text = str(layout['page']['height'])
            slots = layout.get('photos') or []
            self.slot_spinner.values = [f'Slot {index + 1}' for index in range(len(slots))]
            if slots:
                if self.selected_slot < 0 or self.selected_slot >= len(slots):
                    self.selected_slot = 0
                self.slot_spinner.text = f'Slot {self.selected_slot + 1}'
            else:
                self.selected_slot = -1
                self.slot_spinner.text = 'No slots'
        finally:
            self._updating = False
        self._refresh_slot_controls()
        self._refresh_artwork_labels()
        self._refresh_state()
        self.canvas_widget._layout_preview()

    def _refresh_state(self):
        summary = self.model.status_summary()
        state = (f"{summary['filename'] or 'unsaved'}"
                 f"{' *' if summary['dirty'] else ''}  |  "
                 f"{summary['slots']} slots / {summary['captures']} captures")
        self.state_label.text = state

    def _refresh_slot_controls(self):
        slots = self.model.layout.get('photos') or []
        selected = self.selected_slot
        self._updating = True
        try:
            if selected < 0 or selected >= len(slots):
                for field in self.geometry_inputs.values():
                    field.text = ''
                for field in self.crop_inputs.values():
                    field.text = ''
                self.source_spinner.values = []
                self.source_spinner.text = '-'
                return
            slot = slots[selected]
            for key, field in self.geometry_inputs.items():
                field.text = str(slot[key])
            crop = slot.get('crop') or {'x': 0.5, 'y': 0.5, 'zoom': 1.0}
            self.crop_inputs['crop_x'].text = f"{float(crop.get('x', 0.5)):.2f}"
            self.crop_inputs['crop_y'].text = f"{float(crop.get('y', 0.5)):.2f}"
            self.crop_inputs['zoom'].text = f"{float(crop.get('zoom', 1.0)):.2f}"
            capture_count = max(1, self.model.get_capture_count())
            self.source_spinner.values = [f'Photo {number + 1}' for number in range(capture_count)]
            source = int(slot.get('source', selected))
            source = max(0, min(capture_count - 1, source))
            self.source_spinner.text = f'Photo {source + 1}'
        finally:
            self._updating = False

    def _refresh_artwork_labels(self):
        def describe(layer):
            info = self.model.artwork_info(layer)
            if not info:
                return f'{layer.title()}: none'
            if info.get('embedded'):
                return f"{layer.title()}: embedded ({info['length'] // 1024} KB)"
            return f"{layer.title()}: {info.get('reference')}"

        self.background_label.text = describe('background')
        self.foreground_label.text = describe('foreground')
        if self.model.foreground_visible:
            self.foreground_label.text += '  [visible]'
        else:
            self.foreground_label.text += '  [hidden]'

    def set_status(self, message, error=False):
        color = _tint('#e98b6b') if error else _tint('#f0b84b')
        self.status_label.color = color
        self.status_label.text = str(message)
        screens.Logger.info('LayoutEditorScreen: %s', message)
        if self._status_clock:
            Clock.unschedule(self._status_clock)
        self._status_clock = Clock.schedule_once(self._clear_status, 6.0)

    def _clear_status(self, _dt):
        self._status_clock = None
        self.status_label.text = 'Ready'
