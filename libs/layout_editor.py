"""InfiBooth in-app desktop layered layout editor (Kivy).

Edits the layout-v3 document through ``libs.layout_editor_model`` and previews
with the real layered renderer (``libs.layer_renderer``), so the on-screen
preview, proof and booth output share one rendering path. No browser/webview.

The screen is intentionally a thin view over the model: interaction math lives in
``libs.editor_geometry`` (zoom transforms, rotated hit-testing, handles, resize,
snapping, crop pan/zoom), document commands/history/recovery in the model, and
this module owns widgets, gestures, shortcuts and the bounded preview jobs.
"""

from __future__ import annotations

import io
import os
import time
from pathlib import Path

import cv2
from kivy.clock import Clock
from kivy.core.image import Image as CoreImage
from kivy.core.window import Window
from kivy.graphics import (Canvas, Color, Ellipse, Line, Rectangle, PushMatrix,
                           PopMatrix, Rotate, StencilPush, StencilUse,
                           StencilUnUse, StencilPop)
from kivy.graphics.texture import Texture
from kivy.metrics import dp, sp
from kivy.properties import AliasProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.filechooser import FileChooserListView
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.relativelayout import RelativeLayout
from kivy.uix.scrollview import ScrollView
from kivy.uix.stencilview import StencilView
from kivy.uix.spinner import Spinner
from kivy.uix.stacklayout import StackLayout
from kivy.uix.widget import Widget
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

import libs.screens as screens
import libs.ui_v2 as ui_v2
from libs import app_paths
from libs import editor_geometry as geo
from libs.editor_live_preview import build_layer_tiles
from libs.kivywidgets import RoundedButton
from libs.operator_header import OperatorHeader
from libs.layout_editor_model import (
    LayoutEditorError,
    LayoutEditorModel,
    PREVIEW_MAX_PIXELS,
    PreviewJobManager,
)

# --- v2 proofing-table skin -------------------------------------------------
# Warm paper shell/panels, ink typography, chinagraph-red selection and a
# light-table proofing surface.  Colours are centralised here so every editor
# widget (toolbar, panes, canvas chrome, dialogs) stays on the same palette.
EDITOR_COLOR = ui_v2.PAPER
PANEL_COLOR = ui_v2.PAPER_2
PANEL_ALT_COLOR = ui_v2.PAPER_3
CANVAS_COLOR = ui_v2.BG_CANVAS
TEXT_COLOR = ui_v2.INK
MUTED_COLOR = ui_v2.INK_2
FAINT_COLOR = ui_v2.INK_3
RULE_COLOR = ui_v2.RULE
RULE_STRONG_COLOR = ui_v2.RULE_STRONG
DIALOG_BG_COLOR = ui_v2.PAPER_2
DIALOG_TEXT_COLOR = ui_v2.INK
DIALOG_MUTED_COLOR = ui_v2.INK_2
DIALOG_RULE_COLOR = ui_v2.RULE_STRONG
SELECTED_FILL = ui_v2.SELECTED
ACCENT_COLOR = ui_v2.ACCENT
ERROR_COLOR = ui_v2.ERROR
MONITOR_COLOR = ui_v2.MONITOR
HANDLE_SIZE = dp(9)
HANDLE_HIT = dp(16)
PREVIEW_DEBOUNCE = 0.12
SNAP_SCREEN_PX = dp(8)
# Fixed readable desktop type (13-15pt typical controls; does not scale with the
# window like ``screens.*_FONT``). Keeps the editor practical at 1024x700.
FONT_TINY = sp(12)
FONT_SMALL = sp(12.5)
FONT_NORMAL = sp(13.5)
FONT_LARGE = sp(18)
TOOLBAR_HEIGHT = dp(46)
CONTROL_HEIGHT = dp(32)
GRID_STEP = 20.0
ROTATION_SNAP_DEGREES = 15.0
CANVAS_MIN_SCALE = 0.02
CANVAS_MAX_SCALE = 12.0


def _tint(color):
    if isinstance(color, (tuple, list)):
        return tuple(color)
    return screens.hex_to_rgba(color)


def _same_rgba(value, target):
    try:
        return tuple(round(float(channel), 3) for channel in value) == tuple(
            round(float(channel), 3) for channel in target)
    except (TypeError, ValueError):
        return False


class _PaperButton(ui_v2.PaperButton, RoundedButton):
    """Flat paper button that also stays a ``RoundedButton`` for legacy checks.

    The v2 look comes from :class:`libs.ui_v2.PaperButton` (square fill or
    hairline outline, no rounded cards).  Keeping ``RoundedButton`` in the MRO
    preserves the existing editor's control-discovery, sizing checks and any
    scripted ``background_color``/``corner_radius`` access.
    """

    background_color = AliasProperty(
        lambda self: list(self.fill_color),
        lambda self, value: setattr(
            self, 'fill_color', list(value if value is not None
                                     else ui_v2.TRANSPARENT)),
        bind=('fill_color',),
    )

    def _sync(self, *args):
        super()._sync(*args)
        # The v2 base reserves 10px for text; the compact dark toolbar can only
        # spare 4px and still fit exact labels at the 12px functional minimum.
        self.text_size = (max(1, self.width - dp(4)), max(1, self.height))

    def __init__(self, text='', *, fill=ui_v2.TRANSPARENT, line=ui_v2.RULE_STRONG,
                 color=ui_v2.INK, font=ui_v2.FONT_DISPLAY_STRONG,
                 font_size=12, **kwargs):
        kwargs.setdefault('size_hint', (None, None))
        kwargs.setdefault('bold', False)
        # ui_v2.PaperButton routes font_size through fs(), which applies the
        # global display scale.  Our call sites already pass a resolved sp
        # size, so pass a neutral base and then set the exact value.
        super().__init__(text, fill=fill, line=line, color=color, font=font,
                         font_size=1, **kwargs)
        self.font_size = float(font_size)
        # The legacy rounded-corner property stays present but is intentionally
        # unused by the printed v2 skin.
        self.corner_radius = dp(6)


def _style_button(button, *, fill=ui_v2.TRANSPARENT, line=ui_v2.RULE_STRONG,
                  text_color=ui_v2.INK_2, font=None, font_size=None):
    """Apply an explicit v2 printed-button state (used for active toggles)."""
    button.fill_color = list(fill)
    button.line_color = list(line)
    button.text_color = list(text_color)
    button.color = list(text_color)
    if font is not None:
        button.font_name = font
    if font_size is not None:
        button.font_size = sp(font_size)
    return button


def _set_toggle_style(button, active):
    """Quiet borderless pill toggle matching the floating canvas HUD."""
    if hasattr(button, 'set_active'):
        button.set_active(active)
        return button
    return _style_button(
        button,
        fill=ui_v2.BG_RAISED if active else ui_v2.TRANSPARENT,
        line=ui_v2.TRANSPARENT,
        text_color=ui_v2.INK if active else ui_v2.INK_2,
        font=ui_v2.FONT_STRONG if active else ui_v2.FONT_BODY,
    )


def _make_button(text, on_release, color=None, width=dp(112), height=dp(36),
                 font_size=None, *, fill=None, line=None, text_color=None,
                 font=None, active=False):
    """Create a flat printed v2 button plus a legacy ``RoundedButton`` identity.

    ``color`` is accepted for the existing call sites.  The v2 skin never uses
    the old green/amber/purple fills: buttons read as transparent tools with a
    hairline rule, while destructive actions keep red ink.
    """
    if fill is None and line is None and text_color is None:
        if color is not None and _same_rgba(color, screens.CANCEL_COLOR):
            fill, line, text_color = (ui_v2.TRANSPARENT, ui_v2.RED,
                                      ui_v2.RED_DEEP)
        else:
            fill, line, text_color = (ui_v2.TRANSPARENT,
                                      ui_v2.RULE_STRONG, ui_v2.INK_2)
    # Existing editor checks require every legacy RoundedButton control to
    # stay at least 32px tall; the printed skin respects that ergonomic floor.
    height = max(float(height), float(dp(32)))
    button = _PaperButton(
        text,
        fill=fill if fill is not None else ui_v2.TRANSPARENT,
        line=line if line is not None else ui_v2.RULE_STRONG,
        color=text_color if text_color is not None else ui_v2.INK_2,
        font=font or ui_v2.FONT_DISPLAY_STRONG,
        font_size=font_size or sp(12),
        size=(width, height),
        active=active,
    )
    button.bind(on_release=on_release)
    return button


def _dialog_button(text, on_release, *, width=dp(112), height=dp(36), **kwargs):
    """Outline button tuned for the light paper modal cards."""
    button = _make_button(text, on_release, width=width, height=height, **kwargs)
    if kwargs.get('fill') is None and kwargs.get('line') is None             and kwargs.get('text_color') is None:
        _style_button(button, fill=ui_v2.TRANSPARENT,
                      line=DIALOG_RULE_COLOR, text_color=DIALOG_TEXT_COLOR)
    return button


def _label(text, size_hint=(1, None), height=dp(22), font_size=None, bold=False,
           color=TEXT_COLOR, halign='left', width=None, font=None):
    if width:
        size_hint = (None, 1)
    label = Label(
        text=text,
        size_hint=size_hint,
        width=width or 0,
        height=height,
        color=color,
        font_name=font or (ui_v2.FONT_STRONG if bold else ui_v2.FONT_BODY),
        font_size=font_size or FONT_SMALL,
        halign=halign,
        valign='middle',
    )
    label.bind(size=label.setter('text_size'))
    return label


def _kicker(text, height=dp(18)):
    """Compact IBM Plex Mono section label used on the editor panels."""
    label = _label(text.capitalize(), height=height, font_size=sp(13),
                   color=TEXT_COLOR, font=ui_v2.FONT_STRONG)
    return label


class _ReadableTextInput(TextInput):
    """TextInput whose value is painted by a real Label texture on top.

    Kivy 2.3 on this macOS GL stack renders TextInput glyphs at very low alpha
    (or not at all), which is unacceptable for inspector values.  The editing
    surface stays a genuine TextInput, but its own glyphs are transparent and a
    pre-rendered Label texture is drawn in ``canvas.after`` at full contrast.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.foreground_color = (0, 0, 0, 0)
        self.disabled_foreground_color = (0, 0, 0, 0)
        self._display_label = Label(
            text=self.text, font_name=self.font_name, font_size=self.font_size,
            color=ui_v2.INK, halign='left', valign='middle',
            shorten=True, max_lines=1, size=(1, 1))
        with self.canvas.after:
            self._display_color = Color(*ui_v2.INK)
            self._display_rect = Rectangle(
                texture=self._display_label.texture, pos=self.pos,
                size=(1, 1))
        self.bind(text=self._sync_display, pos=self._sync_display,
                  size=self._sync_display, font_size=self._sync_display,
                  font_name=self._sync_display)
        self._sync_display()

    def _sync_display(self, *args):
        label = self._display_label
        label.font_name = self.font_name
        label.font_size = self.font_size
        label.text = self.text
        pad_x = self.padding[0] + self.padding[2]
        label.text_size = (max(dp(1), self.width - pad_x), self.height)
        label.texture_update()
        texture = label.texture
        if texture is None:
            self._display_rect.texture = None
            return
        width, height = texture.size
        self._display_rect.texture = texture
        self._display_rect.pos = (self.x + self.padding[0],
                                  self.y + (self.height - height) / 2.0)
        self._display_rect.size = (width, height)


def _text_input(editor, text='', width=None, height=dp(32), multiline=False):
    widget = _ReadableTextInput(
        text=str(text),
        multiline=multiline,
        size_hint_x=None if width else 1,
        width=width or 0,
        height=height,
        size_hint_y=None,
        font_name=ui_v2.FONT_BODY,
        font_size=sp(13),
        foreground_color=(0, 0, 0, 0),
        disabled_foreground_color=(0, 0, 0, 0),
        hint_text_color=ui_v2.INK_3,
        background_color=(0, 0, 0, 0),
        cursor_color=ui_v2.RED,
        selection_color=(*ui_v2.RED[:3], 0.24),
        padding=(dp(8), dp(7)),
    )
    widget.background_normal = ''
    widget.background_active = ''
    # Paper field fill plus hairline rule; the rule turns chinagraph red while
    # the field is focused.
    with widget.canvas.before:
        widget._v2_fill_color = Color(*PANEL_ALT_COLOR)
        widget._v2_fill = Rectangle(pos=widget.pos, size=widget.size)
        widget._v2_rule_color = Color(*ui_v2.RULE)
        widget._v2_rule = Line(rectangle=(widget.x, widget.y, widget.width,
                                          widget.height), width=1)
    widget.bind(
        pos=lambda instance, *_: (
            setattr(instance._v2_fill, 'pos', instance.pos),
            setattr(instance._v2_rule, 'rectangle',
                    (instance.x, instance.y, instance.width, instance.height))),
        size=lambda instance, *_: (
            setattr(instance._v2_fill, 'size', instance.size),
            setattr(instance._v2_rule, 'rectangle',
                    (instance.x, instance.y, instance.width, instance.height))),
        focus=lambda instance, focused: setattr(
            instance._v2_rule_color, 'rgba',
            ui_v2.RED if focused else ui_v2.RULE))
    if editor is not None:
        widget.bind(focus=editor.on_text_input_focus)
        editor._text_inputs.add(widget)
    return widget


class SimpleTouch:
    """Minimal stand-in for a Kivy MotionEvent used by scripted GUI checks."""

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


class _EditorOverlay(FloatLayout):
    """Full-window modal overlay base class (blocks shortcuts while open)."""

    def __init__(self, editor, **kwargs):
        super().__init__(**kwargs)
        self.editor = editor
        self._closed = False
        self.size = (Window.width, Window.height)
        self.pos = (0, 0)
        self._window_size_handler = self._on_window_resize
        Window.bind(size=self._window_size_handler)
        with self.canvas.before:
            Color(*ui_v2.INK[:3], 0.62)
            self._bg = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._update_bg, size=self._update_bg)

    def _on_window_resize(self, _window, size):
        self.size = size
        self.pos = (0, 0)

    def _update_bg(self, *args):
        self._bg.pos = self.pos
        self._bg.size = self.size

    def close(self, *args):
        if self._closed:
            return
        self._closed = True
        try:
            Window.unbind(size=self._window_size_handler)
        except Exception:
            pass
        self.editor.dismiss_overlay(self)

    def _card(self, size_hint=(0.78, 0.82)):
        card = BoxLayout(
            orientation='vertical',
            size_hint=size_hint,
            pos_hint={'center_x': 0.5, 'center_y': 0.5},
            padding=dp(14),
            spacing=dp(8),
        )
        with card.canvas.before:
            Color(*DIALOG_BG_COLOR)
            card_rect = Rectangle(pos=card.pos, size=card.size)
            Color(*DIALOG_RULE_COLOR)
            card_rule = Line(rectangle=(card.x, card.y, card.width, card.height),
                             width=1)
        card.bind(pos=lambda i, *_: setattr(card_rect, 'pos', i.pos),
                  size=lambda i, *_: setattr(card_rect, 'size', i.size))

        def _sync_card(*_args):
            card_rect.pos = card.pos
            card_rect.size = card.size
            card_rule.rectangle = (card.x, card.y, card.width, card.height)

        card.bind(pos=_sync_card, size=_sync_card)
        return card


class ArtworkPickerOverlay(_EditorOverlay):
    """In-app desktop file picker for PNG/JPEG artwork (image layers/assets)."""

    def __init__(self, editor, target='image', start_path=None, replace_layer_id=None,
                 **kwargs):
        super().__init__(editor, **kwargs)
        self.target = target
        self.replace_layer_id = replace_layer_id
        self._selected = None
        card = self._card((0.86, 0.88))
        card.add_widget(_label(
            ('IMPORT FRAME (PNG/JPEG)' if target == 'frame' else 'IMPORT IMAGE (PNG/JPEG)'), height=dp(36),
            font_size=sp(16), bold=True, color=DIALOG_TEXT_COLOR,
            font=ui_v2.FONT_DISPLAY_STRONG, halign='center'))
        chooser_path = (str(start_path) if start_path and os.path.isdir(str(start_path))
                        else str(Path.home()))
        self.chooser = FileChooserListView(
            path=chooser_path,
            filters=['*.png', '*.jpg', '*.jpeg', '*.PNG', '*.JPG', '*.JPEG'],
            dirselect=False,
            size_hint=(1, 1),
        )
        # Kivy's file-entry text is white; keep it readable on a monitor-black
        # inset inside the paper dialog.
        with self.chooser.canvas.before:
            Color(*MONITOR_COLOR)
            # FileChooserController already translates its canvas to its position.
            chooser_background = Rectangle(pos=(0, 0), size=self.chooser.size)
            Color(*ui_v2.RULE_STRONG)
            chooser_rule = Line(rectangle=(0, 0, self.chooser.width,
                                           self.chooser.height), width=1)
        self.chooser.bind(
            size=lambda widget, *_: (
                setattr(chooser_background, 'size', widget.size),
                setattr(chooser_rule, 'rectangle',
                        (0, 0, widget.width, widget.height))))
        path_row = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
        path_row.add_widget(_label('Path', width=dp(36), color=DIALOG_TEXT_COLOR,
                                   font_size=sp(12),
                                   font=ui_v2.FONT_MONO_MEDIUM))
        self.path_input = _text_input(editor, text=chooser_path)
        self.path_input.bind(on_text_validate=self.navigate_path)
        path_row.add_widget(self.path_input)
        path_row.add_widget(_dialog_button('GO', self.navigate_path, width=dp(50), height=dp(32)))
        card.add_widget(path_row)
        self.chooser.bind(selection=self._on_selection,
                          path=self._on_directory)
        card.add_widget(self.chooser)
        self.selection_label = _label('Select an image file', height=dp(22),
                                      color=DIALOG_MUTED_COLOR,
                                      font_size=sp(12),
                                      font=ui_v2.FONT_MONO)
        self.selection_label.shorten = True
        self.selection_label.max_lines = 1
        card.add_widget(self.selection_label)
        actions = BoxLayout(orientation='horizontal', size_hint=(1, None),
                            height=dp(42), spacing=dp(10))
        actions.add_widget(_dialog_button('CANCEL', self.close,
                                        color=screens.CANCEL_COLOR))
        actions.add_widget(_dialog_button(
            'IMPORT', self.import_selected, fill=ui_v2.INK, line=ui_v2.INK,
            text_color=ui_v2.PAPER))
        card.add_widget(actions)
        self.add_widget(card)

    def _on_selection(self, chooser, selection):
        self._selected = selection[0] if selection else None
        if self._selected:
            self.path_input.text = self._selected
        self.selection_label.text = (os.path.basename(self._selected)
                                     if self._selected else 'Select an image file')

    def _on_directory(self, chooser, path):
        if not self.path_input.focus:
            self.path_input.text = path

    def navigate_path(self, *args):
        self._selected = None
        try:
            path = Path(self.path_input.text.strip()).expanduser()
            is_file, is_dir = path.is_file(), path.is_dir()
        except (OSError, RuntimeError, ValueError) as exc:
            self.selection_label.text = f'Cannot open path: {exc}'
            return False
        if is_file:
            self._selected = str(path)
            self.selection_label.text = path.name
            return True
        if is_dir:
            self.chooser.path = str(path)
            self.selection_label.text = 'Select a PNG/JPEG file in this folder'
        else:
            self.selection_label.text = 'File or folder not found'
        return False

    def select_path(self, path):
        """Used by scripted GUI checks after navigating the real FileChooser."""
        self.chooser.path = os.path.dirname(path)
        self.chooser.selection = [path]
        self._on_selection(self.chooser, [path])
        return self._selected

    def import_selected(self, *args):
        if not self.navigate_path():
            return False
        imported = self.editor.import_artwork_path(
            self._selected, self.target, replace_layer_id=self.replace_layer_id)
        if imported:
            self.close()
        else:
            self.selection_label.text = self.editor.status_label.text
        return imported

    def close(self, *args):
        if self._closed:
            return
        self.path_input.focus = False
        self.editor._text_inputs.discard(self.path_input)
        self.path_input.unbind(focus=self.editor.on_text_input_focus)
        super().close(*args)


class LayoutListOverlay(_EditorOverlay):
    """In-app list of saved layouts: open existing ones."""

    def __init__(self, editor, **kwargs):
        super().__init__(editor, **kwargs)
        card = self._card((0.72, 0.8))
        card.add_widget(_label('OPEN LAYOUT', height=dp(36),
                               font_size=FONT_NORMAL, bold=True,
                               color=(0, 0, 0, 1), halign='center'))
        scroll = ScrollView(size_hint=(1, 1))
        grid = GridLayout(cols=1, spacing=dp(6), size_hint_y=None)
        grid.bind(minimum_height=grid.setter('height'))
        layouts = self.editor.model.list_layouts()
        if not layouts:
            grid.add_widget(_label('No saved layouts yet - create one with NEW.',
                                   height=dp(36), color=(0.2, 0.2, 0.2, 1)))
        for entry in layouts:
            name = entry['name'] or entry['filename']
            if entry.get('error'):
                name = f"{entry['filename']} (unreadable)"
            version = entry.get('schema_version')
            suffix = f'  [v{version}]' if version else ''
            grid.add_widget(_dialog_button(
                f"OPEN  {name}{suffix}",
                lambda _b, f=entry['filename']: self._open(f),
                color=screens.SHARE_COLOR, width=dp(480), height=dp(36),
                font_size=FONT_TINY))
        scroll.add_widget(grid)
        card.add_widget(scroll)
        card.add_widget(_dialog_button('CANCEL', self.close, color=screens.CANCEL_COLOR))
        self.add_widget(card)

    def _open(self, filename):
        self.close()
        self.editor.open_layout(filename)


class ConfirmOverlay(_EditorOverlay):
    """Small unsaved-changes / confirmation overlay."""

    def __init__(self, editor, message, confirm_text, on_confirm, **kwargs):
        super().__init__(editor, **kwargs)
        self._on_confirm = on_confirm
        card = self._card((0.62, 0.34))
        card.add_widget(_label(message, height=dp(60), font_size=FONT_SMALL,
                               bold=True, halign='center', color=DIALOG_TEXT_COLOR))
        actions = BoxLayout(size_hint=(1, None), height=dp(40), spacing=dp(12))
        actions.add_widget(_dialog_button('CANCEL', self.close,
                                        color=screens.CANCEL_COLOR))
        actions.add_widget(_dialog_button(
            confirm_text, self._confirm, fill=ui_v2.INK, line=ui_v2.INK,
            text_color=ui_v2.PAPER))
        card.add_widget(actions)
        self.add_widget(card)

    def _confirm(self, *args):
        callback = self._on_confirm
        self.close()
        if callback:
            callback()


class DraftPromptOverlay(_EditorOverlay):
    """Recover/Discard prompt for one recovery draft (never overwrites the saved layout)."""

    def __init__(self, editor, draft, on_recover, on_discard, **kwargs):
        super().__init__(editor, **kwargs)
        self.draft = draft
        source = draft.get('source_filename') or 'unsaved layout'
        when = draft.get('updated_at_iso') or 'unknown time'
        card = self._card((0.66, 0.4))
        card.add_widget(_label('RECOVER UNSAVED CHANGES?', height=dp(36),
                               font_size=FONT_NORMAL, bold=True,
                               color=DIALOG_TEXT_COLOR, halign='center'))
        card.add_widget(_label(
            f'A recovery draft for {source} was found ({when}).\n'
            'The saved layout file is untouched until you save.',
            height=dp(70), halign='center', font_size=FONT_SMALL,
            color=DIALOG_TEXT_COLOR))
        actions = BoxLayout(size_hint=(1, None), height=dp(42), spacing=dp(12))
        actions.add_widget(_dialog_button('DISCARD', lambda *_: self._finish(on_discard),
                                        color=screens.CANCEL_COLOR))
        actions.add_widget(_dialog_button(
            'RECOVER', lambda *_: self._finish(on_recover), fill=ui_v2.INK,
            line=ui_v2.INK, text_color=ui_v2.PAPER))
        card.add_widget(actions)
        self.add_widget(card)

    def _finish(self, callback):
        self.close()
        if callback:
            callback(self.draft)


class RecoveryListOverlay(_EditorOverlay):
    """Crash recovery: list drafts with per-draft Recover/Discard actions."""

    def __init__(self, editor, entries, **kwargs):
        super().__init__(editor, **kwargs)
        card = self._card((0.8, 0.82))
        card.add_widget(_label('RECOVERY DRAFTS FOUND', height=dp(36),
                               font_size=FONT_NORMAL, bold=True,
                               color=(0, 0, 0, 1), halign='center'))
        scroll = ScrollView(size_hint=(1, 1))
        grid = GridLayout(cols=1, spacing=dp(8), size_hint_y=None, padding=(0, dp(4)))
        grid.bind(minimum_height=grid.setter('height'))
        for entry in entries:
            row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(6))
            source = entry.get('source_filename') or 'unsaved layout'
            when = entry.get('updated_at_iso') or 'unknown'
            row.add_widget(_label(f'{source}  ({when})', size_hint=(1, 1),
                                  color=DIALOG_TEXT_COLOR))
            row.add_widget(_dialog_button('RECOVER',
                                        lambda _b, e=entry: self._recover(e),
                                        color=screens.CONFIRM_COLOR, width=dp(92),
                                        height=dp(34), font_size=FONT_TINY))
            row.add_widget(_dialog_button('DISCARD',
                                        lambda _b, e=entry: self._discard(e),
                                        color=screens.CANCEL_COLOR, width=dp(92),
                                        height=dp(34), font_size=FONT_TINY))
            grid.add_widget(row)
        scroll.add_widget(grid)
        card.add_widget(scroll)
        card.add_widget(_dialog_button('CLOSE', self.close, color=screens.HOME_COLOR))
        self.add_widget(card)

    def _recover(self, entry):
        self.close()
        self.editor.recover_crash_draft(entry)

    def _discard(self, entry):
        if self.editor.discard_crash_draft(entry):
            self.close()


class EventTargetOverlay(_EditorOverlay):
    """Explicitly choose the event a saved frame is used for (Save & use)."""

    def __init__(self, editor, events, **kwargs):
        super().__init__(editor, **kwargs)
        self.events = list(events or [])
        card = self._card((0.74, 0.8))
        card.add_widget(_label('SAVE & USE FOR WHICH EVENT?', height=dp(36),
                               font_size=FONT_NORMAL, bold=True,
                               color=(0, 0, 0, 1), halign='center'))
        scroll = ScrollView(size_hint=(1, 1))
        grid = GridLayout(cols=1, spacing=dp(6), size_hint_y=None,
                          padding=(0, dp(4)))
        grid.bind(minimum_height=grid.setter('height'))
        if not self.events:
            grid.add_widget(_label(
                'No events yet. Create an event in the Events workspace first.',
                height=dp(40), color=(0.2, 0.2, 0.2, 1)))
        active_id = editor.active_event_id()
        for event in self.events:
            label = event['name'] + ('  [ACTIVE]' if event['id'] == active_id else '')
            templates = ((event.get('settings') or {}).get('templates') or [])
            label += f'  ({len(templates)} frame(s))'
            button = _dialog_button(
                f'SAVE & USE FOR  {label}',
                lambda _b, event_id=event['id']: self._choose(event_id),
                width=dp(560), height=dp(38), font_size=FONT_TINY)
            if event['id'] == active_id:
                _style_button(button, fill=ui_v2.INK, line=ui_v2.INK,
                              text_color=ui_v2.PAPER)
            grid.add_widget(button)
        scroll.add_widget(grid)
        card.add_widget(scroll)
        card.add_widget(_dialog_button('CANCEL', self.close,
                                     color=screens.CANCEL_COLOR))
        self.add_widget(card)

    def _choose(self, event_id):
        self.close()
        self.editor.save_and_use_for_event(event_id)


class _ProofingGrid(Widget):
    """Optional fine drafting grid behind the page proof."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.bind(pos=self._sync, size=self._sync)

    def _sync(self, *_args):
        self.canvas.clear()
        step = dp(24)
        with self.canvas:
            Color(*ui_v2.INK[:3], 0.045)
            x = self.x
            while x <= self.right:
                Line(points=[x, self.y, x, self.top], width=1)
                x += step
            y = self.y
            while y <= self.top:
                Line(points=[self.x, y, self.right, y], width=1)
                y += step


