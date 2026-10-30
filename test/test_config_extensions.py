import pytest

from libs.config import Config


@pytest.fixture()
def config(tmp_path, monkeypatch):
    config_file = tmp_path / 'config.ini'
    config_file.write_text(
        '[Global]\nADMIN_PASSWORD = secret\n'
        '[Camera]\nBACKEND = opencv\nOPENCV_INDEX = 2\n'
        '[Sharing]\nMODE = lan\nPORT = 5050\nBASE_URL = https://booth.example.com\n'
        'PUBLIC_GALLERY = True\nTOKEN_TTL_HOURS = 8\n'
        '[Events]\nDATA_DIRECTORY = %s\n'
        % (tmp_path / 'events'),
        encoding='utf-8',
    )
    monkeypatch.setattr('libs.config.CONFIG_PATH', config_file)
    return Config()


def test_web_port_is_configurable(config):
    assert config.get_web_port() == 5050


def test_invalid_web_port_falls_back_to_5000(tmp_path, monkeypatch):
    config_file = tmp_path / 'config.ini'
    config_file.write_text('[Sharing]\nPORT = 70000\n', encoding='utf-8')
    monkeypatch.setattr('libs.config.CONFIG_PATH', config_file)
    assert Config().get_web_port() == 5000


def test_sharing_values(config):
    assert config.get_sharing_mode() == 'lan'
    assert config.get_share_base_url() == 'https://booth.example.com'
    assert config.get_public_gallery() is True
    assert config.get_share_token_ttl_hours() == 8


def test_invalid_sharing_mode_raises(tmp_path, monkeypatch):
    config_file = tmp_path / 'config.ini'
    config_file.write_text('[Sharing]\nMODE = cloud\n', encoding='utf-8')
    monkeypatch.setattr('libs.config.CONFIG_PATH', config_file)
    with pytest.raises(ValueError):
        Config().get_sharing_mode()


def test_events_directory_is_absolute(tmp_path, monkeypatch):
    config_file = tmp_path / 'config.ini'
    config_file.write_text('[Events]\nDATA_DIRECTORY = ./DCIM/events\n', encoding='utf-8')
    monkeypatch.setattr('libs.config.CONFIG_PATH', config_file)
    directory = Config().get_events_directory()
    assert directory.startswith('/')
    assert directory.endswith('DCIM/events')


def test_camera_settings_defaults(tmp_path, monkeypatch):
    pytest.importorskip('libs.camera_settings')
    from libs.camera_settings import CameraSettings

    config_file = tmp_path / 'config.ini'
    config_file.write_text('[Global]\n', encoding='utf-8')
    monkeypatch.setattr('libs.config.CONFIG_PATH', config_file)
    settings = Config().get_camera_settings()
    assert isinstance(settings, CameraSettings)
    assert settings.backend == 'auto'
    assert settings.opencv_index == -1


def test_camera_settings_explicit_values(config):
    pytest.importorskip('libs.camera_settings')
    settings = config.get_camera_settings()
    assert settings.backend == 'opencv'
    assert settings.opencv_index == 2


def test_camera_settings_reject_invalid_backend(tmp_path, monkeypatch):
    pytest.importorskip('libs.camera_settings')
    config_file = tmp_path / 'config.ini'
    config_file.write_text('[Camera]\nBACKEND = magic\n', encoding='utf-8')
    monkeypatch.setattr('libs.config.CONFIG_PATH', config_file)
    with pytest.raises(ValueError):
        Config().get_camera_settings()
