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
    # Auto on macOS does not silently fall back to the built-in webcam
    assert 'falls back to a mac webcam' not in CAMERA_BACKEND_HELP['auto'].lower()
    assert 'never switches' in CAMERA_BACKEND_HELP['auto'].lower() or 'never falls back' in CAMERA_BACKEND_HELP['auto'].lower()


def test_sessions_view_defaults_to_active_event_and_paginates(tmp_path):
    from libs.events import EventStore
    from libs.operator_views import SessionsView
    from libs.sessions import SessionStore

    events_dir = tmp_path / 'events'
    ev_store = EventStore(str(events_dir))
    ev1 = ev_store.create_event('Event Alpha')
    ev2 = ev_store.create_event('Event Beta')
    s_store = SessionStore(str(events_dir))
    for _ in range(30):
        s_store.start(ev1, 'fullpage', {'backend': 'auto', 'model': 'Test Cam'})
    s_store.start(ev2, 'fullpage', {'backend': 'auto', 'model': 'Test Cam'})

    app = MagicMock()
    app.event_store = ev_store
    app.session_store = s_store
    app.active_event = ev1
    app.SAVE_DIRECTORY = str(tmp_path / 'save')
    app.SHARE = False
    app.FRAMEDAYS_SHARE_URL = None
    app.GDRIVE_SETTINGS = {}

    view = SessionsView(app)
    assert view.event_filter.text == 'Event Alpha'
    assert len(view._rows) == 30
    assert len(view.rows_grid.children) == 24
    assert view.load_more_button.opacity == 1
    view.load_more_sessions()
    assert len(view.rows_grid.children) == 30
    assert view.load_more_button.opacity == 0


def test_operator_workspace_does_not_double_refresh_sessions():
    src = Path('libs/operator_workspace.py').read_text(encoding='utf-8')
    idx = src.index("elif page == 'sessions':")
    block = src[idx:idx + 320]
    assert 'view = SessionsView(self.app, size_hint=(1, 1))\n                view.refresh()' not in block


def test_camera_status_box_uses_clean_panel_surface_without_duplicated_wall():
    src = Path('libs/operator_views.py').read_text(encoding='utf-8')
    assert 'self._wash_color.rgba = _tint(self._tone, 0.10)' not in src
    idx = src.index('def refresh(self, update_fields=True):')
    block = src[idx:idx + 700]
    assert 'backend_note = CAMERA_BACKEND_HELP' not in block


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
