"""``noviceopc opc``: correct a layout file and write the corrected mask.

The physics is the vendored engine (:func:`noviceopc.kernel.opc.engine.correct`); this module is only the command line
around it -- where the layout comes from, which recipe prints it, which layers are corrected, and where the mask and the
report go. Nothing here imports Qt, so it runs over ssh and in CI.

Two deliberate refusals: a layout file with several layers needs ``--layer`` (guessing the busiest layer is how you
silently correct the wrong geometry), and a layout file without ``--node`` is an error (a layout does not carry the
scanner it will be exposed on)."""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from ..kernel.geometry import Polygon
from ..kernel.opc.common import OPCOptions, ProcessModel
from ..kernel.opc.engine import correct
from ..kernel.optics import Source
from ..process import CASES, NODES, Recipe, case_by_key, node_by_key
from ..process.layout_io import Layer, layers_of, read_polygons, write_polygons

STAGES = ("rule", "model", "inverse")


class _Usage(Exception):
    """A problem with the request, reported as a message and exit code 2 rather than a traceback."""


@dataclass(frozen=True)
class _Input:
    """What to correct, and the process that prints it."""

    target: list[Polygon]
    recipe: Recipe
    labels: list[str]              # 'layer 1:0' per corrected layer; empty for a case
    source: str                    # 'clean.gds' or 'case isolated_line'
    case: str | None
    node_key: str | None


def _layer(text: str) -> Layer:
    try:
        layer, _, datatype = text.partition(":")
        return int(layer), int(datatype or 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"bad layer {text!r}; expected L or L:D, e.g. 1:0") from exc


def _bias(text: str) -> tuple[float, float]:
    space, _, value = text.partition(":")
    try:
        return float(space), float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"bad bias {text!r}; expected SPACE:NM, e.g. 200:8") from exc


def _source_text(source: Source) -> str:
    if source.kind == "conventional":
        return f"conventional sigma {source.sigma:g}"
    return f"{source.kind} sigma {source.sigma_in:g}-{source.sigma_out:g}"


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="noviceopc opc",
        description="Run OPC on a layout and write the corrected mask.",
        epilog="examples:\n"
               "  noviceopc opc layout.gds --node node_45 --out fixed.gds\n"
               "  noviceopc opc layout.gds --node node_45 --layer 1:0 --stage rule --sraf\n"
               "  noviceopc opc --case dense_lines --report report.json",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", nargs="?", help="GDSII / OASIS layout to correct")
    ap.add_argument("--case", metavar="KEY",
                    help="correct a bundled teaching case instead of a file; " + ", ".join(c.key for c in CASES))
    ap.add_argument("--node", metavar="KEY",
                    help="process node (scanner) to print with; required for a file, defaulted from the case "
                         "otherwise; " + ", ".join(n.key for n in NODES))
    ap.add_argument("--layer", metavar="L[:D]", type=_layer, action="append",
                    help="layer (and datatype) to correct; repeatable, required when the file has several layers")
    ap.add_argument("--tone", choices=("clear_field", "dark_field"),
                    help="mask tone; default is the case's, or clear_field for a file")
    ap.add_argument("--anchor-shape", choices=("line", "hole"),
                    help="the feature the resist threshold is anchored on; default as for --tone")
    ap.add_argument("--stage", choices=STAGES, default="model", help="OPC engine to run (default: model)")
    ap.add_argument("--bias", metavar="SPACE:NM", type=_bias, action="append",
                    help="rule stage: bias (nm) applied where the free space in front of an edge is SPACE nm; "
                         "repeatable, interpolated between the points")
    ap.add_argument("--sraf", action="store_true", help="place assist features before the main stage and keep them")
    ap.add_argument("--max-iter", type=int, metavar="N", help="iteration cap for the model stage (default: 20)")
    ap.add_argument("--out", metavar="PATH", help="write the corrected mask here (default: <input>_opc.gds)")
    ap.add_argument("--report", metavar="PATH", help="write a JSON report here")
    ap.add_argument("-q", "--quiet", action="store_true", help="print nothing on success")
    ap.add_argument("-v", "--verbose", action="store_true", help="print one line per OPC iteration")
    return ap


