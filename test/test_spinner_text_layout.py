"""Verify glyph positions, beyond equal-sized field boxes."""
import os
import pytest
from test_operator_workspace_regressions import workspace  # noqa: F401

pytestmark = pytest.mark.skipif(
    os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1', reason='native text layout')


def assert_centered_glyphs(field):
    from kivy.metrics import dp
    field.texture_update()
    field._label.render(real=True)
    lines = field._label._cached_lines
    assert len(lines) == 1
    line = lines[0]
    assert line.y >= dp(4)
    assert line.y + line.h <= field.height - dp(4)
    assert abs(line.y + line.h / 2 - field.height / 2) <= dp(1)
    assert line.x >= dp(8)
    assert line.x + line.w <= field.width - dp(8)


def test_styled_spinner_centers_real_glyphs_after_resize_and_text_change():
    from kivy.metrics import dp
    from kivy.uix.spinner import Spinner
    from libs.ui_v2 import style_spinner
    field = style_spinner(Spinner(text='Halloween 2026 - Twisted Grin'), height=34)
    for width, text in ((320, field.text), (180, 'A long event and frame name ' * 6),
                        (400, 'One photo at a time')):
        field.width = dp(width)
        field.text = text
        assert_centered_glyphs(field)


@pytest.mark.parametrize('points', [(1024, 700), (1280, 800)])
def test_capture_glyphs_stay_inside_fields_at_both_window_sizes(workspace, points):
    from kivy.clock import Clock
    from kivy.metrics import dp
    app, _, screen = workspace
    size = tuple(dp(value) for value in points)
    app.sm.size = size
    screen.size = size
    screen._on_window_resize(None, size)
    for _ in range(8):
        Clock.tick()
    view = screen._capture_view
    for caption, field in view.job_field_rows:
        assert field.top <= caption.y
        assert field.width >= dp(200)
        assert_centered_glyphs(field)


@pytest.mark.parametrize('panel_name, field_name', [
    ('SessionsView', 'event_filter'), ('CameraView', 'backend_spinner')])
def test_panel_dropdown_glyphs_use_the_same_alignment(tmp_path, panel_name, field_name):
    from test_operator_views_kivy import FakeOperatorApp
    from test_operator_panel_layout import layout
    from libs import operator_views
    view = layout(getattr(operator_views, panel_name)(FakeOperatorApp(tmp_path)), (1024, 700))
    try:
        if panel_name == 'CameraView':
            view.toggle_advanced()
            layout(view, (1024, 700))
        assert_centered_glyphs(getattr(view, field_name))
    finally:
        view.clear_widgets()


def test_editor_source_dropdown_glyphs_use_the_same_alignment(monkeypatch):
    from test_layout_editor_kivy import FakeApp, _readonly_tmp, _screen_with_photo
    root, templates = _readonly_tmp(monkeypatch)
    screen = _screen_with_photo(FakeApp(root, templates), templates)
    try:
        screen.source_spinner.width = 240
        assert_centered_glyphs(screen.source_spinner)
    finally:
        screen.on_exit()


@pytest.mark.parametrize('points', [(1024, 700), (1280, 800)])
def test_capture_dividers_do_not_paint_over_panel_backgrounds(workspace, points):
    from kivy.clock import Clock
    from kivy.metrics import dp
    app, _, screen = workspace
    size = tuple(dp(value) for value in points)
    app.sm.size = size
    screen.size = size
    screen._on_window_resize(None, size)
    for _ in range(8):
        Clock.tick()
    view = screen._capture_view
    assert view._job_rule.size[0] == view._job_bg.size[0]
    assert view._session_rule.size[0] == view._session_bg.size[0]
    assert 0 < view._job_rule.size[1] <= dp(2)
    assert 0 < view._session_rule.size[1] <= dp(2)
