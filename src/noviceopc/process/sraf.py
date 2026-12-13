"""Placing assist features for the GUI: the kernel's rule-based stage behind one call.

The vendored kernel places bars against its own option objects and, by default, writes them on the target's own key. A
view needs neither: it wants a list of polygons on *its* assist layer, produced off the GUI thread. Wrapping that here
keeps :mod:`noviceopc.kernel` untouched and gives the window one function to run on a worker."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from ..kernel.geometry import Polygon
from ..kernel.opc.common import OPCOptions, ProcessModel
from ..kernel.opc.sraf import sraf_stage

Layer = tuple[int, int]


def assist_key(target: Sequence[Polygon], occupied: Sequence[Layer] = (), existing: Sequence[Layer] = ()) -> Layer:
    """Where a new bar should go by default: an assist layer already on the target's layer if there is one, else the
    first datatype above the target's that holds nothing yet.

    Bars must not share the target's key, or nothing downstream can tell them from geometry that should print."""
    first = target[0]
    on_layer = sorted(key for key in existing if key[0] == first.layer)
    if on_layer:
        return on_layer[0]
    busy = set(occupied) | set(existing)
    datatype = first.datatype + 1
    while (first.layer, datatype) in busy:
        datatype += 1
    return (first.layer, datatype)


def place_assists(target: Sequence[Polygon], model: ProcessModel, *, width: float | None = None,
                  distance: float | None = None, max_bars: int | None = None,
                  layer: Layer | None = None) -> list[Polygon]:
    """Place the kernel's rule-based assist bars next to `target`, printed with `model`.

    `layer` is where the bars are written; without it they keep the target's key, which is the kernel's own default and
    the reason they are hard to find again afterwards. An empty result is an answer, not a failure: it means no edge
    had enough free space in front of it."""
    opts = OPCOptions(stages=("sraf",))
    if width is not None:
        opts.sraf.width = float(width)
    if distance is not None:
        opts.sraf.distance = float(distance)
    if max_bars is not None:
        opts.sraf.max_bars = int(max_bars)
    bars = sraf_stage(list(target), model, opts)
    if layer is None:
        return bars
    return [replace(bar, layer=layer[0], datatype=layer[1]) for bar in bars]
