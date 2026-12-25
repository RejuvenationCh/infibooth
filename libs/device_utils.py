import os
import signal
import subprocess
import sys
import threading
import time
import traceback
import numpy as np
from kivy.logger import Logger

from libs.camera_settings import CameraBackendError, CameraSettings, validate_camera_settings
from libs.file_utils import FileUtils
from libs.sony_models import camera_model_matches, normalize_model_name

try:
    import cups
except ImportError:
    cups = None

try:
    from picamera2 import Picamera2
    from libcamera import controls, Transform
except ImportError:
    Picamera2 = None
    controls = None
    Transform = None

import importlib.util
from libs.file_utils import cv2 as _lazy_cv2
cv2 = _lazy_cv2 if importlib.util.find_spec('cv2') is not None else None

try:
    import libs.gphoto2 as gp
except Exception:
    gp = None


_RAW_TRANSFER_HINT = (
    'Camera returned a non-JPEG still. Set the camera Image Quality / File Format '
    'to JPEG (or JPEG+RAW with JPEG transfer), then retry; a preview frame is '
    'never substituted for a photo.'
)
_CAMERA_BUSY_HINT = (
    'Close other applications using the camera (Sony Imaging Edge, Photos, '
    'PTPCamera), check the USB cable, then retry. A busy or disconnected '
    'selected camera is never replaced by the built-in webcam.'
)


class CameraReleaseError(CameraBackendError):
    """A camera handle could not be released safely.

    When ``restart_required`` is True a native operation may still own the
    hardware: callers must not construct a second camera owner until the app is
    restarted. ``DeviceUtils.close`` records this in ``restart_required``.
    """

    def __init__(self, message, restart_required=True):
        super().__init__(message)
        self.restart_required = bool(restart_required)

# Per-manufacturer capture settings. Every entry is optional: a missing or
# read-only widget produces a diagnostic and never blocks the actual capture.
_DSLR_SETTING_PLANS = {
    'Canon Inc.': {
        'SHUTTERSPEED': {
            'paths': ('/main/capturesettings/shutterspeed',),
            'mode_path': '/main/capturesettings/autoexposuremode',
            'mode_values': ('Manual', 'TV'),
        },
        'APERTURE': {
            'paths': ('/main/capturesettings/aperture',),
            'mode_path': '/main/capturesettings/autoexposuremode',
            'mode_values': ('Manual', 'AV'),
            'kind': 'aperture',
        },
        'FOCUSMODE': {'paths': ('/main/capturesettings/focusmode',)},
        'ISO': {'paths': ('/main/imgsettings/iso',)},
    },
    'Nikon Corporation': {
        'SHUTTERSPEED': {
            'paths': ('/main/capturesettings/shutterspeed',),
            'mode_path': '/main/capturesettings/expprogram',
            'mode_values': ('M', 'S'),
        },
        'APERTURE': {
            'paths': ('/main/capturesettings/f-number',),
            'mode_path': '/main/capturesettings/expprogram',
            'mode_values': ('M', 'A'),
            'kind': 'aperture',
        },
        'FOCUSMODE': {'paths': ('/main/capturesettings/focusmode',)},
        'ISO': {'paths': ('/main/imgsettings/iso',)},
    },
    'Sony Corporation': {
        'SHUTTERSPEED': {
            'paths': ('/main/capturesettings/shutterspeed',),
            'mode_path': '/main/capturesettings/expprogram',
            'mode_values': ('M', 'S'),
        },
        'APERTURE': {
            'paths': ('/main/capturesettings/f-number',),
            'mode_path': '/main/capturesettings/expprogram',
            'mode_values': ('M', 'A'),
            'kind': 'aperture',
        },
        'FOCUSMODE': {'paths': ('/main/capturesettings/focusmode',)},
        'ISO': {'paths': ('/main/imgsettings/iso',)},
    },
}


def _is_darwin():
    return sys.platform == 'darwin'


def _preserve_original_bytes(preserve_original_path, data):
    path = os.fspath(preserve_original_path)
    try:
        from libs.photo_exports import _copy_once
        _copy_once(data, path)
    except Exception as exc:
        raise OSError(
            f'Could not preserve the original camera capture at {path}: {exc}'
        ) from exc
    return path


def _preserve_original_image(preserve_original_path, image):
    path = os.fspath(preserve_original_path)
    try:
        FileUtils.write_image(path, image)
    except Exception as exc:
        raise OSError(
            f'Could not preserve the original camera capture at {path}: {exc}'
        ) from exc
    return path


class CaptureDevice:
    _instance = None

    def get_preview_fps(self):
        """Recommended FPS for preview refresh (30 by default)."""
        return 30

    def get_preview_frame_id(self):
        return 0

    @staticmethod
    def _sleep_to_target_fps(loop_started_at, target_fps, now_fn=time.monotonic, sleep_fn=time.sleep):
        if target_fps <= 0:
            return
        remaining = (1.0 / target_fps) - (now_fn() - loop_started_at)
        if remaining > 0:
            sleep_fn(remaining)

    def get_preview(self, aspect_ratio=None):
        pass

    def capture(self, output_name, aspect_ratio=None, zoom=None, flash_fn=None,
                preserve_original_path=None):
        pass

    def has_physical_flash(self):
        return False

    def close(self):
        pass

    def is_healthy(self):
        return self._instance is not None

    def _crop_to_aspect_ratio(self, image, aspect_ratio):
        """
        Crop image to match the target aspect ratio (width/height).

        Args:
            image: Input image
            aspect_ratio: Target aspect ratio (width/height).
                         1.0 for square, >1.0 for landscape, <1.0 for portrait

        Returns:
            Cropped image
        """
        if aspect_ratio is None:
            return image

        height, width, _ = image.shape
        current_ratio = width / height

        if abs(current_ratio - aspect_ratio) < 0.01:
            # Already at target ratio
            return image

        if current_ratio > aspect_ratio:
            # Current image is wider, crop width
            new_width = int(height * aspect_ratio)
            left = (width - new_width) // 2
            return image[:, left:left + new_width]
        else:
            # Current image is taller, crop height
            new_height = int(width / aspect_ratio)
            top = (height - new_height) // 2
            return image[top:top + new_height, :]

class PrintDevice:
    _instance = None

    def print(self, file_path, print_params={}):
        pass

    def get_print_status(self, task_id):
        pass

    def get_status(self):
        return {'ok': False, 'state': 'unavailable', 'reasons': ['unavailable']}

class PrinterStatusError(RuntimeError):
    def __init__(self, reasons):
        self.reasons = list(reasons or ['unknown'])
        super().__init__(', '.join(self.reasons))

