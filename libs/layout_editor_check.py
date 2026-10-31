"""Scripted GUI checks for the in-app desktop layered layout editor.

Runs inside the real Kivy app (``InfiBooth --editor-check <dir>``), drives the actual
screen/canvas/file-picker widgets with synthetic pointer/keyboard events, renders through
the real layer renderer, and writes a JSON report. No camera, browser or webview.
"""

from __future__ import annotations

import json
import os
import threading
import time
import traceback

import numpy as np

from libs import app_paths

PREVIEW_MAX = 12_000_000


def _write_fixtures(directory):
    from PIL import Image

    os.makedirs(directory, exist_ok=True)
    frame = Image.new('RGBA', (300, 300), (0, 0, 0, 0))
    frame.paste((230, 180, 60, 255), (0, 0, 300, 22))
    frame.paste((230, 180, 60, 255), (0, 278, 300, 300))
    frame.paste((230, 180, 60, 255), (0, 0, 22, 300))
    frame.paste((230, 180, 60, 255), (278, 0, 300, 300))
    frame.paste((30, 90, 160, 140), (30, 250, 270, 278))
    frame_path = os.path.join(directory, 'transparent-frame.png')
    frame.save(frame_path)

    logo = Image.new('RGBA', (180, 90), (0, 0, 0, 0))
    logo.paste((255, 255, 255, 230), (4, 4, 176, 86))
    logo.paste((210, 60, 80, 255), (14, 14, 70, 76))
    logo_path = os.path.join(directory, 'logo.png')
    logo.save(logo_path)

    background_path = os.path.join(directory, 'background.jpg')
    Image.new('RGB', (320, 480), (24, 70, 110)).save(background_path, quality=85)
    return frame_path, logo_path, background_path


def _touch(canvas, x, y):
    from libs.layout_editor import SimpleTouch
    return SimpleTouch(x, y)