class _CanvasViewport(StencilView, FloatLayout):
    """Keep panned artwork and selection handles inside the canvas workspace."""


class EditorCanvas(RelativeLayout):
    """Zoomable layered canvas: rendered composition under interactive overlays."""

    def __init__(self, editor, **kwargs):
        super().__init__(**kwargs)
        self.editor = editor
        self.preview = Image(fit_mode='fill', allow_stretch=True)
        self.preview.size_hint = (None, None)
        self.add_widget(self.preview)
        self._live_canvas = Canvas()
        self.canvas.add(self._live_canvas)
        self._live_layers = {}
        self._live_active = False
        self._live_page = None
        self._live_clip = []
        self._tiles_revision = None
        self._live_ready = False
        # Draw above the preview but inside RelativeLayout's Push/PopMatrix.
        self._overlay_canvas = Canvas()
        self.canvas.add(self._overlay_canvas)
        self.transform = None
        self._page_key = None
        self._handles = []
        self._drag = None
        self._pan = None
        self._guides = []
        self.user_guides = []
        self._guide_drag = None
        self.bind(pos=self._layout_preview, size=self._layout_preview)

    # -- view transform -----------------------------------------------------

    @property
    def _fit(self):
        """Legacy-compatible fit tuple ``(x, y, w, h, scale)`` for scripted checks."""
        if self.transform is None:
            return None
        view_x, view_y, view_w, view_h = self.transform.doc_rect_to_view(
            0, 0, self.transform.doc_width, self.transform.doc_height)
        return (view_x, view_y, view_w, view_h, self.transform.scale)

    def _layout_preview(self, *args):
        page = self.editor.model.document.page
        page_key = (int(page.width), int(page.height), round(self.width, 2),
                    round(self.height, 2))
        if self.transform is None or self._page_key != page_key:
            self.transform = geo.fit_transform(
                page.width, page.height, max(2.0, self.width),
                max(2.0, self.height), margin=dp(16))
            self._page_key = page_key
        self._sync_preview_position()
        self._redraw_overlay()

    def _sync_preview_position(self):
        if self.transform is None:
            return
        page = self.editor.model.document.page
        view_x, view_y, view_w, view_h = self.transform.doc_rect_to_view(
            0, 0, page.width, page.height)
        self.preview.pos = (view_x, view_y)
        self.preview.size = (max(1, view_w), max(1, view_h))
        self._sync_live_position()

    def set_layer_tiles(self, tiles):
        self._live_canvas.clear()
        self._live_layers = {}
        self._live_page = None
        self._live_clip = []
        self._tiles_revision = self.editor.model.revision if tiles is not None else None
        if tiles is None:
            self._live_active = False
            self.preview.opacity = 1
            return
        with self._live_canvas:
            StencilPush()
            self._live_clip.append(Rectangle())
            StencilUse()
            self._live_colour = Color(1, 1, 1, 0)
            self._live_page = Rectangle()
            for layer_id, width, height, pixels in tiles:
                texture = Texture.create(size=(width, height), colorfmt='rgba')
                texture.blit_buffer(pixels, colorfmt='rgba', bufferfmt='ubyte')
                texture.flip_vertical()
                PushMatrix()
                rotation = Rotate()
                rectangle = Rectangle(texture=texture)
                PopMatrix()
                self._live_layers[layer_id] = (rectangle, rotation)
            StencilUnUse()
            self._live_clip.append(Rectangle())
            StencilPop()
        self._sync_live_position()

    def _sync_live_position(self):
        if self._live_page is None or self.transform is None:
            return
        page = self.editor.model.document.page
        x, y, width, height = self._doc_to_widget(0, 0, page.width, page.height)
        self._live_page.pos, self._live_page.size = (x, y), (width, height)
        for clip in self._live_clip:
            clip.pos, clip.size = (x, y), (width, height)
        self._live_colour.a = 1 if self._live_active else 0
        for layer in self.editor.model.layers:
            if layer.id not in self._live_layers:
                continue
            rectangle, rotation = self._live_layers[layer.id]
            x, y, width, height = self._doc_to_widget(
                layer.x, layer.y, layer.width, layer.height)
            rectangle.pos, rectangle.size = (x, y), (width, height)
            rotation.origin = (x + width / 2, y + height / 2)
            rotation.angle = -layer.rotation
        self.preview.opacity = 0 if self._live_active else 1

    def actual_size(self):
        if self.transform is None:
            self._layout_preview()
        self.zoom_by(1 / self.transform.scale)

    def fit(self):
        self.transform = None
        self._page_key = None
        self._layout_preview()

    def set_preview_texture(self, texture):
        self.preview.texture = texture
        if texture is None:
            self.set_layer_tiles(None)
        if self._drag is None:
            self._live_active = False
        self._sync_live_position()
        self._redraw_overlay()

    def zoom_by(self, factor, anchor_view=None):
        if self.transform is None:
            self._layout_preview()
        if self.transform is None:
            return
        if anchor_view is None:
            anchor_view = (self.width / 2.0, self.height / 2.0)
        target_scale = self.transform.scale * float(factor)
        if target_scale < CANVAS_MIN_SCALE or target_scale > CANVAS_MAX_SCALE:
            return
        self.transform = self.transform.scaled(float(factor), anchor_view=anchor_view)
        self._sync_preview_position()
        self._redraw_overlay()

    def _doc_to_widget(self, x, y, width=0, height=0):
        if self.transform is None:
            self._layout_preview()
        return self.transform.doc_rect_to_view(x, y, width, height)

    def _widget_to_doc(self, px, py):
        if self.transform is None:
            self._layout_preview()
        return self.transform.view_to_doc(px, py)

    # -- overlay drawing ----------------------------------------------------

    def _pages(self):
        return self.editor.model.document.page

    def _redraw_overlay(self):
        self._overlay_canvas.clear()
        self._handles = []
        if self.transform is None:
            return
        page = self._pages()
        doc_x, doc_y, doc_w, doc_h = self._doc_to_widget(0, 0, page.width, page.height)
        with self._overlay_canvas:
            # Paper proof sits on the light table with a soft printed shadow.
            Color(*ui_v2.INK[:3], 0.10)
            Rectangle(pos=(doc_x + dp(2), doc_y - dp(2)),
                      size=(doc_w, doc_h))
            Color(*ui_v2.INK[:3], 0.42)
            Line(rectangle=(doc_x, doc_y, doc_w, doc_h), width=1.1)
        if getattr(self.editor, 'grid_enabled', False):
            self._draw_artboard_grid(page, doc_x, doc_y, doc_w, doc_h)
        if getattr(self.editor, 'guides_enabled', False):
            self._draw_alignment_guides(page, doc_x, doc_y, doc_w, doc_h)
        layers = self.editor.model.layers
        selected_ids = self.editor.model.selected_ids
        for layer in layers:
            is_selected = layer.id in selected_ids
            corners = geo.rotated_corners(layer.x, layer.y, layer.width, layer.height,
                                         layer.rotation)
            points = []
            for corner_x, corner_y in corners:
                view_x, view_y = self.transform.doc_to_view(corner_x, corner_y)
                points.extend([view_x, view_y])
            with self._overlay_canvas:
                if is_selected:
                    Color(*_tint(ACCENT_COLOR))
                elif layer.visible:
                    Color(*ui_v2.RULE_STRONG)
                else:
                    Color(*ui_v2.INK_3[:3], 0.45)
                Line(points=points + points[:2], width=2 if is_selected else 1.1)
        self._draw_selection(selected_ids)
        for guide in self._guides:
            with self._overlay_canvas:
                # Photoshop-style magenta smart snap guide
                Color(0.96, 0.16, 0.56, 0.92)
                if guide.axis == 'x':
                    view_x, _ = self.transform.doc_to_view(guide.position, 0)
                    Line(points=[view_x, doc_y, view_x, doc_y + doc_h], width=1.2)
                else:
                    _, view_y = self.transform.doc_to_view(0, guide.position)
                    Line(points=[doc_x, view_y, doc_x + doc_w, view_y], width=1.2)
        if getattr(self.editor, 'rulers_enabled', False):
            self._draw_smart_measurements(page, doc_x, doc_y, doc_w, doc_h, selected_ids)

    def _draw_artboard_grid(self, page, doc_x, doc_y, doc_w, doc_h):
        step = GRID_STEP
        while step * self.transform.scale < dp(14):
            step *= 2
        with self._overlay_canvas:
            Color(*ui_v2.INK[:3], 0.12)
            x = step
            while x < page.width:
                vx, _ = self.transform.doc_to_view(x, 0)
                Line(points=[vx, doc_y, vx, doc_y + doc_h], width=1)
                x += step
            y = step
            while y < page.height:
                _, vy = self.transform.doc_to_view(0, y)
                Line(points=[doc_x, vy, doc_x + doc_w, vy], width=1)
                y += step

    def _draw_alignment_guides(self, page, doc_x, doc_y, doc_w, doc_h):
        cx, cy = self.transform.doc_to_view(page.width / 2.0, page.height / 2.0)
        mx = page.width * 0.05
        my = page.height * 0.05
        sx, sy, sw, sh = self._doc_to_widget(mx, my, page.width - 2 * mx, page.height - 2 * my)
        with self._overlay_canvas:
            # Center crosshair guides
            Color(0.14, 0.34, 0.84, 0.34)
            Line(points=[cx, doc_y, cx, doc_y + doc_h], width=1, dash_length=5, dash_offset=4)
            Line(points=[doc_x, cy, doc_x + doc_w, cy], width=1, dash_length=5, dash_offset=4)
            # 5% print-safe margin box
            Color(0.12, 0.48, 0.30, 0.36)
            Line(rectangle=(sx, sy, sw, sh), width=1, dash_length=4, dash_offset=4)
            # Photoshop-style user-placed cyan guides (pulled from top/left rulers)
            for idx, guide in enumerate(self.user_guides):
                active = (self._guide_drag is not None and self._guide_drag.get('index') == idx)
                Color(0.0, 0.78, 0.92, 0.98 if active else 0.84)
                if guide['axis'] == 'x':
                    vx, _ = self.transform.doc_to_view(guide['pos'], 0)
                    Line(points=[vx, self.y, vx, self.top], width=1.4 if active else 1.1)
                else:
                    _, vy = self.transform.doc_to_view(0, guide['pos'])
                    Line(points=[self.x, vy, self.right, vy], width=1.4 if active else 1.1)

    def _draw_smart_measurements(self, page, doc_x, doc_y, doc_w, doc_h, selected_ids):
        """Photoshop-style live magenta distance & dimension guides for the active layer."""
        if len(selected_ids) != 1:
            return
        layer = self.editor.model.get_layer(selected_ids[0])
        if layer is None:
            return
        from kivy.core.text import Label as CoreLabel
        from kivy.graphics import RoundedRectangle as _RR

        lx, ly, lw, lh = self._doc_to_widget(layer.x, layer.y, layer.width, layer.height)
        mid_x = lx + lw / 2.0
        mid_y = ly + lh / 2.0
        left_gap = int(round(layer.x))
        right_gap = int(round(page.width - (layer.x + layer.width)))
        top_gap = int(round(layer.y))
        bottom_gap = int(round(page.height - (layer.y + layer.height)))
        magenta = (0.95, 0.16, 0.56, 0.90)

        def _pill(text, cx, cy):
            lbl = CoreLabel(text=text, font_size=sp(9.5),
                            font_name=ui_v2.FONT_MONO_STRONG, color=(1, 1, 1, 1))
            lbl.refresh()
            tex = lbl.texture
            pw = tex.width + dp(8)
            ph = tex.height + dp(4)
            px = cx - pw / 2.0
            py = cy - ph / 2.0
            Color(*magenta)
            _RR(pos=(px, py), size=(pw, ph), radius=[dp(3)])
            Color(1, 1, 1, 1)
            Rectangle(texture=tex, pos=(px + dp(4), py + dp(2)), size=tex.size)

        with self._overlay_canvas:
            # Left distance line
            if left_gap > 0 and lx - doc_x >= dp(18):
                Color(*magenta)
                Line(points=[doc_x, mid_y, lx, mid_y], width=1.1)
                _pill(f'{left_gap}', (doc_x + lx) / 2.0, mid_y)
            # Right distance line
            if right_gap > 0 and (doc_x + doc_w) - (lx + lw) >= dp(18):
                Color(*magenta)
                Line(points=[lx + lw, mid_y, doc_x + doc_w, mid_y], width=1.1)
                _pill(f'{right_gap}', (lx + lw + doc_x + doc_w) / 2.0, mid_y)
            # Top distance line (doc_y + doc_h is top in Kivy coords)
            if top_gap > 0 and (doc_y + doc_h) - (ly + lh) >= dp(18):
                Color(*magenta)
                Line(points=[mid_x, ly + lh, mid_x, doc_y + doc_h], width=1.1)
                _pill(f'{top_gap}', mid_x, (ly + lh + doc_y + doc_h) / 2.0)
            # Bottom distance line
            if bottom_gap > 0 and ly - doc_y >= dp(18):
                Color(*magenta)
                Line(points=[mid_x, doc_y, mid_x, ly], width=1.1)
                _pill(f'{bottom_gap}', mid_x, (doc_y + ly) / 2.0)
            # Live W x H badge below the selected layer
            _pill(f'{int(round(layer.width))}×{int(round(layer.height))}', mid_x, ly - dp(14))

    def _draw_selection(self, selected_ids):
        layers = [layer for layer in self.editor.model.layers
                  if layer.id in selected_ids]
        if not layers:
            return
        if len(layers) == 1:
            layer = layers[0]
            positions = geo.handle_positions(
                layer.x, layer.y, layer.width, layer.height, layer.rotation,
                rotation_handle_distance=dp(28) / self.transform.scale)
            top_mid = geo.rotate_point(
                layer.x + layer.width / 2.0, layer.y, *geo.rect_centre(
                    layer.x, layer.y, layer.width, layer.height), layer.rotation)
            centre = geo.rect_centre(layer.x, layer.y, layer.width, layer.height)
            top_view = self.transform.doc_to_view(*top_mid)
            rotate_view = self.transform.doc_to_view(*positions[geo.ROTATION_HANDLE])
            # Keep the rotation handle reachable when the page edge is close.
            inset = dp(8)
            rotate_view = (
                max(inset, min(self.width - inset, rotate_view[0])),
                max(inset, min(self.height - inset, rotate_view[1])),
            )
            with self._overlay_canvas:
                Color(*_tint(ACCENT_COLOR))
                Line(points=[top_view[0], top_view[1],
                             rotate_view[0], rotate_view[1]], width=1)
            self._draw_handle_marker(geo.ROTATION_HANDLE, rotate_view,
                                     round_handle=True)
            for name in geo.HANDLE_NAMES:
                view = self.transform.doc_to_view(*positions[name])
                self._draw_handle_marker(name, view)
        else:
            bounds = geo.selection_bounds(layers)
            if bounds is None:
                return
            view_x, view_y, view_w, view_h = self._doc_to_widget(*bounds)
            with self._overlay_canvas:
                Color(*_tint(ACCENT_COLOR))
                Line(rectangle=(view_x, view_y, view_w, view_h), width=2)
            for name, (hx, hy) in geo.handle_positions(
                    bounds[0], bounds[1], bounds[2], bounds[3], 0.0,
                    rotation_handle_distance=dp(28) / self.transform.scale).items():
                if name == geo.ROTATION_HANDLE:
                    continue
                self._draw_handle_marker(name, self.transform.doc_to_view(hx, hy))

    def _draw_handle_marker(self, name, view_pos, round_handle=False):
        handle = HANDLE_SIZE
        with self._overlay_canvas:
            Color(1, 1, 1, 1)
            if round_handle:
                Ellipse(pos=(view_pos[0] - handle / 2, view_pos[1] - handle / 2),
                        size=(handle, handle))
            else:
                Rectangle(pos=(view_pos[0] - handle / 2, view_pos[1] - handle / 2),
                          size=(handle, handle))
            Color(0.1, 0.1, 0.1, 1)
            Line(rectangle=(view_pos[0] - handle / 2, view_pos[1] - handle / 2,
                            handle, handle), width=1)
        self._handles.append((name, view_pos[0], view_pos[1]))

    # -- hit testing --------------------------------------------------------

    def _local(self, touch):
        return self.to_local(touch.x, touch.y)

    def _handle_at_view(self, local_x, local_y):
        """Hit-test the *drawn* handles in view space (rotation-aware, clamped)."""
        if self.transform is None:
            return None
        if len(self.editor.model.selected_layers()) != 1:
            return None
        nearest = None
        nearest_distance = None
        for name, handle_x, handle_y in self._handles:
            distance = ((float(local_x) - handle_x) ** 2
                        + (float(local_y) - handle_y) ** 2) ** 0.5
            if distance <= HANDLE_HIT and (nearest_distance is None
                                           or distance < nearest_distance):
                nearest = name
                nearest_distance = distance
        return nearest

    def _layer_at_view(self, local_x, local_y):
        doc_x, doc_y = self._widget_to_doc(local_x, local_y)
        layers = self.editor.model.layers
        index = geo.topmost_layer_at(layers, doc_x, doc_y, skip_locked=True)
        return layers[index] if index is not None else None

    # -- touch --------------------------------------------------------------

    def on_touch_down(self, touch):
        if self.transform is None:
            return super().on_touch_down(touch)
        local_x, local_y = self._local(touch)
        if not (0 <= local_x <= self.width and 0 <= local_y <= self.height):
            return super().on_touch_down(touch)
        self._guides = []
        if touch.button in ('scrollup', 'scrolldown'):
            self._on_scroll(touch, local_x, local_y)
            return True
        if (touch.button in ('middle', 'right')
                or (touch.button == 'left' and self.editor.space_pressed
                    and not self.editor._text_entry_active())):
            self._pan = {'start_view': (local_x, local_y),
                         'start_offset': self.transform.offset}
            touch.grab(self)
            return True
        if self.editor.model.selected_layers() and self.editor.crop_mode:
            layer = self.editor.model.selected_layers()[0]
            if (layer.type == 'photo' and self._point_in_layer(layer, local_x, local_y)):
                self._start_crop(touch, layer.id, local_x, local_y)
                return True
        handle = self._handle_at_view(local_x, local_y)
        if handle == geo.ROTATION_HANDLE:
            layer = self.editor.model.selected_layers()[0]
            self._start_rotate(touch, layer.id, local_x, local_y)
            return True
        if handle is not None and handle in geo.HANDLE_NAMES:
            layer = self.editor.model.selected_layers()[0]
            if not layer.locked:
                self._start_resize(touch, layer.id, handle, local_x, local_y)
            return True
        layer = self._layer_at_view(local_x, local_y)
        if layer is not None:
            if self.editor.shift_pressed:
                self.editor.toggle_layer_selection(layer.id, flush=False)
            elif layer.id not in self.editor.model.selected_ids:
                self.editor.select_layer(layer.id)
            if not layer.locked:
                self._start_move(touch, local_x, local_y)
            return True
        if not self.editor.shift_pressed:
            self.editor.clear_layer_selection()
        return True

    def _user_guide_at_view(self, local_x, local_y, hit_px=None):
        tol = hit_px if hit_px is not None else dp(7)
        for idx, guide in enumerate(self.user_guides):
            if guide['axis'] == 'x':
                vx, _ = self.transform.doc_to_view(guide['pos'], 0)
                if abs(local_x - vx) <= tol:
                    return idx
            else:
                _, vy = self.transform.doc_to_view(0, guide['pos'])
                if abs(local_y - vy) <= tol:
                    return idx
        return None

    def _on_scroll(self, touch, local_x, local_y):
        factor = 1.12 if touch.button == 'scrollup' else 1 / 1.12
        if self.editor.crop_mode:
            layer = self.editor.model.selected_layers()
            if layer and layer[0].type == 'photo':
                self.editor.adjust_crop_zoom(factor)
                return
        self.zoom_by(factor, (local_x, local_y))

    def _point_in_layer(self, layer, local_x, local_y):
        doc_x, doc_y = self._widget_to_doc(local_x, local_y)
        return geo.point_in_layer(layer.x, layer.y, layer.width, layer.height,
                                  layer.rotation, doc_x, doc_y)

    # -- gestures -----------------------------------------------------------

    def _grab(self, touch):
        self._live_ready = self._tiles_revision == self.editor.model.revision
        if hasattr(touch, 'grab'):
            touch.grab(self)

    def _start_move(self, touch, local_x, local_y):
        selected = self.editor.model.selected_layers()
        if not selected:
            return
        self.editor.model.begin_gesture()
        doc_x, doc_y = self._widget_to_doc(local_x, local_y)
        self._drag = {
            'mode': 'move',
            'start_doc': (doc_x, doc_y),
            'boxes': {layer.id: (layer.x, layer.y, layer.width, layer.height)
                      for layer in selected},
            'ids': [layer.id for layer in selected],
            'bounds': geo.selection_bounds(selected),
        }
        self._grab(touch)

    def _start_resize(self, touch, layer_id, handle, local_x, local_y):
        layer = self.editor.model.get_layer(layer_id)
        self.editor.model.begin_gesture()
        doc_x, doc_y = self._widget_to_doc(local_x, local_y)
        self._drag = {
            'mode': 'resize',
            'id': layer_id,
            'handle': handle,
            'start_doc': (doc_x, doc_y),
            'start_box': (layer.x, layer.y, layer.width, layer.height),
            'rotation': layer.rotation,
        }
        self._grab(touch)

    def _start_rotate(self, touch, layer_id, local_x, local_y):
        layer = self.editor.model.get_layer(layer_id)
        self.editor.model.begin_gesture()
        doc_x, doc_y = self._widget_to_doc(local_x, local_y)
        centre = geo.rect_centre(layer.x, layer.y, layer.width, layer.height)
        self._drag = {
            'mode': 'rotate',
            'id': layer_id,
            'centre': centre,
            'start_angle': geo.angle_from_centre(centre[0], centre[1], doc_x, doc_y),
            'start_rotation': layer.rotation,
        }
        self._grab(touch)

    def _start_crop(self, touch, layer_id, local_x, local_y):
        layer = self.editor.model.get_layer(layer_id)
        self.editor.model.begin_gesture()
        doc_x, doc_y = self._widget_to_doc(local_x, local_y)
        self._drag = {
            'mode': 'crop',
            'id': layer_id,
            'start_doc': (doc_x, doc_y),
            'start_crop': dict(layer.crop or {'x': 0.5, 'y': 0.5, 'zoom': 1.0}),
            'image_size': self.editor.sample_image_size(layer.source),
            'layer_size': (layer.width, layer.height),
        }
        self._grab(touch)

    def on_touch_move(self, touch):
        if getattr(touch, 'grab_current', None) is not self:
            return super().on_touch_move(touch)
        local_x, local_y = self._local(touch)
        if self._guide_drag is not None:
            idx = self._guide_drag['index']
            axis = self._guide_drag['axis']
            if 0 <= idx < len(self.user_guides):
                doc_x, doc_y = self._widget_to_doc(local_x, local_y)
                pos_val = round(doc_y if axis == 'y' else doc_x, 1)
                self.user_guides[idx]['pos'] = pos_val
                self.editor.set_status(
                    f'{"Horizontal" if axis == "y" else "Vertical"} guide: {int(round(pos_val))} px (drag back to ruler to remove)')
                self._redraw_overlay()
            return True
        if self._pan is not None:
            offset = self._pan['start_offset']
            start = self._pan['start_view']
            self.transform = geo.ViewTransform(
                self.transform.scale,
                (offset[0] + (local_x - start[0]), offset[1] + (local_y - start[1])),
                self.transform.document_size)
            self._sync_preview_position()
            self._redraw_overlay()
            return True
        if self._drag is None:
            return super().on_touch_move(touch)
        mode = self._drag['mode']
        if mode == 'move':
            self._move_drag(local_x, local_y)
        elif mode == 'resize':
            self._resize_drag(local_x, local_y)
        elif mode == 'rotate':
            self._rotate_drag(local_x, local_y)
        elif mode == 'crop':
            self._crop_drag(local_x, local_y)
        if mode != 'crop' and self._live_ready and self._live_layers:
            self._live_active = True
            self._sync_live_position()
            self.editor.on_canvas_changed(preview=False, numeric=False)
        else:
            self.editor.on_canvas_changed(numeric=False)
        return True

    def _move_drag(self, local_x, local_y):
        start_x, start_y = self._drag['start_doc']
        doc_x, doc_y = self._widget_to_doc(local_x, local_y)
        delta_x = doc_x - start_x
        delta_y = doc_y - start_y
        ids = self._drag['ids']
        boxes = self._drag['boxes']
        layers = [self.editor.model.get_layer(layer_id) for layer_id in ids]
        layers = [layer for layer in layers if layer is not None]
        if not layers:
            return
        if any(layer.locked for layer in layers):
            return
        # Snap the moving selection as one axis-aligned rectangle.
        bounds = self._drag['bounds']
        if bounds is not None and self.editor.snap_enabled:
            candidates = geo.snapping_candidates(
                self.editor.model.document.page.width,
                self.editor.model.document.page.height,
                self.editor.model.layers, exclude_ids=set(ids),
                grid=GRID_STEP if self.editor.grid_enabled else 0.0)
            if getattr(self.editor, 'guides_enabled', False):
                for guide in self.user_guides:
                    candidates.append(geo.SnapCandidate(guide['axis'], guide['pos'], 'guide'))
            tolerance = geo.screen_threshold_to_doc(SNAP_SCREEN_PX, self.transform.scale)
            snapped_x, snapped_y, guides = geo.snap_rect(
                bounds[0] + delta_x, bounds[1] + delta_y, bounds[2], bounds[3],
                candidates, tolerance)
            delta_x = snapped_x - bounds[0]
            delta_y = snapped_y - bounds[1]
            self._guides = guides
        page = self.editor.model.document.page
        updates = {}
        for layer in layers:
            x, y, width, height = boxes[layer.id]
            new_x = max(0.0, min(page.width - width, x + delta_x))
            new_y = max(0.0, min(page.height - height, y + delta_y))
            updates[layer.id] = {'x': new_x, 'y': new_y}
        self.editor.model.set_layers_geometry(updates, record=False)
        self._redraw_overlay()

    def _resize_drag(self, local_x, local_y):
        layer = self.editor.model.get_layer(self._drag['id'])
        if layer is None or layer.locked:
            return
        start_x, start_y = self._drag['start_doc']
        doc_x, doc_y = self._widget_to_doc(local_x, local_y)
        delta_x, delta_y = doc_x - start_x, doc_y - start_y
        x, y, width, height = self._drag['start_box']
        rotation = self._drag['rotation']
        aspect = layer.width / layer.height if self.editor.aspect_lock and layer.height else None
        if rotation:
            new_box = geo.resize_rotated_rect(
                x, y, width, height, rotation, self._drag['handle'],
                delta_x, delta_y, aspect=aspect, min_width=1, min_height=1)
        else:
            new_box = geo.resize_rect(
                x, y, width, height, self._drag['handle'], delta_x, delta_y,
                aspect=aspect, min_width=1, min_height=1)
            new_box = geo.clamp_rect_to_page(
                *new_box, self.editor.model.document.page.width,
                self.editor.model.document.page.height)
            # Snapping is disabled while aspect-locked: snapping one edge would
            # break the requested ratio.
            if self.editor.snap_enabled and aspect is None:
                candidates = geo.snapping_candidates(
                    self.editor.model.document.page.width,
                    self.editor.model.document.page.height,
                    self.editor.model.layers,
                    exclude_ids={layer.id},
                    grid=GRID_STEP if self.editor.grid_enabled else 0.0)
                tolerance = geo.screen_threshold_to_doc(
                    SNAP_SCREEN_PX, self.transform.scale)
                new_box = geo.snap_resize_rect(*new_box, handle=self._drag['handle'],
                                               candidates=candidates,
                                               tolerance=tolerance)
                new_box = geo.clamp_rect_to_page(
                    *new_box, self.editor.model.document.page.width,
                    self.editor.model.document.page.height)
        self.editor.model.set_layer_geometry(
            layer.id, x=new_box[0], y=new_box[1], width=new_box[2],
            height=new_box[3], record=False)
        self._redraw_overlay()

    def _rotate_drag(self, local_x, local_y):
        layer = self.editor.model.get_layer(self._drag['id'])
        if layer is None or layer.locked:
            return
        doc_x, doc_y = self._widget_to_doc(local_x, local_y)
        centre = self._drag['centre']
        current = geo.angle_from_centre(centre[0], centre[1], doc_x, doc_y)
        rotation = self._drag['start_rotation'] + (current - self._drag['start_angle'])
        snap = ROTATION_SNAP_DEGREES if self.editor.shift_pressed else None
        rotation = geo.normalise_angle(
            self._drag['start_rotation'] + (current - self._drag['start_angle']))
        if snap:
            rotation = geo.normalise_angle(round(rotation / snap) * snap)
        self.editor.model.set_layer_rotation(layer.id, rotation, record=False)
        self._redraw_overlay()

    def _crop_drag(self, local_x, local_y):
        layer = self.editor.model.get_layer(self._drag['id'])
        if layer is None or layer.locked:
            return
        start_x, start_y = self._drag['start_doc']
        doc_x, doc_y = self._widget_to_doc(local_x, local_y)
        crop = geo.pan_crop(
            self._drag['start_crop'], doc_x - start_x, doc_y - start_y,
            self._drag['image_size'], self._drag['layer_size'])
        self.editor.model.set_photo_crop(
            layer.id, crop_x=crop['x'], crop_y=crop['y'], zoom=crop['zoom'],
            record=False)
        self._redraw_overlay()

    def on_touch_up(self, touch):
        if getattr(touch, 'grab_current', None) is not self:
            return super().on_touch_up(touch)
        if hasattr(touch, 'ungrab'):
            touch.ungrab(self)
        if self._guide_drag is not None:
            idx = self._guide_drag['index']
            axis = self._guide_drag['axis']
            self._guide_drag = None
            local_x, local_y = self._local(touch)
            ruler_band = dp(20)
            page = self._pages()
            if 0 <= idx < len(self.user_guides):
                pos_val = self.user_guides[idx]['pos']
                dropped_on_ruler = (
                    (axis == 'y' and local_y >= self.height - ruler_band)
                    or (axis == 'x' and local_x <= ruler_band)
                    or pos_val < -20 or pos_val > (page.height + 20 if axis == 'y' else page.width + 20)
                )
                if dropped_on_ruler:
                    self.user_guides.pop(idx)
                    self.editor.set_status('Guide removed')
                else:
                    self.editor.set_status(
                        f'Placed {"horizontal" if axis == "y" else "vertical"} guide at {int(round(pos_val))} px')
            self._redraw_overlay()
            return True
        was_gesture = self._drag is not None
        keep_live = was_gesture and self._drag['mode'] != 'crop' and self._live_ready
        self._pan = None
        self._drag = None
        self._guides = []
        if was_gesture:
            added = self.editor.model.end_gesture()
            if keep_live:
                self._tiles_revision = self.editor.model.revision
            self.editor.on_canvas_changed()
            if added:
                self.editor.set_status('Edit applied (undo available)')
        self._redraw_overlay()
        return True


