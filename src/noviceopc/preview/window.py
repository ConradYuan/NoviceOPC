"""The process window: how much dose and defocus the print actually survives.

A Bossung curve is one feature's CD against defocus, drawn once per dose. The window is the region where that CD stays
inside its spec, and its width in focus (depth of focus) and in dose (exposure latitude) is what "this correction is
manufacturable" means.

Qt-free. One aerial image per defocus is enough: dose only moves the resist threshold, so the expensive imaging is not
repeated for every dose point."""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

import numpy as np
import shapely

from ..kernel.geometry import Polygon, offset
from ..kernel.opc.common import ProcessModel
from ..kernel.optics import Grid, transmission_from_polygons
from ..kernel.resist import ConstantThreshold
from ..process import Recipe
from .factory import layout_extent
from .quality import STANDARD, Quality

MIN_NILS = 1.0                     # below this image log slope a "CD" is noise, not a poly line edge
DEFAULT_DOSES = (0.88, 0.92, 0.96, 1.00, 1.04, 1.08, 1.12)
DEFAULT_DEFOCUS = (-100.0, -75.0, -50.0, -25.0, 0.0, 25.0, 50.0, 75.0, 100.0)


@dataclass(frozen=True)
class Probe:
    """Where the CD is measured: a point inside the feature that should print."""

    x: float
    y: float


@dataclass(frozen=True)
class Point:
    dose: float                    # relative dose; 1.0 = nominal
    defocus_nm: float
    cd_nm: float | None            # None when the feature does not print (or merges) at this point


@dataclass(frozen=True)
class Spec:
    """The CD target and how far it may move."""

    cd_nominal: float              # printed CD at nominal dose and focus
    tol_nm: float

    @property
    def low(self) -> float:
        return self.cd_nominal - self.tol_nm

    @property
    def high(self) -> float:
        return self.cd_nominal + self.tol_nm


@dataclass(frozen=True)
class FocusRow:
    """The in-spec dose interval at one defocus."""

    defocus_nm: float
    dose_lo: float | None
    dose_hi: float | None
    clipped: bool                  # the interval runs past the scanned dose range

    @property
    def width(self) -> float:
        return 0.0 if self.dose_lo is None or self.dose_hi is None else self.dose_hi - self.dose_lo


@dataclass(frozen=True)
class Window:
    rows: tuple[FocusRow, ...]
    dof_nm: float | None           # depth of focus: defocus span with a non-empty dose interval
    el_pct: float | None           # exposure latitude: widest dose interval, in percent of nominal dose
    area_pct_nm: float | None      # exposure-dose area of the window, % of dose times nm of focus
    best_focus_nm: float | None
    el_clipped: bool = False       # the dose interval ran past the scanned range, so EL is a lower bound
    focus_clipped: bool = False    # the defocus block touched the scanned range, so DOF is a lower bound
    blocks: tuple[tuple[FocusRow, ...], ...] = ()
    """Every contiguous run of rows that only need one dose to cover it. A gap between blocks is defocus where no
    single dose keeps the CD in spec, so the depth of focus is the *chosen* block, never the span across a gap."""


def near(a: float, b: float) -> bool:
    """Float equality for lookup keys: a caller may compute 0.9 + 0.06 and still mean the 0.96 that was scanned."""
    return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))


class Bossung(dict):
    """Dose -> [(defocus, CD)], keyed by the scanned doses, with lookups that tolerate floating-point arithmetic."""

    def __getitem__(self, dose: float) -> list[tuple[float, float]]:
        for key, row in self.items():
            if near(key, dose):
                return row
        raise KeyError(dose)

    def get(self, dose: float, default=None):
        try:
            return self[dose]
        except KeyError:
            return default

    def __contains__(self, dose: object) -> bool:
        return isinstance(dose, (int, float)) and any(near(float(dose), key) for key in self.keys())


