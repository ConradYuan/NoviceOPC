"""Building a preview engine from a layout and a process recipe.

This is the one place that turns a :class:`~noviceopc.process.Recipe` into something the canvas can drag, so the GUI,
the CLI and the tests all get the same grid, margin and anchored threshold."""
from __future__ import annotations

from collections.abc import Sequence

from ..kernel.geometry import Polygon
from ..process import Recipe
from .engine import PreviewEngine
from .quality import STANDARD, Quality


def engine_for(target: Sequence[Polygon], recipe: Recipe, quality: Quality = STANDARD,
               assists: Sequence[Polygon] = ()) -> PreviewEngine:
    """A preview engine for `target` printed with `recipe`.

    `assists` are the sub-resolution bars: they are part of the mask and of the field's extent, but they are not
    targets (see :class:`~noviceopc.preview.engine.PreviewEngine`).

    The margin follows the layout: the preview field wraps periodically, so it has to be at least one kernel domain
    wide."""
    mask = list(target) + list(assists)
    model = recipe.model_for(mask)
    return PreviewEngine(list(target), model.imager, model.resist, model.tone, model.pixel, model.margin,
                         quality=quality, assists=list(assists))
