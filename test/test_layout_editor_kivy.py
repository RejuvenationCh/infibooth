"""Opt-in real-Kivy regression for operator Task 5 frame editor recomposition.

Drives the REAL Kivy widgets under mock GL (no camera, no browser, no network):

* one practical toolbar row; left named-layer list, centre EditorCanvas, right
  contextual inspector; readable at 1024x700 and 1280x800 logical points;
* pending inspector fields are flushed/validated by Save and by Cmd+S while a
  TextInput is focused (invalid values never save old geometry);
* Save & use explicitly names the target event and reconciles an open event
  draft without losing unrelated pending fields (and a later save cannot revert
  the assignment);
* existing capabilities remain reachable (undo/redo, crop, save copy, six
  placements/three captures, legacy relative artwork proof==final from a foreign
  CWD).

Opt-in only because real Kivy widgets need a mock GL window and are slow:

    PHOTOBOOTH_KIVY_WIDGET_TESTS=1 .venv/bin/python -m pytest \
        test/test_layout_editor_kivy.py -q
"""

import os
import sys
import tempfile
from pathlib import Path

import pytest

OPT_IN_ENV = 'PHOTOBOOTH_KIVY_WIDGET_TESTS'
_ENABLED = os.environ.get(OPT_IN_ENV) == '1'