@dataclass(frozen=True)
class Scan:
    """A dose x defocus scan of one feature."""

    probe: Probe
    doses: tuple[float, ...]
    defocuses: tuple[float, ...]
    points: tuple[Point, ...]
    drawn_cd_nm: float | None      # the width as drawn, measured on the layout
    spec: Spec
    tone: str

    def cd(self, dose: float, defocus_nm: float) -> float | None:
        for p in self.points:
            if near(p.dose, dose) and near(p.defocus_nm, defocus_nm):
                return p.cd_nm
        return None

    def bossung(self) -> Bossung:
        """Dose -> [(defocus, CD)] in defocus order, dropping the points where nothing printed."""
        out = Bossung()
        for dose in self.doses:
            row = [(p.defocus_nm, p.cd_nm) for p in self.points if near(p.dose, dose) and p.cd_nm is not None]
            out[dose] = sorted(row)
        return out

    def window(self) -> Window:
        """The in-spec region as contiguous blocks, plus the DOF, EL and area of the best block."""
        rows = [_row_at(self, z) for z in self.defocuses]
        blocks = _blocks(rows)
        if not blocks:
            return Window(tuple(rows), None, None, None, None)
        block = max(blocks, key=lambda rows_in_block: max(r.width for r in rows_in_block))
        best = max(block, key=lambda r: r.width)
        dof = (block[-1].defocus_nm - block[0].defocus_nm) if len(block) > 1 else 0.0
        edges = (min(r.defocus_nm for r in rows), max(r.defocus_nm for r in rows))
        focus_clipped = block[0].defocus_nm <= edges[0] or block[-1].defocus_nm >= edges[1]
        return Window(tuple(rows), float(dof), 100.0 * best.width, _trapezoid(block), best.defocus_nm,
                      best.clipped, focus_clipped, tuple(tuple(b) for b in blocks))


# ------------------------------------------------------------------------------------ measuring one CD
def _crossing(values: np.ndarray, level: float, ia: int, ib: int, x0: float, pixel: float) -> float:
    """Sub-pixel x of the level crossing between samples `ia` and `ib` (linear interpolation)."""
    a, b = float(values[ia]), float(values[ib])
    t = 0.5 if b == a else (level - a) / (b - a)
    return x0 + (ia + 0.5 + t * (ib - ia)) * pixel


