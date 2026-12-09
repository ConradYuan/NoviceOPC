"""Fragment <-> screen mapping and hit testing for the interactive canvas."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..kernel.opc.fragments import FragmentedLayout


@dataclass(frozen=True)
class ViewTransform:
    """World (nm) <-> screen (px). Screen y grows downwards, so the y axis is flipped."""
    scale: float                                   # screen px per nm
    world_anchor: tuple[float, float]              # world point pinned to screen_anchor
    screen_anchor: tuple[float, float]

    def to_screen(self, pts) -> np.ndarray:
        p = np.asarray(pts, float)
        out = np.empty(p.shape)
        out[..., 0] = self.screen_anchor[0] + (p[..., 0] - self.world_anchor[0]) * self.scale
        out[..., 1] = self.screen_anchor[1] - (p[..., 1] - self.world_anchor[1]) * self.scale
        return out

    def to_world(self, pts) -> np.ndarray:
        p = np.asarray(pts, float)
        out = np.empty(p.shape)
        out[..., 0] = self.world_anchor[0] + (p[..., 0] - self.screen_anchor[0]) / self.scale
        out[..., 1] = self.world_anchor[1] - (p[..., 1] - self.screen_anchor[1]) / self.scale
        return out


def fragment_segments(fl: FragmentedLayout, deltas) -> np.ndarray:
    """(N, 2, 2) world-space segments of the current mask edges, i.e. every fragment shifted along its normal."""
    d = np.asarray(deltas, float)
    out = np.empty((len(fl.frags), 2, 2))
    for i, f in enumerate(fl.frags):
        e = fl.edges[f.edge]
        out[i, 0] = e.a + e.u * f.t0 + e.n * d[i]
        out[i, 1] = e.a + e.u * f.t1 + e.n * d[i]
    return out


def fragment_layers(fl: FragmentedLayout) -> list[tuple[int, int]]:
    """The (layer, datatype) of the polygon each fragment was cut from, so a view can filter by layer."""
    return [fl.polys[fl.edges[f.edge].poly].key for f in fl.frags]


def hit_test(segments: np.ndarray, view: ViewTransform, cursor, tolerance_px: float = 6.0) -> int | None:
    """Index of the fragment whose screen segment is nearest to `cursor` (px) within the tolerance, else None."""
    seg = view.to_screen(segments)
    a, b = seg[:, 0], seg[:, 1]
    ab = b - a
    ap = np.asarray(cursor, float) - a
    t = np.clip(np.einsum("ij,ij->i", ap, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-12), 0.0, 1.0)
    dist = np.linalg.norm(ap - ab * t[:, None], axis=1)
    i = int(np.argmin(dist))
    return i if dist[i] <= tolerance_px else None


def drag_delta(view: ViewTransform, normal, grab_px, cursor_px) -> float:
    """How much a fragment's delta changes when the cursor moves from grab_px to cursor_px (both px)."""
    w = view.to_world(np.array([grab_px, cursor_px], float))
    return float(np.dot(w[1] - w[0], np.asarray(normal, float)))
