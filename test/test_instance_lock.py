"""Single-instance lock: persistent file, real flock handoff, stale PID safety."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from libs.instance_lock import InstanceLock

fcntl = pytest.importorskip('fcntl')
REPO_ROOT = Path(__file__).resolve().parents[1]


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
    assert path.is_file()


def test_release_is_idempotent_and_allows_relaunch(tmp_path):
    path = tmp_path / 'library.lock'
    lock = InstanceLock(path)
    assert lock.acquire() is True
    lock.release()
    lock.release()
    assert path.is_file()
    assert lock.acquire() is True
    lock.release()
    assert path.is_file()


def test_lock_file_created_in_writable_root(tmp_path):
    path = tmp_path / 'fresh' / '.infibooth.lock'
    lock = InstanceLock(path)
    assert lock.acquire() is True
    assert path.is_file()
    lock.release()
    assert path.is_file()


def test_three_owner_handoff_with_real_flock(tmp_path, monkeypatch):
    """A unlock -> B acquires before A returns; C stays blocked while B owns.

    The hook wraps the *real* fcntl.flock unlock; it never fakes a successful
    acquisition. The lock path must remain after A releases, otherwise a new inode
    would let C acquire while B still owns the old one.
    """
    path = tmp_path / 'library.lock'
    first, second, third = InstanceLock(path), InstanceLock(path), InstanceLock(path)
    assert first.acquire() is True

    real_flock = fcntl.flock
    observed = {}

    def hooked_flock(fd, operation):
        result = real_flock(fd, operation)
        if operation == fcntl.LOCK_UN and 'handoff' not in observed:
            # A has really unlocked but has not returned from release() yet.
            observed['handoff'] = True
            observed['second_during_release'] = second.acquire()
            observed['third_during_release'] = third.acquire()
        return result

    monkeypatch.setattr(fcntl, 'flock', hooked_flock)
    first.release()

    assert observed.get('second_during_release') is True
    assert observed.get('third_during_release') is False
    assert path.is_file(), 'lock path must persist after release'
    assert second.held is True
    assert third.acquire() is False
    assert path.is_file()

    second.release()
    try:
        assert third.acquire() is True
        assert path.is_file()
    finally:
        third.release()
    assert path.is_file()


def test_persistent_file_with_stale_pid_does_not_block_relaunch(tmp_path):
    path = tmp_path / 'library.lock'
    path.write_text('999999\n', encoding='utf-8')  # stale/foreign PID text only
    lock = InstanceLock(path)
    assert lock.acquire() is True
    assert lock.owner_pid() == os.getpid()
    lock.release()
    assert path.is_file()
    # A stale PID in the persistent file never means ownership.
    path.write_text('999999\n', encoding='utf-8')
    again = InstanceLock(path)
    assert again.acquire() is True
    again.release()
    assert path.is_file()


def test_killed_owner_releases_flock_but_leaves_persistent_file(tmp_path):
    path = tmp_path / 'library.lock'
    script = (
        'import sys, time\n'
        'from libs.instance_lock import InstanceLock\n'
        'lock = InstanceLock(sys.argv[1])\n'
        'assert lock.acquire()\n'
        'print(lock.owner_pid(), flush=True)\n'
        'time.sleep(30)\n'
    )
    child = subprocess.Popen(
        [sys.executable, '-c', script, str(path)],
        cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        line = child.stdout.readline().strip()
        assert line.isdigit(), child.stderr.read()
        child.kill()
        child.wait(timeout=10)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=10)

    assert path.is_file(), 'persistent lock file must survive a crash'
    assert path.read_text(encoding='utf-8').strip() == line  # stale PID text is harmless
    lock = InstanceLock(path)
    try:
        assert lock.acquire() is True
        assert lock.owner_pid() == os.getpid()
    finally:
        lock.release()
    assert path.is_file()
