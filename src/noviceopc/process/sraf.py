"""Placing assist features for the GUI: the legacy kernel bar pass plus a multi-rule SRAF engine.

The GUI's SRAF tab edits a small rule table. Every row is a :class:`SrafRule`:

* ``type``       -- ``bar`` (parallel bar along an edge), ``corner`` (block outside a convex corner),
                    ``dot`` (round dot outside a convex corner) or ``line_end`` (bar across a line-end edge);
* ``space``      -- distance from the target geometry to the assist (nm); also the clearance the candidate keeps
                    from every target feature;
* ``width``      -- target CD ceiling per edge: the edge's local target CD (width of the target across that edge; a
                    90 nm line reports 90 nm on its long sides as well as its line ends) must be at most ``width``;
                    0 means any target width;
* ``sraf_width`` -- SRAF thickness / square side / dot diameter (nm);
* ``length``     -- SRAF length (nm); 0 means "follow the edge length" (bar and line_end);
* ``extension``  -- outward extension: bar / line_end grow by this at each end (negative insets), corner blocks grow
                    by this on both sides, dot ignores it.

All rules are applied together in one pass, in table order. A candidate that comes closer than ``space`` to any target
feature or within 2 nm of an already accepted assist is dropped. The combined result then goes through the same
printability check the kernel applies to its bars: printing assists shrink `sraf_width` by 4 nm per pass and are
dropped below 24 nm.

The kernel itself is not modified: :func:`place_assists` still wraps the kernel's original long-bar stage for callers
that predate the rule table, while :func:`place_rules` runs the multi-rule engine above."""
from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

import numpy as np
from shapely.geometry import LineString, Point
from shapely.geometry import Polygon as SPoly
from shapely.ops import unary_union

from ..kernel.geometry import Polygon
from ..kernel.opc.common import OPCOptions, ProcessModel, value_at
from ..kernel.opc.fragments import Edge, FragmentOptions, fragment_polygons
from ..kernel.opc.sraf import sraf_stage

Layer = tuple[int, int]
SRAF_TYPES = ("bar", "corner", "dot", "line_end")
SHRINK_STEP = 4.0
MIN_ASSIST_SIZE = 24.0
MAX_PASSES = 8
_ASSIST_GAP = 2.0            # minimum clearance between two generated assists (nm)
_CD_SAMPLES = (0.1, 0.3, 0.5, 0.7, 0.9)     # points along an edge where its local target CD is measured


@dataclass(frozen=True)
class SrafRule:
    """One row of the SRAF rule table; fields are shared with the GUI and the process layer."""

    type: str = "bar"
    space: float = 150.0
    width: float = 0.0          # edge-local target CD ceiling (0 = any)
    sraf_width: float = 40.0
    length: float = 0.0         # 0 = follow the edge length
    extension: float = 0.0


def rule_defaults(form: str) -> SrafRule:
    """Reasonable starting rule for a newly added row of each form."""
    if form == "corner":
        return SrafRule("corner", space=20.0, width=0.0, sraf_width=40.0, length=0.0, extension=0.0)
    if form == "dot":
        return SrafRule("dot", space=20.0, width=0.0, sraf_width=36.0, length=0.0, extension=0.0)
    if form == "line_end":
        return SrafRule("line_end", space=25.0, width=0.0, sraf_width=25.0, length=0.0, extension=10.0)
    return SrafRule("bar", space=150.0, width=0.0, sraf_width=40.0, length=0.0, extension=0.0)


def _validate_rule(rule: SrafRule) -> None:
    if rule.type not in SRAF_TYPES:
        raise ValueError(f"unknown SRAF type {rule.type!r}; have {', '.join(SRAF_TYPES)}")
    for name in ("space", "width", "sraf_width", "length", "extension"):
        value = float(getattr(rule, name))
        if not math.isfinite(value):
            raise ValueError(f"SRAF rule {rule.type}: {name} must be a finite number")
    if rule.space <= 0.0:
        raise ValueError(f"SRAF rule {rule.type}: space must be greater than 0")
    if rule.width < 0.0:
        raise ValueError(f"SRAF rule {rule.type}: width must be 0 (any) or positive")
    if rule.sraf_width <= 0.0:
        raise ValueError(f"SRAF rule {rule.type}: sraf_width must be greater than 0")
    if rule.length < 0.0:
        raise ValueError(f"SRAF rule {rule.type}: length must be 0 (auto) or positive")


