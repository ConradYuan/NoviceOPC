"""Command line entry point: ``noviceopc <command> ...``."""
from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from . import __version__

COMMANDS = {
    "gui": "start the graphical editor",
    "simulate": "simulate the aerial image and resist print of a layout",
    "opc": "run OPC on a layout and write the corrected mask",
    "demo": "run the bundled teaching cases",
    "selftest": "run the physics self-checks",
    "bench": "time the drag-edge preview frames",
}


def main(argv: Optional[List[str]] = None) -> int:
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
    if extra and args.command not in ("bench", "demo", "gui"):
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
    print(f"noviceopc {args.command}: not implemented yet", file=sys.stderr)
    return 2
