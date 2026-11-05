"""Regression for audit finding 1: timer cleanup methods must exist and cancel Clock events."""
from types import SimpleNamespace

import pytest

from libs import screens


class _FakeClockEvent:
    def __init__(self):
        self.cancelled = False


class _RecordingClock:
    def __init__(self):
        self.unscheduled = []

    def unschedule(self, event):
        self.unscheduled.append(event)
        event.cancelled = True


@pytest.mark.parametrize('screen_class', [screens.ConfirmCaptureScreen, screens.ReviewScreen])
def test_timeout_cleanup_methods_exist(monkeypatch, screen_class):
    # The audit regression: callers existed while the method was deleted.
    assert hasattr(screen_class, '_stop_home_timeout')
    assert callable(getattr(screen_class, '_stop_home_timeout'))

    recorder = _RecordingClock()
    monkeypatch.setattr(screens, 'Clock', recorder)
    instance = SimpleNamespace()
    timeout = _FakeClockEvent()
    progress = _FakeClockEvent()
    instance._home_timeout_clock = timeout
    instance._home_progress_clock = progress

    screen_class._stop_home_timeout(instance)

    assert timeout.cancelled and progress.cancelled
    assert instance._home_timeout_clock is None
    assert instance._home_progress_clock is None
    assert recorder.unscheduled == [timeout, progress]

    # Idempotent: repeated cleanup must not reschedule or raise.
    screen_class._stop_home_timeout(instance)
    assert instance._home_timeout_clock is None
    assert recorder.unscheduled == [timeout, progress]


@pytest.mark.parametrize('screen_class', [screens.ConfirmCaptureScreen, screens.ReviewScreen])
def test_timeout_cleanup_tolerates_uninitialized_and_stale_events(monkeypatch, screen_class):
    recorder = _RecordingClock()
    monkeypatch.setattr(screens, 'Clock', recorder)
    instance = SimpleNamespace()

    screen_class._stop_home_timeout(instance)  # no attributes yet

    class _RaisingClock(_RecordingClock):
        def unschedule(self, event):
            raise RuntimeError('stale event')

    monkeypatch.setattr(screens, 'Clock', _RaisingClock())
    instance._home_timeout_clock = _FakeClockEvent()
    screen_class._stop_home_timeout(instance)
    assert instance._home_timeout_clock is None
