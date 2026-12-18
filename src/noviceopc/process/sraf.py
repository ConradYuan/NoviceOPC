"""Placing assist features for the GUI: the kernel's rule-based stage behind one call, plus extra SRAF forms.

The vendored kernel places parallel bars against its own option objects and, by default, writes them on the target's own
key. A view needs neither: it wants a list of polygons on *its* assist layer, produced off the GUI thread. Wrapping that
here keeps :mod:`noviceopc.kernel` untouched and gives the window one function to run on a worker.

Besides the kernel's long bar (`bar`), this module places three more assist forms next to the target:

* `corner` -- a square block outside every convex corner, facing the corner across `gap`;
* `dot`    -- the same corner placement with a round (16-gon) dot;
* `line_end` -- a short bar parallel to every line-end edge (a short edge between two convex corners), across the tip.

All of them keep clear of the target and of each other, then go through a printability pass: any assist that prints is
narrowed by 4 nm per pass and dropped below 24 nm, exactly the rule the kernel applies to its bars."""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace

import numpy as np
from shapely.geometry import Point
from shapely.geometry import Polygon as SPoly
from shapely.ops import unary_union

from ..kernel.geometry import Polygon
from ..kernel.opc.common import OPCOptions, ProcessModel, value_at
from ..kernel.opc.fragments import FragmentOptions, fragment_polygons
from ..kernel.opc.sraf import sraf_stage

Layer = tuple[int, int]
SHRINK_STEP = 4.0
MIN_ASSIST_SIZE = 24.0
MAX_PASSES = 8
_ASSIST_GAP = 5.0            # minimum clearance between two generated assists (nm)


@dataclass(frozen=True)
class SrafParam:
    """One numeric knob of an assist form: type, range and default, shared by the form and the GUI."""

    key: str
    default: float
    minimum: float
    maximum: float
    step: float
    integer: bool = False


# Form registry: the order here is the order of the GUI selector. Adding a form is one entry plus a placer below.
SRAF_FORMS: dict[str, tuple[SrafParam, ...]] = {
    "bar": (
        SrafParam("width", 40.0, 8.0, 120.0, 2.0),
        SrafParam("distance", 150.0, 40.0, 400.0, 5.0),
        SrafParam("max_bars", 2, 1, 6, 1, integer=True),
    ),
    "corner": (
        SrafParam("size", 40.0, 10.0, 160.0, 5.0),
        SrafParam("gap", 20.0, 10.0, 250.0, 5.0),
    ),
    "dot": (
        SrafParam("size", 36.0, 10.0, 160.0, 2.0),
        SrafParam("gap", 20.0, 10.0, 250.0, 5.0),
    ),
    "line_end": (
        SrafParam("width", 25.0, 8.0, 80.0, 1.0),
        SrafParam("distance", 25.0, 10.0, 250.0, 5.0),
        SrafParam("overhang", 10.0, 0.0, 150.0, 5.0),
    ),
}
SRAF_FORM_KEYS = tuple(SRAF_FORMS)


@dataclass
class _AssistShape:
    """A generated assist feature with the recipe to rebuild it smaller (for the printability pass)."""

    geom: SPoly
    size: float
    initial: float
    build: Callable[[float], SPoly]

    def polygon(self, layer: int, datatype: int) -> Polygon:
        coords = np.asarray(self.geom.exterior.coords, dtype=float)[:-1]
        return Polygon(coords, [], layer, datatype)

    def samples(self) -> np.ndarray:
        x0, y0, x1, y1 = self.geom.bounds
        xs = x0 + (x1 - x0) * (np.arange(3) + 0.5) / 3.0
        ys = y0 + (y1 - y0) * (np.arange(3) + 0.5) / 3.0
        pts = [(float(x), float(y)) for x in xs for y in ys
               if self.geom.covers(Point(float(x), float(y)))]
        if not pts:
            rp = self.geom.representative_point()
            pts = [(float(rp.x), float(rp.y))]
        return np.asarray(pts, dtype=float)

    def resized(self, size: float) -> _AssistShape:
        return _AssistShape(self.build(size), size, self.initial, self.build)


def assist_key(target: Sequence[Polygon], occupied: Sequence[Layer] = (), existing: Sequence[Layer] = ()) -> Layer:
    """Where a new assist should go by default: an assist layer already on the target's layer if there is one, else the
    first datatype above the target's that holds nothing yet.

    Assists must not share the target's key, or nothing downstream can tell them from geometry that should print."""
    if not target:
        raise ValueError("no target polygons")
    first = target[0]
    on_layer = sorted(key for key in existing if key[0] == first.layer)
    if on_layer:
        return on_layer[0]
    busy = set(occupied) | set(existing)
    datatype = first.datatype + 1
    while (first.layer, datatype) in busy:
        datatype += 1
    return (first.layer, datatype)


