"""Compatibility facade over the maintained ``python-gphoto2`` binding.

``libs/device_utils.py`` and the camera check tool keep using the historical
names (``cameraList``, ``camera``, ``cameraFile``, ``cameraConfig`` and
``libgphoto2error``) while native lifetime and error handling are owned by the
maintained binding. There is no ctypes/CDLL use and no camera access at import
time: the binding is imported but no device is opened until ``camera()`` is
constructed.

Returned image bytes are copied into Python-owned ``bytes`` before any native
file object is released, and paths are passed to libgphoto2 as UTF-8 strings.
"""

import os

_INSTALL_HINT = (
    'The gphoto2 Python binding (the maintained python-gphoto2 project; PyPI '
    'distribution `gphoto2`) is not installed or cannot be loaded. Install it '
    'with `.venv/bin/python -m pip install -r requirements-camera.txt` '
    '(distribution `gphoto2`, verified 2.6.4), or select the opencv backend for '
    'webcam-only operation.'
)


class libgphoto2error(RuntimeError):
    """libgphoto2 error code paired with a human readable message."""

    def __init__(self, result, message):
        self.result = result
        self.message = message
        super().__init__(f'{message} ({result})')

    def __str__(self):
        return f'{self.message} ({self.result})'


class GPhoto2DependencyError(RuntimeError):
    """The optional python-gphoto2 binding is missing or unusable."""


def _load_binding():
    try:
        import gphoto2 as binding
    except Exception as exc:  # ImportError/OSError from a broken native library
        return None, exc
    return binding, None


_binding = None
_binding_error = None
_binding_loaded = False

# Fallback values keep the constants importable without the optional binding;
# they match libgphoto2's enum values.
GP_CAPTURE_IMAGE = 0
GP_FILE_TYPE_NORMAL = 1


def _ensure_binding():
    global _binding, _binding_error, _binding_loaded, GP_CAPTURE_IMAGE, GP_FILE_TYPE_NORMAL
    if not _binding_loaded and _binding is None and _binding_error is None:
        _binding, _binding_error = _load_binding()
        _binding_loaded = True
        if _binding is not None:
            GP_CAPTURE_IMAGE = getattr(_binding, 'GP_CAPTURE_IMAGE', 0)
            GP_FILE_TYPE_NORMAL = getattr(_binding, 'GP_FILE_TYPE_NORMAL', 1)
    return _binding


def binding_available():
    return _ensure_binding() is not None


def dependency_error():
    """Human readable reason the optional binding is unavailable, else None."""
    if _ensure_binding() is not None:
        return None
    if _binding_error is not None:
        return f'{type(_binding_error).__name__}: {_binding_error}'
    return 'python-gphoto2 could not be imported'


def library_version():
    """Return the bundled libgphoto2 version string, or None when unavailable."""
    binding = _ensure_binding()
    if binding is None:
        return None
    try:
        versions = binding.gp_library_version(binding.GP_VERSION_SHORT)
    except Exception:
        return None
    if isinstance(versions, (tuple, list)):
        return str(versions[0]) if versions else None
    return str(versions)


def _require_binding():
    binding = _ensure_binding()
    if binding is None:
        raise GPhoto2DependencyError(f'{_INSTALL_HINT} ({dependency_error()})')
    return binding


def _raise_from_binding(exc):
    result = getattr(exc, 'code', -1)
    message = getattr(exc, 'string', None) or str(exc)
    raise libgphoto2error(result, message) from exc


def _call(fn, *args, **kwargs):
    """Call into the binding and translate gPhoto errors to libgphoto2error."""
    binding = _require_binding()
    try:
        return fn(*args, **kwargs)
    except binding.GPhoto2Error as exc:
        _raise_from_binding(exc)