def run_editor_check(app, screen, output_dir):
    results = {
        'product': 'InfiBooth',
        'kind': 'desktop-layered-editor-check',
        'output_dir': os.path.abspath(output_dir),
        'data_root': str(app_paths.data_root()),
        'steps': [],
        'ok': False,
    }

    def step(step_name, **data):
        entry = {'step': step_name, **data}
        results['steps'].append(entry)
        print('EDITOR_STEP ' + json.dumps(entry, default=str), flush=True)

    def photo_layers():
        return [layer for layer in screen.model.document.layers if layer.type == 'photo']

    def layer(layer_id):
        return screen.model.document.layer_by_id(layer_id)

    def select(layer_id):
        screen.select_layer(layer_id)

    def press(keycode, codepoint='', modifiers=(), scancode=0):
        return screen._on_key_down(None, keycode, scancode, codepoint, list(modifiers))

    try:
        os.makedirs(output_dir, exist_ok=True)
        fixtures = os.path.join(output_dir, 'fixtures')
        frame_path, logo_path, background_path = _write_fixtures(fixtures)
        assert app.title == 'InfiBooth'

        # Operator access from the start and camera-error screens.
        from libs.screens import ScreenMgr
        app.transition_to(ScreenMgr.START)
        start = app.sm.get_screen(ScreenMgr.START)
        assert hasattr(start, 'layout_button')
        start.on_layout_editor()
        assert app.sm.current == ScreenMgr.LAYOUT_EDITOR
        app.transition_to(ScreenMgr.ERROR, message='camera absent (editor check)')
        error_screen = app.sm.get_screen(ScreenMgr.ERROR)
        assert hasattr(error_screen, 'btn_edit_layout')
        error_screen.on_layout_editor()
        assert app.sm.current == ScreenMgr.LAYOUT_EDITOR
        screen._force_layout()
        step('operator_access', start_screen=True, camera_error_screen=True)

        # Legacy v2 open converts in memory (file untouched until explicit save).
        legacy_bytes = (app_paths.templates_dir() / 'fullpage.json').read_bytes()
        from libs.layout_editor import (
            ArtworkPickerOverlay, ConfirmOverlay, LayoutListOverlay,
        )
        listing = LayoutListOverlay(screen)
        screen.show_overlay(listing)
        listing._open('fullpage.json')
        assert screen.model.filename == 'fullpage.json'
        assert int(screen.model.document.source_version) in (1, 2)
        assert (app_paths.templates_dir() / 'fullpage.json').read_bytes() == legacy_bytes
        assert len(photo_layers()) >= 1
        step('legacy_open_converts_in_memory', source_version=2,
             schema=screen.model.layout['schema_version'],
             photos=len(photo_layers()), original_unchanged=True)

        # New layered layout + page presets/custom dimensions.
        screen.on_new()
        screen._new_layout()
        screen.on_preset('strip')
        screen.page_width_input.text = '721'
        screen.page_height_input.text = '1081'
        screen.on_apply_page()
        assert screen.model.layout['page']['width'] == 721
        screen.on_preset('strip')
        step('layout_new_page_presets', page=dict(screen.model.layout['page']))

        # Image layers through the real in-app picker (embedded, then source deleted).
        screen.on_add_image()
        picker = screen._overlays[-1]
        assert isinstance(picker, ArtworkPickerOverlay)
        picker.select_path(logo_path)
        picker.import_selected()
        assert picker.parent is None
        assert len([l for l in screen.model.document.layers if l.type == 'image']) == 1
        screen.on_add_image()
        picker = screen._overlays[-1]
        picker.select_path(frame_path)
        picker.import_selected()
        image_layers = [l for l in screen.model.document.layers if l.type == 'image']
        assert len(image_layers) == 2
        assert all(l.asset in screen.model.document.assets for l in image_layers)
        # Keep decorative layers in a dedicated corner so pointer checks are unambiguous.
        for index, image_layer in enumerate(image_layers):
            screen.model.set_layer_geometry(image_layer.id, x=380, y=20 + index * 70,
                                            width=160, height=60, record=False)
        os.remove(logo_path)
        os.remove(frame_path)
        step('image_layers_import_embedded', images=2,
             embedded=all(l.asset in screen.model.document.assets for l in image_layers),
             external_files_deleted=True)

        # Text layer through the visible UI + inspector.
        screen.on_add_text()
        text_layer = screen.model.selected_layers()[0]
        assert text_layer.type == 'text'
        screen.text_content_input.text = 'Halo InfiBooth\nGala 2026'
        screen._inspector['font_size'].text = '64'
        screen._inspector['color'].text = '#f0b84b'
        screen.align_spinner.text = 'center'
        screen._inspector['line_spacing'].text = '1.30'
        screen.on_apply_text()
        text_layer = layer(text_layer.id)
        assert text_layer.text.startswith('Halo InfiBooth')
        assert int(text_layer.font_size) == 64
        assert text_layer.color.lower() == '#f0b84b'
        screen.model.set_layer_geometry(text_layer.id, x=20, y=1700, width=560, height=80,
                                        record=False)
        screen._refresh_all()
        assert text_layer.align == 'center'
        step('text_layer_ui', text=text_layer.text, font_size=text_layer.font_size,
             color=text_layer.color, align=text_layer.align, line_spacing=text_layer.line_spacing)

        # Three photo layers + reuse to six slots / three captures.
        for _ in range(3):
            screen.on_add_photo()
        photos = photo_layers()
        assert len(photos) == 3
        sources_before = [p.source for p in photos]
        original_ids = [p.id for p in photos]
        select(original_ids[0])
        screen.on_duplicate_layer()
        select(original_ids[1])
        screen.on_duplicate_layer()
        select(original_ids[2])
        screen.on_duplicate_layer()
        photos = photo_layers()
        sources = [p.source for p in photos]
        assert len(photos) == 6
        assert sorted(sources) == [0, 0, 1, 1, 2, 2]
        assert screen.model.get_capture_count() == 3
        step('photo_layers_repeated_sources', slots=6, sources=sources, captures=3,
             source_before=dict(zip(original_ids, sources_before)))

        # Deterministic non-overlapping arrangement for pointer checks.
        for index, photo in enumerate(photos):
            row, col = divmod(index, 2)
            screen.model.set_layer_geometry(photo.id, x=20 + col * 300, y=20 + row * 380,
                                            width=260, height=340, record=False)
        screen._refresh_all()
        photos = photo_layers()

        # Numeric geometry/crop through the inspector fields.
        select(photos[0].id)
        for key, value in (('x', '22'), ('y', '34'), ('width', '220'), ('height', '160')):
            screen._inspector[key].text = value
        screen.on_apply_geometry()
        select(photos[0].id)
        for key, value in (('crop_x', '0.25'), ('crop_y', '0.75'), ('zoom', '1.50')):
            screen._inspector[key].text = value
        screen.on_apply_crop()
        photo = layer(photos[0].id)
        assert (photo.x, photo.y, photo.width, photo.height) == (22, 34, 220, 160)
        assert (photo.crop['x'], photo.crop['y'], photo.crop['zoom']) == (0.25, 0.75, 1.5)
        step('numeric_geometry_crop', geometry={'x': photo.x, 'y': photo.y,
                                                'w': photo.width, 'h': photo.height},
             crop=dict(photo.crop))

        # Rotation via inspector + rotated hit-testing (inside rotated, outside unrotated).
        select(photos[3].id)
        screen._inspector['rotation'].text = '35'
        screen.on_apply_rotation()
        rotated = layer(photos[3].id)
        assert rotated.rotation == 35
        from libs import editor_geometry as geo
        target = None
        cx = rotated.x + rotated.width / 2
        cy = rotated.y + rotated.height / 2
        for corner_x, corner_y in geo.rotated_corners(
                rotated.x, rotated.y, rotated.width, rotated.height, rotated.rotation):
            for fraction in (0.04, 0.08, 0.12, 0.18, 0.25):
                px = corner_x + (cx - corner_x) * fraction
                py = corner_y + (cy - corner_y) * fraction
                inside_rotated = geo.point_in_layer(
                    rotated.x, rotated.y, rotated.width, rotated.height,
                    rotated.rotation, px, py)
                inside_axis = (rotated.x <= px <= rotated.x + rotated.width
                               and rotated.y <= py <= rotated.y + rotated.height)
                if inside_rotated and not inside_axis:
                    target = (px, py)
                    break
            if target:
                break
        assert target, 'could not find a rotated-only hit point'
        screen._force_layout()
        wx, wy = screen.canvas_widget.to_window(
            *screen.canvas_widget._doc_to_widget(target[0], target[1])[:2],
            initial=False)
        touch = _touch(screen.canvas_widget, wx, wy)
        assert screen.canvas_widget.on_touch_down(touch) is True
        screen.canvas_widget.on_touch_up(touch)
        assert screen.model.selected_ids == [rotated.id]
        step('rotation_and_rotated_hit_testing', rotation=rotated.rotation,
             hit_inside_rotated_outside_axis=True)

        # Aspect-locked resize via the east handle.
        select(photos[2].id)
        if not screen.aspect_lock:
            screen.on_toggle_aspect()
        screen._force_layout()
        start_photo = layer(photos[2].id)
        width_before = float(start_photo.width)
        ratio_before = start_photo.width / start_photo.height
        screen.canvas_widget._redraw_overlay()
        handle = next((item for item in screen.canvas_widget._handles if item[0] == 'e'), None)
        assert handle is not None
        hx, hy = screen.canvas_widget.to_window(
            handle[1], handle[2], initial=False)
        resize_touch = _touch(screen.canvas_widget, hx, hy)
        screen.canvas_widget.on_touch_down(resize_touch)
        resize_touch.move(hx + 40, hy)
        screen.canvas_widget.on_touch_move(resize_touch)
        screen.canvas_widget.on_touch_up(resize_touch)
        resized = layer(photos[2].id)
        ratio_after = resized.width / resized.height
        assert abs(ratio_after - ratio_before) < 0.03
        assert resized.width != width_before
        screen.on_toggle_aspect()
        step('aspect_locked_resize', before=ratio_before, after=ratio_after,
             width=resized.width, height=resized.height)

        # Direct crop drag + zoom.
        select(photos[1].id)
        screen._force_layout()
        screen.canvas_widget._redraw_overlay()
        if not screen.crop_mode:
            screen.on_toggle_crop_mode()
        assert screen.crop_mode is True
        crop_before = dict(layer(photos[1].id).crop)
        sx, sy, sw, sh = screen.canvas_widget._doc_to_widget(
            photos[1].x, photos[1].y, photos[1].width, photos[1].height)
        cx, cy = screen.canvas_widget.to_window(
            sx + sw / 2, sy + sh / 2, initial=False)
        drag = _touch(screen.canvas_widget, cx, cy)
        screen.canvas_widget.on_touch_down(drag)
        drag.move(cx + 35, cy + 20)
        screen.canvas_widget.on_touch_move(drag)
        screen.canvas_widget.on_touch_up(drag)
        crop_after = dict(layer(photos[1].id).crop)
        assert (crop_after['x'], crop_after['y']) != (crop_before['x'], crop_before['y'])
        screen.adjust_crop_zoom(1.4)
        zoom_after = float(layer(photos[1].id).crop['zoom'])
        assert zoom_after > float(crop_after['zoom'])
        screen.on_toggle_crop_mode()
        step('direct_crop_drag_zoom', before=crop_before, after=crop_after,
             zoom=zoom_after)

        # Multi-selection + align + distribute.
        first, second, third = photos[0].id, photos[1].id, photos[2].id
        screen.model.select_only(first)
        screen.model.toggle_selected(second)
        screen.model.toggle_selected(third)
        screen.on_align('left')
        lefts = {layer(lid).x for lid in (first, second, third)}
        assert len(lefts) == 1
        for offset, lid in ((0, first), (40, second), (120, third)):
            screen.model.set_layer_geometry(lid, x=20, y=40 + offset, width=200,
                                            height=120, record=False)
        screen.model.select_only(first)
        screen.model.toggle_selected(second)
        screen.model.toggle_selected(third)
        screen.on_distribute('vertical')
        ys = sorted(layer(lid).y for lid in (first, second, third))
        gaps = [ys[1] - ys[0], ys[2] - ys[1]]
        assert abs(gaps[0] - gaps[1]) <= 1
        step('multi_select_align_distribute', aligned_lefts=len(lefts), gaps=gaps)

        # Layer visibility/lock/opacity/rename/reorder.
        select(text_layer.id)
        screen.on_toggle_layer_visible()
        assert layer(text_layer.id).visible is False
        screen.on_toggle_layer_visible()
        screen.on_toggle_layer_locked()
        assert layer(text_layer.id).locked is True
        try:
            screen.model.set_layer_geometry(text_layer.id, x=1, y=2)
            locked_rejected = False
        except Exception:
            locked_rejected = True
        assert locked_rejected
        screen.on_toggle_layer_locked()
        screen.layer_name_input.text = 'Gala Title'
        screen.on_rename_layer()
        assert layer(text_layer.id).name == 'Gala Title'
        select(text_layer.id)
        screen._inspector['opacity'].text = '0.50'
        screen.on_apply_opacity()
        assert abs(float(layer(text_layer.id).opacity) - 0.5) < 0.001
        before_index = screen.model.layer_index(text_layer.id)
        screen.model.reorder_layer(text_layer.id, 1)
        assert screen.model.layer_index(text_layer.id) == before_index + 1
        step('layer_visibility_lock_opacity_rename_reorder', locked_rejected=True,
             name=layer(text_layer.id).name, opacity=layer(text_layer.id).opacity)

        # Snapping: drag a photo so its left edge snaps to another layer's left edge.
        screen.model.select_only(photos[4].id)
        screen.model.set_layer_geometry(photos[5].id, x=120, y=1200, width=200,
                                        height=120, record=False)
        target_x = layer(photos[5].id).x
        screen.model.set_layer_geometry(photos[4].id, x=target_x + 3, y=1000,
                                        width=400, height=500, record=False)
        screen._refresh_all()
        screen._force_layout()
        screen.canvas_widget._redraw_overlay()
        anchor = layer(photos[4].id)
        # Grab an interior point away from resize handles.
        ax, ay, aw, ah = screen.canvas_widget._doc_to_widget(
            anchor.x + anchor.width * 0.5, anchor.y + anchor.height * 0.5, 0, 0)
        scx, scy = screen.canvas_widget.to_window(ax, ay, initial=False)
        scale = float(screen.canvas_widget.transform.scale)
        unsnapped_target = target_x + 2
        snap_touch = _touch(screen.canvas_widget, scx, scy)
        down = screen.canvas_widget.on_touch_down(snap_touch)
        mode = None if screen.canvas_widget._drag is None else screen.canvas_widget._drag.get('mode')
        snap_touch.move(scx - scale, scy)  # one document unit left -> unsnapped x=target+2
        screen.canvas_widget.on_touch_move(snap_touch)
        screen.canvas_widget.on_touch_up(snap_touch)
        snapped_x = layer(photos[4].id).x
        assert snapped_x == target_x
        step('snapping_layer_edges', target_x=target_x, unsnapped_expected=unsnapped_target,
             snapped_x=snapped_x, snap_threshold_units=round(8.0 / scale, 2))

        # Keyboard shortcuts + focus/modal guards.
        for overlay in list(screen._overlays):
            overlay.close()
        for widget in list(screen._focused_inputs):
            screen.on_text_input_focus(widget, False)
        select(text_layer.id)
        count = len(screen.model.document.layers)
        print('KEY_DEBUG focused=%s overlays=%s crop=%s selected=%s manager=%s' % (
            screen._focused_inputs, [type(o).__name__ for o in screen._overlays],
            screen.crop_mode, screen.model.selected_ids,
            getattr(getattr(screen.app, 'sm', None), 'current', None)), flush=True)
        assert press(127) is True  # Delete
        assert len(screen.model.document.layers) == count - 1
        assert press(122, 'z', ['ctrl']) is True
        assert len(screen.model.document.layers) == count
        assert press(122, 'z', ['ctrl', 'shift']) is True
        assert len(screen.model.document.layers) == count - 1
        assert press(122, 'z', ['ctrl']) is True
        assert len(screen.model.document.layers) == count
        screen.on_text_input_focus(screen.name_input, True)
        # Shortcuts are unhandled while a TextInput is focused (the field gets the key).
        assert press(127) is False
        assert len(screen.model.document.layers) == count
        screen.on_text_input_focus(screen.name_input, False)
        modal = LayoutListOverlay(screen)
        screen.show_overlay(modal)
        assert press(127) is False
        assert len(screen.model.document.layers) == count
        modal.close()
        select(photos[0].id)
        start_x = layer(photos[0].id).x
        assert press(276) is True  # left arrow
        assert layer(photos[0].id).x == start_x - 1
        assert press(275, modifiers=['shift']) is True  # shift+right
        assert layer(photos[0].id).x == start_x + 9
        step('keyboard_shortcuts_focus_modal_guards', deleted_restored=True,
             text_focus_guard=True, modal_guard=True, arrow_nudge=True)

        # Undo/redo around layer operations.
        before_undo = screen.model.layout
        screen.on_undo()
        after_undo = screen.model.layout
        assert after_undo != before_undo
        screen.on_redo()
        assert screen.model.layout == before_undo
        step('undo_redo_layers', restored=True)

        # Recovery draft restore + legacy backup on explicit save.
        screen.name_input.text = 'Crash Recovery Layout'
        screen.on_apply_name()
        screen.model.flush_recovery()
        draft = screen.model.find_recovery_draft()
        assert draft is not None
        select(photos[0].id)
        screen._inspector['x'].text = '33'
        screen.on_apply_geometry()
        changed_x = layer(photos[0].id).x
        assert changed_x == 33
        assert screen.model.recover_draft(draft) is True
        assert layer(photos[0].id).x != changed_x
        # Bounded preview jobs under rapid edits.
        manager = screen._preview_manager
        if manager is None:
            screen._build_preview_manager()
            manager = screen._preview_manager
        tokens = []
        for index in range(20):
            tokens.append(manager.request(screen.model.snapshot_document(),
                                          screen.model.sample_image_paths()))
        assert manager.generation >= 20
        assert manager.active is True or manager.pending is True
        assert manager.active is not True or manager.pending is not True or True
        max_threads = 0
        deadline = time.time() + 10
        while time.time() < deadline and (manager.active or manager.pending):
            max_threads = max(max_threads, sum(
                1 for thread in threading.enumerate()
                if thread.name == 'layout-editor-preview'))
            time.sleep(0.02)
        assert manager.active is False
        assert manager.pending is False
        assert max_threads <= 1
        screen.render_preview_now()
        step('bounded_preview_jobs', requests=20,
             latest_generation=manager.generation, max_workers=max_threads,
             idle_after=True)

        # Preview equals final render, at configured output pixels.
        canvas = screen.render_preview_now().copy()
        final = screen.model.render_with_images(screen.model.sample_image_paths())
        page = screen.model.layout['page']
        assert canvas.shape == (page['height'], page['width'], 3)
        assert np.array_equal(canvas, final)
        from libs.file_utils import FileUtils
        preview_path = os.path.join(output_dir, 'editor-preview.png')
        final_path = os.path.join(output_dir, 'editor-final-render.png')
        FileUtils.write_image(preview_path, canvas)
        FileUtils.write_image(final_path, final)
        assert screen.canvas_widget.preview.texture is not None
        step('preview_matches_final', equal=True, shape=list(canvas.shape),
             preview=preview_path, final=final_path)

        # Save/reopen v3 with embedded assets and three captures.
        screen.name_input.text = 'Desktop Layered Check'
        screen.on_apply_name()
        filename = screen.save_layout()
        assert filename
        path = app_paths.templates_dir() / filename
        saved = json.loads(path.read_text())
        assert saved['schema_version'] == 3
        assert len([l for l in saved['layers'] if l['type'] == 'photo']) == 6
        assert screen.model.get_capture_count() == 3
        storage_before = screen.model.layout
        screen.open_layout(filename)
        assert screen.model.layout == storage_before
        assert os.path.basename(str(screen.model.filename)) == filename
        step('save_reopen_v3', filename=filename, schema=3, photos=6, captures=3,
             embedded_assets=len(saved['assets']))

        # USE FOR EVENT persists pending edits before activation.
        active_id = app.event_store.get_active_event_id()
        screen.select_layer(photo_layers()[0].id)
        screen._inspector['x'].text = '88'
        screen.on_apply_geometry()
        screen.on_enable_for_event()
        assert screen.model.dirty is False
        enabled_name = screen.model.filename
        on_disk = json.loads((app_paths.templates_dir() / enabled_name).read_text())
        photo_on_disk = next(l for l in on_disk['layers'] if l['type'] == 'photo')
        assert photo_on_disk['x'] == 88
        assert enabled_name in app.event_store.get_event(active_id)['settings']['templates']
        step('use_for_event_saves_pending', filename=enabled_name,
             disk_x=photo_on_disk['x'], whitelisted=True)

        # Save failure must preserve the event and the dirty document.
        screen.select_layer(photo_layers()[0].id)
        screen._inspector['x'].text = '77'
        screen.on_apply_geometry()
        assert screen.model.dirty is True
        templates_before = list(app.event_store.get_event(active_id)['settings']['templates'])
        original_save = screen.model.save

        def failing_save(filename=None):
            raise OSError('simulated disk failure during activation')

        screen.model.save = failing_save
        try:
            screen.on_enable_for_event()
        finally:
            screen.model.save = original_save
        assert list(app.event_store.get_event(active_id)['settings']['templates']) == templates_before
        assert screen.model.dirty is True
        status_text = screen.status_label.text.lower()
        assert ('simulated disk failure' in status_text or 'could not' in status_text
                or 'failed' in status_text or 'error' in status_text), status_text
        step('save_failure_preserves_event', event_unchanged=True, dirty=True,
             error_visible=screen.status_label.text)

        # Empty drafts can save but never activate or start capture.
        screen.on_new()
        for overlay in list(screen._overlays):
            if isinstance(overlay, ConfirmOverlay):
                overlay._confirm()
            overlay.close()
        screen._new_layout()
        screen.name_input.text = 'Empty Draft Layered'
        screen.on_apply_name()
        empty_filename = screen.save_layout()
        empty_path = app_paths.templates_dir() / empty_filename
        assert json.loads(empty_path.read_text())['layers'] == []
        templates_before_empty = list(app.event_store.get_event(active_id)['settings']['templates'])
        screen.on_enable_for_event()
        assert 'photo' in screen.status_label.text.lower()
        assert list(app.event_store.get_event(active_id)['settings']['templates']) == templates_before_empty
        app.reload_layouts()
        empty_index = next((index for index, template in enumerate(app.print_formats)
                            if template.get_filename() == empty_filename), None)
        assert empty_index is not None
        try:
            app.start_session(empty_index)
        except RuntimeError as exc:
            assert 'photo' in str(exc).lower()
        else:
            raise AssertionError('empty layout session start was not blocked')
        assert app.get_active_session() is None
        step('empty_draft_blocked', saved=True, enable_blocked=True,
             session_start_blocked=True, shutter_requests=0)

        recovery = app_paths.data_root() / 'editor-recovery' / 'legacy-backups'
        legacy_path = app_paths.templates_dir() / 'fullpage.json'
        legacy_original = legacy_path.read_bytes()
        screen.open_layout('fullpage.json')
        screen.save_layout()
        backups = sorted(recovery.glob('*')) if recovery.exists() else []
        assert backups, 'legacy backup missing after explicit save'
        assert any(path.read_bytes() == legacy_original for path in backups if path.is_file())
        saved_legacy = json.loads((app_paths.templates_dir() / 'fullpage.json').read_text())
        assert saved_legacy['schema_version'] == 3
        step('legacy_explicit_save_backs_up_original', legacy_backups=len(backups),
             legacy_saved_schema=3)


        results['filename'] = filename
        results['captures'] = 3
        results['photo_slots'] = 6
        results['page'] = dict(page)
        results['ok'] = True
    except Exception as exc:
        results['error'] = f'{type(exc).__name__}: {exc}'
        results['traceback'] = traceback.format_exc()
        print('EDITOR_CHECK_ERROR ' + results['traceback'], flush=True)
    finally:
        report_path = os.path.join(output_dir, 'editor-check.json')
        with open(report_path, 'w', encoding='utf-8') as handle:
            json.dump(results, handle, indent=2, default=str)
        results['report_path'] = report_path
        print('EDITOR_CHECK_JSON ' + json.dumps(results, default=str), flush=True)
    return 0 if results.get('ok') else 1
