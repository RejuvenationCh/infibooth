"""Desktop editor geometry/type checks, isolated at each Kivy metrics density."""
import os
import json
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.skipif(os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
                    reason='opt-in real Kivy editor layout checks')
@pytest.mark.parametrize('density', [1, 2])
@pytest.mark.parametrize('size', [(1024, 700), (1280, 800)])
def test_editors_keep_controls_and_dialogs_inside_supported_sizes(density, size):
    env = dict(os.environ, KIVY_NO_ARGS='1', KIVY_NO_FILELOG='1',
               KIVY_GL_BACKEND='mock', KIVY_METRICS_DENSITY=str(density))
    result = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), *map(str, size)],
        cwd=Path(__file__).resolve().parents[1], env=env,
        capture_output=True, text=True, timeout=35)
    print(result.stdout.strip())
    assert result.returncode == 0, result.stdout + result.stderr[-6000:]


def _probe(width, height):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from _pytest.monkeypatch import MonkeyPatch
    from kivy.clock import Clock
    from kivy.core.window import Window
    from kivy.metrics import Metrics
    from kivy.uix.boxlayout import BoxLayout
    from kivy.uix.label import Label
    from libs.kivywidgets import RoundedButton
    from test_layout_editor_kivy import (
        FakeApp, _readonly_tmp, _screen_with_photo, _make_event_screen,
    )
    from libs.layout_editor import (
        ArtworkPickerOverlay, ConfirmOverlay, DIALOG_BG_COLOR, DraftPromptOverlay,
    )
    from libs.event_editor import EventEditorOverlay, _input, _label
    density = Metrics.density
    monkeypatch = MonkeyPatch()
    root, templates = _readonly_tmp(monkeypatch)
    app = FakeApp(root, templates)
    event = app.event_store.create_event('Annual Halloween Celebration ' * 3)
    frame = _screen_with_photo(app, templates)
    events = _make_event_screen(app, templates)
    events._select_event(event['id'])
    errors = []

    def check(condition, message):
        if not condition:
            errors.append(message)

    def settle():
        for _ in range(5):
            Clock.tick()
            Clock.tick_draw()

    try:
        for screen in (frame, events):
            Clock.unschedule(screen._force_layout)
            Window.unbind(size=screen._on_window_resize)
            screen.size = (width * density, height * density)
            screen.root_layout.size = screen.size
        settle()
        frame.name_input.text = 'Annual Halloween Celebration Frame ' * 4
        frame.on_apply_name()
        frame.model.filename = 'Annual_Halloween_Frame_Final_Revised_' * 4 + '.json'
        frame._refresh_state()
        settle()
        check(frame.layer_panel.height / density >= 100, 'layer list lost usable height')
        for child in frame.left_pane.children:
            check(child.y >= frame.left_pane.y - 1
                  and child.top <= frame.left_pane.top + 1,
                  f'left pane child outside pane: {getattr(child, "text", type(child).__name__)}')
        print('EDITOR_LAYOUT_BOUNDS ' + json.dumps({
            'target': [width, height], 'density': density,
            'body_height': frame.body.height / density,
            'layer_list_height': frame.layer_panel.height / density,
            'left_children_within_pane': all(
                c.y >= frame.left_pane.y - 1 and c.top <= frame.left_pane.top + 1
                for c in frame.left_pane.children)}))
        for screen in (frame, events):
            for row in screen.root_layout.walk():
                if not isinstance(row, BoxLayout) or row.orientation != 'horizontal':
                    continue
                for child in row.children:
                    if child.width <= 0:
                        continue
                    check(child.x >= row.x - 1 and child.right <= row.right + 1,
                          f'{screen.name}: {getattr(child, "text", type(child).__name__)} '
                          f'outside row ({row.width / density:g}pt wide)')
        for screen in (frame, events):
            for control in screen.root_layout.walk():
                if isinstance(control, RoundedButton):
                    check(control.height / density >= 32,
                          f'undersized editor control: {control.text}')
        for field in events.timing_inputs.values():
            check(11 <= field.font_size / density <= 14,
                  f'event input font {field.font_size / density:g}pt')
            check(field.line_height + field.padding[1] + field.padding[3] <= field.height,
                  'event input text exceeds its padded height')
        before = _input().font_size
        Window.size = (1380, 900)
        settle()
        after = _input().font_size
        check(after == before, 'new event controls change typography with window size')
        # The picker must keep its list useful, with distinct path and footer rows.
        picker = ArtworkPickerOverlay(frame, start_path=str(root))
        frame.show_overlay(picker)
        settle()
        check(picker.chooser.height / density >= 250, 'picker list is too short')
        check(picker.path_input.y >= picker.chooser.top,
              'picker path overlaps chooser')
        picker.close()
        modal = EventEditorOverlay(events, 'Discard unsaved changes?',
                                   _label('Return without saving this event?', height=60 * density),
                                   [('CANCEL', lambda *_: None, None),
                                    ('DISCARD', lambda *_: None, None)])
        events.show_overlay(modal)
        settle()
        for child in modal.children[0].children:
            if isinstance(child, Label):
                child.texture_update()
                check(child._label.get_extents(child.text)[1] <= child.height,
                      f'event dialog text exceeds its row: {child.text}')
        def _luminance(rgba):
            channels = [v / 12.92 if v <= 0.04045
                        else ((v + 0.055) / 1.055) ** 2.4
                        for v in rgba[:3]]
            return sum(a * b for a, b in zip(channels, (0.2126, 0.7152, 0.0722)))

        bg_luminance = _luminance(DIALOG_BG_COLOR)
        for overlay in (
                ConfirmOverlay(frame, 'Discard unsaved frame changes?', 'DISCARD', lambda: None),
                DraftPromptOverlay(frame, {}, lambda *_: None, lambda *_: None)):
            frame.show_overlay(overlay)
            settle()
            for child in overlay.children[0].children:
                if isinstance(child, Label) and not isinstance(child, RoundedButton):
                    fg_luminance = _luminance(child.color)
                    hi = max(fg_luminance, bg_luminance)
                    lo = min(fg_luminance, bg_luminance)
                    check((hi + 0.05) / (lo + 0.05) >= 4.5,
                          f'low-contrast text on dialog: {child.text}')
            overlay.close()
        check(frame.state_label.shorten and frame.canvas_info_label.shorten,
              'long frame identifiers wrap into neighbouring rows')
        check(frame.layer_panel.height / density >= 100, 'layer list lost usable height')
        assert not errors, '\n'.join(errors)
    finally:
        frame.on_exit()
        events.on_exit()
        monkeypatch.undo()


if __name__ == '__main__':
    _probe(int(sys.argv[1]), int(sys.argv[2]))
