"""Plain (no-window) tests for the operator Sessions/Camera helpers and guard."""

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(PROJECT_ROOT))

from libs.operator_views import (  # noqa: E402
    DOCUMENT_OPTIONS,
    SESSION_OPTIONS,
    NavigationDecision,
    NavigationGuard,
    describe_camera_status,
    existing_path,
    normalize_session_summary,
    session_status_label,
)


def test_session_status_labels_are_honest():
    assert session_status_label('active') == 'Active'
    assert session_status_label('completed') == 'Completed'
    assert session_status_label('abandoned') == 'Abandoned (interrupted)'
    assert session_status_label('interrupted') == 'Unknown status: interrupted'
    assert session_status_label('') == 'Unknown status'
    assert session_status_label(None) == 'Unknown status'


def test_normalize_session_summary_uses_real_fields():
    row = normalize_session_summary({
        'id': 'b' * 32,
        'event_id': 'a' * 32,
        'created_at': '2026-01-01T00:00:00+00:00',
        'status': 'completed',
        'capture_count': 2,
        'outputs': [{'kind': 'collage', 'path': 'outputs/collage.jpg'}],
    })
    assert row['status_label'] == 'Completed'
    assert row['capture_count'] == 2
    assert row['output_count'] == 1
    assert row['legacy'] is False

    legacy = normalize_session_summary(
        {'id': '20240101_120000', 'path': '/tmp/save/20240101_120000',
         'created_at': '2024-01-01T12:00:00+00:00'}, legacy=True)
    assert legacy['legacy'] is True
    assert legacy['status'] == 'legacy'
    assert legacy['status_label'] == 'Legacy session (read-only)'
    assert legacy['capture_count'] is None


def test_existing_path_only_returns_existing(tmp_path):
    existing = tmp_path / 'file.jpg'
    existing.write_bytes(b'x')
    assert existing_path(existing) == existing
    assert existing_path(tmp_path / 'missing.jpg') is None
    assert existing_path(None) is None


def test_describe_camera_status_available_and_unavailable():
    ready = describe_camera_status({
        'available': True, 'model': 'Sony ZV-E10 (Control)',
        'backend': 'gphoto2', 'port': 'usb:001,004',
    })
    assert ready['available'] is True
    assert 'Sony ZV-E10 (Control)' in ready['label']
    assert 'gphoto2' in ready['label']
    assert 'No webcam substitution' in ready['detail']

    missing = describe_camera_status({
        'available': False, 'message': 'Selected Sony is not available.',
        'model': 'Sony ZV-E10 (Control)', 'backend': 'gphoto2',
    })
    assert missing['available'] is False
    assert missing['label'] == 'Camera not available'
    assert 'Authoring' in missing['detail']
    assert 'Selected Sony is not available.' in missing['detail']

    unknown = describe_camera_status(None)
    assert unknown['available'] is False
    assert unknown['detail']


def test_navigation_guard_clean_work_proceeds():
    guard = NavigationGuard()
    decision = guard.decide()
    assert isinstance(decision, NavigationDecision)
    assert decision.allowed is True
    assert decision.action == 'proceed'
    assert decision.prompt_kind is None


@pytest.mark.parametrize('choice', DOCUMENT_OPTIONS)
def test_navigation_guard_dirty_document_prompts(choice):
    requests = []
    guard = NavigationGuard(prompt_handler=lambda request: requests.append(request) or choice)

    decision = guard.decide(dirty_document=True)

    assert decision.allowed is True
    assert decision.action == choice
    assert decision.prompt_kind == 'document'
    assert requests[0]['options'] == DOCUMENT_OPTIONS
    assert 'unsaved' in requests[0]['message'].lower()


@pytest.mark.parametrize('choice', SESSION_OPTIONS)
def test_navigation_guard_unfinished_session_prompts(choice):
    guard = NavigationGuard(prompt_handler=lambda request: choice)

    decision = guard.decide(unfinished_session=True)

    assert decision.allowed is True
    assert decision.action == choice
    assert decision.prompt_kind == 'session'


def test_navigation_guard_session_takes_precedence_over_dirty_document():
    guard = NavigationGuard(prompt_handler=lambda request: 'finish')
    decision = guard.decide(dirty_document=True, unfinished_session=True)
    assert decision.prompt_kind == 'session'
    assert decision.action == 'finish'


def test_navigation_guard_without_handler_blocks_safely():
    document = NavigationGuard().decide(dirty_document=True)
    assert document.allowed is False
    assert document.action == 'cancel'

    session = NavigationGuard().decide(unfinished_session=True)
    assert session.allowed is False
    assert session.action == 'stay'


def test_navigation_guard_handler_exception_or_unknown_answer_blocks():
    def exploding(_request):
        raise RuntimeError('dialog failed')

    blocked = NavigationGuard(prompt_handler=exploding).decide(dirty_document=True)
    assert blocked.allowed is False
    assert blocked.action == 'cancel'

    unknown = NavigationGuard(prompt_handler=lambda _request: 'delete-everything').decide(
        unfinished_session=True)
    assert unknown.allowed is False
    assert unknown.action == 'stay'


def test_navigation_guard_apply_invokes_only_the_chosen_callback():
    calls = []
    guard = NavigationGuard(prompt_handler=lambda request: 'save')
    decision = guard.decide(dirty_document=True)

    applied = guard.apply(
        decision,
        on_save=lambda: calls.append('save') or True,
        on_discard=lambda: calls.append('discard') or True,
        on_finish=lambda: calls.append('finish') or True,
        on_cancel_session=lambda: calls.append('cancel_session') or True,
    )

    assert applied is True
    assert calls == ['save']


def test_navigation_guard_apply_rejects_blocked_or_failed_callbacks():
    guard = NavigationGuard()
    blocked = guard.decide(dirty_document=True)
    assert guard.apply(blocked, on_save=lambda: True) is False

    allowed = NavigationGuard(prompt_handler=lambda request: 'finish').decide(
        unfinished_session=True)
    assert guard.apply(allowed) is False  # no callback supplied
    assert guard.apply(allowed, on_finish=lambda: False) is False
    assert guard.apply(allowed, on_finish=lambda: None) is True
    assert guard.apply(allowed, on_finish=lambda: (_ for _ in ()).throw(RuntimeError())) is False
