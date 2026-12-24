# InfiBooth — Reliability, data integrity and privacy hardening

**Date:** 24 December 2026
**Status:** Implemented through build 6ba2717 with remaining gates below.
The original findings and action descriptions are retained for traceability.
See [audit](../AUDIT.md) and [testing](../TESTING.md) for results.

| Item | Status at handoff |
| --- | --- |
| 0. Repository | Local branch committed. Private origin verified. Remote macos-photobooth at 37202816af2b0d9c1339643d75afb55bf7c8bcf2. Review branch is local. History scan limited to reachable objects. |
| 1.1 R01 | Strict frozen and kiosk final rendering, input decoding and output validation tested. Missing transform metadata requires explicit recovery. |
| 1.2 R06 | Original and working copies published atomically. Capture and selection use one manifest write. Interrupted artifacts inventoried. |
| 1.3 R06 | Staged validation and collision-safe exports tested. A conflicting previously published file requires operator review. |
| 2.1 R03 | Startup inventory, explicit resume and restored selection tested. Incomplete and orphan material stays available. Matching frame and camera required by the existing operator entry point. |
| 2.2 R07 | Destination capacity and external-volume checks implemented. Actual media loss remains a physical check. |
| 3.1 R04 | Shared replacement lock, unsafe close guard and failure latch tested. |
| 3.2 R05 | Manual and automatic timeout retries blocked until settlement. Late success and cancellation tested. |
| 3.3 R11 | Default off. Explicit opt-in uses one termination request and bounded rediscovery. |
| 4.1 R02 | Frozen policy gates new shares, guest access and queued jobs. Existing remote copies require provider action. |
| 4.2 R08 | Delivery-backed gallery status, archive resolution and ambiguous failures tested. No live provider verification. |
| 4.3 R09 | Password rotation and disabled-admin tests passed. LAN operation documented. |
| 4.4 R10 | Legacy bulk deletion disabled. No event-wide destructive operation added. |
| 5.1 R12 | Page, tile, decoded image and cache limits tested. Synthetic benchmark recorded. |
| 5.2 R13 | Incremental changes at persistence, delivery and recovery boundaries. Existing UI elements retained. |
| 5.3 Packaging | macOS CI defined. Local ad-hoc signature, mounted DMG and synthetic upgrade passed. Hosted CI, Developer ID and hardware checks pending. |
**Scope:** macOS operator workstation, Sony gPhoto2 tether, capture and session stores,
frame renderer, file exports, local guest sharing, FrameDays delivery, packaging and tests.
**Baseline:** InfiBooth 2.1.2; source HEAD `37202816af2b0d9c1339643d75afb55bf7c8bcf2`
plus the working-tree changes copied on 24 December. This is not a claim about the
installed binary. All references below were observed against that working tree.

## 1. Audit verdict

**Sound with risks — production hardening required.** The operator-first capture
controller, selected-source retakes, exact camera JPEG retention, per-session frozen
layout, atomic manifest publication, collision-safe exports and token-scoped local
sharing are valuable architectural foundations. Keep them. The main remaining risks
are cross-file crash consistency, silent incomplete output, reconnect and capture
ownership races, and delivery/authorization boundaries. Do not rewrite everything.

Architecture as built:

- `photoboothapp.py`: Kivy lifecycle, device construction, session adapters,
  event settings, capture worker and finalization/delivery orchestration.
- `libs/operator_capture.py`: automatic/manual capture state machine and selected
  source retakes. Physical camera operations belong to the app/device adapters.
- `libs/gphoto2.py` / `libs/device_utils.py`: native CameraFile acquisition,
  full JPEG decoding, original-byte preservation and working copy production.
- `libs/events.py` / `libs/sessions.py` / `libs/operator_session.py`:
  event and session JSON stores, durable source selection and frozen layouts.
- `libs/layout_document.py` / `libs/layout_editor_model.py` /
  `libs/layer_renderer.py` / `libs/template_collage.py`: layered frame schema,
  editor recovery, unified proof/export renderer.
