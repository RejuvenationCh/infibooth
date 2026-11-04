# Operator UI Alignment & Consistency Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every operator surface share one measurable top-bar, page-header, label/value, and row geometry system so the dark InfiBooth 2.0 UI reads as one product at 1024×700 and 1280×800.

**Architecture:** Add a small Kivy layout-primitives module (`libs/ui_layout.py`) that owns the shared heights, paddings, page-bar structure, and field-row grid. Then migrate the shell and each workspace to those primitives in dependency order. Existing widgets, callbacks, labels, validation, and data flow stay intact; this is geometry and hierarchy repair, not a feature rewrite.

**Tech Stack:** Python 3.12, Kivy 2.3.1, pytest, existing `libs/ui_v2.py` tokens and `libs/operator_workspace.py` widget factory.

**Spec:** `design.md` (sections 3.3–3.5, 4, 5, 7, 8, 9), `restrictions.md`.

## Global Constraints

- Preserve every existing control, label, callback, validation rule, and navigation path.
- Functional text is at least 12 px equivalent; headings 20–24 px; controls 13–14 px.
- Shared heights: global header 52 px (44 px at ≤1120 px), page header 56 px, editor document bar 56 px, secondary toolbar 40 px, standard control 34 px, primary action 44–52 px.
- Spacing uses only 4 / 8 / 12 / 16 / 20 / 24 / 32 px; no new arbitrary values.
- All top-bar children are vertically centered on one baseline; no mixed top-aligned labels and buttons.
- All labels that can receive variable text use `shorten=True`, `max_lines=1`, and a width-bounded `text_size`.
- No production data, camera, session, renderer, or schema changes. All tests run headless with `KIVY_GL_BACKEND=mock`; screenshots use `--operator-screenshot` or a hidden fixture root.
- Windowed operation only; do not add fullscreen behavior.

## Review Focus

- Long active-event, frame, camera-model, and session-ID text must ellipsize inside its control, never push neighboring top-bar items.
- 1024×700 and density 2 must keep every top-bar action fully visible; compact mode must be applied when tests set screen size directly.
- Empty Sessions, no-camera Camera, and disconnected Capture states must keep the same title/action baselines as populated states.
- Dynamic take counts (`N` not always 3) must not change job-strip column geometry or rail alignment.
- A missing/None value (event, frame, port, share token) must render a stable placeholder at the same baseline as a populated value.

---

### Task 1: Shared layout primitives

**Files:**
- Create: `libs/ui_layout.py`
- Test: `test/test_ui_layout_geometry.py`

**Interfaces:**
- Produces: `PAGEBAR_H: int`, `TOOLBAR_H: int`, `CONTROL_H: int`, `HEADER_H: int`, `HEADER_COMPACT_H: int`, `LABEL_COL: int`.
- Produces: `page_bar(*, kicker: str, title: str, meta: str = '', actions: list[Widget] | None = None) -> BoxLayout`.
- Produces: `field_row(label: str, control: Widget, *, label_width: int = LABEL_COL) -> BoxLayout`.
- Produces: `section_row(index: str, title: str, meta: str = '') -> BoxLayout`.
- Produces: `vertical_center(widget: Widget, parent_height: float) -> None`.

- [ ] **Step 1: Write the failing geometry test**

