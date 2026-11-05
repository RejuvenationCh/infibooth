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
* ``title_block`` -- the stack that holds the title over the meta line (52 dp
  when the meta line is populated, 32 dp when it is empty; this is the widget
  to centre, e.g. as a screen's ``pagebar_title``);
* ``title_label`` / ``meta_label`` -- the two text lines inside that stack;
* ``actions`` -- the right-aligned action strip (add or replace children here).

The meta line is dynamic: ``bar.set_meta('All events')`` restores the 52 dp
stack and ``bar.set_meta('')`` collapses it again, keeping the title centred
on the bar.  Assigning ``bar.meta_label.text`` directly has the same effect.

``section_row``'s right-hand meta cell is bounded: it hugs short text but
ellipsizes once it would claim more than 35% of the row, so it can never
squeeze the flexible title out of the way.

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
_PAGEBAR_CONTENT_H = 44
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
# The section meta cell is an annotation, not a column: it may claim at most
# this share of the row width and never more than this many dp.  Past either
# bound it ellipsizes instead of squeezing the flexible title.
_SECTION_META_FRACTION = 0.35
_SECTION_META_MAX_W = 240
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


class _BoundedText(Label):
    """A one-line label that hugs short text but ellipsizes long text.

    A plain texture-sized ``Label`` cannot do both: ellipsizing needs a
    bounded ``text_size``, and a bounded ``text_size`` forces
    ``texture_size[0]`` to equal that bound.  This label keeps the natural
    width measured by the text provider (which allocates no texture, so even a
    very long meta line stays cheap) and clamps the widget to the text width
    or the cap, whichever is smaller.
    """

    def __init__(self, text, *, max_fraction, max_width, height, **kwargs):
        kwargs.setdefault('halign', 'right')
        kwargs.setdefault('valign', 'middle')
        kwargs.setdefault('shorten', True)
        kwargs.setdefault('shorten_from', 'right')
        kwargs.setdefault('max_lines', 1)
        kwargs.setdefault('size_hint', (None, None))
        super().__init__(text=str(text or ''), **kwargs)
        self._max_fraction = float(max_fraction)
        self._max_width = float(max_width)
        self._available_width = 0.0
        self._natural_width = 0.0
        self.height = dp(height)
        self._sync_text()
        self.bind(text=self._sync_text, font_size=self._sync_text,
                  font_name=self._sync_text)

    def _sync_text(self, *_args):
        """Re-measure the text, then re-apply the last known width cap."""
        # ``Label`` keeps its CoreLabel in sync with the text and font
        # properties.  Asking it for extents avoids rendering a temporary
        # texture as wide as an arbitrarily long meta line.
        measured = self._label.get_extents(self.text.replace('\n', ' '))
        self._natural_width = max(0.0, float(measured[0]))
        if self.text and not self._natural_width:
            # Defensive: a text provider without working extents falls back
            # to an unconstrained render, which is exact but costs a texture.
            self.text_size = (None, self.height)
            self.texture_update()
            self._natural_width = max(0.0, float(self.texture_size[0]))
        self.fit_width(self._available_width)

    def fit_width(self, available_width):
        """Clamp the label to its text and the row's meta allowance."""
        self._available_width = max(0.0, float(available_width or 0.0))
        cap = self._max_width
        if self._available_width > 0:
            cap = min(cap, self._available_width * self._max_fraction)
        # Kivy's shorten() reserves a 2 px margin; add it so exact-fit
        # short strings keep their final glyph instead of showing an ellipsis.
        self.width = max(0.0, min(self._natural_width + 2.0, cap))
        self.text_size = (max(1.0, self.width), max(1.0, self.height))

    def fit_to_parent(self, *_args):
        """Refit against the parent row width (binding-friendly wrapper)."""
        parent = self.parent
        self.fit_width(parent.width if parent is not None else 0.0)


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
        # The strip positions its children itself; a hint-flexible child would
        # otherwise share the title block's space and spill the strip.
        widget.size_hint_x = None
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

    The meta line starts collapsed when ``meta`` is empty (title centred in a
    32 dp stack) and expands to the 52 dp title-over-meta stack as soon as
    ``bar.set_meta()`` (or ``bar.meta_label.text``) supplies text.  The title
    block is the only flexible child; the spacer keeps its attribute but no
    longer competes for width.
    """
    bar = BoxLayout(
        orientation='horizontal',
        size_hint=(1, None),
        height=dp(PAGEBAR_H),
        padding=(dp(16), dp(6)),
        spacing=dp(_GAP),
    )

    kicker_label = _text(kicker, size=12, color=ui_v2.INK_3,
                         font=ui_v2.FONT_STRONG, width=_KICKER_W,
                         height=_PAGEBAR_CONTENT_H)
    kicker_label.pos_hint = {'center_y': 0.5}
    bar.add_widget(kicker_label)

    meta_label = _text(meta, size=12, color=ui_v2.INK_3,
                       height=_PAGEBAR_CONTENT_H)
    title_label = _text(title, size=20, color=ui_v2.INK,
                        font=ui_v2.FONT_DISPLAY_STRONG, width=170,
                        height=_PAGEBAR_CONTENT_H)
    # One baseline for kicker, title, meta and actions.  A stacked title/meta
    # block drifts against the right action row on a 56 px bar.
    title_block = BoxLayout(
        orientation='horizontal',
        size_hint=(1, None),
        height=dp(_PAGEBAR_CONTENT_H),
        spacing=dp(12),
    )
    title_block.pos_hint = {'center_y': 0.5}
    title_label.size_hint_x = 1
    meta_label.size_hint_x = None
    meta_label.width = 0
    title_block.add_widget(title_label)
    title_block.add_widget(meta_label)
    bar.add_widget(title_block)

    # The title block already flexes; a flexible spacer would steal half of
    # the row from it, so the title could shorten while empty space remained.
    # ``size_hint_x=0`` stops the stretch, and the explicit zero width keeps
    # the widget's default 100 px from becoming a fixed gutter.
    spacer = Widget(size_hint=(0, 1), width=0)
    bar.add_widget(spacer)

    action_row = _ActionRow()
    for action in actions or []:
        action_row.add_widget(action)
    bar.add_widget(action_row)

    def apply_meta(*_args):
        """Show/hide the inline meta line without changing baselines."""
        has_meta = bool(str(meta_label.text or '').strip())
        meta_label.opacity = 1.0 if has_meta else 0.0
        meta_label.height = dp(_PAGEBAR_CONTENT_H) if has_meta else 0.0
        text = str(meta_label.text or '').strip()
        meta_label.width = (dp(min(300, max(120, len(text) * 7.2)))
                            if has_meta else 0.0)
        title_block.height = dp(_PAGEBAR_CONTENT_H)
        title_block.do_layout()

    def set_meta(text):
        """Replace the meta line; ``''`` collapses it and centres the title."""
        meta_label.text = str(text or '')

    meta_label.bind(text=apply_meta)

    bar.kicker_label = kicker_label
    bar.title_block = title_block
    bar.title_label = title_label
    bar.meta_label = meta_label
    bar.spacer = spacer
    bar.actions = action_row
    bar.set_meta = set_meta
    apply_meta()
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
    """A 32 dp section header: 28 dp index, flexible title, right meta.

    The meta cell hugs short text but is capped at 35% of the row and
    ``_SECTION_META_MAX_W`` dp; longer meta ellipsizes from the right there,
    so the flexible title always keeps the rest of the width.
    """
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
    meta_label = _BoundedText(
        meta,
        font_name=ui_v2.FONT_BODY,
        font_size=ui_v2.fs_panel(12),
        color=ui_v2.INK_3,
        max_fraction=_SECTION_META_FRACTION,
        max_width=dp(_SECTION_META_MAX_W),
        height=_SECTION_H,
    )
    row.add_widget(index_label)
    row.add_widget(title_label)
    row.add_widget(meta_label)
    row.bind(width=meta_label.fit_to_parent)
    meta_label.fit_width(row.width)
    row.index_label = index_label
    row.title_label = title_label
    row.meta_label = meta_label
    return row


def vertical_center(widget: Widget, parent_height: float | Widget) -> None:
    """Centre a fixed-height child on its parent's midline.

    ``parent_height`` is the parent's height as a number or the parent widget
    itself.  The ``pos_hint`` keeps the choice stable across later layouts; the
    explicit ``y`` makes it correct immediately, before the parent lays out
    again.

    The immediate ``y`` math corrects for the parent's current origin when
    available; ``pos_hint['center_y'] = 0.5`` keeps the choice stable across
    later layouts.  Flexible-height children are left to the parent's layout.
    """
    hint = dict(widget.pos_hint or {})
    hint['center_y'] = 0.5
    widget.pos_hint = hint
    if widget.size_hint_y is None:
        parent = widget.parent
        if isinstance(parent_height, Widget):
            parent = parent_height
            parent_height = parent_height.height
        parent_y = parent.y if parent is not None else 0.0
        widget.y = parent_y + (float(parent_height) - widget.height) / 2.0
