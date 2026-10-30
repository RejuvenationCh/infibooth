"""Bounded layout validation: audit finding 1 (impossible capture source indices).

Regression suite for the audit finding where a one-slot layout with
``source: 1000000000000`` passed the integer check and then made the dense-source
check iterate toward a trillion indices (CPU/memory exhaustion reachable from the
template save/preview routes).

Guarantees asserted here:
- validation does O(number of slots) work and never iterates to ``max(source)``;
- hostile source indices are rejected immediately with clear errors;
- slot count, capture count and artwork/reference sizes are bounded;
- legacy templates and realistic layouts (6 slots/3 sources, 50-slot strip,
  shipped strip/fullpage) stay valid;
- ``get_capture_count`` never hands a hostile count to preview/dummy loops.
"""

import json
import os
import subprocess
import sys
import time

import cv2
import numpy as np
import pytest

from libs import layout_schema
from libs.template_collage import TemplateCollage


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES_DIR = os.path.join(REPO_ROOT, 'templates')

HOSTILE_SOURCE = 10 ** 12


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def write_layout(tmp_path, layout, filename='layout.json'):
    path = tmp_path / filename
    path.write_text(json.dumps(layout), encoding='utf-8')
    return str(path)


def write_image(path, image):
    path = str(path)
    assert cv2.imwrite(path, image), f'cv2.imwrite failed for {path}'
    return path


def hostile_layout(source=HOSTILE_SOURCE, schema_version=2):
    document = {
        'name': 'Hostile Source',
        'page': {'width': 600, 'height': 600},
        'photos': [{'x': 0, 'y': 0, 'width': 100, 'height': 100, 'source': source}],
    }
    if schema_version is not None:
        document['schema_version'] = schema_version
    return document


def grid_layout(slot_count, capture_count, name='Grid'):
    """Grid layout with ``slot_count`` slots sharing ``capture_count`` captures."""
    photos = []
    columns = 8
    for index in range(slot_count):
        row, column = divmod(index, columns)
        photos.append({
            'x': 10 + column * 120,
            'y': 10 + row * 120,
            'width': 100,
            'height': 100,
            'source': index % capture_count,
        })
    return {
        'schema_version': 2,
        'name': name,
        'page': {'width': 10000, 'height': 10000},
        'photos': photos,
    }


def six_slot_three_source_layout():
    sources = [0, 1, 2, 0, 1, 2]
    photos = []
    for index, source in enumerate(sources):
        row, column = divmod(index, 2)
        photos.append({
            'x': 10 + column * 290,
            'y': 10 + row * 590,
            'width': 290,
            'height': 560,
            'source': source,
        })
    return {
        'schema_version': 2,
        'name': 'Six Up',
        'page': {'width': 600, 'height': 1800},
        'photos': photos,
    }


def fifty_slot_legacy_strip():
    """A realistic 50-photo legacy v1 strip (no schema_version/source fields)."""
    photos = []
    for index in range(50):
        row, column = divmod(index, 2)
        photos.append({
            'x': 10 + column * 195,
            'y': 10 + row * 100,
            'width': 180,
            'height': 92,
        })
    return {
        'name': 'Fifty Strip',
        'page': {'width': 400, 'height': 2600},
        'photos': photos,
    }


# ---------------------------------------------------------------------------
# Audit finding 1: the 1e12-source hang regression
# ---------------------------------------------------------------------------

SUBPROCESS_SCRIPT = '''
import json
import time
from libs import layout_schema

# Fallback keeps the pre-fix code path runnable: before the bounds exist the
# validator hangs below (that is the audit finding this regression reproduces).
max_captures = getattr(layout_schema, "MAX_CAPTURES", 64)

document = {
    "schema_version": 2,
    "name": "Hostile Source",
    "page": {"width": 600, "height": 600},
    "photos": [{"x": 0, "y": 0, "width": 100, "height": 100,
                "source": 1000000000000}],
}
started = time.perf_counter()
errors = layout_schema.validate_layout(document)
elapsed = time.perf_counter() - started
assert errors, "hostile source must be rejected"
assert any("source" in error for error in errors), errors
assert elapsed < 0.25, f"validation took {elapsed:.3f}s"
count = layout_schema.get_capture_count(document)
assert 0 <= count <= max_captures, count
print(json.dumps({"elapsed": elapsed, "count": count, "errors": errors}))
'''


