"""Tests for crash-safe editor draft recovery (no Kivy, no camera).

Drafts live under ``<data_root>/editor-recovery`` (outside the ``templates/``
glob) as atomic JSON files keyed by document id + source filename.
"""

import json
import os
import time

import pytest

from libs import app_paths
from libs import editor_recovery as recovery
from libs.editor_recovery import DebouncedDraftWriter, EditorRecovery


DOC = {'schema_version': 3, 'id': 'doc-1', 'name': 'Draft', 'layers': []}
OTHER = {'schema_version': 3, 'id': 'doc-2', 'name': 'Other', 'layers': []}


def _recovery(tmp_path):
    return EditorRecovery(tmp_path / 'editor-recovery')


def _save(store, document=DOC, document_id='doc-1', source_filename='layout.json', **kwargs):
    return store.save_draft(document_id, source_filename, document, **kwargs)


# ---------------------------------------------------------------------------
# Location / wiring
# ---------------------------------------------------------------------------

def test_default_root_is_under_data_root_and_outside_templates(tmp_path, monkeypatch):
    monkeypatch.setenv('PHOTOBOOTH_DATA_ROOT', str(tmp_path))
    store = EditorRecovery()
    assert store.root == tmp_path / 'editor-recovery'
    assert store.root == app_paths.data_root() / 'editor-recovery'
    # The templates glob only sees *.json directly inside templates/.
    templates = app_paths.templates_dir()
    templates.mkdir(parents=True)
    _save(store)
    assert list(templates.glob('*.json')) == []
    assert store.drafts_dir.is_dir()
    assert store.legacy_backups_dir.is_dir()


# ---------------------------------------------------------------------------
# save/load/list contract
# ---------------------------------------------------------------------------

def test_save_load_roundtrip_with_metadata(tmp_path):
    store = _recovery(tmp_path)
    before = time.time()
    entry = _save(store)
    after = time.time()
    assert entry['document_id'] == 'doc-1'
    assert entry['source_filename'] == 'layout.json'
    assert entry['path'].is_file()
    assert entry['updated_at'] >= before - 1 and entry['updated_at'] <= after + 1
    loaded = store.load_draft('doc-1', 'layout.json')
    assert loaded['document'] == DOC
    assert loaded['document_id'] == 'doc-1'
    assert loaded['source_filename'] == 'layout.json'
    assert loaded['updated_at'] >= before - 1


def test_save_requires_a_document_object(tmp_path):
    store = _recovery(tmp_path)
    with pytest.raises(TypeError):
        store.save_draft('doc-1', 'layout.json', 'not-a-document')  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        store.save_draft('', '', DOC)


def test_draft_payload_contains_saved_content_hash_and_revision(tmp_path):
    store = _recovery(tmp_path)
    _save(store, saved_content_hash='abc123', revision=7)
    loaded = store.load_draft('doc-1', 'layout.json')
    assert loaded['saved_content_hash'] == 'abc123'
    assert loaded['revision'] == 7
    assert loaded['draft_version'] == recovery.DRAFT_VERSION


def test_load_returns_none_for_missing_or_mismatched_draft(tmp_path):
    store = _recovery(tmp_path)
    assert store.load_draft('doc-1', 'layout.json') is None
    _save(store)
    assert store.load_draft('doc-2', 'layout.json') is None
    assert store.load_draft('doc-1', 'other.json') is None


def test_document_without_id_is_isolated_by_source_filename(tmp_path):
    store = _recovery(tmp_path)
    _save(store, document_id=None, source_filename='a.json')
    _save(store, document={'id': None, 'name': 'B'}, document_id=None,
          source_filename='b.json')
    first = store.load_draft(source_filename='a.json')
    second = store.load_draft(source_filename='b.json')
    assert first['document']['name'] == 'Draft'
    assert second['document']['name'] == 'B'
    assert len(store.list_drafts()) == 2


def test_list_drafts_sorted_newest_first_and_ignores_corrupt_files(tmp_path):
    store = _recovery(tmp_path)
    _save(store, document=DOC, source_filename='first.json', updated_at='2026-01-01T00:00:00+00:00')
    _save(store, document=OTHER, document_id='doc-2', source_filename='second.json',
          updated_at='2026-02-01T00:00:00+00:00')
    corrupt = store.drafts_dir / 'broken.draft.json'
    corrupt.write_text('{not json', encoding='utf-8')
    other_corrupt = store.drafts_dir / 'wrong.draft.json'
    other_corrupt.write_text(json.dumps([1, 2, 3]), encoding='utf-8')
    entries = store.list_drafts()
    assert [entry['source_filename'] for entry in entries] == ['second.json', 'first.json']
    assert all(entry.get('error') is None for entry in entries)
    corrupt_entries = store.list_drafts(include_corrupt=True)
    errors = [entry for entry in corrupt_entries if entry.get('error')]
    assert {entry['path'].name for entry in errors} == {'broken.draft.json',
                                                       'wrong.draft.json'}


