"""Packaged desktop acceptance checks for event setup + layered editor.

Driven by ``InfiBooth --desktop-check <dir>`` inside the real Kivy app. All steps use
the actual widget-tree handlers (no browser, no webview) and isolated data roots.
"""

from __future__ import annotations

import json
import os
import traceback

from libs import app_paths


def run_desktop_check(app, output_dir):
    results = {
        'product': 'InfiBooth',
        'kind': 'desktop-event-editor-check',
        'output_dir': os.path.abspath(output_dir),
        'data_root': str(app_paths.data_root()),
        'steps': [],
        'ok': False,
    }

    def step(step_name, **data):
        entry = {'step': step_name, **data}
        results['steps'].append(entry)
        print('DESKTOP_STEP ' + json.dumps(entry, default=str), flush=True)

    try:
        os.makedirs(output_dir, exist_ok=True)
        from libs.screens import ScreenMgr
        assert app.title == 'InfiBooth'

        # Operator entry point: start screen -> event setup, with no camera.
        app.transition_to(ScreenMgr.START)
        start = app.sm.get_screen(ScreenMgr.START)
        assert hasattr(start, 'events_button')
        start.on_events_editor()
        assert app.sm.current == ScreenMgr.EVENT_EDITOR
        screen = app.sm.get_screen(ScreenMgr.EVENT_EDITOR)
        step('operator_action_start_screen_events', opened_events=True,
             camera_present=app.devices is not None)

        # Camera setup path exists on the error/diagnostic screens without blocking authoring.
        app.transition_to(ScreenMgr.ERROR, message='camera absent (desktop check)')
        error_screen = app.sm.get_screen(ScreenMgr.ERROR)
        assert hasattr(error_screen, 'btn_camera_setup')
        assert hasattr(error_screen, 'btn_edit_layout') and hasattr(error_screen, 'btn_events')
        error_screen.on_camera_setup()
        assert app.sm.current == ScreenMgr.DIAGNOSTIC
        diagnostic = app.sm.get_screen(ScreenMgr.DIAGNOSTIC)
        assert hasattr(diagnostic, 'camera_setup_button')
        diagnostic.on_camera_setup()
        overlays = [child for child in diagnostic.children
                    if type(child).__name__ == 'CameraSetupOverlay']
        assert overlays, 'camera setup overlay did not open'
        overlays[0].close()
        app.transition_to(ScreenMgr.EVENT_EDITOR)
        screen = app.sm.get_screen(ScreenMgr.EVENT_EDITOR)
        step('camera_setup_path_available', error_action=True, diagnostics_action=True,
             overlay_opened=True, authoring_available=True)

        # Real-widget smoke over the event screen internals.
        smoke = screen.scripted_check()
        assert smoke.get('ok'), smoke
        step('event_screen_scripted_widgets', **{k: bool(v) for k, v in smoke['steps'].items()})

        # Create + configure + activate an event through the widget handlers.
        screen.on_new_event()
        screen._create_event('Desktop Acceptance Event')
        assert screen.model.current_event_id
        screen._refresh_all()
        screen._load_form_from_model()
        timing = {
            'countdown_first': '2',
            'countdown_next': '0',
            'confirm_timeout_seconds': '12',
            'review_timeout_seconds': '25',
        }
        for field, value in timing.items():
            screen.timing_inputs[field].text = value
        screen.branding_inputs['title'].text = 'Packaged Gala'
        screen.branding_inputs['subtitle'].text = 'InfiBooth desktop check'
        screen.branding_inputs['accent_color'].text = '#f0b84b'
        if screen.filters_button.text.endswith('ON'):
            screen.on_toggle_filters()
        errors = screen.apply_form_to_model()
        assert errors == [], errors
        assert screen.save_current() is True
        assert screen.activate_current() is True

        active_id = app.event_store.get_active_event_id()
        event = app.event_store.get_event(active_id)
        settings = event['settings']
        assert settings['countdown_first'] == 2
        assert settings['countdown_next'] == 0
        assert settings['confirm_timeout_seconds'] == 12
        assert settings['review_timeout_seconds'] == 25
        assert event['branding']['title'] == 'Packaged Gala'
        assert settings['filters'] is False
        step('event_create_configure_activate', event_id=active_id,
             name=event['name'], timing={key: settings[key] for key in timing},
             branding_title=event['branding']['title'])

        # New event with NO layout: Edit Layout must open a blank native editor and
        # pending event fields must survive the round trip (audit findings 2-3).
        screen._selected_layout = None
        screen.timing_inputs['countdown_first'].text = '11'
        screen.branding_inputs['title'].text = 'Pending Title'
        assert screen.has_unsaved_changes() is True
        screen.on_edit_layout()
        assert app.sm.current == ScreenMgr.LAYOUT_EDITOR
        blank_editor = app.sm.get_screen(ScreenMgr.LAYOUT_EDITOR)
        assert blank_editor.model.filename is None
        assert blank_editor.model.document.layers == []
        app.transition_to(ScreenMgr.EVENT_EDITOR)
        screen._refresh_all()
        screen._load_form_from_model()
        assert screen.timing_inputs['countdown_first'].text == '11'
        assert screen.branding_inputs['title'].text == 'Pending Title'
        step('new_event_edit_layout_blank_and_pending_settings', blank_editor=True,
             pending_countdown=screen.timing_inputs['countdown_first'].text,
             pending_title=screen.branding_inputs['title'].text)
        # Restore the intended settings for the rest of the acceptance flow.
        for field, value in timing.items():
            screen.timing_inputs[field].text = value
        screen.branding_inputs['title'].text = 'Packaged Gala'
        screen.apply_form_to_model()
        assert screen.save_current() is True

        # Layout assignment through the real toggle + persistence.
        available = [entry['filename'] for entry in screen.model.available_layouts()]
        assert 'strip.json' in available
        screen.on_toggle_layout('strip.json')
        assert 'strip.json' in screen.model.draft['settings']['templates']
        assert screen.save_current() is True
        event = app.event_store.get_event(active_id)
        assert 'strip.json' in event['settings']['templates']
        step('event_layout_assignment', templates=event['settings']['templates'])

        # Frozen timing snapshot consumed by the booth runtime.
        app.refresh_active_event()
        latest_event = app.event_store.get_event(active_id)
        app._apply_event_runtime_settings(latest_event)
        assert app.get_countdown(0) == 2
        assert app.get_countdown(1) == 0
        assert app.get_confirm_timeout() == 12
        assert app.get_review_timeout() == 25
        step('event_timing_snapshot', first=app.get_countdown(0), next=app.get_countdown(1),
             confirm=app.get_confirm_timeout(), review=app.get_review_timeout())

        # Camera absence blocks launching capture only; authoring stays usable.
        # Exercise the policy explicitly even when a physical camera is attached.
        real_camera = app.get_camera_status()
        unavailable = {'available': False,
                       'message': 'The selected Sony camera is not available (camera-absent check).'}
        preflight = screen.model.preflight(
            camera_status=unavailable,
            storage_status=app.get_storage_status(),
            printer_status=app.get_printer_status(),
        )
        assert preflight['can_author'] is True
        assert preflight['can_launch'] is False
        assert any(issue['code'] == 'camera_unavailable' for issue in preflight['issues'])
        original_camera_provider = screen.camera_status
        screen.camera_status = lambda: dict(unavailable)
        before_launch = app.get_active_session()
        try:
            assert screen.launch_booth() is False
        finally:
            screen.camera_status = original_camera_provider
        assert app.get_active_session() is before_launch
        step('camera_absent_preflight_blocks_launch_only',
             can_author=preflight['can_author'], can_launch=preflight['can_launch'],
             blockers=preflight['launch_blockers'], launched=False,
             physical_camera_available=bool(real_camera.get('available')))
        if real_camera.get('available'):
            live = screen.model.preflight(
                camera_status=real_camera, storage_status=app.get_storage_status(),
                printer_status=app.get_printer_status())
            step('physical_camera_preflight', can_launch=live['can_launch'],
                 model=real_camera.get('model'), backend=real_camera.get('backend'))

        # Active guest session: event edits/activation must not mutate the running session.
        fake_session = type('FrozenSession', (), {'id': 'frozen-check', 'status': 'active'})()
        app._active_session = fake_session
        try:
            reason = screen.model.change_blocked_reason(fake_session)
            assert reason
            saved_before = app.event_store.get_event(active_id)
            screen.timing_inputs['countdown_first'].text = '9'
            screen.apply_form_to_model()
            assert screen.save_current() is False
            assert app.event_store.get_event(active_id) == saved_before
            step('active_session_blocks_event_changes', blocked=True, reason=reason,
                 event_unchanged=True)
        finally:
            app._active_session = None

        # End-to-end: event setup -> native layout editing -> save/reopen ->
        # activation -> the rendered output must match the editor preview exactly.
        import cv2
        import numpy as np
        from libs.file_utils import FileUtils
        from libs.template_collage import TemplateCollage

        screen._refresh_all()
        screen._selected_layout = 'strip.json'
        screen.on_edit_layout()
        assert app.sm.current == ScreenMgr.LAYOUT_EDITOR
        editor = app.sm.get_screen(ScreenMgr.LAYOUT_EDITOR)
        assert os.path.basename(str(editor.model.filename)) == 'strip.json'
        step('event_edit_layout_opens_editor', filename=editor.model.filename)

        editor.on_add_text()
        text_layer = editor.model.selected_layers()[0]
        editor.text_content_input.text = 'End-to-end Gala'
        editor._inspector['font_size'].text = '72'
        editor._inspector['color'].text = '#f0b84b'
        editor.align_spinner.text = 'center'
        editor.on_apply_text()
        assert editor.model.document.layer_by_id(text_layer.id).text == 'End-to-end Gala'
        new_filename = editor.on_save_as()
        assert new_filename
        new_path = app_paths.templates_dir() / new_filename
        saved_layout = json.loads(new_path.read_text())
        assert saved_layout['schema_version'] == 3
        assert any(layer['type'] == 'text' for layer in saved_layout['layers'])
        editor_preview = editor.render_preview_now().copy()
        editor_preview_path = os.path.join(output_dir, 'editor-preview-for-event.png')
        FileUtils.write_image(editor_preview_path, editor_preview)
        step('event_layout_edited_and_saved_v3', filename=new_filename,
             schema_version=3, text_layer=True, file_exists=True)

        # Assign the newly authored layered layout and activate the event.
        app.transition_to(ScreenMgr.EVENT_EDITOR)
        screen._refresh_all()
        # The active-session probe above deliberately left an unsaved 9s in the draft;
        # restore the intended timing before this explicit save/activation.
        for field, value in timing.items():
            screen.timing_inputs[field].text = value
        screen.apply_form_to_model()
        screen.on_toggle_layout(new_filename)
        assert new_filename in screen.model.draft['settings']['templates']
        assert screen.save_current() is True
        assert screen.activate_current() is True
        active_id = app.event_store.get_active_event_id()
        active_event = app.event_store.get_event(active_id)
        assert new_filename in active_event['settings']['templates']
        step('event_activated_with_layered_layout', event_id=active_id,
             name=active_event['name'], templates=active_event['settings']['templates'])

        # Reopen the saved layout in the editor and re-render it from disk through the
        # booth's own collage pipeline; both must equal the editor preview.
        editor.open_layout(new_filename)
        reopened_preview = editor.render_preview_now().copy()
        assert np.array_equal(editor_preview, reopened_preview)
        sample_paths = editor.model.sample_image_paths()
        collage = TemplateCollage(str(new_path))
        rendered_path = os.path.join(output_dir, 'event-layout-render.png')
        collage.assemble(sample_paths, rendered_path)
        rendered = cv2.imread(rendered_path)
        assert rendered is not None
        expected = cv2.imread(editor_preview_path)
        assert expected is not None
        assert rendered.shape == expected.shape
        assert np.array_equal(rendered, expected)
        step('event_layout_rendered_output_matches_preview', equal=True,
             shape=list(rendered.shape), preview=editor_preview_path,
             rendered=rendered_path, reopened_equal=True)

        # Frozen timing snapshot from the activated event.
        app.refresh_active_event()
        latest_event = app.event_store.get_event(active_id)
        app._apply_event_runtime_settings(latest_event)
        assert app.get_countdown(0) == 2
        assert app.get_countdown(1) == 0
        assert app.get_confirm_timeout() == 12
        assert app.get_review_timeout() == 25
        step('activated_event_timing_snapshot', first=2, next=0, confirm=12, review=25)

        results['ok'] = True
    except Exception as exc:
        results['error'] = f'{type(exc).__name__}: {exc}'
        results['traceback'] = traceback.format_exc()
        print('DESKTOP_CHECK_ERROR ' + results['traceback'], flush=True)
    finally:
        report_path = os.path.join(output_dir, 'desktop-check.json')
        with open(report_path, 'w', encoding='utf-8') as handle:
            json.dump(results, handle, indent=2, default=str)
        results['report_path'] = report_path
        print('DESKTOP_CHECK_JSON ' + json.dumps(results, default=str), flush=True)
    return 0 if results.get('ok') else 1
