"""Root-workspace regressions with real widgets/stores and a synthetic camera."""
import os
from types import SimpleNamespace
from pathlib import Path
import pytest

pytestmark = pytest.mark.skipif(os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
                               reason='opt-in native operator widget checks')

@pytest.fixture
def workspace(tmp_path):
    os.environ.setdefault('KIVY_NO_ARGS', '1')
    os.environ.setdefault('KIVY_GL_BACKEND', 'mock')
    from kivy.base import EventLoop
    from kivy.uix.screenmanager import ScreenManager, Screen
    from libs.operator_capture import OperatorCaptureController
    from libs.operator_workspace import OperatorWorkspaceScreen
    from libs.operator_check_mode import FakeOperatorCamera
    from libs.template_collage import TemplateCollage
    from photoboothapp import PhotoboothApp
    from test_operator_capture import OperatorFakeApp, FakeClock
    EventLoop.ensure_window()
    app = OperatorFakeApp(tmp_path)
    app.devices = FakeOperatorCamera()
    app.print_formats = [TemplateCollage(str(app.templates / app.template_name))]
    app.session_store = app.sessions
    app.save_directory = str(tmp_path / 'legacy-save')
    app._active_session = None
    app._operator_selected_event_id = app.active_event['id']
    app.transitions = []
    app.t = lambda key, default=None, **kw: default or key
    app.get_available_format_indices = lambda: PhotoboothApp.get_available_format_indices(app)
    app.layout_capture_ready = lambda index: app.print_formats[index].get_capture_count() > 0
    original_begin = app.operator_begin_session
    def begin(index):
        session = original_begin(index)
        app._active_session = session
        return session
    app.operator_begin_session = begin
    app.operator_select_event = lambda event_id: setattr(app, 'active_event', app.event_store.get_event(event_id))
    clock = FakeClock()
    screen = OperatorWorkspaceScreen(app, name='operator_workspace')
    screen.controller = OperatorCaptureController(app, clock)
    app.sm = ScreenManager()
    app.sm.add_widget(screen)
    app.sm.add_widget(Screen(name='layout_editor'))
    app.sm.add_widget(Screen(name='event_editor'))
    app.transition_to = lambda target: app.transitions.append(target)
    screen.on_entry()
    yield app, clock, screen
    screen.controller.close()
    screen._teardown_view()
    from kivy.core.window import Window
    Window.unbind(size=screen._on_window_resize)
    for overlay in list(screen._overlays):
        screen.remove_overlay(overlay)
    app.sm.clear_widgets()


def _partial(app, clock, screen):
    screen.controller.begin(0, mode='manual')
    screen.controller.capture_next()
    app.complete_capture()
    clock.advance(.1)
    screen._capture_view._refresh()
    assert screen.controller.snapshot()['taken'] == [True, False, False]


@pytest.mark.parametrize('page', ['sessions', 'camera'])
def test_unfinished_session_navigation_cannot_remove_quit_guard(workspace, page):
    app, clock, screen = workspace
    _partial(app, clock, screen)
    screen.show_page(page)
    assert screen._page == 'capture'
    assert screen.controller.session.status == 'active'
    assert screen._on_request_close() is True
    screen.open_editor('frames')
    assert not app.transitions


def test_quit_guard_survives_a_detached_capture_view(workspace):
    app, clock, screen = workspace
    _partial(app, clock, screen)
    screen._teardown_view()
    assert screen._capture_view is None
    assert screen._on_request_close() is True
    screen.open_editor('events')
    assert not app.transitions


def test_auto_resume_button_uses_auto_sequence(workspace):
    app, clock, screen = workspace
    controller = screen.controller
    controller.begin(0, mode='auto')
    controller.start_sequence()
    app.complete_capture(); clock.advance(.1)
    app.complete_capture(success=False); clock.advance(.1)
    assert controller.snapshot()['can_start']
    screen._capture_view._primary()
    assert app.capture_running
    assert app.captures_started == [0, 1, 1]


