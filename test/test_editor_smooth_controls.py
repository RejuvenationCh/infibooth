"""Opt-in real-window checks for layer row drags and desktop editor keys."""
import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
    reason='opt-in native editor control checks',
)


@pytest.fixture
def editor(monkeypatch):
    from test_layout_editor_kivy import (
        FakeApp, _readonly_tmp, _make_multi_layer_editor, _kivy,
        _layout_layer_panel,
    )
    from kivy.clock import Clock
    from kivy.uix.screenmanager import NoTransition, ScreenManager
    root, templates = _readonly_tmp(monkeypatch)
    app = FakeApp(root, templates)
    screen = _make_multi_layer_editor(app, templates)
    manager = ScreenManager(transition=NoTransition())
    manager.add_widget(screen)
    manager.current = screen.name
    app.sm = manager
    window = _kivy()['Window']
    window.add_widget(manager)
    for _ in range(3):
        Clock.tick()
    screen._force_layout()
    _layout_layer_panel(screen)
    yield screen
    screen.on_exit()
    window.remove_widget(manager)
    window.unbind(size=screen._window_size_handler,
                  on_key_down=screen._key_down_handler,
                  on_key_up=screen._key_up_handler)
    if hasattr(screen, '_window_focus_handler'):
        window.unbind(focus=screen._window_focus_handler)


def _center(widget):
    return widget.to_window(widget.center_x, widget.center_y)


def _click(widget):
    from kivy.tests.common import UnitTestTouch
    touch = UnitTestTouch(*_center(widget))
    touch.button = 'left'
    touch.touch_down()
    touch.touch_up()


@pytest.mark.parametrize('to_front', [True, False])
@pytest.mark.parametrize('control', ['name_button', 'drag_handle'])
def test_whole_name_drag_uses_window_grab_feedback_and_one_undo(
        editor, to_front, control):
    from kivy.tests.common import UnitTestTouch
    from test_layout_editor_kivy import _layout_layer_panel
    before = [layer.id for layer in editor.model.layers]
    rows = editor.layer_panel.display_rows()
    source = rows[-1] if to_front else rows[0]
    start = _center(getattr(source, control))
    target = rows[0] if to_front else rows[-1]
    drop_x, drop_y = target.to_window(
        target.center_x, target.top - 2 if to_front else target.y + 2)
    touch = UnitTestTouch(*start)
    touch.button = 'left'
    try:
        touch.touch_down()
        assert any(ref() is source for ref in touch.grab_list)
        assert editor.layer_panel._drag_layer_id is None
        touch.touch_move(start[0] + 2, start[1] + 2)
        assert editor.layer_panel._drag_layer_id is None
        touch.touch_move(drop_x, drop_y)
        assert editor.layer_panel._drag_layer_id == source.layer_id
        assert source.drag_active
        assert len(editor.layer_panel._drop_line.points) == 4
    finally:
        touch.touch_up()
    expected = before[1:] + before[:1] if to_front else before[-1:] + before[:-1]
    assert [layer.id for layer in editor.model.layers] == expected
    assert editor.layer_panel._drag_layer_id is None
    assert not editor.layer_name_input.focus
    editor.on_undo()
    assert [layer.id for layer in editor.model.layers] == before
    _layout_layer_panel(editor)


def test_name_click_selects_and_double_click_renames_after_row_rebuild(editor):
    from test_layout_editor_kivy import _layout_layer_panel
    layer_id = editor.model.layers[0].id
    row = editor.layer_panel.rows_for_layer(layer_id)[0]
    _click(row.name_button)
    assert editor.model.selected_ids == [layer_id]
    assert not editor.layer_name_input.focus
    _layout_layer_panel(editor)
    row = editor.layer_panel.rows_for_layer(layer_id)[0]
    _click(row.name_button)
    assert editor.layer_name_input.focus
    assert editor.layer_name_input.text == editor.model.get_layer(layer_id).name


def test_visibility_and_lock_clicks_keep_their_actions(editor):
    from test_layout_editor_kivy import _layout_layer_panel
    layer_id = editor.model.layers[0].id
    before = [layer.id for layer in editor.model.layers]
    row = editor.layer_panel.rows_for_layer(layer_id)[0]
    _click(row.visibility_button)
    assert not editor.model.get_layer(layer_id).visible
    _layout_layer_panel(editor)
    row = editor.layer_panel.rows_for_layer(layer_id)[0]
    _click(row.lock_button)
    assert editor.model.get_layer(layer_id).locked
    assert [layer.id for layer in editor.model.layers] == before
    assert editor.layer_panel._drag_layer_id is None


def test_space_pan_modifier_clears_on_input_focus_window_blur_and_exit(editor):
    from test_layout_editor_kivy import _press, _kivy
    assert _press(editor, 32, ' ')
    assert editor.space_pressed
    editor._on_key_up(None, 32)
    assert not editor.space_pressed
    _press(editor, 32, ' ')
    editor.layer_name_input.focus = True
    assert not editor.space_pressed
    assert _press(editor, 32, ' ') is False
    editor.layer_name_input.focus = False
    _press(editor, 32, ' ')
    _kivy()['Window'].dispatch('on_key_down', 304, 0, '', [])
    editor._on_window_focus(None, False)
    assert not editor.space_pressed
    assert not editor.shift_pressed
    _press(editor, 32, ' ')
    editor.on_exit()
    assert not editor.space_pressed


def test_command_zero_fits_and_one_restores_actual_size(editor):
    from test_layout_editor_kivy import _press
    canvas = editor.canvas_widget
    canvas.zoom_by(2)
    assert _press(editor, 48, '0', ['meta'])
    fit_scale = canvas.transform.scale
    assert _press(editor, 49, '1', ['meta'])
    assert canvas.transform.scale == pytest.approx(1)
    assert canvas.transform.scale != fit_scale
    editor.layer_name_input.focus = True
    assert _press(editor, 48, '0', ['meta']) is False
    assert canvas.transform.scale == pytest.approx(1)