# ---------------------------------------------------------------------------
# Atomicity / interrupted writes
# ---------------------------------------------------------------------------

def test_interrupted_write_leaves_previous_draft_intact(tmp_path, monkeypatch):
    store = _recovery(tmp_path)
    _save(store, document=DOC)
    path = store.draft_path('doc-1', 'layout.json')

    def failing_replace(source, target):
        raise OSError('simulated interrupted write')

    monkeypatch.setattr(recovery.os, 'replace', failing_replace)
    with pytest.raises(OSError):
        _save(store, document={'id': 'doc-1', 'name': 'Newer'})
    monkeypatch.undo()
    loaded = store.load_draft('doc-1', 'layout.json')
    assert loaded['document']['name'] == 'Draft'  # previous draft preserved
    assert path.is_file()
    # No temporary files are left behind.
    assert not [name for name in os.listdir(store.drafts_dir) if name.endswith('.tmp')]


def test_failed_first_write_leaves_no_partial_draft(tmp_path, monkeypatch):
    store = _recovery(tmp_path)
    monkeypatch.setattr(recovery.os, 'replace',
                        lambda source, target: (_ for _ in ()).throw(OSError('boom')))
    with pytest.raises(OSError):
        _save(store)
    assert store.load_draft('doc-1', 'layout.json') is None
    assert list(store.drafts_dir.glob('*')) == []


def test_write_payload_never_overwrites_the_saved_layout(tmp_path):
    store = _recovery(tmp_path)
    templates = tmp_path / 'templates'
    templates.mkdir()
    saved = templates / 'layout.json'
    saved.write_text(json.dumps({'schema_version': 2, 'name': 'Saved'}), encoding='utf-8')
    original = saved.read_bytes()
    _save(store)
    saved.write_text(json.dumps({'schema_version': 3, 'id': 'doc-1'}), encoding='utf-8')
    assert saved.read_bytes() != original  # the model owns template writes, not recovery
    # Recovery only touches its own root.
    assert not (templates / 'editor-recovery').exists()
    assert all(store.root in path.parents for path in store.drafts_dir.glob('*'))


# ---------------------------------------------------------------------------
# Discard semantics
# ---------------------------------------------------------------------------

def test_discard_removes_only_the_matching_draft(tmp_path):
    store = _recovery(tmp_path)
    _save(store)
    _save(store, document=OTHER, document_id='doc-2', source_filename='other.json')
    assert store.discard('doc-1', 'layout.json') is True
    assert store.load_draft('doc-1', 'layout.json') is None
    assert store.load_draft('doc-2', 'other.json') is not None
    assert store.discard('doc-1', 'layout.json') is False


def test_discard_with_only_a_source_filename_clears_that_document(tmp_path):
    store = _recovery(tmp_path)
    _save(store, document_id=None, source_filename='untitled.json')
    assert store.discard(source_filename='untitled.json') is True
    assert store.list_drafts() == []


def test_discard_keeps_corrupt_entries_removable(tmp_path):
    store = _recovery(tmp_path)
    store.drafts_dir.mkdir(parents=True, exist_ok=True)
    corrupt = store.drafts_dir / 'broken.draft.json'
    corrupt.write_text('nope', encoding='utf-8')
    entries = store.list_drafts(include_corrupt=True)
    assert entries and entries[0]['error']
    store.discard_path(entries[0]['path'])
    assert not corrupt.exists()
    assert store.list_drafts(include_corrupt=True) == []


# ---------------------------------------------------------------------------
# Legacy backup (v1/v2 -> v3 explicit save)
# ---------------------------------------------------------------------------

def test_backup_legacy_copies_original_once_and_never_modifies_it(tmp_path):
    store = _recovery(tmp_path)
    templates = tmp_path / 'templates'
    templates.mkdir()
    source = templates / 'legacy layout.json'
    source.write_text('{"name": "Legacy"}', encoding='utf-8')
    original = source.read_bytes()
    first = store.backup_legacy(source)
    assert first.is_file()
    assert first.read_bytes() == original
    assert source.read_bytes() == original
    # A second backup of identical content does not create a duplicate.
    second = store.backup_legacy(source)
    assert second == first
    assert len(list(store.legacy_backups_dir.iterdir())) == 1


