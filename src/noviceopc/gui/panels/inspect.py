"""The Inspector: what the selected fragment is doing, and why.

The canvas answers *where* an edge prints wrong; this answers *why*. Select a fragment and the cut along its normal
appears: the field, the threshold it has to cross, the edge as drawn, the edge as corrected, and the printed edge the
threshold actually produces. The numbers below it are read off that picture, so "EPE -10.9 nm" stops being a number in
a status bar and becomes a shape.

Nothing selected shows the other half of the story: how the placement error is distributed over every fragment, which
is where to look next. Terms are inline -- clicking one opens it in the glossary rather than making the reader go and
find it."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ...preview import PreviewEngine, Profile, edge_profile, fragment_layers
from ...preview.engine import Frame
from ..colors import EPE_OK_NM, epe_color
from ..content import GLOSSARY, term_index
from ..i18n import language, tr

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
        self.setMinimumSize(360, 170)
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

        rect = QRectF(44.0, 20.0, max(60.0, self.width() - 44.0 - 14.0), max(60.0, self.height() - 20.0 - 26.0))
        painter.fillRect(rect, base)
        painter.setPen(QPen(faint, 1.0))
        painter.drawRect(rect)

        lo, hi = float(profile.offsets[0]), float(profile.offsets[-1])
        top = max(1.0, float(np.max(profile.field)) * 1.08)

        def px(offset: float) -> float:
            return rect.left() + (offset - lo) / (hi - lo or 1.0) * rect.width()

        def py(value: float) -> float:
            return rect.bottom() - value / top * rect.height()

        self._paint_printed(painter, profile, rect, px, py, text)
        painter.setPen(QPen(QColor(text.red(), text.green(), text.blue(), 150), 1.0, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(rect.left(), py(profile.level)), QPointF(rect.right(), py(profile.level)))
        painter.setPen(text)
        painter.drawText(QRectF(rect.left() + 6.0, py(profile.level) - 15.0, 160.0, 14.0),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         tr("insp.level").format(level=profile.level))

        painter.setPen(QPen(FIELD_COLOR, 1.8))
        painter.drawPolyline(QPolygonF([QPointF(px(float(o)), py(float(v)))
                                        for o, v in zip(profile.offsets, profile.field, strict=True)]))

        self._paint_edge(painter, rect, px, 0.0, DRAWN_EDGE, tr("insp.edge_drawn"), Qt.PenStyle.SolidLine)
        if abs(profile.delta_nm) > 1e-9:
            self._paint_edge(painter, rect, px, profile.delta_nm, MASK_EDGE, tr("insp.edge_mask"),
                             Qt.PenStyle.DashLine)
        if profile.edge_nm is not None:
            self._paint_edge(painter, rect, px, profile.edge_nm, PRINTED_EDGE, tr("insp.edge_printed"),
                             Qt.PenStyle.SolidLine)
            self._paint_error(painter, rect, px, py(profile.level), profile.edge_nm, text)

        painter.setPen(text)
        for offset in (lo, 0.0, hi):
            painter.drawText(QRectF(px(offset) - 30.0, rect.bottom() + 3.0, 60.0, 13.0), Qt.AlignmentFlag.AlignCenter,
                             f"{offset:+.0f}" if offset else "0")
        painter.drawText(QRectF(rect.left(), rect.bottom() + 15.0, rect.width(), 13.0), Qt.AlignmentFlag.AlignCenter,
                         tr("insp.axis"))

    def _paint_printed(self, painter: QPainter, profile: Profile, rect: QRectF, px, py, text: QColor) -> None:
        """Shade where the feature prints: below the threshold on a clear field, above it on a dark one."""
        inside = profile.field < profile.level if self.tone == "clear_field" else profile.field >= profile.level
        edges = np.flatnonzero(np.diff(np.concatenate(([0], inside.astype(np.int8), [0]))))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(PRINTED_FILL)
        for start, stop in zip(edges[::2], edges[1::2], strict=True):
            a, b = float(profile.offsets[start]), float(profile.offsets[min(stop, len(profile.offsets) - 1)])
            painter.drawRect(QRectF(px(a), rect.top(), max(1.0, px(b) - px(a)), rect.height()))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(text)
        painter.drawText(QRectF(rect.right() - 150.0, rect.top() + 3.0, 146.0, 13.0),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, tr("insp.printed"))

    def _paint_edge(self, painter: QPainter, rect: QRectF, px, offset: float, color: QColor, label: str,
                    style: Qt.PenStyle) -> None:
        x = px(offset)
        painter.setPen(QPen(color, 1.4, style))
        painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
        painter.setPen(color)
        painter.drawText(QRectF(x - 40.0, rect.top() - 16.0, 80.0, 13.0), Qt.AlignmentFlag.AlignCenter, label)

    def _paint_error(self, painter: QPainter, rect: QRectF, px, y: float, epe: float, text: QColor) -> None:
        """The distance this whole picture is about: drawn edge to printed edge, at threshold height."""
        x0, x1 = px(0.0), px(epe)
        painter.setPen(QPen(epe_color(epe), 3.0))
        painter.drawLine(QPointF(x0, y), QPointF(x1, y))
        painter.setPen(text)
        label = tr("insp.epe").format(epe=epe)
        width = painter.fontMetrics().horizontalAdvance(label) + 8.0
        left = min(max(0.5 * (x0 + x1) - width / 2.0, rect.left() + 2.0), rect.right() - width - 2.0)
        above = y - 18.0 > rect.top() + 14.0
        painter.drawText(QRectF(left, y - 18.0 if above else y + 4.0, width, 14.0), Qt.AlignmentFlag.AlignCenter, label)


class EpeHistogram(QWidget):
    """Where the placement error sits over every fragment: the view to look at when nothing is selected."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.epe = np.zeros(0)
        self.selected: int | None = None
        self.setMinimumSize(200, 150)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

    def set_data(self, epe: np.ndarray, selected: int | None) -> None:
        self.epe = np.asarray(epe, float)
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

        rect = QRectF(8.0, 8.0, max(40.0, self.width() - 16.0), max(40.0, self.height() - 8.0 - 18.0))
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
        for value in (-span, 0.0, span):
            x = zero + value / span * (rect.width() / 2.0)
            painter.drawText(QRectF(x - 24.0, rect.bottom() + 2.0, 48.0, 13.0), Qt.AlignmentFlag.AlignCenter,
                             f"{value:+.0f}" if value else "0")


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

        self.lbl_title = QLabel(self)
        self.lbl_title.setStyleSheet("font-weight: 600;")
        self.lbl_numbers = QLabel(self)
        self.lbl_numbers.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_numbers.setWordWrap(True)
        self.lbl_why = QLabel(self)
        self.lbl_why.setWordWrap(True)
        self.terms = QHBoxLayout()
        self.term_buttons: dict[str, QPushButton] = {}
        for key in self.TERMS:
            button = QPushButton(self)
            button.setFlat(True)
            button.clicked.connect(lambda _checked=False, k=key: self.termRequested.emit(k))
            self.term_buttons[key] = button
            self.terms.addWidget(button)
        self.terms.addStretch(1)
        left = QVBoxLayout()
        left.addWidget(self.lbl_title)
        left.addWidget(self.lbl_numbers)
        left.addWidget(self.lbl_why)
        left.addLayout(self.terms)
        left.addStretch(1)

        self.view = ProfileView(self)
        self.lbl_hist = QLabel(self)
        self.histogram = EpeHistogram(self)
        self.btn_worst = QPushButton(self)
        self.btn_worst.clicked.connect(self.worstRequested.emit)
        right = QVBoxLayout()
        right.addWidget(self.lbl_hist)
        right.addWidget(self.histogram, 1)
        right.addWidget(self.btn_worst)

        layout = QHBoxLayout(self)
        layout.addLayout(left, 0)
        layout.addWidget(self.view, 1)
        layout.addLayout(right, 0)
        self.setMinimumHeight(210)
        self.retranslate()

    # ------------------------------------------------------------------ state
    def set_context(self, engine: PreviewEngine | None, frame: Frame | None, selected: int | None) -> None:
        """Show what the current selection means. Cheap enough to call on every rendered frame."""
        self.engine, self.frame, self.selected = engine, frame, selected
        self.profile = None
        self._midpoint = np.zeros(2)
        if engine is not None and frame is not None and selected is not None and selected < len(engine.fl.frags):
            midpoints, normals = engine.fl.midpoints(), engine.fl.normals()
            self._midpoint = midpoints[selected]
            self.profile = edge_profile(frame.field, frame.level, frame.grid, self._midpoint, normals[selected],
                                        float(engine.deltas[selected]))
            self._layers = fragment_layers(engine.fl)
        tone = engine.pm.tone if engine is not None else "clear_field"
        self.view.set_profile(self.profile, tone)
        self.histogram.set_data(frame.epe if frame is not None else np.zeros(0), selected)
        self._fill()

    def _fill(self) -> None:
        engine, frame, profile = self.engine, self.frame, self.profile
        if engine is None or frame is None:
            self.lbl_title.setText(tr("insp.title_none"))
            self.lbl_numbers.setText("")
            self.lbl_why.setText(tr("insp.empty"))
            return
        rms = float(np.sqrt(np.mean(frame.epe ** 2))) if len(frame.epe) else 0.0
        worst = float(np.abs(frame.epe).max()) if len(frame.epe) else 0.0
        if profile is None or self.selected is None:
            self.lbl_title.setText(tr("insp.title_none"))
            self.lbl_numbers.setText(tr("insp.summary").format(n=len(frame.epe), rms=rms, worst=worst))
            self.lbl_why.setText(tr("insp.pick_hint"))
            return
        i = self.selected
        epe = float(frame.epe[i])
        length = float(engine.fl.lengths()[i])
        key = self._layers[i] if i < len(self._layers) else (0, 0)
        midpoint = self._midpoint
        rows = ((tr("insp.m_shift"), f"{float(engine.deltas[i]):+.1f} nm"),
                (tr("insp.m_epe"), f"{epe:+.2f} nm"),
                (tr("insp.m_pos"), f"{midpoint[0]:.0f}, {midpoint[1]:.0f} nm"),
                (tr("insp.m_len"), f"{length:.0f} nm"),
                (tr("insp.m_layer"), f"{key[0]}/{key[1]}"))
        body = "".join(f"<tr><td style='padding-right:10px'>{k}</td><td><b>{v}</b></td></tr>" for k, v in rows)
        self.lbl_title.setText(tr("insp.title").format(i=i))
        self.lbl_numbers.setText(f"<table>{body}</table>")
        self.lbl_why.setText(self._explain(profile, epe, engine.pm.tone))

    def _explain(self, profile: Profile, epe: float, tone: str) -> str:
        """One sentence of cause and one of remedy, both read off the cut rather than looked up."""
        if profile.edge_nm is None:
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
        for key, button in self.term_buttons.items():
            button.setText(tr(f"insp.term_{key}"))
            row = term_index(key)
            button.setToolTip(GLOSSARY[row][1][language()] if row is not None else "")
        self._fill()
        self.view.update()
        self.histogram.update()
