"""The one theme module: its tokens reach the palette, its sheet reaches the app, and a role repolishes once.

These tests never need a lesson's engine: they ask what :func:`theme.apply` did to the application and what
:func:`theme.set_role` did to a bare label, which is exactly the surface the rest of the GUI relies on. The one window
they build is the lesson page, because moving 质量/语言 out of a too-narrow toolbar is a wiring fact, not a screenshot.
"""
from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from noviceopc.gui import theme


def _settle(win, timeout: float = 120.0) -> None:
    deadline = time.monotonic() + timeout
    while (win.busy or win.warming) and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    QApplication.processEvents()


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_apply_puts_the_app_on_fusion_with_the_sheet(app):
    theme.apply(app)
    assert app.styleSheet() == theme.QSS
    for selector in ('QFrame#lessonCard', 'QWidget#stepRail', 'QPushButton[role="primary"]',
                     'QTabBar::tab:selected', 'QLabel[role="done"]'):
        assert selector in theme.QSS, selector
    assert app.font().pointSize() == theme.UI_POINT_SIZE
    # A sheet wraps the app in a QStyleSheetStyle, so lift it to see what apply() put underneath: Fusion, whose sizing
    # rules the sheet's padding/radius actually honour. The native Windows style ignores most of them.
    app.setStyleSheet("")
    assert app.style().objectName().lower() == "fusion"
    theme.apply(app)                                         # leave the app as the rest of the suite expects it


def test_the_palette_carries_the_same_colours_as_the_sheet(app):
    pal = theme.palette()
    assert pal.color(QPalette.ColorRole.Window).name() == theme.WINDOW
    assert pal.color(QPalette.ColorRole.Base).name() == theme.SURFACE
    assert pal.color(QPalette.ColorRole.Highlight).name() == theme.ACCENT
    assert pal.color(QPalette.ColorRole.WindowText).name() == theme.TEXT
    # A rich-text anchor takes its colour from the palette and nothing in the sheet reaches it: a fresh QPalette hands
    # out #0000ff / #ff00ff, which is what the inspector's term links used to render as.
    assert pal.color(QPalette.ColorRole.Link).name() == theme.ACCENT
    assert pal.color(QPalette.ColorRole.LinkVisited).name() == theme.ACCENT_TEXT
    # The canvas paints itself from the palette, so these two must be the sheet's colours or it looks bolted on.
    theme.apply(app)
    assert app.palette().color(QPalette.ColorRole.Base).name() == theme.SURFACE


def test_set_role_restyles_the_widget_and_clears_again(app):
    theme.apply(app)
    label = QLabel("x")
    label.show()
    assert not label.font().bold()
    theme.set_role(label, "title")
    assert label.property("role") == "title"
    assert label.font().bold()                                # QLabel[role="title"] {{ font-weight: 600 }} reached it
    theme.set_role(label, "title")                            # the same role again: nothing to redo
    assert label.font().bold()
    theme.set_role(label, "")                                 # a verdict going back to colourless
    assert label.property("role") == ""
    assert not label.font().bold()
    label.close()


def test_an_unknown_role_is_harmless(app):
    theme.apply(app)
    widget = QWidget()
    theme.set_role(widget, "no-such-role")                    # no rule matches it: the widget keeps the base style
    assert widget.property("role") == "no-such-role"


def test_a_lesson_page_moves_quality_and_language_into_its_header(app, tmp_path, monkeypatch):
    """A lesson's toolbar only gets half the window; these two controls would be buried behind the » button."""
    from noviceopc.gui.library import LibraryWindow
    from noviceopc.lessons import Progress

    monkeypatch.setenv("NOVICEOPC_PROGRESS", str(tmp_path / "progress.json"))
    shell = LibraryWindow("zh", progress=Progress(), progress_path=tmp_path / "progress.json")
    page = shell.open_lesson("threshold_cd")
    try:
        _settle(page.editor)
        strip = page.editor.settings_strip
        assert strip.parentWidget() is not None
        assert strip.parentWidget() is not page.editor._bar      # lifted out of the toolbar...
        assert strip.isVisibleTo(page)                           # ...and visible in the page's header
        assert page.editor._settings_action not in page.editor._bar.actions()
        assert page.cmb_language is page.editor.cmb_language     # one picker, not two that could disagree
    finally:
        page.editor.close()
        shell.close()
