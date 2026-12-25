"""Provide Kivy's event loop to hosted macOS tests and their subprocesses."""
import os

# The hosted runner lacks the OpenGL pixel format required by SDL2.
# Preserve explicit density overrides in the desktop geometry probes.
os.environ.setdefault('KIVY_NO_ARGS', '1')
os.environ.setdefault('KIVY_DPI', '192')
os.environ.setdefault('KIVY_METRICS_DENSITY', '2')
os.environ['KIVY_WINDOW'] = 'none'
os.environ['KIVY_GL_BACKEND'] = 'mock'

from kivy.core import window


class TestWindow(window.WindowBase):
    def create_window(self, *args):
        if not self.initialized:
            return super().create_window(*args)
        # A resize has no native GL context to recreate on the hosted runner.
        self.dispatch('on_pre_resize', *self.size)


# Match the default 800 x 600 logical window on a Retina display.
window.Window = TestWindow(force=True, width=1600, height=1200)
