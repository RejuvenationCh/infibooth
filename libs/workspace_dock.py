"""Premiere-style dockable, drag-to-swap, resizable studio panels + appearance modal.

Keeps domain widgets untouched: wraps existing workspace panes in lightweight
DockPanel containers with a draggable grip bar and a resizable DockSplitter,
persisted per workspace in ``<data_root>/workspace_layouts.json``.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from kivy.core.window import Window
from kivy.graphics import Color, Line, Rectangle, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

from libs import app_paths, display_settings, ui_v2

MIN_RATIO = 0.25
MAX_RATIO = 0.80


class WorkspaceLayoutStore:
    """Atomic JSON persistence for per-workspace panel order and splitter ratios."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path is not None else (app_paths.data_root() / 'workspace_layouts.json')

    def load_all(self) -> dict:
        if not self.path.is_file():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def get(self, workspace_id: str) -> dict:
        entry = self.load_all().get(workspace_id)
        return dict(entry) if isinstance(entry, dict) else {}

    def save(self, workspace_id: str, state: dict) -> None:
        all_data = self.load_all()
        all_data[workspace_id] = dict(state)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=self.path.name + '.', suffix='.tmp', dir=str(self.path.parent))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                json.dump(all_data, handle, indent=2, sort_keys=True)
                handle.write('\n')
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def reset(self, workspace_id: str | None = None) -> None:
        if workspace_id is None:
            if self.path.is_file():
                try:
                    self.path.unlink()
                except OSError:
                    pass
            return
        all_data = self.load_all()
        if workspace_id in all_data:
            del all_data[workspace_id]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(all_data, indent=2, sort_keys=True) + '\n', encoding='utf-8')


class _DockGrip(BoxLayout):
    """Quiet Premiere-style panel tab bar that initiates drag-to-swap."""

    def __init__(self, panel: 'DockPanel', title: str, **kwargs):
        kwargs.setdefault('orientation', 'horizontal')
        kwargs.setdefault('size_hint', (1, None))
        kwargs.setdefault('height', dp(28))
        kwargs.setdefault('padding', (dp(12), 0, dp(12), 0))
        kwargs.setdefault('spacing', dp(6))
        super().__init__(**kwargs)
        self._panel = panel
        self._dragging = False
        with self.canvas.before:
            self._bg_color = Color(*ui_v2.BG_CHROME)
            self._bg = Rectangle(pos=self.pos, size=self.size)
            self._rule_color = Color(*ui_v2.BORDER)
            self._rule = Rectangle(pos=self.pos, size=(self.width, dp(1)))
        self.bind(pos=self._sync, size=self._sync)

        self.title_label = Label(
            text=str(title), size_hint=(1, 1),
            color=ui_v2.TEXT, font_name=ui_v2.FONT_STRONG,
            font_size=ui_v2.fs(11.5), halign='left', valign='middle',
            shorten=True, shorten_from='right')
        self.title_label.bind(size=self.title_label.setter('text_size'))
        self.add_widget(self.title_label)

    def _sync(self, *_args):
        self._bg.pos = self.pos
        self._bg.size = self.size
        self._rule.pos = (self.x, self.y)
        self._rule.size = (self.width, dp(1))

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            touch.grab(self)
            self._dragging = True
            self._bg_color.rgba = ui_v2.SELECTED
            if self._panel.workspace is not None:
                self._panel.workspace._begin_drag(self._panel)
            return True
        return super().on_touch_down(touch)

    def on_touch_move(self, touch):
        if touch.grab_current is self and self._dragging:
            if self._panel.workspace is not None:
                self._panel.workspace._update_drag(self._panel, touch.pos)
            return True
        return super().on_touch_move(touch)

    def on_touch_up(self, touch):
        if touch.grab_current is self:
            touch.ungrab(self)
            self._dragging = False
            self._bg_color.rgba = ui_v2.BG_CHROME
            if self._panel.workspace is not None:
                self._panel.workspace._finish_drag(self._panel, touch.pos)
            return True
        return super().on_touch_up(touch)


class DockPanel(BoxLayout):
    """Wraps one workspace panel with a draggable header bar and drop-target highlight."""

    def __init__(self, panel_id: str, title: str, content: Widget, **kwargs):
        kwargs.setdefault('orientation', 'vertical')
        kwargs.setdefault('size_hint', (1, 1))
        super().__init__(**kwargs)
        self.panel_id = str(panel_id)
        self.title = str(title)
        self.content = content
        self.workspace: 'DockWorkspace | None' = None
        self.grip = _DockGrip(self, title)
        self.add_widget(self.grip)
        self.add_widget(content)
        with self.canvas.after:
            self._drop_color = Color(*ui_v2.TRANSPARENT)
            self._drop_line = Line(rectangle=(self.x, self.y, self.width, self.height), width=2)
        self.bind(pos=self._sync_drop, size=self._sync_drop)

    def _sync_drop(self, *_args):
        self._drop_line.rectangle = (self.x + 1, self.y + 1, max(1, self.width - 2), max(1, self.height - 2))

    def set_drop_highlight(self, active: bool):
        self._drop_color.rgba = ui_v2.ACCENT if active else ui_v2.TRANSPARENT


