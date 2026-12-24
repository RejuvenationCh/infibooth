"""Accessible photo copies never replace the authoritative session library."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from libs import app_paths
from libs import photo_exports
from test_operator_session import make_operator_session, capture


def populated(tmp_path):
    _, _, session = make_operator_session(tmp_path)
    for i in range(4):
        capture(session, i, source=i % 3)
    session.output_path('collage.jpg').write_bytes(b'finished framed JPEG')
    return session


def test_exports_separate_framed_and_every_original_including_retakes(tmp_path):
    session = populated(tmp_path)
    before = {p: p.read_bytes() for p in session.directory.rglob('*') if p.is_file()}
    paths = photo_exports.export_session_photos(session, tmp_path / 'Photos')
    assert paths['framed'].parent.name == 'Framed photos'
    assert paths['originals'].parent.name == 'Camera originals'
    assert paths['framed'].read_bytes() == b'finished framed JPEG'
    assert len(list(paths['originals'].iterdir())) == 4
    for entry in session.data['captures']:
        original = session.resolve(entry['original'])
        assert (paths['originals'] / original.name).read_bytes() == original.read_bytes()
    assert all(p.read_bytes() == data for p, data in before.items())
    assert photo_exports.export_session_photos(session, tmp_path / 'Photos') == paths


def test_existing_different_copy_is_preserved_and_reported(tmp_path):
    session = populated(tmp_path)
    paths = photo_exports.export_session_photos(session, tmp_path / 'Photos')
    paths['framed'].write_bytes(b'operator edited this image')
    with pytest.raises(FileExistsError):
        photo_exports.export_session_photos(session, tmp_path / 'Photos')
    assert paths['framed'].read_bytes() == b'operator edited this image'


def test_export_failure_keeps_actual_app_finish_retryable(tmp_path, monkeypatch):
    from photoboothapp import PhotoboothApp
    from libs import operator_session
    session = populated(tmp_path)
    session.output_path('collage.jpg').unlink()
    (session.directory / 'layout.json').write_text('{}')
    session.set_layout_file('layout.json')
    app = SimpleNamespace(_active_session=session,
                          PHOTO_EXPORT_DIRECTORY=str(tmp_path / 'Photos'),
                          _build_share_state=lambda _: None)
    monkeypatch.setattr(operator_session, 'render_frozen_collage',
                        lambda session, path, **kw: Path(path).write_bytes(b'framed'))
    real_copy = photo_exports._copy_once
    def fail_copy(*args):
        raise OSError('disk full')
    monkeypatch.setattr(photo_exports, '_copy_once', fail_copy)
    with pytest.raises(OSError, match='disk full'):
        PhotoboothApp.operator_finish_session(app, session)
    assert session.status == 'active'
    assert len(session.data['captures']) == 4
    monkeypatch.setattr(photo_exports, '_copy_once', real_copy)
    PhotoboothApp.operator_finish_session(app, session)
    assert session.status == 'completed'
    paths = photo_exports.session_photo_paths(session, tmp_path / 'Photos')
    assert paths['framed'].read_bytes() == b'framed'


def test_disk_guard_rejects_disconnected_volume_and_low_space(tmp_path, monkeypatch):
    import shutil
    with pytest.raises(OSError, match='missing'):
        photo_exports.require_space('/Volumes/missing-Infibooth-test/photos', 1)
    monkeypatch.setattr(shutil, 'disk_usage', lambda path: SimpleNamespace(free=50, total=100))
    with pytest.raises(OSError, match='Photos'):
        photo_exports.require_space(tmp_path / 'Photos', 51)


def test_default_export_root_respects_isolated_data_and_normal_mac(monkeypatch, tmp_path):
    monkeypatch.setenv('PHOTOBOOTH_DATA_ROOT', str(tmp_path))
    monkeypatch.setattr(app_paths, 'is_frozen', lambda: True)
    assert app_paths.photo_exports_dir() == tmp_path / 'Photos'
    monkeypatch.delenv('PHOTOBOOTH_DATA_ROOT')
    assert app_paths.photo_exports_dir() == Path.home() / 'Pictures' / 'InfiBooth'
