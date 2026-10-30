# InfiBooth 1.3.1 — operator reliability acceptance

Fixes the six integration defects audited at source70f7838: common controller-based
navigation/quit protection; automatic resume; offline final-shot completion;
selected-session QR sharing; event frame availability; nonblocking durable save.
Independent review also caught pending frame/layer names and page fields on quit,
and native typing-repeat handling; dedicated real-widget regressions cover them.

## Source verification before packaging

- The original six defects were independently reproduced at baseline.
- Controller red/green regressions cover final-shot disconnect callback ordering,
  timeout settlement, async save responsiveness, failed-save retry, stale callbacks
  and original hashes. Worker success applies UI/lifecycle state on the Kivy clock.
- Native root regressions reproduce navigation via Sessions/Camera, detached-view
  quit, guarded cancellation, auto resume, filtered frame indices/event changes,
  focus/typing and pending-editor metadata.
- Sharing regressions use real temporary session/token stores, actual QR texture
  generation, distinct selected A/B URLs and invalid/expired/revoked/wrong-owner
  tokens. No network messages or Google Drive calls.
- Expanded `--operator-check DIR` uses the actual app root, real stores/renderer
  and a synthetic camera: auto failure/resume, navigation/quit guards, disconnect
  before consuming final shot, retake [0,3,2] with old originals unchanged,
  barrier-blocked saving with a live UI clock, offline failure/retry, manual mode
  and cancellation. Source run exited0 with all9 steps.

Packaged screenshot inspection also exposed an inherited upside-down preview.
The Kivy camera texture now flips its vertical coordinates once per allocation;
a native red/green regression checks new, reused and resized preview textures.
Saved original/collage bytes are unaffected.

## Packaging and final evidence

Final artifact commit/checksums and freshly observed final test counts are appended
after the clean build and external-copy/read-only/upgrade acceptance. The fixture
acceptance is not physical Sony evidence. The real Application Support library is
not a failure-test fixture. No merge, push or external publication is performed.

## Limits

Physical Sony capture, real unplug/replug, TCC/Finder permission denial, human mouse
click-through, sleep/wake/thermal, clean second Mac and Intel compatibility are
separate checks and are not established by synthetic tests. Developer ID signing
and notarization remain pending unless configured credentials are actually used.
