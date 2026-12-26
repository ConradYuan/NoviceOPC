"""GUI entry point: ``noviceopc gui [--case KEY] [--lang zh|en]``."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from ..process import CASES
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
    ap = argparse.ArgumentParser(prog="noviceopc gui", description="Start the graphical editor.")
    ap.add_argument("--case", default=CASES[0].key, choices=[c.key for c in CASES], help="case to open")
    ap.add_argument("--lang", default="zh", choices=["zh", "en"], help="UI language")
    ap.add_argument("--panels", default=None,
                    help="comma-separated panels to load, for a view that wants only some of them "
                         f"(default: all; have {', '.join(DEFAULT_PANELS)})")
    args = ap.parse_args(argv)

    panels = None if args.panels is None else [p.strip() for p in args.panels.split(",") if p.strip()]
    existing = QApplication.instance()
    app = existing if isinstance(existing, QApplication) else QApplication(sys.argv[:1])
    _apply_font(app)
    try:
        win = MainWindow(args.case, args.lang, panels)
    except ValueError as exc:                       # an unknown panel key: a typo, not a runtime failure
        ap.error(str(exc))
        return 2                                    # not reached; ap.error exits
    win.resize(1400, 860)
    win.show()
    return app.exec()
