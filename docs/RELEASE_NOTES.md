# InfiBooth release / installation notes

## 3.0.0: Native Swift 6 / SwiftUI macOS Studio App

- Rebuilt InfiBooth as a native macOS 14.0+ arm64 Swift 6 / SwiftUI application in `macos-swift/` (`InfiBoothCore` + `InfiBoothApp`, ~27 MB `.app` with bundled relocatable `gphoto2` runtime via `setup.sh` / `macos-swift/build_swift_app.sh` and DMG packager `macos-swift/build_dmg.sh`).
- Preserves the existing `~/Library/Application Support/PhotoBooth/` data root, `config.ini`, v3 layered `templates/*.json`, and `DCIM/events/` session archive.
- Adds startup Event Launcher with event-scoped frames, responsive centered navigation across `Capture`, `Frames`, `Events`, `Sessions`, `Sharing`, `Camera`, and `Settings`, unified single-row titlebar alignment with native drag and double-click-to-zoom.
- Implements persistent in-process `libgphoto2` USB DSLR live preview (~25 FPS) and fast full-resolution shutter capture (~1.4s verified on physical Sony A7C 24 MP stills), automatic macOS `PTPCamera` lock release, USB auto-reconnect, and explicit `AVFoundation` webcam / capture card mode without silent fallback.
- Adds offline Vision + CoreImage face-aware Beauty Filter (`Photo -> Beauty -> Color`) with per-event operator strength sliders, 6 color filters with visual swatches, Visitor Review Sheet, Google Motion Photo `.jpg` (`MVIMG_`) packing and inline `LIVE` playback, animated GIF export, and customizable audio cues.
- Adds multi-account Google Drive OAuth (`drive.file`), 1-click `Create Event Folder`, interactive folder browser, configurable Drive folder layouts, Watchlist auto-uploader, live printable Guest QR station, and `PRIVACY.md`.
- Verified with `swift test -Xswiftc -warnings-as-errors` (32/32 unit tests passing, 0 warnings), live Sony A7C E2E hardware test (`INFIBOOTH_HARDWARE_TEST=1`), `plutil -lint`, and strict `codesign --verify`. Local builds remain ad-hoc signed; Developer ID signing and notarization remain pending external credentials.

## 2.2.0: Studio Stone UI overhaul, customizable dockable workspace & Google Drive

- Replaced the legacy dark shell with four 60/30/10 studio palettes (Studio Stone default, Archival Print, Darkroom Olive, Smoked Graphite) plus custom accent picker in Customize.
- Added Premiere-style drag-to-swap and resizable dock panels across Capture, Sessions, and Camera, plus a Photoshop-style vector tool rail and floating frosted canvas HUD in Frames.
- Switched app typography to static Plus Jakarta Sans and removed condensed fonts.
- Added direct Google Drive v3 REST delivery, instant paginated Sessions loading, plain-English camera backend guidance, and removed the unused embedded Flask WebUI.

## 2026-12-24 local reliability candidate

InfiBooth 2.1.2 arm64, build `v2.0.1-14-g6ba2717`, source
`6ba27176fe7130734cdce9ceec5d09fd265e0bc3`. The combined automated,
Kivy, browser and package suite passed 1,518 tests with one skip.
The mounted DMG self-test passed. Local ad-hoc signing verified.
Gatekeeper rejected the build. Developer ID signing, notarization and
physical acceptance remain pending. See [Testing](TESTING.md) and [Audit](AUDIT.md).

## 2.1.2: dropdown text layout

- Keep Capture divider rules one pixel high instead of painting over the full panels.
- Vertically center dropdown text with consistent inner spacing.
- Shared sizing and single-line shortening prevent Capture, Sessions, Camera
  and editor dropdowns from drawing text along their bottom edges.
- Regression checks inspect rendered text positions after resize and title changes.

## 2.1.1: direct frame editing

- Cached layer artwork follows move, resize and rotation gestures immediately;
  the original full-resolution renderer refreshes exact results after release.
