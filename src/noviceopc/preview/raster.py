"""Rasterise the coverage of a polygon set on a block of the simulation grid."""
from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
import shapely

from ..kernel.geometry import Polygon, union
from ..kernel.optics import Grid


def rasterize_block(polys: Sequence[Polygon], grid: Grid, i0: int, i1: int, j0: int, j1: int,
                    supersample: int = 4) -> np.ndarray:
    """Area-weighted coverage in [0, 1] of pixels [i0:i1] x [j0:j1] of `grid`.

    Same result as kernel.optics.rasterize_coverage restricted to the block, but it never touches pixels outside the
    block, so the cost follows the block area instead of the field size."""
    s = int(supersample)
    sub = grid.pixel / s
    cov = np.zeros((j1 - j0, i1 - i0))
    for p in union(list(polys)):
        bx0, by0, bx1, by1 = p.bbox
        a0 = max(i0, int(math.floor((bx0 - grid.x0) / grid.pixel)))
        a1 = min(i1, int(math.ceil((bx1 - grid.x0) / grid.pixel)))
        b0 = max(j0, int(math.floor((by0 - grid.y0) / grid.pixel)))
        b1 = min(j1, int(math.ceil((by1 - grid.y0) / grid.pixel)))
        if a1 <= a0 or b1 <= b0:
            continue
        sx = grid.x0 + (np.arange(a0 * s, a1 * s) + 0.5) * sub
        sy = grid.y0 + (np.arange(b0 * s, b1 * s) + 0.5) * sub
        X, Y = np.meshgrid(sx, sy)
        inside = shapely.contains_xy(p.to_shapely(), X, Y).astype(float)
        cov[b0 - j0:b1 - j0, a0 - i0:a1 - i0] += inside.reshape(b1 - b0, s, a1 - a0, s).mean(axis=(1, 3))
    return np.clip(cov, 0.0, 1.0)
