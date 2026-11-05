"""End-to-end layout v2 capture flow through the real app methods.

Fake camera hardware supplies full-frame JPEGs; the real session store, real layout
renderer and real save path are exercised. Proves 6 slots with 3 unique sources take
exactly 3 captures, working files stay full-frame, originals stay untouched, and each
slot renders its own source/crop.
"""
import hashlib
import json
import os

import cv2
import numpy as np
import pytest

from libs.events import EventStore
from libs.sessions import SessionStore
from libs.template_collage import TemplateCollage
from photoboothapp import PhotoboothApp

PAGE_WIDTH, PAGE_HEIGHT = 600, 1800


class FakeStats:
    def __init__(self):
        self.tracked = []

    def track_photo_taken(self, session_id=None):
        self.tracked.append(session_id)


class FakeDevices:
    """Writes the full-frame camera JPEG to the working path and the raw bytes to originals."""

    def __init__(self):
        self.capture_calls = []

    def get_diagnostic_status(self):
        return {'backend': 'gphoto2', 'model': 'Sony ZV-E10 (Control)', 'port': ''}

    def capture(self, output_name, aspect_ratio=None, flash_fn=None, preserve_original_path=None):
        self.capture_calls.append({
            'output_name': output_name,
            'aspect_ratio': aspect_ratio,
            'preserve_original_path': preserve_original_path,
        })
        index = len(self.capture_calls) - 1
        image = np.zeros((800, 1200, 3), dtype=np.uint8)
        image[:, :, index % 3] = 90 + index * 40
        cv2.putText(image, f'SHOT {index}', (60, 420), cv2.FONT_HERSHEY_SIMPLEX,
                    3.0, (255, 255, 255), 8)
        ok, buffer = cv2.imencode('.jpg', image)
        assert ok
        raw = buffer.tobytes()
        with open(preserve_original_path, 'wb') as handle:
            handle.write(raw)
        cv2.imwrite(output_name, image)


def _make_layout(tmp_path):
    slots = []
    for index in range(6):
        row, col = divmod(index, 2)
        slots.append({
            'x': 20 + col * 300,
            'y': 20 + row * 590,
            'width': 260,
            'height': 540,
            'source': index % 3,
            'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0} if index < 3
                    else {'x': 0.25, 'y': 0.75, 'zoom': 1.7},
        })
    layout = {
        'schema_version': 2,
        'name': 'Six Slots Three Sources',
        'page': {'width': PAGE_WIDTH, 'height': PAGE_HEIGHT},
        'photos': slots,
    }
    path = tmp_path / 'six_slots.json'
    path.write_text(json.dumps(layout), encoding='utf-8')
    return path


def _make_app(tmp_path):
    events_root = tmp_path / 'DCIM' / 'events'
    event_store = EventStore(events_root)
    event = event_store.create_event('E2E Event', settings={'templates': ['six_slots.json']})
    event_store.set_active_event_id(event['id'])
    template = TemplateCollage(str(_make_layout(tmp_path)))

    app = PhotoboothApp.__new__(PhotoboothApp)
    app.i18n = type('I18n', (), {'t': lambda self, key, default=None, **kw: default or key})()
    app.print_formats = [template]
    app.tmp_directory = str(tmp_path / 'DCIM' / 'tmp')
    app.save_directory = str(tmp_path / 'DCIM' / 'save')
    os.makedirs(app.tmp_directory)
    os.makedirs(app.save_directory)
    app.stats_store = FakeStats()
    app.event_store = event_store
    app.session_store = SessionStore(events_root)
    app.guest_access = None
    app.active_event = event
    app.devices = FakeDevices()
    app._camera_settings = None
    app.ringled = None
    app._capture_serial = 0
    app._active_session = None
    app._session_tmp_directory = None
    app._share_state = None
    app.last_saved_session_directory = None
    app.SHARE = False
    app.FILTERS = False
    app.COUNTDOWN = 0
    app.WEB_PORT = 5000
    app.SHARING_MODE = 'auto'
    app.SHARE_BASE_URL = None
    app.TOKEN_TTL_HOURS = 24
    app.pending_photo_tasks = []
    app._pending_photo_error = None
    app._pending_photo_started_at = None
    app._pending_photo_lock = __import__('threading').Lock()
    app.ensure_disk_space_or_maintenance = lambda: True
    app._log_disk_space = lambda context: None
    app._start_background_process = lambda kind, target, *args, **kwargs: target(*args, **kwargs)
    return app


def _sha256(path):
    with open(path, 'rb') as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def test_six_slots_three_sources_take_three_full_frame_captures(tmp_path):
    app = _make_app(tmp_path)
    assert app.get_shots_to_take(0) == 3
    assert app.get_format_aspect_ratio(0) is None  # v2 => full frame, no first-slot crop

    session = app.start_session(0)
    try:
        for shot in range(app.get_shots_to_take(0)):
            app.trigger_shot(shot, 0)
        assert len(app.devices.capture_calls) == 3  # not 6

        # Captures are full-frame (aspect_ratio None), originals are raw camera bytes.
        for call in app.devices.capture_calls:
            assert call['aspect_ratio'] is None
        originals = sorted(os.listdir(os.path.join(session.directory, 'originals')))
        assert len(originals) == 3
        original_hashes = {
            name: _sha256(os.path.join(session.directory, 'originals', name))
            for name in originals
        }
        captures = session.data['captures']
        assert len(captures) == 3
        for entry in captures:
            working_path = os.path.join(session.directory, entry['working'])
            working = cv2.imread(working_path)
            assert working is not None and working.shape == (800, 1200, 3)  # full frame kept
            assert _sha256(os.path.join(session.directory, entry['original'])) == original_hashes[
                os.path.basename(entry['original'])]

        # Render through the real layout engine; repeated slots map to the same capture.
        app.trigger_collage(0)
        rendered = cv2.imread(app.get_collage())
        assert rendered.shape == (PAGE_HEIGHT, PAGE_WIDTH, 3)
        slot0 = rendered[30:560, 30:280]
        slot3 = rendered[620:1150, 320:570]
        assert slot0.tobytes() != slot3.tobytes()  # same source, different crop transform

        app.save_collage()
        assert session.status == 'completed'
        assert any(entry['kind'] == 'collage' for entry in session.data['outputs'])
        saved_collage = os.path.join(app.last_saved_session_directory, 'collage.jpg')
        assert os.path.isfile(saved_collage)
        assert cv2.imread(saved_collage).shape == (PAGE_HEIGHT, PAGE_WIDTH, 3)

        # Originals survive capture/render/save unchanged.
        for name in originals:
            assert _sha256(os.path.join(session.directory, 'originals', name)) == original_hashes[name]
    finally:
        app.abandon_active_session()


def test_legacy_layout_keeps_slot_count_and_first_slot_aspect(tmp_path):
    from libs.template_collage import load_templates
    legacy = next(t for t in load_templates() if t.get_filename() == 'strip.json')
    app = _make_app(tmp_path)
    app.print_formats = [legacy]
    assert app.get_shots_to_take(0) == 3
    assert isinstance(app.get_format_aspect_ratio(0), float)
