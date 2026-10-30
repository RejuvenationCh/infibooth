import os

import pytest

import photoboothapp
from photoboothapp import PhotoboothApp


class FakeFormat:
    def __init__(self, filename, photos=2):
        self._template_path = os.path.join('templates', filename)
        self._photos = photos

    def get_filename(self):
        return os.path.basename(self._template_path)

    def get_photos_required(self):
        return self._photos

    def get_aspect_ratio(self):
        return 1.0


class FakeI18n:
    def t(self, key, default=None, **kwargs):
        return default if default is not None else key


def make_app(**attrs):
    app = PhotoboothApp.__new__(PhotoboothApp)
    app.i18n = FakeI18n()
    for key, value in attrs.items():
        setattr(app, key, value)
    return app


def test_available_formats_default_to_all_templates():
    app = make_app(
        print_formats=[FakeFormat('strip.json'), FakeFormat('fullpage.json')],
        active_event=None,
    )
    assert app.get_available_format_indices() == [0, 1]


def test_available_formats_follow_event_whitelist():
    app = make_app(
        print_formats=[FakeFormat('strip.json'), FakeFormat('fullpage.json'), FakeFormat('grid.json')],
        active_event={'settings': {'templates': ['fullpage.json', 'grid.json']}},
    )
    assert app.get_available_format_indices() == [1, 2]


def test_available_formats_fall_back_when_event_templates_are_missing():
    app = make_app(
        print_formats=[FakeFormat('strip.json')],
        active_event={'settings': {'templates': ['removed.json']}},
    )
    assert app.get_available_format_indices() == [0]


def test_event_branding_reads_snapshot_values():
    app = make_app(active_event={'branding': {'title': 'Winter Gala', 'subtitle': 'Photo Booth'}})
    branding = app.get_event_branding()
    assert branding['title'] == 'Winter Gala'
    assert branding['subtitle'] == 'Photo Booth'


def test_event_branding_defaults_are_empty():
    app = make_app(active_event={})
    branding = app.get_event_branding()
    assert branding['title'] is None
    assert branding['subtitle'] is None


def test_share_state_is_honest_when_unconfigured():
    app = make_app(_share_state=None)
    state = app.get_share_state()
    assert state['url'] is None
    assert state['kind'] == 'unconfigured'


def test_share_state_returns_last_computed_state():
    app = make_app(_share_state={'url': 'http://10.0.0.5:5000/s/token', 'kind': 'local', 'session_id': 'abc'})
    assert app.get_share_state()['kind'] == 'local'


def test_build_devices_forwards_camera_settings(monkeypatch):
    sentinel = object()
    captured = {}

    class FakeDeviceUtils:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(photoboothapp, 'DeviceUtils', FakeDeviceUtils)
    app = make_app(
        PRINTER=None,
        CALIBRATION=None,
        _dslr_liveview_params={'ISO': '100'},
        _dslr_capture_params={'ISO': '200'},
        _camera_settings=sentinel,
    )
    app._build_devices()

    assert captured['camera_settings'] is sentinel
    assert captured['printer_name'] is None
    assert captured['dslr_liveview_params'] == {'ISO': '100'}
    assert captured['dslr_capture_params'] == {'ISO': '200'}
