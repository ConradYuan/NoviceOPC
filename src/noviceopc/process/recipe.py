"""The process layer: what turns a layout into a print -- optics, sampling, mask tone and the anchored resist.

No Qt and no command line here, so the GUI, the CLI and library users all build the same models from the same
descriptions. Everything below :class:`Recipe` is the vendored LithoMask kernel; everything above it is ours.

`Recipe` is the single description of a process. A :class:`Case` is a teaching layout plus the recipe it is meant to be
printed with; a :class:`Node` is a generation's scanner recipe, which only becomes a `Recipe` once it is applied to a
case, because the mask tone and the anchor shape belong to the layout, not to the node."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace

from ..kernel.geometry import Polygon
from ..kernel.opc.common import ProcessModel
from ..kernel.optics import Imager, Source
from ..kernel.resist import ConstantThreshold
from .anchor import anchor_threshold

Text = dict[str, str]          # {'zh': ..., 'en': ...}


def layout_extent(target: Sequence[Polygon]) -> float:
    """The bounding-box side that fixes the simulation margin: the shorter one, in nm.

    The field wraps periodically on both axes, so both have to reach one kernel domain; the margin brings the
    shorter side up to it and the longer side then is wide enough too. The overall bounding box is what counts (two
    features far apart make a wide layout), not the largest single polygon."""
    boxes = [p.bbox for p in target]
    if not boxes:
        return 0.0
    width = max(b[2] for b in boxes) - min(b[0] for b in boxes)
    height = max(b[3] for b in boxes) - min(b[1] for b in boxes)
    return min(width, height)


@dataclass(frozen=True)
class Optics:
    """The scanner: wavelength, numerical aperture, immersion index, illumination and defocus."""

    wavelength: float = 193.0
    na: float = 1.35
    source: Source = field(default_factory=lambda: Source.conventional(0.5))
    n_image: float = 1.0        # immersion index; only the defocus phase depends on it
    defocus_nm: float = 0.0

    @classmethod
    def of(cls, imager: Imager) -> Optics:
        """The optics an imager was built from. The kernel domain and the SOCS truncation are not part of it: they are
        numerical settings, not the recipe."""
        return cls(imager.wavelength, imager.na, imager.source, imager.n_image, imager.defocus_nm)

    @property
    def kernel_nm(self) -> float:
        """Side of the SOCS kernel domain the imager uses by default (8 lambda / NA)."""
        return 8.0 * self.wavelength / self.na

    @property
    def cutoff_pitch(self) -> float:
        """Smallest resolvable dense line/space pitch, lambda / (NA (1 + sigma_out))."""
        return self.wavelength / (self.na * (1.0 + self.source.sigma_max))

    def imager(self) -> Imager:
        return Imager(self.wavelength, self.na, self.source, self.defocus_nm, n_image=self.n_image)


_THRESHOLDS: dict[tuple, float] = {}


def _threshold_key(recipe: Recipe) -> tuple:
    o = recipe.optics
    # Defocus is deliberately absent: the anchored threshold is a resist property at nominal focus, while defocus is
    # an imaging condition. Letting it in would make one scan point and the canvas use different thresholds.
    return (o.wavelength, o.na, repr(o.source), o.n_image, recipe.tone, recipe.anchor_cd,
            recipe.anchor_shape, recipe.pixel)


@dataclass(frozen=True)
class Recipe:
    """Everything needed to print a layout: the scanner, the sampling, the mask tone, and the anchor feature the resist
    threshold is tied to."""

    optics: Optics
    pixel: float = 8.0
    margin: float = 480.0
    tone: str = "clear_field"
    anchor_cd: float = 90.0
    anchor_shape: str = "line"            # 'line' | 'hole'

    def imager(self) -> Imager:
        return self.optics.imager()

    def margin_for(self, extent: float) -> float:
        """Simulation margin for a layout whose bounding box's shorter side is `extent` nm (`layout_extent`).

        The preview wraps its field periodically, so both field axes have to be at least one kernel domain wide or
        the kernel folds back onto the layout; bringing the shorter side up to the kernel domain covers both. Old
        nodes have micrometre-sized kernels, hence the large margins."""
        return max(self.margin, 0.5 * (self.optics.kernel_nm - extent))

    def threshold(self) -> float:
        """The anchored threshold at nominal focus: an isolated `anchor_cd` feature prints at its drawn size.

        Cached, because the anchor simulation costs 0.4-4 s and the answer never changes. It is always computed with a
        fresh imager at defocus 0 and full SOCS energy: defocus changes only the imaging phase, so the canvas, `scan()`
        and `pw` share one threshold at every focus, and the preview quality tier does not leak into the process."""
        key = _threshold_key(self)
        if key not in _THRESHOLDS:
            nominal = replace(self.optics, defocus_nm=0.0).imager()
            _THRESHOLDS[key] = anchor_threshold(nominal, self.anchor_cd, self.tone, self.anchor_shape, self.pixel)
        return _THRESHOLDS[key]

    def is_anchored(self) -> bool:
        return _threshold_key(self) in _THRESHOLDS

    def process_model(self, extent: float | None = None) -> ProcessModel:
        """The process model for printing a layout whose bounding-box shorter side is `extent` nm.

        The margin follows the layout: the field wraps periodically, so both axes have to hold at least one kernel
        domain (`margin_for`). Callers that simulate a layout should use :meth:`model_for` (or pass
        `layout_extent(polys)`); leaving `extent` out keeps the node's fixed margin, which is only safe for questions
        that do not depend on the field (a threshold read-out)."""
        margin = self.margin if extent is None else self.margin_for(float(extent))
        return ProcessModel(self.imager(), ConstantThreshold(self.threshold()), self.tone, self.pixel, margin)

    def model_for(self, layout: Sequence[Polygon]) -> ProcessModel:
        """The process model for simulating `layout`: the one entry point the CLI, the GUI and the preview share."""
        return self.process_model(layout_extent(layout))

    def with_optics(self, optics: Optics) -> Recipe:
        return replace(self, optics=optics)


def prewarm(recipes: Iterable[Recipe], stop: Callable[[], bool] | None = None) -> None:
    """Run the anchor simulation of every recipe that is not cached yet.

    Qt-free, so the GUI can call it on a worker thread; that is what makes switching to something the user has not
    opened yet as fast as switching back to something they have. `stop` is polled between recipes so a closing window
    is not kept waiting for the whole list."""
    for r in recipes:
        if stop is not None and stop():
            return
        r.threshold()


@dataclass(frozen=True)
class Case:
    """A teaching layout together with the recipe it is meant to be printed with."""

    key: str
    title: Text
    summary: Text
    target: Callable[[], list[Polygon]]
    recipe: Recipe

    def imager(self) -> Imager:
        return self.recipe.imager()

    def process_model(self, extent: float | None = None) -> ProcessModel:
        return self.recipe.process_model(extent)


@dataclass(frozen=True)
class Node:
    """A process node: one generation's scanner, the sampling that suits it, and its own feature size.

    A node carries no layout and no mask tone -- both come from whatever is being printed -- so it only becomes a
    :class:`Recipe` in the context of a case."""

    key: str
    title: Text
    summary: Text
    optics: Optics
    anchor_cd: float
    pixel: float = 8.0
    margin: float = 480.0

    def recipe_for(self, tone: str = "clear_field", anchor_shape: str = "line") -> Recipe:
        return Recipe(self.optics, self.pixel, self.margin, tone, self.anchor_cd, anchor_shape)
