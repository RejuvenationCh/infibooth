# Reliability audit · 24 December 2026

**Disposition**  
Local test candidate. Production acceptance requires physical camera and
venue checks. The ad-hoc signature passes local integrity verification.
Gatekeeper rejected the build. Distribution requires Developer ID signing
and notarization.

The independent camera, storage and privacy reviews covered the changed
paths and adjacent operator workflows. The integration commit `e4a41fe`
addressed delayed cancellation, legacy capture inventory, same-second
save collisions, off-page photos, failed camera construction, capture-only
disconnects, stale gallery links, guest access before completion, and
queued delivery authorization. The [remediation plan](plans/2026-12-24-reliability-hardening.md)
tracks every original finding.

## Residual risks

- A blocked native call may require a process restart. The controller
  blocks another capture until the previous one settles. Camera serials
  are available only when reported by the body. The existing setup panel
  retains its Sony wording. Capture-only operation can leave the preview
  area empty.
- Recovery requires an explicit session ID, a matching frame and a ready
  camera. A missing original, corrupt working file or conflicting export
  needs inspection. A crash between local completion and delivery enqueue
  can leave a completed session without an upload. A pending upload is
  visible through the outbox. Verify remote state before an uncertain retry.
- Storage checks estimate capacity. Concurrent writes and media removal can
  still fail. The atomic publication path requires hard-link support.
  A partial export followed by a changed selection can require a separate
  destination. The synthetic run used APFS.
- Rendering limits constrain per-image size, output, tiles and the two
  decoded caches. They do not cap total process memory. Monitor large
  artwork and concurrent editor jobs on the event Mac.
- FrameDays is a gallery-wide URL. Provider acknowledgment cannot guarantee
  immediate indexing. A local token revocation only affects local access.
  The legacy bulk-delete action returns an error because its scope excludes
  modern sessions and external copies. The existing widget remains in place.

## Repository and data

GitHub reported `RejuvenationCh/infibooth` as private. The remote
`macos-photobooth` head was `37202816af2b0d9c1339643d75afb55bf7c8bcf2`.
The local review branch is `cleanup/reliability-baseline`. No remote
review branch was present. The checkout is shallow. A pattern scan of
771 reachable text blobs found historical nonempty configuration values
and local paths. Four key-like matches were in embedded template data.
The scan cannot establish whether historical credentials were live.
Review and rotate any formerly used secrets before sharing history.

The test runs used synthetic photos, a copied default configuration and
isolated directories. The release artifacts and generated graph are ignored
by Git. No camera, live guest library or external delivery provider was used.

See [testing](TESTING.md), [camera compatibility](CAMERA-COMPATIBILITY.md)
and the [production checklist](PRODUCTION-CHECKLIST.md).