def test_huge_source_index_fails_fast_in_subprocess():
    """Regression: the old unbounded dense check hung this child process."""
    try:
        completed = subprocess.run(
            [sys.executable, '-c', SUBPROCESS_SCRIPT],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except subprocess.TimeoutExpired:
        pytest.fail('validate_layout(source=1e12) did not terminate: unbounded dense-source loop')

    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    payload = json.loads(completed.stdout.strip().splitlines()[-1])
    assert payload['elapsed'] < 0.25, payload['elapsed']
    assert any('source' in error for error in payload['errors']), payload['errors']
    assert 0 <= payload['count'] <= layout_schema.MAX_CAPTURES, payload['count']


def test_huge_source_direct_validation_is_bounded():
    started = time.perf_counter()
    errors = layout_schema.validate_layout(hostile_layout())
    elapsed = time.perf_counter() - started

    assert elapsed < 0.25, f'validation took {elapsed:.3f}s'
    assert any('source' in error for error in errors), errors


def test_huge_source_is_rejected_for_legacy_documents_too():
    started = time.perf_counter()
    errors = layout_schema.validate_layout(hostile_layout(schema_version=None))
    elapsed = time.perf_counter() - started

    assert elapsed < 0.25, f'validation took {elapsed:.3f}s'
    assert any('source' in error for error in errors), errors


def test_require_valid_layout_raises_quickly_for_huge_source():
    started = time.perf_counter()
    with pytest.raises(layout_schema.LayoutValidationError) as excinfo:
        layout_schema.require_valid_layout(hostile_layout())
    elapsed = time.perf_counter() - started

    assert elapsed < 0.25, f'validation took {elapsed:.3f}s'
    assert any('source' in error for error in excinfo.value.errors)


# ---------------------------------------------------------------------------
# Capture source bounds
# ---------------------------------------------------------------------------

def test_source_above_max_captures_is_rejected_immediately():
    max_source = layout_schema.MAX_CAPTURES - 1
    document = hostile_layout(source=layout_schema.MAX_CAPTURES)
    errors = layout_schema.validate_layout(document)

    assert any('source must be between 0 and' in error for error in errors), errors
    assert any(str(max_source) in error for error in errors), errors


def test_negative_and_non_integer_sources_are_rejected():
    for invalid_source in (-1, True, 1.5, '2', [], {}):
        document = hostile_layout(source=invalid_source)
        errors = layout_schema.validate_layout(document)
        assert any('source must be a non-negative integer' in error for error in errors), (
            invalid_source, errors,
        )


def test_integral_float_source_is_accepted():
    document = hostile_layout(source=0.0)
    assert layout_schema.validate_layout(document) == []


def test_last_valid_capture_source_is_accepted():
    document = grid_layout(
        slot_count=layout_schema.MAX_SLOTS,
        capture_count=layout_schema.MAX_CAPTURES,
    )
    assert layout_schema.get_capture_count(document) == layout_schema.MAX_CAPTURES
    assert layout_schema.validate_layout(document) == []


def test_capture_count_never_exceeds_max_captures():
    document = hostile_layout(source=HOSTILE_SOURCE)
    count = layout_schema.get_capture_count(document)

    assert count == layout_schema.MAX_CAPTURES
    assert count <= layout_schema.capture_limit()


def test_capture_count_for_realistic_layouts_unchanged():
    assert layout_schema.get_capture_count(six_slot_three_source_layout()) == 3
    assert layout_schema.get_capture_count(fifty_slot_legacy_strip()) == 50
    assert layout_schema.get_capture_count({'page': {'width': 100, 'height': 100}, 'photos': []}) == 0


# ---------------------------------------------------------------------------
# Slot limits
# ---------------------------------------------------------------------------

def test_too_many_slots_are_rejected():
    document = grid_layout(
        slot_count=layout_schema.MAX_SLOTS + 1,
        capture_count=1,
    )
    started = time.perf_counter()
    errors = layout_schema.validate_layout(document)
    elapsed = time.perf_counter() - started

    assert elapsed < 0.25, f'validation took {elapsed:.3f}s'
    assert any('at most' in error and 'slots' in error for error in errors), errors


def test_oversized_slot_list_validation_is_bounded():
    document = grid_layout(slot_count=5000, capture_count=1)
    started = time.perf_counter()
    errors = layout_schema.validate_layout(document)
    elapsed = time.perf_counter() - started

    assert elapsed < 0.5, f'validation took {elapsed:.3f}s'
    assert any('at most' in error for error in errors), errors


# ---------------------------------------------------------------------------
# Realistic layouts and legacy compatibility stay valid
# ---------------------------------------------------------------------------

def test_six_slot_three_source_layout_still_valid():
    document = six_slot_three_source_layout()
    assert layout_schema.validate_layout(document) == []
    assert layout_schema.get_capture_count(document) == 3


def test_fifty_slot_legacy_strip_still_valid():
    document = fifty_slot_legacy_strip()
    started = time.perf_counter()
    error_list = layout_schema.validate_layout(document)
    elapsed = time.perf_counter() - started

    assert error_list == []
    assert elapsed < 0.25
    assert layout_schema.get_capture_count(document) == 50


@pytest.mark.parametrize('template_name', ['strip.json', 'fullpage.json'])
def test_shipped_templates_still_valid(template_name):
    with open(os.path.join(TEMPLATES_DIR, template_name), 'r') as handle:
        document = json.load(handle)

    started = time.perf_counter()
    assert layout_schema.validate_layout(document) == []
    assert time.perf_counter() - started < 0.25

    for layer in ('background', 'foreground'):
        value = document.get(layer)
        if isinstance(value, str):
            assert len(value) <= layout_schema.MAX_ARTWORK_LENGTH, layer


# ---------------------------------------------------------------------------
# Artwork / reference size limits
# ---------------------------------------------------------------------------

def _layout_with_background(value):
    document = six_slot_three_source_layout()
    document['background'] = value
    return document


def test_oversized_embedded_artwork_is_rejected():
    oversized = 'data:image/png;base64,' + 'A' * layout_schema.MAX_ARTWORK_LENGTH
    errors = layout_schema.validate_layout(_layout_with_background(oversized))

    assert any('background' in error and 'too large' in error for error in errors), errors


def test_embedded_artwork_at_limit_is_accepted():
    prefix = 'data:image/png;base64,'
    at_limit = prefix + 'A' * (layout_schema.MAX_ARTWORK_LENGTH - len(prefix))
    assert layout_schema.validate_layout(_layout_with_background(at_limit)) == []


def test_overlong_relative_artwork_reference_is_rejected():
    overlong = 'a' * (layout_schema.MAX_ARTWORK_REFERENCE_LENGTH + 1)
    errors = layout_schema.validate_layout(_layout_with_background(overlong))

    assert any('background' in error and 'too long' in error for error in errors), errors


def test_realistic_relative_artwork_reference_is_accepted():
    assert layout_schema.validate_layout(_layout_with_background('audit-art.png')) == []


# ---------------------------------------------------------------------------
# Limits interface for the web layer
# ---------------------------------------------------------------------------

def test_limits_interface_exposes_documented_bounds():
    assert layout_schema.MAX_PAGE_DIMENSION == 10000
    assert layout_schema.MAX_SLOTS >= 50, 'a realistic 50-slot strip must stay valid'
    assert layout_schema.MAX_CAPTURES == 64
    assert layout_schema.MAX_ARTWORK_LENGTH >= 4 * 1024 * 1024, 'shipped foreground is ~4 MB'
    assert layout_schema.MAX_LAYOUT_BYTES > 2 * layout_schema.MAX_ARTWORK_LENGTH

    assert layout_schema.slot_limit() == layout_schema.MAX_SLOTS
    assert layout_schema.capture_limit() == layout_schema.MAX_CAPTURES
    assert layout_schema.artwork_limit() == layout_schema.MAX_ARTWORK_LENGTH
    assert layout_schema.max_layout_bytes() == layout_schema.MAX_LAYOUT_BYTES

    summary = layout_schema.limits()
    assert summary['max_slots'] == layout_schema.MAX_SLOTS
    assert summary['max_captures'] == layout_schema.MAX_CAPTURES
    assert summary['max_page_dimension'] == layout_schema.MAX_PAGE_DIMENSION
    assert summary['max_artwork_length'] == layout_schema.MAX_ARTWORK_LENGTH
    assert summary['max_artwork_reference_length'] == layout_schema.MAX_ARTWORK_REFERENCE_LENGTH
    assert summary['max_layout_bytes'] == layout_schema.MAX_LAYOUT_BYTES


# ---------------------------------------------------------------------------
# Renderer-side safety for a hostile (already invalid) template file
# ---------------------------------------------------------------------------

def test_hostile_template_load_render_and_preview_are_bounded(tmp_path):
    template_path = write_layout(tmp_path, hostile_layout())
    red = write_image(tmp_path / 'capture.png', np.full((200, 200, 3), (0, 0, 255), np.uint8))

    started = time.perf_counter()
    template = TemplateCollage(template_path)
    assert time.perf_counter() - started < 1.0

    assert template.get_capture_count() == layout_schema.MAX_CAPTURES
    assert template.get_slot_sources() == [HOSTILE_SOURCE]

    started = time.perf_counter()
    canvas = template.assemble([red])
    assert canvas.shape == (600, 600, 3)
    assert time.perf_counter() - started < 1.0

    started = time.perf_counter()
    preview_path = template.get_preview()
    assert os.path.isfile(preview_path)
    assert time.perf_counter() - started < 2.0
    preview = cv2.imread(preview_path)
    assert preview is not None
