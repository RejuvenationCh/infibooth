"""Operator layout behavior at the supported desktop sizes."""
import os

import pytest

from test_operator_workspace_regressions import workspace  # noqa: F401

pytestmark = pytest.mark.skipif(
    os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
    reason='opt-in real Kivy widgets',
)


def test_capture_uses_the_same_header_as_the_editors(workspace):
    from libs.operator_header import OperatorHeader
    _, _, screen = workspace
    assert isinstance(screen._header, OperatorHeader)


def test_shared_header_refreshes_camera_status_without_navigation(workspace):
    app, _, screen = workspace
    app.get_camera_status = lambda: {'available': True, 'model': 'Newly connected Sony'}
    screen._header._tick()
    assert screen.camera_badge.text == 'Newly connected Sony'


@pytest.mark.parametrize('points', [(1280, 800), (1024, 700)])
def test_capture_gives_preview_space_and_keeps_actions_inside_window(workspace, points):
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
    assert view.preview_area.height >= dp(300)
    assert view.thumbs_scroll.height <= dp(110)
    assert view.primary_button.y >= screen.status_label.top
    assert view.cancel_button.y >= screen.status_label.top
    assert view.primary_button.right <= screen.width


def test_many_photos_scroll_horizontally_without_shrinking_thumbnails(workspace):
    from kivy.clock import Clock
    from kivy.metrics import dp
    _, _, screen = workspace
    view = screen._capture_view
    # Keep the synthetic 8-photo state from being replaced by fixture polling.
    view._clock.cancel()
    view._sync_tiles(8, [False] * 8, [], None)
    for _ in range(4):
        Clock.tick()
    assert view.thumbs_scroll.do_scroll_x
    assert not view.thumbs_scroll.do_scroll_y
    assert len(view.thumb_tiles) == 8
    assert all(dp(110) <= tile.width <= dp(160) for tile in view.thumb_tiles)
    assert view.thumbs_grid.width > view.thumbs_scroll.width


def test_proof_selection_uses_the_actual_strip_aspect_ratio(workspace):
    from kivy.graphics.texture import Texture
    _, _, screen = workspace
    view = screen._capture_view
    view.proof_image.texture = Texture.create(size=(600, 1800))
    view._layout_proof()
    assert view.proof_image.width / view.proof_image.height == pytest.approx(1 / 3)
    assert view.proof_overlay.size == view.proof_image.size
