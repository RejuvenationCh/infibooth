"""Pure geometry for the InfiBooth layered layout editor.

No Kivy, no I/O, no camera: the Kivy canvas in ``libs/layout_editor.py`` is a thin
view over these functions, so the interaction math (zoom-to-fit, inverse-rotation
hit testing, handles, resize with aspect lock, snapping with a *screen-space*
threshold, crop pan/zoom) can be tested headlessly at many window sizes.

Coordinate conventions
----------------------
* **Document space** mirrors the layout-v3 contract: origin top-left, ``+x``
  right, ``+y`` down, units are output pixels.
* **View space** is Kivy widget space: origin bottom-left, ``+y`` up, units are
  logical points (never device pixels; Retina scaling is not part of the math).
* A :class:`ViewTransform` stores the document scale plus the *view-space*
  position of the document bottom-left corner, which makes both directions a
  single linear mapping and keeps zoom/pan exact.
* Rotation is in degrees, positive clockwise on screen (which equals the
  standard rotation matrix because ``+y`` is down). Rotations are about the
  centre of the *unrotated* rectangle, matching the renderer contract.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

HANDLE_NAMES = ('nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w')
ROTATION_HANDLE = 'rotate'
MIN_SCALE = 1e-6
DEFAULT_MIN_SIZE = 1.0


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _finite(value, label):
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'{label} must be a number') from exc
    if not math.isfinite(number):
        raise ValueError(f'{label} must be finite')
    return number


def rect_centre(x, y, width, height):
    """Centre of an axis-aligned rectangle in document space."""
    return (float(x) + float(width) / 2.0, float(y) + float(height) / 2.0)


def rect_corners(x, y, width, height):
    """Axis-aligned corners in document order: top-left, top-right, bottom-right, bottom-left."""
    x, y, width, height = float(x), float(y), float(width), float(height)
    return ((x, y), (x + width, y), (x + width, y + height), (x, y + height))


def rects_intersect(ax, ay, aw, ah, bx, by, bw, bh):
    """True when two axis-aligned rectangles overlap (touching counts)."""
    return (float(ax) <= float(bx) + float(bw) and float(bx) <= float(ax) + float(aw)
            and float(ay) <= float(by) + float(bh) and float(by) <= float(ay) + float(ah))


def clamp(value, low, high):
    return max(low, min(high, value))


# ---------------------------------------------------------------------------
# Document <-> view transform
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ViewTransform:
    """Exact document-space <-> widget-space mapping for one canvas size.

    ``offset_x``/``offset_y`` are the view coordinates of the document's
    bottom-left corner ``(0, document_height)``; ``scale`` is logical points per
    document pixel.
    """

    scale: float
    offset: tuple
    document_size: tuple

    def __post_init__(self):
        scale = _finite(self.scale, 'scale')
        if scale <= 0:
            raise ValueError(f'scale must be greater than 0, got {self.scale!r}')
        width = _finite(self.document_size[0], 'document width')
        height = _finite(self.document_size[1], 'document height')
        if width <= 0 or height <= 0:
            raise ValueError('document width and height must be positive')
        offset_x = _finite(self.offset[0], 'offset x')
        offset_y = _finite(self.offset[1], 'offset y')
        object.__setattr__(self, 'scale', scale)
        object.__setattr__(self, 'document_size', (width, height))
        object.__setattr__(self, 'offset', (offset_x, offset_y))

    # -- properties ---------------------------------------------------------

    @property
    def doc_width(self):
        return self.document_size[0]

    @property
    def doc_height(self):
        return self.document_size[1]

    @property
    def offset_x(self):
        return self.offset[0]

    @property
    def offset_y(self):
        return self.offset[1]

    # -- mapping ------------------------------------------------------------

    def doc_to_view(self, x, y):
        """Map one document point to widget coordinates."""
        x = float(x)
        y = float(y)
        return (self.offset_x + x * self.scale,
                self.offset_y + (self.doc_height - y) * self.scale)

    def view_to_doc(self, view_x, view_y):
        """Inverse of :meth:`doc_to_view`."""
        return ((float(view_x) - self.offset_x) / self.scale,
                self.doc_height - (float(view_y) - self.offset_y) / self.scale)

    def doc_rect_to_view(self, x, y, width, height):
        """Map an axis-aligned document rect to ``(view_x, view_y, view_w, view_h)``.

        The returned view rect is anchored at its bottom-left corner (Kivy
        convention) so it can be fed straight to ``Rectangle(pos=..., size=...)``.
        """
        view_x, top = self.doc_to_view(x, y)
        return (view_x,
                top - float(height) * self.scale,
                max(0.0, float(width) * self.scale),
                max(0.0, float(height) * self.scale))

    def view_rect_to_doc(self, view_x, view_y, view_w, view_h):
        x, top = self.view_to_doc(view_x, view_y + float(view_h))
        return (x, top, float(view_w) / self.scale, float(view_h) / self.scale)

    # -- derived transforms -------------------------------------------------

    def translated(self, delta_view_x, delta_view_y):
        """Pan by a widget-space delta."""
        return ViewTransform(self.scale,
                             (self.offset_x + float(delta_view_x),
                              self.offset_y + float(delta_view_y)),
                             self.document_size)

    def scaled(self, factor, anchor_view):
        """Zoom by ``factor`` keeping one widget point anchored.

        The document point under ``anchor_view`` does not move, which is the
        natural wheel/zoom-button behaviour; callers pass the pointer (or view
        centre) in widget coordinates.
        """
        factor = _finite(factor, 'zoom factor')
        if factor <= 0:
            raise ValueError('zoom factor must be greater than 0')
        if anchor_view is None:
            raise ValueError('anchor_view is required for zooming')
        anchor_x, anchor_y = float(anchor_view[0]), float(anchor_view[1])
        new_scale = max(MIN_SCALE, self.scale * factor)
        # Keep the document point under the anchor at the same view position.
        offset_x = anchor_x - (anchor_x - self.offset_x) * (new_scale / self.scale)
        offset_y = anchor_y - (anchor_y - self.offset_y) * (new_scale / self.scale)
        return ViewTransform(new_scale, (offset_x, offset_y), self.document_size)

    def __repr__(self):  # pragma: no cover - debugging aid
        return (f'ViewTransform(scale={self.scale:.6g}, offset={self.offset!r}, '
                f'document_size={self.document_size!r})')


def fit_transform(document_width, document_height, view_width, view_height, margin=0.0):
    """Scale/centre a document inside a widget, for zoom-to-fit.

    ``margin`` is in widget points and is applied on all four sides. A zero-size
    view (before Kivy layout) still yields a usable transform because the scale
    is clamped to :data:`MIN_SCALE`; the next layout call refreshes it.
    """
    width = _finite(document_width, 'document width')
    height = _finite(document_height, 'document height')
    view_w = _finite(view_width, 'view width')
    view_h = _finite(view_height, 'view height')
    margin = max(0.0, _finite(margin, 'margin'))
    if width <= 0 or height <= 0:
        raise ValueError('document width and height must be positive')
    if view_w <= 0 or view_h <= 0:
        raise ValueError('view width and height must be positive')
    available_w = max(0.0, view_w - 2 * margin)
    available_h = max(0.0, view_h - 2 * margin)
    scale = max(MIN_SCALE, min(available_w / width, available_h / height))
    image_w = width * scale
    image_h = height * scale
    offset_x = (view_w - image_w) / 2.0
    offset_y = (view_h - image_h) / 2.0
    return ViewTransform(scale, (offset_x, offset_y), (width, height))


# ---------------------------------------------------------------------------
# Rotation
# ---------------------------------------------------------------------------

def normalise_angle(degrees):
    """Wrap an angle to ``(-180, 180]`` degrees."""
    value = math.fmod(float(degrees), 360.0)
    if value <= -180.0:
        value += 360.0
    elif value > 180.0:
        value -= 360.0
    return value


def rotate_point(x, y, centre_x, centre_y, degrees_clockwise):
    """Rotate a document point clockwise about a centre (``+y`` is down)."""
    radians = math.radians(float(degrees_clockwise))
    cos_a = math.cos(radians)
    sin_a = math.sin(radians)
    dx = float(x) - float(centre_x)
    dy = float(y) - float(centre_y)
    return (float(centre_x) + dx * cos_a - dy * sin_a,
            float(centre_y) + dx * sin_a + dy * cos_a)


def rotate_vector(dx, dy, degrees_clockwise):
    """Rotate a free vector (no translation) clockwise."""
    radians = math.radians(float(degrees_clockwise))
    cos_a = math.cos(radians)
    sin_a = math.sin(radians)
    return (float(dx) * cos_a - float(dy) * sin_a,
            float(dx) * sin_a + float(dy) * cos_a)


def rotated_centre(x, y, width, height, degrees_clockwise=0.0):
    """Centre of a rotated layer (rotation is about the centre, so it never moves)."""
    return rect_centre(x, y, width, height)


def rotated_corners(x, y, width, height, degrees_clockwise=0.0):
    """The four layer corners after clockwise rotation about the unrotated centre."""
    centre_x, centre_y = rect_centre(x, y, width, height)
    return tuple(rotate_point(corner_x, corner_y, centre_x, centre_y, degrees_clockwise)
                 for corner_x, corner_y in rect_corners(x, y, width, height))


def rotated_bounds(x, y, width, height, degrees_clockwise=0.0):
    """Axis-aligned document-space bounding box of a possibly rotated layer."""
    corners = rotated_corners(x, y, width, height, degrees_clockwise)
    xs = [point[0] for point in corners]
    ys = [point[1] for point in corners]
    return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def point_in_layer(x, y, width, height, degrees_clockwise, point_x, point_y):
    """Inverse-rotation hit test: is a document point inside the rotated layer?

    A tiny epsilon absorbs floating-point error on the boundary (a point exactly
    on an edge must still hit, e.g. after a 90 degree rotation).
    """
    x, y = float(x), float(y)
    width, height = float(width), float(height)
    centre_x, centre_y = rect_centre(x, y, width, height)
    local_x, local_y = rotate_point(point_x, point_y, centre_x, centre_y,
                                    -float(degrees_clockwise))
    epsilon = 1e-9 * max(1.0, width, height)
    return (x - epsilon <= local_x <= x + width + epsilon
            and y - epsilon <= local_y <= y + height + epsilon)


def _layer_value(layer, name, default=None):
    if isinstance(layer, dict):
        return layer.get(name, default)
    return getattr(layer, name, default)


def topmost_layer_at(layers, point_x, point_y, skip_locked=False):
    """Index of the topmost hit layer (layer list is bottom -> top), or ``None``.

    Hidden layers are never hit; locked layers are still selectable by default
    (only their editing is blocked) but callers may pass ``skip_locked=True``.
    """
    for index in range(len(layers) - 1, -1, -1):
        layer = layers[index]
        if not _layer_value(layer, 'visible', True):
            continue
        if skip_locked and _layer_value(layer, 'locked', False):
            continue
        # Rotation may be stored as ``rotation`` or (legacy editor) missing.
        if point_in_layer(_layer_value(layer, 'x', 0), _layer_value(layer, 'y', 0),
                          _layer_value(layer, 'width', 0), _layer_value(layer, 'height', 0),
                          _layer_value(layer, 'rotation', 0.0) or 0.0,
                          point_x, point_y):
            return index
    return None


def selection_bounds(layers):
    """Axis-aligned bounding box of one or more layers (``None`` when empty)."""
    if not layers:
        return None
    lefts = []
    tops = []
    rights = []
    bottoms = []
    for layer in layers:
        bounds = rotated_bounds(_layer_value(layer, 'x', 0), _layer_value(layer, 'y', 0),
                                _layer_value(layer, 'width', 0),
                                _layer_value(layer, 'height', 0),
                                _layer_value(layer, 'rotation', 0.0) or 0.0)
        lefts.append(bounds[0])
        tops.append(bounds[1])
        rights.append(bounds[0] + bounds[2])
        bottoms.append(bounds[1] + bounds[3])
    left, top = min(lefts), min(tops)
    return (left, top, max(rights) - left, max(bottoms) - top)


def selection_doc_rect(layers):
    """Selection bounds in document space (alias with an explicit name)."""
    return selection_bounds(layers)


def selection_view_rect(layers, transform):
    """Selection bounds in widget space, ready for an overlay outline."""
    bounds = selection_bounds(layers)
    if bounds is None:
        return None
    return transform.doc_rect_to_view(*bounds)


# ---------------------------------------------------------------------------
# Handles
# ---------------------------------------------------------------------------

def _rotation_handle_distance(width, height, distance):
    if distance is not None:
        return max(1.0, float(distance))
    return max(16.0, min(float(width), float(height)) * 0.15)


def handle_positions(x, y, width, height, degrees_clockwise=0.0,
                     rotation_handle_distance=None):
    """Document-space positions of the 8 resize handles plus the rotation handle.

    Handles are the unrotated corners/edge midpoints rotated with the layer, so
    they stay on the layer frame at any angle. The rotation handle sits outward
    of the top-centre edge in the same rotated frame.
    """
    x, y = float(x), float(y)
    width, height = float(width), float(height)
    centre_x, centre_y = rect_centre(x, y, width, height)
    distance = _rotation_handle_distance(width, height, rotation_handle_distance)
    unrotated = {
        'nw': (x, y),
        'n': (x + width / 2.0, y),
        'ne': (x + width, y),
        'e': (x + width, y + height / 2.0),
        'se': (x + width, y + height),
        's': (x + width / 2.0, y + height),
        'sw': (x, y + height),
        'w': (x, y + height / 2.0),
        ROTATION_HANDLE: (x + width / 2.0, y - distance),
    }
    return {name: rotate_point(point_x, point_y, centre_x, centre_y, degrees_clockwise)
            for name, (point_x, point_y) in unrotated.items()}


def handle_at(x, y, width, height, point_x, point_y, degrees_clockwise=0.0,
              tolerance=2.0, rotation_handle_distance=None, include_rotation=True):
    """Name of the handle within ``tolerance`` document units of a point, or ``None``.

    Callers derive the tolerance from a screen-space constant
    (``screen_threshold_to_doc(handle_hit_px, transform.scale)``) so the grab
    zone feels the same at every zoom level.
    """
    tolerance = max(0.0, _finite(tolerance, 'tolerance'))
    nearest = None
    nearest_distance = None
    for name, (handle_x, handle_y) in handle_positions(
            x, y, width, height, degrees_clockwise,
            rotation_handle_distance=rotation_handle_distance).items():
        if name == ROTATION_HANDLE and not include_rotation:
            continue
        distance = math.hypot(float(point_x) - handle_x, float(point_y) - handle_y)
        if distance <= tolerance and (nearest_distance is None or distance < nearest_distance):
            nearest = name
            nearest_distance = distance
    return nearest


# ---------------------------------------------------------------------------
# Rotation interaction
# ---------------------------------------------------------------------------

def angle_from_centre(centre_x, centre_y, point_x, point_y):
    """Clockwise angle (degrees) of a point around a centre; right = 0, down = +90."""
    return math.degrees(math.atan2(float(point_y) - float(centre_y),
                                   float(point_x) - float(centre_x)))


def rotation_delta(start_x, start_y, current_x, current_y, centre_x=0.0, centre_y=0.0):
    """Clockwise drag delta in degrees between two points around a centre."""
    start = angle_from_centre(centre_x, centre_y, start_x, start_y)
    current = angle_from_centre(centre_x, centre_y, current_x, current_y)
    return normalise_angle(current - start)


def rotation_from_drag(layer_x, layer_y, layer_width, layer_height, start_rotation,
                       start_point_x, start_point_y, current_point_x, current_point_y,
                       snap_degrees=None):
    """Rotation for a layer from a rotation-handle drag, optionally snapped."""
    centre_x, centre_y = rect_centre(layer_x, layer_y, layer_width, layer_height)
    delta = rotation_delta(start_point_x, start_point_y, current_point_x, current_point_y,
                           centre_x, centre_y)
    angle = normalise_angle(float(start_rotation) + delta)
    if snap_degrees:
        step = float(snap_degrees)
        if step > 0:
            angle = normalise_angle(round(angle / step) * step)
    return angle


# ---------------------------------------------------------------------------
# Resize
# ---------------------------------------------------------------------------

def resize_rect(x, y, width, height, handle, dx, dy, aspect=None,
                min_width=DEFAULT_MIN_SIZE, min_height=DEFAULT_MIN_SIZE):
    """Resize an axis-aligned rect by dragging one handle.

    ``dx``/``dy`` are document-space deltas already expressed in the layer's
    unrotated frame (use :func:`resize_rotated_rect` for rotated layers).
    ``aspect`` (width / height) keeps a fixed ratio:
      * corner handles scale height from the width, anchoring the opposite corner;
      * east/west handles keep the vertical centre line;
      * north/south handles keep the horizontal centre line.
    """
    x, y = float(x), float(y)
    width, height = max(0.0, float(width)), max(0.0, float(height))
    min_width = max(0.0, float(min_width))
    min_height = max(0.0, float(min_height))
    handle = str(handle or '')
    left, top = x, y
    right, bottom = x + width, y + height

    if 'w' in handle:
        left += float(dx)
    if 'e' in handle:
        right += float(dx)
    if 'n' in handle:
        top += float(dy)
    if 's' in handle:
        bottom += float(dy)

    if right - left < min_width:
        if 'w' in handle:
            left = right - min_width
        else:
            right = left + min_width
    if bottom - top < min_height:
        if 'n' in handle:
            top = bottom - min_height
        else:
            bottom = top + min_height

    if aspect is not None:
        aspect = float(aspect)
        if aspect <= 0:
            raise ValueError('aspect must be greater than 0')
        new_width = right - left
        new_height = bottom - top
        is_corner = ('n' in handle or 's' in handle) and ('e' in handle or 'w' in handle)
        vertical_edge = ('n' in handle or 's' in handle) and not ('e' in handle or 'w' in handle)
        if is_corner:
            # Pick the dominant drag axis so corner drags feel natural.
            width_driven = abs(new_width - width) * aspect >= abs(new_height - height)
            if width_driven:
                new_height = max(min_height, new_width / aspect)
            else:
                new_width = max(min_width, new_height * aspect)
            if 'w' in handle:
                left = right - new_width
            else:
                right = left + new_width
            if 'n' in handle:
                top = bottom - new_height
            else:
                bottom = top + new_height
        elif vertical_edge:
            new_width = max(min_width, new_height * aspect)
            centre_x = x + width / 2.0
            left = centre_x - new_width / 2.0
            right = centre_x + new_width / 2.0
        else:  # horizontal edge ('e' / 'w')
            new_height = max(min_height, new_width / aspect)
            centre_y = y + height / 2.0
            top = centre_y - new_height / 2.0
            bottom = centre_y + new_height / 2.0
    return (left, top, right - left, bottom - top)


def resize_rotated_rect(x, y, width, height, rotation, handle, dx, dy,
                        aspect=None, min_width=DEFAULT_MIN_SIZE,
                        min_height=DEFAULT_MIN_SIZE):
    """Resize a rotated layer, keeping the opposite edge anchored in document space.

    The document-space drag delta is rotated into the layer's local (unrotated)
    frame, resized with :func:`resize_rect`, then re-anchored so the grabbed
    handle moves and the opposite edge stays where the user sees it.
    """
    centre_x, centre_y = rect_centre(x, y, width, height)
    local_dx, local_dy = rotate_vector(dx, dy, -float(rotation))
    new_x, new_y, new_width, new_height = resize_rect(
        x, y, width, height, handle, local_dx, local_dy, aspect=aspect,
        min_width=min_width, min_height=min_height)
    local_centre_shift_x = (new_x + new_width / 2.0) - centre_x
    local_centre_shift_y = (new_y + new_height / 2.0) - centre_y
    shift_x, shift_y = rotate_vector(local_centre_shift_x, local_centre_shift_y,
                                     float(rotation))
    new_centre_x = centre_x + shift_x
    new_centre_y = centre_y + shift_y
    return (new_centre_x - new_width / 2.0, new_centre_y - new_height / 2.0,
            new_width, new_height)


def clamp_rect_to_page(x, y, width, height, page_width, page_height):
    """Keep a rectangle fully inside the page (shrinking it when it is larger)."""
    page_width, page_height = float(page_width), float(page_height)
    width, height = float(width), float(height)
    if width > page_width:
        width = page_width
        x = 0.0
    else:
        x = clamp(float(x), 0.0, page_width - width)
    if height > page_height:
        height = page_height
        y = 0.0
    else:
        y = clamp(float(y), 0.0, page_height - height)
    return (x, y, width, height)


# ---------------------------------------------------------------------------
# Snapping
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SnapCandidate:
    """One alignment guide position along an axis."""

    axis: str
    position: float
    kind: str = 'custom'

    def __post_init__(self):
        axis = str(self.axis)
        if axis not in ('x', 'y'):
            raise ValueError("snap candidate axis must be 'x' or 'y'")
        object.__setattr__(self, 'axis', axis)
        object.__setattr__(self, 'position', _finite(self.position, 'snap position'))


def screen_threshold_to_doc(pixels, scale):
    """Convert a screen-space threshold (logical points) to document units."""
    scale = _finite(scale, 'scale')
    if scale <= 0:
        raise ValueError('scale must be greater than 0')
    return max(0.0, float(pixels)) / scale


def snapping_candidates(page_width, page_height, layers=(), exclude_ids=(), grid=0.0):
    """All snap positions: page edges/centre, other layer bounds, optional grid.

    Layers are compared by their *rotated* axis-aligned bounds so snapping
    matches what the operator sees. ``exclude_ids`` drops the dragged layer(s)
    from the candidate set.
    """
    page_width = _finite(page_width, 'page width')
    page_height = _finite(page_height, 'page height')
    excluded = set(exclude_ids or ())
    candidates = []
    for position in (0.0, page_width / 2.0, page_width):
        candidates.append(SnapCandidate('x', position, 'page'))
    for position in (0.0, page_height / 2.0, page_height):
        candidates.append(SnapCandidate('y', position, 'page'))
    grid = max(0.0, _finite(grid or 0.0, 'grid'))
    if grid > 0:
        step = grid
        position = step
        while position < page_width - 1e-9:
            candidates.append(SnapCandidate('x', position, 'grid'))
            position += step
        position = step
        while position < page_height - 1e-9:
            candidates.append(SnapCandidate('y', position, 'grid'))
            position += step
    for layer in layers:
        if _layer_value(layer, 'id', None) in excluded:
            continue
        bounds = selection_bounds([layer])
        if bounds is None:
            continue
        left, top, width, height = bounds
        candidates.append(SnapCandidate('x', left, 'layer'))
        candidates.append(SnapCandidate('x', left + width / 2.0, 'layer'))
        candidates.append(SnapCandidate('x', left + width, 'layer'))
        candidates.append(SnapCandidate('y', top, 'layer'))
        candidates.append(SnapCandidate('y', top + height / 2.0, 'layer'))
        candidates.append(SnapCandidate('y', top + height, 'layer'))
    return candidates


def snap_value(value, candidates, tolerance):
    """Snap one scalar to the nearest candidate within ``tolerance``.

    Returns ``(snapped_value, candidate_or_None)``; the value is unchanged when
    no candidate is close enough.
    """
    value = float(value)
    tolerance = max(0.0, float(tolerance))
    nearest = None
    nearest_delta = None
    for candidate in candidates:
        delta = abs(candidate.position - value)
        if delta <= tolerance and (nearest_delta is None or delta < nearest_delta):
            nearest = candidate
            nearest_delta = delta
    if nearest is None:
        return (value, None)
    return (nearest.position, nearest)


def _best_anchor_snap(x_or_y, size, axis_candidates, tolerance):
    """Best snap for a moving rect on one axis; returns ``(delta, candidate)``."""
    nearest_delta = None
    nearest_candidate = None
    for offset in (0.0, size / 2.0, size):
        for candidate in axis_candidates:
            delta = candidate.position - (x_or_y + offset)
            if abs(delta) <= tolerance and (nearest_delta is None
                                            or abs(delta) < abs(nearest_delta)):
                nearest_delta = delta
                nearest_candidate = candidate
    if nearest_candidate is None:
        return (0.0, None)
    return (nearest_delta, nearest_candidate)


def snap_rect(x, y, width, height, candidates, tolerance, exclude_ids=None):
    """Snap a moving rectangle's edges/centre on both axes.

    Returns ``(x, y, guides)`` where ``guides`` is the list of applied
    :class:`SnapCandidate` objects (for drawing alignment guides).
    """
    tolerance = max(0.0, float(tolerance))
    x_candidates = [c for c in candidates if c.axis == 'x']
    y_candidates = [c for c in candidates if c.axis == 'y']
    delta_x, guide_x = _best_anchor_snap(float(x), float(width), x_candidates, tolerance)
    delta_y, guide_y = _best_anchor_snap(float(y), float(height), y_candidates, tolerance)
    guides = [guide for guide in (guide_x, guide_y) if guide is not None]
    return (float(x) + delta_x, float(y) + delta_y, guides)


def snap_resize_rect(x, y, width, height, handle, candidates, tolerance):
    """Snap only the dragged edge(s) of a resize gesture."""
    tolerance = max(0.0, float(tolerance))
    x_candidates = [c for c in candidates if c.axis == 'x']
    y_candidates = [c for c in candidates if c.axis == 'y']
    x, y = float(x), float(y)
    width, height = float(width), float(height)
    handle = str(handle or '')
    if 'e' in handle:
        edge = x + width
        snapped, candidate = snap_value(edge, x_candidates, tolerance)
        width = snapped - x
    elif 'w' in handle:
        edge = x
        snapped, candidate = snap_value(edge, x_candidates, tolerance)
        width += x - snapped
        x = snapped
    if 's' in handle:
        edge = y + height
        snapped, candidate = snap_value(edge, y_candidates, tolerance)
        height = snapped - y
    elif 'n' in handle:
        edge = y
        snapped, candidate = snap_value(edge, y_candidates, tolerance)
        height += y - snapped
        y = snapped
    return (x, y, width, height)


# ---------------------------------------------------------------------------
# Direct crop mode: pan / zoom mapping
# ---------------------------------------------------------------------------

DEFAULT_CROP = {'x': 0.5, 'y': 0.5, 'zoom': 1.0}
MIN_CROP_ZOOM = 1.0
MAX_CROP_ZOOM = 8.0


def _normalise_crop(crop):
    data = dict(DEFAULT_CROP)
    if isinstance(crop, dict):
        for key in ('x', 'y'):
            try:
                data[key] = clamp(float(crop.get(key, 0.5)), 0.0, 1.0)
            except (TypeError, ValueError):
                pass
        try:
            data['zoom'] = max(MIN_CROP_ZOOM, float(crop.get('zoom', 1.0)))
        except (TypeError, ValueError):
            pass
    return data


def cover_window(image_width, image_height, layer_width, layer_height, zoom=1.0):
    """Normalised ``(width, height)`` of the source window that covers the layer.

    Mirrors the v2 renderer's cover crop: at ``zoom == 1`` the smaller axis is
    fully used and the other axis is cropped; larger zoom shrinks the window.
    """
    image_width = _finite(image_width, 'image width')
    image_height = _finite(image_height, 'image height')
    layer_width = _finite(layer_width, 'layer width')
    layer_height = _finite(layer_height, 'layer height')
    zoom = max(MIN_CROP_ZOOM, _finite(zoom, 'zoom'))
    if min(image_width, image_height, layer_width, layer_height) <= 0:
        raise ValueError('image and layer dimensions must be positive')
    scale = max(layer_width / image_width, layer_height / image_height)
    window_width = clamp((layer_width / scale) / image_width / zoom, 0.0, 1.0)
    window_height = clamp((layer_height / scale) / image_height / zoom, 0.0, 1.0)
    return (window_width, window_height)


def crop_window(crop, image_size, layer_size):
    """Normalised source rect ``(x, y, width, height)`` shown by a crop setting."""
    data = _normalise_crop(crop)
    window_width, window_height = cover_window(
        *_image_layer_sizes(image_size, layer_size), data['zoom'])
    return (data['x'] - window_width / 2.0,
            data['y'] - window_height / 2.0,
            window_width, window_height)


def _image_layer_sizes(image_size, layer_size):
    if len(image_size) != 2 or len(layer_size) != 2:
        raise ValueError('image_size and layer_size must be (width, height) pairs')
    return (image_size[0], image_size[1], layer_size[0], layer_size[1])


def pan_crop(crop, delta_x, delta_y, image_size, layer_size, zoom=None):
    """Map a document-space drag in direct crop mode to a new crop centre.

    Dragging the *photo* right/down moves the content with the pointer, so the
    normalised crop centre moves the opposite way. The sensitivity accounts for
    the current cover window and zoom (normalised units per document pixel), so
    the visible photo follows the pointer 1:1.
    """
    data = _normalise_crop(crop)
    if zoom is not None:
        data['zoom'] = max(MIN_CROP_ZOOM, _finite(zoom, 'zoom'))
    image_width, image_height, layer_width, layer_height = _image_layer_sizes(
        image_size, layer_size)
    window_width, window_height = cover_window(
        image_width, image_height, layer_width, layer_height, data['zoom'])
    data['x'] = clamp(data['x'] - float(delta_x) * window_width / layer_width, 0.0, 1.0)
    data['y'] = clamp(data['y'] - float(delta_y) * window_height / layer_height, 0.0, 1.0)
    return data


def zoom_crop(crop, factor, min_zoom=MIN_CROP_ZOOM, max_zoom=MAX_CROP_ZOOM):
    """Multiply the crop zoom (wheel / zoom control), keeping the crop centre."""
    data = _normalise_crop(crop)
    factor = _finite(factor, 'zoom factor')
    if factor <= 0:
        raise ValueError('zoom factor must be greater than 0')
    min_zoom = max(MIN_CROP_ZOOM, float(min_zoom))
    max_zoom = max(min_zoom, float(max_zoom))
    data['zoom'] = clamp(data['zoom'] * factor, min_zoom, max_zoom)
    return data


def crop_zoom_for_wheel(crop, wheel_steps, step_factor=1.15,
                        min_zoom=MIN_CROP_ZOOM, max_zoom=MAX_CROP_ZOOM):
    """Convenience mapping for Kivy ``mouse_scroll`` deltas in crop mode."""
    steps = int(wheel_steps or 0)
    if not steps:
        return _normalise_crop(crop)
    factor = float(step_factor) ** steps
    return zoom_crop(crop, factor, min_zoom=min_zoom, max_zoom=max_zoom)