def test_frame_selector_honors_whitelist_and_original_format_index(workspace):
    app, clock, screen = workspace
    import json
    from test_operator_capture import v3_layout
    from libs.template_collage import TemplateCollage
    second = app.templates / 'allowed.json'
    second.write_text(json.dumps(v3_layout([0], name='Allowed frame')))
    app.print_formats.append(TemplateCollage(str(second)))
    app.active_event['settings']['templates'] = ['allowed.json']
    view = screen._capture_view
    view._refresh_options()
    assert len(view.frame_spinner.values) == 1
    assert view._current_frame_index() == 1
    assert view.frame_spinner.text == view._frame_name(app.print_formats[1])


def test_switching_events_refreshes_allowed_frame_mapping(workspace):
    app, clock, screen = workspace
    import json
    from test_operator_capture import v3_layout
    from libs.template_collage import TemplateCollage
    second = app.templates / 'other.json'
    second.write_text(json.dumps(v3_layout([0], name='Other frame')))
    app.print_formats.append(TemplateCollage(str(second)))
    event = app.event_store.create_event('Other event', settings={'templates':['other.json']})
    view = screen._capture_view
    view._refresh_options()
    assert view._current_frame_index() == 0
    view.event_spinner.text = event['name']
    assert view._current_frame_index() == 1
    assert len(view.frame_spinner.values) == 1


def test_guard_cancel_waits_for_native_capture_before_leaving(workspace):
    app, clock, screen = workspace
    screen.controller.begin(0, mode='manual')
    screen.controller.capture_next()
    screen.show_page('sessions')
    assert screen._page == 'capture'
    screen._resolve_guard('cancel', lambda: app.transitions.append('safe-to-leave'))
    assert app.transitions == []
    assert screen.controller.phase == 'cancelling'
    app.complete_capture()
    clock.advance(.1)
    screen._settle_guard()
    assert app.transitions == ['safe-to-leave']


def test_operator_shortcuts_respect_text_focus_and_escape(workspace):
    app, clock, screen = workspace
    from kivy.uix.textinput import TextInput
    text = TextInput(text='Operator note')
    screen.add_widget(text)
    text.focus = True
    assert screen.handle_key(32) is False
    assert screen.controller.session is None
    text.focus = False
    _partial(app, clock, screen)
    assert screen.handle_key(27) is True
    assert screen._capture_view._overlay is not None
    assert screen.controller.session.status == 'active'


def test_quit_detects_pending_inspector_changes_before_model_dirty():
    from photoboothapp import PhotoboothApp
    from libs.screens import ScreenMgr
    state = SimpleNamespace(dirty=False)
    overlays=[]
    screen = SimpleNamespace(model=state, set_status=lambda *a, **k: None,
                             flush_pending_edits=lambda: setattr(state, 'dirty', True),
                             show_overlay=lambda overlay: overlays.append(overlay),
                             dismiss_overlay=lambda overlay: overlays.remove(overlay),
                             save_layout=lambda: 'saved.json')
    app = SimpleNamespace(sm=SimpleNamespace(current=ScreenMgr.LAYOUT_EDITOR,
                                            current_screen=screen), stop=lambda:None)
    app._confirm_document_quit=lambda scr, save: PhotoboothApp._confirm_document_quit(app,scr,save)
    assert PhotoboothApp._on_request_close(app) is True
    assert state.dirty
    assert overlays
    assert {'Save & quit','Discard & quit','Cancel'} <= {
        widget.text for widget in overlays[0].walk() if hasattr(widget,'text')}


def test_repeated_text_key_is_not_swallowed_as_operator_shortcut(workspace):
    app, clock, screen = workspace
    from kivy.uix.textinput import TextInput
    from libs.screens import ScreenMgr
    field = TextInput(text='Typing')
    screen.add_widget(field)
    field.focus = True
    manager = SimpleNamespace(current=ScreenMgr.OPERATOR_WORKSPACE, current_screen=screen,
                              OPERATOR_WORKSPACE=ScreenMgr.OPERATOR_WORKSPACE,
                              LAYOUT_EDITOR=ScreenMgr.LAYOUT_EDITOR,
                              EVENT_EDITOR=ScreenMgr.EVENT_EDITOR, _operator_keys_down=set())
    assert ScreenMgr._on_key_down(manager,None,114,0,'r',[]) is False
    assert ScreenMgr._on_key_down(manager,None,114,0,'r',[]) is False
    field.focus = False