class _LayerDragHandle(Widget):
    """Clean color-coded type dot that also drags a layer row up/down to reorder."""

    def __init__(self, editor, layer_id, layer_type='image', **kwargs):
        super().__init__(size_hint=(None, 1), width=dp(20), **kwargs)
        self.editor = editor
        self.layer_id = layer_id
        self._dragging = False
        dot_color = {
            'photo': ui_v2.ACCENT,
            'text': ui_v2.SUCCESS,
            'image': ui_v2.INK_3,
        }.get(layer_type, ui_v2.INK_3)
        from kivy.graphics import RoundedRectangle as _RR
        with self.canvas:
            Color(*dot_color)
            self._dot = _RR(pos=self.pos, size=(dp(7), dp(7)), radius=[dp(2)])
        self.bind(pos=self._sync_dot, size=self._sync_dot)
        self._sync_dot()

    def _sync_dot(self, *_args):
        self._dot.pos = (self.center_x - dp(3.5), self.center_y - dp(3.5))

    def on_touch_down(self, touch):
        local_x, local_y = self.to_widget(touch.x, touch.y)
        if not (0 <= local_x <= self.width and 0 <= local_y <= self.height):
            return super().on_touch_down(touch)
        self._dragging = True
        touch.grab(self)
        self.editor.layer_panel.start_drag(self.layer_id)
        self.editor.set_status('Drag the layer up/down and release to reorder')
        return True

    def on_touch_move(self, touch):
        if getattr(touch, 'grab_current', None) is not self:
            return super().on_touch_move(touch)
        self.editor.layer_panel.update_drag(touch.x, touch.y)
        return True

    def on_touch_up(self, touch):
        if getattr(touch, 'grab_current', None) is not self:
            return super().on_touch_up(touch)
        if hasattr(touch, 'ungrab'):
            touch.ungrab(self)
        self._dragging = False
        target = self.editor.layer_panel.finish_drag(touch.x, touch.y)
        if target is not None:
            self.editor.move_layer_row(self.layer_id, target)
        return True


