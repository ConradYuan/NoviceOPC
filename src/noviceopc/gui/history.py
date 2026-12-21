"""What the mask looked like at each step, so a correction can be taken back, replayed and compared.

A snapshot is only the fragment shifts plus the two EPE numbers that say how good that step was: the layout they belong
to is the engine's, and the window clears the history whenever it builds a new one. Keeping the history to the mask is
what makes "undo" mean the same thing as "drag that edge back"."""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
from numpy.typing import NDArray

from ..kernel.geometry import Polygon

Layer = tuple[int, int]
AssistLayer = tuple[Layer, tuple[Polygon, ...], bool]      # (layer key, polygons, drawn)
AssistState = tuple[AssistLayer, ...]                     # sorted by layer key


@dataclass(frozen=True)
class Snapshot:
    """One step: the fragment shifts (or a fixed corrected mask) and what they bought.

    `mask` is set when the step is a corrected mask that is not a set of fragment shifts (rule serifs /
    hammerheads, inverse OPC): the engine draws `mask + assists` and the shifts are ignored. `assists` records the
    assist layers at that step so undo / redo restores them together with the main mask."""

    label: str
    deltas: NDArray[np.float64]
    epe_rms: float
    epe_max: float
    mask: tuple[Polygon, ...] | None = None
    assists: AssistState | None = None


def _polygon_key(poly: Polygon) -> tuple[object, ...]:
    outer = tuple(np.round(np.asarray(poly.outer, dtype=float).ravel(), 6))
    holes = tuple(tuple(np.round(np.asarray(h, dtype=float).ravel(), 6)) for h in poly.holes)
    return (poly.layer, poly.datatype, outer, holes)


def _same_polygons(a: tuple[Polygon, ...] | None, b: tuple[Polygon, ...] | None) -> bool:
    if a is None or b is None:
        return a is b
    if len(a) != len(b):
        return False
    return all(_polygon_key(p) == _polygon_key(q) for p, q in zip(a, b, strict=True))


def _same_assists(a: AssistState | None, b: AssistState | None) -> bool:
    if a is None or b is None:
        return a is b
    if len(a) != len(b):
        return False
    return all(ka == kb and va == vb and _same_polygons(pa, pb)
               for (ka, pa, va), (kb, pb, vb) in zip(a, b, strict=True))


def _same_state(a: Snapshot, b: Snapshot) -> bool:
    if not _same_polygons(a.mask, b.mask) or not _same_assists(a.assists, b.assists):
        return False
    if a.mask is not None or b.mask is not None:
        return True                                           # with a fixed mask the shifts are not used
    return a.deltas.shape == b.deltas.shape and np.allclose(a.deltas, b.deltas)


class History:
    """A linear list of steps with a cursor. Entries after the cursor are dropped when a new step is pushed."""

    def __init__(self, limit: int = 200) -> None:
        self._entries: list[Snapshot] = []
        self._index = -1
        self._limit = limit
        self._trimmed = 0

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def entries(self) -> tuple[Snapshot, ...]:
        return tuple(self._entries)

    @property
    def index(self) -> int:
        """Position of the cursor; -1 while the history is empty."""
        return self._index

    @property
    def current(self) -> Snapshot | None:
        return self._entries[self._index] if self._index >= 0 else None

    @property
    def trimmed(self) -> int:
        """How many entries the limit has dropped from the front. Absolute step indices shift by this much."""
        return self._trimmed

    @property
    def can_undo(self) -> bool:
        return self._index > 0

    @property
    def can_redo(self) -> bool:
        return 0 <= self._index < len(self._entries) - 1

    def push(self, snapshot: Snapshot) -> bool:
        """Record a step. False when nothing changed since the current entry, so a drag that ends where it started
        does not add a line to the list."""
        current = self.current
        if current is not None and _same_state(current, snapshot):
            return False
        del self._entries[self._index + 1:]
        self._entries.append(snapshot)
        if len(self._entries) > self._limit:
            self._entries.pop(0)
            self._trimmed += 1
        self._index = len(self._entries) - 1
        return True

    def reset(self, snapshot: Snapshot) -> None:
        """Start over from `snapshot`: a new layout has no history of its own."""
        self._entries = [snapshot]
        self._index = 0
        self._trimmed = 0

    def amend_current_assists(self, assists: AssistState) -> None:
        """Refresh the current step after an assist-layer change that is not a step of its own (placing SRAFs).

        Without this an undo to the step before an automatic OPC run would restore the assists from before the manual
        placement as well."""
        current = self.current
        if current is not None:
            self._entries[self._index] = replace(current, assists=assists)

    def clear(self) -> None:
        self._entries = []
        self._index = -1
        self._trimmed = 0

    def go_to(self, index: int) -> Snapshot | None:
        """Move the cursor to `index` and return the entry there, or None when it is out of range."""
        if not 0 <= index < len(self._entries):
            return None
        self._index = index
        return self._entries[index]

    def undo(self) -> Snapshot | None:
        return self.go_to(self._index - 1) if self.can_undo else None

    def redo(self) -> Snapshot | None:
        return self.go_to(self._index + 1) if self.can_redo else None
