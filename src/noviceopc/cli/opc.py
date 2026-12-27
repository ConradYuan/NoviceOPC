"""``noviceopc opc``: correct a layout file and write the corrected mask.

The physics is the vendored engine for rule/model, routed through :func:`noviceopc.process.correct_opc` (which lets
the ``inverse`` stage use the process-layer ILT driver); this module is only the command line
around it -- which layers are corrected, which engine runs, and where the mask and the report go. Nothing here imports
Qt. The reading side (input, layers, recipe) is shared with ``simulate`` through ``common``."""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from ..kernel.geometry import Polygon
from ..kernel.opc.common import OPCOptions, OPCResult, ProcessModel, RuleOptions
from ..process import correct_opc, default_opc_options
from ..process.layout_io import write_polygons
from ..process.opc_config import default_opc_config_text, opc_options_to_dict, read_opc_config
from .common import Layout, Usage, add_inputs, add_process, derive_output, jsonable, load, parse_layer, source_text

STAGES = ("rule", "model", "inverse")


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"bad count {text!r}; expected a positive integer") from exc
    if value < 1:
        raise argparse.ArgumentTypeError(f"bad count {text!r}; expected a positive integer")
    return value


def _positive_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"bad length {text!r}; expected a positive number of nm") from exc
    if not value > 0.0:
        raise argparse.ArgumentTypeError(f"bad length {text!r}; expected a positive number of nm")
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
               "  noviceopc opc --case dense_lines --report report.json\n"
               "  noviceopc opc --case dense_lines --config opc.json --report report.json\n"
               "  noviceopc opc --print-defaults > opc.json      # every option, as a starting point",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    add_inputs(ap)
    add_process(ap)
    ap.add_argument("--config", metavar="PATH",
                    help="JSON file with the full OPC options: stages, fragments, mrc, rule, model, inverse, sraf "
                         "(see --print-defaults); explicit flags on this command line override it")
    ap.add_argument("--print-defaults", action="store_true",
                    help="print the default OPC options as JSON (a --config template) and exit")
    ap.add_argument("--stage", choices=STAGES, default=None,
                    help="OPC engine to run (default: model, or the stage given in --config)")
    ap.add_argument("--bias", metavar="SPACE:NM", type=_bias, action="append",
                    help="rule stage: bias (nm) applied where the free space in front of an edge is SPACE nm; "
                         "repeatable, interpolated between the points")
    ap.add_argument("--sraf", action="store_true", help="place assist features before the main stage and keep them")
    ap.add_argument("--sraf-layer", metavar="L[:D]", type=parse_layer,
                    help="layer (and datatype) for the assist bars; default is the target's own, which makes them "
                         "indistinguishable from it after writing")
    ap.add_argument("--sraf-width", metavar="NM", type=_positive_float,
                    help="assist bar width before the printability check (kernel default 40 nm)")
    ap.add_argument("--sraf-distance", metavar="NM", type=_positive_float,
                    help="gap from the edge to the near side of the first bar (kernel default 150 nm)")
    ap.add_argument("--sraf-max-bars", metavar="N", type=_positive_int,
                    help="bars placed per edge, at most (kernel default 2)")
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
    assists: list[Polygon]                 # the bars as written: retinted to --sraf-layer when one was given
    options: OPCOptions                    # the options actually used (config + flags), echoed in full by the report
    prints: bool                           # the corrected mask produces a printed contour
    saturated: bool                        # every target edge's EPE saturated at +-search after OPC


def _verdict(model: ProcessModel, target: Sequence[Polygon], result: OPCResult,
             options: OPCOptions) -> tuple[bool, bool]:
    """(prints, saturated) of the corrected mask.

    `measure_epe` saturates every edge at +-search when no level crossing was found near it; if every EPE is
    saturated the metric says nothing about how close the print is (and usually means nothing printed at all), so
    the printed contour of the final mask is simulated to tell absence from a merged feature."""
    search = float(options.model.search)
    n = int(result.epe_after.get("n", 0))
    saturated = n > 0 and float(result.epe_after.get("rms", 0.0)) >= search * (1.0 - 1e-9)
    if not saturated:
        return n > 0, False
    mask = list(result.polygons) + list(result.srafs)
    grid = model.grid_for(list(target) + mask)
    return bool(model.simulate(mask, grid).contours), True


def _bar_geometry(polys: Sequence[Polygon]) -> list[dict[str, object]]:
    """One record per assist bar: its box, its width (short side) and length (long side), and the layer it went to.

    Without this the report only says "4 assists" and there is no way to review what was placed or check it against a
    mask rule afterwards."""
    out: list[dict[str, object]] = []
    for p in polys:
        x0, y0, x1, y1 = p.bbox
        w, h = x1 - x0, y1 - y0
        out.append({"bbox": [x0, y0, x1, y1], "width_nm": min(w, h), "length_nm": max(w, h),
                    "layer": p.layer, "datatype": p.datatype})
    return out


