"""Single-instance ownership for the writable InfiBooth library and camera.

A second launch must not independently own the Sony camera or write the same
library. The lock is an OS advisory lock (``flock``) on a file inside the data
root; it is released automatically when the process exits, including crashes.
"""

from __future__ import annotations

import os
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - macOS/Linux target
    fcntl = None


class InstanceLock:
    """Advisory exclusive lock for one InfiBooth data root."""

    def __init__(self, path):
        self.path = Path(path)
        self._handle = None

    @property
    def held(self):
        return self._handle is not None

    def acquire(self) -> bool:
        if self._handle is not None:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, 'a+', encoding='utf-8')
        try:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            handle.seek(0)
            handle.truncate()
            handle.write(f'{os.getpid()}\n')
            handle.flush()
            os.fsync(handle.fileno())
        except OSError:
            handle.close()
            return False
        self._handle = handle
        return True

    def owner_pid(self):
        try:
            value = self.path.read_text(encoding='utf-8').strip()
        except OSError:
            return None
        try:
            return int(value.splitlines()[0])
        except (TypeError, ValueError):
            return None

    def release(self):
        handle = self._handle
        self._handle = None
        if handle is None:
            return
        try:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            handle.close()
        except OSError:
            pass
        # The lock file is intentionally persistent. Ownership is the OS advisory
        # lock only; deleting the pathname would allow a new file (and therefore a
        # second independent lock) to be created while another process still holds
        # the old inode. A stale PID written in the file is informational only and
        # never blocks or grants ownership; the kernel releases the lock on exit.

    def __enter__(self):
        if not self.acquire():
            raise RuntimeError('InfiBooth is already running')
        return self

    def __exit__(self, exc_type, exc, tb):
        self.release()
        return False