class DockSplitter(Widget):
    """Draggable 6dp vertical resize handle between two docked panels."""

    def __init__(self, on_drag_x, **kwargs):
        kwargs.setdefault('size_hint', (None, 1))
        kwargs.setdefault('width', dp(6))
        super().__init__(**kwargs)
        self._on_drag_x = on_drag_x
        self._dragging = False
        with self.canvas:
            self._bg_color = Color(*ui_v2.BG_APP)
            self._bg = Rectangle(pos=self.pos, size=self.size)
            self._bar_color = Color(*ui_v2.BORDER)
            self._bar = Rectangle(pos=self.pos, size=(dp(2), self.height))
        self.bind(pos=self._sync, size=self._sync)

    def _sync(self, *_args):
        self._bg.pos = self.pos
        self._bg.size = self.size
        self._bar.pos = (self.center_x - dp(1), self.y + dp(12))
        self._bar.size = (dp(2), max(1, self.height - dp(24)))

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            touch.grab(self)
            self._dragging = True
            self._bar_color.rgba = ui_v2.ACCENT
            return True
        return super().on_touch_down(touch)

    def on_touch_move(self, touch):
        if touch.grab_current is self and self._dragging:
            self._on_drag_x(touch.x)
            return True
        return super().on_touch_move(touch)

    def on_touch_up(self, touch):
        if touch.grab_current is self:
            touch.ungrab(self)
            self._dragging = False
            self._bar_color.rgba = ui_v2.BORDER
            return True
        return super().on_touch_up(touch)


class DockWorkspace(BoxLayout):
    """Premiere-style 2-pane horizontal dock with drag-to-swap, resizable split, and presets."""

    def __init__(self, workspace_id: str, panels: list[DockPanel], *,
                 store: WorkspaceLayoutStore | None = None,
                 default_ratio: float = 0.70, **kwargs):
        kwargs.setdefault('orientation', 'horizontal')
        kwargs.setdefault('size_hint', (1, 1))
        super().__init__(**kwargs)
        self.workspace_id = str(workspace_id)
        self.store = store or WorkspaceLayoutStore()
        self.default_order = [p.panel_id for p in panels]
        self.default_ratio = float(default_ratio)
        self._panels_by_id = {p.panel_id: p for p in panels}
        for p in panels:
            p.workspace = self
        self._order = list(self.default_order)
        self.split_ratio = self.default_ratio
        self._splitter = DockSplitter(self._handle_splitter_x)
        self._drag_source: DockPanel | None = None
        self._load_saved()
        self._rebuild()

    def _load_saved(self):
        saved = self.store.get(self.workspace_id)
        saved_order = saved.get('order')
        if isinstance(saved_order, list) and sorted(saved_order) == sorted(self.default_order):
            self._order = list(saved_order)
        raw_ratio = saved.get('ratio')
        if isinstance(raw_ratio, (int, float)):
            self.split_ratio = max(MIN_RATIO, min(MAX_RATIO, float(raw_ratio)))

    def _persist(self):
        try:
            self.store.save(self.workspace_id, {
                'order': list(self._order),
                'ratio': round(self.split_ratio, 4),
            })
        except Exception:
            pass

    def panel_order(self) -> list[str]:
        return list(self._order)

    def _rebuild(self):
        self.clear_widgets()
        if len(self._order) < 2:
            for pid in self._order:
                p = self._panels_by_id[pid]
                p.size_hint_x = 1.0
                self.add_widget(p)
            return
        left = self._panels_by_id[self._order[0]]
        right = self._panels_by_id[self._order[1]]
        left.size_hint_x = self.split_ratio
        right.size_hint_x = 1.0 - self.split_ratio
        self.add_widget(left)
        self.add_widget(self._splitter)
        self.add_widget(right)

    def swap_panels(self, id_a: str, id_b: str) -> bool:
        if id_a == id_b or id_a not in self._order or id_b not in self._order:
            return False
        ia, ib = self._order.index(id_a), self._order.index(id_b)
        self._order[ia], self._order[ib] = self._order[ib], self._order[ia]
        self._rebuild()
        self._persist()
        return True

    def set_split_ratio(self, ratio: float) -> float:
        clamped = max(MIN_RATIO, min(MAX_RATIO, float(ratio)))
        self.split_ratio = clamped
        if len(self._order) >= 2:
            self._panels_by_id[self._order[0]].size_hint_x = clamped
            self._panels_by_id[self._order[1]].size_hint_x = 1.0 - clamped
        self._persist()
        return clamped

    def apply_preset(self, preset: str) -> None:
        if preset == 'standard':
            self._order = list(self.default_order)
            self.split_ratio = self.default_ratio
        elif preset == 'swapped' and len(self.default_order) >= 2:
            self._order = list(reversed(self.default_order))
            self.split_ratio = max(MIN_RATIO, min(MAX_RATIO, 1.0 - self.default_ratio))
        elif preset == 'focus':
            self._order = list(self.default_order)
            self.split_ratio = min(MAX_RATIO, max(self.default_ratio, 0.76))
        self._rebuild()
        self._persist()

    def _handle_splitter_x(self, touch_x: float):
        if self.width <= dp(20):
            return
        ratio = (touch_x - self.x) / float(self.width)
        self.set_split_ratio(ratio)

    def _begin_drag(self, source: DockPanel):
        self._drag_source = source

    def _update_drag(self, source: DockPanel, pos):
        for panel in self._panels_by_id.values():
            panel.set_drop_highlight(panel is not source and panel.collide_point(*pos))

    def _finish_drag(self, source: DockPanel, pos):
        target = None
        for panel in self._panels_by_id.values():
            panel.set_drop_highlight(False)
            if panel is not source and panel.collide_point(*pos):
                target = panel
        self._drag_source = None
        if target is not None:
            self.swap_panels(source.panel_id, target.panel_id)


