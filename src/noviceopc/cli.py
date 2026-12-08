"""Command line entry point: ``noviceopc <command> ...``."""
from __future__ import annotations

import argparse
import sys

from . import __version__

COMMANDS = {
    "gui": "start the graphical editor",
    "simulate": "simulate the aerial image and resist print of a layout",
    "opc": "run OPC on a layout and write the corrected mask",
    "demo": "run the bundled teaching cases",
    "nodes": "list the process-node presets",
    "selftest": "run the physics self-checks",
    "bench": "time the drag-edge preview frames",
}


def _nodes(extra: list[str]) -> int:
    """`noviceopc nodes [key]`: the preset table, or one preset in full."""
    parser = argparse.ArgumentParser(prog="noviceopc nodes", description=__doc__)
    parser.add_argument("key", nargs="?", help="print the summary and the anchored threshold of this node only")
    args = parser.parse_args(extra)
    from .anchor import anchored_threshold
    from .nodes import NODES, cached_process_model, node_by_key

    if args.key is None:
        cols = (("key", 10, "<"), ("node", 45, "<"), ("lambda", 7, ">"), ("NA", 5, ">"), ("n", 5, ">"),
                ("source", 24, "<"), ("pixel", 6, ">"), ("pitch", 7, ">"))
        print(" ".join(f"{name:{a}{w}}" for name, w, a in cols))
        for n in NODES:
            s = n.source
            sigma = f"sigma {s.sigma:g}" if s.kind == "conventional" else f"sigma {s.sigma_in:g}-{s.sigma_out:g}"
            row = (n.key, n.title["en"], f"{n.wavelength:.1f}", f"{n.na:.2f}", f"{n.n_image:.2f}",
                   f"{s.kind} {sigma}", f"{n.pixel:g}", f"{n.cutoff_pitch:.1f}")
            print(" ".join(f"{v:{a}{w}}" for v, (_, w, a) in zip(row, cols, strict=True)))
        return 0
    try:
        node = node_by_key(args.key)
    except KeyError as exc:
        print(exc.args[0], file=sys.stderr)
        return 2
    print(node.title["en"])
    print(node.summary["en"])
    print(f"anchored threshold: {anchored_threshold(cached_process_model(node)):.4f}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="noviceopc", description="Interactive photolithography OPC simulator.")
    parser.add_argument("--version", action="version", version=f"noviceopc {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    for name, help_text in COMMANDS.items():
        # no add_help: -h after the command belongs to the subcommand's own parser, which is forwarded the leftovers
        sub.add_parser(name, help=help_text, add_help=False)

    # Each subcommand parses its own options, so the leftovers are forwarded to it.
    args, extra = parser.parse_known_args(argv)
    if args.command is None:
        parser.print_help()
        return 2
    if extra and args.command not in ("bench", "demo", "gui", "nodes"):
        parser.error(f"unrecognized arguments: {' '.join(extra)}")
    if args.command == "selftest":
        from .selftest import main as selftest_main
        return selftest_main()
    if args.command == "bench":
        from .bench import main as bench_main
        return bench_main(extra)
    if args.command == "demo":
        from .demo import main as demo_main
        return demo_main(extra)
    if args.command == "gui":
        from .gui import main as gui_main
        return gui_main(extra)
    if args.command == "nodes":
        return _nodes(extra)
    print(f"noviceopc {args.command}: not implemented yet", file=sys.stderr)
    return 2
