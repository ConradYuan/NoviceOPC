"""Bring a corrected mask back into the fragment-shift view.

A kernel OPC result is a list of mask polygons. The preview edits a mask as one shift per fragment of the drawn
target. Where the corrected mask is a pure fragment shift (the model stage with the default fragmentation, the rule
stage with bias only) the shifts can be recovered from the mask contour; anything else (serifs, hammerheads, inverse
contours) is not representable and is kept as a fixed mask instead.

No Qt here -- the GUI calls :func:`recover_deltas` after an automatic OPC run."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from ..kernel.geometry import Polygon
from ..kernel.opc.fragments import FragmentedLayout


def _points(geom: Any) -> list[Point]:
    """Every boundary crossing in a shapely intersection result, whatever container it came back in."""
    if geom.is_empty:
        return []
    if geom.geom_type == "Point":
        return [geom]
    if hasattr(geom, "geoms"):
        out: list[Point] = []
        for part in geom.geoms:
            out.extend(_points(part))
        return out
    coords = list(geom.coords) if hasattr(geom, "coords") else []
    return [Point(c[0], c[1]) for c in coords]


def recover_deltas(fl: FragmentedLayout, mask: Sequence[Polygon], *, tolerance: float = 1e-6) -> list[float] | None:
    """Fragment shifts whose rebuilt mask equals `mask`, or None when `mask` is not a fragment shift of `fl`.

    For every fragment the boundary crossing of `mask` along the edge normal at the fragment midpoint gives the shift;
    the shifts are then rebuilt with :meth:`FragmentedLayout.build` and compared with `mask` by symmetric-difference
    area. A corrected mask with corner serifs, hammerheads or inverse contours fails the comparison."""
    if not mask or not fl.frags:
        return None
    target = unary_union([p.to_shapely() for p in mask])
    if target.is_empty:
        return None
    boundary = target.boundary
    boxes = [p.bbox for p in fl.polys]
    width = max(b[2] for b in boxes) - min(b[0] for b in boxes)
    height = max(b[3] for b in boxes) - min(b[1] for b in boxes)
    limit = 2.0 * max(width, height, 1.0) + 1.0

    shifts: list[float] = []
    for frag in fl.frags:
        edge = fl.edges[frag.edge]
        mid = edge.a + edge.u * (0.5 * (frag.t0 + frag.t1))
        normal = edge.n
        line = LineString([tuple(mid - normal * limit), tuple(mid + normal * limit)])
        candidates = []
        for pt in _points(boundary.intersection(line)):
            delta = float(np.dot(np.array([pt.x, pt.y]) - mid, normal))
            if abs(delta) <= limit:
                candidates.append(delta)
        if not candidates:
            return None
        shifts.append(min(candidates, key=abs))

    rebuilt = unary_union([p.to_shapely() for p in fl.build(shifts)])
    diff = target.symmetric_difference(rebuilt)
    if not diff.is_empty and diff.area > tolerance * max(1.0, target.area):
        return None
    return shifts
