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


def test_data_root_env_override_for_packaged_app(tmp_path):
    """PHOTOBOOTH_DATA_ROOT must redirect writable config/DCIM (used by the .app)."""
    import os
    import subprocess
    import sys

    (tmp_path / 'config.ini').write_text(
        '[Storage]\nDCIM_DIRECTORY = ./DCIM\n', encoding='utf-8')
    env = dict(os.environ, PHOTOBOOTH_DATA_ROOT=str(tmp_path))
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = (
        'from libs.config import Config, CONFIG_PATH; '
        'c = Config(); print(CONFIG_PATH); print(c.get_dcim_directory())'
    )
    result = subprocess.run(
        [sys.executable, '-c', code], cwd=project_root, env=env,
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert str(tmp_path / 'config.ini') in result.stdout
    assert str(tmp_path / 'DCIM') in result.stdout


def test_follows_camera_exposure_by_default_while_keeping_focus(tmp_path, monkeypatch):
    config_file = tmp_path / 'config.ini'
    config_file.write_text(
        '[DSLR_Liveview]\nSHUTTERSPEED = 1/125\nAPERTURE = 4\nISO = 800\nFOCUSMODE = AF-C\n'
        '[DSLR_Capture]\nSHUTTERSPEED = 1/250\nAPERTURE = 2.8\nISO = 400\nFOCUSMODE = One Shot\n',
        encoding='utf-8')
    monkeypatch.setattr('libs.config.CONFIG_PATH', config_file)
    config = Config()
    assert config.get_follow_camera_exposure() is True
    # Exposure is the camera's decision; focus mode remains an explicit app setting.
    assert config.get_dslr_liveview_params() == {'FOCUSMODE': 'AF-C'}
    assert config.get_dslr_capture_params() == {'FOCUSMODE': 'One Shot'}


def test_camera_exposure_overrides_require_explicit_opt_in(tmp_path, monkeypatch):
    config_file = tmp_path / 'config.ini'
    config_file.write_text(
        '[Camera]\nFOLLOW_CAMERA_EXPOSURE = False\n'
        '[DSLR_Capture]\nSHUTTERSPEED = 1/250\nAPERTURE = 2.8\nISO = 400\n',
        encoding='utf-8')
    monkeypatch.setattr('libs.config.CONFIG_PATH', config_file)
    config = Config()
    assert config.get_follow_camera_exposure() is False
    assert config.get_dslr_capture_params() == {
        'SHUTTERSPEED': '1/250', 'APERTURE': '2.8', 'ISO': '400'}


def test_camera_port_placeholder_is_normalized_to_automatic(tmp_path, monkeypatch):
    config_file = tmp_path / 'config.ini'
    config_file.write_text(
        '[Camera]\nBACKEND = gphoto2\nMODEL = Sony ZV-E10 (Control)\nPORT = 0\n',
        encoding='utf-8')
    monkeypatch.setattr('libs.config.CONFIG_PATH', config_file)
    settings = Config().get_camera_settings()
    assert settings.model == 'Sony ZV-E10 (Control)'
    assert settings.port is None


def test_reclaim_ptp_daemon_defaults_true_and_can_be_disabled(tmp_path, monkeypatch):
    config_file = tmp_path / 'config.ini'
    config_file.write_text('[Camera]\n', encoding='utf-8')
    monkeypatch.setattr('libs.config.CONFIG_PATH', config_file)
    assert Config().get_reclaim_ptp_daemon() is True
    config_file.write_text('[Camera]\nRECLAIM_PTP_DAEMON = False\n', encoding='utf-8')
    assert Config().get_reclaim_ptp_daemon() is False
