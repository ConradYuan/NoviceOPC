"""``noviceopc simulate``: print a layout and write what the scanner would actually print.

No OPC here -- the mask is taken as drawn. The output is the resist contour as a layout (diff-able against the target in
any layout tool) plus a report of the placement error. With ``--target`` the error is measured against another layout,
which is how a corrected mask is checked: print it, then ask how far it lands from the original drawing."""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from ..kernel.opc.common import FragmentOptions, measure_epe
from ..kernel.opc.fragments import fragment_polygons
from ..kernel.resist import extract_contours
from ..preview import TIERS, engine_for
from ..process.layout_io import write_polygons
from .common import (
    Layout,
    Usage,
    add_assist,
    add_inputs,
    add_process,
    derive_output,
    jsonable,
    load,
    parse_layer,
    read_selected,
    source_text,
)

SEARCH_NM = 150.0                  # how far along the normal an edge is looked for (the preview's default)


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="noviceopc simulate",
        description="Simulate the aerial image and the resist print of a layout, as drawn.",
        epilog="examples:\n"
               "  noviceopc simulate layout.gds --node node_45 --out-print printed.gds\n"
               "  noviceopc simulate layout.gds --node node_45 --layer 1:0 --quality draft\n"
               "  noviceopc simulate fixed.gds --node node_45 --target layout.gds   # check a correction\n"
               "  noviceopc simulate --case line_end --report report.json",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    add_inputs(ap)
    add_process(ap)
    add_assist(ap)
    ap.add_argument("--target", metavar="PATH",
                    help="measure the placement error against this layout instead of against the printed mask; "
                         "pass the drawing a corrected mask is supposed to reproduce")
    ap.add_argument("--target-layer", metavar="L[:D]", type=parse_layer, action="append",
                    help="layer of the --target file (repeatable); defaults to the input's own layers, which is why it "
                         "is only needed when the target does not carry them")
    ap.add_argument("--quality", choices=tuple(TIERS), default="high",
                    help="preview quality tier: draft is fast and rough, high is slow and padded (default: high)")
    ap.add_argument("--out-print", metavar="PATH",
                    help="write the printed contour here (default: <input>_print.gds)")
    ap.add_argument("--report", metavar="PATH", help="write a JSON report here")
    ap.add_argument("-q", "--quiet", action="store_true", help="print nothing on success")
    return ap


def _epe_stats(epe: np.ndarray) -> dict[str, float | int]:
    values = np.asarray(epe, dtype=float)
    if not values.size:
        return {"rms": 0.0, "max": 0.0, "mean": 0.0, "n": 0}
    return {"rms": float(np.sqrt(np.mean(values ** 2))), "max": float(np.max(np.abs(values))),
            "mean": float(np.mean(values)), "n": int(values.size)}


def _print_summary(layout: Layout, quality: str, contours, frame, epe, out_path: Path, seconds: float) -> None:
    recipe, optics = layout.recipe, layout.recipe.optics
    where = f"{', '.join(layout.labels)}, " if layout.labels else ""
    outside = f", {len(layout.assists)} assist" if layout.assists else ""
    stats = _epe_stats(epe)
    print(f"input     {layout.source}  ({where}{len(layout.target)} polygon(s){outside})")
    print(f"process   {optics.wavelength:g} nm, NA {optics.na:g}"
          f"{f', n {optics.n_image:g}' if optics.n_image != 1.0 else ''}, {source_text(optics.source)}"
          f"{f', node {layout.node_key}' if layout.node_key else ''}")
    print(f"sampling  {recipe.pixel:g} nm pixel, {frame.grid.nx}x{frame.grid.ny} grid, tone {recipe.tone}, "
          f"quality {quality}")
    print(f"anchor    {recipe.anchor_cd:g} nm {recipe.anchor_shape} -> threshold {frame.level:.4f}")
    print(f"print     {len(contours)} polygon(s), {seconds:.1f} s"
          f"{'' if contours else '  (nothing prints at this node)'}")
    print(f"EPE       rms {stats['rms']:.2f} nm, max {stats['max']:.2f} nm, mean {stats['mean']:+.2f} nm "
          f"over {stats['n']} fragment(s)")
    print(f"wrote     {out_path}")


