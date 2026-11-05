"""LAN / public share URL resolution for the PhotoBooth web gallery.

The module is pure and side-effect free at import time. It never performs an
external HTTP lookup or DNS query: the LAN address is discovered from the
routed UDP socket (``connect`` only selects a route and sends no packet) with a
``psutil`` interface fallback. Ambiguous or absent routes return ``None`` so the
UI can honestly show "sharing unavailable" instead of a wrong address.

A configured absolute ``http(s)`` base URL always wins; it is used for
off-venue public links and is validated (no credentials, no query/fragment).
"""

from __future__ import annotations

import ipaddress
import re
import socket
import sys
from urllib.parse import urlsplit, urlunsplit

UNCONFIGURED = 'unconfigured'

SHARING_MODES = ('auto', 'lan', 'hotspot')

# Legacy Raspberry Pi hotspot address; retained for Linux/Pi hotspot mode only.
HOTSPOT_BASE_URL = 'http://192.168.4.1'
HOTSPOT_SSID = 'PhotoBooth'

# TEST-NET-1 address. A UDP ``connect`` only performs a route lookup; no packet
# is sent and no DNS/external service is contacted.
_ROUTED_PROBE_TARGET = ('192.0.2.1', 9)

# Interfaces that are tunnels/VPNs: a routed address on one of these is not a
# same-LAN address and must not be advertised as a guest share URL.
_VPN_INTERFACE_PREFIXES = (
    'utun',
    'ipsec',
    'ppp',
    'tun',
    'tap',
    'wg',
    'gpd',
    'nordlynx',
    'tailscale',
    'zt',
)

_TOKEN_PATTERN = re.compile(r'^[A-Za-z0-9_-]{16,64}$')


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def _validate_port(port: int) -> int:
    if isinstance(port, bool) or not isinstance(port, int):
        raise ValueError(f'web port must be an integer, got {port!r}')
    if not 1 <= port <= 65535:
        raise ValueError(f'web port must be in 1..65535, got {port!r}')
    return port


def validate_base_url(value: str | None) -> str | None:
    """Validate an absolute http(s) base URL.

    Returns the normalized URL without a trailing slash, or ``None`` when the
    value is unset. Raises ``ValueError`` for anything else. Credentials,
    queries and fragments are rejected because guest links are appended to the
    base path.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError('base URL must be a string or None')
    raw = value.strip()
    if not raw:
        return None
    if any(character.isspace() or ord(character) < 32 for character in raw):
        raise ValueError('base URL must not contain whitespace or control characters')

    try:
        parts = urlsplit(raw)
    except ValueError as exc:
        raise ValueError(f'invalid base URL: {exc}') from exc

    scheme = parts.scheme.lower()
    if scheme not in ('http', 'https'):
        raise ValueError('base URL must be an absolute http(s) URL')
    if not parts.netloc or not parts.hostname:
        raise ValueError('base URL must include a host')
    if parts.username is not None or parts.password is not None:
        raise ValueError('base URL must not contain credentials')
    if parts.query or parts.fragment:
        raise ValueError('base URL must not contain a query or fragment')
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError(f'invalid base URL port: {exc}') from exc
    if port is not None and not 1 <= port <= 65535:
        raise ValueError('base URL port must be in 1..65535')

    path = parts.path.rstrip('/')
    return urlunsplit((scheme, parts.netloc, path, '', ''))


def _validate_token(token: str) -> str:
    if not isinstance(token, str) or not _TOKEN_PATTERN.fullmatch(token):
        raise ValueError('invalid guest token')
    return token


# ---------------------------------------------------------------------------
# Platform / LAN detection
# ---------------------------------------------------------------------------

def _is_darwin() -> bool:
    return sys.platform == 'darwin'


def _is_vpn_interface(name: str | None) -> bool:
    if not name:
        return False
    normalized = str(name).strip().lower()
    return normalized.startswith(_VPN_INTERFACE_PREFIXES)


def _is_usable_lan_ip(value: str | None) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if address.version != 4:
        return False
    return not (
        address.is_loopback
        or address.is_link_local
        or address.is_unspecified
        or address.is_multicast
    )


def _routed_lan_ip() -> str | None:
    """Return the source address the OS would route through (no packet sent)."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(_ROUTED_PROBE_TARGET)
        address = probe.getsockname()[0]
    except OSError:
        return None
    finally:
        probe.close()
    return address if _is_usable_lan_ip(address) else None


