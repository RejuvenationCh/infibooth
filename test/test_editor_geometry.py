"""Pure geometry math for the layered layout editor (no Kivy, no I/O).

Covers document<->screen transforms at multiple zoom/window sizes,
inverse-rotation hit testing, rotated corners/handles, selection bounds,
aspect-locked and rotated resize, snapping with a screen-space threshold, and
direct crop-mode pan/zoom mapping.
"""

import math
from types import SimpleNamespace

import pytest

from libs import editor_geometry as geo


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _layer(x, y, width, height, rotation=0.0, **extra):
    data = {'x': x, 'y': y, 'width': width, 'height': height, 'rotation': rotation}
    data.update(extra)
    return SimpleNamespace(**data)


def _close(actual, expected, tol=1e-6):
    assert actual == pytest.approx(expected, abs=tol)


def _close_pair(actual, expected, tol=1e-6):
    _close(actual[0], expected[0], tol)
    _close(actual[1], expected[1], tol)


def _close_rect(actual, expected, tol=1e-6):
    assert len(actual) == 4
    for got, want in zip(actual, expected):
        _close(got, want, tol)


# ---------------------------------------------------------------------------
# View transform / fit
# ---------------------------------------------------------------------------

TERMINALS = [(360, 640), (800, 600), (1512, 982), (1024, 768), (2560, 1440)]
DOCUMENTS = [(600, 1800), (1800, 1200), (1200, 1800), (333, 777)]


@pytest.mark.parametrize('view_size', TERMINALS)
@pytest.mark.parametrize('doc_size', DOCUMENTS)
def test_fit_transform_centres_document_and_roundtrips(view_size, doc_size):
    transform = geo.fit_transform(doc_size[0], doc_size[1], *view_size, margin=12)
    # The document is fully visible inside the view (with the margin).
    left, bottom = transform.doc_to_view(0, doc_size[1])
    right, top = transform.doc_to_view(doc_size[0], 0)
    assert left >= 12 - 1e-9 and bottom >= 12 - 1e-9
    assert right <= view_size[0] - 12 + 1e-9
    assert top <= view_size[1] - 12 + 1e-9
    # Centred: equal margins on both axes.
    _close(left, view_size[0] - right)
    _close(bottom, view_size[1] - top)
    assert transform.scale > 0
    # Round trips for several document points.
    for point in ((0, 0), (doc_size[0], doc_size[1]), (doc_size[0] / 3, doc_size[1] / 7)):
        _close_pair(transform.view_to_doc(*transform.doc_to_view(*point)), point)


def test_fit_transform_uses_logical_window_size_only():
    """Retina independence: identical logical sizes give identical math."""
    first = geo.fit_transform(600, 1800, 800, 600, margin=10)
    second = geo.fit_transform(600, 1800, 800, 600, margin=10)
    assert first == second
    # A doubled "physical" canvas must not be folded into the transform: the caller
    # passes logical points and the pure math stays in those units.
    _close(first.scale, 580 / 1800 if 580 / 1800 < 780 / 600 else 780 / 600)


@pytest.mark.parametrize('scale', [0.1, 0.5, 1.0, 2.0, 3.75])
def test_doc_rect_view_rect_roundtrip_at_multiple_zooms(scale):
    transform = geo.ViewTransform(scale=scale, offset=(40, 70), document_size=(600, 1800))
    rect = (12.5, 33.0, 210.0, 415.0)
    view_rect = transform.doc_rect_to_view(*rect)
    _close_rect(transform.view_rect_to_doc(*view_rect), rect)
    # Kivy view space is bottom-left origin: the document top-left is at the top.
    view_x, view_y, view_w, view_h = view_rect
    _close(view_x, 40 + rect[0] * scale)
    _close(view_y, 70 + (1800 - rect[1] - rect[3]) * scale)
    _close(view_w, rect[2] * scale)
    _close(view_h, rect[3] * scale)


