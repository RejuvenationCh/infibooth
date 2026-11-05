"""Application shutdown retains lock ownership through every cleanup step."""
from types import SimpleNamespace

from libs.instance_lock import InstanceLock
from photoboothapp import PhotoboothApp


def _fake_app_with_protected_cleanup(path):
    contender = InstanceLock(path)
    events = []

    def protected(name, raises=False):
        def cleanup():
            events.append(name)
            events.append(('contender_acquired', contender.acquire()))
            if raises:
                raise RuntimeError(f'{name} failed')
        return cleanup

    fake = SimpleNamespace(
        _instance_lock=InstanceLock(path),
        _log_runtime_snapshot=lambda context: events.append('snapshot'),
        abandon_active_session=protected('active_session'),
        ringled=SimpleNamespace(clear=protected('ringled')),
        delivery_worker=SimpleNamespace(stop=protected('delivery_worker', raises=True)),
        web_server=SimpleNamespace(stop=protected('web_server')),
        usb_transfer=SimpleNamespace(stop=protected('usb_transfer')),
        devices=SimpleNamespace(close=protected('camera')),
    )
    assert fake._instance_lock.acquire() is True
    return fake, contender, events


def test_on_stop_keeps_lock_through_cleanup_and_survives_one_failure(tmp_path):
    path = tmp_path / 'library.lock'
    fake, contender, events = _fake_app_with_protected_cleanup(path)

    PhotoboothApp.on_stop(fake)

    protected_names = [event for event in events if isinstance(event, str)
                       and event != 'snapshot']
    assert protected_names == ['active_session', 'ringled', 'delivery_worker',
                               'web_server', 'usb_transfer', 'camera']
    acquire_attempts = [event for event in events
                        if isinstance(event, tuple) and event[0] == 'contender_acquired']
    assert acquire_attempts and all(acquired is False for _, acquired in acquire_attempts)
    # The lock is still held after shutdown; the persistent file remains.
    assert fake._instance_lock.held is True
    assert path.is_file()
    assert contender.acquire() is False

    # Repeated shutdown is safe and does not re-run cleanup.
    event_count = len(events)
    PhotoboothApp.on_stop(fake)
    assert len(events) == event_count
    assert contender.acquire() is False

    # Simulate process exit: only then may a new process acquire ownership.
    fake._instance_lock.release()
    assert path.is_file()
    try:
        assert contender.acquire() is True
    finally:
        contender.release()
    assert path.is_file()


def test_on_stop_with_missing_optional_services_is_idempotent(tmp_path):
    path = tmp_path / 'library.lock'
    fake = SimpleNamespace(
        _instance_lock=InstanceLock(path),
        _log_runtime_snapshot=lambda context: None,
        abandon_active_session=lambda: None,
    )
    assert fake._instance_lock.acquire() is True
    PhotoboothApp.on_stop(fake)
    PhotoboothApp.on_stop(fake)
    assert fake._instance_lock.held is True
    assert path.is_file()
    fake._instance_lock.release()
