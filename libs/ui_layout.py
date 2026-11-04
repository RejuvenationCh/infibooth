"""Shared geometry primitives for the operator surfaces.

The module-level constants are density-independent design values: they are the
numbers from the operator spec (56, 40, 34, ...), not scaled pixels.  Callers
apply the scale at the point of use::

    header.height = dp(HEADER_H)
    layout.add_widget(page_bar(kicker='ARCHIVE', title='Sessions'))

Every helper in this module scales internally, so a widget returned here is
already sized in Kivy units.  None of the helpers paint a background or a
rule; callers keep composing surfaces with ``ui_v2.rule()`` / ``ui_v2.Panel``.

``page_bar`` exposes the widgets later screens need to keep alive:

* ``kicker_label`` -- the fixed-width section token on the left;
* ``title_block`` -- the 52 dp stack that holds the title over the meta line
  (this is the widget to centre, e.g. as a screen's ``pagebar_title``);
* ``title_label`` / ``meta_label`` -- the two text lines inside that stack;
* ``actions`` -- the right-aligned action strip (add or replace children here).

The bar itself is a plain horizontal ``BoxLayout``: a caller that needs a
leading control (a back button, for instance) can insert it with
``bar.add_widget(widget, index=len(bar.children))``.
"""
from __future__ import annotations

from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.widget import Widget

from libs import ui_v2

# Density-independent design values (dp before scaling).  Never pre-scale.
PAGEBAR_H: int = 56
TOOLBAR_H: int = 40
CONTROL_H: int = 34
HEADER_H: int = 52
HEADER_COMPACT_H: int = 44
LABEL_COL: int = 88

_KICKER_W = 78
_TITLE_H = 32
_META_H = 20
_TITLE_BLOCK_H = _TITLE_H + _META_H
_SECTION_H = 32
_SECTION_INDEX_W = 28
_GAP = 12
_ACTION_GAP = 8


def _text(text, *, size=12, color=ui_v2.INK, font=ui_v2.FONT_BODY,
          halign='left', width=None, height=None):
    """One fixed-height line whose ``text_size`` is bounded by its size.

    ``max_lines=1`` keeps the line from wrapping; ``shorten`` ellipsizes text
    that cannot fit its bounded width instead of spilling out of the row.
    """
    widget = Label(
        text=str(text or ''),
        font_name=font,
        font_size=ui_v2.fs_panel(size),
        color=color,
        halign=halign,
        valign='middle',
        shorten=True,
        shorten_from='right',
        max_lines=1,
        size_hint=(None if width is not None else 1,
                   None if height is not None else 1),
    )
    if width is not None:
        widget.width = dp(width)
    if height is not None:
        widget.height = dp(height)
    if width is not None and height is not None:
        widget.text_size = (dp(width), dp(height))
    widget.bind(size=lambda inst, value: setattr(
        inst, 'text_size', (max(1.0, value[0]), max(1.0, value[1]))))
    return widget


def _natural_text(text, *, size=12, color=ui_v2.INK_3, height=None,
                  halign='right'):
    """A one-line label that hugs its text and is bounded in height only."""
    widget = Label(
        text=str(text or ''),
        font_name=ui_v2.FONT_BODY,
        font_size=ui_v2.fs_panel(size),
        color=color,
        halign=halign,
        valign='middle',
        max_lines=1,
        size_hint=(None, None),
    )
    if height is not None:
        widget.height = dp(height)
        widget.text_size = (None, dp(height))
    widget.bind(texture_size=lambda inst, value: setattr(
        inst, 'width', value[0]))
    return widget


class _ActionRow(BoxLayout):
    """Right-aligned strip whose width follows its fixed-width children."""

    def __init__(self, **kwargs):
        kwargs.setdefault('orientation', 'horizontal')
        kwargs.setdefault('size_hint', (None, None))
        kwargs.setdefault('spacing', dp(_ACTION_GAP))
        super().__init__(**kwargs)
        self.height = dp(CONTROL_H)
        self.pos_hint = {'center_y': 0.5}
        self.bind(children=self._reflow)
        self._reflow()

    def add_widget(self, widget, *args, **kwargs):
        widget.size_hint_y = None
        hint = dict(widget.pos_hint or {})
        hint['center_y'] = 0.5
        widget.pos_hint = hint
        widget.bind(width=self._reflow, height=self._reflow)
        super().add_widget(widget, *args, **kwargs)

    def _reflow(self, *_args):
        children = list(self.children)
        width = sum(child.width for child in children)
        tallest = max([child.height for child in children] or [0])
        self.width = width + self.spacing * max(0, len(children) - 1)
        self.height = min(max(dp(CONTROL_H), tallest), dp(PAGEBAR_H))