def test_view_transform_translate_and_zoom_about_anchor():
    transform = geo.ViewTransform(scale=0.5, offset=(10, 20), document_size=(600, 1800))
    moved = transform.translated(30, -40)
    _close(moved.offset_x, 40)
    _close(moved.offset_y, -20)
    anchor_view = (200.0, 300.0)
    anchor_doc = transform.view_to_doc(*anchor_view)
    zoomed = transform.scaled(2.0, anchor_view=anchor_view)
    _close(zoomed.scale, 1.0)
    _close_pair(zoomed.view_to_doc(*anchor_view), anchor_doc)
    # The same anchor point stays fixed for an arbitrary zoom factor.
    other = transform.scaled(0.25, anchor_view=anchor_view)
    _close_pair(other.view_to_doc(*anchor_view), anchor_doc)


def test_fit_transform_min_scale_and_empty_documents():
    transform = geo.fit_transform(10000, 10000, 10, 10, margin=5)
    assert transform.scale > 0
    with pytest.raises(ValueError):
        geo.fit_transform(0, 100, 100, 100)
    with pytest.raises(ValueError):
        geo.fit_transform(100, 100, 0, 100)
    with pytest.raises(ValueError):
        geo.ViewTransform(scale=0, offset=(0, 0), document_size=(10, 10))


# ---------------------------------------------------------------------------
# Rotation math
# ---------------------------------------------------------------------------

def test_rotate_point_clockwise_in_screen_coordinates():
    # +y points down, so a positive angle is clockwise on screen.
    _close_pair(geo.rotate_point(110, 100, 100, 100, 90), (100, 110))
    _close_pair(geo.rotate_point(100, 110, 100, 100, 90), (90, 100))
    _close_pair(geo.rotate_point(100, 110, 100, 100, -90), (110, 100))
    _close_pair(geo.rotate_point(137, 241, 100, 100, 0), (137, 241))
    # 360 and full turns are identity; centre is invariant.
    _close_pair(geo.rotate_point(137, 241, 100, 100, 360), (137, 241))
    _close_pair(geo.rotate_point(100, 100, 100, 100, 123), (100, 100))


def test_rotated_corners_and_centre_invariant():
    rect = (100, 50, 200, 100)  # centre (200, 100)
    assert geo.rotated_corners(*rect, 0) == ((100, 50), (300, 50), (300, 150), (100, 150))
    for angle in (17, 90, 180, 270, -45):
        corners = geo.rotated_corners(*rect, angle)
        centre = geo.rect_centre(*rect)
        for corner in corners:
            assert math.dist(corner, centre) == pytest.approx(math.hypot(100, 50))
        # Rotating about the centre does not move the centre.
        _close_pair(geo.rotated_centre(*rect, angle), centre)


def test_rotated_90_corners_are_exact():
    corners = geo.rotated_corners(100, 50, 200, 100, 90)
    # Doc: top-left (100,50) about (200,100) -> (250, 0); top-right (300,50) -> (250, 200).
    _close_pair(corners[0], (250, 0))
    _close_pair(corners[1], (250, 200))
    _close_pair(corners[2], (150, 200))
    _close_pair(corners[3], (150, 0))


def test_inverse_rotation_point_hit_testing():
    rect = (0, 0, 100, 20, 90)  # rotated 90 deg about (50, 10) => x 40..60, y -40..60
    assert geo.point_in_layer(*rect, 50, -30) is True
    assert geo.point_in_layer(*rect, 50, 30) is True
    # Inside the unrotated bounds but outside the rotated rectangle.
    assert geo.point_in_layer(*rect, 5, 5) is False
    assert geo.point_in_layer(*rect, 95, 5) is False
    # Boundary counts as inside.
    assert geo.point_in_layer(*rect, 40, 0) is True
    assert geo.point_in_layer(*rect, 60, 0) is True
    # Unrotated behaves like a plain rectangle.
    assert geo.point_in_layer(10, 20, 100, 50, 0, 10, 20) is True
    assert geo.point_in_layer(10, 20, 100, 50, 0, 9.9, 20) is False


