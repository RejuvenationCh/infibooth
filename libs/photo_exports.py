"""Byte-preserving photo copies in operator-visible folders."""
import hashlib
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


def parse_framedays_share_url(raw_url):
    """Parse a Framedays share URL (e.g. https://framedays.com/s/<token>?folder=<name>).

    Returns ``None`` when empty or not a valid http(s) ``/s/<token>`` URL.
    """
    text = str(raw_url or '').strip()
    if not text:
        return None
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme.lower() not in ('http', 'https') or not parts.netloc:
        return None
    segments = [seg for seg in parts.path.split('/') if seg]
    if len(segments) < 2 or segments[0] != 's':
        return None
    share_token = segments[1].strip()
    if not share_token:
        return None
    query = parse_qs(parts.query)
    folder_values = query.get('folder') or []
    folder = folder_values[0].strip() if folder_values else ''
    origin = f'{parts.scheme}://{parts.netloc}'
    return {
        'share_url': text,
        'origin': origin,
        'share_token': share_token,
        'folder': folder or None,
        'upload_url': f'{origin}/api/booth/upload',
    }


def export_web_framed_copy(source, target, *, max_edge=1800, quality=85):
    """Write an atomic, web-sized JPEG copy of the framed photo for fast sharing."""
    from PIL import Image, ImageOps

    source = Path(source)
    target = Path(target)
    require_space(target, source.stat().st_size)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix='.infibooth-web-', suffix='.jpg', dir=target.parent)
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with Image.open(source) as img:
            img = ImageOps.exif_transpose(img).convert('RGB')
            if max_edge and max_edge > 0 and max(img.size) > max_edge:
                img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            img.save(tmp_path, format='JPEG', quality=int(quality), optimize=True)
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return target


def session_photo_paths(session, root):
    name = re.sub(r'[^\w .-]', '_', session.event_snapshot.get('name') or 'Event')
    name = name.strip(' .')[:80] or 'Event'
    event = Path(root).expanduser() / f'{name}-{session.event_id}'
    created = datetime.fromisoformat(session.data['created_at']).astimezone(timezone.utc)
    stem = created.strftime('%Y-%m-%d_%H-%M-%SZ') + '-' + session.id
    return {'event': event,
            'framed': event / 'Framed photos' / f'{stem}.jpg',
            'originals': event / 'Camera originals' / stem}


def require_space(destination, minimum_bytes, max_used_percent=100):
    """Check the actual destination before creating a directory on a missing drive."""
    path = Path(destination).expanduser().absolute()
    if path.parts[1:2] == ('Volumes',) and len(path.parts) > 2:
        if not Path(*path.parts[:3]).is_mount():
            raise OSError(f'External storage is disconnected: {path}')
    existing = path
    while not existing.exists() and existing != existing.parent:
        existing = existing.parent
    usage = shutil.disk_usage(existing)
    if (usage.free < minimum_bytes or not usage.total
            or 100 * (usage.total - usage.free) / usage.total >= max_used_percent):
        raise OSError(f'Insufficient free space at {path}')


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def _copy_once(source, target):
    """Publish a complete file atomically, without overwriting operator edits."""
    target = Path(target)
    require_space(target, len(source) if isinstance(source, bytes) else Path(source).stat().st_size)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.infibooth-', dir=target.parent)
    os.close(fd)
    temporary = Path(temporary)
    try:
        if isinstance(source, bytes):
            temporary.write_bytes(source)
        else:
            shutil.copy2(source, temporary)
        with temporary.open('rb') as stream:
            os.fsync(stream.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError:
            if (isinstance(source, bytes) or target.is_symlink() or not target.is_file()
                    or _digest(target) != _digest(temporary)):
                raise FileExistsError(f'A different file already exists: {target}') from None
    finally:
        temporary.unlink(missing_ok=True)


def export_session_photos(session, root):
    """Copy all original takes, then the final framed JPEG; retries are safe."""
    paths = session_photo_paths(session, root)
    framed = session.resolve('outputs/collage.jpg')
    if not framed.is_file():
        raise FileNotFoundError('Finish the session to create its framed photo first.')
    for capture in session.data.get('captures') or []:
        original = session.resolve(capture['original'])
        _copy_once(original, paths['originals'] / original.name)
    _copy_once(framed, paths['framed'])
    return paths
