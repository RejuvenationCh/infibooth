"""Byte-preserving photo copies in operator-visible folders."""
import hashlib
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def session_photo_paths(session, root):
    name = re.sub(r'[^\w .-]', '_', session.event_snapshot.get('name') or 'Event')
    name = name.strip(' .')[:80] or 'Event'
    event = Path(root).expanduser() / f'{name}-{session.event_id}'
    created = datetime.fromisoformat(session.data['created_at']).astimezone(timezone.utc)
    stem = created.strftime('%Y-%m-%d_%H-%M-%SZ') + '-' + session.id
    return {'event': event,
            'framed': event / 'Framed photos' / f'{stem}.jpg',
            'originals': event / 'Camera originals' / stem}


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def _copy_once(source, target):
    """Publish a complete file atomically, without overwriting operator edits."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.infibooth-', dir=target.parent)
    os.close(fd)
    temporary = Path(temporary)
    try:
        shutil.copy2(source, temporary)
        with temporary.open('rb') as stream:
            os.fsync(stream.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError:
            if target.is_symlink() or not target.is_file() or _digest(target) != _digest(temporary):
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
