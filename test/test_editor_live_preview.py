"""Cached artwork follows the pointer; export stays with the real renderer."""
import os
import numpy as np
import pytest


def test_layer_tiles_keep_alpha_opacity_visibility_and_stack_order(tmp_path):
    from PIL import Image
    from libs.layout_editor_model import LayoutEditorModel
    from libs.editor_live_preview import build_layer_tiles
    path = tmp_path / 'art.png'
    Image.new('RGBA', (20, 30), (200, 50, 20, 128)).save(path)
    model = LayoutEditorModel(templates_dir=tmp_path)
    model.new_layout(200, 300)
    back = model.import_image_layer(str(path), x=10, y=20, width=20, height=30)
    front = model.import_image_layer(str(path), x=40, y=50, width=20, height=30)
    model.update_layer(back, opacity=0.5)
    tiles = build_layer_tiles(model.snapshot_document(), [])
    assert [tile[0] for tile in tiles] == [back, front]
    rgba = np.frombuffer(tiles[0][3], dtype=np.uint8).reshape(30, 20, 4)
    assert tuple(rgba[0, 0]) == (200, 50, 20, 64)
    assert [tile[0] for tile in build_layer_tiles(model.snapshot_document(), [], False)] == [back]
    model.set_layer_visible(front, False)
    assert [tile[0] for tile in build_layer_tiles(model.snapshot_document(), [])] == [back]


def test_live_tile_budget_falls_back_without_unbounded_allocation(tmp_path):
    from libs.layout_editor_model import LayoutEditorModel
    from libs.editor_live_preview import build_layer_tiles
    model = LayoutEditorModel(templates_dir=tmp_path)
    model.new_layout(600, 1800)
    model.add_text_layer(text='Budget', x=0, y=0, width=600, height=1800)
    assert build_layer_tiles(model.snapshot_document(), [], max_pixels=100) is None


