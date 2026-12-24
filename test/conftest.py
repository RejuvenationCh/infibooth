"""Keep automated test collection hardware-free.

These modules are deliberate manual scripts: they open real cameras/LED hardware
at import time or import a module that no longer exists. Run them by hand.
"""

import os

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
