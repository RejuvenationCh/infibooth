# InfiBooth 2.0 — UI/UX Overhaul Specification

> **Status:** Implementation brief (not a claim about the current codebase)
> **Audience:** AI coding agents / designers / reviewers working on the existing InfiBooth macOS application
> **Priority:** Replace the entire user-facing visual system **without disrupting photobooth functionality**.
> **Companion:** Read [`restrictions.md`](./restrictions.md) before touching code. Follow [`deepseek_prompt.md`](./deepseek_prompt.md) for execution order.

---

## 0. Executive brief

InfiBooth is a macOS photobooth production application with five existing areas: **Capture, Frames (editor), Events, Sessions, and Camera**. Screenshots of the existing UI and a Photoshop 2026 reference have been supplied in the conversation. The current UI uses very small typography, low-contrast beige panels, indiscriminate buttons, large empty regions, and an inconsistent hierarchy. The problem is not simply the palette: each workflow needs a different information architecture.

Redesign InfiBooth as a **professional creative-production desktop application**:

- **Photoshop** provides the *editor structure*: tool rail, contextual tool options, central canvas, layers, properties, document tabs, and shortcuts.
- **Capture One** provides the *photographic workflow*: image-dominant live view, thumbnails/filmstrip, tethering status, and fast operator actions.
- **Linear** provides *visual restraint*: precise typography, subtle surfaces, consistent interactions, and low-noise navigation.

These products are **references for interaction patterns**, not assets to clone. Do not copy their logos, branding, icons, proprietary graphics, or pixel-perfect appearance.

**North star:** “A fast, dependable photobooth control room that feels like a native macOS creative tool.”

### Success criteria

1. An operator can find the active event, camera status, capture action, and session progress at a glance.
2. An editor user can create, select, position, reorder, and configure layers/slots without searching through tiny controls.
3. Events are recognized as projects, not raw configuration records.
4. Sessions are visually browsable without sacrificing existing archive metadata or read-only guarantees.
5. Camera errors are obvious and actionable, not noisy or misleading.
6. All supported existing features, data formats, hardware logic, exports, and operational flows continue to work.

### Non-goals

- Rewriting the capture engine, camera backend, rendering/export pipeline, or persistence layer.
- Migrating stored events, layout JSON, frozen layouts, session history, or output files to a new schema merely to accommodate UI.
- Turning the desktop application into a browser-like SaaS dashboard.
- Adding authentication, cloud sync, payment, AI features, or speculative product features.
- Reproducing Photoshop feature-for-feature. This is a **photobooth frame editor**, not a general image editor.

---

## 1. Codebase-first rule

**Before implementation**, inspect the actual repository and report:

1. Application framework, styling system, UI component structure, runtime/platform constraints, and how macOS window chrome is managed.
2. Current navigation/view ownership and the entry points for the five screens.
3. Shared state for active event, frame selection, capture session, camera connection, output rendering, and session archive.
4. Existing component inventory and any design tokens, icons, assets, shortcut handling, state management, and testing.
5. Exact implementation paths that can safely change in a UI-only redesign.
6. Risks, missing tests, and any ambiguous features. **Never invent API or file names and then build against them.**

Treat sizes, spacing, component names, and architecture in this file as **design requirements or suggestions**, not assertions about current source code. Adapt implementation to the existing app. If implementing a requirement would change domain logic or break compatibility, leave the domain behavior unchanged and explain the tradeoff.

---

## 2. Primary workflows and product model

### User roles / contexts

- **Event operator:** Starts sessions, sees camera feed, captures photos, retakes where permitted, reviews progress, and finishes sessions. Must work under time pressure.
- **Photobooth designer:** Configures events and builds portrait/landscape frame templates using layer tools.
- **Archive manager:** Locates previous sessions, previews outputs, and opens exports without modifying historical data.
- **Technician:** Connects a supported camera, retries detection, and examines detailed diagnostics only when necessary.

### Shared context model

The application should maintain an **Active Event** context across workspaces. A concise event switcher in the application shell shows the active event; changing it updates *only those views that already support that context* (e.g., current frame, settings, new sessions). Switching must not silently corrupt or reassign an in-progress capture or mutate historical sessions.

