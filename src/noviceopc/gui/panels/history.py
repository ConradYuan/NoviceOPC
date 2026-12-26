"""The History tab: every correction step, what it bought, and a way back to any of them.

A step is one finished correction -- a drag released, a nudge, one auto-correction pass, a reset. The table says what
the placement error was at each step, the curve underneath says whether the correction is converging, and "compare"
outlines an earlier mask on the canvas so the difference is a picture rather than two numbers."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView,
    QGridLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..colors import epe_color
from ..history import History, Snapshot
from ..i18n import tr

COLUMNS = ("step", "label", "rms", "max")


class ConvergenceView(QWidget):
    """EPE rms per step, with the cursor and the comparison step marked."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.entries: tuple[Snapshot, ...] = ()
        self.index = -1
        self.ghost_index: int | None = None
        self.setMinimumHeight(90)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_state(self, entries: tuple[Snapshot, ...], index: int, ghost_index: int | None) -> None:
        self.entries, self.index, self.ghost_index = entries, index, ghost_index
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        text = palette.color(QPalette.ColorRole.WindowText)
        painter.fillRect(self.rect(), palette.color(QPalette.ColorRole.Base))
        if len(self.entries) < 2:
            painter.setPen(text)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("hist.curve_none"))
            return
        font = QFont(self.font())
        font.setPointSizeF(max(7.5, font.pointSizeF() - 1.0))
        painter.setFont(font)

        rect = QRectF(36.0, 8.0, max(40.0, self.width() - 36.0 - 10.0), max(30.0, self.height() - 8.0 - 18.0))
        values = [s.epe_rms for s in self.entries]
        top = max(max(values), 1e-9)

        def px(i: int) -> float:
            return rect.left() + i / (len(values) - 1) * rect.width()

        def py(v: float) -> float:
            return rect.bottom() - v / top * rect.height()

        faint = QColor(text)
        faint.setAlpha(60)
        painter.setPen(QPen(faint, 1.0))
        painter.drawLine(QPointF(rect.left(), rect.bottom()), QPointF(rect.right(), rect.bottom()))
        painter.drawLine(QPointF(rect.left(), rect.top()), QPointF(rect.left(), rect.bottom()))
        painter.setPen(text)
        painter.drawText(QRectF(0.0, rect.top() - 4.0, 32.0, 13.0), Qt.AlignmentFlag.AlignRight,
                         f"{top:.1f}")
        painter.drawText(QRectF(0.0, rect.bottom() - 9.0, 32.0, 13.0), Qt.AlignmentFlag.AlignRight, "0")

        painter.setPen(QPen(QColor(90, 160, 240), 1.8))
        painter.drawPolyline(QPolygonF([QPointF(px(i), py(v)) for i, v in enumerate(values)]))
        for i, value in enumerate(values):
            if i == self.ghost_index:
                painter.setPen(QPen(QColor(255, 120, 200), 1.4, Qt.PenStyle.DashDotLine))
                painter.drawLine(QPointF(px(i), rect.top()), QPointF(px(i), rect.bottom()))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(epe_color(value))
            painter.drawEllipse(QPointF(px(i), py(value)), 4.0 if i == self.index else 2.4,
                                4.0 if i == self.index else 2.4)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(text)
        painter.drawText(QRectF(rect.left(), rect.bottom() + 3.0, rect.width(), 13.0), Qt.AlignmentFlag.AlignCenter,
                         tr("hist.curve_axis"))


