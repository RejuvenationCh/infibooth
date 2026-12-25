# macOS InfiBooth — Release 1 (Sony capture + guest sharing) implementation report

> Historical release record. See [Testing](TESTING.md) for the 24 December 2026
> candidate and [Production checklist](PRODUCTION-CHECKLIST.md) for physical gates.

Branch: `macos-photobooth`, implementation worktree `/Users/rejuvenation/py-photobooth-simple-macos`
Base: upstream `main` @ `43e696c` (original checkout untouched).
Product reference: LumaBooth for Windows (inspected read-only; no vendor code/assets copied).

This document is the honest status report for the first useful release on the user's Mac.
Automated tests, mock end-to-end flows, and the fresh-install check are evidence-backed below;
physical Sony capture, real phone download, real SMTP/WhatsApp/public hosting, and printing are
explicitly **not** claimed as verified.

## What Release 1 delivers

| Area | Delivered | Evidence status |
|---|---|---|
| Sony / tethered camera foundation | `python-gphoto2` compatibility facade (no ctypes/native-pointer code), explicit backend/model/port selection, one physical camera for **both** preview and capture, busy/missing-camera errors instead of silent webcam fallback, selection preserved through startup/reconnect/reset, generation-guarded capture lifecycle, exact camera bytes preserved as originals (registered in the session manifest), idle-preview unplug detected by health checks, close/release accounting that refuses a second owner when the native handle may still be stuck | **physical ZV-E10 verified 2026-10-30** (preview ~18.6 fps steady, 3008×2000 camera JPEG stills, full in-app strip session, LAN guest page/photo/download HTTP 200); see `docs/reviews/hardware-zve10.md` |
| Webcam / UVC | explicit OpenCV/AVFoundation backend + index, `CAP_AVFOUNDATION`, negotiated size/FPS read back, indices > 2 | mock tests; real Camera permission/live webcam unverified |
| Events | versioned atomic JSON event store, create/duplicate/activate, frozen per-guest snapshot, per-event layout whitelist, branding (title/subtitle/accent), first-run default event from booth settings, operator CRUD in `/admin/events` | automated tests + real Flask integration |
| Sessions / originals | isolated per-guest session directories, `originals/`, `working/`, `outputs/`, immutable event snapshot, late/stale results rejected, legacy `DCIM/save` timestamps still readable, same-second sessions collision-free (UUIDs) | automated + mock end-to-end (originals byte-identical after render/save) |
| Layouts | existing JSON layout engine retained: full-page 1200×1800 and 2×6 strip 1800×600 rendered on this Mac; guest chooses among event-enabled layouts | real renderer smoke + mock end-to-end |
| Filters / print / USB / gallery / stats | existing features preserved (filters optional, CUPS printing optional/disabled by default, USB export unchanged, legacy gallery/stats/admin retained) | existing + safe suite; real printer/USB unverified |
| Guest review/share screen (Kivy) | review screen with print/share/done, session-scoped QR popup showing the exact guest URL, explicit LOCAL NETWORK vs PUBLIC LINK label, copy-link, honest "not configured" state | unit + QR decode tests; visual screen check via manual/stress harness (see limitations) |
| Session QR download | opaque token per session, configurable TTL, revocation, real Flask `GET /s/<token>`, `/photo`, `/download` serving only that session's rendered output; unknown/expired/revoked → 404/410 | real-store end-to-end test through the production Flask app |
| Public links | `[Sharing] BASE_URL` absolute http(s) public base (reverse proxy/tunnel configured by operator) → QR/link classified **public**; absent → LAN link classified **local**; never fakes availability | unit + integration tests; off-venue reachability unverified (no hosting configured) |
| Guest-initiated WhatsApp | `wa.me` handoff built only when a validated base URL exists; labelled as handoff, never as delivery | mocked tests; no real provider involved |
| Email delivery | durable JSON outbox, idempotent enqueue, bounded retry/backoff, restart recovery (`attempting` → `uncertain`, no blind resend), SMTP adapter with password from env var, admin job list + deliberate retry | mocked SMTP + restart tests; real SMTP send unverified/unconfigured |
| Operator tools | `/admin/events` event management, live sharing-status panel (local-network vs configured public link, WhatsApp/email availability), delivery job list (`GET /api/delivery/jobs`) with deliberately-triggered retry for failed/uncertain jobs, legacy gallery admin-gated by default, diagnostics screen shows camera backend/model | automated tests + Flask integration |
| macOS install/launch | `bash install.sh` Darwin dispatch, `install-macos.sh` (Python 3.12 venv, webcam-only base, optional `--with-camera`/`--with-print`/`--gphoto2-cli`), `run-photobooth.command`, docs | mocked-command tests + fresh temp-copy install evidence (see results); real window launch/permissions unverified |