def place_assists(target: Sequence[Polygon], model: ProcessModel, *, width: float | None = None,
                  distance: float | None = None, max_bars: int | None = None,
                  layer: Layer | None = None, form: str = "bar",
                  options: Mapping[str, float | int] | None = None) -> list[Polygon]:
    """Place rule-based assist features of `form` next to `target`, printed with `model`.

    `options` holds the form's parameters (see :data:`SRAF_FORMS`); the legacy keyword arguments `width`, `distance`
    and `max_bars` still drive the original `bar` form for callers that predate the form registry. `layer` is where the
    assists are written; without it they keep the target's key, which is the kernel's own default and the reason they
    are hard to find again afterwards. An empty result is an answer, not a failure: no corner/edge had room."""
    if not target:
        return []
    if form not in SRAF_FORMS:
        raise ValueError(f"unknown SRAF form {form!r}; have {', '.join(SRAF_FORMS)}")
    params: dict[str, float] = {spec.key: float(spec.default) for spec in SRAF_FORMS[form]}
    if form == "bar":
        for key, value in (("width", width), ("distance", distance), ("max_bars", max_bars)):
            if value is not None:
                params[key] = float(value)
    if options:
        unknown = sorted(set(options) - set(params))
        if unknown:
            raise ValueError(f"SRAF form {form!r} does not take {', '.join(unknown)}; it takes {', '.join(params)}")
        for key, value in options.items():
            params[key] = float(value)
    if form == "bar":
        polys = _place_bars(target, model, **params)
    elif form == "corner":
        polys = _place_corners(target, model, round_shape=False, **params)
    elif form == "dot":
        polys = _place_corners(target, model, round_shape=True, **params)
    else:
        polys = _place_line_ends(target, model, **params)
    if layer is None:
        return polys
    return [replace(poly, layer=layer[0], datatype=layer[1]) for poly in polys]


# ------------------------------------------------------------------------------------------------ the kernel bar form
def _place_bars(target: Sequence[Polygon], model: ProcessModel, *, width: float, distance: float,
                max_bars: float) -> list[Polygon]:
    opts = OPCOptions(stages=("sraf",))
    opts.sraf.width = float(width)
    opts.sraf.distance = float(distance)
    opts.sraf.max_bars = int(max_bars)
    return sraf_stage(list(target), model, opts)


# ------------------------------------------------------------------------------------------------ shared helpers
def _union(polys: Sequence[Polygon]) -> SPoly:
    return unary_union([p.to_shapely() for p in polys])


def _clear(geom: SPoly, target: SPoly, accepted: Sequence[SPoly], own_clearance: float) -> bool:
    """Whether a candidate is far enough from every target feature and from the assists already accepted."""
    if not geom.is_valid or geom.is_empty:
        return False
    if geom.distance(target) < own_clearance - 1e-6:
        return False
    if accepted:
        return geom.distance(unary_union(accepted)) >= _ASSIST_GAP - 1e-9
    return True


def _printing(shapes: Sequence[_AssistShape], target: Sequence[Polygon], model: ProcessModel,
              layer: Layer) -> list[bool]:
    polys = list(target) + [s.polygon(*layer) for s in shapes]
    grid = model.grid_for(polys)
    aerial = model.imager.image(polys, grid, tone=model.tone, supersample=model.supersample)
    field, level = model.resist.field(aerial, grid.pixel)
    out: list[bool] = []
    for shape in shapes:
        pts = shape.samples()
        values = value_at(field, grid, pts[:, 0], pts[:, 1])
        out.append(bool(np.any(model.inside_feature(values, level))))
    return out


def _verify_shapes(shapes: list[_AssistShape], target: Sequence[Polygon], model: ProcessModel,
                   layer: Layer) -> list[_AssistShape]:
    """Narrow printing assists by 4 nm per pass, drop them below 24 nm, then drop any that still print."""
    for _ in range(MAX_PASSES):
        if not shapes:
            return []
        bad = _printing(shapes, target, model, layer)
        if not any(bad):
            return shapes
        kept: list[_AssistShape] = []
        for shape, prints in zip(shapes, bad, strict=True):
            if not prints:
                kept.append(shape)
                continue
            smaller = shape.size - SHRINK_STEP
            if smaller >= MIN_ASSIST_SIZE:
                kept.append(shape.resized(smaller))
        shapes = kept
    if not shapes:
        return []
    bad = _printing(shapes, target, model, layer)
    return [shape for shape, prints in zip(shapes, bad, strict=True) if not prints]


