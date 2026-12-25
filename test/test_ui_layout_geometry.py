# test/test_ui_layout_geometry.py
import os

import pytest
from kivy.metrics import dp

from test_operator_workspace_regressions import workspace  # noqa: F401 (pytest fixture)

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


@pytest.fixture
def editor_screen(monkeypatch):
    from test_layout_editor_kivy import (
        FakeApp, _attach_editor, _detach_editor, _make_editor, _readonly_tmp)
    root, templates = _readonly_tmp(monkeypatch)
    screen = _attach_editor(_make_editor(FakeApp(root, templates), templates))
    yield screen
    _detach_editor(screen)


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


@pytest.mark.parametrize('view_name', ['SessionsView', 'CameraView'])
def test_page_bar_height_and_action_alignment(panel_app, view_name):
    from kivy.clock import Clock
    from libs.operator_views import CameraView, SessionsView
    from libs.ui_layout import PAGEBAR_H
    view = layout((SessionsView if view_name == 'SessionsView' else CameraView)(panel_app),
                  (1280, 800))
    Clock.tick()
    assert view.pagebar.height == pytest.approx(dp(PAGEBAR_H))
    assert abs(view.pagebar_title.center_y - view.pagebar.center_y) <= 1
    assert abs(view.pagebar_actions.center_y - view.pagebar.center_y) <= 1


def test_sessions_filter_and_inspector_labels_share_baselines(panel_app):
    from kivy.clock import Clock
    from libs.operator_views import SessionsView
    view = layout(SessionsView(panel_app), (1280, 800))
    Clock.tick()
    assert abs(view.event_label.center_y - view.event_filter.center_y) <= 1
    assert view.preview.header_row.height == 0
    assert view.preview.top <= view.inspector_date.y
    assert abs(view.inspector_id_label.center_y - view.inspector_id_value.center_y) <= 1


def test_camera_form_rows_align_label_and_control(panel_app):
    from kivy.clock import Clock
    from libs.operator_views import CameraView
    view = layout(CameraView(panel_app), (1280, 800))
    Clock.tick()
    for label, control in view.form_rows:
        assert abs(label.center_y - control.center_y) <= 1
        assert control.height == pytest.approx(dp(34))


def test_editor_has_one_document_title_and_one_action_row(editor_screen):
    from kivy.metrics import dp
    labels = [w.text for w in editor_screen.walk()
              if getattr(w, 'text', '').lower() == 'frames']
    assert len(labels) == 1
    assert editor_screen.pagebar.height == pytest.approx(dp(48))
    assert editor_screen.toolbar.height == pytest.approx(dp(40))
    assert editor_screen.save_use_button.parent is editor_screen.pagebar
    assert editor_screen.global_header.active == 'frames'
    assert set(editor_screen.global_header.nav_buttons) == {
        'capture', 'frames', 'events', 'sessions', 'camera'}



@pytest.fixture
def event_screen(tmp_path):
    from test_event_editor_model import make_event_screen
    screen, _store, _event, _templates = make_event_screen(tmp_path)
    screen.size = (1280, 800)
    return screen


def test_event_toolbar_and_project_cards_share_control_heights(event_screen):
    from kivy.clock import Clock
    screen = event_screen
    for _ in range(6):
        Clock.tick()
    assert screen.event_pagebar.height == pytest.approx(dp(56))
    assert screen.project_cards
    assert all(card.height == pytest.approx(dp(76))
               for card in screen.project_cards)
    assert abs(screen.save_button.center_y
               - screen.launch_button.center_y) <= 1


def test_capture_job_strip_has_equal_columns_and_aligned_labels(workspace):
    from kivy.clock import Clock
    _app, _clock, screen = workspace
    screen.size = (dp(1024), dp(700))
    for _ in range(5):
        Clock.tick()
    view = screen._capture_view
    assert len(view.job_columns) == 3
    widths = [col.width for col in view.job_columns]
    assert max(widths) - min(widths) <= 1
    captions = [caption for caption, _field in view.job_field_rows]
    fields = [field for _caption, field in view.job_field_rows]
    assert len({round(caption.y, 1) for caption in captions}) == 1
    assert len({round(field.y, 1) for field in fields}) == 1
    assert all(caption.y >= field.top - 1 for caption, field in view.job_field_rows)
    assert abs(view.count_big.center_y - view.count_meta.center_y) <= 1
    assert view.primary_button.width >= 280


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


def test_section_meta_keeps_short_text_and_ellipsizes_long_text():
    from kivy.clock import Clock
    from libs.ui_layout import section_row
    short = section_row('02', 'Timing', 'Guest-facing')
    short.size = (dp(600), dp(32))
    long = section_row('02', 'Timing', 'meta ' * 30)
    long.size = (dp(600), dp(32))
    for _ in range(4):
        Clock.tick()
    assert not short.meta_label._label.is_shortened
    assert long.meta_label.width <= dp(600) * 0.35 + 2
    assert long.meta_label.right == pytest.approx(long.right, abs=1)


def test_vertical_center_puts_a_fixed_height_child_on_the_parent_center():
    from kivy.uix.label import Label
    from libs.ui_layout import vertical_center
    child = Label(text='READY', size_hint=(None, None), size=(dp(80), dp(24)))
    vertical_center(child, dp(56))
    assert child.y == pytest.approx((dp(56) - dp(24)) / 2.0)
    assert child.pos_hint.get('center_y') == 0.5


