# Acceptance: real fresh macOS install + docs accuracy

Date: 2026-10-30
Branch: `macos-photobooth`
Tested tree: `git archive HEAD` of `/Users/rejuvenation/py-photobooth-simple-macos`
at commit **07a7a21** (`Add LAN/public sharing, guest access tokens and durable delivery outbox`).
Executed by: installer-eng (task-9). Isolated mkdtemp checkout; main worktree
`.venv`/`config.ini`/`DCIM` untouched; no Kivy window launched, no camera opened.

**Result: PASS** for the real fresh-install acceptance (base/webcam install). Docs:
mostly accurate; five findings below, two of them stale/incorrect statements to fix.

## Environment

| Item | Value |
|---|---|
| Host | macOS 27.0.1 build 26A434, arm64 |
| Homebrew | 7.0.11, `/opt/homebrew` |
| Interpreter used by installer | `/opt/homebrew/bin/python3.12` → Python 3.12.14 (arm64) |
| PyPI access | working (pip downloaded the current wheels during this run) |
| gphoto2 CLI / Homebrew libgphoto2 | still not installed (correct for base install) |

## Procedure

```bash
REPO=/Users/rejuvenation/py-photobooth-simple-macos
git -C "$REPO" rev-parse HEAD            # 07a7a214dcba59f4ec994b6b29b820a3443c1ca2
git -C "$REPO" archive HEAD | tar -x -C "$TMP"
cd "$TMP"
bash install.sh                          # real install: creates .venv, pip installs from PyPI
bash install.sh                          # second run: idempotency / preservation
bash install.sh --help                   # Darwin dispatch of args
```

The temp copy also received a probe photo at
`DCIM/save/acceptance-preserved/photo.jpg` and a hash of `config.ini` before the
first install so preservation could be proven.

## Results

| Check | Result | Evidence |
|---|---|---|
| `bash install.sh` dispatches to `install-macos.sh` on Darwin | PASS | output starts with `Simple PhotoBooth - macOS installer`, not the Linux banner |
| Real fresh install exits 0 | PASS | `INSTALL1_EXIT=0`, `INSTALL1_DURATION_S=16` |
| Finds/verifies Python 3.12 on the real host | PASS | `[INFO] Using Python 3.12 (arm64): /opt/homebrew/bin/python3.12` |
| Creates project-local `.venv` | PASS | `[INFO] Creating virtual environment: /private/tmp/photobooth-accept.Tqy3sT/.venv`; `pyvenv.cfg` = `version = 3.12.14` |
| Base pip install succeeds, no errors/warnings | PASS | `Successfully installed ... kivy-2.3.1 ... numpy-2.5.4 opencv-contrib-python-5.0.0.93 ... flask-3.1.3 ...`; `grep -ci 'warning' install-1.log` = 0, `grep -ci 'error' install-1.log` = 0 |
| Webcam/OpenCV base install has no gphoto2/pycups | PASS | `gphoto2_installed: False`, `cups_installed: False`; `gphoto2` / `cups` / `pycups` absent from `pip list` (24 packages total) |
| `photoboothapp` import | PASS | `photoboothapp_import: OK` (Kivy window not launched) |
| `libs.device_utils` import | PASS | `libs_device_utils_import: OK` |
| `libs.gphoto2` import is graceful without the binding | PASS | `libs_gphoto2_import: OK`, `gphoto2_binding_available: False`, `gphoto2_dependency_error_present: True` |
| Kivy / OpenCV / Flask / numpy import | PASS | `kivy: 2.3.1`, `cv2: 5.0.0`, `flask: 3.1.3`, `numpy: 2.5.4` |
| Dependency set consistent | PASS | `pip check` → `No broken requirements found.` (`PIP_CHECK_EXIT=0`) |
| Second `bash install.sh` reuses venv (idempotent) | PASS | `INSTALL2_EXIT=0`, `INSTALL2_DURATION_S=1`; `[INFO] Reusing existing virtual environment: ...`; `VENV_REUSED_ON_SECOND_RUN=1` |
| `config.ini` preserved across reinstall | PASS | `CONFIG_PRESERVED=yes` (sha256 identical before/after) |
| Existing photos preserved across reinstall | PASS | `PHOTO_PRESERVED=yes` (sha256 identical before/after) |
| `run-photobooth.command`-equivalent import only | PASS | `cd "$TMP" && .venv/bin/python -c 'import photoboothapp'` → `run_photobooth_import_equivalent: OK`; `LAUNCHER_BASH_N_EXIT=0`; script has `exec "$REPO_DIR/.venv/bin/python" "$REPO_DIR/photoboothapp.py"` (window deliberately not launched) |
| `bash -n` all four scripts inside fresh tree | PASS | `BASH_N_ALL_EXIT=0` |
| `bash install.sh --help` dispatches args | PASS | `INSTALL_HELP_EXIT=0`, 3 flag lines found |
| Main worktree untouched | PASS | `MAIN_CONFIG_UNCHANGED=yes`, `MAIN_VENV_UNCHANGED=yes` (config.ini and `.venv/pyvenv.cfg` sha256 identical before/after); no acceptance files written there |
| Temp checkout deleted afterwards | PASS | `rm -rf /private/tmp/photobooth-accept.Tqy3sT` and helper script removed after evidence capture |

