import io
import os
import threading
import time
import urllib.request
from pathlib import Path
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest
from PIL import Image


def _jpeg_bytes(width=64, height=48, color=(40, 120, 200)):
    buf = io.BytesIO()
    Image.new('RGB', (width, height), color).save(buf, format='JPEG', quality=90)
    return buf.getvalue()


def test_gphoto2_capture_single_decode_and_validates_jpeg(tmp_path):
    from libs.device_utils import Gphoto2Camera

    cam = Gphoto2Camera.__new__(Gphoto2Camera)
    cam._camera_lock = threading.Lock()
    cam._preview_lock = threading.Lock()
    cam._closed = False
    cam._close_requested = False
    cam._state_generation = 0
    cam.capture_only = True
    cam.dslr_capture_params = {}
    cam.dslr_liveview_params = {}
    cam.setting_diagnostics = []
    cam._preview_failures = 0
    cam._preview_unhealthy = False
    cam.capabilities = {}
    cam.preview_rotation = 0
    cam._preview_stop = True
    cam._preview_thread = None

    fake_instance = MagicMock()
    fake_instance.capture_image.return_value = MagicMock(get_data=lambda: _jpeg_bytes())
    cam._instance = fake_instance

    out = tmp_path / 'shot.jpg'
    cam.capture(str(out))
    cam.close()
    assert out.is_file()
    assert cam.capabilities['jpeg'] is True


def test_cv2_and_gphoto2_capture_apply_zoom_above_one_and_shutdown_executor(tmp_path):
    from libs.device_utils import Cv2Camera, Gphoto2Camera

    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    frame[25:75, 25:75] = (10, 200, 30)

    cam = Cv2Camera.__new__(Cv2Camera)
    cam._camera_lock = threading.Lock()
    cam._preview_lock = threading.Lock()
    cam._close_requested = False
    cam._preview_stop = True
    cam._preview_thread = None
    cam._instance = MagicMock()
    cam._instance.read.return_value = (True, frame.copy())

    out = tmp_path / 'cv2_zoom.jpg'
    with patch('libs.device_utils.FileUtils.zoom', wraps=lambda im, z: im) as zoom_spy:
        cam.capture(str(out), zoom=(1.5, 0.5, 0.5))
        assert zoom_spy.call_count == 1

    executor = getattr(cam, '_small_executor', None)
    assert executor is not None
    cam.close()
    assert getattr(executor, '_shutdown', False) is True

    gcam = Gphoto2Camera.__new__(Gphoto2Camera)
    gcam._camera_lock = threading.Lock()
    gcam._preview_lock = threading.Lock()
    gcam._closed = False
    gcam._close_requested = False
    gcam._state_generation = 0
    gcam.capture_only = True
    gcam.dslr_capture_params = {}
    gcam.dslr_liveview_params = {}
    gcam.setting_diagnostics = []
    gcam._preview_failures = 0
    gcam._preview_unhealthy = False
    gcam.capabilities = {}
    gcam.preview_rotation = 0
    gcam._preview_stop = True
    gcam._preview_thread = None
    gcam._instance = MagicMock()
    gcam._instance.capture_image.return_value = MagicMock(get_data=lambda: _jpeg_bytes())

    out2 = tmp_path / 'gp_zoom.jpg'
    with patch('libs.device_utils.FileUtils.zoom', wraps=lambda im, z: im) as zoom_spy:
        gcam.capture(str(out2), zoom=(1.4, 0.5, 0.5))
        assert zoom_spy.call_count == 1
    gexec = getattr(gcam, '_small_executor', None)
    assert gexec is not None
    gcam.close()
    assert getattr(gexec, '_shutdown', False) is True


def test_webserver_stop_blocks_watchdog_resurrection(tmp_path):
    from libs.web_server import WebServer

    ws = WebServer(str(tmp_path), port=0)
    ws._watchdog_stop.set()
    started = ws.start(force_restart=True)
    assert started is False
    assert ws._watchdog_stop.is_set() is True


def test_webserver_admin_login_failures_prunes_stale_entries(tmp_path):
    from libs.web_server import WebServer

    ws = WebServer(str(tmp_path), port=0)
    ws._admin_login_failures = {'stale-ip': [time.monotonic() - 120.0]}
    ws._record_failed_admin_login('fresh-ip')
    assert 'stale-ip' not in ws._admin_login_failures


def test_webserver_admin_password_reads_global_section_only(tmp_path):
    from libs.web_server import WebServer

    ws = WebServer(str(tmp_path), port=0)
    cfg = tmp_path / 'config.ini'
    cfg.write_text('[Other]\nADMIN_PASSWORD = wrong\n\n[Global]\nADMIN_PASSWORD = realpass\n', encoding='utf-8')
    ws.config_file = str(cfg)
    ws._refresh_admin_password_from_config(cfg.read_text(encoding='utf-8'))
    assert ws.admin_password == 'realpass'


def test_template_collage_handles_corrupt_image_and_grayscale_overlay_and_print_path(tmp_path):
    from libs.template_collage import TemplateCollage

    bad = tmp_path / 'corrupt.png'
    bad.write_bytes(b'not an image')
    gray = tmp_path / 'gray.png'
    cv2.imwrite(str(gray), np.full((60, 40), 128, dtype=np.uint8))

    tpl_path = tmp_path / 'tpl.json'
    tpl_path.write_text(
        '{"schema_version":2,"name":"t","page":{"width":40,"height":60},'
        '"duplicate_horizontal":true,"foreground":"gray.png",'
        '"photos":[{"x":0,"y":0,"width":40,"height":60}]}',
        encoding='utf-8',
    )
    tc = TemplateCollage(str(tpl_path))
    assert tc._load_image('corrupt.png', cv2.IMREAD_COLOR) is None
    overlay, alpha = tc._get_foreground_overlay()
    assert overlay is not None
    assert alpha is None

    dotjpg_dir = tmp_path / 'event.jpg.dir'
    dotjpg_dir.mkdir()
    src = tmp_path / 'src.jpg'
    cv2.imwrite(str(src), np.full((60, 40, 3), 200, dtype=np.uint8))
    out = dotjpg_dir / 'collage.jpg'
    tc.assemble([str(src)], output_path=str(out), for_print=True)
    assert (dotjpg_dir / 'collage_print.jpg').is_file()