class HistoryPanel(QWidget):
    """Reads a :class:`History`; every action is a request, the window is what owns the engine."""

    undoRequested = Signal()
    redoRequested = Signal()
    restoreRequested = Signal(int)         # index of the step to go back to
    ghostRequested = Signal(object)        # index of the step to compare against, or None to stop comparing

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.entries: tuple[Snapshot, ...] = ()
        self.index = -1
        self.ghost_index: int | None = None

        self.lbl_hint = QLabel(self)
        self.lbl_hint.setWordWrap(True)
        self.btn_undo = QPushButton(self)
        self.btn_redo = QPushButton(self)
        self.btn_restore = QPushButton(self)
        self.btn_ghost = QPushButton(self)
        self.btn_undo.clicked.connect(self.undoRequested.emit)
        self.btn_redo.clicked.connect(self.redoRequested.emit)
        self.btn_restore.clicked.connect(lambda: self.restoreRequested.emit(self._current_row()))
        self.btn_ghost.clicked.connect(self._toggle_ghost)
        # Two rows, not one: "Go to this step" and "Compare with this step" are long in English, and a lesson page
        # gives this panel half a window -- a single row then squeezed the last button until its text was cut off.
        # Undo/redo stay together; jumping and comparing, which act on the selected row, stay together.
        buttons = QGridLayout()
        buttons.setHorizontalSpacing(6)
        buttons.setVerticalSpacing(6)
        buttons.addWidget(self.btn_undo, 0, 0)
        buttons.addWidget(self.btn_redo, 0, 1)
        buttons.addWidget(self.btn_restore, 1, 0)
        buttons.addWidget(self.btn_ghost, 1, 1)
        buttons.setColumnStretch(2, 1)              # the spare width goes right, not into four wide buttons

        self.table = QTableWidget(0, len(COLUMNS), self)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._sync_buttons)

        self.curve = ConvergenceView(self)
        self.lbl_ghost = QLabel(self)
        self.lbl_ghost.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(self.lbl_hint)
        layout.addLayout(buttons)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.curve)
        layout.addWidget(self.lbl_ghost)
        self.retranslate()

    # ------------------------------------------------------------------ state
    def set_history(self, history: History, ghost_index: int | None) -> None:
        self.entries, self.index, self.ghost_index = history.entries, history.index, ghost_index
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.entries))
        for row, snapshot in enumerate(self.entries):
            cells = (str(row), snapshot.label.render(), f"{snapshot.epe_rms:.2f}", f"{snapshot.epe_max:.2f}")
            for column, value in enumerate(cells):
                item = QTableWidgetItem(value)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.table.setItem(row, column, item)
        self.table.blockSignals(False)
        if 0 <= self.index < self.table.rowCount():
            self.table.selectRow(self.index)
        self.curve.set_state(self.entries, self.index, ghost_index)
        self._sync_buttons()
        self._sync_ghost_label()

    def _current_row(self) -> int:
        return self.table.currentRow()

    def _toggle_ghost(self) -> None:
        row = self._current_row()
        self.ghostRequested.emit(None if row < 0 or row == self.ghost_index else row)

    def _sync_buttons(self) -> None:
        row = self._current_row()
        self.btn_undo.setEnabled(self.index > 0)
        self.btn_redo.setEnabled(0 <= self.index < len(self.entries) - 1)
        self.btn_restore.setEnabled(row >= 0 and row != self.index)
        self.btn_ghost.setEnabled(row >= 0)
        self.btn_ghost.setText(tr("hist.ghost_off") if row == self.ghost_index else tr("hist.ghost_on"))

    def _sync_ghost_label(self) -> None:
        """Say which step the dashed outline on the canvas belongs to -- or that there is none."""
        self.lbl_ghost.setText(tr("hist.ghost_on_now").format(n=self.ghost_index) if self.ghost_index is not None
                               else tr("hist.ghost_none"))

    # ------------------------------------------------------------------ text
    def _relabel(self) -> None:
        """Re-render the action column from the snapshots, which hold the pieces rather than the sentence."""
        for row, snapshot in enumerate(self.entries):
            item = self.table.item(row, 1)
            if item is not None:
                item.setText(snapshot.label.render())

    def retranslate(self) -> None:
        self.lbl_hint.setText(tr("hist.hint"))
        self.btn_undo.setText(tr("hist.undo"))
        self.btn_redo.setText(tr("hist.redo"))
        self.btn_restore.setText(tr("hist.restore"))
        self.table.setHorizontalHeaderLabels([tr(f"hist.col.{name}") for name in COLUMNS])
        self._relabel()
        self._sync_ghost_label()
        self._sync_buttons()
        self.curve.update()
