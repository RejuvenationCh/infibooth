from pathlib import Path

from libs import app_paths, display_settings


def _config(tmp_path):
    path = tmp_path / 'config.ini'
    path.write_text(
        '# hand-maintained comments\n'
        '[Global]\n'
        'FULLSCREEN = False\n'
        'LANGUAGE = en\n'
        '\n'
        '[Operator]\n'
        '# keep this note\n'
        'THEME = light\n',
        encoding='utf-8',
    )
    return path


def test_theme_and_fullscreen_round_trip_preserve_other_lines(monkeypatch, tmp_path):
    path = _config(tmp_path)
    monkeypatch.setattr(app_paths, 'config_path', lambda: path)
    monkeypatch.delenv('INFIBOOTH_THEME', raising=False)

    assert display_settings.theme() == 'light'
    assert display_settings.fullscreen() is False
    assert display_settings.set_theme('dark') is True
    assert display_settings.set_fullscreen(True) is True
    assert display_settings.theme() == 'dark'
    assert display_settings.fullscreen() is True

    text = path.read_text(encoding='utf-8')
    assert '# hand-maintained comments' in text
    assert '# keep this note' in text
    assert 'LANGUAGE = en' in text
    assert text.count('FULLSCREEN =') == 1
    assert text.count('THEME =') == 1


def test_env_theme_override_wins(monkeypatch, tmp_path):
    path = _config(tmp_path)
    monkeypatch.setattr(app_paths, 'config_path', lambda: path)
    monkeypatch.setenv('INFIBOOTH_THEME', 'dark')
    assert display_settings.theme() == 'dark'


def test_missing_config_defaults_and_writes_section(monkeypatch, tmp_path):
    path = tmp_path / 'config.ini'
    monkeypatch.setattr(app_paths, 'config_path', lambda: path)
    monkeypatch.delenv('INFIBOOTH_THEME', raising=False)

    assert display_settings.theme() == 'studio_stone'
    assert display_settings.fullscreen() is True
    assert display_settings.set_theme('dark') is True
    text = path.read_text(encoding='utf-8')
    assert '[Operator]' in text
    assert 'THEME = dark' in text
