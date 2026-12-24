"""Camera readiness check for the Mac booth.

Lists dependencies and detected cameras without releasing the shutter. With
``--capture-output`` it takes exactly one still to the given new path and always
releases the camera. It uses the same adapter and selection policy as the app.
"""

import argparse
import os
import sys
from pathlib import Path

# The camera stack imports Kivy's logger; keep this CLI quiet and unparsed.
os.environ.setdefault('KIVY_NO_ARGS', '1')
os.environ.setdefault('KIVY_NO_CONSOLELOG', '1')
os.environ.setdefault('KIVY_NO_FILELOG', '1')

# Importing the camera stack lets Kivy replace sys.stderr with its logger
# stream, which would swallow operator-facing errors. Keep the original.
_ERROR_STREAM = getattr(sys, '__stderr__', sys.stderr)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import libs.gphoto2 as gphoto2_adapter
from libs.camera_settings import (
    CameraBackendError,
    CameraSettings,
    validate_camera_settings,
)
from libs.device_utils import Cv2Camera, DeviceUtils

_SETUP_HINT = (
    'Sony ZV-E10: set Smartphone Connection Off, PC Remote On, PC Remote '
    'connection method USB; use a data-capable cable; set Image Quality / File '
    'Format to JPEG (or JPEG+RAW with JPEG transfer); close Sony Imaging Edge, '
    'Photos and other applications that hold the camera. USB Streaming (UVC) is '
    'a separate 720p webcam mode, not tethered still capture.'
)
_DEPENDENCY_HINT = (
    'Install the gphoto2 binding for tethering with '
    '`.venv/bin/python -m pip install -r requirements-camera.txt`, or use '
    '--backend opencv for a webcam/video-input check.'
)


def build_parser():
    parser = argparse.ArgumentParser(
        description='Check InfiBooth camera readiness without releasing the shutter.')
    parser.add_argument('--backend', choices=('auto', 'gphoto2', 'opencv', 'picamera2'),
                        default='auto')
    parser.add_argument('--model', default=None,
                        help='libgphoto2 model, e.g. "Sony ZV-E10 (Control)"')
    parser.add_argument('--port', default=None, help='libgphoto2 USB port (optional)')
    parser.add_argument('--index', type=int, default=None,
                        help='OpenCV/AVFoundation device index (-1 = automatic)')
    parser.add_argument('--capture-only', action='store_true', help='Allow stills without live preview')
    parser.add_argument('--serial', help='Match the camera serial number when reported')
    parser.add_argument('--capture-output', default=None,
                        help='New file path for exactly one still; never overwrites')
    return parser


def gphoto_report():
    info = {
        'binding_available': gphoto2_adapter.binding_available(),
        'libgphoto2': gphoto2_adapter.library_version(),
        'dependency_error': gphoto2_adapter.dependency_error(),
        'cameras': [],
    }
    if not info['binding_available']:
        return info
    try:
        info['cameras'] = [
            {'model': model, 'port': port}
            for model, port in gphoto2_adapter.cameraList().get()
        ]
    except gphoto2_adapter.GPhoto2DependencyError as exc:
        info['binding_available'] = False
        info['dependency_error'] = str(exc)
    except gphoto2_adapter.libgphoto2error as exc:
        info['discovery_error'] = str(exc)
    return info


def check_opencv(settings):
    camera = Cv2Camera(settings.opencv_index)
    try:
        return {
            'index': settings.opencv_index,
            'frame_size': camera.get_negotiated_frame_size(),
            'fps': camera.get_negotiated_fps(),
        }
    finally:
        camera.close()


def capture_once(settings, output_path):
    output = Path(output_path)
    devices = DeviceUtils(printer_name=None, camera_settings=settings)
    try:
        devices.capture(str(output))
        diagnostics = devices.get_diagnostic_status()
    finally:
        devices.close()
    if not output.is_file():
        raise RuntimeError(f'Capture did not write {output}')
    return {
        'output': str(output),
        'bytes': output.stat().st_size,
        'diagnostics': diagnostics,
    }


