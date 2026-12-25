import configparser
import ast
import re
from pathlib import Path

from libs import app_paths

# Read-only bundled resources (repo root in development, .app Resources when frozen).
RESOURCE_ROOT = app_paths.resource_root()
# Writable user data (repo root in development, Application Support when frozen).
DATA_ROOT = app_paths.data_root()
# Legacy name kept for importers; resources are the read-only side.
PROJECT_ROOT = RESOURCE_ROOT
CONFIG_PATH = app_paths.config_path()
_DEFAULT_CONFIG_PATH = CONFIG_PATH
DEFAULT_STARTSCREEN_BACKGROUND_IMAGE = Path('./assets/backgrounds/bg_start.jpeg')
DEFAULT_STARTSCREEN_TEXT_COLOR = '#FFFFFF'
DEFAULT_STARTSCREEN_SHOW_TITLE = True
DEFAULT_STARTSCREEN_SHOW_INSTRUCTIONS = True

class Config:
    def __init__(self, config_path=None):
        self.config = configparser.ConfigParser()
        if config_path is not None:
            resolved_path = Path(config_path)
        elif CONFIG_PATH != _DEFAULT_CONFIG_PATH:
            resolved_path = Path(CONFIG_PATH)
        else:
            dynamic_path = app_paths.config_path()
            resolved_path = dynamic_path if dynamic_path.is_file() else Path(CONFIG_PATH)
        loaded_files = self.config.read(resolved_path)
        if not loaded_files:
            raise FileNotFoundError(f'Cannot load configuration file: {resolved_path}')

    def _get_value(self, getter_name, sections, option, fallback=None):
        getter = getattr(self.config, getter_name)
        for section in sections:
            if self.config.has_option(section, option):
                return getter(section, option)
        return fallback

    def _get_string(self, sections, option, fallback=''):
        return self._get_value('get', sections, option, fallback=fallback)

    def _get_boolean(self, sections, option, fallback=False):
        return self._get_value('getboolean', sections, option, fallback=fallback)

    def _get_int(self, sections, option, fallback=0):
        return self._get_value('getint', sections, option, fallback=fallback)

    def _get_float(self, sections, option, fallback=0.0):
        return self._get_value('getfloat', sections, option, fallback=fallback)

    def get_fullscreen(self):
        return self._get_boolean(('Global',), 'FULLSCREEN', fallback=True)

    def get_share(self):
        return self._get_boolean(('Global',), 'SHARE', fallback=True)

    def get_ringled(self):
        return self._get_boolean(('Global',), 'RINGLED', fallback=False)

    def get_admin_password(self):
        password = self._get_string(('Global',), 'ADMIN_PASSWORD', fallback='').strip()
        return password if password and password.upper() != 'NONE' else None

    def get_language(self):
        language = self._get_string(('Global',), 'LANGUAGE', fallback='en').strip().lower()
        return language if language in {'en', 'fr'} else 'en'

    def _get_startscreen_configured_background_path(self):
        configured_path = self._get_string(
            ('StartScreen',),
            'BACKGROUND_IMAGE',
            fallback=str(DEFAULT_STARTSCREEN_BACKGROUND_IMAGE),
        ).strip()
        background_path = Path(configured_path).expanduser() if configured_path else DEFAULT_STARTSCREEN_BACKGROUND_IMAGE
        if not background_path.is_absolute():
            # Custom/user assets live in the writable data root; bundled defaults fall back
            # to the read-only resource root (dev: both are the repo root).
            data_candidate = DATA_ROOT / background_path
            background_path = data_candidate if data_candidate.exists() else RESOURCE_ROOT / background_path
        return background_path.resolve()

    def _has_missing_custom_startscreen_background(self):
        configured_background_path = self._get_startscreen_configured_background_path()
        default_background_path = (RESOURCE_ROOT / DEFAULT_STARTSCREEN_BACKGROUND_IMAGE).resolve()
        return configured_background_path != default_background_path and not configured_background_path.is_file()

    def get_startscreen_background_image(self):
        background_path = self._get_startscreen_configured_background_path()
        if not background_path.is_file():
            background_path = RESOURCE_ROOT / DEFAULT_STARTSCREEN_BACKGROUND_IMAGE
        return str(background_path.resolve())

    def get_startscreen_text_color(self):
        color = self._get_string(
            ('StartScreen',),
            'TEXT_COLOR',
            fallback=DEFAULT_STARTSCREEN_TEXT_COLOR,
        ).strip().upper()
        if re.fullmatch(r'#?[0-9A-F]{6}', color):
            return f'#{color.lstrip("#")}'
        return DEFAULT_STARTSCREEN_TEXT_COLOR

    def get_startscreen_show_title(self):
        return self._get_boolean(('StartScreen',), 'SHOW_TITLE', fallback=DEFAULT_STARTSCREEN_SHOW_TITLE)

    def get_startscreen_show_instructions(self):
        return self._get_boolean(('StartScreen',), 'SHOW_INSTRUCTIONS', fallback=DEFAULT_STARTSCREEN_SHOW_INSTRUCTIONS)

    def get_web_port(self):
        try:
            port = self._get_int(('Sharing',), 'PORT', fallback=5000)
        except ValueError:
            return 5000
        return port if 1 <= port <= 65535 else 5000

    def get_reclaim_ptp_daemon(self):
        """Whether the app may release macOS's PTP daemon if it blocks a gPhoto2 camera."""
        return self._get_boolean(('Camera',), 'RECLAIM_PTP_DAEMON', fallback=False)

    def get_camera_settings(self):
        """Explicit camera selection passed to DeviceUtils on every construction path."""
        from libs.camera_settings import CameraSettings, validate_camera_settings
        backend = self._get_string(('Camera',), 'BACKEND', fallback='auto').strip().lower() or 'auto'
        if backend not in ('auto', 'gphoto2', 'opencv', 'picamera2'):
            raise ValueError(
                f'Invalid [Camera] BACKEND={backend!r}; expected auto, gphoto2, opencv or picamera2'
            )
        model = self._get_string(('Camera',), 'MODEL', fallback='').strip() or None
        port = self._get_string(('Camera',), 'PORT', fallback='').strip() or None
        try:
            opencv_index = int(self._get_string(('Camera',), 'OPENCV_INDEX', fallback='-1').strip() or -1)
        except ValueError as exc:
            raise ValueError('[Camera] OPENCV_INDEX must be an integer (-1 for automatic)') from exc
        if opencv_index < -1:
            raise ValueError('[Camera] OPENCV_INDEX must be -1 or greater')
        raw_rotation = self._get_string(('Camera',), 'PREVIEW_ROTATION', fallback='0').strip()
        try:
            preview_rotation = int(raw_rotation or '0')
        except ValueError:
            preview_rotation = 0
        return validate_camera_settings(CameraSettings(
            backend=backend, model=model, port=port, opencv_index=opencv_index,
            capture_only=self._get_boolean(('Camera',), 'CAPTURE_ONLY', fallback=False),
            preview_rotation=preview_rotation,
            serial=self._get_string(('Camera',), 'SERIAL', fallback='')))

    def get_sharing_mode(self):
        mode = self._get_string(('Sharing',), 'MODE', fallback='auto').strip().lower() or 'auto'
        if mode not in ('auto', 'lan', 'hotspot'):
            raise ValueError(f'Invalid [Sharing] MODE={mode!r}; expected auto, lan or hotspot')
        return mode

    def get_share_base_url(self):
        """Explicit public base URL (works off the venue LAN when configured)."""
        return self._get_string(('Sharing',), 'BASE_URL', fallback='').strip() or None

    def get_public_gallery(self):
        return self._get_boolean(('Sharing',), 'PUBLIC_GALLERY', fallback=False)

    def get_share_token_ttl_hours(self):
        return max(1, self._get_int(('Sharing',), 'TOKEN_TTL_HOURS', fallback=24))

    def get_whatsapp_enabled(self):
        return self._get_boolean(('Sharing',), 'WHATSAPP_ENABLED', fallback=True)

    def get_email_enabled(self):
        return self._get_boolean(('Sharing',), 'EMAIL_ENABLED', fallback=False)

    def get_email_settings(self):
        """SMTP settings; the password is read from the environment variable named here."""
        return {
            'enabled': self.get_email_enabled(),
            'host': self._get_string(('Sharing',), 'SMTP_HOST', fallback='').strip(),
            'port': self._get_int(('Sharing',), 'SMTP_PORT', fallback=587),
            'user': self._get_string(('Sharing',), 'SMTP_USER', fallback='').strip(),
            'password_env': self._get_string(
                ('Sharing',), 'SMTP_PASSWORD_ENV', fallback='PHOTOBOOTH_SMTP_PASSWORD'
            ).strip(),
            'from_address': self._get_string(('Sharing',), 'EMAIL_FROM', fallback='').strip(),
        }

    def get_framedays_share_url(self):
        return self._get_string(('Sharing',), 'FRAMEDAYS_SHARE_URL', fallback='').strip() or None

    def get_framed_sync_directory(self):
        raw = self._get_string(('Sharing',), 'FRAMED_SYNC_DIRECTORY', fallback='').strip()
        if not raw:
            return None
        return str(Path(raw).expanduser().resolve())

    def get_public_upload_settings(self):
        from libs.photo_exports import parse_framedays_share_url

        parsed = parse_framedays_share_url(self.get_framedays_share_url())
        explicit_url = self._get_string(('Sharing',), 'PUBLIC_UPLOAD_URL', fallback='').strip() or None
        return {
            'upload_url': explicit_url or (parsed['upload_url'] if parsed else None),
            'token_env': self._get_string(
                ('Sharing',), 'PUBLIC_UPLOAD_TOKEN_ENV', fallback='PHOTOBOOTH_UPLOAD_TOKEN'
            ).strip(),
            'max_edge': max(0, self._get_int(('Sharing',), 'PUBLIC_UPLOAD_MAX_EDGE', fallback=1800)),
            'share_token': parsed['share_token'] if parsed else None,
            'folder': parsed['folder'] if parsed else None,
        }

    def get_gdrive_settings(self):
        """Opt-in Google Drive background delivery settings (tokens live in 0o600 token file)."""
        return {
            'enabled': self._get_boolean(('GoogleDrive',), 'ENABLED', fallback=False),
            'folder_id': self._get_string(('GoogleDrive',), 'FOLDER_ID', fallback='').strip() or None,
            'upload_originals': self._get_boolean(('GoogleDrive',), 'UPLOAD_ORIGINALS', fallback=False),
            'public_file_link': self._get_boolean(('GoogleDrive',), 'PUBLIC_FILE_LINK', fallback=True),
            'token_file': self._get_string(('GoogleDrive',), 'TOKEN_FILE', fallback='').strip() or None,
        }

    def get_events_directory(self):
        directory = self._get_string(('Events',), 'DATA_DIRECTORY', fallback='./DCIM/events')
        path = Path(directory).expanduser()
        if not path.is_absolute():
            path = DATA_ROOT / path
        return str(path.resolve())

    def get_active_event_override(self):
        return self._get_string(('Events',), 'ACTIVE_EVENT', fallback='').strip() or None

    def get_countdown(self):
        return self._get_int(('Capture', 'Picture'), 'COUNTDOWN', fallback=5)

    def get_capture_timeout(self):
        return max(5, self._get_int(('Capture', 'Picture'), 'CAPTURE_TIMEOUT', fallback=15))

    def get_processing_timeout(self):
        return max(5, self._get_int(('Capture', 'Picture'), 'PROCESSING_TIMEOUT', fallback=30))

    def get_save_timeout(self):
        return max(5, self._get_int(('Storage', 'Picture'), 'SAVE_TIMEOUT', fallback=30))

    def get_dcim_directory(self):
        dcim_directory = self._get_string(('Storage', 'Picture'), 'DCIM_DIRECTORY', fallback='./DCIM')
        path = Path(dcim_directory).expanduser()
        if not path.is_absolute():
            path = DATA_ROOT / path
        return str(path.resolve())

    def get_photo_export_directory(self):
        value = self._get_string(('Storage',), 'PHOTO_EXPORT_DIRECTORY', fallback='').strip()
        if not value:
            return str(app_paths.photo_exports_dir())
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = DATA_ROOT / path
        return str(path.resolve())

    def get_disk_min_free_gb(self):
        return max(0.0, self._get_float(('Storage', 'Picture'), 'DISK_MIN_FREE_GB', fallback=2.0))

    def get_disk_max_used_percent(self):
        return min(100.0, max(0.0, self._get_float(('Storage', 'Picture'), 'DISK_MAX_USED_PERCENT', fallback=90.0)))

    def get_log_retention_days(self):
        return max(1, self._get_int(('Log', 'Global'), 'LOG_RETENTION_DAYS', fallback=14))

    def get_log_max_files(self):
        return max(1, self._get_int(('Log', 'Global'), 'LOG_MAX_FILES', fallback=40))

    def get_printer_wait_timeout(self):
        return max(5, self._get_int(('Print', 'Picture'), 'PRINTER_WAIT_TIMEOUT', fallback=45))

    def get_usb_export_enabled(self):
        return self._get_boolean(('USB', 'Picture'), 'USB_EXPORT', fallback=True)

    def get_usb_min_free_gb(self):
        return max(0.0, self._get_float(('USB', 'Picture'), 'USB_MIN_FREE_GB', fallback=1.0))

    def get_usb_copy_timeout(self):
        return max(10, self._get_int(('USB', 'Picture'), 'USB_COPY_TIMEOUT', fallback=300))

    def get_printer(self):
        printer = self._get_string(('Print', 'Picture'), 'PRINTER', fallback='None').strip()
        if not printer:
            return None
        normalized_printer = printer.lower()
        if normalized_printer == 'none':
            return None
        if normalized_printer == 'auto':
            return 'auto'
        return printer

    def get_max_prints(self):
        max_prints = self._get_string(('Print', 'Picture'), 'MAX_PRINTS', fallback='None').strip()
        if not max_prints or max_prints.upper() == 'NONE':
            return None
        try:
            return max(0, int(max_prints))
        except ValueError:
            return None

    def get_calibration(self):
        calibration = self._get_string(('Capture', 'Picture'), 'CALIBRATION', fallback='None').strip()
        if not calibration or calibration.upper() == 'NONE':
            return None
        try:
            return ast.literal_eval(calibration)
        except (ValueError, SyntaxError):
            return None

    def get_filters(self):
        return self._get_boolean(('Capture', 'Picture'), 'FILTERS', fallback=False)

    def get_preview_blur_refresh_frames(self):
        return max(1, self._get_int(('Capture', 'Picture'), 'PREVIEW_BLUR_REFRESH_FRAMES', fallback=3))

    def get_blur_camera(self):
        return self._get_boolean(('Capture', 'Picture'), 'BLUR_CAMERA', fallback=False)

    def get_blur_images(self):
        return self._get_boolean(('Capture', 'Picture'), 'BLUR_IMAGES', fallback=False)

    def get_blur_collage(self):
        return self._get_boolean(('Capture', 'Picture'), 'BLUR_COLLAGE', fallback=False)

    _EXPOSURE_KEYS = ('SHUTTERSPEED', 'APERTURE', 'ISO')

    def get_follow_camera_exposure(self):
        """True (default): leave exposure exactly as configured on the camera.

        InfiBooth must not make its own shutter speed/aperture/ISO decisions. Existing
        config files without this option get the camera-following behaviour too.
        """
        return self._get_boolean(('Camera',), 'FOLLOW_CAMERA_EXPOSURE', fallback=True)

    def _get_dslr_params(self, section):
        """Returns a dict param -> value for the given DSLR section. Empty or None value = do not set."""
        keys = ['SHUTTERSPEED', 'APERTURE', 'FOCUSMODE', 'ISO']
        out = {}
        if not self.config.has_section(section):
            return out
        follow_exposure = self.get_follow_camera_exposure()
        for k in keys:
            if follow_exposure and k in self._EXPOSURE_KEYS:
                # The camera is the source of truth for exposure.
                continue
            if self.config.has_option(section, k):
                v = self.config.get(section, k).strip()
                if v and v.upper() != 'NONE':
                    out[k] = v
        return out

    def get_dslr_liveview_params(self):
        return self._get_dslr_params('DSLR_Liveview')

    def get_dslr_capture_params(self):
        return self._get_dslr_params('DSLR_Capture')