def test_topmost_layer_hit_testing_prefers_upper_and_skips_hidden():
    layers = [
        _layer(0, 0, 100, 100),
        _layer(20, 20, 100, 100),
        _layer(40, 40, 100, 100, visible=False),
        _layer(60, 60, 100, 100, rotation=90),
    ]
    assert geo.topmost_layer_at(layers, 30, 30) == 1
    assert geo.topmost_layer_at(layers, 5, 5) == 0
    assert geo.topmost_layer_at(layers, 45, 45) == 1  # hidden #2 ignored
    assert geo.topmost_layer_at(layers, 100, 100) == 3  # rotated layer covers it
    assert geo.topmost_layer_at(layers, 500, 500) is None


# ---------------------------------------------------------------------------
# Handles
# ---------------------------------------------------------------------------

def test_handle_positions_unrotated():
    handles = geo.handle_positions(100, 50, 200, 100, 0, rotation_handle_distance=40)
    expected = {
        'nw': (100, 50), 'n': (200, 50), 'ne': (300, 50), 'e': (300, 100),
        'se': (300, 150), 's': (200, 150), 'sw': (100, 150), 'w': (100, 100),
        'rotate': (200, 10),
    }
    assert set(handles) == set(expected)
    for name, point in expected.items():
        _close_pair(handles[name], point)


def test_handle_positions_rotate_with_layer():
    handles = geo.handle_positions(100, 50, 200, 100, 90, rotation_handle_distance=40)
    _close_pair(handles['nw'], (250, 0))
    _close_pair(handles['n'], (250, 100))
    _close_pair(handles['se'], (150, 200))
    _close_pair(handles['s'], (150, 100))
    # Rotation handle stays outside the top edge in the rotated frame.
    _close_pair(handles['rotate'], (290, 100))


@pytest.mark.parametrize('rotation', [0, 30, 90, -45, 180])
def test_handle_hit_testing_tracks_rotation(rotation):
    rect = (100, 50, 200, 100)
    handles = geo.handle_positions(*rect, rotation, rotation_handle_distance=40)
    for name, point in handles.items():
        assert geo.handle_at(*rect, point[0], point[1], rotation,
                             tolerance=0.01, rotation_handle_distance=40) == name
    # A point near the unrotated east handle is not the east handle after rotation,
    # unless the rotated position happens to be measured there.
    assert geo.handle_at(*rect, 299, 101, 90, tolerance=1.0,
                         rotation_handle_distance=40) is None


def test_handle_at_returns_none_outside_tolerance():
    rect = (0, 0, 100, 100)
    assert geo.handle_at(*rect, 2, 2, 0, tolerance=0.5) is None
    assert geo.handle_at(*rect, 2, 2, 0, tolerance=3) == 'nw'


# ---------------------------------------------------------------------------
# Selection bounds
# ---------------------------------------------------------------------------

def test_selection_bounds_single_and_rotated():
    layer = _layer(100, 50, 200, 100, rotation=0)
    _close_rect(geo.selection_bounds([layer]), (100, 50, 200, 100))
    rotated = _layer(100, 50, 200, 100, rotation=90)
    # bbox of the rotated corners (250,0),(250,200),(150,200),(150,0)
    _close_rect(geo.selection_bounds([rotated]), (150, 0, 100, 200))
    assert geo.selection_bounds([]) is None


def test_selection_bounds_union_of_multiple_layers():
    layers = [
        _layer(0, 0, 100, 50),
        _layer(200, 150, 100, 100),
        _layer(50, 300, 20, 20, rotation=45),
    ]
    bounds = geo.selection_bounds(layers)
    assert bounds is not None
    left, top, width, height = bounds
    assert left <= 0 and top <= 0
    assert left + width >= 300 and top + height >= 324
    # A union never shrinks the axis-aligned extent of any layer.
    for layer in layers:
        b = geo.selection_bounds([layer])
        assert left <= b[0] + 1e-9 and top <= b[1] + 1e-9
        assert left + width >= b[0] + b[2] - 1e-9
        assert top + height >= b[1] + b[3] - 1e-9


