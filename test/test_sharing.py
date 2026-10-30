"""Behavioural tests for libs/sharing.py (LAN / public share URL resolution).

No external network is contacted: the routed-address probe is exercised with a
fake socket and every detection seam is monkeypatched.
"""
import pytest

from libs import sharing


class FakeSocket:
    """Fake UDP socket for the routed-address probe; fails if a packet is sent."""

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.connected = None
        self.closed = False

    def connect(self, address):
        self.connected = address

    def getsockname(self):
        return ('192.168.1.25', 54321)

    def send(self, *args, **kwargs):
        raise AssertionError('routed-address probe must not send packets')

    sendto = send
    sendall = send

    def close(self):
        self.closed = True


def _lan_ip(monkeypatch, ip):
    monkeypatch.setattr(sharing, '_detect_lan_ip', lambda: ip)


def _no_detection(monkeypatch):
    def boom():
        raise AssertionError('LAN detection must not run for this case')

    monkeypatch.setattr(sharing, '_detect_lan_ip', boom)


# ---------------------------------------------------------------------------
# build_lan_share_url
# ---------------------------------------------------------------------------

def test_build_lan_share_url_uses_routed_ip_and_configured_port(monkeypatch):
    _lan_ip(monkeypatch, '192.168.1.25')
    assert sharing.build_lan_share_url(5050) == 'http://192.168.1.25:5050'


def test_build_lan_share_url_has_no_trailing_slash(monkeypatch):
    _lan_ip(monkeypatch, '192.168.1.25')
    assert not sharing.build_lan_share_url(5050).endswith('/')


def test_build_lan_share_url_returns_none_without_usable_lan_route(monkeypatch):
    _lan_ip(monkeypatch, None)
    assert sharing.build_lan_share_url(5000) is None


def test_build_lan_share_url_configured_base_url_wins(monkeypatch):
    _no_detection(monkeypatch)
    assert sharing.build_lan_share_url(
        5000, 'https://photos.example.com/booth/'
    ) == 'https://photos.example.com/booth'


def test_build_lan_share_url_empty_base_url_falls_back_to_lan(monkeypatch):
    _lan_ip(monkeypatch, '192.168.1.25')
    assert sharing.build_lan_share_url(5000, '') == 'http://192.168.1.25:5000'


def test_build_lan_share_url_rejects_configured_base_url_with_credentials(monkeypatch):
    _no_detection(monkeypatch)
    with pytest.raises(ValueError):
        sharing.build_lan_share_url(5000, 'https://user:secret@photos.example.com')


@pytest.mark.parametrize('port', [0, 65536, -1, '5000', None, True, 5000.5])
def test_build_lan_share_url_rejects_invalid_port(monkeypatch, port):
    _lan_ip(monkeypatch, '192.168.1.25')
    with pytest.raises(ValueError):
        sharing.build_lan_share_url(port)


def test_lan_url_reflects_address_change_without_stale_cache(monkeypatch):
    """A changed LAN address must not be served from a stale cached payload."""
    addresses = iter(['192.168.1.25', '192.168.1.99'])
    monkeypatch.setattr(sharing, '_detect_lan_ip', lambda: next(addresses))

    assert sharing.build_lan_share_url(5050) == 'http://192.168.1.25:5050'
    assert sharing.build_lan_share_url(5050) == 'http://192.168.1.99:5050'


# ---------------------------------------------------------------------------
# resolve_share_base
# ---------------------------------------------------------------------------

def test_resolve_share_base_auto_uses_lan_on_darwin(monkeypatch):
    monkeypatch.setattr(sharing, '_is_darwin', lambda: True)
    _lan_ip(monkeypatch, '192.168.1.25')
    assert sharing.resolve_share_base(5000, 'auto', None) == 'http://192.168.1.25:5000'


def test_resolve_share_base_auto_keeps_legacy_pi_hotspot_on_linux(monkeypatch):
    monkeypatch.setattr(sharing, '_is_darwin', lambda: False)
    _no_detection(monkeypatch)
    assert sharing.resolve_share_base(5000, 'auto', None) == 'http://192.168.4.1:5000'


def test_resolve_share_base_explicit_lan_without_route_returns_none(monkeypatch):
    monkeypatch.setattr(sharing, '_is_darwin', lambda: True)
    _lan_ip(monkeypatch, None)
    assert sharing.resolve_share_base(5000, 'lan', None) is None


def test_resolve_share_base_explicit_hotspot_uses_configured_port(monkeypatch):
    _no_detection(monkeypatch)
    assert sharing.resolve_share_base(5050, 'hotspot', None) == 'http://192.168.4.1:5050'


@pytest.mark.parametrize('mode', ['auto', 'lan', 'hotspot'])
def test_configured_public_base_url_wins_in_every_mode(monkeypatch, mode):
    monkeypatch.setattr(sharing, '_is_darwin', lambda: True)
    _no_detection(monkeypatch)

    base = sharing.resolve_share_base(5000, mode, 'https://photos.example.com/booth/')

    assert base == 'https://photos.example.com/booth'
    assert sharing.classify_share_url(base) == 'public'


