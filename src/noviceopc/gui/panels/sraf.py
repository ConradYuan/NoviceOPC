"""The SRAF tab: pick an assist-feature form, set its parameters and place assists beside the target.

Forms and their numeric parameters come from :data:`noviceopc.process.sraf.SRAF_FORMS`; adding a form in the process
layer makes a selector entry and a row set appear here without touching the window. The panel only emits
`placeAssistsRequested(form, params)` -- the window runs the placement on its worker thread and owns the layer
bookkeeping (assist layer choice, rollback when the field would be too large, status messages)."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...process.sraf import SRAF_FORM_KEYS, SRAF_FORMS, SrafParam
from ..i18n import tr

Spin = QDoubleSpinBox | QSpinBox


class SrafPanel(QWidget):
    """Assist-form selector + its parameter form + the place button."""

    placeAssistsRequested = Signal(str, object)      # form key, {parameter: value}

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        host = QWidget(scroll)
        layout = QVBoxLayout(host)
        layout.setContentsMargins(8, 8, 8, 8)
        scroll.setWidget(host)
        outer.addWidget(scroll)

        self.lbl_hint = QLabel(host)
        self.lbl_hint.setWordWrap(True)
        layout.addWidget(self.lbl_hint)

        form_row = QFormLayout()
        self.lbl_form = QLabel(host)
        self.cmb_form = QComboBox(host)
        for key in SRAF_FORM_KEYS:
            self.cmb_form.addItem(key, key)
        form_row.addRow(self.lbl_form, self.cmb_form)
        layout.addLayout(form_row)

        field_host = QWidget(host)
        fields = QFormLayout(field_host)
        fields.setContentsMargins(0, 0, 0, 0)
        self._labels: dict[tuple[str, str], QLabel] = {}
        self._spins: dict[tuple[str, str], Spin] = {}
        self._rows: dict[str, list[tuple[QLabel, Spin]]] = {key: [] for key in SRAF_FORM_KEYS}
        for form in SRAF_FORM_KEYS:
            for spec in SRAF_FORMS[form]:
                label = QLabel(field_host)
                spin = _make_spin(field_host, spec)
                fields.addRow(label, spin)
                self._labels[(form, spec.key)] = label
                self._spins[(form, spec.key)] = spin
                self._rows[form].append((label, spin))
        layout.addWidget(field_host)

        self.lbl_form_hint = QLabel(host)
        self.lbl_form_hint.setWordWrap(True)
        layout.addWidget(self.lbl_form_hint)

        self.btn_sraf = QPushButton(host)
        self.btn_sraf.clicked.connect(lambda: self.placeAssistsRequested.emit(self.form(), self.params()))
        layout.addWidget(self.btn_sraf)
        layout.addStretch(1)

        self.cmb_form.currentIndexChanged.connect(lambda _i: self._sync_rows())
        self._sync_rows()

    # ------------------------------------------------------------------ state
    def form(self) -> str:
        return str(self.cmb_form.currentData())

    def spin(self, form: str, key: str) -> Spin:
        """The widget for one form parameter (used by tests and by callers that want to preset a value)."""
        return self._spins[(form, key)]

    def params(self) -> dict[str, float | int]:
        form = self.form()
        out: dict[str, float | int] = {}
        for spec in SRAF_FORMS[form]:
            value = self._spins[(form, spec.key)].value()
            out[spec.key] = int(value) if spec.integer else float(value)
        return out

    def set_form(self, form: str) -> None:
        self.cmb_form.setCurrentIndex(max(0, self.cmb_form.findData(form)))

    def set_interactive(self, on: bool) -> None:
        """Lock the tab while an engine is being prepared or assists are being placed."""
        self.setEnabled(on)

    def _sync_rows(self) -> None:
        current = self.form()
        for form, rows in self._rows.items():
            for label, spin in rows:
                visible = form == current
                label.setVisible(visible)
                spin.setVisible(visible)
        self.lbl_form_hint.setText(tr(f"sraf.hint.{current}"))

    # ------------------------------------------------------------------ text
    def retranslate(self) -> None:
        self.lbl_hint.setText(tr("sraf.hint"))
        self.lbl_form.setText(tr("sraf.form"))
        for i, key in enumerate(SRAF_FORM_KEYS):
            self.cmb_form.setItemText(i, tr(f"sraf.form.{key}"))
        for (_form, key), label in self._labels.items():
            label.setText(tr(f"sraf.param.{key}"))
        self.btn_sraf.setText(tr("sraf.place"))
        self._sync_rows()


def _make_spin(parent: QWidget, spec: SrafParam) -> Spin:
    if spec.integer:
        int_spin = QSpinBox(parent)
        int_spin.setRange(int(spec.minimum), int(spec.maximum))
        int_spin.setSingleStep(int(spec.step))
        int_spin.setValue(int(spec.default))
        int_spin.setKeyboardTracking(False)
        return int_spin
    float_spin = QDoubleSpinBox(parent)
    float_spin.setRange(spec.minimum, spec.maximum)
    float_spin.setSingleStep(spec.step)
    float_spin.setDecimals(1)
    float_spin.setSuffix(" nm")
    float_spin.setValue(spec.default)
    float_spin.setKeyboardTracking(False)
    return float_spin
