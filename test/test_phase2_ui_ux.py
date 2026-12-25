from pathlib import Path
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


def test_event_launch_opens_operator_workspace_not_legacy_start():
    src_app = Path('photoboothapp.py').read_text(encoding='utf-8')
    idx = src_app.index('def launch_booth_from_event_setup')
    block = src_app[idx:idx + 400]
    assert 'ScreenMgr.OPERATOR_WORKSPACE' in block
    assert 'ScreenMgr.START' not in block

    src_ev = Path('libs/event_editor.py').read_text(encoding='utf-8')
    idx2 = src_ev.index('def launch_booth(')
    block2 = src_ev[idx2:idx2 + 1200]
    assert 'ScreenMgr.OPERATOR_WORKSPACE' in block2


def test_operator_workspace_on_entry_rebinds_window_size():
    src = Path('libs/operator_workspace.py').read_text(encoding='utf-8')
    idx = src.index('def on_entry(self, kwargs={}):')
    block = src[idx:idx + 1200]
    assert 'Window.bind(size=self._on_window_resize)' in block


def test_operator_capture_snapshot_emits_retaking_flag():
    from libs.operator_capture import OperatorCaptureController

    ctrl = OperatorCaptureController.__new__(OperatorCaptureController)
    ctrl.app = MagicMock()
    ctrl.app.get_camera_status.return_value = {'available': True, 'message': ''}
    ctrl.phase = 'countdown'
    ctrl.mode = 'auto'
    ctrl.session = None
    ctrl.format_idx = 0
    ctrl.format_filename = 'frame.json'
    ctrl.required_captures = 3
    ctrl.selected_source = 0
    ctrl.countdown = 3
    ctrl.error = None
    ctrl.save_error = None
    ctrl.saved_session_id = None
    ctrl.outputs = []
    ctrl._camera_ready = True
    ctrl._camera_message = ''
    ctrl._retake_source = 0
    ctrl._capture_session_id = None
    ctrl._sequence_remaining = 0
    ctrl._pending_save = False
    ctrl._capture_in_flight = False
    ctrl._cancel_after_capture = False

    snap = ctrl.snapshot()
    assert snap.get('retaking') is True
    ctrl._retake_source = None
    assert ctrl.snapshot().get('retaking') is False


def test_capture_workspace_uses_can_retake_and_clean_camera_name_and_live_selection():
    src = Path('libs/operator_workspace.py').read_text(encoding='utf-8')
    assert "f'{model} (Control)'" not in src
    assert "self.retake_button.disabled = not snapshot.get('can_retake')" in src
    assert 'Space or Enter repeats the primary action' not in src


def test_sessions_view_uses_selected_session_share_status_first():
    src = Path('libs/operator_views.py').read_text(encoding='utf-8')
    idx = src.index('def _share_status(self):')
    block = src[idx:idx + 900]
    assert 'selected_session_share_status(self.app, self._selected_session)' in block
    assert 'get_share_status' not in block


def test_ui_v2_wcag_aa_contrast():
    from libs import ui_v2

    if ui_v2.IS_DARK:
        err = _rgba_to_hex(ui_v2.ERROR)
        panel = _rgba_to_hex(ui_v2.BG_PANEL)
        raised = _rgba_to_hex(ui_v2.BG_RAISED)
        border_strong = _rgba_to_hex(ui_v2.BORDER_STRONG)
        app_bg = _rgba_to_hex(ui_v2.BG_APP)
        assert _contrast_ratio(err, panel) >= 4.5
        assert _contrast_ratio(err, raised) >= 4.5
        assert _contrast_ratio(border_strong, app_bg) >= 3.0


def test_web_gallery_preserves_strip_aspect_and_hides_admin_links():
    gallery = Path('web/gallery/index.html').read_text(encoding='utf-8')
    assert 'object-fit: contain' in gallery
    assert '<h1>' in gallery
    assert 'href="/admin"' not in gallery

    empty = Path('web/gallery/empty.html').read_text(encoding='utf-8')
    assert 'href="/admin"' not in empty
    assert '📸' not in empty


def test_web_admin_logs_escapes_dynamic_fields():
    logs_html = Path('web/admin/logs.html').read_text(encoding='utf-8')
    assert 'button.innerHTML' not in logs_html
    assert 'logList.innerHTML' not in logs_html


def test_web_theme_css_a11y_and_contrast():
    css = Path('web/assets/theme.css').read_text(encoding='utf-8')
    assert ':focus-visible' in css
    assert 'prefers-reduced-motion' in css
    assert 'min-height: 44px' in css

    import re
    vars_map = dict(re.findall(r'(--[\w-]+):\s*(#[0-9a-fA-F]{6})', css))
    assert _contrast_ratio(vars_map['--text-muted'], '#ffffff') >= 4.5
    assert _contrast_ratio('#ffffff', vars_map['--accent']) >= 4.5
    assert _contrast_ratio('#ffffff', vars_map['--success']) >= 4.5
    # Warning button either dark text or dark amber background passing AA
    assert (
        _contrast_ratio('#ffffff', vars_map['--warning']) >= 4.5
        or 'color: #1f1a14' in css
        or 'color: #1a1814' in css
    )


def test_web_guest_share_and_admin_copy_cleanliness():
    share = Path('web/guest/share.html').read_text(encoding='utf-8')
    assert '&#9203;' not in share
    assert 'fetchpriority="high"' in share
    assert 'role="button" aria-disabled="true"' not in share
    assert 'setTimeout' in share  # auto-poll processing page

    admin = Path('web/admin/index.html').read_text(encoding='utf-8')
    assert "Supprimer l'image" not in admin
    assert "Ajoute une image personnalisée" not in admin
