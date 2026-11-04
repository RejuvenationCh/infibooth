# Sony Camera Model Support Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make camera selection work with every Sony model exposed by gPhoto2, not only `Sony ZV-E10 (Control)`, while preserving explicit selection, stale-port recovery, multi-camera ambiguity handling, and the no-webcam policy.

**Architecture:** Keep the existing gPhoto2 backend and capture protocol. Add one pure-Python model matcher that normalizes vendor/model/control suffixes, then use it at the two selection points in `libs/device_utils.py` and for operator-facing copy. The camera itself is still opened with the exact detected model string, so no hardware protocol changes are introduced.

**Tech Stack:** Python 3.12, existing gPhoto2 wrapper and `DeviceUtils` selection path, pytest fakes.

**Spec:** `design.md` section 9 (“Respect actual hardware semantics”), `restrictions.md`; user request m04567/5 (“add support for all kind of sony camera, not just zv-e10”).

## Global Constraints

- Do not change capture protocols, exposure handling, preview rotation behavior, gPhoto2 opening, or session persistence.
- Do not add a Sony model whitelist; any gPhoto2 candidate whose reported model is Sony must be selectable.
- Preserve exact-model preference, PORT disambiguation, stale-port recovery, and the “multiple different cameras require explicit selection” rule.
- Never silently fall back to a webcam or a different camera.
- No production config/data edits; tests use `FakeOperatorApp`/fake camera candidates and isolated temp roots.
- The implementation must work with the real model strings already used in tests: `Sony ZV-E10 (Control)`, `Sony ILCE-7M4`, `Sony ILCE-7M4 (Control)`, `Sony ZV-E1`, `Sony DSC-RX100M7`, `Nikon Z 8`.

## Review Focus

- Configured `Sony ZV-E10 (Control)` but detected `Sony ZV-E10` must open; the reverse must also match.
- A generic configured `Sony` must match any Sony candidate but still fail with a clear message if multiple distinct Sony models are present.
- A configured Sony must never match a non-Sony candidate, even if the port matches.
- A stale saved PORT must resolve by compatible model, not by arbitrary candidate.
- Camera messages and hints must name the selected/configured model (or “Sony camera”) and never imply ZV-E10 is required.

---

### Task 1: Add the Sony model matcher

**Files:**
- Create: `libs/sony_models.py`
- Test: `test/test_sony_models.py`

**Interfaces:**
- Produces: `normalize_model_name(value: str | None) -> str`.
- Produces: `is_sony_model(value: str | None) -> bool`.
- Produces: `camera_model_matches(configured: str | None, detected: str | None) -> bool`.

- [ ] **Step 1: Write the failing tests**

```python
# test/test_sony_models.py
import pytest
from libs.sony_models import camera_model_matches, is_sony_model, normalize_model_name


@pytest.mark.parametrize('raw', [
    'Sony ZV-E10 (Control)',
    '  sony   zv-e10  ',
    'Sony ZV-E10 (PC Control)',
])
def test_zv_e10_variants_normalize_to_the_same_base(raw):
    assert normalize_model_name(raw) == 'sony zv-e10'


@pytest.mark.parametrize('model', [
    'Sony ILCE-7M4',
    'Sony ILCE-7M4 (Control)',
    'Sony ZV-E1',
    'Sony DSC-RX100M7',
    'Sony Alpha 7 IV',
    'sony a7c ii',
])
def test_sony_models_are_recognized(model):
    assert is_sony_model(model)


def test_non_sony_models_are_not_recognized():
    assert not is_sony_model('Nikon Z 8')
    assert not is_sony_model('Fujifilm X-T5')
    assert not is_sony_model(None)


@pytest.mark.parametrize('configured,detected', [
    ('Sony ZV-E10 (Control)', 'Sony ZV-E10'),
    ('Sony ZV-E10', 'Sony ZV-E10 (Control)'),
    ('Sony ILCE-7M4', 'Sony ILCE-7M4 (Control)'),
    ('Sony', 'Sony ILCE-7M4'),
    ('sony camera', 'Sony ZV-E1'),
    (None, 'Sony DSC-RX100M7'),
])
def test_compatible_sony_models_match(configured, detected):
    assert camera_model_matches(configured, detected)


@pytest.mark.parametrize('configured,detected', [
    ('Sony', 'Nikon Z 8'),
    ('Sony ILCE-7M4', 'Sony ILCE-7M4A'),
    ('Nikon Z 8', 'Sony ILCE-7M4'),
])
def test_incompatible_models_do_not_match(configured, detected):
    assert not camera_model_matches(configured, detected)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest test/test_sony_models.py -q`
Expected: FAIL with `ModuleNotFoundError: libs.sony_models`.

