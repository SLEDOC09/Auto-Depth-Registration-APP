# Depth Register

Reads the depth numbers printed on a scanned well-log TIFF and writes a GeoGraphix depth-registration file (`.dra`).

The output uses the same records Neuralog writes for GeoGraphix: `FILE`, `WELL`, `LOG`, optional `CURV`, and one `DPTH` line per depth station. A log named `15051001770000_LUE1B_Laterolog_MainPass_2in_1_2.tif` produces `15051001770000_LUE1B_Laterolog_MainPass_2in_1_2.dra`, with the API, well, log type, and 2 in/100 ft scale taken from the file name.

## Run the application

Tesseract has to be installed (`tesseract-ocr` on Debian/Ubuntu). Then:

```bash
python3 -m pip install -r requirements.txt
python3 app.py
```

Open http://127.0.0.1:8765/ . Drop one or more TIFF logs, check the marks, correct any that were adjusted, and download the `.dra` file. The sample laterolog button runs the same path on a built-in scan so the screen can be tried with no file.

## Register a folder from the terminal

```bash
python3 -m depthreg *.tif --out-dir ./dra
```

Each TIFF is written next to a `.dra` of the same name. Add `--uwi`, `--well`, `--log-type`, or `--scale` when the file name does not already carry them.

## What it looks for

Depth labels are the stack of numbers in the depth track, usually every 100 ft. The horizontal scale bar at the top of the log (0.2, 1, 10, 100, 1000) is not a depth. A grid line drawn through a digit is removed before the number is read. When a label is still one digit off, it is moved onto the depth line and marked "check" in the application.