```python
# test/test_ui_layout_geometry.py
import os

import pytest
from kivy.metrics import dp

pytestmark = pytest.mark.skipif(
    os.environ.get('PHOTOBOOTH_KIVY_WIDGET_TESTS') != '1',
    reason='opt-in native layout checks',
)

@pytest.fixture
def panel_app(tmp_path):
    from test_operator_views_kivy import FakeOperatorApp, make_history
    events, sessions, _, _ = make_history(tmp_path, session_count=2)
    return FakeOperatorApp(tmp_path, events, sessions)


def layout(widget, points):
    """Settle a widget at an operator window size, mirroring the panel tests."""
    from kivy.base import EventLoop
    from kivy.clock import Clock
    from kivy.metrics import dp
    EventLoop.ensure_window()
    widget.pos = (dp(8), dp(8))
    widget.size = (dp(points[0] - 16), dp(points[1] - 70))
    for _ in range(8):
        Clock.tick()
    return widget

def test_page_bar_puts_every_item_on_one_center_line():
    from kivy.clock import Clock
    from kivy.metrics import dp
    from kivy.uix.button import Button
    from libs.ui_layout import PAGEBAR_H, page_bar
    bar = page_bar(kicker='ARCHIVE', title='Sessions', meta='All events',
                   actions=[Button(text='REFRESH', size_hint=(None, None),
                                   size=(dp(104), dp(34)))])
    bar.size = (dp(1280), dp(PAGEBAR_H))
    for _ in range(4):
        Clock.tick()
    children = [c for c in bar.children if c.size_hint_y is None]
    assert children
    assert all(abs(c.center_y - bar.center_y) <= 1 for c in children)
    assert bar.height == pytest.approx(dp(PAGEBAR_H))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PHOTOBOOTH_KIVY_WIDGET_TESTS=1 KIVY_GL_BACKEND=mock KIVY_NO_ARGS=1 KIVY_NO_FILELOG=1 .venv/bin/python -m pytest test/test_ui_layout_geometry.py -q`
Expected: FAIL with `ModuleNotFoundError: libs.ui_layout`.

- [ ] **Step 3: Implement `libs/ui_layout.py`**

Use `dp()` values: `PAGEBAR_H=56`, `TOOLBAR_H=40`, `CONTROL_H=34`, `HEADER_H=52`, `HEADER_COMPACT_H=44`, `LABEL_COL=88`. `page_bar` builds a horizontal `BoxLayout` with `padding=(dp(16), 0)`, `spacing=dp(12)`, a fixed-width kicker label, a flexible title block (title 20 px semibold above meta 12 px), a spacer, and right-aligned action widgets. Set every fixed-height child to `pos_hint={'center_y': 0.5}` or compute `center_y` after layout. `field_row` builds label width `dp(label_width)` plus flex control, both 34 px high; `section_row` builds `index` width 28, title flex, meta right.

- [ ] **Step 4: Run test to verify it passes**

Run the same pytest command.
Expected: `1 passed`.

- [ ] **Step 5: Commit**

```bash
git add libs/ui_layout.py test/test_ui_layout_geometry.py
git commit -m "feat: add shared operator layout primitives"
```

---

### Task 2: Normalize the global operator header

**Files:**
- Modify: `libs/operator_workspace.py:1490-1670` (header/nav build and `_on_window_resize`)
- Test: `test/test_operator_workspace_regressions.py`

**Interfaces:**
- Consumes: `HEADER_H`, `HEADER_COMPACT_H`, `vertical_center`.
- Produces: `screen._header`, `screen._nav`, `screen.nav_buttons`, `screen.camera_badge`, `screen.clock_label`, `screen.photos_button` with all fixed children sharing one center line.

- [ ] **Step 1: Write the failing test**

