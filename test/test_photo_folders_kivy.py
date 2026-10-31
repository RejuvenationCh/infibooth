"""The visible photo destination is reachable without leaving a live session."""
import os
from pathlib import Path

import pytest
from test_operator_workspace_regressions import workspace, _partial

pytestmark = pytest.mark.skipif(os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
                               reason='opt-in native photo folder checks')


def test_open_photos_uses_actual_destination_and_keeps_session(workspace, tmp_path, monkeypatch):
    app, clock, screen = workspace
    app.PHOTO_EXPORT_DIRECTORY = str(tmp_path / 'Visible photos')
    _partial(app, clock, screen)
    calls = []
    monkeypatch.setattr('libs.operator_workspace.subprocess.Popen', lambda args: calls.append(args))
    screen.photos_button.dispatch('on_release')
    assert calls == [['open', app.PHOTO_EXPORT_DIRECTORY]]
    assert Path(app.PHOTO_EXPORT_DIRECTORY).is_dir()
    assert screen.controller.session.status == 'active'
    assert app.transitions == []