@pytest.mark.parametrize('field,value', [('name_input','Pending frame name'),
                                         ('layer_name_input','Pending photo name'),
                                         ('page_width_input','800')])
def test_quit_flushes_real_editor_pending_metadata(monkeypatch,field,value):
    from test_layout_editor_kivy import _readonly_tmp, FakeApp, _screen_with_photo
    from photoboothapp import PhotoboothApp
    from libs.screens import ScreenMgr
    root, templates = _readonly_tmp(monkeypatch)
    app=FakeApp(root,templates)
    editor=_screen_with_photo(app,templates)
    editor.save_layout()
    assert not editor.model.dirty
    getattr(editor,field).text=value
    app.sm.current=ScreenMgr.LAYOUT_EDITOR
    app.sm.current_screen=editor
    app.stop=lambda:None
    app._confirm_document_quit=lambda scr,save:PhotoboothApp._confirm_document_quit(app,scr,save)
    try:
        assert PhotoboothApp._on_request_close(app) is True
        assert editor.model.dirty
        if field=='name_input':assert editor.model.document.name==value
        elif field=='layer_name_input':assert editor.model.selected_layers()[0].name==value
        else:assert editor.model.document.page.width==800
        assert app._quit_overlay is not None
    finally:
        for overlay in list(editor._overlays):overlay.close()
        editor._shutdown_preview()
        import shutil
        shutil.rmtree(root)


def test_saving_pending_page_resize_preserves_scaled_selected_geometry(monkeypatch):
    from test_layout_editor_kivy import _readonly_tmp, FakeApp, _screen_with_photo
    root, templates=_readonly_tmp(monkeypatch)
    editor=_screen_with_photo(FakeApp(root,templates),templates)
    try:
        editor.save_layout()
        selected=editor.model.selected_layers()[0]
        x,width=selected.x,selected.width
        editor.page_width_input.text='1200'
        assert editor.save_layout()
        editor.flush_pending_edits()
        selected=editor.model.selected_layers()[0]
        assert editor.model.document.page.width==1200
        assert selected.x==x*2
        assert selected.width==width*2
    finally:
        editor._shutdown_preview()
        import shutil
        shutil.rmtree(root)


@pytest.mark.parametrize('unfinished', [False, True])
def test_edit_frame_button_release_opens_editor_or_guards_session(workspace, unfinished):
    app, clock, screen = workspace
    if unfinished:
        _partial(app, clock, screen)
    button = next(widget for widget in screen._capture_view.walk()
                  if getattr(widget, 'text', '') == 'Edit frame')
    button.dispatch('on_release')
    if unfinished:
        assert screen._guard_overlay is not None
        assert app.transitions == []
        assert screen.controller.session.status == 'active'
    else:
        assert app.transitions == ['layout_editor']


def test_countdown_keeps_live_preview_visible(workspace):
    app, clock, screen = workspace
    app.countdown_default = 5
    screen.controller.begin(0, mode='manual')
    screen.controller.capture_next()
    view = screen._capture_view
    view._refresh()
    assert screen.controller.phase == 'countdown'
    assert view.camera.opacity == 1
    assert view.review_image.opacity == 0
    assert view.overlay_label.opacity == 1
    assert '5' in view.overlay_label.text


def test_operator_header_controls_share_one_vertical_center(workspace):
    from kivy.clock import Clock
    _, _, screen = workspace
    Clock.tick()
    header = screen._header
    controls = list(screen.nav_buttons.values()) + [
        screen.camera_badge, screen.clock_label, screen.photos_button]
    assert screen._brand_box.center_y == pytest.approx(header.center_y, abs=1)
    assert screen._camera_box.center_y == pytest.approx(header.center_y, abs=1)
    assert all(abs(c.center_y - header.center_y) <= 1 for c in controls)
    assert all(c.top <= header.top and c.y >= header.y for c in controls)


def test_operator_entry_expands_undersized_window(workspace):
    from kivy.core.window import Window
    app, clock, screen = workspace
    previous = Window.size
    try:
        Window.size = (800, 600)
        screen.on_entry()
        assert Window.width >= 1024
        assert Window.height >= 700
        assert Window.minimum_width >= 1024
        assert Window.minimum_height >= 700
    finally:
        Window.size = previous