## Explicitly NOT in Release 1 (tracked, not faked)

- GIF export / boomerang / video capture and editing, virtual attendant media, 360/slow-mo clips.
- AI background removal/segmentation, LUTs, glam effects, face-tracked props.
- Native macOS hotspot/captive portal (Pi hotspot mode retained only on Linux/Pi hardware).
- Packaged/signed `.app`, notarization, Intel/universal builds.
- Real printer setup/alignment, real USB export hardware, multiple-printer pooling.
- Cloud album/dashboard/multi-booth sync, remote control API/webhooks, payments, GoPro/360 hardware.
- SMS provider (contract kept configurable; not enabled).

## Quick start (this worktree)

```bash
cd "/Users/rejuvenation/py-photobooth-simple-macos"
bash install.sh                 # macOS dispatch -> install-macos.sh (project-local .venv)
bash run-photobooth.command     # launch the kiosk (opens the selected camera)
```

For tethering add `bash install.sh --with-camera` (installs the verified `gphoto2==2.6.4` wheel;
bundles libgphoto2 2.5.34 — no Homebrew lib needed). See `docs/MACOS.md` and `docs/CAMERA.md`.

Sony ZV-E10 (PC Remote route): Smartphone Connection Off, PC Remote On, USB PC Remote connection,
data-capable cable, JPEG (or JPEG+RAW) transfer target, close Sony Imaging Edge/Photos. USB
Streaming is a separate 720p UVC mode and is never substituted for full-resolution stills.

Camera selection is configured in `config.ini`:

```ini
[Camera]
BACKEND = auto          ; auto|gphoto2|opencv|picamera2
MODEL =                 ; e.g. Sony ZV-E10 (Control)
PORT =                  ; optional libgphoto2 port (blank follows the model on replug)
OPENCV_INDEX = -1       ; explicit AVFoundation index for webcam mode
```

`auto` uses one tethered gPhoto camera for preview+capture and only falls back to a webcam when
no tethered camera is present. An explicitly selected camera never silently falls back.

## Sharing / delivery configuration

```ini
[Sharing]
MODE = auto             ; auto|lan|hotspot (hotspot is legacy Pi-only on Linux)
PORT = 5000
BASE_URL =              ; absolute https://… public base when a tunnel/reverse proxy is configured
PUBLIC_GALLERY = False  ; legacy all-session gallery stays admin-only by default
TOKEN_TTL_HOURS = 24
WHATSAPP_ENABLED = True ; guest-initiated wa.me handoff only (no automatic send/receipt)
EMAIL_ENABLED = False   ; enable only with a real SMTP account below
SMTP_HOST =
SMTP_PORT = 587
SMTP_USER =
SMTP_PASSWORD_ENV = PHOTOBOOTH_SMTP_PASSWORD   ; export the password in the environment
EMAIL_FROM =
PUBLIC_UPLOAD_URL =     ; optional generic PUT upload endpoint (Bearer token env below)
PUBLIC_UPLOAD_TOKEN_ENV = PHOTOBOOTH_UPLOAD_TOKEN
```

Guest link flow: after a session is saved the booth creates an opaque token (TTL, revocable) and
shows `http(s)://<base>/s/<token>`. The phone page shows only that session's rendered photo,
download, email form and WhatsApp handoff. The link may be a LAN address (same Wi-Fi only) or a
configured public address; the UI labels which one it is. Email/WhatsApp/unconfigured public
upload are labelled "not configured" rather than pretending to work.

