"""Command line entry point: ``noviceopc <command> ...``.

Every subcommand parses its own options, so the dispatcher only forwards the leftovers. Nothing is imported at module
level beyond argparse, which keeps ``import noviceopc`` free of Qt and of the numerical stack."""
from __future__ import annotations

import argparse

from .. import __version__

COMMANDS = {
    "gui": "start the graphical editor",
    "lesson": "list the learning library or walk a lesson headless",
    "simulate": "simulate the aerial image and resist print of a layout",
    "opc": "run OPC on a layout and write the corrected mask",
    "pw": "scan dose and defocus, and report the process window",
    "demo": "run the bundled teaching cases",
    "nodes": "list the process-node presets",
    "selftest": "run the physics self-checks",
    "bench": "time the drag-edge preview frames",
}
_FORWARDING = ("bench", "demo", "gui", "lesson", "nodes", "opc", "pw", "simulate")   # these parse the leftovers


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="noviceopc", description="Interactive photolithography OPC simulator.")
    parser.add_argument("--version", action="version", version=f"noviceopc {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")
    for name, help_text in COMMANDS.items():
        # no add_help: -h after the command belongs to the subcommand's own parser, which is forwarded the leftovers
        sub.add_parser(name, help=help_text, add_help=False)

    args, extra = parser.parse_known_args(argv)
    if args.command is None:
        parser.print_help()
        return 2
    if extra and args.command not in _FORWARDING:
        parser.error(f"unrecognized arguments: {' '.join(extra)}")

    if args.command == "gui":
        from ..gui import main as gui_main
        return gui_main(extra)
    if args.command == "demo":
        from .demo import main as demo_main
        return demo_main(extra)
    if args.command == "nodes":
        from .nodes import main as nodes_main
        return nodes_main(extra)
    if args.command == "lesson":
        from .lesson import main as lesson_main
        return lesson_main(extra)
    if args.command == "bench":
        from .bench import main as bench_main
        return bench_main(extra)
    if args.command == "opc":
        from .opc import main as opc_main
        return opc_main(extra)
    if args.command == "simulate":
        from .simulate import main as simulate_main
        return simulate_main(extra)
    if args.command == "pw":
        from .pw import main as pw_main
        return pw_main(extra)
    if args.command == "selftest":
        from .selftest import main as selftest_main
        return selftest_main()
    raise AssertionError(f"unhandled command {args.command!r}")    # every entry in COMMANDS dispatches above
