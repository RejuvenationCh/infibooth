"""Tests for development/frozen-app filesystem locations (stdlib only).

Frozen mode is simulated by monkeypatching ``sys.frozen`` / ``sys._MEIPASS`` and
``PHOTOBOOTH_DATA_ROOT`` so no PyInstaller build is needed here.
"""

import hashlib
import os
import sys
from pathlib import Path

import pytest

from libs import app_paths

REPO_ROOT = Path(__file__).resolve().parents[1]


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fake_bundle(tmp_path, config_text='[Global]\nLANGUAGE = en\n', templates=None):
    """Build a fake frozen resource tree (what PyInstaller would put in _MEIPASS)."""
    resources = tmp_path / 'resources'
    resources.mkdir(parents=True)
    (resources / 'config.ini').write_text(config_text)
    templates_dir = resources / 'templates'
    templates_dir.mkdir()
    for name, content in (templates or {'fullpage.json': '{"name": "fullpage"}\n'}).items():
        (templates_dir / name).write_text(content)
    return resources


def _frozen(monkeypatch, resources):
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, '_MEIPASS', str(resources), raising=False)


def _dev(monkeypatch):
    monkeypatch.delenv('PHOTOBOOTH_DATA_ROOT', raising=False)
    if hasattr(sys, '_MEIPASS'):
        monkeypatch.delattr(sys, '_MEIPASS', raising=False)
    if hasattr(sys, 'frozen'):
        monkeypatch.delattr(sys, 'frozen', raising=False)


def test_dev_mode_uses_repository_root_and_unchanged_locations(monkeypatch):
    _dev(monkeypatch)

    assert app_paths.is_frozen() is False
    assert app_paths.resource_root() == REPO_ROOT
    assert app_paths.data_root() == REPO_ROOT
    assert app_paths.config_path() == REPO_ROOT / 'config.ini'
    assert app_paths.templates_dir() == REPO_ROOT / 'templates'
    assert app_paths.logs_dir() == REPO_ROOT / 'logs'
    assert app_paths.dcim_dir() == REPO_ROOT / 'DCIM'


def test_environment_override_redirects_writable_data_only(monkeypatch, tmp_path):
    _dev(monkeypatch)
    data = tmp_path / 'custom-data'
    monkeypatch.setenv('PHOTOBOOTH_DATA_ROOT', str(data))

    assert app_paths.data_root() == data
    assert app_paths.config_path() == data / 'config.ini'
    assert app_paths.templates_dir() == data / 'templates'
    assert app_paths.logs_dir() == data / 'logs'
    assert app_paths.dcim_dir() == data / 'DCIM'
    # Read-only bundled resources still come from the source checkout in dev.
    assert app_paths.resource_root() == REPO_ROOT


def test_frozen_mode_uses_meipass_resources_and_application_support(monkeypatch, tmp_path):
    resources = _fake_bundle(tmp_path)
    _frozen(monkeypatch, resources)
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.delenv('PHOTOBOOTH_DATA_ROOT', raising=False)

    assert app_paths.is_frozen() is True
    assert app_paths.resource_root() == resources
    assert app_paths.data_root() == home / 'Library' / 'Application Support' / 'PhotoBooth'


def test_frozen_mode_falls_back_to_contents_resources_without_meipass(monkeypatch, tmp_path):
    app = tmp_path / 'PhotoBooth.app'
    resources = app / 'Contents' / 'Resources'
    resources.mkdir(parents=True)
    executable = app / 'Contents' / 'MacOS' / 'PhotoBooth'
    executable.parent.mkdir(parents=True)
    executable.write_text('#!/bin/sh\n')
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.delattr(sys, '_MEIPASS', raising=False)
    monkeypatch.setattr(sys, 'executable', str(executable))
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.delenv('PHOTOBOOTH_DATA_ROOT', raising=False)

    assert app_paths.resource_root() == resources


def test_environment_override_wins_in_frozen_mode(monkeypatch, tmp_path):
    resources = _fake_bundle(tmp_path)
    _frozen(monkeypatch, resources)
    data = tmp_path / 'override'
    monkeypatch.setenv('PHOTOBOOTH_DATA_ROOT', str(data))

    assert app_paths.data_root() == data


def test_seed_user_data_copies_defaults_into_fresh_data_root(monkeypatch, tmp_path):
    resources = _fake_bundle(
        tmp_path,
        templates={
            'fullpage.json': '{"name": "fullpage"}\n',
            'strip.json': '{"name": "strip"}\n',
        },
    )
    _frozen(monkeypatch, resources)
    data = tmp_path / 'fresh-data'
    monkeypatch.setenv('PHOTOBOOTH_DATA_ROOT', str(data))

    result = app_paths.seed_user_data()

    assert result == data
    assert (data / 'config.ini').read_text() == (resources / 'config.ini').read_text()
    assert sorted(p.name for p in (data / 'templates').glob('*.json')) == ['fullpage.json', 'strip.json']
    assert (data / 'logs').is_dir()
    assert (data / 'DCIM').is_dir()


def test_seed_user_data_never_overwrites_user_edits(monkeypatch, tmp_path):
    resources = _fake_bundle(tmp_path)
    _frozen(monkeypatch, resources)
    data = tmp_path / 'data'
    monkeypatch.setenv('PHOTOBOOTH_DATA_ROOT', str(data))
    app_paths.seed_user_data()

    config = data / 'config.ini'
    config.write_text('[Global]\nLANGUAGE = fr\n')
    default_template = data / 'templates' / 'fullpage.json'
    default_template.write_text('{"name": "edited-by-user"}\n')
    custom_template = data / 'templates' / 'custom.json'
    custom_template.write_text('{"name": "custom"}\n')
    before = {
        'config': _digest(config),
        'default': _digest(default_template),
        'custom': _digest(custom_template),
    }

    app_paths.seed_user_data()

    assert _digest(config) == before['config']
    assert _digest(default_template) == before['default']
    assert _digest(custom_template) == before['custom']


def test_seed_user_data_is_idempotent_for_defaults(monkeypatch, tmp_path):
    resources = _fake_bundle(tmp_path)
    _frozen(monkeypatch, resources)
    data = tmp_path / 'data'
    monkeypatch.setenv('PHOTOBOOTH_DATA_ROOT', str(data))

    app_paths.seed_user_data()
    first = {
        path.relative_to(data): _digest(path)
        for path in data.rglob('*')
        if path.is_file()
    }
    app_paths.seed_user_data()
    second = {
        path.relative_to(data): _digest(path)
        for path in data.rglob('*')
        if path.is_file()
    }

    assert first == second


def test_seed_user_data_creates_writable_directories(monkeypatch, tmp_path):
    resources = _fake_bundle(tmp_path)
    _frozen(monkeypatch, resources)
    data = tmp_path / 'data'
    monkeypatch.setenv('PHOTOBOOTH_DATA_ROOT', str(data))

    app_paths.seed_user_data()

    for directory in (data, data / 'logs', data / 'DCIM', data / 'templates'):
        assert directory.is_dir()
        assert os.access(directory, os.W_OK)
    (data / 'logs' / 'probe.log').write_text('ok\n')
    (data / 'DCIM' / 'probe.txt').write_text('ok\n')
