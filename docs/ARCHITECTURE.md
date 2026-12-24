# InfiBooth architecture

The macOS entry point owns a single device and the writable library. The
operator controller schedules captures and commits a session on a save
worker. Existing editor, event, archive and kiosk workflows share the domain
stores. Development uses the checkout by default. Packaged builds use
`~/Library/Application Support/PhotoBooth`. Tests override this with
`PHOTOBOOTH_DATA_ROOT`.

## Capture and recovery

`libs/gphoto2.py` holds native selection owners and copies the downloaded
file into Python bytes. `libs/device_utils.py` checks driver operations and
configuration widgets. Device replacement shares a lock with capture.
An unresolved timeout retains its source until settlement. Automatic
sequences resume explicitly after a timeout. A retake appends a take and
replaces just the selected source in one manifest write.

The session contains the frozen event snapshot, embedded layout, originals,
working copies and outputs. JPEG originals are published from a flushed
temporary file without replacing prior captures. The renderer uses the same
pixel pipeline for proof and export. Finalization rejects missing or corrupt
inputs and skipped layers. It validates the staged collage, publishes it,
copies originals and the framed photo, then completes the manifest.

Startup inventories active manifests and logs unregistered files. An explicit
`PHOTOBOOTH_RESUME_SESSION` selects one interrupted session on the next
matching operator start. The controller restores selected takes and the
next serial. Complete selections enter review. Incomplete sessions and
unregistered captures require operator inspection. The original files remain
available for manual recovery. The app needs a matching live frame entry
and the existing start control still requires a ready camera.

## Delivery and privacy

Frozen sharing policy gates the mirror, queue, guest endpoint and archive.
Local QR tokens are expiring and session-scoped. FrameDays is an event gallery.
The outbox records delivery state and only a matching delivered upload enables
that gallery link. Accepted, queued, failed and uncertain jobs have no ready QR.
The worker rechecks the session and destination before sending. Revoking a
local token cannot retract a remote gallery or a file already sent.

The legacy web bulk-delete endpoint is disabled. Admin password changes rotate
the cookie signing key. The bundled HTTP service is intended for a trusted LAN.
