#!/usr/bin/env python3
"""Generate the original InfiBooth application icon (no third-party artwork).

Draws a simple camera/photo-booth mark in the existing product palette (deep
navy ``#26495c``, gold ``#c4a35a`` and light gold ``#e6c76a``) and writes
``assets/icons/InfiBooth.icns`` plus a 1024px source PNG. Idempotent: only the
icon outputs are replaced.

Usage (from the repository root):
    .venv/bin/python packaging/make_icon.py
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

ICONS_DIR = Path(__file__).resolve().parents[1] / 'assets' / 'icons'
SOURCE_PNG = ICONS_DIR / 'InfiBooth-source.png'
ICNS_PATH = ICONS_DIR / 'InfiBooth.icns'

NAVY_TOP = (26, 47, 61)
NAVY_BOTTOM = (38, 73, 92)
GOLD = (196, 163, 90)
LIGHT_GOLD = (230, 199, 106)
DEEP_NAVY = (16, 32, 43)
WHITE = (245, 243, 236)
STEEL = (134, 170, 192)

SIZE = 1024
CORNER_RADIUS = 232

# macOS iconset member name -> pixel size (source master is 1024x1024).
ICONSET_MEMBERS = (
    ('icon_16x16.png', 16),
    ('icon_16x16@2x.png', 32),
    ('icon_32x32.png', 32),
    ('icon_32x32@2x.png', 64),
    ('icon_128x128.png', 128),
    ('icon_128x128@2x.png', 256),
    ('icon_256x256.png', 256),
    ('icon_256x256@2x.png', 512),
    ('icon_512x512.png', 512),
    ('icon_512x512@2x.png', 1024),
)


def _rounded_mask(size, radius):
    mask = Image.new('L', (size, size), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    return mask


def _gradient_background():
    image = Image.new('RGB', (SIZE, SIZE), NAVY_BOTTOM)
    draw = ImageDraw.Draw(image)
    for y in range(SIZE):
        ratio = y / (SIZE - 1)
        colour = tuple(
            round(NAVY_TOP[channel] * (1 - ratio) + NAVY_BOTTOM[channel] * ratio)
            for channel in range(3)
        )
        draw.line([(0, y), (SIZE, y)], fill=colour)
    return image


def draw_icon():
    """Return the 1024x1024 RGBA master icon."""
    canvas = Image.new('RGBA', (SIZE, SIZE), (0, 0, 0, 0))
    background = _gradient_background().convert('RGBA')
    canvas.paste(background, (0, 0), _rounded_mask(SIZE, CORNER_RADIUS))
    draw = ImageDraw.Draw(canvas)

    # Subtle inner highlight ring.
    draw.rounded_rectangle(
        (58, 58, SIZE - 58, SIZE - 58),
        radius=CORNER_RADIUS - 40,
        outline=(255, 255, 255, 36),
        width=10,
    )

    # Camera body.
    body = (188, 350, 836, 758)
    draw.rounded_rectangle(body, radius=88, fill=GOLD)
    draw.rounded_rectangle(
        (body[0] + 18, body[1] + 18, body[2] - 18, body[3] - 18),
        radius=70,
        outline=(120, 95, 38, 120),
        width=8,
    )

    # Flash / shutter bar on the camera top.
    draw.rounded_rectangle((228, 286, 402, 344), radius=26, fill=LIGHT_GOLD)
    draw.rounded_rectangle((636, 292, 794, 340), radius=22, fill=(255, 255, 255, 70))

    # Lens: gold outer ring, deep navy barrel, steel iris, white highlight.
    centre = (512, 540)
    draw.ellipse((centre[0] - 218, centre[1] - 218, centre[0] + 218, centre[1] + 218), fill=LIGHT_GOLD)
    draw.ellipse((centre[0] - 190, centre[1] - 190, centre[0] + 190, centre[1] + 190), fill=DEEP_NAVY)
    draw.ellipse((centre[0] - 140, centre[1] - 140, centre[0] + 140, centre[1] + 140), fill=STEEL)
    draw.ellipse((centre[0] - 100, centre[1] - 100, centre[0] + 100, centre[1] + 100), fill=DEEP_NAVY)
    draw.ellipse((centre[0] - 54, centre[1] - 54, centre[0] + 54, centre[1] + 54), fill=(10, 22, 30))
    draw.ellipse((centre[0] - 66, centre[1] - 86, centre[0] - 18, centre[1] - 38), fill=(255, 255, 255, 210))

    # Photo strip under the camera: three little prints.
    print_width, print_height, gap = 128, 116, 26
    total = print_width * 3 + gap * 2
    left = (SIZE - total) // 2
    top = 806
    for index in range(3):
        x0 = left + index * (print_width + gap)
        draw.rounded_rectangle(
            (x0, top, x0 + print_width, top + print_height),
            radius=14,
            fill=WHITE,
        )
        draw.rounded_rectangle(
            (x0 + 16, top + 16, x0 + print_width - 16, top + 62),
            radius=8,
            fill=GOLD if index != 1 else STEEL,
        )
        draw.rounded_rectangle(
            (x0 + 16, top + 74, x0 + print_width - 16, top + print_height - 16),
            radius=8,
            fill=(210, 205, 194),
        )

    return canvas


def _write_png(master, path, size):
    image = master if size == SIZE else master.resize((size, size), Image.LANCZOS)
    image.save(path, format='PNG')


def main():
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    master = draw_icon()
    _write_png(master, SOURCE_PNG, SIZE)

    if ICNS_PATH.exists():
        ICNS_PATH.unlink()
    with tempfile.TemporaryDirectory(prefix='infibooth-iconset-') as temp_dir:
        iconset = Path(temp_dir) / 'InfiBooth.iconset'
        iconset.mkdir()
        for name, size in ICONSET_MEMBERS:
            _write_png(master, iconset / name, size)
        if shutil.which('iconutil'):
            subprocess.run(
                ['iconutil', '-c', 'icns', str(iconset), '-o', str(ICNS_PATH)],
                check=True,
            )
        else:  # pragma: no cover - iconutil is part of macOS
            raise SystemExit('iconutil is required to build the .icns file')

    print(f'Wrote {SOURCE_PNG} ({SOURCE_PNG.stat().st_size} bytes)')
    print(f'Wrote {ICNS_PATH} ({ICNS_PATH.stat().st_size} bytes)')


if __name__ == '__main__':
    main()