- [ ] **Step 3: Implement `libs/sony_models.py`**

`normalize_model_name` strips, collapses whitespace, lowercases, and removes only transport suffixes `(control)`, `(pc control)`, and `(ptp)`; do not remove arbitrary parenthetical text. `is_sony_model` is true when the normalized value starts with `sony` or with a Sony model family token (`ilce-`, `zv-`, `dsc-`). `camera_model_matches` returns true when configured is empty, when configured is generic (`sony`, `sony camera`, `any sony`), or when normalized base names are equal. Exact model preference is preserved: `Sony ILCE-7M4` must not match `Sony ILCE-7M4A`.

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest test/test_sony_models.py -q`
Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add libs/sony_models.py test/test_sony_models.py
git commit -m "feat: add Sony camera model matcher"
```

---

### Task 2: Use the matcher in gPhoto2 selection and stale-port recovery

**Files:**
- Modify: `libs/device_utils.py:1128-1240` (`_select_gphoto2`), `libs/device_utils.py:1250-1295` (`_recover_gphoto2_ptp_claim`)
- Test: `test/test_device_utils.py`

**Interfaces:**
- Consumes: `camera_model_matches`.
- Produces: selection behavior only; no new public API.

- [ ] **Step 1: Write the failing selection tests**

```python
# Add these helpers in test/test_device_utils.py.
import libs.device_utils as device_utils
from libs.device_utils import CameraBackendError, CameraSettings, DeviceUtils

class _FakeCamera:
    def __init__(self, **kwargs):
        self.model = kwargs.get('model')
        self.port = kwargs.get('port')

def _select_sony(monkeypatch, candidates, *, model='Sony', port=None):
    monkeypatch.setattr(device_utils, 'Gphoto2Camera', _FakeCamera)
    utils = object.__new__(DeviceUtils)
    utils._reclaim_ptp_daemon_enabled = False
    utils._select_gphoto2(
        CameraSettings(backend='gphoto2', model=model, port=port),
        {}, {}, candidates=candidates)
    return utils


def test_configured_sony_model_matches_control_suffix(monkeypatch):
    utils = _select_sony(monkeypatch, [('Sony ILCE-7M4 (Control)', 'usb:001,004')],
                         model='Sony ILCE-7M4')
    assert utils._model == 'Sony ILCE-7M4 (Control)'


def test_generic_sony_selects_the_only_sony_candidate(monkeypatch):
    utils = _select_sony(monkeypatch, [('Sony ZV-E1', 'usb:001,005')], model='Sony')
    assert utils._model == 'Sony ZV-E1'


def test_generic_sony_with_multiple_models_requires_disambiguation(monkeypatch):
    with pytest.raises(CameraBackendError, match='Multiple cameras match'):
        _select_sony(monkeypatch, [
            ('Sony ZV-E1', 'usb:001,005'),
            ('Sony ILCE-7M4', 'usb:001,006'),
        ], model='Sony')


def test_sony_model_never_matches_nikon_on_same_port(monkeypatch):
    with pytest.raises(CameraBackendError, match='No tethered camera matches'):
        _select_sony(monkeypatch, [('Nikon Z 8', 'usb:001,007')],
                     model='Sony ZV-E10', port='usb:001,007')
```

Pass `candidates=[...]` explicitly and monkeypatch `device_utils.Gphoto2Camera`; never touch real hardware.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest test/test_device_utils.py -q -k 'sony or generic_sony'`
Expected: FAIL on exact `candidate_model == model` / suffix mismatch.

- [ ] **Step 3: Replace equality checks with the matcher**

In `_select_gphoto2`, use `camera_model_matches(model, candidate_model)` in both `matches` and `stale_matches`. Keep the existing `models = {candidate_model ...}` ambiguity check so two different Sony models still require MODEL/PORT. In `_recover_gphoto2_ptp_claim`, use the matcher for `model_matches`. Do not alter candidate ordering, port filtering, error text structure, or the `Gphoto2Camera` constructor.

- [ ] **Step 4: Run the focused tests**

Run:
`.venv/bin/python -m pytest test/test_device_utils.py test/test_camera_settings.py test/test_gphoto2.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add libs/device_utils.py test/test_device_utils.py
git commit -m "fix: match any detected Sony model during camera selection"
```

---

### Task 3: Generalize operator copy and configuration guidance

**Files:**
- Modify: `libs/camera_setup.py:78` (config example)
- Modify: `libs/camera_setup_ui.py:77`
- Modify: `libs/operator_views.py` Camera field help
- Modify: `photoboothapp.py:1240,1942`
- Modify: `libs/desktop_check.py:158`
- Modify: `libs/event_editor_model.py:753`
- Test: `test/test_operator_views_kivy.py`, `test/test_device_utils.py`, `test/test_event_editor_model.py`

**Interfaces:**
- Consumes: configured model from `CameraView.model_input`; `describe_camera_status`.
- Produces: operator copy that never requires ZV-E10.

- [ ] **Step 1: Write failing copy tests**

```python
def test_camera_page_hint_mentions_any_sony_model(panel_app):
    from libs.operator_views import CameraView
    view = layout(CameraView(panel_app), (1280, 800))
    assert 'Any gPhoto2-detected Sony model' in view.model_hint.text
    assert 'ZV-E10' not in view.model_hint.text


