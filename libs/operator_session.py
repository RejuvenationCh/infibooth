"""Frozen per-session layouts and final rendering for operator sessions.

A running operator session must never be affected by later edits to a template
file with the same name. :func:`freeze_layout_for_session` converts the live
template (v3, or legacy v1/v2 in memory) through the canonical
:mod:`libs.layout_document` model, embeds every referenced artwork file into the
document's v3 assets as data URIs, and writes a canonical self-contained
``layout.json`` inside the session directory. Stored JSON never contains an
absolute filesystem path.

:func:`render_frozen_collage` renders that frozen document with the session's
current logical-source selection through the one real ``TemplateCollage``
renderer used by final output (no second renderer).
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path, PurePosixPath

from libs import layout_document
from libs.events import atomic_write_json

FROZEN_LAYOUT_FILENAME = 'layout.json'

logger = logging.getLogger(__name__)


class FrozenLayoutError(ValueError):
    """Raised when a session layout cannot be frozen or rendered safely."""


def _absolute_template_path(template_path):
    try:
        candidate = Path(template_path).expanduser()
    except TypeError as exc:
        raise FrozenLayoutError('template path must be a filesystem path') from exc
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise FrozenLayoutError(f'Layout template not found: {candidate}') from exc
    if not resolved.is_file():
        raise FrozenLayoutError(f'Layout template is not a file: {resolved}')
    return resolved


def _read_template_json(template_path):
    try:
        text = template_path.read_text(encoding='utf-8')
    except OSError as exc:
        raise FrozenLayoutError(f'Layout template could not be read: {template_path}') from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FrozenLayoutError(
            f'Layout template is not valid JSON: {template_path}'
        ) from exc
    if not isinstance(data, dict):
        raise FrozenLayoutError(f'Layout template must be a JSON object: {template_path}')
    return data


def _resolve_artwork_path(filename, template_directory):
    """Resolve one legacy reference-artwork filename for embedding.

    Relative names resolve next to the template (legacy renderer semantics);
    absolute user paths are read only to embed their bytes and never persisted.
    """
    if not isinstance(filename, str) or not filename.strip():
        raise FrozenLayoutError('layout artwork reference has no filename')
    name = filename.strip()
    candidate = Path(name).expanduser()
    if not candidate.is_absolute():
        candidate = template_directory / candidate
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise FrozenLayoutError(
            f'Layout artwork not found: {name!r}. The frame references a missing '
            f'artwork file; import the artwork again or repair the layout before '
            f'capturing.'
        ) from exc
    if not resolved.is_file():
        raise FrozenLayoutError(f'Layout artwork is not a file: {name!r}')
    return resolved


def _embed_reference_assets(document, template_directory):
    """Embed every reference artwork asset into the document's v3 assets.

    Embedded data-URI assets (normal v3 storage) are left untouched. Reference
    filenames are resolved for reading only; only the bytes and a portable
    basename are stored.
    """
    if not isinstance(document.assets, dict):
        raise FrozenLayoutError('layout assets are not a mapping')

    replacements = {}
    for asset_id, entry in list(document.assets.items()):
        if not isinstance(entry, dict):
            raise FrozenLayoutError(f'layout asset {asset_id!r} is not an object')
        if entry.get('kind') != 'reference':
            continue
        data_uri = entry.get('data')
        if isinstance(data_uri, str) and data_uri.startswith('data:'):
            # Already embedded; keep the bytes as-is.
            continue
        artwork_path = _resolve_artwork_path(entry.get('filename'), template_directory)
        try:
            payload = artwork_path.read_bytes()
        except OSError as exc:
            raise FrozenLayoutError(
                f'Layout artwork could not be read: {artwork_path.name!r}: {exc}'
            ) from exc
        if not payload:
            raise FrozenLayoutError(
                f'Layout artwork is empty: {artwork_path.name!r}; import it again'
            )
        embedded_id = layout_document.add_asset(
            document, payload, artwork_path.name or 'artwork.png'
        )
        replacements[asset_id] = embedded_id

    for old_id in replacements:
        document.assets.pop(old_id, None)
    for layer in document.layers:
        if getattr(layer, 'type', None) != 'image':
            continue
        replacement = replacements.get(getattr(layer, 'asset', None))
        if replacement is not None:
            layer.asset = replacement


def _assert_portable_assets(document):
    """Reject stored asset metadata that would leak absolute/parent paths."""
    assets = document.assets if isinstance(document.assets, dict) else {}
    for asset_id, entry in assets.items():
        if not isinstance(entry, dict):
            raise FrozenLayoutError(f'layout asset {asset_id!r} is not an object')
        filename = entry.get('filename')
        if not isinstance(filename, str) or not filename.strip():
            raise FrozenLayoutError(f'layout asset {asset_id!r} has no filename')
        if os.path.isabs(filename):
            raise FrozenLayoutError(
                f'layout asset {asset_id!r} stores an absolute artwork path'
            )
        parts = PurePosixPath(filename.replace('\\', '/')).parts
        if '..' in parts:
            raise FrozenLayoutError(
                f'layout asset {asset_id!r} stores a parent-directory artwork path'
            )


def freeze_layout_for_session(session, template_path):
    """Freeze the exact renderable layout for ``session``; returns the document.

    Raises :class:`FrozenLayoutError` with a clear message when the template is
    missing/invalid or referenced artwork cannot be embedded. The session layout
    stays unchanged on failure (no partial ``layout.json`` is registered).
    """
    if session is None:
        raise FrozenLayoutError('No session to freeze a layout for')
    template = _absolute_template_path(template_path)
    raw = _read_template_json(template)

    try:
        document = layout_document.load_document(raw, source_filename=str(template))
    except layout_document.LayoutDocumentError as exc:
        raise FrozenLayoutError(f'Layout cannot be frozen: {exc}') from exc

    _embed_reference_assets(document, template.parent)
    _assert_portable_assets(document)

    errors = layout_document.validate_document(document)
    if errors:
        raise FrozenLayoutError(
            'Layout is not renderable: ' + '; '.join(errors[:5])
        )

    payload = layout_document.to_storage(document)
    serialised = json.dumps(payload, ensure_ascii=False)
    if str(template) in serialised or str(template.parent) in serialised:
        raise FrozenLayoutError(
            'Frozen layout still references the development template path; '
            'artwork must be embedded before capture.'
        )

    target = session.directory / FROZEN_LAYOUT_FILENAME
    try:
        atomic_write_json(target, payload)
        session.set_layout_file(FROZEN_LAYOUT_FILENAME)
    except Exception as exc:
        try:
            target.unlink()
        except OSError:
            pass
        if isinstance(exc, FrozenLayoutError):
            raise
        raise FrozenLayoutError(f'Frozen layout could not be stored: {exc}') from exc
    logger.info(
        'operator_session: froze layout %s for session %s',
        template.name, session.id,
    )
    return document


def load_frozen_layout(session):
    """Load and validate the session's frozen v3 document; raises when absent/bad."""
    layout_path = session.layout_path() if session is not None else None
    if layout_path is None:
        raise FrozenLayoutError('Session has no frozen layout')
    if not Path(layout_path).is_file():
        raise FrozenLayoutError(f'Frozen layout file is missing: {layout_path.name}')
    try:
        data = json.loads(Path(layout_path).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise FrozenLayoutError('Frozen layout could not be read') from exc
    try:
        document = layout_document.load_document(data, source_filename=str(layout_path))
    except layout_document.LayoutDocumentError as exc:
        raise FrozenLayoutError(f'Frozen layout is invalid: {exc}') from exc
    errors = layout_document.validate_document(document)
    if errors:
        raise FrozenLayoutError(
            'Frozen layout is not renderable: ' + '; '.join(errors[:5])
        )
    return document


def interrupted_sessions(store):
    """Inventory unfinished sessions without promoting unregistered files."""
    from PIL import Image
    from libs.layer_renderer import check_image_size

    records = {}
    for manifest in store.root.glob('*/sessions/*/session.json'):
        try:
            session = store.get(manifest.parents[2].name, manifest.parent.name)
        except (ValueError, OSError) as exc:
            logger.warning('Unreadable session %s: %s', manifest.parent.name, exc)
            continue
        if session.status != 'active':
            continue
        captures = session.data['captures']
        registered = {entry[key] for entry in captures for key in ('original', 'working')
                      if entry.get(key)}
        registered.update(entry['path'] for entry in session.data['outputs'])
        files = [path for folder in ('originals', 'working', 'outputs')
                 for path in (session.directory / folder).glob('*') if path.is_file()]
        extra = sorted(str(path.relative_to(session.directory)) for path in files
                       if str(path.relative_to(session.directory)) not in registered)
        serial = max([len(captures)] + [int(path.stem) + 1 for path in files
                                        if path.stem.isdecimal()])
        record = dict(session=session, status='incomplete', serial=serial, unregistered=extra)
        records[session.id] = record
        try:
            required = layout_document.capture_count(load_frozen_layout(session))
            if not required or len(session.source_selection) > required:
                raise FrozenLayoutError('Invalid selection count')
            for capture in captures:
                if not session.resolve(capture['original']).is_file():
                    raise FrozenLayoutError('Missing original')
            for path in session.selection_paths():
                with Image.open(path) as image:
                    check_image_size(image)
                    image.load()
            record['status'] = 'finalizable' if len(session.source_selection) == required else 'resumable'
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            record['error'] = str(exc)
        logger.warning('Interrupted session %s: %s, unregistered files: %s',
                       session.id, record['status'], extra)
    return records


def render_frozen_collage(session, output_path, for_print=True):
    """Render the frozen layout with the session's current selection.

    Uses the real :class:`libs.template_collage.TemplateCollage` renderer so the
    proof and final output share one renderer. Returns the output path.
    """
    if session is None:
        raise FrozenLayoutError('No session to render')
    layout_path = session.layout_path()
    if layout_path is None:
        raise FrozenLayoutError('Session has no frozen layout to render')
    if not Path(layout_path).is_file():
        raise FrozenLayoutError(f'Frozen layout file is missing: {layout_path.name}')
    selection_paths = session.selection_paths()
    if not selection_paths:
        raise FrozenLayoutError('Session has no selected captures to render')
    missing = [path for path in selection_paths if not Path(path).is_file()]
    if missing:
        raise FrozenLayoutError(
            'Selected capture image is missing: ' + Path(missing[0]).name
        )

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    # Lazy import keeps the pure freeze/validation path free of Kivy/OpenCV.
    from libs.template_collage import TemplateCollage

    from PIL import Image
    from libs.layer_renderer import check_image_size

    load_frozen_layout(session)
    collage = TemplateCollage(str(layout_path))
    try:
        for path in selection_paths:
            with Image.open(path) as image:
                check_image_size(image)
                image.load()
        collage.assemble(selection_paths, output_path=str(output),
                         for_print=bool(for_print), strict=True)
        with Image.open(output) as image:
            image.load()
            if image.size != (collage._page_width, collage._page_height):
                raise ValueError('unexpected output dimensions')
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise FrozenLayoutError(f'Cannot render selected capture or layout: {exc}') from exc
    if not output.is_file():
        raise FrozenLayoutError('Collage renderer did not produce an output file')
    return output