- Fixed snapping drift by measuring movement from the gesture's initial bounds.
- Layer names and grips drag to reorder, with insertion feedback and one undo.
- Space + drag pans; Command + 0 fits, Command + 1 shows actual size,
  Command + +/- zooms. Text fields retain normal typing.
- Panned artwork stays clipped inside the workspace. Middle/right mouse clicks
  no longer create Kivy simulated-touch red dots.
- Saving, document formats, camera and export rendering stay unchanged.

## 2.1.0: operator studio overhaul

- Implements the approved graphite/periwinkle direction across Capture, Frames,
  Events, Sessions and Camera using the existing Python/Kivy runtime.
- Compact shared navigation and logical typography, dominant live preview,
  horizontal photo filmstrip and clearer session actions.
- Compact layer rows, larger artboard, contextual properties and discoverable
  document settings with existing file/recovery controls retained.
- Searchable Events with persistent sections and explicit save/use actions.
- Sessions contact sheet uses real saved outputs and remains read-only.
- Camera has a real selected-device preview and collapsible connection settings.
- Existing camera, capture, rendering, storage and loss-prevention systems remain.
  Physical Sony operation and Developer ID notarization are not claimed.

## 2.0.1 — consistent operator header

- One global operator header (brand, Capture/Frames/Events/Sessions/Camera,
  camera status, clock, Open photos) is now shared by every tab, including the
  Frame Editor and Events workspace.
- Removed per-tab BACK/breadcrumb chrome and the unexplained ACTIVE/IDLE event
  badges; editor save actions now live in its document bar.
- Improved Sessions inspector spacing and made the Camera page copy/support
  generic for every gPhoto2-detected Sony model, with a one-click "Use any Sony
  camera" action.
- No camera/session/renderer/persistence behavior changed. Physical Sony capture
  remains unverified because no camera is detected on this machine.

## 2.0.0 — InfiBooth Studio UI redesign

InfiBooth 2.0 replaces the operator interface with a dark, native macOS
creative-tool workspace. Capture is camera-first, the Frame Editor follows a
Photoshop-style tool rail/context bar/canvas/layers/properties structure,
Events is a project workspace, Sessions is a photographic read-only archive,
and Camera is a technician setup panel. Functional text is raised to a readable
minimum, with Montserrat and IBM Plex Mono bundled. All capture, camera,
session, rendering and persistence behavior is unchanged.

This release keeps the app windowed by default and is verified headlessly with
an isolated data root and a clearly labelled synthetic operator camera. Physical
Sony ZV-E10 capture was not repeated because the camera was not detected.

## 1.5.0 — operator workspace v2: proofing-table redesign (2026-11-04)

The operator workspace now uses the approved “proofing table” visual system:
warm paper surfaces, ink rules, Barlow Condensed / Barlow / IBM Plex Mono
typography, one chinagraph-red accent, and a black capture monitor. The Capture
screen leads with the live camera and puts the real framed-strip proof, take
filmstrip, session count, primary action, retake, error/notice copy and cancel
control in one operator rail. Overlays, save failures, camera loss and review
selection were rebuilt without changing the controller/state contract.

Frames, Events, Sessions and Camera are reskinned in the same language. The
frame editor keeps its three-pane structure and every existing control; Events
keeps its docket fields, layout assignment, preflight and launch path; Sessions
is a read-only contact sheet; Camera shows a truthful no-signal state and the
existing connection form. All operator labels and behaviours are preserved.

This release also bundles the OFL Barlow and IBM Plex Mono fonts and adds
screenshot-mode coverage for the installed app. Full test suite: 1263 passed,
98 skipped; widget-enabled suite: 1360 passed, 1 skipped. Physical Sony ZV-E10
verification was not repeated because the camera was not detected; screenshots
use a clearly labelled synthetic operator camera.

## 1.4.1 — frame selection memory + frame editor overflow repair (2026-11-01)

