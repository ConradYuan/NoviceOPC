"""``noviceopc pw``: the process window of one feature, headless.

The scan itself lives in ``preview.window`` (the GUI tab calls the same function); this module is the table, the JSON
and the command line around it. Nothing here imports Qt."""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from ..preview import DEFAULT_DEFOCUS, DEFAULT_DOSES, TIERS, Probe, Scan, mef, scan
from .common import Usage, add_assist, add_inputs, add_process, jsonable, load, source_text


def _floats(text: str) -> tuple[float, ...]:
    try:
        values = tuple(sorted({float(part) for part in text.replace(",", " ").split()}))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"bad list {text!r}; expected comma-separated numbers, e.g. 0.96,1.0,1.04") \
            from exc
    if not values:
        raise argparse.ArgumentTypeError("empty list")
    return values


def _point(text: str) -> Probe:
    try:
        x, _, y = text.partition(",")
        return Probe(float(x), float(y))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"bad probe {text!r}; expected X,Y in nm, e.g. 0,0") from exc


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="noviceopc pw",
        description="Scan dose and defocus, and report the process window of one feature.",
        epilog="examples:\n"
               "  noviceopc pw --case dense_lines\n"
               "  noviceopc pw layout.gds --node node_45 --layer 1:0 --probe 0,-300\n"
               "  noviceopc pw --case contact --dose=0.96,1.0,1.04 --defocus=-40,0,40 --report pw.json",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    add_inputs(ap)
    add_process(ap)
    add_assist(ap)
    ap.add_argument("--probe", metavar="X,Y", type=_point,
                    help="where to measure the CD, inside the feature that should print (default: layout centre)")
    ap.add_argument("--tol", metavar="PCT", type=float, default=10.0,
                    help="CD tolerance as a percent of the printed CD at nominal dose and focus (default: 10)")
    ap.add_argument("--dose", metavar="LIST", type=_floats, default=DEFAULT_DOSES,
                    help="relative doses to scan (default: " + ",".join(f"{d:g}" for d in DEFAULT_DOSES) + ")")
    ap.add_argument("--defocus", metavar="LIST", type=_floats, default=DEFAULT_DEFOCUS,
                    help="defocus values in nm; write --defocus=-40,0,40 (the = is needed when the list starts "
                         "with a minus); default: " + ",".join(f"{z:g}" for z in DEFAULT_DEFOCUS))
    ap.add_argument("--quality", choices=tuple(TIERS), default="standard",
                    help="preview quality tier (default: standard)")
    ap.add_argument("--no-mef", action="store_true", help="skip the mask error enhancement factor (two extra renders)")
    ap.add_argument("--report", metavar="PATH", help="write a JSON report here")
    ap.add_argument("-q", "--quiet", action="store_true", help="print nothing on success")
    return ap


def _cell(cd: float | None) -> str:
    return f"{'-':>7}" if cd is None else f"{cd:7.2f}"


def _table(scan_result: Scan) -> list[str]:
    """Bossung table: printed CD in nm, one row per relative dose, one column per defocus."""
    bossung = scan_result.bossung()
    lines = ["printed CD (nm); a dash means nothing measurable printed there",
             f"{'dose':>7}" + "".join(f"{z:+7.0f}" for z in scan_result.defocuses)]
    for dose in scan_result.doses:
        values = dict(bossung[dose])
        lines.append(f"{dose:7.2f}" + "".join(_cell(values.get(z)) for z in scan_result.defocuses))
    return lines


