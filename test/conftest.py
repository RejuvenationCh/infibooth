"""Keep automated test collection hardware-free.

These modules are deliberate manual scripts: they open real cameras/LED hardware
at import time or import a module that no longer exists. Run them by hand.
"""

import os
import pytest

os.environ.setdefault('KIVY_NO_FILELOG', '1')
os.environ.setdefault('KIVY_NO_ARGS', '1')

collect_ignore = [
    'test_camera_cv2.py',
    'test_camera_gphoto2.py',
    'test_camera_pi2.py',
    'test_gphoto2.py',
    'test_ringled.py',
    'test_collage_strip.py',
    'test_countdown_stress.py',
]


def pytest_collection_modifyitems(items):
    for item in items:
        if item.path.name == 'test_packaging.py':
            item.add_marker(pytest.mark.packaging)
        if item.path.name == 'test_editor_browser.py' or any(
                'PHOTOBOOTH_KIVY_WIDGET_TESTS' in str(mark.args)
                for mark in item.iter_markers('skipif')):
            item.add_marker(pytest.mark.gui)
        else:
            item.add_marker(pytest.mark.headless)