The Capture **Frame** selector now remembers the last frame chosen for each event
and restores it across Finish & next, leaving/re-entering the workspace and app
restarts. When an event has no remembered frame yet, it uses that event's first
assigned frame; if the event has no assigned layouts, it falls back to the first
available frame. Choices are stored per event in `[Operator] FRAME_<event id>`
and are ignored if that frame is no longer available.

The frame editor's remaining overflow/geometry defects are repaired at
1024×700 and 1280×800: the left pane is split into scrollable header / fixed
LAYERS section with a ≥200dp layer list / scrollable footer, so every layer and
control is reachable; the right inspector and status are fully scrollable; the
missing-glyph `▲/▼/≡` labels were replaced with readable `UP`, `DN`, `::`.
Long capture labels now truncate instead of overflowing.

## 1.4.0 — frame editor layer reorder + UX clarity (2026-10-31)

The Frames editor's layer list now reorders reliably in both directions:
drag the `≡` grip with clear dragged-row/drop-target/insertion-line feedback and
edge auto-scroll, or use the visible `▲ UP` / `▼ DN` buttons on every row. The
panel states "Top = front · drag ≡ or use ▲▼ to reorder", shows the live layer
count and a stronger selected-row highlight. Double-click a layer name to rename
it inline. The inspector empty state now tells you to select a layer on the canvas
or in Layers. Drag correctness was fixed at the root (the previous gap→document
mapping was inverted); all existing editor tools, Save/Save & use, undo,
flush/validation and shortcuts are preserved.

## 1.3.9 — visible camera connection status, no blurred preview borders (2026-10-31)

Evidence: `docs/reviews/operator-connection-visibility-1.3.9.md`.

Normal operator launches now connect the camera after the first UI frame instead of
blocking before the window appears. The Capture workspace and Camera page show
`Connecting to …` with an amber status line and preview message, then switch to
Connected/Unavailable; reconnects show the same live state. This makes the
automatic PTP/port recovery visible instead of looking frozen.

The decorative blurred fill on the left/right of the live preview is disabled by
default (`BLUR_CAMERA = False`), so the camera image is shown contained on the
panel background without blurred side bars. It can still be re-enabled in the
admin settings or config.

## 1.3.8 — automatic recovery from macOS PTP camera claims (2026-10-31)

Evidence: `docs/reviews/camera-ptp-claim-1.3.8.md`.

When macOS's `ptpcamerad` keeps the selected USB camera claimed after the booth
quits, a replug or a USB reset, InfiBooth now releases that claim, waits for the
camera to re-enumerate, and retries the configured model automatically instead of
showing a permanent "cannot connect" error. It only does this for an explicit
gPhoto2 selection whose open failed with claim/busy diagnostics; a different
camera or the built-in webcam is never substituted. The behaviour is on by
default and can be disabled with `[Camera] RECLAIM_PTP_DAEMON = False` if another
application must keep the camera.

## 1.3.7 — camera reconnects after USB re-enumeration (2026-10-31)

Evidence: `docs/reviews/camera-port-recovery-1.3.7.md`.

Saved camera `PORT` values are now treated as hints, not hard requirements. When
macOS re-enumerates the same USB camera under a new port after a replug, restart,
crash or PTP reset, InfiBooth resolves the configured `MODEL` against the detected
camera(s) instead of refusing to connect. If `MODEL` is blank it only tries the sole
detected tethered camera; it never substitutes a different camera or the built-in
webcam. The same model listed under several macOS USB aliases is tried until one
opens. Placeholder port values such as `0`, `auto`, `none`, `default` and `null`
are normalized to automatic matching, so a bad `PORT = 0` cannot block startup
again. Camera setup still lets you pin a port when needed.

## 1.3.6 — follow the camera's exposure (2026-10-31)

InfiBooth no longer chooses or overwrites shutter speed, aperture or ISO for the
preview or the still. Both now use the exposure currently configured on the camera,
so Auto/Manual and the values set on the body remain authoritative. The previous
`[DSLR_Liveview]` / `[DSLR_Capture]` overrides are retained only as an explicit
advanced opt-out: set `[Camera] FOLLOW_CAMERA_EXPOSURE = False` to apply them again;
existing config files without the option follow the camera by default. The admin
settings include the toggle. Focus-mode overrides remain independent. Physical ZV-E10 evidence:
`docs/reviews/camera-follow-exposure-1.3.6.md`.