def test_layer_renderer_font_cache_is_thread_local():
    from libs import layer_renderer, font_resolver

    resolved = font_resolver.resolve_font('Montserrat')
    fonts = []

    def worker():
        fonts.append(layer_renderer._load_truetype_font(resolved.path, 24))

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start(); t1.join()
    t2.start(); t2.join()
    assert len(fonts) == 2
    assert fonts[0] is not fonts[1], 'FreeTypeFont instances must not be shared across threads'


def test_session_set_share_updates_and_persists(tmp_path):
    from libs.events import EventStore
    from libs.sessions import SessionStore

    ev_store = EventStore(str(tmp_path / 'events'))
    ev = ev_store.create_event('Test Event')
    s_store = SessionStore(str(tmp_path / 'events'))
    session = s_store.start(ev, 'fullpage', {'backend': 'test', 'model': 'test-cam'})
    session.set_share({'token': 'abc123', 'created_at': '2026-12-25T00:00:00Z'})
    reloaded = s_store.get(ev['id'], session.id)
    assert reloaded.data['share']['token'] == 'abc123'


def test_ringled_ws2812_fill_copies_and_applies_brightness_and_stop_is_fast():
    from libs.ringled import WS2812, RingLed

    spi = MagicMock()
    leds = WS2812(spi, nb_leds=4)
    leds.fill([100, 100, 100], brightness=0.5)
    leds._pixels[0][0] = 0
    assert leds._pixels[1][0] == 100, 'WS2812.fill must not alias one list across all pixels'

    # Check brightness was forwarded to write()
    with patch.object(leds, 'write', wraps=leds.write) as write_spy:
        leds.fill([200, 100, 50], brightness=0.25)
        assert write_spy.call_args.kwargs.get('brightness') == 0.25 or (
            len(write_spy.call_args.args) >= 2 and write_spy.call_args.args[1] == 0.25
        )

    rl = RingLed.__new__(RingLed)
    rl._num_pixels = 12
    rl._top_pixel = 6
    rl._proc = None
    rl._stop = threading.Event()
    rl._lock = threading.Lock()
    rl._leds = leds

    t = threading.Thread(target=rl._countdown, args=(60.0,), daemon=True)
    t.start()
    time.sleep(0.05)
    t0 = time.monotonic()
    rl._stop.set()
    t.join(timeout=1.0)
    assert not t.is_alive()
    assert time.monotonic() - t0 < 0.8


def test_config_handles_blank_and_malformed_values_and_camera_setup_reads_new_fields(tmp_path):
    from libs.config import Config
    from libs.camera_setup import read_camera_settings

    cfg_path = tmp_path / 'config.ini'
    cfg_path.write_text(
        '[Camera]\nBACKEND = gphoto2\nMODEL = Sony\nSERIAL = SN123\n'
        'CAPTURE_ONLY = True\nPREVIEW_ROTATION = \n\n'
        '[Print]\nMAX_PRINTS = notanumber\n\n'
        '[Capture]\nCALIBRATION = (1.2\n',
        encoding='utf-8',
    )
    cfg = Config(str(cfg_path))
    cam_cfg = cfg.get_camera_settings()
    assert cam_cfg.preview_rotation == 0
    assert cam_cfg.serial == 'SN123'
    assert cam_cfg.capture_only is True
    assert cfg.get_max_prints() is None
    assert cfg.get_calibration() is None

    parsed = read_camera_settings(cfg_path)
    assert parsed['backend'] == 'gphoto2'
    assert parsed['model'] == 'Sony'


def test_file_utils_write_image_and_stats_store_fsync(tmp_path):
    from libs.file_utils import FileUtils
    from libs.stats_store import StatsStore

    img = np.zeros((16, 16, 3), dtype=np.uint8)
    with patch('libs.file_utils.os.fsync') as fsync_spy:
        FileUtils.write_image(str(tmp_path / 'a.jpg'), img)
        assert fsync_spy.call_count >= 1

    store = StatsStore(str(tmp_path / 'stats.json'))
    with patch('libs.stats_store.os.fsync') as fsync_spy:
        store.save(store.get_default_stats())
        assert fsync_spy.call_count >= 1


def test_public_link_upload_blocks_redirects(tmp_path):
    from libs.delivery import PublicLink, _NoRedirectHandler

    pl = PublicLink(settings={
        'base_url': 'https://example.com',
        'upload_url': 'https://upload.example.com/put',
        'upload_token_env': 'TEST_UPLOAD_TOK',
    })
    opener_fn = pl._get_opener()
    assert callable(opener_fn)
    assert any(isinstance(h, _NoRedirectHandler) for h in pl._no_redirect_opener.handlers)


def test_photobooth_spec_sys_path_points_to_repo_root():
    spec_text = Path('packaging/PhotoBooth.spec').read_text(encoding='utf-8')
    assert 'Path(SPECPATH).resolve().parent.parent' not in spec_text
