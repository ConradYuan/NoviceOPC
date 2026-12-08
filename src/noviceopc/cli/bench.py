"""``noviceopc bench``: per-frame latency of the drag-edge preview while a fragment is being dragged."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

import numpy as np

from ..kernel.geometry import Polygon, rectangle
from ..kernel.optics import Imager, Source
from ..kernel.resist import ConstantThreshold
from ..preview import TIERS, PreviewEngine
from ..preview.quality import Quality

WAVELENGTH = 193.0
NA = 1.35
PITCH = 180.0
WIDTH = 90.0
LENGTH = 1000.0
PIXEL = 8.0
MARGIN = 480.0
BUDGET_MS = 100.0


def bench_layout(n_lines: int = 5) -> list[Polygon]:
    """`n_lines` vertical lines, `WIDTH` wide, `PITCH` apart, centred on the origin."""
    x0 = -0.5 * (n_lines - 1) * PITCH - WIDTH / 2
    return [rectangle(x0 + i * PITCH, -LENGTH / 2, x0 + i * PITCH + WIDTH, LENGTH / 2) for i in range(n_lines)]


def bench_imager() -> Imager:
    return Imager(WAVELENGTH, NA, Source.annular(0.6, 0.8))


def measure(quality: Quality, repeats: int, engine: PreviewEngine | None = None) -> dict[str, float]:
    """Drag one fragment back and forth `repeats` times, timing every frame. The first two frames (kernel build and the
    full rasterisation) are warm-up and not timed."""
    eng = engine or PreviewEngine(bench_layout(), bench_imager(), ConstantThreshold(0.3), pixel=PIXEL, margin=MARGIN,
                                  quality=quality)
    eng.render()
    eng.render()
    idx = int(np.argmin(np.abs(eng.fl.midpoints()[:, 1])))          # a fragment near the middle of the layout
    times: list[float] = []
    for k in range(repeats):
        eng.set_delta(idx, 6.0 if k % 2 == 0 else -6.0)
        times.append(eng.render().seconds * 1e3)
    t = np.array(times)
    return {"n": float(len(t)), "p50": float(np.percentile(t, 50)), "p95": float(np.percentile(t, 95)),
            "max": float(t.max()), "mean": float(t.mean())}


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="noviceopc bench", description="Time the drag-edge preview frames.")
    ap.add_argument("--tiers", default="draft,standard,high", help="comma separated quality tiers")
    ap.add_argument("--repeats", type=int, default=40, help="timed frames per tier")
    args = ap.parse_args(argv)

    names = [n.strip() for n in args.tiers.split(",") if n.strip()]
    unknown = [n for n in names if n not in TIERS]
    if unknown:
        print(f"unknown tier(s): {', '.join(unknown)} (have {', '.join(TIERS)})", file=sys.stderr)
        return 2

    layout = bench_layout()
    imager = bench_imager()
    print(f"{len(layout)} lines, pitch {PITCH:g} nm, width {WIDTH:g} nm, length {LENGTH:g} nm, "
          f"pixel {PIXEL:g} nm, margin {MARGIN:g} nm")
    worst = 0.0
    for name in names:
        eng = PreviewEngine(layout, imager, ConstantThreshold(0.3), pixel=PIXEL, margin=MARGIN, quality=TIERS[name])
        m = measure(TIERS[name], args.repeats, eng)
        print(f"{name:9s} grid {eng.grid.nx}x{eng.grid.ny}  p50 {m['p50']:6.1f} ms  p95 {m['p95']:6.1f} ms  "
              f"max {m['max']:6.1f} ms")
        if name == "standard":
            worst = m["p95"]

    if worst > BUDGET_MS:
        print(f"standard tier p95 {worst:.1f} ms exceeds the {BUDGET_MS:g} ms budget", file=sys.stderr)
        return 1
    return 0
