"""Approved studio editor layout keeps editing actions usable in compact windows."""
import os

import pytest

from test_layout_editor_kivy import (
    FakeApp, _attach_editor, _detach_editor, _force_logical_size,
    _readonly_tmp, _screen_with_photo,
)

pytestmark = pytest.mark.skipif(
    os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
    reason='opt-in native studio editor checks',
)


@pytest.fixture
def editor(monkeypatch):
    root, templates = _readonly_tmp(monkeypatch)
    screen = _attach_editor(_screen_with_photo(FakeApp(root, templates), templates))
    yield screen
    _detach_editor(screen)


@pytest.mark.parametrize('size', [(1024, 700), (1280, 800)])
def test_studio_keeps_artboard_dominant_and_document_actions_together(editor, size):
    density = _force_logical_size(editor, *size)
    assert editor.canvas_pane.width > editor.left_pane.width
    assert editor.canvas_pane.width > editor.right_pane.width
    assert editor.pagebar.height / density <= 52
    assert editor.toolbar.parent is editor.pagebar
    for action in (editor.save_button, editor.save_copy_button, editor.save_use_button):
        assert abs(action.center_y - editor.toolbar.center_y) < density * 2
        assert action.right <= editor.pagebar.right + density


def test_compact_layer_row_keeps_visibility_and_lock_actions(editor):
    density = _force_logical_size(editor, 1024, 700)
    row = editor.layer_panel.display_rows()[0]
    layer_id = row.layer_id
    assert row.height / density <= 48
    assert row.orientation == 'horizontal'
    visible = editor.model.get_layer(layer_id).visible
    row.visibility_button.dispatch('on_release')
    assert editor.model.get_layer(layer_id).visible is not visible
    row = editor.layer_panel.rows_for_layer(layer_id)[0]
    row.lock_button.dispatch('on_release')
    assert editor.model.get_layer(layer_id).locked


def test_document_disclosure_retains_page_and_file_controls(editor):
    _force_logical_size(editor, 1024, 700)
    assert editor.left_header_scroll.height == 0


    editor.document_button.dispatch('on_release')
    editor._force_layout()
    assert editor.left_header_scroll.height > 0
    assert editor.name_input.parent is not None
    assert editor.page_width_input.parent is not None
    assert editor.page_height_input.parent is not None
    editor.document_button.dispatch('on_release')
    editor._force_layout()
    assert editor.left_header_scroll.height == 0


def test_toolbar_text_keeps_its_readable_logical_size(editor):
    from kivy.metrics import sp
    for button in (editor.save_button, editor.save_copy_button, editor.save_use_button):
        assert button.font_size >= sp(12)


@pytest.mark.parametrize('size', [(1024, 700), (1280, 800)])
def test_expanded_document_rows_keep_controls_inside_their_viewports(editor, size):
    from kivy.clock import Clock
    from kivy.uix.boxlayout import BoxLayout

    _force_logical_size(editor, *size)
    editor.document_button.dispatch('on_release')
    _force_logical_size(editor, *size)
    for _ in range(5):
        Clock.tick()
    assert editor.status_label.parent is editor.root_layout
    for content in (editor.left_header_content, editor.left_footer_content):
        for row in content.walk(restrict=True):
            if isinstance(row, BoxLayout) and row.orientation == 'horizontal':
                for control in row.children:
                    assert control.x >= row.x - 1
                    assert control.right <= row.right + 1, getattr(control, 'text', '')
