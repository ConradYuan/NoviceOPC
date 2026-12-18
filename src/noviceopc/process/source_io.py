"""Reading and writing illumination source maps as plain text files (`.src`, `.csv`, `.txt`, `.json`).

The `.src` format is a documented ASCII source map: comment lines starting with `#` carry metadata, and the data is an
`N x N` matrix of intensities in the sigma plane -- `np.loadtxt(path, comments="#")` reads it directly. Rows run from
`+sigma_y` (top) to `-sigma_y` (bottom), columns from `-sigma_x` (left) to `+sigma_x` (right), matching how the maps
are drawn and how normal images are scanned. The reader is deliberately tolerant: plain matrices with or without a
dimension header, comma-separated tables with or without a coordinate-label border, and `orientation: bottom_first`
headers are all accepted. Intensities are clamped at zero; values above 1 (for example a 0..255 scanner dump) are
rescaled by their maximum, which leaves the imaging unchanged because the kernel normalises the source weight.

Qt-free: the GUI, the CLI and library users share one reader and one writer."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from ..kernel.optics import Source as KernelSource
from .source import EXPORT_GRID, PIXEL_N_MAX, PIXEL_N_MIN, Source, as_source, resample_pixels, source_text

SOURCE_MAP_EXTENSIONS = (".src", ".csv", ".txt", ".dat", ".json")


def source_matrix(source: KernelSource, grid_n: int | None = None) -> NDArray[np.float64]:
    """The source intensity as an `n x n` matrix with row 0 = +sigma_y (top) and column 0 = -sigma_x (left).

    A pixel source keeps its own grid (resampled only when `grid_n` asks for another size); any analytic source is
    sampled at the cell centres of a `grid_n x grid_n` grid (default `EXPORT_GRID`). Cells centred outside the pupil
    circle (sigma = 1) are zeroed, the same rule the kernel uses when it samples a pixel source."""
    src = as_source(source)
    if src.kind == "pixel" and src.pixel_n >= 2:
        base_n = src.pixel_n
        n = base_n if grid_n is None else int(grid_n)
        pixels = src.pixels if n == base_n else resample_pixels(src.pixels, n)
        grid = np.asarray(pixels, dtype=float).reshape(n, n).copy()
    else:
        n = EXPORT_GRID if grid_n is None else int(grid_n)
        axis = -1.0 + (np.arange(n) + 0.5) * 2.0 / n
        sx, sy = np.meshgrid(axis, axis)
        grid = np.clip(np.asarray(src(sx, sy), dtype=float), 0.0, 1.0)
    centres = -1.0 + (np.arange(n) + 0.5) * 2.0 / n
    cx, cy = np.meshgrid(centres, centres)
    grid = np.where(cx * cx + cy * cy <= 1.0 + 1e-12, grid, 0.0)
    return np.asarray(grid[::-1, :], dtype=np.float64)


def write_source_map(path: str | Path, source: KernelSource, grid_n: int | None = None) -> int:
    """Write `source` to `path`; returns the grid side written.

    The extension picks the format: `.src` / `.txt` / `.dat` write the documented `#`-commented matrix, `.csv` writes
    the bare comma-separated matrix, and `.json` stores the same matrix with metadata in a JSON object."""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix not in ("", ".src", ".csv", ".txt", ".dat", ".json"):
        raise ValueError(f"unsupported source map format {suffix!r}; use .src, .csv, .txt or .json")
    src = as_source(source)
    matrix = source_matrix(src, grid_n)
    n = int(matrix.shape[0])
    if suffix == ".json":
        payload = {
            "format": "noviceopc-source-map",
            "version": 1,
            "grid": [n, n],
            "domain": [-1.0, 1.0, -1.0, 1.0],
            "orientation": "top_first",
            "description": "row 0 = +sigma_y (top), column 0 = -sigma_x (left); intensity 0..1",
            "source": source_text(src),
            "rows": [[float(v) for v in row] for row in matrix],
        }
        p.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return n
    if suffix == ".csv":
        lines = [",".join(f"{float(v):.6f}" for v in row) for row in matrix]
    else:
        lines = [
            "# NoviceOPC illumination source map (src-v1)",
            f"# grid: {n} x {n}",
            "# domain: sigma_x, sigma_y in [-1, 1]",
            "# orientation: top_first (first row = +sigma_y, first column = -sigma_x)",
            "# values: intensity 0..1; values above 1 are rescaled on read",
            f"# source: {source_text(src)}",
        ]
        lines.extend(" ".join(f"{float(v):.6f}" for v in row) for row in matrix)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return n


def read_source_map(path: str | Path) -> Source:
    """Read a source map file into a `pixel` Source; raises ValueError with the reason when the file is unusable."""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix not in SOURCE_MAP_EXTENSIONS:
        raise ValueError(f"unsupported source map format {suffix!r}; use .src, .csv, .txt or .json")
    try:
        text = p.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("source map is not UTF-8 text") from exc
    if suffix == ".json":
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"not valid JSON: {exc}") from exc
        return _from_json(raw)
    return _from_text(text)


# ------------------------------------------------------------------------------------------------ reading helpers
def _from_json(raw: object) -> Source:
    if not isinstance(raw, dict):
        raise ValueError("JSON source map must be an object with 'rows' or 'values'")
    data = raw.get("rows", raw.get("values"))
    if data is None:
        raise ValueError("JSON source map needs 'rows' or 'values'")
    try:
        arr = np.asarray(data, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError("JSON source map values must be numbers") from exc
    expected_n: int | None = None
    grid = raw.get("grid")
    if isinstance(grid, (list, tuple)) and len(grid) == 2:
        try:
            a, b = int(grid[0]), int(grid[1])
        except (TypeError, ValueError) as exc:
            raise ValueError("JSON 'grid' must be two integers") from exc
        if a != b:
            raise ValueError(f"source map must be square, got grid {a}x{b}")
        expected_n = a
    if arr.ndim == 1:
        n = expected_n or int(round(math.sqrt(arr.size)))
        if n < 1 or n * n != arr.size:
            raise ValueError(f"cannot reshape {arr.size} values into a square grid")
        arr = arr.reshape(n, n)
    orientation = raw.get("orientation", raw.get("row_order", "top_first"))
    top_first = _top_first(str(orientation))
    return _matrix_to_source(arr, first_row_is_top=top_first, expected_n=expected_n)


_NUMBER = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")


def _is_number(token: str) -> bool:
    return bool(_NUMBER.match(token.strip()))


def _split_tokens(line: str) -> list[str]:
    if "," in line:
        return [t.strip() for t in line.split(",")]
    if ";" in line:
        return [t.strip() for t in line.split(";")]
    return line.split()


def _parse_meta(line: str) -> tuple[str, str]:
    body = line.lstrip("#;%").strip()
    for sep in (":", "="):
        if sep in body:
            key, _, value = body.partition(sep)
            return key.strip().lower().replace(" ", "_"), value.strip()
    return body.lower(), ""


def _top_first(value: str) -> bool:
    text = value.strip().lower()
    if any(word in text for word in ("bottom", "y-up", "y_up", "lowest", "min_y", "row0=min", "-sigma_y")):
        return False
    return True


def _grid_hint(value: str) -> int | None:
    match = re.search(r"(\d+)\s*(?:x|×|,|\s)\s*(\d+)", value, flags=re.IGNORECASE)
    if not match:
        return None
    a, b = int(match.group(1)), int(match.group(2))
    if a != b:
        raise ValueError(f"source map must be square, got grid {a}x{b}")
    return a


def _from_text(text: str) -> Source:
    top_first = True
    hint: int | None = None
    data_lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line[0] in "#;%":
            key, value = _parse_meta(line)
            if key in ("orientation", "row_order", "first_row"):
                top_first = _top_first(value)
            elif key in ("grid", "size"):
                hint = _grid_hint(value)
            continue
        if "#" in line:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
        data_lines.append(line)
    if not data_lines:
        raise ValueError("source map has no data rows")

    token_rows: list[list[str]] = []
    for line in data_lines:
        tokens = _split_tokens(line)
        while tokens and tokens[-1] == "":
            tokens.pop()
        if tokens:
            token_rows.append(tokens)
    if not token_rows:
        raise ValueError("source map has no data rows")
    cleaned: list[list[str]] = []
    started = False
    for tokens in token_rows:
        if not any(_is_number(t) for t in tokens):
            if started:
                raise ValueError(f"non-numeric row in source map: {' '.join(tokens)!r}")
            continue                                # a free-text title line before the table
        cleaned.append(tokens)
        started = True
    token_rows = cleaned
    if not token_rows:
        raise ValueError("source map has no data rows")

    # A first line of exactly "N N" (or just "N") followed by N rows of N values is a dimension header, not data.
    if len(token_rows) >= 2 and len(token_rows[0]) == 1 and token_rows[0][0].isdigit():
        side = int(token_rows[0][0])
        if side >= PIXEL_N_MIN and len(token_rows) - 1 == side and all(len(r) == side for r in token_rows[1:]):
            token_rows = token_rows[1:]
            hint = side if hint is None else hint
    if len(token_rows) >= 3:
        first = token_rows[0]
        if len(first) == 2 and all(t.isdigit() for t in first) and int(first[0]) == int(first[1]):
            side = int(first[0])
            if side >= PIXEL_N_MIN and len(token_rows) - 1 == side and all(len(r) == side for r in token_rows[1:]):
                token_rows = token_rows[1:]
                hint = side if hint is None else hint

    # A coordinate-labelled table (e.g. ", -0.9, 0.0, 0.9" on the first line) has a text/empty top-left cell.
    labeled = False
    header_width = 0
    if token_rows and not _is_number(token_rows[0][0]):
        rest = token_rows[0][1:]
        if rest and all(_is_number(t) for t in rest):
            labeled = True
            header_width = len(token_rows[0])
            token_rows = token_rows[1:]

    numbers: list[list[float]] = []
    for tokens in token_rows:
        if not tokens:
            continue
        start = 0
        if not _is_number(tokens[0]):
            start = 1                      # a row label such as "-0.9" written as text, or a coordinate column
        elif labeled and len(tokens) == header_width:
            start = 1                      # numeric y label of a labelled table
        vals: list[float] = []
        for token in tokens[start:]:
            if not _is_number(token):
                raise ValueError(f"non-numeric entry {token!r} in source map")
            vals.append(float(token))
        if not vals:
            raise ValueError("source map contains an empty data row")
        numbers.append(vals)
    if not numbers:
        raise ValueError("source map has no data rows")
    width = len(numbers[0])
    if any(len(row) != width for row in numbers):
        raise ValueError("source map rows have different lengths")
    if len(numbers) != width:
        raise ValueError(f"source map must be square, got {len(numbers)}x{width}")
    return _matrix_to_source(np.asarray(numbers, dtype=float), first_row_is_top=top_first, expected_n=hint)


def _matrix_to_source(matrix: NDArray[np.float64], *, first_row_is_top: bool = True,
                      expected_n: int | None = None) -> Source:
    arr = np.asarray(matrix, dtype=float)
    if arr.ndim != 2:
        raise ValueError(f"source map must be a 2-D grid, got {arr.ndim}-D")
    rows, cols = arr.shape
    if rows != cols:
        raise ValueError(f"source map must be square, got {rows}x{cols}")
    if rows < PIXEL_N_MIN:
        raise ValueError(f"source map grid must be at least {PIXEL_N_MIN}x{PIXEL_N_MIN}, got {rows}x{cols}")
    if rows > PIXEL_N_MAX:
        raise ValueError(f"source map grid {rows}x{cols} exceeds the supported {PIXEL_N_MAX}x{PIXEL_N_MAX}")
    if expected_n is not None and expected_n != rows:
        raise ValueError(f"source map grid header says {expected_n}x{expected_n}, data is {rows}x{cols}")
    if not np.isfinite(arr).all():
        raise ValueError("source map contains NaN or infinite values")
    arr = np.clip(arr, 0.0, None)
    peak = float(arr.max())
    if peak <= 0.0:
        raise ValueError("source map has no positive intensity")
    if peak > 1.0:
        arr = arr / peak
    grid = np.asarray(arr[::-1, :] if first_row_is_top else arr, dtype=float).copy()
    centres = -1.0 + (np.arange(rows) + 0.5) * 2.0 / rows
    cx, cy = np.meshgrid(centres, centres)
    grid = np.where(cx * cx + cy * cy <= 1.0 + 1e-12, grid, 0.0)
    return Source(kind="pixel", pixels=tuple(float(v) for v in grid.ravel()))
