"""Regression tests for the InfiBooth performance, lightness, security and hygiene audit."""

import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROJECT_PYTHONPATH = os.pathsep.join(filter(None, (str(PROJECT_ROOT), os.environ.get('PYTHONPATH'))))


def test_photoboothapp_import_respects_kivy_no_filelog_and_avoids_kivy_orphan(tmp_path):
    """Importing photoboothapp must honor KIVY_NO_FILELOG=1 and never create kivy_*.txt orphans."""
    env_no_log = os.environ.copy()
    env_no_log['PHOTOBOOTH_DATA_ROOT'] = str(tmp_path / 'no_log')
    env_no_log['KIVY_NO_FILELOG'] = '1'
    env_no_log['KIVY_NO_CONSOLELOG'] = '1'
    env_no_log['KIVY_NO_ARGS'] = '1'
    env_no_log['PYTHONPATH'] = PROJECT_PYTHONPATH

    res = subprocess.run(
        [sys.executable, '-c', 'import photoboothapp'],
        env=env_no_log,
        capture_output=True,
        text=True,
        check=True,
    )
    no_log_dir = tmp_path / 'no_log' / 'logs'
    assert not no_log_dir.exists() or list(no_log_dir.iterdir()) == []

    env_with_log = env_no_log.copy()
    env_with_log['PHOTOBOOTH_DATA_ROOT'] = str(tmp_path / 'with_log')
    env_with_log.pop('KIVY_NO_FILELOG', None)

    subprocess.run(
        [sys.executable, '-c', 'import photoboothapp'],
        env=env_with_log,
        capture_output=True,
        text=True,
        check=True,
    )
    with_log_dir = tmp_path / 'with_log' / 'logs'
    files = [p.name for p in with_log_dir.iterdir() if p.is_file()]
    assert any(name.startswith('photobooth_') for name in files)
    assert not any(name.startswith('kivy_') for name in files), f'Unexpected orphan logs: {files}'


def test_layout_readiness_uses_in_memory_v3_document_without_disk_read(tmp_path, monkeypatch):
    """layout_readiness() must use TemplateCollage._document in memory instead of re-reading disk."""
    import json
    from libs import app_paths
    from libs.template_collage import TemplateCollage
    import photoboothapp

    templates = tmp_path / 'templates'
    templates.mkdir()
    monkeypatch.setattr(app_paths, 'templates_dir', lambda: templates)

    doc = {
        'schema_version': 3, 'id': 'a' * 32, 'name': 'V3', 'page': {'width': 600, 'height': 1800},
        'print_options': {}, 'assets': {},
        'layers': [{
            'id': 'b' * 32, 'type': 'photo', 'name': 'Photo 1', 'x': 10, 'y': 10,
            'width': 200, 'height': 300, 'visible': True, 'source': 0,
            'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0},
        }],
    }
    tpl_path = templates / 'v3.json'
    tpl_path.write_text(json.dumps(doc), encoding='utf-8')
    collage = TemplateCollage(str(tpl_path))

    # Delete the file on disk after loading so any disk read would fail or miss v3.
    tpl_path.unlink()

    app = photoboothapp.PhotoboothApp.__new__(photoboothapp.PhotoboothApp)
    app.print_formats = [collage]
    readiness = app.layout_readiness(0)
    assert readiness['version'] == 3
    assert readiness['captures'] == 1
    assert readiness['visible_photos'] == 1


def test_get_camera_status_skips_cups_printer_ipc():
    """Camera health polling must not invoke CUPS printer IPC on every tick."""
    from libs.device_utils import DeviceUtils
    import photoboothapp

    class FakeCamera:
        def is_healthy(self):
            return True

    class ExplodingPrinter:
        _name = 'DNP'
        def get_status(self):
            raise AssertionError('CUPS printer IPC must not run during camera status polling')

    devices = DeviceUtils.__new__(DeviceUtils)
    cam = FakeCamera()
    devices._preview = cam
    devices._capture = cam
    devices._printer = ExplodingPrinter()
    devices._backend = 'gphoto2'
    devices._model = 'Sony ZV-E10'
    devices._port = 'usb:001,002'

    app = photoboothapp.PhotoboothApp.__new__(photoboothapp.PhotoboothApp)
    app.devices = devices
    app._camera_init_state = 'ready'
    app._camera_settings = None

    status = app.get_camera_status()
    assert status['available'] is True
    assert status['model'] == 'Sony ZV-E10'