## 1.3.5 — operator layout repair across all screens (2026-10-31)

Capture, Frames, Events, Sessions and Camera now use predictable desktop spacing
and typography. Switching operator pages replaces the previous panel; Sessions
and Camera no longer stack together. Live/review images are anchored inside the
preview, absent cameras have a centered placeholder, and a fixed-width session
column keeps actions aligned. Extra photo thumbnails scroll without pushing the
session header out of its panel. Navigation and secondary status are separate.

Frames tools wrap within their own pane; controls have consistent heights, long
names truncate visually, and confirmation/recovery text has readable contrast.
Events/Camera/Sessions use fixed text sizes rather than enlarging text with the
window. Long details/messages scroll, list rows fill their viewport, and hidden
Camera advanced fields no longer occupy empty space. Existing field values,
navigation guards, camera selection and photo-saving behavior remain intact.

Geometry checks cover1024x700 and1280x800 at densities1 and2. Native appearance
and final package evidence are recorded in docs/reviews/operator-layout-1.3.5.md.
Install by replacing InfiBooth.app; local ad-hoc signing remains distinct from
Developer ID signing/notarization, which are still pending.

## 1.3.4 — visible, separate photo folders (2026-10-31)

After **Finish & next**, normal Mac installs copy each event's photos into
`~/Pictures/InfiBooth/<event name and ID>/Framed photos/` and
`Camera originals/<date and session>/`. The originals folder includes every
downloaded camera take, including retakes, with bytes unchanged. These are the
camera files actually downloaded by the configured backend; no RAW conversion
or promise of additional camera formats is made.

**Open photos** in the operator header opens this library from Capture, Sessions
or Camera. Successful saving explicitly names both photo types. Export failure
keeps the session open for Retry save; existing exported files with different
contents are preserved and reported. The authoritative session library remains
in Application Support/PhotoBooth, with its existing originals/outputs structure.

`Storage.PHOTO_EXPORT_DIRECTORY` optionally chooses a different root. Development
and explicit PHOTOBOOTH_DATA_ROOT launches keep their default photo copies inside
that data root. Export publication uses atomic hard links on the destination
filesystem; the default Mac Pictures location supports this. Signing remains
ad-hoc; Developer ID/notarization are pending. Install by replacing InfiBooth.app.

The frame picker's background coordinates are corrected for its RelativeLayout;
the dark background now stays inside the chooser rather than obscuring its Path row.
Evidence and known limits: `docs/reviews/photo-folders-1.3.4.md`.

## 1.3.3 — frame import and authoring UX (2026-10-31)

Drop PNG/JPEG artwork from Finder into Frames, or use **Import frame...**.
The page adopts the image dimensions, existing photo areas scale with it, and
the original image is embedded unchanged. Opaque images go behind the photos;
images with transparency go above them. Artwork is locked so photo areas remain
draggable. Reimport replaces full-page locked artwork; Undo reverses the import.

The picker has readable file names, a pasteable file/folder Path field and inline errors.
**Add photo area**, a persistent next-step hint, and clearer position/size labels
make the editing sequence explicit. Decoration images remain available separately.
Locked artwork no longer blocks photo selection/dragging or saving a fresh layout.
Artwork reads are bounded before image decoding. Existing session navigation guards
still apply to drops from the operator workspace.

Install by replacing the existing InfiBooth.app in Applications. Library location,
bundle ID and camera configuration remain unchanged. Signing remains local ad-hoc;
Developer ID signing/notarization are pending. Camera capture is outside this patch.
Verification and its limits are recorded in `docs/reviews/frame-import-1.3.3.md`.

## 1.3.2 — physical-camera operator checks (2026-10-31)

Real Sony ZV-E10 testing of the packaged 1.3.1 app passed three-shot automatic
capture, one originals-preserving retake, three separately triggered manual shots,
both saves, session QR and byte-identical host-side download. Real mouse input
exposed button callbacks that scripted direct-method checks had missed.

