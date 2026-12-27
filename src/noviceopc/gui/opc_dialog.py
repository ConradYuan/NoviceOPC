"""The auto OPC dialog: choose a stage and options, load an opc.json, run the kernel on the worker thread.

The dialog owns the widgets and the worker; the window owns the layout. The run goes through
:func:`noviceopc.process.correct_opc` with an :class:`OPCOptions` built here -- the same structure
``noviceopc opc --config`` reads; the inverse stage uses the process-layer ILT driver with its own preset.
Progress arrives through ``OPCOptions.progress``; returning False from it (the Stop button) cancels at the next
iteration."""
from __future__ import annotations

import copy
import threading
from collections.abc import Sequence

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..kernel.geometry import Polygon
from ..kernel.opc.common import OPCOptions, OPCResult, ProcessModel
from ..process import correct_opc, default_opc_options
from ..process.ilt import ILT_DEFAULTS, to_ilt_options
from ..process.opc_config import read_opc_config, write_opc_config
from .i18n import tr
from .loader import Task, submit

STAGES = ("rule", "model", "inverse")


class AutoOpcDialog(QDialog):
    """Modal settings form with a progress bar, Stop and the kernel running on the thread pool."""

    tick = Signal(str, int, float, float)       # emitted from the worker: stage, iteration, rms, max

    def __init__(self, parent: QWidget | None, target: Sequence[Polygon], model: ProcessModel,
                 initial: OPCOptions | None = None, *, config_path: str | None = None,
                 has_assists: bool = False):
        super().__init__(parent)
        self.setWindowTitle(tr("opc.title"))
        self.setModal(True)
        self._target = list(target)
        self._model = model
        self.options: OPCOptions = copy.deepcopy(initial) if initial is not None else default_opc_options()
        self.options.inverse = to_ilt_options(self.options.inverse)
        self.config_path = config_path
        self._has_assists = has_assists
        self._task: Task | None = None
        self._cancel = threading.Event()
        self._running = False
        self._pending_clean: OPCOptions | None = None
        self.opc_result: OPCResult | None = None
        self.opc_options: OPCOptions | None = None

        layout = QVBoxLayout(self)
        self.lbl_hint = QLabel(self)
        self.lbl_hint.setWordWrap(True)
        layout.addWidget(self.lbl_hint)

        form = QFormLayout()
        self.lbl_stage = QLabel(self)
        self.cmb_stage = QComboBox(self)
        for key in STAGES:
            self.cmb_stage.addItem(tr(f"opc.stage.{key}"), key)
        form.addRow(self.lbl_stage, self.cmb_stage)
        self.chk_sraf = QCheckBox(self)
        form.addRow("", self.chk_sraf)
        self.lbl_max_iter = QLabel(self)
        self.sp_max_iter = QSpinBox(self)
        self.sp_max_iter.setRange(1, 1000)
        self.sp_max_iter.setKeyboardTracking(False)
        form.addRow(self.lbl_max_iter, self.sp_max_iter)
        self.lbl_tol = QLabel(self)
        self.sp_tol = QDoubleSpinBox(self)
        self.sp_tol.setRange(0.0, 100.0)
        self.sp_tol.setDecimals(2)
        self.sp_tol.setSingleStep(0.1)
        self.sp_tol.setSuffix(" nm")
        self.sp_tol.setKeyboardTracking(False)
        form.addRow(self.lbl_tol, self.sp_tol)
        self.lbl_inverse_iter = QLabel(self)
        self.sp_inverse_iter = QSpinBox(self)
        self.sp_inverse_iter.setRange(1, 2000)
        self.sp_inverse_iter.setKeyboardTracking(False)
        form.addRow(self.lbl_inverse_iter, self.sp_inverse_iter)
        self.lbl_inverse_tol = QLabel(self)
        self.sp_inverse_tol = self._nm_spin(0.1, 50.0, decimals=2)
        form.addRow(self.lbl_inverse_tol, self.sp_inverse_tol)
        self.lbl_inverse_pixel = QLabel(self)
        self.sp_inverse_pixel = self._nm_spin(1.0, 50.0, decimals=1)
        self.sp_inverse_pixel.setRange(1.0, 50.0)
        form.addRow(self.lbl_inverse_pixel, self.sp_inverse_pixel)
        self.lbl_inverse_step = QLabel(self)
        self.sp_inverse_step = QDoubleSpinBox(self)
        self.sp_inverse_step.setRange(0.01, 1.0)
        self.sp_inverse_step.setDecimals(2)
        self.sp_inverse_step.setSingleStep(0.05)
        self.sp_inverse_step.setKeyboardTracking(False)
        form.addRow(self.lbl_inverse_step, self.sp_inverse_step)
        self.lbl_inverse_min_feature = QLabel(self)
        self.sp_inverse_min_feature = self._nm_spin(2.0, 200.0)
        form.addRow(self.lbl_inverse_min_feature, self.sp_inverse_min_feature)
        self.lbl_min_width = QLabel(self)
        self.sp_min_width = self._nm_spin(5.0, 5000.0)
        form.addRow(self.lbl_min_width, self.sp_min_width)
        self.lbl_min_space = QLabel(self)
        self.sp_min_space = self._nm_spin(5.0, 5000.0)
        form.addRow(self.lbl_min_space, self.sp_min_space)
        self.lbl_max_bias = QLabel(self)
        self.sp_max_bias = self._nm_spin(5.0, 500.0)
        form.addRow(self.lbl_max_bias, self.sp_max_bias)
        self.lbl_grid = QLabel(self)
        self.sp_grid = self._nm_spin(0.5, 100.0, decimals=2)
        form.addRow(self.lbl_grid, self.sp_grid)
        layout.addLayout(form)
        self.lbl_inverse_note = QLabel(self)
        self.lbl_inverse_note.setWordWrap(True)
        layout.addWidget(self.lbl_inverse_note)

        config_row = QHBoxLayout()
        self.lbl_config_title = QLabel(self)
        self.lbl_config = QLabel(self)
        self.lbl_config.setWordWrap(True)
        self.btn_load = QPushButton(self)
        self.btn_save = QPushButton(self)
        config_row.addWidget(self.lbl_config_title)
        config_row.addWidget(self.lbl_config, 1)
        config_row.addWidget(self.btn_load)
        config_row.addWidget(self.btn_save)
        layout.addLayout(config_row)

        self.lbl_assist_note = QLabel(self)
        self.lbl_assist_note.setWordWrap(True)
        layout.addWidget(self.lbl_assist_note)

        self.progress = QProgressBar(self)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)
        self.lbl_status = QLabel(self)
        layout.addWidget(self.lbl_status)

        buttons = QHBoxLayout()
        self.btn_run = QPushButton(self)
        self.btn_stop = QPushButton(self)
        self.btn_close = QPushButton(self)
        buttons.addWidget(self.btn_run)
        buttons.addWidget(self.btn_stop)
        buttons.addStretch(1)
        buttons.addWidget(self.btn_close)
        layout.addLayout(buttons)

        self.btn_load.clicked.connect(self._load_config)
        self.btn_save.clicked.connect(self._save_config)
        self.btn_run.clicked.connect(self.start)
        self.btn_stop.clicked.connect(self._request_cancel)
        self.btn_close.clicked.connect(self.reject)
        self.btn_stop.setEnabled(False)
        self.cmb_stage.currentIndexChanged.connect(lambda _i: self._on_stage_changed())
        self.tick.connect(self._on_tick)

        self._retranslate()
        self._sync_widgets()

    # ------------------------------------------------------------------ construction helpers
    def _nm_spin(self, step: float, high: float, decimals: int = 1) -> QDoubleSpinBox:
        spin = QDoubleSpinBox(self)
        spin.setRange(0.0, high)
        spin.setDecimals(decimals)
        spin.setSingleStep(step)
        spin.setSuffix(" nm")
        spin.setKeyboardTracking(False)
        return spin

    def _retranslate(self) -> None:
        self.lbl_hint.setText(tr("opc.hint"))
        self.lbl_stage.setText(tr("opc.stage"))
        self.chk_sraf.setText(tr("opc.sraf"))
        self.lbl_max_iter.setText(tr("opc.max_iter"))
        self.lbl_tol.setText(tr("opc.tol"))
        self.lbl_inverse_iter.setText(tr("opc.inverse_iter"))
        self.lbl_inverse_tol.setText(tr("opc.inverse_tol"))
        self.lbl_inverse_pixel.setText(tr("opc.inverse_pixel"))
        self.lbl_inverse_step.setText(tr("opc.inverse_step"))
        self.lbl_inverse_min_feature.setText(tr("opc.inverse_min_feature"))
        self.lbl_inverse_note.setText(tr("opc.inverse_note"))
        self.lbl_min_width.setText(tr("opc.mrc_min_width"))
        self.lbl_min_space.setText(tr("opc.mrc_min_space"))
        self.lbl_max_bias.setText(tr("opc.mrc_max_bias"))
        self.lbl_grid.setText(tr("opc.mrc_grid"))
        self.lbl_config_title.setText(tr("opc.config"))
        self.btn_load.setText(tr("opc.load"))
        self.btn_save.setText(tr("opc.save"))
        self.btn_run.setText(tr("opc.run"))
        self.btn_stop.setText(tr("opc.stop"))
        self.btn_close.setText(tr("opc.close"))
        self.lbl_assist_note.setText(tr("opc.assist_note"))
        self.lbl_assist_note.setVisible(self._has_assists)
        self._refresh_config_label()
        if not self._running:
            self.lbl_status.setText(tr("opc.ready"))

    def _refresh_config_label(self) -> None:
        self.lbl_config.setText(self.config_path or tr("opc.config.none"))

    # ------------------------------------------------------------------ state
    def _sync_widgets(self) -> None:
        opts = self.options
        stage = next((s for s in opts.stages if s in STAGES), "model")
        self.cmb_stage.setCurrentIndex(max(0, self.cmb_stage.findData(stage)))
        self.chk_sraf.setChecked("sraf" in opts.stages)
        self.sp_max_iter.setValue(int(opts.model.max_iter))
        self.sp_tol.setValue(float(opts.model.tol))
        self.sp_inverse_iter.setValue(int(opts.inverse.iterations))
        self.sp_inverse_tol.setValue(float(getattr(opts.inverse, "tol", ILT_DEFAULTS.tol)))
        self.sp_inverse_pixel.setValue(float(opts.inverse.pixel))
        self.sp_inverse_step.setValue(float(opts.inverse.step))
        self.sp_inverse_min_feature.setValue(float(opts.inverse.min_feature))
        self.sp_min_width.setValue(float(opts.mrc.min_width))
        self.sp_min_space.setValue(float(opts.mrc.min_space))
        self.sp_max_bias.setValue(float(opts.mrc.max_bias))
        self.sp_grid.setValue(float(opts.mrc.grid))
        self._on_stage_changed()

    def _on_stage_changed(self) -> None:
        stage = self.cmb_stage.currentData()
        model = stage == "model"
        inverse = stage == "inverse"
        self.sp_max_iter.setEnabled(model and not self._running)
        self.sp_tol.setEnabled(model and not self._running)
        for spin in (self.sp_inverse_iter, self.sp_inverse_tol, self.sp_inverse_pixel, self.sp_inverse_step,
                     self.sp_inverse_min_feature):
            spin.setEnabled(inverse and not self._running)
        self.lbl_inverse_note.setVisible(inverse)

    def collect_options(self) -> OPCOptions:
        """The options the widgets describe: the loaded base (all other fields preserved) with these fields applied."""
        spins: tuple[QDoubleSpinBox | QSpinBox, ...] = (
            self.sp_max_iter, self.sp_tol, self.sp_inverse_iter, self.sp_inverse_tol, self.sp_inverse_pixel,
            self.sp_inverse_step, self.sp_inverse_min_feature, self.sp_min_width, self.sp_min_space,
            self.sp_max_bias, self.sp_grid)
        for spin in spins:
            spin.interpretText()            # keyboard tracking is off: a typed value is not in value() until read
        opts = copy.deepcopy(self.options)
        stage = str(self.cmb_stage.currentData())
        opts.stages = ("sraf", stage) if self.chk_sraf.isChecked() else (stage,)
        opts.model.max_iter = int(self.sp_max_iter.value())
        opts.model.tol = float(self.sp_tol.value())
        inverse = to_ilt_options(opts.inverse)
        inverse.iterations = int(self.sp_inverse_iter.value())
        inverse.tol = float(self.sp_inverse_tol.value())
        inverse.pixel = float(self.sp_inverse_pixel.value())
        inverse.step = float(self.sp_inverse_step.value())
        inverse.min_feature = float(self.sp_inverse_min_feature.value())
        opts.inverse = inverse
        opts.mrc.min_width = float(self.sp_min_width.value())
        opts.mrc.min_space = float(self.sp_min_space.value())
        opts.mrc.max_bias = float(self.sp_max_bias.value())
        opts.mrc.grid = float(self.sp_grid.value())
        return opts

    # ------------------------------------------------------------------ config files
    def _load_config(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("opc.load"), "", "JSON (*.json);;All files (*)")
        if not path:
            return
        try:
            options = read_opc_config(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("opc.title"), tr("opc.load_failed").format(error=exc))
            return
        self.options = options
        self.config_path = path
        self._sync_widgets()
        self._refresh_config_label()
        self.lbl_status.setText(tr("opc.ready"))

    def _save_config(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("opc.save"), "opc.json", "JSON (*.json)")
        if not path:
            return
        options = self.collect_options()
        try:
            write_opc_config(path, options)
        except OSError as exc:
            QMessageBox.warning(self, tr("opc.title"), tr("opc.save_failed").format(error=exc))
            return
        self.options = options
        self.config_path = path
        self._refresh_config_label()

    # ------------------------------------------------------------------ run
    def start(self) -> None:
        if self._running:
            return
        clean = self.collect_options()
        self.options = clean
        options = copy.deepcopy(clean)
        self._cancel.clear()
        self.opc_result = None
        self.opc_options = None
        self._pending_clean = clean
        self._running = True
        stage = next(s for s in options.stages if s in STAGES)
        total = options.model.max_iter if stage == "model" else options.inverse.iterations if stage == "inverse" else 0
        self.progress.setVisible(True)
        if total > 0:
            self.progress.setRange(0, total)
            self.progress.setValue(0)
        else:
            self.progress.setRange(0, 0)
        self.lbl_status.setText(tr("opc.running").format(stage=stage))
        self._set_running_ui(True)

        def progress(kind: str, it: int, rms: float, mx: float) -> bool:
            self.tick.emit(kind, it, rms, mx)
            return not self._cancel.is_set()

        options.progress = progress
        target = list(self._target)
        model = self._model
        self._task = submit(lambda: correct_opc(target, model, options), self._on_done)

    def _set_running_ui(self, running: bool) -> None:
        for widget in (self.cmb_stage, self.chk_sraf, self.sp_max_iter, self.sp_tol, self.sp_inverse_iter,
                       self.sp_inverse_tol, self.sp_inverse_pixel, self.sp_inverse_step,
                       self.sp_inverse_min_feature, self.sp_min_width, self.sp_min_space, self.sp_max_bias,
                       self.sp_grid,
                       self.btn_load, self.btn_save, self.btn_run, self.btn_close):
            widget.setEnabled(not running)
        self.btn_stop.setEnabled(running)
        if not running:
            self._on_stage_changed()

    def _request_cancel(self) -> None:
        if not self._running:
            return
        self._cancel.set()
        self.btn_stop.setEnabled(False)
        self.lbl_status.setText(tr("opc.stopping"))

    def _on_tick(self, stage: str, it: int, rms: float, mx: float) -> None:
        if self.progress.maximum() > 0:
            self.progress.setValue(min(it + 1, self.progress.maximum()))
        self.lbl_status.setText(tr("opc.progress").format(stage=stage, it=it, rms=rms, mx=mx))

    def _on_done(self, result: object, error: Exception | None) -> None:
        self._task = None
        self._running = False
        self._set_running_ui(False)
        clean = self._pending_clean
        self._pending_clean = None
        if self._cancel.is_set():
            self.progress.setVisible(False)
            self.lbl_status.setText(tr("opc.cancelled"))
            return
        if error is not None:
            self.progress.setVisible(False)
            QMessageBox.warning(self, tr("opc.title"), tr("opc.failed").format(error=error))
            self.lbl_status.setText(tr("opc.ready"))
            return
        if not isinstance(result, OPCResult):
            self.progress.setVisible(False)
            self.lbl_status.setText(tr("opc.ready"))
            return
        self.opc_result = result
        self.opc_options = clean
        self.accept()

    # ------------------------------------------------------------------ window lifecycle
    def reject(self) -> None:
        if self._running:
            self._request_cancel()
            return
        super().reject()

    def closeEvent(self, event) -> None:
        if self._running:
            self._request_cancel()
            event.ignore()
            return
        super().closeEvent(event)