**Before changing active event during a live/incomplete session:** preserve the current existing behavior; if the current app lacks safe mid-session event switching, disable or warn rather than inventing a migration.

### Information architecture

```text
InfiBooth (macOS application shell)
├─ Capture             camera-first shooting workspace; main operator destination
├─ Editor (Frames)     Photoshop-style frame authoring workspace
├─ Events              visual event launcher + event configuration
├─ Sessions            archive browser + session details
└─ Camera              setup, connection, diagnosis; accessible through status

Shared shell: active event switcher | workspace navigation | camera status | contextual utilities
```

Keep all five destinations accessible. A default top-level navigation may show **Capture · Editor · Events · Sessions**, with **Camera** accessible via the camera-status button and/or a clear navigation item. **Do not bury Camera if it becomes hard to discover.** The UI may retain a dedicated Camera tab if that is safest.

### Proposed top-level navigation behavior

- App launches into the existing safe/default entry point (do not surprise users by changing startup behavior until tested).
- Navigation preserves state where reasonable (editor selection/zoom, archive filters) but never invents a second source of truth.
- Active event name and camera connection state remain readable throughout Studio Mode.
- Individual workspaces have their own sub-navigation; not everything needs to be a card or tab.
- Avoid redundant bars: macOS titlebar + app navigation + workspace toolbar should remain compact.

---

## 3. Visual design system

### 3.1 Design principles

1. **Image first:** camera live view, artboard, frame preview, and session photos win space over controls.
2. **Precision over decoration:** compact but readable; avoid giant cards, gradients, glow, excessive shadow, and gimmicky animation.
3. **Progressive disclosure:** common controls visible; advanced backend details and rarely used settings tucked behind discoverable expandable sections.
4. **Information hierarchy:** heading -> primary action -> content -> context -> metadata. Never make every element compete equally.
5. **Stable alignment:** one spacing system, one type scale, consistent panel headers and control heights.
6. **Status is truth:** connected, disconnected, saving, capturing, failed, completed must reflect real application state, not mock states.
7. **Keyboard + pointer:** shortcuts, focus states, hover feedback, tooltips, resizable regions where practical.
8. **macOS native feel:** respect existing window controls, system menus, accessibility settings, Retina rendering, and platform conventions.

### 3.2 Color tokens (dark theme: required baseline)

These hex values are **starter tokens**; adjust slightly to achieve accessible contrast and match the renderer. Use named tokens, not scattered hex literals.

| Token | Suggested value | Use |
|---|---|---|
| `bg.app` | `#17191C` | Outer application background |
| `bg.chrome` | `#202226` | Global nav / toolbar |
| `bg.panel` | `#25282D` | Sidebar and inspector backgrounds |
| `bg.raised` | `#2F3339` | Elevated interactive surfaces |
| `bg.canvas` | `#111316` | Non-document canvas / media stage |
| `border.default` | `#3C4148` | Separators and input borders |
| `border.strong` | `#585F69` | Emphasized control boundaries |
| `text.primary` | `#F2F3F5` | Main text |
| `text.secondary` | `#BEC3CB` | Secondary copy |
| `text.muted` | `#939BA6` | Metadata; not essential instructions |
| `accent.primary` | `#EF6448` | Primary action, active selection |
| `accent.hover` | `#F47A61` | Active hover feedback |
| `accent.selected` | `#39333A` | Subtle selected backgrounds (accent edge or indicator) |
| `status.success` | `#51AD83` | Actual connected/completed status |
| `status.warning` | `#E7B35F` | Warning / degraded state |
| `status.error` | `#E36B65` | Disconnected / failed state |
| `focus.ring` | `#91B7FF` | Visible focus outline; distinguish from selection |

**Semantics:** Primary accent is not automatically the error color. Use explicit labels and icons alongside color. Do not indicate any status using color alone. Avoid low-opacity text that fails readability.

### 3.3 Typography

- Use the existing app font stack if appropriate; otherwise prefer **macOS system font** (`-apple-system`, `system-ui`, or native equivalent) for UI readability. A monospaced font is appropriate **only** for timestamps, IDs, coordinates, camera diagnostics, and numeric fields—not the entire UI.
- Workspace heading: **20–24 px**, semibold.
- Section heading: **14–16 px**, semibold.
- Main labels/body: **13–14 px**, normal or medium.
- Buttons/inputs: **13–14 px**, medium.
- Secondary metadata: **12–13 px**, only when noncritical.
- Minimum visible functional text target: **12 px**; avoid the current microscopic 7–10 px labels.
- Line height approximately 1.35–1.5 for prose; align numbers with tabular digits where needed.
- Use sentence case for most text; reserve uppercase for tiny overline/status labels, never paragraphs.

