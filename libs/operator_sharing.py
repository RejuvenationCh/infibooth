"""Read-only sharing bridge for a selected, already completed session."""

from libs.guest_access import sharing_allowed
from libs.sharing import classify_share_url, session_share_url


def framedays_delivery(app, session_id, event_id):
    outbox = getattr(app, 'delivery_outbox', None)
    url = getattr(app, 'FRAMEDAYS_SHARE_URL', None)
    if outbox and url:
        for job in reversed(outbox.jobs()):
            if (job['channel'] == 'public_link' and job['session_id'] == session_id
                    and job.get('event_id') == event_id and job.get('link') == url
                    and job['output_path'].endswith('/collage_web.jpg')):
                return job['state']
    return 'unavailable'


def gdrive_delivery(app, session_id, event_id):
    outbox = getattr(app, 'delivery_outbox', None)
    gdrive_cfg = getattr(app, 'GDRIVE_SETTINGS', None) or {}
    if outbox and gdrive_cfg.get('enabled'):
        for job in reversed(outbox.jobs()):
            if (job.get('channel') == 'gdrive' and job.get('session_id') == session_id
                    and job.get('event_id') == event_id):
                return job.get('state') or 'unavailable', job.get('provider_ref')
    return 'unavailable', None


def selected_session_share_status(app, session):
    """Resolve a saved token against the guest store; never issue or rotate tokens.

    The kiosk's get_share_state() describes its last capture, so it is deliberately
    excluded from history browsing. The guest store is authoritative for both
    validity and ownership; the manifest supplies only the token to look up.
    """
    def unavailable(reason):
        return {'available': False, 'url': None, 'label': reason}

    if session is None:
        return unavailable('Select a completed session to view sharing.')
    if getattr(session, 'status', None) != 'completed':
        return unavailable('Sharing is available only for completed sessions.')
    if not getattr(app, 'SHARE', False) or not sharing_allowed(session):
        return unavailable('Sharing is disabled on this booth.')
    share = session.data.get('share')
    if share and share.get('revoked'):
        return unavailable('This session guest link is revoked.')
    if getattr(app, 'FRAMEDAYS_SHARE_URL', None):
        state = framedays_delivery(app, session.id, session.event_id)
        if state != 'delivered':
            return unavailable(f'FrameDays upload {state}.')
        return {'available': True, 'kind': 'public', 'url': app.FRAMEDAYS_SHARE_URL,
                'label': 'FrameDays event gallery', 'session_id': session.id,
                'event_id': session.event_id, 'token': None}
    gdrive_state, gdrive_url = gdrive_delivery(app, session.id, session.event_id)
    if gdrive_state == 'delivered' and gdrive_url:
        return {'available': True, 'kind': 'public', 'url': gdrive_url,
                'label': 'Google Drive link (QR available)', 'session_id': session.id,
                'event_id': session.event_id, 'token': None}
    token = share.get('token') if isinstance(share, dict) else None
    if not token:
        return unavailable('This session has no saved guest link.')
    guests = getattr(app, 'guest_access', None)
    if guests is None:
        return unavailable('Sharing unavailable: guest access store is unavailable.')
    try:
        token_status = guests.status(token)
        if token_status != 'active':
            reason = token_status if token_status in ('expired', 'revoked') else 'unknown'
            return unavailable(f'This session guest link is {reason}.')
        record = guests.resolve(token)
        if not record:
            return unavailable('This session guest link is unavailable.')
        if (record.get('session_id') != session.id
                or record.get('event_id') != session.event_id):
            return unavailable('Saved guest link does not match this session and event.')
        server = getattr(app, 'web_server', None)
        running = getattr(server, 'is_running', None)
        if not callable(running) or not running():
            return unavailable('Sharing unavailable: guest web server is not running.')
        resolve_base = getattr(app, '_resolved_share_base', None)
        base = resolve_base() if callable(resolve_base) else None
        if not base:
            return unavailable('Sharing base URL is not configured or available.')
        url = session_share_url(base, token)
        kind = classify_share_url(base)
    except Exception:
        return unavailable('Sharing unavailable: guest link could not be verified.')
    scope = 'Public link' if kind == 'public' else 'Same Wi-Fi only'
    return {
        'available': True, 'label': f'{scope} (QR available)',
        'url': url, 'kind': kind, 'token': token,
        'session_id': session.id, 'event_id': session.event_id,
    }