# ------------------------------------------------------------------------------------------------ legacy kernel bars
def assist_key(target: Sequence[Polygon], occupied: Sequence[Layer] = (), existing: Sequence[Layer] = ()) -> Layer:
    """Where a new assist layer should go by default: an assist layer already on the target's layer if there is one,
    else the first datatype above the target's that holds nothing yet.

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
                  layer: Layer | None = None) -> list[Polygon]:
    """The kernel's original rule-based bars (long parallel scattering bars with its own pitch / clearance rules).

    Kept for callers that predate the multi-rule table; the GUI uses :func:`place_rules` instead."""
    if not target:
        return []
    opts = OPCOptions(stages=("sraf",))
    if width is not None:
        opts.sraf.width = float(width)
    if distance is not None:
        opts.sraf.distance = float(distance)
    if max_bars is not None:
        opts.sraf.max_bars = int(max_bars)
    bars = sraf_stage(list(target), model, opts)
    if layer is None:
        return bars
    return [replace(bar, layer=layer[0], datatype=layer[1]) for bar in bars]


# ------------------------------------------------------------------------------------------------ multi-rule engine
@dataclass
class _AssistShape:
    """A generated assist with the recipe to rebuild it smaller for the printability pass."""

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


def place_rules(target: Sequence[Polygon], model: ProcessModel, rules: Sequence[SrafRule], *,
                layer: Layer | None = None) -> list[Polygon]:
    """Place all `rules` together beside `target`, printed with `model`; returns the combined assists on `layer`."""
    if not target or not rules:
        return []
    for rule in rules:
        _validate_rule(rule)
    fl = fragment_polygons(list(target), FragmentOptions(), whole_edges=True)
    U = unary_union([p.to_shapely() for p in fl.polys])
    if U.is_empty:
        return []
    rings: list[list[tuple[Edge, float]]] = []
    for pi, poly_rings in enumerate(fl.poly_rings):
        if not poly_rings:
            continue
        edges = [fl.edges[eid] for eid in fl.ring_edges[poly_rings[0]]]
        rings.append(list(zip(edges, _edge_cds(fl.polys[pi].to_shapely(), edges), strict=True)))

    shapes: list[_AssistShape] = []
    accepted: list[SPoly] = []
    for rule in rules:
        for shape in _candidates(rule, rings):
            if not _clear(shape.geom, U, accepted, rule.space):
                continue
            shapes.append(shape)
            accepted.append(shape.geom)
    if not shapes:
        return []
    base = (target[0].layer, target[0].datatype)
    shapes = _verify_shapes(shapes, target, model, base)
    polys = [shape.polygon(*base) for shape in shapes]
    if layer is None:
        return polys
    return [replace(poly, layer=layer[0], datatype=layer[1]) for poly in polys]


def _matches_width(rule: SrafRule, target_cd: float) -> bool:
    return rule.width <= 0.0 or target_cd <= rule.width + 1e-6


def _ray_span(poly: SPoly, edge: Edge, t: float, max_len: float) -> float:
    """Distance from a point `t` along `edge` across the polygon along the edge's inward normal.

    This is the target width across the edge at that point: 90 nm for a sample on the long side of a 90 nm line,
    and also 90 nm for samples on its short ends away from the corners."""
    p = edge.a + (edge.b - edge.a) * t
    inward = -edge.n
    start = p + inward * 1e-3
    end = p + inward * max_len
    hit = poly.boundary.intersection(LineString([(float(start[0]), float(start[1])),
                                                 (float(end[0]), float(end[1]))]))
    best = max_len
    for point in _hit_points(hit):
        d = math.hypot(float(point.x) - float(p[0]), float(point.y) - float(p[1]))
        if 1e-2 < d < best:
            best = d
    return best


def _hit_points(geom) -> list[Point]:
    """Every point where a ray meets the boundary, whatever container shapely returned."""
    if geom.is_empty:
        return []
    if geom.geom_type == "Point":
        return [geom]
    if hasattr(geom, "geoms"):
        out: list[Point] = []
        for part in geom.geoms:
            out.extend(_hit_points(part))
        return out
    coords = list(geom.coords) if hasattr(geom, "coords") else []      # overlapping ray segment: its ends count
    return [Point(c[0], c[1]) for c in coords]


def _edge_cds(poly: SPoly, edges: Sequence[Edge]) -> list[float]:
    """Local target CD (nm) beside every edge of one ring.

    An edge's own span is limited by its neighbouring edges: that is what makes the short line-end edges of a 90 nm
    line report the line width (90) instead of the line length, while a merged or T-shaped target keeps the width of
    the arm each edge actually belongs to."""
    max_len = 2.0 * max(poly.bounds[2] - poly.bounds[0], poly.bounds[3] - poly.bounds[1]) + 1.0
    spans = [min(_ray_span(poly, edge, t, max_len) for t in _CD_SAMPLES) for edge in edges]
    if len(spans) < 2:
        return spans
    count = len(spans)
    return [min(spans[i - 1], spans[i], spans[(i + 1) % count]) for i in range(count)]


def _candidates(rule: SrafRule, rings: Sequence[Sequence[tuple[Edge, float]]]):
    for ring in rings:
        if rule.type == "bar":
            for edge, target_cd in ring:
                if not _matches_width(rule, target_cd):
                    continue
                shape = _edge_bar(edge, rule)
                if shape is not None:
                    yield shape
        elif rule.type == "line_end":
            for edge, target_cd in ring:
                if not edge.lineend or not _matches_width(rule, target_cd):
                    continue
                shape = _edge_bar(edge, rule)
                if shape is not None:
                    yield shape
        else:
            for corner, n1, n2, target_cd in _corners(ring):
                if not _matches_width(rule, target_cd):
                    continue
                shape = _corner_shape(corner, n1, n2, rule, round_shape=rule.type == "dot")
                if shape is not None:
                    yield shape


def _edge_bar(edge, rule: SrafRule) -> _AssistShape | None:
    base = float(edge.length) if rule.length <= 0.0 else float(rule.length)
    total = base + 2.0 * rule.extension
    if total <= 1e-6 or total < rule.sraf_width - 1e-9:
        return None
    mid = edge.a + 0.5 * (edge.b - edge.a)
    u, n, space = edge.u, edge.n, float(rule.space)

    def build(width: float) -> SPoly:
        half = total / 2.0
        centre = mid + n * (space + width / 2.0)
        offset = n * (width / 2.0)
        a = centre - u * half
        b = centre + u * half
        return SPoly([a - offset, b - offset, b + offset, a + offset])

    return _AssistShape(build(rule.sraf_width), float(rule.sraf_width), float(rule.sraf_width), build)


def _unit(vector: np.ndarray) -> np.ndarray | None:
    norm = float(np.hypot(vector[0], vector[1]))
    return None if norm < 1e-9 else vector / norm


def _corners(ring: Sequence[tuple[Edge, float]]):
    m = len(ring)
    if m < 3:
        return
    for idx in range(m):
        edge, target_cd = ring[idx]
        if not edge.convex_b:
            continue
        nxt, next_cd = ring[(idx + 1) % m]
        n1, n2 = edge.n, nxt.n
        if abs(float(np.dot(n1, n2))) > 0.999:       # straight or folded back: no usable wedge
            continue
        yield edge.b.copy(), n1.copy(), n2.copy(), min(target_cd, next_cd)


def _corner_shape(corner: np.ndarray, n1: np.ndarray, n2: np.ndarray, rule: SrafRule,
                  *, round_shape: bool) -> _AssistShape | None:
    space = float(rule.space)
    if round_shape:
        bisector = _unit(n1 + n2)
        if bisector is None:
            return None
        direction: np.ndarray = bisector

        def build_round(diameter: float) -> SPoly:
            radius = max(diameter, 1e-3) / 2.0
            centre = corner + direction * (space + radius)
            angles = [2.0 * math.pi * k / 16.0 for k in range(16)]
            return SPoly([centre + radius * np.array([math.cos(a), math.sin(a)]) for a in angles])

        return _AssistShape(build_round(rule.sraf_width), float(rule.sraf_width), float(rule.sraf_width),
                            build_round)

    aspect = (rule.length if rule.length > 0.0 else rule.sraf_width) / rule.sraf_width
    extension = float(rule.extension)

    def sides(width: float) -> tuple[float, float]:
        return max(width + extension, 1.0), max(width * aspect + extension, 1.0)

    if abs(float(np.dot(n1, n2))) <= 0.05:            # right-angle corner: block aligned with the two edges
        near = corner + (space / math.sqrt(2.0)) * (n1 + n2)

        def build_square(width: float) -> SPoly:
            side_a, side_b = sides(width)
            return SPoly([near, near + side_a * n1, near + side_a * n1 + side_b * n2, near + side_b * n2])

        return _AssistShape(build_square(rule.sraf_width), float(rule.sraf_width), float(rule.sraf_width),
                            build_square)
    bisector = _unit(n1 + n2)
    if bisector is None:
        return None
    direction = bisector
    side = np.array([-direction[1], direction[0]])

    def build_diamond(width: float) -> SPoly:
        depth, across = sides(width)
        near = corner + direction * space
        half = side * (across / 2.0)
        return SPoly([near - half, near + half, near + half + direction * depth, near - half + direction * depth])

    return _AssistShape(build_diamond(rule.sraf_width), float(rule.sraf_width), float(rule.sraf_width),
                        build_diamond)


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
