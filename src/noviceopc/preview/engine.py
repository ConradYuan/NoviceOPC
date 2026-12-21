"""Incremental aerial-image preview for interactive edge dragging.

The transmission map of the whole field is kept between frames; a drag only re-rasterises the pixel block where the mask
actually changed, and the aerial image is recomputed from that. The SOCS kernels and their frequency-domain form are
cached by the Imager, so a frame costs one mask FFT plus one inverse FFT per kernel.
"""
from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from shapely.ops import unary_union

from ..kernel.geometry import Polygon
from ..kernel.opc.common import FragmentOptions, ProcessModel, measure_epe
from ..kernel.opc.fragments import FragmentedLayout, fragment_polygons
from ..kernel.optics import Grid, Imager, transmission_from_polygons
from ..kernel.resist import ResistModel
from .quality import STANDARD, Quality
from .raster import rasterize_block

Block = tuple[int, int, int, int]


@dataclass
class Frame:
    aerial: np.ndarray
    field: np.ndarray                 # resist field; printed where field >= level
    grid: Grid
    level: float
    mask: list[Polygon]               # mask polygons the frame was computed from
    epe: np.ndarray                  # per fragment, nm, measured at the unshifted target edge
    block: Block | None           # pixel block that was re-rasterised; None = whole field
    seconds: float


def _tone_transmissions(tone: str) -> tuple[float, float]:
    return (0.0, 1.0) if tone == "clear_field" else (1.0, 0.0)


