"""Web application: depth-register a scanned well-log TIFF.

Run it locally:

    python3 app.py

Then open http://127.0.0.1:8765/
"""

from __future__ import annotations

import io
import json
import os
import re
import time
import uuid
import zipfile
from pathlib import Path

from flask import Flask, abort, jsonify, render_template, request, send_file
from PIL import Image
from werkzeug.utils import secure_filename

from depthreg.dra import DepthPoint, DraFile, LogSection, ScaleRect, dumps
from depthreg.register import open_frames, registration_for_frame
from depthreg.sample import render_sample_log

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024

SESSION_ROOT = Path(os.environ.get("DEPTHREG_SESSIONS", "/tmp/depthreg-sessions"))
SESSION_ROOT.mkdir(parents=True, exist_ok=True)
MAX_PIXELS = 150_000_000
_SID = re.compile(r"[0-9a-f]{32}")


def _check_origin() -> None:
    origin = request.headers.get("Origin")
    if not origin:
        return
    from urllib.parse import urlparse

    if urlparse(origin).netloc != request.host:
        abort(403)


def _session_dir(sid: str) -> Path:
    if not _SID.fullmatch(sid or ""):
        abort(404)
    path = (SESSION_ROOT / sid).resolve()
    if path.parent != SESSION_ROOT.resolve() or not path.is_dir():
        abort(404)
    return path


def _sweep() -> None:
    cutoff = time.time() - 12 * 3600
    for child in SESSION_ROOT.iterdir():
        try:
            if child.is_dir() and child.stat().st_mtime < cutoff:
                for item in child.iterdir():
                    item.unlink(missing_ok=True)
                child.rmdir()
        except OSError:
            continue


def _preview(image: Image.Image) -> Image.Image:
    width, height = image.size
    scale = 1.0
    if width > 1100:
        scale = 1100 / width
    if height * scale > 24000:
        scale = 24000 / height
    if scale >= 1:
        preview = image.convert("RGB")
    else:
        preview = image.convert("RGB").resize(
            (max(1, int(width * scale)), max(1, int(height * scale))),
            Image.Resampling.LANCZOS,
        )
    return preview


