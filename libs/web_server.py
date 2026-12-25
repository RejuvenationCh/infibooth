import configparser
import hmac
import io
import json
import os
import re
import shutil
import tempfile
import threading
import time
import zipfile
from collections import deque
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlsplit
from flask import Flask, Response, jsonify, request, send_file, render_template, redirect, session
from werkzeug.serving import WSGIRequestHandler, make_server
from kivy.logger import Logger
from libs import app_paths
from libs.config import DEFAULT_STARTSCREEN_BACKGROUND_IMAGE, Config
from libs.i18n import I18n

class GuestSafeRequestHandler(WSGIRequestHandler):
    def log_request(self, code='-', size='-'):
        if self.path.startswith('/s/'):
            self.log('info', '"%s /s/[redacted]" %s %s', self.command, code, size)
        else:
            super().log_request(code, size)


class WebServer:
    """Flask web server for photo gallery with captive portal."""

    SESSION_PATTERN = re.compile(r'^\d{8}_\d{6}$')
    IMAGE_FILENAME_PATTERN = re.compile(r'^(?:collage|capture-\d+)\.jpg$', re.IGNORECASE)
    LOG_FILENAME_PATTERN = re.compile(r'^[A-Za-z0-9._-]+$')
    GUEST_TOKEN_PATTERN = re.compile(r'^[A-Za-z0-9_-]{16,64}$')
    EVENT_ID_PATTERN = re.compile(r'^[0-9a-f]{32}$')
    GUEST_EMAIL_PATTERN = re.compile(r'^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$')
    GUEST_PHOTO_EXTENSIONS = ('.jpg', '.jpeg', '.png')
    GUEST_ACCENT_DEFAULT = '#007bff'
    GUEST_ACCENT_PATTERN = re.compile(r'^#[0-9A-Fa-f]{6}$')
    GUEST_LOGO_PATTERN = re.compile(r'^[A-Za-z0-9._-]{1,120}$')
    GUEST_EMAIL_RATE_LIMIT_MAX = 3
    GUEST_EMAIL_RATE_LIMIT_WINDOW_SECONDS = 60
    EVENT_NAME_MAX_LENGTH = 120
    BRANDING_TEXT_MAX_LENGTH = 120
    START_SCREEN_BACKGROUND_UPLOAD_FIELD = 'startscreen_background_upload'
    START_SCREEN_BACKGROUND_REMOVE_FIELD = 'startscreen_background_remove'
    DELETE_ALL_PASSWORD_FIELD = 'delete_all_password'
    START_SCREEN_BACKGROUND_DEFAULT = str(DEFAULT_STARTSCREEN_BACKGROUND_IMAGE)
    START_SCREEN_BACKGROUND_BASENAME = 'bg_custom'
    START_SCREEN_BACKGROUND_EXTENSIONS = ('.jpg', '.jpeg', '.png')
    START_SCREEN_TEXT_COLOR_DEFAULT = '#FFFFFF'
    START_SCREEN_SHOW_TITLE_DEFAULT = True
    START_SCREEN_SHOW_INSTRUCTIONS_DEFAULT = True
    DSLR_SHUTTERSPEED_CHOICES = [
        ('', 'As defined on DSLR'),
        ('1/30', '1/30'),
        ('1/60', '1/60'),
        ('1/80', '1/80'),
        ('1/100', '1/100'),
        ('1/125', '1/125'),
        ('1/160', '1/160'),
        ('1/200', '1/200'),
        ('1/250', '1/250'),
        ('1/320', '1/320'),
        ('1/400', '1/400'),
        ('1/500', '1/500'),
    ]
    DSLR_APERTURE_CHOICES = [
        ('', 'As defined on DSLR'),
        ('1.8', '1.8'),
        ('2', '2'),
        ('2.8', '2.8'),
        ('4', '4'),
        ('5.6', '5.6'),
        ('8', '8'),
        ('11', '11'),
        ('13', '13'),
        ('16', '16'),
        ('22', '22'),
    ]
    DSLR_FOCUSMODE_CHOICES = [
        ('', 'As defined on DSLR'),
        ('One Shot', 'One Shot'),
        ('AF-S', 'AF-S'),
        ('AF-A', 'AF-A'),
        ('AF-C', 'AF-C'),
        ('Manual', 'Manual'),
    ]
    DSLR_ISO_CHOICES = [
        ('', 'As defined on DSLR'),
        ('100', '100'),
        ('200', '200'),
        ('400', '400'),
        ('800', '800'),
        ('1600', '1600'),
        ('3200', '3200'),
        ('6400', '6400'),
    ]
    CONFIG_FORM_SECTIONS = (
        {
            'title': 'Global',
            'description': 'General application behavior and admin access.',
            'fields': (
                {'section': 'Global', 'option': 'FULLSCREEN', 'label': 'Fullscreen', 'control': 'checkbox', 'help': 'Launch InfiBooth in fullscreen kiosk mode.'},
                {'section': 'Global', 'option': 'SHARE', 'label': 'Share buttons', 'control': 'checkbox', 'help': 'Display web sharing actions in the booth interface.'},
                {'section': 'Global', 'option': 'RINGLED', 'label': 'Ring LED', 'control': 'checkbox', 'help': 'Enable the SPI ring light hardware.'},
                {'section': 'Global', 'option': 'LANGUAGE', 'label': 'Language', 'control': 'select', 'choices': (('fr', 'Français'), ('en', 'English')), 'help': 'Choose the UI language used by the InfiBooth application.'},
                {'section': 'Global', 'option': 'ADMIN_PASSWORD', 'label': 'Admin password', 'control': 'password', 'placeholder': 'Leave blank to keep current password', 'help': 'Enter a new password, or type None to disable admin login.'},
            ),
        },
        {
            'title': 'Logs',
            'description': 'Log retention settings.',
            'fields': (
                {'section': 'Log', 'option': 'LOG_RETENTION_DAYS', 'label': 'Log retention days', 'control': 'number', 'number_type': 'int', 'min': 1, 'step': 1},
                {'section': 'Log', 'option': 'LOG_MAX_FILES', 'label': 'Maximum log files', 'control': 'number', 'number_type': 'int', 'min': 1, 'step': 1},
            ),
        },
        {
            'title': 'Start screen',
            'description': 'Customize the waiting screen background and title styling.',
            'fields': (
                {'section': 'StartScreen', 'option': 'TEXT_COLOR', 'label': 'Text color', 'control': 'text', 'default': START_SCREEN_TEXT_COLOR_DEFAULT, 'placeholder': '#FFFFFF', 'help': 'Hex color for the title, touch icon and version text.'},
                {'section': 'StartScreen', 'option': 'SHOW_TITLE', 'label': 'Show title', 'control': 'checkbox', 'default': START_SCREEN_SHOW_TITLE_DEFAULT, 'help': 'Display the INFIBOOTH title on the waiting screen.'},
                {'section': 'StartScreen', 'option': 'SHOW_INSTRUCTIONS', 'label': 'Show instructions', 'control': 'checkbox', 'default': START_SCREEN_SHOW_INSTRUCTIONS_DEFAULT, 'help': 'Display the TAP TO START instruction on the waiting screen.'},
            ),
        },
        {
            'title': 'Capture',
            'description': 'Camera countdown, calibration and preview behavior.',
            'fields': (
                {'section': 'Capture', 'option': 'COUNTDOWN', 'label': 'Countdown (seconds)', 'control': 'number', 'number_type': 'int', 'min': 0, 'step': 1},
                {'section': 'Capture', 'option': 'CAPTURE_TIMEOUT', 'label': 'Capture timeout (seconds)', 'control': 'number', 'number_type': 'int', 'min': 5, 'step': 1},
                {'section': 'Capture', 'option': 'PROCESSING_TIMEOUT', 'label': 'Image processing timeout (seconds)', 'control': 'number', 'number_type': 'int', 'min': 5, 'step': 1},
                {'section': 'Capture', 'option': 'CALIBRATION', 'label': 'Calibration', 'control': 'text', 'placeholder': 'None or (zoom, offset_x, offset_y)', 'help': 'This field stays as a raw string because it is produced by the calibration tool.'},
                {'section': 'Capture', 'option': 'FILTERS', 'label': 'Photo filters', 'control': 'checkbox', 'help': 'Allow visitors to choose a filter after each shot.'},
                {'section': 'Capture', 'option': 'BLUR_CAMERA', 'label': 'Blur preview borders', 'control': 'checkbox', 'inline_with_next': True},
                {'section': 'Capture', 'option': 'PREVIEW_BLUR_REFRESH_FRAMES', 'label': 'Preview blur refresh frames', 'control': 'number', 'number_type': 'int', 'min': 1, 'step': 1, 'inline_with_previous': True},
                {'section': 'Capture', 'option': 'BLUR_IMAGES', 'label': 'Blur captured images', 'control': 'checkbox'},
                {'section': 'Capture', 'option': 'BLUR_COLLAGE', 'label': 'Blur collages', 'control': 'checkbox'},
            ),
        },
        {
            'title': 'Storage',
            'description': 'Disk paths and safeguards against full storage.',
            'fields': (
                {'section': 'Storage', 'option': 'DCIM_DIRECTORY', 'label': 'Photo storage directory', 'control': 'text', 'placeholder': './DCIM'},
                {'section': 'Storage', 'option': 'DISK_MIN_FREE_GB', 'label': 'Minimum free space (GB)', 'control': 'number', 'number_type': 'float', 'min': 0, 'step': 0.1},
                {'section': 'Storage', 'option': 'DISK_MAX_USED_PERCENT', 'label': 'Maximum used disk (%)', 'control': 'number', 'number_type': 'float', 'min': 0, 'max': 100, 'step': 0.1},
                {'section': 'Storage', 'option': 'SAVE_TIMEOUT', 'label': 'Photo save timeout (seconds)', 'control': 'number', 'number_type': 'int', 'min': 5, 'step': 1},
            ),
        },
        {
            'title': 'Print & USB',
            'description': 'Printer usage limits and USB export.',
            'fields': (
                {'section': 'Print', 'option': 'PRINTER', 'label': 'Printer name', 'control': 'text', 'placeholder': 'None or auto', 'none_means_empty': True, 'help': 'Leave empty to disable printing, or use auto to pick the first available CUPS printer.'},
                {'section': 'Print', 'option': 'MAX_PRINTS', 'label': 'Maximum prints', 'control': 'number', 'number_type': 'optional_int', 'min': 0, 'step': 1, 'placeholder': 'Unlimited', 'help': 'Leave empty for unlimited prints.'},
                {'section': 'Print', 'option': 'PRINTER_WAIT_TIMEOUT', 'label': 'Printer wait timeout (seconds)', 'control': 'number', 'number_type': 'int', 'min': 5, 'step': 1},
                {'section': 'USB', 'option': 'USB_EXPORT', 'label': 'USB export', 'control': 'checkbox', 'help': 'Automatically copy saved sessions to removable USB media.'},
                {'section': 'USB', 'option': 'USB_MIN_FREE_GB', 'label': 'USB minimum free space (GB)', 'control': 'number', 'number_type': 'float', 'min': 0, 'step': 0.1},
                {'section': 'USB', 'option': 'USB_COPY_TIMEOUT', 'label': 'USB copy timeout (seconds)', 'control': 'number', 'number_type': 'int', 'min': 10, 'step': 1},
            ),
        },
        {
            'title': 'Camera Exposure',
            'description': 'Keep the exposure you set on the camera instead of letting InfiBooth change it.',
            'fields': (
                {'section': 'Camera', 'option': 'FOLLOW_CAMERA_EXPOSURE', 'label': 'Follow camera exposure', 'control': 'checkbox', 'default': True, 'help': 'Recommended. InfiBooth leaves shutter speed, aperture and ISO exactly as set on the camera for both preview and capture. Turn off only if you need the DSLR override values below.'},
            ),
        },
        {
            'title': 'DSLR Liveview',
            'description': 'Advanced exposure overrides; ignored while Follow camera exposure is on.',
            'fields': (
                {'section': 'DSLR_Liveview', 'option': 'SHUTTERSPEED', 'label': 'Shutter speed', 'control': 'select', 'choices': DSLR_SHUTTERSPEED_CHOICES},
                {'section': 'DSLR_Liveview', 'option': 'APERTURE', 'label': 'Aperture', 'control': 'select', 'choices': DSLR_APERTURE_CHOICES},
                {'section': 'DSLR_Liveview', 'option': 'FOCUSMODE', 'label': 'Focus mode', 'control': 'select', 'choices': DSLR_FOCUSMODE_CHOICES},
                {'section': 'DSLR_Liveview', 'option': 'ISO', 'label': 'ISO', 'control': 'select', 'choices': DSLR_ISO_CHOICES},
            ),
        },
        {
            'title': 'DSLR Capture',
            'description': 'Advanced exposure overrides; ignored while Follow camera exposure is on.',
            'fields': (
                {'section': 'DSLR_Capture', 'option': 'SHUTTERSPEED', 'label': 'Shutter speed', 'control': 'select', 'choices': DSLR_SHUTTERSPEED_CHOICES},
                {'section': 'DSLR_Capture', 'option': 'APERTURE', 'label': 'Aperture', 'control': 'select', 'choices': DSLR_APERTURE_CHOICES},
                {'section': 'DSLR_Capture', 'option': 'FOCUSMODE', 'label': 'Focus mode', 'control': 'select', 'choices': DSLR_FOCUSMODE_CHOICES},
                {'section': 'DSLR_Capture', 'option': 'ISO', 'label': 'ISO', 'control': 'select', 'choices': DSLR_ISO_CHOICES},
            ),
        },
    )
    
    def __init__(
        self,
        save_directory,
        host='0.0.0.0',
        port=5000,
        admin_password=None,
        stats_store=None,
        restart_callback=None,
        events_store=None,
        sessions_store=None,
        guest_access=None,
        outbox=None,
        delivery_worker=None,
        sharing_config=None,
        public_gallery=None,
    ):
        self.save_directory = save_directory
        self.host = host
        self.port = port
        self.admin_password = admin_password.strip() if isinstance(admin_password, str) and admin_password.strip() else None
        self.stats_store = stats_store
        self.restart_callback = restart_callback
        self.events_store = events_store
        self.sessions_store = sessions_store
        self.guest_access = guest_access
        self.outbox = outbox
        self.delivery_worker = delivery_worker
        self.sharing_config = sharing_config
        self.config = Config()
        self.public_gallery = self._resolve_public_gallery(public_gallery)
        self._guest_email_attempts = {}
        self._guest_email_lock = threading.Lock()
        self.i18n = I18n(self.config.get_language())
        # Read-only resources come from the app bundle; writable data (templates,
        # logs, config) comes from app_paths.data_root(). In development both
        # resolve to the repository root, so behaviour stays byte-identical.
        self.project_root = str(app_paths.resource_root())
        self.data_root = str(app_paths.data_root())
        self.web_directory = str(app_paths.web_dir())
        self.web_assets_directory = os.path.join(self.web_directory, 'assets')
        self.app = Flask(
            __name__,
            template_folder=self.web_directory,
            static_folder=self.web_assets_directory,
            static_url_path='/web-assets',
        )
        self.app.secret_key = os.urandom(32)

        @self.app.after_request
        def protect_guest_links(response):
            if request.path.startswith('/s/'):
                response.headers['Referrer-Policy'] = 'no-referrer'
                response.headers['Cache-Control'] = 'no-store, private'
            return response

        self.app.config.update(
            SESSION_COOKIE_HTTPONLY=True,
            SESSION_COOKIE_SAMESITE='Lax',
        )
        # Bound layout request bodies (audit finding 1 defense in depth); the
        # authoritative bounded validation stays in libs.layout_schema.
        try:
            from libs.layout_schema import max_layout_bytes
            layout_request_limit = int(max_layout_bytes())
        except Exception:
            layout_request_limit = 0
        if layout_request_limit > 0:
            self.app.config['MAX_CONTENT_LENGTH'] = layout_request_limit
        self.server_thread = None
        self.server = None
        self._server_lock = threading.Lock()
        self._login_lock = threading.Lock()
        self._config_lock = threading.Lock()
        self._restart_timer = None
        self._watchdog_thread = None
        self._watchdog_stop = threading.Event()
        self.config_file = str(app_paths.config_path())
        self.logs_directory = str(app_paths.logs_dir())
        self.templates_directory = str(app_paths.templates_dir())
        self.template_editor_path = os.path.join(self.web_directory, 'editor', 'template_editor.html')
        self._setup_routes()

    def t(self, key, default=None, **kwargs):
        return self.i18n.t(key, default=default, **kwargs)

    def _watchdog_loop(self):
        while not self._watchdog_stop.wait(timeout=5):
            with self._server_lock:
                if self._watchdog_stop.is_set():
                    return
                if self.server_thread is None or self.server_thread.is_alive():
                    continue

            Logger.error('WebServer: watchdog detected stopped server thread, attempting restart')
            try:
                if not self.start(force_restart=True):
                    Logger.error('WebServer: watchdog restart failed')
            except Exception as e:
                Logger.error(f'WebServer: watchdog restart exception: {e}')

    def _ensure_watchdog(self):
        if self._watchdog_thread and self._watchdog_thread.is_alive():
            return
        self._watchdog_stop.clear()
        self._watchdog_thread = threading.Thread(target=self._watchdog_loop, name='webserver-watchdog', daemon=True)
        self._watchdog_thread.start()

    def _sanitize_template_filename(self, filename=None, template_name='template'):
        """Return a safe JSON filename for template storage."""
        source = filename or template_name or 'template'
        safe_name = os.path.basename(source).strip()

        if safe_name.lower().endswith('.json'):
            safe_name = safe_name[:-5]

        safe_name = safe_name.replace(' ', '_')
        safe_name = re.sub(r'[^A-Za-z0-9._-]', '', safe_name)
        safe_name = safe_name.strip('._-') or 'template'

        return f'{safe_name}.json'

    def _get_unique_template_filename(self, filename):
        """Return a non-conflicting filename in the templates directory."""
        base_name, extension = os.path.splitext(filename)
        candidate = filename
        counter = 1

        while os.path.exists(os.path.join(self.templates_directory, candidate)):
            candidate = f'{base_name}_{counter}{extension}'
            counter += 1

        return candidate

    @staticmethod
    def _template_schema_version(data):
        try:
            return int(data.get('schema_version', 1))
        except Exception:
            return 1

    def _template_is_layered_v3(self, filename):
        path = os.path.join(self.templates_directory, os.path.basename(filename or ''))
        try:
            with open(path, 'r', encoding='utf-8') as handle:
                return self._template_schema_version(json.load(handle)) >= 3
        except Exception:
            return False

    def _load_template_definitions(self):
        """Load all template JSON files from the templates directory."""
        templates = []

        if not os.path.isdir(self.templates_directory):
            return templates

        for filename in sorted(os.listdir(self.templates_directory)):
            if not filename.lower().endswith('.json'):
                continue

            template_path = os.path.join(self.templates_directory, filename)
            if not os.path.isfile(template_path):
                continue

            try:
                with open(template_path, 'r', encoding='utf-8') as handle:
                    template_data = json.load(handle)

                if isinstance(template_data, dict):
                    schema_version = self._template_schema_version(template_data)
                    templates.append({
                        'filename': filename,
                        'template': template_data,
                        'schema_version': schema_version,
                        'editable': schema_version < 3,
                    })
            except Exception as e:
                Logger.error(f'WebServer: Error loading template {filename}: {e}')

        return templates

    def _is_valid_session(self, session):
        """Return True when session matches expected timestamp format."""
        if not isinstance(session, str):
            return False

        return bool(self.SESSION_PATTERN.fullmatch(session))

    def _is_valid_image_filename(self, filename):
        """Return True when filename matches expected JPEG photo names."""
        if not isinstance(filename, str):
            return False

        return bool(self.IMAGE_FILENAME_PATTERN.fullmatch(filename))

    def _get_safe_photo_path(self, session, filename):
        """Return canonical photo path when request targets allowed JPEG file."""
        if not self._is_valid_session(session) or not self._is_valid_image_filename(filename):
            return None

        base_path = os.path.realpath(self.save_directory)
        requested_path = os.path.realpath(os.path.join(base_path, session, filename))

        if not requested_path.startswith(base_path + os.sep):
            return None

        if not os.path.isfile(requested_path):
            return None

        return requested_path

    def _get_log_files(self):
        """Return log files sorted by modification time, newest first."""
        log_files = []

        try:
            if not os.path.isdir(self.logs_directory):
                return log_files

            for filename in os.listdir(self.logs_directory):
                log_path = os.path.join(self.logs_directory, filename)
                if not os.path.isfile(log_path):
                    continue

                stat = os.stat(log_path)
                log_files.append({
                    'filename': filename,
                    'modified': datetime.fromtimestamp(stat.st_mtime).isoformat(timespec='seconds'),
                    'size': stat.st_size,
                })
        except Exception as e:
            Logger.error(f'WebServer: Error listing log files: {e}')

        return sorted(log_files, key=lambda item: item['modified'], reverse=True)

    def _get_safe_log_path(self, filename):
        """Return canonical log path for a direct child of the logs directory."""
        if not isinstance(filename, str) or not self.LOG_FILENAME_PATTERN.fullmatch(filename):
            return None

        base_path = os.path.realpath(self.logs_directory)
        requested_path = os.path.realpath(os.path.join(base_path, filename))

        if os.path.dirname(requested_path) != base_path:
            return None

        if not os.path.isfile(requested_path):
            return None

        return requested_path

    def _delete_all_log_files(self):
        """Delete all direct files from the logs directory."""
        deleted_files = 0

        if not os.path.isdir(self.logs_directory):
            return deleted_files

        for log_file in self._get_log_files():
            log_path = self._get_safe_log_path(log_file['filename'])
            if log_path is None:
                continue

            os.remove(log_path)
            deleted_files += 1

        return deleted_files

    def _format_bytes(self, value):
        """Return a compact human-readable byte size."""
        units = ['B', 'KB', 'MB', 'GB', 'TB']
        size = float(value)

        for unit in units:
            if size < 1024 or unit == units[-1]:
                return f'{size:.1f} {unit}' if unit != 'B' else f'{int(size)} {unit}'
            size /= 1024

    def _get_disk_usage_info(self):
        """Return disk usage for the photo save directory mount point."""
        usage_path = self.save_directory if os.path.exists(self.save_directory) else self.data_root
        usage = shutil.disk_usage(usage_path)
        used = usage.total - usage.free
        used_percent = 0 if usage.total == 0 else round((used / usage.total) * 100, 1)

        return {
            'path': usage_path,
            'total': self._format_bytes(usage.total),
            'used': self._format_bytes(used),
            'free': self._format_bytes(usage.free),
            'used_percent': used_percent,
        }

    def _get_usage_stats(self):
        """Return usage statistics with the same headline values as /stats."""
        stats = self.stats_store.load() if self.stats_store is not None else {
            'photos_taken': 0,
            'prints': 0,
            'downloads': 0,
            'gallery_views': 0,
            'collage_views': 0,
            'image_views': 0,
            'first_photo_date': None,
            'last_photo_date': None,
            'last_print_date': None,
            'last_download_date': None,
            'sessions': [],
        }
        stats['photos_taken'] = len(self._get_all_collages())
        return stats

    def _get_all_collages(self):
        """Get all collage files sorted by date (newest first)."""
        collages = []
        try:
            if not os.path.exists(self.save_directory):
                return collages
            
            # List all subdirectories (sessions)
            for session_dir in sorted(os.listdir(self.save_directory), reverse=True):
                session_path = os.path.join(self.save_directory, session_dir)
                if not os.path.isdir(session_path):
                    continue
                
                # Find collage in this session
                for filename in os.listdir(session_path):
                    if filename == 'collage.jpg':
                        collages.append({
                            'session': session_dir,
                            'path': os.path.join(session_path, filename),
                            'filename': filename
                        })
                        break
        except Exception as e:
            Logger.error(f'WebServer: Error getting collages: {e}')
        
        return collages

    def _get_all_downloadable_photos(self):
        """Get all downloadable photos sorted by session and filename."""
        photos = []

        try:
            if not os.path.exists(self.save_directory):
                return photos

            for session_dir in sorted(os.listdir(self.save_directory), reverse=True):
                session_path = os.path.join(self.save_directory, session_dir)
                if not os.path.isdir(session_path) or not self._is_valid_session(session_dir):
                    continue

                for filename in sorted(os.listdir(session_path)):
                    if not self._is_valid_image_filename(filename):
                        continue

                    photo_path = os.path.join(session_path, filename)
                    if not os.path.isfile(photo_path):
                        continue

                    photos.append({
                        'session': session_dir,
                        'filename': filename,
                        'path': photo_path,
                        'archive_name': os.path.join(session_dir, filename),
                    })
        except Exception as e:
            Logger.error(f'WebServer: Error getting downloadable photos: {e}')

        return photos

    def _load_config_text(self):
        """Return config.ini content as text."""
        try:
            with open(self.config_file, 'r', encoding='utf-8') as handle:
                return handle.read()
        except Exception as e:
            Logger.error(f'WebServer: Error loading config file: {e}')
            raise

    def _save_config_text(self, content):
        """Atomically persist config.ini content to disk."""
        tmp_path = None
        try:
            config_dir = os.path.dirname(os.path.abspath(self.config_file))
            os.makedirs(config_dir, exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(dir=config_dir, prefix='.config-', suffix='.tmp')
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, self.config_file)
            tmp_path = None
        except Exception as e:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            Logger.error(f'WebServer: Error saving config file: {e}')
            raise

    def _load_config_parser(self, content=None):
        """Return a ConfigParser loaded from config.ini content."""
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str
        parser.read_string(content if content is not None else self._load_config_text())
        return parser

    def _get_form_field_name(self, section, option):
        return f'{section}__{option}'

    def _normalize_form_value(self, field_spec, raw_value):
        value = '' if raw_value is None else str(raw_value).strip()
        control = field_spec['control']

        if control == 'checkbox':
            return value.lower() in ('1', 'true', 'yes', 'on')

        if field_spec['option'] == 'ADMIN_PASSWORD':
            return ''

        if field_spec.get('number_type') == 'optional_int' and value.upper() == 'NONE':
            return ''

        if field_spec.get('none_means_empty') and value.upper() == 'NONE':
            return ''

        return value

    def _build_select_choices(self, field_spec, current_value):
        choices = list(field_spec.get('choices', ()))
        choice_values = {value for value, _label in choices}
        if current_value and current_value not in choice_values:
            choices.append((current_value, f'Current: {current_value}'))
        return choices

    def _get_current_config_values(self, parser):
        values = {}
        for section_spec in self.CONFIG_FORM_SECTIONS:
            for field_spec in section_spec['fields']:
                section = field_spec['section']
                option = field_spec['option']
                values[(section, option)] = parser.get(section, option, fallback=field_spec.get('default', ''))
        return values

    def _get_config_field_spec(self, section, option):
        for section_spec in self.CONFIG_FORM_SECTIONS:
            for field_spec in section_spec['fields']:
                if field_spec['section'] == section and field_spec['option'] == option:
                    return field_spec
        return None

    def _resolve_start_screen_background_path(self, configured_path=None, use_default=False):
        default_path = (Path(self.project_root) / self.START_SCREEN_BACKGROUND_DEFAULT).resolve()
        if use_default:
            return str(default_path)

        raw_path = (configured_path or '').strip() or self.START_SCREEN_BACKGROUND_DEFAULT
        background_path = Path(raw_path).expanduser()
        if background_path.is_absolute():
            resolved = background_path.resolve()
            if resolved.is_file() and any(
                resolved.is_relative_to(Path(root).resolve())
                for root in (self.data_root, self.project_root)
            ):
                return str(resolved)
            return str(default_path)

        # Writable user data first (uploaded artwork), then bundled resources.
        for root in (self.data_root, self.project_root):
            candidate = Path(root) / background_path
            if candidate.is_file():
                return str(candidate.resolve())
        return str(default_path)

    def _get_start_screen_preview(self, form_values=None):
        parser = self._load_config_parser()
        form_values = form_values or {}
        configured_background_path = parser.get('StartScreen', 'BACKGROUND_IMAGE', fallback=self.START_SCREEN_BACKGROUND_DEFAULT)
        resolved_default_path = self._resolve_start_screen_background_path(use_default=True)
        resolved_current_path = self._resolve_start_screen_background_path(configured_path=configured_background_path)
        has_custom_background = (
            str(configured_background_path).strip() != self.START_SCREEN_BACKGROUND_DEFAULT
            and resolved_current_path != resolved_default_path
        )

        def get_value(section, option):
            field_spec = self._get_config_field_spec(section, option)
            if field_spec is None:
                return ''
            field_name = self._get_form_field_name(section, option)
            raw_value = form_values.get(field_name, parser.get(section, option, fallback=field_spec.get('default', '')))
            return self._normalize_form_value(field_spec, raw_value)

        text_color = get_value('StartScreen', 'TEXT_COLOR') or self.START_SCREEN_TEXT_COLOR_DEFAULT
        if not re.fullmatch(r'#?[0-9A-Fa-f]{6}', text_color):
            text_color = self.START_SCREEN_TEXT_COLOR_DEFAULT
        text_color = f'#{text_color.lstrip("#").upper()}'

        show_title = bool(get_value('StartScreen', 'SHOW_TITLE'))
        show_instructions = bool(get_value('StartScreen', 'SHOW_INSTRUCTIONS'))

        from libs.version import APP_VERSION
        return {
            'image_url': '/api/admin/startscreen-preview-image',
            'default_image_url': '/api/admin/startscreen-preview-image?default=1',
            'has_custom_background': has_custom_background,
            'custom_background_path': configured_background_path if has_custom_background else '',
            'text': 'INFIBOOTH',
            'instructions_text': 'TAP TO START',
            'text_color': text_color,
            'show_title': show_title,
            'show_instructions': show_instructions,
            'version_text': f'Version {APP_VERSION}',
        }

    def _get_config_form_sections(self, form_values=None):
        parser = self._load_config_parser()
        form_values = form_values or {}
        sections = []

        for section_spec in self.CONFIG_FORM_SECTIONS:
            rendered_fields = []
            for field_spec in section_spec['fields']:
                section = field_spec['section']
                option = field_spec['option']
                field_name = self._get_form_field_name(section, option)
                raw_value = form_values.get(field_name, parser.get(section, option, fallback=field_spec.get('default', '')))
                normalized_value = self._normalize_form_value(field_spec, raw_value)

                rendered_field = dict(field_spec)
                rendered_field['name'] = field_name
                rendered_field['id'] = field_name.lower()
                rendered_field['value'] = normalized_value
                rendered_field['checked'] = bool(normalized_value) if field_spec['control'] == 'checkbox' else False

                if field_spec['control'] == 'select':
                    rendered_field['choices'] = self._build_select_choices(field_spec, normalized_value)

                rendered_fields.append(rendered_field)

            sections.append({
                'title': section_spec['title'],
                'description': section_spec.get('description'),
                'fields': rendered_fields,
            })

        return sections

    def _coerce_form_field_value(self, field_spec, submitted_value, current_value):
        control = field_spec['control']

        if control == 'checkbox':
            return 'True' if submitted_value else 'False'

        value = '' if submitted_value is None else str(submitted_value).strip()
        option = field_spec['option']
        number_type = field_spec.get('number_type')

        if option == 'ADMIN_PASSWORD':
            return current_value if value == '' else value

        if option == 'TEXT_COLOR':
            if not re.fullmatch(r'#?[0-9A-Fa-f]{6}', value):
                raise ValueError('Text color must be a 6-digit hex value such as #FFFFFF.')
            return f'#{value.lstrip("#").upper()}'

        if option == 'CALIBRATION':
            return value or 'None'

        if number_type == 'int':
            if value == '':
                raise ValueError(f'{field_spec["label"]} is required.')
            parsed_value = int(value)
            if 'min' in field_spec and parsed_value < field_spec['min']:
                raise ValueError(f'{field_spec["label"]} must be at least {field_spec["min"]}.')
            if 'max' in field_spec and parsed_value > field_spec['max']:
                raise ValueError(f'{field_spec["label"]} must be at most {field_spec["max"]}.')
            return str(parsed_value)

        if number_type == 'float':
            if value == '':
                raise ValueError(f'{field_spec["label"]} is required.')
            parsed_value = float(value)
            if 'min' in field_spec and parsed_value < field_spec['min']:
                raise ValueError(f'{field_spec["label"]} must be at least {field_spec["min"]}.')
            if 'max' in field_spec and parsed_value > field_spec['max']:
                raise ValueError(f'{field_spec["label"]} must be at most {field_spec["max"]}.')
            return str(parsed_value)

        if number_type == 'optional_int':
            if value == '':
                return 'None'
            parsed_value = int(value)
            if 'min' in field_spec and parsed_value < field_spec['min']:
                raise ValueError(f'{field_spec["label"]} must be at least {field_spec["min"]}.')
            if 'max' in field_spec and parsed_value > field_spec['max']:
                raise ValueError(f'{field_spec["label"]} must be at most {field_spec["max"]}.')
            return str(parsed_value)

        if field_spec.get('none_means_empty'):
            return value or 'None'

        return value

    def _save_start_screen_background_upload(self, uploaded_file):
        if uploaded_file is None:
            return None

        filename = os.path.basename((uploaded_file.filename or '').strip())
        if not filename:
            return None

        extension = os.path.splitext(filename)[1].lower()
        if extension not in self.START_SCREEN_BACKGROUND_EXTENSIONS:
            raise ValueError('Start screen background must be a JPG or PNG image.')

        backgrounds_directory = os.path.join(self.data_root, 'assets', 'backgrounds')
        os.makedirs(backgrounds_directory, exist_ok=True)

        saved_filename = f'{self.START_SCREEN_BACKGROUND_BASENAME}{extension}'
        saved_path = os.path.join(backgrounds_directory, saved_filename)
        fd, tmp_path = tempfile.mkstemp(dir=backgrounds_directory, prefix='.bg-', suffix=extension)
        os.close(fd)
        try:
            uploaded_file.save(tmp_path)
            from PIL import Image as PILImage
            with PILImage.open(tmp_path) as img:
                img.verify()
            os.replace(tmp_path, saved_path)
        except Exception as exc:
            if os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            raise ValueError('Start screen background must be a valid JPG or PNG image.') from exc

        for extra_extension in self.START_SCREEN_BACKGROUND_EXTENSIONS:
            if extra_extension == extension:
                continue
            extra_path = os.path.join(backgrounds_directory, f'{self.START_SCREEN_BACKGROUND_BASENAME}{extra_extension}')
            if os.path.exists(extra_path):
                os.remove(extra_path)

        return f'./assets/backgrounds/{saved_filename}'

    def _delete_start_screen_background_upload(self):
        backgrounds_directory = os.path.join(self.data_root, 'assets', 'backgrounds')
        for extension in self.START_SCREEN_BACKGROUND_EXTENSIONS:
            background_path = os.path.join(backgrounds_directory, f'{self.START_SCREEN_BACKGROUND_BASENAME}{extension}')
            if os.path.exists(background_path):
                os.remove(background_path)

    def _reset_start_screen_background_settings(self, updates, submitted_form_values):
        self._delete_start_screen_background_upload()
        background_field_name = self._get_form_field_name('StartScreen', 'BACKGROUND_IMAGE')
        updates[('StartScreen', 'BACKGROUND_IMAGE')] = self.START_SCREEN_BACKGROUND_DEFAULT
        submitted_form_values[background_field_name] = self.START_SCREEN_BACKGROUND_DEFAULT

    def _collect_config_form_updates(self, form, parser):
        current_values = self._get_current_config_values(parser)
        updates = {}
        submitted_form_values = {}

        for section_spec in self.CONFIG_FORM_SECTIONS:
            for field_spec in section_spec['fields']:
                field_name = self._get_form_field_name(field_spec['section'], field_spec['option'])
                if field_spec['control'] == 'checkbox':
                    submitted_value = field_name in form
                    submitted_form_values[field_name] = submitted_value
                else:
                    submitted_value = form.get(field_name, '')
                    submitted_form_values[field_name] = submitted_value

                updates[(field_spec['section'], field_spec['option'])] = self._coerce_form_field_value(
                    field_spec,
                    submitted_value,
                    current_values[(field_spec['section'], field_spec['option'])],
                )

        return updates, submitted_form_values

    def _apply_config_updates(self, content, updates):
        section_values = {}
        for (section, option), value in updates.items():
            section_values.setdefault(section, {})[option] = value

        section_pattern = re.compile(r'^\s*\[(.+?)\]\s*$')
        option_pattern = re.compile(r'^([ \t]*)([^=;#][^=]*?)([ \t]*=[ \t]*)(.*?)(\r?\n?)$')
        lines = content.splitlines(keepends=True)
        rendered_lines = []
        existing_sections = set()
        seen_options = set()
        current_section = None
        line_ending = '\n'

        def append_missing_options(section):
            for option, value in section_values.get(section, {}).items():
                key = (section, option)
                if key in seen_options:
                    continue
                rendered_lines.append(f'{option} = {value}{line_ending}')
                seen_options.add(key)

        for line in lines:
            if line.endswith('\r\n'):
                line_ending = '\r\n'
            elif line.endswith('\n'):
                line_ending = '\n'

            section_match = section_pattern.match(line.strip())
            if section_match:
                if current_section is not None:
                    append_missing_options(current_section)
                current_section = section_match.group(1).strip()
                existing_sections.add(current_section)
                rendered_lines.append(line)
                continue

            option_match = option_pattern.match(line)
            if current_section is not None and option_match:
                option_name = option_match.group(2).strip()
                key = (current_section, option_name)
                if key in updates:
                    rendered_lines.append(f'{option_match.group(1)}{option_name} = {updates[key]}{option_match.group(5) or line_ending}')
                    seen_options.add(key)
                    continue

            rendered_lines.append(line)

        if current_section is not None:
            append_missing_options(current_section)

        for section, options in section_values.items():
            if section in existing_sections:
                continue
            if rendered_lines and rendered_lines[-1].strip():
                rendered_lines.append(line_ending)
            rendered_lines.append(f'[{section}]{line_ending}')
            for option, value in options.items():
                rendered_lines.append(f'{option} = {value}{line_ending}')

        return ''.join(rendered_lines)

    def _is_admin_password_valid(self, password):
        """Validate provided admin password."""
        if self.admin_password is None:
            return False

        return hmac.compare_digest((password or '').strip(), self.admin_password)

    def _is_admin_authenticated(self):
        """Return True when current session is authenticated."""
        return self.admin_password is not None and bool(session.get('is_admin_authenticated'))

    def _require_admin_auth(self):
        """Redirect unauthenticated users to admin login page."""
        if self._is_admin_authenticated():
            return None

        return redirect('/admin/login')

    def _refresh_admin_password_from_config(self, content):
        """Refresh in-memory admin password from [Global] in config text."""
        password = ''
        try:
            parser = self._load_config_parser(content)
            password = parser.get('Global', 'ADMIN_PASSWORD', fallback='').strip()
        except Exception:
            match = re.search(r'^[ \t]*ADMIN_PASSWORD[ \t]*=([^\r\n]*)', content, re.MULTILINE)
            password = match.group(1).strip() if match else ''
        if not password or password.upper() == 'NONE':
            password = None
        if self.admin_password != password:
            self.admin_password = password
            self.app.secret_key = os.urandom(32)

    def _render_admin_login_page(self, error_message=None, success_message=None):
        """Render admin login page."""
        return render_template(
            'admin/login.html',
            admin_enabled=self.admin_password is not None,
            error_message=error_message,
            success_message=success_message,
        )

    def _render_admin_page(self, error_message=None, success_message=None, form_values=None):
        """Render admin page with typed configuration fields."""
        admin_enabled = self.admin_password is not None
        config_error_message = None

        try:
            config_sections = self._get_config_form_sections(form_values=form_values)
        except Exception as exc:
            Logger.error(f'WebServer: Error building admin config form: {exc}')
            config_sections = []
            config_error_message = 'Unable to load config.ini into the admin form.'

        if error_message and config_error_message:
            error_message = f'{error_message} {config_error_message}'
        elif config_error_message:
            error_message = config_error_message

        try:
            start_screen_preview = self._get_start_screen_preview(form_values=form_values)
        except Exception as exc:
            Logger.error(f'WebServer: Error building start screen preview: {exc}')
            start_screen_preview = {
                'image_url': '/api/admin/startscreen-preview-image',
                'default_image_url': '/api/admin/startscreen-preview-image?default=1',
                'has_custom_background': False,
                'custom_background_path': '',
                'text': 'INFIBOOTH',
                'instructions_text': 'TAP TO START',
                'text_color': self.START_SCREEN_TEXT_COLOR_DEFAULT,
                'show_title': self.START_SCREEN_SHOW_TITLE_DEFAULT,
                'show_instructions': self.START_SCREEN_SHOW_INSTRUCTIONS_DEFAULT,
                'version_text': 'Version 1.2',
            }

        return render_template(
            'admin/index.html',
            admin_enabled=admin_enabled,
            config_sections=config_sections,
            overview_stats=self._get_usage_stats(),
            start_screen_preview=start_screen_preview,
            disk_usage=self._get_disk_usage_info(),
            error_message=error_message,
            success_message=success_message,
        )

    # ------------------------------------------------------------------
    # Sharing / guest access helpers (Phase H1)
    # ------------------------------------------------------------------

    def _sharing_config_value(self, name, default=None):
        """Read one injected sharing setting, falling back to config.ini getters."""
        config = self.sharing_config
        if config is not None:
            value = None
            if isinstance(config, dict):
                value = config.get(name)
            else:
                getter = getattr(config, 'get', None)
                if callable(getter):
                    try:
                        value = getter(name)
                    except Exception:
                        value = None
                if value is None:
                    value = getattr(config, name, None)
            if value is not None:
                return value

        fallback_getters = {
            'public_gallery': 'get_public_gallery',
            'base_url': 'get_share_base_url',
            'email_enabled': 'get_email_enabled',
            'whatsapp_enabled': 'get_whatsapp_enabled',
        }
        getter_name = fallback_getters.get(name)
        if getter_name and hasattr(self.config, getter_name):
            try:
                return getattr(self.config, getter_name)()
            except Exception:
                return default
        return default

    def _resolve_public_gallery(self, public_gallery):
        if public_gallery is not None:
            return bool(public_gallery)
        return bool(self._sharing_config_value('public_gallery', False))

    def _is_public_gallery_enabled(self):
        return bool(getattr(self, 'public_gallery', False))

    def _normalize_share_base(self, value):
        """Return a validated absolute http(s) base URL without trailing slash."""
        if not isinstance(value, str):
            return None
        value = value.strip()
        if not value or len(value) > 500:
            return None
        if any(ord(character) < 32 or character.isspace() for character in value):
            return None
        try:
            parsed = urlsplit(value)
        except ValueError:
            return None
        if parsed.scheme not in ('http', 'https'):
            return None
        if not parsed.hostname:
            return None
        if parsed.username or parsed.password:
            return None
        if parsed.query or parsed.fragment:
            return None
        netloc_pattern = re.compile(r'^(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)(:\d{1,5})?$')
        if not netloc_pattern.fullmatch(parsed.netloc):
            return None
        return value.rstrip('/')

    def _configured_share_base(self):
        """Configured public/LAN base URL used for guest links (or None)."""
        for key in ('base_url', 'public_base_url', 'share_base_url'):
            value = self._sharing_config_value(key, None)
            if value:
                return self._normalize_share_base(value)
        return None

    def _email_adapter(self):
        worker = self.delivery_worker
        if worker is None:
            return None
        adapters = getattr(worker, 'adapters', None)
        if isinstance(adapters, dict):
            return adapters.get('email')
        getter = getattr(worker, 'get_adapter', None)
        if callable(getter):
            try:
                return getter('email')
            except Exception:
                return None
        return getattr(worker, 'email_adapter', None)

    def _email_configured(self):
        """Honest email availability: durable outbox + configured adapter."""
        if self.outbox is None:
            return False
        if not bool(self._sharing_config_value('email_enabled', False)):
            return False
        adapter = self._email_adapter()
        if adapter is not None:
            available = getattr(adapter, 'available', None)
            if callable(available):
                try:
                    return bool(available())
                except Exception:
                    return False
        return True

    def _whatsapp_configured(self):
        if not bool(self._sharing_config_value('whatsapp_enabled', True)):
            return False
        return self._configured_share_base() is not None

    def _session_status(self, session):
        status = getattr(session, 'status', None)
        if isinstance(status, str) and status:
            return status
        data = getattr(session, 'data', None)
        if isinstance(data, dict):
            status = data.get('status')
            if isinstance(status, str) and status:
                return status
        return 'completed'

    def _session_event_snapshot(self, session):
        data = getattr(session, 'data', None)
        snapshot = data.get('event_snapshot') if isinstance(data, dict) else None
        if not isinstance(snapshot, dict):
            snapshot = getattr(session, 'event_snapshot', None)
        return snapshot if isinstance(snapshot, dict) else {}

    def _safe_output_path(self, session_directory, relative_path):
        """Resolve a manifest output path strictly inside <session>/outputs."""
        if not isinstance(relative_path, str) or not relative_path:
            return None
        try:
            candidate = Path(relative_path)
        except Exception:
            return None
        if candidate.is_absolute():
            return None
        try:
            outputs_directory = (Path(session_directory) / 'outputs').resolve()
            resolved = (Path(session_directory) / candidate).resolve()
        except Exception:
            return None
        if resolved != outputs_directory and outputs_directory not in resolved.parents:
            return None
        if resolved.suffix.lower() not in self.GUEST_PHOTO_EXTENSIONS:
            return None
        if not resolved.is_file():
            return None
        return resolved

    def _session_rendered_output(self, session):
        """Return the session's primary rendered output Path, or None."""
        directory = getattr(session, 'directory', None)
        if directory is None:
            return None
        try:
            directory = Path(directory).resolve()
        except Exception:
            return None
        data = getattr(session, 'data', None)
        entries = data.get('outputs') if isinstance(data, dict) else None
        if not isinstance(entries, list):
            return None

        chosen = None
        for entry in entries:
            if isinstance(entry, dict) and entry.get('kind') == 'collage':
                chosen = entry
        if chosen is None:
            for entry in reversed(entries):
                if isinstance(entry, dict):
                    chosen = entry
                    break
        if chosen is None:
            return None

        relative_path = chosen.get('path')
        resolver = getattr(session, 'resolve', None)
        if callable(resolver):
            try:
                resolved = resolver(relative_path)
            except ValueError:
                raise
            except Exception:
                return None
            if resolved is None:
                return None
            try:
                resolved_path = Path(resolved)
                if not resolved_path.is_absolute():
                    resolved_path = directory / resolved_path
                resolved = resolved_path.resolve()
            except Exception:
                return None
        else:
            resolved = self._safe_output_path(directory, relative_path)
            if resolved is None:
                return None

        try:
            outputs_directory = (directory / 'outputs').resolve()
        except Exception:
            return None
        if resolved != outputs_directory and outputs_directory not in resolved.parents:
            return None
        if resolved.suffix.lower() not in self.GUEST_PHOTO_EXTENSIONS:
            return None
        if not resolved.is_file():
            return None
        return resolved

    def _guest_token_status(self, token):
        status_method = getattr(self.guest_access, 'status', None)
        if not callable(status_method):
            return 'unknown'
        try:
            status = status_method(token)
        except Exception:
            return 'unknown'
        if status in ('expired', 'revoked'):
            return status
        return 'unknown'

    def _unknown_guest_resolution(self, state='unknown'):
        return {
            'state': state,
            'record': None,
            'session': None,
            'output': None,
            'snapshot': {},
            'event_id': None,
        }

    def _resolve_guest_token(self, token):
        """Resolve an opaque guest token to a safe state + rendered output.

        Never raises: any store failure becomes a generic 404 state so guest
        responses cannot leak exception details or session data.
        """
        if not isinstance(token, str) or not self.GUEST_TOKEN_PATTERN.fullmatch(token):
            return self._unknown_guest_resolution()
        if self.guest_access is None:
            return self._unknown_guest_resolution('unavailable')

        try:
            record = self.guest_access.resolve(token)
        except Exception as exc:
            Logger.error(f'WebServer: Guest token resolution failed: {exc}')
            return self._unknown_guest_resolution()

        if not isinstance(record, dict):
            # Optional richer classification: expired/revoked links are 410,
            # unknown/malformed tokens stay a generic 404.
            status = self._guest_token_status(token)
            if status in ('expired', 'revoked'):
                return self._unknown_guest_resolution(status)
            return self._unknown_guest_resolution()

        session_id = record.get('session_id')
        event_id = record.get('event_id')
        if not isinstance(session_id, str) or not session_id:
            return self._unknown_guest_resolution()
        if self.sessions_store is None:
            return self._unknown_guest_resolution('unavailable')

        try:
            session = self.sessions_store.find(session_id)
        except Exception as exc:
            Logger.error(f'WebServer: Guest session lookup failed: {exc}')
            return self._unknown_guest_resolution()
        if session is None:
            return self._unknown_guest_resolution()

        session_event_id = getattr(session, 'event_id', None)
        if event_id and session_event_id and event_id != session_event_id:
            return self._unknown_guest_resolution()

        snapshot = self._session_event_snapshot(session)
        data = getattr(session, 'data', None)
        share = data.get('share') if isinstance(data, dict) else None
        share_revoked = isinstance(share, dict) and share.get('revoked') is True
        from libs.guest_access import sharing_allowed
        abandoned = (self._session_status(session) == 'abandoned' or share_revoked
                     or not sharing_allowed(session))
        try:
            output = None
            if not abandoned and self._session_status(session) == 'completed':
                output = self._session_rendered_output(session)
        except ValueError:
            # A manifest path that escapes the session directory is a 404.
            return self._unknown_guest_resolution()

        if abandoned:
            state = 'revoked'
        elif output is None:
            state = 'processing'
        else:
            state = 'ok'

        return {
            'state': state,
            'record': record,
            'session': session,
            'output': output,
            'snapshot': snapshot,
            'event_id': session_event_id or event_id,
        }

    def _safe_branding_text(self, value):
        if not isinstance(value, str):
            return ''
        cleaned = ''.join(character for character in value if ord(character) >= 32).strip()
        return cleaned[:self.BRANDING_TEXT_MAX_LENGTH]

    def _format_guest_expiry(self, record):
        if not isinstance(record, dict):
            return ''
        value = record.get('expires_at')
        if not isinstance(value, str) or not value:
            return ''
        try:
            parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError:
            return ''
        return parsed.strftime('%Y-%m-%d %H:%M')

    def _guest_page_context(self, token, resolution):
        snapshot = resolution['snapshot']
        branding = snapshot.get('branding') if isinstance(snapshot.get('branding'), dict) else {}
        event_name = self._safe_branding_text(snapshot.get('name'))
        title = (
            self._safe_branding_text(branding.get('title'))
            or event_name
            or 'Your InfiBooth photo'
        )
        accent_color = branding.get('accent_color')
        if not isinstance(accent_color, str) or not self.GUEST_ACCENT_PATTERN.fullmatch(accent_color):
            accent_color = self.GUEST_ACCENT_DEFAULT

        return {
            'token': token,
            'event_title': title,
            'event_subtitle': self._safe_branding_text(branding.get('subtitle')),
            'event_name': event_name,
            'accent_color': accent_color,
            'status': resolution['state'],
            'photo_url': f'/s/{token}/photo',
            'download_url': f'/s/{token}/download',
            'whatsapp_url': f'/s/{token}/whatsapp',
            'whatsapp_available': self._whatsapp_configured(),
            'email_configured': self._email_configured(),
            'expires_display': self._format_guest_expiry(resolution['record']),
        }

    def _render_guest_error(self, status_code, heading, message):
        return render_template(
            'guest/link_error.html',
            status_code=status_code,
            heading=heading,
            message=message,
        ), status_code

    def _guest_asset_error(self, state):
        if state in ('expired', 'revoked'):
            return 'This photo link is no longer valid.', 410
        if state == 'processing':
            return 'This photo is still processing. Try again in a moment.', 404
        return 'Not found', 404

    def _guest_mimetype(self, output_path):
        if Path(output_path).suffix.lower() == '.png':
            return 'image/png'
        return 'image/jpeg'

    def _guest_download_name(self, session_id):
        safe_id = re.sub(r'[^A-Za-z0-9]', '', str(session_id or ''))[:8] or 'photo'
        return f'photobooth_{safe_id}.jpg'

    def _validate_guest_email(self, value):
        if not isinstance(value, str):
            return 'A valid email address is required.'
        email = value.strip()
        if not email:
            return 'A valid email address is required.'
        if len(email) > 254:
            return 'That email address is too long.'
        if any(ord(character) < 32 for character in email):
            return 'That email address contains invalid characters.'
        if not self.GUEST_EMAIL_PATTERN.fullmatch(email):
            return 'Enter a valid email address, for example guest@example.com.'
        return None

    def _guest_email_value(self):
        payload = request.get_json(silent=True)
        if isinstance(payload, dict):
            return payload.get('email')
        return request.form.get('email')

    def _guest_email_retry_after(self, token):
        """Return 0 when the request is accepted, else seconds until retry."""
        now = time.monotonic()
        with self._guest_email_lock:
            if len(self._guest_email_attempts) > 500:
                expired_tokens = [
                    key for key, attempts in self._guest_email_attempts.items()
                    if not attempts or now - attempts[-1] > self.GUEST_EMAIL_RATE_LIMIT_WINDOW_SECONDS
                ]
                for key in expired_tokens:
                    self._guest_email_attempts.pop(key, None)
            attempts = self._guest_email_attempts.setdefault(token, deque())
            while attempts and now - attempts[0] > self.GUEST_EMAIL_RATE_LIMIT_WINDOW_SECONDS:
                attempts.popleft()
            if len(attempts) >= self.GUEST_EMAIL_RATE_LIMIT_MAX:
                retry_after = int(self.GUEST_EMAIL_RATE_LIMIT_WINDOW_SECONDS - (now - attempts[0])) + 1
                return max(1, retry_after)
            attempts.append(now)
            return 0

    def _whatsapp_handoff_url(self, link, event_title=''):
        message = f'{event_title}: your photo is ready: {link}' if event_title else f'Your InfiBooth photo is ready: {link}'
        return 'https://wa.me/?text=' + quote(message, safe='')

    def _is_same_origin_request(self):
        candidate = request.headers.get('Origin') or request.headers.get('Referer')
        if not candidate:
            return True
        try:
            parsed = urlsplit(candidate)
        except ValueError:
            return False
        if not parsed.netloc:
            return False
        return parsed.netloc.lower() == (request.host or '').lower()

    def _reject_cross_origin(self):
        if self._is_same_origin_request():
            return None
        return jsonify({'error': 'Cross-origin request rejected.', 'code': 'forbidden_origin'}), 403

    def _require_admin_api_auth(self):
        if self._is_admin_authenticated():
            return None
        return jsonify({'error': 'Admin authentication required.', 'code': 'unauthorized'}), 401

    def _api_error(self, message, code, status_code):
        return jsonify({'error': message, 'code': code}), status_code

    def _is_valid_event_id(self, value):
        try:
            from libs.events import is_valid_event_id
        except Exception:
            is_valid_event_id = None
        if callable(is_valid_event_id):
            try:
                return bool(is_valid_event_id(value))
            except Exception:
                return False
        return isinstance(value, str) and bool(self.EVENT_ID_PATTERN.fullmatch(value))

    def _validate_event_name(self, value):
        if not isinstance(value, str):
            return None, 'Event name must be a string.'
        name = value.strip()
        if not name:
            return None, 'Event name is required.'
        if len(name) > self.EVENT_NAME_MAX_LENGTH:
            return None, f'Event name must be {self.EVENT_NAME_MAX_LENGTH} characters or fewer.'
        if any(ord(character) < 32 for character in name):
            return None, 'Event name contains invalid control characters.'
        return name, None

    def _validate_event_settings(self, value):
        if value is None:
            return None, None
        if not isinstance(value, dict):
            return None, 'Event settings must be an object.'
        settings = dict(value)
        if 'countdown' in settings:
            countdown = settings['countdown']
            if isinstance(countdown, bool) or not isinstance(countdown, int) or not 0 <= countdown <= 60:
                return None, 'Event countdown must be a whole number between 0 and 60.'
        for option in ('filters', 'share_enabled', 'print_enabled', 'public_gallery'):
            if option in settings and not isinstance(settings[option], bool):
                return None, f'Event setting {option} must be true or false.'
        if 'templates' in settings:
            templates = settings['templates']
            if (
                not isinstance(templates, list)
                or len(templates) > 50
                or not all(isinstance(item, str) and len(item) <= 120 for item in templates)
            ):
                return None, 'Event templates must be a list of template file names.'
        return settings, None

    def _validate_event_branding(self, value):
        if value is None:
            return None, None
        if not isinstance(value, dict):
            return None, 'Event branding must be an object.'
        branding = dict(value)
        for key in ('title', 'subtitle'):
            if key in branding:
                text = branding[key]
                if not isinstance(text, str):
                    return None, f'Branding {key} must be a string.'
                if len(text) > self.BRANDING_TEXT_MAX_LENGTH:
                    return None, f'Branding {key} must be {self.BRANDING_TEXT_MAX_LENGTH} characters or fewer.'
                if any(ord(character) < 32 for character in text):
                    return None, f'Branding {key} contains invalid control characters.'
        if 'accent_color' in branding:
            accent = branding['accent_color']
            if not isinstance(accent, str) or (accent and not self.GUEST_ACCENT_PATTERN.fullmatch(accent)):
                return None, 'Branding accent color must be a hex value such as #123456.'
        if 'logo' in branding:
            logo = branding['logo']
            if not isinstance(logo, str) or (logo and not self.GUEST_LOGO_PATTERN.fullmatch(logo)):
                return None, 'Branding logo must be a simple asset filename.'
        return branding, None

    def _classify_share_base(self, base):
        if base is None:
            return 'unconfigured'
        try:
            from libs.sharing import classify_share_url
            classification = classify_share_url(base)
            if classification in ('local', 'public', 'unconfigured'):
                return classification
        except Exception:
            pass
        try:
            hostname = (urlsplit(base).hostname or '').lower()
        except Exception:
            return 'unconfigured'
        if not hostname:
            return 'unconfigured'
        if (
            hostname == 'localhost'
            or hostname.endswith('.local')
            or hostname.startswith('127.')
            or hostname.startswith('10.')
            or hostname.startswith('192.168.')
            or hostname.startswith('169.254.')
            or hostname.startswith('172.')
            or '.' not in hostname
        ):
            return 'local'
        return 'public'

    def _sharing_status_context(self):
        """Honest operator-facing sharing state; never promises off-venue reachability."""
        base = self._configured_share_base()
        classification = self._classify_share_base(base)
        host = ''
        if base:
            try:
                host = urlsplit(base).netloc
            except Exception:
                host = ''
        if classification == 'local':
            label = 'Local network only - same Wi-Fi'
            detail = (
                f'Guest links point at the booth on this network ({host}). '
                'Guests must stay on the same Wi-Fi.'
                if host else
                'Guest links only work for guests on the same Wi-Fi as the booth.'
            )
        elif classification == 'public':
            label = 'Public link configured'
            detail = (
                f'Guest links use the configured public address ({host}).'
                if host else
                'Guest links use the configured public address.'
            )
        else:
            label = 'Sharing not configured'
            detail = 'Guest links need a resolved LAN address or a configured public base URL.'
        return {
            'classification': classification,
            'label': label,
            'detail': detail,
            'host': host,
            'whatsapp_label': (
                'WhatsApp handoff available' if self._whatsapp_configured()
                else 'WhatsApp handoff not configured'
            ),
            'email_label': (
                'Email delivery configured' if self._email_configured()
                else 'Email delivery not configured'
            ),
            'gallery_label': (
                'Public gallery: enabled' if self._is_public_gallery_enabled()
                else 'Public gallery: admin only'
            ),
        }

    def _delivery_job_compact(self, job):
        """Compact, path-free job view for the operator delivery queue."""
        if not isinstance(job, dict):
            return {}
        return {
            'id': job.get('id'),
            'channel': job.get('channel'),
            'session_id': job.get('session_id'),
            'recipient': job.get('recipient'),
            'state': job.get('state'),
            'attempts': job.get('attempts'),
            'last_error': job.get('last_error'),
            'updated_at': job.get('updated_at'),
        }

    def _require_gallery_access(self):
        """Legacy gallery routes are admin-only unless PUBLIC_GALLERY is enabled."""
        if self._is_public_gallery_enabled():
            return None
        return self._require_admin_auth()

    # ------------------------------------------------------------------
    # Layout v2 template validation / server-rendered preview helpers
    # ------------------------------------------------------------------

    def _validate_template_layout(self, template_data):
        """Validate a posted template; layered v3 uses the document adapter, v1/v2 the schema."""
        if self._template_schema_version(template_data) >= 3:
            try:
                from libs.layout_document import load_document, validate_document
            except Exception as exc:
                return [f'Layered layout support is unavailable: {exc}']
            try:
                return validate_document(load_document(template_data))
            except Exception as exc:
                return [str(exc)]
        try:
            from libs.layout_schema import validate_layout
        except Exception:
            return self._fallback_template_validation(template_data)
        return list(validate_layout(template_data) or [])

    def _fallback_template_validation(self, template_data):
        """Minimal shape checks used only when libs.layout_schema is missing."""
        if not isinstance(template_data, dict):
            return ['Template must be a JSON object.']

        errors = []
        name = template_data.get('name')
        if not isinstance(name, str) or not name.strip():
            errors.append('Template name is required.')

        page = template_data.get('page')
        if not isinstance(page, dict):
            errors.append('Template page must be an object with width and height.')
        else:
            for key in ('width', 'height'):
                value = page.get(key)
                if isinstance(value, bool) or not isinstance(value, int) or not 100 <= value <= 10000:
                    errors.append(f'Template page {key} must be a whole number between 100 and 10000.')

        photos = template_data.get('photos')
        if not isinstance(photos, list):
            errors.append('Template photos must be a list.')
        else:
            for index, photo in enumerate(photos):
                if not isinstance(photo, dict):
                    errors.append(f'Photo slot {index + 1} must be an object.')
                    continue
                for key in ('x', 'y', 'width', 'height'):
                    value = photo.get(key)
                    if isinstance(value, bool) or not isinstance(value, (int, float)):
                        errors.append(f'Photo slot {index + 1} {key} must be a number.')
                crop = photo.get('crop')
                if crop is not None and not isinstance(crop, dict):
                    errors.append(f'Photo slot {index + 1} crop must be an object.')
                source = photo.get('source')
                if source is not None and (
                    isinstance(source, bool) or not isinstance(source, int) or source < 0
                ):
                    errors.append(f'Photo slot {index + 1} source must be a non-negative integer.')

        for layer in ('background', 'foreground'):
            value = template_data.get(layer)
            if value is not None and not isinstance(value, str):
                errors.append(f'Template {layer} must be a data URI, path or null.')

        return errors

    def _write_preview_dummy_photos(self, directory, count):
        """Write distinct synthetic capture frames for the preview render."""
        import cv2
        import numpy as np

        colors = [
            (59, 130, 246),
            (16, 185, 129),
            (249, 115, 22),
            (168, 85, 247),
            (236, 72, 153),
            (234, 179, 8),
        ]
        paths = []
        for index in range(max(1, count)):
            image = np.zeros((600, 900, 3), dtype=np.uint8)
            color = colors[index % len(colors)]
            image[:] = color
            image[0:300, 0:450] = tuple(min(255, channel + 45) for channel in color)
            image[300:600, 450:900] = tuple(max(0, channel - 45) for channel in color)
            cv2.putText(
                image,
                f'PHOTO {index + 1}',
                (40, 330),
                cv2.FONT_HERSHEY_SIMPLEX,
                2.0,
                (255, 255, 255),
                4,
                cv2.LINE_AA,
            )
            path = os.path.join(directory, f'dummy_{index}.jpg')
            if not cv2.imwrite(path, image):
                raise RuntimeError('Could not write preview dummy photo')
            paths.append(path)
        return paths

    def _allowed_artwork_roots(self):
        roots = []
        for root in (self.templates_directory, self.data_root):
            try:
                resolved = Path(root).resolve()
            except Exception:
                continue
            if resolved not in roots:
                roots.append(resolved)
        return roots

    def _is_inside_roots(self, path, roots):
        try:
            resolved = Path(path).resolve()
        except Exception:
            return False
        return any(resolved == root or root in resolved.parents for root in roots)

    def _prepare_preview_template(self, template_data):
        """Return (template with resolved artwork paths, errors, missing refs).

        A preview renders from a temporary directory, so relative artwork paths
        must be resolved against the real template asset base (templates dir)
        before rendering. Missing or disallowed artwork is reported instead of
        returning a silently blank preview.
        """
        prepared = json.loads(json.dumps(template_data, ensure_ascii=False))
        allowed_roots = self._allowed_artwork_roots()
        templates_root = Path(self.templates_directory).resolve()
        errors = []
        missing = []

        for layer in ('background', 'foreground'):
            reference = prepared.get(layer)
            if not isinstance(reference, str) or not reference.strip():
                continue
            reference = reference.strip()
            if reference.startswith('data:'):
                continue

            candidate = Path(reference).expanduser()
            if candidate.is_absolute():
                if not self._is_inside_roots(candidate, allowed_roots):
                    errors.append(f'{layer}: artwork path is outside the allowed template/data directories')
                    continue
                resolved = candidate.resolve()
            else:
                resolved = (templates_root / candidate).resolve()
                if resolved != templates_root and templates_root not in resolved.parents:
                    errors.append(f'{layer}: artwork path is outside the templates directory')
                    continue

            if not resolved.is_file():
                missing.append(f'{layer}: {reference}')
                errors.append(f'{layer}: artwork not found ({reference})')
                continue
            prepared[layer] = str(resolved)

        return prepared, errors, missing

    def _render_template_preview(self, template_data):
        """Render a template through the real TemplateCollage at page size."""
        import tempfile

        import cv2
        from libs.template_collage import TemplateCollage

        with tempfile.TemporaryDirectory(prefix='photobooth-template-preview-') as temp_directory:
            template_path = os.path.join(temp_directory, 'template.json')
            with open(template_path, 'w', encoding='utf-8') as handle:
                json.dump(template_data, handle, ensure_ascii=False)

            collage = TemplateCollage(template_path)
            slot_count = len(template_data.get('photos') or [])
            capture_count = slot_count
            get_capture_count = getattr(collage, 'get_capture_count', None)
            if callable(get_capture_count):
                try:
                    capture_count = int(get_capture_count())
                except Exception:
                    capture_count = slot_count
            image_count = max(1, slot_count, capture_count)
            image_paths = self._write_preview_dummy_photos(temp_directory, image_count)
            canvas = collage.assemble(image_paths)
            if canvas is None:
                raise RuntimeError('TemplateCollage returned no canvas')
            encoded_ok, encoded = cv2.imencode('.png', canvas)
            if not encoded_ok:
                raise RuntimeError('Could not encode preview PNG')
            return encoded.tobytes()

    def _setup_routes(self):
        """Setup Flask routes."""

        @self.app.context_processor
        def inject_template_helpers():
            return {
                't': self.t,
                'current_language': self.i18n.language,
            }

        @self.app.route('/admin/editor')
        def admin_template_editor():
            """Expose the browser-based template editor inside the admin area."""
            auth_redirect = self._require_admin_auth()
            if auth_redirect is not None:
                return auth_redirect

            if not os.path.exists(self.template_editor_path):
                return 'Template editor not found', 404

            return render_template('editor/template_editor.html')

        @self.app.route('/admin/logs')
        def admin_logs():
            """Expose application logs inside the admin area."""
            auth_redirect = self._require_admin_auth()
            if auth_redirect is not None:
                return auth_redirect

            return render_template('admin/logs.html')

        @self.app.route('/api/admin/logs', methods=['GET'])
        def list_admin_logs():
            """List available log files for authenticated admins."""
            auth_redirect = self._require_admin_auth()
            if auth_redirect is not None:
                return auth_redirect

            return jsonify({'logs': self._get_log_files()})

        @self.app.route('/api/admin/logs/<path:filename>', methods=['GET'])
        def read_admin_log(filename):
            """Read one log file for authenticated admins."""
            auth_redirect = self._require_admin_auth()
            if auth_redirect is not None:
                return auth_redirect

            log_path = self._get_safe_log_path(filename)
            if log_path is None:
                return jsonify({'error': 'Log file not found'}), 404

            max_bytes = 1024 * 1024
            try:
                file_size = os.path.getsize(log_path)
                truncated = file_size > max_bytes
                with open(log_path, 'rb') as handle:
                    if truncated:
                        handle.seek(file_size - max_bytes)
                    content = handle.read(max_bytes).decode('utf-8', errors='replace')
            except Exception as e:
                Logger.error(f'WebServer: Error reading log file {filename}: {e}')
                return jsonify({'error': 'Unable to read log file'}), 500

            return jsonify({
                'filename': os.path.basename(log_path),
                'content': content,
                'truncated': truncated,
            })

        @self.app.route('/api/admin/startscreen-preview-image', methods=['GET'])
        def startscreen_preview_image():
            """Serve the configured start screen background for admin preview."""
            auth_redirect = self._require_admin_auth()
            if auth_redirect is not None:
                return auth_redirect

            use_default = request.args.get('default') == '1'

            try:
                configured_path = None
                if not use_default:
                    parser = self._load_config_parser()
                    configured_path = parser.get('StartScreen', 'BACKGROUND_IMAGE', fallback=self.START_SCREEN_BACKGROUND_DEFAULT)
                image_path = self._resolve_start_screen_background_path(configured_path=configured_path, use_default=use_default)
            except Exception as e:
                Logger.error(f'WebServer: Error preparing start screen preview image: {e}')
                return 'Preview unavailable', 500

            response = send_file(image_path)
            response.headers['Cache-Control'] = 'no-store'
            return response

        @self.app.route('/api/admin/logs', methods=['DELETE'])
        def delete_admin_logs():
            """Delete all log files for authenticated admins."""
            auth_redirect = self._require_admin_auth()
            if auth_redirect is not None:
                return auth_redirect
            cross_origin = self._reject_cross_origin()
            if cross_origin is not None:
                return cross_origin

            try:
                deleted_files = self._delete_all_log_files()
            except Exception as e:
                Logger.error(f'WebServer: Error deleting log files: {e}')
                return jsonify({'error': 'Unable to delete log files'}), 500

            return jsonify({'deleted': deleted_files})

        @self.app.route('/api/templates', methods=['GET'])
        def list_templates():
            """List templates stored on disk (operator-only layout data)."""
            auth_error = self._require_admin_api_auth()
            if auth_error is not None:
                return auth_error
            return jsonify({'templates': self._load_template_definitions()})

        @self.app.route('/api/templates', methods=['POST'])
        def save_template():
            """Save a template into the templates directory (operator-only)."""
            auth_error = self._require_admin_api_auth()
            if auth_error is not None:
                return auth_error
            cross_origin = self._reject_cross_origin()
            if cross_origin is not None:
                return cross_origin

            payload = request.get_json(silent=True)
            if not isinstance(payload, dict):
                return jsonify({'error': 'Invalid JSON payload'}), 400

            template_data = payload.get('template')
            if not isinstance(template_data, dict):
                return jsonify({'error': 'Missing template object'}), 400

            if self._template_schema_version(template_data) >= 3:
                return jsonify({
                    'error': 'Layered v3 layouts can only be edited in the InfiBooth desktop app.',
                    'code': 'desktop_editing_required'}), 409
            requested_filename = payload.get('filename')
            if requested_filename and self._template_is_layered_v3(requested_filename):
                return jsonify({
                    'error': 'Refusing to overwrite a layered v3 layout from the web editor.',
                    'code': 'desktop_editing_required'}), 409

            validation_errors = self._validate_template_layout(template_data)
            if validation_errors:
                return jsonify({
                    'error': 'Invalid template layout.',
                    'errors': validation_errors,
                }), 400

            filename = self._sanitize_template_filename(
                requested_filename,
                template_data.get('name', 'template')
            )

            try:
                os.makedirs(self.templates_directory, exist_ok=True)

                if not requested_filename:
                    filename = self._get_unique_template_filename(filename)

                template_path = os.path.join(self.templates_directory, filename)
                fd, tmp_path = tempfile.mkstemp(
                    dir=self.templates_directory, prefix='.tpl-', suffix='.tmp'
                )
                try:
                    with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                        json.dump(template_data, handle, indent=2, ensure_ascii=False)
                        handle.write('\n')
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.replace(tmp_path, template_path)
                except Exception:
                    if os.path.exists(tmp_path):
                        try:
                            os.unlink(tmp_path)
                        except OSError:
                            pass
                    raise
            except Exception as e:
                Logger.error(f'WebServer: Error saving template {filename}: {e}')
                return jsonify({'error': 'Unable to save template'}), 500

            return jsonify({'saved': True, 'filename': filename})

        @self.app.route('/api/templates/<path:filename>', methods=['DELETE'])
        def delete_template(filename):
            """Delete a stored template from the templates directory (operator-only)."""
            auth_error = self._require_admin_api_auth()
            if auth_error is not None:
                return auth_error
            cross_origin = self._reject_cross_origin()
            if cross_origin is not None:
                return cross_origin

            safe_filename = self._sanitize_template_filename(filename)
            template_path = os.path.join(self.templates_directory, safe_filename)

            if not os.path.isfile(template_path):
                return jsonify({'error': 'Template not found'}), 404
            if self._template_is_layered_v3(safe_filename):
                return jsonify({
                    'error': 'Layered v3 layouts can only be removed in the InfiBooth desktop app.',
                    'code': 'desktop_editing_required'}), 409

            try:
                os.remove(template_path)
            except Exception as e:
                Logger.error(f'WebServer: Error deleting template {safe_filename}: {e}')
                return jsonify({'error': 'Unable to delete template'}), 500

            return jsonify({'deleted': True, 'filename': safe_filename})

        @self.app.route('/api/templates/preview', methods=['POST'])
        def preview_template():
            """Render the posted template through TemplateCollage as a PNG."""
            auth_error = self._require_admin_api_auth()
            if auth_error is not None:
                return auth_error
            cross_origin = self._reject_cross_origin()
            if cross_origin is not None:
                return cross_origin

            payload = request.get_json(silent=True)
            if not isinstance(payload, dict):
                return jsonify({
                    'error': 'Invalid JSON payload.',
                    'errors': ['Request body must be a JSON object.'],
                }), 400
            template_data = payload.get('template')
            if not isinstance(template_data, dict):
                return jsonify({
                    'error': 'Invalid template payload.',
                    'errors': ['Body must include a template object.'],
                }), 400

            validation_errors = self._validate_template_layout(template_data)
            if validation_errors:
                return jsonify({
                    'error': 'Invalid template layout.',
                    'errors': validation_errors,
                }), 400

            page = template_data.get('page') if isinstance(template_data.get('page'), dict) else {}
            width = page.get('width')
            height = page.get('height')
            if (
                isinstance(width, bool) or not isinstance(width, int)
                or isinstance(height, bool) or not isinstance(height, int)
                or width < 100 or height < 100
                or width * height > 40000000
            ):
                return jsonify({
                    'error': 'Invalid template page size.',
                    'errors': ['Preview page size is out of range.'],
                }), 400

            prepared_template, artwork_errors, missing_artwork = self._prepare_preview_template(template_data)
            if artwork_errors:
                error_payload = {
                    'error': 'Template artwork could not be resolved.',
                    'errors': artwork_errors,
                }
                if missing_artwork:
                    error_payload['missing'] = missing_artwork
                return jsonify(error_payload), 400

            try:
                preview_png = self._render_template_preview(prepared_template)
            except Exception as exc:
                Logger.error(f'WebServer: Template preview failed: {exc}')
                return jsonify({
                    'error': 'Unable to render template preview.',
                    'errors': ['Template preview failed.'],
                }), 500

            response = Response(preview_png, mimetype='image/png')
            response.headers['Cache-Control'] = 'no-store, private'
            response.headers['X-Content-Type-Options'] = 'nosniff'
            return response

        @self.app.route('/api/templates/<filename>/duplicate', methods=['POST'])
        def duplicate_template(filename):
            """Copy a stored template to a new unique file; original untouched."""
            auth_error = self._require_admin_api_auth()
            if auth_error is not None:
                return auth_error
            cross_origin = self._reject_cross_origin()
            if cross_origin is not None:
                return cross_origin

            safe_filename = self._sanitize_template_filename(filename)
            template_path = os.path.join(self.templates_directory, safe_filename)
            if not os.path.isfile(template_path):
                return jsonify({'error': 'Template not found.'}), 404
            if self._template_is_layered_v3(safe_filename):
                return jsonify({
                    'error': 'Layered v3 layouts can only be duplicated in the InfiBooth desktop app.',
                    'code': 'desktop_editing_required'}), 409

            try:
                with open(template_path, 'r', encoding='utf-8') as handle:
                    template_data = json.load(handle)
            except Exception as exc:
                Logger.error(f'WebServer: Error reading template {safe_filename}: {exc}')
                return jsonify({'error': 'Unable to read template.'}), 500
            if not isinstance(template_data, dict):
                return jsonify({'error': 'Template file is not a JSON object.'}), 400

            duplicate = json.loads(json.dumps(template_data, ensure_ascii=False))
            source_name = duplicate.get('name')
            if not isinstance(source_name, str) or not source_name.strip():
                source_name = 'Template'
            duplicate['name'] = f'{source_name.strip()} (copy)'[:200]

            try:
                os.makedirs(self.templates_directory, exist_ok=True)
                new_filename = self._get_unique_template_filename(safe_filename)
                new_path = os.path.join(self.templates_directory, new_filename)
                temporary_path = f'{new_path}.tmp'
                with open(temporary_path, 'w', encoding='utf-8') as handle:
                    json.dump(duplicate, handle, indent=2, ensure_ascii=False)
                    handle.write('\n')
                os.replace(temporary_path, new_path)
            except Exception as exc:
                Logger.error(f'WebServer: Error duplicating template {safe_filename}: {exc}')
                return jsonify({'error': 'Unable to duplicate template.'}), 500

            return jsonify({'filename': new_filename, 'template': duplicate}), 201

        @self.app.route('/')
        def index():
            """Main page - show gallery."""
            gallery_redirect = self._require_gallery_access()
            if gallery_redirect is not None:
                return gallery_redirect

            collages = self._get_all_collages()
            
            if not collages:
                return render_template('gallery/empty.html')
            
            # Redirect to latest collage
            latest = collages[0]
            return redirect(f'/collage/{latest["session"]}')
        
        @self.app.route('/gallery')
        def gallery():
            """Gallery view with all collages."""
            gallery_redirect = self._require_gallery_access()
            if gallery_redirect is not None:
                return gallery_redirect

            if self.stats_store is not None:
                self.stats_store.track_event('gallery_view')
            collages = self._get_all_collages()

            if not collages:
                return render_template('gallery/empty.html')

            return render_template('gallery/index.html', collages=collages)
        
        @self.app.route('/collage/<session>')
        def view_collage(session):
            """View a single collage fullscreen."""
            gallery_redirect = self._require_gallery_access()
            if gallery_redirect is not None:
                return gallery_redirect

            collage_path = self._get_safe_photo_path(session, 'collage.jpg')
            
            if collage_path is None:
                return redirect('/')
            
            if self.stats_store is not None:
                self.stats_store.track_event('collage_view')

            return render_template('gallery/collage.html', session=session)
        
        @self.app.route('/image/<session>/<filename>')
        def serve_image(session, filename):
            """Serve an image file."""
            gallery_redirect = self._require_gallery_access()
            if gallery_redirect is not None:
                return gallery_redirect

            image_path = self._get_safe_photo_path(session, filename)
            
            if image_path is None:
                return "Not found", 404
            
            if self.stats_store is not None:
                self.stats_store.track_event('image_view')
            return send_file(image_path, mimetype='image/jpeg')
        
        @self.app.route('/download/<session>/<filename>')
        def download_image(session, filename):
            """Download an image file."""
            gallery_redirect = self._require_gallery_access()
            if gallery_redirect is not None:
                return gallery_redirect

            image_path = self._get_safe_photo_path(session, filename)
            
            if image_path is None:
                return "Not found", 404
            
            if self.stats_store is not None:
                self.stats_store.track_event('download')
            return send_file(
                image_path,
                mimetype='image/jpeg',
                as_attachment=True,
                download_name=f'photobooth_{session}.jpg'
            )

        @self.app.route('/download/all-photos')
        def download_all_photos():
            """Download all photos as a ZIP archive."""
            gallery_redirect = self._require_gallery_access()
            if gallery_redirect is not None:
                return gallery_redirect

            photos = self._get_all_downloadable_photos()

            if not photos:
                return 'No photos found', 404

            archive_buffer = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)

            try:
                with zipfile.ZipFile(archive_buffer, 'w', zipfile.ZIP_STORED) as archive:
                    for photo in photos:
                        archive.write(photo['path'], arcname=photo['archive_name'])
            except Exception as e:
                archive_buffer.close()
                Logger.error(f'WebServer: Error creating photo archive: {e}')
                return 'Unable to create archive', 500

            archive_buffer.seek(0)
            if self.stats_store is not None:
                self.stats_store.track_event('download')

            return send_file(
                archive_buffer,
                mimetype='application/zip',
                as_attachment=True,
                download_name='photobooth_photos.zip'
            )

        @self.app.route('/admin')
        def admin_page():
            """Protected admin page."""
            auth_redirect = self._require_admin_auth()
            if auth_redirect is not None:
                return auth_redirect

            restart_flag = request.args.get('restart') == '1'
            delete_all_status = request.args.get('delete_all')
            success_message = 'Application restart requested. Page may become unavailable for a few seconds.' if restart_flag else None
            error_message = None

            if delete_all_status == 'invalid-password':
                error_message = 'Admin password confirmation is invalid.'
            elif delete_all_status == 'error':
                error_message = 'Bulk deletion is disabled. Event sessions and exported copies require separate review.'

            return self._render_admin_page(error_message=error_message, success_message=success_message)

        @self.app.route('/admin/login')
        def admin_login_page():
            """Admin login page."""
            if self._is_admin_authenticated():
                return redirect('/admin')

            logout_flag = request.args.get('logout') == '1'
            return self._render_admin_login_page(success_message='Logged out successfully.' if logout_flag else None)

        @self.app.route('/admin/login', methods=['POST'])
        def admin_login():
            """Authenticate admin user."""
            if self.admin_password is None:
                return self._render_admin_login_page(error_message='Admin access is disabled. Configure ADMIN_PASSWORD in config.ini.'), 403

            retry_after = self._admin_login_retry_after(request.remote_addr or 'unknown')
            if retry_after > 0:
                return self._render_admin_login_page(
                    error_message=f'Too many failed attempts. Try again in {retry_after}s.'
                ), 429

            provided_password = request.form.get('password') or ''
            if not self._is_admin_password_valid(provided_password):
                self._record_failed_admin_login(request.remote_addr or 'unknown')
                session.clear()
                return self._render_admin_login_page(error_message='Invalid password.'), 403

            self._clear_failed_admin_logins(request.remote_addr or 'unknown')
            session.clear()
            session['is_admin_authenticated'] = True
            return redirect('/admin')

        @self.app.route('/admin/logout')
        def admin_logout():
            """Log out admin user."""
            session.clear()
            return redirect('/admin/login?logout=1')

        @self.app.route('/admin/delete-all', methods=['POST'])
        def delete_all_sessions():
            """Delete all saved sessions after password validation."""
            auth_redirect = self._require_admin_auth()
            if auth_redirect is not None:
                return auth_redirect
            cross_origin = self._reject_cross_origin()
            if cross_origin is not None:
                return cross_origin

            if self.admin_password is None:
                session.clear()
                return self._render_admin_login_page(error_message='Admin access is disabled. Configure ADMIN_PASSWORD in config.ini.'), 403

            confirmation_password = request.form.get(self.DELETE_ALL_PASSWORD_FIELD) or ''
            if not self._is_admin_password_valid(confirmation_password):
                return redirect('/admin?delete_all=invalid-password'), 303

            # The legacy endpoint cannot account for event sessions or external copies.
            return redirect('/admin?delete_all=error'), 303

        @self.app.route('/admin/config', methods=['POST'])
        def save_admin_config():
            """Save config.ini after password validation."""
            auth_redirect = self._require_admin_auth()
            if auth_redirect is not None:
                return auth_redirect
            cross_origin = self._reject_cross_origin()
            if cross_origin is not None:
                return cross_origin

            if self.admin_password is None:
                session.clear()
                return self._render_admin_login_page(error_message='Admin access is disabled. Configure ADMIN_PASSWORD in config.ini.'), 403

            submitted_form_values = {}

            with self._config_lock:
                try:
                    current_config = self._load_config_text()
                    parser = self._load_config_parser(current_config)
                    updates, submitted_form_values = self._collect_config_form_updates(request.form, parser)
                    if request.form.get(self.START_SCREEN_BACKGROUND_REMOVE_FIELD):
                        self._reset_start_screen_background_settings(updates, submitted_form_values)
                    else:
                        uploaded_background_path = self._save_start_screen_background_upload(
                            request.files.get(self.START_SCREEN_BACKGROUND_UPLOAD_FIELD)
                        )
                        if uploaded_background_path is not None:
                            field_name = self._get_form_field_name('StartScreen', 'BACKGROUND_IMAGE')
                            updates[('StartScreen', 'BACKGROUND_IMAGE')] = uploaded_background_path
                            submitted_form_values[field_name] = uploaded_background_path
                    updated_config = self._apply_config_updates(current_config, updates)
                except ValueError as exc:
                    return self._render_admin_page(error_message=str(exc), form_values=submitted_form_values), 400
                except Exception as exc:
                    Logger.error(f'WebServer: Error while preparing config.ini update: {exc}')
                    return self._render_admin_page(error_message='Error while preparing config.ini.', form_values=request.form), 500

                try:
                    self._save_config_text(updated_config)
                except Exception:
                    return self._render_admin_page(error_message='Error while saving config.ini.', form_values=submitted_form_values), 500

                try:
                    updated_config = self._load_config_text()
                    self._refresh_admin_password_from_config(updated_config)
                except Exception:
                    return self._render_admin_page(success_message='config.ini saved. Restart app to apply all changes.')

            if self.admin_password is None:
                session.clear()
                return self._render_admin_login_page(success_message='config.ini saved. Admin password disabled. Sign in is now disabled.')

            return self._render_admin_page(success_message='config.ini saved. Restart app to apply all changes.')

        @self.app.route('/admin/restart', methods=['POST'])
        def restart_app():
            """Restart application after password validation."""
            auth_redirect = self._require_admin_auth()
            if auth_redirect is not None:
                return auth_redirect
            cross_origin = self._reject_cross_origin()
            if cross_origin is not None:
                return cross_origin

            if self.admin_password is None:
                session.clear()
                return self._render_admin_login_page(error_message='Admin access is disabled. Configure ADMIN_PASSWORD in config.ini.'), 403

            if not callable(self.restart_callback):
                return self._render_admin_page(error_message='Restart callback is unavailable.'), 500

            try:
                def request_restart_after_response():
                    try:
                        self.restart_callback()
                    except Exception as e:
                        Logger.error(f'WebServer: Delayed restart failed: {e}')

                timer = threading.Timer(0.5, request_restart_after_response)
                timer.daemon = True
                self._restart_timer = timer
                timer.start()
            except Exception as e:
                Logger.error(f'WebServer: Error restarting app: {e}')
                return self._render_admin_page(error_message='Error while restarting app.'), 500

            return redirect('/admin?restart=1')
        
        @self.app.route('/stats')
        def statistics():
            """Hidden statistics page - shows usage analytics."""
            auth_redirect = self._require_admin_auth()
            if auth_redirect is not None:
                return auth_redirect
            stats = self._get_usage_stats()
            collages = self._get_all_collages()
            downloadable_photos = self._get_all_downloadable_photos()

            return render_template(
                'stats.html',
                collages=collages,
                downloadable_photos=downloadable_photos,
                print_limit=self.stats_store.get_print_limit_info() if self.stats_store is not None else {
                    'enabled': False,
                    'max_prints': None,
                    'prints': 0,
                    'remaining': None,
                    'reached': False,
                },
                stats=stats,
            )
        
        # ------------------------------------------------------------------
        # Guest sharing routes (token-scoped, always public)
        # ------------------------------------------------------------------

        @self.app.route('/s/<token>')
        def guest_share_page(token):
            """Branded guest share page for one opaque session token."""
            resolution = self._resolve_guest_token(token)
            state = resolution['state']
            if state in ('unknown', 'unavailable'):
                return self._render_guest_error(
                    404,
                    'Link not found',
                    'This photo link is not valid. Check the QR code or ask the booth attendant for a new link.',
                )
            if state in ('expired', 'revoked'):
                return self._render_guest_error(
                    410,
                    'Link no longer valid',
                    'This photo link has expired or was revoked. Ask the booth attendant for a new link.',
                )

            context = self._guest_page_context(token, resolution)
            return render_template('guest/share.html', **context)

        @self.app.route('/s/<token>/photo')
        def guest_share_photo(token):
            """Serve only the resolved session's rendered output."""
            resolution = self._resolve_guest_token(token)
            if resolution['state'] != 'ok':
                message, status_code = self._guest_asset_error(resolution['state'])
                return message, status_code

            output_path = resolution['output']
            response = send_file(
                str(output_path),
                mimetype=self._guest_mimetype(output_path),
                download_name=self._guest_download_name(resolution['session'].id),
            )
            response.headers['Content-Disposition'] = 'inline'
            response.headers['Cache-Control'] = 'no-store, private'
            response.headers['X-Content-Type-Options'] = 'nosniff'

            if self.stats_store is not None:
                self.stats_store.track_event('image_view')
            return response

        @self.app.route('/s/<token>/download')
        def guest_share_download(token):
            """Download the rendered output as an attachment (no path leak)."""
            resolution = self._resolve_guest_token(token)
            if resolution['state'] != 'ok':
                message, status_code = self._guest_asset_error(resolution['state'])
                return message, status_code

            output_path = resolution['output']
            response = send_file(
                str(output_path),
                mimetype=self._guest_mimetype(output_path),
                as_attachment=True,
                download_name=self._guest_download_name(resolution['session'].id),
            )
            response.headers['Cache-Control'] = 'no-store, private'
            response.headers['X-Content-Type-Options'] = 'nosniff'

            if self.stats_store is not None:
                self.stats_store.track_event('download')
            return response

        @self.app.route('/s/<token>/email', methods=['POST'])
        def guest_share_email(token):
            """Queue a durable email delivery for the rendered output."""
            cross_origin = self._reject_cross_origin()
            if cross_origin is not None:
                return cross_origin

            resolution = self._resolve_guest_token(token)
            state = resolution['state']
            if state == 'processing':
                return self._api_error('This photo is still processing.', 'processing', 409)
            if state in ('expired', 'revoked'):
                return self._api_error('This photo link is no longer valid.', 'gone', 410)
            if state != 'ok':
                return self._api_error('Photo link is not available.', 'not_found', 404)

            json_payload = request.get_json(silent=True)
            if isinstance(json_payload, dict) and set(json_payload) - {'email'}:
                return self._api_error('Unexpected email request field.', 'invalid_email', 400)
            email = self._guest_email_value()
            email_error = self._validate_guest_email(email)
            if email_error is not None:
                return self._api_error(email_error, 'invalid_email', 400)
            email = email.strip()

            if not self._email_configured():
                return jsonify({'state': 'not_configured'})

            retry_after = self._guest_email_retry_after(token)
            if retry_after:
                response = jsonify({
                    'error': 'Too many email requests for this photo. Try again later.',
                    'code': 'rate_limited',
                })
                response.headers['Retry-After'] = str(retry_after)
                return response, 429

            try:
                job = self.outbox.enqueue(
                    'email',
                    resolution['session'].id,
                    str(resolution['output']),
                    recipient=email,
                    session_token=token,
                    event_id=resolution['event_id'],
                )
            except Exception as exc:
                Logger.error(f'WebServer: Guest email enqueue failed: {exc}')
                return self._api_error('Unable to queue email delivery.', 'enqueue_failed', 500)

            job_id = job.get('id') if isinstance(job, dict) else None
            return jsonify({'state': 'queued', 'job_id': job_id}), 202

        @self.app.route('/s/<token>/whatsapp')
        def guest_share_whatsapp(token):
            """Guest-initiated WhatsApp handoff (never an automatic delivery)."""
            resolution = self._resolve_guest_token(token)
            state = resolution['state']
            if state in ('unknown', 'unavailable'):
                return self._render_guest_error(
                    404,
                    'Link not found',
                    'This photo link is not valid. Check the QR code or ask the booth attendant.',
                )
            if state in ('expired', 'revoked'):
                return self._render_guest_error(
                    410,
                    'Link no longer valid',
                    'This photo link has expired or was revoked. Ask the booth attendant for a new link.',
                )
            if state == 'processing':
                return self._render_guest_error(
                    200,
                    'Photo not ready',
                    'This photo is still processing. Try again in a moment.',
                )
            if not bool(self._sharing_config_value('whatsapp_enabled', True)):
                return self._render_guest_error(
                    200,
                    'WhatsApp sharing unavailable',
                    'WhatsApp handoff is disabled on this booth.',
                )

            share_base = self._configured_share_base()
            if share_base is None:
                return self._render_guest_error(
                    200,
                    'WhatsApp sharing unavailable',
                    'A public share link is not configured on this booth, so WhatsApp handoff is unavailable. '
                    'Use the download button instead.',
                )

            context = self._guest_page_context(token, resolution)
            link = f'{share_base}/s/{token}'
            return redirect(self._whatsapp_handoff_url(link, context['event_title']), code=302)

        # ------------------------------------------------------------------
        # Operator event routes (existing admin session required)
        # ------------------------------------------------------------------

        @self.app.route('/admin/events')
        def admin_events_page():
            """Operator event management page."""
            auth_redirect = self._require_admin_auth()
            if auth_redirect is not None:
                return auth_redirect

            events = []
            active_event_id = None
            error_message = None
            events_available = self.events_store is not None
            if events_available:
                try:
                    events = self.events_store.list_events()
                    active_event_id = self.events_store.get_active_event_id()
                except Exception as exc:
                    Logger.error(f'WebServer: Error loading events: {exc}')
                    error_message = 'Unable to load events.'

            return render_template(
                'admin/events.html',
                events=events,
                active_event_id=active_event_id,
                events_available=events_available,
                error_message=error_message,
                admin_enabled=self.admin_password is not None,
                sharing_status=self._sharing_status_context(),
                delivery_available=self.outbox is not None,
            )

        @self.app.route('/api/events', methods=['GET'])
        def list_events():
            auth_error = self._require_admin_api_auth()
            if auth_error is not None:
                return auth_error
            if self.events_store is None:
                return self._api_error('Event storage is not configured.', 'events_unavailable', 503)
            try:
                events = self.events_store.list_events()
                active_event_id = self.events_store.get_active_event_id()
            except Exception as exc:
                Logger.error(f'WebServer: Error listing events: {exc}')
                return self._api_error('Unable to load events.', 'events_error', 500)
            return jsonify({
                'events': events,
                'active_event_id': active_event_id,
            })

        @self.app.route('/api/events', methods=['POST'])
        def create_event():
            auth_error = self._require_admin_api_auth()
            if auth_error is not None:
                return auth_error
            cross_origin = self._reject_cross_origin()
            if cross_origin is not None:
                return cross_origin
            if self.events_store is None:
                return self._api_error('Event storage is not configured.', 'events_unavailable', 503)

            payload = request.get_json(silent=True)
            if not isinstance(payload, dict):
                return self._api_error('Invalid JSON payload.', 'invalid_json', 400)
            unknown_fields = sorted(set(payload) - {'name', 'settings', 'branding'})
            if unknown_fields:
                return self._api_error('Unknown event field.', 'invalid_event', 400)

            name, name_error = self._validate_event_name(payload.get('name'))
            if name_error is not None:
                return self._api_error(name_error, 'invalid_event', 400)
            settings, settings_error = self._validate_event_settings(payload.get('settings'))
            if settings_error is not None:
                return self._api_error(settings_error, 'invalid_event', 400)
            branding, branding_error = self._validate_event_branding(payload.get('branding'))
            if branding_error is not None:
                return self._api_error(branding_error, 'invalid_event', 400)

            try:
                event = self.events_store.create_event(name, settings=settings, branding=branding)
            except ValueError as exc:
                Logger.error(f'WebServer: Event creation rejected: {exc}')
                return self._api_error('Invalid event data.', 'invalid_event', 400)
            except Exception as exc:
                Logger.error(f'WebServer: Error creating event: {exc}')
                return self._api_error('Unable to create event.', 'events_error', 500)
            return jsonify({'event': event}), 201

        @self.app.route('/api/events/<event_id>', methods=['GET'])
        def get_event(event_id):
            auth_error = self._require_admin_api_auth()
            if auth_error is not None:
                return auth_error
            if not self._is_valid_event_id(event_id):
                return self._api_error('Invalid event id.', 'invalid_event_id', 400)
            if self.events_store is None:
                return self._api_error('Event storage is not configured.', 'events_unavailable', 503)
            try:
                event = self.events_store.get_event(event_id)
            except FileNotFoundError:
                return self._api_error('Event not found.', 'not_found', 404)
            except ValueError:
                return self._api_error('Invalid event id.', 'invalid_event_id', 400)
            except Exception as exc:
                Logger.error(f'WebServer: Error loading event: {exc}')
                return self._api_error('Unable to load event.', 'events_error', 500)
            return jsonify({'event': event})

        @self.app.route('/api/events/<event_id>', methods=['PUT'])
        def update_event(event_id):
            auth_error = self._require_admin_api_auth()
            if auth_error is not None:
                return auth_error
            cross_origin = self._reject_cross_origin()
            if cross_origin is not None:
                return cross_origin
            if not self._is_valid_event_id(event_id):
                return self._api_error('Invalid event id.', 'invalid_event_id', 400)
            if self.events_store is None:
                return self._api_error('Event storage is not configured.', 'events_unavailable', 503)

            try:
                event = self.events_store.get_event(event_id)
            except FileNotFoundError:
                return self._api_error('Event not found.', 'not_found', 404)
            except ValueError:
                return self._api_error('Invalid event id.', 'invalid_event_id', 400)
            except Exception as exc:
                Logger.error(f'WebServer: Error loading event: {exc}')
                return self._api_error('Unable to load event.', 'events_error', 500)

            payload = request.get_json(silent=True)
            if not isinstance(payload, dict):
                return self._api_error('Invalid JSON payload.', 'invalid_json', 400)

            managed_fields = {'id', 'schema_version', 'created_at', 'updated_at'}
            updatable_fields = {'name', 'settings', 'branding', 'assets'}
            unknown_fields = sorted(set(payload) - managed_fields - updatable_fields)
            if unknown_fields:
                return self._api_error('Unknown event field.', 'invalid_event', 400)

            updated_event = dict(event)
            if 'name' in payload:
                name, name_error = self._validate_event_name(payload.get('name'))
                if name_error is not None:
                    return self._api_error(name_error, 'invalid_event', 400)
                updated_event['name'] = name
            if 'settings' in payload:
                settings, settings_error = self._validate_event_settings(payload.get('settings'))
                if settings_error is not None:
                    return self._api_error(settings_error, 'invalid_event', 400)
                updated_event['settings'] = settings
            if 'branding' in payload:
                branding, branding_error = self._validate_event_branding(payload.get('branding'))
                if branding_error is not None:
                    return self._api_error(branding_error, 'invalid_event', 400)
                updated_event['branding'] = branding
            if 'assets' in payload:
                assets = payload.get('assets')
                if not isinstance(assets, dict) or not all(
                    isinstance(key, str) and isinstance(value, str) for key, value in assets.items()
                ):
                    return self._api_error('Event assets must be an object of names to paths.', 'invalid_event', 400)
                updated_event['assets'] = dict(assets)

            try:
                saved_event = self.events_store.save_event(updated_event)
            except FileNotFoundError:
                return self._api_error('Event not found.', 'not_found', 404)
            except ValueError as exc:
                Logger.error(f'WebServer: Event update rejected: {exc}')
                return self._api_error('Invalid event data.', 'invalid_event', 400)
            except Exception as exc:
                Logger.error(f'WebServer: Error saving event: {exc}')
                return self._api_error('Unable to save event.', 'events_error', 500)
            return jsonify({'event': saved_event})

        @self.app.route('/api/events/<event_id>/duplicate', methods=['POST'])
        def duplicate_event(event_id):
            auth_error = self._require_admin_api_auth()
            if auth_error is not None:
                return auth_error
            cross_origin = self._reject_cross_origin()
            if cross_origin is not None:
                return cross_origin
            if not self._is_valid_event_id(event_id):
                return self._api_error('Invalid event id.', 'invalid_event_id', 400)
            if self.events_store is None:
                return self._api_error('Event storage is not configured.', 'events_unavailable', 503)

            payload = request.get_json(silent=True)
            if payload is None:
                payload = {}
            if not isinstance(payload, dict):
                return self._api_error('Invalid JSON payload.', 'invalid_json', 400)
            unknown_fields = sorted(set(payload) - {'name'})
            if unknown_fields:
                return self._api_error('Unknown duplicate field.', 'invalid_event', 400)
            requested_name = payload.get('name')
            if requested_name is not None:
                requested_name, name_error = self._validate_event_name(requested_name)
                if name_error is not None:
                    return self._api_error(name_error, 'invalid_event', 400)

            try:
                duplicate = self.events_store.duplicate_event(event_id, name=requested_name)
            except FileNotFoundError:
                return self._api_error('Event not found.', 'not_found', 404)
            except ValueError as exc:
                Logger.error(f'WebServer: Event duplication rejected: {exc}')
                return self._api_error('Invalid event data.', 'invalid_event', 400)
            except Exception as exc:
                Logger.error(f'WebServer: Error duplicating event: {exc}')
                return self._api_error('Unable to duplicate event.', 'events_error', 500)
            return jsonify({'event': duplicate}), 201

        @self.app.route('/api/events/<event_id>/activate', methods=['POST'])
        def activate_event(event_id):
            auth_error = self._require_admin_api_auth()
            if auth_error is not None:
                return auth_error
            cross_origin = self._reject_cross_origin()
            if cross_origin is not None:
                return cross_origin
            if not self._is_valid_event_id(event_id):
                return self._api_error('Invalid event id.', 'invalid_event_id', 400)
            if self.events_store is None:
                return self._api_error('Event storage is not configured.', 'events_unavailable', 503)

            try:
                self.events_store.get_event(event_id)
            except FileNotFoundError:
                return self._api_error('Event not found.', 'not_found', 404)
            except ValueError:
                return self._api_error('Invalid event id.', 'invalid_event_id', 400)
            except Exception as exc:
                Logger.error(f'WebServer: Error loading event: {exc}')
                return self._api_error('Unable to load event.', 'events_error', 500)

            try:
                self.events_store.set_active_event_id(event_id)
            except FileNotFoundError:
                return self._api_error('Event not found.', 'not_found', 404)
            except ValueError as exc:
                Logger.error(f'WebServer: Event activation rejected: {exc}')
                return self._api_error('Invalid event id.', 'invalid_event_id', 400)
            except Exception as exc:
                Logger.error(f'WebServer: Error activating event: {exc}')
                return self._api_error('Unable to activate event.', 'events_error', 500)
            return jsonify({'active_event_id': event_id})

        @self.app.route('/api/delivery/jobs', methods=['GET'])
        def list_delivery_jobs():
            """Compact delivery queue for the operator; honest when unconfigured."""
            auth_error = self._require_admin_api_auth()
            if auth_error is not None:
                return auth_error
            if self.outbox is None:
                return jsonify({
                    'available': False,
                    'jobs': [],
                    'message': 'Delivery outbox is not configured.',
                })
            try:
                jobs = self.outbox.jobs()
            except Exception as exc:
                Logger.error(f'WebServer: Error listing delivery jobs: {exc}')
                return self._api_error('Unable to load delivery jobs.', 'delivery_error', 500)
            compact_jobs = [self._delivery_job_compact(job) for job in jobs if isinstance(job, dict)]
            return jsonify({'available': True, 'jobs': compact_jobs})

        @self.app.route('/api/delivery/jobs/<job_id>/retry', methods=['POST'])
        def retry_delivery_job(job_id):
            """Deliberate operator retry for failed/uncertain jobs (never automatic)."""
            auth_error = self._require_admin_api_auth()
            if auth_error is not None:
                return auth_error
            cross_origin = self._reject_cross_origin()
            if cross_origin is not None:
                return cross_origin
            if self.outbox is None:
                return self._api_error('Delivery outbox is not configured.', 'delivery_unavailable', 503)
            if not isinstance(job_id, str) or not self.EVENT_ID_PATTERN.fullmatch(job_id):
                return self._api_error('Delivery job not found.', 'not_found', 404)
            try:
                job = self.outbox.retry(job_id)
            except KeyError:
                return self._api_error('Delivery job not found.', 'not_found', 404)
            except ValueError:
                return self._api_error(
                    'Only failed or uncertain delivery jobs can be retried.',
                    'not_retryable',
                    409,
                )
            except Exception as exc:
                Logger.error(f'WebServer: Error retrying delivery job: {exc}')
                return self._api_error('Unable to retry delivery job.', 'delivery_error', 500)
            return jsonify({'job': self._delivery_job_compact(job)})

        # Captive portal detection URLs
        @self.app.route('/generate_204')
        @self.app.route('/gen_204')
        @self.app.route('/hotspot-detect.html')
        @self.app.route('/library/test/success.html')
        @self.app.route('/canonical.html')
        @self.app.route('/connecttest.txt')
        @self.app.route('/ncsi.txt')
        @self.app.route('/redirect')
        @self.app.route('/fwlink')
        @self.app.route('/check_network_status.txt')
        @self.app.route('/mobile/status.php')
        def captive():
            return redirect('/')

        @self.app.route('/<path:path>', methods=['GET', 'HEAD'])
        def captive_fallback(path):
            """Redirect unknown HTTP paths requested through captive portal probes."""
            return redirect('/')
    
    def start(self, force_restart=False):
        """Start the web server in a separate thread."""
        with self._server_lock:
            if force_restart and self._watchdog_stop.is_set():
                return False
            if self.server_thread and self.server_thread.is_alive() and not force_restart:
                Logger.warning('WebServer: Server already running')
                return True

            if force_restart and self.server is not None:
                try:
                    self.server.shutdown()
                except Exception as e:
                    Logger.warning(f'WebServer: shutdown before restart failed: {e}')
                self.server = None

            startup_event = threading.Event()
            startup_state = {'error': None}

            def run_server():
                try:
                    Logger.info(f'WebServer: Starting on {self.host}:{self.port}')
                    self.server = make_server(self.host, self.port, self.app, threaded=True,
                                              request_handler=GuestSafeRequestHandler)
                    startup_event.set()
                    self.server.serve_forever()
                except BaseException as e:
                    startup_state['error'] = e
                    if not startup_event.is_set():
                        startup_event.set()

                    # werkzeug can abort startup with SystemExit on bind errors
                    # (for example "Address already in use"). Catch it here so
                    # the Kivy app does not block for the full timeout.
                    if isinstance(e, SystemExit):
                        Logger.error(
                            f'WebServer: Failed to start on {self.host}:{self.port}: '
                            f'process exited during startup (likely port already in use)'
                        )
                    else:
                        Logger.error(f'WebServer: Failed to start on {self.host}:{self.port}: {e}')
                finally:
                    self.server = None

            self.server_thread = threading.Thread(target=run_server, name='webserver-main', daemon=True)
            self.server_thread.start()
            startup_event.wait(timeout=5)

            if not startup_event.is_set():
                Logger.error('WebServer: Server startup timed out')
                return False

            if startup_state['error'] is not None:
                return False

            self._ensure_watchdog()
            Logger.info('WebServer: Server started successfully')
            return True
    
    def _admin_login_retry_after(self, client_key):
        now = time.monotonic()
        with self._login_lock:
            attempts = getattr(self, '_admin_login_failures', None)
            if attempts is None:
                return 0
            window = [ts for ts in attempts.get(client_key, []) if now - ts < 60.0]
            if window:
                attempts[client_key] = window
            else:
                attempts.pop(client_key, None)
            if len(window) >= 8:
                return max(1, int(60.0 - (now - window[0])))
            return 0

    def _record_failed_admin_login(self, client_key):
        now = time.monotonic()
        with self._login_lock:
            attempts = getattr(self, '_admin_login_failures', None)
            if attempts is None:
                attempts = {}
                self._admin_login_failures = attempts
            stale = [k for k, v in attempts.items() if not any(now - ts < 60.0 for ts in v)]
            for k in stale:
                attempts.pop(k, None)
            window = [ts for ts in attempts.get(client_key, []) if now - ts < 60.0]
            window.append(now)
            attempts[client_key] = window

    def _clear_failed_admin_logins(self, client_key):
        with self._login_lock:
            attempts = getattr(self, '_admin_login_failures', None)
            if attempts is not None:
                attempts.pop(client_key, None)

    def stop(self):
        """Stop the web server."""
        self._watchdog_stop.set()
        timer = getattr(self, '_restart_timer', None)
        if timer is not None:
            timer.cancel()
            self._restart_timer = None
        with self._server_lock:
            server = self.server
            server_thread = self.server_thread
            self.server = None
            self.server_thread = None
        if server is not None:
            server.shutdown()
            Logger.info('WebServer: Server stopped')
        else:
            Logger.info('WebServer: Stop requested but server is not running')

        if server_thread and server_thread.is_alive():
            server_thread.join(timeout=5)

        if self._watchdog_thread and self._watchdog_thread.is_alive():
            self._watchdog_thread.join(timeout=5)
        self._watchdog_thread = None

    def is_running(self):
        return bool(self.server is not None and self.server_thread and self.server_thread.is_alive())
