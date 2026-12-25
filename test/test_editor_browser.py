"""Optional real-browser checks for the template editor (audit findings 3-4).

Skipped unless ``PHOTOBOOTH_BROWSER_TESTS=1``. Requires Playwright in the
project venv plus Google Chrome or Playwright Chromium. The check runs a disposable
WebServer on loopback with temporary directories and never touches real
templates, photos, camera or network services.

Run explicitly with:
    PHOTOBOOTH_BROWSER_TESTS=1 .venv/bin/python -m pytest test/test_editor_browser.py -q
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BROWSER_ENABLED = os.environ.get('PHOTOBOOTH_BROWSER_TESTS') == '1'

pytestmark = pytest.mark.skipif(
    not BROWSER_ENABLED,
    reason='set PHOTOBOOTH_BROWSER_TESTS=1 and install Playwright to run browser editor checks',
)


def test_editor_flows_in_real_browser():
    result = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / 'tools' / 'browser_editor_check.py')],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=240,
    )

    assert result.returncode == 0, (
        'browser editor checks failed\n'
        f'stdout:\n{result.stdout}\nstderr:\n{result.stderr}'
    )
    assert '6/6 browser editor checks passed' in result.stdout