- `libs/photo_exports.py`: original and framed file copies; checks existing
  destinations by SHA-256 and publishes without overwriting conflicting files.
- `libs/guest_access.py` / `libs/web_server.py` / `libs/delivery.py`:
  Flask guest routes, expiring token store, outbox and FrameDays integration.

### Evidence and verification

- The physical camera adapter transfers JPEG bytes via native capture/file_get
  (`libs/gphoto2.py:414–425`), decodes before preserving the identical original
  (`libs/device_utils.py:699–725`), and processes a separate working image.
- Selected source changes preserve prior captures and originals.
- Layout freezing embeds artwork and keeps the exact composition per session.
- **503 selected tests passed (377 core + 126 guest-web/delivery)** in disposable
  data directories on the audit machine. This is not the full suite.
- GUI-dependent tests crossed the Kivy/SDL2 display boundary and aborted in this
  environment; release/GUI and physical-camera checks remain outstanding.
- Two regressions were independently reproduced using synthetic/disposable data:
  corrupt working JPEG yielded a successful white collage; delayed native capture
  followed by a manual retry captured source 0 twice and selected the second take.
- No production photos or live devices were used. No external upload was tested.

## 2. Findings and prioritization

Severity: **P1** blocks a reliability/privacy-ready release; **P2** should be
fixed in the associated phase. Severity describes potential consequences, not
evidence that a guest was actually affected.

| ID | Priority | Finding and consequence | Evidence (baseline paths/lines) |
|---|---|---|---|
| R01 | P1 | Invalid/unreadable selected working JPEG can produce a successful blank/incomplete collage, then be archived and shared. Reproduced with a valid retained original. | `libs/layer_renderer.py:311–331,676–726`, `libs/template_collage.py:438–449`, `libs/operator_session.py:245–268` |
| R02 | P1 | Frozen event sharing disabled hides QR but does not prevent configured FrameDays export/upload. | `photoboothapp.py:1169–1176,1499–1537,1641–1649` |
| R03 | P1 | Startup initializes active session to None and does not reconcile interrupted active manifests; photos may survive but cannot automatically resume/finalize. | `photoboothapp.py:243–271`, `libs/sessions.py:773–807` |
| R04 | P1 | Save & Reconnect replaces device after unsafe native release; normal reconnect already checks sticky restart_required. Possible dual camera owner. | `photoboothapp.py:1992–2006,2145–2159`, `libs/device_utils.py:1541–1565` |
| R05 | P2 | Timeout exposes Capture Next while native capture remains unresolved. Reproduced duplicate source capture and silent selection replacement. | `libs/operator_capture.py:337–382,554–565,884–897` |
| R06 | P2 | Original JPEG is written directly to final filename; interruption/ENOSPC can leave partial data. Capture registration and source selection use separate manifest commits; interruption can orphan files or selection. | `libs/device_utils.py:118–130`, `photoboothapp.py:1574–1598` |
| R07 | P2 | Disk preflight only checks DCIM at session start, not external export/sync volumes or remaining capacity before each capture and finish. | `photoboothapp.py:1289–1296,1391–1417,1461–1498,1736–1753` |
| R08 | P1 | FrameDays static QR is marked ready even after mirror/enqueue error or before upload; event gallery links are not per-session revocable links. | `photoboothapp.py:1499–1503,1507–1537,1644–1649` |
| R09 | P2 | Existing admin cookie stores a boolean and can remain valid after password change or disabling admin. | `libs/web_server.py:235,951–960,1468–1471,2337–2340,2415–2425` |
| R10 | P2 | Legacy Delete All only deletes timestamped directories, not modern events, session exports or external copies; misleading success is a privacy risk. | `libs/web_server.py:547–562`, `photoboothapp.py:930–933,1002–1013` |
| R11 | P2 | Default PTP auto-reclaim forcibly terminates matching macOS daemons and can interrupt other imports; docs are inconsistent. | `libs/config.py:121`, `libs/device_utils.py:1268–1280,1309–1344`, `docs/CAMERA.md:41–50,200–202` |
| R12 | P2 | Renderer accepts large dimensions and compressed artwork; decoded image/tile allocation and full resolution render can exhaust memory in large layouts. This is a risk hypothesis requiring benchmark, not reproduced OOM. | `libs/layout_document.py:930–986`, `libs/layer_renderer.py:151–167,295–327,669–674` |
| R13 | P2 | The main app and several UI/server files combine many responsibilities; incremental extraction may become useful but no rewrite is justified or required now. | `photoboothapp.py`, `libs/layout_editor.py`, `libs/web_server.py` |

