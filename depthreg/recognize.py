"""Find printed depth labels on a scanned well-log image.

The depth track is a vertical column of numbers, usually every 10, 50, or
100 feet, sitting on the major grid. Curve scales along the top of the log
are horizontal and are not depths. The recognizer:

1. Drops long grid lines so they do not cut the digits in half.
2. Groups the remaining ink into text-sized blobs.
3. Reads each blob with two Tesseract modes.
4. Keeps the vertical series whose values fall on one depth-versus-pixel line.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import numpy as np
from PIL import Image, ImageOps
import pytesseract


@dataclass
class DepthHit:
    depth: float
    x: int
    y: int
    confidence: float
    corrected: bool = False


@dataclass
class Recognition:
    width: int
    height: int
    dpi: float
    hits: list[DepthHit] = field(default_factory=list)
    inches_per_100ft: int | None = None
    pixels_per_foot: float | None = None
    scale_rect: tuple[int, int, int, int] | None = None
    grid_ys: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


_NICE_STEPS = (1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000)
_OCR_CONFIG = {
    7: "--psm 7 -c tessedit_char_whitelist=0123456789",
    8: "--psm 8 -c tessedit_char_whitelist=0123456789",
}


def image_dpi(image: Image.Image) -> float:
    dpi = image.info.get("dpi")
    if isinstance(dpi, (tuple, list)) and dpi and dpi[0]:
        value = float(dpi[0])
        if 50 <= value <= 1200:
            return value
    return 200.0


def to_grayscale(image: Image.Image) -> np.ndarray:
    if image.mode == "1":
        gray = image.convert("L")
    elif image.mode in {"L", "P"}:
        gray = image.convert("L")
    else:
        gray = image.convert("L")
    array = np.asarray(gray, dtype=np.uint8)
    if array.size and float(array.mean()) < 110:
        array = 255 - array
    return array


def _ink_mask(array: np.ndarray) -> np.ndarray:
    # Otsu. Scanned logs are nearly black-and-white, so the valley is wide.
    hist = np.bincount(array.ravel(), minlength=256).astype(np.float64)
    total = hist.sum()
    if total == 0:
        return np.zeros(array.shape, dtype=bool)
    index = np.arange(256)
    sum_total = (hist * index).sum()
    weight_background = 0.0
    sum_background = 0.0
    best_variance = -1.0
    threshold = 180
    for value in range(256):
        weight_background += hist[value]
        if weight_background == 0:
            continue
        weight_foreground = total - weight_background
        if weight_foreground == 0:
            break
        sum_background += value * hist[value]
        mean_background = sum_background / weight_background
        mean_foreground = (sum_total - sum_background) / weight_foreground
        variance = weight_background * weight_foreground * (mean_background - mean_foreground) ** 2
        if variance > best_variance:
            best_variance = variance
            threshold = value
    return array <= threshold


def _close_vertical(ink: np.ndarray, radius: int) -> np.ndarray:
    """Rejoin digit strokes that a removed grid line split, without merging labels."""
    if radius <= 0:
        return ink
    dilated = ink.copy()
    for offset in range(1, radius + 1):
        dilated[offset:] |= ink[:-offset]
        dilated[:-offset] |= ink[offset:]
    closed = dilated.copy()
    for offset in range(1, radius + 1):
        above = np.ones_like(closed)
        below = np.ones_like(closed)
        above[offset:] = dilated[:-offset]
        below[:-offset] = dilated[offset:]
        closed &= above
        closed &= below
    return closed


def _erase_long_runs(ink: np.ndarray, min_run: int, axis: int) -> np.ndarray:
    """Clear straight grid strokes without eating the short strokes of a digit."""
    if min_run < 8:
        return ink
    cleaned = ink.copy()
    if axis == 1:
        for y in range(cleaned.shape[0]):
            row = cleaned[y]
            x = 0
            width = row.shape[0]
            while x < width:
                if not row[x]:
                    x += 1
                    continue
                end = x + 1
                while end < width and row[end]:
                    end += 1
                if end - x >= min_run:
                    row[x:end] = False
                x = end
    else:
        for x in range(cleaned.shape[1]):
            column = cleaned[:, x]
            y = 0
            height = column.shape[0]
            while y < height:
                if not column[y]:
                    y += 1
                    continue
                end = y + 1
                while end < height and column[end]:
                    end += 1
                if end - y >= min_run:
                    column[y:end] = False
                y = end
    return cleaned


def _blobs(
    ink: np.ndarray,
    x0: int,
    x1: int,
    min_height: int,
    max_height: int,
    gap: int,
) -> list[tuple[int, int, int, int]]:
    """Group rows of ink inside [x0, x1) into one box per depth label.

    The gap is wide enough to bridge a grid line that was erased through
    the middle of a digit, and narrow enough to keep the next depth separate.
    """
    band = ink[:, x0:x1]
    rows = np.where(band.any(axis=1))[0]
    if rows.size == 0:
        return []
    gap = max(4, gap)
    splits = np.where(np.diff(rows) > gap)[0]
    starts = np.concatenate(([rows[0]], rows[splits + 1]))
    ends = np.concatenate((rows[splits], [rows[-1]]))
    boxes = []
    min_width = max(8, min_height)
    max_width = max_height * 8
    for top, bottom in zip(starts, ends):
        height = int(bottom - top + 1)
        if height < min_height or height > max_height:
            continue
        cols = np.where(band[top : bottom + 1].any(axis=0))[0]
        if cols.size == 0:
            continue
        left = int(cols[0] + x0)
        right = int(cols[-1] + x0)
        width = right - left + 1
        if width < min_width or width > max_width:
            continue
        if width < height * 0.85:
            continue
        boxes.append((left, int(top), right, int(bottom)))
    return boxes


def _read_blob(array: np.ndarray, box: tuple[int, int, int, int]) -> list[int]:
    left, top, right, bottom = box
    pad = 8
    crop = array[
        max(0, top - pad) : min(array.shape[0], bottom + 1 + pad),
        max(0, left - pad) : min(array.shape[1], right + 1 + pad),
    ]
    if crop.size == 0:
        return []
    image = Image.fromarray(crop, mode="L")
    if image.height < 28:
        image = image.resize((image.width * 2, image.height * 2), Image.Resampling.NEAREST)
    image = ImageOps.expand(image, border=20, fill=255)
    found: list[int] = []
    for config in _OCR_CONFIG.values():
        try:
            text = pytesseract.image_to_string(image, config=config, timeout=4)
        except RuntimeError:
            continue
        digits = "".join(ch for ch in text if ch.isdigit())
        if not digits or len(digits) > 5:
            continue
        value = int(digits)
        if 0 <= value <= 40000:
            found.append(value)
    return found


def _nice_step(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    deltas = [abs(b - a) for a, b in zip(values, values[1:]) if abs(b - a) > 0.5]
    if not deltas:
        return None
    median = float(np.median(deltas))
    return min(_NICE_STEPS, key=lambda step: abs(step - median) / step)


def _solve_series(
    blobs: list[tuple[tuple[int, int, int, int], list[int]]],
) -> list[tuple[tuple[int, int, int, int], float, bool, float]]:
    """Pick the depth-versus-y line that the printed numbers agree on.

    Returns (box, depth, corrected, confidence) for each kept label.
    """
    usable = [(box, sorted(set(hyps))) for box, hyps in blobs if hyps]
    usable.sort(key=lambda item: (item[0][1] + item[0][3]) / 2)
    if len(usable) < 2:
        return []

    def y_of(box: tuple[int, int, int, int]) -> float:
        return (box[1] + box[3]) / 2

    best_score = None
    best: list[tuple[int, float]] | None = None
    count = len(usable)
    for i in range(count - 1):
        yi = y_of(usable[i][0])
        for j in range(i + 1, count):
            yj = y_of(usable[j][0])
            dy = yj - yi
            if dy < 8:
                continue
            for di in usable[i][1]:
                for dj in usable[j][1]:
                    if dj <= di:
                        continue
                    slope = (dj - di) / dy  # feet per pixel
                    pixels_per_foot = 1.0 / slope
                    if not (0.4 <= pixels_per_foot <= 40):
                        continue
                    chosen: list[tuple[int, float, float]] = []
                    residual = 0.0
                    for index, (box, hyps) in enumerate(usable):
                        predicted = di + slope * (y_of(box) - yi)
                        hyp = min(hyps, key=lambda value: abs(value - predicted))
                        error = abs(hyp - predicted)
                        tolerance = max(12.0, 0.08 * max(dj - di, 1))
                        if error <= tolerance:
                            chosen.append((index, float(hyp), error))
                            residual += error
                    if len(chosen) < 2:
                        continue
                    # Prefer more labels, then a tighter fit, then a longer span.
                    span = y_of(usable[chosen[-1][0]][0]) - y_of(usable[chosen[0][0]][0])
                    score = (len(chosen), -residual / len(chosen), span)
                    if best_score is None or score > best_score:
                        best_score = score
                        best = [(index, depth) for index, depth, _error in chosen]

    if not best or len(best) < 2:
        return []

    assigned = {index: depth for index, depth in best}
    ordered = sorted(assigned, key=lambda index: y_of(usable[index][0]))
    depths = [assigned[index] for index in ordered]
    step = _nice_step(depths)
    results = []
    for index in ordered:
        box, hyps = usable[index]
        depth = assigned[index]
        corrected = False
        confidence = 1.0 if hyps.count(int(round(depth))) >= 1 and len(set(hyps)) == 1 else 0.7
        if step and len(ordered) >= 4:
            # A one-digit miss still lands near the line. Replace it when the
            # line predicts a regular station and every reader missed it.
            y = y_of(box)
            # Refit locally from the assigned neighbors.
            ys = np.array([y_of(usable[i][0]) for i in ordered], dtype=float)
            ds = np.array(depths, dtype=float)
            slope, intercept = np.polyfit(ys, ds, 1)
            predicted = intercept + slope * y
            rounded = round(predicted / step) * step
            if abs(rounded - predicted) <= max(8.0, step * 0.15):
                if all(_digit_distance(str(int(hyp)), str(int(rounded))) <= 1 for hyp in hyps):
                    if int(rounded) not in hyps and abs(rounded - depth) >= step * 0.5:
                        depth = float(rounded)
                        corrected = True
                        confidence = 0.45
                    elif int(round(depth)) != int(rounded) and _digit_distance(
                        str(int(round(depth))), str(int(rounded))
                    ) <= 1:
                        depth = float(rounded)
                        corrected = True
                        confidence = 0.55
        if len(set(hyps)) == 1 and not corrected:
            confidence = 0.95
        elif not corrected and int(round(depth)) in hyps:
            confidence = 0.8
        results.append((box, float(depth), corrected, confidence))
    return results


def _digit_distance(left: str, right: str) -> int:
    if abs(len(left) - len(right)) > 1:
        return 99
    previous = list(range(len(right) + 1))
    for i, ch_left in enumerate(left, start=1):
        current = [i]
        for j, ch_right in enumerate(right, start=1):
            insert = current[j - 1] + 1
            delete = previous[j] + 1
            replace = previous[j - 1] + (ch_left != ch_right)
            current.append(min(insert, delete, replace))
        previous = current
    return previous[-1]


def _column_slices(ink: np.ndarray, dpi: float) -> list[tuple[int, int]]:
    """Vertical bands that contain stacked text rather than a curve trace."""
    height, width = ink.shape
    inch = max(dpi, 72)
    window = max(3, int(round(0.08 * inch)))
    proj = ink.sum(axis=0).astype(np.float64)
    kernel = np.ones(window) / window
    smooth = np.convolve(proj, kernel, mode="same")
    if smooth.max() <= 0:
        return []
    cutoff = max(8.0, float(np.percentile(smooth[smooth > 0], 55)) if np.any(smooth > 0) else 8.0)
    slices = []
    x = 0
    min_width = int(0.18 * inch)
    max_width = int(1.7 * inch)
    while x < width:
        if smooth[x] < cutoff:
            x += 1
            continue
        end = x + 1
        while end < width and smooth[end] >= cutoff:
            end += 1
        if min_width <= (end - x) <= max_width:
            pad = int(0.08 * inch)
            slices.append((max(0, x - pad), min(width, end + pad)))
        x = end
    # Depth tracks are narrow. Keep the left-most few and the right-most one
    # so a log with the depth track on the right still has a chance.
    slices.sort()
    if len(slices) > 4:
        slices = slices[:3] + slices[-1:]
    if not slices:
        slices = [(0, min(width, int(0.28 * width)))]
    return slices


def _major_grid(ink: np.ndarray) -> list[int]:
    height, width = ink.shape
    x0 = int(width * 0.22)
    x1 = int(width * 0.96)
    if x1 <= x0:
        return []
    frac = ink[:, x0:x1].mean(axis=1)
    ys = []
    y = 0
    while y < height:
        if frac[y] < 0.35:
            y += 1
            continue
        end = y + 1
        while end < height and frac[end] >= 0.35:
            end += 1
        thickness = end - y
        if thickness >= 2 or float(frac[y:end].max()) >= 0.7:
            ys.append((int(round((y + end - 1) / 2)), thickness))
        y = end
    if not ys:
        return []
    majors = [pos for pos, thickness in ys if thickness >= 2]
    return majors or [pos for pos, _thickness in ys]


def _snap(y: float, grid: list[int], dpi: float) -> int:
    if not grid:
        return int(round(y))
    limit = 0.22 * dpi
    nearest = min(grid, key=lambda pos: abs(pos - y))
    if abs(nearest - y) <= limit:
        return int(nearest)
    return int(round(y))


def _scale_rect(ink: np.ndarray, first_y: int, dpi: float) -> tuple[int, int, int, int] | None:
    """The track-scale band is the ink cluster just above the first depth line."""
    look = int(1.4 * dpi)
    top = max(0, first_y - look)
    if first_y - top < int(0.2 * dpi):
        return None
    band = ink[top:first_y, :]
    rows = np.where(band.any(axis=1))[0]
    if rows.size == 0:
        return None
    splits = np.where(np.diff(rows) > int(0.08 * dpi))[0]
    start = int(rows[splits[-1] + 1]) if splits.size else int(rows[0])
    end = int(rows[-1])
    rect_top = top + start
    rect_bottom = top + end
    height = rect_bottom - rect_top
    if not (0.15 * dpi <= height <= 1.3 * dpi):
        return None
    sliver = ink[rect_top : rect_bottom + 1, :]
    cols = np.where(sliver.any(axis=0))[0]
    if cols.size == 0 or (int(cols[-1]) - int(cols[0])) < 0.35 * ink.shape[1]:
        return None
    return (int(cols[0]), rect_top, int(cols[-1]), rect_bottom)


_CONFUSIONS = {
    ("3", "8"),
    ("8", "3"),
    ("0", "8"),
    ("8", "0"),
    ("5", "6"),
    ("6", "5"),
    ("1", "7"),
    ("7", "1"),
    ("4", "9"),
    ("9", "4"),
    ("0", "6"),
    ("6", "0"),
    ("2", "7"),
    ("7", "2"),
    ("0", "9"),
    ("9", "0"),
    ("8", "9"),
    ("9", "8"),
    ("3", "5"),
    ("5", "3"),
}


def _one_confusion(left: str, right: str) -> bool:
    """True when the strings match, or differ by one typical OCR mixup."""
    if left == right:
        return True
    if len(left) != len(right):
        return False
    diffs = [(a, b) for a, b in zip(left, right) if a != b]
    return len(diffs) == 1 and diffs[0] in _CONFUSIONS


def _column_score(boxes: list[tuple[int, int, int, int]], dpi: float) -> float:
    if len(boxes) < 2:
        return -1.0
    ys = sorted((box[1] + box[3]) / 2 for box in boxes)
    deltas = np.diff(ys)
    deltas = deltas[deltas > 0.15 * dpi]
    if deltas.size < 1:
        return -1.0
    median = float(np.median(deltas))
    if median < 0.25 * dpi:
        return -1.0
    variation = float(np.std(deltas)) / median
    span = ys[-1] - ys[0]
    return len(boxes) * span / (1.0 + variation)


def _rescue(paired, solved):
    """Pull back a label the line fit skipped when the miss is a single mixup.

    A grid line through a 3 often makes Tesseract read 8. The station is still
    sitting on the same pixel spacing as the depths that did read cleanly.
    """
    if len(solved) < 4:
        return solved
    ordered = sorted(solved, key=lambda item: item[0][1])
    ys = np.array([(box[1] + box[3]) / 2 for box, _depth, _corrected, _confidence in ordered])
    depths = np.array([depth for _box, depth, _corrected, _confidence in ordered], dtype=float)
    slope, intercept = np.polyfit(ys, depths, 1)
    step = _nice_step(list(depths))
    if not step or slope <= 0:
        return solved
    spacing = step / slope
    first_y = ys[0]
    last_y = ys[-1]
    kept = {box for box, _depth, _corrected, _confidence in ordered}
    extra = []
    for box, hyps in paired:
        if box in kept or not hyps:
            continue
        y = (box[1] + box[3]) / 2
        if y < first_y - 0.45 * spacing or y > last_y + 1.4 * spacing:
            continue
        predicted = intercept + slope * y
        rounded = round(predicted / step) * step
        if abs(rounded - predicted) > max(8.0, 0.2 * step):
            continue
        expected_y = (rounded - intercept) / slope
        if abs(expected_y - y) > 0.4 * spacing:
            continue
        target = str(int(rounded))
        if not any(_one_confusion(str(int(hyp)), target) for hyp in hyps):
            continue
        extra.append((box, float(rounded), True, 0.5))
    return ordered + extra


def _estimate_scale(pixels_per_foot: float, dpi: float) -> int | None:
    inches = pixels_per_foot * 100.0 / dpi
    choices = (1, 2, 5, 10)
    nearest = min(choices, key=lambda choice: abs(choice - inches))
    if abs(nearest - inches) / nearest > 0.35:
        return None
    return nearest


def recognize(image: Image.Image) -> Recognition:
    """Read depth labels from one log frame."""
    dpi = image_dpi(image)
    array = to_grayscale(image)
    height, width = array.shape
    result = Recognition(width=width, height=height, dpi=dpi)
    if width < 40 or height < 40:
        result.warnings.append("The image is too small to contain a depth track.")
        return result

    ink = _ink_mask(array)
    cleaned = _erase_long_runs(ink, max(12, int(0.45 * dpi)), axis=1)
    cleaned = _erase_long_runs(cleaned, max(12, int(0.55 * dpi)), axis=0)
    closed = _close_vertical(cleaned, radius=max(2, int(round(0.015 * dpi))))
    page = np.where(closed, 0, 255).astype(np.uint8)
    min_height = max(10, int(0.055 * dpi))
    max_height = max(min_height + 4, int(0.45 * dpi))
    gap = int(0.09 * dpi)

    columns = _column_slices(cleaned, dpi)
    ranked: list[tuple[float, list[tuple[int, int, int, int]]]] = []
    for x0, x1 in columns:
        boxes = _blobs(cleaned, x0, x1, min_height, max_height, gap)
        score = _column_score(boxes, dpi)
        if score > 0:
            ranked.append((score, boxes))
    ranked.sort(key=lambda item: item[0], reverse=True)

    solved = []
    for _score, boxes in ranked[:2]:
        if len(boxes) > 400:
            boxes = boxes[:400]
        # Tesseract is a subprocess. Running several at once on this image
        # made it drop digits, so the depth track is read one label at a time.
        readings = [_read_blob(page, box) for box in boxes]
        paired = [(box, hyps) for box, hyps in zip(boxes, readings) if hyps]
        solved = _rescue(paired, _solve_series(paired))
        if len(solved) >= 2:
            break
        solved = []

    if len(solved) < 2:
        result.warnings.append(
            "No depth numbers were read. The depth track may be faint, or the page may be rotated."
        )
        return result
    grid = _major_grid(ink)
    result.grid_ys = grid
    hits: list[DepthHit] = []
    for box, depth, corrected, confidence in solved:
        left, top, right, bottom = box
        center_y = (top + bottom) / 2
        snapped = _snap(center_y, grid, dpi)
        hits.append(
            DepthHit(
                depth=float(depth),
                x=int(round((left + right) / 2)),
                y=snapped,
                confidence=confidence,
                corrected=corrected,
            )
        )
    hits.sort(key=lambda hit: hit.y)
    # Drop a label that landed on the same grid line as another.
    unique: list[DepthHit] = []
    for hit in hits:
        if unique and abs(hit.y - unique[-1].y) <= 2:
            if hit.confidence > unique[-1].confidence:
                unique[-1] = hit
            continue
        unique.append(hit)
    result.hits = unique

    if len(unique) >= 2:
        ys = np.array([hit.y for hit in unique], dtype=float)
        ds = np.array([hit.depth for hit in unique], dtype=float)
        if ys[-1] != ys[0]:
            pixels_per_foot = float((ys[-1] - ys[0]) / (ds[-1] - ds[0]))
            if pixels_per_foot > 0:
                result.pixels_per_foot = pixels_per_foot
                result.inches_per_100ft = _estimate_scale(pixels_per_foot, dpi)
        result.scale_rect = _scale_rect(ink, unique[0].y, dpi)

    corrected = sum(1 for hit in unique if hit.corrected)
    if corrected:
        result.warnings.append(
            f"{corrected} depth label{'s were' if corrected != 1 else ' was'} adjusted to stay on the depth line. Check those marks."
        )
    if len(unique) < 4:
        result.warnings.append(
            "Only a few depth labels were read. Add any missing stations before using the file."
        )
    if result.pixels_per_foot:
        deltas = np.diff(ds) if len(unique) >= 2 else np.array([])
        if deltas.size and float(np.std(deltas)) > 0.25 * float(np.median(deltas)):
            result.warnings.append(
                "Depth spacing is uneven. The paper may be stretched, or a label was misread."
            )
    return result


def recognize_image(image: Image.Image, rotation: int = 0) -> Recognition:
    """Recognize one frame, rotating it first when asked.

    Landscape scans are tried on their side when the upright pass finds nothing.
    """
    rotation = rotation % 360
    if rotation:
        image = image.rotate(-rotation, expand=True)
    found = recognize(image)
    if found.hits or rotation:
        return found
    if image.width > image.height * 1.15:
        best = found
        for extra in (90, 270):
            turned = image.rotate(-extra, expand=True)
            attempt = recognize(turned)
            if len(attempt.hits) > len(best.hits):
                best = attempt
                best.warnings.insert(0, f"The scan was read after rotating it {extra} degrees.")
        return best
    return found
