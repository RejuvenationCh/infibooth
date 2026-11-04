# test/test_ui_layout_geometry.py
import os

import pytest
from kivy.metrics import dp

pytestmark = pytest.mark.skipif(
    os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
    reason='opt-in native layout checks',
)

@pytest.fixture
def panel_app(tmp_path):
    from test_operator_views_kivy import FakeOperatorApp, make_history
    events, sessions, _, _ = make_history(tmp_path, session_count=2)
    return FakeOperatorApp(tmp_path, events, sessions)


def layout(widget, points):
    """Settle a widget at an operator window size, mirroring the panel tests."""
    from kivy.base import EventLoop
    from kivy.clock import Clock
    from kivy.metrics import dp
    EventLoop.ensure_window()
    widget.pos = (dp(8), dp(8))
    widget.size = (dp(points[0] - 16), dp(points[1] - 70))
    for _ in range(8):
        Clock.tick()
    return widget

def test_page_bar_puts_every_item_on_one_center_line():
    from kivy.clock import Clock
    from kivy.metrics import dp
    from kivy.uix.button import Button
    from libs.ui_layout import PAGEBAR_H, page_bar
    bar = page_bar(kicker='ARCHIVE', title='Sessions', meta='All events',
                   actions=[Button(text='REFRESH', size_hint=(None, None),
                                   size=(dp(104), dp(34)))])
    bar.size = (dp(1280), dp(PAGEBAR_H))
    for _ in range(4):
        Clock.tick()
    children = [c for c in bar.children if c.size_hint_y is None]
    assert children
    assert all(abs(c.center_y - bar.center_y) <= 1 for c in children)
    assert bar.height == pytest.approx(dp(PAGEBAR_H))


def test_shared_heights_match_the_operator_scale():
    from libs.ui_layout import (CONTROL_H, HEADER_COMPACT_H, HEADER_H,
                                LABEL_COL, PAGEBAR_H, TOOLBAR_H)
    assert (PAGEBAR_H, TOOLBAR_H, CONTROL_H, HEADER_H, HEADER_COMPACT_H,
            LABEL_COL) == (56, 40, 34, 52, 44, 88)


def test_field_row_keeps_label_and_flex_control_on_one_center_line():
    from kivy.clock import Clock
    from kivy.uix.label import Label
    from libs.ui_layout import CONTROL_H, LABEL_COL, field_row
    row = field_row('Event', Label(text='All events'))
    row.size = (dp(480), dp(CONTROL_H))
    for _ in range(4):
        Clock.tick()
    assert row.height == pytest.approx(dp(CONTROL_H))
    assert row.label_widget.width == pytest.approx(dp(LABEL_COL))
    assert row.control.width > 0
    assert abs(row.label_widget.center_y - row.center_y) <= 1
    assert abs(row.control.center_y - row.center_y) <= 1


def test_section_row_right_aligns_meta_and_keeps_title_flexible():
    from kivy.clock import Clock
    from libs.ui_layout import section_row
    row = section_row('01', 'The docket', '3 fields')
    row.size = (dp(600), dp(32))
    for _ in range(4):
        Clock.tick()
    assert row.index_label.width == pytest.approx(dp(28))
    assert row.title_label.width > 0
    assert row.meta_label.right == pytest.approx(row.right, abs=1)
    for child in (row.index_label, row.title_label, row.meta_label):
        assert abs(child.center_y - row.center_y) <= 1


def test_vertical_center_puts_a_fixed_height_child_on_the_parent_center():
    from kivy.uix.label import Label
    from libs.ui_layout import vertical_center
    child = Label(text='READY', size_hint=(None, None), size=(dp(80), dp(24)))
    vertical_center(child, dp(56))
    assert child.y == pytest.approx((dp(56) - dp(24)) / 2.0)
    assert child.pos_hint.get('center_y') == 0.5


def test_page_bar_stacks_title_above_meta_on_the_center_line():
    from kivy.clock import Clock
    from libs.ui_layout import PAGEBAR_H, page_bar
    bar = page_bar(kicker='ARCHIVE', title='Sessions', meta='All events')
    bar.size = (dp(1280), dp(PAGEBAR_H))
    for _ in range(4):
        Clock.tick()
    assert bar.title_label.top >= bar.meta_label.top
    assert abs(bar.title_block.center_y - bar.center_y) <= 1
    assert abs(bar.kicker_label.center_y - bar.center_y) <= 1
    assert abs(bar.actions.center_y - bar.center_y) <= 1
