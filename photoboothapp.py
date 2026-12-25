#!/usr/bin/python3

import os
import shutil
import subprocess
import sys
import tempfile
import signal
import threading
import time
import traceback
from pathlib import Path
from datetime import datetime, timedelta, timezone

from libs import app_paths
from libs.instance_lock import InstanceLock
from libs.version import APP_VERSION

# The headless self-test must not be parsed by Kivy's argv handling (unknown option
# aborts with exit 2 before our entry point runs). This env var disables Kivy args.
if '--self-test' in sys.argv:
    os.environ['KIVY_NO_ARGS'] = '1'

# Packaged GUI verification for the in-app desktop layout editor (no browser).
_EDITOR_CHECK = '--editor-check' in sys.argv
_DESKTOP_CHECK = '--desktop-check' in sys.argv
_CAMERA_CHECK = '--camera-check' in sys.argv
_RECOVERY_WRITE = '--recovery-check-write' in sys.argv
_RECOVERY_READ = '--recovery-check-read' in sys.argv
_LIVE_SESSION_CHECK = '--live-session-check' in sys.argv
_OPERATOR_CHECK = '--operator-check' in sys.argv
_OPERATOR_SCREENSHOT = '--operator-screenshot' in sys.argv
_DEFER_INITIAL_CAMERA = not (
    _EDITOR_CHECK or _DESKTOP_CHECK or _CAMERA_CHECK or _RECOVERY_WRITE
    or _RECOVERY_READ or _LIVE_SESSION_CHECK or _OPERATOR_CHECK
    or _OPERATOR_SCREENSHOT)
if (_EDITOR_CHECK or _DESKTOP_CHECK or _CAMERA_CHECK or _RECOVERY_WRITE
        or _RECOVERY_READ or _LIVE_SESSION_CHECK or _OPERATOR_CHECK
        or _OPERATOR_SCREENSHOT):
    os.environ['KIVY_NO_ARGS'] = '1'


def _editor_check_output_dir(flag='--editor-check'):
    try:
        index = sys.argv.index(flag)
        value = sys.argv[index + 1] if index + 1 < len(sys.argv) else ''
    except ValueError:
        value = ''
    if value and not value.startswith('-'):
        return os.path.abspath(value)
    return tempfile.mkdtemp(prefix='infibooth-editor-check-')

# Read-only bundle resources vs writable user data (repo root for both in development).
RESOURCE_ROOT = app_paths.resource_root()
DATA_ROOT = app_paths.data_root()
PROJECT_ROOT = RESOURCE_ROOT
LOG_DIRECTORY = app_paths.logs_dir()

from kivy.config import Config as KivyConfig
if 'KIVY_NO_FILELOG' not in os.environ:
    LOG_DIRECTORY.mkdir(parents=True, exist_ok=True)
    # Disable before setting name/dir so Kivy does not open an orphan kivy_*.txt file.
    KivyConfig.set('kivy', 'log_enable', '0')
    KivyConfig.set('kivy', 'log_level', 'info')
    KivyConfig.set('kivy', 'log_name', 'photobooth_%y-%m-%d_%_.txt')
    KivyConfig.set('kivy', 'log_dir', str(LOG_DIRECTORY))
    KivyConfig.set('kivy', 'log_maxfiles', '40')
    KivyConfig.set('kivy', 'log_enable', '1')
KivyConfig.set('kivy', 'exit_on_escape', '0')
KivyConfig.set('input', 'mouse', 'mouse,disable_multitouch')

# os.environ['KIVY_NO_CONSOLELOG'] = '1'
from kivy.app import App
from kivy.clock import Clock
from kivy.core.text import LabelBase
from kivy.core.window import Window
from kivy.logger import Logger
from kivy.uix.screenmanager import FadeTransition

APP_FONT = RESOURCE_ROOT / 'assets' / 'fonts' / 'Montserrat-Regular.ttf'
LabelBase.register(
    name='Roboto',
    fn_regular=str(APP_FONT),
    fn_bold=str(APP_FONT),
    fn_italic=str(APP_FONT),
    fn_bolditalic=str(APP_FONT),
)

from libs.config import Config
from libs.device_utils import CameraReleaseError, DeviceUtils, PrinterStatusError
from libs.file_utils import FileUtils
from libs.i18n import I18n
from libs.screens import ScreenMgr
from libs.ringled import RingLed
from libs.stats_store import StatsStore
from libs.template_collage import load_templates
from libs.usb_transfer import UsbTransfer

# Lazily populated on first WebServer startup so importing photoboothapp stays free of Flask.
WebServer = None

RINGLED = None

def signal_handler(sig, frame):
    print("\nCtrl+C detected. Exiting gracefully...")
    if RINGLED:
        RINGLED.clear()
    sys.exit(0)
signal.signal(signal.SIGINT, signal_handler)