def test_retake_button_release_triggers_selected_capture(workspace):
    app, clock, screen = workspace
    _partial(app, clock, screen)
    view = screen._capture_view
    assert not view.retake_button.disabled
    view.retake_button.dispatch('on_release')
    assert app.capture_running
    assert app.captures_started == [0, 0]


def test_cancel_button_release_opens_confirmation(workspace):
    app, clock, screen = workspace
    _partial(app, clock, screen)
    view = screen._capture_view
    view.cancel_button.dispatch('on_release')
    assert view._overlay is not None
    assert screen.controller.session.status == 'active'


def test_automatic_countdown_labels_the_upcoming_photo(workspace):
    app, clock, screen = workspace
    app.countdown_default = 5
    screen.controller.begin(0, mode='auto')
    screen.controller.start_sequence()
    clock.advance(5)
    app.complete_capture()
    clock.advance(.1)
    screen._capture_view._refresh()
    assert screen.controller.phase == 'countdown'
    assert screen._capture_view.overlay_label.text.startswith('Photo 2\n')


def test_operator_reentry_preserves_retina_window_points(workspace, monkeypatch):
    import libs.operator_workspace as module
    app, clock, screen = workspace

    class RetinaWindow:
        # Kivy: system_size is native points; width/height and size getter are
        # drawable pixels, while assigning size accepts native points.
        system_size = (1280, 800)
        minimum_width = 0
        minimum_height = 0

        @property
        def width(self):
            return self.system_size[0] * 2

        @property
        def height(self):
            return self.system_size[1] * 2

        @property
        def size(self):
            return (self.width, self.height)

        @size.setter
        def size(self, value):
            self.system_size = tuple(value)

        def bind(self, **_kwargs):
            pass

        def unbind(self, **_kwargs):
            pass

    window = RetinaWindow()
    monkeypatch.setattr(module, 'Window', window)
    monkeypatch.setattr(screen, '_show_capture', lambda: None)
    screen.on_entry()
    screen.on_entry()
    assert window.system_size == (1280, 800)


def test_frame_selection_is_remembered_per_event(workspace):
    app, clock, screen = workspace
    import json
    from test_operator_capture import v3_layout
    from libs.template_collage import TemplateCollage
    second = app.templates / 'remembered.json'
    second.write_text(json.dumps(v3_layout([0], name='Remembered frame')))
    app.print_formats.append(TemplateCollage(str(second)))
    app.active_event['settings']['templates'] = [app.template_name, 'remembered.json']
    app.event_store.save_event(app.active_event)
    preferences = {}
    app.get_operator_frame_selection = lambda event_id=None: preferences.get(event_id, '')
    app.set_operator_frame_selection = lambda filename, event_id=None: preferences.__setitem__(event_id, filename)
    view = screen._capture_view
    view._refresh_options()
    assert len(view.frame_spinner.values) == 2
    first_event_name = app.active_event['name']
    view.frame_spinner.text = view._frame_name(app.print_formats[1])
    assert view._current_frame_index() == 1
    assert preferences.get(app.active_event['id']) == 'remembered.json'
    # A refresh (returning from the editor / next session) restores the choice.
    view._refresh_options()
    assert view._current_frame_index() == 1
    # Another event with no saved choice uses its own first assigned frame.
    other = app.event_store.create_event('Other event', settings={'templates': [app.template_name]})
    view._refresh_options()
    view.event_spinner.text = other['name']
    assert view._current_frame_index() == 0
    # Returning to the first event restores its remembered frame.
    view.event_spinner.text = first_event_name
    assert view._current_frame_index() == 1


@pytest.mark.parametrize('size', [(1024, 700), (1280, 800)])
def test_every_operator_page_fits_the_shell_header_and_statusline(workspace, size):
    from kivy.clock import Clock
    from kivy.metrics import dp
    _app, _clock, screen = workspace
    screen.size = (dp(size[0]), dp(size[1]))
    screen._on_window_resize(None, screen.size)
    for _ in range(3):
        Clock.tick()
    for page in ('capture', 'sessions', 'camera'):
        screen.show_page(page)
        for _ in range(3):
            Clock.tick()
        assert screen.content.right <= screen.root_layout.right
        assert screen.content.top < screen.nav_buttons['capture'].y
        assert screen.status_label.top <= screen.content.y