## Verification evidence (exact commands)

Environment: macOS 27.0.1 arm64 (Apple M5), Homebrew Python 3.12.14, project `.venv` with Kivy 2.3.1,
OpenCV 5.0.0, numpy 2.5.4, Flask 3.1.3, pytest 9.2.0, `gphoto2` 2.6.4 (bundled libgphoto2 2.5.34),
Pillow 13.0.0, psutil 7.2.2. No Sony ZV-E10 attached during this work.

```text
.venv/bin/python -m pytest            → 1092 passed, 2 skipped (safe suite; browser pytest module is env-gated)
.venv/bin/python tools/camera_check.py --backend gphoto2
    → python-gphoto2 available, libgphoto2 2.5.34, "camera: none detected", exit 0 (no shutter)
bash -n install.sh bootstrap.sh install-macos.sh run-photobooth.command   → OK
bash install.sh --help (Darwin dispatch)  → macOS installer help, exit 0
.venv/bin/python test/test_countdown_stress.py --iterations …            → see limitations
Renderer smoke: templates/ fullpage.json -> 1200×1800, strip.json -> 1800×600, both written as JPEG
Mock end-to-end (test/test_release_acceptance.py):
    fake camera still bytes → session originals (hash-identical) → real layout render →
    save → guest token → real Flask /s/<token> photo+download → revoked token 404/410 →
    email job queued and reloaded after outbox restart
```

Test suites added: camera adapter/settings/selection/lifecycle/tool, events/sessions, sharing/
guest access/delivery outbox, guest web/event API/web security (112 web tests incl. token scoping,
cross-session denial, admin gating, path-leak checks), app integration, release acceptance, config
extensions, installer. Deliberate manual screen-flow check:
`test/test_countdown_stress.py --iterations 50` → "ok 50", exit 0 (mock GL; negative control
`--iterations 8 --deadline 0.02` exits 1 with mismatch output, proving the harness still bites). Legacy hardware scripts stay excluded from collection
(`pytest.ini` + `test/conftest.py`): `test_camera_cv2.py`, `test_camera_gphoto2.py`,
`test_camera_pi2.py`, `test_gphoto2.py`, `test_ringled.py`, `test_collage_strip.py`,
`test_countdown_stress.py`.

## Architecture / changed files (summary)

- Camera: `libs/gphoto2.py` (rewritten facade), `libs/camera_settings.py`, `libs/device_utils.py`,
  `tools/camera_check.py`, `docs/CAMERA.md`.
- Data: `libs/events.py`, `libs/sessions.py`, `docs/contracts/booth-api.yaml`.
- Sharing/delivery: `libs/sharing.py`, `libs/guest_access.py`, `libs/delivery.py`.
- Web: `libs/web_server.py` (guest share pages, operator event API/UI, admin gating), `web/guest/`,
  `web/admin/events.html`.
- Kiosk integration: `photoboothapp.py` (event/session lifecycle, originals, camera settings
  passthrough, Flask/delivery wiring), `libs/screens.py` (event branding, event layout whitelist,
  session start/retake, session-scoped QR popup), `libs/config.py` + `config.ini` (new sections),
  `translations/{en,fr}.json`.
- Platform: `install.sh`, `bootstrap.sh`, `install-macos.sh`, `run-photobooth.command`,
  `requirements-{dev,camera,print}.txt`, `pytest.ini`, `test/conftest.py`, `docs/MACOS.md`,
  README/INSTALLATION macOS sections.
- Storage: `DCIM/events/<event>/event.json`, `…/sessions/<session>/{session.json,originals,
  working,outputs}`; legacy `DCIM/save/<timestamp>/` retained for gallery/USB compatibility.

## Layout/frame customization + launchable macOS `.app` (current stage)

Users can now customize layouts and output, and run a self-contained local app:

- **Artwork/layers:** import PNG/JPEG background and foreground artwork into a layout; imported
  images are embedded as data URIs so moving the source files cannot break the saved layout;
  transparent PNG foreground frames are alpha-composited over the photos.
