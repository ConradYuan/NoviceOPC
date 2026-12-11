"""``noviceopc opc``: correct a layout file and write the corrected mask.

The physics is the vendored engine (:func:`noviceopc.kernel.opc.engine.correct`); this module is only the command line
around it -- which layers are corrected, which engine runs, and where the mask and the report go. Nothing here imports
Qt. The reading side (input, layers, recipe) is shared with ``simulate`` through ``common``."""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from ..kernel.opc.common import OPCOptions, OPCResult, ProcessModel
from ..kernel.opc.engine import correct
from ..process.layout_io import write_polygons
from .common import Layout, Usage, add_inputs, add_process, derive_output, jsonable, load, source_text

STAGES = ("rule", "model", "inverse")


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"bad count {text!r}; expected a positive integer") from exc
    if value < 1:
        raise argparse.ArgumentTypeError(f"bad count {text!r}; expected a positive integer")
    return value


def _bias(text: str) -> tuple[float, float]:
    space, _, value = text.partition(":")
    try:
        return float(space), float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"bad bias {text!r}; expected SPACE:NM, e.g. 200:8") from exc


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="noviceopc opc",
        description="Run OPC on a layout and write the corrected mask.",
        epilog="examples:\n"
               "  noviceopc opc layout.gds --node node_45 --out fixed.gds\n"
               "  noviceopc opc layout.gds --node node_45 --layer 1:0 --stage rule --sraf\n"
               "  noviceopc opc --case dense_lines --report report.json",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    add_inputs(ap)
    add_process(ap)
    ap.add_argument("--stage", choices=STAGES, default="model", help="OPC engine to run (default: model)")
    ap.add_argument("--bias", metavar="SPACE:NM", type=_bias, action="append",
                    help="rule stage: bias (nm) applied where the free space in front of an edge is SPACE nm; "
                         "repeatable, interpolated between the points")
    ap.add_argument("--sraf", action="store_true", help="place assist features before the main stage and keep them")
    ap.add_argument("--max-iter", type=_positive_int, metavar="N",
                    help="iteration cap for the model stage (default: 20)")
    ap.add_argument("--out", metavar="PATH", help="write the corrected mask here (default: <input>_opc.gds)")
    ap.add_argument("--report", metavar="PATH", help="write a JSON report here")
    ap.add_argument("-q", "--quiet", action="store_true", help="print nothing on success")
    ap.add_argument("-v", "--verbose", action="store_true", help="print one line per OPC iteration")
    return ap


@dataclass(frozen=True)
class _Run:
    """What the two printers below need: the arguments, the layout and the engine's answer."""

    args: argparse.Namespace
    layout: Layout
    result: OPCResult
    out_path: Path
    seconds: float


def _report(run: _Run) -> dict[str, object]:
    layout, result = run.layout, run.result
    recipe, model = layout.recipe, layout.recipe.process_model()
    grid = model.grid_for(layout.target)
    return {
        "input": {"source": layout.source, "case": layout.case, "layers": layout.labels,
                  "polygons": len(layout.target)},
        "process": {
            "node": layout.node_key,
            "wavelength_nm": recipe.optics.wavelength,
            "na": recipe.optics.na,
            "n_image": recipe.optics.n_image,
            "source": source_text(recipe.optics.source),
            "pixel_nm": recipe.pixel,
            "margin_nm": recipe.margin,
            "tone": recipe.tone,
            "anchor_cd_nm": recipe.anchor_cd,
            "anchor_shape": recipe.anchor_shape,
            "threshold": recipe.threshold(),
            "grid": [grid.nx, grid.ny],
        },
        "opc": {
            "stage": result.stage_used,
            "sraf": bool(run.args.sraf),
            "iterations": len(result.log),
            "seconds": run.seconds,
            "polygons": len(result.polygons),
            "assists": len(result.srafs),
            "epe_before_nm": result.epe_before,
            "epe_after_nm": result.epe_after,
            "mrc": result.mrc,
            "log": result.log,
        },
        "output": str(run.out_path),
    }


def _print_summary(run: _Run) -> None:
    args, layout, result = run.args, run.layout, run.result
    recipe, model = layout.recipe, layout.recipe.process_model()
    grid = model.grid_for(layout.target)
    optics = recipe.optics
    before, after = result.epe_before, result.epe_after
    assists = f", {len(result.srafs)} assist" if result.srafs else ""
    where = f"{', '.join(layout.labels)}, " if layout.labels else ""
    print(f"input     {layout.source}  ({where}{len(layout.target)} polygon(s))")
    print(f"process   {optics.wavelength:g} nm, NA {optics.na:g}"
          f"{f', n {optics.n_image:g}' if optics.n_image != 1.0 else ''}, {source_text(optics.source)}"
          f"{f', node {layout.node_key}' if layout.node_key else ''}")
    print(f"sampling  {recipe.pixel:g} nm pixel, {model.margin:g} nm margin, grid {grid.nx}x{grid.ny}, "
          f"tone {recipe.tone}")
    print(f"anchor    {recipe.anchor_cd:g} nm {recipe.anchor_shape} -> threshold {recipe.threshold():.4f}")
    print(f"opc       {result.stage_used}{' + sraf' if args.sraf else ''}, {len(result.log)} iteration(s), "
          f"{run.seconds:.1f} s -> {len(result.polygons)} polygon(s){assists}")
    print(f"EPE       rms {before['rms']:.2f} -> {after['rms']:.2f} nm, "
          f"max {before['max']:.2f} -> {after['max']:.2f} nm")
    mrc = result.mrc
    if mrc.get("ok", True):
        print("MRC       ok")
    else:
        print(f"MRC       width {mrc.get('width_violations_area', 0):.0f} nm^2, "
              f"space {mrc.get('space_violations_area', 0):.0f} nm^2 (violation)")
    print(f"wrote     {run.out_path}")


def _progress(stage: str, it: int, rms: float, mx: float) -> None:
    print(f"  [{stage} {it:2d}] rms {rms:7.2f} nm  max {mx:7.2f} nm", file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    ap = _parser()
    args = ap.parse_args(argv)
    try:
        layout = load(args)
    except Usage as exc:
        print(exc, file=sys.stderr)
        return 2

    options = OPCOptions(stages=("sraf", args.stage) if args.sraf else (args.stage,))
    if args.max_iter is not None:
        options.model.max_iter = args.max_iter
    if args.bias:
        options.rule.bias_table = sorted(args.bias)
        if args.stage != "rule":
            print("note: --bias only affects the rule stage; ignored", file=sys.stderr)
    elif args.stage == "rule" and not args.sraf:
        print("note: the rule stage has no bias table, so the mask comes back unchanged; "
              "pass --bias SPACE:NM to move edges", file=sys.stderr)
    if args.verbose:
        options.progress = _progress

    model: ProcessModel = layout.recipe.process_model()
    started = time.perf_counter()
    try:
        result = correct(layout.target, model, options)
    except Exception as exc:                                      # noqa: BLE001 - a bad layout must not traceback
        print(f"OPC failed: {exc}", file=sys.stderr)
        return 2
    seconds = time.perf_counter() - started

    out_path = Path(args.out) if args.out else derive_output(args, "_opc")
    try:
        write_polygons(out_path, result.mask)
    except OSError as exc:
        print(f"{out_path}: {exc}", file=sys.stderr)
        return 2

    run = _Run(args, layout, result, out_path, seconds)
    if args.report:
        report = jsonable(_report(run))
        try:
            Path(args.report).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"{args.report}: {exc}", file=sys.stderr)
            return 2

    if not args.quiet:
        _print_summary(run)
    return 0
