import cv2
import numpy as np
import pytest

from libs.qr_utils import build_qr_png


def _decode(png_bytes):
    image = cv2.imdecode(np.frombuffer(png_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert image is not None
    detector = cv2.QRCodeDetector()
    data, points, _ = detector.detectAndDecode(image)
    return data, points


def test_qr_png_decodes_to_exact_session_url():
    payload = 'http://192.168.1.25:5050/s/AbC123xyz_-sessionToken'
    data, points = _decode(build_qr_png(payload))
    assert data == payload
    assert points is not None


def test_qr_png_decodes_public_https_url():
    payload = 'https://booth.example.com/s/0123456789abcdef0123456789abcdef'
    data, _ = _decode(build_qr_png(payload))
    assert data == payload


def test_empty_payload_is_rejected():
    with pytest.raises(ValueError):
        build_qr_png('')