def _outer_ring_edges(target: Sequence[Polygon]):
    """Edges of the outer ring of every target polygon, with the fragmenter's outward normals and convexity flags."""
    fl = fragment_polygons(list(target), FragmentOptions(), whole_edges=True)
    for poly_rings in fl.poly_rings:
        if not poly_rings:
            continue
        eids = fl.ring_edges[poly_rings[0]]
        yield [fl.edges[eid] for eid in eids]


def _unit(vector: np.ndarray) -> np.ndarray | None:
    norm = float(np.hypot(vector[0], vector[1]))
    return None if norm < 1e-9 else vector / norm


def _convex_corners(target: Sequence[Polygon]):
    for edges in _outer_ring_edges(target):
        m = len(edges)
        if m < 3:
            continue
        for idx, edge in enumerate(edges):
            if not edge.convex_b:
                continue
            nxt = edges[(idx + 1) % m]
            n1, n2 = edge.n, nxt.n
            if abs(float(np.dot(n1, n2))) > 0.999:       # straight or folded back: no usable wedge
                continue
            yield edge.b.copy(), n1.copy(), n2.copy()


def _corner_builder(corner: np.ndarray, n1: np.ndarray, n2: np.ndarray, gap: float,
                    round_shape: bool) -> Callable[[float], SPoly] | None:
    if round_shape:
        bisector = _unit(n1 + n2)
        if bisector is None:
            return None
        direction: np.ndarray = bisector

        def build_round(size: float) -> SPoly:
            radius = size / 2.0
            centre = corner + direction * (gap + radius)
            angles = [2.0 * math.pi * k / 16.0 for k in range(16)]
            return SPoly([centre + radius * np.array([math.cos(a), math.sin(a)]) for a in angles])

        return build_round
    if abs(float(np.dot(n1, n2))) <= 0.05:                # right-angle corner: square aligned with the two edges
        near = corner + (gap / math.sqrt(2.0)) * (n1 + n2)

        def build_square(size: float) -> SPoly:
            return SPoly([near, near + size * n1, near + size * (n1 + n2), near + size * n2])

        return build_square
    bisector = _unit(n1 + n2)
    if bisector is None:
        return None
    side = np.array([-bisector[1], bisector[0]])

    def build_diamond(size: float) -> SPoly:
        half_diag = size / math.sqrt(2.0)
        half_side = size / 2.0
        centre = corner + (gap + half_diag) * bisector
        return SPoly([centre - half_diag * bisector, centre + half_side * side,
                      centre + half_diag * bisector, centre - half_side * side])

    return build_diamond


def _place_corners(target: Sequence[Polygon], model: ProcessModel, *, size: float, gap: float,
                   round_shape: bool) -> list[Polygon]:
    U = _union(target)
    layer = (target[0].layer, target[0].datatype)
    shapes: list[_AssistShape] = []
    accepted: list[SPoly] = []
    for corner, n1, n2 in _convex_corners(target):
        build = _corner_builder(corner, n1, n2, gap, round_shape)
        if build is None:
            continue
        shape = _AssistShape(build(size), float(size), float(size), build)
        if not _clear(shape.geom, U, accepted, gap):
            continue
        shapes.append(shape)
        accepted.append(shape.geom)
    shapes = _verify_shapes(shapes, target, model, layer)
    return [shape.polygon(*layer) for shape in shapes]


def _place_line_ends(target: Sequence[Polygon], model: ProcessModel, *, width: float, distance: float,
                     overhang: float) -> list[Polygon]:
    U = _union(target)
    layer = (target[0].layer, target[0].datatype)
    shapes: list[_AssistShape] = []
    accepted: list[SPoly] = []
    for edges in _outer_ring_edges(target):
        for edge in edges:
            if not edge.lineend:
                continue
            mid = edge.a + 0.5 * (edge.b - edge.a)
            u, n, length = edge.u, edge.n, edge.length

            def build(bar_width: float, mid: np.ndarray = mid, u: np.ndarray = u, n: np.ndarray = n,
                      length: float = length, overhang: float = overhang, distance: float = distance) -> SPoly:
                half = length / 2.0 + overhang
                centre = mid + n * (distance + bar_width / 2.0)
                offset = n * (bar_width / 2.0)
                a = centre - u * half
                b = centre + u * half
                return SPoly([a - offset, b - offset, b + offset, a + offset])

            shape = _AssistShape(build(width), float(width), float(width), build)
            if not _clear(shape.geom, U, accepted, distance):
                continue
            shapes.append(shape)
            accepted.append(shape.geom)
    shapes = _verify_shapes(shapes, target, model, layer)
    return [shape.polygon(*layer) for shape in shapes]