def _middle_shorten(text, limit=34):
    """Shorten a label in the middle so long layer names stay distinguishable."""
    text = str(text)
    if len(text) <= limit:
        return text
    keep = max(4, (limit - 1) // 2)
    return text[:keep] + '\u2026' + text[-keep:]


class LayerRow(BoxLayout):
    """One compact layer row; secondary operations act on the selection."""

    def __init__(self, editor, layer, index, **kwargs):
        super().__init__(orientation='horizontal', size_hint_y=None, height=dp(36),
                         spacing=dp(4), padding=(dp(4), dp(2)), **kwargs)
        self.editor = editor
        self.layer_id = layer.id
        self.selected = layer.id in editor.model.selected_ids
        self._drag_active = False
        self._drop_target = False
        self._press_pos = None
        from kivy.graphics import RoundedRectangle as _RR
        with self.canvas.before:
            Color(*SELECTED_FILL[:3], 1.0 if self.selected else 0.0)
            self._selection_rect = _RR(pos=self.pos, size=self.size, radius=[dp(6)])
        with self.canvas.after:
            Color(*ui_v2.TRANSPARENT)
            self._row_rule = Line(points=[], width=1)
        self.bind(pos=self._sync_selection_rect, size=self._sync_selection_rect)
        kind = {'photo': 'PHOTO', 'image': 'ART', 'text': 'TEXT'}.get(
            layer.type, layer.type.upper())
        self.display_text = f'{kind} {_middle_shorten(layer.name, 30)}'
        self.drag_handle = _LayerDragHandle(editor, layer.id, layer_type=layer.type)
        self.add_widget(self.drag_handle)
        self.name_button = _make_button(
            _middle_shorten(layer.name, 26), self._on_name_release,
            height=dp(30), font_size=sp(12),
            fill=ui_v2.TRANSPARENT,
            line=ui_v2.TRANSPARENT,
            text_color=TEXT_COLOR if self.selected else MUTED_COLOR,
            font=ui_v2.FONT_STRONG if self.selected else ui_v2.FONT_BODY)
        self.name_button.size_hint_x = 1
        self.name_button.halign = 'left'
        self.add_widget(self.name_button)
        self.visibility_button = _make_button(
            '\u4a03' if layer.visible else '\u4a02',
            lambda *_: self.editor.toggle_layer_visible(self.layer_id),
            width=dp(28), height=dp(34), font_size=sp(17),
            font=str(ui_v2.FONT_DIR / 'hugeicons.ttf'),
            fill=ui_v2.TRANSPARENT, line=ui_v2.TRANSPARENT)
        self.visibility_button.action_label = 'Hide layer' if layer.visible else 'Show layer'
        self.add_widget(self.visibility_button)
        self.lock_button = _make_button(
            '\u42c5' if layer.locked else '\u42c4',
            lambda *_: self.editor.toggle_layer_locked(self.layer_id),
            width=dp(28), height=dp(34), font_size=sp(17),
            font=str(ui_v2.FONT_DIR / 'hugeicons.ttf'),
            fill=ui_v2.TRANSPARENT, line=ui_v2.TRANSPARENT,
            text_color=ui_v2.RED if layer.locked else FAINT_COLOR)
        self.lock_button.action_label = 'Unlock layer' if layer.locked else 'Lock layer'
        self.add_widget(self.lock_button)

    def on_touch_down(self, touch):
        if (not self.collide_point(*touch.pos)
                or getattr(touch, 'button', 'left') != 'left'
                or any(control.collide_point(*touch.pos) for control in
                       (self.visibility_button, self.lock_button))):
            return super().on_touch_down(touch)
        self._press_pos = self.to_window(*touch.pos)
        touch.grab(self)
        self.name_button.state = 'down'
        return True

    def on_touch_move(self, touch):
        if getattr(touch, 'grab_current', None) is not self:
            return super().on_touch_move(touch)
        pointer = self.to_window(*touch.pos)
        if self._press_pos is None:
            return True
        if not self._drag_active:
            dx = pointer[0] - self._press_pos[0]
            dy = pointer[1] - self._press_pos[1]
            if dx * dx + dy * dy < dp(6) ** 2:
                return True
            self.editor._last_layer_click = (None, 0.0)
            self.editor.layer_panel.start_drag(self.layer_id)
            self.name_button.state = 'normal'
        self.editor.layer_panel.update_drag(*pointer)
        return True

    def on_touch_up(self, touch):
        if getattr(touch, 'grab_current', None) is not self:
            return super().on_touch_up(touch)
        touch.ungrab(self)
        self._press_pos = None
        self.name_button.state = 'normal'
        if self._drag_active:
            target = self.editor.layer_panel.finish_drag(*self.to_window(*touch.pos))
            if target is not None:
                self.editor.move_layer_row(self.layer_id, target)
        elif self.collide_point(*touch.pos):
            self.name_button.dispatch('on_release')
        return True

    def _sync_selection_rect(self, *args):
        self._selection_rect.pos = self.pos
        self._selection_rect.size = self.size
        self._row_rule.points = [self.x, self.y, self.right, self.y]

    @property
    def drag_active(self):
        return self._drag_active

    def set_drag_active(self, active):
        self._drag_active = bool(active)
        self.opacity = 0.70 if self._drag_active else 1.0
        self._sync_name_style()

    def set_drop_target(self, active):
        self._drop_target = bool(active)
        self._sync_name_style()

    def _sync_name_style(self):
        if self._drag_active or self._drop_target or self.selected:
            self.name_button.background_color = list(SELECTED_FILL)
            self.name_button.color = TEXT_COLOR
        else:
            self.name_button.background_color = list(ui_v2.TRANSPARENT)
            self.name_button.color = MUTED_COLOR

    def _on_name_release(self, *args):
        now = time.monotonic()
        last_id, last_time = getattr(self.editor, '_last_layer_click', (None, 0.0))
        if last_id == self.layer_id and now - last_time <= 0.45:
            self.editor._last_layer_click = (None, 0.0)
            self.editor.begin_layer_rename(self.layer_id)
            return
        self.editor._last_layer_click = (self.layer_id, now)
        self.editor.on_layer_row_click(self.layer_id,
                                       shift=self.editor.shift_pressed)


class LayerListPanel(ScrollView):
    """Scrollable layer list, top layer first (reliable drag/drop + arrows)."""

    AUTO_SCROLL_MARGIN = dp(30)
    AUTO_SCROLL_STEP = 0.06

    def __init__(self, editor, **kwargs):
        kwargs.setdefault('do_scroll_x', False)
        kwargs.setdefault('scroll_type', ['bars'])
        super().__init__(**kwargs)
        self.editor = editor
        self.grid = GridLayout(cols=1, spacing=dp(3), size_hint_y=None)
        self.grid.bind(minimum_height=self.grid.setter('height'))
        self.add_widget(self.grid)
        self._drag_layer_id = None
        self._drag_row = None
        self._drop_slot = None
        self._drop_target_row = None
        self._pointer = None
        self._auto_scroll_event = None
        with self.canvas.after:
            Color(*_tint(ACCENT_COLOR))
            self._drop_line = Line(points=[], width=dp(3))

    # -- rebuild / ordering ------------------------------------------------

    def rebuild(self):
        self._clear_drag_state()
        self.grid.clear_widgets()
        layers = self.editor.model.layers
        for index in range(len(layers) - 1, -1, -1):
            self.grid.add_widget(LayerRow(self.editor, layers[index], index))

    def display_rows(self):
        """Rows in visible order: top (front) first, bottom (back) last."""
        return [child for child in reversed(self.grid.children)
                if isinstance(child, LayerRow)]

    def rows_for_layer(self, layer_id):
        return [row for row in self.display_rows() if row.layer_id == layer_id]

    # -- targets (display top-first <-> document bottom-first) -------------

    def insertion_slot_at_window(self, window_x, window_y):
        """Display gap slot (0 = above front row, count = below back row)."""
        rows = self.display_rows()
        if not rows:
            return 0
        slot = 0
        for row in rows:
            _row_x, row_y = row.to_window(row.x, row.y)
            center_y = row_y + row.height / 2.0
            if center_y > window_y:
                slot += 1
            else:
                break
        return max(0, min(len(rows), slot))

    def display_slot_for_document_index(self, layer_id):
        ids = [layer.id for layer in self.editor.model.layers]
        if layer_id not in ids:
            return None
        return len(ids) - 1 - ids.index(layer_id)

    def document_index_for_display_slot(self, layer_id, slot):
        """Convert a display gap slot into the final document layer index."""
        ids = [layer.id for layer in self.editor.model.layers]
        if layer_id not in ids:
            return None
        count = len(ids)
        current_display = count - 1 - ids.index(layer_id)
        slot = max(0, min(int(slot), count))
        adjusted = slot - 1 if slot > current_display else slot
        adjusted = max(0, min(count - 1, adjusted))
        return count - 1 - adjusted

    def document_index_at_window(self, window_x, window_y, dragged_layer_id=None):
        """Target document layer index for a pointer position.

        Without a dragged layer this maps the row under the pointer; with a
        dragged layer it uses the gap/insertion mapping (front = index count-1).
        """
        if dragged_layer_id is not None:
            if self.display_slot_for_document_index(dragged_layer_id) is None:
                return None
            return self.document_index_for_display_slot(
                dragged_layer_id, self.insertion_slot_at_window(window_x, window_y))
        rows = self.display_rows()
        for display_index, row in enumerate(rows):
            _row_x, row_y = row.to_window(row.x, row.y)
            if row_y <= window_y <= row_y + row.height:
                return len(rows) - 1 - display_index
        return None

    # -- drag lifecycle / feedback / auto-scroll ---------------------------

    def start_drag(self, layer_id):
        self._drag_layer_id = layer_id
        self._drag_row = next(iter(self.rows_for_layer(layer_id)), None)
        if self._drag_row is not None:
            self._drag_row.set_drag_active(True)
        self._drop_line.points = []

    def update_drag(self, window_x, window_y):
        if self._drag_layer_id is None:
            return
        self._pointer = (window_x, window_y)
        slot = self.insertion_slot_at_window(window_x, window_y)
        self._drop_slot = slot
        self._draw_drop_indicator(slot)
        self._schedule_auto_scroll(window_y)

    def finish_drag(self, window_x, window_y):
        if self._drag_layer_id is None:
            self._clear_drag_state()
            return None
        target = self.document_index_at_window(
            window_x, window_y, dragged_layer_id=self._drag_layer_id)
        self._clear_drag_state()
        return target

    def cancel_drag(self):
        self._clear_drag_state()

    def _clear_drag_state(self):
        if self._auto_scroll_event is not None:
            try:
                Clock.unschedule(self._auto_scroll_event)
            except Exception:
                pass
            self._auto_scroll_event = None
        if self._drag_row is not None:
            try:
                self._drag_row.set_drag_active(False)
            except Exception:
                pass
        if self._drop_target_row is not None:
            try:
                self._drop_target_row.set_drop_target(False)
            except Exception:
                pass
        self._drag_layer_id = None
        self._drag_row = None
        self._drop_target_row = None
        self._drop_slot = None
        self._pointer = None
        if hasattr(self, '_drop_line'):
            self._drop_line.points = []

    def _draw_drop_indicator(self, slot):
        rows = self.display_rows()
        if not rows:
            self._drop_line.points = []
            return
        slot = max(0, min(len(rows), int(slot)))
        if slot < len(rows):
            row = rows[slot]
            _row_x, row_y = row.to_window(row.x, row.y)
            window_y = row_y + row.height
        else:
            row = rows[-1]
            _row_x, row_y = row.to_window(row.x, row.y)
            window_y = row_y
        # Secondary feedback: highlight the row that will receive the drop.
        new_target = rows[slot] if slot < len(rows) else rows[-1]
        if new_target is not self._drop_target_row:
            if self._drop_target_row is not None:
                self._drop_target_row.set_drop_target(False)
            self._drop_target_row = new_target
            self._drop_target_row.set_drop_target(True)
        # Widget canvas uses window coordinates for this ScrollView's own canvas.
        line_y = max(self.y, min(self.top, window_y))
        self._drop_line.points = [self.x, line_y, self.right, line_y]

    def _schedule_auto_scroll(self, window_y):
        local_y = self.to_local(0, window_y)[1]
        near_edge = (local_y > self.height - self.AUTO_SCROLL_MARGIN
                     or local_y < self.AUTO_SCROLL_MARGIN)
        if near_edge and self._auto_scroll_event is None:
            self._auto_scroll_event = Clock.schedule_interval(
                self._auto_scroll_tick, 0.05)
        elif not near_edge and self._auto_scroll_event is not None:
            try:
                Clock.unschedule(self._auto_scroll_event)
            except Exception:
                pass
            self._auto_scroll_event = None

    def _auto_scroll_tick(self, _dt):
        if self._pointer is None:
            return False
        if self.grid.height <= self.height:
            self.scroll_y = 1.0
            return False
        window_x, window_y = self._pointer
        local_y = self.to_local(0, window_y)[1]
        if local_y > self.height - self.AUTO_SCROLL_MARGIN:
            # Pointer near the top edge: reveal rows above (scroll_y 1 = top).
            self.scroll_y = min(1.0, self.scroll_y + self.AUTO_SCROLL_STEP)
        elif local_y < self.AUTO_SCROLL_MARGIN:
            # Pointer near the bottom edge: reveal rows below.
            self.scroll_y = max(0.0, self.scroll_y - self.AUTO_SCROLL_STEP)
        else:
            return False
        self._draw_drop_indicator(self._drop_slot or 0)
        return True


class LayoutEditorScreen(screens.ColorScreen):
    """Operator layered layout editor (text/image/photo layers, tools, recovery)."""

    # v2 proofing table: warm paper shell instead of the legacy navy backdrop.
    background_color = ui_v2.PAPER

    def __init__(self, app, **kwargs):
        super().__init__(**kwargs)
        self.app = app
        self.model = LayoutEditorModel(templates_dir=app_paths.templates_dir())
        self.model.set_pending_edit_flusher(self.flush_inspector_edits)
        self.crop_mode = False
        self.target_event_id = None
        self.target_event_name = None
        self.snap_enabled = True
        self.grid_enabled = False
        self.rulers_enabled = True
        self.guides_enabled = True
        self.aspect_lock = False
        self.shift_pressed = False
        self.space_pressed = False
        self._overlays = []
        self._text_inputs = set()
        self._focused_inputs = set()
        self._clipboard = []
        self._preview_clock = None
        self._status_clock = None
        self._preview_manager = None
        self._preview_png = None
        self._updating = False
        self._inspector_signature = None
        self._inspector = {}
        self.document_open = False

        # Explicit window-sized root: the editor must not depend on ScreenManager
        # layout timing (the kiosk screens size themselves from Window.*).
        self.root_layout = BoxLayout(
            orientation='vertical',
            size_hint=(None, None),
            size=(Window.width, Window.height),
            pos=(0, 0),
            padding=0,
            spacing=0,
        )
        self.add_widget(self.root_layout)
        self._window_size_handler = self._on_window_resize
        self._key_down_handler = self._on_key_down
        self._key_up_handler = self._on_key_up
        self._window_focus_handler = self._on_window_focus
        Window.bind(size=self._window_size_handler)
        Window.bind(on_key_down=self._key_down_handler)
        Window.bind(on_key_up=self._key_up_handler)
        Window.bind(focus=self._window_focus_handler)
        self._build_preview_manager()
        self._build_toolbar()
        self._build_body()
        # Global operator chrome: every tab keeps the same shell header.
        self._editor_root = self.root_layout
        self.remove_widget(self._editor_root)
        self._editor_root.size_hint = (1, 1)
        self.root_layout = BoxLayout(
            orientation='vertical', size_hint=(None, None),
            size=(Window.width, Window.height), pos=(0, 0),
            padding=0, spacing=0)
        self.global_header = OperatorHeader(
            self.app, active='frames', on_navigate=self._navigate,
            on_photos=getattr(self.app, 'open_photo_folder', None),
            on_customize=self._open_customize)
        self.root_layout.add_widget(self.global_header)
        self.root_layout.add_widget(self._editor_root)
        self._editor_root.remove_widget(self.status_label)
        self.root_layout.add_widget(self.status_label)
        self.add_widget(self.root_layout)
        self.body.bind(size=lambda *_args: Clock.schedule_once(
            self._sync_scroll_layout, 0))
        self._refresh_all()
        Clock.schedule_once(self._force_layout, 0)

    # -- construction -------------------------------------------------------

    def _build_toolbar(self):
        """One document row keeps tools, identity and durable actions together."""
        self.pagebar = BoxLayout(size_hint=(1, None), height=dp(48),
                                 spacing=dp(8), padding=(dp(12), dp(4)))
        self._panel_background(self.pagebar, ui_v2.PAPER_4)
        self.document_title = _label(
            'Untitled layout', size_hint=(1, 1), font_size=sp(15),
            color=TEXT_COLOR, font=ui_v2.FONT_STRONG)
        self.document_title.shorten = True
        self.document_title.max_lines = 1
        self.toolbar_title_label = self.document_title
        self.pagebar_title = self.document_title
        self.pagebar_title_label = self.document_title
        self.pagebar.add_widget(self.document_title)
        self.toolbar = BoxLayout(size_hint=(None, None), width=dp(260),
                                 height=dp(40), spacing=dp(4),
                                 pos_hint={'center_y': .5})
        self.aspect_button = _make_button(
            'Ratio', self.on_toggle_aspect, width=dp(54), height=dp(30),
            font_size=sp(12), font=ui_v2.FONT_BODY,
            fill=ui_v2.TRANSPARENT, line=ui_v2.TRANSPARENT,
            text_color=ui_v2.INK_2)
        self.peek_button = _make_button(
            'Overlay', self.on_toggle_foreground, width=dp(68), height=dp(30),
            font_size=sp(12), font=ui_v2.FONT_BODY,
            fill=ui_v2.TRANSPARENT, line=ui_v2.TRANSPARENT,
            text_color=ui_v2.INK_2)
        self.toolbar.add_widget(self.aspect_button)
        self.toolbar.add_widget(self.peek_button)
        for text, callback, width in (
                ('Undo', self.on_undo, 56),
                ('Redo', self.on_redo, 56)):
            self.toolbar.add_widget(_make_button(
                text, callback, width=dp(width), height=dp(30),
                font_size=sp(12), font=ui_v2.FONT_BODY,
                fill=ui_v2.TRANSPARENT, line=ui_v2.TRANSPARENT,
                text_color=TEXT_COLOR))
        self.pagebar.add_widget(self.toolbar)
        self.save_button = _make_button(
            'Save', self.on_save, width=dp(66), height=dp(32), font_size=sp(12.5),
            fill=ui_v2.BG_PANEL, line=ui_v2.BORDER, text_color=TEXT_COLOR)
        self.save_copy_button = _make_button(
            'Save copy', self.on_save_as, width=dp(82), height=dp(32), font_size=sp(12.5),
            fill=ui_v2.BG_PANEL, line=ui_v2.BORDER, text_color=TEXT_COLOR)
        self.save_use_button = _make_button(
            'Save & use', self.on_enable_for_event, width=dp(106),
            height=dp(32), font_size=sp(12.5),
            fill=_tint(ACCENT_COLOR), line=_tint(ACCENT_COLOR),
            text_color=ui_v2.hex_rgba('#faf9f7'))
        for button in (self.save_button, self.save_copy_button, self.save_use_button):
            button.pos_hint = {'center_y': .5}
            self.pagebar.add_widget(button)
        self.toolbar_primary = self.save_use_button
        self.root_layout.add_widget(self.pagebar)

    def _open_customize(self, *_args):
        from libs.workspace_dock import StudioCustomizeModal

        def _applied(*_a):
            self.background_color = ui_v2.PAPER
            if getattr(self, 'save_use_button', None) is not None:
                self.save_use_button.fill_color = list(ui_v2.ACCENT)
                self.save_use_button.line_color = list(ui_v2.ACCENT)
            if getattr(self, 'canvas_widget', None) is not None:
                self.canvas_widget._redraw_overlay()

        StudioCustomizeModal(on_apply=_applied).open()

    def _make_vector_icon_button(self, kind, callback, *, active=False, size=dp(32)):
        from kivy.uix.behaviors import ButtonBehavior
        from kivy.graphics import RoundedRectangle as _RR

        class _VectorIconBtn(ButtonBehavior, Widget):
            def __init__(self, icon_kind, cb, is_active=False, btn_size=dp(32), **kwargs):
                super().__init__(size_hint=(None, None), size=(btn_size, btn_size), **kwargs)
                self._kind = icon_kind
                self._cb = cb
                self._active = bool(is_active)
                self.text = ''
                self.fill_color = list(ui_v2.BG_RAISED if self._active else ui_v2.TRANSPARENT)
                self.line_color = list(ui_v2.TRANSPARENT)
                self.text_color = list(ui_v2.INK if self._active else ui_v2.INK_2)
                self.color = list(self.text_color)
                with self.canvas.before:
                    self._bg_col = Color(*self.fill_color)
                    self._bg = _RR(pos=self.pos, size=self.size, radius=[dp(7)])
                self.bind(pos=self._draw, size=self._draw, state=self._draw)
                self._draw()

            def set_active(self, is_active):
                self._active = bool(is_active)
                self.fill_color = list(ui_v2.BG_RAISED if self._active else ui_v2.TRANSPARENT)
                self.text_color = list(ui_v2.INK if self._active else ui_v2.INK_2)
                self._draw()

            def _draw(self, *_args):
                self._bg.pos = self.pos
                self._bg.size = self.size
                if self.state == 'down':
                    self._bg_col.rgba = ui_v2.SELECTED
                elif self._active:
                    self._bg_col.rgba = ui_v2.BG_RAISED
                else:
                    self._bg_col.rgba = ui_v2.TRANSPARENT
                self.canvas.after.clear()
                cx, cy = self.center_x, self.center_y
                s = dp(6.8)
                with self.canvas.after:
                    Color(*(ui_v2.INK if (self._active or self.state == 'down') else ui_v2.INK_2))
                    if self._kind == 'photo':
                        Line(rectangle=(cx - s, cy - s * 0.8, s * 2, s * 1.6), width=1.3)
                        Line(points=[cx - s, cy - s * 0.35, cx - s * 0.2, cy + s * 0.2,
                                     cx + s * 0.3, cy - s * 0.2, cx + s, cy + s * 0.3], width=1.2)
                    elif self._kind == 'art':
                        Line(rectangle=(cx - s, cy - s, s * 2, s * 2), width=1.3)
                        Line(circle=(cx, cy, s * 0.42), width=1.2)
                    elif self._kind == 'text':
                        Line(points=[cx - s * 0.85, cy + s * 0.85, cx + s * 0.85, cy + s * 0.85], width=1.5)
                        Line(points=[cx, cy + s * 0.85, cx, cy - s * 0.85], width=1.5)
                        Line(points=[cx - s * 0.4, cy - s * 0.85, cx + s * 0.4, cy - s * 0.85], width=1.3)
                    elif self._kind == 'crop':
                        Line(points=[cx - s * 0.6, cy + s, cx - s * 0.6, cy - s * 0.6, cx + s, cy - s * 0.6], width=1.4)
                        Line(points=[cx - s, cy + s * 0.6, cx + s * 0.6, cy + s * 0.6, cx + s * 0.6, cy - s], width=1.4)
                    elif self._kind == 'snap':
                        Line(points=[cx - s, cy, cx + s, cy], width=1.2)
                        Line(points=[cx, cy - s, cx, cy + s], width=1.2)
                        Line(circle=(cx, cy, s * 0.42), width=1.3)
                    elif self._kind == 'grid':
                        Line(rectangle=(cx - s, cy - s, s * 2, s * 2), width=1.2)
                        Line(points=[cx, cy - s, cx, cy + s], width=1.1)
                        Line(points=[cx - s, cy, cx + s, cy], width=1.1)
                    elif self._kind == 'guides':
                        Line(points=[cx, cy - s, cx, cy + s], width=1.2, dash_length=3, dash_offset=2)
                        Line(points=[cx - s, cy, cx + s, cy], width=1.2, dash_length=3, dash_offset=2)
                        Line(rectangle=(cx - s * 0.7, cy - s * 0.7, s * 1.4, s * 1.4), width=1.0)
                    elif self._kind == 'measure':
                        Line(points=[cx - s, cy, cx + s, cy], width=1.3)
                        Line(points=[cx - s, cy - s * 0.45, cx - s, cy + s * 0.45], width=1.3)
                        Line(points=[cx + s, cy - s * 0.45, cx + s, cy + s * 0.45], width=1.3)
                    elif self._kind == 'zoom_in':
                        Line(points=[cx - s * 0.7, cy, cx + s * 0.7, cy], width=1.5)
                        Line(points=[cx, cy - s * 0.7, cx, cy + s * 0.7], width=1.5)
                    elif self._kind == 'zoom_out':
                        Line(points=[cx - s * 0.7, cy, cx + s * 0.7, cy], width=1.5)

            def on_release(self):
                self._cb()

        return _VectorIconBtn(kind, callback, is_active=active, btn_size=size)

    def _build_tool_rail(self):
        rail = BoxLayout(orientation='vertical', size_hint=(None, 1),
                         width=dp(44), spacing=dp(6),
                         padding=(dp(5), dp(10), dp(5), dp(10)))
        self._panel_background(rail, ui_v2.BG_PANEL)
        rail.add_widget(self._make_vector_icon_button('photo', self.on_add_photo, size=dp(34)))
        rail.add_widget(self._make_vector_icon_button('art', self.on_import_frame, size=dp(34)))
        rail.add_widget(self._make_vector_icon_button('text', self.on_add_text, size=dp(34)))
        rail.add_widget(ui_v2.rule(color=ui_v2.BORDER, height=1))
        self.crop_button = self._make_vector_icon_button('crop', self.on_toggle_crop_mode, size=dp(34))
        rail.add_widget(self.crop_button)
        rail.add_widget(Widget(size_hint=(1, 1)))
        return rail

    def _build_body(self):
        # Side icon tool rail + Layers + Canvas (with compact icon Figma dock) + Properties
        self.body = BoxLayout(orientation='horizontal', size_hint=(1, 1),
                              spacing=0)
        self.tool_rail = self._build_tool_rail()
        self.body.add_widget(self.tool_rail)
        self.left_pane = self._build_left_pane()
        self.body.add_widget(self.left_pane)
        self.canvas_pane = self._build_canvas_pane()
        self.body.add_widget(self.canvas_pane)
        self.right_pane = self._build_right_pane()
        self.body.add_widget(self.right_pane)
        self.root_layout.add_widget(self.body)
        self.right_grid.remove_widget(self.status_label)
        self.status_label.height = 0
        self.status_label.opacity = 0
        self.status_label.font_name = ui_v2.FONT_BODY
        self.root_layout.add_widget(self.status_label)

    @staticmethod
    def _panel_background(layout, colour=PANEL_COLOR):
        with layout.canvas.before:
            Color(*colour)
            rect = Rectangle(pos=layout.pos, size=layout.size)
            Color(*RULE_COLOR)
            edge = Line(points=[], width=1)
        layout.bind(pos=lambda instance, *_: setattr(rect, 'pos', instance.pos),
                    size=lambda instance, *_: setattr(rect, 'size', instance.size))

        def _sync_edge(instance, *_args):
            edge.points = [instance.right - 1, instance.y,
                           instance.right - 1, instance.top]

        layout.bind(pos=_sync_edge, size=_sync_edge)
        _sync_edge(layout)
        return rect

    def _row(self, height=dp(36)):
        return BoxLayout(size_hint_y=None, height=height, spacing=dp(3))

    def _build_left_pane(self):
        """Left: compact non-nested layout that always keeps every control reachable.

        At 1024x700 the fixed page/event controls used to starve the layer list.
        The column is now: a scrollable header (document/page/event controls),
        a fixed LAYERS header + hint, a layer list with a real minimum height
        (its own scroll, so drag/auto-scroll keep working), and a scrollable
        footer (rename / layer actions / file actions).
        """
        pane = BoxLayout(orientation='vertical', size_hint=(None, 1), width=dp(216),
                         spacing=dp(4), padding=(dp(10), dp(8), dp(10), dp(8)))
        self._panel_background(pane)

        self.left_header_scroll = ScrollView(
            size_hint=(1, None), height=dp(220), do_scroll_x=False,
            bar_width=dp(6), bar_color=_tint(ACCENT_COLOR),
            bar_inactive_color=(*ui_v2.INK_3[:3], 0.35),
            scroll_type=['bars', 'content'])
        self.left_header_content = BoxLayout(
            orientation='vertical', size_hint_y=None, spacing=dp(3),
            padding=(0, dp(2), 0, dp(4)))
        self.left_header_content.bind(
            minimum_height=self.left_header_content.setter('height'))
        self.left_header_scroll.add_widget(self.left_header_content)
        pane.add_widget(self.left_header_scroll)

        def add(widget):
            self.left_header_content.add_widget(widget)
            return widget

        self.state_label = add(_label('', height=dp(24), font_size=sp(12),
                                      halign='left', font=ui_v2.FONT_MONO_MEDIUM))
        self.state_label.shorten = True
        self.state_label.shorten_from = 'center'
        self.state_label.max_lines = 1
        page_head = self._row(height=dp(16))
        page_head.add_widget(_kicker('PAGE', height=dp(16)))
        page_head.add_widget(_label('FRAME v3', size_hint=(None, 1),
                                    width=dp(60), halign='right',
                                    font_size=sp(12), color=MUTED_COLOR,
                                    font=ui_v2.FONT_MONO_MEDIUM))
        add(page_head)
        self.page_info_label = add(_label(
            'Page', height=dp(18), font_size=sp(12),
            color=FAINT_COLOR, font=ui_v2.FONT_MONO_MEDIUM))
        add(_kicker('NAME', height=dp(14)))
        name_row = self._row(height=dp(32))
        self.name_input = _text_input(self, height=dp(32))
        self.name_input.bind(on_text_validate=self.on_apply_name)
        name_row.add_widget(self.name_input)
        name_row.add_widget(_make_button(
            'SET', self.on_apply_name, width=dp(44), height=dp(32),
            font_size=sp(12), font=ui_v2.FONT_MONO_MEDIUM))
        add(name_row)
        add(_kicker('SIZE PX', height=dp(14)))
        page_row = self._row(height=dp(32))
        self.page_width_input = _text_input(self, height=dp(32))
        self.page_height_input = _text_input(self, height=dp(32))
        page_row.add_widget(self.page_width_input)
        page_row.add_widget(_label('×', width=dp(12), font_size=sp(12)))
        page_row.add_widget(self.page_height_input)
        page_row.add_widget(_make_button(
            'SET', self.on_apply_page, width=dp(44), height=dp(32),
            font_size=sp(12), font=ui_v2.FONT_MONO_MEDIUM))
        add(page_row)
        preset_grid = GridLayout(cols=2, size_hint_y=None, height=dp(32),
                                 spacing=dp(4))
        preset_grid.add_widget(_make_button(
            'STRIP 2x6', lambda *_: self.on_preset('strip'),
            width=dp(88), height=dp(32), font_size=sp(12),
            font=ui_v2.FONT_MONO_MEDIUM))
        preset_grid.add_widget(_make_button(
            'FULL PAGE', lambda *_: self.on_preset('fullpage'),
            width=dp(82), height=dp(32), font_size=sp(12),
            font=ui_v2.FONT_MONO_MEDIUM))
        for button in preset_grid.children:
            button.size_hint_x = 1
        add(preset_grid)
        dup_row = self._row(height=dp(32))
        self.dup_h_button = _make_button(
            'DUP H OFF', lambda *_: self.toggle_duplicate('h'),
            width=dp(94), height=dp(32), font_size=sp(12),
            font=ui_v2.FONT_MONO_MEDIUM)
        self.dup_v_button = _make_button(
            'DUP V OFF', lambda *_: self.toggle_duplicate('v'),
            width=dp(94), height=dp(32), font_size=sp(12),
            font=ui_v2.FONT_MONO_MEDIUM)
        self.dup_h_button.size_hint_x = 1
        self.dup_v_button.size_hint_x = 1
        dup_row.add_widget(self.dup_h_button)
        dup_row.add_widget(self.dup_v_button)
        add(dup_row)
        self.event_target_button = _make_button(
            'USE: choose event', self.on_choose_event_target,
            width=dp(100), height=dp(28), font_size=sp(12),
            font=ui_v2.FONT_MONO_MEDIUM)
        self.event_target_button.size_hint_x = 1
        self.event_target_button.halign = 'left'
        add(self.event_target_button)

        layers_header = BoxLayout(size_hint_y=None, height=dp(28),
                                  spacing=dp(4), padding=(0, dp(2)))
        layers_header.add_widget(_label('Layers', height=dp(24),
                                        font_size=sp(12.5), color=TEXT_COLOR,
                                        font=ui_v2.FONT_STRONG))
        self.layer_count_label = _label('0 layers', height=dp(24),
                                        font_size=sp(11), halign='right',
                                        color=FAINT_COLOR,
                                        font=ui_v2.FONT_MONO)
        layers_header.add_widget(self.layer_count_label)
        pane.add_widget(layers_header)
        pane.add_widget(ui_v2.rule(color=ui_v2.BORDER, height=1))
        self.layer_hint_label = _label(
            '', height=0, font_size=sp(11), color=FAINT_COLOR,
            font=ui_v2.FONT_BODY)
        self.layer_hint_label.opacity = 0
        # Real minimum height for LAYERS; its own scroll handles many rows and
        # keeps drag/auto-scroll coordinates local to one viewport.
        self.layer_panel = LayerListPanel(
            self, size_hint=(1, None), height=dp(240))
        self.layer_panel.grid.padding = (0, dp(2), 0, dp(6))
        pane.add_widget(self.layer_panel)

        self.left_footer_scroll = ScrollView(
            size_hint=(1, None), height=dp(160), do_scroll_x=False,
            bar_width=dp(6), bar_color=_tint(ACCENT_COLOR),
            bar_inactive_color=(*ui_v2.INK_3[:3], 0.35),
            scroll_type=['bars', 'content'])
        with self.left_footer_scroll.canvas.after:
            Color(*RULE_COLOR)
            footer_rule = Line(points=[], width=1)
        self.left_footer_scroll.bind(
            pos=lambda instance, *_: setattr(
                footer_rule, 'points',
                [instance.x, instance.top - 1, instance.right, instance.top - 1]),
            size=lambda instance, *_: setattr(
                footer_rule, 'points',
                [instance.x, instance.top - 1, instance.right, instance.top - 1]))
        self.left_footer_content = BoxLayout(
            orientation='vertical', size_hint_y=None, spacing=dp(5),
            padding=(0, dp(4), 0, dp(2)))
        self.left_footer_content.bind(
            minimum_height=self.left_footer_content.setter('height'))
        self.left_footer_scroll.add_widget(self.left_footer_content)
        self.left_footer = self.left_footer_scroll
        pane.add_widget(self.left_footer_scroll)

        def add_footer(widget):
            self.left_footer_content.add_widget(widget)
            return widget

        rename_row = self._row(height=dp(38))
        self.layer_name_input = _text_input(self, height=dp(34))
        self.layer_name_input.bind(on_text_validate=self.on_rename_layer)
        rename_row.add_widget(self.layer_name_input)
        rename_row.add_widget(_make_button(
            'RENAME', self.on_rename_layer, width=dp(70), height=dp(34),
            font_size=sp(12), font=ui_v2.FONT_MONO_MEDIUM))
        add_footer(rename_row)
        layer_actions = self._row(height=dp(36))
        self.layer_visible_button = _make_button(
            'SHOW/HIDE', self.on_toggle_layer_visible, width=dp(58),
            height=dp(32), font_size=sp(12),
            font=ui_v2.FONT_MONO_MEDIUM)
        self.layer_lock_button = _make_button(
            'LOCK', self.on_toggle_layer_locked, width=dp(58),
            height=dp(32), font_size=sp(12),
            font=ui_v2.FONT_MONO_MEDIUM)
        self.layer_duplicate_button = _make_button(
            'DUP', self.on_duplicate_layer, width=dp(58), height=dp(32),
            font_size=sp(12), font=ui_v2.FONT_MONO_MEDIUM)
        self.layer_delete_button = _make_button(
            'DELETE', self.on_delete_layer, width=dp(58), height=dp(32),
            font_size=sp(12), font=ui_v2.FONT_MONO_MEDIUM)
        _style_button(self.layer_delete_button, fill=ui_v2.TRANSPARENT,
                      line=ui_v2.ERROR, text_color=ui_v2.ERROR)
        for button in (self.layer_visible_button, self.layer_lock_button,
                       self.layer_duplicate_button, self.layer_delete_button):
            button.size_hint_x = 1
            layer_actions.add_widget(button)
        add_footer(layer_actions)
        add_footer(_kicker('FILE', height=dp(16)))
        file_ops = GridLayout(cols=2, size_hint_y=None, height=dp(76),
                              spacing=dp(4))
        for text, callback in (
            ('NEW', self.on_new),
            ('OPEN', self.on_open_picker),
            ('DUPLICATE', self.on_duplicate_layout),
            ('RECOVERY', self.on_recovery_picker),
        ):
            file_ops.add_widget(_make_button(
                text, callback, width=dp(80), height=dp(34),
                font_size=sp(12), font=ui_v2.FONT_MONO_MEDIUM))
        for button in file_ops.children:
            button.size_hint_x = 1
        add_footer(file_ops)
        decoration = _make_button(
            'Add decoration image...', self.on_add_image, height=dp(34),
            font_size=sp(12), font=ui_v2.FONT_MONO)
        decoration.size_hint_x = 1
        add_footer(decoration)
        pane.clear_widgets()
        pane.add_widget(layers_header)
        pane.add_widget(self.layer_hint_label)
        pane.add_widget(self.layer_panel)
        actions = self._row(height=dp(34))
        self.layer_up_button = _make_button(
            'Front', lambda *_: self.reorder_selected_layer(
                self.model.selected_ids[-1] if self.model.selected_ids else None, 1),
            width=dp(44), height=dp(30), font_size=sp(11.5),
            fill=ui_v2.BG_RAISED, line=ui_v2.TRANSPARENT, text_color=TEXT_COLOR)
        self.layer_down_button = _make_button(
            'Back', lambda *_: self.reorder_selected_layer(
                self.model.selected_ids[-1] if self.model.selected_ids else None, -1),
            width=dp(44), height=dp(30), font_size=sp(11.5),
            fill=ui_v2.BG_RAISED, line=ui_v2.TRANSPARENT, text_color=TEXT_COLOR)
        for button in (self.layer_up_button, self.layer_down_button):
            button.size_hint_x = 1
            actions.add_widget(button)
        for glyph, callback, label in (
                ('\u3e74', self.on_duplicate_layer, 'Duplicate layer'),
                ('\u3efb', self.on_delete_layer, 'Delete layer')):
            button = _make_button(
                glyph, callback, width=dp(34), height=dp(32), font_size=sp(18),
                font=str(ui_v2.FONT_DIR / 'hugeicons.ttf'),
                line=ui_v2.TRANSPARENT)
            button.action_label = label
            actions.add_widget(button)
        pane.add_widget(actions)
        self.document_button = _make_button(
            'Document settings', self.on_toggle_document,
            height=dp(34), font_size=sp(13), font=ui_v2.FONT_STRONG,
            line=ui_v2.TRANSPARENT)
        self.document_button.halign = 'left'
        self.document_button.size_hint_x = 1
        pane.add_widget(self.document_button)
        self.document_summary = _label('', height=dp(36), font_size=sp(12),
                                        color=MUTED_COLOR)
        pane.add_widget(self.document_summary)
        pane.add_widget(self.left_header_scroll)
        pane.add_widget(self.left_footer_scroll)
        return pane

    def on_toggle_document(self, *_args):
        self.document_open = not self.document_open
        self.document_button.text = ('Hide document settings' if self.document_open
                                      else 'Document settings')
        self._force_layout()

    def _build_canvas_pane(self):
        """Centre: mineral drafting table with floating frosted canvas HUD."""
        from kivy.graphics import Point, RoundedRectangle as _RR
        pane = BoxLayout(orientation='vertical', size_hint=(1, 1),
                         spacing=0, padding=0)
        info = BoxLayout(size_hint=(1, None), height=dp(26), spacing=dp(6),
                         padding=(dp(12), 0, dp(12), 0))
        with info.canvas.before:
            Color(*ui_v2.BG_PANEL)
            info_bg = Rectangle(pos=info.pos, size=info.size)
            Color(*ui_v2.BORDER)
            info_rule = Rectangle(pos=(info.x, info.top - dp(1)), size=(info.width, dp(1)))
        info.bind(
            pos=lambda inst, *_: (setattr(info_bg, 'pos', inst.pos),
                                  setattr(info_rule, 'pos', (inst.x, inst.top - dp(1)))),
            size=lambda inst, *_: (setattr(info_bg, 'size', inst.size),
                                   setattr(info_rule, 'pos', (inst.x, inst.top - dp(1))),
                                   setattr(info_rule, 'size', (inst.width, dp(1)))))
        self.canvas_info_label = _label('', font_size=sp(11),
                                        height=dp(26), color=FAINT_COLOR,
                                        font=ui_v2.FONT_MONO)
        self.canvas_info_label.shorten = True
        self.canvas_info_label.max_lines = 1
        info.add_widget(self.canvas_info_label)
        self.capture_info_label = _label('', font_size=sp(11), height=dp(26),
                                         width=dp(150), halign='right',
                                         color=FAINT_COLOR,
                                         font=ui_v2.FONT_MONO)
        info.add_widget(self.capture_info_label)
        self.import_hint_label = _label(
            '', height=0, font_size=sp(11), color=FAINT_COLOR,
            font=ui_v2.FONT_BODY)
        self.import_hint_label.opacity = 0

        # Figma UI3-style centered floating bottom dock (auto-sized, zero clipping)
        def _dock_sep():
            sep = Widget(size_hint=(None, None), size=(dp(1), dp(20)),
                         pos_hint={'center_y': 0.5})
            with sep.canvas:
                Color(*ui_v2.BORDER)
                r = Rectangle(pos=sep.pos, size=sep.size)
            sep.bind(pos=lambda i, *_: setattr(r, 'pos', i.pos),
                     size=lambda i, *_: setattr(r, 'size', i.size))
            return sep

        tools = BoxLayout(orientation='horizontal', size_hint=(None, None),
                          height=dp(40), spacing=dp(3),
                          padding=(dp(8), dp(5), dp(8), dp(5)),
                          pos_hint={'center_x': 0.5, 'y': 0.024})
        tools.bind(minimum_width=tools.setter('width'))
        with tools.canvas.before:
            Color(*ui_v2.BG_PANEL[:3], 0.92)
            tool_bg = _RR(pos=tools.pos, size=tools.size, radius=[dp(12)])
            rim_col = (1, 1, 1, 0.80) if not ui_v2.IS_DARK else (1, 1, 1, 0.16)
            Color(*rim_col)
            tool_rim = Line(rounded_rectangle=(tools.x, tools.y, tools.width, tools.height, dp(12)), width=1.1)
            Color(*ui_v2.BORDER)
            tool_outer = Line(rounded_rectangle=(tools.x - 1, tools.y - 1, tools.width + 2, tools.height + 2, dp(13)), width=1.0)
        tools.bind(
            pos=lambda inst, *_: (
                setattr(tool_bg, 'pos', inst.pos),
                setattr(tool_rim, 'rounded_rectangle', (inst.x, inst.y, inst.width, inst.height, dp(12))),
                setattr(tool_outer, 'rounded_rectangle', (inst.x - 1, inst.y - 1, inst.width + 2, inst.height + 2, dp(13))),
            ),
            size=lambda inst, *_: (
                setattr(tool_bg, 'size', inst.size),
                setattr(tool_rim, 'rounded_rectangle', (inst.x, inst.y, inst.width, inst.height, dp(12))),
                setattr(tool_outer, 'rounded_rectangle', (inst.x - 1, inst.y - 1, inst.width + 2, inst.height + 2, dp(13))),
            ))

        # Compact icon-driven Figma bottom floating dock (alignment + zoom)
        self.snap_button = self._make_vector_icon_button('snap', self.on_toggle_snap, active=True, size=dp(30))
        self.grid_button = self._make_vector_icon_button('grid', self.on_toggle_grid, active=False, size=dp(30))
        self.guides_button = self._make_vector_icon_button('guides', self.on_toggle_guides, active=True, size=dp(30))
        self.rulers_button = self._make_vector_icon_button('measure', self.on_toggle_rulers, active=True, size=dp(30))
        for btn in (self.snap_button, self.grid_button, self.guides_button, self.rulers_button):
            tools.add_widget(btn)
        tools.add_widget(_dock_sep())
        tools.add_widget(self._make_vector_icon_button('zoom_out', self.on_zoom_out, size=dp(30)))
        tools.add_widget(self._make_vector_icon_button('zoom_in', self.on_zoom_in, size=dp(30)))
        tools.add_widget(_make_button(
            'Fit', self.on_fit, width=dp(36), height=dp(30),
            font_size=sp(11.5), font=ui_v2.FONT_STRONG,
            fill=ui_v2.TRANSPARENT, line=ui_v2.TRANSPARENT,
            text_color=ui_v2.INK_2))

        wrapper = _CanvasViewport(size_hint=(1, 1))
        with wrapper.canvas.before:
            Color(*CANVAS_COLOR)
            self._canvas_bg = Rectangle(pos=wrapper.pos, size=wrapper.size)
            dot_rgba = (*ui_v2.INK[:3], 0.10) if not ui_v2.IS_DARK else (*ui_v2.INK[:3], 0.08)
            Color(*dot_rgba)
            self._canvas_dots = Point(points=[], pointsize=dp(1.0))

        def _sync_canvas_mat(instance, *_args):
            self._canvas_bg.pos = instance.pos
            self._canvas_bg.size = instance.size
            step = max(dp(18), 18.0)
            pts = []
            x = instance.x + step * 0.5
            while x < instance.right:
                y = instance.y + step * 0.5
                while y < instance.top:
                    pts.extend((x, y))
                    y += step
                x += step
            self._canvas_dots.points = pts

        wrapper.bind(pos=_sync_canvas_mat, size=_sync_canvas_mat)
        self.canvas_wrapper = wrapper
        self.proofing_grid = _ProofingGrid(
            size_hint=(1, 1), pos_hint={'x': 0, 'y': 0}, opacity=0)
        wrapper.add_widget(self.proofing_grid)
        self.canvas_widget = EditorCanvas(
            self, size_hint=(1, 1), pos_hint={'x': 0, 'y': 0})
        wrapper.add_widget(self.canvas_widget)
        wrapper.add_widget(tools)
        pane.add_widget(wrapper)
        pane.add_widget(info)
        return pane

    def _build_right_pane(self):
        """Right: one ScrollView with the full contextual inspector (reachable)."""
        container = BoxLayout(orientation='vertical', size_hint=(None, 1), width=dp(292),
                              spacing=0, padding=(dp(12), dp(10), dp(10), dp(8)))
        self._panel_background(container)
        self.right_scroll = ScrollView(
            size_hint=(1, 1), do_scroll_x=False, bar_width=dp(6),
            bar_color=_tint(ACCENT_COLOR),
            bar_inactive_color=(*ui_v2.INK_3[:3], 0.35),
            scroll_type=['bars', 'content'])
        self.right_grid = GridLayout(cols=1, size_hint_y=None, spacing=dp(6),
                                     padding=(0, dp(2), 0, dp(8)))
        self.right_grid.bind(minimum_height=self.right_grid.setter('height'))
        self.right_scroll.add_widget(self.right_grid)
        container.add_widget(self.right_scroll)
        self.right_grid.add_widget(_label('Properties', height=dp(24),
                                         font_size=sp(14), font=ui_v2.FONT_STRONG))
        self.selection_label = _label('No layer selected', height=dp(28),
                                      font_size=sp(18), bold=False,
                                      color=TEXT_COLOR,
                                      font=ui_v2.FONT_DISPLAY_BOLD)
        self.selection_label.shorten = True
        self.selection_label.max_lines = 1
        self.right_grid.add_widget(self.selection_label)
        self.selection_meta_label = _label(
            '', height=dp(18), font_size=sp(12), color=FAINT_COLOR,
            font=ui_v2.FONT_MONO_MEDIUM)
        self.selection_meta_label.shorten = True
        self.selection_meta_label.max_lines = 1
        self.right_grid.add_widget(self.selection_meta_label)
        self.inspector_container = GridLayout(cols=1, size_hint_y=None,
                                              spacing=dp(6))
        self.inspector_container.bind(
            minimum_height=self.inspector_container.setter('height'))
        self.right_grid.add_widget(self.inspector_container)
        self.right_grid.add_widget(_kicker('ALIGN & SPACE', height=dp(20)))
        self.right_grid.add_widget(_label(
            'Align selected layer to canvas:', height=dp(18),
            font_size=sp(11), color=FAINT_COLOR, font=ui_v2.FONT_BODY))
        align_h_row = BoxLayout(size_hint_y=None, height=dp(32), spacing=dp(5))
        for text, edge in (('Left', 'left'), ('Center', 'center'), ('Right', 'right')):
            btn = _make_button(
                text, lambda _b, e=edge: self.on_align(e),
                width=dp(72), height=dp(30), font_size=sp(11.5),
                font=ui_v2.FONT_STRONG, fill=ui_v2.BG_RAISED,
                line=ui_v2.TRANSPARENT, text_color=ui_v2.INK)
            btn.size_hint_x = 1
            align_h_row.add_widget(btn)
        self.right_grid.add_widget(align_h_row)
        align_v_row = BoxLayout(size_hint_y=None, height=dp(32), spacing=dp(5))
        for text, edge in (('Top', 'top'), ('Middle', 'middle'), ('Bottom', 'bottom')):
            btn = _make_button(
                text, lambda _b, e=edge: self.on_align(e),
                width=dp(72), height=dp(30), font_size=sp(11.5),
                font=ui_v2.FONT_STRONG, fill=ui_v2.BG_RAISED,
                line=ui_v2.TRANSPARENT, text_color=ui_v2.INK)
            btn.size_hint_x = 1
            align_v_row.add_widget(btn)
        self.right_grid.add_widget(align_v_row)
        self.right_grid.add_widget(_label(
            'Even spacing (select 3+ layers):', height=dp(18),
            font_size=sp(11), color=FAINT_COLOR, font=ui_v2.FONT_BODY))
        dist_row = BoxLayout(size_hint_y=None, height=dp(32), spacing=dp(6))
        for text, axis in (('Space across', 'horizontal'), ('Space down', 'vertical')):
            btn = _make_button(
                text, lambda _b, a=axis: self.on_distribute(a),
                width=dp(110), height=dp(30), font_size=sp(11.5),
                font=ui_v2.FONT_STRONG, fill=ui_v2.BG_RAISED,
                line=ui_v2.TRANSPARENT, text_color=ui_v2.INK)
            btn.size_hint_x = 1
            dist_row.add_widget(btn)
        self.right_grid.add_widget(dist_row)
        # Status lives inside the scroll so it can never be cut off below the
        # window; it remains reachable at the end of the inspector.
        self.status_label = _label('Ready', height=dp(36), font_size=sp(12),
                                   color=_tint(MUTED_COLOR),
                                   font=ui_v2.FONT_MONO)
        self.right_grid.add_widget(self.status_label)
        return container

    # -- responsive pane/scroll sync --------------------------------------

    def _sync_scroll_layout(self, *_args):
        """Keep the artboard dominant and document controls safely scrollable."""
        compact = self.root_layout.width < dp(1180)
        self.left_pane.width = dp(200 if compact else 216)
        self.right_pane.width = dp(270 if compact else 292)
        fixed = dp(22 + 20 + 34 + 34 + 36 + 16) + self.left_pane.spacing * 6
        available = max(dp(120), self.left_pane.height - fixed)
        header_h = min(dp(160), available * .36) if self.document_open else 0
        footer_h = min(dp(136), available * .30) if self.document_open else 0
        self.left_header_scroll.height = header_h
        self.left_footer_scroll.height = footer_h
        self.layer_panel.height = max(dp(100), available - header_h - footer_h)
        for scroll, content in (
                (self.left_header_scroll, self.left_header_content),
                (self.left_footer_scroll, self.left_footer_content)):
            scroll.opacity = 1 if self.document_open else 0
            scroll.disabled = not self.document_open
            content.width = max(1, scroll.width - dp(14))
            scroll.update_from_scroll()
        self.layer_panel.update_from_scroll()
        bar = float(self.right_scroll.bar_width or 0)
        self.right_grid.width = max(1, self.right_scroll.width - bar * 2 - dp(2))
        self.right_scroll.update_from_scroll()

    # -- preview job manager ------------------------------------------------

    def _build_preview_manager(self):
        self._preview_manager = PreviewJobManager(worker=self._preview_worker)
        self._preview_manager.set_dispatcher(self._dispatch_preview_result)

    def _preview_worker(self, snapshot, image_paths, include_foreground):
        page = getattr(snapshot, 'page', None)
        if page is not None and int(page.width) * int(page.height) > PREVIEW_MAX_PIXELS:
            raise LayoutEditorError(
                f'Page is too large for an interactive preview '
                f'({page.width}x{page.height}); reduce the dimensions or save and '
                f'render from the booth.')
        from libs.editor_live_preview import render_document_with_tiles
        canvas, tiles = render_document_with_tiles(
            snapshot, image_paths, include_foreground=include_foreground)
        h, w = canvas.shape[:2]
        raw_bgr = canvas.tobytes() if not canvas.flags['C_CONTIGUOUS'] else memoryview(canvas)
        return {'bgr': bytes(raw_bgr), 'size': (w, h), 'tiles': tiles}

    def _set_preview_tiles(self, tiles):
        try:
            self.canvas_widget.set_layer_tiles(tiles)
        except Exception as exc:
            self.canvas_widget.set_layer_tiles(None)
            screens.Logger.warning(f'LayoutEditorScreen: Live texture unavailable: {exc}')

    def _dispatch_preview_result(self, token, result):
        Clock.schedule_once(lambda _dt: self._apply_preview(token, result), 0)

    def _apply_preview(self, token, result):
        if self._preview_manager is None or not self._preview_manager.is_current(token):
            return  # stale result: a newer snapshot is pending
        if getattr(self, '_preview_revision', self.model.revision) != self.model.revision:
            return
        if isinstance(result, Exception):
            self.canvas_widget.set_preview_texture(None)
            self.set_status(f'Preview unavailable: {result}', error=True)
            return
        if not result:
            self.canvas_widget.set_preview_texture(None)
            self.set_status('Preview unavailable', error=True)
            return
        tiles = result.get('tiles') if isinstance(result, dict) else None
        try:
            if isinstance(result, dict) and 'bgr' in result:
                w, h = result['size']
                texture = getattr(self, '_preview_texture', None)
                if texture is None or texture.size != (w, h):
                    texture = Texture.create(size=(w, h), colorfmt='bgr')
                    texture.flip_vertical()
                    self._preview_texture = texture
                texture.blit_buffer(result['bgr'], colorfmt='bgr', bufferfmt='ubyte')
            else:
                png_bytes = result['png'] if isinstance(result, dict) else result
                self._preview_png = png_bytes
                texture = CoreImage(io.BytesIO(png_bytes), ext='png').texture
        except Exception as exc:
            self.set_status(f'Preview texture failed: {exc}', error=True)
            return
        self.canvas_widget.set_preview_texture(texture)
        self._set_preview_tiles(tiles)
        self.set_status('Preview updated')

    def schedule_preview(self):
        if self._preview_clock is not None:
            return
        self._preview_clock = Clock.schedule_once(self._start_preview_job,
                                                  PREVIEW_DEBOUNCE)

    def _start_preview_job(self, _dt=None):
        self._preview_clock = None
        if self._preview_manager is None:
            self._build_preview_manager()
        self._preview_revision = self.model.revision
        self._preview_manager.request(
            self.model.snapshot_document(), self.model.sample_image_paths(),
            include_foreground=self.model.foreground_visible)

    def render_preview_now(self):
        """Synchronous render for scripted packaged-app GUI checks."""
        canvas = self.model.render_preview(force=True)
        ok, encoded = cv2.imencode('.png', canvas)
        if ok:
            self._preview_png = encoded.tobytes()
            texture = CoreImage(io.BytesIO(self._preview_png), ext='png').texture
            self.canvas_widget.set_preview_texture(texture)
            try:
                tiles = build_layer_tiles(
                    self.model.snapshot_document(), self.model.sample_image_paths(),
                    self.model.foreground_visible)
            except Exception as exc:
                screens.Logger.warning(f'LayoutEditorScreen: Live cache unavailable: {exc}')
                tiles = None
            self._set_preview_tiles(tiles)
        return canvas

    def _shutdown_preview(self):
        if self._preview_clock is not None:
            Clock.unschedule(self._preview_clock)
            self._preview_clock = None
        if self._preview_manager is not None:
            self._preview_manager.close()
            self._preview_manager = None

    # -- keyboard shortcuts -------------------------------------------------

    def on_text_input_focus(self, widget, focused):
        if focused:
            self.space_pressed = False
            self._focused_inputs.add(widget)
        else:
            self._focused_inputs.discard(widget)

    def _text_entry_active(self):
        return bool(self._focused_inputs) or bool(self._overlays)

    def _modifier_names(self, modifiers):
        return {str(modifier).lower() for modifier in (modifiers or ())}

    def _on_window_focus(self, _window, focused):
        if not focused:
            self.shift_pressed = False
            self.space_pressed = False

    def _on_key_up(self, _window, keycode, *_args):
        name = self._key_name(keycode)
        if name in ('shift', 'lshift', 'rshift'):
            self.shift_pressed = False
        if name == 'spacebar':
            self.space_pressed = False
        return False

    @staticmethod
    def _key_name(keycode):
        from kivy.core.window import Keyboard
        try:
            name = Keyboard.keycode_to_string(int(keycode))
        except Exception:
            name = ''
        mapping = {273: 'up', 274: 'down', 275: 'right', 276: 'left',
                   8: 'backspace', 127: 'delete', 27: 'escape', 13: 'enter',
                   304: 'shift', 303: 'shift', 32: 'spacebar'}
        return mapping.get(int(keycode), (name or '').lower())

    def _on_key_down(self, _window, keycode, scancode, codepoint, modifiers):
        manager = getattr(self.app, 'sm', None)
        if manager is None or getattr(manager, 'current', None) != screens.ScreenMgr.LAYOUT_EDITOR:
            return False
        name = self._key_name(keycode)
        if name in ('shift', 'lshift', 'rshift'):
            self.shift_pressed = True
            return False
        if codepoint and codepoint.isprintable() and len(codepoint) == 1:
            letter = codepoint.lower()
        else:
            letter = name
        mods = self._modifier_names(modifiers)
        command = bool(mods & {'ctrl', 'meta', 'super', 'cmd'})
        if not command and self._text_entry_active():
            return False
        if self._overlays:
            if name == 'escape':
                self._overlays[-1].close()
                return True
            return False
        if self._focused_inputs:
            if command and letter == 's':
                # Save is allowed while typing: it flushes/validates the focused
                # inspector field (invalid values are reported, never silently saved).
                if 'shift' in mods:
                    self.on_save_as()
                else:
                    self.on_save()
                return True
            return False
        if name == 'spacebar' and not command:
            self.space_pressed = True
            return True
        if command and letter == '0':
            self.on_fit()
            return True
        if command and letter == '1':
            self.canvas_widget.actual_size()
            return True
        if command and letter in ('+', '='):
            self.on_zoom_in()
            return True
        if command and letter == '-':
            self.on_zoom_out()
            return True
        if name == 'escape':
            if self.crop_mode:
                self.on_toggle_crop_mode()
                return True
            return False
        if command and letter == 'z':
            if 'shift' in mods:
                self.on_redo()
            else:
                self.on_undo()
            return True
        if command and letter == 'y':
            self.on_redo()
            return True
        if command and letter == 'c':
            self.on_copy_layers()
            return True
        if command and letter == 'v':
            self.on_paste_layers()
            return True
        if command and letter == 'd':
            self.on_duplicate_layer()
            return True
        if command and letter == 'a':
            self.model.select_all()
            self._refresh_all()
            return True
        if command and letter == 's':
            if 'shift' in mods:
                self.on_save_as()
            else:
                self.on_save()
            return True
        if command and letter == 'n':
            self.on_new()
            return True
        if command and letter == 'o':
            self.on_open_picker()
            return True
        if name in ('delete', 'backspace'):
            self.on_delete_layer()
            return True
        if name in ('up', 'down', 'left', 'right'):
            step = 10 if (self.shift_pressed or 'shift' in mods) else 1
            delta = {'up': (0, -step), 'down': (0, step),
                     'left': (-step, 0), 'right': (step, 0)}[name]
            self.nudge_selected(*delta)
            return True
        return False

    # -- lifecycle ----------------------------------------------------------

    def on_entry(self, kwargs={}):
        screens.Logger.info('LayoutEditorScreen: on_entry().')
        if self._preview_manager is None:
            self._build_preview_manager()
        self._refresh_all()
        Clock.schedule_once(self._force_layout, 0)
        Clock.schedule_once(self._sync_scroll_layout, 0)
        self._check_recovery_prompts()
        if getattr(self, '_recovery_clock', None) is None:
            self._recovery_clock = Clock.schedule_interval(
                lambda _dt: self.model.tick_recovery(), 1.0
            )
        self.schedule_preview()

    def on_exit(self, kwargs={}):
        screens.Logger.info('LayoutEditorScreen: on_exit().')
        if getattr(self, '_recovery_clock', None) is not None:
            self._recovery_clock.cancel()
            self._recovery_clock = None
        self.shift_pressed = False
        self.space_pressed = False
        self._last_layer_click = (None, 0.0)
        self.layer_panel.cancel_drag()
        try:
            self.flush_pending_edits()
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
        try:
            self.model.flush_recovery()
        except Exception:
            pass
        self._shutdown_preview()
        for overlay in list(self._overlays):
            overlay.close()
        self.app.reload_layouts()

    def _on_window_resize(self, window, size):
        if getattr(self, 'root_layout', None) is not None:
            self.root_layout.size = size
            self._force_layout()

    def _force_layout(self, *args):
        if getattr(self, 'root_layout', None) is None:
            return
        self.root_layout.size = (Window.width, Window.height)
        self.root_layout.pos = (0, 0)

        def layout_tree(widget):
            if not isinstance(widget, (BoxLayout, FloatLayout, GridLayout, StackLayout)):
                return
            widget.do_layout()
            for child in widget.children:
                layout_tree(child)

        layout_tree(self.root_layout)
        # Constrain the scroll contents, then lay out once more so the viewport
        # children use their final sizes (prevents clipped panes after resizes).
        self._sync_scroll_layout()
        layout_tree(self.root_layout)
        self._sync_scroll_layout()
        canvas = getattr(self, 'canvas_widget', None)
        if canvas is not None:
            canvas.fit()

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

    def _confirm_if_dirty(self, on_confirm,
                          message='Discard unsaved layout changes?'):
        if not self.model.dirty:
            on_confirm()
            return
        self.show_overlay(ConfirmOverlay(self, message, 'DISCARD', on_confirm))

    def _guard_errors(self, action, *args, **kwargs):
        try:
            return action(*args, **kwargs)
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return None
        except Exception as exc:  # noqa: BLE001 - visible error, editor stays usable
            self.set_status(f'{type(exc).__name__}: {exc}', error=True)
            return None

    # -- toolbar actions ----------------------------------------------------

    def _navigate(self, key):
        """Global header navigation, preserving the unsaved-changes guard."""
        if key == 'frames':
            return
        if self._overlays:
            self._overlays[-1].close()
            return

        def go():
            if key == 'events':
                self.app.transition_to(screens.ScreenMgr.EVENT_EDITOR)
                return
            self.app.transition_to(screens.ScreenMgr.OPERATOR_WORKSPACE)
            workspace = self.app.sm.get_screen(screens.ScreenMgr.OPERATOR_WORKSPACE)
            workspace.show_page(key)

        self._confirm_if_dirty(go)

    def on_back(self, *args):
        if self._overlays:
            self._overlays[-1].close()
            return
        try:
            self.flush_pending_edits()
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        self._confirm_if_dirty(
            lambda: self.app.transition_to(self.return_screen_id()))

    def on_new(self, *args):
        self._confirm_if_dirty(self._new_layout)

    def _new_layout(self):
        page = self.model.document.page
        self.model.new_layout(page.width, page.height, name='Untitled Layout')
        self.model.clear_selection()
        self.crop_mode = False
        self._refresh_all()
        self.schedule_preview()
        self.set_status('New layered layout created')

    def open_blank_for_event(self):
        """New-event Edit Layout: start a blank draft, respecting unsaved changes."""
        self.set_status('New layout: add photos/text/artwork, then save and assign it to the event.')
        self._confirm_if_dirty(self._new_layout)

    def on_open_picker(self, *args):
        self._confirm_if_dirty(
            lambda: self.show_overlay(LayoutListOverlay(self)))

    def open_layout(self, filename):
        # Opening discards the in-memory document, so pending inspector edits of
        # the previous document are not applied (the unsaved-changes guard already
        # ran in the UI); never let stale field text block a confirmed open.
        try:
            self.model.load(filename)
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return False
        self.crop_mode = False
        self._refresh_all()
        self.schedule_preview()
        self.set_status(f'Opened {filename}')
        draft = self.model.find_recovery_draft()
        if draft is not None:
            self.show_overlay(DraftPromptOverlay(
                self, draft, on_recover=self.recover_draft,
                on_discard=self.discard_draft))
        return True

    def on_duplicate_layout(self, *args):
        filename = self._guard_errors(self.model.duplicate_layout, switch=True)
        if not filename:
            return
        self.crop_mode = False
        self._refresh_all()
        self.schedule_preview()
        self.set_status(f'Duplicated to {filename}')

    def on_save(self, *args):
        return self.save_layout()

    def _flush_before_durable_action(self):
        """Flush/validate visible inspector fields; return False with a visible error."""
        try:
            self.flush_pending_edits()
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return False
        except Exception as exc:  # noqa: BLE001 - visible error, editor stays usable
            self.set_status(f'{type(exc).__name__}: {exc}', error=True)
            return False
        return True

    def save_layout(self, filename=None):
        if not self._flush_before_durable_action():
            return None
        name = self.name_input.text.strip()
        if name:
            applied = self._guard_errors(self.model.set_name, name)
            if applied is None and self.model.document.name != name:
                return None
        filename = self._guard_errors(self.model.save, filename)
        if not filename:
            return None
        self.app.reload_layouts()
        self._refresh_all()
        self.set_status(f'Saved {filename}')
        return filename

    def on_save_as(self, *args):
        if not self._flush_before_durable_action():
            return None
        filename = self._guard_errors(self.model.save_as_copy)
        if not filename:
            return None
        self.app.reload_layouts()
        self._refresh_all()
        self.set_status(f'Saved copy {filename}')
        return filename

    # -- event assignment (explicit target + reconciled event draft) --------

    def return_screen_id(self):
        """Back target: the operator workspace when the shell opened the editor."""
        workspace = getattr(screens.ScreenMgr, 'OPERATOR_WORKSPACE', None)
        if workspace is not None and getattr(
                self.app, '_operator_return_screen', None) == workspace:
            return workspace
        return screens.ScreenMgr.START

    def app_selected_event_id(self):
        """Currently selected event from the operator shell / Events screen, if any."""
        for name in ('get_operator_selected_event_id',
                     'operator_selected_event_id'):
            getter = getattr(self.app, name, None)
            if callable(getter):
                try:
                    value = getter()
                except Exception:
                    value = None
                if isinstance(value, str) and value:
                    return value
        for name in ('operator_selected_event_id', '_operator_selected_event_id',
                     'selected_event_id'):
            value = getattr(self.app, name, None)
            if isinstance(value, str) and value:
                return value
        screen = self._find_event_screen()
        event_id = getattr(getattr(screen, 'model', None), 'current_event_id',
                           None)
        if isinstance(event_id, str) and event_id:
            return event_id
        return None

    def active_event_id(self):
        store = getattr(self.app, 'event_store', None)
        getter = getattr(store, 'get_active_event_id', None)
        if not callable(getter):
            return None
        try:
            return getter()
        except Exception:
            return None

    def list_target_events(self):
        store = getattr(self.app, 'event_store', None)
        if store is None:
            return []
        try:
            return list(store.list_events())
        except Exception:
            return []

    def _refresh_event_target(self):
        events = self.list_target_events()
        active_id = self.active_event_id()
        ids = {event['id'] for event in events}
        if self.target_event_id not in ids:
            preferred = self.app_selected_event_id()
            if preferred in ids:
                self.target_event_id = preferred
            elif active_id in ids:
                self.target_event_id = active_id
            elif len(events) == 1:
                self.target_event_id = events[0]['id']
            else:
                self.target_event_id = None
        chosen = next((event for event in events
                       if event['id'] == self.target_event_id), None)
        self.target_event_name = chosen.get('name') if chosen else None
        if chosen is not None:
            label = f"USE: {_middle_shorten(chosen.get('name') or chosen['id'], 26)}"
        elif events:
            label = 'USE: choose event'
        else:
            label = 'USE: no events yet'
        if hasattr(self, 'event_target_button'):
            self.event_target_button.text = label

    def set_event_target(self, event_id, *, quiet=False):
        events = {event['id']: event for event in self.list_target_events()}
        if event_id not in events:
            if not quiet:
                self.set_status('That event no longer exists', error=True)
            return False
        self.target_event_id = event_id
        self.target_event_name = events[event_id].get('name')
        self._refresh_event_target()
        if not quiet:
            self.set_status(f'Using event: {self.target_event_name or event_id}')
        return True

    def on_choose_event_target(self, *args):
        self.show_overlay(EventTargetOverlay(self, self.list_target_events()))

    def _find_event_screen(self):
        manager = getattr(self.app, 'sm', None)
        getter = getattr(manager, 'get_screen', None)
        if not callable(getter):
            return None
        try:
            return getter(screens.ScreenMgr.EVENT_EDITOR)
        except Exception:
            return None

    def _assign_layout_to_event(self, event_id, filename):
        """Assign through the event model; reconcile an already-open event draft."""
        from libs.event_editor_model import EventEditorError, EventEditorModel
        screen = self._find_event_screen()
        if screen is not None and callable(
                getattr(screen, 'reconcile_layout_assignment', None)):
            return screen.reconcile_layout_assignment(event_id, filename)
        store = getattr(self.app, 'event_store', None)
        if store is None:
            raise EventEditorError(
                'Event storage is unavailable; the frame was not assigned.')
        model = EventEditorModel(event_store=store,
                                 templates_dir=self.model.templates_dir)
        return model.reconcile_layout_assignment(event_id, filename)

    def save_and_use_for_event(self, event_id=None):
        """Save & use for a named event: flush -> save -> assign/reconcile."""
        event_id = event_id or self.target_event_id
        if not event_id:
            self.on_choose_event_target()
            self.set_status('Choose the event this frame should be used for',
                            error=True)
            return None
        if not self._flush_before_durable_action():
            return None
        if not self.model.capture_ready():
            self.set_status(
                'Add at least one visible photo layer before using this frame '
                'for capture.', error=True)
            return None
        filename = self.save_layout()
        if not filename:
            return None
        try:
            result = self._assign_layout_to_event(event_id, filename)
        except Exception as exc:  # noqa: BLE001 - keep edits and current assignment
            self.set_status(f'Frame saved but could not be assigned: {exc}',
                            error=True)
            return None
        self.target_event_id = result.get('event_id', event_id)
        self.target_event_name = result.get('event_name')
        self._refresh_event_target()
        self.set_status(
            f"Saved {filename} and assigned it to "
            f"{self.target_event_name or event_id}")
        return result

    def on_enable_for_event(self, *args, event_id=None):
        event_id = event_id or self.target_event_id
        if not event_id:
            self.on_choose_event_target()
            self.set_status('Choose the event this frame should be used for',
                            error=True)
            return None
        return self.save_and_use_for_event(event_id)

    def on_fit(self, *args):
        self.canvas_widget.fit()

    def on_zoom_in(self, *args):
        self.canvas_widget.zoom_by(1.25)

    def on_zoom_out(self, *args):
        self.canvas_widget.zoom_by(1 / 1.25)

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

    def on_toggle_foreground(self, *args):
        self.model.set_foreground_visible(not self.model.foreground_visible)
        self._refresh_state()
        self.schedule_preview()
        self.set_status(
            'Foreground peek: preview only (saved visibility unchanged)')

    def on_toggle_snap(self, *args):
        self.snap_enabled = not self.snap_enabled
        self.snap_button.text = 'Snap'
        _set_toggle_style(self.snap_button, self.snap_enabled)
        self.set_status(f'Snapping {"enabled" if self.snap_enabled else "disabled"}')

    def on_toggle_grid(self, *args):
        self.grid_enabled = not self.grid_enabled
        self.proofing_grid.opacity = 1 if self.grid_enabled else 0
        self.grid_button.text = 'Grid'
        _set_toggle_style(self.grid_button, self.grid_enabled)
        self.canvas_widget._redraw_overlay()
        self.set_status(f'Grid snapping {"enabled" if self.grid_enabled else "disabled"}')

    def on_toggle_rulers(self, *args):
        self.rulers_enabled = not self.rulers_enabled
        _set_toggle_style(self.rulers_button, self.rulers_enabled)
        self.canvas_widget._redraw_overlay()
        self.set_status(f'Rulers {"shown" if self.rulers_enabled else "hidden"}')

    def on_toggle_guides(self, *args):
        self.guides_enabled = not self.guides_enabled
        _set_toggle_style(self.guides_button, self.guides_enabled)
        self.canvas_widget._redraw_overlay()
        self.set_status(f'Center & safe-margin guides {"shown" if self.guides_enabled else "hidden"}')

    def on_toggle_aspect(self, *args):
        self.aspect_lock = not self.aspect_lock
        self.aspect_button.text = 'Ratio'
        _set_toggle_style(self.aspect_button, self.aspect_lock)
        self.set_status(f'Aspect-locked resize {"on" if self.aspect_lock else "off"}')

    def on_toggle_crop_mode(self, *args):
        selection = self.model.selected_layers()
        if not self.crop_mode:
            if len(selection) != 1 or selection[0].type != 'photo':
                self.set_status('Select one photo layer to crop', error=True)
                return
            if selection[0].locked:
                self.set_status('Unlock the layer to crop it', error=True)
                return
        self.crop_mode = not self.crop_mode
        self.crop_button.text = 'Crop'
        _set_toggle_style(self.crop_button, self.crop_mode)
        self.canvas_widget._redraw_overlay()
        self.set_status('Crop mode: drag the photo to pan, wheel/+/- to zoom'
                        if self.crop_mode else 'Crop mode off')

    def adjust_crop_zoom(self, factor):
        selection = self.model.selected_layers()
        if len(selection) != 1 or selection[0].type != 'photo':
            return
        layer = selection[0]
        crop = dict(layer.crop or {'x': 0.5, 'y': 0.5, 'zoom': 1.0})
        zoom = crop.get('zoom', 1.0) * float(factor)
        changed = self._guard_errors(self.model.set_photo_crop, layer.id,
                                     crop_x=crop['x'], crop_y=crop['y'], zoom=zoom)
        if changed:
            self.on_canvas_changed(numeric=True)

    def on_recovery_picker(self, *args):
        entries = self.model.list_recovery_drafts()
        if not entries:
            self.set_status('No recovery drafts found')
            return
        self.show_overlay(RecoveryListOverlay(self, entries))

    # -- recovery -----------------------------------------------------------

    def _check_recovery_prompts(self):
        model = self.model
        if model.filename is not None or model.document.layers or model.dirty:
            return
        entries = model.list_recovery_drafts()
        if entries:
            self.show_overlay(RecoveryListOverlay(self, entries))

    def recover_crash_draft(self, entry):
        recovered = self._guard_errors(self.model.load_recovery_draft, entry)
        if not recovered:
            return
        self._refresh_all()
        self.schedule_preview()
        self.set_status('Recovered unsaved draft (save to keep it)')

    def discard_crash_draft(self, entry):
        return self._guard_errors(self.model.discard_recovery_draft, entry) is not None

    def recover_draft(self, draft):
        recovered = self._guard_errors(self.model.recover_draft, draft)
        if not recovered:
            return
        self._refresh_all()
        self.schedule_preview()
        self.set_status('Recovered unsaved changes for this layout')

    def discard_draft(self, draft):
        self.model.discard_recovery_draft(draft)
        self.set_status('Discarded recovery draft')

    # -- page / layout actions ---------------------------------------------

    def on_preset(self, preset):
        if self._guard_errors(self.model.apply_page_preset, preset) is None:
            return
        self._refresh_all()
        self.schedule_preview()
        self.set_status(f'Page preset: {preset}')

    def on_apply_page(self, *args):
        try:
            width = int(float(self.page_width_input.text))
            height = int(float(self.page_height_input.text))
        except (TypeError, ValueError):
            self.set_status('Page width/height must be numbers', error=True)
            return
        if self._guard_errors(self.model.set_page_size, width, height) is None:
            return
        self._refresh_all()
        self.schedule_preview()
        self.set_status('Page size updated')

    def on_apply_name(self, *args):
        if self._updating:
            return
        changed = self._guard_errors(self.model.set_name, self.name_input.text)
        if changed is None:
            return
        self._refresh_state()
        self.set_status('Layout name updated')

    def toggle_duplicate(self, flag):
        if flag == 'h':
            self._guard_errors(
                self.model.set_duplicate_flags,
                horizontal=not self.model.document.duplicate_horizontal)
        else:
            self._guard_errors(
                self.model.set_duplicate_flags,
                vertical=not self.model.document.duplicate_vertical)
        self._refresh_state()

    # -- layer commands -----------------------------------------------------

    def on_add_photo(self, *args):
        layer_id = self._guard_errors(self.model.add_photo_layer)
        if not layer_id:
            return
        self.select_layer(layer_id)
        self.schedule_preview()
        self.set_status('Added photo layer')

    def on_add_text(self, *args):
        layer_id = self._guard_errors(self.model.add_text_layer, 'Hello')
        if not layer_id:
            return
        self.select_layer(layer_id)
        self.schedule_preview()
        self.set_status('Added text layer')

    def on_add_image(self, *args):
        self.show_overlay(ArtworkPickerOverlay(self, 'image'))

    def on_import_frame(self, *args):
        self.show_overlay(ArtworkPickerOverlay(self, 'frame'))

    def import_artwork_path(self, path, target='image', replace_layer_id=None):
        if target == 'frame':
            try:
                self.flush_pending_edits()
            except LayoutEditorError as exc:
                self.set_status(str(exc), error=True)
                return False
            result = self._guard_errors(self.model.import_frame_artwork, path)
            if result is None:
                return False
            photos = [layer for layer in self.model.document.layers if layer.type == 'photo']
            self.model.select_only(photos[0].id if photos else result['layer_id'])
            self._refresh_all()
            self.schedule_preview()
            self.set_status(
                'Frame imported. Photo areas kept; drag or resize them. Undo reverses the import.'
                if photos else 'Frame imported. Click Add photo area, then drag it over a photo opening.')
            return True
        if target == 'asset' and replace_layer_id:
            layer_id = self._guard_errors(
                self.model.import_image_asset, replace_layer_id, path)
            if not layer_id:
                return False
            self.on_canvas_changed()
            self.schedule_preview()
            self.set_status('Replaced image asset')
            return True
        if target in ('foreground', 'background'):
            page = self.model.document.page
            layer_id = self._guard_errors(
                self.model.import_image_layer, path, x=0, y=0,
                width=page.width, height=page.height, fit='stretch')
            if not layer_id:
                return False
            if target == 'background':
                self._guard_errors(self.model.move_layer_to, layer_id, 0)
            self.select_layer(layer_id)
        else:
            layer_id = self._guard_errors(self.model.import_image_layer, path)
            if not layer_id:
                return False
            self.select_layer(layer_id)
        self.schedule_preview()
        self.set_status('Imported embedded image layer')
        return True

    def select_layer(self, layer_id, flush=True):
        if flush:
            try:
                self.flush_pending_edits()
            except LayoutEditorError as exc:
                self.set_status(str(exc), error=True)
                return False
        try:
            self.model.select_only(layer_id)
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return False
        self._refresh_selection()
        return True

    def toggle_layer_selection(self, layer_id, flush=True):
        if flush:
            try:
                self.flush_pending_edits()
            except LayoutEditorError as exc:
                self.set_status(str(exc), error=True)
                return
        self.model.toggle_selected(layer_id)
        self._refresh_selection()

    def clear_layer_selection(self):
        self.model.clear_selection()
        self._refresh_selection()

    def on_layer_row_click(self, layer_id, shift=False):
        if shift:
            self.toggle_layer_selection(layer_id)
        else:
            self.select_layer(layer_id)

    def _primary_layer(self):
        selection = self.model.selected_layers()
        return selection[0] if selection else None

    def on_rename_layer(self, *args):
        layer = self._primary_layer()
        if layer is None:
            self.set_status('Select a layer first', error=True)
            return
        changed = self._guard_errors(self.model.rename_layer, layer.id,
                                     self.layer_name_input.text)
        if changed is None:
            return
        self._refresh_selection()
        self.schedule_preview()
        self.set_status('Layer renamed')

    def on_duplicate_layer(self, *args):
        selection = self.model.selected_layers()
        if not selection:
            self.set_status('Select a layer first', error=True)
            return
        try:
            if len(selection) > 1:
                new_ids = self.model.duplicate_selected()
            else:
                new_ids = [self.model.duplicate_layer(selection[0].id)]
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        self._refresh_all()
        if new_ids:
            self.select_layer(new_ids[0], flush=False)
        self.schedule_preview()
        self.set_status('Duplicated layer(s)')

    def on_delete_layer(self, *args):
        selection = self.model.selected_layers()
        if not selection:
            return
        try:
            if len(selection) > 1:
                self.model.delete_selected()
            else:
                self.model.delete_layer(selection[0].id)
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        self.crop_mode = False
        self._refresh_all()
        self.schedule_preview()
        self.set_status('Deleted layer(s)')

    def on_toggle_layer_visible(self, *args):
        layer = self._primary_layer()
        if layer is None:
            return
        changed = self._guard_errors(self.model.set_layer_visible, layer.id,
                                     not layer.visible)
        if changed is None:
            return
        self._refresh_selection()
        self.schedule_preview()
        self.set_status('Layer visibility toggled')

    def on_toggle_layer_locked(self, *args):
        layer = self._primary_layer()
        if layer is None:
            return
        changed = self._guard_errors(self.model.set_layer_locked, layer.id,
                                     not layer.locked)
        if changed is None:
            return
        self._refresh_selection()

    def toggle_layer_visible(self, layer_id):
        layer = self.model.get_layer(layer_id)
        if layer is None:
            return
        self._guard_errors(self.model.set_layer_visible, layer_id, not layer.visible)
        self._refresh_selection()
        self.schedule_preview()

    def toggle_layer_locked(self, layer_id):
        layer = self.model.get_layer(layer_id)
        if layer is None:
            return
        self._guard_errors(self.model.set_layer_locked, layer_id, not layer.locked)
        self._refresh_selection()

    def move_layer_row(self, layer_id, target_index):
        """Drag-list reorder: move a layer row to a document layer index."""
        changed = self._guard_errors(self.model.move_layer_to, layer_id, target_index)
        if changed is None:
            return
        self._refresh_all()
        self.schedule_preview()
        self.set_status('Layer reordered')

    def move_layer_by_button(self, layer_id, delta):
        """Per-row \u25b2/\u25bc reorder: select then move one step (no drag needed)."""
        self.select_layer(layer_id)
        self.reorder_selected_layer(layer_id, delta)

    def begin_layer_rename(self, layer_id):
        """Double-click a row (or RENAME field) to edit its name inline."""
        layer = self.model.get_layer(layer_id)
        if layer is None:
            return False
        if layer.locked:
            self.set_status('Unlock the layer before renaming it', error=True)
            return False
        self.select_layer(layer_id, flush=False)
        if not self.document_open:
            self.on_toggle_document()
        self.left_footer_scroll.scroll_y = 1
        self.layer_name_input.text = layer.name or ''
        self.layer_name_input.focus = True
        self.set_status('Rename the selected layer, then press Enter/SET')
        return True

    def reorder_selected_layer(self, layer_id, delta):
        if not layer_id:
            self.set_status('Select a layer first', error=True)
            return
        changed = self._guard_errors(self.model.reorder_layer, layer_id, delta)
        if changed is None:
            return
        self._refresh_all()
        self.schedule_preview()
        self.set_status('Layer reordered')

    def on_copy_layers(self):
        try:
            self._clipboard = self.model.copy_selected()
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        self.set_status(f'Copied {len(self._clipboard)} layer(s)')

    def on_paste_layers(self):
        if not self._clipboard:
            self.set_status('Nothing to paste', error=True)
            return
        try:
            new_ids = self.model.paste_layers(self._clipboard)
        except LayoutEditorError as exc:
            self.set_status(str(exc), error=True)
            return
        self._refresh_all()
        if new_ids:
            self.select_layer(new_ids[0], flush=False)
        self.schedule_preview()
        self.set_status(f'Pasted {len(new_ids)} layer(s)')

    def nudge_selected(self, dx, dy):
        changed = self._guard_errors(self.model.nudge_selected, dx, dy)
        if changed is None:
            return
        self.on_canvas_changed(numeric=True)

    # -- compatibility aliases for the scripted packaged check ---------------

    def on_add_slot(self, *args):
        return self.on_add_photo(*args)

    def on_duplicate_slot(self, *args):
        return self.on_duplicate_layer(*args)

    def on_delete_slot(self, *args):
        return self.on_delete_layer(*args)

    def select_slot(self, index):
        """Select the photo layer at ``index`` within the layer stack (checks only)."""
        photos = [layer for layer in self.model.document.photo_layers()]
        if 0 <= int(index) < len(photos):
            return self.select_layer(photos[int(index)].id)
        return False

    # -- arrange ------------------------------------------------------------

    def on_align(self, edge):
        changed = self._guard_errors(self.model.align_selected, edge)
        if changed is None:
            return
        self.on_canvas_changed(numeric=True)
        self.set_status(f'Aligned selection ({edge})')

    def on_distribute(self, axis):
        changed = self._guard_errors(self.model.distribute_selected, axis)
        if changed is None:
            return
        self.on_canvas_changed(numeric=True)
        self.set_status(f'Distributed selection ({axis})')

    # -- inspector ----------------------------------------------------------

    @property
    def geometry_inputs(self):
        """Compatibility view for scripted checks: geometry inspector fields."""
        return {key: self._inspector[key]
                for key in ('x', 'y', 'width', 'height') if key in self._inspector}

    @property
    def crop_inputs(self):
        """Compatibility view for scripted checks: photo crop inspector fields."""
        return {key: self._inspector[key]
                for key in ('crop_x', 'crop_y', 'zoom') if key in self._inspector}

    def _bind_live_apply(self, field, callback):
        """Apply inspector edits live as you type (debounced), on Enter, or on blur."""
        pending = [None]

        def _safe_commit(*_args):
            if pending[0] is not None:
                pending[0].cancel()
                pending[0] = None
            if getattr(self, '_updating', False):
                return
            if not getattr(field, 'multiline', False) and field.text.strip() in ('', '-', '.', '-.'):
                return
            try:
                callback()
            except Exception:
                pass

        def _on_text(inst, _value):
            if getattr(self, '_updating', False) or not inst.focus:
                return
            if pending[0] is not None:
                pending[0].cancel()
            pending[0] = Clock.schedule_once(_safe_commit, 0.14)

        def _on_focus(inst, focused):
            if not focused:
                _safe_commit()

        field.bind(text=_on_text, on_text_validate=_safe_commit, focus=_on_focus)
        return field

    def _inspector_field(self, label, key, value='', width=dp(96), on_commit=None):
        row = self._row(height=dp(36))
        row.add_widget(_label(label, width=dp(84), size_hint=(None, 1),
                              font_size=sp(12), color=FAINT_COLOR,
                              font=ui_v2.FONT_BODY))
        field = _text_input(self, text=value, width=width, height=dp(32))
        field.size_hint_x = 1
        if on_commit is not None:
            self._bind_live_apply(field, on_commit)
        self._inspector[key] = field
        row.add_widget(field)
        return row

    def _build_inspector(self, layer):
        """Right-pane inspector: only properties of the current selection."""
        self.inspector_container.clear_widgets()
        self._inspector = {}
        if layer is None:
            self.inspector_container.add_widget(_label(
                'Select a layer on the canvas or in Layers to edit its '
                'position, size, rotation, artwork, or text.',
                height=dp(58), font_size=sp(12), color=FAINT_COLOR,
                font=ui_v2.FONT_BODY))
            self._inspector_signature = None
            return
        self._inspector_signature = (layer.id, layer.type)
        self.inspector_container.add_widget(_kicker('Position & size', height=dp(24)))
        geometry = GridLayout(cols=2, size_hint_y=None, height=dp(100),
                              spacing=dp(6))
        for key, label in (('x', 'X'), ('y', 'Y'),
                           ('width', 'Width'), ('height', 'Height')):
            cell = BoxLayout(orientation='vertical', size_hint_y=None,
                             height=dp(47), spacing=dp(1))
            cell.add_widget(_label(label, height=dp(14),
                                   font_size=sp(12), color=MUTED_COLOR))
            field = _text_input(
                self, text=str(int(layer[key])) if isinstance(
                    layer[key], (int, float)) else '', height=dp(32))
            self._bind_live_apply(field, self.on_apply_geometry)
            self._inspector[key] = field
            cell.add_widget(field)
            geometry.add_widget(cell)
        self.inspector_container.add_widget(geometry)
        for label, key, value, callback in (
                ('Rotation', 'rotation', f'{float(layer.rotation):g}', self.on_apply_rotation),
                ('Opacity', 'opacity', f'{float(layer.opacity):.2f}', self.on_apply_opacity)):
            row = self._inspector_field(label, key, value, on_commit=callback)
            self.inspector_container.add_widget(row)
        rotation_row = self._row(height=dp(34))
        for text, callback in (
                ('−90°', lambda *_: self._rotate_numeric(-90)),
                ('+90°', lambda *_: self._rotate_numeric(90)),
                ('Reset', self.on_reset_inspector)):
            btn = _make_button(text, callback, width=dp(64),
                               height=dp(30), font_size=sp(11.5),
                               fill=ui_v2.BG_RAISED, line=ui_v2.TRANSPARENT,
                               text_color=ui_v2.INK)
            btn.size_hint_x = 1
            rotation_row.add_widget(btn)
        self.inspector_container.add_widget(rotation_row)

        if layer.type == 'photo':
            self._build_photo_inspector(layer)
        elif layer.type == 'image':
            self._build_image_inspector(layer)
        elif layer.type == 'text':
            self._build_text_inspector(layer)

    def _build_photo_inspector(self, layer):
        self.inspector_container.add_widget(_kicker('Photo source', height=dp(24)))
        source_row = self._row(height=dp(38))
        source_row.add_widget(_label('Source', width=dp(48), size_hint=(None, 1),
                                     font_size=sp(12), color=FAINT_COLOR,
                                     font=ui_v2.FONT_MONO_MEDIUM))
        capture_count = max(1, self.model.get_capture_count())
        values = [f'Photo {number + 1}' for number in range(capture_count)]
        self.source_spinner = Spinner(
            text=f'Photo {max(0, min(capture_count - 1, int(layer.source))) + 1}',
            values=values, size_hint=(1, 1))
        ui_v2.style_spinner(self.source_spinner, height=32, font_size=12 / max(ui_v2.FONT_SCALE, 0.1))
        self.source_spinner.height = dp(32)
        self.source_spinner.bind(text=self.on_source_spinner)
        self._inspector['source_spinner'] = self.source_spinner
        source_row.add_widget(self.source_spinner)
        source_row.add_widget(_make_button(
            'New', self.on_new_capture, width=dp(52), height=dp(32),
            font_size=sp(12), font=ui_v2.FONT_MONO_MEDIUM))
        self.inspector_container.add_widget(source_row)
        self.inspector_container.add_widget(_kicker('Crop', height=dp(24)))
        crop_fields = GridLayout(cols=3, size_hint_y=None, height=dp(50), spacing=dp(6))
        for key, label, value in (
                ('crop_x', 'Center X', f"{float(layer.crop.get('x', .5)):.2f}"),
                ('crop_y', 'Center Y', f"{float(layer.crop.get('y', .5)):.2f}"),
                ('zoom', 'Zoom', f"{float(layer.crop.get('zoom', 1)):.2f}")):
            cell = BoxLayout(orientation='vertical', spacing=dp(2))
            cell.add_widget(_label(label, height=dp(16), font_size=sp(12),
                                   color=MUTED_COLOR))
            crop_input = _text_input(self, text=value, height=dp(32))
            self._bind_live_apply(crop_input, self.on_apply_crop)
            self._inspector[key] = crop_input
            cell.add_widget(crop_input)
            crop_fields.add_widget(cell)
        self.inspector_container.add_widget(crop_fields)
        crop_row = self._row(height=dp(34))
        for text, callback, width in (
                ('Reset crop', self.on_reset_crop, 96),
                ('−', lambda *_: self.adjust_crop_zoom(1 / 1.15), 42),
                ('+', lambda *_: self.adjust_crop_zoom(1.15), 42)):
            btn = _make_button(text, callback, width=dp(width),
                               height=dp(30), font_size=sp(11.5),
                               fill=ui_v2.BG_RAISED, line=ui_v2.TRANSPARENT,
                               text_color=ui_v2.INK)
            btn.size_hint_x = 1
            crop_row.add_widget(btn)
        self.inspector_container.add_widget(crop_row)
        crop_mode = _make_button(
            'Adjust crop on canvas', self.on_toggle_crop_mode, height=dp(32),
            font_size=sp(12), font=ui_v2.FONT_STRONG,
            fill=ui_v2.BG_RAISED, line=ui_v2.TRANSPARENT, text_color=ui_v2.INK)
        crop_mode.size_hint_x = 1
        self.inspector_container.add_widget(crop_mode)

    def _build_image_inspector(self, layer):
        self.inspector_container.add_widget(_kicker('ARTWORK'))
        asset = self.model.document.assets.get(layer.asset) or {}
        filename = asset.get('filename') or layer.asset
        self._inspector['asset_label'] = _label(
            f'Artwork: {_middle_shorten(filename, 30)}', height=dp(22),
            font_size=sp(12), color=MUTED_COLOR, font=ui_v2.FONT_MONO)
        self.inspector_container.add_widget(self._inspector['asset_label'])
        row = self._row(height=dp(38))
        row.add_widget(_label('Fit', width=dp(34), size_hint=(None, 1),
                              font_size=sp(12), color=FAINT_COLOR,
                              font=ui_v2.FONT_MONO_MEDIUM))
        self.fit_spinner = Spinner(text=str(layer.fit),
                                   values=['contain', 'cover', 'stretch'],
                                   size_hint=(1, 1))
        ui_v2.style_spinner(self.fit_spinner, height=32, font_size=12 / max(ui_v2.FONT_SCALE, 0.1))
        self.fit_spinner.height = dp(32)
        self.fit_spinner.bind(text=self.on_image_fit_spinner)
        row.add_widget(self.fit_spinner)
        self.inspector_container.add_widget(row)
        self.inspector_container.add_widget(_make_button(
            'REPLACE ARTWORK', lambda *_: self.on_replace_image(),
            width=dp(144), height=dp(32), font_size=sp(12),
            font=ui_v2.FONT_MONO_MEDIUM))

    def _build_text_inspector(self, layer):
        self.inspector_container.add_widget(_kicker('TEXT'))
        content_row = self._row(height=dp(64))
        self.text_content_input = _text_input(
            self, text=layer.text or '', height=dp(60), multiline=True)
        self._bind_live_apply(self.text_content_input, self.on_apply_text)
        content_row.add_widget(self.text_content_input)
        self.inspector_container.add_widget(content_row)
        font_row = self._row(height=dp(38))
        font_row.add_widget(_label('Font', width=dp(36), size_hint=(None, 1),
                                   font_size=sp(12), color=FAINT_COLOR,
                                   font=ui_v2.FONT_BODY))
        self.font_spinner = Spinner(text=str(layer.font), values=self._font_names(),
                                    size_hint=(1, 1))
        ui_v2.style_spinner(self.font_spinner, height=32, font_size=12 / max(ui_v2.FONT_SCALE, 0.1))
        self.font_spinner.height = dp(32)
        self.font_spinner.bind(text=self.on_apply_text)
        font_row.add_widget(self.font_spinner)
        self.inspector_container.add_widget(font_row)
        size_row = self._row(height=dp(38))
        size_row.add_widget(_label('Size', width=dp(36), size_hint=(None, 1),
                                   font_size=sp(12), color=FAINT_COLOR,
                                   font=ui_v2.FONT_BODY))
        self._inspector['font_size'] = self._bind_live_apply(
            _text_input(self, text=f'{int(layer.font_size)}', width=dp(52), height=dp(32)),
            self.on_apply_text)
        size_row.add_widget(self._inspector['font_size'])
        size_row.add_widget(_label('Color', width=dp(40), size_hint=(None, 1),
                                   font_size=sp(12), color=FAINT_COLOR,
                                   font=ui_v2.FONT_BODY))
        self._inspector['color'] = self._bind_live_apply(
            _text_input(self, text=str(layer.color), width=dp(92), height=dp(32)),
            self.on_apply_text)
        size_row.add_widget(self._inspector['color'])
        self.inspector_container.add_widget(size_row)
        line_row = self._row(height=dp(38))
        line_row.add_widget(_label('Line spacing', width=dp(100),
                                   size_hint=(None, 1), font_size=sp(12),
                                   color=FAINT_COLOR,
                                   font=ui_v2.FONT_BODY))
        self._inspector['line_spacing'] = self._bind_live_apply(
            _text_input(self, text=f'{float(layer.line_spacing):.2f}', width=dp(64),
                        height=dp(32)),
            self.on_apply_text)
        line_row.add_widget(self._inspector['line_spacing'])
        self.inspector_container.add_widget(line_row)
        align_row = self._row(height=dp(38))
        align_row.add_widget(_label('Align', width=dp(40), size_hint=(None, 1),
                                    font_size=sp(12), color=FAINT_COLOR,
                                    font=ui_v2.FONT_BODY))
        self.align_spinner = Spinner(text=str(layer.align),
                                     values=['left', 'center', 'right'],
                                     size_hint=(1, 1))
        ui_v2.style_spinner(self.align_spinner, height=32, font_size=12 / max(ui_v2.FONT_SCALE, 0.1))
        self.align_spinner.height = dp(32)
        self.align_spinner.bind(text=self.on_apply_text)
        align_row.add_widget(self.align_spinner)
        self.inspector_container.add_widget(align_row)
        style_row = self._row(height=dp(38))
        self.bold_button = _make_button(
            'Bold', lambda *_: self._toggle_text_style('bold'),
            width=dp(68), height=dp(30), font_size=sp(11.5),
            fill=ui_v2.BG_RAISED, line=ui_v2.TRANSPARENT, text_color=ui_v2.INK)
        if layer.bold:
            _style_button(self.bold_button, fill=ui_v2.INK, line=ui_v2.INK,
                          text_color=ui_v2.PAPER)
        style_row.add_widget(self.bold_button)
        self.italic_button = _make_button(
            'Italic', lambda *_: self._toggle_text_style('italic'),
            width=dp(68), height=dp(30), font_size=sp(11.5),
            fill=ui_v2.BG_RAISED, line=ui_v2.TRANSPARENT, text_color=ui_v2.INK)
        if layer.italic:
            _style_button(self.italic_button, fill=ui_v2.INK, line=ui_v2.INK,
                          text_color=ui_v2.PAPER)
        style_row.add_widget(self.italic_button)
        self.inspector_container.add_widget(style_row)

    @staticmethod
    def _font_names():
        try:
            from libs.font_resolver import bundled_font_names
            names = list(bundled_font_names())
        except Exception:
            names = ['Montserrat']
        return names or ['Montserrat']

    def _sync_inspector(self, layer):
        if layer is None:
            return
        values = {
            'x': str(int(layer.x)), 'y': str(int(layer.y)),
            'width': str(int(layer.width)), 'height': str(int(layer.height)),
            'rotation': f'{float(layer.rotation):g}',
            'opacity': f'{float(layer.opacity):.2f}',
        }
        for key, value in values.items():
            field = self._inspector.get(key)
            if field is not None and not field.focus:
                field.text = value
        if layer.type == 'photo':
            crop = layer.crop or {'x': 0.5, 'y': 0.5, 'zoom': 1.0}
            for key, value in (('crop_x', f"{float(crop.get('x', 0.5)):.2f}"),
                               ('crop_y', f"{float(crop.get('y', 0.5)):.2f}"),
                               ('zoom', f"{float(crop.get('zoom', 1.0)):.2f}")):
                field = self._inspector.get(key)
                if field is not None and not field.focus:
                    field.text = value
        if layer.type == 'text':
            if not self.text_content_input.focus:
                self.text_content_input.text = layer.text or ''
            self.font_spinner.text = str(layer.font)
            if not self._inspector['font_size'].focus:
                self._inspector['font_size'].text = f'{int(layer.font_size)}'
            if not self._inspector['color'].focus:
                self._inspector['color'].text = str(layer.color)
            if not self._inspector['line_spacing'].focus:
                self._inspector['line_spacing'].text = f'{float(layer.line_spacing):.2f}'
            self.align_spinner.text = str(layer.align)
        if layer.type == 'image':
            self.fit_spinner.text = str(layer.fit)

    def _refresh_inspector(self):
        primary = self._primary_layer()
        signature = (primary.id, primary.type) if primary else None
        if signature != self._inspector_signature:
            self._build_inspector(primary)
        self._updating = True
        try:
            self._sync_inspector(primary)
        finally:
            self._updating = False
        self.inspector_container.disabled = bool(primary and primary.locked)
        self._sync_scroll_layout()

    def flush_pending_edits(self):
        """Apply pending fields before saving, navigating or checking dirty state."""
        return self.model.flush_pending_edits()

    def flush_inspector_edits(self):
        """Model callback: apply/validate pending inspector fields or raise."""
        primary = self._primary_layer()
        if primary is not None and not primary.locked:
            self._apply_geometry(raise_errors=True)
            self._apply_rotation(raise_errors=True)
            self._apply_opacity(raise_errors=True)
            if primary.type == 'photo':
                self._apply_crop(raise_errors=True)
            elif primary.type == 'text':
                self._apply_text(raise_errors=True)
            self.model.rename_layer(primary.id, self.layer_name_input.text)
        self.model.set_name(self.name_input.text)
        try:
            width = int(float(self.page_width_input.text))
            height = int(float(self.page_height_input.text))
        except (ValueError, OverflowError):
            raise LayoutEditorError('Page width and height must be numbers.') from None
        page = self.model.document.page
        if (width, height) != (page.width, page.height):
            self.model.set_page_size(width, height)
            # Saving also flushes through the model hook; do not let old inspector
            # geometry undo the page resize on that second validation pass.
            self._refresh_inspector()

    def _field_value(self, key):
        field = self._inspector.get(key)
        return None if field is None else field.text.strip()

    def _apply_geometry(self, raise_errors=False):
        layer = self._primary_layer()
        if layer is None:
            return None
        try:
            values = {key: int(float(self._field_value(key)))
                      for key in ('x', 'y', 'width', 'height')}
        except (TypeError, ValueError):
            if raise_errors:
                raise LayoutEditorError('Layer X/Y/W/H must be numbers') from None
            return None
        try:
            changed = self.model.set_layer_geometry(layer.id, **values)
        except LayoutEditorError:
            if raise_errors:
                raise
            return None
        if changed:
            self.on_canvas_changed(numeric=True)
        return changed

    def on_apply_geometry(self, *args):
        if self._updating:
            return
        changed = self._apply_geometry()
        self.set_status('Layer geometry updated' if changed else 'No geometry change')

    def _apply_rotation(self, raise_errors=False):
        layer = self._primary_layer()
        if layer is None:
            return None
        raw = self._field_value('rotation')
        if raw is None:
            return None
        try:
            rotation = float(raw)
        except (TypeError, ValueError):
            if raise_errors:
                raise LayoutEditorError('Rotation must be a number') from None
            return None
        try:
            changed = self.model.set_layer_rotation(layer.id, rotation)
        except LayoutEditorError:
            if raise_errors:
                raise
            return None
        if changed:
            self.on_canvas_changed(numeric=False)
        return changed

    def on_apply_rotation(self, *args):
        if self._updating:
            return
        changed = self._apply_rotation()
        self.set_status('Rotation updated' if changed else 'No rotation change')

    def _rotate_numeric(self, delta):
        layer = self._primary_layer()
        if layer is None:
            return
        self._guard_errors(self.model.set_layer_rotation, layer.id,
                           float(layer.rotation) + delta)
        self.on_canvas_changed(numeric=True)

    def _apply_opacity(self, raise_errors=False):
        layer = self._primary_layer()
        if layer is None:
            return None
        raw = self._field_value('opacity')
        if raw is None:
            return None
        try:
            opacity = float(raw)
        except (TypeError, ValueError):
            if raise_errors:
                raise LayoutEditorError('Opacity must be a number') from None
            return None
        try:
            changed = self.model.set_layer_opacity(layer.id, opacity)
        except LayoutEditorError:
            if raise_errors:
                raise
            return None
        if changed:
            self.on_canvas_changed(numeric=True)
        return changed

    def on_apply_opacity(self, *args):
        if self._updating:
            return
        changed = self._apply_opacity()
        self.set_status('Opacity updated' if changed else 'No opacity change')

    def _apply_crop(self, raise_errors=False):
        layer = self._primary_layer()
        if layer is None or layer.type != 'photo':
            return None
        try:
            crop_x = float(self._field_value('crop_x'))
            crop_y = float(self._field_value('crop_y'))
            zoom = float(self._field_value('zoom'))
        except (TypeError, ValueError):
            if raise_errors:
                raise LayoutEditorError('Crop X/Y/Zoom must be numbers') from None
            return None
        try:
            changed = self.model.set_photo_crop(layer.id, crop_x=crop_x,
                                                crop_y=crop_y, zoom=zoom)
        except LayoutEditorError:
            if raise_errors:
                raise
            return None
        if changed:
            self.on_canvas_changed(numeric=True)
        return changed

    def on_apply_crop(self, *args):
        if self._updating:
            return
        changed = self._apply_crop()
        self.set_status('Crop updated' if changed else 'No crop change')

    def on_reset_crop(self, *args):
        layer = self._primary_layer()
        if layer is None or layer.type != 'photo':
            return
        self._guard_errors(self.model.reset_photo_crop, layer.id)
        self.on_canvas_changed(numeric=True)
        self.set_status('Crop reset')

    def on_source_spinner(self, spinner, text):
        if self._updating:
            return
        layer = self._primary_layer()
        if layer is None or layer.type != 'photo':
            return
        try:
            source = int(text.split()[-1]) - 1
        except (TypeError, ValueError, IndexError):
            return
        if self._guard_errors(self.model.set_photo_source, layer.id, source) is None:
            return
        self._refresh_selection()
        self.schedule_preview()

    def on_new_capture(self, *args):
        layer = self._primary_layer()
        if layer is None or layer.type != 'photo':
            return
        if self._guard_errors(self.model.add_capture_source, layer.id) is None:
            return
        self._refresh_selection()
        self.schedule_preview()
        self.set_status('Added capture source')

    def on_image_fit_spinner(self, spinner, text):
        if self._updating:
            return
        layer = self._primary_layer()
        if layer is None or layer.type != 'image':
            return
        if self._guard_errors(self.model.set_image_fit, layer.id, text) is None:
            return
        self.schedule_preview()

    def on_replace_image(self):
        layer = self._primary_layer()
        if layer is None or layer.type != 'image':
            return
        self.show_overlay(ArtworkPickerOverlay(
            self, 'asset', replace_layer_id=layer.id))

    def _apply_text(self, raise_errors=False):
        layer = self._primary_layer()
        if layer is None or layer.type != 'text':
            return None
        fields = {'text': self.text_content_input.text}
        raw_size = self._field_value('font_size')
        raw_color = self._field_value('color')
        raw_spacing = self._field_value('line_spacing')
        try:
            if raw_size is not None:
                fields['font_size'] = int(float(raw_size))
            if raw_color is not None:
                fields['color'] = raw_color
            if raw_spacing is not None:
                fields['line_spacing'] = float(raw_spacing)
        except (TypeError, ValueError):
            if raise_errors:
                raise LayoutEditorError('Text size/line spacing must be numbers') from None
            return None
        fields['font'] = self.font_spinner.text
        fields['align'] = self.align_spinner.text
        try:
            changed = self.model.update_layer(layer.id, **fields)
        except LayoutEditorError:
            if raise_errors:
                raise
            return None
        if changed:
            self.on_canvas_changed(numeric=True)
        return changed

    def on_apply_text(self, *args):
        if self._updating:
            return
        changed = self._apply_text()
        self.set_status('Text layer updated' if changed else 'No text change')

    def _toggle_text_style(self, attribute):
        layer = self._primary_layer()
        if layer is None or layer.type != 'text':
            return
        self._guard_errors(self.model.update_layer, layer.id,
                           **{attribute: not getattr(layer, attribute)})
        self.on_canvas_changed(numeric=True)

    def on_reset_inspector(self, *args):
        self._refresh_inspector()

    # -- model/canvas refresh ----------------------------------------------

    def on_canvas_changed(self, preview=True, numeric=True):
        self._refresh_state()
        if numeric:
            self._refresh_inspector()
        self.canvas_widget._redraw_overlay()
        if preview:
            self.schedule_preview()

    # -- recovery/rendering status -----------------------------------------

    def _refresh_all(self):
        self._updating = True
        try:
            self.name_input.text = str(self.model.document.name)
            self.page_width_input.text = str(int(self.model.document.page.width))
            self.page_height_input.text = str(int(self.model.document.page.height))
        finally:
            self._updating = False
        self._refresh_event_target()
        self._refresh_selection()
        self.canvas_widget._layout_preview()
        self._sync_scroll_layout()

    def _refresh_selection(self):
        self.layer_panel.rebuild()
        primary = self._primary_layer()
        selected = self.model.selected_layers()
        type_names = {'photo': 'PHOTO AREA', 'image': 'IMAGE', 'text': 'TEXT'}
        if primary is None:
            self.selection_label.text = 'No layer selected'
            self.selection_meta_label.text = ''
            self.layer_name_input.text = ''
        elif len(selected) > 1:
            self.selection_label.text = f'{len(selected)} layers selected'
            self.selection_meta_label.text = 'ARRANGE \u00b7 ALIGN \u00b7 DISTRIBUTE'
            self.layer_name_input.text = primary.name
        else:
            self.selection_label.text = primary.name
            order = [layer.id for layer in self.model.layers]
            try:
                position = order.index(primary.id) + 1
            except ValueError:
                position = 0
            self.selection_meta_label.text = (
                f"{type_names.get(primary.type, primary.type.upper())}  \u00b7  "
                f"LAYER {position} OF {len(order)}"
                + ('  \u00b7  LOCKED' if primary.locked else ''))
            self.layer_name_input.text = primary.name
        self._refresh_layer_action_labels(primary)
        self._refresh_inspector()
        self._refresh_state()
        if self.canvas_widget is not None:
            self.canvas_widget._redraw_overlay()
        self._sync_scroll_layout()

    def _refresh_layer_action_labels(self, primary=None):
        visible = getattr(self, 'layer_visible_button', None)
        lock = getattr(self, 'layer_lock_button', None)
        if visible is None or lock is None:
            return
        if primary is None:
            visible.text = 'SHOW/HIDE'
            lock.text = 'LOCK'
            return
        visible.text = 'HIDE' if primary.visible else 'SHOW'
        lock.text = 'UNLOCK' if primary.locked else 'LOCK'

    def _refresh_state(self):
        summary = self.model.status_summary()
        page = summary['page']
        placements = summary['photos']
        captures = summary['captures']
        self.state_label.text = (
            'Unsaved changes *' if summary['dirty'] else 'Saved · local draft')
        if hasattr(self, 'toolbar_title_label'):
            self.toolbar_title_label.text = (
                f"{summary['name'] or 'Untitled layout'}"
                f"{'  *' if summary['dirty'] else ''}")
        self.page_info_label.text = (
            f"Page {page['width']}\u00d7{page['height']} px")
        self.document_summary.text = (
            f"{page['width']} × {page['height']} px\n"
            f"{captures} photos · {placements} placements")
        self.layer_count_label.text = (
            f"{summary['layers']} layer{'s' if summary['layers'] != 1 else ''}")
        zoom = ''
        try:
            transform = self.canvas_widget.transform
            if transform is not None:
                zoom = f"  \u00b7  {int(round(transform.scale * 100))}%"
        except AttributeError:
            zoom = ''
        self.canvas_info_label.text = (
            f"{_middle_shorten(summary['name'], 36)}  \u00b7  "
            f"{page['width']}\u00d7{page['height']}{zoom}")
        self.capture_info_label.text = (
            f'{placements} placement{"s" if placements != 1 else ""} \u00b7 '
            f'{captures} photo{"s" if captures != 1 else ""}')
        self.import_hint_label.text = (
            'Drop artwork here or use Artwork.' if placements == 0
            else 'Drag to move · Scroll to zoom · Space to pan')
        options = self.model.document.print_options
        self.dup_h_button.text = ('DUP H ON' if options.get('duplicate_horizontal')
                                  else 'DUP H OFF')
        self.dup_v_button.text = ('DUP V ON' if options.get('duplicate_vertical')
                                  else 'DUP V OFF')
        _set_toggle_style(self.dup_h_button,
                          bool(options.get('duplicate_horizontal')))
        _set_toggle_style(self.dup_v_button,
                          bool(options.get('duplicate_vertical')))
        self.peek_button.text = (
            'Overlay Hidden' if not summary['foreground_visible'] else 'Overlay')
        _set_toggle_style(self.peek_button,
                          not summary['foreground_visible'])

    # -- misc helpers used by the canvas -----------------------------------

    def sample_image_size(self, source):
        paths = self.model.sample_image_paths()
        if not paths:
            return (1, 1)
        try:
            path = paths[int(source) % len(paths)]
            from PIL import Image as PILImage
            with PILImage.open(path) as image:
                return image.size
        except Exception:
            return (1, 1)

    def set_status(self, message, error=False):
        color = _tint(ERROR_COLOR) if error else _tint(MUTED_COLOR)
        self.status_label.color = color
        self.status_label.text = str(message)
        screens.Logger.info('LayoutEditorScreen: %s', message)
        if self._status_clock:
            Clock.unschedule(self._status_clock)
        self._status_clock = Clock.schedule_once(self._clear_status, 6.0)

    def _clear_status(self, _dt):
        self._status_clock = None
        self.status_label.text = 'Ready'
        self.status_label.color = _tint(MUTED_COLOR)
