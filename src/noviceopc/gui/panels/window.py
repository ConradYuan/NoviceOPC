"""The Process-window tab: scan dose and defocus, draw the Bossung curves, report the window.

The scan itself is `preview.window.scan` -- the same function `noviceopc pw` calls -- and it runs on a worker thread
because one defocus costs an imaging step. The tab only owns the controls, the picture and the numbers."""
from __future__ import annotations

import math
from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...kernel.geometry import Polygon
from ...preview import TIERS, FocusRow, Scan, mef, scan
from ...process import Recipe
from ..i18n import tr
from ..loader import Task, submit

CURVE_COLORS = ("#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#7f7f7f")
# Two shaded areas, two meanings, two colours: the CD spec band in the Bossung plot is a tolerance, the ribbon in the
# window plot below is the dose range that actually stays inside it. Painting both green made them look like the same
# thing, which is the complaint this colour split answers.
SPEC_BAND = QColor(110, 155, 215, 50)
SPEC_EDGE = QColor(110, 155, 215, 200)
WINDOW_FILL = QColor(120, 190, 120, 110)
WINDOW_EDGE = QColor(70, 150, 100)


def _nice_ticks(lo: float, hi: float, count: int = 3) -> list[float]:
    """Round tick values inside [lo, hi]: 1/2/2.5/5 x 10^k, which is what keeps the labels from being 1.37 and 4.11."""
    span = hi - lo
    if span <= 0.0 or not math.isfinite(span):
        return [lo]
    raw = span / max(count - 1, 1)
    magnitude = 10.0 ** math.floor(math.log10(raw))
    ratio = raw / magnitude                                  # in [1, 10)
    # Largest round step that still gives `count` ticks: rounding up would leave a span of 150 with a single tick.
    multiplier = max((mult for mult in (1.0, 2.0, 2.5, 5.0, 10.0) if mult <= ratio), default=1.0)
    step = multiplier * magnitude
    ticks, value = [], math.ceil(lo / step) * step
    while value <= hi + 1e-9:
        ticks.append(round(value, 10))
        value += step
    return ticks


def _band_points(block: Sequence[FocusRow]) -> list[tuple[float, float, float]]:
    """(defocus, dose_lo, dose_hi) for the rows of one block, with the optional doses narrowed away."""
    out: list[tuple[float, float, float]] = []
    for row in block:
        low, high = row.dose_lo, row.dose_hi
        if low is not None and high is not None:
            out.append((row.defocus_nm, low, high))
    return out