def _page_payload(sid: str, index: int, filename: str, image: Image.Image, rotation: int) -> dict:
    dra, recognition, warnings = registration_for_frame(
        image, filename, rotation=rotation
    )
    preview = _preview(image)
    folder = _session_dir(sid)
    preview_path = folder / f"preview-{index}.jpg"
    preview.save(preview_path, quality=72, optimize=True)
    rect = None
    if recognition.scale_rect:
        rect = list(recognition.scale_rect)
    return {
        "page": index,
        "width": recognition.width,
        "height": recognition.height,
        "dpi": recognition.dpi,
        "preview_url": f"/preview/{sid}/{index}",
        "preview_width": preview.width,
        "preview_height": preview.height,
        "uwi": dra.uwi if dra else "",
        "well_name": dra.well_name if dra else "",
        "log_type": dra.sections[0].description if dra and dra.sections else "",
        "inches_per_100ft": (
            dra.sections[0].inches_per_100ft if dra and dra.sections else recognition.inches_per_100ft or 2
        ),
        "units": "F",
        "pixels_per_foot": None if recognition.pixels_per_foot is None else float(recognition.pixels_per_foot),
        "scale_rect": rect,
        "warnings": warnings,
        "points": [
            {
                "depth": hit.depth,
                "x": hit.x,
                "y": hit.y,
                "confidence": round(hit.confidence, 2),
                "corrected": hit.corrected,
            }
            for hit in recognition.hits
        ],
        "grid_ys": [
            int(y) for y in recognition.grid_ys[:: max(1, len(recognition.grid_ys) // 1500)]
        ],
        "dra": dumps(dra) if dra else "",
    }


def _store_source(data: bytes, filename: str) -> tuple[str, list[dict]]:
    _sweep()
    sid = uuid.uuid4().hex
    folder = SESSION_ROOT / sid
    folder.mkdir()
    safe = secure_filename(filename) or "log.tif"
    (folder / "source.bin").write_bytes(data)
    (folder / "meta.json").write_text(json.dumps({"filename": safe}), encoding="utf-8")
    frames = open_frames(str(folder / "source.bin"))
    pages = []
    for index, frame in enumerate(frames):
        if frame.width * frame.height > MAX_PIXELS:
            raise ValueError(
                f"Page {index + 1} is {frame.width} by {frame.height} pixels, "
                "which is larger than this app will hold in memory."
            )
        pages.append(_page_payload(sid, index, safe, frame, rotation=0))
    return sid, pages


def _dra_from_body(body: dict) -> str:
    points = body.get("points") or []
    cleaned = []
    for point in points:
        cleaned.append(
            DepthPoint(
                depth=float(point["depth"]),
                x=int(round(float(point["x"]))),
                y=int(round(float(point["y"]))),
            )
        )
    cleaned.sort(key=lambda point: (point.y, point.depth))
    if len(cleaned) < 2:
        raise ValueError("Add at least two depth marks before writing a DRA file.")
    inches = int(body.get("inches_per_100ft") or 2)
    width = int(body.get("width") or (cleaned[0].x + 1))
    top = cleaned[0]
    base = cleaned[-1]
    section = LogSection(
        image_name=str(body.get("image_name") or "log.tif"),
        description=str(body.get("log_type") or ""),
        inches_per_100ft=inches,
        top_depth=top.depth,
        base_depth=base.depth,
        left=0,
        top=top.y,
        right=max(0, width - 1),
        bottom=base.y,
        points=cleaned,
    )
    rect = body.get("scale_rect")
    scale = None
    if isinstance(rect, list) and len(rect) == 4:
        scale = ScaleRect(*(int(value) for value in rect))
    units = "M" if str(body.get("units", "F")).upper() == "M" else "F"
    dra = DraFile(
        uwi=str(body.get("uwi") or ""),
        well_name=str(body.get("well_name") or ""),
        units=units,
        sections=[section],
        scale_rect=scale,
    )
    return dumps(dra)


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/register")
def register():
    _check_origin()
    upload = request.files.get("image")
    if upload is None or not upload.filename:
        return jsonify(error="Choose a TIFF log image."), 400
    filename = upload.filename
    if not filename.lower().endswith((".tif", ".tiff")):
        return jsonify(error="The file needs to be a .tif or .tiff scan."), 400
    try:
        sid, pages = _store_source(upload.read(), filename)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception:
        return jsonify(error="That TIFF could not be opened."), 400
    return jsonify(session_id=sid, filename=secure_filename(filename) or "log.tif", pages=pages)


@app.post("/api/sample")
def sample():
    _check_origin()
    image = render_sample_log()
    buffer = io.BytesIO()
    image.save(buffer, format="TIFF", compression="tiff_lzw", dpi=(200, 200))
    filename = "15051001770000_LUE1B_Laterolog_MainPass_2in_1_2.tif"
    sid, pages = _store_source(buffer.getvalue(), filename)
    return jsonify(
        session_id=sid,
        filename=filename,
        pages=pages,
        sample=True,
    )


@app.post("/api/reread")
def reread():
    _check_origin()
    body = request.get_json(silent=True) or {}
    folder = _session_dir(str(body.get("session_id") or ""))
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    rotation = int(body.get("rotation") or 0) % 360
    page = int(body.get("page") or 0)
    frames = open_frames(str(folder / "source.bin"))
    if page < 0 or page >= len(frames):
        return jsonify(error="That page is not in the file."), 400
    payload = _page_payload(folder.name, page, meta["filename"], frames[page], rotation)
    return jsonify(page=payload)


@app.post("/api/dra")
def download_dra():
    _check_origin()
    body = request.get_json(silent=True) or {}
    try:
        text = _dra_from_body(body)
    except (ValueError, KeyError, TypeError) as exc:
        return jsonify(error=str(exc) or "The depth marks could not be written."), 400
    name = str(body.get("download_name") or "log.dra")
    name = secure_filename(name) or "log.dra"
    if not name.lower().endswith(".dra"):
        name += ".dra"
    return send_file(
        io.BytesIO(text.encode("utf-8")),
        mimetype="text/plain",
        as_attachment=True,
        download_name=name,
    )


@app.post("/api/zip")
def download_zip():
    _check_origin()
    body = request.get_json(silent=True) or {}
    items = body.get("files") or []
    if not isinstance(items, list) or not items:
        return jsonify(error="There are no DRA files to pack."), 400
    if len(items) > 100:
        return jsonify(error="Pack at most 100 logs at a time."), 400
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        seen = set()
        for item in items:
            try:
                text = _dra_from_body(item)
            except (ValueError, KeyError, TypeError) as exc:
                return jsonify(error=str(exc)), 400
            name = secure_filename(str(item.get("download_name") or "log.dra")) or "log.dra"
            if not name.lower().endswith(".dra"):
                name += ".dra"
            if name in seen:
                stem, ext = os.path.splitext(name)
                name = f"{stem}-{len(seen)}{ext}"
            seen.add(name)
            archive.writestr(name, text)
    blob.seek(0)
    return send_file(
        blob,
        mimetype="application/zip",
        as_attachment=True,
        download_name="depth-registration.zip",
    )


@app.get("/preview/<sid>/<int:page>")
def preview(sid: str, page: int):
    folder = _session_dir(sid)
    path = folder / f"preview-{page}.jpg"
    if not path.is_file():
        abort(404)
    return send_file(path, mimetype="image/jpeg")


@app.errorhandler(413)
def too_large(_exc):
    return jsonify(error="That file is over 200 MB."), 413


if __name__ == "__main__":
    # 0.0.0.0 so Cursor's port forward can reach the app. Binding only
    # 127.0.0.1 accepts curl inside the VM and refuses the forwarded browser.
    app.run(host="0.0.0.0", port=8765, debug=False)
