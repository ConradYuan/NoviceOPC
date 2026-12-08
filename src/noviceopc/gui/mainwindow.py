"""Main window: canvas, teaching guide, parameters, case library, glossary."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt, QThreadPool, QTimer
from PySide6.QtGui import QAction, QCloseEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..cases import CASES, Case, anchored_threshold, case_by_key, engine_for, is_anchored, prewarm
from ..kernel.geometry import Polygon
from ..kernel.layout import Library
from ..kernel.opc.common import ProcessModel
from ..kernel.optics import Imager, Source
from ..kernel.resist import ConstantThreshold
from ..preview import TIERS, PreviewEngine, Quality
from .canvas import MAX_BIAS, PreviewCanvas
from .guide import GLOSSARY, STEPS
from .i18n import LANGUAGES, language, set_language, tr
from .loader import Task, submit

AUTO_GAIN = 0.6            # ~ 1 / MEEF, the same gain the model-based OPC engine uses
MAX_GRID_PIXELS = 250_000   # refuse layouts that would make the preview unusable
SOURCE_KINDS = ("conventional", "annular", "dipole", "quasar")


def _build_engine(case: Case, quality: Quality) -> PreviewEngine:
    """Worker side of :meth:`MainWindow.load_case`. Touches no Qt object."""
    engine = engine_for(case, quality)
    engine.render()                     # fills the transmission cache, so the first paint on the GUI thread is cheap
    return engine


class MainWindow(QMainWindow):
    def __init__(self, case_key: str = "isolated_line", lang: str = "zh"):
        super().__init__()
        set_language(lang)
        self.case: Case | None = None
        self._pending: Case | None = None           # the case being loaded, while it is on the worker
        self._load_task: Task | None = None
        self._warm_task: Task | None = None
        self._closing = False
        self.canvas = PreviewCanvas(self)
        self.setCentralWidget(self.canvas)
        self.canvas.frameRendered.connect(self._on_frame)
        self.canvas.selectionChanged.connect(lambda _i: self._update_status())
        self._build_actions()
        self._build_toolbar()
        self._build_dock()
        self._build_status()
        self.retranslate()
        self.load_case(case_key)

    # ------------------------------------------------------------------ construction
    def _build_actions(self) -> None:
        self.act_open = QAction(self)
        self.act_save = QAction(self)
        self.act_quit = QAction(self)
        self.act_fit = QAction(self)
        self.act_about = QAction(self)
        self.act_edit = QAction(self)
        self.act_draw = QAction(self)
        self.act_reset = QAction(self)
        self.act_auto = QAction(self)
        self.act_edit.setCheckable(True)
        self.act_draw.setCheckable(True)
        self.act_edit.setChecked(True)
        self.act_open.triggered.connect(self.open_gds)
        self.act_save.triggered.connect(self.save_mask)
        self.act_quit.triggered.connect(self.close)
        self.act_fit.triggered.connect(self.canvas.fit)
        self.act_about.triggered.connect(self.about)
        self.act_edit.triggered.connect(lambda: self._set_mode("edit"))
        self.act_draw.triggered.connect(lambda: self._set_mode("draw"))
        self.act_reset.triggered.connect(self.reset_corrections)
        self.act_auto.triggered.connect(self.auto_step)

    def _build_toolbar(self) -> None:
        bar = QToolBar(self)
        bar.setMovable(False)
        self.addToolBar(bar)
        bar.addAction(self.act_open)
        bar.addAction(self.act_save)
        bar.addSeparator()
        bar.addAction(self.act_edit)
        bar.addAction(self.act_draw)
        bar.addAction(self.act_reset)
        bar.addAction(self.act_auto)
        bar.addAction(self.act_fit)
        bar.addSeparator()
        self.lbl_quality = QLabel(self)
        bar.addWidget(self.lbl_quality)
        self.cmb_quality = QComboBox(self)
        for name in TIERS:
            self.cmb_quality.addItem(name, name)
        self.cmb_quality.setCurrentIndex(list(TIERS).index("standard"))
        self.cmb_quality.currentIndexChanged.connect(self._on_quality)
        bar.addWidget(self.cmb_quality)
        self.lbl_language = QLabel(self)
        bar.addWidget(self.lbl_language)
        self.cmb_language = QComboBox(self)
        for lang in LANGUAGES:
            self.cmb_language.addItem(lang, lang)
        self.cmb_language.setCurrentIndex(LANGUAGES.index(language()))
        self.cmb_language.currentIndexChanged.connect(self._on_language)
        bar.addWidget(self.cmb_language)

        m_file = self.menuBar().addMenu("")
        m_file.addAction(self.act_open)
        m_file.addAction(self.act_save)
        m_file.addSeparator()
        m_file.addAction(self.act_quit)
        m_view = self.menuBar().addMenu("")
        m_view.addAction(self.act_fit)
        m_help = self.menuBar().addMenu("")
        m_help.addAction(self.act_about)
        self._menus = [m_file, m_view, m_help]

    def _build_dock(self) -> None:
        self.tabs = QTabWidget(self)
        self.tabs.setMinimumWidth(380)
        self._build_guide_tab()
        self._build_params_tab()
        self._build_cases_tab()
        self._build_glossary_tab()
        dock = QDockWidget(self)
        dock.setWidget(self.tabs)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable
                         | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        self._dock = dock

    def _build_guide_tab(self) -> None:
        w = QWidget(self.tabs)
        lay = QVBoxLayout(w)
        self.guide_index = 0
        self.lbl_step = QLabel(w)
        self.lbl_step.setStyleSheet("font-weight: 600;")
        self.txt_guide = QTextBrowser(w)
        self.txt_guide.setOpenExternalLinks(False)
        row = QVBoxLayout()
        self.btn_prev = QPushButton(w)
        self.btn_next = QPushButton(w)
        self.btn_do = QPushButton(w)
        self.btn_prev.clicked.connect(lambda: self._goto_step(self.guide_index - 1))
        self.btn_next.clicked.connect(lambda: self._goto_step(self.guide_index + 1))
        self.btn_do.clicked.connect(lambda: self._do_step(STEPS[self.guide_index].kind))
        row.addWidget(self.btn_do)
        row.addWidget(self.btn_prev)
        row.addWidget(self.btn_next)
        lay.addWidget(self.lbl_step)
        lay.addWidget(self.txt_guide, 1)
        lay.addLayout(row)
        self.tabs.addTab(w, "")

    def _build_params_tab(self) -> None:
        w = QWidget(self.tabs)
        form = QFormLayout(w)
        self._param_labels: dict[str, QLabel] = {}

        def spin(lo, hi, step, dec):
            s = QDoubleSpinBox(w)
            s.setRange(lo, hi)
            s.setSingleStep(step)
            s.setDecimals(dec)
            s.setKeyboardTracking(False)
            return s

        self.sp_wavelength = spin(100.0, 400.0, 1.0, 1)
        self.sp_na = spin(0.30, 1.60, 0.01, 3)
        self.cmb_source = QComboBox(w)
        for k in SOURCE_KINDS:
            self.cmb_source.addItem(k, k)
        self.sp_sigma_in = spin(0.0, 1.0, 0.01, 3)
        self.sp_sigma_out = spin(0.0, 1.0, 0.01, 3)
        self.sp_defocus = spin(-300.0, 300.0, 5.0, 1)
        self.sp_threshold = spin(0.02, 0.98, 0.01, 3)
        self.lbl_pixel = QLabel(w)
        self.lbl_margin = QLabel(w)
        self.btn_reanchor = QPushButton(w)

        for key, widget in [("wavelength", self.sp_wavelength), ("na", self.sp_na), ("source", self.cmb_source),
                            ("sigma_in", self.sp_sigma_in), ("sigma_out", self.sp_sigma_out),
                            ("defocus", self.sp_defocus), ("threshold", self.sp_threshold),
                            ("pixel", self.lbl_pixel), ("margin", self.lbl_margin)]:
            lbl = QLabel(w)
            self._param_labels[key] = lbl
            form.addRow(lbl, widget)
        form.addRow(self.btn_reanchor)

        for s in (self.sp_wavelength, self.sp_na, self.sp_sigma_in, self.sp_sigma_out, self.sp_defocus):
            s.valueChanged.connect(self._on_optics_changed)
        self.cmb_source.currentIndexChanged.connect(self._on_optics_changed)
        self.sp_threshold.valueChanged.connect(self._on_threshold_changed)
        self.btn_reanchor.clicked.connect(self._reanchor)
        self._anchor_timer = QTimer(self)
        self._anchor_timer.setSingleShot(True)
        self._anchor_timer.setInterval(600)
        self._anchor_timer.timeout.connect(self._reanchor)
        self.tabs.addTab(w, "")

    def _build_cases_tab(self) -> None:
        w = QWidget(self.tabs)
        lay = QVBoxLayout(w)
        self.lbl_case_list = QLabel(w)
        self.lst_cases = QListWidget(w)
        for c in CASES:
            self.lst_cases.addItem(QListWidgetItem(c.key))
        self.lst_cases.setCurrentRow(0)
        self.lst_cases.currentRowChanged.connect(self._on_case_row)
        self.txt_case = QTextBrowser(w)
        self.btn_load = QPushButton(w)
        self.btn_load.clicked.connect(lambda: self.load_case(CASES[self.lst_cases.currentRow()].key))
        self.lst_cases.itemDoubleClicked.connect(lambda _i: self.btn_load.click())
        lay.addWidget(self.lbl_case_list)
        lay.addWidget(self.lst_cases)
        lay.addWidget(self.txt_case, 1)
        lay.addWidget(self.btn_load)
        self.tabs.addTab(w, "")

    def _build_glossary_tab(self) -> None:
        self.tbl_glossary = QTableWidget(len(GLOSSARY), 2, self.tabs)
        self.tbl_glossary.verticalHeader().setVisible(False)
        self.tbl_glossary.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_glossary.setWordWrap(True)
        self.tabs.addTab(self.tbl_glossary, "")

    def _build_status(self) -> None:
        self.lbl_grid = QLabel(self)
        self.lbl_frame = QLabel(self)
        self.lbl_epe = QLabel(self)
        self.lbl_selected = QLabel(self)
        self.lbl_hint = QLabel(self)
        self.progress = QProgressBar(self)
        self.progress.setRange(0, 0)                 # indeterminate: the anchor simulation reports no progress
        self.progress.setMaximumWidth(180)
        self.progress.setVisible(False)
        for lbl in (self.lbl_grid, self.lbl_frame, self.lbl_epe, self.lbl_selected):
            self.statusBar().addWidget(lbl)
        self.statusBar().addPermanentWidget(self.progress)
        self.statusBar().addPermanentWidget(self.lbl_hint)

    # ------------------------------------------------------------------ text
    def retranslate(self) -> None:
        lang = language()
        self.setWindowTitle(tr("app.title"))
        for menu, key in zip(self._menus, ("menu.file", "menu.view", "menu.help"), strict=True):
            menu.setTitle(tr(key))
        for act, key in [(self.act_open, "action.open_gds"), (self.act_save, "action.save_mask"),
                         (self.act_quit, "action.quit"), (self.act_fit, "action.fit"),
                         (self.act_about, "action.about"), (self.act_edit, "tool.edit"),
                         (self.act_draw, "tool.draw"), (self.act_reset, "action.reset"),
                         (self.act_auto, "action.auto")]:
            act.setText(tr(key))
        self.lbl_quality.setText(tr("label.quality"))
        self.lbl_language.setText(tr("label.language"))
        for i, name in enumerate(TIERS):
            self.cmb_quality.setItemText(i, tr(f"quality.{name}"))
        for i, kind in enumerate(SOURCE_KINDS):
            self.cmb_source.setItemText(i, tr(f"src.{kind}"))
        self.lbl_case_list.setText(tr("case.list"))
        self.btn_load.setText(tr("case.load"))
        self.btn_reanchor.setText(tr("param.reanchor"))
        self.btn_prev.setText(tr("guide.prev"))
        self.btn_next.setText(tr("guide.next"))
        self.btn_do.setText(tr("guide.do"))
        for i, key in enumerate(("tab.guide", "tab.params", "tab.cases", "tab.glossary")):
            self.tabs.setTabText(i, tr(key))
        for key, lbl in self._param_labels.items():
            lbl.setText(tr(f"param.{key}"))
        self.lbl_hint.setText(tr("status.hint"))
        self.tbl_glossary.setHorizontalHeaderLabels([tr("glossary.term"), tr("glossary.meaning")])
        for row, (term, meaning) in enumerate(GLOSSARY):
            self.tbl_glossary.setItem(row, 0, QTableWidgetItem(term[lang]))
            self.tbl_glossary.setItem(row, 1, QTableWidgetItem(meaning[lang]))
        self.tbl_glossary.resizeColumnToContents(0)
        for row in range(len(CASES)):
            self.lst_cases.item(row).setText(CASES[row].title[lang])
        self._on_case_row(self.lst_cases.currentRow())
        self._goto_step(self.guide_index)
        self._update_status()

    # ------------------------------------------------------------------ cases and parameters
    def _eng(self) -> PreviewEngine:
        return self.canvas._eng()

    def _case(self) -> Case:
        if self.case is None:
            raise RuntimeError("no case loaded")
        return self.case

    @property
    def busy(self) -> bool:
        """True while a case is being prepared on the worker thread."""
        return self._load_task is not None

    @property
    def warming(self) -> bool:
        """True while the anchor simulations of the not-yet-opened cases run in the background."""
        return self._warm_task is not None

    def load_case(self, key: str) -> None:
        """Switch case without freezing the window: the 0.7-2 s anchor simulation runs off the GUI thread."""
        if self.busy or self._closing:
            return
        case = case_by_key(key)
        quality = TIERS[self.cmb_quality.currentData()]
        self._pending = case
        self._set_busy(case)
        self._load_task = submit(lambda: _build_engine(case, quality), self._on_case_loaded)

    def _on_case_loaded(self, engine: PreviewEngine | None, error: Exception | None) -> None:
        case, self._pending, self._load_task = self._pending, None, None
        if case is None or self._closing:
            return
        self._set_busy(None)
        if engine is None:
            QMessageBox.warning(self, tr("case.load"), tr("msg.case_failed").format(key=case.key, error=error))
            return
        self.case = case
        self.canvas.set_engine(engine)
        self._sync_params()
        self.canvas.render_now()
        self._warm()

    def _warm(self) -> None:
        """Anchor every case the user has not opened yet, so the next switch costs a first render instead of 1-2 s."""
        if self.warming or self._closing or all(is_anchored(c) for c in CASES):
            return
        self._warm_task = submit(lambda: prewarm(stop=lambda: self._closing), self._on_warmed)

    def _on_warmed(self, _result: object, error: Exception | None) -> None:
        self._warm_task = None
        if error is not None and not self._closing:
            self.statusBar().showMessage(tr("msg.warm_failed").format(error=error), 5000)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._closing = True
        QThreadPool.globalInstance().waitForDone(5000)   # a worker must not outlive the signal object it reports to
        super().closeEvent(event)

    def _set_busy(self, case: Case | None) -> None:
        """Announce that a case is being prepared, and lock the controls that would act on the one still on screen."""
        busy = case is not None
        self.progress.setVisible(busy)
        self.canvas.busy_text = tr("status.loading").format(name=case.title[language()]) if case else None
        self.canvas.update()
        for w in (self.canvas, self.lst_cases, self.btn_load, self.btn_do, self.act_reset, self.act_auto,
                  self.act_save, self.act_fit):
            w.setEnabled(not busy)
        if busy:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            self.statusBar().showMessage(self.canvas.busy_text or "")
        else:
            QApplication.restoreOverrideCursor()
            self.statusBar().clearMessage()

    def _set_target(self, polys: list[Polygon]) -> None:
        eng = self._eng()
        grid = eng.pm.grid_for(polys)
        if grid.nx * grid.ny > MAX_GRID_PIXELS:
            QMessageBox.warning(self, tr("action.open_gds"),
                                tr("msg.too_large").format(nx=grid.nx, ny=grid.ny, limit=MAX_GRID_PIXELS))
            return
        eng.set_target(polys)
        self.canvas.selected = None
        self.canvas.fit()
        self.canvas.render_now()

    def _sync_params(self) -> None:
        eng = self._eng()
        src = eng.imager.source
        for w in (self.sp_wavelength, self.sp_na, self.sp_sigma_in, self.sp_sigma_out, self.sp_defocus,
                  self.sp_threshold, self.cmb_source):
            w.blockSignals(True)
        self.sp_wavelength.setValue(eng.imager.wavelength)
        self.sp_na.setValue(eng.imager.na)
        self.cmb_source.setCurrentIndex(SOURCE_KINDS.index(src.kind if src.kind in SOURCE_KINDS else "conventional"))
        self.sp_sigma_in.setValue(src.sigma_in)
        self.sp_sigma_out.setValue(src.sigma_out if src.kind != "conventional" else src.sigma)
        self.sp_defocus.setValue(eng.imager.defocus_nm)
        self.sp_threshold.setValue(anchored_threshold(eng.pm))
        self.lbl_pixel.setText(f"{eng.grid.pixel:g}")
        self.lbl_margin.setText(f"{eng.pm.margin:g}")
        for w in (self.sp_wavelength, self.sp_na, self.sp_sigma_in, self.sp_sigma_out, self.sp_defocus,
                  self.sp_threshold, self.cmb_source):
            w.blockSignals(False)

    def _source(self) -> Source:
        kind = self.cmb_source.currentData()
        s_in, s_out = self.sp_sigma_in.value(), self.sp_sigma_out.value()
        if kind == "conventional":
            return Source.conventional(s_out)
        if kind == "annular":
            return Source.annular(s_in, s_out)
        if kind == "dipole":
            return Source.dipole(s_in, s_out)
        return Source.quasar(s_in, s_out)

    def _on_optics_changed(self) -> None:
        self._eng().set_imager(Imager(self.sp_wavelength.value(), self.sp_na.value(), self._source(),
                                      self.sp_defocus.value()))
        self.canvas.request_render()
        self._anchor_timer.start()          # the anchored threshold is only valid for the optics it was computed with

    def _on_threshold_changed(self) -> None:
        self._eng().set_resist(ConstantThreshold(self.sp_threshold.value()))
        self.canvas.request_render()

    def _reanchor(self) -> None:
        self._anchor_timer.stop()
        eng, case = self._eng(), self._case()
        self.statusBar().showMessage(tr("param.anchoring"))
        pm = ProcessModel.anchored(eng.imager, case.anchor_cd, case.tone, case.anchor_shape, eng.grid.pixel,
                                   eng.pm.margin)
        self.sp_threshold.setValue(anchored_threshold(pm))        # triggers _on_threshold_changed
        self.statusBar().clearMessage()

    def _on_quality(self) -> None:
        self._eng().set_quality(TIERS[self.cmb_quality.currentData()])
        self.canvas.request_render()

    def _on_language(self) -> None:
        set_language(self.cmb_language.currentData())
        self.retranslate()

    def _on_case_row(self, row: int) -> None:
        if 0 <= row < len(CASES):
            c = CASES[row]
            self.txt_case.setHtml(f"<b>{c.title[language()]}</b><br>{c.summary[language()]}")

    # ------------------------------------------------------------------ guide
    def _goto_step(self, index: int) -> None:
        self.guide_index = int(np.clip(index, 0, len(STEPS) - 1))
        step = STEPS[self.guide_index]
        lang = language()
        counter = tr("guide.step").format(n=self.guide_index + 1, total=len(STEPS))
        self.lbl_step.setText(f"{step.title[lang]}    ({counter})")
        self.txt_guide.setHtml(step.body[lang])
        self.btn_do.setText(step.action[lang])
        self.btn_prev.setEnabled(self.guide_index > 0)
        self.btn_next.setEnabled(self.guide_index < len(STEPS) - 1)

    def _do_step(self, kind: str) -> None:
        if kind == "params":
            self.tabs.setCurrentIndex(1)
        elif kind.startswith("case:"):
            self.load_case(kind[5:])
        elif kind.startswith("threshold:"):
            self.sp_threshold.setValue(self.sp_threshold.value() + float(kind.split(":")[1]))
        elif kind == "select:worst":
            frame = self.canvas.frame
            if frame is not None and len(frame.epe):
                self.canvas.selected = int(np.argmax(np.abs(frame.epe)))
                self.canvas.selectionChanged.emit(self.canvas.selected)
                self.canvas.update()
        elif kind == "auto":
            self.auto_step()

    # ------------------------------------------------------------------ actions
    def _set_mode(self, mode: str) -> None:
        self.canvas.mode = mode
        self.act_edit.setChecked(mode == "edit")
        self.act_draw.setChecked(mode == "draw")

    def reset_corrections(self) -> None:
        self._eng().deltas[:] = 0.0
        self.canvas.request_render()

    def auto_step(self) -> None:
        """One EPE-feedback iteration on every fragment: move the mask edge against the placement error."""
        eng, frame = self._eng(), self.canvas.frame
        if frame is None:
            return
        eng.deltas = np.clip(eng.deltas - AUTO_GAIN * frame.epe, -MAX_BIAS, MAX_BIAS)
        self.canvas.request_render()

    def open_gds(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("action.open_gds"), "", "GDSII (*.gds *.gds2);;All files (*)")
        if not path:
            return
        try:
            polys = Library.read_gds(path).flatten()
        except Exception as exc:                                        # noqa: BLE001 - reported to the user
            QMessageBox.warning(self, tr("action.open_gds"), tr("msg.open_failed").format(path=path, error=exc))
            return
        if not polys:
            QMessageBox.warning(self, tr("action.open_gds"),
                                tr("msg.open_failed").format(path=path, error="no polygons"))
            return
        self._set_target(polys)

    def save_mask(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("action.save_mask"), "mask.gds", "GDSII (*.gds)")
        if not path or self.canvas.frame is None:
            return
        lib = Library("NOVICEOPC")
        cell = lib.new_cell("MASK")
        cell.add(*self.canvas.frame.mask)
        lib.write_gds(path)
        self.statusBar().showMessage(tr("msg.saved").format(path=path, n=len(self.canvas.frame.mask)), 5000)

    def about(self) -> None:
        QMessageBox.information(self, tr("action.about"), tr("msg.about").format(version=__version__))

    # ------------------------------------------------------------------ status
    def _on_frame(self, frame) -> None:
        self.lbl_frame.setText(tr("status.frame").format(ms=frame.seconds * 1e3))
        self._update_status()

    def _update_status(self) -> None:
        eng, frame = self.canvas.engine, self.canvas.frame
        if eng is None:
            return
        self.lbl_grid.setText(tr("status.grid").format(nx=eng.grid.nx, ny=eng.grid.ny, pixel=eng.grid.pixel))
        if frame is None:
            return
        rms = float(np.sqrt(np.mean(frame.epe ** 2))) if len(frame.epe) else 0.0
        mx = float(np.abs(frame.epe).max()) if len(frame.epe) else 0.0
        self.lbl_epe.setText(tr("status.epe").format(rms=rms, max=mx))
        i = self.canvas.selected
        if i is None:
            self.lbl_selected.setText(tr("status.none"))
        else:
            self.lbl_selected.setText(tr("status.selected").format(i=i, delta=eng.deltas[i], epe=frame.epe[i]))