def _optional_text(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _detected_cameras():
    return cameraList().get()


def _detected_text(detected):
    if not detected:
        return 'none'
    return ', '.join(f'{model} at {port}' for model, port in detected)


def _selection_error(message, detected, result=None):
    binding = _require_binding()
    if result is None:
        result = getattr(binding, 'GP_ERROR_MODEL_NOT_FOUND', -13)
    raise libgphoto2error(
        result,
        f'{message}. Detected cameras: {_detected_text(detected)}. '
        'Set [Camera] MODEL/PORT (PORT may stay blank for model matching), '
        'or select backend opencv explicitly.',
    )


def _resolve_selection(model, port):
    """Return (abilities, port_info) for an explicit selection, or None for auto."""
    binding = _require_binding()
    model = _optional_text(model)
    port = _optional_text(port)
    if model is None and port is None:
        # Historical no-argument behaviour: let init autodetect the first camera.
        return None

    detected = _detected_cameras()
    matches = [
        (candidate_model, candidate_port)
        for candidate_model, candidate_port in detected
        if (model is None or candidate_model == model)
        and (port is None or candidate_port == port)
    ]
    if not matches:
        _selection_error(
            f'No tethered camera matches MODEL={model!r} PORT={port!r}', detected)
    if len(matches) > 1:
        ports = ', '.join(candidate_port for _, candidate_port in matches)
        _selection_error(
            f'Multiple cameras match MODEL={model!r}; set [Camera] PORT to one of: {ports}',
            detected,
            result=getattr(binding, 'GP_ERROR_BAD_PARAMETERS', -2),
        )

    selected_model, selected_port = matches[0]
    abilities_list = binding.CameraAbilitiesList()
    _call(abilities_list.load)
    model_index = _call(abilities_list.lookup_model, selected_model)
    abilities = _call(lambda: abilities_list[model_index])
    port_info_list = binding.PortInfoList()
    _call(port_info_list.load)
    port_index = _call(port_info_list.lookup_path, selected_port)
    port_info = _call(lambda: port_info_list[port_index])
    # The SWIG CameraAbilities/GPPortInfo proxies point into memory owned by these
    # list objects. Returning the proxies alone lets the lists be garbage-collected
    # and the next native call dereferences freed memory (observed SIGSEGV with a
    # real Sony ZV-E10). The caller must keep both lists alive while using them.
    return abilities_list, abilities, port_info_list, port_info


class cameraList:
    """Discovered (model, port) pairs, as a tuple pair list."""

    def __init__(self):
        binding = _require_binding()
        try:
            self._native = binding.Camera.autodetect()
        except binding.GPhoto2Error as exc:
            _raise_from_binding(exc)

    def count(self):
        return int(_call(self._native.count))

    def get(self):
        return [
            (_call(self._native.get_name, index), _call(self._native.get_value, index))
            for index in range(self.count())
        ]


class cameraFile:
    """Python-owned wrapper around a native CameraFile.

    ``get_data(auto_clean=True)`` copies the bytes before releasing the native
    file, so callers never hold a libgphoto2-owned buffer.
    """

    def __init__(self, native=None):
        self._native = native

    def _require_native(self):
        if self._native is None:
            raise RuntimeError('camera file has already been released')
        return self._native

    def get_data(self, auto_clean=True):
        data = _call(self._require_native().get_data_and_size)
        owned = bytes(data)
        if auto_clean:
            self.release()
        return owned

    def save(self, filename):
        path = os.fspath(filename)
        if isinstance(path, bytes):
            path = path.decode('utf-8')
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        _call(self._require_native().save, path)

    def get_name(self):
        return str(_call(self._require_native().get_name))

    def release(self):
        native, self._native = self._native, None
        if native is None:
            return
        clean = getattr(native, 'clean', None)
        if clean is not None:
            try:
                clean()
            except Exception:
                pass


class cameraConfig:
    """Tree wrapper exposing the historical widget helpers."""

    def __init__(self, widget=None):
        self._widget = widget

    def _require_widget(self):
        if self._widget is None:
            raise RuntimeError('camera config is not initialized')
        return self._widget

    def _native(self):
        return self._require_widget()

    def get_path(self, path):
        widget = self._widget
        if widget is None:
            return None
        for name in str(path).strip('/').split('/'):
            if not name or name == 'main':
                continue
            try:
                widget = _call(widget.get_child_by_name, name)
            except libgphoto2error:
                return None
            if widget is None:
                return None
        return cameraConfig(widget)

    def list_paths(self, parent_path='/main'):
        widget = self._widget
        if widget is None:
            return []
        paths = []

        def walk(current, current_path):
            try:
                count = int(_call(current.count_children))
            except libgphoto2error:
                return
            for index in range(count):
                try:
                    child = _call(current.get_child, index)
                    child_name = str(_call(child.get_name))
                except libgphoto2error:
                    continue
                child_path = f'{current_path}/{child_name}'
                try:
                    child_count = int(_call(child.count_children))
                except libgphoto2error:
                    child_count = 0
                if child_count == 0:
                    paths.append(child_path)
                else:
                    walk(child, child_path)

        walk(widget, parent_path)
        return paths

    def get_name(self):
        return str(_call(self._require_widget().get_name))

    def get_label(self):
        return str(_call(self._require_widget().get_label))

    def get_info(self):
        return str(_call(self._require_widget().get_info))

    def get_type(self):
        return int(_call(self._require_widget().get_type))

    def get_value(self):
        return _call(self._require_widget().get_value)

    def set_value(self, value):
        widget = self._require_widget()
        widget_type = self.get_type()
        binding = _require_binding()
        if widget_type == getattr(binding, 'GP_WIDGET_RANGE', 3):
            value = float(value)
        elif widget_type in (
                getattr(binding, 'GP_WIDGET_TOGGLE', 5),
                getattr(binding, 'GP_WIDGET_DATE', 4)):
            value = int(value)
        else:
            value = str(value)
        _call(widget.set_value, value)

    def get_choices(self):
        widget = self._require_widget()

        def collect(current):
            return tuple(str(choice) for choice in current.get_choices())

        return _call(collect, widget)

    def is_readonly(self):
        return bool(_call(self._require_widget().get_readonly))


class camera:
    """Compatibility camera with explicit model/port selection."""

    def __init__(self, model=None, port=None):
        binding = _require_binding()
        try:
            self._native = binding.Camera()
        except binding.GPhoto2Error as exc:
            _raise_from_binding(exc)
        self._closed = False
        self._initialized = False
        # Native selection structs are owned by their ability/port-info lists; hold
        # references until the native handle is initialized/released.
        self._selection_keepalive = None
        try:
            selection = _resolve_selection(model, port)
            if selection is not None:
                abilities_list, abilities, port_info_list, port_info = selection
                self._selection_keepalive = (abilities_list, port_info_list)
                _call(self._native.set_abilities, abilities)
                _call(self._native.set_port_info, port_info)
            _call(self._native.init)
            self._initialized = True
        except BaseException:
            self._release_after_failed_init()
            raise

    def _release_after_failed_init(self):
        # Drop the native handle without pretending the camera was initialized;
        # ``exit`` gives libgphoto2 a chance to release a partially opened port.
        native, self._native = self._native, None
        self._closed = True
        if native is None:
            self._selection_keepalive = None
            return
        try:
            native.exit()
        except Exception as exc:
            from libs.device_utils import CameraReleaseError
            raise CameraReleaseError('Camera initialization cleanup failed. Restart the booth.') from exc
        finally:
            self._selection_keepalive = None

    def _require_camera(self):
        if self._closed or self._native is None:
            raise libgphoto2error(-1, 'camera is closed')
        return self._native

    @property
    def capabilities(self):
        binding = _require_binding()
        abilities = _call(self._require_camera().get_abilities)
        operations = int(abilities.operations)
        return {
            'still': bool(operations & binding.GP_OPERATION_CAPTURE_IMAGE),
            'preview': bool(operations & binding.GP_OPERATION_CAPTURE_PREVIEW),
            'config': bool(operations & binding.GP_OPERATION_CONFIG),
        }

    def summary(self):
        return str(_call(self._require_camera().get_summary))

    def get_config(self):
        return cameraConfig(_call(self._require_camera().get_config))

    def commit_config(self, config):
        widget = config._native() if isinstance(config, cameraConfig) else config
        _call(self._require_camera().set_config, widget)

    def capture_image(self, destpath=None):
        native = self._require_camera()
        file_path = _call(native.capture, GP_CAPTURE_IMAGE)
        native_file = _call(
            native.file_get, file_path.folder, file_path.name, GP_FILE_TYPE_NORMAL)
        captured = cameraFile(native_file)
        if destpath is None:
            return captured
        try:
            captured.save(destpath)
        finally:
            captured.release()
        return None

    def capture_preview(self, destpath=None):
        native = self._require_camera()
        captured = cameraFile(_call(native.capture_preview))
        if destpath is None:
            return captured
        try:
            captured.save(destpath)
        finally:
            captured.release()
        return None

    def trigger_capture(self):
        _call(self._require_camera().trigger_capture)

    def close(self):
        if self._closed:
            return
        self._closed = True
        native, self._native = self._native, None
        if native is None or not self._initialized:
            self._selection_keepalive = None
            return
        try:
            _call(native.exit)
        finally:
            self._initialized = False
            self._selection_keepalive = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass
