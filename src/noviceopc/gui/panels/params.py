"""The Parameters tab: scanner optics, illumination (shape + preview), sampling readouts, the resist threshold and
the node presets.

The widgets are the source of truth for what the user typed; the window pushes an engine's state into them with
:meth:`sync` and applies what they say back onto the engine when a signal fires. The source form shows only the
parameters the selected illumination kind reads (the list is `process.source.KIND_FIELDS`, shared with anything else
that has to agree) and updates the pupil-plane preview as the numbers move."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...preview import PreviewEngine
from ...process import NODES, Node, Optics, node_matching, resist_threshold
from ...process.source import (
    KIND_DEFAULTS,
    KIND_FIELDS,
    KINDS,
    PIXEL_N,
    PIXEL_N_MAX,
    PIXEL_N_MIN,
    Source,
    as_source,
    default_pixels,
    pixel_n_of,
    resample_pixels,
)
from ...process.source_io import read_source_map, write_source_map
from ..i18n import language, tr
from .source_view import SourceView

SOURCE_KINDS = KINDS
REANCHOR_DELAY_MS = 600        # how long to wait after the last optics edit before re-anchoring the threshold
PIXEL_SETTLE_MS = 500          # freeform painting: re-image once the brush has been still for this long
FORM_WIDTH = 520               # the form stops here instead of stretching a four-digit number across the tab

FIELD_LABELS = {
    "sigma": "param.sigma",
    "sigma_in": "param.sigma_in",
    "sigma_out": "param.sigma_out",
    "opening_deg": "param.opening",
    "orientation": "param.orientation",
    "rotate_deg": "param.rotate",
    "poles": "param.poles",
    "center_sigma": "param.center_sigma",
    "aspect": "param.aspect",
}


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
    notice = Signal(str)               # transient status line (source file loaded / exported)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        # The form keeps a readable width at the top left of the tab. Stretched across the whole dock, a value sat
        # 700 px away from its label and the pupil preview floated in a wide empty row.
        scroll.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        host = QWidget(scroll)
        host.setMaximumWidth(FORM_WIDTH)
        form = QFormLayout(host)
        form.setContentsMargins(8, 8, 8, 8)
        scroll.setWidget(host)
        outer.addWidget(scroll)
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
        self.sp_sigma = _spin(self, 0.0, 1.0, 0.01, 3)
        self.sp_sigma_in = _spin(self, 0.0, 1.0, 0.01, 3)
        self.sp_sigma_out = _spin(self, 0.0, 1.0, 0.01, 3)
        self.sp_opening = _spin(self, 1.0, 360.0, 5.0, 1)
        self.sp_rotate = _spin(self, 0.0, 360.0, 5.0, 1)
        self.cmb_orientation = QComboBox(self)
        self.cmb_orientation.addItem("", "x")
        self.cmb_orientation.addItem("", "y")
        self.sp_poles = QSpinBox(self)
        self.sp_poles.setRange(2, 16)
        self.sp_poles.setValue(4)
        self.sp_poles.setKeyboardTracking(False)
        self.sp_center = _spin(self, 0.0, 1.0, 0.01, 3)
        self.sp_aspect = _spin(self, 0.1, 1.0, 0.05, 2)
        self.sp_sigma.setValue(0.5)
        self.sp_sigma_in.setValue(0.5)
        self.sp_sigma_out.setValue(0.8)
        self.sp_opening.setValue(30.0)
        self.sp_rotate.setValue(0.0)
        self.sp_center.setValue(0.0)
        self.sp_aspect.setValue(1.0)
        self.sp_n_image = _spin(self, 1.0, 2.0, 0.01, 2)
        self.sp_defocus = _spin(self, -300.0, 300.0, 5.0, 1)
        self.sp_threshold = _spin(self, 0.02, 0.98, 0.01, 3)
        self.lbl_pitch = QLabel(self)
        self.lbl_pixel = QLabel(self)
        self.lbl_margin = QLabel(self)
        self.btn_reanchor = QPushButton(self)
        self.source_view = SourceView(self)
        self.lbl_source_note = QLabel(self)
        self.lbl_source_note.setWordWrap(True)
        self.lbl_pixel_note = QLabel(self)
        self.lbl_pixel_note.setWordWrap(True)
        self.sp_pixel_grid = QSpinBox(self)
        self.sp_pixel_grid.setRange(PIXEL_N_MIN, PIXEL_N_MAX)
        self.sp_pixel_grid.setSingleStep(2)
        self.sp_pixel_grid.setValue(PIXEL_N)
        self.sp_pixel_grid.setKeyboardTracking(False)
        self.sp_brush = _spin(self, 0.0, 1.0, 0.05, 2)
        self.sp_brush.setValue(1.0)
        self.btn_load_source = QPushButton(self)
        self.btn_save_source = QPushButton(self)
        source_file_row = QWidget(self)
        file_buttons = QHBoxLayout(source_file_row)
        file_buttons.setContentsMargins(0, 0, 0, 0)
        file_buttons.addWidget(self.btn_load_source)
        file_buttons.addWidget(self.btn_save_source)
        self._pixels: tuple[float, ...] = default_pixels()

        self._field_widgets: dict[str, QWidget] = {
            "sigma": self.sp_sigma,
            "sigma_in": self.sp_sigma_in,
            "sigma_out": self.sp_sigma_out,
            "opening_deg": self.sp_opening,
            "orientation": self.cmb_orientation,
            "rotate_deg": self.sp_rotate,
            "poles": self.sp_poles,
            "center_sigma": self.sp_center,
            "aspect": self.sp_aspect,
        }

        def add(key: str, widget: QWidget) -> None:
            label = QLabel(self)
            self._labels[key] = label
            form.addRow(label, widget)

        add("node", self.cmb_node)
        add("wavelength", self.sp_wavelength)
        add("na", self.sp_na)
        add("source", self.cmb_source)
        form.addRow(self.source_view)
        form.addRow(self.lbl_source_note)
        form.addRow(self.lbl_pixel_note)
        for field in FIELD_LABELS:
            add(field, self._field_widgets[field])
        add("pixel_grid", self.sp_pixel_grid)
        add("brush", self.sp_brush)
        add("source_file", source_file_row)
        add("n_image", self.sp_n_image)
        add("defocus", self.sp_defocus)
        add("threshold", self.sp_threshold)
        add("pitch", self.lbl_pitch)
        add("pixel", self.lbl_pixel)
        add("margin", self.lbl_margin)
        form.addRow(self.btn_reanchor)

        for w in (self.sp_wavelength, self.sp_na, self.sp_opening, self.sp_rotate, self.sp_center,
                  self.sp_aspect, self.sp_n_image, self.sp_defocus):
            w.valueChanged.connect(lambda _v: self._on_any_edited())
        self.sp_poles.valueChanged.connect(lambda _v: self._on_any_edited())
        self.sp_sigma.valueChanged.connect(lambda _v: self._on_any_edited())
        self.sp_sigma_in.valueChanged.connect(self._on_sigma_in)
        self.sp_sigma_out.valueChanged.connect(self._on_sigma_out)
        self.cmb_orientation.currentIndexChanged.connect(lambda _i: self._on_any_edited())
        self.cmb_source.currentIndexChanged.connect(self._on_kind_changed)
        self.source_view.pixelsEdited.connect(self._on_pixels_edited)
        self.source_view.editCommitted.connect(self._on_pixels_committed)
        self.source_view.set_brush(self.sp_brush.value())
        self.sp_brush.valueChanged.connect(lambda value: self.source_view.set_brush(float(value)))
        self.sp_pixel_grid.valueChanged.connect(self._on_pixel_grid_changed)
        self.btn_load_source.clicked.connect(lambda: self.load_source_file())
        self.btn_save_source.clicked.connect(lambda: self.save_source_file())
        self.cmb_node.currentIndexChanged.connect(lambda _i: self.nodeChosen.emit(self.cmb_node.currentData()))
        self.sp_threshold.valueChanged.connect(self.thresholdEdited.emit)
        self.btn_reanchor.clicked.connect(self.reanchorRequested.emit)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(REANCHOR_DELAY_MS)
        self._timer.timeout.connect(self.reanchorRequested.emit)
        # Painting cells only moves the preview; the kernel rebuild (and the anchor that follows it) is expensive, so
        # it waits until the brush stops instead of running on every click or mouse release.
        self._pixel_timer = QTimer(self)
        self._pixel_timer.setSingleShot(True)
        self._pixel_timer.setInterval(PIXEL_SETTLE_MS)
        self._pixel_timer.timeout.connect(self._on_pixel_settled)
        self._interactive = True
        self._sync_rows()

    # ------------------------------------------------------------------ state
    def _current_source(self) -> Source:
        kind = self.cmb_source.currentData() or "conventional"
        if kind not in KINDS:
            kind = "conventional"
        s_in, s_out = self.sp_sigma_in.value(), self.sp_sigma_out.value()
        if s_in > s_out:
            s_in, s_out = s_out, s_in
        pixels = self._pixels
        n_wanted = int(self.sp_pixel_grid.value())
        if pixel_n_of(pixels) != n_wanted:
            pixels = resample_pixels(pixels, n_wanted) if pixel_n_of(pixels) >= 2 else default_pixels(n_wanted)
        return Source(kind=kind, sigma=self.sp_sigma.value(), sigma_in=s_in, sigma_out=s_out,
                      opening_deg=self.sp_opening.value(), orientation=self.cmb_orientation.currentData() or "x",
                      rotate_deg=self.sp_rotate.value(), poles=int(self.sp_poles.value()),
                      center_sigma=self.sp_center.value(), aspect=self.sp_aspect.value(), pixels=pixels)

    def optics(self) -> Optics:
        return Optics(self.sp_wavelength.value(), self.sp_na.value(), self._current_source(), self.sp_n_image.value(),
                      self.sp_defocus.value())

    def sync(self, engine: PreviewEngine) -> None:
        """Show what `engine` was built with, without any of it looking like a user edit."""
        self._pixel_timer.stop()
        src = as_source(engine.imager.source)
        if src.kind == "pixel" and src.pixel_n >= 2:
            self._pixels = tuple(float(v) for v in src.pixels)
        elif pixel_n_of(self._pixels) < 2:
            self._pixels = default_pixels(PIXEL_N)
        self._inputs(blocked=True)
        self.sp_wavelength.setValue(engine.imager.wavelength)
        self.sp_na.setValue(engine.imager.na)
        kind = src.kind if src.kind in KINDS else "conventional"
        self.cmb_source.setCurrentIndex(SOURCE_KINDS.index(kind))
        self.sp_sigma.setValue(src.sigma)
        # Conventional, Gaussian and pixel sources do not read sigma_in/out; leave the last ring the user had alone
        # instead of overwriting sigma_out with conventional's sigma (which made the first switch to annular a
        # zero-width ring).
        if kind in ("conventional", "gaussian", "pixel"):
            if self.sp_sigma_in.value() >= self.sp_sigma_out.value():
                self.sp_sigma_in.setValue(0.5)
                self.sp_sigma_out.setValue(0.8)
        else:
            self.sp_sigma_in.setValue(min(src.sigma_in, src.sigma_out))
            self.sp_sigma_out.setValue(max(src.sigma_in, src.sigma_out))
        self.sp_opening.setValue(src.opening_deg)
        self.cmb_orientation.setCurrentIndex(max(0, self.cmb_orientation.findData(src.orientation)))
        self.sp_rotate.setValue(src.rotate_deg % 360.0)
        self.sp_poles.setValue(int(src.poles))
        self.sp_center.setValue(src.center_sigma)
        self.sp_aspect.setValue(src.aspect if 0.1 <= src.aspect <= 1.0 else 1.0)
        self.sp_pixel_grid.setValue(pixel_n_of(self._pixels) or PIXEL_N)
        self.sp_n_image.setValue(engine.imager.n_image)
        self.sp_defocus.setValue(engine.imager.defocus_nm)
        self.sp_threshold.setValue(resist_threshold(engine.pm))
        self.source_view.set_source(src)
        self.sync_readouts(engine)
        self._sync_rows()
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
        self._interactive = on
        self.cmb_node.setEnabled(on)
        if not on:
            self._pixel_timer.stop()

    def schedule_reanchor(self) -> None:
        """The anchored threshold is only valid for the optics it was computed with -- focus excepted, since the anchor
        is defined at nominal focus -- so re-anchor once typing settles."""
        self._timer.start()

    def cancel_reanchor(self) -> None:
        self._timer.stop()

    # ------------------------------------------------------------------ edits
    def _on_any_edited(self) -> None:
        self._pixel_timer.stop()                    # an immediate edit already carries the painted pixels
        self._refresh_preview()
        self.opticsEdited.emit()

    def _on_sigma_in(self, value: float) -> None:
        out = self.sp_sigma_out.value()
        if value >= out:
            if value < 1.0:
                self.sp_sigma_out.blockSignals(True)
                self.sp_sigma_out.setValue(min(1.0, value + 0.01))
                self.sp_sigma_out.blockSignals(False)
            else:                               # 1.0 leaves no room below the pupil edge: keep 0.99
                self.sp_sigma_in.blockSignals(True)
                self.sp_sigma_in.setValue(max(0.0, out - 0.01))
                self.sp_sigma_in.blockSignals(False)
        self._on_any_edited()

    def _on_sigma_out(self, value: float) -> None:
        if value <= self.sp_sigma_in.value():
            if value > 0.0:
                self.sp_sigma_in.blockSignals(True)
                self.sp_sigma_in.setValue(max(0.0, value - 0.01))
                self.sp_sigma_in.blockSignals(False)
            else:
                self.sp_sigma_out.blockSignals(True)
                self.sp_sigma_out.setValue(0.01)
                self.sp_sigma_out.blockSignals(False)
        self._on_any_edited()

    def _on_kind_changed(self, _index: int) -> None:
        self._pixel_timer.stop()
        kind = self.cmb_source.currentData()
        for field, value in KIND_DEFAULTS.get(kind, {}).items():
            widget = self._field_widgets.get(field)
            if isinstance(widget, QSpinBox):
                widget.blockSignals(True)
                widget.setValue(int(value))
                widget.blockSignals(False)
            elif isinstance(widget, QDoubleSpinBox):
                widget.blockSignals(True)
                widget.setValue(float(value))
                widget.blockSignals(False)
        if kind == "pixel":
            n = int(self.sp_pixel_grid.value())
            if pixel_n_of(self._pixels) != n:
                self._pixels = resample_pixels(self._pixels, n) if pixel_n_of(self._pixels) >= 2 \
                    else default_pixels(n)
        self._sync_rows()
        self._on_any_edited()

    def _arm_pixel_timer(self) -> None:
        if self._interactive:
            self._pixel_timer.start()

    def _on_pixel_grid_changed(self, value: int) -> None:
        n = int(value)
        if pixel_n_of(self._pixels) != n:
            self._pixels = resample_pixels(self._pixels, n) if pixel_n_of(self._pixels) >= 2 \
                else default_pixels(n)
        self.source_view.set_source(self._current_source())
        self._arm_pixel_timer()

    def _on_pixels_edited(self) -> None:
        if self.source_view.source is not None:
            self._pixels = tuple(float(v) for v in self.source_view.source.pixels)
            self._arm_pixel_timer()                  # restart: each further cell pushes the recompute out

    def _on_pixels_committed(self) -> None:
        if self._pixel_timer.isActive():
            self._pixel_timer.start()               # count the settle time from the mouse release, not the last cell

    def _on_pixel_settled(self) -> None:
        if self._interactive:
            self.opticsEdited.emit()

    def load_source_file(self, path: str | None = None) -> None:
        """Read a source map file (.src / .csv / .txt / .json) and switch the source to that pixel grid."""
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, tr("source.import"), "",
                                                  "Source maps (*.src *.csv *.txt *.dat *.json);;All files (*)")
        if not path:
            return
        try:
            source = read_source_map(path)
        except Exception as exc:                     # noqa: BLE001 - a bad file is reported, not raised
            QMessageBox.warning(self, tr("source.import"), tr("msg.source_load_failed").format(path=path, error=exc))
            return
        self._pixel_timer.stop()
        self._timer.stop()
        self._pixels = tuple(float(v) for v in source.pixels)
        self._inputs(blocked=True)
        self.cmb_source.setCurrentIndex(SOURCE_KINDS.index("pixel"))
        self.sp_pixel_grid.setValue(source.pixel_n)
        self._inputs(blocked=False)
        self._sync_rows()
        self.source_view.set_source(source)
        self.opticsEdited.emit()
        self.notice.emit(tr("msg.source_loaded").format(path=path, n=source.pixel_n))

    def save_source_file(self, path: str | None = None) -> None:
        """Write the current source (pixel grid as it is; analytic kinds sampled at cell centres) to a map file."""
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, tr("source.export"), "source.src",
                                                  "Source map (*.src);;CSV (*.csv);;Text (*.txt);;JSON (*.json)")
        if not path:
            return
        try:
            n = write_source_map(path, self._current_source())
        except Exception as exc:                     # noqa: BLE001 - a bad path is reported, not raised
            QMessageBox.warning(self, tr("source.export"), tr("msg.source_save_failed").format(path=path, error=exc))
            return
        self.notice.emit(tr("msg.source_saved").format(path=path, n=n))

    def _refresh_preview(self) -> None:
        self.source_view.set_source(self._current_source())

    def _sync_rows(self) -> None:
        kind = self.cmb_source.currentData() or "conventional"
        visible = set(KIND_FIELDS.get(kind, ()))
        for field, widget in self._field_widgets.items():
            on = field in visible
            widget.setVisible(on)
            label = self._labels.get(field)
            if label is not None:
                label.setVisible(on)
        self.lbl_pixel_note.setVisible(kind == "pixel")
        for key, widget in (("pixel_grid", self.sp_pixel_grid), ("brush", self.sp_brush)):
            widget.setVisible(kind == "pixel")
            label = self._labels.get(key)
            if label is not None:
                label.setVisible(kind == "pixel")
        self._update_note()

    def _update_note(self) -> None:
        self.lbl_source_note.setText(tr("source.hint"))
        self.lbl_pixel_note.setText(tr("source.pixel_hint"))

    def _inputs(self, blocked: bool) -> None:
        for w in (self.sp_wavelength, self.sp_na, self.sp_sigma, self.sp_sigma_in, self.sp_sigma_out,
                  self.sp_opening, self.sp_rotate, self.sp_poles, self.sp_center, self.sp_aspect,
                  self.sp_pixel_grid, self.sp_brush, self.cmb_orientation, self.sp_n_image, self.sp_defocus,
                  self.sp_threshold, self.cmb_source):
            w.blockSignals(blocked)

    # ------------------------------------------------------------------ text
    def retranslate(self) -> None:
        lang = language()
        for key, label in self._labels.items():
            label.setText(tr(f"param.{key}") if key not in FIELD_LABELS else tr(FIELD_LABELS[key]))
        self.btn_reanchor.setText(tr("param.reanchor"))
        self.btn_load_source.setText(tr("source.import"))
        self.btn_save_source.setText(tr("source.export"))
        for i, kind in enumerate(SOURCE_KINDS):
            self.cmb_source.setItemText(i, tr(f"src.{kind}"))
        for i, value in enumerate(("x", "y")):
            self.cmb_orientation.setItemText(i, tr(f"orient.{value}"))
        self.cmb_node.setItemText(0, tr("node.custom"))
        for i, node in enumerate(NODES, start=1):
            self.cmb_node.setItemText(i, node.title[lang])
            self.cmb_node.setItemData(i, node.summary[lang], Qt.ItemDataRole.ToolTipRole)
        self._update_note()
