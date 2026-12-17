"""One cut through the image along a fragment's normal: the picture behind a single EPE number.

The canvas shows *where* an edge prints wrong; this shows *why*: the field along the normal, the threshold it has to
cross, and how far the crossing sits from the edge as drawn. Qt-free, like the rest of :mod:`noviceopc.preview`, so the
CLI and the tests can use it as well as the inspector panel."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage

from ..kernel.optics import Grid

DEFAULT_HALF_WIDTH = 90.0     # nm either side of the edge: about one 90 nm line
SAMPLES_PER_PIXEL = 4         # the resolution `measure_epe` samples with


@dataclass(frozen=True)
class Profile:
    """A cut through the resist field along one fragment's normal."""

    offsets: NDArray[np.float64]     # nm from the edge as drawn; positive = outwards, along the normal
    field: NDArray[np.float64]       # resist field along the cut
    level: float                     # exposure threshold: resist is exposed where field >= level
                                     # (clear-field features are the dark < level side)
    delta_nm: float                  # where the mask edge sits now: the fragment's shift
    edge_nm: float | None            # offset of the level crossing nearest the drawn edge; None when there is none
    at_edge: float                   # field at the drawn edge (offset 0)
    slope: float                     # d(field)/d(offset) at the crossing, per nm; 0 without a crossing

    @property
    def epe_nm(self) -> float | None:
        """The placement error this cut explains -- the same quantity the engine measures per fragment."""
        return self.edge_nm

    @property
    def margin(self) -> float:
        """Field at the drawn edge minus the threshold.

        Positive means the drawn edge sits where the resist is exposed (field >= level); negative means it sits in the
        unexposed side. Which way that moves the printed contour depends on the tone: a clear-field feature is the
        unexposed (dark) side, a dark-field feature the exposed (bright) side."""
        return self.at_edge - self.level


def sample_field(image: np.ndarray, grid: Grid, points: np.ndarray) -> NDArray[np.float64]:
    """Cubic interpolation of `image` at world `points` (N, 2): the sampling `measure_epe` uses."""
    pts = np.asarray(points, float)
    ix = (pts[:, 0] - grid.x0) / grid.pixel - 0.5
    iy = (pts[:, 1] - grid.y0) / grid.pixel - 0.5
    return np.asarray(ndimage.map_coordinates(image, [iy, ix], order=3, mode="nearest"), dtype=np.float64)


def cut_width(reported_epe_nm: float, search_nm: float) -> float:
    """Half-width of the cut that explains `reported_epe_nm`.

    A cut narrower than the number it has to show would say "no edge here" for an edge the engine did find; a cut wider
    than the engine's own search would show an edge the engine deliberately did not report. So: the engine's window,
    cropped to what the number needs, and never narrower than the default."""
    if abs(reported_epe_nm) >= search_nm - 1e-9:
        return float(search_nm)                  # saturated at the search limit: show the window that was searched
    return min(max(DEFAULT_HALF_WIDTH, abs(reported_epe_nm) + 20.0), float(search_nm))


def edge_profile(field: np.ndarray, level: float, grid: Grid, midpoint, normal, delta_nm: float = 0.0,
                 half_width_nm: float = DEFAULT_HALF_WIDTH) -> Profile:
    """Sample `field` along the normal through `midpoint` and locate the threshold crossing nearest the drawn edge.

    A crossing is where the field changes sign around `level`; when there is none within the cut the edge did not print
    there at all (the feature is missing, or it merged with its neighbour), and `edge_nm` is None rather than a
    saturated number the caller would have to guess the meaning of."""
    step = grid.pixel / SAMPLES_PER_PIXEL
    # Annotated explicitly: numpy's stubs infer a fixed one-dimensional shape from np.arange, and this array is handed
    # to a field declared as NDArray[np.float64].
    offsets: NDArray[np.float64] = np.arange(-half_width_nm, half_width_nm + 0.5 * step, step, dtype=np.float64)
    n = np.asarray(normal, float)
    n = n / max(float(np.hypot(*n)), 1e-12)
    values = sample_field(field, grid, np.asarray(midpoint, float)[None, :] + n[None, :] * offsets[:, None])
    d = values - level
    idx = np.flatnonzero(d[:-1] * d[1:] < 0)
    edge: float | None = None
    if len(idx):
        pos = offsets[idx] + d[idx] / (d[idx] - d[idx + 1]) * step
        edge = float(pos[int(np.argmin(np.abs(pos)))])
    gradient = np.gradient(values, step)
    return Profile(offsets, values, float(level), float(delta_nm), edge,
                   float(np.interp(0.0, offsets, values)),
                   float(np.interp(edge, offsets, gradient)) if edge is not None else 0.0)
