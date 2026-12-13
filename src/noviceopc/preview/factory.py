"""Building a preview engine from a layout and a process recipe.

This is the one place that turns a :class:`~noviceopc.process.Recipe` into something the canvas can drag, so the GUI,
the CLI and the tests all get the same grid, margin and anchored threshold."""
from __future__ import annotations

from collections.abc import Sequence

from ..kernel.geometry import Polygon
from ..kernel.resist import ConstantThreshold
from ..process import Recipe
from .engine import PreviewEngine
from .quality import STANDARD, Quality


def layout_extent(target: Sequence[Polygon]) -> float:
    """The longer side of the layout's bounding box, in nm."""
    return max((max(p.bbox[2] - p.bbox[0], p.bbox[3] - p.bbox[1]) for p in target), default=0.0)


def engine_for(target: Sequence[Polygon], recipe: Recipe, quality: Quality = STANDARD,
               assists: Sequence[Polygon] = ()) -> PreviewEngine:
    """A preview engine for `target` printed with `recipe`.

    `assists` are the sub-resolution bars: they are part of the mask and of the field's extent, but they are not
    targets (see :class:`~noviceopc.preview.engine.PreviewEngine`).

    The margin follows the layout: the preview field wraps periodically, so it has to be at least one kernel domain
    wide."""
    mask = list(target) + list(assists)
    return PreviewEngine(list(target), recipe.imager(), ConstantThreshold(recipe.threshold()), recipe.tone,
                         recipe.pixel, recipe.margin_for(layout_extent(mask)), quality=quality,
                         assists=list(assists))