def _print_report(report):
    print('Camera check')
    print(f"requested backend: {report['backend']}")
    if report.get('model'):
        print(f"requested model: {report['model']}")
    if report.get('port'):
        print(f"requested port: {report['port']}")
    if report.get('opencv_index') is not None:
        print(f"opencv index: {report['opencv_index']}")

    info = report.get('gphoto2')
    if info is not None:
        state = 'available' if info['binding_available'] else 'unavailable'
        print(f'python-gphoto2: {state}')
        if info.get('libgphoto2'):
            print(f"libgphoto2: {info['libgphoto2']}")
        if info.get('dependency_error'):
            print(f"dependency error: {info['dependency_error']}")
            print(f'hint: {_DEPENDENCY_HINT}')
        if info['binding_available']:
            cameras = info.get('cameras') or []
            if cameras:
                for camera in cameras:
                    print(f"camera: {camera['model']} at {camera['port']}")
            else:
                print('camera: none detected')
        if info.get('discovery_error'):
            print(f"discovery error: {info['discovery_error']}")
        print(f'hint: {_SETUP_HINT}')

    opencv_info = report.get('opencv')
    if opencv_info is not None:
        width, height = opencv_info['frame_size']
        print(f"opencv camera: index {opencv_info['index']} "
              f"negotiated {width}x{height} @ {opencv_info['fps']:.0f} fps")
    if report.get('opencv_error'):
        print(f"opencv error: {report['opencv_error']}")
    if report.get('note'):
        print(f"note: {report['note']}")

    capture = report.get('capture')
    if capture is not None:
        print(f"captured: {capture['output']} ({capture['bytes']} bytes)")
        diagnostics = capture.get('diagnostics') or {}
        if diagnostics.get('backend'):
            print(f"selected backend: {diagnostics['backend']}")
        if diagnostics.get('model'):
            print(f"selected model: {diagnostics['model']}")
        if diagnostics.get('port'):
            print(f"selected port: {diagnostics['port']}")
    if report.get('capture_error'):
        print(f"capture error: {report['capture_error']}")


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        settings = validate_camera_settings(CameraSettings(
            backend=args.backend,
            model=args.model,
            port=args.port,
            capture_only=args.capture_only,
            serial=args.serial,
            opencv_index=args.index if args.index is not None else -1,
        ))
    except CameraBackendError as exc:
        print(f'error: {exc}', file=_ERROR_STREAM)
        return 2

    report = {
        'backend': settings.backend,
        'model': settings.model,
        'port': settings.port,
        'opencv_index': settings.opencv_index,
    }
    hard_error = False

    if settings.backend in ('auto', 'gphoto2'):
        info = gphoto_report()
        report['gphoto2'] = info
        if settings.backend == 'gphoto2' and not info['binding_available']:
            hard_error = True
        if info.get('discovery_error'):
            hard_error = True

    if settings.backend == 'opencv' and args.capture_output is None:
        # Only probe the video input when the run does not already capture.
        try:
            report['opencv'] = check_opencv(settings)
        except CameraBackendError as exc:
            report['opencv_error'] = str(exc)
            hard_error = True

    if settings.backend == 'picamera2' and sys.platform == 'darwin':
        report['note'] = (
            'picamera2 is only available on Raspberry Pi Linux; use --backend '
            'auto, gphoto2 or opencv on macOS.')
        hard_error = True

    if args.capture_output is not None:
        output = Path(args.capture_output)
        if output.exists():
            print(f'error: refusing to overwrite existing file: {output}', file=_ERROR_STREAM)
            _print_report(report)
            return 3
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            report['capture'] = capture_once(settings, output)
        except CameraBackendError as exc:
            report['capture_error'] = str(exc)
            hard_error = True
        except Exception as exc:  # tool boundary: report, never traceback for operators
            report['capture_error'] = f'{type(exc).__name__}: {exc}'
            hard_error = True
        if report.get('capture_error'):
            print(f"error: {report['capture_error']}", file=_ERROR_STREAM)

    _print_report(report)
    return 1 if hard_error else 0


if __name__ == '__main__':
    sys.exit(main())