def test_selection_bounds_accepts_dict_layers():
    bounds = geo.selection_bounds([{'x': 5, 'y': 6, 'width': 7, 'height': 8, 'rotation': 0}])
    _close_rect(bounds, (5, 6, 7, 8))


# ---------------------------------------------------------------------------
# Resize math
# ---------------------------------------------------------------------------

def test_resize_each_handle_without_aspect():
    rect = (100, 50, 200, 100)

    def resized(handle, dx, dy, **kwargs):
        return geo.resize_rect(*rect, handle=handle, dx=dx, dy=dy, **kwargs)

    _close_rect(resized('e', 30, 0), (100, 50, 230, 100))
    _close_rect(resized('w', 30, 0), (130, 50, 170, 100))
    _close_rect(resized('s', 0, 20), (100, 50, 200, 120))
    _close_rect(resized('n', 0, 20), (100, 70, 200, 80))
    _close_rect(resized('se', 30, 20), (100, 50, 230, 120))
    _close_rect(resized('nw', 10, 15), (110, 65, 190, 85))
    _close_rect(resized('ne', -20, 10), (100, 60, 180, 90))
    _close_rect(resized('sw', 25, -15), (125, 50, 175, 85))


def test_resize_clamps_to_minimum_size_at_the_anchor_edge():
    rect = (100, 50, 200, 100)
    _close_rect(geo.resize_rect(*rect, handle='w', dx=500, dy=0, min_width=20),
                (280, 50, 20, 100))
    _close_rect(geo.resize_rect(*rect, handle='e', dx=-500, dy=0, min_width=20),
                (100, 50, 20, 100))
    _close_rect(geo.resize_rect(*rect, handle='n', dx=0, dy=500, min_height=10),
                (100, 140, 200, 10))
    _close_rect(geo.resize_rect(*rect, handle='s', dx=0, dy=-500, min_height=10),
                (100, 50, 200, 10))


def test_aspect_locked_resize_corner_preserves_ratio_around_opposite_corner():
    rect = (100, 50, 200, 100)  # aspect 2.0
    new = geo.resize_rect(*rect, handle='se', dx=40, dy=0, aspect=2.0)
    _close(new[2] / new[3], 2.0)
    _close_rect(new, (100, 50, 240, 120))
    # North-west corner stays anchored.
    _close_pair((new[0], new[1]), (100, 50))


def test_aspect_locked_resize_edge_keeps_opposite_edge_and_centre_line():
    rect = (100, 50, 200, 100)  # centre (200, 100)
    new = geo.resize_rect(*rect, handle='e', dx=40, dy=0, aspect=2.0)
    _close(new[2] / new[3], 2.0)
    _close(new[0], 100)                # west edge fixed
    _close(new[1] + new[3] / 2, 100)   # vertically centred on the old centre
    new_north = geo.resize_rect(*rect, handle='n', dx=0, dy=-40, aspect=2.0)
    _close(new_north[2] / new_north[3], 2.0)
    _close(new_north[1] + new_north[3], 150)  # south edge fixed
    _close(new_north[0] + new_north[2] / 2, 200)


def test_rotated_resize_anchors_the_opposite_edge_in_document_space():
    rect = (100, 50, 200, 100)
    rotation = 90
    old_corners = geo.rotated_corners(*rect, rotation)
    # Drag the rotated east handle 40 doc px "down" (local +x after 90 deg rotation).
    new = geo.resize_rotated_rect(*rect, rotation=rotation, handle='e',
                                  dx=0, dy=40)
    assert new[2] > rect[2]  # width grew
    _close(new[3], rect[3])
    # West-edge midpoint in the rotated frame must stay put.
    old_west_mid = _edge_midpoint(old_corners, 'west')
    new_corners = geo.rotated_corners(*new, rotation)
    _close_pair(_edge_midpoint(new_corners, 'west'), old_west_mid, 1e-6)