class Cv2Camera(CaptureDevice):
    def __init__(self, port=-1):
        self._preview_lock = threading.Lock()
        self._camera_lock = threading.Lock()
        self._preview_frame = None
        self._preview_frame_id = 0
        self._preview_thread = None
        self._preview_stop = True
        self._preview_fps = 30
        self._close_requested = False
        self._preview_size = (1920, 1080)
        self._negotiated_frame_size = self._preview_size
        self._negotiated_fps = self._preview_fps
        self._instance = None
        if cv2 is None:
            raise CameraBackendError('OpenCV is not installed; cannot open a webcam.')
        try:
            camera = self._open_capture(port)
            if camera.isOpened():
                self._configure_camera(camera, self._preview_size)
                self._read_negotiated_settings(camera)
                self._instance = camera
            else:
                try:
                    camera.release()
                except Exception:
                    pass
        except CameraBackendError:
            raise
        except Exception as exc:
            raise CameraBackendError(
                f'Could not open OpenCV camera index {port}: {exc}') from exc
        if self._instance is None:
            index = port if port is not None and port >= 0 else '0 (automatic)'
            raise CameraBackendError(
                f'Could not open OpenCV camera index {index}. Check the macOS Camera '
                'permission for this app, close other applications using the camera, '
                'or choose a different [Camera] OPENCV_INDEX. Explicit OpenCV '
                'selection never falls back to another backend.')

    @staticmethod
    def _open_capture(port):
        explicit_index = port if port is not None and port >= 0 else None
        if _is_darwin():
            # AVFoundation is required for stable device indices (including > 2).
            index = explicit_index if explicit_index is not None else 0
            return cv2.VideoCapture(index, cv2.CAP_AVFOUNDATION)
        if explicit_index is not None:
            return cv2.VideoCapture(explicit_index)
        # Legacy Linux/Pi automatic discovery: first three indices only.
        for candidate in range(3):
            camera = cv2.VideoCapture(candidate)
            if camera.isOpened():
                return camera
            camera.release()
        raise CameraBackendError('Cannot find any OpenCV camera among indices 0, 1 and 2.')

    def _configure_camera(self, camera, size):
        camera.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'MJPG'))
        camera.set(cv2.CAP_PROP_FRAME_WIDTH, size[0])
        camera.set(cv2.CAP_PROP_FRAME_HEIGHT, size[1])
        camera.set(cv2.CAP_PROP_FPS, self._preview_fps)
        camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    def _read_negotiated_settings(self, camera):
        """Read back what the driver actually accepted, not what we requested."""
        try:
            width = int(camera.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(camera.get(cv2.CAP_PROP_FRAME_HEIGHT))
        except Exception:
            width = height = 0
        if width > 0 and height > 0:
            self._negotiated_frame_size = (width, height)
        try:
            fps = float(camera.get(cv2.CAP_PROP_FPS))
        except Exception:
            fps = 0.0
        if fps > 0:
            self._negotiated_fps = fps

    def get_negotiated_frame_size(self):
        return self._negotiated_frame_size

    def get_negotiated_fps(self):
        return self._negotiated_fps

    def _read_latest_frame(self):
        return self._instance.read()

    def _preview_loop(self):
        """Read webcam frames continuously so Kivy never waits on camera I/O."""
        while not self._preview_stop:
            try:
                with self._camera_lock:
                    ret, buf = self._read_latest_frame()
                if ret:
                    im = cv2.flip(buf, -1)
                    with self._preview_lock:
                        self._preview_frame = im
                        self._preview_frame_id += 1
                else:
                    time.sleep(1.0 / max(1, self._preview_fps))
            except Exception as e:
                Logger.debug('Cv2Camera preview thread: %s', e)
                time.sleep(1.0 / max(1, self._preview_fps))

    def _start_preview_thread(self):
        if self._close_requested:
            return
        if self._preview_thread is not None and self._preview_thread.is_alive():
            return
        self._preview_stop = False
        self._preview_thread = threading.Thread(target=self._preview_loop, daemon=True)
        self._preview_thread.start()

    def get_preview(self, aspect_ratio=None, zoom=None):
        self._start_preview_thread()
        with self._preview_lock:
            im = self._preview_frame
        if im is None: return None
        im = self._crop_to_aspect_ratio(im, aspect_ratio)
        if zoom and zoom[0] > 1.0: im = FileUtils.zoom(im, zoom)
        return im

    def get_preview_fps(self):
        fps = int(round(self._negotiated_fps))
        return fps if fps > 0 else 30

    def get_preview_frame_id(self):
        with self._preview_lock:
            return self._preview_frame_id

    def capture(self, output_name, aspect_ratio=None, zoom=None, flash_fn=None,
                preserve_original_path=None):
        with self._camera_lock:
            if flash_fn and not self.has_physical_flash(): flash_fn()
            ret, im = self._instance.read()
            if flash_fn and not self.has_physical_flash(): flash_fn(stop=True)
        if not ret:
            raise IOError('OpenCV camera capture failed')
        if preserve_original_path is not None:
            # Raw frame, before any crop or zoom, as requested by the caller.
            _preserve_original_image(preserve_original_path, im)
        im = self._crop_to_aspect_ratio(im, aspect_ratio)
        if zoom and zoom[0] > 1.0:
            im = FileUtils.zoom(im, zoom)

        # Dump to file
        FileUtils.write_image(output_name, im)

        # Create small preview in a bounded 1-worker executor (non-blocking)
        self._submit_small_async(im, output_name)

    def _submit_small_async(self, image, output_name):
        from concurrent.futures import ThreadPoolExecutor
        with self._preview_lock:
            if getattr(self, '_close_requested', False):
                return
            executor = getattr(self, '_small_executor', None)
            if executor is None:
                executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='photobooth-thumb')
                self._small_executor = executor
            executor.submit(self._create_small_async, image, output_name)

    def _create_small_async(self, image, output_name):
        """Create small preview image asynchronously to avoid blocking capture."""
        try:
            resized_im = FileUtils.resize(image)
            FileUtils.write_image(FileUtils.get_small_path(output_name), resized_im)
        except Exception as e:
            Logger.error(f'Error creating small preview: {e}')

    def close(self):
        self._close_requested = True
        self._preview_stop = True
        with self._preview_lock:
            executor = getattr(self, '_small_executor', None)
            self._small_executor = None
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)
        if self._preview_thread is not None and self._preview_thread.is_alive():
            self._preview_thread.join(timeout=1)
        if not self._camera_lock.acquire(timeout=1):
            raise CameraReleaseError('Webcam read still running. Restart the booth before reconnecting.')
        try:
            if self._instance is not None:
                self._instance.release()
                self._instance = None
        finally:
            self._camera_lock.release()

    def is_healthy(self):
        if self._instance is None or not self._instance.isOpened():
            return False
        return True