def _epe_against(target: list, frame, engine) -> np.ndarray:
    """Placement error of the print against `target`, sampled on the target's fragments.

    This is the measurement `opc` reports as epe_after, so a corrected mask checked this way and the number `opc`
    printed should agree to within the grid."""
    frags = fragment_polygons(target, FragmentOptions())
    return measure_epe(frame.field, frame.level, frame.grid, frags.midpoints(), frags.normals(),
                       engine.pm.inside_feature, SEARCH_NM)


def main(argv: Sequence[str] | None = None) -> int:
    ap = _parser()
    args = ap.parse_args(argv)
    if args.target_layer and not args.target:
        print("--target-layer picks a layer of --target; give --target PATH too", file=sys.stderr)
        return 2
    try:
        layout = load(args)
        compare_to = None
        if args.target:
            wanted = args.target_layer or (list(layout.keys) or None)
            compare_to = read_selected(args.target, wanted, flag="--target-layer")[0]
    except Usage as exc:
        print(exc, file=sys.stderr)
        return 2

    engine = engine_for(layout.target, layout.recipe, TIERS[args.quality], assists=layout.assists)
    started = time.perf_counter()
    try:
        frame = engine.render()
        epe = _epe_against(compare_to, frame, engine) if compare_to is not None else frame.epe
    except Exception as exc:                                     # noqa: BLE001 - a bad layout must not traceback
        print(f"simulation failed: {exc}", file=sys.stderr)
        return 2
    seconds = time.perf_counter() - started

    # On a clear-field mask the printed features are the unexposed (dark) regions; on a dark-field mask they are the
    # bright ones. This is the same choice the canvas makes when it draws the contour.
    region = "dark" if layout.recipe.tone == "clear_field" else "bright"
    contours = extract_contours(frame.field, frame.grid, frame.level, region)

    out_path = Path(args.out_print) if args.out_print else derive_output(args, "_print")
    try:
        write_polygons(out_path, contours)
    except OSError as exc:
        print(f"{out_path}: {exc}", file=sys.stderr)
        return 2
    # GDSII writers fracture a boundary above 199 vertices, and a stair-stepped contour is long. Say so rather than
    # leave the user wondering why the file has more polygons than the report.
    over = sum(1 for p in contours if len(p.outer) > 199)
    if over and not args.quiet:
        print(f"note: {over} contour(s) exceed 199 vertices; GDSII writers split them into several boundaries",
              file=sys.stderr)

    stats = _epe_stats(epe)
    if args.report:
        recipe, model = layout.recipe, layout.recipe.model_for(layout.target + list(layout.assists))
        report = {
            "input": {"source": layout.source, "case": layout.case, "layers": layout.labels,
                      "polygons": len(layout.target),
                      "assist_layers": [f"layer {k[0]}:{k[1]}" for k in layout.assist_keys],
                      "assists": len(layout.assists)},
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
                "threshold": frame.level,
                "grid": [frame.grid.nx, frame.grid.ny],
                "quality": args.quality,
            },
            "measurement": {
                "against": str(Path(args.target)) if compare_to is not None else "the printed mask",
                "fragments": int(np.size(epe)),
            },
            "print": {
                "polygons": len(contours),
                "area_nm2": float(sum(p.to_shapely().area for p in contours)),
                "seconds": seconds,
                "epe_nm": stats,
            },
            "output": str(out_path),
        }
        try:
            Path(args.report).write_text(json.dumps(jsonable(report), indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            print(f"{args.report}: {exc}", file=sys.stderr)
            return 2

    if not args.quiet:
        _print_summary(layout, args.quality, contours, frame, epe, out_path, seconds)
    return 0