- **Photo slots:** add/position/resize frames, assign each frame a capture number, reuse one
  capture in several frames, and adjust crop X/Y + zoom per frame. Custom page size
  (100–10000 px, portrait/landscape), duplicate flags and print params are preserved.
- **Persistence/selection:** save/reopen, duplicate and delete layouts in the existing browser
  editor (minimal controls added; no visual redesign); the booth lists the event's enabled layouts.
  A server-rendered preview uses the real renderer so editing matches the final output.
- **Capture correctness:** captures stay full-frame (never pre-cropped to the first slot's aspect);
  6 slots using 3 unique captures triggers exactly 3 captures; every slot renders its own
  source/crop at the configured page resolution; session originals remain untouched raw camera
  JPEGs. Legacy templates and old saved sessions render pixel-identically (verified vs the
  pre-v2 algorithm: strip 1800×600 and fullpage 1800×1200, max diff 0).
- **Launchable app:** `packaging/build_app.sh` produces an unsigned arm64 `InfiBooth.app`
  (~219 MB) bundling Python, Kivy, OpenCV, Flask and gphoto2 (incl. libgphoto2/libusb dylibs and
  21 camlibs). It runs outside the checkout with no Homebrew Python or dev `.venv`; writable
  `config.ini`, `templates/`, `logs/` and `DCIM/` seed into
  `~/Library/Application Support/PhotoBooth` (`PHOTOBOOTH_DATA_ROOT` overrides). A headless
  `--self-test` verifies frozen resource/data paths and a synthetic v2 render.

**Verified for this stage:** 688 automated tests; 71 layout v2/legacy tests; capture-flow
integration (3 full-frame captures for 6 slots/3 sources, originals hash-unchanged); manual v2
render with the three real Sony ZV-E10 session originals (6 slots/3 sources, background +
transparent foreground, repeated sources with different crops, correct 600×1800 page); legacy
pixel-equality check; packaged-app self-test from `/tmp` (frozen:true, `ok:true`, default and
fresh data roots); normal launch from `/tmp` reaching the Kivy main loop + web server with
**zero** open files from the checkout and a clean SIGTERM shutdown. No camera was attached during
the packaging run: the app reported the selected Sony as absent and did not fall back to the webcam.

**Deferred / caveats (not claimed):** layout authoring still uses the existing browser editor
(a Kivy-native slot editor would be a substantial new screen and was deliberately deferred);
interactive editor/browser QA and the packaged app with a real camera attached, Finder
double-click/TCC permission prompts, signing/notarization, and sharing/AI/video/visual redesign
remain pending. On macOS, Apple's `ptpcamerad`/Image Capture can claim the camera before
tethering; quit those apps and run `killall PTPCamera ptpcamerad` (sudo if needed), then reconnect
— the booth never kills camera processes automatically.

## Layered canvas editor + desktop event setup (current milestone)

Building on the audited editor, InfiBooth now has a layered in-app canvas and fully native desktop
event setup:

- Layered v3 documents: independent photo/image/text layers with name, lock, visibility, opacity,
  rotation, aspect-locked resizing, direct crop drag/zoom, layer order/multi-selection, alignment,
  distribution, edge/grid snapping, keyboard shortcuts, bounded preview workers, dirty-vs-saved
  tracking, recovery drafts and legacy-file backups. Embedded artwork survives external file moves.
- Legacy v1/v2 layouts open in memory and render pixel-identically; the browser editor now lists v3
  layouts read-only and cannot overwrite/delete/duplicate them.
- Native event setup: create/duplicate/rename/activate events; assign layouts with readiness markers
  and EDIT LAYOUT; first/subsequent countdowns, confirm/review timeouts, filters and branding;
  preflight (layout validity/visible photos/artwork/fonts/camera/storage); launch blocked by camera
  absence, authoring unaffected; active-session edits blocked so the frozen snapshot never changes.
- Runtime consumes the frozen session snapshot (per-shot countdown including zero = one immediate
  capture; confirm/review timeouts); layout reloads are queued until a session ends; empty/hidden-only
  layouts cannot start capture.
- Evidence: real-widget `--editor-check` (22/22) and `--desktop-check` (12/12, incl. end-to-end
  event→layout→activation→rendered output == editor preview); full suite 1092 passed, 2 skipped;
  packaged verification in `docs/reviews/editor-event-milestone.md`.

## In-app desktop layout editor (current milestone)

Layout authoring no longer requires a browser/localhost page/webview. The existing Kivy app now has
an `EDIT LAYOUT` operator screen (reachable from the start screen, the diagnostics screen and the
camera-error screen) built on the same layout-v2 model and renderer:

- NEW / OPEN (in-app layout list) / DUPLICATE current layout; strip, full-page or custom page size.
- In-app PNG/JPEG file picker; artwork embedded as data URIs (PNG transparency preserved),
  background/foreground layers with a foreground visibility toggle.
- Add/select/drag/resize photo slots with visible handles; numeric X/Y/W/H, capture source
  (`Photo #`), per-slot crop X/Y/zoom, delete/duplicate slot, zoom-to-fit, undo/redo.
- Reused photos do not add captures (6 slots / 3 sources → 3 captures); preview uses sample photos
  through the real renderer and matches the final render exactly (verified `np.array_equal`).
- SAVE/SAVE AS/DUPLICATE/reopen and USE FOR EVENT (adds the layout to the active event); unsaved
  edits are preserved by Duplicate and originals/other layouts are not overwritten.

Verified in the real widget tree via `photoboothapp.py --editor-check <dir>`: 23/23 scripted GUI
checks passed (file import, drag, resize, numeric edits, repeated sources, crop/zoom, undo/redo,
save/reopen, duplicate, event assignment, preview/final parity). Verified again inside a rebuilt
`dist/InfiBooth.app` copied outside the checkout, with both a fresh data root and a copy of the
existing data root (existing originals/session manifests unchanged); camera absence did not block
editing. Details: `docs/reviews/desktop-editor.md`. The browser editor remains available but is no
longer required for layout authoring. Pointer automation uses synthetic Kivy touch events (no
physical mouse); the picker is the in-app Kivy file chooser, not native NSOpenPanel; interactive
preview is capped at 12 MP (final rendering still supports validated larger pages).

## Audit fixes and InfiBooth rename (current)

Five findings from the independent audit of `a54d907` were reproduced, fixed and regression-tested:

1. **Unbounded validation** — hostile capture `source` indices are rejected immediately; dense
   checks are O(slot count); limits added for slots (64), captures (64), embedded artwork (16 MiB),
   artwork references (4096 chars) and request size (~34.6 MB). Hostile input now fails in
   ~0.0000 s; `get_capture_count` is clamped.
2. **Template authorization** — template list/create/overwrite/delete/preview/duplicate require the
   existing admin session (401 JSON unauthenticated, 403 cross-origin); anonymous attempts leave
   files untouched.
3. **Editor source coherence** — add/delete/reassign compacts capture references to dense indices
   across all slots while preserving repeated-photo mappings; a new slot uses the next capture
   index, not the slot count.
4. **Duplicate keeps unsaved edits** — Duplicate now writes the current in-memory document
   (unsaved title/geometry/crop/artwork) to a new unique file; the original is untouched.
5. **Preview asset base** — relative background/foreground artwork resolves against the real
   template asset base; missing artwork is a visible 400 error instead of a blank preview.

Real browser evidence: Playwright + installed Google Chrome (headless) drove the production
admin editor against a disposable loopback server — `tools/browser_editor_check.py` → **6/6
checks passed** (anonymous API rejection, delete/add source coherence, repeated references,
duplicate of unsaved edits, preview pixels equal to the saved template's render).

The visible product is now **InfiBooth** (window/start label, web titles, docs, packaging:
`dist/InfiBooth.app`, CFBundleName/DisplayName/executable). Deliberately preserved: repository and
module names, `PHOTOBOOTH_DATA_ROOT`, `~/Library/Application Support/PhotoBooth`, bundle identifier
`local.photobooth.app`, legacy Pi hotspot SSID, and all existing data. No migration was required:
the packaged self-test found an existing data copy's events/sessions/templates with originals and
manifests unchanged. Full evidence: `docs/reviews/audit-fixes-a54d907.md`.

Remaining gaps: Kivy-native layout authoring is still deferred (browser editor is the authoring
tool; normal booth capture/review needs no browser); browser coverage is the audit flows only (not
full drag/resize/import acceptance); preview shows base web output without print tiling;
Playwright is a dev-only optional dependency; no camera-attached packaged run, Finder/TCC prompt
observation, printing or signing/notarization was performed in this stage.

## Independent review and acceptance results

- **Camera/lifetime review** (camera owner, read-only over the integration diff) found and we fixed:
  startup camera failure crashed before the maintenance screen (H1), originals were not registered
  in the session manifest (M1), reset/reconnect could construct a second camera owner after a failed
  close (M2), idle-preview unplug was not detected by diagnostics (M3), plus low-severity fixes:
  operator-visible invalid camera config, guarded shutdown close, save-destination provenance,
  detected port recording, and double-activation guard. Review also verified selection propagation,
  single camera ownership, retake/serial original safety and Linux/Pi legacy paths.
- **Real fresh-install acceptance** (isolated copy of the committed tree, actual PyPI install):
  PASS — `bash install.sh` exit 0 (~16 s), fresh `.venv` Python 3.12.14, clean imports and
  `pip check`, second run reuses the venv and preserves `config.ini` + photos byte-identically.
  Evidence: `docs/reviews/install-acceptance.md`; doc inaccuracies found by that check were fixed.
- **Test suite** grew from 19 baseline tests (unsafe legacy collection) to 736 automated tests with
  no hardware/network/provider side effects.

## Security / privacy notes

- Guest URLs use opaque per-session tokens with TTL/revocation; guest routes never accept paths,
  never enumerate sessions and never reach admin. Legacy gallery/image/download routes require
  admin login by default (`PUBLIC_GALLERY=False`).
- One physical camera at a time; no automatic process killing, no macOS privacy changes, no
  camera-card deletion, no system-level installs (no sudo/apt-get on macOS).
- SMTP password/upload bearer token are read from environment variables at send time and are
  never written to event/session JSON or logs. Provider secrets should be protected by the
  operator's environment (Keychain-based storage remains a follow-up).
- Original captured bytes are preserved separately from cropped/filtered/rendered outputs.

## Known limitations / remaining checks

1. **Physical Sony ZV-E10** — not attached during implementation: preview/still identity, real
   dimensions, JPEG-not-video-frame proof, unplug/replug recovery, Camera permission all pending.
2. **Real phone download** — LAN QR must be scanned by a phone on the same network; not performed.
   Off-venue public link requires a configured `BASE_URL` (tunnel/reverse proxy) and is unverified.
3. **Email/WhatsApp/public upload** — adapters are implemented and mock-tested; no real provider is
   configured. Email needs SMTP account + env password + `EMAIL_ENABLED=True`.
4. **Printing** — unchanged optional CUPS path; no Mac printer tested; `pycups` has no macOS wheel
   (source build needs Xcode CLT/CUPS headers).
5. **Kivy window launch / permissions** — not launched during this work to avoid opening the Mac
   camera; `run-photobooth.command` is mock-tested for paths/exit behavior, real launch pending.
6. **Legacy countdown stress harness** — was already broken at the base commit (stale FakeApp).
   It was brought up to the current screen/app interface without touching production code and now
   passes 50/50 mock-GL iterations (exit 0) with a negative control that proves it still fails
   loudly; it stays a deliberate manual script excluded from automated collection.
7. **Packaging** — no signed `.app`, no Intel build, no notarization.
8. **macOS native hotspot** — not implemented; hotspot mode remains the legacy Pi payload.
9. **Guest/operator web pages** — verified with the Flask test client and static analysis, not in a
   real browser; guest/admin pages are English-only and the event branding logo is not rendered on
   the guest page (title/subtitle/accent only).