class Gphoto2Camera(CaptureDevice):
    """One tethered camera serving both preview and capture."""

    _PREVIEW_JOIN_TIMEOUT = 1.0
    _CLOSE_WAIT_TIMEOUT = 5.0
    # Consecutive preview failures before the camera reports unhealthy to the
    # diagnostics/reconnect path. Bounded state, no extra device probing.
    _PREVIEW_FAILURE_THRESHOLD = 5

    def __init__(self, dslr_liveview_params=None, dslr_capture_params=None,
                 model=None, port=None, capture_only=False, preview_rotation=0, serial=None):
        self._preview_failures = 0
        self._preview_unhealthy = False
        self._closed = False
        self._close_requested = False
        self._state_generation = 0
        self._instance = None
        self.model = model
        self.port = port
        self.setting_diagnostics = []
        self.dslr_liveview_params = dslr_liveview_params or {}
        self.dslr_capture_params = dslr_capture_params or {}
        self._preview_lock = threading.Lock()
        self._camera_lock = threading.Lock()
        self._preview_frame = None
        self._preview_frame_back = None
        self._preview_frame_id = 0
        self._preview_thread = None
        self._preview_stop = True
        self._preview_fps = 15  # DSLR preview limited by USB throughput
        # Reduced JPEG decode (1/2 resolution) for smoother preview (OpenCV 4+)
        self._imread_preview = getattr(cv2, 'IMREAD_REDUCED_COLOR_2', cv2.IMREAD_COLOR)

        if gp is None:
            raise CameraBackendError(
                'gPhoto2 support is unavailable: libs.gphoto2 could not be imported.')
        try:
            self._instance = gp.camera(model=model, port=port)
        except CameraReleaseError:
            raise
        except gp.GPhoto2DependencyError as exc:
            raise CameraBackendError(f'gPhoto2 support is unavailable: {exc}') from exc
        except gp.libgphoto2error as exc:
            selected = ('the selected gPhoto2 camera'
                        if (model or port) else 'any gPhoto2 camera')
            raise CameraBackendError(
                f'Could not open {selected}: {exc}. {_CAMERA_BUSY_HINT}') from exc
        except Exception as exc:
            raise CameraBackendError(
                f'Could not open the gPhoto2 camera: {exc}. {_CAMERA_BUSY_HINT}') from exc

        try:
            self.capabilities = dict(getattr(self._instance, 'capabilities', {}))
            self.capabilities['jpeg'] = None
            if self.capabilities.get('still') is False:
                raise CameraBackendError('Camera lacks remote still capture. Check USB tether mode.')
            if not capture_only and self.capabilities.get('preview') is False:
                raise CameraBackendError('No live preview. Set [Camera] CAPTURE_ONLY = True for stills.')
            self.capture_only = capture_only
            self.preview_rotation = preview_rotation
            self._manufacturer_hint = self._read_manufacturer_hint()
            self._read_controls()
            if serial and self.capabilities.get('serial') != serial:
                raise CameraBackendError('Camera serial mismatch. Check the selected USB device.')
            if not capture_only:
                self.setting_diagnostics = self._apply_parameters(self.dslr_liveview_params)
        except Exception:
            self.close()
            raise

    def _read_controls(self):
        controls = self.capabilities
        controls.update(exposure=[], focus=False, storage=False, battery=None, serial=None)
        if controls.get('config') is False:
            return
        try:
            config = self._instance.get_config()
            paths = config.list_paths() if hasattr(config, 'list_paths') else ()
            for path in paths:
                key = path.rsplit('/', 1)[-1].lower()
                if key not in ('iso', 'aperture', 'f-number', 'shutterspeed', 'focusmode',
                               'manualfocusdrive', 'capturetarget', 'batterylevel', 'serialnumber'):
                    continue
                widget = config.get_path(path)
                if widget is None:
                    continue
                if key in ('batterylevel', 'serialnumber'):
                    controls['battery' if key == 'batterylevel' else 'serial'] = str(widget.get_value())
                elif not widget.is_readonly():
                    if key in ('focusmode', 'manualfocusdrive'):
                        controls['focus'] = True
                    elif key == 'capturetarget':
                        controls['storage'] = True
                    else:
                        controls['exposure'].append(key)
        except Exception as exc:
            Logger.debug('Camera control discovery unavailable: %s', exc)

    # --- per-setting capability-safe application -----------------------------

    def _get_param(self, params, key):
        """Returns the value if defined and non-empty, otherwise None."""
        v = params.get(key) or params.get(key.upper())
        if v is None or (isinstance(v, str) and v.strip() == ''): return None
        return v

    def _normalize_aperture_for_manufacturer(self, value, manufacturer):
        """Accept either '1.8' or 'f/1.8' and convert to the camera-specific format."""
        if value is None:
            return None

        normalized = str(value).strip()
        if not normalized:
            return None

        bare_value = normalized[2:] if normalized.lower().startswith('f/') else normalized
        if not bare_value:
            return None

        if manufacturer == 'Canon Inc.':
            return bare_value

        if manufacturer in ('Nikon Corporation', 'Sony Corporation'):
            return f'f/{bare_value}'

        return normalized

    def _read_manufacturer_hint(self):
        try:
            text = str(self._instance.summary())
        except Exception:
            return None
        for line in text.splitlines():
            if line.strip().lower().startswith('manufacturer:'):
                value = line.split(':', 1)[1].strip()
                return value or None
        return None

    def get_preview_rotation(self):
        return self.preview_rotation

    @staticmethod
    def _manufacturer(config):
        try:
            widget = config.get_path('/main/status/manufacturer')
        except Exception:
            return None
        if widget is None:
            return None
        try:
            return widget.get_value()
        except Exception:
            return None

    def _apply_parameters(self, params):
        """Apply config.ini DSLR parameters, returning per-setting diagnostics.

        Optional settings must never prevent capture: missing/read-only widgets,
        unknown choices, unsupported exposure modes and commit failures are all
        reported as diagnostics instead of raising.
        """
        diagnostics = []
        if not params or getattr(self, 'capabilities', {}).get('config') is False:
            return diagnostics
        try:
            config = self._instance.get_config()
        except Exception as exc:
            return [f'camera config unavailable: {exc}']
        manufacturer = self._manufacturer(config)
        if manufacturer is None:
            return ['camera manufacturer is not reported; DSLR settings left unchanged']
        plan = _DSLR_SETTING_PLANS.get(manufacturer)
        if plan is None:
            Logger.info('Gphoto2Camera: unsupported camera model: %s', manufacturer)
            return [f'unsupported camera manufacturer: {manufacturer!r}']

        changed = False
        for key, spec in plan.items():
            raw_value = self._get_param(params, key)
            if raw_value is None:
                continue
            try:
                widget = None
                for path in spec['paths']:
                    widget = config.get_path(path)
                    if widget is not None:
                        break
                if widget is None:
                    diagnostics.append(f'{key}: setting is not supported by this camera')
                    continue
                if widget.is_readonly():
                    diagnostics.append(f'{key}: setting is read-only on this camera')
                    continue
                mode_path = spec.get('mode_path')
                if mode_path:
                    mode_widget = config.get_path(mode_path)
                    if mode_widget is None:
                        diagnostics.append(
                            f'{key}: exposure mode setting is missing; left unchanged')
                        continue
                    current_mode = mode_widget.get_value()
                    if current_mode not in spec['mode_values']:
                        diagnostics.append(
                            f'{key}: exposure mode {current_mode!r} does not allow this setting')
                        continue
                if spec.get('kind') == 'aperture':
                    value = self._normalize_aperture_for_manufacturer(
                        raw_value, manufacturer)
                else:
                    value = raw_value
                choices = widget.get_choices()
                if choices and value not in choices:
                    diagnostics.append(f'{key}: value {value!r} is not an allowed choice')
                    continue
                widget.set_value(value)
                changed = True
            except Exception as exc:
                diagnostics.append(f'{key}: {exc}')

        if changed:
            try:
                self._instance.commit_config(config)
            except Exception as exc:
                diagnostics.append(f'commit_config: {exc}')
        return diagnostics

    # --- preview -------------------------------------------------------------

    def _log_preview_failure(self, message):
        self._preview_failures += 1
        if self._preview_failures >= self._PREVIEW_FAILURE_THRESHOLD:
            self._preview_unhealthy = True
        if self._preview_failures in (5, 15) or self._preview_failures % 60 == 0:
            Logger.warning('Gphoto2Camera preview thread failed %s times: %s',
                           self._preview_failures, message)
        else:
            Logger.debug('Gphoto2Camera preview thread: %s', message)

    def _preview_loop(self):
        """Dedicated thread: continuous capture + decode so as not to block the UI."""
        while not self._preview_stop:
            loop_started_at = time.monotonic()
            try:
                with self._camera_lock:
                    if self._close_requested:
                        break
                    native_file = self._instance.capture_preview()
                    data = native_file.get_data()
                if self._close_requested:
                    break
                buf = np.frombuffer(data, dtype=np.uint8)
                im = cv2.imdecode(buf, self._imread_preview)
                if im is not None:
                    if self.preview_rotation:
                        rotation = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180,
                                    270: cv2.ROTATE_90_COUNTERCLOCKWISE}
                        im = cv2.rotate(im, rotation[self.preview_rotation])
                    if self._close_requested:
                        break
                    with self._preview_lock:
                        self._preview_frame, self._preview_frame_back = im, self._preview_frame
                        self._preview_frame_id += 1
                    self._preview_failures = 0
                    self._preview_unhealthy = False
                else:
                    self._log_preview_failure('preview data was not a decodable image')
                self._sleep_to_target_fps(loop_started_at, self._preview_fps)
            except Exception as e:
                self._log_preview_failure(e)
                self._sleep_to_target_fps(loop_started_at, self._preview_fps)

    def _start_preview_thread(self):
        if self._closed or self._close_requested:
            return
        if self._preview_thread is not None and self._preview_thread.is_alive():
            return
        self._preview_stop = False
        self._preview_thread = threading.Thread(target=self._preview_loop, daemon=True)
        self._preview_thread.start()

    # --- capture device interface -------------------------------------------

    def has_physical_flash(self):
        return True

    def get_preview_fps(self):
        """Recommended FPS for preview (DSLR limited by USB throughput)."""
        return self._preview_fps

    def get_preview_frame_id(self):
        with self._preview_lock:
            return self._preview_frame_id

    def get_preview(self, aspect_ratio=None, zoom=None):
        if self._closed or self._close_requested or self.capture_only:
            return None
        self._start_preview_thread()
        with self._preview_lock:
            im = self._preview_frame
        if im is None:
            return None
        im = self._crop_to_aspect_ratio(im, aspect_ratio)
        if zoom and zoom[0] > 1.0:
            im = FileUtils.zoom(im, zoom)
        return im

    def _require_open(self):
        if self._closed or self._close_requested:
            raise CameraBackendError('camera is closed')
        if self._instance is None:
            raise CameraBackendError('camera is not initialized')

    def capture(self, output_name, aspect_ratio=None, zoom=None, flash_fn=None,
                preserve_original_path=None):
        self._require_open()
        with self._camera_lock:
            generation = self._state_generation
            self._require_open()
            diagnostics = []
            # Apply capture parameters right before capture; failures are
            # diagnostics, never a capture blocker.
            diagnostics.extend(self._apply_parameters(self.dslr_capture_params))

            flash = flash_fn if not self.has_physical_flash() else None
            if flash:
                flash()
            try:
                native_file = self._instance.capture_image()
            except Exception:
                self._preview_unhealthy = True
                raise
            finally:
                if flash:
                    flash(stop=True)

            # Set DSLR back to liveview before the preview thread can resume.
            if not self.capture_only:
                diagnostics.extend(self._apply_parameters(self.dslr_liveview_params))
        self.setting_diagnostics = diagnostics
        if diagnostics:
            Logger.debug('Gphoto2Camera: DSLR setting diagnostics: %s', diagnostics)

        self._preview_failures = 0
        self._preview_unhealthy = False
        try:
            data = native_file.get_data()
        except Exception:
            self._preview_unhealthy = True
            raise
        if self._closed or self._close_requested or generation != self._state_generation:
            raise CameraBackendError(
                'Camera was closed or replaced during capture; the late still was discarded.')

        self.capabilities['jpeg'] = False
        if not data.startswith(b'\xff\xd8') or b'\xff\xd9' not in data:
            raise CameraBackendError(_RAW_TRANSFER_HINT)
        from io import BytesIO
        from PIL import Image
        try:
            # Header-only size check avoids decoding full-res pixels twice.
            with Image.open(BytesIO(data)) as still:
                if still.format != 'JPEG' or still.width * still.height > 100_000_000:
                    raise CameraBackendError(_RAW_TRANSFER_HINT)
        except (OSError, Image.DecompressionBombError) as exc:
            raise CameraBackendError('Camera JPEG is incomplete or unreadable. Check USB and retry.') from exc
        im = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if im is None:
            raise CameraBackendError(
                _RAW_TRANSFER_HINT + ' (downloaded data was not decodable JPEG)')

        self.capabilities['jpeg'] = True
        if preserve_original_path is not None:
            # Exact camera-produced JPEG bytes, before crop/rotate/zoom.
            _preserve_original_bytes(preserve_original_path, data)

        im = self._crop_to_aspect_ratio(im, aspect_ratio)
        if zoom and zoom[0] > 1.0:
            im = FileUtils.zoom(im, zoom)

        # Dump to file
        FileUtils.write_image(output_name, im)

        # Create small preview in a bounded 1-worker executor (non-blocking)
        self._submit_small_async(im, output_name)

    def _submit_small_async(self, image, output_name):
        from concurrent.futures import ThreadPoolExecutor
        with self._preview_lock:
            if getattr(self, '_close_requested', False) or getattr(self, '_closed', False):
                return
            executor = getattr(self, '_small_executor', None)
            if executor is None:
                executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='photobooth-thumb')
                self._small_executor = executor
            executor.submit(self._create_small_async, image, output_name)

    def _create_small_async(self, image, output_name):
        """Create small preview image asynchronously to avoid blocking capture."""
        try:
            resized_im = FileUtils.resize(image)
            FileUtils.write_image(FileUtils.get_small_path(output_name), resized_im)
        except Exception as e:
            Logger.error(f'Error creating small preview: {e}')

    def close(self):
        """Idempotent close that never releases a handle still in a native call."""
        if self._closed:
            return
        self._close_requested = True
        self._state_generation += 1
        self._preview_stop = True
        with self._preview_lock:
            executor = getattr(self, '_small_executor', None)
            self._small_executor = None
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)
        thread = self._preview_thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=self._PREVIEW_JOIN_TIMEOUT)

        native = self._instance
        if native is None:
            self._closed = True
            return
        # A native operation cannot be cancelled from Python: wait for the
        # in-flight call to finish instead of freeing the handle under it.
        acquired = self._camera_lock.acquire(timeout=self._CLOSE_WAIT_TIMEOUT)
        if not acquired:
            raise CameraReleaseError(
                'Camera is still busy in a native operation; the native handle was '
                'not released. The app needs a restart after the operation finishes.')
        try:
            self._instance = None
            self._closed = True
            try:
                native.close()
            except Exception as exc:
                raise CameraReleaseError(
                    'Gphoto2Camera: could not close the camera cleanly; a restart '
                    f'is required before opening it again: {exc}') from exc
        finally:
            self._camera_lock.release()

    def is_healthy(self):
        return (self._instance is not None
                and not self._closed
                and not self._close_requested
                and not self._preview_unhealthy)

