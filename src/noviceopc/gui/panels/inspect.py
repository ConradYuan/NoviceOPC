"""The Inspector: what the selected fragment is doing, and why.

The canvas answers *where* an edge prints wrong; this answers *why*. Select a fragment and the cut along its normal
appears: the field, the threshold it has to cross, the edge as drawn, the edge as corrected, and the printed edge the
threshold actually produces. The numbers beside it are read off that picture, so "EPE -10.9 nm" stops being a number in
a status bar and becomes a shape.

Nothing selected shows the other half of the story: how the placement error is distributed over every fragment, which
is where to look next. Terms are inline -- clicking one opens it in the glossary rather than making the reader go and
find it.

The dock is short and wide, so every part of it has a small minimum: when the window is squeezed, this panel must give
way by shrinking, never by forcing the dock off the screen."""
from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from PySide6.QtCore import QPointF, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...preview import PreviewEngine, Profile, cut_width, edge_profile, fragment_layers
from ...preview.engine import Frame
from .. import theme
from ..colors import EPE_OK_NM, epe_color
from ..i18n import tr

FIELD_COLOR = QColor(90, 160, 240)
PRINTED_FILL = QColor(90, 160, 240, 38)
DRAWN_EDGE = QColor(210, 215, 225)
MASK_EDGE = QColor(255, 176, 40)
PRINTED_EDGE = QColor(0, 215, 255)
BINS = 21