- Edit frame, Retake and Cancel session accept Kivy button-release arguments.
  Existing session guards and confirmation flows still apply.
- Countdown retains the live preview and labels the upcoming photo correctly.
- Operator startup expands undersized windows and enforces the previously verified
  minimum 1024x700 size, preventing controls from overlapping the setup row.
- Frame preview and handles stay inside the centre editor pane. Canvas drawing and
  pointer coordinates now share a relative origin; overlay redraw preserves the
  graphics transform, so selection, drag, resize, zoom/pan and crop agree.

The supplied Halloween artwork was embedded unchanged in a 1080x1920 three-photo
test layout. It is RGB with opaque white windows: background placement works, but
preserving decorations over photos requires a transparent foreground export.
No camera exposure/settings, original artwork or camera-card files were altered.
Developer ID signing/notarization remain pending; local ad-hoc signature integrity
is distinct from Gatekeeper approval. Final build and physical acceptance evidence
are recorded in `docs/reviews/hardware-halloween-1.3.2.md` after verification.

## 1.3.1 — operator reliability fixes (2026-10-31)

Repairs the six findings from the independent 70f7838 audit without changing
framework, library location or layout compatibility:

- Navigation/quit protection follows the controller session across every workspace.
  In-flight capture cancellation settles before leaving; dirty documents offer
  Save & quit / Discard & quit / Cancel, including uncommitted field/name edits.
- Automatic capture resumes correctly after a failed shot; a final capture that
  completes as the camera disconnects remains reviewable/saveable offline.
- Finish/retry renders and saves on a worker. The Kivy clock publishes completion;
  pending saving remains responsive and guarded, with no premature session clear.
- Live camera preview stays upright when its texture is allocated, reused or resized.
- Existing session-specific sharing/QR is reachable from Sessions. Saved tokens
  are checked against the authoritative store, expiry/revocation and event/session
  ownership. Browsing does not create tokens or change manifests.
- Capture frame choices honor the event's enabled frames and preserve their real
  app indices through event changes/reloads. Typing and key repeat stay scoped.

The built app, DMG, ZIP, SHA256SUMS and build metadata are produced by the existing
scripts from the clean code commit; final acceptance and artifact identity are in
`docs/reviews/operator-reliability-1.3.1.md`. Signing remains local ad-hoc when real
Developer ID/notarization credentials are unavailable. Do not interpret codesign
integrity as Gatekeeper approval or as physical-camera acceptance.

Google Drive upload/QR sharing is a recorded future idea and is not implemented.
No printing/GIF/boomerang/video/AI/sharing-service expansion in this patch.

## 1.3.0 — operator workspace (built and locally verified 2026-10-31)

Version 1.3.0 is the approved operator-workspace release. `libs/version.py` is the
single source for version/build identity (`APP_VERSION = '1.3.0'`, build id from a
clean `git describe` or `PHOTOBOOTH_BUILD_ID`), imported by the running app and by
the packaging scripts, so the bundle plist, DMG/ZIP names, checksums and metadata
all follow the same value.

Scope of this release (approved handoff): one stable operator Capture workspace
(event/frame selectors, selected-camera preview, current photos, individual retake,
frame proof and a clear next action); automatic sequence (default) and manual
capture using the configured first/subsequent countdowns; a native three-pane frame
editor (layers / canvas / contextual properties) preserving all existing layered
editor capabilities; native Events, Sessions and Camera views; camera absence allows
authoring and saving completed sessions, and there is no webcam fallback. No
browser/webview; no sharing/video/GIF/AI/printing expansion.

Release artifacts (built from clean HEAD `45cc40b` —
`45cc40b02e3713ac645096095fcb3015f628539e`, the final idle-capture
button/frame-count fix plus refreshed screenshots; tree clean):