The local tether copy reduces dependence on the SD card, but is not a guarantee
of SD-independent capture: the implementation calls native capture, then downloads.
Do not use a suspect SD card for irreplaceable work.

## 3. Non-negotiable invariants

- Never replace a selected Sony camera silently with a webcam or reuse a native
  camera while the old handle may still be alive.
- Never modify/delete camera original bytes during normal capture/retake/recovery.
  A recovery artifact must not masquerade as a camera original.
- A completed session must refer to a validated frozen layout and all required
  selected capture sources, with a verified final output; previews may be tolerant,
  final renders must not silently drop required layers.
- Preserve session history, retry idempotence, event-scoped configuration and
  compatibility with existing v1/v2/v3 layouts/session manifests. If schemas need
  version increments, migrate under synthetic fixtures and keep old sessions readable.
- Do not share/upload when the frozen session privacy policy forbids sharing.
  Do not upload originals by default. Gallery-wide versus session-only sharing
  must be explicit; never promise revocation of an external gallery link that
  the app cannot actually revoke.
- No remediation/test should touch live event photos, real FrameDays, or a real
  camera unless a separately approved physical acceptance check is underway.
- No installer/build, UI redesign, cross-platform port, or feature expansion until
  the first four phases pass. Keep all existing user workflows and brand.

## 4. Implementation phases

Each unchecked task is a separate small commit or patch. Write regression tests
first. Line numbers are audit references, not instructions to edit stale numbers.
Locate symbols in the current source before making changes.

### Phase 0 — Repository hygiene and reproducible baseline (cleanup snapshot)

- [x] Snapshot all 37 currently modified tracked files and selected new source
  files into a separate local working copy preserving Git history. Do not mutate
  original worktree or data root.
- [x] Remove 13 non-runtime Photoshop source PSDs from the current clean tree
  (335 MiB); retain earlier commits and original source checkout for restoration.
  Keep PNG exports, bundled templates, fonts, printer PPD, historical design
  docs and verified evidence until a later deliberate archival review.
- [x] Ignore `DCIM/`, `Photos/`, `.venv/`, logs, dist, build, generated Graphify
  output, credentials, PSDs and scratch files. Preserve tracked default config
  needed by installer and packaging; separate empty integration destinations
  and credentials from runtime user configuration.
- [x] Verify private repository visibility before upload, audit history for previous
  secret/personal-data exposures and verify remote relationship without force
  pushing. If previous real credentials are found, rotate them; privacy switch
  does not revoke prior downloads/forks or erase Git history.
- [ ] Commit baseline and private review branch; retain local backup. Record
  exact remote branch SHA and avoid rewriting history or replacing default
  branch until review.
- [x] Run headless contract tests with temporary data-root/config, and produce
  a distinct GUI-capable job for Kivy/SDL2 + hardware-only manual gates.

### Phase 1 — Make final output strict (R01) and photo persistence atomic (R06)

1. **Files:** `libs/operator_session.py`, `libs/layer_renderer.py`,
   `libs/template_collage.py`.
   - Action: distinguish preview tolerant mode from strict final rendering.
     Decode required selected captures, validate all required visible photo
     placements and embedded artwork, and fail with a recoverable diagnostic
     before publishing a final file if required material is unreadable.
     Do not make preview placeholders fatal. Allow deterministic regeneration
     of a working image from a valid original using recorded transform metadata;
     if that metadata is absent, require explicit operator recovery/retake.
   - Dependency: baseline; risk High (render behavior).
   - Tests: `test/test_layer_renderer.py`, `test/test_operator_session.py`,
     `test/test_operator_app_save.py`. Reproduce corrupt/missing capture,
     hidden layers, invalid artwork and valid retry; ensure no blank "success".
