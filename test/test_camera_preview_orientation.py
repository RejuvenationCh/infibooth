"""OpenCV top-down frames must stay upright in Kivy's bottom-up texture space."""
import os
from types import SimpleNamespace
import numpy as np
import pytest

pytestmark=pytest.mark.skipif(os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS')!='1',
                             reason='native preview widget check')

def test_live_camera_orientation_survives_texture_allocation_reuse_and_resize():
    os.environ.setdefault('KIVY_GL_BACKEND','mock')
    from kivy.base import EventLoop
    from libs.kivywidgets import KivyCamera
    EventLoop.ensure_window()
    # Red at the top, blue at the bottom; no camera/hardware is opened.
    frame=np.zeros((4,6,3),dtype=np.uint8)
    frame[0,:,2]=255
    frame[-1,:,0]=255
    devices=SimpleNamespace(get_preview_frame_id=lambda:object(),
                            get_preview=lambda aspect:frame)
    camera=KivyCamera(SimpleNamespace(devices=devices))
    upright=(0.0,1.0,1.0,1.0,1.0,0.0,0.0,0.0)
    try:
        for shape in [(4,6),(4,6),(6,8)]:
            frame=np.zeros((*shape,3),dtype=np.uint8)
            frame[0,:,2]=255;frame[-1,:,0]=255
            camera._aspect_ratio=None
            camera._update(0)
            assert tuple(camera.texture.tex_coords)==upright
    finally:
        camera.stop()
