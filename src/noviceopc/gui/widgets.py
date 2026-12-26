"""Small widgets shared by more than one view.

One class so far: :class:`ElidedLabel`, for the status bar's permanent hint. A lesson page gives the editor half the
window, and that sentence ("left-drag an edge, wheel to zoom, ...") is longer than the half it gets -- a plain QLabel is
then cut mid-glyph at the window edge. The full text stays reachable as the tooltip, which is where a shortened label's
rest belongs.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QLabel, QWidget


class ElidedLabel(QLabel):
    """A one-line label that ends in an ellipsis instead of being clipped.

    `text()` is what is drawn (already elided); :meth:`full_text` is what was set. The layout may squeeze it down to
    `min(160 px, the text)`, which is the whole point -- a policy of `Ignored` was tried first and the status bar gave
    it nothing at all -- and the tooltip carries the rest."""

    MIN_WIDTH = 160

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full = ""
        self.setText(text)

    def full_text(self) -> str:
        """The text as given, before any elision."""
        return self._full

    def setText(self, text: str) -> None:            # noqa: N802 -- Qt's name, and callers pass Qt-ish text
        self._full = text
        self.setToolTip(text)
        self._elide()

    def minimumSizeHint(self) -> QSize:             # noqa: N802
        """Short enough to be squeezed: `MIN_WIDTH` of the *full* text, never of the elided one.

        Reading the painted text here was a trap: reparenting gives the label a zero width, which elided it to
        nothing, which reported a minimum of nothing, and the layout kept it at nothing for good."""
        metrics = self.fontMetrics()
        return QSize(min(self.MIN_WIDTH, metrics.horizontalAdvance(self._full)), metrics.height())

    def sizeHint(self) -> QSize:                    # noqa: N802
        """The full sentence: with room for it the label is not shortened at all."""
        metrics = self.fontMetrics()
        return QSize(metrics.horizontalAdvance(self._full), metrics.height())

    def resizeEvent(self, event) -> None:           # noqa: N802
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        width = max(0, self.contentsRect().width())
        elided = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, width)
        if super().text() != elided:
            super().setText(elided)
