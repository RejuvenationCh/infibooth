"""Opt-in real-widget checks for a canvas inside an offset editor pane.

No cameras or user artwork: all documents and recovery data are disposable.
"""
import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
    reason='opt-in native editor coordinate checks',
)


@pytest.fixture
def editor(monkeypatch):
    from test_layout_editor_kivy import (
        FakeApp, _readonly_tmp, _screen_with_photo,
    )
    root, templates = _readonly_tmp(monkeypatch)
    screen = _screen_with_photo(FakeApp(root, templates), templates)
    screen.snap_enabled = False
    photo_id = screen.model.selected_ids[0]
    screen.model.set_layer_geometry(photo_id, x=120, y=360, width=180, height=540)
    screen._refresh_all()
    yield screen, photo_id
    screen.on_exit()


def _layout(screen, width=1280, height=800):
    from test_layout_editor_kivy import _force_logical_size
    _force_logical_size(screen, width, height)
    assert screen.canvas_wrapper.x > 0
    assert screen.canvas_wrapper.y > 0


def _touch(x, y, button='left'):
    from kivy.core.window import Window
    from kivy.tests.common import UnitTestTouch
    touch = UnitTestTouch(x, y)
    touch.scale_for_screen(Window.width, Window.height)
    touch.button = button
    return touch


def _point(canvas, doc_x, doc_y):
    # The ordinary FloatLayout parent uses window coordinates. Add the pane's
    # position independently of EditorCanvas's own conversion methods.
    x, y = canvas.transform.doc_to_view(doc_x, doc_y)
    return canvas.parent.x + x, canvas.parent.y + y


def _drag(screen, start, end, button='left'):
    canvas = screen.canvas_widget
    touch = _touch(*start, button=button)
    assert screen.canvas_wrapper.dispatch('on_touch_down', touch)
    # A grabbed Kivy touch is delivered in the widget's parent coordinates.
    touch.grab_current = canvas
    touch.x, touch.y = end
    assert canvas.dispatch('on_touch_move', touch)
    assert canvas.dispatch('on_touch_up', touch)


@pytest.mark.parametrize('size', [(1024, 700), (1280, 800)])
def test_rendered_preview_stays_in_nonzero_origin_centre_pane(editor, size):
    screen, _ = editor
    _layout(screen, *size)
    canvas = screen.canvas_widget
    preview = canvas.preview
    left, bottom = preview.to_window(*preview.pos)
    right, top = preview.to_window(preview.right, preview.top)
    pane = screen.canvas_wrapper
    assert left >= pane.x
    assert bottom >= pane.y
    assert right <= pane.right
    assert top <= pane.top
    # Centring must include the pane's offset, not just its local fit rectangle.
    assert (left + right) / 2 == pytest.approx(pane.center_x)
    assert (bottom + top) / 2 == pytest.approx(pane.center_y)


def test_parent_touch_selects_and_moves_layer_after_reentry_and_resize(editor):
    screen, photo_id = editor
    for size in [(1280, 800), (1024, 700)]:
        screen.on_exit()
        screen.on_entry()
        _layout(screen, *size)
        screen.clear_layer_selection()
        canvas = screen.canvas_widget
        layer = screen.model.get_layer(photo_id)
        before = (layer.x, layer.y)
        start = _point(canvas, layer.x + layer.width / 2,
                       layer.y + layer.height / 2)
        end = (start[0] + 12, start[1] - 9)
        scale = canvas.transform.scale
        _drag(screen, start, end)
        assert screen.model.selected_ids == [photo_id]
        moved = screen.model.get_layer(photo_id)
        assert moved.x == round(before[0] + 12 / scale)
        assert moved.y == round(before[1] + 9 / scale)


def test_offset_canvas_keeps_zoom_pan_resize_crop_and_overlay_transform(editor):
    from kivy.graphics import PopMatrix
    screen, photo_id = editor
    _layout(screen)
    canvas = screen.canvas_widget
    scale = canvas.transform.scale
    anchor = _point(canvas, 210, 630)
    assert screen.canvas_wrapper.dispatch('on_touch_down', _touch(*anchor, 'scrollup'))
    assert canvas.transform.scale == pytest.approx(scale * 1.12)
    assert _point(canvas, 210, 630) == pytest.approx(anchor)

    offset = canvas.transform.offset
    _drag(screen, anchor, (anchor[0] + 13, anchor[1] - 7), button='middle')
    assert canvas.transform.offset == pytest.approx((offset[0] + 13, offset[1] - 7))

    canvas._redraw_overlay()
    handle = next(item for item in canvas._handles if item[0] == 'e')
    start = (canvas.x + handle[1], canvas.y + handle[2])
    before = screen.model.get_layer(photo_id).width
    _drag(screen, start, (start[0] + 15, start[1]))
    assert screen.model.get_layer(photo_id).width == round(
        before + 15 / canvas.transform.scale)

    screen.crop_mode = True
    screen.model.set_photo_crop(photo_id, crop_x=0.5, crop_y=0.5, zoom=2)
    layer = screen.model.get_layer(photo_id)
    start = _point(canvas, layer.x + layer.width / 2, layer.y + layer.height / 2)
    crop_before = dict(layer.crop)
    _drag(screen, start, (start[0] + 11, start[1]))
    assert screen.model.get_layer(photo_id).crop != crop_before
    # Redrawing handles must not remove RelativeLayout's matrix restoration,
    # which otherwise displaces every widget drawn after the canvas.
    for _ in range(3):
        canvas._redraw_overlay()
        assert any(isinstance(item, PopMatrix) for item in canvas.canvas.after.children)
