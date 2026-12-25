"""Native artwork import and navigation safety (no physical camera)."""
import os
from types import SimpleNamespace

import pytest
from PIL import Image

from test_editor_mouse_dispatch import window_editor
from test_operator_workspace_regressions import workspace, _partial

pytestmark = pytest.mark.skipif(
    os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
    reason='opt-in native frame drop checks',
)


def test_window_file_drop_imports_unicode_path_and_keeps_photo(window_editor, tmp_path):
    from kivy.core.window import Window
    from photoboothapp import PhotoboothApp
    from libs import layout_document
    screen, photo_id = window_editor
    path = tmp_path / 'Frame café with spaces.png'
    Image.new('RGB', (1080, 1920), 'red').save(path)
    app = screen.app
    handler = lambda *args: PhotoboothApp._on_drop_file(app, *args)
    Window.bind(on_drop_file=handler)
    try:
        Window.dispatch('on_drop_file', os.fsencode(path), 100, 100)
    finally:
        Window.unbind(on_drop_file=handler)
    assert (screen.model.document.page.width, screen.model.document.page.height) == (1080, 1920)
    assert len(screen.model.document.layers) == 2
    assert screen.model.get_layer(photo_id).source == 0
    assert screen.page_width_input.text == '1080'
    assert screen.page_height_input.text == '1920'
    screen.flush_pending_edits()
    assert screen.model.document.page.width == 1080
    frame = screen.model.document.layers[0]
    assert frame.locked and frame.name == 'Frame artwork'
    assert layout_document.resolve_asset(screen.model.document, frame.asset) == path.read_bytes()
    screen.on_undo()
    assert len(screen.model.document.layers) == 1
    assert screen.model.document.page.width == 600


def test_bad_drop_reports_error_without_losing_work(window_editor, tmp_path):
    from photoboothapp import PhotoboothApp
    from libs import layout_document
    screen, _ = window_editor
    before = layout_document.to_storage(screen.model.document)
    path = tmp_path / 'broken.png'
    path.write_bytes(b'not a photo')
    PhotoboothApp._on_drop_file(screen.app, None, os.fsencode(path), 0, 0)
    assert layout_document.to_storage(screen.model.document) == before
    assert screen.status_label.text not in ('Ready', '')
    assert screen.status_label.color != screen.page_info_label.color


def test_empty_layout_frame_can_save_add_photo_and_replace(window_editor, tmp_path):
    screen, _ = window_editor
    screen._new_layout()
    path = tmp_path / 'frame.png'
    Image.new('RGB', (1080, 1920), 'red').save(path)
    assert screen.import_artwork_path(path, target='frame') is True
    assert screen.save_layout() is not None
    frame_id = screen.model.document.layers[0].id
    # Explicit layer-list selection must be safe too, not only import selection.
    screen.select_layer(frame_id)
    screen.on_add_photo()
    assert screen._primary_layer().type == 'photo'
    assert screen.import_artwork_path(path, target='frame') is True
    assert len(screen.model.document.layers) == 2
    assert screen.save_layout() is not None


def test_frame_import_button_and_guidance_are_reachable(window_editor):
    screen, _ = window_editor
    buttons = {getattr(widget, 'text', ''): widget for widget in screen.toolbar.children}
    assert {'Artwork', 'Add photo', 'Text'} <= buttons.keys()
    buttons['Artwork'].dispatch('on_release')
    picker = screen._overlays[-1]
    assert picker.target == 'frame'
    assert any('PNG' in getattr(widget, 'text', '') for widget in picker.walk())
    picker.close()


def test_picker_accepts_pasted_file_and_reports_errors_in_dialog(window_editor, tmp_path):
    screen, _ = window_editor
    screen._new_layout()
    screen.on_import_frame()
    picker = screen._overlays[-1]
    picker.path_input.text = str(tmp_path / 'missing.png')
    assert picker.import_selected() is False
    assert 'not found' in picker.selection_label.text.lower()
    picker.path_input.text = '~__infibooth_missing_user__/frame.png'
    assert picker.import_selected() is False
    assert 'Cannot open path' in picker.selection_label.text
    path = tmp_path / 'Frame café.png'
    Image.new('RGB', (1080, 1920), 'red').save(path)
    picker.path_input.text = str(path)
    picker.path_input.focus = True
    assert picker.import_selected() is True
    assert picker not in screen._overlays
    assert picker.path_input not in screen._focused_inputs
    assert picker.path_input not in screen._text_inputs
    assert screen.model.document.page.width == 1080
    assert screen.save_layout() is not None


def test_workspace_drop_respects_live_session_guard(workspace, tmp_path):
    from photoboothapp import PhotoboothApp
    app, clock, screen = workspace
    _partial(app, clock, screen)
    path = tmp_path / 'frame.png'
    Image.new('RGB', (600, 1800), 'red').save(path)
    PhotoboothApp._on_drop_file(app, None, os.fsencode(path), 0, 0)
    assert app.transitions == []
    assert screen._guard_overlay is not None
    assert screen.controller.session.status == 'active'


def test_drop_does_not_navigate_away_from_event_draft():
    from photoboothapp import PhotoboothApp
    app = SimpleNamespace(sm=SimpleNamespace(current='event_editor'))
    assert PhotoboothApp._on_drop_file(app, None, b'/tmp/frame.png', 0, 0) is False