def test_camera_unavailable_message_uses_configured_model(monkeypatch):
    # call the existing camera-status helper with model='Sony ILCE-7M4'
    assert 'Sony ILCE-7M4' in message
    assert 'ZV-E10' not in message
```

Add the exact accessor/message test at the existing call site; use a fake app/status, no camera.

- [ ] **Step 2: Run and verify failure**

Run: `.venv/bin/python -m pytest test/test_operator_views_kivy.py test/test_device_utils.py -q -k 'sony_model or camera_page_hint'`
Expected: FAIL missing `model_hint` / hardcoded ZV-E10.

- [ ] **Step 3: Implement generic copy**

Change the config example to `# Optional libgphoto2 model, e.g. "Sony ILCE-7M4 (Control)"`, and state “Any gPhoto2-detected Sony model is supported; leave MODEL empty to use the only connected camera.” Add `self.model_hint` under the Model field in `CameraView` with that sentence at 12 px. Replace hardcoded “Sony ZV-E10” in `photoboothapp.py`, `camera_setup_ui.py`, `desktop_check.py`, and `event_editor_model.py` with `selected_model = configured_model or 'the selected Sony camera'`, preserving the no-webcam sentence. Do not change validation or save behavior.

- [ ] **Step 4: Run tests**

Run:
`.venv/bin/python -m pytest test/test_operator_views_kivy.py test/test_device_utils.py test/test_event_editor_model.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add libs/camera_setup.py libs/camera_setup_ui.py libs/operator_views.py photoboothapp.py libs/desktop_check.py libs/event_editor_model.py test
git commit -m "fix: describe any selected Sony camera in operator copy"
```

---

### Task 4: End-to-end model coverage and documentation

**Files:**
- Modify: `test/test_device_utils.py` (parametrized matrix)
- Modify: `docs/design/infibooth-2.0/PHASE-1-REPORT.md`, `docs/design/UI-UX-HANDOFF.md`
- Test: full suite

- [ ] **Step 1: Add the matrix test**

```python
@pytest.mark.parametrize('detected', [
    'Sony ZV-E10 (Control)',
    'Sony ZV-E1',
    'Sony ILCE-7M4 (Control)',
    'Sony ILCE-7RM5',
    'Sony DSC-RX100M7',
])
def test_each_sony_family_selects_with_generic_configuration(monkeypatch, detected):
    utils = _select_sony(monkeypatch, [(detected, 'usb:001,010')], model='Sony')
    assert utils._model == detected
```

- [ ] **Step 2: Run the focused suite**

Run:
`.venv/bin/python -m pytest test/test_sony_models.py test/test_device_utils.py test/test_camera_settings.py test/test_operator_views_kivy.py -q`
Expected: all pass.

- [ ] **Step 3: Document the capability**

Add to `PHASE-1-REPORT.md` and `UI-UX-HANDOFF.md`: “Camera selection accepts any gPhoto2-detected Sony model; exact model strings and `(Control)` suffixes are normalized; multiple distinct Sony models still require explicit MODEL/PORT; no physical multi-model hardware verification because the ZV-E10 is not detected on this machine.”

- [ ] **Step 4: Run the full default suite**

Run: `.venv/bin/python -m pytest -q -o addopts=`
Expected: no new failures; camera UI tests remain green.

- [ ] **Step 5: Commit**

```bash
git add test/test_device_utils.py docs/design/infibooth-2.0/PHASE-1-REPORT.md docs/design/UI-UX-HANDOFF.md
git commit -m "test: cover Sony model families and document camera support"
```

---

## Self-Review

- Spec coverage: model normalization, exact preference, generic Sony, multi-camera ambiguity, stale ports, non-Sony exclusion, and copy all have tasks.
- Type consistency: `camera_model_matches(configured, detected)` uses the same argument order in Tasks 1–3.
- Review Focus lines map to Task 1 tests, Task 2 selection tests, and Task 4 parametrized matrix.
- No hardware protocol, schema, session, renderer, or production-data changes.
- The companion UI plan must land first if both modify `libs/operator_views.py`; otherwise execute this plan after that file’s alignment task.
