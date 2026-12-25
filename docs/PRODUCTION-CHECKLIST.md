# Production checklist

## Before an event

- [ ] Back up the library and configuration. Test the candidate with a disposable
  event. Confirm the app version and build ID, installation and rollback path.
- [ ] Check free capacity on the library, working directory, export and mirror
  volumes. The shipped config requires 2 GiB free and less than 99% used.
  The fallback for a missing percentage setting is 90%. Use a hard-link capable
  filesystem such as APFS for originals and photo exports.
- [ ] Verify camera model, serial, cable, USB power, SD health, JPEG transfer,
  exposure, focus, flash and preview orientation. Test the intended camera body.
- [ ] Capture one and three photos in automatic and manual modes. Retake one
  source. Compare original bytes, selection order, frozen layout and output.
- [ ] Unplug during preview and capture. Replug and verify the selected body.
  Let a delayed capture settle before retrying. Restart after a failed release.
- [ ] Run a physical soak. Check memory, throughput, available space and print
  alignment. Check camera and local network permissions.
- [ ] Test a phone download on the venue LAN. Confirm expiry and revocation.
  Verify disabled sharing with a disposable event. For FrameDays, verify
  gallery scope and actual photo visibility with a test destination.
- [ ] Use a unique admin password. Keep the legacy gallery private. Check the
  release signature and notarization before distributing outside this Mac.

## Interrupted session

Stop the booth and back up the event tree. Inspect the startup log for the
session ID, status and unregistered paths. Leave an interrupted session in
place to preserve it. For a resumable or finalizable session, launch with
`PHOTOBOOTH_RESUME_SESSION=<session-id> bash run-photobooth.command`.
Choose the matching event and frame, then start the existing operator flow.
Check selections before finishing. If the inventory reports incomplete
material, preserve the originals and arrange a retake. Never rename a partial
file into a camera original. Check the remote gallery before retrying uncertain
deliveries. The system cannot revoke a previously published event gallery.
