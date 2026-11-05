# Implementation contracts — macOS PhotoBooth (branch `macos-photobooth`)

Authoritative plans (read before your task):

- `/Users/rejuvenation/Data C (General)/Projects/Personal/Photobooth/2026-10-30-macos-photobooth-plan.md`
- `/Users/rejuvenation/Data C (General)/Projects/Personal/Photobooth/2026-10-30-lumabooth-feature-plan.md`

All work happens in this worktree. Do not touch the original checkout
`/Users/rejuvenation/py-photobooth-simple` or the LumaBooth Whisky installation.

## Environment

- Worktree: `/Users/rejuvenation/py-photobooth-simple-macos` (git branch `macos-photobooth`)
- Python: `.venv/bin/python` (3.12.14, arm64). Installed: Kivy 2.3.1, OpenCV 5.0.0,
  numpy 2.5.4, Flask 3.1.3, pytest 9.2.0, python-gphoto2 2.6.4 (bundled libgphoto2 2.5.34),
  qrcode, Pillow, psutil 7.2.2, lxml. No `gphoto2` CLI/Homebrew lib installed; no Sony attached.
- Baseline: `.venv/bin/python -m pytest -q` → 19 passed (safe collection via `pytest.ini`
  + `test/conftest.py`; hardware scripts excluded). Keep it green.
- Test env only: never open a real camera/microphone, never send email/HTTP/WhatsApp, never
  touch `DCIM/` outside `tmp_path`, never run apt-get/sudo/brew installs, never delete user data.
- Commit your own scoped files with `git add <files>; git commit`. If `index.lock` collides
  with another agent, wait 2 s and retry. Never `git add -A`, reset, checkout, stash, or clean.
- Do not edit files outside your write scope. `libs/config.py`, `photoboothapp.py`,
  `libs/screens.py`, `libs/kivywidgets.py`, `libs/template_collage.py`, `templates/`,
  `translations/` are Lead-owned. If you need a change there, message the Lead with the exact
  function/signature wanted.
- UI/UX: reuse existing widgets/theme; no template catalogue copied from LumaBooth, no vendor
  artwork. Keep it honest: an unconfigured provider must render as "not configured".

## Product increment (first useful release)

Sony preview + real stills (mock-tested; hardware pending), event settings + selectable
layouts, guest review/share screen, session-scoped QR download, configured public link +
guest-initiated WhatsApp handoff + email delivery with a durable restart-safe outbox.
GIF/video/segmentation/advanced print are explicitly later; do not build them now unless told.

## Storage layout

`DCIM/events/<event_id>/event.json`
`DCIM/events/<event_id>/assets/...`
`DCIM/events/<event_id>/sessions/<session_id>/session.json`
`DCIM/events/<event_id>/sessions/<session_id>/originals/NN.<ext>` (untouched camera output)
`DCIM/events/<event_id>/sessions/<session_id>/working/NN.jpg` (cropped/filtered copy)
`DCIM/events/<event_id>/sessions/<session_id>/outputs/collage.jpg`
`DCIM/events/active_event.json` (operator-selected active event)
`DCIM/save/<YYYYmmdd_HHMMSS>/` stays the legacy/output directory (USB export + old gallery).

IDs: `uuid4().hex`, validated `^[0-9a-f]{32}$`. Any path built from an ID or asset name must
reject absolute paths, `..`, separators where not expected. JSON writes are atomic
(temp file in same dir + `os.replace`), UTF-8. A failed write must leave the previous file.

## Module interfaces (exact; web layer and Lead integration code consume these)

### `libs/events.py` (owner: sessions-eng)

```python
EventStore(root: str | Path)          # root = DCIM/events
.list_events() -> list[dict]
.get_event(event_id: str) -> dict            # FileNotFoundError/ValueError on bad/missing
.create_event(name: str, settings: dict | None = None, branding: dict | None = None) -> dict
.duplicate_event(event_id: str, name: str | None = None) -> dict
.save_event(event: dict) -> dict             # validates schema/version/id; atomic
.delete_event(event_id: str) -> None         # only if no sessions dir content? tests only
.get_active_event_id() -> str | None
.set_active_event_id(event_id: str | None) -> None
```