| File | Size | SHA-256 |
|---|---|---|
| `InfiBooth-1.3.0-arm64.dmg` | 107,436,752 bytes (102 MB) | `ac88990490a624df8c92e844703c3df5fac7015f448bd13af6f112bc7186db1e` |
| `InfiBooth-1.3.0-arm64.zip` | 97,729,967 bytes (93 MiB) | `dd36f0ffa9c15fcfc47e99d92fff11f7c77a0b776572fbbaf04623f9d8ac3f1e` |
| `InfiBooth.app` (built, not distributed directly) | 220 MB | bundle inside the DMG/ZIP |

Also in `dist/`: `InfiBooth-1.3.0-arm64-SHA256SUMS.txt`, stable `SHA256SUMS`,
versioned + generic `build-metadata.json`, `InfiBooth-1.3.0-arm64-signing.txt`.
`shasum -a 256 -c` passed for both archives.

Embedded provenance: `CFBundleShortVersionString`/`CFBundleVersion` = 1.3.0,
`InfiBoothBuildID` = 45cc40b, `CFBundleIdentifier` = local.photobooth.app, icon
`InfiBooth.icns`; metadata records build id 45cc40b, git commit
`45cc40b02e3713ac645096095fcb3015f628539e` (clean), Python 3.12.14 arm64,
PyInstaller 6.22.3 + hooks 2026.9, macOS 27.0.1 and the dependency versions.
The operator modules (`operator_workspace`, `operator_capture`, `operator_session`,
`operator_views`, `operator_check_mode`, `operator_screenshot_mode`,
`operator_preferences`) are bundled via the spec's explicit list plus
`libs/operator_*.py` auto-discovery; no prototype/test/reference/screenshot/private
user data is included (assets, web, translations, default templates/config.ini,
gphoto2 native data and build metadata only).

Packaged acceptance flags available from the built app (run with an isolated
`PHOTOBOOTH_DATA_ROOT`): `--operator-check DIR` (synthetic fake-camera full
workflow: auto/manual capture, retake with originals preserved, save-failure retry
offline, cancel; no physical camera or user data), `--operator-screenshot DIR`
(native 1280x800 and 1024x700 screenshots), plus the existing `--self-test`,
`--editor-check DIR` and `--desktop-check DIR`. Local packaging evidence:
`--operator-check` from a copy outside the checkout exited 0 with `"ok": true`
(3-capture auto session, retake with old originals unchanged, 600x1800 offline
save retry, manual session, cancel); this final build also enables
Start sequence/Capture-first in idle using the selected frame's real capture count
and ships refreshed operator-workspace screenshots and `--operator-screenshot` exited 0 with both
PNG sizes plus `operator-screenshots.json`. These synthetic runs are packaging
evidence, not the operator acceptance report.

Signing truth: ad-hoc local signature only (no Developer ID or notarization
credentials on this machine); `codesign --verify --deep --strict` passes,
`spctl --assess` is rejected (recorded honestly, not bypassed), notarization
pending. Gatekeeper untouched; external distribution remains pending credentials.

No physical Sony run was performed for this artifact (camera not detected); do not
read this package as hardware acceptance. `LSMinimumSystemVersion` remains 13.0
while the build host is macOS 27.0.1.

## 1.2.0 — previous release (built and locally verified 2026-10-30)

> **Status:** 1.2.0 release package built locally from build commit `c4d5078`
> (docs-only commit on top of the reliability-fix code HEAD `aa276d3`, parent `4c4f0a7`).
> The app is **ad-hoc signed for local integrity only**; Developer ID signing and
> notarization remain pending external credentials (see below). Artifact sizes and
> SHA-256 values are listed in this file. These 1.2.0 values are historical and are
> replaced by the 1.3.0 build at GO.

## What this package contains

| File | Purpose |
|---|---|
| `InfiBooth-1.2.0-arm64.dmg` | Disk image with `InfiBooth.app`, an `Applications` shortcut and a short Read Me. Apple Silicon (arm64) only. |
| `InfiBooth-1.2.0-arm64.zip` | Zipped `InfiBooth.app` for checksum verification/direct use. |
| `InfiBooth-1.2.0-arm64-SHA256SUMS.txt` | SHA-256 checksums for the DMG and ZIP. |
| `build-metadata.json` | Version, build ID, git commit, Python/PyInstaller/dependency versions and build time. |