def _legend_rows(height: float, count: int) -> tuple[float, int]:
    """Row pitch and how many rows fit: never below a readable 14 px, and never more rows than the plot holds."""
    step = max(14.0, min(18.0, height / max(count, 1)))
    return step, min(count, max(1, int(height // step)))


class BossungView(QWidget):
    """Two stacked plots that answer two questions.

    Top: the Bossung curves -- printed CD against defocus, one curve per dose, with the CD spec band behind them.
    Bottom: the process window itself -- for every defocus, the range of relative dose that keeps the CD in spec.
    The shaded ribbon is the thing the numbers describe, so "where is the window" stops being an act of imagination.

    Hovering reads out the nearest scanned point; clicking one asks the window to print the layout at that defocus, so
    the plot and the canvas show the same condition instead of two unrelated pictures."""

    pointPicked = Signal(float, float)        # (dose, defocus_nm) of the scanned point under the cursor

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.scan: Scan | None = None
        self._hits: list[tuple[float, float, QPointF]] = []      # (dose, defocus, screen point) of every plotted point
        self._hover: tuple[float, float, QPointF] | None = None
        self.setMouseTracking(True)
        # A small minimum on purpose: this plot is the tallest thing in the side dock, and a large minimum here raises
        # the window's minimum height until Qt has to hide the dock under the canvas to make room.
        self.setMinimumHeight(200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_scan(self, result: Scan | None) -> None:
        self.scan = result
        self._hover = None
        self.update()

    # ------------------------------------------------------------------ interaction
    def _nearest(self, pos) -> tuple[float, float, QPointF] | None:
        best, best_d = None, 14.0 ** 2
        for dose, defocus, point in self._hits:
            distance = (point.x() - pos.x()) ** 2 + (point.y() - pos.y()) ** 2
            if distance < best_d:
                best, best_d = (dose, defocus, point), distance
        return best

    def mouseMoveEvent(self, ev) -> None:
        hover = self._nearest(ev.position())
        if hover != self._hover:
            self._hover = hover
            self.update()

    def leaveEvent(self, _ev) -> None:
        if self._hover is not None:
            self._hover = None
            self.update()

    def mousePressEvent(self, ev) -> None:
        hit = self._nearest(ev.position())
        if hit is not None and ev.button() == Qt.MouseButton.LeftButton:
            self.pointPicked.emit(hit[0], hit[1])

    def _paint_hover(self, painter: QPainter, text: QColor) -> None:
        if self._hover is None or self.scan is None:
            return
        dose, defocus, point = self._hover
        cd = self.scan.cd(dose, defocus)
        painter.setPen(QPen(text, 1.0, Qt.PenStyle.DotLine))
        painter.drawLine(QPointF(point.x(), self.rect().top()), QPointF(point.x(), self.rect().bottom()))
        painter.setBrush(QColor(text))
        painter.drawEllipse(point, 3.2, 3.2)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        label = tr("win.hover").format(dose=dose, defocus=defocus, cd="—" if cd is None else f"{cd:.1f}")
        width = painter.fontMetrics().horizontalAdvance(label) + 10.0
        left = min(max(point.x() - width / 2.0, 2.0), self.width() - width - 2.0)
        box = QRectF(left, max(2.0, point.y() - 22.0), width, 16.0)
        background = QColor(self.palette().color(QPalette.ColorRole.Base))
        background.setAlpha(235)
        painter.fillRect(box, background)
        painter.setPen(text)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, label)

    # ------------------------------------------------------------------ painting
    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        base = palette.color(QPalette.ColorRole.Base)
        text = palette.color(QPalette.ColorRole.WindowText)
        painter.fillRect(self.rect(), palette.color(QPalette.ColorRole.Window))
        result = self.scan
        self._hits = []
        if result is None or not result.points:
            painter.setPen(text)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("win.none"))
            return

        font = QFont(self.font())
        font.setPointSizeF(max(8.0, font.pointSizeF() - 0.5))
        painter.setFont(font)
        tick_font = QFont(font)
        tick_font.setPointSizeF(max(7.5, font.pointSizeF() - 1.0))

        left, right, top, bottom, gap = 48.0, 56.0, 20.0, 34.0, 28.0
        width = max(80.0, self.width() - left - right)
        available = max(180.0, self.height() - top - bottom)
        boss_h = max(90.0, (available - gap) * 0.58)
        boss = QRectF(left, top, width, boss_h)
        wplot = QRectF(left, boss.bottom() + gap, width, max(60.0, available - gap - boss_h))

        faint = QColor(text)
        faint.setAlpha(60)
        for rect in (boss, wplot):
            painter.fillRect(rect, base)
            painter.setPen(QPen(faint, 1.0))
            painter.drawRect(rect)

        z_lo, z_hi = min(result.defocuses), max(result.defocuses)

        def px(z: float) -> float:
            return boss.left() + (z - z_lo) / (z_hi - z_lo or 1.0) * boss.width()

        self._paint_bossung(painter, result, boss, px, text, tick_font, faint)
        self._paint_window(painter, result, wplot, px, text, tick_font, faint)
        self._paint_axis(painter, wplot, px, z_lo, z_hi, text, tick_font)
        self._paint_hover(painter, text)

    def _paint_bossung(self, painter: QPainter, result: Scan, rect: QRectF, px, text: QColor, tick_font: QFont,
                       faint: QColor) -> None:
        cds = [p.cd_nm for p in result.points if p.cd_nm is not None]
        lo = min(cds + [result.spec.low])
        hi = max(cds + [result.spec.high])
        pad = 0.08 * max(hi - lo, 1.0)
        lo, hi = lo - pad, hi + pad

        def py(cd: float) -> float:
            return rect.bottom() - (cd - lo) / (hi - lo or 1.0) * rect.height()

        ticks = _nice_ticks(lo, hi, 3)
        painter.setPen(QPen(faint, 1.0))
        for value in ticks:
            y = py(value)
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))

        # the spec band: every curve inside it is a printable CD. Labelled in place, because a big green area with no
        # caption is exactly the thing that reads as "what is this?".
        band_top, band_bottom = py(result.spec.high), py(result.spec.low)
        painter.fillRect(QRectF(rect.left(), band_top, rect.width(), max(1.0, band_bottom - band_top)), SPEC_BAND)
        painter.setPen(QPen(SPEC_EDGE, 1.0, Qt.PenStyle.DashLine))
        for cd in (result.spec.low, result.spec.high):
            painter.drawLine(QPointF(rect.left(), py(cd)), QPointF(rect.right(), py(cd)))
        caption = tr("win.spec_band").format(low=result.spec.low, high=result.spec.high)
        painter.setFont(tick_font)
        text_width = min(painter.fontMetrics().horizontalAdvance(caption) + 8.0, rect.width() - 12.0)
        backing = QRectF(rect.left() + 6.0, band_top + 1.0, text_width, 15.0)
        base = QColor(self.palette().color(QPalette.ColorRole.Base))
        base.setAlpha(225)                               # keep the caption readable where a curve runs behind it
        painter.fillRect(backing, base)
        painter.setPen(SPEC_EDGE)
        painter.drawText(backing.adjusted(4.0, 0.0, -2.0, 0.0),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, caption)

        painter.setFont(tick_font)
        painter.setPen(text)
        for value in ticks:
            painter.drawText(QRectF(rect.left() - 42.0, py(value) - 7.0, 38.0, 14.0),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{value:g}")
        painter.drawText(QRectF(rect.left(), rect.top() - 17.0, rect.width(), 13.0), Qt.AlignmentFlag.AlignLeft,
                         tr("win.bossung"))

        for index, (dose, row) in enumerate(result.bossung().items()):
            if not row:
                continue
            color = QColor(CURVE_COLORS[index % len(CURVE_COLORS)])
            painter.setPen(QPen(color, 2.0))
            points = [QPointF(px(z), py(cd)) for z, cd in row]
            if len(points) > 1:
                painter.drawPolyline(QPolygonF(points))
            painter.setBrush(color)
            for point, (z, _cd) in zip(points, row, strict=True):
                painter.drawEllipse(point, 1.8, 1.8)
                self._hits.append((dose, z, point))       # what hovering and clicking look for
            painter.setBrush(Qt.BrushStyle.NoBrush)

        self._paint_legend(painter, result, rect, text, tick_font)

    def _paint_legend(self, painter: QPainter, result: Scan, rect: QRectF, text: QColor, tick_font: QFont) -> None:
        """One legend column, in dose order. Labelling each curve where it ends scrambles the order and collides."""
        painter.setFont(tick_font)
        painter.setPen(text)
        painter.drawText(QRectF(rect.right() + 6.0, rect.top() - 17.0, 50.0, 13.0), Qt.AlignmentFlag.AlignLeft,
                         tr("win.legend"))
        step, shown = _legend_rows(rect.height() - 8.0, len(result.doses))
        for index, dose in enumerate(result.doses[:shown]):
            color = QColor(CURVE_COLORS[index % len(CURVE_COLORS)])
            y = rect.top() + 6.0 + index * step
            painter.setPen(QPen(color, 2.0))
            painter.drawLine(QPointF(rect.right() + 6.0, y + 7.0), QPointF(rect.right() + 16.0, y + 7.0))
            painter.setPen(color)
            painter.drawText(QRectF(rect.right() + 19.0, y, 36.0, 14.0),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"{dose:.2f}")
        if shown < len(result.doses):
            painter.setPen(text)
            painter.drawText(QRectF(rect.right() + 6.0, rect.top() + 6.0 + shown * step, 50.0, 14.0),
                             Qt.AlignmentFlag.AlignLeft, f"+{len(result.doses) - shown}")

    def _paint_window(self, painter: QPainter, result: Scan, rect: QRectF, px, text: QColor, tick_font: QFont,
                      faint: QColor) -> None:
        d_lo, d_hi = min(result.doses), max(result.doses)
        pad = 0.08 * max(d_hi - d_lo, 0.02)
        lo, hi = d_lo - pad, d_hi + pad

        def py(dose: float) -> float:
            return rect.bottom() - (dose - lo) / (hi - lo or 1.0) * rect.height()

        ticks = _nice_ticks(lo, hi, 3)
        painter.setPen(QPen(faint, 1.0))
        for value in ticks:
            y = py(value)
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))

        # One polygon per contiguous block: defocus where no single dose is in spec has to stay blank, or the picture
        # claims a window that the DOF number says does not exist.
        window = result.window()
        for block in window.blocks:
            rows = _band_points(block)
            if len(rows) == 1:
                z, low, high = rows[0]
                painter.setPen(QPen(WINDOW_EDGE, 3.0))
                painter.drawLine(QPointF(px(z), py(high)), QPointF(px(z), py(low)))
                continue
            band = [QPointF(px(z), py(high)) for z, _low, high in rows]
            band += [QPointF(px(z), py(low)) for z, low, _high in reversed(rows)]
            painter.setBrush(WINDOW_FILL)
            painter.setPen(QPen(WINDOW_EDGE, 1.4))
            painter.drawPolygon(QPolygonF(band))
            painter.setBrush(Qt.BrushStyle.NoBrush)

        # nominal dose: the line every curve in the upper plot was anchored on
        painter.setPen(QPen(QColor(text.red(), text.green(), text.blue(), 110), 1.0, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(rect.left(), py(1.0)), QPointF(rect.right(), py(1.0)))

        painter.setFont(tick_font)
        painter.setPen(text)
        for value in ticks:
            painter.drawText(QRectF(rect.left() - 42.0, py(value) - 7.0, 38.0, 14.0),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{value:g}")
        painter.drawText(QRectF(rect.left(), rect.top() - 17.0, rect.width(), 13.0), Qt.AlignmentFlag.AlignLeft,
                         tr("win.window_plot"))

        if window.dof_nm is not None and window.el_pct is not None:
            dof = f"{'≥' if window.focus_clipped else ''}{window.dof_nm:.0f} nm"
            el = f"{'≥' if window.el_clipped else ''}{window.el_pct:.1f} %"
            text_line = f"DOF {dof}  ·  EL {el}"
            if len(window.blocks) > 1:
                text_line += "  ·  " + tr("win.blocks").format(n=len(window.blocks))
            painter.drawText(QRectF(rect.left() + 8.0, rect.top() + 3.0, rect.width() - 16.0, 14.0),
                             Qt.AlignmentFlag.AlignLeft, text_line)

    def _paint_axis(self, painter: QPainter, rect: QRectF, px, z_lo: float, z_hi: float, text: QColor,
                    tick_font: QFont) -> None:
        painter.setFont(tick_font)
        painter.setPen(text)
        for value in _nice_ticks(z_lo, z_hi, 3):
            label = f"{value:g}"
            advance = painter.fontMetrics().horizontalAdvance(label)
            left = min(max(px(value) - advance / 2.0, rect.left() - 8.0), rect.right() - advance)
            painter.drawText(QRectF(left, rect.bottom() + 3.0, advance + 4.0, 12.0), Qt.AlignmentFlag.AlignCenter,
                             label)
        painter.drawText(QRectF(rect.left(), rect.bottom() + 17.0, rect.width(), 14.0), Qt.AlignmentFlag.AlignCenter,
                         tr("win.axis_x"))


class WindowPanel(QWidget):
    """Controls, the two plots and the window numbers."""

    pointPicked = Signal(float, float)        # (dose, defocus_nm): the canvas should print at that defocus

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.recipe: Recipe | None = None
        self.target: list[Polygon] = []
        self.assists: list[Polygon] = []
        self.scan: Scan | None = None
        self.mef: float | None = None
        self._task: Task | None = None

        self.lbl_span = QLabel(self)
        self.sp_span = QDoubleSpinBox(self)
        self.sp_span.setRange(5.0, 400.0)
        self.sp_span.setSuffix(" nm")
        self.sp_span.setValue(100.0)
        self.lbl_steps = QLabel(self)
        self.sp_steps = QSpinBox(self)
        self.sp_steps.setRange(3, 21)
        self.sp_steps.setValue(9)
        self.lbl_dose = QLabel(self)
        self.sp_dose = QDoubleSpinBox(self)
        self.sp_dose.setRange(1.0, 40.0)
        self.sp_dose.setSuffix(" %")
        self.sp_dose.setValue(12.0)
        self.sp_dose_steps = QSpinBox(self)
        self.sp_dose_steps.setRange(3, 21)
        self.sp_dose_steps.setValue(7)
        self.lbl_tol = QLabel(self)
        self.sp_tol = QDoubleSpinBox(self)
        self.sp_tol.setRange(1.0, 50.0)
        self.sp_tol.setSuffix(" %")
        self.sp_tol.setValue(10.0)
        self.lbl_quality = QLabel(self)
        self.cmb_quality = QComboBox(self)
        self.cmb_quality.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)   # widest item, not the first
        for name in TIERS:
            self.cmb_quality.addItem(name, name)
        self.cmb_quality.setCurrentIndex(list(TIERS).index("standard"))
        self.btn_scan = QPushButton(self)
        self.btn_scan.clicked.connect(self.run_scan)
        self.lbl_status = QLabel(self)
        self.lbl_dose_steps = QLabel(self)

        grid = QGridLayout()
        for row, widgets in enumerate((
            (self.lbl_span, self.sp_span, self.lbl_steps, self.sp_steps),
            (self.lbl_dose, self.sp_dose, self.lbl_dose_steps, self.sp_dose_steps),
            (self.lbl_tol, self.sp_tol, self.lbl_quality, self.cmb_quality),
        )):
            for col, widget in enumerate(widgets):
                grid.addWidget(widget, row, col)

        self.view = BossungView(self)
        self.view.pointPicked.connect(self.pointPicked.emit)
        self.txt = QTextBrowser(self)
        self.txt.setObjectName("winMetrics")        # theme.py trims its padding so the two-column numbers fit
        self.txt.document().setDocumentMargin(0)
        self.txt.setLineWrapMode(QTextBrowser.LineWrapMode.NoWrap)
        self.txt.setMaximumHeight(172)
        self.txt.setVisible(False)          # the numbers only exist after a scan: an empty box only says "nothing here"
        layout = QVBoxLayout(self)
        layout.addLayout(grid)
        layout.addWidget(self.btn_scan)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.lbl_status)
        layout.addWidget(self.txt)

    # ------------------------------------------------------------------ inputs and the scan
    @property
    def busy(self) -> bool:
        return self._task is not None

    def set_inputs(self, recipe: Recipe | None, target: Sequence[Polygon],
                   assists: Sequence[Polygon] = ()) -> None:
        """What to scan: the target, and the assist bars that sit in the mask around it."""
        self.recipe = recipe
        self.target = list(target)
        self.assists = list(assists)
        self.btn_scan.setEnabled(recipe is not None and bool(self.target) and not self.busy)

    def set_interactive(self, on: bool) -> None:
        for widget in (self.sp_span, self.sp_steps, self.sp_dose, self.sp_dose_steps, self.sp_tol, self.cmb_quality):
            widget.setEnabled(on)
        self.btn_scan.setEnabled(on and self.recipe is not None and bool(self.target))

    def ranges(self) -> tuple[tuple[float, ...], tuple[float, ...]]:
        span, steps = self.sp_span.value(), self.sp_steps.value()
        defocus = tuple(-span + 2.0 * span * i / (steps - 1) for i in range(steps))
        pct, n = self.sp_dose.value() / 100.0, self.sp_dose_steps.value()
        doses = tuple(round(1.0 - pct + 2.0 * pct * i / (n - 1), 3) for i in range(n))
        return doses, defocus

    def run_scan(self) -> None:
        if self.busy or self.recipe is None or not self.target:
            return
        recipe, target, assists = self.recipe, list(self.target), list(self.assists)
        doses, defocus = self.ranges()
        quality, tol = TIERS[self.cmb_quality.currentData()], self.sp_tol.value()
        self.btn_scan.setEnabled(False)
        self.lbl_status.setText(tr("win.running"))
        self._task = submit(lambda: _run(recipe, target, doses, defocus, quality, tol, assists), self._on_done)

    def _on_done(self, result: tuple[Scan, float | None] | None, error: Exception | None) -> None:
        self._task = None
        self.btn_scan.setEnabled(self.recipe is not None and bool(self.target))
        if error is not None or result is None:
            self.lbl_status.setText(tr("win.failed").format(error=error))
            return
        self.scan, self.mef = result
        self.view.set_scan(self.scan)
        self.lbl_status.setText("")
        self.txt.setHtml(self._metrics())
        self.txt.setVisible(True)

    def _metrics(self) -> str:
        if self.scan is None:
            return ""
        result = self.scan
        window = result.window()
        drawn = "—" if result.drawn_cd_nm is None else f"{result.drawn_cd_nm:.1f}"
        dof = "—" if window.dof_nm is None else f"{'≥' if window.focus_clipped else ''}{window.dof_nm:.0f} nm"
        el = "—" if window.el_pct is None else f"{'≥' if window.el_clipped else ''}{window.el_pct:.1f} %"
        area = "—" if window.area_pct_nm is None else f"{window.area_pct_nm:.0f} %·nm"
        best = "—" if window.best_focus_nm is None else f"{window.best_focus_nm:+g} nm"
        mef_text = "—" if self.mef is None else f"{self.mef:.2f}"
        pairs = ((tr("win.m_drawn"), f"{drawn} nm"), (tr("win.m_printed"), f"{result.spec.cd_nominal:.1f} nm"),
                 (tr("win.m_spec"), f"± {result.spec.tol_nm:.1f} nm"), (tr("win.m_mef"), mef_text),
                 (tr("win.m_dof"), dof), (tr("win.m_el"), el), (tr("win.m_area"), area),
                 (tr("win.m_focus"), best))
        # Two label/value pairs per row: in one column the eight numbers were taller than the box and the last four
        # (DOF, EL, area, best focus) sat behind a scrollbar.
        rows = "".join(
            "<tr>" + "".join(f"<td style='padding-right:8px'>{k}</td>"
                             f"<td style='padding-right:22px'><b>{v}</b></td>" for k, v in pairs[i:i + 2]) + "</tr>"
            for i in range(0, len(pairs), 2))
        return f"<table>{rows}</table>"

    def retranslate(self) -> None:
        self.lbl_span.setText(tr("win.span"))
        self.lbl_steps.setText(tr("win.focus_steps"))
        self.lbl_dose.setText(tr("win.dose_span"))
        self.lbl_dose_steps.setText(tr("win.dose_steps"))
        self.lbl_tol.setText(tr("win.tol"))
        self.lbl_quality.setText(tr("label.quality"))
        self.btn_scan.setText(tr("win.scan"))
        for i, name in enumerate(TIERS):
            self.cmb_quality.setItemText(i, tr(f"quality.{name}"))
        if not self.busy:
            self.lbl_status.setText("" if self.scan else tr("win.hint"))
        self.view.update()
        self.txt.setVisible(self.scan is not None)
        if self.scan is not None:
            self.txt.setHtml(self._metrics())


def _run(recipe: Recipe, target: Sequence[Polygon], doses: Sequence[float], defocus: Sequence[float],
         quality, tol: float, assists: Sequence[Polygon] = ()) -> tuple[Scan, float | None]:
    """Worker side: the scan, then MEEF at the same probe (two extra renders). The assists are in the mask for both."""
    result = scan(recipe, target, doses=doses, defocuses=defocus, quality=quality, tol_pct=tol, assists=assists)
    delta = 0.05 * result.drawn_cd_nm if result.drawn_cd_nm else None
    return result, mef(recipe, target, probe=result.probe, quality=quality, delta_nm=delta, assists=assists)
