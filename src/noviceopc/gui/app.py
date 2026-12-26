"""GUI entry point: ``noviceopc gui [--lesson KEY] [--free] [--case KEY] [--lang zh|en] [--panels ...]``.

The library is what opens: a wall of lesson cards, and a lesson view that builds only the panels its steps use. The
free editor is still one flag away, and any view can be opened straight from the command line for a screenshot or a
test."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from ..lessons import LESSONS
from ..process import CASES
from .library import LibraryWindow
from .mainwindow import MainWindow
from .panels import DEFAULT_PANELS

CJK_FONTS = ("Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC", "SimHei")


def _apply_font(app: QApplication) -> None:
    """Prefer a font that has Chinese glyphs, so the default language does not render as boxes."""
    families = set(QFontDatabase.families())
    for name in CJK_FONTS:
        if name in families:
            app.setFont(QFont(name, 9))
            return


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="noviceopc gui", description="Start the learning library or the editor.")
    ap.add_argument("--lesson", default=None, choices=[lesson.key for lesson in LESSONS],
                    help="open the library at one lesson")
    ap.add_argument("--free", action="store_true", help="open the free editor instead of the library")
    ap.add_argument("--case", default=None, choices=[c.key for c in CASES],
                    help=f"case for the free editor (default: {CASES[0].key}); giving it implies --free")
    ap.add_argument("--lang", default="zh", choices=["zh", "en"], help="UI language")
    ap.add_argument("--panels", default=None,
                    help="comma-separated panels the free editor loads, to reproduce a view "
                         f"(default: all; have {', '.join(DEFAULT_PANELS)})")
    args = ap.parse_args(argv)

    if args.panels is not None and not (args.free or args.case):
        ap.error("--panels describes the free editor: pass --free (or --case) with it")
    if args.lesson is not None and (args.free or args.case is not None):
        ap.error("--lesson opens a course; --free / --case open the editor. Pick one")
    panels = None if args.panels is None else [p.strip() for p in args.panels.split(",") if p.strip()]
    free = bool(args.free or args.case is not None)
    case_key = args.case or CASES[0].key
    existing = QApplication.instance()
    app = existing if existing is not None and isinstance(existing, QApplication) else QApplication(sys.argv[:1])
    _apply_font(app)
    try:
        if free and panels is not None:
            # A free view that names its own panels is the old single-window mode, exactly as documented.
            lone = MainWindow(case_key, args.lang, panels)
            lone.resize(1400, 860)
            lone.show()
            return app.exec()
        shell = LibraryWindow(args.lang, lesson=args.lesson, free=free, case_key=case_key)
    except (KeyError, ValueError) as exc:              # a typo in a lesson or panel key: not a runtime failure
        ap.error(str(exc))
        return 2                                       # not reached; ap.error exits
    shell.show()
    return app.exec()
