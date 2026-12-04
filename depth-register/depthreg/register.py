"""Turn a TIFF frame into a GeoGraphix DRA document."""

from __future__ import annotations

import os

from PIL import Image

from depthreg.dra import DepthPoint, DraFile, LogSection, ScaleRect, dumps
from depthreg.names import parse_image_name
from depthreg.recognize import Recognition, recognize_image


def open_frames(path: str) -> list[Image.Image]:
    image = Image.open(path)
    frames = []
    count = getattr(image, "n_frames", 1)
    for index in range(count):
        image.seek(index)
        frames.append(image.copy())
    return frames


def _sections(
    recognition: Recognition,
    image_name: str,
    description: str,
    inches: int,
) -> list[LogSection]:
    hits = sorted(recognition.hits, key=lambda hit: hit.y)
    if len(hits) < 2:
        return []
    groups: list[list] = [[hits[0]]]
    for previous, hit in zip(hits, hits[1:]):
        dy = hit.y - previous.y
        dd = hit.depth - previous.depth
        if dd <= 0 or dy <= 0:
            groups.append([hit])
            continue
        local = dy / dd
        anchor = groups[-1]
        if len(anchor) >= 2:
            span_y = anchor[-1].y - anchor[0].y
            span_d = anchor[-1].depth - anchor[0].depth
            baseline = span_y / span_d if span_d else local
            if baseline > 0 and abs(local - baseline) / baseline > 0.28:
                groups.append([hit])
                continue
        groups[-1].append(hit)

    sections = []
    width = recognition.width
    for group in groups:
        if len(group) < 2:
            continue
        top = group[0]
        base = group[-1]
        sections.append(
            LogSection(
                image_name=image_name,
                description=description,
                inches_per_100ft=inches,
                top_depth=top.depth,
                base_depth=base.depth,
                left=0,
                top=top.y,
                right=max(0, width - 1),
                bottom=base.y,
                points=[
                    DepthPoint(depth=hit.depth, x=hit.x, y=hit.y) for hit in group
                ],
            )
        )
    return sections


def registration_for_frame(
    image: Image.Image,
    filename: str,
    *,
    uwi: str = "",
    well_name: str = "",
    log_type: str = "",
    inches_per_100ft: int | None = None,
    units: str = "F",
    rotation: int = 0,
) -> tuple[DraFile | None, Recognition, list[str]]:
    """Recognize depths and build a DRA document for one frame."""
    hints = parse_image_name(filename)
    uwi = uwi or hints.uwi
    well_name = well_name or hints.well_name
    log_type = log_type or hints.log_type
    if inches_per_100ft is None:
        inches_per_100ft = hints.inches_per_100ft

    recognition = recognize_image(image, rotation=rotation)
    warnings = list(recognition.warnings)
    if hints.inches_per_100ft and recognition.inches_per_100ft:
        if hints.inches_per_100ft != recognition.inches_per_100ft and inches_per_100ft == hints.inches_per_100ft:
            warnings.append(
                f"The file name says {hints.inches_per_100ft} in/100 ft, "
                f"and the depth spacing measures about {recognition.inches_per_100ft} in/100 ft."
            )
    inches = inches_per_100ft or recognition.inches_per_100ft or 2
    if inches_per_100ft is None and recognition.inches_per_100ft is None:
        warnings.append("Paper scale was not read from the file name, so 2 in/100 ft was used.")

    image_name = os.path.basename(filename) or "log.tif"
    sections = _sections(recognition, image_name, log_type, inches)
    if not sections:
        warnings.append("At least two depth marks are required before a DRA file can be written.")
        empty = DraFile(uwi=uwi, well_name=well_name, units="M" if units.upper() == "M" else "F")
        return None, recognition, warnings

    scale = None
    if recognition.scale_rect:
        left, top, right, bottom = recognition.scale_rect
        scale = ScaleRect(left=left, top=top, right=right, bottom=bottom)
    dra = DraFile(
        uwi=uwi,
        well_name=well_name,
        units="M" if units.upper() == "M" else "F",
        sections=sections,
        scale_rect=scale,
    )
    return dra, recognition, warnings


def dra_text(dra: DraFile) -> str:
    return dumps(dra)
