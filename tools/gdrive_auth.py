#!/usr/bin/env python3
"""Connect InfiBooth to Google Drive via loopback OAuth or rclone.conf import.

Usage:
  python3 tools/gdrive_auth.py --from-rclone /path/to/rclone.conf --remote gdrive
  python3 tools/gdrive_auth.py --client-id <id> --client-secret <secret>
"""

from __future__ import annotations

import argparse
import configparser
import json
import sys
import time
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from libs import app_paths
from libs.gdrive_delivery import OAUTH_TOKEN_URL, _atomic_write_secret

OAUTH_AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
DEFAULT_SCOPE = 'https://www.googleapis.com/auth/drive.file'


def _parse_expiry(raw) -> float:
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw or '').strip()
    if not text:
        return 0.0
    try:
        dt = datetime.fromisoformat(text.replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return 0.0


def import_from_rclone_conf(rclone_path: str | Path, *, remote: str = 'gdrive', output_path: str | Path | None = None) -> Path:
    """Import Google Drive OAuth credentials from an existing rclone.conf into 0o600 gdrive_token.json."""
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(str(Path(rclone_path).expanduser()), encoding='utf-8')
    if not parser.has_section(remote):
        raise ValueError(f'Remote [{remote}] not found in {rclone_path}')
    section = parser[remote]
    client_id = section.get('client_id', '').strip()
    client_secret = section.get('client_secret', '').strip()
    raw_token = section.get('token', '').strip()
    if not (client_id and client_secret and raw_token):
        raise ValueError(f'Remote [{remote}] must contain client_id, client_secret, and token')
    token_obj = json.loads(raw_token)
    refresh_token = str(token_obj.get('refresh_token') or '').strip()
    if not refresh_token:
        raise ValueError(f'Remote [{remote}] token is missing refresh_token')
    payload = {
        'client_id': client_id,
        'client_secret': client_secret,
        'refresh_token': refresh_token,
        'access_token': str(token_obj.get('access_token') or '').strip(),
        'expires_at': _parse_expiry(token_obj.get('expiry')),
    }
    dest = Path(output_path) if output_path else (app_paths.data_root() / 'gdrive_token.json')
    _atomic_write_secret(dest, payload)
    return dest


def run_loopback_oauth(client_id: str, client_secret: str, *, scope: str = DEFAULT_SCOPE, output_path: str | Path | None = None) -> Path:
    """Run a local 127.0.0.1 OAuth flow and persist tokens to 0o600 gdrive_token.json."""
    result: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if 'code' in qs:
                result['code'] = qs['code'][0]
                body = b'InfiBooth connected to Google Drive. You may close this tab.'
            else:
                result['error'] = qs.get('error', ['cancelled'])[0]
                body = b'Google Drive authorization was not completed.'
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            return

    server = HTTPServer(('127.0.0.1', 0), Handler)
    port = server.server_address[1]
    redirect_uri = f'http://127.0.0.1:{port}/callback'
    auth_url = OAUTH_AUTH_URL + '?' + urllib.parse.urlencode({
        'client_id': client_id,
        'redirect_uri': redirect_uri,
        'response_type': 'code',
        'scope': scope,
        'access_type': 'offline',
        'prompt': 'consent',
    })
    print(f'Opening browser for Google Drive authorization...\n{auth_url}')
    webbrowser.open(auth_url)
    server.handle_request()
    server.server_close()

    if 'code' not in result:
        raise RuntimeError(f"OAuth failed: {result.get('error', 'unknown')}")

    body = urllib.parse.urlencode({
        'code': result['code'],
        'client_id': client_id,
        'client_secret': client_secret,
        'redirect_uri': redirect_uri,
        'grant_type': 'authorization_code',
    }).encode('utf-8')
    req = urllib.request.Request(
        OAUTH_TOKEN_URL,
        data=body,
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        tokens = json.loads(resp.read().decode('utf-8'))
    if not tokens.get('refresh_token'):
        raise RuntimeError('Google did not return a refresh_token; revoke prior access and retry.')
    payload = {
        'client_id': client_id,
        'client_secret': client_secret,
        'refresh_token': tokens['refresh_token'],
        'access_token': tokens.get('access_token', ''),
        'expires_at': time.time() + float(tokens.get('expires_in') or 3600),
    }
    dest = Path(output_path) if output_path else (app_paths.data_root() / 'gdrive_token.json')
    _atomic_write_secret(dest, payload)
    return dest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Connect InfiBooth to Google Drive.')
    parser.add_argument('--from-rclone', help='Path to an existing rclone.conf to import.')
    parser.add_argument('--remote', default='gdrive', help='Remote section name in rclone.conf (default: gdrive).')
    parser.add_argument('--client-id', help='Google Cloud Desktop OAuth client ID.')
    parser.add_argument('--client-secret', help='Google Cloud Desktop OAuth client secret.')
    parser.add_argument('--scope', default=DEFAULT_SCOPE, help='OAuth scope (default: drive.file).')
    parser.add_argument('--output', help='Target gdrive_token.json path (default: <data_root>/gdrive_token.json).')
    args = parser.parse_args(argv)

    if args.from_rclone:
        dest = import_from_rclone_conf(args.from_rclone, remote=args.remote, output_path=args.output)
    elif args.client_id and args.client_secret:
        dest = run_loopback_oauth(args.client_id, args.client_secret, scope=args.scope, output_path=args.output)
    else:
        parser.error('Provide either --from-rclone or both --client-id and --client-secret.')
    print(f'Saved Google Drive token (0600) to {dest}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
