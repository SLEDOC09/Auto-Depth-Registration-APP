"""Command line: depth-register one or more TIFF logs.

    python -m depthreg log.tif
    python -m depthreg *.tif --out-dir ./dra
"""

from __future__ import annotations

import argparse
import os
import sys

from depthreg.register import dra_text, open_frames, registration_for_frame


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read depth numbers on scanned well-log TIFFs and write GeoGraphix .dra files."
    )
    parser.add_argument("images", nargs="+", help="TIFF log images")
    parser.add_argument(
        "-o",
        "--out-dir",
        default=".",
        help="Directory for the .dra files (default: the current directory)",
    )
    parser.add_argument("--uwi", default="", help="API/UWI written into every file")
    parser.add_argument("--well", default="", help="Well name written into every file")
    parser.add_argument("--log-type", default="", help="Log description, such as Laterolog")
    parser.add_argument(
        "--scale",
        type=int,
        default=None,
        help="Paper scale in inches per 100 ft (1, 2, or 5). Default: from the file name, then from the image.",
    )
    parser.add_argument(
        "--units",
        choices=("F", "M"),
        default="F",
        help="Depth units: F feet or M meters",
    )
    args = parser.parse_args(argv)
    os.makedirs(args.out_dir, exist_ok=True)
    failures = 0
    for path in args.images:
        if not os.path.isfile(path):
            print(f"Missing file: {path}", file=sys.stderr)
            failures += 1
            continue
        try:
            frames = open_frames(path)
        except Exception as exc:  # Pillow raises several image errors.
            print(f"{path}: could not open ({exc})", file=sys.stderr)
            failures += 1
            continue
        stem = os.path.splitext(os.path.basename(path))[0]
        for index, frame in enumerate(frames):
            dra, recognition, warnings = registration_for_frame(
                frame,
                os.path.basename(path),
                uwi=args.uwi,
                well_name=args.well,
                log_type=args.log_type,
                inches_per_100ft=args.scale,
                units=args.units,
            )
            suffix = f"_p{index + 1}" if len(frames) > 1 else ""
            out_path = os.path.join(args.out_dir, f"{stem}{suffix}.dra")
            for warning in warnings:
                print(f"{os.path.basename(path)}: {warning}", file=sys.stderr)
            if dra is None:
                print(f"{path}: no DRA written", file=sys.stderr)
                failures += 1
                continue
            with open(out_path, "w", encoding="utf-8", newline="") as handle:
                handle.write(dra_text(dra))
            print(
                f"{out_path}: {len(recognition.hits)} depths, "
                f"{recognition.hits[0].depth:.0f}–{recognition.hits[-1].depth:.0f} "
                f"{'ft' if args.units == 'F' else 'm'}"
            )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
