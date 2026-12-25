from pathlib import Path
from unittest.mock import MagicMock


def test_sessions_view_refreshes_without_window_name_error(tmp_path):
    from libs.events import EventStore
    from libs.operator_views import SessionsView
    from libs.sessions import SessionStore

    events_dir = tmp_path / 'events'
    ev_store = EventStore(str(events_dir))
    ev = ev_store.create_event('Launch Test')
    s_store = SessionStore(str(events_dir))
    s_store.start(ev, 'fullpage', {'backend': 'auto', 'model': 'Test Cam'})

    app = MagicMock()
    app.event_store = ev_store
    app.session_store = s_store
    app.SAVE_DIRECTORY = str(tmp_path / 'save')
    app.SHARE = False
    app.FRAMEDAYS_SHARE_URL = None
    app.GDRIVE_SETTINGS = {}

    view = SessionsView(app)
    view.refresh()
    assert len(view._rows) == 1


def test_sessions_workspace_fallback_binds_two_arg_layout_callbacks():
    src = Path('libs/operator_workspace.py').read_text(encoding='utf-8')
    assert 'pos=lambda inst:' not in src
    assert 'size=lambda inst:' not in src


def test_camera_view_explains_gphoto2_alternatives_and_benefits():
    from libs.operator_views import CAMERA_BACKEND_HELP

    assert 'gphoto2' in CAMERA_BACKEND_HELP
    assert 'auto' in CAMERA_BACKEND_HELP
    assert 'opencv' in CAMERA_BACKEND_HELP
    assert 'DSLR' in CAMERA_BACKEND_HELP['gphoto2'] or 'mirrorless' in CAMERA_BACKEND_HELP['gphoto2']
    assert 'full-resolution' in CAMERA_BACKEND_HELP['gphoto2'].lower() or 'sensor' in CAMERA_BACKEND_HELP['gphoto2'].lower()
    assert 'webcam' in CAMERA_BACKEND_HELP['opencv'].lower()


def test_camera_preview_skips_cleanly_when_device_is_none():
    from libs.kivywidgets import KivyCamera

    preview = KivyCamera.__new__(KivyCamera)
    preview._app = MagicMock()
    preview._app.devices = None
    preview._last_frame_id = None
    preview._aspect_ratio = None
    preview._stop = True
    preview._update(0.03)
    assert preview._last_frame_id is None