def test_resolve_share_base_rejects_invalid_configured_base_url():
    with pytest.raises(ValueError):
        sharing.resolve_share_base(5000, 'lan', 'ftp://photos.example.com')


def test_resolve_share_base_rejects_unknown_mode(monkeypatch):
    _no_detection(monkeypatch)
    with pytest.raises(ValueError):
        sharing.resolve_share_base(5000, 'carrier-pigeon', None)


# ---------------------------------------------------------------------------
# Legacy Pi hotspot behaviour
# ---------------------------------------------------------------------------

def test_hotspot_wifi_payload_is_unchanged_legacy_pi_payload():
    assert sharing.hotspot_wifi_payload() == 'WIFI:T:nopass;S:PhotoBooth;P:;H:false;;'


def test_hotspot_wifi_payload_escapes_special_characters():
    payload = sharing.hotspot_wifi_payload(name='Booth;2')
    assert payload == 'WIFI:T:nopass;S:Booth\\;2;P:;H:false;;'


def test_hotspot_base_is_classified_local():
    assert sharing.classify_share_url(sharing.resolve_share_base(5000, 'hotspot', None)) == 'local'


# ---------------------------------------------------------------------------
# validate_base_url
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ('value', 'expected'),
    [
        ('https://photos.example.com', 'https://photos.example.com'),
        ('http://192.168.1.50:5050/booth/', 'http://192.168.1.50:5050/booth'),
        ('HTTPS://Photos.Example.com', 'https://Photos.Example.com'),
        (None, None),
        ('', None),
        ('   ', None),
    ],
)
def test_validate_base_url_accepts_absolute_http_urls(value, expected):
    assert sharing.validate_base_url(value) == expected


@pytest.mark.parametrize(
    'value',
    [
        'photos.example.com',
        'ftp://photos.example.com',
        'file:///tmp/booth',
        'https://user:secret@photos.example.com',
        'https://user@photos.example.com',
        'https://photos.example.com/?token=abc',
        'https://photos.example.com/#fragment',
        'https://',
        'http://photos.example.com:99999',
        'https://photos.example.com/booth page',
        123,
    ],
)
def test_validate_base_url_rejects_invalid_values(value):
    with pytest.raises(ValueError):
        sharing.validate_base_url(value)


# ---------------------------------------------------------------------------
# classify_share_url
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ('url', 'expected'),
    [
        ('http://192.168.1.25:5050', 'local'),
        ('http://10.0.0.5:5000', 'local'),
        ('http://172.16.4.2:5000', 'local'),
        ('http://127.0.0.1:5000', 'local'),
        ('http://169.254.10.10:5000', 'local'),
        ('http://192.168.4.1:5000', 'local'),
        ('http://localhost:5000', 'local'),
        ('http://booth.local:5000', 'local'),
        ('http://[fd00::1]:5000', 'local'),
        ('https://photos.example.com/booth', 'public'),
        ('https://booth.example.org', 'public'),
    ],
)
def test_classify_share_url_labels_local_and_public_honestly(url, expected):
    assert sharing.classify_share_url(url) == expected


@pytest.mark.parametrize('url', [None, '', '   ', sharing.UNCONFIGURED])
def test_classify_share_url_returns_unconfigured_for_missing_values(url):
    assert sharing.classify_share_url(url) == 'unconfigured'


@pytest.mark.parametrize('url', ['not a url', 'ftp://photos.example.com', 'https://'])
def test_classify_share_url_rejects_malformed_values(url):
    with pytest.raises(ValueError):
        sharing.classify_share_url(url)


# ---------------------------------------------------------------------------
# session_share_url
# ---------------------------------------------------------------------------

def test_session_share_url_builds_token_path():
    token = 'a' * 24
    assert sharing.session_share_url('https://photos.example.com/booth', token) == (
        'https://photos.example.com/booth/s/' + token
    )


def test_session_share_url_tolerates_trailing_slash_on_base():
    token = 'a' * 24
    assert sharing.session_share_url('https://photos.example.com/', token) == (
        'https://photos.example.com/s/' + token
    )


@pytest.mark.parametrize(
    'token',
    ['', 'short', 'x' * 65, 'a' * 20 + '/b', 'a' * 20 + ' b', '../' + 'a' * 20, None],
)
def test_session_share_url_rejects_invalid_tokens(token):
    with pytest.raises(ValueError):
        sharing.session_share_url('https://photos.example.com', token)


@pytest.mark.parametrize('base', [None, '', 'not-a-url', 'https://user:pass@host'])
def test_session_share_url_rejects_invalid_base(base):
    with pytest.raises(ValueError):
        sharing.session_share_url(base, 'a' * 24)


# ---------------------------------------------------------------------------
# LAN detection internals (routed route first, psutil fallback, no ambiguity)
# ---------------------------------------------------------------------------