### Observation (not a failure): duplicate SDL2 classes

Importing `photoboothapp` in the fresh venv emits 17 lines like:

```
objc[...]: Class Cocoa_WindowListener is implemented in both
  .../.venv/lib/python3.12/site-packages/cv2/.dylibs/libSDL2-2.0.0.dylib
  .../.venv/lib/python3.12/site-packages/kivy/.dylibs/SDL2
  This may cause spurious casting failures and mysterious crashes.
```

This is **pre-existing in the project `.venv`** (same 17 lines when importing
`photoboothapp` there), i.e. a consequence of `opencv-contrib-python` bundling
SDL2 next to Kivy's SDL2, not something the fresh install introduced. Import
still exits 0. It is a runtime risk to keep in mind for the still-unverified
Kivy window launch; it is not evidence of a working or failing window.

## Docs accuracy check (read-only)

Mechanical checks that pass:

- All relative Markdown links in `README.md` (11), `INSTALLATION.md` (3) and
  `docs/MACOS.md` (4) resolve; `docs/CAMERA.md` exists in the committed tree.
- Every file/command named in the macOS docs exists: `install.sh`,
  `install-macos.sh`, `run-photobooth.command`, `bootstrap.sh`, all
  `requirements*.txt`, `config.ini`, `photoboothapp.py`.
- Documented env override `PHOTOBOOTH_PYTHON` exists; documented flags
  `--with-camera`, `--with-print`, `--gphoto2-cli` are parsed by
  `install-macos.sh`; `--help` lists them.
- Documented `[Camera]`, `[Sharing]`, `[Events]` and `[Print]` keys match the
  committed `config.ini`; documented interpreter/Homebrew/package versions match
  the real environment; `[Print] PRINTER = None` (= printing disabled) confirmed.
- The fresh install itself proves the docs' claims that the base install needs no
  gphoto2/pycups, that reinstalling preserves config/photos, and that
  `run-photobooth.command` is a plain `.venv/bin/python photoboothapp.py`
  launcher with no install-on-launch step.

Findings (do not edit here; list for the doc owners):

1. **Inaccurate — `docs/MACOS.md:139-140`**: "Kivy opens a desktop window; press
   `Esc` or use the app's Home/quit controls to exit." Reality:
   `photoboothapp.py:22` sets `KivyConfig.set('kivy', 'exit_on_escape', '0')`, and
   `libs/screens.py:174-180` treats ESC explicitly as "kiosk keyboard back/home,
   never quit Kivy". There is no in-app quit control found. Suggested wording:
   "Close the Kivy window (or quit the Terminal process) to stop the app; ESC is
   deliberately a back-to-start key, not a quit key." The "no window was launched"
   caveat in the unverified list should stay.
2. **Stale — `docs/MACOS.md:54-56`**: the "What is not verified" bullet still says
   "A real fresh install by `install-macos.sh` on a clean checkout ... was not
   reinstalled". This acceptance now verifies that exact check in an isolated
   `git archive HEAD` copy; the bullet (and its tests-only explanation) should be
   updated to "verified 2026-10-30 at 07a7a21 (see this report)". The other
   unverified bullets (window launch, permissions, hardware, printer, phone) stay.
3. **Stale/needs evidence — `docs/MACOS.md:243-250`** ("Verification results
   recorded for this port"): still says "Not run: real installer execution" and
   quotes "524 passed (20 test files at that moment...)". The suite has grown since
   (concurrent work); replace the historical count and "Not run" line with a
   pointer to this acceptance report plus the real fresh-install result.
4. **Unclear — `docs/MACOS.md:216`**: "`[Sharing] PORT` is not occupied (change it
   in both places)". On macOS there is only one place: the `[Sharing] PORT` value
   in `config.ini` feeds both the Flask bind and the generated QR URL
   (`photoboothapp.py:72/100`, `libs/sharing.py:231-252`). Suggested wording:
   "change `[Sharing] PORT` in `config.ini` and restart".
5. **Repo UX (not a docs file) — `libs/gphoto2.py:16-19`**: the `_INSTALL_HINT`
   tells users to run `pip install python-gphoto2`, but the PyPI distribution is
   named `gphoto2` (`python-gphoto2` 404s on PyPI). The graceful-import path itself
   is fine (validation showed `binding_available=False`); only the remediation text
   is wrong. Route to camera-eng: install command should be
   `.venv/bin/python -m pip install gphoto2==2.6.4`.
6. **Pre-existing — `README.md:115-116`**: "Tested on: macOS Sonoma/Sequoia" is
   stale for this port (host is macOS 27.0.1) and no real launch/window run has
   happened yet; either update the list or qualify it as unverified.

## Remaining real-run gaps (unchanged)

Not covered by this acceptance, still needs a human/hardware run: Kivy window
launch (Terminal and Finder double-click), fullscreen/clean exit and the SDL2
duplicate risk, Camera and Local Network permission prompts, Sony ZV-E10
tethering/preview/stills, webcam capture, phone LAN QR download, `pycups` print
build + physical printer, Homebrew `gphoto2` CLI (`--gphoto2-cli`), Intel-Mac
paths, packaged/signed `.app`.