class ProfileView(QWidget):
    """The cut along one fragment's normal: field, threshold, the three edges and the error between two of them."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.profile: Profile | None = None
        self.tone = "clear_field"
        self.setMinimumSize(240, 100)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_profile(self, profile: Profile | None, tone: str = "clear_field") -> None:
        self.profile = profile
        self.tone = tone
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        base = palette.color(QPalette.ColorRole.Base)
        text = palette.color(QPalette.ColorRole.WindowText)
        painter.fillRect(self.rect(), palette.color(QPalette.ColorRole.Window))
        profile = self.profile
        if profile is None:
            painter.setPen(text)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("insp.pick"))
            return

        font = QFont(self.font())
        font.setPointSizeF(max(8.0, font.pointSizeF() - 0.5))
        painter.setFont(font)
        faint = QColor(text)
        faint.setAlpha(60)

        rect = QRectF(42.0, 22.0, max(60.0, self.width() - 42.0 - 12.0), max(50.0, self.height() - 22.0 - 26.0))
        painter.fillRect(rect, base)
        painter.setPen(QPen(faint, 1.0))
        painter.drawRect(rect)

        lo, hi = float(profile.offsets[0]), float(profile.offsets[-1])
        top = max(1.0, float(np.max(profile.field)) * 1.08)

        def px(offset: float) -> float:
            return rect.left() + (offset - lo) / (hi - lo or 1.0) * rect.width()

        def py(value: float) -> float:
            return rect.bottom() - value / top * rect.height()

        self._paint_printed(painter, profile, rect, px, py)
        self._paint_y_scale(painter, rect, py, top, profile.level, text, faint)
        painter.setPen(QPen(FIELD_COLOR, 1.8))
        painter.drawPolyline(QPolygonF([QPointF(px(float(o)), py(float(v)))
                                        for o, v in zip(profile.offsets, profile.field, strict=True)]))

        # Everything from here down is annotation, drawn after the curve: a caption drawn first was painted over by
        # the field wherever the two crossed.
        painter.setPen(QPen(QColor(text.red(), text.green(), text.blue(), 150), 1.0, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(rect.left(), py(profile.level)), QPointF(rect.right(), py(profile.level)))
        label = tr("insp.level").format(level=profile.level)
        self._paint_boxed(painter, QPointF(rect.left() + 6.0, py(profile.level)), label, text,
                          Qt.AlignmentFlag.AlignLeft)
        caption = tr("insp.printed")
        self._paint_boxed(painter, QPointF(rect.right() - painter.fontMetrics().horizontalAdvance(caption) - 12.0,
                                           rect.top() + 12.0), caption, text, Qt.AlignmentFlag.AlignLeft)

        taken: list[tuple[float, float]] = []
        self._paint_edge(painter, rect, px, 0.0, DRAWN_EDGE, tr("insp.edge_drawn"), Qt.PenStyle.SolidLine, taken)
        if abs(profile.delta_nm) > 1e-9:
            self._paint_edge(painter, rect, px, profile.delta_nm, MASK_EDGE, tr("insp.edge_mask"),
                             Qt.PenStyle.DashLine, taken)
        if profile.edge_nm is not None:
            self._paint_edge(painter, rect, px, profile.edge_nm, PRINTED_EDGE, tr("insp.edge_printed"),
                             Qt.PenStyle.SolidLine, taken)
            self._paint_error(painter, rect, px, py(profile.level), profile.edge_nm, text)

        painter.setPen(text)
        for offset in (lo, 0.0, hi):
            painter.drawText(QRectF(px(offset) - 30.0, rect.bottom() + 3.0, 60.0, 13.0), Qt.AlignmentFlag.AlignCenter,
                             f"{offset:+.0f}" if offset else "0")
        painter.drawText(QRectF(rect.left(), rect.bottom() + 15.0, rect.width(), 13.0), Qt.AlignmentFlag.AlignCenter,
                         tr("insp.axis"))

    def _paint_boxed(self, painter: QPainter, at: QPointF, label: str, text: QColor,
                     align: Qt.AlignmentFlag) -> None:
        """Draw a label on the plot with a solid backing, so a curve behind it cannot eat the text."""
        width = painter.fontMetrics().horizontalAdvance(label) + 8.0
        left = min(max(at.x(), 2.0), self.width() - width - 2.0)
        box = QRectF(left, at.y() - 8.0, width, 15.0)
        background = QColor(self.palette().color(QPalette.ColorRole.Base))
        background.setAlpha(230)
        painter.fillRect(box, background)
        painter.setPen(text)
        painter.drawText(box, align | Qt.AlignmentFlag.AlignVCenter, label)

    def _paint_y_scale(self, painter: QPainter, rect: QRectF, py, top: float, level: float, text: QColor,
                       faint: QColor) -> None:
        """Three numbers on the left: zero, the threshold and the top of the cut. Without them the curve is a shape."""
        painter.setPen(QPen(faint, 1.0))
        painter.drawLine(QPointF(rect.left(), rect.top()), QPointF(rect.right(), rect.top()))
        painter.setPen(text)
        seen: list[float] = []
        for value in (0.0, level, top):
            y = py(value)
            if any(abs(y - other) < 11.0 for other in seen):
                continue
            seen.append(y)
            painter.drawText(QRectF(rect.left() - 38.0, y - 7.0, 34.0, 14.0),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{value:.2f}")

    def _paint_printed(self, painter: QPainter, profile: Profile, rect: QRectF, px, py) -> None:
        """Shade where the feature prints: below the threshold on a clear field, above it on a dark one."""
        inside = profile.field < profile.level if self.tone == "clear_field" else profile.field >= profile.level
        edges = np.flatnonzero(np.diff(np.concatenate(([0], inside.astype(np.int8), [0]))))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(PRINTED_FILL)
        for start, stop in zip(edges[::2], edges[1::2], strict=True):
            a, b = float(profile.offsets[start]), float(profile.offsets[min(stop, len(profile.offsets) - 1)])
            painter.drawRect(QRectF(px(a), rect.top(), max(1.0, px(b) - px(a)), rect.height()))
        painter.setBrush(Qt.BrushStyle.NoBrush)

    def _paint_edge(self, painter: QPainter, rect: QRectF, px, offset: float, color: QColor, label: str,
                    style: Qt.PenStyle, taken: list[tuple[float, float]]) -> None:
        x = px(offset)
        painter.setPen(QPen(color, 1.4, style))
        painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
        width = painter.fontMetrics().horizontalAdvance(label) + 6.0
        span = (x - width / 2.0, x + width / 2.0)
        if any(span[0] < right + 3.0 and left - 3.0 < span[1] for left, right in taken):
            return                                   # two edges close together: the line alone still says where
        taken.append(span)
        painter.setPen(color)
        painter.drawText(QRectF(span[0], rect.top() - 16.0, width, 13.0), Qt.AlignmentFlag.AlignCenter, label)

    def _paint_error(self, painter: QPainter, rect: QRectF, px, y: float, epe: float, text: QColor) -> None:
        """The distance this whole picture is about: drawn edge to printed edge, at threshold height."""
        x0, x1 = px(0.0), px(epe)
        painter.setPen(QPen(epe_color(epe), 3.0))
        painter.drawLine(QPointF(x0, y), QPointF(x1, y))
        label = tr("insp.epe").format(epe=epe)
        width = painter.fontMetrics().horizontalAdvance(label) + 8.0
        left = min(max(0.5 * (x0 + x1) - width / 2.0, rect.left() + 2.0), rect.right() - width - 2.0)
        above = y - 18.0 > rect.top() + 14.0
        self._paint_boxed(painter, QPointF(left, y - 18.0 if above else y + 4.0), label, text,
                          Qt.AlignmentFlag.AlignLeft)


class EpeHistogram(QWidget):
    """Where the placement error sits over every fragment: the view to look at when nothing is selected."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.epe: NDArray[np.float64] = np.zeros(0)
        self.selected: int | None = None
        self.setMinimumSize(140, 60)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

    def set_data(self, epe: NDArray[np.float64], selected: int | None) -> None:
        self.epe = np.asarray(epe, dtype=np.float64)
        self.selected = selected
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        text = palette.color(QPalette.ColorRole.WindowText)
        painter.fillRect(self.rect(), palette.color(QPalette.ColorRole.Base))
        if not len(self.epe):
            painter.setPen(text)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("insp.no_data"))
            return
        font = QFont(self.font())
        font.setPointSizeF(max(7.5, font.pointSizeF() - 1.0))
        painter.setFont(font)

        rect = QRectF(8.0, 8.0, max(40.0, self.width() - 16.0), max(30.0, self.height() - 8.0 - 16.0))
        span = max(5.0, float(np.abs(self.epe).max()))
        counts, edges = np.histogram(self.epe, bins=BINS, range=(-span, span))
        tallest = max(int(np.max(counts)), 1)
        width = rect.width() / BINS
        painter.setPen(Qt.PenStyle.NoPen)
        for i, count in enumerate(counts):
            height = rect.height() * count / tallest
            painter.setBrush(epe_color(0.5 * (edges[i] + edges[i + 1])))
            painter.drawRect(QRectF(rect.left() + i * width + 1.0, rect.bottom() - height,
                                    max(1.0, width - 2.0), height))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(text.red(), text.green(), text.blue(), 140), 1.0, Qt.PenStyle.DashLine))
        zero = rect.left() + rect.width() / 2.0
        painter.drawLine(QPointF(zero, rect.top()), QPointF(zero, rect.bottom()))
        if self.selected is not None and self.selected < len(self.epe):
            x = zero + float(self.epe[self.selected]) / span * (rect.width() / 2.0)
            painter.setPen(QPen(QColor(235, 70, 60), 2.0))
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
        painter.setPen(text)
        painter.drawText(QRectF(1.0, rect.bottom() + 2.0, 20.0, 12.0), Qt.AlignmentFlag.AlignLeft, f"-{span:.0f}")
        painter.drawText(QRectF(zero - 16.0, rect.bottom() + 2.0, 32.0, 12.0), Qt.AlignmentFlag.AlignCenter, "0")
        painter.drawText(QRectF(rect.right() - 21.0, rect.bottom() + 2.0, 20.0, 12.0), Qt.AlignmentFlag.AlignRight,
                         f"+{span:.0f}")