```python
def test_operator_header_controls_share_one_vertical_center(workspace):
    from kivy.clock import Clock
    _, _, screen = workspace
    Clock.tick()
    header = screen._header
    controls = list(screen.nav_buttons.values()) + [
        screen.camera_badge, screen.clock_label, screen.photos_button]
    assert screen._brand_box.center_y == pytest.approx(header.center_y, abs=1)
    assert all(abs(c.center_y - header.center_y) <= 1 for c in controls)
    assert all(c.top <= header.top and c.y >= header.y for c in controls)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `test/test_operator_workspace_regressions.py -q -k header_controls`.
Expected: FAIL because the brand box or camera badge is not on `header.center_y`.

- [ ] **Step 3: Implement the shared header grid**

Use `ui_layout.HEADER_H`/`HEADER_COMPACT_H`. Keep current widget names. Build five fixed columns in this order: brand (`168/150` px), nav (`430/356` px), camera (`250/172` px), clock (`84/76` px), photos (`124/104` px), with `spacer` as the only flexible child. Set `height=dp(32)` and `pos_hint={'center_y': 0.5}` on brand/nav/camera/clock/photos. In `_on_window_resize`, update heights, widths, and font sizes from the same constants; do not change `nav_buttons` keys or callbacks.

- [ ] **Step 4: Run test to verify it passes**

Run: `test/test_operator_workspace_regressions.py -q -k header_controls`; expected PASS. Then run `test/test_capture_layout_geometry.py` and expect 5 passed.

- [ ] **Step 5: Commit**

```bash
git add libs/operator_workspace.py test/test_ui_layout_geometry.py
git commit -m "fix: align global operator header controls"
```

---

### Task 3: Replace Sessions/Camera ad-hoc page bars

**Files:**
- Modify: `libs/operator_views.py:857-875` (Sessions pagebar), `libs/operator_views.py:1478-1497` (Camera pagebar)
- Test: `test/test_ui_layout_geometry.py`

**Interfaces:**
- Consumes: `page_bar`.
- Produces: `SessionsView.pagebar`, `CameraView.pagebar`; `page_meta`, `readonly_tag`, `connection_tag`, `status_label` remain and are centered in the bar.

- [ ] **Step 1: Write failing pagebar tests**

```python
@pytest.mark.parametrize('view_name', ['SessionsView', 'CameraView'])
def test_page_bar_height_and_action_alignment(panel_app, view_name):
    from kivy.clock import Clock
    from libs.operator_views import CameraView, SessionsView
    from libs.ui_layout import PAGEBAR_H
    view = layout((SessionsView if view_name == 'SessionsView' else CameraView)(panel_app),
                  (1280, 800))
    Clock.tick()
    assert view.pagebar.height == pytest.approx(dp(PAGEBAR_H))
    assert abs(view.pagebar_title.center_y - view.pagebar.center_y) <= 1
    assert abs(view.pagebar_actions.center_y - view.pagebar.center_y) <= 1
```

- [ ] **Step 2: Run and verify failure**

Run: `PHOTOBOOTH_KIVY_WIDGET_TESTS=1 KIVY_GL_BACKEND=mock KIVY_NO_ARGS=1 KIVY_NO_FILELOG=1 .venv/bin/python -m pytest test/test_ui_layout_geometry.py -q -k page_bar_height_and_action_alignment`; expected FAIL (`pagebar`/`pagebar_title` missing).

- [ ] **Step 3: Implement with `ui_layout.page_bar`**

Replace both local 48 px pagebars. Keep labels `ARCHIVE`/`Sessions`/meta/`READ-ONLY` and `SETUP`/`Camera`/meta/`Connected`/`Camera ready`; expose `pagebar`, `pagebar_title`, `pagebar_actions`. Move the right-side tag and status into the actions container with 34 px height.

- [ ] **Step 4: Run tests**

Run: same test; expected 2 passed. Run `test/test_operator_panel_layout.py -q`; expected all passed.

- [ ] **Step 5: Commit**

```bash
git add libs/operator_views.py test/test_ui_layout_geometry.py
git commit -m "fix: share page-bar geometry across sessions and camera"
```

---

### Task 4: Repair the Sessions table, filter, and inspector grid

**Files:**
- Modify: `libs/operator_views.py:857-1180` (Sessions build/refresh)
- Test: `test/test_ui_layout_geometry.py`

**Interfaces:**
- Consumes: `field_row`, `section_row`, `CONTROL_H`.
- Produces: `event_filter_row`, `sessions_header_row`, `inspector_rows` attributes for tests.

- [ ] **Step 1: Write failing alignment test**

```python
def test_sessions_filter_and_inspector_labels_share_baselines(panel_app):
    from kivy.clock import Clock
    from libs.operator_views import SessionsView
    view = layout(SessionsView(panel_app), (1280, 800))
    Clock.tick()
    assert abs(view.event_label.center_y - view.event_filter.center_y) <= 1
    assert abs(view.sessions_header.center_y - view.collage_header.center_y) <= 1
    assert abs(view.inspector_id_label.center_y - view.inspector_id_value.center_y) <= 1
