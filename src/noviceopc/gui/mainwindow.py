"""Main window: the canvas, the five dock panels, the toolbar and the status bar.

This module wires things together and owns the actions; the panels own their widgets and :class:`Session` owns the
worker thread, so neither has to reach into the other.

It also owns the layout: every layer of the file is kept here, and the engine's target is derived from the subset the
user ticked for simulation."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDockWidget,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QTabWidget,
    QToolBar,
)

from .. import __version__
from ..kernel.geometry import Polygon, bbox_of, rectangle
from ..kernel.optics import Grid
from ..kernel.resist import ConstantThreshold
from ..preview import TIERS, PreviewEngine, Quality, layout_extent
from ..process import CASES, Case, Node, Optics, Recipe, case_by_key, node_by_key, node_matching
from ..process.layout_io import read_polygons, write_polygons
from .canvas import MAX_BIAS, PreviewCanvas
from .i18n import LANGUAGES, language, set_language, tr
from .panels.cases import CasesPanel
from .panels.glossary import GlossaryPanel
from .panels.guide import GuidePanel
from .panels.layers import LayersPanel
from .panels.params import ParamsPanel
from .panels.window import WindowPanel
from .session import Prepared, Session

Layer = tuple[int, int]
AUTO_GAIN = 0.6            # ~ 1 / MEEF, the same gain the model-based OPC engine uses
MAX_GRID_PIXELS = 250_000   # refuse layouts that would make the preview unusable
TAB_LAYERS = 3


def _by_layer(polys: list[Polygon]) -> dict[Layer, list[Polygon]]:
    out: dict[Layer, list[Polygon]] = {}
    for p in polys:
        out.setdefault(p.key, []).append(p)
    return out


class MainWindow(QMainWindow):
    def __init__(self, case_key: str = "isolated_line", lang: str = "zh"):
        super().__init__()
        set_language(lang)
        self.case: Case | None = None
        self.polygons: dict[Layer, list[Polygon]] = {}     # every layer of the file, simulated or not
        self.visible: set[Layer] = set()
        self.simulated: set[Layer] = set()
        self.canvas = PreviewCanvas(self)
        self.setCentralWidget(self.canvas)
        self.session = Session(self)
        self.session.started.connect(self._set_busy)
        self.session.finished.connect(lambda: self._set_busy(None))
        self.session.prepared.connect(self._on_prepared)
        self.session.failed.connect(self._on_failed)
        self.session.warmFailed.connect(lambda text: self.statusBar().showMessage(
            tr("msg.warm_failed").format(error=text), 5000))
        self.canvas.frameRendered.connect(self._on_frame)
        self.canvas.selectionChanged.connect(lambda _i: self._update_status())
        self.canvas.rectangleDrawn.connect(self._on_rectangle_drawn)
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
        self.act_export = QAction(self)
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
        self.act_export.triggered.connect(self.export_view)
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
        bar.addAction(self.act_export)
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
        m_file.addAction(self.act_export)
        m_file.addSeparator()
        m_file.addAction(self.act_quit)
        m_view = self.menuBar().addMenu("")
        m_view.addAction(self.act_fit)
        m_help = self.menuBar().addMenu("")
        m_help.addAction(self.act_about)
        self._menus = [m_file, m_view, m_help]

    def _build_dock(self) -> None:
        self.guide = GuidePanel()
        self.params = ParamsPanel()
        self.cases = CasesPanel()
        self.layers = LayersPanel()
        self.process_window = WindowPanel()
        self.glossary = GlossaryPanel()
        self.tabs = QTabWidget(self)
        self.tabs.setMinimumWidth(440)      # the process-window charts need the width
        for panel in (self.guide, self.params, self.cases, self.layers, self.process_window, self.glossary):
            self.tabs.addTab(panel, "")
        self.guide.actionRequested.connect(self._do_step)
        self.params.opticsEdited.connect(self._on_optics_edited)
        self.params.thresholdEdited.connect(self._on_threshold_edited)
        self.params.nodeChosen.connect(self._on_node_chosen)
        self.params.reanchorRequested.connect(self._reanchor)
        self.cases.loadRequested.connect(self.load_case)
        self.layers.visibilityChanged.connect(self._on_visibility)
        self.layers.simulationChanged.connect(self._on_simulation)
        self.layers.resultLayersChanged.connect(self.canvas.set_result_layers)
        dock = QDockWidget(self)
        dock.setWidget(self.tabs)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable
                         | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)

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
        self.setWindowTitle(tr("app.title"))
        for menu, key in zip(self._menus, ("menu.file", "menu.view", "menu.help"), strict=True):
            menu.setTitle(tr(key))
        for act, key in [(self.act_open, "action.open_gds"), (self.act_save, "action.save_mask"),
                         (self.act_export, "action.export_view"),
                         (self.act_quit, "action.quit"), (self.act_fit, "action.fit"),
                         (self.act_about, "action.about"), (self.act_edit, "tool.edit"),
                         (self.act_draw, "tool.draw"), (self.act_reset, "action.reset"),
                         (self.act_auto, "action.auto")]:
            act.setText(tr(key))
        self.lbl_quality.setText(tr("label.quality"))
        self.lbl_language.setText(tr("label.language"))
        for i, name in enumerate(TIERS):
            self.cmb_quality.setItemText(i, tr(f"quality.{name}"))
        for i, key in enumerate(("tab.guide", "tab.params", "tab.cases", "tab.layers", "tab.window",
                                 "tab.glossary")):
            self.tabs.setTabText(i, tr(key))
        self.lbl_hint.setText(tr("status.hint"))
        for panel in (self.guide, self.params, self.cases, self.layers, self.process_window, self.glossary):
            panel.retranslate()
        self._update_status()

    # ------------------------------------------------------------------ cases, nodes and the worker
    @property
    def busy(self) -> bool:
        """True while an engine is being prepared on the worker thread."""
        return self.session.busy

    @property
    def warming(self) -> bool:
        """True while the anchor simulations of the not-yet-opened cases run in the background."""
        return self.session.warming

    def _quality(self) -> Quality:
        return TIERS[self.cmb_quality.currentData()]

    def _eng(self) -> PreviewEngine:
        return self.canvas.require_engine()

    def _case(self) -> Case:
        if self.case is None:
            raise RuntimeError("no case loaded")
        return self.case

    def _recipe(self) -> Recipe:
        """What is on screen right now: the case's tone and anchor shape, with the optics and sampling of the engine.

        Rebuilding it from the engine rather than remembering the last preset is what lets a hand-edited NA or a drawn
        rectangle keep working."""
        base = self._case().recipe
        eng = self._eng()
        node = node_matching(eng.imager)
        return Recipe(Optics.of(eng.imager), eng.grid.pixel, eng.pm.margin, base.tone,
                      node.anchor_cd if node is not None else base.anchor_cd, base.anchor_shape)

    def load_case(self, key: str) -> None:
        """Switch case without freezing the window: the 0.4-4 s anchor simulation runs off the GUI thread."""
        case = case_by_key(key)
        self.session.load_case(case, self._quality(), tr("status.loading").format(name=case.title[language()]))

    def apply_node(self, node: Node) -> None:
        """Re-print the layout on screen with a node's optics: new engine, new pixel, and a threshold anchored on the
        node's own feature size. Off the GUI thread, like a case load."""
        if self.case is None or self.canvas.engine is None:
            return
        case, target = self.case, self._target()
        recipe = node.recipe_for(case.recipe.tone, case.recipe.anchor_shape)
        grid = Grid.from_bbox(bbox_of(target), node.pixel, recipe.margin_for(layout_extent(target)))
        if grid.nx * grid.ny > MAX_GRID_PIXELS:
            QMessageBox.warning(self, tr("param.node"),
                                tr("msg.node_too_large").format(nx=grid.nx, ny=grid.ny, limit=MAX_GRID_PIXELS))
            self.params.show_node(node_matching(self._eng().imager))
            return
        self.session.apply_node(node, case, target, self._quality(),
                                tr("status.applying_node").format(name=node.title[language()]))

    def _on_prepared(self, prepared: Prepared) -> None:
        if prepared.case is not None:
            self.case = prepared.case
            # A fresh case is a fresh layout: everything it has is drawn and simulated.
            self.polygons = _by_layer(list(prepared.engine.target))
            self.visible = set(self.polygons)
            self.simulated = set(self.polygons)
        self.canvas.set_engine(prepared.engine)
        self.params.sync(prepared.engine)
        self._sync_layers()
        self._sync_window()
        self.canvas.render_now()
        if prepared.case is not None:
            self.session.prewarm([c.recipe for c in CASES])

    def _on_failed(self, text: str) -> None:
        QMessageBox.warning(self, tr("dialog.error"), tr("msg.engine_failed").format(error=text))

    def closeEvent(self, event: QCloseEvent) -> None:
        self.session.close()
        super().closeEvent(event)

    def _set_busy(self, what: str | None) -> None:
        """Announce that an engine is being prepared, and lock the controls that act on the one still on screen."""
        busy = what is not None
        self.progress.setVisible(busy)
        self.canvas.busy_text = what
        self.canvas.update()
        for w in (self.canvas, self.act_reset, self.act_auto, self.act_save, self.act_export, self.act_fit):
            w.setEnabled(not busy)
        self.guide.set_interactive(not busy)
        self.params.set_interactive(not busy)
        self.cases.set_interactive(not busy)
        self.layers.setEnabled(not busy)
        self.process_window.set_interactive(not busy)
        if busy:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            self.statusBar().showMessage(what or "")
        else:
            QApplication.restoreOverrideCursor()
            self.statusBar().clearMessage()

    # ------------------------------------------------------------------ the layout and its layers
    def _target(self) -> list[Polygon]:
        """What the engine prints: every polygon on a layer the user ticked for simulation."""
        return [p for key in sorted(self.simulated) for p in self.polygons.get(key, [])]

    def _sync_window(self) -> None:
        """Tell the process-window tab what to scan: what is on screen, on the simulated layers."""
        self.process_window.set_inputs(self._recipe(), self._target())

    def _sync_layers(self) -> None:
        """Push the layout, its visibility and its simulation set out to the canvas and the Layers tab."""
        self.canvas.set_layers(self.polygons, self.visible)
        self.layers.set_layers(self.polygons, self.visible, self.simulated)

    def _rebuild_target(self, title: str = "tab.layers") -> bool:
        """Re-fragment and re-render the engine from the simulated layers. False when the grid would be too large."""
        eng, target = self._eng(), self._target()
        grid = eng.pm.grid_for(target)
        if grid.nx * grid.ny > MAX_GRID_PIXELS:
            QMessageBox.warning(self, tr(title),
                                tr("msg.too_large").format(nx=grid.nx, ny=grid.ny, limit=MAX_GRID_PIXELS))
            return False
        eng.set_target(target)
        self.canvas.selected = None
        self.canvas.selectionChanged.emit(None)
        self.canvas.fit()
        self._sync_layers()
        self._sync_window()
        self.canvas.render_now()
        return True

    def _on_visibility(self) -> None:
        self.visible = self.layers.visible()
        self.canvas.set_visible(self.visible)

    def _on_simulation(self) -> None:
        chosen = self.layers.simulated()
        if not chosen:
            # Nothing to print, and the engine cannot be built for an empty target. Say so in the status bar rather
            # than in a dialog: the checkbox the user just clicked snaps back, which is its own explanation.
            self.statusBar().showMessage(tr("msg.no_layer"), 5000)
            self.layers.set_layers(self.polygons, self.visible, self.simulated)
            return
        previous = self.simulated
        self.simulated = chosen
        if not self._rebuild_target():
            self.simulated = previous
            self.layers.set_layers(self.polygons, self.visible, self.simulated)

    def _on_rectangle_drawn(self, x0: float, y0: float, x1: float, y1: float) -> None:
        """The draw tool: the new polygon lands on the first simulated layer, which is what the user is looking at."""
        key = min(self.simulated) if self.simulated else (1, 0)
        self.polygons.setdefault(key, []).append(rectangle(x0, y0, x1, y1, layer=key[0], datatype=key[1]))
        if key in self.simulated:
            self._rebuild_target()
        else:
            self._sync_layers()

    def _set_target(self, polys: list[Polygon]) -> bool:
        """Replace the whole layout: every layer drawn, the busiest one simulated."""
        self.polygons = _by_layer(polys)
        self.visible = set(self.polygons)
        self.simulated = {max(self.polygons, key=lambda k: (len(self.polygons[k]), -k[0], -k[1]))}
        return self._rebuild_target("action.open_gds")

    def _on_node_chosen(self, key: str) -> None:
        if key != "custom":
            self.apply_node(node_by_key(key))

    def _on_optics_edited(self) -> None:
        eng = self._eng()
        eng.set_imager(self.params.optics().imager())
        self.params.sync_readouts(eng)
        self.params.show_node(node_matching(eng.imager))     # the optics no longer match any preset: say so
        self.canvas.request_render()
        self.params.schedule_reanchor()
        self._sync_window()

    def _on_threshold_edited(self, value: float) -> None:
        self._eng().set_resist(ConstantThreshold(value))
        self._sync_window()
        self.canvas.request_render()

    def _reanchor(self) -> None:
        self.params.cancel_reanchor()
        self.statusBar().showMessage(tr("param.anchoring"))
        self.params.set_threshold(self._recipe().threshold())     # fires _on_threshold_edited
        self.statusBar().clearMessage()

    def _on_quality(self) -> None:
        self._eng().set_quality(self._quality())
        self.canvas.request_render()

    def _on_language(self) -> None:
        set_language(self.cmb_language.currentData())
        self.retranslate()

    # ------------------------------------------------------------------ guide actions
    def _do_step(self, kind: str) -> None:
        if kind == "params":
            self.tabs.setCurrentIndex(1)
        elif kind.startswith("case:"):
            self.load_case(kind[5:])
        elif kind.startswith("threshold:"):
            self.params.set_threshold(self.params.threshold() + float(kind.split(":")[1]))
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
            polys = read_polygons(path)
        except Exception as exc:                                        # noqa: BLE001 - reported to the user
            QMessageBox.warning(self, tr("action.open_gds"), tr("msg.open_failed").format(path=path, error=exc))
            return
        if not polys:
            QMessageBox.warning(self, tr("action.open_gds"),
                                tr("msg.open_failed").format(path=path, error="no polygons"))
            return
        if not self._set_target(polys):
            return
        # The busiest layer is simulated by default; everything else is there to be ticked in the Layers tab.
        self.tabs.setCurrentIndex(TAB_LAYERS)

    def save_mask(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("action.save_mask"), "mask.gds", "GDSII (*.gds)")
        if not path or self.canvas.frame is None:
            return
        write_polygons(path, self.canvas.frame.mask)
        self.statusBar().showMessage(tr("msg.saved").format(path=path, n=len(self.canvas.frame.mask)), 5000)

    def export_view(self) -> None:
        """Write what the canvas shows right now as a PNG.

        Grabbing the widget is the honest way to export the figure: whatever is on screen -- aerial image, target,
        contour, fragment handles, the current zoom -- is what lands in the file, with no second renderer to keep in
        sync."""
        path, _ = QFileDialog.getSaveFileName(self, tr("action.export_view"), "view.png", "PNG (*.png)")
        if not path:
            return
        pix = self.canvas.grab()
        if not pix.save(path, "PNG"):
            QMessageBox.warning(self, tr("action.export_view"), tr("msg.export_failed").format(path=path))
            return
        self.statusBar().showMessage(tr("msg.exported").format(path=path, w=pix.width(), h=pix.height()), 5000)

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
