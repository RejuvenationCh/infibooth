"""Isolated real-widget layout contracts for operator Sessions/Camera panels."""
import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
    reason='opt-in native operator panel layout checks',
)


@pytest.fixture
def panel_app(tmp_path):
    from test_operator_views_kivy import FakeOperatorApp, make_history
    events, sessions, _, _ = make_history(tmp_path, session_count=2)
    return FakeOperatorApp(tmp_path, events, sessions)


def layout(widget, points):
    from kivy.base import EventLoop
    from kivy.clock import Clock
    from kivy.metrics import dp
    EventLoop.ensure_window()
    widget.pos = (dp(8), dp(8))
    widget.size = (dp(points[0] - 16), dp(points[1] - 70))
    for _ in range(8):
        Clock.tick()
    return widget


def contains(parent, child, tolerance=1):
    return (child.x >= parent.x - tolerance and child.y >= parent.y - tolerance
            and child.right <= parent.right + tolerance
            and child.top <= parent.top + tolerance)


@pytest.mark.parametrize('points', [(1024, 700), (1280, 800)])
def test_camera_uses_fixed_operator_type_and_reclaims_hidden_advanced_space(panel_app, points):
    from kivy.clock import Clock
    from kivy.metrics import dp, sp
    from libs.operator_views import CameraView
    view = layout(CameraView(panel_app), points)
    try:
        assert view.selected_label.font_size == pytest.approx(sp(14))
        assert view.detail_label.font_size == pytest.approx(sp(12.5))
        assert view.advanced_panel.parent is None
        assert contains(view.normal_panel, view.selected_label)
        assert contains(view.normal_panel, view.detail_label)
        assert view.normal_panel.height == pytest.approx(view.normal_panel.minimum_height)
        original_height = view.body.height
        view.toggle_advanced()
        for _ in range(8):
            Clock.tick()
        assert view.advanced_panel.parent is view.body
        assert view.body.height > original_height
        assert dp(32) <= view.backend_spinner.height <= dp(36)
        assert dp(32) <= view.model_input.height <= dp(36)
        view.model_input.text = 'Sony ILCE-7M4'
        view.toggle_advanced()
        for _ in range(8):
            Clock.tick()
        assert view.advanced_panel.parent is None
        assert view.body.height == pytest.approx(original_height)
        assert view.model_input.text == 'Sony ILCE-7M4'
    finally:
        view.clear_widgets()


@pytest.mark.parametrize('points', [(1024, 700), (1280, 800)])
def test_long_camera_message_wraps_inside_scroll_content(panel_app, points):
    from libs.operator_views import CameraView
    panel_app.camera_status['model'] = 'A very long explicitly selected Sony camera model ' * 6
    panel_app.camera_status['message'] = '\n'.join(
        f'Camera unavailable: check USB connection {i} and reconnect.' for i in range(100))
    view = layout(CameraView(panel_app), points)
    try:
        assert view.detail_label.size_hint_y is None
        assert view.detail_label.text_size[1] is None
        assert contains(view.normal_panel, view.detail_label)
        assert view.body_scroll.do_scroll_y
        assert view.body.height > view.body_scroll.height
        assert view.selected_label.texture_size[1] <= view.selected_label.height
        assert view.detail_label.texture_size[1] <= view.detail_label.height
    finally:
        view.clear_widgets()


@pytest.mark.parametrize('points', [(1024, 700), (1280, 800)])
def test_session_rows_fill_viewport_and_long_details_are_scrollable(panel_app, points):
    from kivy.clock import Clock
    from kivy.metrics import dp, sp
    from libs.operator_views import SessionsView
    view = layout(SessionsView(panel_app), points)
    try:
        assert view.rows_grid.cols >= 2
        for row in view.rows_grid.children:
            assert row.width <= view.rows_grid.width / 2
            assert row.height == pytest.approx(dp(260))
            assert row.x >= view.rows_grid.x
            assert row.right <= view.rows_grid.right
            assert row.font_size >= sp(12)
        view.details_label.text = '\n'.join(f'Camera original {i}: preserved, available' for i in range(150))
        for _ in range(8):
            Clock.tick()
        assert view.details_label.text_size[1] is None
        assert view.details_label.height > view.details_scroll.height
        assert view.details_scroll.do_scroll_y
        assert view.details_label.font_size == pytest.approx(sp(12.5))
        assert contains(view.finder_button.parent, view.finder_button)
        assert contains(view.share_button.parent, view.share_button)
        assert view.finder_button.right <= view.share_button.x
    finally:
        view.clear_widgets()


@pytest.mark.parametrize('points', [(1024, 700), (1280, 800)])
def test_navigation_dialog_type_and_actions_stay_inside_card(panel_app, points):
    from kivy.metrics import dp, sp
    from libs.operator_views import NavigationGuardOverlay
    view = layout(NavigationGuardOverlay(
        {'message': 'Unfinished session. Preserve every original before leaving. ' * 40,
         'options': ('finish', 'cancel_session', 'stay')}, lambda _: None), points)
    try:
        panel = view.children[0]
        assert contains(view, panel)
        title = next(child for child in panel.children if getattr(child, 'text', '') == 'UNSAVED WORK')
        assert title.font_size == pytest.approx(sp(20))
        assert contains(panel, title)
        row = next(child for child in panel.children if len(child.children) == 3)
        assert all(contains(panel, button) for button in row.children)
        assert all(dp(32) <= button.height <= dp(36) for button in row.children)
        assert view.message_scroll.do_scroll_y
        assert view.message_label.height > view.message_scroll.height
    finally:
        view.clear_widgets()


def test_long_event_filter_keeps_selected_name_inside_control(panel_app, monkeypatch):
    from kivy.clock import Clock
    from libs.operator_views import SessionsView
    view = layout(SessionsView(panel_app), (1024, 700))
    name = 'A long event name for a fashion show with many participants ' * 8
    try:
        monkeypatch.setattr(view, '_event_options', lambda: ['All events', name])
        view.event_filter.text = name
        for _ in range(8):
            Clock.tick()
        assert view.event_filter.text == name
        assert view.event_filter.texture_size[0] <= view.event_filter.width
        assert view.event_filter.texture_size[1] <= view.event_filter.height
    finally:
        view.clear_widgets()
