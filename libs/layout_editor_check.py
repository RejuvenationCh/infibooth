"""Scripted GUI check for the in-app desktop layout editor.

Runs inside the real Kivy app (used by ``InfiBooth --editor-check <dir>``): drives the
actual screen/canvas/file-picker widgets with synthetic pointer events, exercises the
real renderer for preview/final parity, saves/reopens layouts and prints a JSON result.
No camera, browser, webview or network provider is involved.
"""

from __future__ import annotations

import json
import os
import shutil
import traceback

import numpy as np

from libs import app_paths


def _write_artwork(directory):
    """Create a transparent-frame PNG and a JPEG sample inside ``directory``."""
    from PIL import Image

    os.makedirs(directory, exist_ok=True)
    png_path = os.path.join(directory, 'transparent-frame.png')
    frame = Image.new('RGBA', (300, 300), (0, 0, 0, 0))
    # Gold frame border + translucent blue badge, transparent opening in the middle.
    frame.paste((230, 180, 60, 255), (0, 0, 300, 22))
    frame.paste((230, 180, 60, 255), (0, 278, 300, 300))
    frame.paste((230, 180, 60, 255), (0, 0, 22, 300))
    frame.paste((230, 180, 60, 255), (278, 0, 300, 300))
    frame.paste((30, 90, 160, 140), (30, 250, 270, 278))
    frame.save(png_path)
    jpeg_path = os.path.join(directory, 'background.jpg')
    Image.new('RGB', (320, 480), (24, 70, 110)).save(jpeg_path, quality=85)
    return png_path, jpeg_path


def _touch(canvas, x, y):
    from libs.layout_editor import SimpleTouch
    touch = SimpleTouch(x, y)
    return touch