class InspectorPanel(QWidget):
    """Selection in, explanation out. It reads the engine and the last frame; it never changes either."""

    termRequested = Signal(str)       # a glossary key
    worstRequested = Signal()         # select the fragment with the largest placement error

    TERMS = ("epe", "threshold", "fragment")

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.engine: PreviewEngine | None = None
        self.frame: Frame | None = None
        self.selected: int | None = None
        self.profile: Profile | None = None
        self._layers: list[tuple[int, int]] = []
        self._midpoint = np.zeros(2)
        self._search = 150.0                 # the engine's EPE search window: the cut is never narrower, never wider
        self._html = ""

        self.lbl_title = QLabel(self)
        theme.set_role(self.lbl_title, "title")
        # One text view instead of stacked labels: it wraps, it never clips, and on a very short dock it scrolls
        # instead of eating the sentence that explains the number. The terms live in the text as links, so they cost
        # no row of their own.
        self.txt = QTextBrowser(self)
        self.txt.setFrameShape(QFrame.Shape.NoFrame)
        self.txt.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.txt.setMinimumHeight(64)
        self.txt.setOpenExternalLinks(False)
        self.txt.anchorClicked.connect(self._on_anchor)
        left = QWidget(self)
        left.setMinimumWidth(280)
        left.setMaximumWidth(620)
        layout_left = QVBoxLayout(left)
        layout_left.setContentsMargins(0, 0, 0, 0)
        layout_left.setSpacing(2)
        layout_left.addWidget(self.lbl_title)
        layout_left.addWidget(self.txt, 1)

        self.view = ProfileView(self)
        self.lbl_hist = QLabel(self)
        self.lbl_hist.setWordWrap(True)
        self.histogram = EpeHistogram(self)
        self.btn_worst = QPushButton(self)
        self.btn_worst.clicked.connect(self.worstRequested.emit)
        right = QWidget(self)
        right.setMinimumWidth(160)
        right.setMaximumWidth(230)
        layout_right = QVBoxLayout(right)
        layout_right.setContentsMargins(0, 0, 0, 0)
        layout_right.setSpacing(2)
        layout_right.addWidget(self.lbl_hist)
        layout_right.addWidget(self.histogram, 1)
        layout_right.addWidget(self.btn_worst)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        # The text needs width more than the plot does: a sentence wrapped into five lines is what got clipped before.
        layout.addWidget(left, 2)
        layout.addWidget(self.view, 3)
        layout.addWidget(right, 0)
        self.setMinimumHeight(140)
        self.retranslate()

    def _on_anchor(self, url: QUrl) -> None:
        """A link in the explanation: `term:epe` asks the window to open the glossary at that row."""
        if url.scheme() == "term":
            self.termRequested.emit(url.path())

    # ------------------------------------------------------------------ state
    def set_context(self, engine: PreviewEngine | None, frame: Frame | None, selected: int | None) -> None:
        """Show what the current selection means. Cheap enough to call on every rendered frame."""
        self.engine, self.frame, self.selected = engine, frame, selected
        self.profile = None
        self._midpoint = np.zeros(2)
        if engine is not None and frame is not None and selected is not None and selected < len(engine.fl.frags):
            midpoints, normals = engine.fl.midpoints(), engine.fl.normals()
            self._midpoint = midpoints[selected]
            self._search = float(engine.search)
            # The cut has to be wide enough to contain the edge the engine reported, or the picture contradicts the
            # number beside it ("no edge" next to an EPE of -140 nm).
            width = cut_width(float(frame.epe[selected]), self._search)
            self.profile = edge_profile(frame.field, frame.level, frame.grid, self._midpoint, normals[selected],
                                        float(engine.deltas[selected]), half_width_nm=width)
            self._layers = fragment_layers(engine.fl)
        tone = engine.pm.tone if engine is not None else "clear_field"
        self.view.set_profile(self.profile, tone)
        self.histogram.set_data(frame.epe if frame is not None else np.zeros(0), selected)
        self._fill()

    def _fill(self) -> None:
        engine, frame, profile = self.engine, self.frame, self.profile
        if engine is None or frame is None:
            self.lbl_title.setText(tr("insp.title_none"))
            self._set_text(f"<div>{tr('insp.empty')}</div>")
            return
        rms = float(np.sqrt(np.mean(frame.epe ** 2))) if len(frame.epe) else 0.0
        worst = float(np.abs(frame.epe).max()) if len(frame.epe) else 0.0
        if profile is None or self.selected is None:
            self.lbl_title.setText(tr("insp.title_none"))
            self._set_text(f"<div>{tr('insp.summary').format(n=len(frame.epe), rms=rms, worst=worst)}</div>"
                           f"<div style='margin-top:4px'>{tr('insp.pick_hint')}</div>{self._terms_html()}")
            return
        i = self.selected
        epe = float(frame.epe[i])
        key = self._layers[i] if i < len(self._layers) else (0, 0)
        facts = (f"{tr('insp.m_shift')} <b>{float(engine.deltas[i]):+.1f} nm</b> · "
                 f"{tr('insp.m_epe')} <b>{epe:+.2f} nm</b><br>"
                 f"{tr('insp.m_pos')} <b>{self._midpoint[0]:.0f}, {self._midpoint[1]:.0f} nm</b> · "
                 f"{tr('insp.m_len')} <b>{float(engine.fl.lengths()[i]):.0f} nm</b> · "
                 f"{tr('insp.m_layer')} <b>{key[0]}/{key[1]}</b>")
        self.lbl_title.setText(tr("insp.title").format(i=i))
        self._set_text(f"<div>{facts}</div>"
                       f"<div style='margin-top:5px'>{self._explain(profile, epe, engine.pm.tone)}</div>"
                       f"{self._terms_html()}")

    def _terms_html(self) -> str:
        """The terms this panel uses, as links: one click opens the glossary at that row."""
        links = " · ".join(f"<a href='term:{key}'>{tr(f'insp.term_{key}')}</a>" for key in self.TERMS)
        return f"<div style='margin-top:4px'>{links}</div>"

    def _set_text(self, html: str) -> None:
        """Only touch the view when the text really changed, so a repaint does not reset the reader's scroll."""
        if html != self._html:
            self._html = html
            self.txt.setHtml(html)

    def _explain(self, profile: Profile, epe: float, tone: str) -> str:
        """One sentence of cause and one of remedy, both read off the cut rather than looked up."""
        if profile.edge_nm is None:
            if abs(epe) >= self._search - 1e-9:
                # The engine saturates at +-search when nothing crosses: say that instead of "no edge", which would
                # read as a fault in the picture.
                return tr("insp.why_saturated").format(search=self._search)
            return tr("insp.why_none")
        over = profile.at_edge > profile.level
        outside = over if tone == "dark_field" else not over
        cause = tr("insp.cause").format(i=profile.at_edge,
                                        rel=tr("insp.above") if over else tr("insp.below"),
                                        level=profile.level,
                                        side=tr("insp.side_out") if outside else tr("insp.side_in"))
        if abs(epe) <= EPE_OK_NM:
            return cause + " " + tr("insp.remedy_ok").format(epe=epe)
        if epe > 0.0:
            return cause + " " + tr("insp.remedy_large").format(epe=epe)
        return cause + " " + tr("insp.remedy_small").format(epe=abs(epe))

    # ------------------------------------------------------------------ text
    def retranslate(self) -> None:
        self.lbl_hist.setText(tr("insp.hist"))
        self.btn_worst.setText(tr("insp.worst"))
        self._fill()
        self.view.update()
        self.histogram.update()
