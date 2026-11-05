"""Opt-in mouse regression using Window/EventLoop's real grab dispatch path."""
import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
    reason='opt-in native mouse dispatch checks',
)


@pytest.fixture
def window_editor(monkeypatch):
    from test_layout_editor_kivy import (
        FakeApp, _readonly_tmp, _screen_with_photo, _kivy,
    )
    from kivy.clock import Clock
    from kivy.uix.screenmanager import NoTransition, ScreenManager
    root, templates = _readonly_tmp(monkeypatch)
    app = FakeApp(root, templates)
    screen = _screen_with_photo(app, templates)
    screen.snap_enabled = False
    photo_id = screen.model.selected_ids[0]
    screen.model.set_layer_geometry(photo_id, x=120, y=360, width=180, height=540)
    screen._refresh_all()
    manager = ScreenManager(transition=NoTransition())
    manager.add_widget(screen)
    manager.current = screen.name
    app.sm = manager
    window = _kivy()['Window']
    window.add_widget(manager)
    for _ in range(3):
        Clock.tick()
    screen._force_layout()
    screen.clear_layer_selection()
    yield screen, photo_id
    screen.on_exit()
    window.remove_widget(manager)
    window.unbind(size=screen._window_size_handler,
                  on_key_down=screen._key_down_handler,
                  on_key_up=screen._key_up_handler)


def test_window_mouse_drag_moves_slot_and_commits_one_undo(window_editor):
    from kivy.tests.common import UnitTestTouch
    screen, photo_id = window_editor
    canvas = screen.canvas_widget
    layer = screen.model.get_layer(photo_id)
    before = (layer.x, layer.y)
    local = canvas.transform.doc_to_view(layer.x + layer.width / 2,
                                         layer.y + layer.height / 2)
    start = canvas.to_window(*local, initial=False)
    scale = canvas.transform.scale
    touch = UnitTestTouch(*start)
    touch.button = 'left'
    try:
        touch.touch_down()
        assert screen.model.selected_ids == [photo_id]
        assert any(ref() is canvas for ref in touch.grab_list)
        assert canvas._drag['mode'] == 'move'
        touch.touch_move(start[0] + 12, start[1] - 9)
        moved = screen.model.get_layer(photo_id)
        assert moved.x == round(before[0] + 12 / scale)
        assert moved.y == round(before[1] + 9 / scale)
    finally:
        touch.touch_up()
    assert canvas._drag is None
    assert not any(ref() is canvas for ref in touch.grab_list)
    screen.on_undo()
    restored = screen.model.get_layer(photo_id)
    assert (restored.x, restored.y) == before


@pytest.mark.parametrize('photo_selected', [False, True])
def test_slot_drags_through_locked_frame_artwork(
        window_editor, tmp_path, photo_selected):
    from PIL import Image, ImageDraw
    from kivy.tests.common import UnitTestTouch
    screen, photo_id = window_editor
    # A transparent frame is above the photos in the real renderer. Its whole
    # page-sized bounding box must not steal an editable slot drag.
    artwork = Image.new('RGBA', (60, 180), (0, 0, 0, 0))
    ImageDraw.Draw(artwork).rectangle((0, 0, 59, 179), outline=(255, 0, 0, 255), width=3)
    frame_path = tmp_path / 'frame.png'
    artwork.save(frame_path)
    frame_id = screen.model.import_image_layer(
        str(frame_path), x=0, y=0, width=600, height=1800, fit='stretch')
    screen.model.set_layer_locked(frame_id, True)
    screen._refresh_all()
    if photo_selected:
        screen.select_layer(photo_id)
    else:
        screen.clear_layer_selection()
    canvas = screen.canvas_widget
    layer = screen.model.get_layer(photo_id)
    before = (layer.x, layer.y)
    local = canvas.transform.doc_to_view(layer.x + layer.width / 2,
                                         layer.y + layer.height / 2)
    start = canvas.to_window(*local, initial=False)
    scale = canvas.transform.scale
    touch = UnitTestTouch(*start)
    touch.button = 'left'
    try:
        touch.touch_down()
        assert screen.model.selected_ids == [photo_id], (
            'locked frame bounding box stole the photo drag; '
            f'selected={screen.model.selected_ids}, artwork={frame_id}')
        touch.touch_move(start[0] + 12, start[1] - 9)
        moved = screen.model.get_layer(photo_id)
        assert moved.x == round(before[0] + 12 / scale)
        assert moved.y == round(before[1] + 9 / scale)
    finally:
        touch.touch_up()
    # Artwork stays selectable/unlockable through its visible layer-list controls.
    frame_row = next(row for row in screen.layer_panel.grid.children
                     if row.layer_id == frame_id)
    frame_row.name_button.dispatch('on_release')
    assert screen.model.selected_ids == [frame_id]
    frame_row = next(row for row in screen.layer_panel.grid.children
                     if row.layer_id == frame_id)
    frame_row.lock_button.dispatch('on_release')
    assert screen.model.get_layer(frame_id).locked is False