class PreviewEngine:
    """Drag-edge preview: fragment deltas in, aerial image and per-fragment EPE out.

    `assists` are sub-resolution bars: they are rasterised into the same mask and change the aerial image, but they are
    not fragmented and no EPE is measured for them -- nothing is supposed to print there. That is the whole difference
    between a target and an assist, and it is why they are kept as their own list rather than merged into the target."""

    def __init__(self, target: Sequence[Polygon], imager: Imager, resist: ResistModel, tone: str = "clear_field",
                 pixel: float = 8.0, margin: float = 480.0, fragments: FragmentOptions | None = None,
                 quality: Quality = STANDARD, search: float = 150.0, assists: Sequence[Polygon] = ()):
        self.target = list(target)
        self.assists = list(assists)
        self.search = search
        self._frag_opts = fragments or FragmentOptions()
        self.pm = ProcessModel(imager, resist, tone, pixel, margin)
        self.fl: FragmentedLayout = fragment_polygons(self.target, self._frag_opts)
        self.fixed_mask: list[Polygon] | None = None      # corrected mask not expressible as fragment shifts
        self.grid: Grid = self.pm.grid_for(self._masked())
        # Annotated rather than inferred: numpy's stubs infer a fixed 1-D shape from np.zeros(n), and every expression
        # that reassigns this (np.clip in the GUI's auto step, np.zeros in set_target) then trips the type check.
        self.deltas: NDArray[np.float64] = np.zeros(len(self.fl.frags))
        self._mask: list[Polygon] | None = None
        self._t: np.ndarray | None = None
        self._quality = quality
        self.imager.energy = quality.energy

    def _masked(self) -> list[Polygon]:
        """Everything that becomes chrome: the target (fragmented, later) plus the assists (fixed).

        The field has to cover the assists too: they sit outside the target's bounding box by design, and a grid that
        stopped at the target would simply not contain them. A fixed mask replaces the fragmented target as the main
        mask (used when an automatic correction is not a set of fragment shifts)."""
        base = self.fixed_mask if self.fixed_mask is not None else list(self.fl.polys)
        return list(base) + self.assists

    @property
    def imager(self) -> Imager:
        return self.pm.imager

    @property
    def quality(self) -> Quality:
        return self._quality

    def set_quality(self, quality: Quality) -> None:
        if quality is not self._quality:
            self.imager.energy = quality.energy
            self._quality = quality
            self.invalidate()

    def set_target(self, target: Sequence[Polygon], assists: Sequence[Polygon] | None = None) -> None:
        """Replace the layout: re-fragment, re-grid and drop every delta.

        `assists` replaces the assist bars; passing None keeps the ones already there, which is what a change that only
        touches the target needs."""
        self.target = list(target)
        if assists is not None:
            self.assists = list(assists)
        self.fixed_mask = None                 # a new target invalidates any corrected mask built for the old one
        self.fl = fragment_polygons(self.target, self._frag_opts)
        self.grid = self.pm.grid_for(self._masked())
        self.deltas = np.zeros(len(self.fl.frags))
        self._t = None
        self._mask = None

    def set_assists(self, assists: Sequence[Polygon]) -> None:
        """Replace the assist bars. The target -- and every fragment shift the user has already made -- is untouched,
        so the history and the drag handles survive a change that only touches the mask around them."""
        self.assists = list(assists)
        self.grid = self.pm.grid_for(self._masked())
        self.invalidate()

    def set_fixed_mask(self, mask: Sequence[Polygon] | None) -> None:
        """Use `mask` as the main mask (or None to go back to the fragmented target and its shifts).

        For automatic OPC results that are not a set of fragment shifts: rule serifs / hammerheads, inverse contours.
        EPE is still measured against the target's fragments and the assist bars stay separate; the target and the
        user's shifts are untouched, so clearing the mask goes straight back to them."""
        self.fixed_mask = None if mask is None else list(mask)
        self.grid = self.pm.grid_for(self._masked())
        self.invalidate()

    def set_imager(self, imager: Imager) -> None:
        self.pm.imager = imager
        imager.energy = self._quality.energy
        self.invalidate()

    def set_resist(self, resist: ResistModel) -> None:
        self.pm.resist = resist
        self.invalidate()

    def invalidate(self) -> None:
        """Force the next render to re-rasterise the whole field (after the layout or the quality changed)."""
        self._mask = None

    def set_delta(self, index: int, value: float) -> None:
        self.deltas[index] = value

    def render(self) -> Frame:
        t0 = time.perf_counter()
        base = self.fixed_mask if self.fixed_mask is not None else self.fl.build(self.deltas.tolist())
        mask = list(base) + self.assists
        block = self._changed_block(mask)
        fg, bg = _tone_transmissions(self.pm.tone)
        if self._t is None or block is None:
            self._t = transmission_from_polygons(mask, self.grid, self.pm.tone, supersample=self._quality.supersample)
            block = None
        elif block != (0, 0, 0, 0):
            i0, i1, j0, j1 = block
            cov = rasterize_block(mask, self.grid, i0, i1, j0, j1, self._quality.supersample)
            self._t[j0:j1, i0:i1] = bg * (1.0 - cov) + fg * cov
        self._mask = mask

        aerial = self.imager.image_from_transmission(self._t, self.grid.pixel, boundary=self._quality.boundary,
                                                    pad_value=bg)
        field, level = self.pm.resist.field(aerial, self.grid.pixel)
        epe = measure_epe(field, level, self.grid, self.fl.midpoints(), self.fl.normals(),
                          self.pm.inside_feature, self.search)
        return Frame(aerial, field, self.grid, level, mask, epe, block, time.perf_counter() - t0)

    def _changed_block(self, mask: list[Polygon]) -> Block | None:
        """Pixel block covering the symmetric difference between the previous and the new mask; None when there is no
        previous mask to compare against."""
        if self._mask is None:
            return None
        sym = unary_union([p.to_shapely() for p in self._mask]).symmetric_difference(
            unary_union([p.to_shapely() for p in mask]))
        if sym.is_empty:
            return (0, 0, 0, 0)
        x0, y0, x1, y1 = sym.bounds
        g = self.grid
        return (max(0, int(np.floor((x0 - g.x0) / g.pixel)) - 1),
                min(g.nx, int(np.ceil((x1 - g.x0) / g.pixel)) + 1),
                max(0, int(np.floor((y0 - g.y0) / g.pixel)) - 1),
                min(g.ny, int(np.ceil((y1 - g.y0) / g.pixel)) + 1))
