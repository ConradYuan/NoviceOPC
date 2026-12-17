"""The Parameters tab: scanner optics, illumination, sampling readouts, the resist threshold and the node presets.

The widgets are the source of truth for what the user typed; the window pushes an engine's state into them with
:meth:`sync` and applies what they say back onto the engine when a signal fires."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QFormLayout, QLabel, QPushButton, QWidget

from ...kernel.optics import Source
from ...preview import PreviewEngine
from ...process import NODES, Node, Optics, node_matching, resist_threshold
from ..i18n import language, tr

SOURCE_KINDS = ("conventional", "annular", "dipole", "quasar")
REANCHOR_DELAY_MS = 600        # how long to wait after the last optics edit before re-anchoring the threshold


def _spin(parent: QWidget, lo: float, hi: float, step: float, decimals: int) -> QDoubleSpinBox:
    s = QDoubleSpinBox(parent)
    s.setRange(lo, hi)
    s.setSingleStep(step)
    s.setDecimals(decimals)
    s.setKeyboardTracking(False)
    return s


class ParamsPanel(QWidget):
    """The form. Emits what changed; the window decides what to do about it."""

    opticsEdited = Signal()            # wavelength / NA / source / immersion index / defocus
    thresholdEdited = Signal(float)
    nodeChosen = Signal(str)           # a node key; 'custom' never gets here
    reanchorRequested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        form = QFormLayout(self)
        self._labels: dict[str, QLabel] = {}

        self.cmb_node = QComboBox(self)
        self.cmb_node.addItem("", "custom")
        for node in NODES:
            self.cmb_node.addItem(node.key, node.key)
        self.sp_wavelength = _spin(self, 10.0, 500.0, 1.0, 1)
        self.sp_na = _spin(self, 0.30, 1.60, 0.01, 3)
        self.cmb_source = QComboBox(self)
        for kind in SOURCE_KINDS:
            self.cmb_source.addItem(kind, kind)
        self.sp_sigma_in = _spin(self, 0.0, 1.0, 0.01, 3)
        self.sp_sigma_out = _spin(self, 0.0, 1.0, 0.01, 3)
        self.sp_n_image = _spin(self, 1.0, 2.0, 0.01, 2)
        self.sp_defocus = _spin(self, -300.0, 300.0, 5.0, 1)
        self.sp_threshold = _spin(self, 0.02, 0.98, 0.01, 3)
        self.lbl_pitch = QLabel(self)
        self.lbl_pixel = QLabel(self)
        self.lbl_margin = QLabel(self)
        self.btn_reanchor = QPushButton(self)

        rows = [("node", self.cmb_node), ("wavelength", self.sp_wavelength), ("na", self.sp_na),
                ("source", self.cmb_source), ("sigma_in", self.sp_sigma_in), ("sigma_out", self.sp_sigma_out),
                ("n_image", self.sp_n_image), ("defocus", self.sp_defocus), ("threshold", self.sp_threshold),
                ("pitch", self.lbl_pitch), ("pixel", self.lbl_pixel), ("margin", self.lbl_margin)]
        for key, widget in rows:
            label = QLabel(self)
            self._labels[key] = label
            form.addRow(label, widget)
        form.addRow(self.btn_reanchor)

        for w in (self.sp_wavelength, self.sp_na, self.sp_sigma_in, self.sp_sigma_out, self.sp_n_image,
                  self.sp_defocus):
            w.valueChanged.connect(lambda _v: self.opticsEdited.emit())
        self.cmb_source.currentIndexChanged.connect(lambda _i: self.opticsEdited.emit())
        self.cmb_node.currentIndexChanged.connect(lambda _i: self.nodeChosen.emit(self.cmb_node.currentData()))
        self.sp_threshold.valueChanged.connect(self.thresholdEdited.emit)
        self.btn_reanchor.clicked.connect(self.reanchorRequested.emit)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(REANCHOR_DELAY_MS)
        self._timer.timeout.connect(self.reanchorRequested.emit)

    # ------------------------------------------------------------------ state
    def optics(self) -> Optics:
        kind = self.cmb_source.currentData()
        s_in, s_out = self.sp_sigma_in.value(), self.sp_sigma_out.value()
        if kind == "conventional":
            source = Source.conventional(s_out)
        elif kind == "annular":
            source = Source.annular(s_in, s_out)
        elif kind == "dipole":
            source = Source.dipole(s_in, s_out)
        else:
            source = Source.quasar(s_in, s_out)
        return Optics(self.sp_wavelength.value(), self.sp_na.value(), source, self.sp_n_image.value(),
                      self.sp_defocus.value())

    def sync(self, engine: PreviewEngine) -> None:
        """Show what `engine` was built with, without any of it looking like a user edit."""
        src = engine.imager.source
        self._inputs(blocked=True)
        self.sp_wavelength.setValue(engine.imager.wavelength)
        self.sp_na.setValue(engine.imager.na)
        self.cmb_source.setCurrentIndex(SOURCE_KINDS.index(src.kind if src.kind in SOURCE_KINDS else "conventional"))
        self.sp_sigma_in.setValue(src.sigma_in)
        self.sp_sigma_out.setValue(src.sigma_out if src.kind != "conventional" else src.sigma)
        self.sp_n_image.setValue(engine.imager.n_image)
        self.sp_defocus.setValue(engine.imager.defocus_nm)
        self.sp_threshold.setValue(resist_threshold(engine.pm))
        self.sync_readouts(engine)
        self._inputs(blocked=False)
        self.show_node(node_matching(engine.imager))

    def sync_readouts(self, engine: PreviewEngine) -> None:
        """The values that follow from the optics and the grid rather than being typed in."""
        self.lbl_pitch.setText(f"{engine.imager.cutoff_pitch_dense:.1f}")
        self.lbl_pixel.setText(f"{engine.grid.pixel:g}")
        self.lbl_margin.setText(f"{engine.pm.margin:g}")

    def show_node(self, node: Node | None) -> None:
        """Show which preset the optics come from, without the selection itself applying anything."""
        self.cmb_node.blockSignals(True)
        self.cmb_node.setCurrentIndex(0 if node is None else 1 + NODES.index(node))
        self.cmb_node.blockSignals(False)

    def set_threshold(self, value: float) -> None:
        """Type a threshold in from outside; fires `thresholdEdited` like any other edit."""
        self.sp_threshold.setValue(value)

    def threshold(self) -> float:
        return self.sp_threshold.value()

    def set_interactive(self, on: bool) -> None:
        """Lock the node combo while an engine is being built, so nothing can ask for a second one."""
        self.cmb_node.setEnabled(on)

    def schedule_reanchor(self) -> None:
        """The anchored threshold is only valid for the optics it was computed with -- focus excepted, since the anchor
        is defined at nominal focus -- so re-anchor once typing settles."""
        self._timer.start()

    def cancel_reanchor(self) -> None:
        self._timer.stop()

    def _inputs(self, blocked: bool) -> None:
        for w in (self.sp_wavelength, self.sp_na, self.sp_sigma_in, self.sp_sigma_out, self.sp_n_image,
                  self.sp_defocus, self.sp_threshold, self.cmb_source):
            w.blockSignals(blocked)

    # ------------------------------------------------------------------ text
    def retranslate(self) -> None:
        lang = language()
        for key, label in self._labels.items():
            label.setText(tr(f"param.{key}"))
        self.btn_reanchor.setText(tr("param.reanchor"))
        for i, kind in enumerate(SOURCE_KINDS):
            self.cmb_source.setItemText(i, tr(f"src.{kind}"))
        self.cmb_node.setItemText(0, tr("node.custom"))
        for i, node in enumerate(NODES, start=1):
            self.cmb_node.setItemText(i, node.title[lang])
            self.cmb_node.setItemData(i, node.summary[lang], Qt.ItemDataRole.ToolTipRole)
