# Frame import UX implementation plan

> Execute in existing isolated macos-photobooth worktree using the debugging, TDD and verification workflows.

Goal: an operator can drop a frame image from Finder or choose Import frame, then add and position photo areas without understanding layer jargon.

Scope derives from the user's reported failed file drop and confusing native editor. Preserve native Kivy, current artwork/photos/events, Sony backend, automatic/manual capture and existing renderer. No visual redesign, sharing expansion or new dependencies.

- [x] Add model regressions for frame import: image dimensions, opaque background / transparent overlay, photo-source preservation, same-size replacement, single Undo, invalid input atomicity, original bytes unchanged.
- [x] Implement one atomic model command. Lock full-page artwork; resize page and scale existing geometry consistently. Replace an existing locked full-page image rather than stacking repeated imports. Embed original bytes.
- [x] Connect real Window.on_drop_file, including bytes/Unicode paths. Editor imports directly; idle operator workspace routes to editor through the existing session guard. Other editor states remain protected. Bind once at app build; unbind at app shutdown.
- [x] Expose Import frame and Add photo area; show a concise next-step/drop hint. Clarify page size, slot geometry and layer names; keep existing additive-image capabilities reachable.
- [x] Independently reproduce actual photo drag through Window/EventLoop. Fix confirmed locked-artwork interception only; do not invent a cause for earlier CUA drag attempts.
- [ ] Test fresh model/widget/app flows, one independent review, full suite, clean1.3.3 package. Inspect the installed UI and real Finder file drop, preserve current user edits, atomically update Applications, leave app usable. No camera shutter needed for this import-focused patch.

Verification is bounded: one batched native inspection, fix found defects together, at most one confirmation pass. Distinguish OS drag delivery from programmatically dispatched file-drop tests.

Execution evidence: model tests observed RED before implementation; native file-drop tests observed RED before handler/actions. Real EventLoop drag proved isolated photo movement already worked; locked overlays were reproduced as intercepting it. Independent reviewer found two important issues (empty-layout locked-inspector save and unbounded file reads); both reproduced RED then fixed, 52 focused checks green. Full safe suite 1241 passed/75 skipped; native widget suite 88 passed. Build/installation/Finder delivery remain pending.

Native inspection ruling: repair unreadable chooser background and add Path/GO, preserving existing chooser and imports. Observed RED/GREEN for pasted path, missing file, missing home expansion and closed-field focus cleanup. Native quarter-window capture resolved by zoom; cause unconfirmed, no speculative source change. Finder CUA drag failed before gesture; report OS drop unverified.