def _resolve(args: argparse.Namespace) -> _Input:
    """Turn the command line into a target, a recipe and the labels for the report."""
    if bool(args.input) == bool(args.case):
        raise _Usage("give either a layout file or --case KEY, not both" if args.input else
                     "nothing to correct: pass a layout file or --case KEY")
    if args.layer and args.case:
        raise _Usage("--layer picks a layer of a layout file; a teaching case has only one")

    node = None
    if args.node:
        try:
            node = node_by_key(args.node)
        except KeyError as exc:
            raise _Usage(str(exc.args[0])) from exc

    if args.case:
        try:
            case = case_by_key(args.case)
        except KeyError as exc:
            raise _Usage(str(exc.args[0])) from exc
        target = list(case.target())
        tone = args.tone or case.recipe.tone
        anchor_shape = args.anchor_shape or case.recipe.anchor_shape
        anchor_cd = node.anchor_cd if node is not None else case.recipe.anchor_cd
        optics = node.optics if node is not None else case.recipe.optics
        pixel = node.pixel if node is not None else case.recipe.pixel
        margin = node.margin if node is not None else case.recipe.margin
        labels = []
        source = f"case {case.key}"
    else:
        path = Path(args.input)
        try:
            target = read_polygons(path, merge=False)
        except Exception as exc:                                  # noqa: BLE001 - a bad file is not a crash
            raise _Usage(f"{path}: {exc}") from exc
        if not target:
            raise _Usage(f"{path}: no polygons")
        if node is None:
            raise _Usage(f"--node KEY is required for {path}; have {', '.join(n.key for n in NODES)}")
        grouped = layers_of(target)
        if args.layer:
            missing = [k for k in args.layer if k not in grouped]
            if missing:
                have = ", ".join(f"{k[0]}:{k[1]}" for k in sorted(grouped))
                raise _Usage(f"{path}: no layer {', '.join(f'{k[0]}:{k[1]}' for k in missing)}; have {have}")
            chosen = list(args.layer)
        elif len(grouped) == 1:
            chosen = list(grouped)
        else:
            have = ", ".join(f"{k[0]}:{k[1]} ({len(v)} polygons)" for k, v in sorted(grouped.items()))
            raise _Usage(f"{path}: {len(grouped)} layers ({have}); pass --layer L[:D] to choose which to correct")
        target = [p for k in chosen for p in grouped[k]]
        labels = [f"layer {k[0]}:{k[1]}" for k in chosen]
        tone = args.tone or "clear_field"
        anchor_shape = args.anchor_shape or "line"
        anchor_cd = node.anchor_cd
        optics = node.optics
        pixel = node.pixel
        margin = node.margin
        source = str(path)

    recipe = Recipe(optics, pixel, margin, tone, anchor_cd, anchor_shape)
    return _Input(target, recipe, labels, source, args.case, node.key if node is not None else None)


