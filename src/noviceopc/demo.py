"""``noviceopc demo``: run the teaching cases headless and print how far the print is from the target."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

import numpy as np

from .anchor import anchored_threshold
from .cases import CASES, Case, cached_process_model
from .kernel.opc.common import OPCOptions
from .kernel.opc.engine import correct
from .preview import STANDARD, PreviewEngine


def run_case(case: Case, with_opc: bool = True) -> None:
    pm = cached_process_model(case)
    eng = PreviewEngine(case.target(), pm.imager, pm.resist, case.tone, case.pixel, case.margin, quality=STANDARD)
    frame = eng.render()
    rms = float((frame.epe ** 2).mean() ** 0.5)
    print(f"[{case.key}] {len(eng.fl.polys)} polygon(s), {len(eng.fl.frags)} fragments, "
          f"grid {eng.grid.nx}x{eng.grid.ny}, threshold {anchored_threshold(pm):.4f}")
    print(f"  uncorrected  EPE rms {rms:6.2f} nm   max {float(np.max(np.abs(frame.epe))):6.2f} nm")
    if not with_opc:
        return
    res = correct(case.target(), pm, OPCOptions())
    b, a = res.epe_before, res.epe_after
    print(f"  model OPC    EPE rms {b['rms']:6.2f} -> {a['rms']:6.2f} nm   max {b['max']:6.2f} -> {a['max']:6.2f} nm "
          f"in {len(res.log)} iteration(s)")


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="noviceopc demo", description="Run the bundled teaching cases.")
    ap.add_argument("case", nargs="?", help="case key (default: all); " + ", ".join(c.key for c in CASES))
    ap.add_argument("--no-opc", action="store_true", help="only report the uncorrected EPE")
    args = ap.parse_args(argv)

    cases: list[Case] = CASES
    if args.case:
        keys = [c.key for c in CASES]
        if args.case not in keys:
            print(f"unknown case {args.case!r}; have {', '.join(keys)}", file=sys.stderr)
            return 2
        cases = [c for c in CASES if c.key == args.case]

    for c in cases:
        run_case(c, with_opc=not args.no_opc)
    return 0