def test_cv2_camera_is_healthy_nonblocking_and_preview_loop_sleeps_on_disconnect():
    """Cv2Camera.is_healthy() must not call grab(), and _preview_loop() must sleep on read failure."""
    import threading
    from libs.device_utils import Cv2Camera

    class FakeCapture:
        def __init__(self):
            self.reads = 0
        def isOpened(self):
            return True
        def grab(self):
            raise AssertionError('is_healthy() must not call blocking grab()')
        def read(self):
            self.reads += 1
            return False, None

    cam = Cv2Camera.__new__(Cv2Camera)
    cam._instance = FakeCapture()
    cam._camera_lock = threading.Lock()
    cam._preview_lock = threading.Lock()
    cam._preview_stop = False
    cam._preview_fps = 30
    cam._preview_frame = None
    cam._preview_frame_id = 0

    assert cam.is_healthy() is True

    sleeps = []
    orig_sleep = __import__('time').sleep
    def fake_sleep(seconds):
        sleeps.append(seconds)
        cam._preview_stop = True

    import libs.device_utils as du
    saved_sleep = du.time.sleep
    du.time.sleep = fake_sleep
    try:
        # Stop after 5 iterations if sleep wasn't called so test never hangs.
        orig_read = cam._read_latest_frame
        def bounded_read():
            if cam._instance.reads >= 5:
                cam._preview_stop = True
            return orig_read()
        cam._read_latest_frame = bounded_read
        cam._preview_loop()
    finally:
        du.time.sleep = saved_sleep

    assert len(sleeps) >= 1, '_preview_loop spun without sleeping when read() returned False'


def test_template_collage_get_preview_closes_mkstemp_fd(tmp_path, monkeypatch):
    """TemplateCollage.get_preview() must close the OS fd returned by tempfile.mkstemp()."""
    import json
    import tempfile
    from libs.template_collage import TemplateCollage

    tpl = {
        'name': 'Minimal',
        'page': {'width': 200, 'height': 200},
        'photos': [{'x': 10, 'y': 10, 'width': 80, 'height': 80}],
    }
    tpl_path = tmp_path / 'minimal.json'
    tpl_path.write_text(json.dumps(tpl), encoding='utf-8')
    collage = TemplateCollage(str(tpl_path))

    opened_fds = []
    real_mkstemp = tempfile.mkstemp
    def tracking_mkstemp(*args, **kwargs):
        fd, path = real_mkstemp(*args, **kwargs)
        opened_fds.append(fd)
        return fd, path

    monkeypatch.setattr(tempfile, 'mkstemp', tracking_mkstemp)
    preview_path = collage.get_preview()
    assert opened_fds, 'Expected mkstemp to be called'
    fd = opened_fds[0]
    try:
        os.fstat(fd)
        leaked = True
    except OSError:
        leaked = False
    finally:
        if os.path.exists(preview_path):
            os.unlink(preview_path)
    assert not leaked, f'mkstemp file descriptor {fd} was leaked open'


