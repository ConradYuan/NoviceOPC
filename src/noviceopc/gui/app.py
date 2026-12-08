"""GUI entry point: ``noviceopc gui [--case KEY] [--lang zh|en]``."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from ..process import CASES
from .mainwindow import MainWindow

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
    args = ap.parse_args(argv)

    existing = QApplication.instance()
    app = existing if isinstance(existing, QApplication) else QApplication(sys.argv[:1])
    _apply_font(app)
    win = MainWindow(args.case, args.lang)
    win.resize(1400, 860)
    win.show()
    return app.exec()
