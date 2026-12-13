"""The worker side of the window: preparing preview engines without freezing the UI.

Loading a case or switching process node means anchoring the resist threshold, which costs 0.4-4 s. On the GUI thread
that is a frozen window with no feedback, so :class:`Session` owns everything about *when* that work runs: one build at
a time, the anchoring of everything not opened yet in the background, and a clean stop when the window closes. It
builds no widgets -- the window tells it what to build and gets the result back on the UI thread."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import QObject, QThreadPool, Signal

from ..kernel.geometry import Polygon
from ..preview import PreviewEngine, Quality, engine_for
from ..process import Case, Node, Recipe, prewarm
from .loader import Task, submit


@dataclass(frozen=True)
class Prepared:
    """What the worker thread hands back: the engine, and what it was built for."""

    engine: PreviewEngine
    case: Case | None = None       # set when a case was loaded
    node: Node | None = None       # set when a node was applied


def _build_case(case: Case, quality: Quality) -> Prepared:
    engine = engine_for(case.target(), case.recipe, quality)
    engine.render()                # fills the transmission cache, so the first paint on the GUI thread is cheap
    return Prepared(engine, case=case)


def _build_node(node: Node, case: Case, target: list[Polygon], assists: list[Polygon],
                quality: Quality) -> Prepared:
    engine = engine_for(target, node.recipe_for(case.recipe.tone, case.recipe.anchor_shape), quality, assists)
    engine.render()
    return Prepared(engine, node=node)


class Session(QObject):
    """One engine build at a time, plus the background anchoring of the recipes that are not cached yet."""

    started = Signal(str)            # what is being built, shown over the canvas while it runs
    finished = Signal()              # the build is over, whatever the outcome
    prepared = Signal(object)        # Prepared
    failed = Signal(str)             # message to show the user
    warmFailed = Signal(str)         # message for the status bar; the window is still usable

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._task: Task | None = None
        self._warm_task: Task | None = None
        self._closing = False

    @property
    def busy(self) -> bool:
        """True while an engine is being prepared on the worker thread."""
        return self._task is not None

    @property
    def warming(self) -> bool:
        """True while the anchor simulations of the not-yet-opened recipes run in the background."""
        return self._warm_task is not None

    def load_case(self, case: Case, quality: Quality, what: str) -> None:
        self._start(what, lambda: _build_case(case, quality))

    def apply_node(self, node: Node, case: Case, target: list[Polygon], assists: list[Polygon], quality: Quality,
                   what: str) -> None:
        self._start(what, lambda: _build_node(node, case, target, assists, quality))

    def prewarm(self, recipes: Sequence[Recipe]) -> None:
        """Anchor every recipe the user has not opened yet, so the next switch costs a first render, not 0.4-4 s."""
        if self.warming or self._closing or all(r.is_anchored() for r in recipes):
            return
        self._warm_task = submit(lambda: prewarm(recipes, stop=lambda: self._closing), self._on_warmed)

    def close(self) -> None:
        """Stop accepting work and wait for the workers.

        A QRunnable's signal object has no Qt parent, so a worker that outlives the window would emit into a deleted
        object and raise."""
        self._closing = True
        QThreadPool.globalInstance().waitForDone(5000)

    def _start(self, what: str, work: Callable[[], Prepared]) -> None:
        """A request that arrives while another one is in flight is ignored: the controls are disabled anyway, and
        queueing would only make the user wait for something they no longer want."""
        if self.busy or self._closing:
            return
        self._task = submit(work, self._on_done)
        self.started.emit(what)

    def _on_done(self, result: Prepared | None, error: Exception | None) -> None:
        self._task = None
        if self._closing:
            return
        self.finished.emit()
        if result is None:
            self.failed.emit(str(error))
        else:
            self.prepared.emit(result)

    def _on_warmed(self, _result: object, error: Exception | None) -> None:
        self._warm_task = None
        if error is not None and not self._closing:
            self.warmFailed.emit(str(error))
