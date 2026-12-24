"""Explicit camera selection settings shared by the app and the camera check tool.

The module is stdlib-only so configuration parsing never imports a camera
binding. Backends are selected explicitly because on macOS a missing selected
camera must raise an actionable error instead of silently using the built-in
webcam.
"""

from dataclasses import dataclass

BACKENDS = ('auto', 'gphoto2', 'opencv', 'picamera2')


class CameraBackendError(RuntimeError):
    """Raised when the configured camera backend cannot be used."""


@dataclass(frozen=True)
class CameraSettings:
    backend: str = 'auto'
    model: str | None = None
    port: str | None = None
    opencv_index: int = -1
    capture_only: bool = False
    preview_rotation: int = 0
    serial: str | None = None


_PORT_PLACEHOLDERS = frozenset({'0', 'auto', 'none', 'default', 'null'})


def _optional_text(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _optional_port(value):
    """USB port or None; placeholder values such as 0 never act as a real port."""
    text = _optional_text(value)
    if text is not None and text.lower() in _PORT_PLACEHOLDERS:
        return None
    return text


def validate_camera_settings(settings, available_backends=BACKENDS):
    """Return a normalized frozen CameraSettings or raise CameraBackendError.

    ``available_backends`` lets callers restrict selection to backends that can
    actually be imported on this machine (e.g. picamera2 is Pi-only).
    """
    if settings is None:
        settings = CameraSettings()
    if not isinstance(settings, CameraSettings):
        raise CameraBackendError(f'Expected CameraSettings, got {type(settings).__name__}')

    backend = str(settings.backend or 'auto').strip().lower()
    if backend not in BACKENDS:
        raise CameraBackendError(
            f"Unknown camera backend {backend!r}; expected one of {', '.join(BACKENDS)}"
        )
    if backend not in tuple(available_backends):
        raise CameraBackendError(
            f"Camera backend {backend!r} is not available on this system; "
            f"expected one of {', '.join(available_backends)}"
        )

    try:
        opencv_index = int(settings.opencv_index)
    except (TypeError, ValueError) as exc:
        raise CameraBackendError('OPENCV_INDEX must be an integer (-1 for automatic)') from exc
    if opencv_index < -1:
        raise CameraBackendError('OPENCV_INDEX must be -1 or greater')

    if settings.preview_rotation not in (0, 90, 180, 270):
        raise CameraBackendError('PREVIEW_ROTATION must be 0, 90, 180 or 270')
    if settings.capture_only and backend not in ('auto', 'gphoto2'):
        raise CameraBackendError('CAPTURE_ONLY requires a tethered camera')
    return CameraSettings(
        backend=backend,
        capture_only=settings.capture_only,
        preview_rotation=settings.preview_rotation,
        serial=_optional_text(settings.serial),
        model=_optional_text(settings.model),
        port=_optional_port(settings.port),
        opencv_index=opencv_index,
    )