```

- [ ] **Step 2: Run and verify failure**

Run `-k sessions_filter`; expected FAIL.

- [ ] **Step 3: Implement**

Make the filter row 44 px: `Event` label 64 px wide, filter flex, stats flex, `REFRESH` 104×34, all centered. Make the two table headers a fixed 34 px row with left/right padding 16. Convert inspector rows to `field_row` or a 2-column grid with a fixed 88 px label column and 34 px row height; keep values scrollable. Empty-state title and body use the same left inset as the table headers.

- [ ] **Step 4: Run tests**

Run `-k sessions_filter` (PASS), then `test/test_operator_panel_layout.py -q` (PASS).

- [ ] **Step 5: Commit**

```bash
git add libs/operator_views.py test/test_ui_layout_geometry.py
git commit -m "fix: align sessions filter, table headers, and inspector"
```

---

### Task 5: Repair the Camera connection and form grid

**Files:**
- Modify: `libs/operator_views.py:1462-1740` (Camera build/refresh)
- Test: `test/test_ui_layout_geometry.py`

**Interfaces:**
- Consumes: `field_row`, `section_row`, `CONTROL_H`.
- Produces: `connection_row`, `form_rows` attributes.

- [ ] **Step 1: Write failing test**

```python
def test_camera_form_rows_align_label_and_control(panel_app):
    from kivy.clock import Clock
    from libs.operator_views import CameraView
    view = layout(CameraView(panel_app), (1280, 800))
    Clock.tick()
    for label, control in view.form_rows:
        assert abs(label.center_y - control.center_y) <= 1
        assert control.height == pytest.approx(dp(34))
```

- [ ] **Step 2: Run and verify failure**

Run `-k camera_form_rows`; expected FAIL.

- [ ] **Step 3: Implement**

Use 34 px controls for Backend/Model/USB port; labels above fields at 12 px with 6 px gap, or a shared `field_row` where the label is above (keep the existing label-above form). The `Advanced diagnostics` row is 38 px; `Save + reconnect` is 40 px; title/header and status row use the 56 px pagebar/34 px connection row. Add a helper line under Model: `Any gPhoto2-detected Sony model; leave empty to use the only camera.` (Sony message task is in the companion plan).

- [ ] **Step 4: Run tests**

Run `-k camera_form_rows`; PASS. Run `test/test_operator_panel_layout.py -q`; PASS.

- [ ] **Step 5: Commit**

```bash
git add libs/operator_views.py test/test_ui_layout_geometry.py
git commit -m "fix: align camera setup form and page header"
```

---

### Task 6: Rebuild the Frame Editor top chrome and layer footer

**Files:**
- Modify: `libs/layout_editor.py:1705-1860` (toolbar/left pane)
- Test: `test/test_ui_layout_geometry.py`, `test/test_layout_editor*.py`

**Interfaces:**
- Consumes: `TOOLBAR_H`, `CONTROL_H`, `vertical_center`.
- Produces: `editor.pagebar`, `editor.toolbar`, `editor.toolbar_primary`, `editor.left_footer` with no duplicate title text.

- [ ] **Step 1: Write failing tests**

```python
def test_editor_has_one_document_title_and_one_action_row(editor_screen):
    labels = [w.text for w in editor_screen.walk()
              if getattr(w, 'text', '').lower() in ('frames', 'editor')]
    assert labels.count('Frames') + labels.count('frames') == 1
    assert editor_screen.toolbar.height == pytest.approx(dp(40))
    assert editor_screen.pagebar.height == pytest.approx(dp(56))
```

Add this fixture above the test (it reuses the existing editor helpers and isolated template root):

```python
@pytest.fixture
def editor_screen(monkeypatch):
    from test_layout_editor_kivy import (
        FakeApp, _attach_editor, _detach_editor, _make_editor, _readonly_tmp)
    root, templates = _readonly_tmp(monkeypatch)
    screen = _attach_editor(_make_editor(FakeApp(root, templates), templates))
    yield screen
    _detach_editor(screen)
```

- [ ] **Step 2: Run and verify failure**

Run `PHOTOBOOTH_KIVY_WIDGET_TESTS=1 KIVY_GL_BACKEND=mock KIVY_NO_ARGS=1 KIVY_NO_FILELOG=1 .venv/bin/python -m pytest test/test_ui_layout_geometry.py -q -k editor_has_one_document_title`; expected FAIL because the toolbar has `BACK`, `FRAMES`, and the title label in one cramped row.

- [ ] **Step 3: Implement the two-row editor chrome**

Replace the single row with:

1. 56 px document bar: back button (`Back`), one title block (`Frames` breadcrumb 12 px above the document filename 16 px semibold plus dirty marker), spacer, `Save copy` (quiet, 34 px), `Save & use` (primary, 36 px).
2. 40 px tool bar: `Import frame...`, `Add photo area`, `Add text`, `Undo`, `Redo`, `Save`, all 34 px high with one 12 px separator before the tool group and one before the save group. At widths under 1180, reduce button widths by 8 px and hide only the breadcrumb (never a working action).

Remove the duplicate `FRAMES` text from the title label. Keep every callback (`on_import_frame`, `on_add_photo`, `on_add_text`, `on_undo`, `on_redo`, `on_save`, `on_save_as`, `on_enable_for_event`). Left layer rows: fixed 46 px rows; move `SHOW/HIDE/UP/DN` into a 28 px second row inside the row; name/thumbnail row 18 px. Footer gets a 12 px top rule and 34 px buttons; file actions remain scrollable.

- [ ] **Step 4: Run tests**

Run `test/test_layout_editor*.py -q` and `test/test_ui_layout_geometry.py -k editor`; all pass.

- [ ] **Step 5: Commit**

```bash
git add libs/layout_editor.py test/test_ui_layout_geometry.py
git commit -m "fix: normalize frame editor chrome and layer rows"
```

---

### Task 7: Normalize the Events project workspace

**Files:**
- Modify: `libs/event_editor.py:459-620` (toolbar, project list, docket)
- Test: `test/test_ui_layout_geometry.py`

**Interfaces:**
- Consumes: `page_bar`, `section_row`, `CONTROL_H`.
- Produces: `event_pagebar`, `project_cards`, `docket_section_headers`.

- [ ] **Step 1: Write failing test**

```python
def test_event_toolbar_and_project_cards_share_control_heights(event_screen):
    assert event_screen.event_pagebar.height == pytest.approx(dp(56))
    assert all(card.height == pytest.approx(dp(96)) for card in event_screen.project_cards)
    assert abs(event_screen.save_button.center_y - event_screen.launch_button.center_y) <= 1
```

- [ ] **Step 2: Run and verify failure**

Run `-k event_toolbar`; expected FAIL.

- [ ] **Step 3: Implement**

Use `page_bar` with `BACK`, title `Events`, meta `Active project: …`, and actions `Save` (34), `Activate` (34), `Launch booth` (44). Remove the duplicate `EVENTS` tab inside the title block. Fix project cards at 96 px: name 2 lines max, status chip 24 px, date 12 px; all card text left inset 12. Docket section header: 32 px row with index 28 px, title 18 px, meta 12 px right; field rows use 34 px controls and 12 px labels; section gaps 12 px.

- [ ] **Step 4: Run tests**

Run `test/test_event_editor*.py -q`; pass. Run `-k event_toolbar`; pass.

- [ ] **Step 5: Commit**

```bash
git add libs/event_editor.py test/test_ui_layout_geometry.py
git commit -m "fix: align events toolbar, cards, and docket"
```

---

### Task 8: Normalize Capture job strip and session rail

**Files:**
- Modify: `libs/operator_workspace.py` (job strip, rail, `_layout_proof`)
- Test: `test/test_ui_layout_geometry.py`, `test/test_capture_layout_geometry.py`

**Interfaces:**
- Consumes: `CONTROL_H`, `vertical_center`.
- Produces: `job_columns`, `rail_header`, `rail_count_row`, `rail_primary`.

- [ ] **Step 1: Write failing test**

```python
def test_capture_job_strip_has_equal_columns_and_aligned_labels(workspace):
    from kivy.clock import Clock
    _, _, screen = workspace
    Clock.tick()
    view = screen._capture_view
    widths = [col.width for col in view.job_columns]
    assert max(widths) - min(widths) <= 1
    assert all(abs(label.center_y - field.center_y) <= 1
               for label, field in view.job_field_rows)
    assert abs(view.count_label.center_y - view.count_meta.center_y) <= 1