def _psutil_lan_addresses() -> list[tuple[str, str]]:
    """Return ``(ip, interface)`` pairs for IPv4 interfaces, if psutil exists."""
    try:
        import psutil
    except ImportError:
        return []
    try:
        addresses = []
        for interface, entries in psutil.net_if_addrs().items():
            for entry in entries:
                if getattr(entry, 'family', None) == socket.AF_INET:
                    addresses.append((entry.address, interface))
        return addresses
    except Exception:
        return []


def _interface_for_ip(ip: str) -> str | None:
    try:
        import psutil
    except ImportError:
        return None
    try:
        for interface, entries in psutil.net_if_addrs().items():
            for entry in entries:
                if getattr(entry, 'family', None) == socket.AF_INET and entry.address == ip:
                    return interface
    except Exception:
        return None
    return None


def _detect_lan_ip() -> str | None:
    """Resolve one unambiguous non-loopback LAN IPv4 address, else ``None``."""
    routed = _routed_lan_ip()
    if routed and _is_usable_lan_ip(routed):
        interface = _interface_for_ip(routed)
        if interface is None or not _is_vpn_interface(interface):
            return routed

    candidates: list[str] = []
    for address, interface in _psutil_lan_addresses():
        if not _is_usable_lan_ip(address) or _is_vpn_interface(interface):
            continue
        if address not in candidates:
            candidates.append(address)

    if len(candidates) == 1:
        return candidates[0]
    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def build_lan_share_url(port: int, base_url: str | None = None) -> str | None:
    """Build the guest share base URL.

    A configured ``base_url`` wins after validation. Otherwise the routed LAN
    IPv4 address is used as ``http://<ip>:<port>``; ``None`` means sharing is
    unavailable (no usable/ambiguous route).
    """
    port = _validate_port(port)
    configured = validate_base_url(base_url)
    if configured:
        return configured

    address = _detect_lan_ip()
    if not address:
        return None
    return f'http://{address}:{port}'


def resolve_share_base(port: int, mode: str, configured_base_url: str | None) -> str | None:
    """Resolve the share base for ``auto``/``lan``/``hotspot`` mode.

    ``auto`` means LAN on macOS and the legacy Pi hotspot on Linux. A
    configured base URL always wins so off-venue public links can be used in
    any mode.
    """
    port = _validate_port(port)
    configured = validate_base_url(configured_base_url)
    if configured:
        return configured

    normalized = (mode or 'auto').strip().lower()
    if normalized not in SHARING_MODES:
        raise ValueError(f'unknown sharing mode: {mode!r}')
    if normalized == 'auto':
        normalized = 'lan' if _is_darwin() else 'hotspot'

    if normalized == 'hotspot':
        return f'{HOTSPOT_BASE_URL}:{port}'

    return build_lan_share_url(port)


def classify_share_url(url: str | None) -> str:
    """Classify a share base as ``local``, ``public`` or ``unconfigured``.

    Private/loopback/link-local addresses, ``localhost`` and mDNS names are
    local (same-LAN reachable); public hostnames are public. This lets the UI
    label links honestly instead of promising off-venue reachability.
    """
    if url is None:
        return UNCONFIGURED
    if not isinstance(url, str):
        raise ValueError('share URL must be a string or None')
    value = url.strip()
    if not value or value == UNCONFIGURED:
        return UNCONFIGURED

    try:
        parts = urlsplit(value)
    except ValueError as exc:
        raise ValueError(f'invalid share URL: {exc}') from exc
    if parts.scheme.lower() not in ('http', 'https') or not parts.netloc or not parts.hostname:
        raise ValueError('share URL must be an absolute http(s) URL')

    hostname = parts.hostname.lower()
    if hostname == 'localhost' or hostname.endswith('.local') or '.' not in hostname:
        return 'local'

    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        return 'public'
    if address.is_loopback or address.is_private or address.is_link_local:
        return 'local'
    return 'public'


def hotspot_wifi_payload(name: str = HOTSPOT_SSID) -> str:
    """Return the legacy Pi Wi-Fi QR payload (unchanged for hotspot mode)."""
    if not isinstance(name, str) or not name:
        raise ValueError('hotspot SSID must be a non-empty string')
    escaped = name.replace('\\', '\\\\')
    for character in (';', ',', ':', '"'):
        escaped = escaped.replace(character, '\\' + character)
    return f'WIFI:T:nopass;S:{escaped};P:;H:false;;'


def session_share_url(base: str, token: str) -> str:
    """Return the token-scoped guest URL ``<base>/s/<token>``."""
    validated_base = validate_base_url(base)
    if not validated_base:
        raise ValueError('a validated share base URL is required')
    validated_token = _validate_token(token)
    return f'{validated_base}/s/{validated_token}'