Event dict: `schema_version: 1`, `id`, `name`, `created_at`, `updated_at`,
`settings` (dict with at least `templates: [template file names]`, `countdown: int`,
`filters: bool`, `share_enabled: bool`, `print_enabled: bool`,
`public_gallery: bool`), `branding` (`title`, `subtitle`, `accent_color`, `logo`),
`assets: {}`. Unknown extra keys survive load/save. Timestamps ISO-8601 UTC.

### `libs/sessions.py` (owner: sessions-eng)

```python
class StaleSessionError(RuntimeError)
class SessionStore(events_root)               # root = DCIM/events
.start(event: dict, format_name: str, device: dict) -> Session
.get(event_id: str, session_id: str) -> Session
.find(session_id: str) -> Session            # scan events; used by token resolution
.list_sessions(event_id: str, limit=50) -> list[dict]
.legacy_sessions(save_dir: str) -> list[dict] # timestamp dirs; dict(id, path, created_at, legacy=True)
```

`Session` (in-memory handle + `session.json`):
- attributes: `id`, `event_id`, `event_snapshot` (frozen copy of event dict at start),
  `directory`, `status` (`active|completed|abandoned`), `format`, `generation` (int)
- `next_original_path(index: int, ext='jpg') -> Path` (originals/NN.ext)
- `next_working_path(index: int, ext='jpg') -> Path`
- `output_path(name: str) -> Path` (outputs/name)
- `add_output(kind: str, path: str|Path) -> None` (stores relative path)
- `guard(generation: int) -> None` raises StaleSessionError when stale/completed/abandoned
- `complete()`, `abandon()`, `save()`
- Plain `dict` access to the manifest via `session.data` for integrations.

`session.json`: `schema_version, id, event_id, event_snapshot, created_at, updated_at,
status, format, device, captures: [{original, working}], outputs: [{kind, path}],
generation, share: {token, created_at, expires_at, revoked}, deliveries: [job_id]`.
A late result from a previous session/generation must never be written into another session.

### `libs/sharing.py` (owner: sharing-eng)

```python
UNCONFIGURED = 'unconfigured'
build_lan_share_url(port: int, base_url: str | None = None) -> str | None
# returns 'http://<lan-ip>:<port>' without trailing slash; None when no usable LAN route.
# base_url wins after validation (absolute http(s), no credentials, no path/query? keep path allowed free).
resolve_share_base(port: int, mode: str, configured_base_url: str | None) -> str | None
classify_share_url(url: str | None) -> 'local' | 'public' | 'unconfigured'
hotspot_wifi_payload(name='PhotoBooth') -> str   # unchanged legacy Pi payload
session_share_url(base: str, token: str) -> str  # f'{base}/s/{token}'
validate_base_url(value: str | None) -> str | None  # ValueError on invalid
```

`auto` mode = LAN on Darwin, hotspot on Linux. Do not hardcode `en0` or external HTTP calls;
prefer the routed source address (`UDP connect` trick, no packet sent) then psutil fallback;
exclude loopback/link-local; ambiguity/no route → None (caller shows "sharing unavailable").

### `libs/guest_access.py` (owner: sharing-eng)

```python
class GuestAccessStore(path: str | Path)  # single JSON file, atomic, thread-lock
.create(session_id: str, event_id: str, ttl_seconds: int = 86400) -> str  # opaque token
.resolve(token: str) -> dict | None   # None when unknown/expired/revoked; dict has session_id/event_id/expires_at
.revoke(token: str) -> None
.revoke_session(session_id: str) -> int
.rotate(session_id: str, event_id: str, ttl_seconds: int = 86400) -> str  # revoke old + new token
```
Tokens `secrets.token_urlsafe(24)`, validated `^[A-Za-z0-9_-]{16,64}$`. Never encode paths.

### `libs/delivery.py` (owner: sharing-eng)