def _summary(layout, scan_result: Scan, mef_value: float | None, delta: float | None, seconds: float) -> list[str]:
    optics = layout.recipe.optics
    window = scan_result.window()
    where = f"{', '.join(layout.labels)}, " if layout.labels else ""
    outside = f", {len(layout.assists)} assist" if layout.assists else ""
    drawn = "—" if scan_result.drawn_cd_nm is None else f"{scan_result.drawn_cd_nm:.2f} nm"
    el = "—" if window.el_pct is None else f"{'≥' if window.el_clipped else ''}{window.el_pct:.1f} %"
    dof = "—" if window.dof_nm is None else f"{'≥' if window.focus_clipped else ''}{window.dof_nm:.0f} nm"
    lines = [
        f"input     {layout.source}  ({where}{len(layout.target)} polygon(s){outside})",
        f"process   {optics.wavelength:g} nm, NA {optics.na:g}, {source_text(optics.source)}"
        f"{f', node {layout.node_key}' if layout.node_key else ''}",
        f"probe     ({scan_result.probe.x:g}, {scan_result.probe.y:g}) nm   drawn CD {drawn}   "
        f"printed CD {scan_result.spec.cd_nominal:.2f} nm at nominal",
        f"spec      {scan_result.spec.cd_nominal:.2f} ± {scan_result.spec.tol_nm:.2f} nm",
    ]
    if mef_value is None:
        lines.append("MEEF      —")
    else:
        lines.append(f"MEEF      {mef_value:.2f}  (±{delta:g} nm drawn bias)")
    if window.dof_nm is None:
        lines.append("window    nothing stayed inside the spec on this grid")
    else:
        blocks = f" in {len(window.blocks)} blocks" if len(window.blocks) > 1 else ""
        lines.append(f"window    DOF {dof}, EL {el}, area {window.area_pct_nm:.0f} %·nm, "
                     f"best focus {window.best_focus_nm:+g} nm{blocks}, {seconds:.1f} s")
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    ap = _parser()
    args = ap.parse_args(argv)
    try:
        layout = load(args)
    except Usage as exc:
        print(exc, file=sys.stderr)
        return 2

    started = time.perf_counter()
    try:
        result = scan(layout.recipe, layout.target, doses=args.dose, defocuses=args.defocus, probe=args.probe,
                  assists=layout.assists,
                      quality=TIERS[args.quality], tol_pct=args.tol)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    seconds = time.perf_counter() - started

    delta = 0.05 * result.drawn_cd_nm if result.drawn_cd_nm else None
    mef_value = None if args.no_mef else mef(layout.recipe, layout.target, probe=result.probe,
                                            assists=layout.assists,
                                             quality=TIERS[args.quality], delta_nm=delta)

    window = result.window()
    if args.report:
        report = {
            "input": {"source": layout.source, "case": layout.case, "layers": layout.labels,
                      "polygons": len(layout.target),
                      "assist_layers": [f"layer {k[0]}:{k[1]}" for k in layout.assist_keys],
                      "assists": len(layout.assists)},
            "process": {
                "node": layout.node_key,
                "wavelength_nm": layout.recipe.optics.wavelength,
                "na": layout.recipe.optics.na,
                "source": source_text(layout.recipe.optics.source),
                "tone": layout.recipe.tone,
                "threshold": layout.recipe.threshold(),
                "quality": args.quality,
            },
            "probe": {"x_nm": result.probe.x, "y_nm": result.probe.y},
            "cd": {"drawn_nm": result.drawn_cd_nm, "nominal_nm": result.spec.cd_nominal,
                   "tol_nm": result.spec.tol_nm},
            "mef": {"value": mef_value, "delta_nm": delta},
            "doses": list(result.doses),
            "defocus_nm": list(result.defocuses),
            "points": [{"dose": p.dose, "defocus_nm": p.defocus_nm, "cd_nm": p.cd_nm} for p in result.points],
            "window": {
                "dof_nm": window.dof_nm, "el_pct": window.el_pct, "area_pct_nm": window.area_pct_nm,
                "best_focus_nm": window.best_focus_nm, "el_clipped": window.el_clipped,
                "focus_clipped": window.focus_clipped,
                "rows": [{"defocus_nm": r.defocus_nm, "dose_lo": r.dose_lo, "dose_hi": r.dose_hi,
                          "clipped": r.clipped} for r in window.rows],
                "blocks": [{"defocus_nm": [r.defocus_nm for r in block],
                            "dof_nm": (block[-1].defocus_nm - block[0].defocus_nm) if len(block) > 1 else 0.0,
                            "el_pct": 100.0 * max(r.width for r in block)} for block in window.blocks],
            },
            "seconds": seconds,
        }
        try:
            Path(args.report).write_text(json.dumps(jsonable(report), indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"{args.report}: {exc}", file=sys.stderr)
            return 2

    if not args.quiet:
        for line in _summary(layout, result, mef_value, delta, seconds):
            print(line)
        print()
        for line in _table(result):
            print(line)
    return 0
