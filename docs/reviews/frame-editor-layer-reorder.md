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
