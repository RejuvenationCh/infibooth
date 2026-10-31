# Frame editor layer reorder + UX polish (task-32)

## Reported problem

Operators could not reliably drag layer rows up/down in the native Frames
editor. The layer list is displayed **top = front**, but
`LayerListPanel.document_index_at_window()` derived the target from
`grid.children` (reverse insertion order) and then applied
`count - 1 - row_index`. For a top-first rebuild that inverts the mapping, so a
downward drag often targeted the wrong layer. Drag also only started when the
pointer was exactly over a row, gave no visible feedback, used a 26dp grip, and
had no way to reorder without dragging.

## Fix (libs/layout_editor.py only, plus opt-in tests)

- Correct target mapping: added explicit `display_slot_for_document_index()`,
  `document_index_for_display_slot()` and `insertion_slot_at_window()`. Display
  order is derived from `reversed(grid.children)` (top/front first); a drag
  pointer maps to a **display gap slot**, which converts to the final
  document layer index with the dragged layer removed first. The old
  `count-1-row_index` inversion is gone; `document_index_at_window()` keeps a
  row-under-pointer fallback for compatibility.
- Reliable drag/drop: the grip is now a 40dp `≡` handle; dragging dims/highlights
  the row, highlights the drop-target row, shows an accent insertion line at the
  gap, and the panel auto-scrolls
  while the pointer is near the top/bottom edge (scheduled `Clock` interval,
  cancelled on drop/cancel/rebuild).
- Reorder without dragging: every row has labelled `▲ UP` / `▼ DN` buttons
  (front/back one step, selecting the row first) in addition to the drag grip.
- Layer panel UX: header shows `LAYERS` + live layer count; a hint reads
  `Top = front · drag ≡ or use ▲▼ to reorder`; the selected row gets an accent
  background and dark label text; the name row supports double-click inline
  rename; the inspector shows a helpful empty state
  ("No layer selected … Select a layer on the canvas or in Layers …").
- Existing capabilities untouched: drag/drop still calls the same
  `LayoutEditorModel.move_layer_to` / `reorder_layer` history path, selection,
  visibility/lock, duplicate/delete, page/canvas/inspector, Save & use,
  flush/validation and keyboard shortcuts are unchanged.

## Verification (actual commands)

```
PHOTOBOOTH_KIVY_WIDGET_TESTS=1 KIVY_NO_FILELOG=1 \
  .venv/bin/python -m pytest test/test_layout_editor_kivy.py -q
# 12 passed

.venv/bin/python -m pytest -o addopts="" -q
# 1262 passed, 94 skipped
```

New real-widget regressions (mock GL, synthetic pointer events; no camera,
browser or real user data):

- drag bottom row above the front row → becomes document index `count-1`;
  drag it back to the bottom → index `0`; middle-gap target maps to the row
  under the pointer (corrected, non-inverted mapping);
- drag lifecycle asserts the dragged row is highlighted and the insertion line
  is present/cleared;
- per-row `▲ UP` / `▼ DN` buttons move the layer one step both ways;
- auto-scroll reveals lower rows when dragging near the bottom edge and upper
  rows near the top edge;
- 12-layer panel: drag start/update/drop does not leave pointer/Clock state
  behind;
- hint/header/selected-row/double-click-rename/inspector-empty-state checks;
- readability at 1024×700 and 1280×800 logical points (hint height/texture fits,
  grip and arrow buttons meet minimum sizes).

Limitations: widget checks use synthetic touches (`SimpleTouch`) under Kivy
mock GL; physical trackpad/mouse click-through and the packaged `.app` build are
verified by the Lead's artifact acceptance, not by this review.

## Task 33 follow-up — remaining overflow/geometry at 1024x700 / 1280x800

Evidence (real Kivy, 1024x700 logical): `/tmp/editor2-10240002.png` showed the
left pane clipped after the first layer row (rename/action rows overlapping the
list) and the right inspector's bottom rows cut off at the window edge.

### Root cause

- The left pane was a fixed-height `BoxLayout`: page/name/size/preset/DUP/event
  controls plus rename/layer/file action rows consumed almost the whole body at
  700 logical points, squeezing the `LayerListPanel` below one row. Its
  content could not scroll, so rows and their action buttons were clipped.
