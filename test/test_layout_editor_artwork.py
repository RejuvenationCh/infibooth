"""Regression: legacy relative-path artwork resolves for native proof == booth final.

Audit finding 4 (AUDIT_49B5771_LAYERED_MILESTONE.md): v1/v2 layouts can reference
artwork by relative filename. The editor model used to store only a portable
basename in ``LayoutDocument.source_filename``, so the renderer resolved the
reference against the process CWD and produced a blank proof while the booth's
full-path render showed the artwork.

The model now carries a validated *absolute* runtime source path (inside the
writable templates directory) for loaded/saved/duplicated/recovered documents.
That path is never serialized: stored v3 JSON and recovery drafts keep only
portable relative references/basenames.
"""

import json
import os
import time

import numpy as np
import pytest
from PIL import Image

from libs import layout_document
from libs.layer_renderer import last_render_warnings
from libs.layout_editor_model import LayoutEditorModel
from libs.template_collage import TemplateCollage

ART_BGR = [0, 190, 0]
PHOTO_BGR = [255, 0, 0]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _templates(tmp_path):
    directory = tmp_path / 'templates'
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _artwork(templates_dir, name='art.png', colour=(0, 190, 0)):
    path = templates_dir / name
    Image.new('RGB', (100, 100), colour).save(path)
    return path


def _sample_photo(tmp_path, colour=(0, 0, 255)):
    path = tmp_path / 'sample-photo.png'
    Image.new('RGB', (100, 100), colour).save(path)
    return str(path)


def _legacy_file(templates_dir, schema_version=2, with_photo=True):
    _artwork(templates_dir)
    data = {
        'name': 'Legacy Artwork',
        'page': {'width': 600, 'height': 900},
        'photos': ([{'x': 300, 'y': 450, 'width': 300, 'height': 450}]
                   if with_photo else []),
        'background': 'art.png',
        'print_params': {},
    }
    if schema_version is not None:
        data['schema_version'] = schema_version
    path = templates_dir / 'legacy.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    return path, data


def _model(tmp_path, sample_images=()):
    return LayoutEditorModel(
        templates_dir=tmp_path / 'templates',
        sample_images=list(sample_images),
        recovery_dir=tmp_path / 'editor-recovery',
    )


def _proof(model):
    """The editor's composition proof (sample photos, current document)."""
    return model.render_preview(force=True).copy()


def _booth_final(template_path, image_paths=()):
    """What the booth renders for the stored file (real TemplateCollage path)."""
    return TemplateCollage(str(template_path)).assemble(list(image_paths))


def _stored(model, filename):
    return json.loads((model.templates_dir / filename).read_text(encoding='utf-8'))


# ---------------------------------------------------------------------------
# Load -> proof == saved-v3 booth final, from a foreign CWD
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('schema_version', [None, 1, 2])
def test_legacy_relative_artwork_proof_equals_booth_final(tmp_path, monkeypatch,
                                                          schema_version):
    templates = _templates(tmp_path)
    _legacy_file(templates, schema_version=schema_version)
    sample = _sample_photo(tmp_path)
    foreign = tmp_path / 'foreign-cwd'
    foreign.mkdir()
    monkeypatch.chdir(foreign)

    model = _model(tmp_path, sample_images=[sample])
    model.load('legacy.json')

    # Runtime-only absolute base inside templates_dir, portable filename unchanged.
    assert model.filename == 'legacy.json'
    runtime = model.document.source_filename
    assert runtime is not None and os.path.isabs(runtime)
    assert os.path.dirname(runtime) == str(templates.resolve())

    proof = _proof(model)
    # Background artwork shows instead of a blank page; no missing-reference warning.
    assert proof[5, 5].tolist() == ART_BGR
    assert proof[600, 450].tolist() == PHOTO_BGR  # capture photo over artwork
    assert last_render_warnings() == []
    assert np.array_equal(proof, model.render_with_images(model.sample_image_paths()))

    saved = model.save()
    assert saved == 'legacy.json'
    raw = _stored(model, saved)
    assert raw['schema_version'] == 3
    asset_entries = list(raw['assets'].values())
    assert asset_entries == [{'kind': 'reference', 'filename': 'art.png'}]
    # The absolute runtime base / development path is never serialized.
    text = (templates / saved).read_text(encoding='utf-8')
    assert str(tmp_path) not in text
    assert 'source_filename' not in raw

    final = _booth_final(templates / saved, model.sample_image_paths())
    assert final[5, 5].tolist() == ART_BGR
    assert np.array_equal(proof, final)