def run_editor_check(app, screen, output_dir):
    results = {
        'product': 'InfiBooth',
        'kind': 'desktop-layout-editor-check',
        'output_dir': os.path.abspath(output_dir),
        'data_root': str(app_paths.data_root()),
        'steps': [],
        'ok': False,
    }

    def step(step_name, **data):
        entry = {'step': step_name, **data}
        results['steps'].append(entry)
        print('EDITOR_STEP', json.dumps(entry, default=str), flush=True)

    try:
        os.makedirs(output_dir, exist_ok=True)
        fixture_dir = os.path.join(output_dir, 'fixtures')
        artwork_path, background_path = _write_artwork(fixture_dir)
        assert app.title == 'InfiBooth'

        # Operator access points: the kiosk start screen and the camera-failure error
        # screen must both open the in-app editor even without a camera.
        from libs.screens import ScreenMgr
        app.transition_to(ScreenMgr.START)
        start_screen = app.sm.get_screen(ScreenMgr.START)
        assert hasattr(start_screen, 'layout_button')
        start_screen.on_layout_editor()
        assert app.sm.current == ScreenMgr.LAYOUT_EDITOR
        step('operator_action_start_screen', opened_editor=True)
        app.transition_to(ScreenMgr.ERROR, message='camera absent (editor check)')
        error_screen = app.sm.get_screen(ScreenMgr.ERROR)
        assert hasattr(error_screen, 'btn_edit_layout')
        error_screen.on_layout_editor()
        assert app.sm.current == ScreenMgr.LAYOUT_EDITOR
        screen._force_layout()
        step('operator_action_error_screen', opened_editor=True, camera_absent=True)

        from libs.layout_editor import LayoutListOverlay
        list_overlay = LayoutListOverlay(screen)
        screen.show_overlay(list_overlay)
        list_overlay._open('fullpage.json')
        assert screen.model.filename == 'fullpage.json'
        step('open_existing_layout', filename=screen.model.filename,
             page=dict(screen.model.layout['page']))

        screen._new_layout()
        step('new_layout', page=dict(screen.model.layout['page']))

        # Exercise the real in-app file picker widget, then delete the source file so the
        # saved layout proves embedded artwork (moving/deleting external artwork is safe).
        from libs.layout_editor import ArtworkPickerOverlay
        picker = ArtworkPickerOverlay(screen, 'foreground', start_path=fixture_dir)
        screen.show_overlay(picker)
        selected = picker.select_path(artwork_path)
        step('file_picker_selection', selected=selected is not None,
             chooser_path=picker.chooser.path)
        imported = picker.import_selected()
        assert imported is True
        assert screen.model.layout['foreground'].startswith('data:image/png;base64,')
        os.remove(artwork_path)
        step('foreground_import_embedded', embedded=True,
             chooser_closed=picker.parent is None)

        background_picker = ArtworkPickerOverlay(screen, 'background', start_path=fixture_dir)
        screen.show_overlay(background_picker)
        background_picker.select_path(background_path)
        background_picker.import_selected()
        os.remove(background_path)
        step('background_import_embedded', embedded=screen.model.layout['background'].startswith('data:image/jpeg;base64,'))

        screen.on_preset('strip')
        step('page_preset', page=dict(screen.model.layout['page']))

        screen.page_width_input.text = '721'
        screen.page_height_input.text = '1081'
        screen.on_apply_page()
        assert screen.model.layout['page'] == {'width': 721, 'height': 1081}
        step('custom_page_dimensions', page=dict(screen.model.layout['page']))
        screen.on_preset('strip')
        screen.on_fit()
        assert screen.canvas_widget._fit is not None
        step('zoom_to_fit', fit=screen.canvas_widget._fit is not None)

        for _ in range(3):
            screen.on_add_slot()
        screen.select_slot(0); screen.on_duplicate_slot()
        screen.select_slot(2); screen.on_duplicate_slot()
        screen.select_slot(4); screen.on_duplicate_slot()
        sources = screen.model.get_slot_sources()
        assert len(sources) == 6
        assert sorted(sources) == [0, 0, 1, 1, 2, 2]
        assert screen.model.get_capture_count() == 3
        step('slots_and_repeated_sources', slots=6, sources=sources,
             captures=screen.model.get_capture_count())

        screen.select_slot(5)
        slots_before_delete = len(screen.model.layout['photos'])
        screen.on_delete_slot()
        assert len(screen.model.layout['photos']) == slots_before_delete - 1
        screen.on_undo()
        assert len(screen.model.layout['photos']) == slots_before_delete
        step('delete_slot_and_undo', slots=len(screen.model.layout['photos']),
             sources=screen.model.get_slot_sources())

        # Numeric geometry edit through the real panel controls.
        screen.select_slot(0)
        for key, value in (('x', 22), ('y', 34), ('width', 220), ('height', 160)):
            screen.geometry_inputs[key].text = str(value)
        screen.on_apply_geometry()
        slot0 = screen.model.layout['photos'][0]
        assert (slot0['x'], slot0['y'], slot0['width'], slot0['height']) == (22, 34, 220, 160)
        step('numeric_geometry', geometry={k: slot0[k] for k in ('x', 'y', 'width', 'height')})

        # Numeric crop/zoom edit.
        screen.crop_inputs['crop_x'].text = '0.25'
        screen.crop_inputs['crop_y'].text = '0.75'
        screen.crop_inputs['zoom'].text = '1.5'
        screen.on_apply_crop()
        crop = screen.model.layout['photos'][0]['crop']
        assert crop == {'x': 0.25, 'y': 0.75, 'zoom': 1.5}
        step('numeric_crop_zoom', crop=crop)

        # Capture source reassignment through the spinner.
        screen.select_slot(0)
        screen.source_spinner.text = 'Photo 2'
        assert screen.model.get_slot_sources()[0] == 1
        assert screen.model.get_capture_count() == 3
        step('source_reassignment', sources=screen.model.get_slot_sources(),
             captures=screen.model.get_capture_count())

        # Arrange slots without overlap so pointer hit-testing is deterministic.
        for index in range(6):
            row, col = divmod(index, 2)
            screen.model.set_slot_geometry(index, x=20 + col * 300, y=20 + row * 590,
                                           width=260, height=540)
        screen.canvas_widget._layout_preview()
        step('slots_arranged', slots=[{k: screen.model.layout['photos'][i][k]
                                       for k in ('x', 'y', 'width', 'height')}
                                      for i in range(6)])

        # Synthetic pointer drag through the real EditorCanvas handlers.
        canvas = screen.canvas_widget
        canvas._layout_preview()
        screen.select_slot(2)
        slot = screen.model.layout['photos'][2]
        slot_before = (slot['x'], slot['y'])
        screen._force_layout()
        sx, sy, sw, sh = canvas._doc_to_widget(slot['x'], slot['y'], slot['width'], slot['height'])
        start_x, start_y = canvas.to_window(sx + sw / 2, sy + sh / 2)
        touch = _touch(canvas, start_x, start_y)
        canvas.on_touch_down(touch)
        touch.move(start_x + 45, start_y + 25)
        canvas.on_touch_move(touch)
        canvas.on_touch_up(touch)
        moved = screen.model.layout['photos'][2]
        assert (moved['x'], moved['y']) != slot_before
        step('mouse_drag_slot', before=slot_before, after=(moved['x'], moved['y']))

        screen.on_undo()
        restored = screen.model.layout['photos'][2]
        assert (restored['x'], restored['y']) == slot_before
        screen.on_redo()
        redone = screen.model.layout['photos'][2]
        assert (redone['x'], redone['y']) == (moved['x'], moved['y'])
        step('undo_redo_drag', restored=(restored['x'], restored['y']),
             redone=(redone['x'], redone['y']))

        # Synthetic pointer resize through the east handle.
        canvas._redraw_overlay()
        screen.select_slot(2)
        canvas._redraw_overlay()
        handle = next(item for item in canvas._handles if item[0] == 'e')
        width_before = screen.model.layout['photos'][2]['width']
        handle_window = canvas.to_window(handle[1], handle[2])
        resize_touch = _touch(canvas, handle_window[0], handle_window[1])
        canvas.on_touch_down(resize_touch)
        resize_touch.move(handle_window[0] + 50, handle_window[1])
        canvas.on_touch_move(resize_touch)
        canvas.on_touch_up(resize_touch)
        width_after = screen.model.layout['photos'][2]['width']
        assert width_after > width_before
        step('mouse_resize_slot', width_before=width_before, width_after=width_after)

        # Foreground visibility control: hidden differs, visible matches the final render.
        final = screen.model.render_with_images(screen.model.sample_image_paths())
        screen.on_toggle_foreground()
        hidden_preview = screen.render_preview_now().copy()
        assert not np.array_equal(hidden_preview, final)
        screen.on_toggle_foreground()

        # Real renderer preview and final render must agree exactly.
        preview = screen.render_preview_now().copy()
        page = screen.model.layout['page']
        assert preview.shape == (page['height'], page['width'], 3)
        assert final.shape == preview.shape
        assert np.array_equal(preview, final)
        preview_path = os.path.join(output_dir, 'editor-preview.png')
        final_path = os.path.join(output_dir, 'editor-final-render.png')
        from libs.file_utils import FileUtils
        FileUtils.write_image(preview_path, preview)
        FileUtils.write_image(final_path, final)
        assert canvas.preview.texture is not None
        step('preview_matches_final_render', equal=True, shape=list(preview.shape),
             texture_applied=True, preview=preview_path, final=final_path,
             foreground_hidden_changes_preview=True)

        # Save + reopen through the real toolbar handlers.
        screen.name_input.text = 'Desktop Editor Check'
        screen.on_apply_name()
        filename = screen.save_layout()
        assert filename and os.path.isfile(os.path.join(app_paths.templates_dir(), filename))
        saved_json = json.load(open(os.path.join(app_paths.templates_dir(), filename), encoding='utf-8'))
        assert saved_json['schema_version'] == 2
        assert saved_json['foreground'].startswith('data:image/png;base64,')
        layout_before_reopen = json.loads(json.dumps(screen.model.layout))
        screen.open_layout(filename)
        assert screen.model.layout == layout_before_reopen
        step('save_reopen', filename=filename, schema_version=saved_json['schema_version'],
             reopened=True)

        # Duplicate keeps the current unsaved edits and leaves the original file untouched.
        original_bytes = open(os.path.join(app_paths.templates_dir(), filename), 'rb').read()
        screen.name_input.text = 'Desktop Editor Unsaved'
        screen.on_apply_name()
        screen.select_slot(0)
        screen.crop_inputs['crop_x'].text = '0.4'
        screen.crop_inputs['crop_y'].text = '0.6'
        screen.crop_inputs['zoom'].text = '1.8'
        screen.on_apply_crop()
        screen.on_duplicate_layout()
        duplicate_filename = screen.model.filename
        assert duplicate_filename != filename
        duplicate_json = json.load(open(os.path.join(app_paths.templates_dir(), duplicate_filename),
                                        encoding='utf-8'))
        assert duplicate_json['name'] == 'Desktop Editor Unsaved (copy)'
        assert duplicate_json['photos'][0]['crop'] == {'x': 0.4, 'y': 0.6, 'zoom': 1.8}
        assert open(os.path.join(app_paths.templates_dir(), filename), 'rb').read() == original_bytes
        step('duplicate_current_unsaved_layout', filename=duplicate_filename,
             name=duplicate_json['name'], original_untouched=True)

        # Select for the active event through the real button handler.
        screen.on_enable_for_event()
        active_id = app.event_store.get_active_event_id()
        active_event = app.event_store.get_event(active_id)
        assert duplicate_filename in active_event['settings']['templates']
        step('select_layout_for_event', event_id=active_id,
             templates=active_event['settings']['templates'])

        # --- Audit 27ba673 regression sequences, through real GUI actions ---------
        from libs.layout_editor import ConfirmOverlay

        # (1) Page-size change: dirty + revision + undo + unsaved-changes safeguard.
        saved_page = dict(screen.model.layout['page'])
        saved_revision = screen.model.revision
        screen.page_width_input.text = '900'
        screen.page_height_input.text = '1800'
        screen.on_apply_page()
        assert screen.model.layout['page'] == {'width': 900, 'height': 1800}
        assert screen.model.dirty is True
        assert screen.model.revision > saved_revision
        screen.on_new()
        assert any(isinstance(overlay, ConfirmOverlay) for overlay in screen._overlays)
        for overlay in list(screen._overlays):
            overlay.close()
        screen.on_undo()
        assert screen.model.layout['page'] == saved_page
        step('audit_page_size_dirty_guard', dirty_checked=True, revision_advanced=True,
             confirm_overlay=True, undo_restored=saved_page)

        # (2) USE FOR EVENT must persist pending edits first.
        screen.select_slot(0)
        screen.geometry_inputs['x'].text = '88'
        screen.geometry_inputs['y'].text = '20'
        screen.geometry_inputs['width'].text = '100'
        screen.geometry_inputs['height'].text = '100'
        screen.on_apply_geometry()
        active_id = app.event_store.get_active_event_id()
        templates_before = list(app.event_store.get_event(active_id)['settings']['templates'])
        screen.on_enable_for_event()
        assert screen.model.dirty is False
        enabled_name = screen.model.filename
        on_disk = json.load(open(os.path.join(app_paths.templates_dir(), enabled_name),
                                 encoding='utf-8'))
        assert on_disk['photos'][0]['x'] == 88
        assert enabled_name in app.event_store.get_event(active_id)['settings']['templates']
        step('audit_use_for_event_saves_pending', filename=enabled_name,
             disk_x=on_disk['photos'][0]['x'], event_whitelisted=True)

        # (2b) Save failure while activating: event must stay untouched, error visible.
        templates_before_failure = list(app.event_store.get_event(active_id)['settings']['templates'])
        screen.name_input.text = 'Activation Failure Name'
        screen.on_apply_name()
        assert screen.model.dirty is True
        original_save = screen.model.save

        def failing_save(filename=None):
            raise OSError('simulated disk failure during activation')

        screen.model.save = failing_save
        try:
            screen.on_enable_for_event()
        finally:
            screen.model.save = original_save
        templates_after_failure = list(app.event_store.get_event(active_id)['settings']['templates'])
        assert templates_after_failure == templates_before_failure
        assert screen.model.dirty is True
        assert 'could not' in screen.status_label.text.lower() or 'error' in screen.status_label.text.lower()
        step('audit_activation_save_failure', event_unchanged=True, dirty_preserved=True,
             error_visible=screen.status_label.text)

        # (3) Empty drafts may be saved but never enabled or started.
        screen.on_new()
        for overlay in list(screen._overlays):
            overlay._confirm()
            overlay.close()
        screen.name_input.text = 'Empty Draft Check'
        screen.on_apply_name()
        empty_filename = screen.save_layout()
        assert empty_filename
        empty_json = json.load(open(os.path.join(app_paths.templates_dir(), empty_filename),
                                    encoding='utf-8'))
        assert empty_json['photos'] == []
        templates_before_empty = list(app.event_store.get_event(active_id)['settings']['templates'])
        screen.on_enable_for_event()
        assert list(app.event_store.get_event(active_id)['settings']['templates']) == templates_before_empty
        assert 'photo slot' in screen.status_label.text.lower()
        app.reload_layouts()
        empty_index = next((index for index, template in enumerate(app.print_formats)
                            if template.get_filename() == empty_filename), None)
        assert empty_index is not None
        shutter_requests = 0
        try:
            app.start_session(empty_index)
        except RuntimeError as exc:
            assert 'photo slot' in str(exc).lower()
        else:
            raise AssertionError('empty layout session start was not blocked')
        assert app._active_session is None
        step('audit_empty_draft_blocked', saved_draft=True, enable_blocked=True,
             session_start_blocked=True, shutter_requests=shutter_requests)

        results['filename'] = filename
        results['duplicate_filename'] = duplicate_filename
        results['page'] = dict(page)
        results['captures'] = screen.model.get_capture_count()
        results['slots'] = len(screen.model.layout.get('photos') or [])
        results['ok'] = True
    except Exception as exc:
        results['error'] = f'{type(exc).__name__}: {exc}'
        results['traceback'] = traceback.format_exc()
        print('EDITOR_CHECK_ERROR', results['traceback'], flush=True)
    finally:
        report_path = os.path.join(output_dir, 'editor-check.json')
        with open(report_path, 'w', encoding='utf-8') as handle:
            json.dump(results, handle, indent=2, default=str)
        results['report_path'] = report_path
        print('EDITOR_CHECK_JSON ' + json.dumps(results, default=str), flush=True)
    return 0 if results.get('ok') else 1
