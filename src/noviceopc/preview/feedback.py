"""One EPE-feedback step on the fragment shifts: the correction the GUI's auto step and the lessons both take.

Kept here rather than in the GUI because the lessons run headless, and because two copies of the gain would drift apart
the moment one of them is tuned. The kernel's model-based OPC uses the same 0.6 as its default `gain` (about 1/MEEF).
"""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from numpy.typing import NDArray

GAIN = 0.6              # ~ 1 / MEEF, the kernel's `OPCOptions.model.gain` default
MAX_BIAS = 80.0         # nm; the largest shift a fragment may take, the same limit the canvas drags within


def feedback_step(deltas: Sequence[float] | NDArray[np.float64], epe: Sequence[float] | NDArray[np.float64],
                  gain: float = GAIN, limit: float = MAX_BIAS) -> NDArray[np.float64]:
    """New fragment shifts after one EPE-feedback iteration: move each edge against its placement error.

    A positive EPE means the feature printed too large, so the mask edge comes in (a negative delta); the result is
    clipped to `limit` so one bad frame cannot throw a fragment across the search window."""
    new = np.asarray(deltas, dtype=float) - float(gain) * np.asarray(epe, dtype=float)
    return np.clip(new, -float(limit), float(limit))
