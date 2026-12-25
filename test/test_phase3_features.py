from pathlib import Path
from unittest.mock import MagicMock, patch


def test_operator_workspace_supports_arrow_key_take_cycling_and_live_shortcut():
    src = Path('libs/operator_workspace.py').read_text(encoding='utf-8')
    idx = src.index('def handle_key(self, keycode):')
    block = src[idx:idx + 1400]
    assert '275' in block and '276' in block  # Right / Left arrows
    assert 'cycle_take' in block
    assert '108' in block  # 'l' for live preview


def test_session_store_list_sessions_stops_reading_after_limit(tmp_path):
    from libs.events import EventStore
    from libs.sessions import SessionStore

    ev_store = EventStore(str(tmp_path / 'events'))
    ev = ev_store.create_event('Large Event')
    s_store = SessionStore(str(tmp_path / 'events'))
    for _ in range(5):
        s_store.start(ev, 'fullpage', {'backend': 'test', 'model': 'cam'})

    with patch.object(s_store, 'get', wraps=s_store.get) as get_spy:
        rows = s_store.list_sessions(ev['id'], limit=2)
        assert len(rows) == 2
        assert get_spy.call_count == 2