2. **Files:** `libs/device_utils.py`, `libs/file_utils.py`, `libs/sessions.py`,
   `photoboothapp.py`.
   - Action: write original/working bytes via same-filesystem temp + flush/fsync
     + atomic publish, fail without leaving a final truncated file; make capture
     addition and source selection a single validated manifest transaction.
     Do not overwrite another take's original. Temp/orphan files must be
     discoverable during recovery; do not delete unregistered physical shots.
   - Dependency: baseline; risk High (data migration/ownership).
   - Tests: `test/test_sessions.py`, `test/test_camera_lifecycle.py`,
     `test/test_operator_session.py`. Inject ENOSPC, rename failure, cancellation,
     crash boundary and delayed completion; confirm exact source JPEG SHA-256.
3. **Files:** `libs/photo_exports.py`, `photoboothapp.py`.
   - Action: validate staged collage, atomically publish it and record output
     only after validation; complete session only after required export policy
     succeeds. Idempotent re-finalize must not overwrite a conflicting operator
     export or duplicate statistics/sharing jobs.
   - Dependency: 1 and 2; risk High.
   - Tests: `test/test_photo_exports.py`, `test/test_operator_save_async.py`,
     `test/test_release_acceptance.py`. Simulate partial export and retry.

**Gate:** All original hashes unchanged; corrupt inputs cannot produce a completed
session; existing successful layouts maintain equal proof/export pixels; original
and final files remain available after injected write failures.

### Phase 2 — Crash recovery and capacity checks (R03, R07)

1. **Files:** `libs/sessions.py`, `libs/operator_session.py`,
   `photoboothapp.py`, `libs/operator_workspace.py`, `libs/operator_views.py`.
   - Action: enumerate active manifests at startup, reconcile registered captures
     with actual files, identify orphan/incomplete temp files, preserve original
     bytes, and classify resumable vs incomplete. Offer Resume / Finalize /
     Keep archived (abandon remains explicit). Resume restores frozen layout,
     source selections and serial without issuing duplicate native captures.
   - Dependency: Phase 1; risk High.
   - Tests: `test/test_sessions.py`, `test/test_operator_session.py`,
     `test/test_session_lifecycle_kivy.py`, `test/test_release_acceptance.py`.
     Inject abrupt termination after physical save, before/after manifest commit,
     during render/export and before complete. Relaunch against disposable data.
2. **Files:** `photoboothapp.py`, `libs/photo_exports.py`, `libs/delivery.py`.
   - Action: compute capacity checks for actual destinations (original/working,
     exports, temporary staging and optional mirror), before starting, each
     capture and save. Reserve realistic worst-case bytes; handle concurrent
     out-of-space/permission failure despite preflight. Stop new captures and
     retain originals with an actionable retry path.
   - Dependency: Phase 1; risk Medium.
   - Tests: `test/test_photo_exports.py`, `test/test_operator_capture.py`,
     `test/test_shutdown.py`; simulate separate volumes, write failures and
     successful retry without duplicated outputs.

**Gate:** Restart a disposable booth at each interruption boundary; recover all
valid originals, never falsely mark missing captures complete, no new session
overwrites a prior one. Low-disk diagnostics identify the affected destination.

### Phase 3 — Camera ownership and capture timeouts (R04, R05, R11)

1. **Files:** `photoboothapp.py`, `libs/device_utils.py`,
   `libs/camera_setup.py`.
   - Action: centralize native device release/rebuild under one reconnect lock.
     Stop/reject rebuild when release returns restart-required, and expose a
     clear recovery state. Preserve device identity and do not steal a handle.
   - Dependency: baseline/Phase 1; risk High.
   - Tests: `test/test_camera_lifecycle.py`, `test/test_camera_setup.py`,
     `test/test_camera_selection.py`; fake failed native close in each path.
