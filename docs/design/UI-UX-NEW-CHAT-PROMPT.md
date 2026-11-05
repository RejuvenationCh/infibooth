# New-chat prompt — InfiBooth UI/UX v2

Paste the block below into a fresh chat.

---

You are taking over the InfiBooth project at `/Users/rejuvenation/py-photobooth-simple-macos`.

**Before doing anything else, read this file in full:**

`/Users/rejuvenation/py-photobooth-simple-macos/docs/design/UI-UX-HANDOFF.md`

It contains the full project state, constraints, testing commands, current installed build, and the rejected v1 mockup.

**Current task**

The user wants a UI/UX overhaul. A first mockup exists at `docs/design/ui-overhaul-2026-11-03/`, but the user rejected it as **“looking too AI slop.”** Do not polish it or reuse its visual language.

Create a genuinely different **v2 design direction** grounded in the actual photobooth: its physical framed print strip, contact-sheet/proofing workflow, camera monitor, and the operator’s real job. Avoid the generic AI-dashboard formula — dark SaaS palette, left icon rail + card grid, decorative serif marketing headline, tiny uppercase eyebrows, uniform rounded cards, fake bokeh hero.

Produce high-fidelity mockups for:

- Capture: ready, countdown/capturing, review, save-error states
- Frame editor: all existing capabilities preserved, reachable at 1024×700 and 1280×800
- Enough of Events / Sessions / Camera to show the shared shell

Render each at 1024×700 and 1280×800. Put files under `docs/design/` and explicitly label placeholders.

**Hard stop**

Do **not** modify product code, tests, config, data, or build artifacts until the user approves the v2 direction. Present the mockups with a short rationale and the design decisions you want validated, then stop.

**Non-negotiables**

- Native Kivy app; no web/React rewrite.
- Preserve every operator/session/editor behaviour in the handoff.
- 1280×800 and 1024×700.
- Same Sony camera for preview and still capture; no webcam fallback.
- Never modify production photo data; tests use isolated `PHOTOBOOTH_DATA_ROOT`.
- Signing is ad-hoc only; do not claim Gatekeeper/notarization.
- Camera was not detected at the last handoff check; do not claim physical-camera verification.
- After approval: implement, test, screenshot, rebuild, install, and verify exactly as described in the handoff.