class _AccentDot(Widget):
    """Clean circular accent color swatch (no noisy rainbow text bars)."""

    def __init__(self, hex_val: str, on_pick, active: bool = False, **kwargs):
        kwargs.setdefault('size_hint', (None, None))
        kwargs.setdefault('size', (dp(26), dp(26)))
        super().__init__(**kwargs)
        self.hex_val = hex_val
        self._on_pick = on_pick
        self._active = active
        from kivy.graphics import Ellipse
        with self.canvas:
            self._ring_color = Color(*(ui_v2.TEXT if active else ui_v2.BORDER_STRONG))
            self._ring = Line(circle=(self.center_x, self.center_y, dp(11)), width=1.6)
            self._dot_color = Color(*ui_v2.hex_rgba(hex_val))
            self._dot = Ellipse(pos=(self.x + dp(4), self.y + dp(4)), size=(dp(18), dp(18)))
        self.bind(pos=self._sync, size=self._sync)

    def _sync(self, *_args):
        self._ring.circle = (self.center_x, self.center_y, dp(11))
        self._dot.pos = (self.center_x - dp(9), self.center_y - dp(9))
        self._dot.size = (dp(18), dp(18))

    def set_active(self, active: bool):
        self._active = active
        self._ring_color.rgba = ui_v2.TEXT if active else ui_v2.BORDER_STRONG

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            self._on_pick(self.hex_val)
            return True
        return super().on_touch_down(touch)


