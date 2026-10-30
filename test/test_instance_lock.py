"""Single-instance lock prevents two libraries/camera owners."""
from libs.instance_lock import InstanceLock


def test_second_lock_is_refused_until_first_releases(tmp_path):
    path = tmp_path / 'library.lock'
    first = InstanceLock(path)
    second = InstanceLock(path)
    try:
        assert first.acquire() is True
        assert first.held is True
        assert second.acquire() is False
        assert second.held is False
        assert first.owner_pid() is not None
    finally:
        first.release()
    assert first.held is False
    try:
        assert second.acquire() is True
    finally:
        second.release()


def test_release_is_idempotent_and_allows_relaunch(tmp_path):
    path = tmp_path / 'library.lock'
    lock = InstanceLock(path)
    assert lock.acquire() is True
    lock.release()
    lock.release()
    assert lock.acquire() is True
    lock.release()


def test_lock_file_created_in_writable_root(tmp_path):
    path = tmp_path / 'fresh' / '.infibooth.lock'
    lock = InstanceLock(path)
    assert lock.acquire() is True
    assert path.is_file()
    lock.release()
