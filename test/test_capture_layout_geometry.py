"""Fresh-density desktop bounds checks without touching a physical camera."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import pytest
from test_operator_workspace_regressions import workspace

pytestmark = pytest.mark.skipif(os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
                               reason='opt-in native desktop layout checks')


def test_page_switch_replaces_the_previous_panel(workspace):
    app, clock, screen = workspace
    for page in ('sessions', 'camera', 'sessions', 'capture', 'camera'):
        screen.show_page(page)
        assert len(screen.content.children) == 1, (page, screen.content.children)
        assert screen.content.children[0] is screen._content


@pytest.mark.parametrize('density', [1, 2])
@pytest.mark.parametrize('size', [(1024, 700), (1280, 800)])
def test_capture_layout_at_desktop_sizes_and_fresh_densities(size, density):
    env = dict(os.environ, KIVY_METRICS_DENSITY=str(density), KIVY_GL_BACKEND='mock',
               KIVY_NO_ARGS='1', KIVY_NO_FILELOG='1')
    result = subprocess.run([sys.executable, __file__, '--probe', *map(str, size)],
                            cwd=Path(__file__).resolve().parents[1], env=env,
                            capture_output=True, text=True, timeout=35)
    assert result.returncode == 0, result.stdout[-1200:] + result.stderr[-1800:]


def _probe(width, height):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    with tempfile.TemporaryDirectory(prefix='infibooth-capture-layout-') as directory:
        os.environ['PHOTOBOOTH_DATA_ROOT'] = directory
        from test_operator_workspace_regressions import workspace
        from kivy.clock import Clock
        from kivy.metrics import dp
        from kivy.core.text import Label as CoreLabel

        fixture = workspace.__wrapped__(Path(directory))
        app, clock, screen = next(fixture)
        try:
            for _ in range(3):
                Clock.tick()
            screen.size = (dp(width), dp(height))
            app.sm.size = screen.size
            screen.root_layout.size = screen.size

            def layout(widget):
                if hasattr(widget, 'do_layout'):
                    widget.do_layout()
                for child in widget.children:
                    layout(child)

            for _ in range(3):
                layout(screen.root_layout)
            view = screen._capture_view
            view.camera._aspect_ratio = None
            view.camera._update(0)
            for _ in range(3):
                layout(screen.root_layout)
            area = view.preview_area
            for image in (view.camera, view.review_image):
                assert image.x >= area.x - 1, ('image escaped left', image.pos, area.pos)
                assert image.y >= area.y - 1, ('image escaped bottom', image.pos, area.pos)
                assert image.right <= area.right + 1
                assert image.top <= area.top + 1
                assert image.center == pytest.approx(area.center, abs=1)
            assert view.primary_button.width >= dp(280), 'Session controls are squeezed'
            header = view.count_label.parent
            heading = next(w for w in header.children if getattr(w, 'text', '') == 'Current session')
            glyph = CoreLabel(text=heading.text, font_size=heading.font_size,
                              font_name=heading.font_name)
            glyph.refresh()
            assert glyph.texture.size[0] <= heading.width, 'Session title wraps/clips'
            assert screen.photos_button.right <= screen.root_layout.right
            assert screen.content.top < screen.nav_buttons['capture'].y
            view._syncing = True
            try:
                for field in (view.event_spinner, view.frame_spinner):
                    previous = field.text
                    field.text = 'Very long event or frame name ' * 8
                    field.texture_update()
                    assert field.texture_size[0] <= field.width, 'Selector text escapes its control'
                    field.text = previous
            finally:
                view._syncing = False

            view._sync_tiles(6, [], [], 0)
            for _ in range(3):
                layout(screen.root_layout)
            assert header.top <= header.parent.top, 'Extra captures push the session header out'
            assert view.primary_button.y >= header.parent.y

            view._set_notice('Could not save the session:\n' + ('a long folder path and error detail\n' * 30), error=True)
            for _ in range(3):
                layout(screen.root_layout)
                view.notice_label.texture_update()
            error_glyph = CoreLabel(text=view.notice_label.text,
                                    font_size=view.notice_label.font_size,
                                    font_name=view.notice_label.font_name,
                                    text_size=(view.notice_label.width, None))
            error_glyph.refresh()
            assert view.notice_label.height >= error_glyph.texture.height, 'Error details are clipped'
            assert view.notice_scroll.height <= dp(56)
            assert header.top <= header.parent.top
            assert view.primary_button.y >= header.parent.y

            app.camera_available = False
            view._refresh()
            assert view.camera.opacity == 0, 'Absent camera leaves a floating black square'
            assert view.preview_placeholder.opacity == 1
            assert view.preview_placeholder.center == pytest.approx(area.center, abs=1)
        finally:
            next(fixture, None)


if __name__ == '__main__' and '--probe' in sys.argv:
    _probe(int(sys.argv[-2]), int(sys.argv[-1]))
