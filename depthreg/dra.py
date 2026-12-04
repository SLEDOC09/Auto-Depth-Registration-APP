"""Read and write GeoGraphix Depth Registration ASCII (.dra) files.

Neuralog's raster-calibration export writes this layout (see the NeuraLog
user guide, section 15.3). A file is one well and one or more log sections.
Each section maps measured depth to pixels on the companion TIFF:

    FILE,1.0,F,DEPTHREG
    WELL,"15051001770000","LUE1B",,
    LOG,"name.tif","Laterolog","2"/100'",3200.000000,0,800,4500.000000,1699,6000
    CURV,0,560,1699,790
    DPTH, 3200.000000, 150, 800
    DPTH, 3300.000000, 151, 1200

FILE is version, depth units (F feet or M meters), and the writing program.
WELL is UWI, well name, well number, and operator.
LOG is the image name, description, paper scale, top depth, left, top,
base depth, right, and bottom. Coordinates are pixels, origin at the
top-left, y growing downward.
CURV is the optional scale-bar rectangle: left, top, right, bottom.
DPTH is one printed depth: depth, x, y.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class DepthPoint:
    depth: float
    x: int
    y: int


@dataclass
class ScaleRect:
    left: int
    top: int
    right: int
    bottom: int


@dataclass
class LogSection:
    image_name: str
    description: str
    inches_per_100ft: int
    top_depth: float
    base_depth: float
    left: int
    top: int
    right: int
    bottom: int
    points: list[DepthPoint] = field(default_factory=list)


@dataclass
class DraFile:
    uwi: str
    well_name: str = ""
    well_number: str = ""
    operator: str = ""
    units: str = "F"
    source: str = "DEPTHREG"
    sections: list[LogSection] = field(default_factory=list)
    scale_rect: ScaleRect | None = None


_SCALE_RE = re.compile(r"(\d+)\s*\"?\s*/\s*100")


def scale_token(inches_per_100ft: int) -> str:
    """Paper scale as Neuralog writes it, including the inch and foot marks."""
    inches = int(inches_per_100ft)
    if inches <= 0:
        raise ValueError("paper scale must be a positive number of inches per 100 ft")
    return f'"{inches}"/100\'"'


def _quote(value: str) -> str:
    cleaned = value.replace('"', "").replace("\r", " ").replace("\n", " ").strip()
    return f'"{cleaned}"'


def _unquote(token: str) -> str:
    token = token.strip()
    if len(token) >= 2 and token[0] == '"' and token[-1] == '"':
        return token[1:-1]
    return token


def _split_csv(line: str) -> list[str]:
    """Split on commas. The scale field contains quotes but no commas."""
    return [part.strip() for part in line.split(",")]


def dumps(dra: DraFile) -> str:
    """Serialize a DRA file using Windows line endings, matching Neuralog."""
    units = dra.units.upper()
    if units not in {"F", "M"}:
        raise ValueError("depth units must be F (feet) or M (meters)")
    if not dra.sections:
        raise ValueError("a DRA file needs at least one log section")

    lines = [
        f"FILE,1.0,{units},{dra.source or 'DEPTHREG'}",
        "WELL,"
        + ",".join(
            [
                _quote(dra.uwi),
                _quote(dra.well_name) if dra.well_name else "",
                _quote(dra.well_number) if dra.well_number else "",
                _quote(dra.operator) if dra.operator else "",
            ]
        ),
    ]
    wrote_scale = False
    for section in dra.sections:
        if len(section.points) < 2:
            raise ValueError("each log section needs at least two depth points")
        points = sorted(section.points, key=lambda point: (point.y, point.depth))
        lines.append(
            "LOG,"
            + ",".join(
                [
                    _quote(section.image_name),
                    _quote(section.description),
                    scale_token(section.inches_per_100ft),
                    f"{section.top_depth:.6f}",
                    str(int(section.left)),
                    str(int(section.top)),
                    f"{section.base_depth:.6f}",
                    str(int(section.right)),
                    str(int(section.bottom)),
                ]
            )
        )
        if dra.scale_rect is not None and not wrote_scale:
            rect = dra.scale_rect
            lines.append(
                f"CURV,{int(rect.left)},{int(rect.top)},{int(rect.right)},{int(rect.bottom)}"
            )
            wrote_scale = True
        for point in points:
            lines.append(
                f"DPTH, {point.depth:.6f}, {int(round(point.x))}, {int(round(point.y))}"
            )
    return "\r\n".join(lines) + "\r\n"


def _parse_scale(token: str) -> int:
    match = _SCALE_RE.search(token)
    if not match:
        raise ValueError(f"could not read a paper scale from {token!r}")
    return int(match.group(1))


def loads(text: str) -> DraFile:
    """Parse a GeoGraphix DRA file. Blank lines are ignored."""
    raw_lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(raw_lines) < 3 or not raw_lines[0].upper().startswith("FILE"):
        raise ValueError("not a GeoGraphix DRA file")

    file_fields = _split_csv(raw_lines[0])
    units = file_fields[2].upper() if len(file_fields) > 2 else "F"
    source = file_fields[3] if len(file_fields) > 3 else "DEPTHREG"

    well_fields = _split_csv(raw_lines[1])
    if not well_fields or well_fields[0].upper() != "WELL":
        raise ValueError("DRA file is missing the WELL record")

    def well_part(index: int) -> str:
        if index >= len(well_fields):
            return ""
        return _unquote(well_fields[index])

    dra = DraFile(
        uwi=well_part(1),
        well_name=well_part(2),
        well_number=well_part(3),
        operator=well_part(4),
        units=units if units in {"F", "M"} else "F",
        source=source or "DEPTHREG",
    )
    section: LogSection | None = None
    for line in raw_lines[2:]:
        fields = _split_csv(line)
        kind = fields[0].upper()
        if kind == "LOG":
            if len(fields) < 10:
                raise ValueError(f"LOG record is short: {line}")
            section = LogSection(
                image_name=_unquote(fields[1]),
                description=_unquote(fields[2]),
                inches_per_100ft=_parse_scale(fields[3]),
                top_depth=float(fields[4]),
                left=int(float(fields[5])),
                top=int(float(fields[6])),
                base_depth=float(fields[7]),
                right=int(float(fields[8])),
                bottom=int(float(fields[9])),
            )
            dra.sections.append(section)
        elif kind == "CURV":
            if len(fields) < 5:
                raise ValueError(f"CURV record is short: {line}")
            dra.scale_rect = ScaleRect(
                left=int(float(fields[1])),
                top=int(float(fields[2])),
                right=int(float(fields[3])),
                bottom=int(float(fields[4])),
            )
        elif kind == "DPTH":
            if section is None:
                raise ValueError("DPTH record appears before a LOG record")
            if len(fields) < 4:
                raise ValueError(f"DPTH record is short: {line}")
            section.points.append(
                DepthPoint(
                    depth=float(fields[1]),
                    x=int(float(fields[2])),
                    y=int(float(fields[3])),
                )
            )
        else:
            continue
    if not dra.sections:
        raise ValueError("DRA file has no LOG section")
    return dra
