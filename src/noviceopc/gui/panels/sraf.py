"""The SRAF tab: a table of assist-feature rules, all active at once.

Each row is a :class:`noviceopc.process.sraf.SrafRule` with `type`, `space`, `width`, `sraf_width`, `length` and
`extension`. Rows can be added and removed; pressing Place emits `placeAssistsRequested(rules)` and the window runs the
multi-rule engine on its worker thread. The panel owns only the widgets -- layer choice, rollback and status messages
stay with the window."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QComboBox,
    QDoubleSpinBox,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ...process.sraf import SRAF_TYPES, SrafRule, rule_defaults
from ..i18n import tr

COLUMNS = ("type", "space", "width", "sraf_width", "length", "extension", "remove")
FIELDS = ("space", "width", "sraf_width", "length", "extension")
SPIN_SPECS: dict[str, tuple[float, float, float]] = {
    "space": (1.0, 1000.0, 5.0),
    "width": (0.0, 5000.0, 5.0),
    "sraf_width": (1.0, 1000.0, 2.0),
    "length": (0.0, 10000.0, 10.0),
    "extension": (-500.0, 500.0, 5.0),
}
CELL_PAD = 8                 # breathing room around a cell widget, in pixels


@dataclass
class _RuleRow:
    combo: QComboBox
    spins: dict[str, QDoubleSpinBox]
    button: QPushButton
    kind: str


class SrafPanel(QWidget):
    """Rule table + Add / Place buttons."""

    placeAssistsRequested = Signal(object)      # list[SrafRule]
    clearAssistsRequested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 6, 4, 6)
        self.lbl_hint = QLabel(self)
        self.lbl_hint.setWordWrap(True)
        layout.addWidget(self.lbl_hint)

        self.table = QTableWidget(0, len(COLUMNS), self)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        layout.addWidget(self.table, 1)

        buttons = QVBoxLayout()
        self.btn_add = QPushButton(self)
        self.btn_add.clicked.connect(lambda: self.add_rule())
        self.btn_sraf = QPushButton(self)
        self.btn_sraf.clicked.connect(lambda: self.placeAssistsRequested.emit(self.rules()))
        self.btn_clear = QPushButton(self)
        self.btn_clear.clicked.connect(self.clearAssistsRequested.emit)
        buttons.addWidget(self.btn_add)
        buttons.addWidget(self.btn_sraf)
        buttons.addWidget(self.btn_clear)
        layout.addLayout(buttons)

        self._rows: list[_RuleRow] = []
        self.add_rule()

    # ------------------------------------------------------------------ state
    def rules(self) -> list[SrafRule]:
        """The table's rules. Text still sitting in a spin box editor is committed first: the boxes turn keyboard
        tracking off, so a typed value is not in ``value()`` until the editor is interpreted (Enter / focus out)."""
        out: list[SrafRule] = []
        for row in self._rows:
            values: dict[str, float] = {}
            for field in FIELDS:
                spin = row.spins[field]
                spin.interpretText()
                values[field] = float(spin.value())
            out.append(SrafRule(type=str(row.combo.currentData()), space=values["space"], width=values["width"],
                                sraf_width=values["sraf_width"], length=values["length"],
                                extension=values["extension"]))
        return out

    def add_rule(self, rule: SrafRule | None = None) -> None:
        """Append one editable rule row (defaults to a bar rule matching every target width)."""
        rule = rule_defaults("bar") if rule is None else rule
        row = self.table.rowCount()
        self.table.insertRow(row)
        combo = QComboBox(self)
        for key in SRAF_TYPES:
            combo.addItem(key, key)
        combo.setCurrentIndex(max(0, combo.findData(rule.type)))
        combo.setToolTip(tr("sraf.tip.type"))
        spins: dict[str, QDoubleSpinBox] = {}
        for column, field in enumerate(FIELDS, start=1):
            low, high, step = SPIN_SPECS[field]
            spin = QDoubleSpinBox(self)
            spin.setRange(low, high)
            spin.setSingleStep(step)
            spin.setDecimals(1)
            spin.setKeyboardTracking(False)
            spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)   # arrows stole the room the value needs
            spin.setValue(float(getattr(rule, field)))
            spin.setToolTip(tr(f"sraf.tip.{field}"))
            spins[field] = spin
            self.table.setCellWidget(row, column, spin)
        button = QPushButton("×", self)
        button.setToolTip(tr("sraf.remove"))
        button.setFixedWidth(26)
        self.table.setCellWidget(row, 0, combo)
        self.table.setCellWidget(row, len(COLUMNS) - 1, button)
        editor = _RuleRow(combo, spins, button, rule.type)
        self._rows.append(editor)
        combo.currentIndexChanged.connect(lambda _i, ed=editor: self._on_type_changed(ed))
        button.clicked.connect(lambda _checked=False, ed=editor: self._remove_row(ed))
        self.table.scrollToBottom()
        self._fit_columns()

    def _fit_columns(self) -> None:
        """Widen each column to its header text and the widest cell widget: a fixed 54 px column clipped "150.0"."""
        metrics = self.table.horizontalHeader().fontMetrics()
        for column, name in enumerate(COLUMNS):
            width = metrics.horizontalAdvance(tr(f"sraf.col.{name}")) + 2 * CELL_PAD
            for row in range(self.table.rowCount()):
                widget = self.table.cellWidget(row, column)
                if widget is not None:
                    width = max(width, widget.sizeHint().width() + CELL_PAD)
            self.table.setColumnWidth(column, width)

    def set_rules(self, rules: list[SrafRule]) -> None:
        """Replace the whole table (used by tests and programmatic callers)."""
        while self._rows:
            self._remove_row(self._rows[-1])
        for rule in rules:
            self.add_rule(rule)

    def _remove_row(self, editor: _RuleRow) -> None:
        if editor not in self._rows:
            return
        row = self._rows.index(editor)
        self._rows.pop(row)
        self.table.removeRow(row)

    def _on_type_changed(self, editor: _RuleRow) -> None:
        new_kind = str(editor.combo.currentData())
        if new_kind == editor.kind:
            return
        old_defaults, new_defaults = rule_defaults(editor.kind), rule_defaults(new_kind)
        for field, spin in editor.spins.items():
            spin.interpretText()
            if abs(spin.value() - float(getattr(old_defaults, field))) < 1e-9:
                spin.setValue(float(getattr(new_defaults, field)))
        editor.kind = new_kind

    def set_interactive(self, on: bool) -> None:
        """Lock the tab while an engine is being prepared or rules are being placed."""
        self.setEnabled(on)

    # ------------------------------------------------------------------ text
    def retranslate(self) -> None:
        self.lbl_hint.setText(tr("sraf.hint"))
        self.table.setHorizontalHeaderLabels([tr(f"sraf.col.{name}") for name in COLUMNS])
        for column, name in enumerate(COLUMNS):
            header = self.table.horizontalHeaderItem(column)
            if header is not None and name != "remove":
                header.setToolTip(tr(f"sraf.tip.{name}"))
        for row in self._rows:
            row.combo.setToolTip(tr("sraf.tip.type"))
            for field, spin in row.spins.items():
                spin.setToolTip(tr(f"sraf.tip.{field}"))
            row.button.setToolTip(tr("sraf.remove"))
        self._fit_columns()
        self.btn_add.setText(tr("sraf.add"))
        self.btn_sraf.setText(tr("sraf.place"))
        self.btn_clear.setText(tr("sraf.clear"))