def test_routed_probe_uses_numeric_udp_connect_without_sending(monkeypatch):
    fake = FakeSocket()
    monkeypatch.setattr(sharing.socket, 'socket', lambda *args, **kwargs: fake)

    assert sharing._routed_lan_ip() == '192.168.1.25'
    assert fake.connected == ('192.0.2.1', 9)
    assert fake.closed is True


def test_routed_probe_returns_none_when_no_route_exists(monkeypatch):
    class FailingSocket(FakeSocket):
        def connect(self, address):
            raise OSError('network is unreachable')

    monkeypatch.setattr(sharing.socket, 'socket', lambda *args, **kwargs: FailingSocket())
    assert sharing._routed_lan_ip() is None


@pytest.mark.parametrize(
    ('ip', 'usable'),
    [
        ('192.168.1.25', True),
        ('10.0.0.5', True),
        ('172.16.4.2', True),
        ('127.0.0.1', False),
        ('169.254.10.10', False),
        ('0.0.0.0', False),
        ('not-an-ip', False),
        ('::1', False),
    ],
)
def test_is_usable_lan_ip_excludes_loopback_and_link_local(ip, usable):
    assert sharing._is_usable_lan_ip(ip) is usable


def test_detect_prefers_routed_physical_interface(monkeypatch):
    monkeypatch.setattr(sharing, '_routed_lan_ip', lambda: '192.168.1.25')
    monkeypatch.setattr(sharing, '_interface_for_ip', lambda ip: 'en0')
    monkeypatch.setattr(sharing, '_psutil_lan_addresses', lambda: [('10.8.0.5', 'utun3')])

    assert sharing._detect_lan_ip() == '192.168.1.25'


def test_detect_accepts_routed_address_when_psutil_cannot_map_interface(monkeypatch):
    monkeypatch.setattr(sharing, '_routed_lan_ip', lambda: '192.168.1.25')
    monkeypatch.setattr(sharing, '_interface_for_ip', lambda ip: None)
    monkeypatch.setattr(sharing, '_psutil_lan_addresses', lambda: [])

    assert sharing._detect_lan_ip() == '192.168.1.25'


def test_detect_ignores_loopback_and_link_local_routed_addresses(monkeypatch):
    monkeypatch.setattr(sharing, '_routed_lan_ip', lambda: '127.0.0.1')
    monkeypatch.setattr(sharing, '_interface_for_ip', lambda ip: 'lo0')
    monkeypatch.setattr(
        sharing,
        '_psutil_lan_addresses',
        lambda: [('127.0.0.1', 'lo0'), ('169.254.10.10', 'en0')],
    )

    assert sharing._detect_lan_ip() is None


def test_detect_skips_vpn_route_and_uses_single_physical_lan_address(monkeypatch):
    monkeypatch.setattr(sharing, '_routed_lan_ip', lambda: '10.8.0.5')
    monkeypatch.setattr(sharing, '_interface_for_ip', lambda ip: 'utun3')
    monkeypatch.setattr(
        sharing,
        '_psutil_lan_addresses',
        lambda: [('10.8.0.5', 'utun3'), ('192.168.1.25', 'en0')],
    )

    assert sharing._detect_lan_ip() == '192.168.1.25'


def test_detect_returns_none_for_vpn_only_route(monkeypatch):
    monkeypatch.setattr(sharing, '_routed_lan_ip', lambda: '10.8.0.5')
    monkeypatch.setattr(sharing, '_interface_for_ip', lambda ip: 'utun3')
    monkeypatch.setattr(sharing, '_psutil_lan_addresses', lambda: [('10.8.0.5', 'utun3')])

    assert sharing._detect_lan_ip() is None


def test_detect_falls_back_to_single_psutil_lan_address(monkeypatch):
    monkeypatch.setattr(sharing, '_routed_lan_ip', lambda: None)
    monkeypatch.setattr(sharing, '_psutil_lan_addresses', lambda: [('192.168.1.25', 'en0')])

    assert sharing._detect_lan_ip() == '192.168.1.25'


def test_detect_returns_none_when_lan_interfaces_are_ambiguous(monkeypatch):
    monkeypatch.setattr(sharing, '_routed_lan_ip', lambda: None)
    monkeypatch.setattr(
        sharing,
        '_psutil_lan_addresses',
        lambda: [('192.168.1.25', 'en0'), ('10.0.0.7', 'en1')],
    )

    assert sharing._detect_lan_ip() is None


def test_detect_returns_none_without_route_or_psutil_candidates(monkeypatch):
    monkeypatch.setattr(sharing, '_routed_lan_ip', lambda: None)
    monkeypatch.setattr(sharing, '_psutil_lan_addresses', lambda: [])

    assert sharing._detect_lan_ip() is None


def test_vpn_interface_detection_is_not_hardcoded_to_one_name():
    assert sharing._is_vpn_interface('utun3') is True
    assert sharing._is_vpn_interface('ipsec0') is True
    assert sharing._is_vpn_interface('ppp0') is True
    assert sharing._is_vpn_interface('en0') is False
    assert sharing._is_vpn_interface('en7') is False