```

- [ ] **Step 2: Run and verify failure**

Run `-k capture_job_strip`; expected FAIL because the three job columns have unequal widths and the count/meta centers differ.

- [ ] **Step 3: Implement**

Make the job strip a 3-column grid: each column `size_hint_x=1`, fixed 16 px label above 30 px field, 12 px gutters; session block fixed 120 px right-aligned. Rail: header 22 px, count row 64 px with numeral and meta on a shared center line, proof area 150/220 px, primary 52 px, retake 34 px, note 44 px, cancel 22 px; use only 8/12 px gaps. Ensure `primary_button.width` still ≥ 280 px.

- [ ] **Step 4: Run tests**

Run `-k capture_job_strip`, `test/test_capture_layout_geometry.py`, and `test/test_operator_workspace_regressions.py`; all pass.

- [ ] **Step 5: Commit**

```bash
git add libs/operator_workspace.py test/test_ui_layout_geometry.py
git commit -m "fix: align capture job strip and session rail"
```

---

### Task 9: Cross-page geometry sweep and evidence

**Files:**
- Modify: `docs/design/infibooth-2.0/PHASE-1-REPORT.md`
- Modify: `docs/screenshots/README.md` if capture instructions change
- Test: `test/test_operator_workspace_regressions.py`

- [ ] **Step 1: Add the full-page sweep test**

```python
@pytest.mark.parametrize('size', [(1024, 700), (1280, 800)])
def test_every_pagebar_and_primary_action_is_inside_the_window(workspace, size):
    from kivy.clock import Clock
    from kivy.metrics import dp
    screen = workspace[2]
    screen.size = (dp(size[0]), dp(size[1]))
    screen._on_window_resize(None, screen.size)
    Clock.tick()
    for page in ('capture', 'sessions', 'camera'):
        screen.show_page(page)
        Clock.tick()
        assert screen.content.right <= screen.root_layout.right
        assert screen.content.top < screen.nav_buttons['capture'].y
```

- [ ] **Step 2: Run the focused suite**

Run:

```bash
PHOTOBOOTH_KIVY_WIDGET_TESTS=1 KIVY_GL_BACKEND=mock KIVY_NO_ARGS=1 KIVY_NO_FILELOG=1 \
  .venv/bin/python -m pytest test/test_ui_layout_geometry.py test/test_operator_panel_layout.py \
  test/test_capture_layout_geometry.py test/test_operator_workspace_regressions.py -q
```

Expected: all pass at both sizes/densities.

- [ ] **Step 3: Capture hidden evidence**

Run the existing headless screenshot command with an isolated root:

```bash
PHOTOBOOTH_DATA_ROOT=/tmp/ib2-align .venv/bin/python photoboothapp.py \
  --operator-screenshot /tmp/ib2-align
```

Inspect `operator-capture-1024x700.png` and `operator-capture-1280x800.png`; capture Sessions/Camera through the existing `INFIBOOTH_SCREENSHOT_PAGES` path. Replace `docs/screenshots/operator-*.png` only when the images are clean.

- [ ] **Step 4: Update report and run full suite**

Append a short “Alignment pass” subsection to `PHASE-1-REPORT.md` listing the shared constants and the tests. Run:

```bash
.venv/bin/python -m pytest -q -o addopts=
```

Expected: all default tests pass (no new failures).

- [ ] **Step 5: Commit**

```bash
git add docs/design/infibooth-2.0/PHASE-1-REPORT.md docs/screenshots test/test_ui_layout_geometry.py
git commit -m "test: cover operator alignment and record evidence"
```

---

## Self-Review

- Spec coverage: shell, page headers, editor, sessions, events, camera, capture, typography/spacing, and states are each mapped to a task.
- Every step names an exact file, command, expected result, and commit.
- Interfaces use one naming scheme: `pagebar`, `pagebar_title`, `pagebar_actions`, `field_row`, `CONTROL_H`.
- Review Focus items are covered by Tasks 2–5 (long text), 4/5 (empty states), 8 (dynamic counts), and the parametrized 1024/1280 tests.
- The plan intentionally does not alter camera/session/render behavior; Sony model support is a separate companion plan.
