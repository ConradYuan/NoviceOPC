"""Checks: when a lesson step is done, written as a one-line string in the lesson data.

A check is evaluated against the state a lesson run is in -- the layout on screen, the resist threshold, the fragment
shifts and the last rendered frame -- so the same string means the same thing to the headless runner, the CLI and the
GUI's step rail.

Grammar (the value after an operator is in nm unless the name says otherwise)::

    always              the step is narrative; reading it is enough
    case:KEY            the case on screen is that one
    node:KEY            the optics on screen match that process node
    threshold:raised    the resist threshold is at least RAISED_NM above the recipe's anchored value
    threshold:lowered   ... at least RAISED_NM below it
    threshold>=V        the resist threshold is at least V
    threshold<=V        ... at most V  (likewise < and >)
    moved               at least one fragment has been shifted
    moved>=V            some fragment has been shifted by at least V nm
    epe.rms<=V          EPE rms at most V nm
    epe.max<=V          the largest |EPE| is at most V nm
    epe.max>=V          ... at least V nm: the search window saturates when nothing usable printed
    epe.better          EPE rms at least BETTER_NM below the value the step started from
    epe.saturated       every target edge sits on the search window: nothing usable printed

Every check returns a :class:`Verdict`, so a caller can print *why* a step is or is not done instead of just a
checkbox.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from ..preview import PreviewEngine
from ..preview.engine import Frame

RAISED_NM = 0.02        # a threshold is "raised" by more than the third decimal the parameter form shows
BETTER_NM = 0.5         # how much the EPE rms has to drop for "better" to mean something at 0.1 nm print resolution

_SIMPLE = ("always", "moved", "epe.better", "epe.saturated")
_ARG_NAMES = ("case", "node", "threshold")     # '<name>:<word>', e.g. case:contact, threshold:raised
_COMPARED = ("threshold", "moved", "epe.rms", "epe.max")    # the only names a <, <=, >, >= may follow
_SPEC = re.compile(r"^(?P<name>[a-z][a-z_.]*)(?:(?P<op><=|>=|<|>)(?P<value>[-+]?[0-9.]+)|:(?P<arg>.+))?$")


class State(Protocol):
    """What a check can see. :class:`noviceopc.lessons.runner.LessonState` and the GUI's window adapter implement it.

    These are read-only properties, not variables, so a view can compute them from whatever it shows instead of
    keeping a parallel copy of the engine state."""

    @property
    def case_key(self) -> str: ...

    @property
    def node_key(self) -> str | None: ...

    @property
    def engine(self) -> PreviewEngine: ...

    @property
    def frame(self) -> Frame: ...

    @property
    def threshold(self) -> float: ...

    @property
    def base_threshold(self) -> float: ...

    @property
    def baseline_rms(self) -> float: ...


@dataclass(frozen=True)
class Verdict:
    ok: bool
    detail: str


def _rms(epe: np.ndarray) -> float:
    return float(np.sqrt(np.mean(epe ** 2))) if len(epe) else 0.0


def _max(epe: np.ndarray) -> float:
    return float(np.abs(epe).max()) if len(epe) else 0.0


def split(spec: str) -> tuple[str, str | None, str | None]:
    """`'epe.rms<=2.5'` -> `('epe.rms', '<=', '2.5')`; `'case:contact'` -> `('case', None, 'contact')`.

    Raises ValueError for anything that is not in the grammar, so a typo in the catalogue fails at import time in the
    tests rather than silently making a step impossible to finish."""
    m = _SPEC.match(spec.strip())
    if m is None:
        raise ValueError(f"malformed check {spec!r}")
    name, op, value, arg = m.group("name"), m.group("op"), m.group("value"), m.group("arg")
    if op is not None:
        # An operator is only meaningful on a number. Without this, `always>=3` parsed and then quietly evaluated as
        # `always` -- a check that can never fail, in a step that therefore ticks itself.
        if name not in _COMPARED:
            raise ValueError(f"check {spec!r}: only {', '.join(_COMPARED)} take an operator; {name!r} does not")
        _number(value, spec)                    # `epe.rms<=1.2.3` matches the pattern but is not a number
        return name, op, value
    if arg is not None:
        if name not in _ARG_NAMES:
            raise ValueError(f"unknown check {f'{name}:{arg}'!r}; {', '.join(_ARG_NAMES)} are the names that take an "
                             f"argument, and {', '.join(_SIMPLE)} take none")
        if name == "threshold" and arg not in ("raised", "lowered"):
            _number(arg, spec)                  # `threshold:0.236` is fine, `threshold:sideways` is not
        return name, None, arg
    if name not in _SIMPLE:
        raise ValueError(f"unknown check {name!r}; have {', '.join(_SIMPLE)} and the operators "
                         f"<, <=, >, >= after epe.rms / epe.max / threshold / moved")
    return name, None, None


def _number(value: str | None, spec: str) -> float:
    if value is None:
        raise ValueError(f"check {spec!r} needs a number")
    try:
        return float(value)
    except ValueError:
        raise ValueError(f"check {spec!r} has a non-numeric value {value!r}") from None


def _compare(actual: float, op: str, limit: float) -> bool:
    return {"<": actual < limit, "<=": actual <= limit, ">": actual > limit, ">=": actual >= limit}[op]


def evaluate(spec: str, state: State) -> Verdict:
    """Whether `spec` holds for `state`, plus the sentence to show either way."""
    name, op, arg = split(spec)
    epe = state.frame.epe
    deltas = np.asarray(state.engine.deltas, dtype=float)

    if name == "always":
        return Verdict(True, "narrative step")
    if name == "case":
        return Verdict(state.case_key == arg, f"case {state.case_key} (want {arg})")
    if name == "node":
        return Verdict(state.node_key == arg, f"node {state.node_key or 'none'} (want {arg})")
    if name == "threshold" and arg == "raised":
        need = state.base_threshold + RAISED_NM
        return Verdict(state.threshold >= need - 1e-9,
                       f"threshold {state.threshold:.4f} >= {state.base_threshold:.4f} + {RAISED_NM:g}")
    if name == "threshold" and arg == "lowered":
        need = state.base_threshold - RAISED_NM
        return Verdict(state.threshold <= need + 1e-9,
                       f"threshold {state.threshold:.4f} <= {state.base_threshold:.4f} - {RAISED_NM:g}")
    if name == "threshold":
        limit = _number(arg, spec)
        return Verdict(_compare(state.threshold, op or "<=", limit),
                       f"threshold {state.threshold:.4f} {op or '<='} {limit:g}")
    if name == "moved":
        if op is None:
            return Verdict(bool(np.any(np.abs(deltas) > 0.0)), f"{int(np.count_nonzero(deltas))} fragment(s) moved")
        limit = _number(arg, spec)
        widest = float(np.abs(deltas).max()) if len(deltas) else 0.0
        return Verdict(_compare(widest, op, limit), f"largest shift {widest:.2f} nm {op} {limit:g} nm")
    if name == "epe.rms":
        limit = _number(arg, spec)
        value = _rms(epe)
        return Verdict(_compare(value, op or "<=", limit), f"EPE rms {value:.2f} nm {op or '<='} {limit:g} nm")
    if name == "epe.max":
        limit = _number(arg, spec)
        value = _max(epe)
        return Verdict(_compare(value, op or "<=", limit), f"max |EPE| {value:.2f} nm {op or '<='} {limit:g} nm")
    if name == "epe.better":
        value = _rms(epe)
        need = state.baseline_rms - BETTER_NM
        return Verdict(value <= need, f"EPE rms {value:.2f} nm <= {state.baseline_rms:.2f} - {BETTER_NM:g} nm")
    if name == "epe.saturated":
        search = float(state.engine.search)
        ok = len(epe) > 0 and bool(np.all(np.abs(epe) >= search - 0.5))
        return Verdict(ok, f"every |EPE| >= {search:g} nm" if ok else f"max |EPE| {_max(epe):.2f} nm < {search:g} nm")
    raise AssertionError(f"unhandled check {spec!r}")       # split() only lets the names above through