def test_backup_legacy_keeps_distinct_versions(tmp_path):
    store = _recovery(tmp_path)
    source = tmp_path / 'legacy.json'
    source.write_text('{"v": 1}', encoding='utf-8')
    first = store.backup_legacy(source)
    source.write_text('{"v": 2}', encoding='utf-8')
    second = store.backup_legacy(source)
    assert first != second
    assert json.loads(first.read_text())['v'] == 1
    assert json.loads(second.read_text())['v'] == 2
    assert source.read_text() == '{"v": 2}'


def test_backup_legacy_failure_keeps_original_intact(tmp_path, monkeypatch):
    store = _recovery(tmp_path)
    source = tmp_path / 'legacy.json'
    source.write_text('{"v": 1}', encoding='utf-8')

    def failing_replace(source_path, target_path):
        raise OSError('disk full')

    monkeypatch.setattr(recovery.os, 'replace', failing_replace)
    with pytest.raises(OSError):
        store.backup_legacy(source)
    monkeypatch.undo()
    assert source.read_text() == '{"v": 1}'
    assert list(store.legacy_backups_dir.glob('*')) == []


# ---------------------------------------------------------------------------
# Debounced writer (UI drives tick from Kivy Clock; fully deterministic here)
# ---------------------------------------------------------------------------

def test_debounced_writer_coalesces_rapid_edits(tmp_path):
    store = _recovery(tmp_path)
    writer = DebouncedDraftWriter(store, interval=0.75, max_delay=3.0)
    assert writer.pending is False
    assert writer.request('doc-1', 'layout.json', {'name': 'v1'}, now=0.0) is True
    assert writer.pending is True
    # Before the interval elapses nothing is written.
    assert writer.tick(now=0.3) is False
    assert store.load_draft('doc-1', 'layout.json') is None
    # A newer edit replaces the pending payload (only the latest is written).
    writer.request('doc-1', 'layout.json', {'name': 'v2'}, now=0.5)
    assert writer.tick(now=0.6) is False
    assert writer.tick(now=1.3) is True
    loaded = store.load_draft('doc-1', 'layout.json')
    assert loaded['document']['name'] == 'v2'
    # Nothing left to write.
    assert writer.pending is False
    assert writer.tick(now=2.0) is False


def test_debounced_writer_flushes_pending_edits(tmp_path):
    store = _recovery(tmp_path)
    writer = DebouncedDraftWriter(store, interval=10.0)
    writer.request('doc-1', 'layout.json', {'name': 'pending'}, now=0.0)
    assert writer.tick(now=1.0) is False
    assert writer.flush(now=1.0) is True
    assert store.load_draft('doc-1', 'layout.json')['document']['name'] == 'pending'
    assert writer.flush(now=2.0) is False  # nothing pending


def test_debounced_writer_forces_write_after_max_delay(tmp_path):
    store = _recovery(tmp_path)
    writer = DebouncedDraftWriter(store, interval=5.0, max_delay=2.0)
    writer.request('doc-1', 'layout.json', {'name': 'v1'}, now=0.0)
    writer.tick(now=1.0)
    writer.request('doc-1', 'layout.json', {'name': 'v2'}, now=1.0)
    # Continuous edits still cannot postpone the write beyond max_delay.
    assert writer.tick(now=2.1) is True
    assert store.load_draft('doc-1', 'layout.json')['document']['name'] == 'v2'


def test_debounced_writer_write_failure_keeps_pending(tmp_path, monkeypatch):
    store = _recovery(tmp_path)
    writer = DebouncedDraftWriter(store, interval=0.1)
    writer.request('doc-1', 'layout.json', {'name': 'v1'}, now=0.0)

    monkeypatch.setattr(recovery.os, 'replace',
                        lambda source, target: (_ for _ in ()).throw(OSError('boom')))
    with pytest.raises(OSError):
        writer.tick(now=1.0)
    monkeypatch.undo()
    assert writer.pending is True
    assert writer.tick(now=2.0) is True
    assert store.load_draft('doc-1', 'layout.json')['document']['name'] == 'v1'


def test_debounced_writer_clear_drops_pending_edits(tmp_path):
    store = _recovery(tmp_path)
    writer = DebouncedDraftWriter(store, interval=1.0)
    writer.request('doc-1', 'layout.json', {'name': 'v1'}, now=0.0)
    writer.clear()
    assert writer.pending is False
    assert writer.flush(now=5.0) is False
    assert store.load_draft('doc-1', 'layout.json') is None