### 3.4 Spacing, sizing and geometry

- Spacing scale: `4 / 8 / 12 / 16 / 20 / 24 / 32` px.
- Control height: **32–36 px** compact toolbars; **36–40 px** standard fields/buttons; **44–52 px** primary capture/booth actions.
- Panel padding: **12–16 px** compact inspectors; **20–24 px** overview screens.
- Corner radius: **6 px** inputs, **8 px** panels, **10–12 px** large cards. Avoid fully rounded everything.
- Border: **1 px** low-noise separators; minimal shadows. Major panel boundaries should be visible in dark mode.
- Desktop width priority: comfortable at **1440–1600 px**, functional down to roughly **1024 px** with collapse/resizing (verify actual app's supported minimum). Do not silently impose an unrealistic min width.
- Keep critical buttons visible at common laptop heights. Editors should scroll *within panels*, not force the whole window to scroll.
- Support Retina scaling, scaled display settings, and text zoom where the underlying framework permits.

### 3.5 Component inventory

Build/reuse shared components rather than five hand-made visual languages:

- `AppShell`, `WorkspaceTabs`, `ActiveEventSwitcher`, `CameraStatusButton`
- `Panel`, `PanelHeader`, `Section`, `Toolbar`, `ToolButton`, `IconButton`, `Divider`
- `PrimaryButton`, `SecondaryButton`, `DangerButton`, `QuietButton` (or variants of one Button)
- `TextInput`, `NumericInput`, `Select`, `Checkbox`, `Switch`, `Stepper`, `SegmentedControl`
- `Tabs`, `Accordion`, `ContextMenu`, `Tooltip`, `Popover`, `Dialog`
- `StatusBadge`, `InlineAlert`, `Toast` / existing notification facility
- `EmptyState`, `LoadingState`, `ErrorState`, `ConfirmationDialog`
- `Thumbnail`, `PreviewSurface`, `AssetPicker`, `KeyboardShortcutHint`

These are **conceptual names**. Follow the app's actual naming/framework. Ensure controlled inputs, validation, focus, disabled, selected, saving, loading, and error states.

### 3.6 Motion and feedback

- UI transitions: ~120–180 ms for hover/panel changes where supported; honor Reduce Motion.
- No animated gradients or playful motion during capture.
- Avoid layout shifts when camera connects/disconnects or when errors appear.
- Always expose pending/save/error states truthfully; do not show “Saved” until underlying save succeeds.
- Respect keyboard activation and accessible names for icon-only controls.

---

## 4. Application shell

**Suggested anatomy** (not a mandate to recreate macOS titlebar):

```text
┌──────────────────────── existing macOS window chrome ────────────────────────┐
│  InfiBooth   Capture  Editor  Events  Sessions    [Active Event ▾]   [● Camera]│
├──────────────────────── workspace toolbar / title ──────────────────────────┤
│                                                                           │
│                         ACTIVE WORKSPACE CONTENT                         │
│                                                                           │
└──────────────────────── optional slim status line ──────────────────────────┘
```

- Preserve existing native macOS window buttons, drag regions, application menus, and titlebar behavior. Do not create fake traffic lights or double titlebars.
- Brand mark small and functional. Navigation uses normal text and subtle active indicators.
- Active event selector shows name (truncate gracefully) and handles no-event state.
- Camera status shows **actual** backend state: connected, connecting, disconnected/unavailable, error. Clicking navigates to camera setup or opens an appropriate panel.
- Contextual actions (Save, Capture, Export) belong in the workspace where they are relevant, **not** always in global chrome.

---

## 5. Workspace A — Frame Editor (highest-fidelity redesign)

### Goal

Make Frame Editor feel like a purpose-built Photoshop/Figma editor **without building a new image-editing engine**. Preserve existing editor tools, layout format, layer operations, artwork embedding, slot geometry, crop/source selection, preview/render output, and undo/redo behavior.

### Layout

```text
┌─ Document title / frame name ─────────────── Undo Redo Zoom Fit Save ─────────┐
├─ Contextual tool options: X  Y  W  H  Lock ratio  Align  Grid  Snap ─────────┤
│┌────┬───────────────────────────────────────┬────────────────────────────┐│
││Tool│                                       │ LAYERS                     ││
││rail│           PAN / ZOOM CANVAS           │  ▸ artwork                ││
││    │         ┌────────────────┐            │  ▸ photo slots            ││
││    │         │  FRAME ARTBOARD│            ├────────────────────────────┤│
││    │         │  1080 × 1920   │            │ PROPERTIES                 ││
││    │         └────────────────┘            │  contextual by selection   ││
│└────┴───────────────────────────────────────┴────────────────────────────┘│
├─ Status: 1080 × 1920 · 100% · selected layer · hints ────────────────────────┤
```

### Suggested proportions

- Left vertical tool rail: **44–52 px**, icon-first, tooltips and keyboard hints.
- Center canvas: flexible remaining width, dark neutral surround, artboard centered *at fit zoom* (not always at arbitrary actual-size cropping).
- Right dock: approximately **300–360 px** with Layers and Properties; user-resizable if framework supports it safely.
- Top tool/context bar: **36–44 px**, changes based on active tool and layer type.
- Optional assets panel/drawer: accessible without permanently consuming large canvas width.
- Status line: **24–30 px** with document size, zoom, and selection details.

### Toolbar and behavior

Provide existing supported tools in an intelligible order: **Select/Move, Photo Slot, Image/Artwork, Text (if implemented), Shape (if implemented), Crop/Source, Pan/Hand, Zoom**. **Do not surface a nonworking tool.** Keep existing add/delete/duplicate, reorder, align, distribute, lock, visibility, and snapping operations if they exist.

### Layers

- Clear thumbnail/icon, readable layer name, visibility, lock, and selection highlight.
- Drag reorder only if it is already supported or safely implementable without format changes.
- Selected layer remains synchronized with inspector and canvas.
- Canvas selection handles have visible hit areas; show outlines without obscuring the artwork.
- Rename/duplicate/delete have confirmation/undo consistent with current behavior.
- Empty state teaches “Add a photo slot or import artwork” with one direct action.

### Contextual properties

- **Photo slot selected:** position, size, rotation if supported, crop/fill options, source photo mapping, framing guides, layer order, opacity/mask where supported.
- **Artwork selected:** position/size, asset source, crop/fit, visibility, opacity if supported.
- **Text selected (if supported):** content, typography, color, alignment, spacing.
- **No selection:** frame dimensions, background/bleed/preview and document-level properties.
- Organize controls into small semantic sections; show units (`px`, `%`, degrees) and validated numeric inputs.
- Keep all existing supported settings reachable; advanced settings can live in collapsible sections.

### Canvas requirements

- Honor exact aspect ratio of every existing page size, including portrait 1080×1920 and any custom dimensions.
- Support fit-to-window, 100%, zoom in/out, and pan without blurry text or mis-scaled hit-testing.
- Provide optional checkerboard transparency, rulers/guides/grid only where actually implemented; do not make them fake toggles.
- Canvas visual edit operations and final render must agree (no unintended shifts, stretching, layering order, or aspect mismatch).
- Do not alter crop rules or source-photo assignment during UI work.
- Preserve editable layout JSON and embedded art assets; do not re-encode originals unexpectedly.

### Editor keyboard behaviors

Keep existing shortcuts. Proposed conventions **only when conflict-free**: ⌘Z undo, ⇧⌘Z redo, ⌘S save, ⌘+ / ⌘− zoom, Space+drag pan, Delete remove selected with safe focus handling, Esc deselect. Inputs must take priority over canvas shortcuts when typing. Document all actual shortcuts in tooltips/help.

### Editor-specific acceptance

1. Create a three-photo frame; edit slot dimensions; save; reopen; all dimensions unchanged.
2. Layer order and selection remain correct after duplicate/delete/undo/redo.
3. Pan/zoom does not affect exported geometry.
4. Import/use existing artwork and produce visually identical output to before redesign for same layout/photos.
5. An empty frame doesn't show a blank inspector with obscure controls.

---

## 6. Workspace B — Capture (camera workstation)

### Goal

Make capture the fastest, most confident experience. Live view dominates; operational actions are large enough to use in an event environment. The app must never imply a camera is connected when it is not.

### Operator-mode anatomy

```text
┌─ Capture · Active Event · Frame · Camera [Connected/Unavailable] ────────────┐
│                                                                            │
│ ┌──────────────────── LIVE CAMERA PREVIEW ────────────────────┐┌──────────┐ │
│ │                                                            ││ SESSION  │ │
│ │                                                            ││ preview  │ │
│ │                                                            ││ /output  │ │
│ │                                                            ││ progress │ │
│ └────────────────────────────────────────────────────────────┘└──────────┘ │
│ [Photo 1 thumbnail] [Photo 2 thumbnail] [Photo 3 thumbnail]              │
│                  [Retake (when allowed)]  [CAPTURE PHOTO]                  │
└────────────────────────────────────────────────────────────────────────────┘
```

### Key behavior

- Live view should occupy most of the available workspace; maintain actual camera image aspect ratio, letterbox where required. Do not distort to fill.
- Place **frame preview/final collage** in a secondary area; use existing real layout preview, not a dummy render.
- Show total photos required **dynamically from selected event/frame/session**. Screenshot shows a three-photo session, but do **not** hardcode three.
- Progress thumbnails are large enough to recognize photos and identify the current shot; indicate `1 of N`, countdown, retake target, and completion state.
- Capture action is unmistakably primary and disabled with an explanation if camera/session cannot capture.
- Retake/Cancel actions remain available only when valid under current domain logic. Use confirmation for destructive interruption when appropriate.
- A camera disconnect pauses/disables new captures; preserve already captured photos/session state as existing behavior requires.
- Avoid flooding the image preview with debug copy. Show concise state + an actionable link/button: **“Camera unavailable — Open Camera Setup”**.
- Do **not** silently switch to built-in webcam. The current app screenshot explicitly states no webcam fallback when a selected tethered camera is configured.
- Event, frame, capture mode, countdown/timing, and session state continue using existing data and settings.

### Studio/Operator vs Booth/Guest mode

Treat these as **two presentations over the same underlying capture/session engine**, not separate implementations:

- **Operator/Studio:** all controls necessary for a trained operator; camera status, retake, session details, troubleshooting access.
- **Booth/Guest (later phase if feasible):** fullscreen/simple layout with camera preview, countdown, prompts, and photo-result display; suppress admin settings; obvious way for operator to exit. Provide a graceful fallback if fullscreen or guest interaction is not currently supported.
- Do not add Guest Mode at the expense of existing Capture stability. It is a **separate optional phase**, not a blocker for core redesign.

### Error / device states

- `No camera configured`: choose/setup camera action.
- `Configured but disconnected`: show selected model, reason if available, **Retry Connection** and **Camera Setup**.
- `Connecting`: progress state; disable double-triggered capture.
- `Connected`: true model/status and live feed only from actual backend.
- `Capture in progress`: disable duplicate commands; show concise progress.
- `Failed capture`: preserve session, offer existing retry path.
- `Completed session`: show final collage and existing finish/output actions.

Never display a fabricated feed, pseudo-connected badge, or a green dot based on saved config alone.

---

## 7. Workspace C — Events (project launcher + event workspace)

### Goal

An event feels like a distinct photobooth project, not a giant form with an assigned-layout text dump.

### Events landing

- Grid/list toggle if easy; default a modest **visual project-card grid** showing each real event's name, cover/frame preview if available, last-updated summary, active/idle status, and a clear Open action.
- Primary action: **New Event**. Secondary: search/filter if useful with existing data.
- Active event is distinctly marked; changing it requires deliberate selection, not merely viewing the card.
- Do not invent synthetic event hero imagery or expensive thumbnails; use real stored frame artwork/preview if available and use a neutral placeholder otherwise.

### Event workspace

Suggested sections: **Overview · Frames · Capture Settings · Branding / Sharing (if existing)**.

**Overview:** event name, active state, assigned frame/template preview, number of required captures, selected camera readiness (read-only status), and primary **Go to Capture / Start Booth** action using existing workflow.

**Frames:** existing assigned layout list with the real file/asset names and status (e.g., OK/Issue) in readable cards/rows; preview/open editor; assign/unassign using current capabilities. Preserve the relationship between event and frame, including capture-count constraints.

**Capture Settings:** group every existing timing and behavioral field by meaning (e.g., countdown, retakes, capture pacing, review duration). Preserve current numeric values, ranges, validation, and persistence. Do not guess meanings from screenshots; inspect source labels and schemas.

**Branding / Sharing:** only expose actual implemented functionality, e.g., supported overlays, filters, sharing. Never invent cloud links or print workflows.

### Important rules

- Event settings must be editable even if a camera is disconnected.
- Preserve draft/unsaved settings behavior. If values are not autosaved today, don't silently introduce autosave.
- Handle deleted/missing frames or incompatible capture counts with explicit messages, not forced mutation.
- Preserve existing event records and identifiers. No destructive migrations.

---

## 8. Workspace D — Sessions (photographic archive)

### Goal

A fast visual archive of historical takes. Make the final collage and source captures visible while keeping source-of-truth data immutable.

### Recommended structure

- **Left / main:** searchable chronological contact sheet or a hybrid thumbnail list, with event filter, status filter, date sorting, and readable capture count.
- **Center preview:** large selected final collage; fit within stage, preserve aspect ratio. If no output exists, show accurate placeholder plus missing-output message.
- **Right inspector:** session ID, exact time, event name/ID, completed/abandoned status, number of captures, source-photo thumbnails, output filenames, and existing safe actions (open in Finder, open image, copy path where available).
- **Optional bottom filmstrip:** quick navigation of nearby sessions or captures. Avoid duplicating the whole left contact sheet if it wastes space.

### Important existing behavior to preserve

The screenshot shows **101 sessions, 93 completed, 8 abandoned**, a `READ-ONLY` archive, session IDs/timestamps, output `collage.jpg`, a frozen layout JSON, and an **expired guest link**. These are examples of existing behavior, **not fixed constants**.

- Preserve completed vs abandoned status and any other existing statuses.
- Treat historical sessions as **read-only** if that is current application policy. UI redesign may add safe viewing/filtering, but not edit/re-render/upload or silently recreate share tokens.
- Clearly say when a guest/share link has expired; do not imply that it can be used.
- Do not overwrite originals or final collage files.
- Loading hundreds/thousands of sessions should be smooth; use thumbnails/lazy loading or virtualization where the framework supports it and avoid decoding full-resolution images for every row.
- Retain existing filesystem access and Finder/open file behavior, including missing-file handling.

### Session empty/error states

- No sessions for event -> “No sessions yet” with a path to Capture.
- Missing output -> “Output file not available” with existing safe actions.
- Expired link -> expired status, no fake button to regenerate.
- Partially abandoned session -> show captures that exist; do not relabel completed.

---

## 9. Workspace E — Camera (device setup and diagnostics)

### Goal

A concise hardware management UI, readable for operators but still useful to technicians.

### Layout

1. **Connection summary** at top: selected camera model, backend, port when available, true connection state.
2. **Primary connection action**: Retry / Connect / Disconnect when supported.
3. **Connection configuration**: existing supported model, backend, port controls; label empty/unavailable values honestly.
4. **Live preview/last status** area if backend supplies it; do not mimic a working video feed during outage.
5. **Advanced diagnostics** in collapsible disclosure: backend logs, detection results, USB/PTP hints, technical error messages.

### Respect actual hardware semantics

The supplied screenshot shows a **Sony ZV-E10 (Control)** selected through **gphoto2**, no detected camera, `PORT: None`, with explicit **no webcam fallback**. This is a screenshot-specific observation, not an assumption that all cameras are Sony ZV-E10.

- Maintain the chosen backend and camera source. Do not replace it with a random AVFoundation/webcam feed.
- Preserve the current documented USB/PTP connection instructions and device permissions behavior.
- Camera connection is **independent of frame authoring, event configuration, and read-only archive viewing**. Those remain available offline.
- No change to hardware detection commands, capture protocols, or device selection matching unless separately requested and tested.
- Never repeatedly connect/poll in a way that disrupts capture or exhausts the hardware.

---

## 10. UX patterns shared across workspaces

### Empty / loading / error / confirmation

Every view should define at least: unconfigured, empty, loading, ready, disconnected/error (where relevant), and unsaved/dirty state. Use a short explanation + one clear next step. Keep diagnostics available but not front-and-center.

### Form behavior

- Inline field labels should be visible even with values entered (do not rely on placeholder-only labels).
- Show units and acceptable range where relevant; sanitize invalid numeric entries without silent data loss.
- Tab order should follow visual order; Enter/Esc shortcuts must not accidentally trigger capture while a form is active.
- Use destructive confirmation consistent with existing product behavior.

### Keyboard / mouse

- Standard macOS keyboard semantics; meaningful shortcuts surfaced in menus or tooltips.
- Right-click context actions for layers/assets only if they are real actions.
- Avoid hover-only essentials. Touch targets need not be mobile-sized, but must be comfortably clickable.
- Drag-and-drop previews must show destination and not accidentally trigger destructive asset moves.

### Accessibility

- Text contrast target WCAG AA for essential text where applicable (typically 4.5:1 body text); icons and controls visibly distinct.
- Visible keyboard focus; no keyboard trap in modal panels.
- Supports reduced motion; avoid flashing during countdown or camera errors.
- Status conveyed in words + icon, not just red/green.
- Appropriate accessibility labels and tooltips for unlabeled icon controls.

### Performance and resilience

- Do not render full-resolution images for every session thumbnail.
- Keep live preview responsive during UI updates and save operations.
- Avoid expensive app-wide re-render on every canvas drag/zoom or countdown tick.
- Distinguish transient rendering state from persisted state.
- Do not block the main thread during session enumeration, thumbnail generation, or layout preview where architecture allows avoiding it.

---

## 11. Screen-level copy and status language

Use plain, concise action labels. Examples:

| Instead of | Prefer |
|---|---|
| `NO SIGNAL` alone | `Camera unavailable` + `Open Camera Setup` |
| Unclear `SET` button | `Apply size` / appropriate concrete action |
| `FRAME 1/3` when referring to photos | `Photo 1 of 3` (dynamic) |
| `LAYOUT ISSUE` with no detail | `Frame needs attention` + explanation |
| `READ-ONLY` without context | `Read-only archive` + brief reason when needed |
| Empty inspector with microscopic labels | `Select a layer to edit its properties` |

Keep tooltips informative without writing paragraphs in every panel. Do not hide operational errors; move full technical details into a disclosure.

---

## 12. Rollout strategy (incremental, testable)

**DO NOT** replace all application views in one giant commit. Treat visual overhaul as a series of reversible vertical slices.

### Phase 0 — Audit + baseline

- Inspect framework, UI ownership, state, files, and routing.
- Capture baseline screenshots of every existing workspace and state.
- Identify true public behaviors, edge cases, shortcuts, output paths, and a testable sample event/layout/session.
- Create a short file-change plan and note risk areas.

**Exit gate:** architecture and preservation checklist reviewed; camera and render paths identified.

### Phase 1 — Foundation

- Add palette/typography/spacing primitives and shared UI controls in the existing styling system.
- Update app shell/navigation with event and camera context, preserving routes.
- Do not change business logic. Establish dark baseline and responsive panel behavior.

**Exit gate:** all screens still work, no duplicate titlebar, no broken navigation.

### Phase 2 — Frame Editor

- Introduce tool rail, central canvas, right Layers/Properties dock, compact context bar.
- Wire *existing* editing commands into the new UI. Keep a feature parity checklist.
- Validate save/reopen, layer order, undo/redo, assets, crop/source geometry, and rendered pixel alignment.

**Exit gate:** frame round-trip and renderer parity pass.

### Phase 3 — Capture

- Implement camera-first operator layout, shot progress strip, and clear error handling.
- Reuse existing session and camera state. Verify disconnect, retry, retake, cancel, successful output.

**Exit gate:** end-to-end physical or reliable integration test passes; no mock fallback.

### Phase 4 — Events + Camera

- Build project launcher and event workspace tabs; reorganize existing settings without changing semantics.
- Simplify Camera summary and isolate advanced logs.

**Exit gate:** existing event/editing and camera workflows retain parity, including offline state.

### Phase 5 — Sessions + polish

- Upgrade archive to image-first browser and details panel; preserve read-only semantics.
- Improve image loading, keyboard UX, accessibility, window resizing and empty states.

**Exit gate:** historical sessions display with correct metadata and no data modifications.

### Phase 6 — Optional Booth Mode

- Only if existing capture logic and time allow, add a guest-facing presentation over the existing engine.
- Do not block release of redesigned core app on this phase.

**Exit gate:** guest flow returns cleanly to operator view and uses the same camera/session logic.

---

## 13. Explicit regression checklist

The agent must document evidence for each item (test output, manual reproduction, screenshots, or clearly marked “not tested”):

### Core navigation and event context

- [ ] App launches and all current workspaces are reachable.
- [ ] Active event remains consistent; switching events does not modify an active session unexpectedly.
- [ ] Event can be created/edited/selected using existing persistence semantics.
- [ ] All existing event fields survive edit/save/reopen.
- [ ] Layout assignment and capture counts remain correct.

### Frame editor

- [ ] All previously supported tools and actions remain accessible.
- [ ] Create, rename, select, duplicate, delete, reorder (if supported), lock/hide (if supported) function.
- [ ] Undo/redo works; shortcuts do not trigger when typing in text fields.
- [ ] Slot position/size/crop/source survive save/reopen without drift.
- [ ] Imported artwork and embedded assets survive round-trip.
- [ ] Preview and final collage retain original proportions and visual composition.
- [ ] Canvas pan/zoom/selection handles work on Retina and at reduced window sizes.

### Camera and capture

- [ ] Correct backend/model/port retained; no automatic webcam substitution.
- [ ] No camera configured, unavailable, connecting, connected, and capture-failed states render truthfully.
- [ ] Camera reconnect and retry buttons call the existing real workflow.
- [ ] Disconnected camera prevents actual capture but does not block event editing or archive.
- [ ] Every shot and retake updates correct position/thumbnail and preserves previous files as current behavior requires.
- [ ] Complete/cancel/abandon session handling and output generation match existing behavior.

### Sessions

- [ ] Historical session IDs, dates, statuses, counts, frozen layout references and outputs remain unchanged.
- [ ] Gallery/contact sheet previews correspond to selected real sessions.
- [ ] Read-only policy preserved; no historical regeneration/reupload or output overwrite.
- [ ] Expired share links remain correctly labeled expired.
- [ ] Missing files and abandoned sessions have accurate non-crashing states.

### Usability and quality

- [ ] No critical text under 12 px, clipped buttons, invisible focus states, or unreadable contrast.
- [ ] Main actions remain visible at supported laptop window sizes.
- [ ] No excessive unused space caused by fixed-size panels.
- [ ] UI stays responsive during countdown, capture, pan/zoom and archive scrolling.
- [ ] Every advertised button/menu item works; no placeholder interactions in production.
- [ ] No unapproved new dependencies or native permission requirements.

---

## 14. Completion / handoff requirements

At the end of **every phase**, return:

1. **Changed files** and the rationale, separating UI-only vs non-UI changes.
2. **What is implemented**, mapped to this specification.
3. **What is intentionally deferred**, especially any unavailable backend functionality.
4. **Tests run and their results**, including commands only after verifying they exist in the repo.
5. **Screenshots or visual notes** for modified screens, showing normal and disconnected/empty states where possible.
6. **Known risks** and recommended next slice.

The redesign is not “done” until the interface is cohesive **and** the existing event -> frame -> capture -> saved collage -> read-only session-review workflow is still intact.

---

## 15. Decision rules when implementation details are ambiguous

1. **Behavior preservation outranks aesthetic fidelity.**
2. **Readability outranks density** when the two conflict; still keep editor appropriately compact.
3. **Real state outranks pretty state.** A disconnected camera remains disconnected.
4. **Contextual controls outrank showing everything simultaneously.**
5. **Reusable primitives outrank one-off CSS**, but do not introduce a wholesale framework migration.
6. **Existing feature parity outranks added features.** Optional Guest Mode, new filters, or docking systems can be deferred.
7. If a user flow cannot be preserved safely, **stop that slice, report the blocker, and choose the least invasive alternative**.

**Final visual target:** one coherent dark InfiBooth identity with a Photoshop-like Editor, camera-centric Capture, project-centric Events, photographic Sessions, and technician-friendly Camera Setup.
