import json
from unittest.mock import MagicMock

import pytest


def _contrast_ratio(hex1, hex2):
    def rel_lum(h):
        h = h.lstrip('#')
        rgb = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    l1, l2 = rel_lum(hex1), rel_lum(hex2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _rgba_to_hex(rgba):
    return '#{:02x}{:02x}{:02x}'.format(
        int(round(rgba[0] * 255)),
        int(round(rgba[1] * 255)),
        int(round(rgba[2] * 255)),
    )


def test_display_settings_supports_studio_themes_and_custom_accent(monkeypatch, tmp_path):
    from libs import app_paths, display_settings

    cfg = tmp_path / 'config.ini'
    cfg.write_text('# keep comment\n[Operator]\nTHEME = dark\n', encoding='utf-8')
    monkeypatch.setattr(app_paths, 'config_path', lambda: cfg)
    monkeypatch.delenv('INFIBOOTH_THEME', raising=False)

    for name in ('studio_stone', 'archival_print', 'darkroom_olive', 'smoked_graphite'):
        assert display_settings.set_theme(name) is True
        assert display_settings.theme() == name

    assert display_settings.set_accent('#D9462F') is True
    assert display_settings.accent() == '#D9462F'
    assert display_settings.set_accent('not-a-hex') is False
    assert '# keep comment' in cfg.read_text(encoding='utf-8')


def test_all_ui_v2_themes_pass_wcag_aa_contrast_and_apply_live():
    from libs import ui_v2

    assert set(ui_v2.THEME_PRESETS) >= {
        'studio_stone', 'archival_print', 'darkroom_olive', 'smoked_graphite',
    }
    original_theme = ui_v2.THEME
    try:
        for name in ('studio_stone', 'archival_print', 'darkroom_olive', 'smoked_graphite'):
            ui_v2.apply_theme(name)
            assert _contrast_ratio(_rgba_to_hex(ui_v2.TEXT), _rgba_to_hex(ui_v2.BG_PANEL)) >= 10.0
            assert _contrast_ratio(_rgba_to_hex(ui_v2.ERROR), _rgba_to_hex(ui_v2.BG_RAISED)) >= 4.5
            assert _contrast_ratio(_rgba_to_hex(ui_v2.BORDER_STRONG), _rgba_to_hex(ui_v2.BG_APP)) >= 3.0

        ui_v2.apply_theme('studio_stone', accent='#1F7A4C')
        assert _rgba_to_hex(ui_v2.ACCENT) == '#1f7a4c'
    finally:
        ui_v2.apply_theme(original_theme)


def test_paper_button_hover_and_style_input_focus_border():
    from kivy.uix.textinput import TextInput
    from libs import ui_v2

    btn = ui_v2.PaperButton('Start sequence', fill=ui_v2.ACCENT)
    assert hasattr(btn, 'hovered')
    btn.hovered = True
    assert btn.hovered is True
    btn.on_parent(btn, None)

    field = TextInput(text='Event')
    ui_v2.style_input(field, height=36, font_size=13)
    assert getattr(field, '_v2_input_bg', None) is not None


def test_workspace_dock_swap_resize_presets_and_persistence(tmp_path):
    from kivy.uix.widget import Widget
    from libs.workspace_dock import DockPanel, DockWorkspace, WorkspaceLayoutStore

    store_path = tmp_path / 'workspace_layouts.json'
    store = WorkspaceLayoutStore(store_path)

    p_left = DockPanel('stage', 'Live Monitor', Widget())
    p_right = DockPanel('rail', 'Session Rail', Widget())
    dock = DockWorkspace('capture', [p_left, p_right], store=store, default_ratio=0.72)

    assert dock.panel_order() == ['stage', 'rail']
    assert dock.split_ratio == pytest.approx(0.72)

    # Drag-and-drop swap
    dock.swap_panels('stage', 'rail')
    assert dock.panel_order() == ['rail', 'stage']

    # Splitter drag clamped safely
    dock.set_split_ratio(0.95)
    assert dock.split_ratio == pytest.approx(0.80)
    dock.set_split_ratio(0.55)
    assert dock.split_ratio == pytest.approx(0.55)

    # Persists across reload
    dock2 = DockWorkspace('capture', [
        DockPanel('stage', 'Live Monitor', Widget()),
        DockPanel('rail', 'Session Rail', Widget()),
    ], store=WorkspaceLayoutStore(store_path), default_ratio=0.72)
    assert dock2.panel_order() == ['rail', 'stage']
    assert dock2.split_ratio == pytest.approx(0.55)

    # Presets & reset
    dock2.apply_preset('standard')
    assert dock2.panel_order() == ['stage', 'rail']
    assert dock2.split_ratio == pytest.approx(0.72)
    dock2.apply_preset('swapped')
    assert dock2.panel_order() == ['rail', 'stage']


def test_operator_header_has_camera_pill_and_customize_button():
    from libs.operator_header import OperatorHeader

    app = MagicMock()
    app.get_camera_status.return_value = {'available': False, 'model': ''}
    header = OperatorHeader(app, active='capture')
    assert getattr(header, '_camera_pill_rect', None) is not None
    assert getattr(header, 'customize_button', None) is not None
    header.on_parent(header, None)


def test_frame_editor_rulers_guides_and_grid_toggles(monkeypatch, tmp_path):
    from libs import app_paths
    from libs.layout_editor import LayoutEditorScreen

    monkeypatch.setattr(app_paths, 'templates_dir', lambda: tmp_path)
    app = MagicMock()
    app.get_camera_status.return_value = {'available': False, 'model': ''}
    app.event_store = None
    editor = LayoutEditorScreen(app)
    assert editor.rulers_enabled is True
    assert editor.guides_enabled is True
    assert editor.grid_enabled is False

    editor.on_toggle_rulers()
    assert editor.rulers_enabled is False
    editor.on_toggle_guides()
    assert editor.guides_enabled is False
    editor.on_toggle_grid()
    assert editor.grid_enabled is True

    # Photoshop-style pull-out guides from top & left rulers
    from libs.layout_editor import SimpleTouch
    editor.on_toggle_rulers()
    editor.on_toggle_guides()
    canvas = editor.canvas_widget
    canvas.size = (600, 800)
    canvas.pos = (0, 0)
    editor.on_fit()

    # Pull horizontal guide down from top ruler
    t_h = SimpleTouch(300, 795)
    assert canvas.on_touch_down(t_h) is True
    t_h.move(300, 400)
    canvas.on_touch_move(t_h)
    canvas.on_touch_up(t_h)
    assert any(g['axis'] == 'y' for g in canvas.user_guides)

    # Pull vertical guide right from left ruler
    t_v = SimpleTouch(5, 400)
    assert canvas.on_touch_down(t_v) is True
    t_v.move(300, 400)
    canvas.on_touch_move(t_v)
    canvas.on_touch_up(t_v)
    assert any(g['axis'] == 'x' for g in canvas.user_guides)

    # Drag vertical guide back onto left ruler to delete it
    v_idx = next(i for i, g in enumerate(canvas.user_guides) if g['axis'] == 'x')
    vx, _ = canvas.transform.doc_to_view(canvas.user_guides[v_idx]['pos'], 0)
    t_del = SimpleTouch(vx, 200)
    assert canvas.on_touch_down(t_del) is True
    t_del.move(5, 200)
    canvas.on_touch_move(t_del)
    canvas.on_touch_up(t_del)
    assert not any(g['axis'] == 'x' for g in canvas.user_guides)

    editor.global_header.on_parent(editor.global_header, None)
