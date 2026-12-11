"""The Process-window tab: scan dose and defocus, draw the Bossung curves, report the window.

The scan itself is `preview.window.scan` -- the same function `noviceopc pw` calls -- and it runs on a worker thread
because one defocus costs an imaging step. The tab only owns the controls, the picture and the numbers."""
from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...kernel.geometry import Polygon
from ...preview import TIERS, Scan, mef, scan
from ...process import Recipe
from ..i18n import tr
from ..loader import Task, submit

CURVE_COLORS = ("#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#7f7f7f")


class BossungView(QWidget):
    """Bossung curves: printed CD against defocus, one curve per dose, with the CD spec band behind them."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.scan: Scan | None = None
        self.setMinimumHeight(230)

    def set_scan(self, result: Scan | None) -> None:
        self.scan = result
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        painter.fillRect(self.rect(), palette.color(QPalette.ColorRole.Window))
        plot = QRectF(self.rect().adjusted(54, 14, -74, -34))
        painter.fillRect(plot, palette.color(QPalette.ColorRole.Base))
        if self.scan is None or not self.scan.points:
            painter.setPen(palette.color(QPalette.ColorRole.WindowText))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("win.none"))
            return

        result = self.scan
        cds = [p.cd_nm for p in result.points if p.cd_nm is not None] + [result.spec.low, result.spec.high]
        lo, hi = min(cds), max(cds)
        pad = 0.08 * max(hi - lo, 1.0)
        lo, hi = lo - pad, hi + pad
        zs = result.defocuses
        z_lo, z_hi = min(zs), max(zs)

        def px(z: float) -> float:
            return plot.left() + (z - z_lo) / (z_hi - z_lo or 1.0) * plot.width()

        def py(cd: float) -> float:
            return plot.bottom() - (cd - lo) / (hi - lo or 1.0) * plot.height()

        # spec band first, so the curves read against it
        painter.fillRect(QRectF(plot.left(), py(result.spec.high), plot.width(),
                                max(1.0, py(result.spec.low) - py(result.spec.high))),
                         QColor(120, 190, 120, 46))

        text = palette.color(QPalette.ColorRole.WindowText)
        grid = QColor(text)
        grid.setAlpha(40)
        painter.setPen(QPen(grid, 1))
        for frac in (0.0, 0.5, 1.0):
            y = plot.bottom() - frac * plot.height()
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        painter.setPen(Qt.PenStyle.SolidLine)

        font = QFont(self.font())
        font.setPointSizeF(max(7.0, font.pointSizeF() - 1.0))
        painter.setFont(font)

        # curves: one per dose, broken where nothing printed
        for index, (dose, row) in enumerate(result.bossung().items()):
            color = QColor(CURVE_COLORS[index % len(CURVE_COLORS)])
            painter.setPen(QPen(color, 1.6))
            segment = [QPointF(px(z), py(cd)) for z, cd in row]
            if len(segment) > 1:
                painter.drawPolyline(segment)
            elif segment:
                painter.drawEllipse(segment[0], 1.8, 1.8)
            painter.setPen(QPen(color, 1.0))
            painter.drawText(QRectF(plot.right() + 4, plot.top() + index * 12 - 2, 68, 14),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"{dose:g}")

        painter.setPen(QPen(text, 1.0))
        painter.drawText(QRectF(plot.left() - 50, plot.top() - 12, plot.width(), 14),
                         Qt.AlignmentFlag.AlignLeft, tr("win.axis_y"))
        painter.drawText(QRectF(plot.left(), plot.bottom() + 6, plot.width(), 16),
                         Qt.AlignmentFlag.AlignCenter, tr("win.axis_x"))
        for z in (z_lo, 0.0 if z_lo < 0 < z_hi else None, z_hi):
            if z is None:
                continue
            painter.drawText(QRectF(px(z) - 24, plot.bottom() + 2, 48, 12),
                             Qt.AlignmentFlag.AlignCenter, f"{z:+g}")
        painter.drawText(QRectF(plot.left() - 50, py(hi) - 6, 46, 12),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{hi:.0f}")
        painter.drawText(QRectF(plot.left() - 50, py(lo) - 6, 46, 12),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{lo:.0f}")
        painter.drawText(QRectF(plot.right() + 4, plot.top() - 12, 68, 12),
                         Qt.AlignmentFlag.AlignLeft, tr("win.dose"))


class WindowPanel(QWidget):
    """Controls, the Bossung picture and the window numbers."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.recipe: Recipe | None = None
        self.target: list[Polygon] = []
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
        self.txt = QTextBrowser(self)
        self.txt.setLineWrapMode(QTextBrowser.LineWrapMode.NoWrap)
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

    def set_inputs(self, recipe: Recipe | None, target: Sequence[Polygon]) -> None:
        self.recipe = recipe
        self.target = list(target)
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
        recipe, target = self.recipe, list(self.target)
        doses, defocus = self.ranges()
        quality, tol = TIERS[self.cmb_quality.currentData()], self.sp_tol.value()
        self.btn_scan.setEnabled(False)
        self.lbl_status.setText(tr("win.running"))
        self._task = submit(lambda: _run(recipe, target, doses, defocus, quality, tol), self._on_done)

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
        rows = ((tr("win.m_drawn"), f"{drawn} nm"), (tr("win.m_printed"), f"{result.spec.cd_nominal:.1f} nm"),
                (tr("win.m_spec"), f"± {result.spec.tol_nm:.1f} nm"), (tr("win.m_mef"), mef_text),
                (tr("win.m_dof"), dof), (tr("win.m_el"), el), (tr("win.m_area"), area), (tr("win.m_focus"), best))
        body = "".join(f"<tr><td style='padding-right:10px'>{k}</td><td><b>{v}</b></td></tr>" for k, v in rows)
        return f"<table>{body}</table>"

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
        if self.scan is not None:
            self.txt.setHtml(self._metrics())


def _run(recipe: Recipe, target: Sequence[Polygon], doses: Sequence[float], defocus: Sequence[float],
         quality, tol: float) -> tuple[Scan, float | None]:
    """Worker side: the scan, then MEEF at the same probe (two extra renders)."""
    result = scan(recipe, target, doses=doses, defocuses=defocus, quality=quality, tol_pct=tol)
    delta = 0.05 * result.drawn_cd_nm if result.drawn_cd_nm else None
    return result, mef(recipe, target, probe=result.probe, quality=quality, delta_nm=delta)