def _sraf_report(run: _Run) -> dict[str, object]:
    sr = run.options.sraf
    return {
        "enabled": "sraf" in run.options.stages,
        "settings": {"width_nm": sr.width, "distance_nm": sr.distance, "pitch_nm": sr.pitch,
                     "max_bars": sr.max_bars, "min_space_nm": sr.min_space, "clearance_nm": sr.clearance,
                     "inset_nm": sr.inset, "min_edge_nm": sr.min_edge, "min_width_nm": sr.min_width,
                     "check_print": sr.check_print, "layer_datatype": sr.layer_datatype},
        "placed": len(run.assists),
        "bars": _bar_geometry(run.assists),
    }


def _model(layout: Layout) -> ProcessModel:
    """The OPC model for `layout`, with a field wide enough to hold one kernel domain around it."""
    return layout.recipe.model_for(layout.target)


def _report(run: _Run) -> dict[str, object]:
    layout, result = run.layout, run.result
    recipe, model = layout.recipe, _model(layout)
    grid = model.grid_for(layout.target)
    return {
        "input": {"source": layout.source, "case": layout.case, "layers": layout.labels,
                  "polygons": len(layout.target), "config": run.args.config},
        "process": {
            "node": layout.node_key,
            "wavelength_nm": recipe.optics.wavelength,
            "na": recipe.optics.na,
            "n_image": recipe.optics.n_image,
            "source": source_text(recipe.optics.source),
            "pixel_nm": recipe.pixel,
            "margin_nm": model.margin,
            "tone": recipe.tone,
            "anchor_cd_nm": recipe.anchor_cd,
            "anchor_shape": recipe.anchor_shape,
            "threshold": recipe.threshold(),
            "grid": [grid.nx, grid.ny],
        },
        "opc": {
            "stage": result.stage_used,
            "options": opc_options_to_dict(run.options),
            "sraf": _sraf_report(run),
            "iterations": len(result.log),
            "seconds": run.seconds,
            "polygons": len(result.polygons),
            "assists": len(run.assists),
            "epe_before_nm": result.epe_before,
            "epe_after_nm": result.epe_after,
            "prints": run.prints,
            "epe_saturated": run.saturated,
            "mrc": result.mrc,
            "log": result.log,
        },
        "output": str(run.out_path),
    }


def _print_summary(run: _Run) -> None:
    args, layout, result = run.args, run.layout, run.result
    recipe, model = layout.recipe, _model(layout)
    grid = model.grid_for(layout.target)
    optics = recipe.optics
    before, after = result.epe_before, result.epe_after
    assists = ""
    if run.assists:
        key = run.assists[0].key
        assists = f", {len(run.assists)} assist on layer {key[0]}:{key[1]}"
    where = f"{', '.join(layout.labels)}, " if layout.labels else ""
    print(f"input     {layout.source}  ({where}{len(layout.target)} polygon(s))")
    if args.config:
        print(f"config    {args.config}")
    print(f"process   {optics.wavelength:g} nm, NA {optics.na:g}"
          f"{f', n {optics.n_image:g}' if optics.n_image != 1.0 else ''}, {source_text(optics.source)}"
          f"{f', node {layout.node_key}' if layout.node_key else ''}")
    print(f"sampling  {recipe.pixel:g} nm pixel, {model.margin:g} nm margin, grid {grid.nx}x{grid.ny}, "
          f"tone {recipe.tone}")
    print(f"anchor    {recipe.anchor_cd:g} nm {recipe.anchor_shape} -> threshold {recipe.threshold():.4f}")
    print(f"opc       {result.stage_used}{' + sraf' if 'sraf' in run.options.stages else ''}, "
          f"{len(result.log)} iteration(s), {run.seconds:.1f} s -> {len(result.polygons)} polygon(s){assists}")
    print(f"EPE       rms {before['rms']:.2f} -> {after['rms']:.2f} nm, "
          f"max {before['max']:.2f} -> {after['max']:.2f} nm")
    if not run.prints:
        print("verdict   nothing prints: the corrected mask has no resist contour")
    elif run.saturated:
        print("verdict   EPE saturated on every target edge: the print is merged, edges are not resolved")
    mrc = result.mrc
    if mrc.get("ok", True):
        print("MRC       ok")
    else:
        print(f"MRC       width {mrc.get('width_violations_area', 0):.0f} nm^2, "
              f"space {mrc.get('space_violations_area', 0):.0f} nm^2 (violation)")
    print(f"wrote     {run.out_path}")