class PhotoboothApp(App):
    # Visible product name (window/menu title). Internal identifiers stay unchanged.
    title = 'InfiBooth'

    def __init__(self, **kwargs):
        global RINGLED
        Logger.info('PhotoboothApp: __init__().')
        super(PhotoboothApp, self).__init__(**kwargs)

        # First run of the packaged app seeds config/templates into the writable data root.
        app_paths.seed_user_data()

        # A second instance must not own the camera or write this library concurrently.
        self._instance_lock = InstanceLock(app_paths.data_root() / '.infibooth.lock')
        if not self._instance_lock.acquire():
            owner = self._instance_lock.owner_pid()
            message = (
                'InfiBooth is already running. Close the other window before launching '
                'again so one booth owns the camera and photo library.'
            )
            Logger.critical('PhotoboothApp: %s (owner pid=%s)', message, owner)
            self._show_already_running(message)
            raise SystemExit(2)

        # Load configuration
        config = Config()
        self.FULLSCREEN = config.get_fullscreen()
        self.LANGUAGE = config.get_language()
        self.SHARE = config.get_share()
        self.WEB_PORT = config.get_web_port()
        self.STARTSCREEN_BACKGROUND_IMAGE = config.get_startscreen_background_image()
        self.STARTSCREEN_TEXT_COLOR = config.get_startscreen_text_color()
        self.STARTSCREEN_SHOW_TITLE = config.get_startscreen_show_title()
        self.STARTSCREEN_SHOW_INSTRUCTIONS = config.get_startscreen_show_instructions()
        self.FILTERS = config.get_filters()
        self.PREVIEW_BLUR_REFRESH_FRAMES = config.get_preview_blur_refresh_frames()
        self.BLUR_CAMERA = config.get_blur_camera()
        self.BLUR_IMAGES = config.get_blur_images()
        self.BLUR_COLLAGE = config.get_blur_collage()
        self.COUNTDOWN = config.get_countdown()
        self.CAPTURE_TIMEOUT = config.get_capture_timeout()
        self.PROCESSING_TIMEOUT = config.get_processing_timeout()
        self.DCIM_DIRECTORY = config.get_dcim_directory()
        self.PHOTO_EXPORT_DIRECTORY = config.get_photo_export_directory()
        self.DISK_MIN_FREE_GB = config.get_disk_min_free_gb()
        self.DISK_MAX_USED_PERCENT = config.get_disk_max_used_percent()
        self.SAVE_TIMEOUT = config.get_save_timeout()
        self.PRINTER_WAIT_TIMEOUT = config.get_printer_wait_timeout()
        self.USB_EXPORT = config.get_usb_export_enabled()
        self.USB_MIN_FREE_GB = config.get_usb_min_free_gb()
        self.USB_COPY_TIMEOUT = config.get_usb_copy_timeout()
        self.PRINTER = config.get_printer()
        self.MAX_PRINTS = config.get_max_prints()
        self.CALIBRATION = config.get_calibration()
        self._dslr_liveview_params = config.get_dslr_liveview_params()
        self._dslr_capture_params = config.get_dslr_capture_params()
        self.RECLAIM_PTP_DAEMON = config.get_reclaim_ptp_daemon()
        self._log_retention_days = config.get_log_retention_days()
        self._log_max_files = config.get_log_max_files()
        self.SHARING_MODE = config.get_sharing_mode()
        self.SHARE_BASE_URL = config.get_share_base_url()
        self.PUBLIC_GALLERY = config.get_public_gallery()
        self.TOKEN_TTL_HOURS = config.get_share_token_ttl_hours()
        self.WHATSAPP_ENABLED = config.get_whatsapp_enabled()
        self.EMAIL_ENABLED = config.get_email_enabled()
        self.EMAIL_SETTINGS = config.get_email_settings()
        self.FRAMEDAYS_SHARE_URL = config.get_framedays_share_url()
        self.FRAMED_SYNC_DIRECTORY = config.get_framed_sync_directory()
        self.PUBLIC_UPLOAD_SETTINGS = config.get_public_upload_settings()
        self.EVENTS_DIRECTORY = config.get_events_directory()
        self.ACTIVE_EVENT_OVERRIDE = config.get_active_event_override()
        try:
            self._camera_settings = config.get_camera_settings()
            self._camera_settings_error = None
        except Exception as exc:
            self._camera_settings = None
            self._camera_settings_error = str(exc) or exc.__class__.__name__
            Logger.error('PhotoboothApp: invalid camera configuration: %s', self._camera_settings_error)
        self.i18n = I18n(self.LANGUAGE)
        self.APP_VERSION = APP_VERSION

        self._rotate_logs()
        self._log_rotation_clock = Clock.schedule_interval(lambda _dt: self._rotate_logs(), 3600.0)
        
        # Initialize RingLed if enabled in config
        if config.get_ringled():
            RINGLED = RingLed(num_pixels=12)
            Logger.info('PhotoboothApp: RingLed enabled')
        else:
            Logger.info('PhotoboothApp: RingLed disabled')

        # Assign local variables
        self.sm = None
        self._requested_screen = None
        self._requested_kwargs = None
        self.pending_photo_tasks = []
        self._pending_photo_error = None
        self._pending_photo_started_at = None
        self._pending_photo_lock = threading.Lock()
        self.last_saved_session_directory = None
        self.processes = []
        self._process_lock = threading.Lock()
        self._process_state = {
            'kind': None,
            'token': 0,
            'error': None,
            'traceback': None,
            'started_at': None,
            'finished_at': None,
        }
        self._process_token = 0
        self._device_reconnect_lock = threading.Lock()
        self._device_reconnecting = False
        self._device_reconnect_last_attempt = 0
        self._print_state_uncertain = False
        self.usb_transfer = None
        self.ringled = RINGLED
        self._camera_init_error = None
        self._defer_initial_camera = _DEFER_INITIAL_CAMERA
        self._camera_init_state = 'connecting' if _DEFER_INITIAL_CAMERA else 'starting'
        self.devices = None
        if not _DEFER_INITIAL_CAMERA:
            self._connect_camera_blocking()
        
        # Load templates from JSON files
        self.print_formats = load_templates()
        
        # Check if templates were loaded
        if len(self.print_formats) == 0:
            Logger.error('No templates found in templates/ directory!')
            raise Exception('No templates found. Please ensure template JSON files exist in the templates/ directory.')

        # Event / session / sharing integration state. Stores are attached once their
        # modules are available; helpers below tolerate the unconfigured state.
        self.active_event = None
        self.event_store = None
        self.session_store = None
        self.guest_access = None
        self.delivery_outbox = None
        self.delivery_worker = None
        self._active_session = None
        self._session_tmp_directory = None
        self._capture_serial = 0
        self._operator_format_idx = None
        self._last_operator_capture = {
            'running': False, 'source': None, 'capture_index': None,
            'error': None,
        }
        self._share_state = None

        # Create required directories
        self.tmp_directory = os.path.join(self.DCIM_DIRECTORY, 'tmp')
        self.save_directory = os.path.join(self.DCIM_DIRECTORY, 'save')
        if not os.path.exists(self.DCIM_DIRECTORY): os.makedirs(self.DCIM_DIRECTORY)
        if not os.path.exists(self.tmp_directory): os.makedirs(self.tmp_directory)
        if not os.path.exists(self.save_directory): os.makedirs(self.save_directory)
        self.stats_store = StatsStore(
            os.path.join(self.save_directory, '.stats.json'),
            max_prints=self.MAX_PRINTS,
        )
        self._init_event_session_stores(config)

        # Start USB transfer
        if self.USB_EXPORT:
            self.usb_transfer = UsbTransfer(
                self, self.save_directory, min_free_gb=self.USB_MIN_FREE_GB,
                copy_timeout=self.USB_COPY_TIMEOUT,
            )
            self.usb_transfer.start()
        else:
            Logger.info('PhotoboothApp: USB export disabled')
        
        # Defer Flask/WebServer startup past the first frame so startup stays fast.
        self._web_server_config = config
        self.web_server = None

        self._log_disk_space('startup')
        if self.is_disk_space_critical():
            self._requested_screen = ScreenMgr.ERROR
            self._requested_kwargs = self._disk_maintenance_kwargs()
        if self._camera_init_error or self._camera_settings_error:
            self._requested_screen = ScreenMgr.ERROR
            self._requested_kwargs = {
                'message': self._camera_init_error or self._camera_settings_error,
                'show_continue': False,
                'show_restart': True,
            }
        if _EDITOR_CHECK:
            # Camera absence must not block layout editing / editor verification.
            self._requested_screen = ScreenMgr.LAYOUT_EDITOR
            self._requested_kwargs = {}
        if _DESKTOP_CHECK:
            self._requested_screen = ScreenMgr.START
            self._requested_kwargs = {}
        if _CAMERA_CHECK:
            self._requested_screen = ScreenMgr.START
            self._requested_kwargs = {}
        if _RECOVERY_WRITE:
            self._requested_screen = ScreenMgr.LAYOUT_EDITOR
            self._requested_kwargs = {}
        if _RECOVERY_READ:
            self._requested_screen = ScreenMgr.START
            self._requested_kwargs = {}
        if _LIVE_SESSION_CHECK:
            self._requested_screen = ScreenMgr.START
            self._requested_kwargs = {}
        if _OPERATOR_CHECK or _OPERATOR_SCREENSHOT:
            self._requested_screen = ScreenMgr.OPERATOR_WORKSPACE
            self._requested_kwargs = {}
        # Normal operator launch: always the workspace. Camera absence is shown there
        # (authoring/history/saving stay available); disk-critical keeps maintenance.
        if not (_EDITOR_CHECK or _DESKTOP_CHECK or _CAMERA_CHECK or _RECOVERY_WRITE
                or _RECOVERY_READ or _LIVE_SESSION_CHECK):
            if not self.is_disk_space_critical():
                self._requested_screen = ScreenMgr.OPERATOR_WORKSPACE
                self._requested_kwargs = {}
        self._log_runtime_snapshot('startup')

    def build(self):
        Logger.info('PhotoboothApp: build().')
        # The Kivy window exists by build time; enter fullscreen before the screen
        # manager constructs operator widgets so typography scales to the display.
        from libs import ui_v2
        if self.FULLSCREEN:
            try:
                Window.fullscreen = True
            except Exception:
                pass
        ui_v2.refresh_font_scale()
        initial_screen = self._requested_screen or ScreenMgr.OPERATOR_WORKSPACE
        self.sm = ScreenMgr(
            self,
            initial_screen=initial_screen,
            transition=FadeTransition(duration=0.08),
        )
        if self._requested_screen and self._requested_kwargs:
            self.sm.current_screen.on_entry(self._requested_kwargs)
        else:
            self.sm.current_screen.on_entry()
        if getattr(self, 'web_server', None) is None and getattr(self, '_web_server_config', None) is not None:
            Clock.schedule_once(lambda _dt: self._start_deferred_web_server(), 0.05)
        # Keep the screen manager (and therefore every screen/widget) matched to the
        # window; screens that size from Window.* still work, but layout-driven screens
        # such as the desktop layout editor need a real parent size.
        self.sm.size = Window.size
        Window.bind(size=self._on_window_size_changed)
        Window.bind(on_request_close=self._on_request_close)
        Window.bind(on_drop_file=self._on_drop_file)
        if _EDITOR_CHECK:
            self._editor_check_dir = _editor_check_output_dir()
            Clock.schedule_once(self._start_editor_check, 0.8)
        if _DESKTOP_CHECK:
            self._desktop_check_dir = _editor_check_output_dir('--desktop-check')
            Clock.schedule_once(self._start_desktop_check, 0.8)
        if _CAMERA_CHECK:
            self._camera_check_dir = _editor_check_output_dir('--camera-check')
            Clock.schedule_once(self._start_camera_check, 1.0)
        if _RECOVERY_WRITE or _RECOVERY_READ:
            flag = '--recovery-check-write' if _RECOVERY_WRITE else '--recovery-check-read'
            self._recovery_check_dir = _editor_check_output_dir(flag)
            Clock.schedule_once(self._start_recovery_check, 1.0)
        if _LIVE_SESSION_CHECK:
            self._live_session_check_dir = _editor_check_output_dir('--live-session-check')
            Clock.schedule_once(self._start_live_session_check, 1.0)
        if _OPERATOR_CHECK:
            self._operator_check_dir = _editor_check_output_dir('--operator-check')
            Clock.schedule_once(self._start_operator_check, 1.0)
        if _OPERATOR_SCREENSHOT:
            self._operator_screenshot_dir = _editor_check_output_dir('--operator-screenshot')
            Clock.schedule_once(self._start_operator_screenshots, 1.0)
        if self._defer_initial_camera:
            Clock.schedule_once(self._start_initial_camera_connect, 0.1)
        quit_after = os.environ.get('PHOTOBOOTH_AUTO_QUIT_SECONDS', '').strip()
        if quit_after:
            try:
                Clock.schedule_once(lambda _dt: self.stop(), max(0.5, float(quit_after)))
            except ValueError:
                Logger.warning('PhotoboothApp: invalid PHOTOBOOTH_AUTO_QUIT_SECONDS=%r', quit_after)
        return self.sm

    def _on_window_size_changed(self, window, size):
        if getattr(self, 'sm', None) is not None:
            self.sm.size = size

    def _start_operator_screenshots(self, dt):
        try:
            from libs.operator_screenshot_mode import run_operator_screenshots
            run_operator_screenshots(self, self._operator_screenshot_dir)
        except Exception as exc:
            Logger.error('PhotoboothApp: operator screenshots failed: %s', exc)
            Logger.error(traceback.format_exc())
            self.exit_code = 1
            Clock.schedule_once(lambda _dt: self.stop(), 0.3)

    def _start_operator_check(self, dt):
        Logger.info('PhotoboothApp: starting operator workspace fake-camera check in %s',
                    self._operator_check_dir)
        try:
            from libs.operator_check_mode import run_operator_check
            run_operator_check(self, self._operator_check_dir)
        except Exception as exc:
            Logger.error('PhotoboothApp: operator check crashed: %s', exc)
            Logger.error(traceback.format_exc())
            self.exit_code = 1
            Clock.schedule_once(lambda _dt: self.stop(), 0.3)

    def _start_live_session_check(self, dt):
        Logger.info('PhotoboothApp: starting live session check in %s', self._live_session_check_dir)
        try:
            from libs.live_session_check import run_live_session_check
            self.exit_code = run_live_session_check(self, self._live_session_check_dir)
        except Exception as exc:
            Logger.error('PhotoboothApp: live session check crashed: %s', exc)
            Logger.error(traceback.format_exc())
            self.exit_code = 1
        Clock.schedule_once(lambda _dt: self.stop(), 0.3)

    def _start_recovery_check(self, dt):
        try:
            if _RECOVERY_WRITE:
                from libs.recovery_check_mode import run_recovery_write
                self.exit_code = run_recovery_write(self, self._recovery_check_dir)
            else:
                from libs.recovery_check_mode import run_recovery_read
                self.exit_code = run_recovery_read(self, self._recovery_check_dir)
        except Exception as exc:
            Logger.error('PhotoboothApp: recovery check crashed: %s', exc)
            Logger.error(traceback.format_exc())
            self.exit_code = 1
        Clock.schedule_once(lambda _dt: self.stop(), 0.3)

    def _start_camera_check(self, dt):
        Logger.info('PhotoboothApp: starting packaged camera check in %s', self._camera_check_dir)
        try:
            from libs.camera_check_mode import run_camera_check
            self.exit_code = run_camera_check(self, self._camera_check_dir)
        except Exception as exc:
            Logger.error('PhotoboothApp: camera check crashed: %s', exc)
            Logger.error(traceback.format_exc())
            self.exit_code = 1
        Clock.schedule_once(lambda _dt: self.stop(), 0.3)

    def _start_desktop_check(self, dt):
        Logger.info('PhotoboothApp: starting desktop event/editor check in %s', self._desktop_check_dir)
        try:
            from libs.desktop_check import run_desktop_check
            self.exit_code = run_desktop_check(self, self._desktop_check_dir)
        except Exception as exc:
            Logger.error('PhotoboothApp: desktop check crashed: %s', exc)
            Logger.error(traceback.format_exc())
            self.exit_code = 1
        Clock.schedule_once(lambda _dt: self.stop(), 0.3)

    def _start_editor_check(self, dt):
        Logger.info('PhotoboothApp: starting desktop editor check in %s', self._editor_check_dir)
        try:
            from libs.layout_editor_check import run_editor_check
            screen = self.sm.get_screen(ScreenMgr.LAYOUT_EDITOR)
            self.exit_code = run_editor_check(self, screen, self._editor_check_dir)
        except Exception as exc:
            Logger.error('PhotoboothApp: editor check crashed: %s', exc)
            Logger.error(traceback.format_exc())
            self.exit_code = 1
        Clock.schedule_once(lambda _dt: self.stop(), 0.3)

    def t(self, key, default=None, **kwargs):
        return self.i18n.t(key, default=default, **kwargs)

    def _on_drop_file(self, window, filename, x=0, y=0, *args):
        """Import Finder artwork without bypassing an unfinished-session guard."""
        if self.sm.current not in (ScreenMgr.LAYOUT_EDITOR, ScreenMgr.OPERATOR_WORKSPACE):
            return False
        try:
            path = os.fsdecode(filename)
        except (TypeError, UnicodeError):
            return False

        def import_frame():
            editor = self.sm.get_screen(ScreenMgr.LAYOUT_EDITOR)
            if self.sm.current != ScreenMgr.LAYOUT_EDITOR:
                workspace = self.sm.get_screen(ScreenMgr.OPERATOR_WORKSPACE)
                workspace._open_editor('frames')
            editor.import_artwork_path(path, target='frame')

        if self.sm.current == ScreenMgr.OPERATOR_WORKSPACE:
            return self.sm.get_screen(ScreenMgr.OPERATOR_WORKSPACE)._guard_action(import_frame)
        import_frame()
        return True

    def _unbind_frame_drop(self):
        Window.unbind(on_drop_file=self._on_drop_file)

    def on_stop(self):
        """Stop every protected resource while still holding instance ownership.

        The advisory lock is intentionally NOT released here: a second app must not be
        able to acquire the library/camera while this process is still closing the
        session, workers or camera. The kernel releases the flock when the process
        exits (normal quit or crash); the lock file itself persists. Each cleanup step
        is independent so one failure cannot skip the remaining cleanup.
        """
        if getattr(self, '_shutdown_complete', False):
            return
        try:
            try:
                self._log_runtime_snapshot('shutdown')
            except Exception as exc:
                Logger.warning('PhotoboothApp: shutdown snapshot failed: %s', exc)

            cleanup_steps = (
                ('frame file drop', getattr(self, '_unbind_frame_drop', None)),
                ('operator workspace', getattr(self, '_shutdown_operator_workspace', None)),
                ('active session', getattr(self, '_abandon_session_on_shutdown',
                                           getattr(self, 'abandon_active_session', None))),
                ('ringled', getattr(getattr(self, 'ringled', None), 'clear', None)),
                ('delivery worker', getattr(getattr(self, 'delivery_worker', None), 'stop', None)),
                ('web server', getattr(getattr(self, 'web_server', None), 'stop', None)),
                ('usb transfer', getattr(getattr(self, 'usb_transfer', None), 'stop', None)),
                ('camera', getattr(getattr(self, 'devices', None), 'close', None)),
            )
            for name, cleanup in cleanup_steps:
                if not callable(cleanup):
                    continue
                try:
                    cleanup()
                except Exception as exc:
                    Logger.warning('PhotoboothApp: %s cleanup during shutdown failed: %s',
                                   name, exc)
            # Acceptance-only hook: keep the process (and therefore its flock) alive
            # briefly after cleanup so an external test can prove a second launch is
            # still refused while shutdown is finishing. No effect by default.
            hold_seconds = os.environ.get('PHOTOBOOTH_SHUTDOWN_HOLD_SECONDS', '').strip()
            if hold_seconds:
                try:
                    time.sleep(max(0.0, min(30.0, float(hold_seconds))))
                except ValueError:
                    Logger.warning('PhotoboothApp: invalid PHOTOBOOTH_SHUTDOWN_HOLD_SECONDS=%r',
                                   hold_seconds)
        finally:
            # No explicit lock release: process exit is the ownership boundary. Keeping
            # the flag makes repeated on_stop calls safe/idempotent.
            self._shutdown_complete = True

    def request_restart(self):
        """Request a clean application restart from a background thread."""
        Logger.warning('PhotoboothApp: restart requested')
        self._log_runtime_snapshot('restart_requested')
        Clock.schedule_once(lambda dt: self.stop(), 0)

    def request_transition_to(self, new_state, **kwargs):
        """
        Request a screen transition from any thread.
        """
        Clock.schedule_once(lambda dt: self.transition_to(new_state, **kwargs), 0)

    def transition_to(self, new_state, **kwargs):
        if new_state == ScreenMgr.START:
            # Returning home means this guest session is over; keep its originals.
            self.abandon_active_session()
            self._apply_pending_layout_reload()
        self.sm.current_screen.on_exit()
        self.sm.current = new_state
        self.sm.current_screen.on_entry(kwargs)

    def enter_maintenance_mode(self, message, show_continue=False, show_restart=True):
        Logger.error('PhotoboothApp: entering maintenance mode message=%s', message)
        self.request_transition_to(
            ScreenMgr.ERROR,
            message=message,
            show_continue=show_continue,
            show_restart=show_restart,
        )

    def get_current_screen_name(self):
        if self.sm is None:
            return None
        return self.sm.current

    def is_usb_copy_allowed(self):
        current_screen = self.get_current_screen_name()
        return current_screen == ScreenMgr.START

    def get_shot(self, shot_idx):
        return os.path.join(self._current_tmp_directory(), "capture-{}.jpg".format(shot_idx))

    def get_collage(self):
        return os.path.join(self._current_tmp_directory(), 'collage.jpg')

    def get_saved_collage(self):
        if not self.last_saved_session_directory:
            return None
        path = os.path.join(self.last_saved_session_directory, 'collage.jpg')
        return path if os.path.exists(path) else None

    def get_shots_to_take(self, format=0):
        """Number of unique camera captures a layout needs (repeated slots share one)."""
        template = self.print_formats[format]
        capture_count = getattr(template, 'get_capture_count', None)
        if callable(capture_count):
            return int(capture_count())
        return template.get_photos_required()

    def get_layout_previews(self, format=0):
        return [f.get_preview() for f in self.print_formats]

    def get_format_aspect_ratio(self, format_idx):
        """Aspect ratio used for preview/capture; None keeps the full camera frame.

        Layout v2 exports slots with independent crop transforms, so captures must stay
        full-frame (no first-slot crop). Legacy templates keep their existing behaviour.
        """
        template = self.print_formats[format_idx]
        capture_ratio = getattr(template, 'get_capture_aspect_ratio', None)
        if callable(capture_ratio):
            return capture_ratio()
        return template.get_aspect_ratio()

    def get_event_branding(self):
        """Branding for the active event; empty title means use the default label."""
        branding = (getattr(self, 'active_event', None) or {}).get('branding') or {}
        return {
            'title': str(branding.get('title') or '').strip() or None,
            'subtitle': str(branding.get('subtitle') or '').strip() or None,
            'accent_color': branding.get('accent_color'),
        }

    def get_available_format_indices(self):
        """Layout indices enabled for the active event (all templates when unset)."""
        formats = getattr(self, 'print_formats', []) or []
        all_indices = list(range(len(formats)))
        event = getattr(self, 'active_event', None) or {}
        enabled = (event.get('settings') or {}).get('templates') or []
        if not enabled:
            return all_indices
        by_filename = {}
        for idx, fmt in enumerate(formats):
            getter = getattr(fmt, 'get_filename', None)
            filename = getter() if callable(getter) else ''
            if not filename:
                filename = os.path.basename(getattr(fmt, '_template_path', '') or '')
            if filename:
                by_filename[filename] = idx
        indices = [by_filename[name] for name in enabled if name in by_filename]
        missing = [name for name in enabled if name not in by_filename]
        if missing:
            Logger.warning('PhotoboothApp: event templates not found, ignoring: %s', missing)
        return indices or all_indices

    def reload_layouts(self):
        """Reload layout files after the desktop editor changes/adds any.

        A running guest session keeps its frozen snapshot and layout objects; the reload
        is queued until the session ends so capture cannot switch layouts mid-session.
        """
        if self.has_active_session():
            self._pending_layout_reload = True
            Logger.info('PhotoboothApp: layout reload queued until the guest session ends')
            return
        self._pending_layout_reload = False
        try:
            self.refresh_active_event()
            self.print_formats = load_templates()
            if self.sm is not None:
                screen = self.sm.get_screen(ScreenMgr.SELECT_FORMAT)
                reload_formats = getattr(screen, 'reload_formats', None)
                if callable(reload_formats):
                    reload_formats()
            Logger.info('PhotoboothApp: reloaded %s layouts', len(self.print_formats))
        except Exception as exc:
            Logger.warning('PhotoboothApp: could not reload layouts: %s', exc)

    def _shutdown_operator_workspace(self):
        if getattr(self, 'sm', None) is None:
            return
        screen = self.sm.get_screen(ScreenMgr.OPERATOR_WORKSPACE)
        controller = getattr(screen, 'controller', None)
        if controller is not None:
            self._operator_save_in_progress_on_shutdown = controller.has_active_save_worker()
            controller.close()
            # Interactive quit is guarded; forced shutdown must also avoid racing a
            # durable save. A non-daemon worker retains the OS lock until exit.
            settled = controller.wait_for_save_worker(
                timeout=min(30.0, float(getattr(self, 'SAVE_TIMEOUT', 10))))
            self._operator_save_in_progress_on_shutdown = not settled
        guard_clock = getattr(screen, '_guard_clock', None)
        if guard_clock is not None:
            Clock.unschedule(guard_clock)
        view = getattr(screen, '_capture_view', None)
        if view is not None:
            try:
                view.on_exit()
            except Exception:
                pass

    def _abandon_session_on_shutdown(self):
        if not getattr(self, '_operator_save_in_progress_on_shutdown', False):
            self.abandon_active_session()

    def _on_request_close(self, *args):
        """One loss-prevention boundary for window close and Cmd+Q."""
        if getattr(self, 'sm', None) is None:
            return False
        screen = self.sm.current_screen
        handler = getattr(screen, '_on_request_close', None)
        if callable(handler):
            return bool(handler(*args))
        if self.sm.current == ScreenMgr.LAYOUT_EDITOR:
            invalid = False
            try:
                screen.flush_pending_edits()
            except Exception as exc:
                invalid = True
                screen.set_status(str(exc), error=True)
            model = getattr(screen, 'model', None)
            if invalid or (model is not None and getattr(model, 'dirty', False)):
                self._confirm_document_quit(screen, screen.save_layout)
                return True
        if self.sm.current == ScreenMgr.EVENT_EDITOR:
            checker = getattr(screen, 'has_unsaved_changes', None)
            if callable(checker) and checker():
                self._confirm_document_quit(screen, screen.save_current)
                return True
        return False

    def _confirm_document_quit(self, screen, save):
        if getattr(self, '_quit_overlay', None) is not None:
            return
        from libs.operator_workspace import WorkspaceOverlay

        def dismiss(*_args):
            overlay = self._quit_overlay
            self._quit_overlay = None
            if overlay is not None:
                screen.dismiss_overlay(overlay)

        def quit_after_save(*_args):
            try:
                if not save():
                    return
            except Exception as exc:
                screen.set_status(f'Could not save: {exc}', error=True)
                return
            quit_without_save()

        def quit_without_save(*_args):
            dismiss()
            Clock.schedule_once(lambda _dt: self.stop(), 0)

        self._quit_overlay = WorkspaceOverlay(
            'Unsaved changes', 'Save your changes before quitting, discard them, or keep working.',
            (('Save & quit', quit_after_save, None),
             ('Discard & quit', quit_without_save, None),
             ('Cancel', dismiss, None)), dismiss)
        screen.show_overlay(self._quit_overlay)

    def operator_reload_layouts(self):
        self.reload_layouts()

    def get_operator_selected_event_id(self):
        return (getattr(self, '_operator_selected_event_id', None)
                or (getattr(self, 'active_event', None) or {}).get('id'))

    def return_to_operator_workspace(self):
        self.transition_to(ScreenMgr.OPERATOR_WORKSPACE)

    def open_layout_from_event_setup(self, filename=None):
        """Edit-layout action from the native event screen.

        With an assigned layout, open it. With none (new event), open a blank native
        editor instead of failing; the operator can author and save the first layout.
        """
        self.transition_to(ScreenMgr.LAYOUT_EDITOR)
        editor = self.sm.get_screen(ScreenMgr.LAYOUT_EDITOR)
        if filename:
            opener = getattr(editor, 'open_layout', None)
            if callable(opener):
                opener(filename)
            return filename
        blank = getattr(editor, 'open_blank_for_event', None)
        if callable(blank):
            blank()
        else:
            new_layout = getattr(editor, '_new_layout', None)
            if callable(new_layout):
                new_layout()
        return None

    def launch_booth_from_event_setup(self):
        """Event preflight passed: activate/reload and show Operator Capture."""
        self.refresh_active_event()
        self.reload_layouts()
        self.transition_to(ScreenMgr.OPERATOR_WORKSPACE)
        ws = self.sm.get_screen(ScreenMgr.OPERATOR_WORKSPACE)
        show_page = getattr(ws, 'show_page', None)
        if callable(show_page):
            show_page('capture')

    def _apply_pending_layout_reload(self):
        if getattr(self, '_pending_layout_reload', False) and not self.has_active_session():
            self.reload_layouts()

    def _framedays_state(self, state):
        from libs.operator_sharing import framedays_delivery
        state['delivery'] = framedays_delivery(self, state['session_id'], state['event_id'])
        if state['delivery'] == 'delivered':
            state.update(url=self.FRAMEDAYS_SHARE_URL, kind='public', reason=None)
            return state
        state.update(url=None, reason=self.t('qr.unavailable'))
        return state

    def get_share_state(self):
        """Guest link state for the review/share popup; never fake a configured link."""
        state = getattr(self, '_share_state', None)
        if not state:
            return {
                'url': None,
                'kind': 'unconfigured',
                'session_id': None,
                'reason': self.t('qr.unavailable'),
            }
        state = dict(state)
        if state.get('static'):
            return self._framedays_state(state)
        guests = getattr(self, 'guest_access', None)
        if state.get('token') and hasattr(guests, 'resolve'):
            record = guests.resolve(state['token'])
            if not record or record['session_id'] != state['session_id']:
                state.update(url=None, token=None, reason=self.t('qr.unavailable'))
                return state
        if state.get('url') and state.get('kind') == 'local' and state.get('token'):
            # A LAN address can change (Wi-Fi switch/DHCP); rebuild the same token's link.
            try:
                from libs.sharing import build_lan_share_url, session_share_url
                base = build_lan_share_url(self.WEB_PORT)
                if base:
                    fresh = session_share_url(base, state['token'])
                    if fresh != state['url']:
                        Logger.info('PhotoboothApp: refreshed LAN share link after address change')
                        state['url'] = fresh
                        self._share_state = dict(state)
            except Exception as exc:
                Logger.debug('PhotoboothApp: LAN share link refresh failed: %s', exc)
        return state

    def _connect_camera_blocking(self):
        try:
            self.devices = self._build_devices()
            self._camera_init_state = 'connected'
            self._camera_init_error = None
        except Exception as exc:
            Logger.error('PhotoboothApp: camera initialization failed: %s', exc)
            Logger.error(traceback.format_exc())
            self._camera_init_error = str(exc) or exc.__class__.__name__
            self.devices = None
            self._camera_init_state = 'error'

    def _start_initial_camera_connect(self, _dt=None):
        """Connect after the first UI frame so 'connecting' is actually visible."""
        if getattr(self, 'devices', None) is not None:
            return
        if self._camera_init_state == 'connecting' and getattr(self, '_camera_connect_thread', None) and self._camera_connect_thread.is_alive():
            return
        self._camera_init_state = 'connecting'
        self._camera_init_error = None

        def work():
            devices = None
            error = None
            try:
                with self._device_reconnect_lock:
                    if self.devices is None:
                        self.devices = self._build_devices()
                    devices = self.devices
            except Exception as exc:  # noqa: BLE001 - reported on the UI thread
                Logger.error('PhotoboothApp: camera initialization failed: %s', exc)
                Logger.error(traceback.format_exc())
                error = str(exc) or exc.__class__.__name__
            Clock.schedule_once(
                lambda _dt: self._finish_initial_camera_connect(devices, error), 0)

        self._camera_connect_thread = threading.Thread(
            target=work, name='photobooth-camera-initial-connect', daemon=True)
        self._camera_connect_thread.start()

    def _finish_initial_camera_connect(self, devices, error):
        if devices is not self.devices:
            return
        if devices is not None:
            self._camera_init_error = None
            self._camera_init_state = 'connected'
            Logger.info('PhotoboothApp: camera connected')
        else:
            self.devices = None
            self._camera_init_error = error
            self._camera_init_state = 'error'
            Logger.warning('PhotoboothApp: camera unavailable: %s', error)
        self._notify_camera_status_changed()

    def _notify_camera_status_changed(self):
        try:
            screen = self.sm.current_screen
        except Exception:
            return
        for view_name in ('_capture_view', 'camera_view'):
            view = getattr(screen, view_name, None)
            refresh = getattr(view, 'refresh', None)
            if callable(refresh):
                try:
                    refresh()
                except Exception:
                    pass

    def _build_devices(self):
        """Single construction path so camera selection is preserved everywhere."""
        if getattr(self, '_camera_settings_error', None):
            raise RuntimeError(self._camera_settings_error)
        if getattr(self, '_camera_restart_required', False):
            raise CameraReleaseError('Previous camera release failed. Restart the booth.')
        try:
            devices = DeviceUtils(
                printer_name=self.PRINTER,
                zoom=self.CALIBRATION,
                dslr_liveview_params=self._dslr_liveview_params,
                dslr_capture_params=self._dslr_capture_params,
                camera_settings=getattr(self, '_camera_settings', None),
                reclaim_ptp_daemon=getattr(self, 'RECLAIM_PTP_DAEMON', False),
            )
        except CameraReleaseError:
            self._camera_restart_required = True
            raise
        if getattr(devices, '_backend', None) == 'gphoto2':
            from dataclasses import replace
            from libs.camera_settings import CameraSettings
            settings = self._camera_settings or CameraSettings()
            serial = getattr(devices._capture, 'capabilities', {}).get('serial')
            self._camera_settings = replace(settings, backend='gphoto2', model=devices._model,
                                            serial=serial or settings.serial)
        return devices

    def _init_event_session_stores(self, config):
        """Attach event/session/sharing stores; heavy modules stay optional and lazy."""
        try:
            from libs.events import EventStore
        except Exception as exc:
            Logger.warning('PhotoboothApp: event storage module unavailable: %s', exc)
            return
        try:
            self.event_store = EventStore(self.EVENTS_DIRECTORY)
            self._ensure_active_event()
        except Exception as exc:
            Logger.error('PhotoboothApp: event store initialization failed: %s', exc)
            Logger.error(traceback.format_exc())
            self.event_store = None
            return
        try:
            from libs.sessions import SessionStore
            self.session_store = SessionStore(self.EVENTS_DIRECTORY)
        except Exception as exc:
            Logger.warning('PhotoboothApp: session storage unavailable: %s', exc)
            self.session_store = None
        self.interrupted_sessions = {}
        if self.session_store is not None:
            try:
                from libs.operator_session import interrupted_sessions
                self.interrupted_sessions = interrupted_sessions(self.session_store)
            except Exception as exc:
                Logger.error('Session recovery inventory failed: %s', exc)
        try:
            from libs.guest_access import GuestAccessStore
            self.guest_access = GuestAccessStore(
                os.path.join(self.EVENTS_DIRECTORY, 'guest_tokens.json'),
            )
        except Exception as exc:
            Logger.warning('PhotoboothApp: guest access store unavailable: %s', exc)
            self.guest_access = None
        self._init_delivery(config)

    def _init_delivery(self, config):
        """Durable delivery worker; unconfigured providers stay visibly unconfigured."""
        try:
            from libs import delivery
            self.delivery_outbox = delivery.Outbox(
                os.path.join(self.EVENTS_DIRECTORY, 'delivery_outbox.json'),
            )
            gdrive_settings = config.get_gdrive_settings() if hasattr(config, 'get_gdrive_settings') else {}
            self.GDRIVE_SETTINGS = gdrive_settings
            adapters = delivery.build_adapters(
                email_settings=self.EMAIL_SETTINGS,
                public_base_url=self._resolved_share_base(),
                public_upload_settings=self.PUBLIC_UPLOAD_SETTINGS,
                gdrive_settings=gdrive_settings,
                whatsapp_enabled=self.WHATSAPP_ENABLED,
                email_enabled=self.EMAIL_ENABLED,
            )
            self.delivery_worker = delivery.DeliveryWorker(
                self.delivery_outbox, adapters, authorize=self._authorize_delivery)
            self.delivery_worker.start()
            Logger.info('PhotoboothApp: delivery worker started adapters=%s', sorted(adapters))
        except Exception as exc:
            Logger.warning('PhotoboothApp: delivery worker unavailable: %s', exc)
            self.delivery_outbox = None
            self.delivery_worker = None

    def _authorize_delivery(self, job):
        from libs.guest_access import sharing_allowed
        event_id = job.get('event_id')
        try:
            session = (self.session_store.get(event_id, job['session_id'])
                       if event_id else self.session_store.find(job['session_id']))
        except (FileNotFoundError, ValueError):
            session = None
        if (session is None or session.status != 'completed'
                or session.event_id != job.get('event_id') or not sharing_allowed(session)
                or session.data.get('share', {}).get('revoked')):
            return False
        path = Path(job['output_path'])
        if path.is_symlink() or not path.is_file():
            return False
        if job['channel'] == 'email':
            record = self.guest_access.resolve(job.get('session_token'))
            return (record and record['session_id'] == session.id
                    and record['event_id'] == session.event_id
                    and any(entry['kind'] == 'collage' and session.resolve(entry['path']) == path
                            for entry in session.data['outputs']))
        if job['channel'] == 'gdrive':
            return any(
                session.resolve(entry['path']) == path
                for entry in session.data.get('outputs', [])
            )
        if job['channel'] != 'public_link':
            return False
        from libs.photo_exports import session_photo_paths
        cfg = self.PUBLIC_UPLOAD_SETTINGS
        payload = job.get('payload') or {}
        return (path == session.resolve('outputs/collage_web.jpg')
                and job['link'] == (self.FRAMEDAYS_SHARE_URL or cfg.get('upload_url'))
                and payload.get('upload_url') == cfg.get('upload_url')
                and payload.get('share_token') == cfg.get('share_token')
                and payload.get('folder') == cfg.get('folder')
                and payload.get('filename') == session_photo_paths(session, session.directory)['framed'].name)

    def _resolved_share_base(self):
        try:
            from libs.sharing import resolve_share_base
            return resolve_share_base(
                self.WEB_PORT,
                getattr(self, 'SHARING_MODE', 'auto'),
                getattr(self, 'SHARE_BASE_URL', None),
            )
        except Exception as exc:
            Logger.debug('PhotoboothApp: share base resolution unavailable: %s', exc)
            return getattr(self, 'SHARE_BASE_URL', None)

    def _web_sharing_config(self):
        base = self._resolved_share_base()
        return {
            'mode': getattr(self, 'SHARING_MODE', 'auto'),
            'base_url': base,
            'public_base_url': base,
            'whatsapp_enabled': bool(getattr(self, 'WHATSAPP_ENABLED', True)),
            'email_enabled': bool(getattr(self, 'EMAIL_ENABLED', False)),
            'public_gallery': bool(getattr(self, 'PUBLIC_GALLERY', False)),
            'token_ttl_seconds': max(1, int(getattr(self, 'TOKEN_TTL_HOURS', 24))) * 3600,
            'token_ttl_hours': max(1, int(getattr(self, 'TOKEN_TTL_HOURS', 24))),
        }

    def _start_deferred_web_server(self):
        config = getattr(self, '_web_server_config', None)
        if self.web_server is None and config is not None:
            self._init_web_server(config)

    def _init_web_server(self, config):
        web_server_cls = WebServer
        if web_server_cls is None:
            from libs.web_server import WebServer as web_server_cls
        abs_save_directory = os.path.abspath(self.save_directory)
        self.web_server = web_server_cls(
            abs_save_directory,
            host='0.0.0.0',
            port=self.WEB_PORT,
            admin_password=config.get_admin_password(),
            stats_store=self.stats_store,
            restart_callback=self.request_restart,
            events_store=getattr(self, 'event_store', None),
            sessions_store=getattr(self, 'session_store', None),
            guest_access=getattr(self, 'guest_access', None),
            outbox=getattr(self, 'delivery_outbox', None),
            delivery_worker=getattr(self, 'delivery_worker', None),
            sharing_config=self._web_sharing_config(),
            public_gallery=getattr(self, 'PUBLIC_GALLERY', False),
        )
        if self.web_server.start():
            Logger.info(
                'PhotoboothApp: Web server started at %s:%s (share_ui=%s)',
                abs_save_directory,
                self.WEB_PORT,
                self.SHARE,
            )
        else:
            # Optional sharing/guest pages must never prevent local authoring or capture.
            Logger.warning(
                'PhotoboothApp: Web server failed to start on port %s; local photos and '
                'authoring continue, sharing/admin are unavailable.', self.WEB_PORT)
            self.WEB_SERVER_ERROR = self.t('web.port_error', port=self.WEB_PORT)

    def _ensure_active_event(self):
        """Create a first event from current settings; select the operator's event."""
        store = getattr(self, 'event_store', None)
        if store is None:
            return None
        try:
            events = store.list_events()
            if not events:
                templates = []
                for fmt in getattr(self, 'print_formats', []) or []:
                    getter = getattr(fmt, 'get_filename', None)
                    name = getter() if callable(getter) else ''
                    if name:
                        templates.append(name)
                settings = {
                    'templates': templates,
                    'countdown': int(getattr(self, 'COUNTDOWN', 5)),
                    'filters': bool(getattr(self, 'FILTERS', False)),
                    'share_enabled': bool(getattr(self, 'SHARE', True)),
                    'print_enabled': bool(getattr(self, 'PRINTER', None)),
                    'public_gallery': bool(getattr(self, 'PUBLIC_GALLERY', False)),
                }
                event = store.create_event('InfiBooth', settings=settings)
                store.set_active_event_id(event['id'])
                events = [event]
                Logger.info('PhotoboothApp: created default event id=%s', event['id'])
            event = None
            override = getattr(self, 'ACTIVE_EVENT_OVERRIDE', None)
            if override:
                try:
                    event = store.get_event(override)
                except Exception as exc:
                    Logger.warning('PhotoboothApp: configured ACTIVE_EVENT is invalid: %s', exc)
            if event is None:
                active_id = store.get_active_event_id()
                event = store.get_event(active_id) if active_id else None
            if event is None:
                event = events[0]
                store.set_active_event_id(event['id'])
            self.active_event = event
            Logger.info('PhotoboothApp: active event id=%s name=%s', event.get('id'), event.get('name'))
            return event
        except Exception as exc:
            Logger.error('PhotoboothApp: could not resolve active event: %s', exc)
            Logger.error(traceback.format_exc())
            self.active_event = None
            return None

    def refresh_active_event(self):
        """Pick up operator event changes between guests, never mid-session."""
        store = getattr(self, 'event_store', None)
        if store is None:
            return getattr(self, 'active_event', None)
        try:
            event = None
            override = getattr(self, 'ACTIVE_EVENT_OVERRIDE', None)
            if override:
                try:
                    event = store.get_event(override)
                except Exception as exc:
                    Logger.warning('PhotoboothApp: configured ACTIVE_EVENT is invalid: %s', exc)
            if event is None:
                active_id = store.get_active_event_id()
                event = store.get_event(active_id) if active_id else None
            if event is not None:
                self.active_event = event
        except Exception as exc:
            Logger.warning('PhotoboothApp: active event refresh failed: %s', exc)
        return getattr(self, 'active_event', None)

    # --- Guest session lifecycle -------------------------------------------------

    def _session_device_info(self):
        info = {'backend': None, 'model': None, 'port': None}
        settings = getattr(self, '_camera_settings', None)
        if settings is not None:
            info['backend'] = getattr(settings, 'backend', None)
            info['model'] = getattr(settings, 'model', None)
            info['port'] = getattr(settings, 'port', None)
        try:
            status = self.devices.get_diagnostic_status()
            info['backend'] = status.get('backend') or info['backend']
            info['model'] = status.get('model') or info['model']
            info['port'] = status.get('port') or info['port']
            serial = status.get('capabilities', {}).get('serial')
            if serial:
                info['serial'] = serial
        except Exception as exc:
            Logger.debug('PhotoboothApp: camera info unavailable: %s', exc)
        return info

    @staticmethod
    def _int_setting(settings, key, fallback, minimum, maximum):
        try:
            value = int(settings.get(key, fallback))
        except (TypeError, ValueError):
            return fallback
        return max(minimum, min(maximum, value))

    def _compute_session_timings(self, event):
        settings = (event or {}).get('settings') or {}
        # libs.events.effective_timing owns the backward-compatible fallbacks; this
        # keeps raw event files untouched while sessions consume concrete values.
        try:
            from libs.events import effective_timing
            timing = effective_timing(settings)
            return {
                'countdown_first': self._int_setting(timing, 'countdown_first', 5, 0, 60),
                'countdown_next': self._int_setting(timing, 'countdown_next', 5, 0, 60),
                'confirm_timeout': self._int_setting(timing, 'confirm_timeout_seconds', 30, 1, 300),
                'review_timeout': self._int_setting(timing, 'review_timeout_seconds', 60, 1, 300),
            }
        except Exception:
            base_countdown = self._int_setting(settings, 'countdown', 5, 0, 60)
            first = self._int_setting(settings, 'countdown_first', base_countdown, 0, 60)
            nxt = self._int_setting(settings, 'countdown_next', base_countdown, 0, 60)
            confirm = self._int_setting(settings, 'confirm_timeout_seconds', 30, 1, 300)
            review = self._int_setting(settings, 'review_timeout_seconds', 60, 1, 300)
            return {'countdown_first': first, 'countdown_next': nxt,
                    'confirm_timeout': confirm, 'review_timeout': review}

    def has_active_session(self):
        session = getattr(self, '_active_session', None)
        return session is not None and getattr(session, 'status', 'active') == 'active'

    def get_countdown(self, shot_idx=0):
        timings = getattr(self, '_session_timings', None) or {}
        if timings:
            return timings['countdown_first' if shot_idx == 0 else 'countdown_next']
        return max(0, int(getattr(self, 'COUNTDOWN', 5)))

    def get_confirm_timeout(self):
        timings = getattr(self, '_session_timings', None) or {}
        return int(timings.get('confirm_timeout', 30))

    def get_review_timeout(self):
        timings = getattr(self, '_session_timings', None) or {}
        return int(timings.get('review_timeout', 60))

    def _apply_event_runtime_settings(self, event):
        """The frozen session snapshot controls countdown/filters/sharing for this guest only."""
        settings = (event or {}).get('settings') or {}
        self._session_timings = self._compute_session_timings(event)
        self.COUNTDOWN = self._int_setting(settings, 'countdown', 5, 0, 60)
        if 'filters' in settings:
            self.FILTERS = bool(settings['filters'])
        if 'share_enabled' in settings:
            self.SHARE = bool(settings['share_enabled'])

    def layout_readiness(self, format_idx):
        """Capture readiness details for a layout, including layered v3 documents."""
        try:
            template = self.print_formats[format_idx]
        except Exception:
            return None
        readiness = {
            'version': 2,
            'captures': 0,
            'visible_photos': None,
            'filename': getattr(template, 'get_filename', lambda: None)(),
        }
        # Prefer the already-loaded v3 document in memory to avoid re-reading multi-MB
        # template files from disk on every UI poll.
        if getattr(template, '_is_v3', False) and getattr(template, '_document', None) is not None:
            from libs.layout_document import (
                capture_count as document_capture_count,
                visible_photo_layers,
            )
            document = template._document
            readiness['version'] = getattr(template, '_schema_version', 3) or 3
            readiness['captures'] = int(document_capture_count(document))
            readiness['visible_photos'] = len(visible_photo_layers(document))
            return readiness
        # Layered v3 fallback for lightweight stubs/fakes without an in-memory document.
        filename = readiness['filename']
        if filename and not hasattr(template, '_is_v3'):
            try:
                import json as _json
                path = app_paths.templates_dir() / filename
                with open(path, 'r', encoding='utf-8') as handle:
                    data = _json.load(handle)
                from libs.layout_document import (
                    capture_count as document_capture_count,
                    detect_version,
                    load_document,
                    visible_photo_layers,
                )
                version = detect_version(data)
            except Exception:
                version = None
            if version and version >= 3:
                try:
                    document = load_document(data, source_filename=str(path))
                    readiness['version'] = version
                    readiness['captures'] = int(document_capture_count(document))
                    readiness['visible_photos'] = len(visible_photo_layers(document))
                    return readiness
                except Exception as exc:
                    Logger.warning('PhotoboothApp: could not inspect layered layout %s: %s', filename, exc)
                    readiness['error'] = str(exc)
                    return readiness
        getter = getattr(template, 'get_capture_count', None)
        try:
            readiness['captures'] = int(getter()) if callable(getter) else int(template.get_photos_required())
        except Exception:
            readiness['captures'] = 0
        return readiness

    def layout_capture_ready(self, format_idx):
        """A layout must require at least one visible photo before it can start capture."""
        readiness = self.layout_readiness(format_idx)
        if not readiness:
            return False
        if readiness.get('captures', 0) <= 0:
            return False
        visible = readiness.get('visible_photos')
        if visible is not None and visible <= 0:
            return False
        return True

    def _check_session_space(self, event):
        from libs.photo_exports import require_space
        reserve = max(256 * 1024**2, getattr(self, 'DISK_MIN_FREE_GB', 2) * 1024**3)
        destinations = [getattr(self, key, None) for key in
                        ('EVENTS_DIRECTORY', 'PHOTO_EXPORT_DIRECTORY', 'tmp_directory')]
        if (event or {}).get('settings', {}).get('share_enabled', True):
            destinations.append(getattr(self, 'FRAMED_SYNC_DIRECTORY', None))
        for destination in filter(None, destinations):
            require_space(destination, reserve, getattr(self, 'DISK_MAX_USED_PERCENT', 100))

    def preflight_capture(self, format_idx=None):
        """Issues that block launching a guest capture session (authoring unaffected).

        Returns a list of {'code','message'} entries; an empty list means ready.
        """
        issues = []
        if format_idx is not None:
            readiness = self.layout_readiness(format_idx) or {}
            if readiness.get('captures', 0) <= 0 or readiness.get('error'):
                issues.append({
                    'code': 'layout_empty',
                    'message': self.t(
                        'session.empty_layout',
                        default='Add at least one photo slot to this layout before starting a session.'),
                })
            elif readiness.get('visible_photos') == 0:
                issues.append({
                    'code': 'layout_no_visible_photos',
                    'message': 'The layout has no visible photo layers; show at least one before capture.',
                })
        settings = getattr(self, '_camera_settings', None)
        configured_model = getattr(settings, 'model', None) if settings is not None else None
        devices = getattr(self, 'devices', None)
        if devices is None:
            issues.append({
                'code': 'camera_unavailable',
                'message': (f'The selected camera is not available. Connect and configure '
                            f'{configured_model or "the camera"} (the built-in camera is never substituted).'),
            })
        else:
            try:
                status = devices.get_diagnostic_status()
            except Exception as exc:
                status = {'camera_ok': False, 'camera_error': str(exc)}
            if status.get('camera_ok') is False:
                issues.append({
                    'code': 'camera_unavailable',
                    'message': status.get('camera_error') or (
                        'The selected camera is not ready. Check the USB connection and camera mode.'),
                })
        try:
            self._check_session_space(getattr(self, 'active_event', None))
            if self.is_disk_space_critical():
                issues.append({
                    'code': 'storage_low',
                    'message': 'Photo storage is almost full. Free space before starting capture.',
                })
        except OSError as exc:
            issues.append({'code': 'storage_low', 'message': str(exc)})
        except Exception:
            issues.append({'code': 'storage_unknown', 'message': 'Photo storage could not be checked.'})
        return issues

    def start_session(self, format_idx):
        """Start an isolated guest session; returns None when event storage is not wired."""
        self.refresh_active_event()
        store = getattr(self, 'session_store', None)
        event = getattr(self, 'active_event', None)
        if store is None or not event:
            self._active_session = None
            self._session_tmp_directory = None
            return None
        issues = self.preflight_capture(format_idx)
        if issues:
            raise RuntimeError(' '.join(issue['message'] for issue in issues))
        existing = getattr(self, '_active_session', None)
        if existing is not None and getattr(existing, 'status', None) == 'active':
            Logger.warning('PhotoboothApp: abandoning a still-active session before starting a new one')
            self.abandon_active_session()
        template = self.print_formats[format_idx]
        self._apply_event_runtime_settings(event)
        session = store.start(event, template.get_filename(), self._session_device_info())
        self._active_session = session
        self._capture_serial = 0
        self._share_state = None
        self._session_tmp_directory = os.path.join(self.tmp_directory, 'session_' + session.id[:8])
        os.makedirs(self._session_tmp_directory, exist_ok=True)
        Logger.info(
            'PhotoboothApp: session started id=%s event=%s format=%s',
            session.id, event.get('id'), template.get_filename(),
        )
        return session

    def abandon_active_session(self):
        session = getattr(self, '_active_session', None)
        if session is None:
            return
        try:
            if getattr(session, 'status', None) == 'active':
                session.abandon()
        except Exception as exc:
            Logger.warning('PhotoboothApp: could not abandon session %s: %s', getattr(session, 'id', None), exc)
        finally:
            self._active_session = None
            self._session_tmp_directory = None

    # -- operator workspace adapters ---------------------------------------

    def get_operator_capture_mode(self):
        from libs.operator_preferences import read_capture_mode
        return read_capture_mode(app_paths.config_path())

    def set_operator_capture_mode(self, mode):
        from libs.operator_preferences import write_capture_mode
        return write_capture_mode(app_paths.config_path(), mode)

    def get_operator_frame_selection(self, event_id=None):
        from libs.operator_preferences import read_frame_selection
        if event_id is None:
            event_id = self.get_operator_selected_event_id()
        return read_frame_selection(app_paths.config_path(), event_id)

    def set_operator_frame_selection(self, filename, event_id=None):
        from libs.operator_preferences import write_frame_selection
        if event_id is None:
            event_id = self.get_operator_selected_event_id()
        return write_frame_selection(app_paths.config_path(), event_id, filename)

    def operator_select_event(self, event_id):
        """Intentionally activate the event chosen in the operator workspace."""
        if self.has_active_session():
            raise RuntimeError('Finish or cancel the current session before changing events.')
        if self.event_store is None:
            raise RuntimeError('Event storage is unavailable.')
        self.event_store.set_active_event_id(event_id)
        self.refresh_active_event()
        self.reload_layouts()
        return self.active_event

    def operator_begin_session(self, format_idx):
        """Start a session and freeze the exact layout contents for its lifetime."""
        requested = os.environ.get('PHOTOBOOTH_RESUME_SESSION')
        if requested and not getattr(self, '_resume_consumed', False):
            record = getattr(self, 'interrupted_sessions', {}).get(requested)
            if not record or record['status'] == 'incomplete' or self.get_active_session():
                raise RuntimeError('The requested session cannot be resumed. Check the recovery log.')
            session = record['session']
            if (session.event_id != self.refresh_active_event()['id']
                    or session.format != self.print_formats[format_idx].get_filename()):
                raise RuntimeError('Select the interrupted session’s event and frame first.')
            self._check_session_space(session.event_snapshot)
            self._session_tmp_directory = os.path.join(self.tmp_directory, 'session_' + session.id[:8])
            os.makedirs(self._session_tmp_directory, exist_ok=True)
            self._apply_event_runtime_settings(session.event_snapshot)
            self._capture_serial = record['serial']
            self._operator_format_idx = int(format_idx)
            self._share_state = None
            self._active_session = session
            self._resume_consumed = True
            return session
        session = self.start_session(format_idx)
        template = self.print_formats[format_idx]
        try:
            from libs.operator_session import freeze_layout_for_session
            freeze_layout_for_session(session, app_paths.templates_dir() / template.get_filename())
        except Exception:
            try:
                self.abandon_active_session()
            except Exception:
                Logger.exception('PhotoboothApp: could not abandon unfrozen operator session')
            raise
        self._operator_format_idx = int(format_idx)
        return session

    def operator_capture(self, session, source):
        """Start exactly one unique physical capture for a logical source."""
        if session is not self._active_session or session.status != 'active':
            raise RuntimeError('No active operator session owns this capture.')
        if self.has_background_processes():
            raise RuntimeError('A capture operation is already running.')
        self._check_session_space(session.event_snapshot)
        source = int(source)
        if source < 0:
            raise ValueError('source must be non-negative')
        format_idx = self._operator_format_idx
        if format_idx is None:
            raise RuntimeError('No operator format is active.')
        aspect_ratio = self.get_format_aspect_ratio(format_idx)
        if getattr(self, '_resume_consumed', False) and session.id == os.environ.get('PHOTOBOOTH_RESUME_SESSION'):
            aspect_ratio = None
            previous = session.data['device']
            current = self._session_device_info()
            if any(previous.get(key) and previous[key] != current.get(key)
                   for key in ('backend', 'model', 'serial')):
                raise RuntimeError('Reconnect the camera used for the interrupted session.')
        flash_callback = self.ringled.flash if self.ringled else None
        serial = self._capture_serial
        self._capture_serial += 1
        output_name = os.path.join(self._session_tmp_directory, f'capture-{serial:02d}.jpg')
        preserve_original_path = session.next_original_path(serial)
        generation = session.generation
        with self._process_lock:
            if self._last_operator_capture.get('running'):
                raise RuntimeError('A capture operation is already running.')
            self._last_operator_capture = {
                'running': True, 'source': source, 'capture_index': None, 'error': None,
            }
        self._start_background_process(
            'shot', self._operator_capture_shot, session, generation, serial, source,
            output_name, aspect_ratio, flash_callback, preserve_original_path,
        )

    def _operator_capture_shot(self, session, generation, serial, source, output_name,
                               aspect_ratio, flash_callback, preserve_original_path):
        try:
            self._capture_shot(
                session, generation, serial, output_name, aspect_ratio, flash_callback,
                preserve_original_path, source=source)
            with self._process_lock:
                self._last_operator_capture.update({
                    'capture_index': max(0, len(session.data.get('captures') or []) - 1),
                    'error': None,
                })
        except Exception as exc:
            with self._process_lock:
                self._last_operator_capture['error'] = str(exc) or exc.__class__.__name__
            raise
        finally:
            with self._process_lock:
                self._last_operator_capture['running'] = False

    def operator_capture_state(self):
        state = self._get_process_state()
        lock = getattr(self, '_process_lock', None)
        if lock is not None:
            with lock:
                last = dict(getattr(self, '_last_operator_capture', {}) or {})
        else:
            last = dict(getattr(self, '_last_operator_capture', {}) or {})
        running = bool(last.get('running'))
        if state.get('kind') == 'shot' and state.get('finished_at') is None and self.has_background_processes():
            running = True
        error = state.get('error') if state.get('kind') == 'shot' else None
        return {
            'running': running,
            'error': error or last.get('error'),
            'capture_index': last.get('capture_index'),
            'source': last.get('source'),
        }

    def operator_select_paths(self, session):
        paths = session.selection_paths()
        return [str(path) for path in paths]

    def operator_finish_session(self, session, output_paths=None):
        """Render frozen layout from current selections and commit once; retry-safe.

        On failure the active session, captures and selections remain intact.
        """
        if session is not self._active_session or session.status != 'active':
            raise RuntimeError('No active session is available to finish.')
        if session.layout_path() is None:
            raise RuntimeError('The session has no frozen layout to render.')
        if not session.selection_paths():
            raise RuntimeError('No captured photos are selected for rendering.')
        from libs.operator_session import render_frozen_collage
        from libs.photo_exports import _copy_once
        PhotoboothApp._check_session_space(self, session.event_snapshot)

        staging = session.output_path('collage.tmp.jpg')
        try:
            render_frozen_collage(session, staging, for_print=True)
            target = session.output_path('collage.jpg')
            _copy_once(staging, target)
            staging.unlink()
            for sidecar in (staging.with_name(staging.stem + '_small.jpg'),
                            staging.with_name(staging.stem + '_print.jpg')):
                try:
                    if sidecar.exists():
                        sidecar.unlink()
                except OSError:
                    pass
            session.add_output('collage', target)
            from libs.photo_exports import export_session_photos
            export_root = getattr(self, 'PHOTO_EXPORT_DIRECTORY',
                                  str(session.directory.parents[2] / 'Photos'))
            export_session_photos(session, export_root)
            session.complete()
        except Exception:
            try:
                if os.path.exists(staging):
                    os.unlink(staging)
            except OSError:
                pass
            raise
        try:
            self._enqueue_framed_share(session, target)
        except Exception as exc:
            Logger.warning('PhotoboothApp: framed share pipeline skipped: %s', exc)
        share_state = self._build_share_state(session)
        outputs = [dict(entry) for entry in session.data.get('outputs') or []]
        return {'session_id': session.id, 'outputs': outputs, 'share_state': share_state}

    def _enqueue_framed_share(self, session, framed_path):
        """Mirror and/or enqueue only the web-sized framed JPEG for fast external sharing."""
        from libs.guest_access import sharing_allowed
        if not getattr(self, 'SHARE', True) or not sharing_allowed(session):
            return
        sync_dir = getattr(self, 'FRAMED_SYNC_DIRECTORY', None)
        upload_cfg = getattr(self, 'PUBLIC_UPLOAD_SETTINGS', None) or {}
        upload_url = upload_cfg.get('upload_url')
        outbox = getattr(self, 'delivery_outbox', None)
        gdrive_cfg = getattr(self, 'GDRIVE_SETTINGS', None) or {}
        if gdrive_cfg.get('enabled') and outbox is not None:
            outbox.enqueue(
                session_id=session.id,
                event_id=session.event_id,
                output_path=str(framed_path),
                channel='gdrive',
            )
        if not sync_dir and not (upload_url and outbox is not None):
            return

        from libs.photo_exports import export_web_framed_copy, session_photo_paths
        max_edge = int(upload_cfg.get('max_edge', 1800) or 0)
        web_path = session.output_path('collage_web.jpg')
        export_web_framed_copy(framed_path, web_path, max_edge=max_edge, quality=85)

        stem = session_photo_paths(session, str(session.directory))['framed'].name
        if sync_dir:
            export_web_framed_copy(web_path, Path(sync_dir) / stem, max_edge=0, quality=85)

        if upload_url and outbox is not None:
            outbox.enqueue(
                session_id=session.id,
                output_path=str(web_path),
                channel='public_link',
                link=getattr(self, 'FRAMEDAYS_SHARE_URL', None) or upload_url,
                event_id=getattr(session, 'event_id', None),
                payload={
                    'filename': stem,
                    'upload_url': upload_url,
                    'share_token': upload_cfg.get('share_token'),
                    'folder': upload_cfg.get('folder'),
                },
            )

    def operator_finish_applied(self, session, result):
        """Apply a committed worker result on Kivy's clock, never in the worker."""
        if session is not self._active_session:
            return
        self._share_state = result.get('share_state') if isinstance(result, dict) else None
        self.last_saved_session_directory = str(session.directory)
        self._active_session = None
        self._session_tmp_directory = None
        self._operator_format_idx = None
        self._capture_serial = 0
        self._apply_pending_layout_reload()

    def operator_cancel_session(self, session):
        if session is not self._active_session:
            return False
        if self.has_background_processes():
            raise RuntimeError('Settle the running capture before cancelling.')
        self.abandon_active_session()
        self._operator_format_idx = None
        self._capture_serial = 0
        return True

    def retake_session(self, format_idx):
        """A review-screen retake starts a fresh session; prior originals stay on disk."""
        state = getattr(self, '_share_state', None) or {}
        guest_access = getattr(self, 'guest_access', None)
        if guest_access is not None and state.get('token'):
            try:
                guest_access.revoke(state['token'])
            except Exception as exc:
                Logger.warning('PhotoboothApp: could not revoke old share token: %s', exc)
        self.abandon_active_session()
        self._share_state = None
        return self.start_session(format_idx)

    def _capture_shot(self, session, generation, serial, output_name, aspect_ratio, flash_fn,
                      preserve_original_path, source=None):
        # A stale capture must not reach the camera or promote its frame anywhere.
        session.guard(generation)
        from contextlib import nullcontext
        with getattr(self, '_device_reconnect_lock', nullcontext()):
            session.guard(generation)
            self.devices.capture(
                output_name, aspect_ratio, flash_fn,
                preserve_original_path=preserve_original_path,
            )
        session.guard(generation)
        # Register the preserved original and its processed copy so session.json is
        # the audit trail, not just the filesystem next to it.
        try:
            working_target = session.next_working_path(serial)
            os.makedirs(os.path.dirname(working_target), exist_ok=True)
            from libs.photo_exports import _copy_once
            _copy_once(output_name, working_target)
            if source is None:
                session.add_capture(preserve_original_path, working_target)
            else:
                session.add_capture(preserve_original_path, working_target,
                                    source=int(source), take=int(serial) + 1, select=True)
        except Exception as exc:
            # A capture is not durable/successful until manifest registration succeeds.
            Logger.error('PhotoboothApp: could not register capture in session: %s', exc)
            raise

    def _current_tmp_directory(self):
        return getattr(self, '_session_tmp_directory', None) or self.tmp_directory

    def _complete_active_session(self, session_directory=None):
        """Attach rendered outputs, complete the session and build its guest link."""
        session = getattr(self, '_active_session', None)
        if session is None:
            return None
        session_directory = session_directory or self.last_saved_session_directory
        try:
            if not session_directory or not os.path.isfile(os.path.join(session_directory, 'collage.jpg')):
                raise FileNotFoundError('The final collage is missing')
            if session_directory:
                for name, kind in (('collage.jpg', 'collage'), ('collage_print.jpg', 'print')):
                    source = os.path.join(session_directory, name)
                    if not os.path.exists(source):
                        continue
                    target = session.output_path(name)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    from libs.photo_exports import _copy_once
                    _copy_once(source, target)
                    session.add_output(kind, target)
            session.complete()
            self._share_state = self._build_share_state(session)
        except Exception as exc:
            Logger.error('PhotoboothApp: session finalize failed: %s', exc)
            Logger.error(traceback.format_exc())
            self._share_state = {
                'url': None, 'kind': 'unconfigured', 'token': None,
                'session_id': getattr(session, 'id', None),
                'reason': self.t('share.error'),
            }
        finally:
            self._active_session = None
            self._session_tmp_directory = None
            self._apply_pending_layout_reload()
        return self._share_state

    def _build_share_state(self, session):
        state = {
            'url': None, 'kind': 'unconfigured', 'token': None,
            'session_id': getattr(session, 'id', None), 'reason': None,
        }
        from libs.guest_access import sharing_allowed
        if not getattr(self, 'SHARE', True) or not sharing_allowed(session):
            state['reason'] = self.t('qr.not_configured')
            return state
        framedays_url = getattr(self, 'FRAMEDAYS_SHARE_URL', None)
        if framedays_url:
            state.update(static=True, event_id=session.event_id, delivery='unavailable')
            return PhotoboothApp._framedays_state(self, state)
        try:
            from libs.sharing import classify_share_url, resolve_share_base, session_share_url
        except Exception as exc:
            Logger.warning('PhotoboothApp: sharing module unavailable: %s', exc)
            state['reason'] = self.t('qr.unavailable')
            return state
        try:
            base = resolve_share_base(
                self.WEB_PORT,
                getattr(self, 'SHARING_MODE', 'auto'),
                getattr(self, 'SHARE_BASE_URL', None),
            )
            state['kind'] = classify_share_url(base)
            guest_access = getattr(self, 'guest_access', None)
            if not base or guest_access is None:
                state['reason'] = self.t('qr.unavailable')
                return state
            token = guest_access.create(
                session.id, session.event_id,
                ttl_seconds=max(1, int(getattr(self, 'TOKEN_TTL_HOURS', 24))) * 3600,
            )
            state['token'] = token
            state['url'] = session_share_url(base, token)
            # Best-effort manifest copy for operator/session inspection; the token store
            # above remains the source of truth for guest resolution.
            try:
                session.set_share({
                    'token': token,
                    'created_at': datetime.now(timezone.utc).isoformat(timespec='microseconds'),
                    'revoked': False,
                })
            except Exception as exc:
                Logger.warning('PhotoboothApp: could not persist session share info: %s', exc)
            Logger.info('PhotoboothApp: share link ready kind=%s session=%s', state['kind'], session.id)
        except Exception as exc:
            Logger.error('PhotoboothApp: could not build share link: %s', exc)
            state['reason'] = self.t('qr.unavailable')
        return state

    def _log_disk_space(self, context):
        try:
            usage = self.get_disk_usage()
            Logger.info(
                'PhotoboothApp: disk usage [%s] free=%.2fGB total=%.2fGB used=%.1f%% path=%s',
                context,
                usage['free_gb'],
                usage['total_gb'],
                usage['used_percent'],
                self.DCIM_DIRECTORY,
            )
        except Exception as exc:
            Logger.warning('PhotoboothApp: disk usage check failed [%s]: %s', context, exc)

    def _rotate_logs(self):
        try:
            now = time.time()
            max_age = self._log_retention_days * 86400
            log_files = [path for path in LOG_DIRECTORY.iterdir() if path.is_file()]

            removed = 0
            for path in log_files:
                try:
                    if now - path.stat().st_mtime > max_age:
                        path.unlink()
                        removed += 1
                except OSError as exc:
                    Logger.warning('PhotoboothApp: could not remove old log %s: %s', path, exc)

            remaining = sorted(
                [path for path in LOG_DIRECTORY.iterdir() if path.is_file()],
                key=lambda item: item.stat().st_mtime,
                reverse=True,
            )
            for path in remaining[self._log_max_files:]:
                try:
                    path.unlink()
                    removed += 1
                except OSError as exc:
                    Logger.warning('PhotoboothApp: could not remove extra log %s: %s', path, exc)

            Logger.info('PhotoboothApp: log rotation removed_files=%s retention_days=%s max_files=%s', removed, self._log_retention_days, self._log_max_files)
        except Exception as exc:
            Logger.warning('PhotoboothApp: log rotation failed: %s', exc)

    def get_disk_usage(self):
        usage = shutil.disk_usage(self.DCIM_DIRECTORY)
        free_gb = usage.free / (1024 ** 3)
        total_gb = usage.total / (1024 ** 3)
        used_percent = 0 if usage.total == 0 else ((usage.total - usage.free) / usage.total) * 100
        return {
            'free_gb': free_gb,
            'total_gb': total_gb,
            'used_percent': used_percent,
        }

    def is_disk_space_critical(self):
        try:
            usage = self.get_disk_usage()
        except Exception as exc:
            Logger.warning('PhotoboothApp: disk critical check failed: %s', exc)
            return False
        return usage['free_gb'] < self.DISK_MIN_FREE_GB or usage['used_percent'] >= self.DISK_MAX_USED_PERCENT

    def _disk_maintenance_kwargs(self):
        return {
            'message': self.t('storage.full'),
            'show_continue': False,
            'show_restart': True,
        }

    def ensure_disk_space_or_maintenance(self):
        if not self.is_disk_space_critical():
            return True
        self.enter_maintenance_mode(**self._disk_maintenance_kwargs())
        return False

    def _log_runtime_snapshot(self, context):
        Logger.info(
            'PhotoboothApp: runtime snapshot [%s] threads=%d current_screen=%s share=%s printer=%s',
            context,
            len(threading.enumerate()),
            self.get_current_screen_name(),
            self.SHARE,
            self.PRINTER,
        )

    def _start_background_process(self, kind, target, *args, **kwargs):
        with self._process_lock:
            self._process_token += 1
            process_token = self._process_token
            self._process_state = {
                'kind': kind,
                'token': process_token,
                'error': None,
                'traceback': None,
                'started_at': time.monotonic(),
                'finished_at': None,
            }

        Logger.info('PhotoboothApp: background %s started token=%s', kind, process_token)

        def run_target():
            error = None
            tb = None
            try:
                target(*args, **kwargs)
            except Exception as exc:
                error = str(exc) or exc.__class__.__name__
                tb = traceback.format_exc()
                Logger.error('PhotoboothApp: background %s failed: %s', kind, error)
                Logger.error(tb)
            finally:
                duration = None
                with self._process_lock:
                    if self._process_state.get('token') == process_token:
                        self._process_state['error'] = error
                        self._process_state['traceback'] = tb
                        finished_at = time.monotonic()
                        self._process_state['finished_at'] = finished_at
                        started_at = self._process_state.get('started_at')
                        if started_at is not None:
                            duration = finished_at - started_at

                if error is None:
                    Logger.info('PhotoboothApp: background %s completed token=%s duration=%.2fs', kind, process_token, duration or 0)
                else:
                    Logger.error('PhotoboothApp: background %s finished with error token=%s duration=%.2fs', kind, process_token, duration or 0)
                self._log_runtime_snapshot(f'background_{kind}_done')

        process = threading.Thread(target=run_target, name=f'photobooth-{kind}-{process_token}', daemon=True)
        with self._process_lock:
            self.processes = [process]
        process.start()

    def _get_process_state(self):
        with self._process_lock:
            return dict(self._process_state)

    def has_process_failed(self, kind=None):
        state = self._get_process_state()
        if kind is not None and state.get('kind') != kind:
            return False
        return state.get('error') is not None

    def get_process_error(self, kind=None):
        state = self._get_process_state()
        if kind is not None and state.get('kind') != kind:
            return None
        return state.get('traceback') or state.get('error')

    def has_process_timed_out(self, kind, timeout_seconds):
        state = self._get_process_state()
        if state.get('kind') != kind:
            return False
        if state.get('finished_at') is not None:
            return False
        started_at = state.get('started_at')
        if started_at is None:
            return False
        return (time.monotonic() - started_at) >= timeout_seconds

    def abandon_background_processes(self, kind=None, reason='unknown'):
        with self._process_lock:
            if kind is not None and self._process_state.get('kind') != kind:
                return
            Logger.warning('PhotoboothApp: abandoning background process kind=%s reason=%s', self._process_state.get('kind'), reason)
            self._process_token += 1
            self._process_state['error'] = reason
            self._process_state['finished_at'] = time.monotonic()
            self.processes = []

    def trigger_shot(self, shot_idx, format_idx):
        Logger.info('PhotoboothApp: trigger_shot().')
        if not self.ensure_disk_space_or_maintenance():
            raise RuntimeError('Photo storage is almost full')
        aspect_ratio = self.get_format_aspect_ratio(format_idx)
        Logger.info('PhotoboothApp: shot request idx=%s format=%s aspect_ratio=%s', shot_idx, format_idx, aspect_ratio)
        self._log_disk_space('before_shot')
        flash_callback = self.ringled.flash if self.ringled else None
        session = getattr(self, '_active_session', None)
        if session is not None:
            serial = self._capture_serial
            preserve_original_path = session.next_original_path(serial)
            generation = session.generation
            self._capture_serial += 1
            self._start_background_process(
                'shot', self._capture_shot, session, generation, serial,
                self.get_shot(shot_idx), aspect_ratio, flash_callback, preserve_original_path,
            )
        else:
            self._start_background_process('shot', self.devices.capture, self.get_shot(shot_idx), aspect_ratio, flash_callback)

    def is_shot_completed(self, shot_idx):
        if any(process.is_alive() for process in self.processes): return False
        return True

    def trigger_collage(self, format=0):
        Logger.info('PhotoboothApp: trigger_collage().')
        if not self.ensure_disk_space_or_maintenance():
            raise RuntimeError('Photo storage is almost full')
        photos = []
        for i in range(0, self.get_shots_to_take(format)): photos.append(self.get_shot(i))
        Logger.info('PhotoboothApp: collage request format=%s photos=%s', format, len(photos))
        self._log_disk_space('before_collage')
        # Pass for_print=True to enable horizontal duplication for strip formats
        self._start_background_process(
            'collage',
            self.print_formats[format].assemble,
            strict=True,
            output_path=self.get_collage(),
            image_paths=photos,
            for_print=True,
        )

    def is_collage_completed(self):
        if any(process.is_alive() for process in self.processes): return False
        return True

    def has_background_processes(self):
        return any(process.is_alive() for process in self.processes)

    def has_physical_flash(self):
        return self.devices.has_physical_flash()

    def has_printer(self):
        return self.devices.has_printer()

    def get_printer_status(self):
        devices = getattr(self, 'devices', None)
        if devices is None:
            return {
                'available': False,
                'ok': False,
                'state': 'unavailable',
                'reasons': ['unavailable'],
                'message': 'No printer is available; printing stays optional.',
            }
        status = dict(devices.get_printer_status())
        status.setdefault('available', bool(status.get('ok')))
        return status

    def can_start_print(self):
        if self._print_state_uncertain or not self.has_printer():
            return False
        return self.stats_store.can_print()

    def mark_print_state_uncertain(self):
        self._print_state_uncertain = True

    def get_print_limit_info(self):
        return self.stats_store.get_print_limit_info()

    @staticmethod
    def _show_already_running(message):
        """Best-effort native notice for a second launch (no terminal required)."""
        if os.environ.get('PHOTOBOOTH_NO_DIALOG') == '1':
            return
        if not (hasattr(sys, 'frozen') and sys.platform == 'darwin'):
            return
        try:
            escaped = message.replace('\\', '\\\\').replace('"', '\\"')
            subprocess.run(
                ['osascript', '-e',
                 f'display dialog "{escaped}" buttons {{"OK"}} default button "OK" '
                 f'with icon caution with title "InfiBooth"'],
                timeout=8, check=False,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except Exception as exc:  # a dialog failure must not hide the lock reason
            Logger.warning('PhotoboothApp: could not display already-running notice: %s', exc)

    def apply_camera_settings(self, settings, on_complete=None):
        """Persist a validated camera selection and reopen the selected device.

        Never falls back to the built-in camera; failure leaves the previous config
        file semantics intact (camera_setup.save_camera_settings is atomic) and reports
        an actionable message while authoring stays available. When ``on_complete`` is
        supplied, the potentially slow device close/reopen runs on a background thread
        and ``on_complete(ok, message)`` is dispatched on the UI clock.
        """
        from libs.camera_setup import save_camera_settings
        from libs.camera_settings import CameraSettings

        def _reopen():
            lock = getattr(self, '_device_reconnect_lock', None)
            try:
                if lock is not None:
                    lock.acquire()
                from dataclasses import replace
                current = getattr(self, '_camera_settings', None) or CameraSettings()
                same_model = settings.model == current.model and settings.backend == current.backend
                serial = current.serial if same_model else settings.serial
                saved = save_camera_settings(app_paths.config_path(), replace(settings, serial=serial))
                self._camera_settings = replace(current, **saved, serial=serial,
                                                capture_only=current.capture_only and settings.backend != 'opencv')
                self._camera_settings_error = None
                self._camera_init_state = 'connecting'
                self._reset_devices_locked()
                self._camera_init_error = None
                self._camera_init_state = 'ready'
                status = self.get_camera_status()
                return bool(status.get('available')), status.get('message') or 'Camera ready.'
            except Exception as exc:
                self._camera_init_error = str(exc) or exc.__class__.__name__
                self._camera_init_state = 'error'
                Logger.error('PhotoboothApp: camera setup failed: %s', exc)
                return False, f'Camera selected but unavailable: {exc}'
            finally:
                try:
                    if lock is not None:
                        lock.release()
                except Exception:
                    pass

        if callable(on_complete):
            def _worker():
                res = _reopen()
                Clock.schedule_once(lambda _dt: on_complete(*res), 0)
            threading.Thread(target=_worker, name='photobooth-camera-apply', daemon=True).start()
            return None

        return _reopen()

    def get_active_session(self):
        session = getattr(self, '_active_session', None)
        if session is not None and getattr(session, 'status', 'active') == 'active':
            return session
        return None

    def get_camera_status(self):
        """Read-only camera readiness for event preflight (never swaps cameras)."""
        state = getattr(self, '_camera_init_state', 'unknown')
        settings = getattr(self, '_camera_settings', None)
        configured_model = getattr(settings, 'model', None) if settings is not None else None
        configured_backend = getattr(settings, 'backend', None) if settings is not None else None
        if state == 'connecting' and getattr(self, 'devices', None) is None:
            model = configured_model or 'Selected camera'
            return {
                'available': False,
                'connecting': True,
                'state': 'connecting',
                'backend': configured_backend,
                'model': model,
                'message': f'Connecting to {model}…',
            }
        devices = getattr(self, 'devices', None)
        if devices is None:
            detail = (getattr(self, '_camera_init_error', None)
                      or getattr(self, '_camera_settings_error', None))
            message = ('The selected camera is not available. Connect it and use the '
                       'documented USB/PTP steps; the built-in camera is never substituted.')
            if detail:
                message = f'{message} Detail: {detail}'
            return {
                'available': False,
                'backend': getattr(self, 'CAMERA_BACKEND', None),
                'model': getattr(self, 'CAMERA_MODEL', None),
                'message': message,
            }
        try:
            camera_health = getattr(devices, 'get_camera_health', None)
            status = camera_health() if callable(camera_health) else devices.get_diagnostic_status()
        except Exception as exc:
            return {'available': False, 'message': f'Camera status unavailable: {exc}'}
        available = bool(status.get('camera_ok'))
        message = '' if available else ('Check the USB cable and tether mode. Close other camera '
                                        'applications and reconnect. See docs/CAMERA-COMPATIBILITY.md.')
        return {
            'available': available,
            'connecting': False,
            'state': 'connected' if available else 'error',
            'backend': status.get('backend') or configured_backend,
            'model': status.get('model') or configured_model,
            'port': status.get('port'),
            'name': status.get('camera_name'),
            'capabilities': status.get('capabilities', {}),
            'message': message,
        }

    def get_storage_status(self):
        try:
            usage = self.get_disk_usage()
            critical = self.is_disk_space_critical()
        except Exception as exc:
            return {'ok': False, 'message': f'Storage could not be checked: {exc}'}
        return {
            'ok': not critical,
            'free_gb': usage.get('free_gb'),
            'total_gb': usage.get('total_gb'),
            'used_percent': usage.get('used_percent'),
            'message': '' if not critical else 'Photo storage is low on free space.',
        }

    def get_diagnostic_status(self):
        """Collect read-only health data without taking control of camera or printer."""
        devices = getattr(self, 'devices', None)
        if devices is None:
            devices_status = {
                'camera_ok': False,
                'camera_name': None,
                'printer_ok': False,
                'printer_name': None,
                'printer_state': 'unavailable',
                'printer_reasons': ['unavailable'],
            }
        else:
            devices_status = devices.get_diagnostic_status()
        usage = self.get_disk_usage()
        devices_status.update({
            'print_limit': self.get_print_limit_info(),
            'printer_config_name': self.PRINTER,
            'web_ok': self.web_server.is_running(),
            'web_port': self.WEB_PORT,
            'storage_ok': not self.is_disk_space_critical(),
            'storage': usage,
            'camera_reconnecting': self._device_reconnecting,
        })
        if not devices_status['camera_ok']:
            self.request_camera_reconnect()
        return devices_status

    def cancel_stale_print_jobs(self):
        count = self.devices.cancel_stale_print_jobs(strict=True)
        self._print_state_uncertain = False
        return count

    def request_camera_reconnect(self):
        """Retry camera discovery in the background without freezing the kiosk UI."""
        if not self._device_reconnect_lock.acquire(blocking=False):
            return
        try:
            now = time.monotonic()
            if self._device_reconnecting or now - self._device_reconnect_last_attempt < 5:
                return
            self._device_reconnecting = True
            self._camera_init_state = 'connecting'
            self._device_reconnect_last_attempt = now
        finally:
            self._device_reconnect_lock.release()

        def reconnect():
            with self._device_reconnect_lock:
                try:
                    self._reset_devices_locked()
                    self._camera_init_error = None
                    self._camera_init_state = 'connected'
                    Logger.info('PhotoboothApp: camera reconnected')
                except Exception as exc:
                    Logger.warning('PhotoboothApp: camera reconnect failed: %s', exc)
                    self._camera_init_error = str(exc) or exc.__class__.__name__
                    self._camera_init_state = 'error'
                finally:
                    self._device_reconnecting = False
                    if self._camera_init_state == 'connecting':
                        self._camera_init_state = (
                            'connected' if getattr(self, 'devices', None) is not None
                            else 'error')
                    Clock.schedule_once(lambda _dt: self._notify_camera_status_changed(), 0)

        threading.Thread(target=reconnect, name='photobooth-camera-reconnect', daemon=True).start()

    def track_print_sent(self):
        self.stats_store.track_print()

    def track_feedback(self, positive):
        self.stats_store.track_feedback(positive)

    def trigger_print(self, copies, format=0):
        Logger.info('PhotoboothApp: trigger_print().')
        if not self.has_printer():
            raise PrinterStatusError(self.get_printer_status().get('reasons'))
        if not self.stats_store.can_print():
            raise RuntimeError('Print limit reached')
        options = self.print_formats[format].get_print_params()
        options['copies'] = str(copies)
        Logger.info('PhotoboothApp: print request format=%s copies=%s printer_available=%s', format, copies, self.has_printer())
        self._log_disk_space('before_print')
        
        # Use duplicated print output only for templates that generate one.
        print_collage = self.get_collage().replace('.jpg', '_print.jpg')
        if self.print_formats[format].uses_print_version() and os.path.exists(print_collage):
            Logger.info(f'PhotoboothApp: Using print version: {print_collage}')
            return self.devices.print(print_collage, options)

        collage = self.get_collage() if os.path.exists(self.get_collage()) else self.get_saved_collage()
        if collage is None:
            raise FileNotFoundError('No collage available to print')
        return self.devices.print(collage, options)

    def start_photo_task(self, target, *args):
        def run_target():
            try:
                target(*args)
            except Exception:
                with self._pending_photo_lock:
                    self._pending_photo_error = traceback.format_exc()
                Logger.error(self._pending_photo_error)

        task = threading.Thread(target=run_target, name='photobooth-photo-task', daemon=True)
        with self._pending_photo_lock:
            self._pending_photo_error = None
            self._pending_photo_started_at = time.monotonic()
            self.pending_photo_tasks = [task for task in self.pending_photo_tasks if task.is_alive()]
            self.pending_photo_tasks.append(task)
        task.start()

    def has_pending_photo_tasks(self):
        with self._pending_photo_lock:
            self.pending_photo_tasks = [task for task in self.pending_photo_tasks if task.is_alive()]
            if not self.pending_photo_tasks:
                self._pending_photo_started_at = None
            return bool(self.pending_photo_tasks)

    def has_pending_photo_tasks_timed_out(self, timeout_seconds=None):
        timeout = timeout_seconds or self.SAVE_TIMEOUT
        with self._pending_photo_lock:
            return bool(
                self._pending_photo_started_at is not None
                and any(task.is_alive() for task in self.pending_photo_tasks)
                and time.monotonic() - self._pending_photo_started_at >= timeout
            )

    def get_pending_photo_error(self):
        with self._pending_photo_lock:
            return self._pending_photo_error

    def clear_pending_photo_error(self):
        with self._pending_photo_lock:
            self._pending_photo_error = None

    def is_print_completed(self, print_task_id):
        try:
            status = self.devices.get_print_status(print_task_id)
            Logger.info('PhotoboothApp: print status task=%s status=%s', print_task_id, status)
            return status == 'sent'
        except Exception as exc:
            Logger.error('PhotoboothApp: print status check failed task=%s error=%s', print_task_id, exc)
            return False

    def reset_devices(self, reason='unknown'):
        Logger.warning('PhotoboothApp: resetting devices reason=%s', reason)
        lock = getattr(self, '_device_reconnect_lock', None)
        if lock is None:
            self._reset_devices_locked()
        else:
            with lock:
                self._reset_devices_locked()
        self._log_runtime_snapshot('devices_reset')

    def _reset_devices_locked(self):
        old_devices = getattr(self, 'devices', None)
        if old_devices is not None:
            try:
                old_devices.close()
            except Exception as exc:
                Logger.error('PhotoboothApp: refusing to build a second camera owner: %s', exc)
                raise RuntimeError(
                    'Camera handle is still owned by a stuck native operation; restart the booth.'
                ) from exc
            if (getattr(old_devices, 'restart_required', False)
                    or getattr(old_devices, 'released', True) is False):
                raise RuntimeError('Camera handle could not be released; restart the booth.')
            self.devices = None
        self.devices = self._build_devices()

    def recover_devices_and_return_home(self, reason='unknown'):
        def recover():
            try:
                self.abandon_background_processes(kind='shot', reason=reason)
                self.reset_devices(reason=reason)
                self.request_transition_to(ScreenMgr.START)
            except Exception as exc:
                Logger.error('PhotoboothApp: device recovery failed: %s', exc)
                Logger.error(traceback.format_exc())
                self.enter_maintenance_mode(
                    message=self.t('camera.recovery_failed'),
                )

        threading.Thread(target=recover, name='photobooth-device-recovery', daemon=True).start()

    def save_collage(self):
        Logger.info('PhotoboothApp: save_collage().')
        if not self.ensure_disk_space_or_maintenance():
            raise RuntimeError('Photo storage is almost full')
        # Each guest session captures into its own tmp directory so a late frame can
        # never be picked up by the next guest's collage.
        source_directory = self._current_tmp_directory()
        if not os.path.isdir(source_directory):
            return
        all_files = os.listdir(source_directory)
        if len(all_files) == 0: return

        from PIL import Image
        with Image.open(os.path.join(source_directory, 'collage.jpg')) as image:
            image.load()
        now = datetime.now()
        while True:
            destination = os.path.join(self.save_directory, now.strftime('%Y%m%d_%H%M%S'))
            try:
                os.makedirs(destination, exist_ok=False)
                break
            except FileExistsError:
                now += timedelta(seconds=1)

        # Move to save_directory (exclude small previews and print versions)
        moved_files = 0
        for f in all_files:
            if '_small' in f or '_print' in f: continue
            src_path = os.path.join(source_directory, f)
            dst_path = os.path.join(destination, f)
            try:
                FileUtils.move_file(src_path, dst_path)
                moved_files += 1
            except FileNotFoundError:
                Logger.warning('PhotoboothApp: file disappeared before save: %s', src_path)
            except Exception as exc:
                Logger.error('PhotoboothApp: failed to save %s to %s: %s', src_path, dst_path, exc)
                raise

        if not os.path.isfile(os.path.join(destination, 'collage.jpg')):
            raise FileNotFoundError('The final collage disappeared during save')
        self.last_saved_session_directory = destination
        self._log_disk_space('after_save')
        session_id = os.path.basename(destination)
        for _ in range(moved_files):
            self.stats_store.track_photo_taken(session_id=session_id)
        self._cleanup_session_tmp_directory()
        self._complete_active_session(destination if moved_files else None)

    def _cleanup_session_tmp_directory(self):
        directory = getattr(self, '_session_tmp_directory', None)
        if not directory:
            return
        try:
            if os.path.isdir(directory) and not os.listdir(directory):
                os.rmdir(directory)
        except OSError as exc:
            Logger.debug('PhotoboothApp: could not remove session tmp dir %s: %s', directory, exc)

    def delete_last_saved_session(self):
        destination = self.last_saved_session_directory
        if not destination:
            return False
        try:
            shutil.rmtree(destination)
        except FileNotFoundError:
            pass
        except Exception as exc:
            raise OSError(f'Failed to remove saved session {destination}: {exc}') from exc
        self.last_saved_session_directory = None
        Logger.info('PhotoboothApp: removed saved session %s', destination)
        return True

    def purge_tmp(self):
        # Delete leftover files and stale per-session tmp dirs. The active session's
        # directory is preserved; the session itself is abandoned before leaving the booth.
        active_directory = getattr(self, '_session_tmp_directory', None)
        if not os.path.isdir(self.tmp_directory):
            return
        removed_files = 0
        for entry in os.listdir(self.tmp_directory):
            src_path = os.path.join(self.tmp_directory, entry)
            if os.path.isfile(src_path):
                try:
                    if FileUtils.remove_file(src_path):
                        removed_files += 1
                except Exception as exc:
                    Logger.warning('PhotoboothApp: failed to purge temp file %s: %s', src_path, exc)
                continue
            if not os.path.isdir(src_path):
                continue
            if active_directory and os.path.abspath(src_path) == os.path.abspath(active_directory):
                continue
            try:
                shutil.rmtree(src_path)
                removed_files += 1
            except Exception as exc:
                Logger.warning('PhotoboothApp: failed to purge session temp dir %s: %s', src_path, exc)
        Logger.info('PhotoboothApp: purged tmp directory removed_files=%s', removed_files)

def _run_self_test():
    """Headless verification used by the packaged .app (no window, no camera)."""
    import json
    import tempfile

    import cv2
    import numpy as np

    from libs import app_paths
    from libs.layout_schema import get_capture_count, validate_layout
    from libs.template_collage import TemplateCollage, load_templates

    results = {'product_name': 'InfiBooth', 'frozen': app_paths.is_frozen()}
    try:
        app_paths.seed_user_data()
        results['data_root'] = str(app_paths.data_root())
        results['resource_root'] = str(app_paths.resource_root())
        config = Config()
        results['config_path'] = str(app_paths.config_path())
        results['dcim'] = config.get_dcim_directory()
        templates = load_templates()
        results['templates'] = [template.get_filename() for template in templates]

        # Existing-data compatibility: read-only counts from a real/pre-existing data root.
        try:
            from libs.events import EventStore
            from libs.sessions import SessionStore

            events_root = os.path.join(config.get_events_directory())
            event_store = EventStore(events_root)
            events = event_store.list_events()
            session_store = SessionStore(events_root)
            session_total = 0
            for event in events:
                session_total += len(session_store.list_sessions(event['id']))
            results['events'] = len(events)
            results['sessions'] = session_total
            results['legacy_sessions'] = len(
                session_store.legacy_sessions(os.path.join(config.get_dcim_directory(), 'save')))
        except Exception as exc:
            results['events'] = None
            results['sessions'] = None
            results['legacy_sessions'] = None
            results.setdefault('data_warnings', []).append(f'existing data scan failed: {exc}')

        workspace = tempfile.mkdtemp(prefix='photobooth-selftest-')
        sources = []
        for index, colour in enumerate(((40, 90, 160), (160, 90, 40))):
            image = np.full((400, 600, 3), colour, dtype=np.uint8)
            cv2.putText(image, f'SOURCE {index}', (40, 220), cv2.FONT_HERSHEY_SIMPLEX,
                        1.2, (255, 255, 255), 3)
            path = os.path.join(workspace, f'source{index}.jpg')
            cv2.imwrite(path, image)
            sources.append(path)

        layout = {
            'schema_version': 2,
            'name': 'Self Test',
            'page': {'width': 300, 'height': 900},
            'photos': [
                {'x': 15, 'y': 15, 'width': 270, 'height': 270, 'source': 0,
                 'crop': {'x': 0.5, 'y': 0.5, 'zoom': 1.0}},
                {'x': 15, 'y': 315, 'width': 270, 'height': 270, 'source': 1,
                 'crop': {'x': 0.4, 'y': 0.6, 'zoom': 1.2}},
                {'x': 15, 'y': 615, 'width': 270, 'height': 270, 'source': 0,
                 'crop': {'x': 0.2, 'y': 0.2, 'zoom': 1.5}},
            ],
        }
        results['layout_errors'] = validate_layout(layout)
        results['capture_count'] = get_capture_count(layout)
        layout_path = os.path.join(workspace, 'layout.json')
        with open(layout_path, 'w', encoding='utf-8') as handle:
            json.dump(layout, handle)
        output_path = os.path.join(workspace, 'render.jpg')
        template = TemplateCollage(layout_path)
        rendered = template.assemble(sources[:results['capture_count']], output_path=output_path)
        results['render_shape'] = list(rendered.shape)
        results['render_file_bytes'] = os.path.getsize(output_path)
        results['preview_shape'] = list(cv2.imread(template.get_preview()).shape)
        results['ok'] = (
            not results['layout_errors']
            and results['capture_count'] == 2
            and results['render_shape'] == [900, 300, 3]
            and results['render_file_bytes'] > 1000
        )
    except Exception as exc:
        results['ok'] = False
        results['error'] = f'{type(exc).__name__}: {exc}'
        results['traceback'] = traceback.format_exc()
    print('SELFTEST_JSON ' + json.dumps(results), flush=True)
    return 0 if results.get('ok') else 1


if __name__ == '__main__':
    if '--self-test' in sys.argv:
        sys.exit(_run_self_test())
    app = PhotoboothApp()
    app.run()
    sys.exit(getattr(app, 'exit_code', 0))
