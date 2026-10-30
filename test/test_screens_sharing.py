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


# --- Real sharing-module integration ----------------------------------------

from libs.sharing import classify_share_url, resolve_share_base, session_share_url


def test_configured_public_base_url_is_classified_public():
    base = resolve_share_base(5000, 'auto', 'https://booth.example.com/')
    assert base == 'https://booth.example.com'
    assert classify_share_url(base) == 'public'
    assert session_share_url(base, 'AbC123xyz_-sessionToken') == (
        'https://booth.example.com/s/AbC123xyz_-sessionToken'
    )


def test_hotspot_mode_keeps_legacy_pi_base():
    assert resolve_share_base(5000, 'hotspot', None) == 'http://192.168.4.1:5000'


def test_unconfigured_lan_resolution_is_none_or_valid_local_url():
    base = resolve_share_base(5050, 'lan', None)
    if base is not None:
        assert base.startswith('http://')
        assert classify_share_url(base) == 'local'
    else:
        assert classify_share_url(None) == 'unconfigured'


def test_credentials_in_base_url_are_rejected():
    from libs.sharing import validate_base_url
    with pytest.raises(ValueError):
        validate_base_url('https://user:pass@booth.example.com')