class Picamera2Camera(CaptureDevice):
    def __init__(self, port=0):
        self._preview_lock = threading.Lock()
        self._camera_lock = threading.Lock()
        self._preview_frame = None
        self._preview_frame_id = 0
        self._preview_thread = None
        self._preview_stop = False
        self._preview_fps = 30
        self._capturing = False
        self._instance = None
        if Picamera2:
            try:
                self._instance = Picamera2(camera_num=port)
                self._preview_config = self._instance.create_preview_configuration(
                    main={'format': 'RGB888', 'size': (1280, 720)},
                    transform=Transform(hflip=1, vflip=1),
                    controls={'FrameRate': 30},
                )
                self._still_config = self._instance.create_still_configuration(main={"size": (2304, 1296), "format": "RGB888"}, buffer_count=2, controls={'FrameRate': 30})
                self._instance.configure(self._preview_config)
                self._instance.set_controls({'AfMode': controls.AfModeEnum.Continuous, 'AfSpeed': controls.AfSpeedEnum.Fast})
                self._instance.start()
            except Exception as e:
                Logger.error('Picamera2Camera: initialization failed: %s', e)
                Logger.error(traceback.format_exc())
                self.close()
        if not self._instance: raise Exception('Cannot find any Picamera2 or picamera2 is not installed.')

    def _preview_loop(self):
        """Read PiCamera frames continuously so Kivy never waits on camera I/O."""
        measured_at = time.monotonic()
        measured_frames = 0
        capture_seconds = 0.0
        while not self._preview_stop:
            loop_started_at = time.monotonic()
            try:
                if self._capturing:
                    measured_at = time.monotonic()
                    measured_frames = 0
                    capture_seconds = 0.0
                    self._sleep_to_target_fps(loop_started_at, self._preview_fps)
                    continue
                with self._camera_lock:
                    capture_started_at = time.monotonic()
                    im = self._instance.capture_array()
                    capture_seconds += time.monotonic() - capture_started_at
                with self._preview_lock:
                    self._preview_frame = im
                    self._preview_frame_id += 1
                measured_frames += 1
                elapsed = time.monotonic() - measured_at
                if elapsed >= 10:
                    Logger.info(
                        'Picamera2Camera: preview %.1f fps, capture_array %.1f ms average',
                        measured_frames / elapsed,
                        capture_seconds * 1000 / measured_frames,
                    )
                    measured_at = time.monotonic()
                    measured_frames = 0
                    capture_seconds = 0.0
                # capture_array normally blocks until the sensor frame; only sleep any remainder.
                self._sleep_to_target_fps(loop_started_at, self._preview_fps)
            except Exception as e:
                Logger.debug('Picamera2Camera preview thread: %s', e)
                self._sleep_to_target_fps(loop_started_at, self._preview_fps)

    def _start_preview_thread(self):
        if self._preview_thread is not None and self._preview_thread.is_alive():
            return
        self._preview_stop = False
        self._preview_thread = threading.Thread(target=self._preview_loop, daemon=True)
        self._preview_thread.start()

    def get_preview_fps(self):
        return self._preview_fps

    def get_preview_frame_id(self):
        with self._preview_lock:
            return self._preview_frame_id

    def get_preview(self, aspect_ratio=None, zoom=None):
        self._start_preview_thread()
        with self._preview_lock:
            im = self._preview_frame
        if im is None: return None
        im = self._crop_to_aspect_ratio(im, aspect_ratio)
        if zoom and zoom[0] > 1.0: im = FileUtils.zoom(im, zoom)
        return im

    def capture(self, output_name, aspect_ratio=None, zoom=None, flash_fn=None,
                preserve_original_path=None):
        self._capturing = True
        try:
            with self._camera_lock:
                self._instance.switch_mode(self._still_config)
                if flash_fn and not self.has_physical_flash(): flash_fn()
                im = self._instance.capture_array()
                if flash_fn and not self.has_physical_flash(): flash_fn(stop=True)
                original = im
                im = self._crop_to_aspect_ratio(im, aspect_ratio)
                self._instance.switch_mode(self._preview_config)
        finally:
            self._capturing = False
        if preserve_original_path is not None:
            # Raw sensor frame, before any crop or zoom.
            _preserve_original_image(preserve_original_path, original)
        if zoom and zoom[0] > 1.0:
            im = FileUtils.zoom(im, zoom)

        # Dump to file
        FileUtils.write_image(output_name, im)

        # Create small preview in a bounded 1-worker executor (non-blocking)
        self._submit_small_async(im, output_name)

    def _submit_small_async(self, image, output_name):
        from concurrent.futures import ThreadPoolExecutor
        with self._preview_lock:
            if getattr(self, '_preview_stop', False):
                return
            executor = getattr(self, '_small_executor', None)
            if executor is None:
                executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='photobooth-thumb')
                self._small_executor = executor
            executor.submit(self._create_small_async, image, output_name)

    def _create_small_async(self, image, output_name):
        """Create small preview image asynchronously to avoid blocking capture."""
        try:
            resized_im = FileUtils.resize(image)
            FileUtils.write_image(FileUtils.get_small_path(output_name), resized_im)
        except Exception as e:
            Logger.error(f'Error creating small preview: {e}')

    def close(self):
        self._preview_stop = True
        with self._preview_lock:
            executor = getattr(self, '_small_executor', None)
            self._small_executor = None
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)
        if self._preview_thread is not None and self._preview_thread.is_alive():
            self._preview_thread.join(timeout=1)
        if self._instance is not None:
            try:
                self._instance.stop()
            except Exception:
                pass
            try:
                self._instance.close()
            except Exception:
                pass
            self._instance = None

    def is_healthy(self):
        return self._instance is not None and bool(getattr(self._instance, 'started', True))