def test_page_bar_keeps_title_and_meta_on_one_center_line():
    from kivy.clock import Clock
    from libs.ui_layout import PAGEBAR_H, page_bar
    bar = page_bar(kicker='ARCHIVE', title='Sessions', meta='All events')
    bar.size = (dp(1280), dp(PAGEBAR_H))
    for _ in range(4):
        Clock.tick()
    assert abs(bar.title_label.center_y - bar.meta_label.center_y) <= 1
    assert abs(bar.title_block.center_y - bar.center_y) <= 1
    assert abs(bar.kicker_label.center_y - bar.center_y) <= 1
    assert abs(bar.actions.center_y - bar.center_y) <= 1


def test_section_row_bounds_long_meta_and_keeps_title_width():
    from kivy.clock import Clock
    from libs.ui_layout import section_row
    row = section_row('01', 'The docket',
                      'a very long annotation that keeps going ' * 8)
    row.size = (dp(600), dp(32))
    for _ in range(4):
        Clock.tick()
    assert row.meta_label.width <= row.width * 0.35 + 1
    assert row.meta_label.width <= dp(240) + 1
    assert row.meta_label.text_size[0] == pytest.approx(row.meta_label.width)
    assert row.meta_label.shorten is True
    assert row.meta_label.shorten_from == 'right'
    assert row.meta_label.right <= row.right + 1
    assert row.title_label.width >= row.width * 0.4
    assert row.meta_label.is_shortened


def test_page_bar_empty_meta_is_dynamic_and_title_stays_centered():
    from kivy.clock import Clock
    from libs.ui_layout import PAGEBAR_H, page_bar
    bar = page_bar(kicker='ARCHIVE', title='Sessions')
    bar.size = (dp(1280), dp(PAGEBAR_H))
    for _ in range(4):
        Clock.tick()
    assert bar.meta_label.text == ''
    assert bar.meta_label.height == 0
    assert bar.meta_label.opacity == 0
    assert bar.title_block.height == pytest.approx(dp(44))
    assert abs(bar.title_block.center_y - bar.center_y) <= 1
    assert abs(bar.title_label.center_y - bar.center_y) <= 1

    bar.set_meta('All events')
    assert bar.title_block.height == pytest.approx(dp(44))
    for _ in range(4):
        Clock.tick()
    assert bar.meta_label.height == pytest.approx(dp(44))
    assert bar.meta_label.opacity == 1
    assert abs(bar.title_label.center_y - bar.meta_label.center_y) <= 1
    assert abs(bar.title_block.center_y - bar.center_y) <= 1

    bar.set_meta('')
    assert bar.title_block.height == pytest.approx(dp(44))
    for _ in range(4):
        Clock.tick()
    assert bar.meta_label.height == 0
    assert bar.meta_label.opacity == 0
    assert abs(bar.title_label.center_y - bar.center_y) <= 1

    # Assigning the label directly must restore the block through the binding.
    bar.meta_label.text = 'Direct assignment'
    for _ in range(4):
        Clock.tick()
    assert bar.title_block.height == pytest.approx(dp(44))
    assert bar.meta_label.height == pytest.approx(dp(44))
    assert bar.meta_label.opacity == 1


def test_page_bar_title_uses_free_width_before_shortening():
    from kivy.clock import Clock
    from libs.ui_layout import PAGEBAR_H, page_bar
    bar = page_bar(
        kicker='ARCHIVE',
        title='Sessions for every single event in the archive, exported '
              'and audited ' * 4)
    bar.size = (dp(1280), dp(PAGEBAR_H))
    for _ in range(4):
        Clock.tick()
    assert bar.spacer.size_hint_x == 0
    assert bar.spacer.width == 0
    assert bar.title_label.width >= dp(1000)
    natural_width = bar.title_label._label.get_extents(bar.title_label.text)[0]
    assert natural_width > bar.title_label.width


def test_action_row_forces_fixed_width_children():
    from kivy.metrics import dp
    from kivy.uix.button import Button
    from kivy.uix.label import Label
    from libs.ui_layout import CONTROL_H, _ActionRow
    row = _ActionRow()
    wide = Button(text='WIDE', size_hint=(1, 1),
                  size=(dp(80), dp(CONTROL_H)))
    tall = Label(text='TALL', size_hint=(1, 1),
                 size=(dp(50), dp(CONTROL_H)))
    row.add_widget(wide)
    row.add_widget(tall)
    assert wide.size_hint_x is None
    assert tall.size_hint_x is None
    assert wide.size_hint_y is None
    assert tall.size_hint_y is None
    assert row.height == pytest.approx(dp(CONTROL_H))
    assert row.width == pytest.approx(
        sum(child.width for child in row.children) + row.spacing)


def test_vertical_center_accepts_the_parent_widget():
    from kivy.uix.label import Label
    from libs.ui_layout import vertical_center
    parent = Label(size=(dp(200), dp(56)), size_hint=(None, None))
    child = Label(text='READY', size_hint=(None, None), size=(dp(80), dp(24)))
    vertical_center(child, parent)
    assert child.y == pytest.approx((parent.height - child.height) / 2.0)
    assert child.pos_hint.get('center_y') == 0.5