def test_reopened_saved_v3_reference_artwork_proof_equals_booth_final(tmp_path,
                                                                      monkeypatch):
    templates = _templates(tmp_path)
    _legacy_file(templates)
    sample = _sample_photo(tmp_path)
    model = _model(tmp_path, sample_images=[sample])
    model.load('legacy.json')
    filename = model.save()

    foreign = tmp_path / 'elsewhere'
    foreign.mkdir()
    monkeypatch.chdir(foreign)
    reopened = _model(tmp_path, sample_images=[sample])
    reopened.load(filename)
    assert reopened.document.source_filename is not None
    assert os.path.isabs(reopened.document.source_filename)

    proof = _proof(reopened)
    assert proof[5, 5].tolist() == ART_BGR
    final = _booth_final(templates / filename, reopened.sample_image_paths())
    assert np.array_equal(proof, final)


def test_duplicate_and_save_as_keep_portable_reference_and_proof(tmp_path, monkeypatch):
    templates = _templates(tmp_path)
    _legacy_file(templates)
    sample = _sample_photo(tmp_path)
    foreign = tmp_path / 'foreign'
    foreign.mkdir()
    monkeypatch.chdir(foreign)

    model = _model(tmp_path, sample_images=[sample])
    model.load('legacy.json')
    model.set_name('Duplicated Artwork')
    duplicate = model.duplicate_layout(switch=True)
    assert duplicate != 'legacy.json'
    assert model.filename == duplicate
    assert model.document.source_filename is not None
    assert os.path.isabs(model.document.source_filename)
    proof = _proof(model)
    assert proof[5, 5].tolist() == ART_BGR
    duplicate_raw = _stored(model, duplicate)
    assert list(duplicate_raw['assets'].values()) == [
        {'kind': 'reference', 'filename': 'art.png'}]
    assert str(tmp_path) not in (templates / duplicate).read_text(encoding='utf-8')
    assert np.array_equal(proof, _booth_final(templates / duplicate,
                                              model.sample_image_paths()))

    copy = model.save_as_copy()
    assert copy != duplicate
    assert model.filename == copy
    assert _stored(model, copy)['assets']
    copy_proof = _proof(model)
    assert copy_proof[5, 5].tolist() == ART_BGR
    assert np.array_equal(copy_proof, _booth_final(templates / copy,
                                                   model.sample_image_paths()))


# ---------------------------------------------------------------------------
# Crash recovery keeps resolving relative artwork, with portable draft payloads
# ---------------------------------------------------------------------------

def test_recovery_draft_restore_resolves_relative_artwork(tmp_path, monkeypatch):
    templates = _templates(tmp_path)
    _legacy_file(templates)
    sample = _sample_photo(tmp_path)
    model = _model(tmp_path, sample_images=[sample])
    model.load('legacy.json')
    model.set_name('Unsaved Artwork Edit')
    model.request_recovery_draft()
    model.tick_recovery(now=time.time() + 10)
    entries = model.recovery.list_drafts()
    assert len(entries) == 1
    entry = entries[0]
    # Draft identity/key stays portable: basename only, references stay relative.
    assert entry['source_filename'] == 'legacy.json'
    payload = model.recovery.load_draft('legacy.json' if entry['document_id'] is None
                                        else entry['document_id'],
                                        entry['source_filename'])
    assert list(payload['document']['assets'].values()) == [
        {'kind': 'reference', 'filename': 'art.png'}]
    assert str(tmp_path) not in json.dumps(payload['document'])

    foreign = tmp_path / 'crash-cwd'
    foreign.mkdir()
    monkeypatch.chdir(foreign)
    recovered = _model(tmp_path, sample_images=[sample])
    assert recovered.load_recovery_draft(entry) is True
    assert recovered.document.name == 'Unsaved Artwork Edit'
    proof = _proof(recovered)
    assert proof[5, 5].tolist() == ART_BGR
    assert last_render_warnings() == []
    # Saving the recovered document keeps the same portable reference and still
    # equals the booth's final render.
    saved = recovered.save()
    assert np.array_equal(proof, _booth_final(templates / saved,
                                              recovered.sample_image_paths()))


def test_recovery_into_loaded_document_resolves_artwork(tmp_path, monkeypatch):
    templates = _templates(tmp_path)
    _legacy_file(templates)
    sample = _sample_photo(tmp_path)
    model = _model(tmp_path, sample_images=[sample])
    model.load('legacy.json')
    model.set_name('Edited Before Crash')
    model.request_recovery_draft()
    model.tick_recovery(now=time.time() + 10)
    draft = model.find_recovery_draft()
    assert draft is not None

    # Simulate reopening the saved layout after a crash, from a foreign CWD.
    foreign = tmp_path / 'reopen-cwd'
    foreign.mkdir()
    monkeypatch.chdir(foreign)
    reopened = _model(tmp_path, sample_images=[sample])
    reopened.load('legacy.json')
    assert reopened.recover_draft(draft) is True
    assert reopened.document.name == 'Edited Before Crash'
    proof = _proof(reopened)
    assert proof[5, 5].tolist() == ART_BGR


