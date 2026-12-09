"""The Layers tab: which layers of the layout are drawn, and which of them the simulation prints.

Two independent switches per layer, the way a mask viewer works:

* **visible** -- purely a view setting. A hidden layer is not drawn, and its fragments cannot be picked or dragged.
* **simulate** -- a process setting. Every layer ticked here is rasterised into the same mask, so the aerial image, the
  printed contour and the EPE are computed for all of them together.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...kernel.geometry import Polygon
from ..i18n import tr

Layer = tuple[int, int]
COLUMNS = ("layer", "datatype", "polygons", "visible", "simulate")
_SIMULATE = 4
_VISIBLE = 3


class LayersPanel(QWidget):
    """One row per (layer, datatype). Reports edits; it never touches the engine itself."""

    visibilityChanged = Signal()
    simulationChanged = Signal()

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
        self._keys: list[Layer] = []

    # ------------------------------------------------------------------ state
    def set_layers(self, layers: dict[Layer, list[Polygon]], visible: set[Layer], simulated: set[Layer]) -> None:
        """Rebuild the table for a new layout. Emits nothing: the caller is the one changing things."""
        self._keys = sorted(layers)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._keys))
        for row, key in enumerate(self._keys):
            self._fill(row, key, len(layers[key]), key in visible, key in simulated)
        self.table.blockSignals(False)

    def visible(self) -> set[Layer]:
        return {key for row, key in enumerate(self._keys) if self._checked(row, _VISIBLE)}

    def simulated(self) -> set[Layer]:
        return {key for row, key in enumerate(self._keys) if self._checked(row, _SIMULATE)}

    def _fill(self, row: int, key: Layer, count: int, visible: bool, simulated: bool) -> None:
        for column, text in ((0, str(key[0])), (1, str(key[1])), (2, str(count))):
            item = QTableWidgetItem(text)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(row, column, item)
        for column, on in ((_VISIBLE, visible), (_SIMULATE, simulated)):
            item = QTableWidgetItem()
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            self.table.setItem(row, column, item)

    def _checked(self, row: int, column: int) -> bool:
        item = self.table.item(row, column)
        return item is not None and item.checkState() == Qt.CheckState.Checked

    def _on_item(self, item: QTableWidgetItem) -> None:
        if item.column() == _SIMULATE:
            self.simulationChanged.emit()
        elif item.column() == _VISIBLE:
            self.visibilityChanged.emit()

    # ------------------------------------------------------------------ text
    def retranslate(self) -> None:
        self.lbl_hint.setText(tr("layer.hint"))
        self.table.setHorizontalHeaderLabels([tr(f"layer.col.{name}") for name in COLUMNS])
