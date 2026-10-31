# Accessible photo folders

User priority: find finished photos and keep final framed images separate from camera originals. Existing per-session originals/outputs stay authoritative and untouched.

Chosen default: Pictures/InfiBooth/<event name + id>/Framed photos/<date + session>.jpg and Camera originals/<date + session>/<original filenames>. Configuration may override the export root; development/PHOTOBOOTH_DATA_ROOT checks default within their isolated data root. Copies preserve bytes, include retakes, use atomic no-overwrite publication, and are idempotent. Export originals first and framed image last, before marking completion; failures keep the session retryable.

Tasks: model/config/app integration RED-GREEN tests; add Open photos shortcut to Capture and Sessions; backfill completed sessions by copying only; preserve existing data and any user exports; independent Python/input review; full/native checks, rebuild/install when the operator is idle. UI polish remains secondary; include the already-confirmed chooser coordinate correction.

Completed: model/app testsRED->GREEN, native folderbuttonRED->GREEN, chooserboundsRED->GREEN, independentPython/input reviewnoimportantfindings, suites/packaging and20artifactchecks passed. Installeded99200 whenoldappwasnotrunning; nativeOpenphotos->Finder->twofolder namesverified. Backfilled3completedshoots/9originals onlybycopy; originalsSHAunchanged. Unknowncustomhardlinkfilesystems failvisibly; no physicalFinderdrop or newcameraattached acceptanceclaim.