def _progress(stage: str, it: int, rms: float, mx: float) -> None:
    print(f"  [{stage} {it:2d}] rms {rms:7.2f} nm  max {mx:7.2f} nm", file=sys.stderr)


def _rule_active(rule: RuleOptions) -> bool:
    """Whether the rule stage can move geometry at all (an all-zero table and no serif/hammerhead changes nothing)."""
    return (any(abs(bias) > 1e-12 for _, bias in rule.bias_table)
            or rule.serif > 0.0 or rule.notch > 0.0
            or rule.hammer_ext > 0.0 or rule.hammer_wing > 0.0 or rule.hammer_len > 0.0
            or abs(rule.contact_bias) > 1e-12)


def _options(args: argparse.Namespace) -> OPCOptions:
    """Build the engine options: --config first, then the explicit flags, which always win over the file."""
    if args.config:
        try:
            options = read_opc_config(args.config)
        except ValueError as exc:
            raise Usage(f"--config {args.config}: {exc}") from exc
    else:
        options = default_opc_options()
    stage = args.stage or next((s for s in options.stages if s in STAGES), "model")
    sraf_on = "sraf" in options.stages or bool(args.sraf)
    options.stages = ("sraf", stage) if sraf_on else (stage,)
    sraf_flags = (args.sraf_layer, args.sraf_width, args.sraf_distance, args.sraf_max_bars)
    if not sraf_on and any(flag is not None for flag in sraf_flags):
        print("note: the --sraf-* options only matter with --sraf or 'sraf' in the config stages; ignored",
              file=sys.stderr)
    if sraf_on:
        if args.sraf_width is not None:
            options.sraf.width = args.sraf_width
        if args.sraf_distance is not None:
            options.sraf.distance = args.sraf_distance
        if args.sraf_max_bars is not None:
            options.sraf.max_bars = args.sraf_max_bars
        if args.sraf_layer is not None:
            options.sraf.layer_datatype = args.sraf_layer[1]    # the kernel can only move the datatype itself
    if args.max_iter is not None:
        options.model.max_iter = args.max_iter
    if args.bias:
        options.rule.bias_table = sorted(args.bias)
        if stage != "rule":
            print("note: --bias only affects the rule stage; ignored", file=sys.stderr)
    elif stage == "rule" and not _rule_active(options.rule) and not sraf_on:
        print("note: the rule stage has no active rule (bias, serif, notch, hammerhead or contact bias), so the mask "
              "comes back unchanged; pass --bias SPACE:NM or set rule options in --config", file=sys.stderr)
    if args.verbose:
        options.progress = _progress
    return options


def main(argv: Sequence[str] | None = None) -> int:
    ap = _parser()
    args = ap.parse_args(argv)
    if args.print_defaults:
        print(default_opc_config_text(), end="")
        return 0
    try:
        layout = load(args)
        options = _options(args)
    except Usage as exc:
        print(exc, file=sys.stderr)
        return 2

    model = _model(layout)
    started = time.perf_counter()
    try:
        result = correct_opc(layout.target, model, options)
    except Exception as exc:                                      # noqa: BLE001 - a bad layout must not traceback
        print(f"OPC failed: {exc}", file=sys.stderr)
        return 2
    seconds = time.perf_counter() - started

    # The kernel only changes the datatype of a bar; anything else the user asked for is a relabel of the finished
    # rectangles, done here so the command line keeps its promise.
    assists = list(result.srafs)
    if args.sraf_layer is not None:
        assists = [replace(p, layer=args.sraf_layer[0], datatype=args.sraf_layer[1]) for p in assists]

    out_path = Path(args.out) if args.out else derive_output(args, "_opc")
    try:
        write_polygons(out_path, list(result.polygons) + assists)
    except OSError as exc:
        print(f"{out_path}: {exc}", file=sys.stderr)
        return 2

    prints, saturated = _verdict(model, layout.target, result, options)
    run = _Run(args, layout, result, out_path, seconds, assists, options, prints, saturated)
    if args.report:
        report = jsonable(_report(run))
        try:
            Path(args.report).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"{args.report}: {exc}", file=sys.stderr)
            return 2

    if not args.quiet:
        _print_summary(run)
    if not run.prints or run.saturated:
        if not run.prints:
            print(f"warning: nothing prints at this node: the corrected mask produces no printed contour "
                  f"(EPE saturated at {options.model.search:g} nm); {out_path} was still written for inspection",
                  file=sys.stderr)
        else:
            print(f"warning: EPE is saturated on every target edge at {options.model.search:g} nm: the print is "
                  f"merged and its edges are not resolved; {out_path} was still written for inspection",
                  file=sys.stderr)
        return 3
    return 0
