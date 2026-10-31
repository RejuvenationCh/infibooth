"""Opt-in coordinate regression for the native artwork chooser background."""
import os
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
    reason='opt-in real Kivy artwork picker check',
)


def test_chooser_background_covers_only_chooser_after_move_and_resize(tmp_path):
    os.environ.setdefault('KIVY_NO_ARGS', '1')
    os.environ.setdefault('KIVY_GL_BACKEND', 'mock')
    from kivy.base import EventLoop
    from kivy.graphics import Rectangle
    EventLoop.ensure_window()
    from libs.layout_editor import ArtworkPickerOverlay
    editor = SimpleNamespace(
        _text_inputs=set(), on_text_input_focus=lambda *_: None,
        dismiss_overlay=lambda *_: None,
    )
    overlay = ArtworkPickerOverlay(editor, start_path=str(tmp_path))
    try:
        chooser = overlay.chooser
        background, = [instruction for instruction in chooser.canvas.before.children
                       if isinstance(instruction, Rectangle)]
        # Nonzero positions catch applying RelativeLayout's translation twice.
        for pos, size in [((85, 190), (853, 410)), ((240, 120), (640, 330))]:
            chooser.pos = pos
            chooser.size = size
            left, bottom = chooser.to_window(*background.pos, initial=False)
            right, top = chooser.to_window(
                background.pos[0] + background.size[0],
                background.pos[1] + background.size[1], initial=False)
            expected_left, expected_bottom = chooser.parent.to_window(*pos)
            assert (left, bottom, right, top) == pytest.approx((
                expected_left, expected_bottom,
                expected_left + size[0], expected_bottom + size[1]))
    finally:
        overlay.close()
