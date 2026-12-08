"""``noviceopc nodes``: the process-node presets, headless."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from ..process import NODES, node_by_key, resist_threshold

COLUMNS = (("key", 10, "<"), ("node", 45, "<"), ("lambda", 7, ">"), ("NA", 5, ">"), ("n", 5, ">"),
           ("source", 24, "<"), ("pixel", 6, ">"), ("pitch", 7, ">"))


def _row(node) -> tuple[str, ...]:
    s = node.optics.source
    sigma = f"sigma {s.sigma:g}" if s.kind == "conventional" else f"sigma {s.sigma_in:g}-{s.sigma_out:g}"
    return (node.key, node.title["en"], f"{node.optics.wavelength:.1f}", f"{node.optics.na:.2f}",
            f"{node.optics.n_image:.2f}", f"{s.kind} {sigma}", f"{node.pixel:g}", f"{node.optics.cutoff_pitch:.1f}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="noviceopc nodes", description="List the process-node presets.")
    parser.add_argument("key", nargs="?", help="print the summary and the anchored threshold of this node only")
    args = parser.parse_args(argv)

    if args.key is None:
        print(" ".join(f"{name:{align}{width}}" for name, width, align in COLUMNS))
        for node in NODES:
            print(" ".join(f"{v:{align}{width}}" for v, (_, width, align) in zip(_row(node), COLUMNS, strict=True)))
        return 0
    try:
        node = node_by_key(args.key)
    except KeyError as exc:
        print(exc.args[0], file=sys.stderr)
        return 2
    print(node.title["en"])
    print(node.summary["en"])
    print(f"anchored threshold: {resist_threshold(node.recipe_for().process_model()):.4f}")
    return 0