def test_gphoto2_facade_defers_native_binding_import():
    """Importing libs.gphoto2 must not eagerly import the native gphoto2 binding."""
    env = os.environ.copy()
    env['PYTHONPATH'] = PROJECT_PYTHONPATH
    code = "import sys, libs.gphoto2; assert 'gphoto2' not in sys.modules, 'gphoto2 imported eagerly'"
    res = subprocess.run(
        [sys.executable, '-c', code],
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr


def test_photoboothapp_import_does_not_eagerly_import_flask():
    """Importing photoboothapp must defer Flask/WebServer import until server startup."""
    env = os.environ.copy()
    env['PYTHONPATH'] = PROJECT_PYTHONPATH
    env['KIVY_NO_FILELOG'] = '1'
    env['KIVY_NO_CONSOLELOG'] = '1'
    env['KIVY_NO_ARGS'] = '1'
    code = "import sys, photoboothapp; assert 'flask' not in sys.modules, 'flask imported eagerly'"
    res = subprocess.run(
        [sys.executable, '-c', code],
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr


def test_ringled_ws2812_get_returns_pixel_by_index():
    """WS2812.get(index) must index self._pixels instead of calling it."""
    from libs.ringled import WS2812
    ws = WS2812.__new__(WS2812)
    ws._pixels = [[255, 0, 0], [0, 255, 0]]
    assert ws.get(1) == [0, 255, 0]


def test_web_stats_requires_admin_auth(tmp_path):
    """GET /stats must require admin authentication so LAN clients cannot scrape analytics."""
    from libs.web_server import WebServer

    server = WebServer(str(tmp_path), admin_password='secret', public_gallery=False)
    client = server.app.test_client()
    resp = client.get('/stats')
    assert resp.status_code in (302, 401, 403), f'/stats leaked with status {resp.status_code}'


def test_web_admin_routes_reject_cross_origin(tmp_path):
    """Mutating admin endpoints must reject cross-origin requests."""
    from libs.web_server import WebServer

    server = WebServer(str(tmp_path), admin_password='secret', public_gallery=False)
    client = server.app.test_client()
    with client.session_transaction() as sess:
        sess['is_admin_authenticated'] = True

    resp_logs = client.delete('/api/admin/logs', headers={'Origin': 'https://evil.example'})
    assert resp_logs.status_code == 403

    resp_cfg = client.post('/admin/config', headers={'Origin': 'https://evil.example'})
    assert resp_cfg.status_code == 403


def test_web_admin_login_rate_limited(tmp_path):
    """Repeated failed admin logins must trigger rate limiting (429)."""
    from libs.web_server import WebServer

    server = WebServer(str(tmp_path), admin_password='secret', public_gallery=False)
    client = server.app.test_client()
    statuses = [
        client.post('/admin/login', data={'password': 'wrong'}).status_code
        for _ in range(12)
    ]
    assert 429 in statuses, f'Expected 429 rate limit, got {statuses}'


def test_web_validate_template_layout_fails_closed(tmp_path, monkeypatch):
    """_validate_template_layout must not fail open when layout_schema import fails."""
    import builtins
    from libs.web_server import WebServer

    server = WebServer(str(tmp_path), admin_password='secret')
    real_import = builtins.__import__

    def broken_import(name, *args, **kwargs):
        if name == 'libs.layout_schema':
            raise ImportError('simulated missing schema')
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, '__import__', broken_import)
    errors = server._validate_template_layout({'name': '', 'page': {}})
    assert errors, '_validate_template_layout failed open with empty errors'


def test_stats_store_track_photo_taken_bounds_sessions(tmp_path):
    """StatsStore.track_photo_taken must bound the sessions list rather than growing forever."""
    from libs.stats_store import StatsStore

    store = StatsStore(str(tmp_path / 'stats.json'))
    for i in range(600):
        store.track_photo_taken(session_id=f'sess-{i:04d}')
    stats = store.load()
    assert stats['photos_taken'] == 600
    assert len(stats['sessions']) <= 500


def test_layout_editor_single_pass_preview_matches_separate_render_and_tiles(tmp_path, monkeypatch):
    """render_document_with_tiles must match render_document + build_layer_tiles in a single decode pass."""
    import base64
    import io
    import numpy as np
    from PIL import Image as PILImage
    from libs import editor_live_preview, layer_renderer, layout_document
    from libs.layout_editor_model import LayoutEditorModel

    buf = io.BytesIO()
    PILImage.new('RGBA', (64, 64), (20, 140, 220, 200)).save(buf, format='PNG')

    model = LayoutEditorModel(templates_dir=tmp_path)
    model.set_page_size(200, 200)
    asset_id = layout_document.add_asset(model.document, buf.getvalue(), 'art.png')
    model.add_image_layer(asset_id, x=10, y=10, width=80, height=80)
    model.add_text_layer(text='Hello', x=10, y=100, width=180, height=60)
    doc = model.document
    expected_canvas = layer_renderer.render_document(doc, [], proof=True)
    expected_tiles = editor_live_preview.build_layer_tiles(doc, [], include_foreground=True)

    decode_calls = []
    real_decode = layer_renderer._decode_bgra
    def counting_decode(data, cache=None):
        decode_calls.append(len(data))
        return real_decode(data, cache)

    monkeypatch.setattr(layer_renderer, '_decode_bgra', counting_decode)
    canvas, tiles = editor_live_preview.render_document_with_tiles(doc, [], include_foreground=True)

    assert np.array_equal(canvas, expected_canvas)
    assert tiles == expected_tiles
    assert len(decode_calls) == 1, f'Expected 1 asset decode in single pass, got {len(decode_calls)}'


def test_layout_editor_undo_shares_immutable_assets(tmp_path):
    """LayoutEditorModel undo snapshots must share immutable asset payloads instead of deep-copying them."""
    import io
    from PIL import Image as PILImage
    from libs import layout_document
    from libs.layout_editor_model import LayoutEditorModel

    model = LayoutEditorModel(templates_dir=tmp_path)
    buf = io.BytesIO()
    PILImage.new('RGBA', (32, 32), (255, 0, 0, 255)).save(buf, format='PNG')
    asset_id = layout_document.add_asset(model.document, buf.getvalue(), 'art.png')
    layer = model.add_image_layer(asset_id)
    layer_id = layer.id if hasattr(layer, 'id') else layer
    original_asset_obj = model.document.assets[asset_id]

    model.update_layer(layer_id, x=42)
    assert model._undo, 'Expected undo snapshot'
    assert model._undo[-1].assets[asset_id] is original_asset_obj
    assert model.snapshot_document().assets[asset_id] is original_asset_obj


def test_photoboothapp_import_does_not_eagerly_import_cv2():
    """Importing photoboothapp must defer cv2 (~1.3s native load) until camera or render use."""
    env = os.environ.copy()
    env['PYTHONPATH'] = PROJECT_PYTHONPATH
    env['KIVY_NO_FILELOG'] = '1'
    env['KIVY_NO_CONSOLELOG'] = '1'
    env['KIVY_NO_ARGS'] = '1'
    code = "import sys, photoboothapp; assert 'cv2' not in sys.modules, 'cv2 imported eagerly'"
    res = subprocess.run(
        [sys.executable, '-c', code],
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr


def test_guest_access_prunes_old_expired_tokens_keeps_recent_and_active(tmp_path):
    """GuestAccessStore.create() must prune expired tokens older than the grace window."""
    from datetime import datetime, timedelta, timezone
    from libs.guest_access import GuestAccessStore

    now = [datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)]
    store = GuestAccessStore(tmp_path / 'tokens.json', clock=lambda: now[0])

    old_tok = store.create('a' * 32, 'b' * 32, ttl_seconds=60)
    # Advance 10 days (past 7-day grace window after expiry)
    now[0] += timedelta(days=10)
    recent_tok = store.create('c' * 32, 'b' * 32, ttl_seconds=60)
    # Advance 2 minutes (recent_tok expired 1 min ago — within 7-day grace)
    now[0] += timedelta(minutes=2)
    active_tok = store.create('d' * 32, 'b' * 32, ttl_seconds=3600)

    assert store.status(old_tok) == 'unknown'
    assert store.status(recent_tok) == 'expired'
    assert store.status(active_tok) == 'active'


def test_outbox_prunes_old_terminal_jobs(tmp_path):
    """Outbox must prune terminal (delivered/cancelled) jobs older than 30 days."""
    from datetime import datetime, timedelta, timezone
    from libs.delivery import Outbox

    now = [datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)]
    outbox = Outbox(tmp_path / 'outbox.json', clock=lambda: now[0])

    old_job = outbox.enqueue(session_id='s1', output_path='a.jpg', channel='email', recipient='a@example.com')
    outbox.mark_delivered(old_job['id'])

    now[0] += timedelta(days=45)
    new_job = outbox.enqueue(session_id='s2', output_path='b.jpg', channel='email', recipient='b@example.com')

    ids = {j['id'] for j in outbox.jobs()}
    assert old_job['id'] not in ids
    assert new_job['id'] in ids


def test_web_startscreen_background_blocks_paths_outside_roots(tmp_path):
    """_resolve_start_screen_background_path must reject absolute paths outside data_root/project_root."""
    from libs.web_server import WebServer

    outside = tmp_path / 'secret.png'
    outside.write_bytes(b'not-an-asset')

    server = WebServer(str(tmp_path / 'dcim'), admin_password='secret')
    resolved = server._resolve_start_screen_background_path(configured_path=str(outside))
    default_path = server._resolve_start_screen_background_path(use_default=True)
    assert resolved == default_path
