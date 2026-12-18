"""What every layout command needs: the input layout, the layer choice, the recipe and the output path.

``opc`` and ``simulate`` differ in what they compute, not in where the layout comes from. Keeping the reading side
here makes their command lines behave the same, and keeps the two rules that stop a wrong invocation from working on
the wrong geometry in one place: a file with several layers needs ``--layer``, and a file always needs ``--node``."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..kernel.geometry import Polygon
from ..kernel.optics import Source
from ..process import CASES, NODES, Recipe, case_by_key, node_by_key
from ..process.layout_io import Layer, layers_of, read_polygons
from ..process.source import KINDS, parse_spec
from ..process.source import source_text as describe_source
from ..process.source_io import read_source_map


class Usage(Exception):
    """A problem with the request: reported as a message and exit code 2, never as a traceback."""


@dataclass(frozen=True)
class Layout:
    """A layout, and the process that prints it."""

    target: list[Polygon]
    recipe: Recipe
    labels: list[str]              # 'layer 1:0' per selected layer; empty for a teaching case
    source: str                    # 'clean.gds' or 'case isolated_line'
    case: str | None
    node_key: str | None
    keys: tuple[Layer, ...] = ()       # (layer, datatype) that were selected; empty for a case
    assists: list[Polygon] = field(default_factory=list)     # SRAFs read from --assist-layer
    assist_keys: tuple[Layer, ...] = ()


def parse_layer(text: str) -> Layer:
    try:
        layer, _, datatype = text.partition(":")
        return int(layer), int(datatype or 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"bad layer {text!r}; expected L or L:D, e.g. 1:0") from exc


def source_text(source: Source) -> str:
    """One-line description of the illumination, including the extended source kinds of `process.source`."""
    return describe_source(source)


def jsonable(value: object) -> object:
    """JSON-safe copy of a report value: numpy scalars become plain numbers, ints and bools stay as they are."""
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if isinstance(value, (str, bool, int, float)):
        return value
    item = getattr(value, "item", None)                  # numpy scalars: np.int64, np.bool_, np.float32
    if callable(item):
        return jsonable(item())
    return value


def add_inputs(ap: argparse.ArgumentParser) -> None:
    """The layout to work on: a file, or one of the bundled teaching cases."""
    ap.add_argument("input", nargs="?", help="GDSII / OASIS layout")
    ap.add_argument("--case", metavar="KEY",
                    help="use a bundled teaching case instead of a file; " + ", ".join(c.key for c in CASES))


def add_assist(ap: argparse.ArgumentParser) -> None:
    """The layers that hold assist features (SRAFs): part of the mask, never part of the target."""
    ap.add_argument("--assist-layer", metavar="L[:D]", type=parse_layer, action="append",
                    help="layer (and datatype) holding assist features, drawn into the same mask but never treated "
                         "as target geometry; repeatable")


def add_process(ap: argparse.ArgumentParser) -> None:
    """How the layout is printed: the scanner, the layers, the mask tone."""
    ap.add_argument("--node", metavar="KEY",
                    help="process node (scanner); required for a file, defaulted from the case otherwise; "
                         + ", ".join(n.key for n in NODES))
    ap.add_argument("--layer", metavar="L[:D]", type=parse_layer, action="append",
                    help="layer (and datatype) to work on; repeatable, required when the file has several layers")
    ap.add_argument("--tone", choices=("clear_field", "dark_field"),
                    help="mask tone; default is the case's, or clear_field for a file")
    ap.add_argument("--anchor-shape", choices=("line", "hole"),
                    help="the feature the resist threshold is anchored on; default as for --tone")
    ap.add_argument("--source", metavar="SPEC",
                    help="override the illumination: KIND[:key=value,...], e.g. "
                         "quasar:sigma_in=0.6,sigma_out=0.9,opening=30,rotate=45. Kinds: " + ", ".join(KINDS))
    ap.add_argument("--source-file", metavar="PATH",
                    help="override the illumination with a source map file (.src, .csv, .txt, .json); "
                         "mutually exclusive with --source")


def load(args: argparse.Namespace) -> Layout:
    """Resolve the command line into a target, a recipe and the labels for the report."""
    if bool(args.input) == bool(args.case):
        raise Usage("give either a layout file or --case KEY, not both" if args.input else
                    "nothing to work on: pass a layout file or --case KEY")
    if args.layer and args.case:
        raise Usage("--layer picks a layer of a layout file; a teaching case has only one")

    node = None
    if args.node:
        try:
            node = node_by_key(args.node)
        except KeyError as exc:
            raise Usage(str(exc.args[0])) from exc

    if args.case:
        if getattr(args, "assist_layer", None):
            raise Usage("--assist-layer picks layers of a layout file; a teaching case has only one")
        try:
            case = case_by_key(args.case)
        except KeyError as exc:
            raise Usage(str(exc.args[0])) from exc
        target = list(case.target())
        labels: list[str] = []
        source = f"case {case.key}"
        base = case.recipe
        recipe = Recipe(node.optics if node else base.optics, node.pixel if node else base.pixel,
                        node.margin if node else base.margin, args.tone or base.tone,
                        node.anchor_cd if node else base.anchor_cd, args.anchor_shape or base.anchor_shape)
        return _with_source(Layout(target, recipe, labels, source, case.key, node.key if node else None),
                            getattr(args, "source", None), getattr(args, "source_file", None))

    path = Path(args.input)
    if node is None:
        raise Usage(f"--node KEY is required for {path}; have {', '.join(n.key for n in NODES)}")
    selected, assists, chosen, assist_keys = read_layout(path, args.layer, getattr(args, "assist_layer", None))
    recipe = Recipe(node.optics, node.pixel, node.margin, args.tone or "clear_field", node.anchor_cd,
                    args.anchor_shape or "line")
    return _with_source(Layout(selected, recipe, [f"layer {k[0]}:{k[1]}" for k in chosen], str(path), None,
                               node.key, tuple(chosen), assists, tuple(assist_keys)),
                        getattr(args, "source", None), getattr(args, "source_file", None))


def _with_source(layout: Layout, spec: str | None, source_file: str | None = None) -> Layout:
    """Apply `--source` or `--source-file` to a resolved layout: one parse, after case/node defaults are in place."""
    if spec and source_file:
        raise Usage("--source and --source-file are mutually exclusive")
    if source_file:
        try:
            source = read_source_map(source_file)
        except (OSError, ValueError) as exc:
            raise Usage(f"--source-file: {exc}") from exc
    elif spec:
        try:
            source = parse_spec(spec)
        except ValueError as exc:
            raise Usage(f"--source: {exc}") from exc
    else:
        return layout
    recipe = replace(layout.recipe, optics=replace(layout.recipe.optics, source=source))
    return replace(layout, recipe=recipe)


def read_layout(path: str | Path, wanted: list[Layer] | None = None,
                assists: list[Layer] | None = None) -> tuple[list[Polygon], list[Polygon], list[Layer], list[Layer]]:
    """Read a layout and split it into target and assist geometry.

    The assist layers are taken out first; what is left is the candidate target. Choosing among *those* still follows
    the rule the rest of the tool follows: one layer is taken, several need ``--layer``. A layer cannot be both."""
    p = Path(path)
    try:
        polys = read_polygons(p, merge=False)
    except Exception as exc:                                       # noqa: BLE001 - a bad file is not a crash
        raise Usage(f"{p}: {exc}") from exc
    if not polys:
        raise Usage(f"{p}: no polygons")
    grouped = layers_of(polys)
    assist_keys = list(assists or ())
    missing = [k for k in assist_keys if k not in grouped]
    if missing:
        have = ", ".join(f"{k[0]}:{k[1]}" for k in sorted(grouped))
        raise Usage(f"{p}: no layer {', '.join(f'{k[0]}:{k[1]}' for k in missing)}; have {have}")
    both = sorted(set(wanted or ()) & set(assist_keys))
    if both:
        raise Usage(f"{p}: layer {both[0][0]}:{both[0][1]} cannot be both --layer and --assist-layer")
    remaining = [k for k in sorted(grouped) if k not in assist_keys]
    if not remaining:
        raise Usage(f"{p}: --assist-layer took every layer; nothing is left to print")
    chosen = _layers_to_use(p, [q for k in remaining for q in grouped[k]], wanted, "--layer")
    assists_polys = [q for k in assist_keys for q in grouped[k]]
    return [q for k in chosen for q in grouped[k]], assists_polys, chosen, assist_keys


def read_selected(path: str | Path, wanted: list[Layer] | None = None,
                  flag: str = "--layer") -> tuple[list[Polygon], list[Layer]]:
    """Read a layout and keep `wanted` layers, or the only one it has. Never a guess among several.

    `flag` is the option the error message names, so a reader asking for a second file can be told about
    ``--target-layer`` rather than about ``--layer``, which belongs to the input."""
    p = Path(path)
    try:
        polys = read_polygons(p, merge=False)
    except Exception as exc:                                       # noqa: BLE001 - a bad file is not a crash
        raise Usage(f"{p}: {exc}") from exc
    if not polys:
        raise Usage(f"{p}: no polygons")
    chosen = _layers_to_use(p, polys, wanted, flag)
    grouped = layers_of(polys)
    return [q for k in chosen for q in grouped[k]], chosen


def _layers_to_use(path: Path, target: list[Polygon], wanted: list[Layer] | None,
                   flag: str = "--layer") -> list[Layer]:
    """The layers to work on: the ones asked for, or the only one the file has -- never a guess among several."""
    grouped = layers_of(target)
    if wanted:
        missing = [k for k in wanted if k not in grouped]
        if missing:
            have = ", ".join(f"{k[0]}:{k[1]}" for k in sorted(grouped))
            raise Usage(f"{path}: no layer {', '.join(f'{k[0]}:{k[1]}' for k in missing)}; have {have}")
        return list(wanted)
    if len(grouped) == 1:
        return list(grouped)
    have = ", ".join(f"{k[0]}:{k[1]} ({len(v)} polygon(s))" for k, v in sorted(grouped.items()))
    raise Usage(f"{path}: {len(grouped)} layers ({have}); pass {flag} L[:D] to choose which to work on")


def derive_output(args: argparse.Namespace, tag: str) -> Path:
    """``layout.gds`` -> ``layout<tag>.gds``; a case -> ``<case><tag>.gds`` in the working directory."""
    if args.input:
        p = Path(args.input)
        return p.with_name(p.stem + tag + (p.suffix or ".gds"))
    return Path(f"{args.case}{tag}.gds")