def test_relative_artwork_in_subdirectory_resolves(tmp_path, monkeypatch):
    templates = _templates(tmp_path)
    images = templates / 'images'
    images.mkdir()
    Image.new('RGB', (80, 40), (0, 190, 0)).save(images / 'frame.png')
    data = {
        'schema_version': 2, 'name': 'Subdir Artwork',
        'page': {'width': 600, 'height': 900}, 'photos': [],
        'foreground': 'images/frame.png',
    }
    (templates / 'subdir.json').write_text(json.dumps(data), encoding='utf-8')
    foreign = tmp_path / 'subdir-cwd'
    foreign.mkdir()
    monkeypatch.chdir(foreign)
    model = _model(tmp_path)
    model.load('subdir.json')
    proof = _proof(model)
    assert proof[5, 5].tolist() != [255, 255, 255]
    assert last_render_warnings() == []
    saved = model.save()
    assert _stored(model, saved)['assets'][next(iter(_stored(model, saved)['assets']))][
        'filename'] == 'images/frame.png'
    final = _booth_final(templates / saved)
    assert np.array_equal(proof, final)


# ---------------------------------------------------------------------------
# Missing artwork still warns explicitly (no silent substitution)
# ---------------------------------------------------------------------------

def test_missing_reference_artwork_warns_explicitly_and_proof_equals_final(
        tmp_path, monkeypatch):
    templates = _templates(tmp_path)
    art = _artwork(templates)
    data = {
        'schema_version': 2, 'name': 'Missing Artwork',
        'page': {'width': 600, 'height': 900}, 'photos': [],
        'background': 'art.png',
    }
    (templates / 'missing.json').write_text(json.dumps(data), encoding='utf-8')
    art.unlink()

    foreign = tmp_path / 'no-art-cwd'
    foreign.mkdir()
    monkeypatch.chdir(foreign)
    model = _model(tmp_path)
    model.load('missing.json')
    proof = model.render_preview(force=True)
    warnings = last_render_warnings()
    assert proof[5, 5].tolist() == [255, 255, 255]  # nothing substituted silently
    assert warnings, 'missing reference artwork must warn explicitly'
    joined = ' | '.join(warnings).lower()
    assert 'not found' in joined or 'missing' in joined or 'unreadable' in joined
    assert str(templates) in ' | '.join(warnings)  # correct resolution base attempted

    saved = model.save()
    stored = _stored(model, saved)
    assert list(stored['assets'].values()) == [{'kind': 'reference', 'filename': 'art.png'}]
    final = _booth_final(templates / saved)
    assert final[5, 5].tolist() == [255, 255, 255]
    assert np.array_equal(proof, final)


# ---------------------------------------------------------------------------
# Embedded assets are unaffected, and runtime bases are validated
# ---------------------------------------------------------------------------

def test_embedded_asset_proof_equals_booth_final_from_foreign_cwd(tmp_path, monkeypatch):
    templates = _templates(tmp_path)
    art = _artwork(tmp_path, 'embedded.png', colour=(30, 90, 160))
    model = _model(tmp_path)
    model.new_layout(600, 900, name='Embedded')
    asset_id = model.import_asset(art)
    model.add_image_layer(asset_id, x=0, y=0, width=600, height=900, fit='stretch')
    saved = model.save()

    foreign = tmp_path / 'embedded-cwd'
    foreign.mkdir()
    monkeypatch.chdir(foreign)
    reopened = _model(tmp_path)
    reopened.load(saved)
    proof = _proof(reopened)
    assert proof[5, 5].tolist() == [160, 90, 30]
    assert last_render_warnings() == []
    final = _booth_final(templates / saved)
    assert np.array_equal(proof, final)
    raw = _stored(reopened, saved)
    assert list(raw['assets'].values())[0]['data'].startswith('data:image/png;base64,')
    assert str(tmp_path) not in (templates / saved).read_text(encoding='utf-8')


def test_runtime_source_path_is_validated_inside_templates_dir(tmp_path):
    model = _model(tmp_path)
    templates = (tmp_path / 'templates')
    assert model._runtime_source_path('anything.json') == str(
        (templates / 'anything.json').resolve())
    assert model._runtime_source_path('../escape.json') is None
    assert model._runtime_source_path('/etc/passwd') is None
    assert model._runtime_source_path('sub/../../escape.json') is None
    assert model._runtime_source_path(None) is None
    assert model._runtime_source_path('') is None


def test_portable_source_path_does_not_leak_into_storage(tmp_path):
    templates = _templates(tmp_path)
    _legacy_file(templates)
    model = _model(tmp_path)
    model.load('legacy.json')
    storage = layout_document.to_storage(model.document)
    assert 'source_filename' not in storage
    json_text = json.dumps(storage)
    assert str(tmp_path) not in json_text
    assert str(templates) not in json_text
