"""The Layers tab: which layers of the layout are drawn, and what each one is to the simulation.

Three switches per layout layer, the way a mask viewer works:

* **visible** -- purely a view setting. A hidden layer is not drawn, and its fragments cannot be picked or dragged.
* **target** -- a process setting. Every layer ticked here is geometry that should print: it is fragmented, it drives
  the drag handles, and the EPE is measured against it.
* **assist** -- the other process setting, exclusive with target. Assist layers (SRAFs) are rasterised into the same
  mask and change the aerial image, but nothing is expected to print there: no fragments, no EPE. A layer is one or
  the other, never both, because "should print" and "must not print" cannot both be true.

Below the table sits the second group: the three things one simulation produces, each shown or hidden on its own.
Target and mask are outlines of the same geometry -- the mask is the target after the fragment shifts -- and the contour
is what that mask prints. They are display switches only; nothing about the process changes when one is off.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...kernel.geometry import Polygon
from ..i18n import tr

Layer = tuple[int, int]
COLUMNS = ("layer", "datatype", "polygons", "visible", "target", "assist")
_VISIBLE = 3
_SIMULATE = 4
_ASSIST = 5


class LayersPanel(QWidget):
    """One row per (layer, datatype). Reports edits; it never touches the engine itself."""

    visibilityChanged = Signal()
    simulationChanged = Signal()          # the target / assist split changed; both sets have to be read again
    resultLayersChanged = Signal(bool, bool, bool)      # (target, mask, contour) drawn
    placeAssistsRequested = Signal(float, float, int)   # bar width (nm), edge gap (nm), bars per edge

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        self.lbl_hint = QLabel(self)
        self.lbl_hint.setWordWrap(True)
        self.table = QTableWidget(0, len(COLUMNS), self)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._on_item)
        lay.addWidget(self.lbl_hint)
        lay.addWidget(self.table, 1)

        self.grp_results = QGroupBox(self)
        self.chk_target = QCheckBox(self)
        self.chk_mask = QCheckBox(self)
        self.chk_contour = QCheckBox(self)
        for chk in (self.chk_target, self.chk_mask, self.chk_contour):
            chk.setChecked(True)
            chk.toggled.connect(self._emit_results)
        row = QHBoxLayout()
        for chk in (self.chk_target, self.chk_mask, self.chk_contour):
            row.addWidget(chk)
        self.lbl_results_hint = QLabel(self)
        self.lbl_results_hint.setWordWrap(True)
        inner = QVBoxLayout(self.grp_results)
        inner.addLayout(row)
        inner.addWidget(self.lbl_results_hint)
        lay.addWidget(self.grp_results)

        self.grp_sraf = QGroupBox(self)
        self.lbl_sraf_width = QLabel(self)
        self.sp_sraf_width = QDoubleSpinBox(self)
        self.sp_sraf_width.setRange(8.0, 120.0)
        self.sp_sraf_width.setSuffix(" nm")
        self.sp_sraf_width.setValue(40.0)
        self.lbl_sraf_bars = QLabel(self)
        self.sp_sraf_bars = QSpinBox(self)
        self.sp_sraf_bars.setRange(1, 6)
        self.sp_sraf_bars.setValue(2)
        self.lbl_sraf_distance = QLabel(self)
        self.sp_sraf_distance = QDoubleSpinBox(self)
        self.sp_sraf_distance.setRange(40.0, 400.0)
        self.sp_sraf_distance.setSuffix(" nm")
        self.sp_sraf_distance.setValue(150.0)
        self.btn_sraf = QPushButton(self)
        self.btn_sraf.clicked.connect(lambda: self.placeAssistsRequested.emit(
            self.sp_sraf_width.value(), self.sp_sraf_distance.value(), self.sp_sraf_bars.value()))
        self.lbl_sraf_hint = QLabel(self)
        self.lbl_sraf_hint.setWordWrap(True)
        form = QGridLayout(self.grp_sraf)
        form.addWidget(self.lbl_sraf_width, 0, 0)
        form.addWidget(self.sp_sraf_width, 0, 1)
        form.addWidget(self.lbl_sraf_bars, 0, 2)
        form.addWidget(self.sp_sraf_bars, 0, 3)
        form.addWidget(self.lbl_sraf_distance, 1, 0)
        form.addWidget(self.sp_sraf_distance, 1, 1)
        form.addWidget(self.btn_sraf, 1, 2, 1, 2)
        form.addWidget(self.lbl_sraf_hint, 2, 0, 1, 4)
        lay.addWidget(self.grp_sraf)
        self._keys: list[Layer] = []

    # ------------------------------------------------------------------ state
    def set_layers(self, layers: dict[Layer, list[Polygon]], visible: set[Layer], simulated: set[Layer],
                   assists: set[Layer] | None = None) -> None:
        """Rebuild the table for a new layout. Emits nothing: the caller is the one changing things."""
        assists = assists or set()
        self._keys = sorted(layers)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._keys))
        for row, key in enumerate(self._keys):
            self._fill(row, key, len(layers[key]), key in visible, key in simulated, key in assists)
        self.table.blockSignals(False)

    def visible(self) -> set[Layer]:
        return {key for row, key in enumerate(self._keys) if self._checked(row, _VISIBLE)}

    def simulated(self) -> set[Layer]:
        return {key for row, key in enumerate(self._keys) if self._checked(row, _SIMULATE)}

    def assists(self) -> set[Layer]:
        return {key for row, key in enumerate(self._keys) if self._checked(row, _ASSIST)}

    def _fill(self, row: int, key: Layer, count: int, visible: bool, simulated: bool, assist: bool) -> None:
        for column, text in ((0, str(key[0])), (1, str(key[1])), (2, str(count))):
            item = QTableWidgetItem(text)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(row, column, item)
        for column, on in ((_VISIBLE, visible), (_SIMULATE, simulated), (_ASSIST, assist)):
            item = QTableWidgetItem()
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            self.table.setItem(row, column, item)

    def _checked(self, row: int, column: int) -> bool:
        item = self.table.item(row, column)
        return item is not None and item.checkState() == Qt.CheckState.Checked

    def result_layers(self) -> tuple[bool, bool, bool]:
        """Whether the target, the mask and the printed contour are drawn."""
        return self.chk_target.isChecked(), self.chk_mask.isChecked(), self.chk_contour.isChecked()

    def set_interactive(self, on: bool) -> None:
        """Lock the whole tab while an engine is being prepared: every switch here rebuilds the simulation."""
        self.setEnabled(on)

    def _emit_results(self) -> None:
        self.resultLayersChanged.emit(*self.result_layers())

    def _on_item(self, item: QTableWidgetItem) -> None:
        column = item.column()
        if column in (_SIMULATE, _ASSIST):
            # A layer is a target or an assist, never both: ticking one clears the other in the same row. The window
            # still has the last word (it refuses to leave zero target layers) and repaints the table if it disagrees.
            if item.checkState() == Qt.CheckState.Checked:
                sibling = self.table.item(item.row(), _ASSIST if column == _SIMULATE else _SIMULATE)
                if sibling is not None:
                    self.table.blockSignals(True)
                    sibling.setCheckState(Qt.CheckState.Unchecked)
                    self.table.blockSignals(False)
            self.simulationChanged.emit()
        elif column == _VISIBLE:
            self.visibilityChanged.emit()

    # ------------------------------------------------------------------ text
    def retranslate(self) -> None:
        self.lbl_hint.setText(tr("layer.hint"))
        self.table.setHorizontalHeaderLabels([tr(f"layer.col.{name}") for name in COLUMNS])
        for column, column_key in ((_SIMULATE, "target"), (_ASSIST, "assist")):
            header = self.table.horizontalHeaderItem(column)
            if header is not None:
                header.setToolTip(tr(f"layer.col.{column_key}_hint"))
        self.grp_results.setTitle(tr("layer.results"))
        self.chk_target.setText(tr("layer.target"))
        self.chk_mask.setText(tr("layer.mask"))
        self.chk_contour.setText(tr("layer.contour"))
        self.lbl_results_hint.setText(tr("layer.results_hint"))
        self.grp_sraf.setTitle(tr("layer.sraf"))
        self.lbl_sraf_width.setText(tr("layer.sraf_width"))
        self.lbl_sraf_distance.setText(tr("layer.sraf_distance"))
        self.lbl_sraf_bars.setText(tr("layer.sraf_bars"))
        self.btn_sraf.setText(tr("layer.sraf_place"))
        self.lbl_sraf_hint.setText(tr("layer.sraf_hint"))