class CupsPrinter(PrintDevice):
    _name = None

    _IGNORED_REASONS = {'none', 'other', 'unknown', 'cups-waiting-for-job-completed'}
    _BLOCKING_REASONS = {
        'media-jam', 'media-empty', 'media-needed', 'door-open', 'cover-open',
        'offline', 'shutdown', 'paused', 'output-area-full', 'marker-supply-empty',
        'toner-empty', 'not-accepting-jobs', 'stopped', 'unavailable',
    }

    @staticmethod
    def _reasons(value):
        if not value:
            return []
        values = value if isinstance(value, (list, tuple)) else str(value).split(',')
        reasons = []
        for value in values:
            reason = str(value).strip()
            for suffix in ('-error', '-warning', '-report'):
                reason = reason.removesuffix(suffix)
            if reason:
                reasons.append(reason)
        return reasons

    @classmethod
    def _actionable_reasons(cls, value):
        return [reason for reason in cls._reasons(value) if reason not in cls._IGNORED_REASONS]

    def __init__(self, name=None):
        if cups:
            # Try to detect connected printer
            printer_found = False
            cups_conn = cups.Connection()
            if name and name.lower() == 'auto':
                printers = cups_conn.getPrinters()
                if printers:
                    printer_found = list(printers.keys())[0]
            elif name in cups_conn.getPrinters():
                printer_found = name

            # Cannot find any printer
            if printer_found:
                self._name = printer_found
                self._instance = cups_conn
                Logger.info('CupsPrinter: Connected to printer \'%s\'', printer_found)
            elif name and name.lower() == 'auto':
                Logger.warning('CupsPrinter: No printer available in CUPS auto mode (see http://localhost:631)')
            else:
                Logger.warning('CupsPrinter: No printer named \'%s\' in CUPS (see http://localhost:631)', name)
        if not self._instance: raise Exception('Cannot find any CUPS printer or cups is not installed.')
        self.cancel_stale_jobs()

    def print(self, file_path, print_params={}):
        if not self.is_available():
            raise RuntimeError(f"Printer '{self._name}' is not available")
        return self._instance.printFile(self._name, os.path.abspath(file_path), os.path.basename(file_path), print_params)

    def get_print_status(self, task_id):
        attributes = self._instance.getJobAttributes(task_id)
        status = attributes['job-state']
        reasons = self._actionable_reasons(attributes.get('job-state-reasons'))
        if status in (7, 8):
            raise PrinterStatusError(reasons)
        # CUPS completion confirms spooler hand-off; a later printer fault belongs
        # to subsequent diagnostics, not to this already completed job.
        if status == 9:
            return 'sent'
        printer_status = self.get_status()
        if not printer_status['ok'] and printer_status['reasons']:
            raise PrinterStatusError(printer_status['reasons'])
        return 'pending'

    def get_status(self):
        if self._instance is None or not self._name:
            return {'ok': False, 'state': 'unavailable', 'reasons': ['unavailable']}
        try:
            printer = self._instance.getPrinters().get(self._name)
            if not printer:
                return {'ok': False, 'state': 'unavailable', 'reasons': ['unavailable']}
            state = int(printer.get('printer-state', 5))
            reasons = self._actionable_reasons(printer.get('printer-state-reasons'))
            accepting = printer.get('printer-is-accepting-jobs') is not False
            if not accepting:
                reasons.append('not-accepting-jobs')
            if state == 5 and not reasons:
                reasons.append('stopped')
            blocking = state == 5 or not accepting or any(reason in self._BLOCKING_REASONS for reason in reasons)
            return {
                'ok': not blocking,
                'state': {3: 'idle', 4: 'printing', 5: 'stopped'}.get(state, 'unknown'),
                'reasons': list(dict.fromkeys(reasons)),
            }
        except Exception as exc:
            Logger.warning('CupsPrinter: status check failed for %s: %s', self._name, exc)
            return {'ok': False, 'state': 'unavailable', 'reasons': ['unavailable']}

    def cancel_stale_jobs(self, strict=False):
        if self._instance is None or not self._name:
            return 0
        canceled = 0
        try:
            jobs = self._instance.getJobs(which_jobs='not-completed')
            for job_id, job in jobs.items():
                if job.get('printer-uri', '').endswith('/' + self._name) or job.get('printer-name') == self._name:
                    try:
                        self._instance.cancelJob(job_id)
                        canceled += 1
                    except Exception as exc:
                        Logger.warning('CupsPrinter: could not cancel stale job %s: %s', job_id, exc)
                        if strict:
                            raise
        except Exception as exc:
            Logger.warning('CupsPrinter: stale job cleanup failed for %s: %s', self._name, exc)
            if strict:
                raise
        if canceled:
            Logger.warning('CupsPrinter: canceled stale jobs count=%s printer=%s', canceled, self._name)
        return canceled

    def is_available(self):
        return self.get_status()['ok']