2. **Files:** `libs/operator_capture.py`, `photoboothapp.py`.
   - Action: track in-flight capture generation/serial; timeout is unresolved
     until the native worker settles or can be safely isolated. Disable Capture
     Next, auto resume and retake while pending. Reconcile a late successful
     capture exactly once before computing next source; record outcome without
     losing original.
   - Dependency: step 1; risk High.
   - Tests: `test/test_operator_capture.py`, `test/test_operator_save_async.py`;
     fake clock reproduces delayed first capture during attempted second capture.
3. **Files:** `config.ini`, `libs/config.py`, `libs/device_utils.py`,
   `libs/camera_setup_ui.py`, `docs/CAMERA.md`.
   - Action: prefer user-approved, explicit PTP claim recovery and a bounded
     attempt; default to non-destructive behavior and document what happens to
     other macOS camera services. Keep diagnostics and correct contradictory docs.
   - Dependency: step 1; risk Medium.
   - Tests: `test/test_camera_lifecycle.py`, `test/test_camera_setup.py` and
     the physical acceptance matrix; no real process termination in unit tests.

**Gate:** One native owner, no unintended duplicate source capture, manual and
automatic modes both survive unplug/replug, and a failed native close never opens
a second camera. Physical acceptance using known-good SD and tether cable.

### Phase 4 — Share privacy, delivery status and admin lifecycle (R02, R08, R09, R10)

1. **Files:** `photoboothapp.py`, `libs/operator_session.py`,
   `libs/delivery.py`, `libs/guest_access.py`.
   - Action: derive policy from frozen session/event snapshot at finalization;
     gate all QR, sync/mirror, local route and external upload side effects.
     Disabled sharing must neither publish nor queue nor expose links. Keep
     already completed local photos; explicitly surface policy for existing
     links or queued jobs affected by later revocation.
   - Dependency: Phase 1; risk High.
   - Tests: `test/test_operator_sharing.py`, `test/test_framedays_pipeline.py`,
     `test/test_guest_web.py`; event disabled, mode changed mid-capture, ID
     mismatch and no unauthorized outbox item.
2. **Files:** `libs/delivery.py`, `photoboothapp.py`,
   `libs/operator_sharing.py`, `libs/operator_views.py`.
   - Action: persist per-session delivery state pending/uploaded/failed/uncertain,
     distinguish local session QR from explicit event-wide FrameDays gallery,
     expose retry, actual readiness and correct scope. A static gallery URL
     is not proof the selected file exists. Never retry ambiguous delivery blindly.
   - Dependency: step 1; risk High.
   - Tests: `test/test_delivery_outbox.py`, `test/test_framedays_pipeline.py`,
     `test/test_operator_sharing.py`; offline, enqueue/mirror failure, restart,
     delayed upload, successful state transition; only framed copy sent.
3. **Files:** `libs/web_server.py`, `libs/config.py`, `docs/MACOS.md`.
   - Action: invalidate authenticated sessions when admin settings change
     (server-held generation or signing-key rotation), honor disabled admin for
     all clients, document LAN-only use and authenticated HTTPS hosting if
     actually needed; do not expose the dev HTTP service to the internet.
   - Dependencies: step 1; risk High.
   - Tests: `test/test_web_security.py`, `test/test_guest_web.py`; independent
     Flask test clients, password rotation, disabled admin and guest isolation.
4. **Files:** `libs/web_server.py`, web templates, `libs/sessions.py`,
   `libs/guest_access.py`.
   - Action: immediately make legacy Delete All truthful (rename or disable
     modern deletion until supported). If event-aware deletion is needed,
     implement explicitly scoped operator confirmation, inventory dry-run,
     guest token revocation, reversible archive/trash and an accurate report
     of local versus external copies. Never silently delete originals or
     pretend remote copies were removed.
   - Dependencies: steps 1–3; risk High (destructive if incorrect).
   - Tests: `test/test_web_security.py`, `test/test_sessions.py`,
     `test/test_guest_web.py`; use synthetic trash only.