## Artifacts built for this release (2026-10-30, build `c4d5078` / code `aa276d3`)

| File | Size | SHA-256 |
|---|---|---|
| `InfiBooth-1.2.0-arm64.dmg` | 107,363,270 bytes (102 MB) | `011ff494301d514c07f40fb58e1ed828650f64a287df70f3aa43888ed73e53bb` |
| `InfiBooth-1.2.0-arm64.zip` | 97,618,670 bytes (93 MiB) | `7ed9827180e2e9cf9bbf61fbe5c483477f601f450b658912925df9dbcf21c05f` |
| `InfiBooth.app` (built, not distributed directly) | 220 MB | bundle inside the DMG/ZIP |

Both files are listed in `dist/InfiBooth-1.2.0-arm64-SHA256SUMS.txt` (and the
stable `dist/SHA256SUMS`); `shasum -a 256 -c` passed for both.

Build metadata (`dist/build-metadata.json`, also embedded in the bundle): version
`1.2.0`, build ID `c4d5078`, git commit `c4d5078acaf01149fb593dd7eb21d06e6f840819`
(tree clean; docs-only commit on top of reliability-fix code HEAD `aa276d3`, parent `4c4f0a7`), Python 3.12.14 (arm64), PyInstaller 6.22.3 with hooks 2026.9,
macOS 27.0.1; dependencies Kivy 2.3.1, opencv-contrib-python 5.0.0.93, numpy 2.5.4,
Flask 3.1.3, gphoto2 2.6.4, Pillow 13.0.0, qrcode 8.2, psutil 7.2.2, lxml 6.1.3.
`Info.plist` carries `CFBundleShortVersionString`/`CFBundleVersion` = `1.2.0`,
`InfiBoothBuildID` = `c4d5078`, `CFBundleIconFile` = `InfiBooth.icns` (1024 px,
original artwork), `CFBundleIdentifier` = `local.photobooth.app`.

The app is self-contained: Python 3.12, Kivy, OpenCV, Flask, Pillow, qrcode,
psutil, lxml, the optional gphoto2/libgphoto2 camera stack and the read-only
resources (`assets/`, `web/`, `translations/`, default templates, default
`config.ini`) are inside the bundle. No Terminal, Homebrew, source checkout or
development virtual environment is needed to run it.

## Installation

1. Open `InfiBooth-1.2.0-arm64.dmg`.
2. Drag **InfiBooth** into the **Applications** folder (the DMG includes an
   Applications shortcut for exactly this).
3. Launch InfiBooth from Applications or Finder.

User data is kept in `~/Library/Application Support/PhotoBooth/` (config,
templates, logs, photos). It is preserved across app replacement/upgrades and is
never seeded over existing files; `PHOTOBOOTH_DATA_ROOT` can override the location
for tests or portable use. The product rename from the earlier working name does
not create a new empty library.

### Verify the download

```bash
shasum -a 256 -c InfiBooth-1.2.0-arm64-SHA256SUMS.txt
```

## Signing / notarization status (honest)

- **Developer ID:** not available on the build machine at packaging time
  (`security find-identity -v -p codesigning` shows only a local self-signed
  identity). The release build is therefore **ad-hoc signed for local integrity
  only** and the signature is verified with `codesign --verify --deep --strict`.
- **Notarization:** not performed — no notarytool keychain profile / Apple
  Developer credentials are configured. `packaging/sign_app.sh` can notarize and
  staple only when `PHOTOBOOTH_NOTARY_PROFILE` and a real Developer ID identity
  are supplied; it never fakes or bypasses this.
- **Gatekeeper:** remains enabled. `spctl --assess` is expected to reject an
  ad-hoc/non-notarized build, and that result is recorded rather than treated as
  success. Do not disable Gatekeeper, strip quarantine attributes or use
  `spctl --master-disable` to install this build; those are not valid installation
  steps. On another Mac this unsigned build may be blocked by Gatekeeper — that is
  the external notarization limitation reported to the project owner, not a
  packaging bug.