def test_rotated_resize_with_no_rotation_is_plain_resize():
    rect = (100, 50, 200, 100)
    _close_rect(geo.resize_rotated_rect(*rect, rotation=0, handle='se', dx=25, dy=-10),
                geo.resize_rect(*rect, handle='se', dx=25, dy=-10))


def _edge_midpoint(corners, edge):
    # corners: top-left, top-right, bottom-right, bottom-left (rotated doc points)
    if edge == 'west':
        return ((corners[0][0] + corners[3][0]) / 2, (corners[0][1] + corners[3][1]) / 2)
    raise AssertionError(edge)


# ---------------------------------------------------------------------------
# Rotation drag
# ---------------------------------------------------------------------------

def test_angle_from_centre_and_rotation_delta():
    _close(geo.angle_from_centre(0, 0, 10, 0), 0)
    _close(geo.angle_from_centre(0, 0, 0, 10), 90)      # below centre = clockwise
    _close(geo.angle_from_centre(0, 0, -10, 0), 180)
    _close(geo.angle_from_centre(0, 0, 0, -10), -90)
    _close(geo.rotation_delta(0, -10, 10, 0), 90)        # top -> right = +90 clockwise
    _close(geo.rotation_delta(10, 0, 0, -10), -90)
    _close(geo.normalise_angle(370), 10)
    _close(geo.normalise_angle(-370), -10)
    _close(geo.normalise_angle(540), 180)
    _close(geo.normalise_angle(-540), 180)


def test_rotation_drag_from_handle_keeps_radius_and_updates_angle():
    rect = (100, 50, 200, 100)
    handle = geo.handle_positions(*rect, 0, rotation_handle_distance=40)['rotate']
    centre = geo.rect_centre(*rect)
    _close_pair(handle, (200, 10))
    _close(geo.angle_from_centre(*centre, *handle), -90)
    # Dragging the rotation handle to the right of the centre rotates +90.
    _close(geo.rotation_delta(*handle, 240, 100, *centre), 90)


# ---------------------------------------------------------------------------
# Snapping
# ---------------------------------------------------------------------------

def test_snapping_candidates_page_grid_and_layers():
    layers = [
        _layer(10, 20, 100, 50),
        _layer(200, 100, 100, 50, rotation=90),  # bbox x 225..275, y 75..175
        _layer(0, 0, 10, 10, id='skip'),
    ]
    candidates = geo.snapping_candidates(600, 600, layers, exclude_ids=('skip',), grid=50)
    xs = {(round(c.position, 6), c.kind) for c in candidates if c.axis == 'x'}
    ys = {(round(c.position, 6), c.kind) for c in candidates if c.axis == 'y'}
    assert (0.0, 'page') in xs and (300.0, 'page') in xs and (600.0, 'page') in xs
    assert (10.0, 'layer') in xs        # unrotated layer left edge
    assert (110.0, 'layer') in xs       # unrotated layer right edge
    assert (60.0, 'layer') in xs        # unrotated layer centre
    assert (225.0, 'layer') in xs       # rotated layer bbox left
    assert (250.0, 'layer') in xs       # rotated layer bbox centre
    assert (275.0, 'layer') in xs       # rotated layer bbox right
    assert (50.0, 'grid') in xs and (550.0, 'grid') in xs
    # The excluded layer contributes no layer candidates of its own.
    assert (10.0, 'layer') not in [(round(c.position, 6), c.kind)
                                   for c in candidates if c.axis == 'y']
    assert (20.0, 'layer') in ys        # unrotated layer top edge
    assert (45.0, 'layer') in ys        # unrotated layer centre
    assert (70.0, 'layer') in ys        # unrotated layer bottom edge
    assert (75.0, 'layer') in ys        # rotated layer bbox top
    assert (125.0, 'layer') in ys       # rotated layer bbox centre
    assert (175.0, 'layer') in ys       # rotated layer bbox bottom
    assert (300.0, 'grid') in ys