**Gate:** No external photo copy or guest token when sharing disabled; every
photo-ready message matches actual delivery state; admin rotation invalidates
existing independent clients; deletion labels and scope are accurate.

### Phase 5 — Performance budgets and maintainability (R12, R13)

1. **Files:** `libs/layout_document.py`, `libs/layer_renderer.py`,
   `libs/editor_live_preview.py`, `libs/layout_editor_model.py`.
   - Action: benchmark supported full-resolution layouts and realistic 3–6 shot
     events; record peak RSS/time. Bound decoded image dimensions/pixels, aggregate
     asset memory, transformed tile sizes and output page pixels; choose explicit
     preview vs export budgets and fail visibly before excessive allocation.
     Preserve full-quality exports within supported limits.
   - Dependency: Phase 1; risk Medium.
   - Tests: `test/test_layout_validation_limits.py`, `test/test_layer_renderer.py`,
     `test/test_editor_live_preview.py`, `test/test_audit_optimizations.py`.
     Large compressed input, extreme geometry and coalesced preview jobs.
2. **Files:** `photoboothapp.py`, `libs/operator_capture.py`,
   `libs/operator_session.py`, `libs/desktop_check.py`.
   - Action: extract only proven seam(s) from orchestration (capture persistence,
     recovery and delivery contracts) when regression coverage is stable.
     No generic abstraction or UI rewrite merely to reduce line count. Keep
     domain headless and adapters thin; reduce circular UI imports to allow
     reliable headless collection.
   - Dependencies: Phases 1–4; risk Medium.
   - Tests: existing core 503 selected tests plus complete suite on GUI-capable
     Mac; record comparable baseline and any regressions.
3. **Files:** `pytest.ini`, `test/conftest.py`, new CI workflow and
   `docs/PACKAGING.md` / `docs/RELEASE.md`.
   - Action: explicit headless, GUI and physical-hardware test markers; CI on
     supported macOS/Python matrix and no live data by default. Build/sign
     verified package, keep version/build identifier, smoke-test clean install
     and upgrade without overwriting writable library.
   - Dependency: phases 1–4; risk Medium.
   - Tests: package checks, mock camera E2E, then separately approved actual
     Sony capture/flash/print/delivery checks; no false pass for skipped tests.

**Gate:** Document measured capture-to-ready and memory budget, validate the
supported layouts, and produce a reproducible build/QA record.

## 5. Release acceptance checklist

- [x] 503 known passing selected tests still pass, additional regression tests pass.
- [x] Full suite and macOS Kivy UI integration run successfully; report skips.
- [ ] Physical A7C/ZV-E10 (where available) USB tether and approved camera modes:
  1-shot and 3-shot; automatic/manual; selective retake; unplug/replug; timeout;
  fallback, flash and USB power tested separately. Do not use suspect media.
- [ ] At least 100 synthetic sessions passed. Physical soak pending.
  Compare expected counts, originals, manifest selections and collage outputs.
- [ ] Corrupt capture, interrupted write, low disk, simulated restart, network
  loss, failed upload, retry, disabled sharing and admin logout tested. Forced process termination on physical hardware remains pending.
- [x] Local QR token bound to one session with TTL/revocation; public gallery
  behavior described separately; no unexpected network transmissions.
- [x] Frame editor preserves snapping, alignment, crop, history, old layouts,
  portability and equal preview/final composition for valid inputs.
- [x] Existing photos, manifests, frames and settings preserved through a disposable upgrade check.
- [ ] Private GitHub visibility verified; no generated data, guest photos,
  live credentials or private share tokens committed. Review old history,
  upstream attribution/license and bundled artwork/font terms before any public release.
- [x] Versioned build and release notes record exactly which commits/tests ran.
- [x] Graphify refreshed after source changes and relevant relationships verified.

## 6. Remaining gates

Follow the [production checklist](../PRODUCTION-CHECKLIST.md) on the intended
camera and venue network. Verify credentials, distribution signing and actual
provider access before deployment. Keep the current branch separate from main.