@pytest.mark.skipif(os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1', reason='native widgets')
def test_drag_moves_cached_artwork_without_starting_raster_jobs(monkeypatch):
    from test_layout_editor_kivy import FakeApp, _readonly_tmp, _screen_with_photo
    from libs.layout_editor import SimpleTouch
    from kivy.uix.stencilview import StencilView
    root, templates = _readonly_tmp(monkeypatch)
    screen = _screen_with_photo(FakeApp(root, templates), templates)
    canvas = screen.canvas_widget
    layer = screen.model.selected_layers()[0]
    screen.snap_enabled = False
    calls = []
    monkeypatch.setattr(screen, 'schedule_preview', lambda: calls.append(True))
    try:
        canvas.set_layer_tiles([(layer.id, 1, 1, bytes([200, 30, 10, 255]))])
        local = canvas.transform.doc_to_view(layer.x + 20, layer.y + 20)
        touch = SimpleTouch(*local)
        canvas._start_move(touch, *local)
        touch.grab_current = canvas
        # SimpleTouch uses window coordinates when delivered to a grabbed canvas.
        point = canvas.to_window(local[0] + 12, local[1] - 8, initial=False)
        touch.x, touch.y = point
        canvas.on_touch_move(touch)
        rectangle, rotation = canvas._live_layers[layer.id]
        expected = canvas._doc_to_widget(layer.x, layer.y, layer.width, layer.height)
        assert rectangle.pos == pytest.approx(expected[:2])
        assert rectangle.size == pytest.approx(expected[2:])
        assert canvas.preview.opacity == 0
        assert calls == []
        assert isinstance(screen.canvas_wrapper, StencilView)
        canvas.on_touch_up(touch)
        assert len(calls) == 1
        screen.on_undo()
    finally:
        screen.on_exit()


@pytest.mark.skipif(os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1', reason='native widgets')
def test_snapping_repeated_pointer_position_never_accumulates_motion(monkeypatch):
    from test_layout_editor_kivy import FakeApp, _readonly_tmp, _screen_with_photo
    from libs.layout_editor import SimpleTouch
    root, templates = _readonly_tmp(monkeypatch)
    screen = _screen_with_photo(FakeApp(root, templates), templates)
    canvas = screen.canvas_widget
    layer = screen.model.selected_layers()[0]
    screen.model.set_layer_geometry(layer.id, x=100, y=100, width=100, height=100)
    screen.snap_enabled = True
    try:
        local = canvas.transform.doc_to_view(150, 150)
        canvas._start_move(SimpleTouch(*local), *local)
        target = canvas.transform.doc_to_view(299, 150)
        canvas._move_drag(*target)
        first = (layer.x, layer.y)
        canvas._move_drag(*target)
        assert (layer.x, layer.y) == first
        canvas._move_drag(*target)
        assert (layer.x, layer.y) == first
    finally:
        screen.model.end_gesture()
        screen.on_exit()


def test_middle_mouse_ends_normally_without_persistent_touch_markers(tmp_path):
    import subprocess
    import sys
    env = dict(os.environ, PHOTOBOOTH_DATA_ROOT=str(tmp_path),
               KIVY_HOME=str(tmp_path / 'kivy'), KIVY_GL_BACKEND='mock',
               KIVY_NO_ARGS='1', KIVY_NO_FILELOG='1')
    script = '''
import photoboothapp
from kivy.config import Config
from kivy.core.window import Window
from kivy.input.providers.mouse import MouseMotionEventProvider
kind, *args = Config.get('input', 'mouse').split(',')
provider = MouseMotionEventProvider('testmouse', ','.join(args))
provider.on_mouse_press(Window, 10, 10, 'middle', [])
assert len(provider.touches) == 1
assert all('multitouch_sim' not in touch.profile for touch in provider.touches.values())
provider.on_mouse_release(Window, 10, 10, 'middle', [])
assert not provider.touches
print('MIDDLE_CLICK_OK')
'''
    result = subprocess.run([sys.executable, '-c', script], env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr[-2000:]
    assert 'MIDDLE_CLICK_OK' in result.stdout


@pytest.mark.skipif(os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1', reason='native widgets')
def test_optional_tile_failure_preserves_full_preview(monkeypatch):
    from test_layout_editor_kivy import FakeApp, _readonly_tmp, _screen_with_photo
    from libs import editor_live_preview
    root, templates = _readonly_tmp(monkeypatch)
    screen = _screen_with_photo(FakeApp(root, templates), templates)
    def failed_cache(*_args, **_kwargs):
        raise MemoryError('injected optional cache allocation failure')
    monkeypatch.setattr(editor_live_preview, '_tile_to_rgba_bytes', failed_cache)
    try:
        from PIL import Image
        capture = templates / 'capture.jpg'
        Image.new('RGB', (80, 80), 'red').save(capture)
        result = screen._preview_worker(screen.model.snapshot_document(), [str(capture)], True)
        assert result['bgr']
        assert result['tiles'] is None
    finally:
        screen.on_exit()


@pytest.mark.skipif(os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1', reason='native widgets')
def test_optional_gpu_failure_preserves_full_preview(monkeypatch):
    import cv2
    from types import SimpleNamespace
    from test_layout_editor_kivy import FakeApp, _readonly_tmp, _screen_with_photo
    from libs import layout_editor
    root, templates = _readonly_tmp(monkeypatch)
    screen = _screen_with_photo(FakeApp(root, templates), templates)
    def failed_upload(*_args, **_kwargs):
        raise MemoryError('injected optional GPU allocation failure')
    monkeypatch.setattr(layout_editor, 'Texture', SimpleNamespace(create=failed_upload))
    try:
        ok, png = cv2.imencode('.png', screen.model.render_preview(force=True))
        assert ok
        screen._apply_preview(0, {'png': png.tobytes(), 'tiles': [('test', 1, 1, bytes(4))]})
        assert screen.canvas_widget.preview.texture is not None
        assert screen.canvas_widget.preview.opacity == 1
        assert screen.canvas_widget._live_layers == {}
    finally:
        screen.on_exit()