def page_bar(*, kicker: str, title: str, meta: str = '',
             actions: list[Widget] | None = None) -> BoxLayout:
    """A 56 dp page header: kicker, title stack, spacer, actions.

    Every fixed-height child is centred on the bar's horizontal midline, so the
    kicker, the title stack and the action strip share one centre line.
    """
    bar = BoxLayout(
        orientation='horizontal',
        size_hint=(1, None),
        height=dp(PAGEBAR_H),
        padding=(dp(16), 0),
        spacing=dp(_GAP),
    )

    kicker_label = _text(kicker, size=12, color=ui_v2.INK_3,
                         font=ui_v2.FONT_STRONG, width=_KICKER_W,
                         height=_META_H)
    kicker_label.pos_hint = {'center_y': 0.5}
    bar.add_widget(kicker_label)

    meta_label = _text(meta, size=12, color=ui_v2.INK_3, height=_META_H)
    title_label = _text(title, size=20, color=ui_v2.INK,
                        font=ui_v2.FONT_DISPLAY_STRONG, height=_TITLE_H)
    if not meta:
        # No meta line: let the title occupy the whole stack and centre there.
        meta_label.size_hint_y = None
        meta_label.height = 0
        block_height = _TITLE_H
    else:
        block_height = _TITLE_BLOCK_H
    title_block = BoxLayout(
        orientation='vertical',
        size_hint=(1, None),
        height=dp(block_height),
        spacing=0,
    )
    title_block.pos_hint = {'center_y': 0.5}
    # A vertical BoxLayout fills from its oldest child down, so the title goes
    # in first to sit above the meta line.
    title_block.add_widget(title_label)
    title_block.add_widget(meta_label)
    bar.add_widget(title_block)

    spacer = Widget(size_hint=(1, 1))
    bar.add_widget(spacer)

    action_row = _ActionRow()
    for action in actions or []:
        action_row.add_widget(action)
    bar.add_widget(action_row)

    bar.kicker_label = kicker_label
    bar.title_block = title_block
    bar.title_label = title_label
    bar.meta_label = meta_label
    bar.spacer = spacer
    bar.actions = action_row
    return bar


def field_row(label: str, control: Widget, *,
              label_width: int = LABEL_COL) -> BoxLayout:
    """A 34 dp form row: fixed label column plus a flexible control."""
    row = BoxLayout(
        orientation='horizontal',
        size_hint=(1, None),
        height=dp(CONTROL_H),
        spacing=dp(_GAP),
    )
    label_widget = _text(label, size=12, color=ui_v2.INK_3,
                         font=ui_v2.FONT_STRONG, width=label_width,
                         height=CONTROL_H)
    control.size_hint_y = None
    control.height = dp(CONTROL_H)
    control.size_hint_x = 1
    row.add_widget(label_widget)
    row.add_widget(control)
    row.label_widget = label_widget
    row.control = control
    return row


def section_row(index: str, title: str, meta: str = '') -> BoxLayout:
    """A 32 dp section header: 28 dp index, flexible title, right meta."""
    row = BoxLayout(
        orientation='horizontal',
        size_hint=(1, None),
        height=dp(_SECTION_H),
        spacing=dp(_GAP),
    )
    index_label = _text(index, size=12, color=ui_v2.INK_3,
                        font=ui_v2.FONT_MONO, width=_SECTION_INDEX_W,
                        height=_SECTION_H)
    title_label = _text(title, size=18, color=ui_v2.INK,
                        font=ui_v2.FONT_DISPLAY_STRONG, height=_SECTION_H)
    meta_label = _natural_text(meta, size=12, color=ui_v2.INK_3,
                               height=_SECTION_H)
    row.add_widget(index_label)
    row.add_widget(title_label)
    row.add_widget(meta_label)
    row.index_label = index_label
    row.title_label = title_label
    row.meta_label = meta_label
    return row


def vertical_center(widget: Widget, parent_height: float) -> None:
    """Centre a fixed-height child on its parent's midline.

    The ``pos_hint`` keeps the choice stable across later layouts; the explicit
    ``y`` makes it correct immediately, before the parent lays out again.
    """
    hint = dict(widget.pos_hint or {})
    hint['center_y'] = 0.5
    widget.pos_hint = hint
    if widget.size_hint_y is None:
        widget.y = (float(parent_height) - widget.height) / 2.0
