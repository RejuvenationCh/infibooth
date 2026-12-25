"""Real output thumbnails and safe camera-preview presentation."""
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
    reason='opt-in native operator widgets',
)


def test_archive_contact_sheet_reads_real_outputs_without_writing_them(tmp_path):
    from PIL import Image
    from test_operator_views_kivy import FakeOperatorApp, make_history, snapshot_tree
    from libs.operator_views import SessionsView

    events, sessions, event, created = make_history(tmp_path, session_count=3)
    for session_id in created:
        output = sessions.get(event['id'], session_id).output_path('collage.jpg')
        Image.new('RGB', (600, 1800), '#58658c').save(output)
    before = snapshot_tree(Path(tmp_path) / 'events')
    view = SessionsView(FakeOperatorApp(tmp_path, events, sessions))
    from kivy.metrics import dp
    view.size = (dp(1280), dp(700))
    try:
        from kivy.clock import Clock
        for _ in range(8):
            Clock.tick()
        assert view.rows_grid.cols >= 2
        assert all(card.preview.texture is not None for card in view.rows_grid.children)
        assert all(min(card.preview.norm_image_size) > 0 for card in view.rows_grid.children)
        assert all(card.preview.pos == card.preview.parent.pos for card in view.rows_grid.children)
        assert all(max(card.preview.texture.size) <= 360 for card in view.rows_grid.children)
        view.select_row(1)
        view.refresh()
        assert snapshot_tree(Path(tmp_path) / 'events') == before
    finally:
        view.clear_widgets()


def test_missing_archive_output_has_an_honest_contact_sheet_placeholder(tmp_path):
    from test_operator_views_kivy import FakeOperatorApp, make_history
    from libs.operator_views import SessionsView

    events, sessions, event, created = make_history(tmp_path, session_count=1)
    sessions.get(event['id'], created[0]).output_path('collage.jpg').unlink()
    view = SessionsView(FakeOperatorApp(tmp_path, events, sessions))
    try:
        card = view.rows_grid.children[0]
        assert card.preview.texture is None
        assert 'No saved output' in card.placeholder.text
    finally:
        view.clear_widgets()


def test_camera_preview_tracks_connection_and_stops_when_detached(tmp_path, monkeypatch):
    from kivy.uix.boxlayout import BoxLayout
    from kivy.uix.widget import Widget
    from kivy.properties import ObjectProperty
    from test_operator_views_kivy import FakeOperatorApp
    from libs import kivywidgets
    from libs.operator_views import CameraView

    class Preview(Widget):
        texture = ObjectProperty(None, allownone=True)

        def __init__(self, app, **kwargs):
            kwargs.pop('fit_mode', None)
            super().__init__(**kwargs)
            self.starts = 0
            self.stops = 0

        def start(self):
            self.starts += 1

        def stop(self):
            self.stops += 1

    monkeypatch.setattr(kivywidgets, 'KivyCamera', Preview)
    app = FakeOperatorApp(tmp_path, camera_status={'available': True, 'model': 'Sony'})
    app.devices = SimpleNamespace(get_preview=lambda *_: None)
    view = CameraView(app)
    parent = BoxLayout()
    parent.add_widget(view)
    try:
        assert view.live_preview.opacity == 0
        assert view.preview_placeholder.opacity == 1
        assert view.live_preview.starts == 1
        view.live_preview.texture = object()
        assert view.live_preview.opacity == 1
        app.camera_status['available'] = False
        view.refresh()
        assert view.live_preview.opacity == 0
        assert view.live_preview.texture is None
        assert view.live_preview.stops == 1
        app.camera_status['available'] = True
        view.refresh()
        assert view.live_preview.starts == 2
        assert view.live_preview.opacity == 0
        view.live_preview.texture = object()
        assert view.live_preview.opacity == 1
        app.devices = SimpleNamespace(get_preview=lambda *_: None)
        view.refresh()
        assert view.live_preview.texture is None
        assert view.live_preview.opacity == 0
        assert view.live_preview.starts == 3
        view.live_preview.texture = object()
        assert view.live_preview.opacity == 1
        parent.remove_widget(view)
        assert view.live_preview.stops == 3
        assert view.live_preview.texture is None
    finally:
        parent.clear_widgets()


def test_camera_status_poll_preserves_unsaved_selection(tmp_path):
    from test_operator_views_kivy import FakeOperatorApp
    from libs.operator_views import CameraView

    app = FakeOperatorApp(tmp_path)
    view = CameraView(app)
    try:
        view.model_input.text = 'Sony ILCE-7M4'
        view._poll_status(0)
        assert view.model_input.text == 'Sony ILCE-7M4'
    finally:
        view.clear_widgets()


def test_camera_apply_failure_is_visible_with_advanced_settings_closed(tmp_path):
    from test_operator_views_kivy import FakeOperatorApp
    from libs.operator_views import CameraView

    app = FakeOperatorApp(tmp_path)
    app.apply_result = (False, 'Camera selected but unavailable: USB busy')
    view = CameraView(app)
    try:
        assert not view._advanced_visible
        assert not view.on_apply()
        assert 'USB busy' in view.advanced_status.text
        assert view.advanced_status.parent is view.body
    finally:
        view.clear_widgets()