class StudioCustomizeModal(ModalView):
    """Frosted desktop appearance & workspace layout popover (Esc to close)."""

    def __init__(self, *, on_apply=None, on_preset=None, **kwargs):
        super().__init__(size_hint=(None, None), size=(dp(440), dp(410)),
                         auto_dismiss=True, background='', background_color=(0, 0, 0, 0.24), **kwargs)
        self._on_apply = on_apply
        self._on_preset = on_preset
        self._selected_theme = ui_v2.THEME
        self._selected_accent = display_settings.accent()

        card = BoxLayout(orientation='vertical', padding=dp(18), spacing=dp(12))
        with card.canvas.before:
            Color(*ui_v2.BG_PANEL[:3], 0.94)
            self._bg = RoundedRectangle(pos=card.pos, size=card.size, radius=[dp(12)])
            rim = (1, 1, 1, 0.55) if not ui_v2.IS_DARK else (1, 1, 1, 0.16)
            Color(*rim)
            self._edge = Line(rounded_rectangle=(card.x, card.y, card.width, card.height, dp(12)), width=1.1)
        card.bind(pos=self._sync, size=self._sync)
        self._card = card

        head = BoxLayout(size_hint=(1, None), height=dp(28))
        head.add_widget(ui_v2.label('Appearance & Workspace', font=ui_v2.FONT_STRONG, size=15, color=ui_v2.TEXT))
        close_btn = ui_v2.PaperButton('Close', size_hint=(None, None), size=(dp(60), dp(26)),
                                      fill=ui_v2.BG_RAISED, line=ui_v2.TRANSPARENT, color=ui_v2.TEXT_2, font_size=11.5)
        close_btn.bind(on_release=lambda *_: self.dismiss())
        head.add_widget(close_btn)
        card.add_widget(head)

        card.add_widget(ui_v2.label('Palette', font=ui_v2.FONT_STRONG, size=12, color=ui_v2.TEXT_2, height=18))
        theme_grid = GridLayout(cols=2, size_hint=(1, None), height=dp(74), spacing=dp(8))
        self._theme_buttons = {}
        for key, spec in ui_v2.THEME_PRESETS.items():
            btn = ui_v2.PaperButton(
                spec['label'], size_hint=(1, None), height=dp(33),
                fill=ui_v2.BG_RAISED, line=ui_v2.BORDER,
                color=ui_v2.TEXT, font_size=12, active=(key == self._selected_theme))
            btn.bind(on_release=lambda _b, k=key: self._pick_theme(k))
            self._theme_buttons[key] = btn
            theme_grid.add_widget(btn)
        card.add_widget(theme_grid)

        card.add_widget(ui_v2.label('Focal accent', font=ui_v2.FONT_STRONG, size=12, color=ui_v2.TEXT_2, height=18))
        swatch_row = BoxLayout(size_hint=(1, None), height=dp(30), spacing=dp(10))
        self._accent_dots = {}
        for _label_text, hex_val in ui_v2.ACCENT_SWATCHES:
            dot = _AccentDot(hex_val, self._pick_accent, active=(self._selected_accent.upper() == hex_val.upper()))
            self._accent_dots[hex_val.upper()] = dot
            swatch_row.add_widget(dot)
        swatch_row.add_widget(Widget(size_hint=(1, 1)))
        card.add_widget(swatch_row)

        custom_row = BoxLayout(size_hint=(1, None), height=dp(34), spacing=dp(8))
        self.accent_input = TextInput(text=self._selected_accent or '', multiline=False,
                                      hint_text='#D9462F (blank = palette default)')
        ui_v2.style_input(self.accent_input, height=34, font_size=12)
        custom_row.add_widget(self.accent_input)
        apply_btn = ui_v2.PaperButton('Apply', size_hint=(None, None), size=(dp(92), dp(34)),
                                      fill=ui_v2.ACCENT, line=ui_v2.ACCENT,
                                      color=ui_v2.INK, font_size=12.5)
        apply_btn.bind(on_release=self._apply_appearance)
        custom_row.add_widget(apply_btn)
        card.add_widget(custom_row)

        card.add_widget(ui_v2.rule())
        card.add_widget(ui_v2.label('Workspace layout', font=ui_v2.FONT_STRONG, size=12, color=ui_v2.TEXT_2, height=18))
        preset_row = BoxLayout(size_hint=(1, None), height=dp(32), spacing=dp(8))
        for preset_key, title in (('standard', 'Default'), ('swapped', 'Swapped'), ('focus', 'Wide Stage')):
            pbtn = ui_v2.PaperButton(title, size_hint=(1, 1), fill=ui_v2.BG_RAISED,
                                     line=ui_v2.TRANSPARENT, color=ui_v2.TEXT, font_size=12)
            pbtn.bind(on_release=lambda _b, pk=preset_key: self._trigger_preset(pk))
            preset_row.add_widget(pbtn)
        card.add_widget(preset_row)

        self.feedback = ui_v2.label('', size=11.5, color=ui_v2.TEXT_3, height=18)
        card.add_widget(self.feedback)
        self.add_widget(card)

    def _sync(self, *_args):
        self._bg.pos = self._card.pos
        self._bg.size = self._card.size
        self._edge.rounded_rectangle = (self._card.x, self._card.y, self._card.width, self._card.height, dp(12))

    def _pick_theme(self, key):
        self._selected_theme = key
        for k, btn in self._theme_buttons.items():
            btn.active = (k == key)

    def _pick_accent(self, hex_val):
        self._selected_accent = hex_val
        self.accent_input.text = hex_val
        for hv, dot in self._accent_dots.items():
            dot.set_active(hv == hex_val.upper())

    def _apply_appearance(self, *_args):
        accent_val = (self.accent_input.text or '').strip()
        if accent_val and not display_settings.set_accent(accent_val):
            self.feedback.text = 'Enter a valid 6-digit hex color like #E5A93B.'
            self.feedback.color = ui_v2.ERROR
            return
        if not accent_val:
            display_settings.set_accent('')
        display_settings.set_theme(self._selected_theme)
        ui_v2.apply_theme(self._selected_theme, accent=accent_val or None)
        if callable(self._on_apply):
            self._on_apply(self._selected_theme, accent_val)
        self.dismiss()

    def _trigger_preset(self, preset_key):
        if callable(self._on_preset):
            self._on_preset(preset_key)
        self.dismiss()