- The right inspector's `ScrollView` shared the pane with a fixed status footer
  and its content width was not synchronised with the viewport after refits;
  tall text inspectors could extend to the window bottom without a reliable
  scroll boundary, so the last fields/status were cut rather than reachable.
- A single outer left ScrollView containing the layer list introduced nested
  scrolling (drag hit-testing/auto-scroll coordinates became ambiguous), so the
  final structure avoids nesting the layer list inside another scroll.

### Fix (libs/layout_editor.py)

- Left column is now four non-nested sections: **scrollable header**
  (document/page/preset/DUP/event controls), **fixed LAYERS header + hint**,
  **layer list with an enforced minimum height** (`>=200dp`, its own
  `ScrollView`, so drag/drop/auto-scroll keep one active viewport), and a
  **scrollable footer** (rename, SHOW/HIDE/LOCK/DUP/DELETE, NEW/OPEN/
  DUPLICATE/RECOVERY, Add decoration). `_sync_scroll_layout()` allocates heights
  from the actual pane height: the footer grows to its content (up to 200dp),
  the header gets up to its content height within the remaining budget, and the
  layer list receives the rest with a 200dp floor. At 1024x700 the pane is
  header ~197dp + LAYERS header/hint 38dp + list 200dp + footer 185dp; at
  1280x800 the layer list grows to ~257dp.
- Right pane is one `ScrollView` containing the selection header, contextual
  inspector, arrange controls **and the status line** (moved inside the scroll);
  its content width is set from the real viewport width on every refresh/layout,
  so no child is wider than the pane and every control is reachable by scrolling.
- Drag reorder, gap mapping, `▲ UP`/`▼ DN`, double-click rename, drop-target
  highlight and insertion line, layer-list auto-scroll and all existing editor
  capabilities are unchanged; scroll bars are shown for discoverability.

### Tests added (real widgets, opt-in)

- `test_left_pane_content_reachable_and_no_overflow_both_sizes`: at 1024x700 and
  1280x800 asserts toolbar is one row and inside root, panes fit the body,
  header/list/footer heights fit the pane, LAYERS >=200dp, layer rows and row
  controls are reachable in the layer list's scroll, header/footer controls are
  reachable by their scrolls, right pane has no overflow, all inspector controls
  are reachable by scrolling, and the status line can never be below the root.
- `test_right_inspector_controls_reachable_for_photo_image_text`: 24-step scroll
  sweep proves every Button/TextInput/Spinner in the photo, image and text
  inspectors becomes visible at some scroll position at both sizes.
- `test_layer_drag_reorder_maps_correctly_at_both_sizes`: bottom->front and
  front->back drag still map to the correct document indexes at both sizes.

### Verification

```
PHOTOBOOTH_KIVY_WIDGET_TESTS=1 KIVY_NO_FILELOG=1 \
  .venv/bin/python -m pytest test/test_layout_editor_kivy.py -q
# 15 passed

.venv/bin/python -m pytest -o addopts="" -q
# 1263 passed, 98 skipped
```

Fresh real-Kivy screenshots (real SDL/GL window, not mock GL; generated by
`/tmp/editor_real_screenshots.py`, fake app, no camera/browser/user data):

| Logical size | File | Pixels |
| --- | --- | --- |
| 1024x700 | `/tmp/editor-fixed-1024x700.png` | 2048x1400 |
| 1280x800 | `/tmp/editor-fixed-1280x800.png` | 2560x1600 |
| 1024x700 (right inspector + layer list/footer scrolled to bottom) | `/tmp/editor-fixed-1024x700-scrolled.png` | 2048x1400 |

The screenshots show the fixed single toolbar row, the full left column
(page header controls / LAYERS header + hint / min-height layer list with rows
and row actions / footer actions) fitting the pane with scroll bars where
needed, and the right inspector's ARRANGE/status controls reachable when
scrolled. The screenshot harness directly mounts the real editor screen (fake
app) rather than the packaged `.app`; packaged artifact acceptance remains with
the release build.
