"""Packaged interrupted-edit recovery acceptance.

Two invocations with the same isolated PHOTOBOOTH_DATA_ROOT:

* ``--recovery-check-write DIR``: open the native editor, author a draft, persist the
  debounced recovery draft, then exit abruptly (no graceful shutdown/save) to simulate
  an interrupted edit.
* ``--recovery-check-read DIR``: start a fresh app process, load the recovery draft via
  the real EditorRecovery/LayoutEditorModel path, verify its content, then discard it.
"""

from __future__ import annotations

import json
import os
import traceback

from libs import app_paths

DRAFT_TEXT = 'Interrupted recovery draft'


def _report(output_dir, name, results):
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, name)
    with open(path, 'w', encoding='utf-8') as handle:
        json.dump(results, handle, indent=2, default=str)
    print('RECOVERY_CHECK_JSON ' + json.dumps(results, default=str), flush=True)
    return path


def run_recovery_write(app, output_dir):
    from libs.screens import ScreenMgr
    results = {'kind': 'recovery-check-write', 'ok': False, 'data_root': str(app_paths.data_root())}
    try:
        app.transition_to(ScreenMgr.LAYOUT_EDITOR)
        screen = app.sm.get_screen(ScreenMgr.LAYOUT_EDITOR)
        screen._force_layout()
        screen._new_layout()
        screen.on_add_photo()
        screen.on_add_text()
        text_layer = screen.model.selected_layers()[0]
        screen.text_content_input.text = DRAFT_TEXT
        screen.on_apply_text()
        screen.name_input.text = 'Interrupted Draft Layout'
        screen.on_apply_name()
        screen.model.flush_recovery()
        drafts = screen.model.list_recovery_drafts()
        assert drafts, 'recovery draft was not persisted'
        entry = screen.model.find_recovery_draft()
        assert entry is not None
        payload = entry.get('document') if isinstance(entry, dict) else None
        results.update({
            'ok': True,
            'document_id': screen.model.document.id,
            'filename': screen.model.filename,
            'drafts': len(drafts),
            'has_text': any(layer.get('type') == 'text' and layer.get('text') == DRAFT_TEXT
                            for layer in (payload or {}).get('layers', [])),
        })
        _report(output_dir, 'recovery-write.json', results)
        os._exit(0)
    except Exception as exc:
        results['error'] = f'{type(exc).__name__}: {exc}'
        results['traceback'] = traceback.format_exc()
        _report(output_dir, 'recovery-write.json', results)
        return 1


def run_recovery_read(app, output_dir):
    from libs.editor_recovery import EditorRecovery
    from libs.layout_document import load_document, validate_document
    from libs.layout_editor_model import LayoutEditorModel
    results = {'kind': 'recovery-check-read', 'ok': False, 'data_root': str(app_paths.data_root())}
    try:
        recovery = EditorRecovery()
        drafts = recovery.list_drafts()
        results['drafts'] = len(drafts)
        assert drafts, 'no recovery drafts found after interrupted edit'
        entry = None
        loaded = None
        for candidate in drafts:
            payload = recovery.load_draft(candidate.get('document_id'),
                                          candidate.get('source_filename'))
            if isinstance(payload, dict) and DRAFT_TEXT in json.dumps(
                    payload.get('document') or {}, default=str):
                entry, loaded = candidate, payload
                break
        assert entry is not None, 'interrupted-editor draft not found'
        assert isinstance(loaded, dict) and isinstance(loaded.get('document'), dict)
        document = load_document(loaded['document'], source_filename=entry.get('source_filename'))
        assert not validate_document(document), validate_document(document)
        assert any(layer.type == 'text' and layer.text == DRAFT_TEXT for layer in document.layers)
        # The real editor model must be able to restore the same draft (widget path).
        model = LayoutEditorModel(templates_dir=app_paths.templates_dir())
        model_draft = model.list_recovery_drafts()
        restored = None
        for candidate in model_draft:
            if candidate.get('document_id') == entry.get('document_id'):
                restored = candidate
                break
        assert restored is not None
        results.update({'ok': True, 'layers': len(document.layers),
                        'document_id': document.id,
                        'source_filename': entry.get('source_filename'),
                        'restored_via_editor_model': True})
        for candidate in drafts:
            recovery.discard(candidate.get('document_id'), candidate.get('source_filename'))
    except Exception as exc:
        results['error'] = f'{type(exc).__name__}: {exc}'
        results['traceback'] = traceback.format_exc()
    _report(output_dir, 'recovery-read.json', results)
    return 0 if results.get('ok') else 1