class DeviceUtils:
    _preview = None
    _capture = None
    _printer = None

    def __init__(self, printer_name=None, picamera2_port=0, cv2_port=-1, zoom=None,
                 dslr_liveview_params=None, dslr_capture_params=None,
                 camera_settings=None, reclaim_ptp_daemon=False):
        self._zoom = zoom
        self._reclaim_ptp_daemon_enabled = bool(reclaim_ptp_daemon)
        self._backend = None
        self._model = None
        self._port = None
        self._camera_settings = None
        # Release accounting for callers that must not build a second camera
        # owner after a failed close (e.g. app reset/recovery paths).
        self.released = False
        self.restart_required = False
        if camera_settings is not None:
            self._camera_settings = validate_camera_settings(camera_settings)
        self._printer = self._build_printer(printer_name)
        self._select_cameras(
            picamera2_port, cv2_port, dslr_liveview_params, dslr_capture_params)

    @staticmethod
    def _build_printer(printer_name):
        if printer_name is None:
            Logger.info('DeviceUtils: printing disabled by configuration')
            return None
        try:
            return CupsPrinter(printer_name)
        except Exception as e:
            Logger.warning('DeviceUtils: printer initialization failed: %s', e)
            return None

    # --- camera selection ----------------------------------------------------

    @staticmethod
    def _has_explicit_selection(settings):
        return bool(settings.model or settings.port or settings.serial or settings.capture_only
                    or settings.opencv_index >= 0)

    @staticmethod
    def _describe_candidates(candidates):
        if not candidates:
            return 'none'
        return ', '.join(f'{model} at {port}' for model, port in candidates)

    def _select_cameras(self, picamera2_port, cv2_port, liveview, capture):
        settings = self._camera_settings
        if settings is None:
            # No camera options configured: keep the historical Linux/Pi hybrid
            # policy, but use the explicit macOS policy on Darwin.
            if _is_darwin():
                self._select_auto(CameraSettings(), liveview, capture)
            else:
                self._select_legacy(picamera2_port, cv2_port, liveview, capture)
            return

        backend = settings.backend
        if backend == 'auto':
            if not _is_darwin() and not self._has_explicit_selection(settings):
                # Unconfigured auto keeps legacy Linux/Pi hybrid operation.
                self._select_legacy(picamera2_port, cv2_port, liveview, capture)
            elif settings.model or settings.port or settings.capture_only or settings.serial:
                self._select_gphoto2(settings, liveview, capture)
            elif settings.opencv_index >= 0:
                self._select_opencv(settings.opencv_index)
            else:
                self._select_auto(settings, liveview, capture)
        elif backend == 'gphoto2':
            self._select_gphoto2(settings, liveview, capture)
        elif backend == 'opencv':
            self._select_opencv(settings.opencv_index)
        elif backend == 'picamera2':
            self._select_picamera2(picamera2_port)
        else:  # validate_camera_settings already restricts this
            raise CameraBackendError(f'Unsupported camera backend {backend!r}')

    @staticmethod
    def _gphoto_candidates():
        if gp is None:
            raise CameraBackendError(
                'gPhoto2 support is unavailable: libs.gphoto2 could not be imported.')
        if not gp.binding_available():
            raise CameraBackendError(
                f'gPhoto2 support is unavailable: {gp.dependency_error()}')
        try:
            return list(gp.cameraList().get())
        except gp.GPhoto2DependencyError as exc:
            raise CameraBackendError(f'gPhoto2 support is unavailable: {exc}') from exc
        except gp.libgphoto2error as exc:
            raise CameraBackendError(
                f'gPhoto2 camera discovery failed: {exc}. {_CAMERA_BUSY_HINT}') from exc

    def _select_gphoto2(self, settings, liveview, capture, candidates=None):
        if candidates is None:
            candidates = self._gphoto_candidates()
        model, port = settings.model, settings.port
        if model is None and port is None:
            if not candidates:
                raise CameraBackendError(
                    'No tethered gPhoto2 camera is detected. Connect the camera in PC '
                    'Remote mode over USB, or select backend opencv explicitly. '
                    f'{_CAMERA_BUSY_HINT}')
            models = {normalize_model_name(candidate_model)
                      for candidate_model, _ in candidates}
            if len(candidates) > 1 and len(models) > 1:
                raise CameraBackendError(
                    'Multiple different tethered cameras detected: '
                    f'{self._describe_candidates(candidates)}. Set [Camera] MODEL (and '
                    'PORT if the same model appears twice) so the booth never picks an '
                    'arbitrary camera. The built-in webcam is not used.')
            # libgphoto2 can expose one physical camera under several port aliases
            # (seen on macOS Sony USB: usb:000,001 and usb:001,001). Try the
            # identical-model candidates in order and use the first that actually
            # opens; distinct models still require an explicit selection.
            selection = candidates
        else:
            matches = [
                (candidate_model, candidate_port)
                for candidate_model, candidate_port in candidates
                if (model is None or camera_model_matches(model, candidate_model))
                and (port is None or candidate_port == port)
            ]
            if settings.serial:
                matches.extend((name, address) for name, address in candidates
                               if (name, address) not in matches and camera_model_matches(model, name))
            if not matches:
                # A saved USB port is only a hint: macOS can re-enumerate the same
                # camera under a new port after a replug, restart or PTP reset. Never
                # substitute a different camera or the built-in webcam, but do resolve
                # a stale port against the explicitly configured model (or the sole
                # detected camera when no model is configured).
                stale_matches = []
                if model is not None:
                    stale_matches = [
                        (candidate_model, candidate_port)
                        for candidate_model, candidate_port in candidates
                        if camera_model_matches(model, candidate_model)
                    ]
                if stale_matches:
                    Logger.warning(
                        'DeviceUtils: configured gPhoto2 PORT=%r is stale; resolving '
                        'MODEL=%r against detected candidate(s): %s',
                        port, model, self._describe_candidates(stale_matches))
                    matches = stale_matches
                else:
                    raise CameraBackendError(
                        f'No tethered camera matches MODEL={model!r} PORT={port!r}. '
                        f'Detected cameras: {self._describe_candidates(candidates)}. '
                        'Clear [Camera] PORT (recommended after replugging) or set the '
                        'current port/model; the built-in webcam is not used when a '
                        'tethered camera is selected.')
            exact = [(name, address) for name, address in matches if name == model]
            if exact and not settings.serial:
                matches = exact
            models = {normalize_model_name(candidate_model)
                      for candidate_model, _ in matches}
            if len(matches) > 1 and len(models) > 1 and not settings.serial:
                ports = ', '.join(candidate_port for _, candidate_port in matches)
                raise CameraBackendError(
                    f'Multiple cameras match MODEL={model!r}: {ports}. '
                    'Set [Camera] PORT to choose one.')
            selection = matches

        if len(selection) > 1 and not settings.serial:
            # macOS can expose one USB address through two bus aliases.
            addresses = {address.rsplit(',', 1)[-1] for _, address in selection}
            if len(addresses) > 1:
                raise CameraBackendError('Multiple cameras match. Set [Camera] PORT or SERIAL.')
        options = {}
        if settings.capture_only:
            options['capture_only'] = True
        if settings.preview_rotation:
            options['preview_rotation'] = settings.preview_rotation
        if settings.serial:
            options['serial'] = settings.serial
        failures = []
        camera = None
        chosen_model, chosen_port = selection[0]
        for candidate_model, candidate_port in selection:
            try:
                camera = Gphoto2Camera(
                    dslr_liveview_params=liveview,
                    dslr_capture_params=capture,
                    model=candidate_model,
                    port=candidate_port,
                    **options,
                )
            except CameraReleaseError:
                raise
            except Exception as exc:
                failures.append(f'{candidate_model!r} at {candidate_port!r}: {exc}')
                continue
            chosen_model, chosen_port = candidate_model, candidate_port
            if len(selection) > 1:
                Logger.info(
                    'DeviceUtils: resolved duplicate same-model gPhoto2 candidates by '
                    'opening %r at %r (tried %s)',
                    candidate_model, candidate_port,
                    ', '.join(port for _, port in selection))
            break

        claim_blocked = any(
            token in failure.lower()
            for failure in failures
            for token in ('claim', 'busy', '-53'))
        if (camera is None and claim_blocked and self._reclaim_ptp_daemon_enabled and not options
                and _is_darwin()):
            camera = self._recover_gphoto2_ptp_claim(
                model or selection[0][0], liveview, capture)
            if camera is not None:
                chosen_model = getattr(camera, 'model', None) or chosen_model
                chosen_port = getattr(camera, 'port', None) or chosen_port
                failures = []

        if camera is None:
            if len(selection) == 1:
                raise CameraBackendError(
                    f'Selected gPhoto2 camera {chosen_model!r} at {chosen_port!r} is '
                    f'unavailable: {failures[0]}. {_CAMERA_BUSY_HINT}')
            raise CameraBackendError(
                'No usable port for the selected gPhoto2 camera '
                f'{chosen_model!r}; tried {", ".join(p for _, p in selection)}. '
                f'Attempts: {"; ".join(failures)}. {_CAMERA_BUSY_HINT}')
        model, port = chosen_model, chosen_port
        self._preview = self._capture = camera
        self._backend = 'gphoto2'
        self._model = getattr(camera, 'model', None) or model
        self._port = getattr(camera, 'port', None) or port
        Logger.info('DeviceUtils: switch to gPhoto2 camera model=%r port=%r',
                    self._model, self._port)

    def _recover_gphoto2_ptp_claim(self, expected_model, liveview, capture):
        """One opt-in release followed by bounded USB rediscovery."""
        if not self._reclaim_macos_ptp_claim():
            return None
        deadline = time.monotonic() + 10.0
        attempts = 0
        while time.monotonic() < deadline:
            time.sleep(0.45)
            try:
                candidates = self._gphoto_candidates()
            except CameraBackendError:
                candidates = []
            model_matches = [
                (candidate_model, candidate_port)
                for candidate_model, candidate_port in candidates
                if camera_model_matches(expected_model, candidate_model)
            ]
            for candidate_model, candidate_port in model_matches:
                attempts += 1
                try:
                    camera = Gphoto2Camera(
                        dslr_liveview_params=liveview,
                        dslr_capture_params=capture,
                        model=candidate_model,
                        port=candidate_port,
                    )
                    Logger.warning(
                        'DeviceUtils: reconnected gPhoto2 camera %r at %r after '
                        'releasing the macOS PTP claim (attempt %s)',
                        candidate_model, candidate_port, attempts)
                    return camera
                except CameraReleaseError:
                    raise
                except Exception:
                    continue
        Logger.warning('DeviceUtils: macOS PTP claim recovery did not open %r',
                       expected_model)
        return None

    def _reclaim_macos_ptp_claim(self):
        """Release macOS's PTPCamera service so the configured camera can be opened.

        macOS ptpcamerad can hold a PC Remote Sony indefinitely after the booth quits
        or after a replug; libgphoto2 then reports "Could not claim the USB device".
        Only called for an explicit gphoto2 selection with claim/busy diagnostics.
        """
        if not _is_darwin():
            return False
        try:
            found = subprocess.run(
                ['pgrep', '-x', 'ptpcamerad'],
                capture_output=True, text=True, timeout=5)
            pids = [int(value) for value in found.stdout.split() if value.isdigit()]
        except Exception as exc:
            Logger.warning('DeviceUtils: could not inspect macOS PTP claim: %s', exc)
            return False
        killed = []
        for pid in pids:
            if pid == os.getpid():
                continue
            try:
                os.kill(pid, signal.SIGTERM)
                killed.append(pid)
            except ProcessLookupError:
                continue
            except Exception as exc:
                Logger.warning('DeviceUtils: could not release macOS PTP pid %s: %s',
                               pid, exc)
        if killed:
            Logger.warning(
                'DeviceUtils: released macOS PTP camera claim (pid %s) so the '
                'configured gPhoto2 camera can be opened', killed)
            time.sleep(0.15)
            return True
        return False

    def _select_opencv(self, opencv_index):
        index = -1 if opencv_index is None else int(opencv_index)
        try:
            camera = Cv2Camera(index)
        except CameraBackendError:
            raise
        except Exception as exc:
            raise CameraBackendError(
                f'OpenCV camera could not be opened: {exc}') from exc
        self._preview = self._capture = camera
        self._backend = 'opencv'
        self._model = None
        self._port = None
        Logger.info('DeviceUtils: switch to OpenCV camera (index=%s)', index)

    def _select_picamera2(self, picamera2_port):
        if _is_darwin():
            raise CameraBackendError(
                'The picamera2 backend is only available on Raspberry Pi Linux; use '
                'auto, gphoto2 or opencv on macOS.')
        try:
            camera = Picamera2Camera(picamera2_port)
        except Exception as exc:
            raise CameraBackendError(
                f'Picamera2 camera could not be opened: {exc}') from exc
        self._preview = self._capture = camera
        self._backend = 'picamera2'
        Logger.info('DeviceUtils: switch to Picamera2 camera')

    def _select_auto(self, settings, liveview, capture):
        """Discover a tethered camera. Video inputs require explicit selection."""
        dependency_note = None
        candidates = []
        if gp is None:
            dependency_note = 'libs.gphoto2 could not be imported'
        elif not gp.binding_available():
            dependency_note = gp.dependency_error() or 'python-gphoto2 is not installed'
        else:
            try:
                candidates = list(gp.cameraList().get())
            except gp.GPhoto2DependencyError as exc:
                dependency_note = str(exc)
            except gp.libgphoto2error as exc:
                # A present-but-failing bind must not silently switch cameras.
                raise CameraBackendError(
                    f'gPhoto2 camera discovery failed: {exc}. {_CAMERA_BUSY_HINT}') from exc

        if candidates:
            self._select_gphoto2(settings, liveview, capture, candidates=candidates)
            return

        if dependency_note is None:
            dependency_note = 'no tethered gPhoto2 camera was detected'
        raise CameraBackendError(
            f'No usable camera: {dependency_note}. Select BACKEND = opencv for a webcam or capture card.')

    @staticmethod
    def _discard(device, preview, capture):
        if device is None or device is preview or device is capture:
            return
        try:
            device.close()
        except Exception as e:
            Logger.warning('DeviceUtils: could not close unused camera cleanly: %s', e)

    def _select_legacy(self, picamera2_port, cv2_port, liveview, capture):
        try:
            pi2_camera = Picamera2Camera(picamera2_port)
        except Exception as e:
            Logger.warning('DeviceUtils: Picamera2 unavailable: %s', e)
            pi2_camera = None
        try:
            g2_camera = Gphoto2Camera(dslr_liveview_params=liveview,
                                      dslr_capture_params=capture)
        except Exception as e:
            Logger.warning('DeviceUtils: gPhoto2 unavailable: %s', e)
            g2_camera = None
        try:
            cv2_camera = Cv2Camera(cv2_port)
        except Exception as e:
            Logger.warning('DeviceUtils: OpenCV camera unavailable: %s', e)
            cv2_camera = None

        if pi2_camera and g2_camera:
            Logger.info('DeviceUtils: switch to hybrid camera (Picamera + gPhoto2)')
            self._preview = pi2_camera
            self._capture = g2_camera
        elif cv2_camera and g2_camera:
            Logger.info('DeviceUtils: switch to hybrid camera (OpenCV + gPhoto2)')
            self._preview = cv2_camera
            self._capture = g2_camera
        elif pi2_camera:
            Logger.info('DeviceUtils: switch to Picamera camera')
            self._preview = pi2_camera
            self._capture = pi2_camera
        elif g2_camera:
            Logger.info('DeviceUtils: switch to gPhoto2 camera')
            self._preview = g2_camera
            self._capture = g2_camera
        elif cv2_camera:
            Logger.info('DeviceUtils: switch to CV2 camera')
            self._preview = cv2_camera
            self._capture = cv2_camera
        else:
            Logger.info('DeviceUtils: cannot find any camera nor DSLR')
            raise CameraBackendError(
                'This app requires at least a piCamera, a DSLR or a webcam to work.')

        for candidate in (pi2_camera, g2_camera, cv2_camera):
            self._discard(candidate, self._preview, self._capture)
        self._backend = 'legacy'
        self._model = getattr(self._capture, 'model', None)
        self._port = getattr(self._capture, 'port', None)

    # --- capture device interface -------------------------------------------

    def has_physical_flash(self):
        return self._capture.has_physical_flash()

    def get_preview_fps(self):
        return self._preview.get_preview_fps()

    def get_preview_frame_id(self):
        return self._preview.get_preview_frame_id()

    def get_preview(self, aspect_ratio=None):
        return self._preview.get_preview(aspect_ratio=aspect_ratio, zoom=self._zoom)

    def capture(self, output_name, aspect_ratio=None, flash_fn=None,
                preserve_original_path=None):
        return self._capture.capture(
            output_name,
            aspect_ratio=aspect_ratio,
            zoom=self._zoom,
            flash_fn=flash_fn,
            preserve_original_path=preserve_original_path,
        )

    # --- printer interface ---------------------------------------------------

    def has_printer(self):
        if self._printer is None:
            return False
        return self._printer.is_available()

    def get_printer_status(self):
        if self._printer is None:
            return {'ok': False, 'state': 'unavailable', 'reasons': ['unavailable']}
        return self._printer.get_status()

    def get_camera_health(self):
        """Return cheap camera-only health without invoking CUPS printer IPC."""
        preview = self._preview
        capture = self._capture
        camera_names = [type(preview).__name__]
        if capture is not preview:
            camera_names.append(type(capture).__name__)
        return {
            'camera_ok': bool(preview and capture and preview.is_healthy() and capture.is_healthy()),
            'camera_name': ' + '.join(camera_names),
            'capabilities': dict(getattr(capture, 'capabilities', {})),
            'backend': getattr(self, '_backend', None),
            'model': getattr(self, '_model', None),
            'port': getattr(self, '_port', None),
        }

    def get_diagnostic_status(self):
        """Return cheap, non-invasive device health information for the kiosk UI."""
        status = self.get_camera_health()
        printer_name = getattr(self._printer, '_name', None)
        printer_status = self.get_printer_status()
        status.update({
            'printer_ok': printer_status['ok'],
            'printer_name': printer_name,
            'printer_state': printer_status['state'],
            'printer_reasons': printer_status['reasons'],
        })
        return status

    def cancel_stale_print_jobs(self, strict=False):
        if self._printer is None:
            return 0
        return self._printer.cancel_stale_jobs(strict=strict)

    def print(self, file_path, print_params={}):
        if not self._printer: raise RuntimeError('No printer configured')
        return self._printer.print(file_path, print_params)

    def get_print_status(self, task_id):
        if not self._printer: return 'done'
        return self._printer.get_print_status(task_id)

    def close(self):
        """Best-effort close of managed cameras.

        Never raises: close failures are logged and reported via ``released``
        (True only when every camera handle was released) and
        ``restart_required`` (sticky; True when a handle may still be owned by a
        native call, so a new camera must not be constructed).
        """
        released = True
        restart_required = False
        closed = []
        for device in (self._preview, self._capture):
            if device is None or any(device is done for done in closed):
                continue
            closed.append(device)
            try:
                device.close()
            except Exception as e:
                released = False
                if getattr(e, 'restart_required', False):
                    restart_required = True
                Logger.warning('DeviceUtils: could not close device cleanly: %s', e)
        self.restart_required = bool(
            getattr(self, 'restart_required', False) or restart_required)
        self.released = bool(released and not self.restart_required)