def cd_along(aerial: np.ndarray, level: float, grid: Grid, probe: Probe, tone: str = "clear_field",
             rows: int = 5, max_cd: float | None = None, min_nils: float | None = None) -> float | None:
    """Width of the printed feature through `probe`, measured along x and median-filtered over a few rows.

    None when nothing prints at the probe, when the feature runs into the grid border, when the measured span exceeds
    `max_cd` (a defocused image bridges its neighbours; reporting that bridge as a CD is worse than reporting nothing),
    or when the edge slope `min_nils` is too shallow to define an edge at all."""
    image = np.asarray(aerial, dtype=float)
    inside = image < level if tone == "clear_field" else image >= level
    ix0 = int(np.floor((probe.x - grid.x0) / grid.pixel))
    iy0 = int(np.floor((probe.y - grid.y0) / grid.pixel))
    if not (0 <= ix0 < grid.nx and 0 <= iy0 < grid.ny):
        return None
    widths = []
    for iy in range(max(0, iy0 - rows // 2), min(grid.ny, iy0 + rows // 2 + 1)):
        if not inside[iy, ix0]:
            continue
        ix = ix0
        while ix > 0 and inside[iy, ix - 1]:
            ix -= 1
        left_edge = ix
        ix = ix0
        while ix < grid.nx - 1 and inside[iy, ix + 1]:
            ix += 1
        if left_edge == 0 or ix == grid.nx - 1:
            continue
        x_left = _crossing(image[iy], level, left_edge - 1, left_edge, grid.x0, grid.pixel)
        x_right = _crossing(image[iy], level, ix, ix + 1, grid.x0, grid.pixel)
        cd = x_right - x_left
        if max_cd is not None and cd > max_cd:
            continue
        if min_nils is not None:
            nils = min(_nils(image[iy], level, left_edge, grid.pixel, cd),
                       _nils(image[iy], level, ix, grid.pixel, cd))
            if nils < min_nils:
                continue
        widths.append(cd)
    return float(np.median(widths)) if widths else None


def _nils(row: np.ndarray, level: float, ix: int, pixel: float, cd: float) -> float:
    """Normalised image log slope at one edge: CD * |dI/dx| / I, the standard printability measure."""
    a, b = max(0, ix - 1), min(len(row) - 1, ix + 1)
    slope = abs(float(row[b]) - float(row[a])) / ((b - a) * pixel)
    return cd * slope / level if level > 0 else 0.0


def drawn_cd(target: Sequence[Polygon], probe: Probe) -> float | None:
    """The width of the drawn shape through `probe`, measured along x on the layout itself."""
    if not target:
        return None
    union = shapely.union_all([p.to_shapely() for p in target])
    x0, _, x1, _ = union.bounds
    line = shapely.LineString([(x0 - 100.0, probe.y), (x1 + 100.0, probe.y)])
    hit = line.intersection(union)
    for piece in getattr(hit, "geoms", [hit]):
        a, _, b, _ = piece.bounds                 # shapely bounds are (minx, miny, maxx, maxy)
        if a <= probe.x <= b:
            return float(b - a)
    return None


def default_probe(target: Sequence[Polygon]) -> Probe:
    """The centre of the layout's bounding box: right for a single centered feature, wrong (and reported) for a gap."""
    x0 = min(p.bbox[0] for p in target)
    y0 = min(p.bbox[1] for p in target)
    x1 = max(p.bbox[2] for p in target)
    y1 = max(p.bbox[3] for p in target)
    return Probe(0.5 * (x0 + x1), 0.5 * (y0 + y1))


# ------------------------------------------------------------------------------------ the scan
def _prepare(recipe: Recipe, target: Sequence[Polygon], quality: Quality,
             assists: Sequence[Polygon] = ()) -> tuple[Grid, np.ndarray]:
    """The grid and the mask transmission -- both independent of defocus and dose, so computed once.

    `assists` are rasterised together with the target: the window asks how the process holds the main feature, and the
    assist bars are part of the mask that does the holding."""
    mask = list(target) + list(assists)
    model = ProcessModel(recipe.imager(), ConstantThreshold(recipe.threshold()), recipe.tone, recipe.pixel,
                         recipe.margin_for(layout_extent(mask)))
    grid = model.grid_for(mask)
    return grid, transmission_from_polygons(mask, grid, recipe.tone, supersample=quality.supersample)


def _aerial(recipe: Recipe, tmap: np.ndarray, grid: Grid, defocus_nm: float, quality: Quality) -> np.ndarray:
    imager = replace(recipe.optics, defocus_nm=float(defocus_nm)).imager()
    imager.energy = quality.energy
    bg = 1.0 if recipe.tone == "clear_field" else 0.0
    return imager.image_from_transmission(tmap, grid.pixel, boundary=quality.boundary, pad_value=bg)


def scan(recipe: Recipe, target: Sequence[Polygon], doses: Iterable[float] = DEFAULT_DOSES,
         defocuses: Iterable[float] = DEFAULT_DEFOCUS, probe: Probe | None = None,
         quality: Quality = STANDARD, tol_pct: float = 10.0, assists: Sequence[Polygon] = ()) -> Scan:
    """Measure the printed CD over the dose x defocus grid.

    The resist threshold is the anchored one at nominal focus, so a dose of 1.0 is exactly the process the rest of the
    tool uses, and defocus moves only the imaging phase: every point of the curve uses the same threshold as the canvas
    at that defocus. The CD spec is centered on the printed CD at nominal dose and focus, not on the drawn width: that
    is the number the process actually holds. `assists` are part of the mask but never part of the target, so they
    cannot move the probe or the drawn width."""
    target = list(target)
    if not target:
        raise ValueError("nothing to scan")
    probe = probe or default_probe(target)
    doses = tuple(sorted({float(d) for d in doses}))
    defocuses = tuple(sorted({float(z) for z in defocuses}))
    if not doses or not defocuses:
        raise ValueError("empty dose or defocus list")
    threshold = recipe.threshold()
    grid, tmap = _prepare(recipe, target, quality, assists)

    drawn = drawn_cd(target, probe)
    # A defocused image bridges its neighbours; a span wider than twice the drawn feature is that bridge, not a CD.
    max_cd = 2.0 * drawn if drawn else None
    nominal = cd_along(_aerial(recipe, tmap, grid, 0.0, quality), threshold, grid, probe, recipe.tone,
                       max_cd=max_cd, min_nils=MIN_NILS)
    if nominal is None:
        raise ValueError(f"nothing prints at {probe.x:g}, {probe.y:g} nm at nominal dose; "
                         f"pass --probe X,Y inside a feature")
    spec = Spec(nominal, tol_pct / 100.0 * nominal)

    points: list[Point] = []
    for z in defocuses:
        aerial = _aerial(recipe, tmap, grid, z, quality)
        for dose in doses:
            cd = cd_along(aerial, threshold / dose, grid, probe, recipe.tone, max_cd=max_cd, min_nils=MIN_NILS)
            points.append(Point(dose, z, cd))
    return Scan(probe, doses, defocuses, tuple(points), drawn, spec, recipe.tone)


def mef(recipe: Recipe, target: Sequence[Polygon], probe: Probe | None = None, quality: Quality = STANDARD,
        delta_nm: float | None = None, assists: Sequence[Polygon] = ()) -> float | None:
    """Mask error enhancement factor: d(printed CD) / d(drawn CD), from a +-delta bias of the drawn layout.

    Measured on the layout as drawn at nominal dose and focus; a bias of `delta` is applied with a geometric offset,
    so the denominator is the actual change in drawn width (2 * delta). The assist bars stay where they are: they are
    not what the bias moves."""
    target = list(target)
    if not target:
        return None
    probe = probe or default_probe(target)
    drawn = drawn_cd(target, probe)
    if drawn is None:
        return None
    delta = delta_nm if delta_nm is not None else max(1.0, 0.05 * drawn)
    grid, _ = _prepare(recipe, target, quality, assists)
    threshold = recipe.threshold()
    cds = []
    for sign in (+1.0, -1.0):
        biased = offset(target, sign * delta) + list(assists)
        tmap = transmission_from_polygons(biased, grid, recipe.tone, supersample=quality.supersample)
        cds.append(cd_along(_aerial(recipe, tmap, grid, 0.0, quality), threshold, grid, probe, recipe.tone,
                            max_cd=2.0 * drawn + 4.0 * delta, min_nils=MIN_NILS))
    if cds[0] is None or cds[1] is None:
        return None
    return (cds[0] - cds[1]) / (2.0 * delta)


# ------------------------------------------------------------------------------------ window arithmetic
def _row_at(scan: Scan, defocus_nm: float) -> FocusRow:
    row = sorted((p.dose, p.cd_nm) for p in scan.points if near(p.defocus_nm, defocus_nm) and p.cd_nm is not None)
    inside = [i for i, (_dose, cd) in enumerate(row) if scan.spec.low <= cd <= scan.spec.high]
    if not inside:
        return FocusRow(defocus_nm, None, None, False)
    run = _longest_run(inside)
    first, last = run[0], run[-1]
    dose_lo, dose_hi = scan.doses[0], scan.doses[-1]
    # Clipped only when the interval reaches the edge of the *scanned* grid: there the window may continue and the
    # number is a lower bound. An unmeasurable neighbour (nothing printed, or too little contrast) is a different thing:
    # the interval really does end before it, we just cannot interpolate the crossing.
    low_edge, high_edge = near(row[first][0], dose_lo), near(row[last][0], dose_hi)
    clipped = low_edge or high_edge
    # A neighbour may also be missing because nothing measurable printed there; then the interval ends at the last
    # measured dose without an interpolated crossing, and it is still bounded by the process, not by the scan.
    lo = row[first][0] if low_edge or first == 0 else _dose_at(scan.spec.high, row[first - 1], row[first])
    hi = row[last][0] if high_edge or last == len(row) - 1 else _dose_at(scan.spec.low, row[last], row[last + 1])
    if hi <= lo:                                  # the CD is not monotonic in dose here: no interval to report
        return FocusRow(defocus_nm, None, None, False)
    return FocusRow(defocus_nm, lo, hi, clipped)


def _longest_run(indices: list[int]) -> list[int]:
    runs, current = [], [indices[0]]
    for i in indices[1:]:
        if i == current[-1] + 1:
            current.append(i)
        else:
            runs.append(current)
            current = [i]
    runs.append(current)
    return max(runs, key=len)


def _dose_at(cd_target: float, a: tuple[float, float], b: tuple[float, float]) -> float:
    """Dose at which the CD crosses `cd_target`, between the points `a` and `b` (dose, cd)."""
    (da, cda), (db, cdb) = a, b
    if cdb == cda:
        return 0.5 * (da + db)
    return da + (cd_target - cda) / (cdb - cda) * (db - da)


def _blocks(rows: Sequence[FocusRow]) -> list[list[FocusRow]]:
    """Split the rows into contiguous runs that a single dose can cover.

    Sharing a window needs one dose that works at both defocuses, so two adjacent rows with disjoint intervals do not
    belong to the same window even when each has an interval of its own -- and a row with no interval at all ends the
    run. Everything that draws or reports the window has to use these blocks, or the picture starts claiming a window
    across defocus that the DOF number says does not exist."""
    ordered = sorted(rows, key=lambda r: r.defocus_nm)
    out: list[list[FocusRow]] = []
    current: list[FocusRow] = []
    for row in ordered:
        if row.dose_lo is None or row.dose_hi is None:
            if current:
                out.append(current)
                current = []
            continue
        if current and not _overlaps(current[-1], row):
            out.append(current)
            current = []
        current.append(row)
    if current:
        out.append(current)
    return out


def _overlaps(a: FocusRow, b: FocusRow) -> bool:
    """True when some dose is inside the spec at both defocuses."""
    a_lo, a_hi, b_lo, b_hi = a.dose_lo, a.dose_hi, b.dose_lo, b.dose_hi
    if a_lo is None or a_hi is None or b_lo is None or b_hi is None:
        return False
    return max(a_lo, b_lo) <= min(a_hi, b_hi)


def _trapezoid(rows: Sequence[FocusRow]) -> float:
    """Area of the window in % of dose times nm of focus."""
    return float(sum(0.5 * (100.0 * a.width + 100.0 * b.width) * (b.defocus_nm - a.defocus_nm)
                     for a, b in zip(rows, rows[1:], strict=False)))