pytestmark = pytest.mark.skipif(
    not _ENABLED,
    reason=f'set {OPT_IN_ENV}=1 to run the real Kivy frame editor tests',
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

if _ENABLED:
    os.environ.setdefault('KIVY_NO_ARGS', '1')
    os.environ.setdefault('KIVY_GL_BACKEND', 'mock')

_editor_module = None


def _kivy():
    """Import Kivy + editor modules lazily (only in opt-in runs)."""
    global _editor_module
    if _editor_module is None:
        from kivy.base import EventLoop
        from kivy.core.window import Window
        from kivy.metrics import Metrics, dp
        EventLoop.ensure_window()
        from libs import layout_document
        from libs.event_editor import EventEditorScreen
        from libs.events import EventStore
        from libs.layout_editor import (
            EventTargetOverlay,
            LayoutEditorScreen,
            SimpleTouch,
        )
        from libs.screens import ScreenMgr
        _editor_module = {
            'EventLoop': EventLoop, 'Window': Window, 'Metrics': Metrics,
            'dp': dp,
            'layout_document': layout_document,
            'EventEditorScreen': EventEditorScreen, 'EventStore': EventStore,
            'EventTargetOverlay': EventTargetOverlay,
            'LayoutEditorScreen': LayoutEditorScreen, 'SimpleTouch': SimpleTouch,
            'ScreenMgr': ScreenMgr,
        }
    return _editor_module


class FakeSM:
    def __init__(self):
        self.current = _kivy()['ScreenMgr'].LAYOUT_EDITOR
        self.screens = {}

    def get_screen(self, name):
        screen = self.screens.get(name)
        if screen is None:
            raise KeyError(name)
        return screen


class FakeApp:
    def __init__(self, data_root, templates_dir):
        self.title = 'InfiBooth'
        self.sm = FakeSM()
        self.event_store = _kivy()['EventStore'](Path(data_root) / 'events')
        self.templates_dir = Path(templates_dir)
        self.transitions = []
        self.format_reloads = 0

    def transition_to(self, screen, **kwargs):
        self.transitions.append(screen)
        self.sm.current = screen

    def reload_layouts(self):
        self.format_reloads += 1


def _readonly_tmp(monkeypatch):
    root = Path(tempfile.mkdtemp(prefix='infibooth-editor-ui-'))
    templates = root / 'templates'
    templates.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv('PHOTOBOOTH_DATA_ROOT', str(root))
    return root, templates


def _make_editor(app, templates):
    LayoutEditorScreen = _kivy()['LayoutEditorScreen']
    ScreenMgr = _kivy()['ScreenMgr']
    screen = LayoutEditorScreen(app, name=ScreenMgr.LAYOUT_EDITOR)
    screen.size = (1024, 700)
    screen.pos = (0, 0)
    screen.on_entry()
    screen._force_layout()
    return screen


def _screen_with_photo(app, templates, name='Task Five Frame'):
    screen = _make_editor(app, templates)
    screen._new_layout()
    screen.model.new_layout(600, 1800, name=name)
    screen.on_add_photo()
    return screen


def _write_legacy_with_relative_artwork(templates):
    from PIL import Image
    Image.new('RGB', (120, 120), (0, 190, 0)).save(templates / 'art.png')
    import json
    (templates / 'legacy-art.json').write_text(json.dumps({
        'schema_version': 2, 'name': 'Legacy Art', 'photos': [],
        'page': {'width': 600, 'height': 900}, 'background': 'art.png',
    }), encoding='utf-8')


def _press(screen, keycode, codepoint='', modifiers=()):
    return screen._on_key_down(None, keycode, 0, codepoint, list(modifiers))


def _force_logical_size(screen, width, height):
    """Lay the editor out at a logical window size (mock window resizes are async)."""
    from kivy.metrics import Metrics
    from kivy.uix.boxlayout import BoxLayout
    from kivy.uix.floatlayout import FloatLayout
    density = Metrics.density
    screen.root_layout.size = (width * density, height * density)
    screen.root_layout.pos = (0, 0)

    def layout_tree(widget):
        if not isinstance(widget, (BoxLayout, FloatLayout)):
            return
        widget.do_layout()
        for child in widget.children:
            layout_tree(child)

    layout_tree(screen.root_layout)
    screen.canvas_widget.fit()
    return density


# ---------------------------------------------------------------------------
# Three-pane composition, read compaction and contextual inspector
# ---------------------------------------------------------------------------

def test_three_pane_layout_toolbar_and_readable_sizes(monkeypatch):
    root, templates = _readonly_tmp(monkeypatch)
    app = FakeApp(root, templates)
    screen = _screen_with_photo(app, templates)
    for width, height in ((1024, 700), (1280, 800)):
        density = _force_logical_size(screen, width, height)
        logical = lambda value: value / density
        assert logical(screen.toolbar.height) <= 52
        assert logical(screen.left_pane.width) >= 200
        assert logical(screen.canvas_pane.width) >= 380
        assert logical(screen.right_pane.width) >= 270
        # One toolbar row with primary actions reachable inside the window.
        assert all(child.height <= screen.toolbar.height + 2
                   for child in screen.toolbar.children)
        save_use_right = screen.save_use_button.to_window(
            screen.save_use_button.right, 0)[0]
        assert save_use_right <= screen.root_layout.width + 1
        assert screen.save_use_button.width > 0
        assert screen.save_use_button.height > 0
        labels = {child.text for child in screen.toolbar.children
                  if hasattr(child, 'text')}
        assert {'SAVE', 'SAVE COPY', 'SAVE & USE', 'UNDO', 'REDO',
                'Add photo area', 'Import frame...', 'Add text'} <= labels

    # Layer names stay distinguishable in the compact left pane.
    screen.model.new_layout(600, 1800)
    screen.on_add_text()
    first = screen.model.selected_ids[0]
    screen.model.rename_layer(first, 'Event title for the annual gala night')
    screen.on_add_text()
    second = screen.model.selected_ids[0]
    screen.model.rename_layer(second, 'Event title for the annual gala awards')
    screen._refresh_all()
    displays = [child.display_text for child in screen.layer_panel.grid.children]
    assert len(displays) == 2
    assert len(set(displays)) == 2
    assert all('TEXT' in text for text in displays)
    assert any('\u2026' in text for text in displays)

    # Right inspector is contextual, not a whole-document wall.
    screen.select_layer(first)
    assert 'font_size' in screen._inspector
    assert 'source_spinner' not in screen._inspector
    screen.on_add_photo()
    assert 'source_spinner' in screen._inspector
    assert 'font_size' not in screen._inspector
    # Page dimensions/captures stay visible.
    assert '600' in screen.page_info_label.text
    assert 'photo' in screen.capture_info_label.text


# ---------------------------------------------------------------------------
# Pending/invalid inspector values + Cmd+S while focused (and plain typing)
# ---------------------------------------------------------------------------

def test_cmd_s_flushes_focused_valid_field_and_blocks_invalid_field(monkeypatch):
    root, templates = _readonly_tmp(monkeypatch)
    app = FakeApp(root, templates)
    screen = _screen_with_photo(app, templates)
    photo_id = screen.model.selected_ids[0]
    filename = screen.save_layout()
    assert filename
    path = templates / filename
    saved_before = path.read_text(encoding='utf-8')
    assert int(screen.model.get_layer(photo_id).x) != 123

    # Invalid focused value: Cmd+S is handled, reports the error, does not save.
    field = screen._inspector['x']
    field.text = 'not-a-number'
    field.focus = True
    assert _press(screen, 115, 's', ['meta']) is True
    assert int(screen.model.get_layer(photo_id).x) == 174  # old geometry untouched
    assert path.read_text(encoding='utf-8') == saved_before
    assert 'must be numbers' in screen.status_label.text.lower()
    assert screen.model.dirty is False  # document was not mutated
    field.focus = False

    # Valid focused value: Cmd+S flushes it, saves the new geometry and clears dirty.
    field.focus = True
    field.text = '123'
    assert _press(screen, 115, 's', ['meta']) is True
    field.focus = False
    assert int(screen.model.get_layer(photo_id).x) == 123
    import json
    saved = json.loads(path.read_text(encoding='utf-8'))
    saved_photo = next(layer for layer in saved['layers'] if layer['id'] == photo_id)
    assert saved_photo['x'] == 123
    assert screen.model.dirty is False


# ---------------------------------------------------------------------------
# Save & use: explicit named event + open dirty event draft reconciliation
# ---------------------------------------------------------------------------

def _make_event_screen(app, templates):
    EventEditorScreen = _kivy()['EventEditorScreen']
    ScreenMgr = _kivy()['ScreenMgr']
    screen = EventEditorScreen(app, templates_dir=templates,
                               name=ScreenMgr.EVENT_EDITOR)
    screen.size = (1024, 700)
    screen.pos = (0, 0)
    app.sm.screens[ScreenMgr.EVENT_EDITOR] = screen
    screen.on_entry()
    screen._force_layout()
    return screen


def test_save_and_use_reconciles_open_dirty_event_draft(monkeypatch):
    root, templates = _readonly_tmp(monkeypatch)
    app = FakeApp(root, templates)
    store = app.event_store
    event_a = store.create_event('Gala Alpha')
    event_b = store.create_event('Gala Beta')
    store.set_active_event_id(event_a['id'])
    event_screen = _make_event_screen(app, templates)
    event_screen._select_event(event_a['id'])
    # Operator has pending, not-yet-saved event fields, then opens the frame editor.
    event_screen.timing_inputs['countdown_first'].text = '11'
    assert event_screen.apply_form_to_model() == []
    assert event_screen.model.draft['settings']['countdown_first'] == 11
    assert event_screen.has_unsaved_changes() is True

    editor = _screen_with_photo(app, templates, name='Assigned Frame')
    filename = editor.save_layout()
    assert filename
    # The target event is explicitly visible/selected before Save & use.
    editor.set_event_target(event_a['id'])
    assert 'Gala Alpha' in editor.event_target_button.text
    assert editor.on_enable_for_event() is not None
    stored_a = store.get_event(event_a['id'])
    assert filename in stored_a['settings']['templates']
    # Unrelated pending event fields survive in the open draft and are not
    # written to disk until the operator saves the event.
    assert event_screen.model.draft['settings']['countdown_first'] == 11
    assert event_screen.model.draft['settings']['templates'] == [filename]
    assert 'countdown_first' not in stored_a['settings']
    # Saving the older draft later keeps the assignment (no silent revert).
    assert event_screen.save_current() is True
    stored_after = store.get_event(event_a['id'])
    assert filename in stored_after['settings']['templates']
    assert stored_after['settings']['countdown_first'] == 11

    # Explicit other target: Gala Beta gets the frame; the Alpha draft is untouched.
    editor.set_event_target(event_b['id'])
    assert 'Gala Beta' in editor.event_target_button.text
    assert editor.save_and_use_for_event() is not None
    assert filename in store.get_event(event_b['id'])['settings']['templates']
    assert filename in store.get_event(event_a['id'])['settings']['templates']


def test_save_and_use_shows_explicit_event_chooser(monkeypatch):
    root, templates = _readonly_tmp(monkeypatch)
    app = FakeApp(root, templates)
    store = app.event_store
    event_a = store.create_event('Chooser Event A')
    event_b = store.create_event('Chooser Event B')
    store.set_active_event_id(event_a['id'])
    editor = _screen_with_photo(app, templates, name='Chooser Frame')
    assert editor.save_layout()
    editor.show_overlay(_kivy()['EventTargetOverlay'](
        editor, editor.list_target_events()))
    overlay = editor._overlays[-1]
    assert isinstance(overlay, _kivy()['EventTargetOverlay'])
    labels = [child.text for child in overlay.walk()
              if hasattr(child, 'text') and 'SAVE & USE FOR' in str(child.text)]
    assert any('Chooser Event A' in text for text in labels)
    assert any('Chooser Event B' in text for text in labels)
    overlay.close()


# ---------------------------------------------------------------------------
# Existing capabilities preserved: six placements / three captures, crop,
# undo/redo, save copy, legacy relative artwork proof==final from foreign CWD
# ---------------------------------------------------------------------------

def test_existing_editor_capabilities_survive_recomposition(monkeypatch):
    import json
    import numpy as np
    root, templates = _readonly_tmp(monkeypatch)
    app = FakeApp(root, templates)
    editor = _make_editor(app, templates)
    editor._new_layout()
    for _ in range(3):
        editor.on_add_photo()
    photo_ids = [layer.id for layer in editor.model.document.photo_layers()]
    for layer_id in photo_ids:
        editor.select_layer(layer_id)
        editor.on_duplicate_layer()
    assert len(editor.model.document.photo_layers()) == 6
    assert sorted(editor.model.get_slot_sources()) == [0, 0, 1, 1, 2, 2]
    assert editor.model.get_capture_count() == 3
    editor._refresh_all()
    assert '6' in editor.capture_info_label.text
    assert '3' in editor.capture_info_label.text

    # Crop through the visible contextual inspector.
    editor.select_layer(photo_ids[0])
    editor._inspector['crop_x'].text = '0.25'
    editor._inspector['zoom'].text = '1.5'
    editor.on_apply_crop()
    crop = editor.model.get_layer(photo_ids[0]).crop
    assert crop['x'] == pytest.approx(0.25)
    assert crop['zoom'] == pytest.approx(1.5)

    # Undo/redo still works.
    before = editor.model.layout
    editor.on_undo()
    assert editor.model.layout != before
    editor.on_redo()
    assert editor.model.layout == before

    # Save copy keeps a separate portable document.
    filename = editor.save_layout()
    assert filename
    copy_name = editor.on_save_as()
    assert copy_name and copy_name != filename
    assert (templates / copy_name).is_file()
    assert json.loads((templates / copy_name).read_text())['schema_version'] == 3

    # Legacy relative artwork: editor proof equals the real booth renderer, even
    # when the process CWD is outside the data root.
    _write_legacy_with_relative_artwork(templates)
    foreign = root / 'foreign-cwd'
    foreign.mkdir()
    monkeypatch.chdir(foreign)
    editor.open_layout('legacy-art.json')
    proof = editor.render_preview_now().copy()
    final = editor.model.render_with_images(editor.model.sample_image_paths())
    assert np.array_equal(proof, final)
    assert proof[5, 5].tolist() == [0, 190, 0]
    saved_legacy = editor.save_layout()
    assert saved_legacy == 'legacy-art.json'
    stored = json.loads((templates / saved_legacy).read_text())
    portable_text = json.dumps(stored)
    assert str(root) not in portable_text
    assert any(asset.get('kind') == 'reference' for asset in stored['assets'].values())
    from libs.template_collage import TemplateCollage
    booth = TemplateCollage(str(templates / saved_legacy)).assemble([])
    assert np.array_equal(editor.render_preview_now(), booth)


# ---------------------------------------------------------------------------
# Operator-workspace return + currently selected event naming
# ---------------------------------------------------------------------------

def _confirm_overlays(screen):
    return [overlay for overlay in screen._overlays
            if overlay.__class__.__name__ == 'ConfirmOverlay']


def test_back_returns_to_operator_workspace_with_unsaved_confirmation(monkeypatch):
    ScreenMgr = _kivy()['ScreenMgr']
    root, templates = _readonly_tmp(monkeypatch)
    app = FakeApp(root, templates)
    editor = _make_editor(app, templates)
    workspace = ScreenMgr.OPERATOR_WORKSPACE

    # Old/standalone path: Back still goes to START.
    app._operator_return_screen = None
    editor.on_back()
    assert app.transitions[-1] == ScreenMgr.START

    # Shell path: clean Back returns to the operator workspace.
    app._operator_return_screen = workspace
    editor.on_back()
    assert app.transitions[-1] == workspace

    # Dirty document: Back asks first, then returns to the workspace.
    editor.on_add_photo()
    assert editor.model.dirty is True
    editor.on_back()
    overlays = _confirm_overlays(editor)
    assert overlays, 'dirty Back must ask before discarding'
    overlays[-1]._confirm()
    assert app.transitions[-1] == workspace
    assert not _confirm_overlays(editor)

    # Event editor has the same shell return behavior.
    event_screen = _make_event_screen(app, templates)
    event = app.event_store.create_event('Return Event')
    event_screen._select_event(event['id'])
    event_screen.on_back()
    assert app.transitions[-1] == workspace
    event_screen.model.set_timing(countdown_first=13)
    event_screen.on_back()
    event_overlays = [overlay for overlay in event_screen._overlays
                      if overlay.__class__.__name__ == 'EventEditorOverlay']
    assert event_overlays, 'dirty event Back must ask before discarding'
    assert event_screen.has_unsaved_changes() is True


def test_save_and_use_names_currently_selected_event(monkeypatch):
    ScreenMgr = _kivy()['ScreenMgr']
    root, templates = _readonly_tmp(monkeypatch)
    app = FakeApp(root, templates)
    store = app.event_store
    event_a = store.create_event('Workspace Event A')
    event_b = store.create_event('Workspace Event B')
    store.set_active_event_id(event_a['id'])
    event_screen = _make_event_screen(app, templates)
    event_screen._select_event(event_b['id'])
    assert event_screen.selected_event_id == event_b['id']

    editor = _screen_with_photo(app, templates, name='Current Event Frame')
    # With no explicit target, the currently selected event (not merely the
    # active one) is named as the Save & use target.
    editor.target_event_id = None
    editor._refresh_event_target()
    assert editor.target_event_id == event_b['id']
    assert 'Workspace Event B' in editor.event_target_button.text
    filename = editor.save_layout()
    assert filename
    assert editor.save_and_use_for_event() is not None
    assert filename in store.get_event(event_b['id'])['settings']['templates']
    assert filename not in store.get_event(event_a['id'])['settings']['templates']

    # A shell-provided selected-event id is honoured as well.
    editor.target_event_id = None
    app._operator_selected_event_id = event_a['id']
    editor._refresh_event_target()
    assert editor.target_event_id == event_a['id']
    assert 'Workspace Event A' in editor.event_target_button.text


# ---------------------------------------------------------------------------
# Layer list: drag reorder both directions, arrows, hints, drop mapping
# ---------------------------------------------------------------------------

def _layer_rows(screen):
    return list(screen.layer_panel.display_rows())


def _find_row(screen, layer_id):
    rows = [row for row in _layer_rows(screen) if row.layer_id == layer_id]
    assert rows, f'no row for layer {layer_id}'
    return rows[0]


def _attach_editor(screen):
    """Attach the screen to the real Window so widget transforms are realistic."""
    Window = _kivy()['Window']
    Window.add_widget(screen)
    screen.size = Window.size
    screen.pos = (0, 0)
    screen._force_layout()
    return screen


def _detach_editor(screen):
    Window = _kivy()['Window']
    if screen.parent is not None:
        Window.remove_widget(screen)


def _layout_widgets(widget):
    from kivy.uix.boxlayout import BoxLayout
    if isinstance(widget, BoxLayout):
        widget.do_layout()
        for child in widget.children:
            _layout_widgets(child)


def _layout_layer_panel(screen):
    panel = screen.layer_panel
    panel.update_from_scroll()
    panel.grid.do_layout()
    for row in _layer_rows(screen):
        row.do_layout()
        for child in row.children:
            _layout_widgets(child)


def _row_window_center(row):
    return row.to_window(row.width / 2.0, row.height / 2.0)


def _drag_row_to_window(screen, row, window_x, window_y):
    """Drive the real drag handle with synthetic touches."""
    handle = row.drag_handle
    # Start at the handle centre in window coordinates (local -> window).
    hx, hy = handle.to_window(handle.width / 2.0, handle.height / 2.0,
                              initial=False)
    touch = _kivy()['SimpleTouch'](hx, hy)
    assert handle.on_touch_down(touch) is True
    assert screen.layer_panel._drag_layer_id == row.layer_id
    touch.move(window_x, window_y)
    assert handle.on_touch_move(touch) is True
    panel = screen.layer_panel
    assert panel._drag_layer_id == row.layer_id
    assert panel._drag_row is not None and panel._drag_row.drag_active is True
    assert len(panel._drop_line.points) == 4, 'drop insertion feedback missing'
    assert panel._drop_target_row is not None, 'drop target row feedback missing'
    assert panel._drop_target_row is not row
    assert handle.on_touch_up(touch) is True
    assert panel._drag_layer_id is None
    assert panel._drop_target_row is None
    assert panel._drop_line.points == []


def _make_multi_layer_editor(app, templates, count=3):
    editor = _make_editor(app, templates)
    editor._new_layout()
    for index in range(count):
        editor.on_add_photo()
        layer = editor.model.selected_ids[0]
        editor.model.rename_layer(layer, f'Layer {index + 1}')
    editor.model.clear_selection()
    editor._refresh_all()
    _force_logical_size(editor, 1024, 700)
    _layout_layer_panel(editor)
    return editor


def test_layer_drag_reorder_both_directions_and_gap_mapping(monkeypatch):
    root, templates = _readonly_tmp(monkeypatch)
    app = FakeApp(root, templates)
    editor = _make_multi_layer_editor(app, templates, 3)
    _attach_editor(editor)
    _force_logical_size(editor, 1024, 700)
    _layout_layer_panel(editor)
    bottom_id = editor.model.layers[0].id
    top_id = editor.model.layers[-1].id
    rows = _layer_rows(editor)
    assert [row.layer_id for row in rows] == [layer.id for layer in
                                              reversed(editor.model.layers)]

    # Drag the back/bottom row above the front row: it becomes the front layer.
    top_row = rows[0]
    # Row positions for the panel mapping use parent coordinates (row.x/row.y).
    drop_x, drop_y_top = top_row.to_window(top_row.x + top_row.width / 2.0,
                                           top_row.y + top_row.height)
    drop_y = drop_y_top - 2  # above the front row's centre
    _drag_row_to_window(editor, rows[-1], drop_x, drop_y)
    assert editor.model.layers[-1].id == bottom_id
    assert editor.layer_panel.display_rows()[0].layer_id == bottom_id

    # Drag it back to the bottom: corrected insertion mapping, not inverted.
    editor._refresh_all()
    _force_logical_size(editor, 1024, 700)
    _layout_layer_panel(editor)
    rows = _layer_rows(editor)
    dragged_row = _find_row(editor, bottom_id)
    bottom_row = rows[-1]
    drop_x, drop_y_bottom = bottom_row.to_window(
        bottom_row.x + bottom_row.width / 2.0, bottom_row.y)
    drop_y = drop_y_bottom + 4  # below the last row centre
    _handle_x, handle_y = dragged_row.drag_handle.to_window(
        dragged_row.drag_handle.width / 2.0,
        dragged_row.drag_handle.height / 2.0, initial=False)
    _drag_row_to_window(editor, dragged_row, drop_x, drop_y)
    assert editor.model.layers[0].id == bottom_id
    assert editor.layer_panel.display_rows()[-1].layer_id == bottom_id
    assert editor.model.layers[-1].id == top_id

    # Middle layer inserted between two rows maps to the right document slot.
    editor._refresh_all()
    _force_logical_size(editor, 1024, 700)
    _layout_layer_panel(editor)
    rows = _layer_rows(editor)
    middle = editor.model.layers[1].id
    target_row = rows[1]
    target_x, target_y = target_row.to_window(
        target_row.x + target_row.width / 2.0,
        target_row.y + target_row.height / 2.0)
    target = editor.layer_panel.document_index_at_window(
        target_x, target_y, dragged_layer_id=middle)
    assert target is not None
    assert editor.model.layers[target].id == rows[1].layer_id


def test_layer_row_arrow_buttons_reorder(monkeypatch):
    root, templates = _readonly_tmp(monkeypatch)
    app = FakeApp(root, templates)
    editor = _make_multi_layer_editor(app, templates, 3)
    _attach_editor(editor)
    _force_logical_size(editor, 1024, 700)
    _layout_layer_panel(editor)
    bottom_id = editor.model.layers[0].id
    before = list(editor.model.layers)
    row = _find_row(editor, bottom_id)
    row.up_button.dispatch('on_release')
    assert [layer.id for layer in editor.model.layers] != [layer.id for layer in before]
    assert editor.model.layers.index(editor.model.get_layer(bottom_id)) == 1
    # The per-row DOWN button moves it back.
    editor._refresh_all()
    row = _find_row(editor, bottom_id)
    row.down_button.dispatch('on_release')
    assert editor.model.layers[0].id == bottom_id
    # Both buttons have readable labels and the handle is large enough to grab.
    row = _find_row(editor, bottom_id)
    assert '\u25b2' in row.up_button.text and 'UP' in row.up_button.text
    assert '\u25bc' in row.down_button.text and 'DN' in row.down_button.text
    assert row.drag_handle.width >= _kivy()['dp'](38)


def test_layer_panel_hints_selected_row_and_inspector_empty_state(monkeypatch):
    root, templates = _readonly_tmp(monkeypatch)
    app = FakeApp(root, templates)
    editor = _make_multi_layer_editor(app, templates, 2)
    assert 'Top = front' in editor.layer_hint_label.text
    assert 'reorder' in editor.layer_hint_label.text
    assert '2 layers' in editor.layer_count_label.text
    # Selected row is visually distinct (accent background + dark label text).
    layer_id = editor.model.layers[0].id
    editor.select_layer(layer_id)
    row = _find_row(editor, layer_id)
    assert row.selected is True
    accent = editor  # readability: selected row differs from an unselected one
    other = [r for r in _layer_rows(editor) if r.layer_id != layer_id][0]
    assert row.name_button.background_color != other.name_button.background_color
    assert row.name_button.color != other.name_button.color

    # Double-clicking a row starts inline rename (cheap, no modal).
    row._on_name_release()
    row._on_name_release()
    assert editor.layer_name_input.focus is True
    assert editor.layer_name_input.text == editor.model.get_layer(layer_id).name

    # Helpful inspector empty state when nothing is selected.
    editor.model.clear_selection()
    editor._refresh_all()
    labels = [child.text for child in editor.inspector_container.children
              if hasattr(child, 'text')]
    joined = ' '.join(labels).lower()
    assert 'no layer selected' in joined
    assert 'canvas' in joined and 'layers' in joined


def test_layer_panel_auto_scroll_near_edges(monkeypatch):
    root, templates = _readonly_tmp(monkeypatch)
    app = FakeApp(root, templates)
    editor = _make_multi_layer_editor(app, templates, 12)
    _attach_editor(editor)
    panel = editor.layer_panel
    _force_logical_size(editor, 1024, 700)
    _layout_layer_panel(editor)
    first_row = _layer_rows(editor)[0]
    panel.start_drag(first_row.layer_id)
    panel.scroll_y = 0.5
    # Pointer at the bottom edge of the viewport: reveal rows below.
    bottom_point = panel.to_window(panel.width / 2.0, 2, initial=False)
    panel.update_drag(*bottom_point)
    panel._auto_scroll_tick(0)
    assert panel.scroll_y < 0.5
    panel.scroll_y = 0.5
    top_point = panel.to_window(panel.width / 2.0, panel.height - 2,
                                initial=False)
    panel.update_drag(*top_point)
    panel._auto_scroll_tick(0)
    assert panel.scroll_y > 0.5
    panel.cancel_drag()


def test_layer_drag_handle_and_row_buttons_readable_at_both_sizes(monkeypatch):
    root, templates = _readonly_tmp(monkeypatch)
    app = FakeApp(root, templates)
    editor = _make_multi_layer_editor(app, templates, 2)
    dp = _kivy()['dp']
    for width, height in ((1024, 700), (1280, 800)):
        density = _force_logical_size(editor, width, height)
        _layout_layer_panel(editor)
        hint = editor.layer_hint_label
        assert hint.height / density >= 16
        # Hint text fits the left pane width (no clipped render request).
        assert hint.texture_size[0] <= hint.width + 1
        row = _layer_rows(editor)[0]
        for button in (row.up_button, row.down_button, row.visibility_button,
                       row.lock_button, row.drag_handle):
            assert button.width >= dp(38)
            assert button.height >= dp(30) or button is row.drag_handle
