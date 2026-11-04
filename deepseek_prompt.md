# DeepSeek implementation prompt — InfiBooth 2.0

Copy the message below into DeepSeek **after placing `design.md` and `restrictions.md` in the repository root** (or change paths accordingly).

---

You are the lead macOS desktop UI/UX engineer tasked with implementing a complete **InfiBooth 2.0 UI overhaul** in this existing repository.

**Mandatory source-of-truth documents:**
- `design.md` — complete visual, information architecture, and screen UX specification.
- `restrictions.md` — hard behavioral/data/hardware restrictions. Its prohibitions override aesthetic goals.

## Non-negotiable objective

Make InfiBooth feel like a cohesive, premium desktop creative-production tool:
- Frame Editor: Photoshop-style toolbar/canvas/layers/contextual properties.
- Capture: camera-first operator workstation with readable progress and real error states.
- Events: project launcher + structured event configuration workspace.
- Sessions: image-first, read-only photographic archive/browser.
- Camera: clear connection summary and collapsible technical diagnostics.
- Shared system: dark neutral theme, compact but legible typography, reusable components, active event context and camera status.

**Do not change camera behavior, rendering/output, session lifecycle, persistence/data schemas, or historical records.** Never fake camera state or add broken demo controls.

## Execution protocol

**First response (before modifying files):**
1. Read both markdown specs in full.
2. Explore the actual repository. Identify framework, screens, reusable UI components, state owners, camera path, render/save path, tests, and risks.
3. Produce a concise mapping from design requirements to actual source files.
4. State your implementation plan in ordered, bounded phases. Call out risky requirements and defer optional features.

**Then implement incrementally** in this order:
1. Design tokens, typography, shared components, app shell/navigation.
2. Frame Editor layout and existing operations wiring.
3. Capture layout and real connection/session states.
4. Events and Camera setup redesign.
5. Sessions archive and polish.
6. Optional Guest/Booth UI only if safe and explicitly agreed.

After each phase:
- List changed files and summarize changes.
- State exactly what you preserved.
- Run relevant existing tests/build checks and report the actual results.
- Capture/describe visual evidence (normal, empty, error/disconnected states where feasible).
- Verify existing workflows and ask for review **at phase boundaries if necessary**, not on every small stylistic decision.

## Design execution rules

- Use the repository's current UI framework/styling conventions and native macOS window behavior. Do not introduce a new framework or large dependency without approval.
- Build a shared design system; no arbitrary one-off page palettes.
- Use *real state and real data*; no hardcoded event counts, fake camera feed, static session mock data, or dead buttons.
- Prefer readable 13–14 px controls and 20–24 px headings; 12 px minimum practical functional text.
- Keep dark neutral surfaces, precise borders, restrained `#EF6448` primary accent, semantic success/warning/error colors.
- Preserve correct zoom/crop behavior and output pixel geometry.
- Do not confuse a visual restyle with a feature rewrite. UI-only changes should dominate the diff.
- Be precise about which spec features were completed or deferred.

## Required verification examples

- Frame create/edit/save/reopen retains geometry, layer order, and source mapping.
- Existing frame with artwork renders the same final collage as before.
- Camera connected/disconnected transitions display real states; retry uses existing backend; no fallback device substituted.
- Event save/reopen retains real configured timings and assigned layouts.
- Capture progress, retake, cancel/abandon, finalize, and saved outputs behave as before.
- Historical Sessions remain read-only; IDs/statuses/outputs unchanged; expired guest links remain expired.
- Main screens readable at a standard Mac laptop window size; no tiny text or clipped primary actions.

If hardware is not present, **do not claim physical capture was verified**. Test disabled/disconnected UI and explicitly list remaining hardware checks.

## First action now

**Inspect the repo and produce the Phase 0 audit + exact proposed file plan. Do not immediately rewrite the entire UI.** Then proceed with Phase 1 according to your workflow, keeping changes small and testable.