def test_screen_threshold_converts_to_document_units():
    _close(geo.screen_threshold_to_doc(8, 0.5), 16)
    _close(geo.screen_threshold_to_doc(8, 2.0), 4)
    with pytest.raises(ValueError):
        geo.screen_threshold_to_doc(8, 0)


def test_snap_value_picks_nearest_candidate_within_tolerance():
    candidates = [geo.SnapCandidate('x', 100), geo.SnapCandidate('x', 120)]
    assert geo.snap_value(103, candidates, tolerance=5)[0] == pytest.approx(100)
    assert geo.snap_value(117, candidates, tolerance=5)[0] == pytest.approx(120)
    assert geo.snap_value(103, candidates, tolerance=5)[1] is not None
    assert geo.snap_value(105.1, candidates, tolerance=5)[0] == pytest.approx(105.1)
    assert geo.snap_value(105.1, candidates, tolerance=5)[1] is None


def test_snap_rect_moving_layer_edges_and_centre():
    candidates = geo.snapping_candidates(600, 600)
    # Left edge within tolerance of the page left edge.
    x, y, guides = geo.snap_rect(2, 300, 100, 100, candidates, tolerance=5)
    _close(x, 0)
    # Right edge snaps to the page right edge.
    x, y, guides = geo.snap_rect(497, 300, 100, 100, candidates, tolerance=5)
    _close(x, 500)
    # Centre snaps to the page centre.
    x, y, guides = geo.snap_rect(247, 298, 100, 100, candidates, tolerance=5)
    _close(x, 250)
    _close(y, 300)
    # Outside the tolerance nothing moves and no guides are returned.
    x, y, guides = geo.snap_rect(20, 400, 100, 100, candidates, tolerance=5)
    _close(x, 20)
    _close(y, 400)
    assert guides == []


def test_snap_resize_dragged_edge_only():
    candidates = geo.snapping_candidates(600, 600)
    rect = geo.snap_resize_rect(100, 100, 200, 100, handle='e', candidates=candidates,
                                tolerance=5)
    assert rect[2] == pytest.approx(200)  # right edge 300 is a page centre candidate
    _close_rect(rect, (100, 100, 200, 100))
    # 496 + 100 = 596 -> right edge snaps to 600 -> x stays, width 500.
    rect = geo.snap_resize_rect(100, 100, 496, 100, handle='e', candidates=candidates,
                                tolerance=5)
    _close_rect(rect, (100, 100, 500, 100))
    # West edge snaps to the page centre.
    rect = geo.snap_resize_rect(297, 100, 200, 100, handle='w', candidates=candidates,
                                tolerance=5)
    _close_rect(rect, (300, 100, 197, 100))


def test_snapping_uses_rotated_layer_bounds():
    rotated = _layer(100, 100, 200, 100, rotation=90)  # bbox x 150..250, y 50..250
    candidates = geo.snapping_candidates(600, 600, [rotated])
    layer_xs = [c.position for c in candidates if c.axis == 'x' and c.kind == 'layer']
    assert 150 in layer_xs and 250 in layer_xs
    layer_ys = [c.position for c in candidates if c.axis == 'y' and c.kind == 'layer']
    assert 50 in layer_ys and 250 in layer_ys


# ---------------------------------------------------------------------------
# Page clamping
# ---------------------------------------------------------------------------

def test_clamp_rect_to_page_keeps_rect_inside():
    _close_rect(geo.clamp_rect_to_page(-10, 50, 200, 100, 600, 600), (0, 50, 200, 100))
    _close_rect(geo.clamp_rect_to_page(550, 560, 200, 100, 600, 600), (400, 500, 200, 100))
    _close_rect(geo.clamp_rect_to_page(10, 10, 5000, 5000, 600, 600), (0, 0, 600, 600))