def _plain(value: object) -> object:
    """JSON-safe copy of a report value: numpy scalars become plain numbers, ints stay ints."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, (str, bool, int, float)):
        return value
    item = getattr(value, "item", None)                  # numpy scalars: np.int64, np.bool_, np.float32
    if callable(item):
        return _plain(item())
    return value


def _report(inp: _Input, args: argparse.Namespace, result, out_path: Path, seconds: float) -> dict[str, object]:
    recipe, model = inp.recipe, inp.recipe.process_model()
    grid = model.grid_for(inp.target)
    return {
        "input": {"source": inp.source, "case": inp.case, "layers": inp.labels, "polygons": len(inp.target)},
        "process": {
            "node": inp.node_key,
            "wavelength_nm": recipe.optics.wavelength,
            "na": recipe.optics.na,
            "n_image": recipe.optics.n_image,
            "source": _source_text(recipe.optics.source),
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
            "sraf": bool(args.sraf),
            "iterations": len(result.log),
            "seconds": seconds,
            "polygons": len(result.polygons),
            "assists": len(result.srafs),
            "epe_before_nm": result.epe_before,
            "epe_after_nm": result.epe_after,
            "mrc": result.mrc,
            "log": result.log,
        },
        "output": str(out_path),
    }


def _print_summary(inp: _Input, args: argparse.Namespace, result, out_path: Path, seconds: float) -> None:
    recipe, model = inp.recipe, inp.recipe.process_model()
    grid = model.grid_for(inp.target)
    optics = recipe.optics
    before, after = result.epe_before, result.epe_after
    assists = f", {len(result.srafs)} assist" if result.srafs else ""
    where = f"{', '.join(inp.labels)}, " if inp.labels else ""
    print(f"input     {inp.source}  ({where}{len(inp.target)} polygon(s))")
    print(f"process   {optics.wavelength:g} nm, NA {optics.na:g}"
          f"{f', n {optics.n_image:g}' if optics.n_image != 1.0 else ''}, {_source_text(optics.source)}"
          f"{f', node {inp.node_key}' if inp.node_key else ''}")
    print(f"sampling  {recipe.pixel:g} nm pixel, {model.margin:g} nm margin, grid {grid.nx}x{grid.ny}, "
          f"tone {recipe.tone}")
    print(f"anchor    {recipe.anchor_cd:g} nm {recipe.anchor_shape} -> threshold {recipe.threshold():.4f}")
    print(f"opc       {result.stage_used}{' + sraf' if args.sraf else ''}, {len(result.log)} iteration(s), "
          f"{seconds:.1f} s -> {len(result.polygons)} polygon(s){assists}")
    print(f"EPE       rms {before['rms']:.2f} -> {after['rms']:.2f} nm, "
          f"max {before['max']:.2f} -> {after['max']:.2f} nm")
    mrc = result.mrc
    if mrc.get("ok", True):
        print("MRC       ok")
    else:
        print(f"MRC       width {mrc.get('width_violations_area', 0):.0f} nm^2, "
              f"space {mrc.get('space_violations_area', 0):.0f} nm^2 (violation)")
    print(f"wrote     {out_path}")


def _progress(stage: str, it: int, rms: float, mx: float) -> None:
    print(f"  [{stage} {it:2d}] rms {rms:7.2f} nm  max {mx:7.2f} nm", file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    ap = _parser()
    args = ap.parse_args(argv)
    try:
        inp = _resolve(args)
    except _Usage as exc:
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

    model: ProcessModel = inp.recipe.process_model()
    started = time.perf_counter()
    try:
        result = correct(inp.target, model, options)
    except Exception as exc:                                      # noqa: BLE001 - a bad layout must not traceback
        print(f"OPC failed: {exc}", file=sys.stderr)
        return 2
    seconds = time.perf_counter() - started

    out_path = _output_path(args, inp)
    try:
        write_polygons(out_path, result.mask)
    except OSError as exc:
        print(f"{out_path}: {exc}", file=sys.stderr)
        return 2

    if args.report:
        report = _plain(_report(inp, args, result, out_path, seconds))
        try:
            Path(args.report).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"{args.report}: {exc}", file=sys.stderr)
            return 2

    if not args.quiet:
        _print_summary(inp, args, result, out_path, seconds)
    return 0


def _output_path(args: argparse.Namespace, inp: _Input) -> Path:
    if args.out:
        return Path(args.out)
    if args.input:
        p = Path(args.input)
        return p.with_name(p.stem + "_opc" + (p.suffix or ".gds"))
    return Path(f"{args.case}_opc.gds")
