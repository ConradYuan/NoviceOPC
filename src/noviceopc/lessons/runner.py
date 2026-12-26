"""The headless lesson runner: walk a lesson's steps on a real preview engine and report each check.

This is the spine the GUI will hang its step rail on. It knows nothing about Qt, panels or buttons: a step's `action`
string moves the engine (load a case, switch node, change the threshold, take an EPE-feedback step, drag the worst
fragment) and its `check` string says whether the step is done. Actions that only exist to show a panel (`observe`,
`show:<panel>`) are no-ops here and recorded as such.

Action grammar (see :data:`ACTIONS`)::

    observe                 nothing to do: the step is a caption over what is already on screen
    show:<panel>            the same, in the GUI the panel is brought to the front
    case:<key>              load a teaching case (and the lesson's node, if it pins one)
    node:<key>              re-print the same layout with a process node's optics
    threshold:+0.03         move the resist threshold by 0.03 (a bare number sets it)
    auto[:N]                N EPE-feedback iterations (default 1), the GUI's "auto step"
    drag:worst:<nm>         drag the worst fragment `nm` in the direction that reduces its EPE
    reset                   zero every fragment shift
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

from ..kernel.resist import ConstantThreshold
from ..preview import MAX_BIAS, STANDARD, PreviewEngine, Quality, engine_for, feedback_step
from ..preview.engine import Frame
from ..process import case_by_key, node_by_key, node_matching
from ..process.recipe import Case, Recipe, Text
from .checks import Verdict, evaluate
from .model import Lesson, Step

ACTIONS = ("observe", "show", "case", "node", "threshold", "auto", "drag", "reset")
_UI_ONLY = ("observe", "show")          # nothing to do headless; the GUI just brings a panel forward


@dataclass
class LessonState:
    """Everything a check can look at, and everything an action changes."""

    lesson: Lesson
    case_key: str
    node_key: str | None
    engine: PreviewEngine
    frame: Frame
    threshold: float            # the resist threshold currently on the engine
    base_threshold: float       # the recipe's anchored value: what "raised" / "lowered" is measured against
    baseline_rms: float         # EPE rms right after the last case / node change: what "better" is measured against

    @property
    def rms(self) -> float:
        epe = self.frame.epe
        return float(np.sqrt(np.mean(epe ** 2))) if len(epe) else 0.0

    @property
    def worst(self) -> float:
        epe = self.frame.epe
        return float(np.abs(epe).max()) if len(epe) else 0.0


@dataclass(frozen=True)
class StepResult:
    """What one step did: the verdict, the numbers behind it and how long the work took."""

    index: int                  # 1-based, for printing "step 2/5"
    key: str
    title: Text
    action: str
    check: str
    ok: bool
    detail: str
    seconds: float
    numbers: dict[str, float | int | str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {"index": self.index, "key": self.key, "action": self.action, "check": self.check, "ok": self.ok,
                "detail": self.detail, "seconds": round(self.seconds, 3), "numbers": dict(self.numbers)}


def parse_action(action: str) -> tuple[str, str | None]:
    """`'drag:worst:8'` -> `('drag', 'worst:8')`. Raises ValueError for an unknown verb."""
    kind, _, arg = action.partition(":")
    kind = kind.strip()
    if kind not in ACTIONS:
        raise ValueError(f"unknown lesson action {action!r}; have {', '.join(ACTIONS)}")
    return kind, (arg.strip() or None)


def _build(lesson: Lesson, case: Case, node_key: str | None, quality: Quality) -> LessonState:
    """An engine for `case` printed with `lesson`'s node (or the case's own recipe), plus the resist threshold it
    anchored and the EPE rms the lesson starts from."""
    recipe: Recipe = node_by_key(node_key).recipe_for(case.recipe.tone, case.recipe.anchor_shape) \
        if node_key else case.recipe
    engine = engine_for(case.target(), recipe, quality)
    frame = engine.render()
    threshold = float(recipe.threshold())
    preset = node_matching(engine.imager)
    state = LessonState(lesson, case.key, preset.key if preset is not None else None, engine, frame, threshold,
                        threshold, 0.0)
    state.baseline_rms = state.rms
    return state


class LessonRun:
    """One pass through a lesson: builds the engine, walks the steps, keeps what each one reported."""

    def __init__(self, lesson: Lesson, quality: Quality = STANDARD):
        self.lesson = lesson
        self.quality = quality
        t0 = time.perf_counter()
        self.state = _build(lesson, case_by_key(lesson.case), lesson.node, quality)
        self.build_seconds = time.perf_counter() - t0      # the anchored case: 0.4-4 s, worth reporting separately
        self.results: list[StepResult] = []

    # ------------------------------------------------------------------ running
    @property
    def completed(self) -> bool:
        return len(self.results) == len(self.lesson.steps) and all(r.ok for r in self.results)

    @property
    def seconds(self) -> float:
        """Wall time of the whole run: building the engine plus every step's work."""
        return self.build_seconds + sum(r.seconds for r in self.results)

    def run(self) -> list[StepResult]:
        for index in range(len(self.lesson.steps)):
            self.run_step(index)
        return list(self.results)

    def run_step(self, index: int) -> StepResult:
        step = self.lesson.steps[index]
        t0 = time.perf_counter()
        self._act(step.action)
        verdict = self._check(step)
        result = StepResult(index + 1, step.key, step.title, step.action, step.check, verdict.ok, verdict.detail,
                            time.perf_counter() - t0, self._numbers())
        if index < len(self.results):
            self.results[index] = result
        else:
            self.results.append(result)
        return result

    def _check(self, step: Step) -> Verdict:
        return evaluate(step.check, self.state)

    def _numbers(self) -> dict[str, float | int | str]:
        return {"epe_rms": round(self.state.rms, 3), "epe_max": round(self.state.worst, 3),
                "threshold": round(self.state.threshold, 4),
                "moved": int(np.count_nonzero(self.state.engine.deltas)),
                "case": self.state.case_key, "node": self.state.node_key or "none"}

    # ------------------------------------------------------------------ actions
    def _act(self, action: str) -> None:
        kind, arg = parse_action(action)
        if kind in _UI_ONLY:
            return
        if kind == "case":
            self._load_case(arg)
        elif kind == "node":
            self._apply_node(arg)
        elif kind == "threshold":
            self._set_threshold(arg)
        elif kind == "auto":
            self._auto(int(arg) if arg else 1)
        elif kind == "drag":
            self._drag(arg)
        elif kind == "reset":
            self.state.engine.deltas = np.zeros(len(self.state.engine.deltas))
            self._render()
        else:
            raise AssertionError(f"unhandled action {action!r}")   # parse_action filters the verbs

    def _load_case(self, key: str | None) -> None:
        if key is None:
            raise ValueError("action 'case:' needs a case key")
        self.state = _build(self.lesson, case_by_key(key), self.lesson.node, self.quality)

    def _apply_node(self, key: str | None) -> None:
        if key is None:
            raise ValueError("action 'node:' needs a node key")
        case = case_by_key(self.state.case_key)
        recipe = node_by_key(key).recipe_for(case.recipe.tone, case.recipe.anchor_shape)
        engine = engine_for(case.target(), recipe, self.quality)
        frame = engine.render()
        threshold = float(recipe.threshold())
        self.state = LessonState(self.lesson, case.key, key, engine, frame, threshold, threshold, 0.0)
        self.state.baseline_rms = self.state.rms

    def _set_threshold(self, arg: str | None) -> None:
        if arg is None:
            raise ValueError("action 'threshold:' needs a value, e.g. threshold:+0.03 or threshold:0.31")
        value = float(arg)
        target = self.state.threshold + value if arg[0] in "+-" else value
        self.state.engine.set_resist(ConstantThreshold(target))
        self.state.threshold = target
        self._render()

    def _auto(self, steps: int) -> None:
        """`steps` feedback iterations: each one reads the frame the previous one left, then renders once."""
        for _ in range(max(1, steps)):
            # `frame` is current on entry and after every render below, so the first iteration reads the state the
            # last action left instead of re-rendering it (one wasted frame per call, at 30-60 ms each).
            self.state.engine.deltas = feedback_step(self.state.engine.deltas, self.state.frame.epe)
            self._render()

    def _drag(self, arg: str | None) -> None:
        where, _, distance = (arg or "").partition(":")
        if where != "worst" or not distance:
            raise ValueError("action 'drag:' is written drag:worst:<nm>")
        epe = self.state.frame.epe
        if not len(epe):
            return
        index = int(np.argmax(np.abs(epe)))
        sign = 1.0 if epe[index] >= 0 else -1.0        # positive EPE = printed too large: the edge comes in
        deltas = np.array(self.state.engine.deltas, dtype=float)
        deltas[index] = float(np.clip(deltas[index] - sign * float(distance), -MAX_BIAS, MAX_BIAS))
        self.state.engine.deltas = deltas
        self._render()

    def _render(self) -> None:
        self.state.frame = self.state.engine.render()