# ---------------------------------------------------------------------------
# Direct crop-mode pan/zoom mapping
# ---------------------------------------------------------------------------

def test_cover_window_normalized_size():
    # Image and layer share the aspect ratio: the cover window is the full image.
    _close_pair(geo.cover_window(400, 600, 300, 450, 1.0), (1.0, 1.0))
    _close_pair(geo.cover_window(400, 600, 300, 450, 2.0), (0.5, 0.5))
    # Wide image in a square slot: height-limited cover window (half the width).
    _close_pair(geo.cover_window(800, 400, 300, 300, 1.0), (0.5, 1.0))
    _close_pair(geo.cover_window(800, 400, 300, 300, 2.0), (0.25, 0.5))
    # Tall image in a square slot: width-limited.
    _close_pair(geo.cover_window(400, 800, 300, 300, 1.0), (1.0, 0.5))


def test_pan_crop_drag_moves_crop_opposite_to_the_pointer():
    crop = {'x': 0.5, 'y': 0.5, 'zoom': 1.0}
    # Wide image (normalized cover window 0.5 x 1.0) in a 300x300 layer.
    moved = geo.pan_crop(crop, 30, -15, image_size=(800, 400), layer_size=(300, 300))
    _close(moved['x'], 0.5 - 30 * 0.5 / 300)
    _close(moved['y'], 0.5 + 15 * 1.0 / 300)
    # Dragging back restores the centre (round trip).
    restored = geo.pan_crop(moved, -30, 15, image_size=(800, 400), layer_size=(300, 300))
    _close(restored['x'], 0.5)
    _close(restored['y'], 0.5)
    # Zoom scales the pan sensitivity: at zoom 2 the normalized window halves.
    zoomed = geo.pan_crop({'x': 0.5, 'y': 0.5, 'zoom': 2.0}, 30, 0,
                          image_size=(800, 400), layer_size=(300, 300))
    _close(zoomed['x'], 0.5 - 30 * 0.25 / 300)


def test_pan_crop_clamps_to_normalized_bounds():
    crop = {'x': 0.05, 'y': 0.95, 'zoom': 1.0}
    moved = geo.pan_crop(crop, 300, -300, image_size=(400, 400), layer_size=(300, 300))
    assert moved['x'] == 0.0
    assert moved['y'] == 1.0


def test_zoom_crop_keeps_centre_and_clamps_range():
    crop = {'x': 0.3, 'y': 0.7, 'zoom': 1.0}
    zoomed = geo.zoom_crop(crop, 2.0)
    _close(zoomed['x'], 0.3)
    _close(zoomed['y'], 0.7)
    _close(zoomed['zoom'], 2.0)
    assert geo.zoom_crop(crop, 0.1)['zoom'] == 1.0
    assert geo.zoom_crop(crop, 1000.0)['zoom'] == 8.0


def test_crop_window_returns_normalized_source_rect():
    x0, y0, width, height = geo.crop_window(
        {'x': 0.5, 'y': 0.5, 'zoom': 2.0}, image_size=(800, 400), layer_size=(300, 300))
    _close(width, 0.25)
    _close(height, 0.5)
    _close(x0, 0.5 - 0.125)
    _close(y0, 0.5 - 0.25)


# ---------------------------------------------------------------------------
# Rect helpers
# ---------------------------------------------------------------------------

def test_rect_helpers():
    _close_pair(geo.rect_centre(10, 20, 100, 50), (60, 45))
    _close_pair(geo.rect_corners(10, 20, 100, 50)[0], (10, 20))
    _close_pair(geo.rect_corners(10, 20, 100, 50)[2], (110, 70))
    _close(geo.rects_intersect(0, 0, 100, 100, 50, 50, 100, 100), True)
    _close(geo.rects_intersect(0, 0, 100, 100, 101, 0, 100, 100), False)