- A locally tested ad-hoc build is **not** proof of frictionless distribution to
  other Macs.

## Build traceability

`packaging/build_app.sh` reads the version from `libs/version.py` (single source)
and the build identity from `PHOTOBOOTH_BUILD_ID` or `git describe --always
--dirty`, writes `dist/build-metadata.json`, embeds a copy in the bundle, and
records `InfiBoothBuildID` in `Info.plist` together with:

- `CFBundleIdentifier`: `local.photobooth.app` (unchanged)
- executable/display name: `InfiBooth`
- `CFBundleShortVersionString` / `CFBundleVersion`: `1.2.0`

Build with `bash packaging/build_app.sh`, then `bash packaging/sign_app.sh`, then
`bash packaging/build_dmg.sh` (which mounts the DMG read-only, runs the packaged
app's headless self-test from the mounted image with a fresh data root, and writes
the checksums). Full build documentation: [PACKAGING.md](PACKAGING.md).

## Verification performed for this release

Pre-release verification (see [PACKAGING.md](PACKAGING.md) for commands):

- Automated: final safe suite **1138 passed, 11 skipped** (the 11 skips are
  environment-gated); packaging tests **23 passed**, including version/icon/DMG/
  checksum checks, resource allowlist and no-real-photo-hash checks against the
  built artifact.
- `bash packaging/build_app.sh` → exit 0: `dist/InfiBooth.app` 220 MB, executable
  `Mach-O 64-bit executable arm64`, plist version/build ID/icon verified above.
- This build includes the persistent instance-lock/shutdown-ownership reliability fix
  (`aa276d3`, held/flock lock through shutdown; deterministic regressions added). The
  packaged lock/shutdown/relaunch/crash acceptance is run by the Lead on this artifact;
  `PHOTOBOOTH_SHUTDOWN_HOLD_SECONDS` is an acceptance-only env hook, not a user setting.
- The bundle includes the `--live-session-check DIR` diagnostic (real physical Sony session:
  3 captures/originals, layered 600x1800 collage, saved session, camera release). The
  physical live-session run is executed by the Lead/camera workstream; it is not claimed
  by this packaging report.
- `bash packaging/sign_app.sh` → exit 0: ad-hoc signature because no Developer ID
  identity exists; `codesign --verify --deep --strict` = **pass**;
  `spctl --assess` = **rejected** (expected, recorded honestly); notarization
  pending. Status file: `dist/InfiBooth-1.2.0-arm64-signing.txt`.
- `bash packaging/build_dmg.sh` → exit 0: DMG mounted read-only with
  `InfiBooth.app`, `Applications -> /Applications` and `Read Me.txt` verified; the
  packaged app's `--self-test` **from the mounted read-only DMG** with a fresh
  `PHOTOBOOTH_DATA_ROOT` exited 0 with `frozen: true`,
  `resource_root = <mounted>/InfiBooth.app/Contents/Frameworks`, templates loaded,
  `render_shape: [900, 300, 3]`, `ok: true`; the mount rejected writes
  ("Read-only file system").
- Earlier packaged builds: windowed launch from outside the checkout seeded
  Application Support data, started the Kivy main loop and the Flask share server,
  and quit cleanly.

## Known limits / not verified

- Not notarized and not Developer ID signed; external distribution untested.
- Real Finder double-click/TCC permission prompts not exercised in this release
  verification; camera-attached capture was not re-run for this package.
- Apple Silicon arm64 only (no Intel/universal build).
- `LSMinimumSystemVersion` is declared as 13.0 but the build was produced and
  tested on macOS 27.0.1.
- Sharing-server expansions, printing, GIF/video/AI features remain out of scope
  for this milestone; optional printing and sharing are not launch dependencies.
- Physical printer, guest-phone and real-camera acceptance are reported separately
  by the project owner; nothing here claims those checks passed.
