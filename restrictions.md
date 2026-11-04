# InfiBooth 2.0 — Implementation Restrictions & Safety Rails

> **Read this before editing any code.** The overhaul is a UI/UX project. Preserving real, working photobooth behavior is mandatory.
> Companion: [`design.md`](./design.md).

## 1. Hard prohibitions — MUST NOT

1. **Do not rewrite or replace the camera subsystem** (`gphoto2`, supported Sony control flow, USB/PTP, live view, capture commands, model/port matching) as part of a UI redesign.
2. **Do not auto-switch camera sources or fall back to the built-in webcam** when a configured tethered camera is absent. Respect the current one-source policy unless the owner explicitly changes it.
3. **Do not change camera permissions, OS entitlements, system-level setup, or device polling behavior** for styling purposes.
4. **Do not change the semantics of session lifecycle**: photo count, countdowns, retakes, cancellation, abandonment, completion, sequencing, or finalization.
5. **Do not change stored data schemas/formats** solely for presentation (events, frame/layout JSON, frozen session layouts, captures, metadata, output paths, filenames, share tokens, or settings/config).
6. **Do not alter the collage rendering algorithm**, scaling/cropping behavior, photo placement, compositing order, output dimensions, or encoding quality as part of the UI work.
7. **Do not overwrite, delete, migrate, regenerate, or modify historical session originals or collage outputs.** The current Sessions view is read-only.
8. **Do not silently reactivate expired links, generate new guest links, or introduce cloud sharing**, unless such functionality already exists and is explicitly being used.
9. **Do not remove existing functioning features**, controls, settings, or shortcuts without providing a discoverable equivalent.
10. **Do not add fake controls, fake status badges, simulated feeds, fake thumbnails, demo-only buttons, or pretend-success notifications** to production screens.
11. **Do not install a new framework, UI kit, icon library, or other large dependency without approval**. Reuse the existing stack and assets first.
12. **Do not rename/move broad project folders, refactor unrelated modules, or rewrite the app from scratch.** Make reversible, reviewable edits.
13. **Do not copy Adobe/Capture One/Linear brand elements or proprietary UI artwork.** Use them as UX references only.
14. **Do not redesign macOS titlebar/menu behavior in a way that duplicates window controls** or blocks drag/resize/native keyboard actions.
15. **Do not claim a test passed without executing it**. If hardware isn't available, mark camera integration as unverified and still test disconnected-state UI.

## 2. What MUST be preserved

- Exact current supported events, IDs, names, settings, assignments, and saved state.
- Frame editor capabilities: layer selection, add/delete/duplicate, geometry, crop, source selection, embedded artwork, preview/final rendering, undo/redo, save/reopen (as supported in the actual code).
- The existing capture source and camera connection lifecycle, including honest unavailable/error behavior.
- Capture session count, per-take progress, retake/finish/cancel semantics and real saved outputs.
- Sessions archive status/history, chronological metadata, source captures, frozen layout references, output filenames, expired link state, and read-only policy.
- Offline usability: event configuration, frame editing, session browsing must not require a live camera if they did not before.
- Existing macOS menu/window behavior, valid shortcuts, filesystem access, output locations, and user data.
- Validations, input units, timer values, and configuration default values. **Read the code; don't assume screenshot labels reveal the full schema.**

## 3. What MAY be changed

- Color tokens, font sizes/weights, spacing, padding, borders, shadows and component visual variants.
- Layout grids, panel arrangements, navigation visual hierarchy, toolbar composition and inspector grouping.
- Text labels/copy that improve clarity while preserving actual meaning.
- Non-destructive UI affordances such as collapsible diagnostics, tooltips, keyboard focus states, accessible labels, and honest loading/error/empty states.
- Safe, local presentational state such as panel collapse, selected tab, sort/filter state, zoom display, provided persistent domain data is not mutated.
- Performance improvements limited to rendering/display (e.g., lazy thumbnails) that do not change output or domain behavior.

## 4. Change-control process

For each phase:

1. Inspect relevant files before editing; identify state owner and action handlers.
2. Make a small plan naming files and existing public behaviors that must remain.
3. Implement one bounded UI slice; preserve existing event handlers and backend calls.
4. Run available tests and verify a manual behavior checklist.
5. Show changed files and screenshots; explicitly list incomplete or untested paths.
6. Do not start the next phase until the previous slice is functionally safe.

If code structure forces a non-UI modification, **explain why and isolate it**. Prefer adapters or prop wiring to domain rewrites. Existing tests that establish behavior are stronger evidence than visual resemblance.

## 5. Failure and error-state guardrails

- If a camera is unavailable, show unavailable. Do not synthesize preview or silently use another device.
- If a file is missing, show missing; do not overwrite or recreate it.
- If a share link expired, show expired; do not claim it is active.
- If a save fails, preserve dirty state and show failure; do not show “Saved.”
- If an event has an invalid/missing frame, surface the issue; do not silently discard the frame assignment.
- If an action cannot be supported by existing code, hide/defer it rather than shipping a dead control.

## 6. Out-of-scope unless separately approved

- New camera compatibility, protocol changes, auto-detection rewrites.
- New photo effects, rendering filters, image processing, export format changes.
- Database migration, cloud sync, payments, authentication, networking or share-link infrastructure changes.
- Permanent photo/session deletion or editing of read-only archives.
- Full-blown generalized Photoshop clone, plug-in engine, arbitrary dockable window framework.
- A separate Guest/Booth runtime or kiosk mode if it requires rewriting capture/state machinery. It can be scoped later as a UI presentation of existing behavior.

## 7. Minimal definition of done

- Existing functionality remains testable and reachable.
- Editor output matches the original renderer for the same layout and photos.
- Disconnected camera UI is accurate and does not prevent offline workflows.
- Events, settings, existing layouts, and sessions survive save/reopen.
- No fake UI actions and no data loss.
- Readability, focus states, main action hierarchy, and supported window sizes are visibly improved.
- Agent reports what it changed, tested, and did not test.

**Priority order for conflicts:** Data integrity > real hardware/capture correctness > existing workflow parity > accessibility/readability > visual polish > new features.
