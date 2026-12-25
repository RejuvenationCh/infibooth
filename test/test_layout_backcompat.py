"""Legacy v1 layout back-compat: pixels and public API must not change.

The reference implementations below are verbatim copies of the pre-v2
``TemplateCollage.assemble`` and ``FileUtils.resize_and_crop`` algorithms. Any
difference means an existing template/session would render differently after the
layout v2 change, which the contract forbids.
"""

import base64
import json
import os

import cv2
import numpy as np
import pytest

from libs import app_paths
from libs.file_utils import FileUtils
from libs.template_collage import TemplateCollage, load_templates


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES_DIR = os.path.join(REPO_ROOT, 'templates')


# ---------------------------------------------------------------------------
# Synthetic photos used for the real template golden renders
# ---------------------------------------------------------------------------

def write_image(path, image):
    path = str(path)
    assert cv2.imwrite(path, image), f'cv2.imwrite failed for {path}'
    return path


def patterned_image(width, height, seed):
    """Distinct per-capture image so slot/source mix-ups are visible."""
    image = np.zeros((height, width, 3), dtype=np.uint8)
    half_w, half_h = width // 2, height // 2
    image[:half_h, :half_w] = (seed * 13 % 255, 20, 30)
    image[:half_h, half_w:] = (40, seed * 31 % 255, 50)
    image[half_h:, :half_w] = (60, 70, seed * 57 % 255)
    image[half_h:, half_w:] = (seed * 71 % 255, 90, 100)
    cv2.putText(image, f'CAPTURE {seed}', (20, height // 2 + 10),
                cv2.FONT_HERSHEY_SIMPLEX, 1.5, (255, 255, 255), 3, cv2.LINE_AA)
    return image


@pytest.fixture()
def capture_paths(tmp_path):
    return [
        write_image(tmp_path / f'capture{index}.jpg', patterned_image(800, 600, index + 1))
        for index in range(3)
    ]


# ---------------------------------------------------------------------------
# Verbatim pre-v2 reference implementations
# ---------------------------------------------------------------------------

def _load_image_data(template_dir, image_data, flags):
    if image_data.startswith('data:image'):
        encoded = image_data.split(',', 1)[1]
        buffer = np.frombuffer(base64.b64decode(encoded), np.uint8)
        return cv2.imdecode(buffer, flags)
    return cv2.imread(os.path.join(template_dir, image_data), flags)


def reference_legacy_assemble(template_path, image_paths, for_print=False):
    """Verbatim copy of TemplateCollage.assemble() before layout v2."""
    with open(template_path, 'r') as handle:
        template = json.load(handle)
    template_dir = os.path.dirname(os.path.abspath(template_path))
    page_width = template['page']['width']
    page_height = template['page']['height']

    canvas = np.full((page_height, page_width, 3), 255, dtype=np.uint8)

    if template.get('background'):
        background = _load_image_data(template_dir, template['background'], cv2.IMREAD_COLOR)
        if background is not None:
            background = cv2.resize(background, (page_width, page_height),
                                    interpolation=cv2.INTER_AREA)
            canvas = background

    for index, photo_spec in enumerate(template['photos']):
        if index >= len(image_paths):
            break
        image = cv2.imread(image_paths[index], cv2.IMREAD_COLOR)
        if image is None:
            continue
        x, y = photo_spec['x'], photo_spec['y']
        width, height = photo_spec['width'], photo_spec['height']
        resized = FileUtils.resize_and_crop(image, (height, width))
        paste_height = min(height, page_height - y, resized.shape[0])
        paste_width = min(width, page_width - x, resized.shape[1])
        if paste_height > 0 and paste_width > 0:
            canvas[y:y + paste_height, x:x + paste_width] = resized[:paste_height, :paste_width]

    if template.get('foreground'):
        overlay = _load_image_data(template_dir, template['foreground'], cv2.IMREAD_UNCHANGED)
        if overlay is not None:
            overlay = cv2.resize(overlay, (page_width, page_height),
                                 interpolation=cv2.INTER_AREA)
            if overlay.shape[2] == 4:
                alpha_overlay = overlay[:, :, 3].astype(np.float32) / 255.0
                alpha_image = 1.0 - alpha_overlay
                for channel in range(3):
                    canvas[:, :, channel] = (
                        alpha_overlay * overlay[:, :, channel]
                        + alpha_image * canvas[:, :, channel]
                    )
            else:
                canvas = cv2.addWeighted(canvas, 0.5, overlay, 0.5, 0)

    if for_print:
        if template.get('duplicate_horizontal'):
            canvas = cv2.hconcat([canvas, canvas])
        if template.get('duplicate_vertical'):
            canvas = cv2.vconcat([canvas, canvas])

    return canvas


def reference_resize_and_crop(image, target_size):
    """Verbatim copy of FileUtils.resize_and_crop() before layout v2."""
    img_height, img_width = image.shape[:2]
    target_height, target_width = target_size
    aspect_ratio_image = img_width / img_height
    aspect_ratio_target = target_width / target_height
    if aspect_ratio_image > aspect_ratio_target:
        scale = target_height / img_height
        crop_width = int(target_width / scale)
        crop_x = (img_width - crop_width) // 2
        cropped = image[:, crop_x:crop_x + crop_width]
        return cv2.resize(cropped, (target_width, target_height), interpolation=cv2.INTER_AREA)
    scale = target_width / img_width
    crop_height = int(target_height / scale)
    crop_y = (img_height - crop_height) // 2
    cropped = image[crop_y:crop_y + crop_height, :]
    return cv2.resize(cropped, (target_width, target_height), interpolation=cv2.INTER_AREA)


# ---------------------------------------------------------------------------
# Real templates render pixel-identically
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('template_name, photo_count', [
    ('strip.json', 3),
    ('fullpage.json', 1),
])
def test_real_legacy_template_pixels_unchanged(tmp_path, capture_paths, template_name, photo_count):
    template_path = os.path.join(TEMPLATES_DIR, template_name)
    photos = capture_paths[:photo_count]

    rendered = TemplateCollage(template_path).assemble(photos)
    expected = reference_legacy_assemble(template_path, photos)

    assert rendered.shape == expected.shape
    assert np.array_equal(rendered, expected)


def test_real_legacy_templates_load_from_default_directory():
    templates = load_templates()
    filenames = sorted(template.get_filename() for template in templates)
    assert filenames == ['fullpage.json', 'strip.json']


def test_real_legacy_template_print_duplication_unchanged(tmp_path, capture_paths):
    template_path = os.path.join(TEMPLATES_DIR, 'strip.json')
    photos = capture_paths[:3]

    rendered = TemplateCollage(template_path).assemble(photos, for_print=True)
    expected = reference_legacy_assemble(template_path, photos, for_print=True)

    assert np.array_equal(rendered, expected)


# ---------------------------------------------------------------------------
# Legacy v1 synthetic template: background + alpha foreground golden
# ---------------------------------------------------------------------------

def _png_data_uri(image):
    ok, buffer = cv2.imencode('.png', image)
    assert ok
    return 'data:image/png;base64,' + base64.b64encode(buffer.tobytes()).decode('ascii')


def test_synthetic_legacy_template_with_layers_pixel_identical(tmp_path):
    page_width, page_height = 240, 360
    background = np.zeros((page_height, page_width, 3), dtype=np.uint8)
    background[:, :] = (30, 60, 90)
    cv2.circle(background, (page_width // 2, page_height // 2), 80, (200, 120, 50), -1)

    foreground = np.zeros((page_height, page_width, 4), dtype=np.uint8)
    foreground[40:120, 40:200] = (0, 200, 0, 255)
    foreground[260:340, 20:220, 3] = 255
    foreground[260:340, 20:220, :3] = (255, 0, 120)

    document = {
        'name': 'Synthetic Legacy',
        'page': {'width': page_width, 'height': page_height},
        'background': _png_data_uri(background),
        'foreground': _png_data_uri(foreground),
        'photos': [
            {'x': 20, 'y': 30, 'width': 200, 'height': 110},
            {'x': 20, 'y': 160, 'width': 200, 'height': 160},
        ],
        'print_params': {'PageSize': 'w288h432', 'print-scaling': 'fit'},
    }
    template_path = tmp_path / 'synthetic_legacy.json'
    template_path.write_text(json.dumps(document), encoding='utf-8')

    def synthetic_captures():
        images = []
        for index in range(2):
            image = np.zeros((300, 400, 3), dtype=np.uint8)
            image[:, :200] = (index * 100 + 10, 40, 60)
            image[:, 200:] = (20, index * 90 + 10, 40)
            path = tmp_path / f'synthetic_capture{index}.png'
            images.append(write_image(path, image))
        return images

    photos = synthetic_captures()

    rendered = TemplateCollage(str(template_path)).assemble(photos)
    expected = reference_legacy_assemble(str(template_path), photos)

    assert np.array_equal(rendered, expected)


def test_synthetic_legacy_duplicate_preview_uses_slots(monkeypatch, tmp_path):
    document = {
        'name': 'Preview Legacy',
        'page': {'width': 150, 'height': 300},
        'photos': [
            {'x': 10, 'y': 10, 'width': 130, 'height': 140},
            {'x': 10, 'y': 155, 'width': 130, 'height': 140},
        ],
    }
    template_path = tmp_path / 'preview_legacy.json'
    template_path.write_text(json.dumps(document), encoding='utf-8')
    template = TemplateCollage(str(template_path))

    recorded = {}
    original_assemble = template.assemble

    def spy(image_paths, *args, **kwargs):
        recorded['paths'] = list(image_paths)
        return original_assemble(image_paths, *args, **kwargs)

    monkeypatch.setattr(template, 'assemble', spy)
    preview_path = template.get_preview()

    assert len(recorded['paths']) == 2  # legacy preview: one dummy per slot
    preview = cv2.imread(preview_path)
    assert preview is not None
    assert template.get_preview() == preview_path  # cached


# ---------------------------------------------------------------------------
# Legacy public API values are unchanged
# ---------------------------------------------------------------------------

def test_legacy_template_public_api_unchanged():
    template = TemplateCollage(os.path.join(TEMPLATES_DIR, 'strip.json'))

    assert template.get_filename() == 'strip.json'
    assert template.get_name() == 'Photo Strip'
    assert template.get_description() == 'Three photos strip format'
    assert template.get_photos_required() == 3
    assert template.get_aspect_ratio() == pytest.approx(540 / 520)
    assert template.get_capture_aspect_ratio() == pytest.approx(540 / 520)
    assert template.get_capture_count() == 3
    assert template.get_slot_count() == 3
    assert template.get_slot_sources() == [0, 1, 2]
    assert template.get_print_params()['PageSize'] == 'w288h432-div2'
    assert template.uses_print_version() is True

    fullpage = TemplateCollage(os.path.join(TEMPLATES_DIR, 'fullpage.json'))
    assert fullpage.get_photos_required() == 1
    assert fullpage.get_capture_count() == 1
    assert fullpage.get_capture_aspect_ratio() == pytest.approx(1620 / 1080)
    assert fullpage.uses_print_version() is False


# ---------------------------------------------------------------------------
# FileUtils helpers: existing behaviour untouched, crop helper is additive
# ---------------------------------------------------------------------------

def _gradient(width, height):
    gradient = np.zeros((height, width, 3), dtype=np.uint8)
    gradient[:, :, 0] = np.linspace(0, 255, width).astype(np.uint8)
    gradient[:, :, 1] = (np.arange(height) % 256).astype(np.uint8)[:, None]
    gradient[:, :, 2] = 255 - gradient[:, :, 0]
    return gradient


@pytest.mark.parametrize('image_size, target_size', [
    ((480, 640), (100, 100)),    # landscape source, square slot
    ((480, 640), (50, 375)),     # portrait slot
    ((480, 640), (375, 50)),     # landscape slot
    ((89, 97), (51, 49)),        # odd source and odd target sizes
    ((300, 400), (301, 400)),    # almost equal aspect ratio
])
def test_resize_and_crop_behaviour_unchanged(image_size, target_size):
    height, width = image_size
    image = _gradient(width, height)

    actual = FileUtils.resize_and_crop(image, target_size)
    expected = reference_resize_and_crop(image, target_size)

    assert np.array_equal(actual, expected)


def test_crop_helper_default_centre_is_pixel_identical_to_resize_and_crop():
    image = _gradient(400, 300)
    for target in ((100, 100), (220, 90), (51, 49)):
        actual = FileUtils.resize_and_crop_zoom(image, target)
        expected = FileUtils.resize_and_crop(image, target)
        assert np.array_equal(actual, expected)

    explicit = FileUtils.resize_and_crop_zoom(image, (100, 100), centre=(0.5, 0.5), zoom=1.0)
    assert np.array_equal(explicit, FileUtils.resize_and_crop(image, (100, 100)))


def test_crop_helper_returns_exact_target_size():
    image = _gradient(400, 300)
    for target in ((100, 100), (50, 375), (375, 50), (137, 291)):
        result = FileUtils.resize_and_crop_zoom(image, target, centre=(0.35, 0.7), zoom=1.5)
        assert result.shape == (target[0], target[1], 3)


def test_crop_helper_centre_changes_source_region():
    image = _gradient(400, 300)

    left = FileUtils.resize_and_crop_zoom(image, (100, 100), centre=(0.2, 0.5), zoom=1.0)
    right = FileUtils.resize_and_crop_zoom(image, (100, 100), centre=(0.8, 0.5), zoom=1.0)

    # _gradient() encodes the horizontal coordinate in the blue channel.
    assert right[:, :, 0].mean() > left[:, :, 0].mean() + 30


def test_crop_helper_zoom_requires_at_least_one():
    image = _gradient(400, 300)
    with pytest.raises(ValueError):
        FileUtils.resize_and_crop_zoom(image, (100, 100), zoom=0.5)


def test_crop_helper_zoom_enlarges_source_region():
    # A 100 px white centre square on a dark image; zooming in shows more white.
    image = np.zeros((300, 400, 3), dtype=np.uint8)
    image[100:200, 150:250] = (255, 255, 255)

    unzoomed = FileUtils.resize_and_crop_zoom(image, (100, 100), centre=(0.5, 0.5), zoom=1.0)
    zoomed = FileUtils.resize_and_crop_zoom(image, (100, 100), centre=(0.5, 0.5), zoom=2.0)

    unzoomed_white = int(np.count_nonzero(np.all(unzoomed >= 245, axis=2)))
    zoomed_white = int(np.count_nonzero(np.all(zoomed >= 245, axis=2)))

    assert unzoomed_white > 300
    assert zoomed_white > unzoomed_white * 2, (unzoomed_white, zoomed_white)


# ---------------------------------------------------------------------------
# load_templates(): default directory comes from app_paths, explicit args unchanged
# ---------------------------------------------------------------------------

def test_load_templates_default_uses_app_paths_templates_dir(monkeypatch, tmp_path):
    custom_dir = tmp_path / 'user_templates'
    custom_dir.mkdir()
    document = {
        'name': 'Custom',
        'page': {'width': 120, 'height': 160},
        'photos': [{'x': 10, 'y': 10, 'width': 100, 'height': 140}],
    }
    (custom_dir / 'custom.json').write_text(json.dumps(document), encoding='utf-8')

    monkeypatch.setattr(app_paths, 'templates_dir', lambda: custom_dir)

    templates = load_templates()

    assert [template.get_filename() for template in templates] == ['custom.json']


def test_load_templates_explicit_directory_unchanged():
    templates = load_templates('templates')
    assert sorted(template.get_filename() for template in templates) == [
        'fullpage.json',
        'strip.json',
    ]


def test_app_paths_templates_dir_matches_repo_templates_in_development(monkeypatch):
    monkeypatch.delenv('PHOTOBOOTH_DATA_ROOT', raising=False)
    assert os.path.realpath(app_paths.templates_dir()) == os.path.realpath(TEMPLATES_DIR)
    assert app_paths.is_frozen() is False