Durable outbox keyed by `session_id + output + channel + recipient` (idempotent enqueue):
```python
CHANNELS = ('email', 'whatsapp', 'public_link')
STATES = ('queued', 'attempting', 'accepted', 'delivered', 'failed', 'uncertain', 'cancelled')
class Outbox(path)  # JSON, atomic, thread-lock, survives restart
.enqueue(channel: str, session_id: str, output_path: str, *, recipient=None,
         link=None, payload=None, session_token=None, event_id=None) -> dict
.jobs() -> list[dict]; .get(job_id); .pending() -> list[dict]
.claim_next(now=None) -> dict | None
.mark_accepted(job_id, provider_ref=None) / .mark_delivered(job_id) /
.mark_failed(job_id, error, permanent=False) / .mark_uncertain(job_id, error) /
.cancel(job_id) / .retry(job_id)      # retry only failed/uncertain by explicit operator action
```
Worker: `class DeliveryWorker(outbox, adapters, interval=5.0)` with `start()/stop()/run_once()`;
bounded exponential backoff, max attempts (configurable), no blind resend after uncertain.
Adapters: `EmailAdapter(settings)` (stdlib `smtplib`; `available()` False without config;
sends render output as attachment), `WhatsAppHandoff` (builds `https://wa.me/?text=...`,
state is *handoff offered*, never claim delivery), `PublicLink` (validated configured base URL
`PUBLIC_BASE_URL` + token link; optional `upload_file()` via `urllib` PUT when
`PUBLIC_UPLOAD_URL` set). Secrets come from env vars named in config, never event JSON/logs.
Failed online delivery must not delete the photo or drop queue state across app restarts.

### Camera (owner: camera-eng)

`libs/camera_settings.py`: frozen dataclass `CameraSettings(backend='auto', model=None,
port=None, opencv_index=-1)` + `validate_camera_settings(settings, available_backends)`;
`CameraBackendError`.
`libs/gphoto2.py` keeps the compatibility interface from the camera-foundation plan Task 2
(`cameraList`, `camera`, `cameraFile`, `cameraConfig`, `libgphoto2error`), rebuilt on
`import gphoto2` (no ctypes), owned bytes, idempotent `close()`, no import-time device access.
`libs/device_utils.py`: `DeviceUtils.__init__(..., camera_settings: CameraSettings | None = None)`
and explicit selection policy: `auto` = one capable gPhoto camera for BOTH preview and capture,
else OpenCV only when no tethered camera present; explicit gphoto2/model/port never falls back;
explicit opencv uses `cv2.VideoCapture(index, cv2.CAP_AVFOUNDATION)` on Darwin; busy/failed
tethered camera → actionable error, never built-in fallback; same object serves preview+capture.
Selection passed through startup, reconnect and reset by the Lead.

### Flask web layer (owner: web-eng, owner of `libs/web_server.py` + `web/`)

Constructor gains optional injected stores (no import-time side effects):
`events_store=None, sessions_store=None, guest_access=None, outbox=None, delivery_worker=None,
sharing_config=None`. All new routes must work with fakes in tests via Flask test client.
Guest routes (token-scoped only):
`GET /s/<token>` share page; `GET /s/<token>/photo`; `GET /s/<token>/download`;
`POST /s/<token>/email` (enqueue durable email job; honest "queued"/"not configured");
`GET /s/<token>/whatsapp` (302 to wa.me handoff with public/LAN link only when configured,
otherwise a clear unavailable state). Expired/revoked/unknown token → 404/410 page, no data.
Operator routes (existing admin session required): `/admin/events` page, `/api/events`
GET/POST, `/api/events/<id>` GET/PUT, `/api/events/<id>/duplicate` POST,
`/api/events/<id>/activate` POST. Legacy gallery/image/download routes require admin login when
`[Sharing] PUBLIC_GALLERY` is false (default); `/s/<token>` is always public. No guest route may
read a filesystem path from input, enumerate sessions, or reach `/admin`. Add security tests:
cross-session token access, traversal names, admin redirect, no path in HTML/JSON.

## Config keys (Lead adds getters in `libs/config.py`)

```ini
[Camera]  BACKEND=auto|gphoto2|opencv|picamera2 ; MODEL ; PORT ; OPENCV_INDEX=-1
[Sharing] MODE=auto|lan|hotspot ; PORT=5000 ; BASE_URL= ; PUBLIC_GALLERY=False
          TOKEN_TTL_HOURS=24 ; WHATSAPP_ENABLED=True ; EMAIL_ENABLED=False
          SMTP_HOST/SMTP_PORT/SMTP_USER/SMTP_PASSWORD_ENV/EMAIL_FROM
          PUBLIC_UPLOAD_URL/PUBLIC_UPLOAD_TOKEN_ENV
[Events]  DATA_DIRECTORY=./DCIM/events ; ACTIVE_EVENT=
```
Defaults must keep legacy Linux/Pi behavior documented; macOS default sharing mode auto=LAN.

## Reporting

At each milestone and at completion send the Lead one concise `send_message`:
status, files, commit range, tests run + exact result, interface deviations, blockers,
and the next step. Do not claim hardware/providers verified unless physically verified.
