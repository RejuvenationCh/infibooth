"""TDD tests for the InfiBooth -> Framedays framed-only sharing pipeline."""

import io
import json
import os
from pathlib import Path
from PIL import Image as PILImage


def test_parse_framedays_share_url_extracts_token_folder_and_upload_url():
    from libs.photo_exports import parse_framedays_share_url

    parsed = parse_framedays_share_url('https://framedays.com/s/fixtureShare0001?folder=Dokum')
    assert parsed['share_url'] == 'https://framedays.com/s/fixtureShare0001?folder=Dokum'
    assert parsed['share_token'] == 'fixtureShare0001'
    assert parsed['folder'] == 'Dokum'
    assert parsed['upload_url'] == 'https://framedays.com/api/booth/upload'

    assert parse_framedays_share_url('') is None
    assert parse_framedays_share_url('not-a-url') is None


def test_export_web_framed_copy_resizes_atomically_to_max_edge(tmp_path):
    from libs.photo_exports import export_web_framed_copy

    src = tmp_path / 'collage.jpg'
    PILImage.new('RGB', (3000, 2000), (40, 120, 200)).save(src, format='JPEG', quality=95)
    dst = tmp_path / 'web' / 'framed.jpg'

    out = export_web_framed_copy(src, dst, max_edge=1800, quality=85)
    assert out == dst
    assert dst.is_file()
    with PILImage.open(dst) as img:
        assert max(img.size) == 1800
        assert img.size == (1800, 1200)


def test_public_upload_adapter_sends_framedays_headers_with_static_link(tmp_path, monkeypatch):
    from libs.delivery import PublicLink

    photo = tmp_path / 'collage_web.jpg'
    photo.write_bytes(b'\xff\xd8\xff\xe0fake-jpeg')
    monkeypatch.setenv('TEST_FRAMEDAYS_TOKEN', 'secret-booth-token')

    captured = {}

    class FakeResp:
        status = 201
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(req, timeout=30.0):
        captured['url'] = req.full_url
        captured['method'] = req.get_method()
        captured['headers'] = {k.lower(): v for k, v in req.header_items()}
        captured['body'] = req.data
        return FakeResp()

    adapter = PublicLink(
        {
            'base_url': 'https://framedays.com',
            'upload_url': 'https://framedays.com/api/booth/upload',
            'upload_token_env': 'TEST_FRAMEDAYS_TOKEN',
        },
        urlopen=fake_urlopen,
    )
    assert adapter.available() is True

    result = adapter.deliver({
        'id': 'job1',
        'output_path': str(photo),
        'link': 'https://framedays.com/s/fixtureShare0001?folder=Dokum',
        'payload': {
            'filename': '2026-11-30_10-00-00Z-sess1.jpg',
            'share_token': 'fixtureShare0001',
            'folder': 'Dokum',
        },
    })
    assert result.state == 'delivered'
    assert result.provider_ref == 'https://framedays.com/s/fixtureShare0001?folder=Dokum'
    assert captured['url'] == 'https://framedays.com/api/booth/upload'
    assert captured['method'] == 'PUT'
    assert captured['headers']['authorization'] == 'Bearer secret-booth-token'
    assert captured['headers']['x-photo-filename'] == '2026-11-30_10-00-00Z-sess1.jpg'
    assert captured['headers']['x-share-token'] == 'fixtureShare0001'
    assert captured['headers']['x-photo-folder'] == 'Dokum'
    assert captured['body'] == b'\xff\xd8\xff\xe0fake-jpeg'


def test_enqueue_framed_share_mirrors_and_enqueues_only_framed_photo(tmp_path):
    from libs.delivery import Outbox
    import photoboothapp

    session_dir = tmp_path / 'session'
    (session_dir / 'outputs').mkdir(parents=True)
    framed = session_dir / 'outputs' / 'collage.jpg'
    PILImage.new('RGB', (2400, 1600), (10, 200, 100)).save(framed, format='JPEG', quality=95)

    class FakeSession:
        id = 'sess1234'
        event_id = 'evt5678'
        event_snapshot = {'name': 'Wedding'}
        directory = session_dir
        data = {'created_at': '2026-11-30T02:00:00+00:00', 'captures': [{'original': 'originals/00.jpg'}]}

        def output_path(self, name):
            return session_dir / 'outputs' / name

    sync_dir = tmp_path / 'drive_framed'
    outbox = Outbox(tmp_path / 'outbox.json')

    app = photoboothapp.PhotoboothApp.__new__(photoboothapp.PhotoboothApp)
    app.FRAMEDAYS_SHARE_URL = 'https://framedays.com/s/fixtureShare0001?folder=Dokum'
    app.FRAMED_SYNC_DIRECTORY = str(sync_dir)
    app.PUBLIC_UPLOAD_SETTINGS = {
        'upload_url': 'https://framedays.com/api/booth/upload',
        'token_env': 'PHOTOBOOTH_UPLOAD_TOKEN',
        'max_edge': 1800,
        'share_token': 'fixtureShare0001',
        'folder': 'Dokum',
    }
    app.delivery_outbox = outbox

    app._enqueue_framed_share(FakeSession(), framed)
    from test_app_integration import FakeI18n
    app.i18n = FakeI18n()
    session = FakeSession()
    assert app._build_share_state(session)['url'] is None
    outbox.mark_delivered(outbox.jobs()[0]['id'])
    assert app._build_share_state(session)['url'] == app.FRAMEDAYS_SHARE_URL
    session.event_snapshot = {'settings': {'share_enabled': False}}
    app.FRAMED_SYNC_DIRECTORY = str(tmp_path / 'disabled')
    app._enqueue_framed_share(session, framed)
    assert not (tmp_path / 'disabled').exists()
    assert app._build_share_state(session)['url'] is None

    # Only the single framed web JPEG is mirrored (no originals folder/files).
    mirrored = list(sync_dir.rglob('*'))
    assert len(mirrored) == 1
    assert mirrored[0].name == '2026-11-30_02-00-00Z-sess1234.jpg'
    with PILImage.open(mirrored[0]) as img:
        assert max(img.size) == 1800

    # Exactly one framed-only public_link job enqueued in outbox.
    jobs = outbox.jobs()
    assert len(jobs) == 1
    assert jobs[0]['channel'] == 'public_link'
    assert jobs[0]['output_path'].endswith('collage_web.jpg')
    assert jobs[0]['link'] == 'https://framedays.com/s/fixtureShare0001?folder=Dokum'
    assert jobs[0]['payload']['share_token'] == 'fixtureShare0001'
    assert jobs[0]['payload']['folder'] == 'Dokum'
    assert jobs[0]['payload']['filename'] == '2026-11-30_02-00-00Z-sess1234.jpg'
