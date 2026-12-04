"""Draw a small synthetic laterolog so the recognizer can be tested and demoed.

The image is built like a scanned wireline log: a header, a horizontal scale
bar, a depth track with a number every 100 ft, grid lines, and one curve.
Major grid lines run through the depth numbers, which is the harder case.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def _font(size: int) -> ImageFont.ImageFont:
    for path in (
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def render_sample_log(
    *,
    top_depth: int = 2400,
    bottom_depth: int = 3200,
    step: int = 100,
    dpi: int = 200,
    inches_per_100ft: int = 2,
    width: int = 1700,
) -> Image.Image:
    """Return an L-mode TIFF-ready image. Depth numbers are centered on the grid."""
    pixels_per_foot = dpi * inches_per_100ft / 100.0
    header_bottom = 460
    scale_top = 490
    scale_bottom = 560
    first_y = 640
    n_steps = int(round((bottom_depth - top_depth) / step))
    last_y = int(round(first_y + n_steps * step * pixels_per_foot))
    height = last_y + 80

    image = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(image)
    title = _font(34)
    label = _font(28)
    small = _font(22)

    draw.rectangle((36, 36, width - 36, header_bottom - 30), outline=0, width=3)
    draw.text((70, 70), "LUE 1B", fill=0, font=title)
    draw.text((70, 130), "API 15-051-01770-0000", fill=0, font=label)
    draw.text((70, 190), "LATEROLOG   MAIN PASS", fill=0, font=label)
    draw.text((70, 260), "2 IN = 100 FT", fill=0, font=label)
    draw.text((width - 420, 130), "KB 1842", fill=0, font=small)

    # Horizontal scale bar (track values, not depths). These must be ignored.
    draw.rectangle((80, scale_top, width - 60, scale_bottom), outline=0, width=2)
    for index, text in enumerate(("0.2", "1", "10", "100", "1000")):
        draw.text((220 + index * 250, scale_top + 12), text, fill=0, font=small)

    for feet in range(0, n_steps * step + 1, 10):
        y = int(round(first_y + feet * pixels_per_foot))
        major = feet % step == 0
        draw.line((70, y, width - 40, y), fill=0, width=3 if major else 1)
        if major:
            depth = top_depth + feet
            text = str(depth)
            bbox = draw.textbbox((0, 0), text, font=label)
            text_w = bbox[2] - bbox[0]
            text_h = bbox[3] - bbox[1]
            # Center the glyphs on the major line. x drifts a pixel per station.
            drift = feet // step
            x = 96 + drift
            y_text = y - text_h / 2 - bbox[1]
            draw.text((x, y_text), text, fill=0, font=label)
            # Tick at the right edge of the depth track.
            draw.line((96 + text_w + 16, y, 280, y), fill=0, width=3)

    curve = []
    y = first_y
    while y <= last_y:
        feet = (y - first_y) / pixels_per_foot
        x = 980 + int(220 * math.sin(feet / 22.0) + 70 * math.sin(feet / 4.5))
        curve.append((x, y))
        y += 3
    draw.line(curve, fill=0, width=2)
    draw.line((300, first_y, 300, last_y), fill=0, width=2)
    draw.line((1500, first_y, 1500, last_y), fill=0, width=2)

    image.info["dpi"] = (dpi, dpi)
    return image


def sample_depths(top_depth: int = 2400, bottom_depth: int = 3200, step: int = 100) -> list[int]:
    return list(range(top_depth, bottom_depth + 1, step))
