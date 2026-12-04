"""Pull well, log, and scale hints out of a raster file name.

Darrah's scanned logs use names like
15051001770000_LUE1B_Laterolog_MainPass_2in_1_2.tif:
14-digit API, well, log type, pass, inches per 100 ft, and page.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass


@dataclass
class NameInfo:
    uwi: str = ""
    well_name: str = ""
    log_type: str = ""
    pass_name: str = ""
    inches_per_100ft: int | None = None
    page: int | None = None
    page_count: int | None = None


_PASS = {
    "mainpass",
    "repeatpass",
    "repeat",
    "main",
    "run1",
    "run2",
    "run3",
}


def parse_image_name(filename: str) -> NameInfo:
    stem = os.path.splitext(os.path.basename(filename))[0]
    info = NameInfo()
    match = re.match(r"^(?P<api>\d{10,14})_(?P<rest>.+)$", stem)
    if not match:
        return info
    info.uwi = match.group("api")
    tokens = match.group("rest").split("_")

    if len(tokens) >= 2 and tokens[-1].isdigit() and tokens[-2].isdigit():
        info.page = int(tokens[-2])
        info.page_count = int(tokens[-1])
        tokens = tokens[:-2]

    if tokens and re.fullmatch(r"\d+in", tokens[-1], flags=re.IGNORECASE):
        info.inches_per_100ft = int(tokens[-1][:-2])
        tokens = tokens[:-1]

    if tokens and tokens[-1].lower() in _PASS:
        info.pass_name = tokens[-1]
        tokens = tokens[:-1]

    if tokens:
        info.well_name = tokens[0]
        if len(tokens) > 1:
            info.log_type = "_".join(tokens[1:])
    return info
