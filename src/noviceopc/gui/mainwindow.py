"""Main window: the canvas, the dock panels, the toolbar and the status bar.

This module wires things together and owns the actions; the panels own their widgets and :class:`Session` owns the
worker thread, so neither has to reach into the other.

It also owns the layout: every layer of the file is kept here, and the engine's target is derived from the subset the
user ticked for simulation. Which panels exist is not decided here -- see :data:`noviceopc.gui.panels.PANELS`."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Any, cast

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDockWidget,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QTabWidget,
    QToolBar,
    QWidget,
)

from .. import __version__
from ..kernel.geometry import Polygon, bbox_of, rectangle
from ..kernel.opc.common import OPCOptions, OPCResult, ProcessModel
from ..kernel.optics import Grid
from ..kernel.resist import ConstantThreshold
from ..preview import MAX_BIAS, TIERS, PreviewEngine, Quality, feedback_step, layout_extent, recover_deltas
from ..process import (
    CASES,
    Case,
    Node,
    Optics,
    Recipe,
    SrafRule,
    assist_key,
    case_by_key,
    node_by_key,
    node_matching,
    place_rules,
)
from ..process.layout_io import read_polygons, write_polygons
from .canvas import PreviewCanvas
from .history import AssistState, History, Snapshot, StepLabel, step_label, step_title
from .i18n import LANGUAGE_LABELS, LANGUAGES, language, set_language, tr
from .loader import Task, submit
from .opc_dialog import AutoOpcDialog
from .panels import BOTTOM, PANELS, PanelSpec
from .panels.cases import CasesPanel
from .panels.glossary import GlossaryPanel
from .panels.guide import GuidePanel
from .panels.history import HistoryPanel
from .panels.inspect import InspectorPanel
from .panels.layers import LayersPanel
from .panels.params import ParamsPanel
from .panels.sraf import SrafPanel
from .panels.window import WindowPanel
from .session import Prepared, Session
from .widgets import ElidedLabel

Layer = tuple[int, int]
MAX_GRID_PIXELS = 250_000   # refuse layouts that would make the preview unusable
MAX_DEFOCUS = 300.0         # what the Parameters tab can hold; a scan may ask for more than that
MENU_KEYS = ("menu.file", "menu.edit", "menu.view", "menu.help")


def panel_keys(panels: Sequence[str] | None) -> tuple[str, ...]:
    """Which registered panels to build: all of them, or the subset a caller asks for.

    A lesson names the components it needs (``params``, ``inspector``); the window builds those and nothing else, so a
    beginner never meets the SRAF table. Unknown keys are refused rather than ignored -- a typo in a lesson would
    otherwise show an empty tab and look like a bug in the lesson.

    The order is the registry's, not the caller's: the tabs keep the order :data:`PANELS` declares, which is what
    ``test_gui`` pins and what the process-window test's tab indices assume."""
    known = tuple(spec.key for spec in PANELS)
    if panels is None:
        return known
    missing = [key for key in panels if key not in known]
    if missing:
        raise ValueError(f"unknown panel(s) {', '.join(missing)}; have {', '.join(known)}")
    wanted = set(panels)
    return tuple(key for key in known if key in wanted)


def _by_layer(polys: list[Polygon]) -> dict[Layer, list[Polygon]]:
    out: dict[Layer, list[Polygon]] = {}
    for p in polys:
        out.setdefault(p.key, []).append(p)
    return out


class MainWindow(QMainWindow):
    def __init__(self, case_key: str = "isolated_line", lang: str = "zh", panels: Sequence[str] | None = None,
                 node: str | None = None):
        super().__init__()
        set_language(lang)
        self.panel_keys = panel_keys(panels)       # what this window builds, in registry order
        # A lesson may pin a scanner: every case it loads comes back on that node, exactly as the headless runner
        # rebuilds a loaded case with `lesson.node`. None keeps whatever each case ships with.
        self._lesson_node = node
        self.case: Case | None = None
        self.polygons: dict[Layer, list[Polygon]] = {}     # every layer of the file, simulated or not
        self.visible: set[Layer] = set()
        self.simulated: set[Layer] = set()      # target: the geometry that should print, and what EPE is measured on
        self.assists: set[Layer] = set()        # SRAFs: part of the mask, never a target
        self.history = History()
        self._ghost_index: int | None = None
        self._sraf_task: Task | None = None        # placing assist bars runs on the worker thread
        self._sraf_key: Layer | None = None
        self._opc_options: OPCOptions | None = None     # last automatic-OPC settings, reopened next time
        self._opc_config_path: str | None = None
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
        self.canvas.selectionChanged.connect(self._on_selection)
        self.canvas.rectangleDrawn.connect(self._on_rectangle_drawn)
        self.canvas.correctionCommitted.connect(self._on_correction)
        self._build_actions()
        self._build_toolbar()
        self._build_dock()
        self._build_status()
        self.retranslate()
        self.load_case(case_key)

    # ------------------------------------------------------------------ panels
    def panel(self, key: str) -> Any:
        """The panel built under `key`.

        A view that loaded a subset (a lesson asks for `params` and `inspector` and nothing else) simply has no other
        panels, and the window asks `"params" in self.panels` before touching one. Reaching for a panel that was never
        built is a programming error, so it says what is there instead of raising a bare KeyError."""
        if key not in self.panels:
            raise AttributeError(f"panel {key!r} is not loaded in this view; have {', '.join(self.panels) or 'none'}")
        return self.panels[key]

    @property
    def guide(self) -> GuidePanel:
        return cast(GuidePanel, self.panel("guide"))

    @property
    def params(self) -> ParamsPanel:
        return cast(ParamsPanel, self.panel("params"))

    @property
    def cases(self) -> CasesPanel:
        return cast(CasesPanel, self.panel("cases"))

    @property
    def layers(self) -> LayersPanel:
        return cast(LayersPanel, self.panel("layers"))

    @property
    def sraf(self) -> SrafPanel:
        return cast(SrafPanel, self.panel("sraf"))

    @property
    def process_window(self) -> WindowPanel:
        return cast(WindowPanel, self.panel("window"))

    @property
    def history_panel(self) -> HistoryPanel:
        return cast(HistoryPanel, self.panel("history"))

    @property
    def glossary(self) -> GlossaryPanel:
        return cast(GlossaryPanel, self.panel("glossary"))

    @property
    def inspector(self) -> InspectorPanel:
        return cast(InspectorPanel, self.panel("inspector"))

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
        self.act_opc = QAction(self)
        self.act_undo = QAction(self)
        self.act_redo = QAction(self)
        self.act_edit.setCheckable(True)
        self.act_draw.setCheckable(True)
        self.act_edit.setChecked(True)
        self.act_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.act_redo.setShortcut(QKeySequence.StandardKey.Redo)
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
        self.act_opc.triggered.connect(self.auto_opc)
        self.act_undo.triggered.connect(self.undo)
        self.act_redo.triggered.connect(self.redo)

    def _build_toolbar(self) -> None:
        bar = QToolBar(self)
        bar.setMovable(False)
        self.addToolBar(bar)
        self._bar = bar
        bar.addAction(self.act_open)
        bar.addAction(self.act_save)
        bar.addAction(self.act_export)
        bar.addSeparator()
        bar.addAction(self.act_edit)
        bar.addAction(self.act_draw)
        bar.addAction(self.act_undo)
        bar.addAction(self.act_redo)
        bar.addAction(self.act_reset)
        bar.addAction(self.act_auto)
        bar.addAction(self.act_opc)
        bar.addAction(self.act_fit)
        self._settings_sep = bar.addSeparator()
        # 质量 and 语言 in one strip: a page that embeds this window moves the whole pair into its own header
        # (:meth:`move_settings_to`) instead of leaving it in a toolbar that is too narrow to hold it.
        self.settings_strip = QWidget(self)
        strip = QHBoxLayout(self.settings_strip)
        strip.setContentsMargins(0, 0, 0, 0)
        strip.setSpacing(4)
        self.lbl_quality = QLabel(self.settings_strip)
        strip.addWidget(self.lbl_quality)
        self.cmb_quality = QComboBox(self.settings_strip)
        # Size to the widest item, not to the first one shown: the default policy sized the box for "draft" and then
        # clipped "standard" to "Stanc" once the items were translated.
        self.cmb_quality.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        for name in TIERS:
            self.cmb_quality.addItem(name, name)
        self.cmb_quality.setCurrentIndex(list(TIERS).index("standard"))
        self.cmb_quality.currentIndexChanged.connect(self._on_quality)
        strip.addWidget(self.cmb_quality)
        self.lbl_language = QLabel(self.settings_strip)
        strip.addWidget(self.lbl_language)
        self.cmb_language = QComboBox(self.settings_strip)
        for lang in LANGUAGES:
            self.cmb_language.addItem(LANGUAGE_LABELS[lang], lang)
        self.cmb_language.setCurrentIndex(LANGUAGES.index(language()))
        self.cmb_language.currentIndexChanged.connect(self._on_language)
        strip.addWidget(self.cmb_language)
        self._settings_action = bar.addWidget(self.settings_strip)

        m_file = self.menuBar().addMenu("")
        m_file.addAction(self.act_open)
        m_file.addAction(self.act_save)
        m_file.addAction(self.act_export)
        m_file.addSeparator()
        m_file.addAction(self.act_quit)
        m_edit = self.menuBar().addMenu("")
        m_edit.addAction(self.act_undo)
        m_edit.addAction(self.act_redo)
        m_edit.addSeparator()
        m_edit.addAction(self.act_reset)
        m_edit.addAction(self.act_auto)
        m_edit.addAction(self.act_opc)
        m_view = self.menuBar().addMenu("")
        m_view.addAction(self.act_fit)
        m_help = self.menuBar().addMenu("")
        m_help.addAction(self.act_about)
        self._menus = [m_file, m_edit, m_view, m_help]

    def move_settings_to(self, layout: QHBoxLayout) -> None:
        """Put the 质量/语言 pair in a host layout, out of a toolbar that is too narrow for it.

        A lesson page's toolbar gets half a window (the rail takes the rest), and an overflowing toolbar hides its tail
        behind a » button -- which buried exactly these two controls. The page hands them to its header instead."""
        self._bar.removeAction(self._settings_action)
        self._bar.removeAction(self._settings_sep)
        self.settings_strip.setParent(None)
        layout.addWidget(self.settings_strip)
        self.settings_strip.show()          # a reparented widget starts hidden; the host layout will not show it

    def _build_dock(self) -> None:
        """Build the registered panels this view asked for and put each where its spec says. Nothing here names a panel.

        The panels are kept in a plain dict and reached through the typed properties below: what a panel can do is
        whatever its spec wired up, and the window only ever asks for `retranslate` and `set_interactive`. Which subset
        exists is decided once, in :func:`panel_keys`, so a lesson can bring up only the components its steps use."""
        self.panels: dict[str, Any] = {}
        self.docks: dict[str, QDockWidget] = {}
        self._tab_specs: list[PanelSpec] = []
        self.tabs = QTabWidget(self)
        self.tabs.setMinimumWidth(440)      # the process-window charts need the width
        for spec in PANELS:
            if spec.key not in self.panel_keys:
                continue
            panel = spec.factory()
            self.panels[spec.key] = panel
            if spec.wire is not None:
                spec.wire(self, panel)
            if spec.area == BOTTOM:
                self.docks[spec.key] = self._dock(panel, Qt.DockWidgetArea.BottomDockWidgetArea)
            else:
                self._tab_specs.append(spec)
                self.tabs.addTab(panel, "")
        if self._tab_specs:
            self.docks["side"] = self._dock(self.tabs, Qt.DockWidgetArea.RightDockWidgetArea)   # titled by retranslate
        for dock in self.docks.values():                 # every dock can be hidden and brought back from the View menu
            self._menus[2].addAction(dock.toggleViewAction())
        if "inspector" in self.docks:
            # A generous first height for the inspector. It must never force the dock off screen: every widget inside
            # it has a small minimum, so a short window shrinks the dock instead of hiding it.
            self.resizeDocks([self.docks["inspector"]], [230], Qt.Orientation.Vertical)

    def _dock(self, widget: QWidget, area: Qt.DockWidgetArea) -> QDockWidget:
        dock = QDockWidget(self)
        dock.setWidget(widget)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable
                         | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.addDockWidget(area, dock)
        return dock

    def _build_status(self) -> None:
        self.lbl_grid = QLabel(self)
        self.lbl_frame = QLabel(self)
        self.lbl_epe = QLabel(self)
        self.lbl_selected = QLabel(self)
        self.lbl_hint = ElidedLabel("", self)
        self.lbl_hint.setContentsMargins(12, 0, 0, 0)     # a gap, so it does not read as part of the last count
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
        for menu, key in zip(self._menus, MENU_KEYS, strict=True):
            menu.setTitle(tr(key))
        for act, key in [(self.act_open, "action.open_gds"), (self.act_save, "action.save_mask"),
                         (self.act_export, "action.export_view"),
                         (self.act_quit, "action.quit"), (self.act_fit, "action.fit"),
                         (self.act_about, "action.about"), (self.act_edit, "tool.edit"),
                         (self.act_draw, "tool.draw"), (self.act_reset, "action.reset"),
                         (self.act_auto, "action.auto"), (self.act_opc, "action.opc"), (self.act_undo, "hist.undo"),
                         (self.act_redo, "hist.redo")]:
            act.setText(tr(key))
        # The toolbar shows the short form and keeps the full phrase as its tooltip: spelled out ("保存掩模为 GDS…",
        # "Auto-correct one step") they do not fit beside the tools once a lesson docks its rail next to this window,
        # and the overflow chevron would hide Auto OPC. The menu still shows the full phrase, from setText above.
        for act, full, short in [(self.act_open, "action.open_gds", "action.open_short"),
                                 (self.act_save, "action.save_mask", "action.save_short"),
                                 (self.act_export, "action.export_view", "action.export_short"),
                                 (self.act_reset, "action.reset", "action.reset_short"),
                                 (self.act_auto, "action.auto", "action.auto_short"),
                                 (self.act_fit, "action.fit", "action.fit_short")]:
            act.setIconText(tr(short))
            act.setToolTip(tr(full))
        self.lbl_quality.setText(tr("label.quality"))
        self.lbl_language.setText(tr("label.language"))
        for i, name in enumerate(TIERS):
            self.cmb_quality.setItemText(i, tr(f"quality.{name}"))
        for i, spec in enumerate(self._tab_specs):
            self.tabs.setTabText(i, tr(spec.title))
        for key, dock in self.docks.items():              # the side dock holds several panels: it keeps one name
            dock.setWindowTitle(tr("dock.side") if key == "side" else tr(self._spec(key).title))
        self.lbl_hint.setText(tr("status.hint"))
        for panel in self.panels.values():
            panel.retranslate()
        self._update_status()

    def _spec(self, key: str) -> PanelSpec:
        return next(spec for spec in PANELS if spec.key == key)

    # ------------------------------------------------------------------ cases, nodes and the worker
    @property
    def busy(self) -> bool:
        """True while the worker thread is preparing an engine or placing assist bars."""
        return self.session.busy or self._sraf_task is not None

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
        case, target, assists = self.case, self._target(), self._assists()
        recipe = node.recipe_for(case.recipe.tone, case.recipe.anchor_shape)
        mask = target + assists
        grid = Grid.from_bbox(bbox_of(mask), node.pixel, recipe.margin_for(layout_extent(mask)))
        if grid.nx * grid.ny > MAX_GRID_PIXELS:
            QMessageBox.warning(self, tr("param.node"),
                                tr("msg.node_too_large").format(nx=grid.nx, ny=grid.ny, limit=MAX_GRID_PIXELS))
            if "params" in self.panels:
                self.params.show_node(node_matching(self._eng().imager))
            return
        self.session.apply_node(node, case, target, assists, self._quality(),
                                tr("status.applying_node").format(name=node.title[language()]))

    def _on_prepared(self, prepared: Prepared) -> None:
        if prepared.case is not None:
            self.case = prepared.case
            # A fresh case is a fresh layout: everything it has is drawn and simulated.
            self.polygons = _by_layer(list(prepared.engine.target))
            self.visible = set(self.polygons)
            self.simulated = set(self.polygons)
            self.assists = set()                # a fresh case has no assist layers: every layer is a target

        self.canvas.set_engine(prepared.engine)
        if "params" in self.panels:
            self.params.sync(prepared.engine)
        self._sync_layers()
        self._sync_window()
        self.canvas.render_now()
        self._reset_history(step_title(prepared.case.title) if prepared.case is not None
                            else step_label("hist.start"))
        if prepared.case is not None and self._lesson_node is not None:
            self.apply_node(node_by_key(self._lesson_node))   # a lesson that pins a scanner gets it back on every load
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
        for w in (self.canvas, self.act_reset, self.act_auto, self.act_opc, self.act_save, self.act_export,
                  self.act_fit):
            w.setEnabled(not busy)
        for spec in PANELS:
            if spec.key in self.panels:
                spec.lock(self.panels[spec.key], not busy)
        if busy:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            self.statusBar().showMessage(what or "")
        else:
            QApplication.restoreOverrideCursor()
            self.statusBar().clearMessage()

    # ------------------------------------------------------------------ the layout and its layers
    def _target(self) -> list[Polygon]:
        """What the engine prints, and what the EPE is measured against: the polygons on the target layers."""
        return [p for key in sorted(self.simulated) for p in self.polygons.get(key, [])]

    def _assists(self) -> list[Polygon]:
        """The SRAFs: rasterised into the same mask, never fragmented and never measured."""
        return [p for key in sorted(self.assists) for p in self.polygons.get(key, [])]

    def _sync_window(self) -> None:
        """Tell the process-window tab what to scan: the target layers, printed with the assist layers in the mask."""
        if "window" in self.panels:
            self.process_window.set_inputs(self._recipe(), self._target(), self._assists())

    def _sync_layers(self) -> None:
        """Push the layout, its visibility and its simulation set out to the canvas and the Layers tab."""
        self.canvas.set_layers(self.polygons, self.visible)
        if "layers" in self.panels:
            self.layers.set_layers(self.polygons, self.visible, self.simulated, self.assists)

    def place_assists(self, rules: list[SrafRule] | None = None) -> None:
        """Place all SRAF rules from the SRAF tab beside the target, off the GUI thread.

        Every enabled rule is applied in table order and their assists are combined; the printability check behind the
        placement images the mask several times, which is why it runs on the worker like any other slow step."""
        target = self._target()
        if not target:
            self.statusBar().showMessage(tr("msg.sraf_no_target"), 5000)
            return
        if self.busy:
            return
        rule_list = list(rules or [])
        if not rule_list:
            self.statusBar().showMessage(tr("msg.sraf_no_rules"), 5000)
            return
        self._sraf_key = assist_key(target, occupied=list(self.polygons), existing=sorted(self.assists))
        key = self._sraf_key
        model = self._recipe().model_for(target + self._assists())
        self._set_busy(tr("status.placing_sraf"))
        self._sraf_task = submit(lambda: place_rules(target, model, rule_list, layer=key),
                                 self._on_assists_placed)

    def _on_assists_placed(self, bars: object, error: Exception | None) -> None:
        self._sraf_task = None
        self._set_busy(None)
        key = self._sraf_key
        if error is not None:
            QMessageBox.warning(self, tr("tab.sraf"), tr("msg.sraf_failed").format(error=error))
            return
        placed = list(bars) if isinstance(bars, list) else []
        if key is None:
            return
        if not placed:
            # Placing re-places the assist layer: rules that match no edge must leave no assist behind either.
            if key not in self.assists and key not in self.polygons:
                self.statusBar().showMessage(tr("msg.sraf_none"), 6000)
                return
            before = (self.polygons.get(key), key in self.visible, key in self.simulated, key in self.assists)
            self.polygons.pop(key, None)
            self.visible.discard(key)
            self.simulated.discard(key)
            self.assists.discard(key)
            if not self._apply_assists():
                self._restore_layer(key, before)
                self.statusBar().showMessage(tr("msg.sraf_reverted"), 8000)
                return
            self.statusBar().showMessage(tr("msg.sraf_cleared"), 6000)
            return
        # Everything about this key as it is now, so a refusal from the grid budget can put the layout back exactly:
        # the engine is not touched when `_apply_assists` fails, and neither may be the polygons or the layer sets.
        before = (self.polygons.get(key), key in self.visible, key in self.simulated, key in self.assists)
        self.polygons[key] = placed                 # placing again re-places: the old bars on that layer are replaced
        self.visible.add(key)
        self.simulated.discard(key)
        self.assists.add(key)
        if not self._apply_assists():
            self._restore_layer(key, before)
            self.statusBar().showMessage(tr("msg.sraf_reverted"), 8000)
            return
        self.statusBar().showMessage(tr("msg.sraf_placed").format(n=len(placed), layer=f"{key[0]}:{key[1]}"), 6000)

    def clear_assists(self) -> None:
        """Remove every assist layer from the layout and re-image the target alone.

        Only the mask around the target changes: the target's fragments and the shifts already made stay where they
        are, exactly like a placement that replaces the assist layer."""
        if self.busy or self._eng() is None:
            return
        keys = sorted(self.assists)
        if not keys:
            self.statusBar().showMessage(tr("msg.sraf_already_clear"), 5000)
            return
        before = (dict(self.polygons), set(self.visible), set(self.simulated), set(self.assists), self._sraf_key)
        for key in keys:
            self.polygons.pop(key, None)
            self.visible.discard(key)
            self.simulated.discard(key)
        self.assists = set()
        self._sraf_key = None
        if not self._apply_assists():
            (self.polygons, self.visible, self.simulated, self.assists, self._sraf_key) = before
            self._sync_layers()
            self.statusBar().showMessage(tr("msg.sraf_reverted"), 8000)
            return
        self.statusBar().showMessage(tr("msg.sraf_cleared"), 6000)

    def _restore_layer(self, key: Layer, before: tuple[list[Polygon] | None, bool, bool, bool]) -> None:
        """Put one layer back the way it was: its polygons, and whether it was drawn / a target / an assist."""
        polys, visible, simulated, assist = before
        if polys is None:
            self.polygons.pop(key, None)
        else:
            self.polygons[key] = polys
        for flag, keys in ((visible, self.visible), (simulated, self.simulated), (assist, self.assists)):
            if flag:
                keys.add(key)
            else:
                keys.discard(key)
        self._sync_layers()

    def _apply_assists(self) -> bool:
        """Re-image with new assist bars, leaving the target, the fragment shifts and the history alone.

        Returns False when the field would exceed the grid budget; the caller then puts the sets back."""
        eng = self._eng()
        base = eng.fixed_mask if eng.fixed_mask is not None else self._target()
        grid = eng.pm.grid_for(list(base) + self._assists())
        if grid.nx * grid.ny > MAX_GRID_PIXELS:
            QMessageBox.warning(self, tr("tab.layers"),
                                tr("msg.too_large").format(nx=grid.nx, ny=grid.ny, limit=MAX_GRID_PIXELS))
            return False
        before = (eng.grid.nx, eng.grid.ny)
        eng.set_assists(self._assists())
        if (eng.grid.nx, eng.grid.ny) != before:
            self.canvas.fit()                       # the field grew (or shrank): keep the picture framed
        self._sync_layers()
        self._sync_window()
        self.canvas.render_now()
        self._amend_history_assists()
        return True

    def _assist_state(self) -> AssistState:
        """The assist layers as history stores them: their polygons and whether each layer is drawn."""
        return tuple((key, tuple(self.polygons.get(key, ())), key in self.visible) for key in sorted(self.assists))

    def _apply_assist_state(self, state: AssistState) -> None:
        """Restore the assist layers recorded in a history step."""
        desired = {key: (list(polys), visible) for key, polys, visible in state}
        for key in sorted(self.assists - set(desired)):
            self.polygons.pop(key, None)
            self.visible.discard(key)
            self.simulated.discard(key)
        self.assists = set()
        for key, (polys, visible) in desired.items():
            if not polys:
                self.polygons.pop(key, None)
                self.visible.discard(key)
                self.simulated.discard(key)
                continue
            self.polygons[key] = polys
            self.assists.add(key)
            self.simulated.discard(key)
            if visible:
                self.visible.add(key)
            else:
                self.visible.discard(key)

    def _amend_history_assists(self) -> None:
        """Assist changes are not steps of their own: keep the current step's assist state up to date."""
        self.history.amend_current_assists(self._assist_state())
        self._sync_history()

    def _rebuild_target(self, title: str = "tab.layers") -> bool:
        """Re-fragment and re-render the engine from the simulated layers. False when the grid would be too large."""
        eng, target, assists = self._eng(), self._target(), self._assists()
        grid = eng.pm.grid_for(target + assists)
        if grid.nx * grid.ny > MAX_GRID_PIXELS:
            QMessageBox.warning(self, tr(title),
                                tr("msg.too_large").format(nx=grid.nx, ny=grid.ny, limit=MAX_GRID_PIXELS))
            return False
        eng.set_target(target, assists)
        self.canvas.selected = None
        self.canvas.selectionChanged.emit(None)
        self.canvas.fit()
        self._sync_layers()
        self._sync_window()
        self.canvas.render_now()
        self._reset_history(step_label("hist.start"))
        return True

    def on_visibility(self) -> None:
        if "layers" not in self.panels:          # nothing emits this without the Layers tab, but the guard keeps the
            return                               # window honest about owning the layout rather than the panel
        self.visible = self.layers.visible()
        self.canvas.set_visible(self.visible)

    def on_simulation(self) -> None:
        """A layer was moved between target and assist (the panel keeps the two exclusive)."""
        if "layers" not in self.panels:
            return
        target, assists = self.layers.simulated(), self.layers.assists()
        if not target:
            # Nothing to print, and the engine cannot be built for an empty target. Say so in the status bar rather
            # than in a dialog: the checkbox the user just clicked snaps back, which is its own explanation.
            self.statusBar().showMessage(tr("msg.no_target"), 5000)
            self._sync_layers()
            return
        previous = (self.simulated, self.assists)
        self.simulated, self.assists = target, assists
        if target == previous[0]:
            # Only the assist side changed: the target keeps its fragments, so the corrections stay where they are.
            if not self._apply_assists():
                self.simulated, self.assists = previous
                self._sync_layers()
            return
        if not self._rebuild_target():
            self.simulated, self.assists = previous
            self._sync_layers()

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
        self.assists = set()
        return self._rebuild_target("action.open_gds")

    def on_node_chosen(self, key: str) -> None:
        if key != "custom":
            self.apply_node(node_by_key(key))

    def on_optics_edited(self) -> None:
        if "params" not in self.panels:          # the Parameters tab is the only source of this edit
            return
        eng = self._eng()
        before = Optics.of(eng.imager)
        after = self.params.optics()
        eng.set_imager(after.imager())
        self.params.sync_readouts(eng)
        self.params.show_node(node_matching(eng.imager))     # the optics no longer match any preset: say so
        self.canvas.request_render()
        if (after.wavelength, after.na, after.n_image) != (before.wavelength, before.na, before.n_image) \
                or after.source != before.source:
            # Focus alone changes the imaging phase, not the anchored threshold: no point re-running the anchor for it.
            self.params.schedule_reanchor()
        self._sync_window()

    def on_threshold_edited(self, value: float) -> None:
        self._eng().set_resist(ConstantThreshold(value))
        self._sync_window()
        self.canvas.request_render()

    def reanchor(self) -> None:
        if "params" not in self.panels:
            return
        self.params.cancel_reanchor()
        self.statusBar().showMessage(tr("param.anchoring"))
        value = self._recipe().threshold()
        self.params.set_threshold(value)                        # updates the form; emits its rounded display value
        self._eng().set_resist(ConstantThreshold(value))        # keep the engine on the exact anchor, not the display
        self._sync_window()
        self.canvas.request_render()
        self.statusBar().clearMessage()

    def apply_defocus(self, dose: float, defocus_nm: float) -> None:
        """Print what is on screen at the focus of a scanned point, so the plot and the canvas show one condition.

        Only the focus is applied. The threshold is anchored at nominal focus (see `Recipe.threshold`), so the canvas
        prints with the same resist threshold the Bossung curve was measured with at that defocus. Dose is not applied:
        the scan models it as threshold / dose, which the parameter form does not express."""
        if "params" in self.panels:
            self.params.sp_defocus.setValue(float(np.clip(defocus_nm, -MAX_DEFOCUS, MAX_DEFOCUS)))
        self.statusBar().showMessage(tr("msg.defocus_applied").format(defocus=defocus_nm, dose=dose), 5000)

    def _on_quality(self) -> None:
        self._eng().set_quality(self._quality())
        self.canvas.request_render()

    def _on_language(self) -> None:
        set_language(self.cmb_language.currentData())
        self.retranslate()

    # ------------------------------------------------------------------ history, undo and comparison
    def _snapshot(self, label: StepLabel) -> Snapshot | None:
        eng, frame = self.canvas.engine, self.canvas.frame
        if eng is None or frame is None:
            return None
        epe = frame.epe
        rms = float(np.sqrt(np.mean(epe ** 2))) if len(epe) else 0.0
        worst = float(np.abs(epe).max()) if len(epe) else 0.0
        mask = tuple(eng.fixed_mask) if eng.fixed_mask is not None else None
        return Snapshot(label, np.array(eng.deltas, dtype=float), rms, worst, mask=mask,
                        assists=self._assist_state())

    def commit(self, label: StepLabel) -> None:
        """Record the mask as it is now. Renders first, so the EPE on the step is the number the user is looking at."""
        if self.canvas.engine is None or self.busy:
            return
        self.canvas.render_now()
        snapshot = self._snapshot(label)
        trimmed = self.history.trimmed
        if snapshot is not None and self.history.push(snapshot):
            self._age_ghost(self.history.trimmed - trimmed)
            self._sync_history()

    def _reset_history(self, label: StepLabel) -> None:
        """A new layout has no history of its own, and nothing earlier can be compared against it."""
        snapshot = self._snapshot(label)
        if snapshot is None:
            return
        self.history.reset(snapshot)
        self._ghost_index = None
        self.canvas.set_ghost(None)
        self._sync_history()

    def _apply_snapshot(self, snapshot: Snapshot | None) -> None:
        eng = self.canvas.engine
        if snapshot is None or eng is None:
            return
        if snapshot.mask is None and len(snapshot.deltas) != len(eng.deltas):
            return
        if snapshot.assists is not None:
            self._apply_assist_state(snapshot.assists)
        before = (eng.grid.nx, eng.grid.ny)
        if snapshot.mask is None:
            if len(snapshot.deltas) == len(eng.deltas):
                eng.deltas[:] = snapshot.deltas
            eng.set_fixed_mask(None)
        else:
            eng.set_fixed_mask(list(snapshot.mask))
        eng.set_assists(self._assists())
        if (eng.grid.nx, eng.grid.ny) != before:
            self.canvas.fit()
        if eng.fixed_mask is not None and self.canvas.selected is not None:
            self.canvas.selected = None
            self.canvas.selectionChanged.emit(None)
        self._sync_layers()
        self._sync_window()
        self.canvas.render_now()
        self._sync_history()

    def undo(self) -> None:
        self._apply_snapshot(self.history.undo())

    def redo(self) -> None:
        self._apply_snapshot(self.history.redo())

    def restore_step(self, index: int) -> None:
        self._apply_snapshot(self.history.go_to(index))

    def set_ghost(self, index: object) -> None:
        """Outline the mask of an earlier step on the canvas, or stop comparing."""
        self._ghost_index = index if isinstance(index, int) else None
        self._sync_ghost()

    def _age_ghost(self, dropped: int) -> None:
        """Absolute step indices shift when the history drops its oldest entries; the comparison must not drift onto a
        different step, and a comparison whose own step was dropped has to go."""
        if self._ghost_index is None or dropped <= 0:
            return
        self._ghost_index -= dropped
        if self._ghost_index < 0:
            self._ghost_index = None
            self.canvas.set_ghost(None)

    def _sync_ghost(self) -> None:
        eng = self.canvas.engine
        entries = self.history.entries
        snapshot = entries[self._ghost_index] if self._ghost_index is not None and self._ghost_index < len(entries) \
            else None
        if snapshot is None or eng is None or (snapshot.mask is None and len(snapshot.deltas) != len(eng.deltas)):
            self._ghost_index = None
            self.canvas.set_ghost(None)
        else:
            mask = list(snapshot.mask) if snapshot.mask is not None else eng.fl.build(snapshot.deltas.tolist())
            self.canvas.set_ghost(mask)
        self._sync_history()

    def _sync_history(self) -> None:
        if "history" in self.panels:
            self.history_panel.set_history(self.history, self._ghost_index)
        self.act_undo.setEnabled(self.history.can_undo and not self.busy)
        self.act_redo.setEnabled(self.history.can_redo and not self.busy)

    def _on_correction(self, kind: str) -> None:
        index = self.canvas.selected
        self.commit(step_label("hist.drag" if kind == "drag" else "hist.nudge", i=index))

    # ------------------------------------------------------------------ guided actions
    def do_step(self, kind: str) -> None:
        """Perform one guided action, named by the same strings the guide buttons and a lesson rail use.

        The grammar is the lesson one (:data:`noviceopc.lessons.runner.ACTIONS`), so a step's `action` string can be
        handed straight in; `params` and `select:worst` are the guide's older names and still mean what they did. A verb
        a view cannot honour (a panel it did not load) is skipped quietly: the step then relies on its check, which is
        what the learner sees anyway."""
        verb, _, arg = kind.partition(":")
        if verb == "observe":
            return
        if verb == "params":
            self.show_panel("params")
        elif verb == "show":
            self.show_panel(arg)
        elif verb == "case" and arg:
            self.load_case(arg)
        elif verb == "node" and arg:
            self.apply_node(node_by_key(arg))
        elif verb == "threshold" and arg:
            self.apply_threshold(arg)
        elif verb == "drag" and arg:
            self.drag_worst(arg)
        elif verb == "auto":
            self.auto_steps(int(arg) if arg else 1)
        elif verb == "reset":
            self.reset_corrections()
        elif verb == "select" and arg == "worst":
            self.select_worst()

    def show_panel(self, key: str) -> None:
        """Bring one loaded panel forward: a tab to the front, a dock raised; a panel not loaded is unchanged."""
        if key not in self.panels:
            return
        if key in self.docks and key != "side":
            self.docks[key].show()
            self.docks[key].raise_()
            return
        if "side" in self.docks:
            self.docks["side"].show()
        self.tabs.setCurrentWidget(self.panels[key])

    def threshold(self) -> float:
        """The resist threshold the engine is printing at."""
        return float(cast(ConstantThreshold, self._eng().pm.resist).threshold)

    def base_threshold(self) -> float:
        """The threshold the optics on screen anchor at: what a lesson's `threshold:raised` is measured against."""
        return float(self._recipe().threshold())

    def apply_threshold(self, arg: str) -> None:
        """A lesson's `threshold:` argument: `+0.03` moves the threshold, `0.31` sets it -- the runner's grammar.

        The form keeps the rounded readout and the engine keeps the exact number, the way `reanchor` splits the two.
        No history step: the history holds masks (see :class:`~noviceopc.gui.history.Snapshot`), and a threshold does
        not move one."""
        value = float(arg)
        target = self.threshold() + value if arg[0] in "+-" else value
        if "params" in self.panels:
            self.params.set_threshold(target)                    # the readout follows, and its signal applies it
        self._eng().set_resist(ConstantThreshold(target))
        self._sync_window()
        self.canvas.request_render()

    def nudge_threshold(self, delta: float) -> None:
        """Move the resist threshold by `delta` (the guide's older name for `apply_threshold`)."""
        self.apply_threshold(f"{delta:+g}")

    def drag_worst(self, arg: str) -> None:
        """Push the fragment with the largest |EPE| by `arg`'s nm, in the direction that cancels its error."""
        where, _, distance = arg.partition(":")
        if where != "worst" or not distance:
            raise ValueError(f"the drag action is written drag:worst:<nm>, not drag:{arg}")
        frame = self.canvas.frame
        if frame is None or not len(frame.epe):
            return
        if self._eng().fixed_mask is not None:
            self.statusBar().showMessage(tr("msg.opc_locked"), 6000)
            return
        index = int(np.argmax(np.abs(frame.epe)))
        sign = 1.0 if frame.epe[index] >= 0 else -1.0        # positive EPE = printed too large: the edge comes in
        deltas = np.array(self._eng().deltas, dtype=float)
        deltas[index] = float(np.clip(deltas[index] - sign * float(distance), -MAX_BIAS, MAX_BIAS))
        self._eng().deltas = deltas
        self.canvas.selected = index
        self.canvas.selectionChanged.emit(index)
        self.canvas.request_render()
        self.commit(step_label("hist.drag", i=index))

    def select_worst(self) -> None:
        """Pick the fragment with the largest placement error -- the one worth looking at first."""
        frame = self.canvas.frame
        if frame is None or not len(frame.epe):
            return
        self.canvas.selected = int(np.argmax(np.abs(frame.epe)))
        self.canvas.selectionChanged.emit(self.canvas.selected)
        self.canvas.update()

    def show_term(self, key: str) -> None:
        """Open the glossary at one term, for a view that mentions it."""
        if "glossary" not in self.panels:
            return
        self.tabs.setCurrentWidget(self.glossary)
        self.glossary.show_term(key)

    # ------------------------------------------------------------------ actions
    def _set_mode(self, mode: str) -> None:
        self.canvas.mode = mode
        self.act_edit.setChecked(mode == "edit")
        self.act_draw.setChecked(mode == "draw")

    def reset_corrections(self) -> None:
        eng = self._eng()
        before = (eng.grid.nx, eng.grid.ny)
        eng.deltas[:] = 0.0
        if eng.fixed_mask is not None:
            eng.set_fixed_mask(None)
            if (eng.grid.nx, eng.grid.ny) != before:
                self.canvas.fit()
            self.canvas.selected = None
            self.canvas.selectionChanged.emit(None)
        self.canvas.request_render()
        self.commit(step_label("hist.reset"))

    def auto_step(self) -> None:
        """One EPE-feedback iteration on every fragment: move the mask edge against the placement error."""
        eng, frame = self._eng(), self.canvas.frame
        if frame is None:
            return
        if eng.fixed_mask is not None:
            self.statusBar().showMessage(tr("msg.opc_locked"), 6000)
            return
        eng.deltas = feedback_step(eng.deltas, frame.epe)
        self.canvas.request_render()
        self.commit(step_label("hist.auto"))

    def auto_steps(self, count: int = 1) -> None:
        """`count` feedback iterations as one history step. Each round renders, so the next one sees its own error
        instead of the frame from before the first."""
        eng, frame = self._eng(), self.canvas.frame
        if frame is None:
            return
        if eng.fixed_mask is not None:
            self.statusBar().showMessage(tr("msg.opc_locked"), 6000)
            return
        for _ in range(max(1, count)):
            current = self.canvas.frame
            if current is None:
                return
            eng.deltas = feedback_step(eng.deltas, current.epe)
            self.canvas.render_now()
        self.commit(step_label("hist.auto"))

    # ------------------------------------------------------------------ automatic OPC
    def _opc_model(self) -> ProcessModel:
        """A process model matching the screen, with its own imager so the worker shares no kernel cache."""
        eng = self._eng()
        return ProcessModel(Optics.of(eng.imager).imager(), eng.pm.resist, eng.pm.tone, eng.pm.pixel,
                            eng.pm.margin, eng.pm.supersample)

    def auto_opc(self) -> None:
        """Open the auto OPC dialog; the kernel runs on its worker, the accepted result is applied as one step."""
        if self.busy or self.canvas.engine is None:
            return
        target = self._target()
        if not target:
            self.statusBar().showMessage(tr("msg.sraf_no_target"), 5000)
            return
        dialog = AutoOpcDialog(self, target, self._opc_model(), self._opc_options,
                               config_path=self._opc_config_path, has_assists=bool(self.assists))
        if not dialog.exec() or dialog.opc_result is None or dialog.opc_options is None:
            return
        self._opc_options = dialog.opc_options
        self._opc_config_path = dialog.config_path
        self._apply_auto_opc(dialog.opc_result, dialog.opc_options)

    def _apply_auto_opc(self, result: OPCResult, options: OPCOptions) -> bool:
        """Apply a kernel OPC result to the layout as one history step (undoable and comparable).

        A result that is a set of fragment shifts (the model stage, a bias-only rule stage) goes into the fragments'
        deltas, so they stay draggable; anything else (serifs, hammerheads, inverse contours) becomes a fixed corrected
        mask. Bars from the kernel's sraf stage replace the target's assist layer; other assist layers stay as they
        are, since the kernel corrected the target alone."""
        eng = self._eng()
        target = self._target()
        if not target or not result.polygons:
            return False
        stage = result.stage_used or "model"
        recovered = recover_deltas(eng.fl, result.polygons)
        new_mask: list[Polygon] | None = None if recovered is not None else list(result.polygons)
        new_deltas = np.asarray(recovered, dtype=float) if recovered is not None else None

        sraf_on = "sraf" in options.stages
        # Inverse (ILT) results carry the assists they were evaluated with even without the sraf stage; dropping them
        # would apply a different mask from the one whose EPE was reported. Both cases replace the assist layer.
        apply_srafs = sraf_on or stage == "inverse"
        key: Layer | None = None
        new_srafs: list[Polygon] | None = None
        if apply_srafs:
            key = assist_key(target, occupied=list(self.polygons), existing=sorted(self.assists))
            new_srafs = [replace(p, layer=key[0], datatype=key[1]) for p in result.srafs]
        plan_polys = dict(self.polygons)
        plan_assists = set(self.assists)
        if apply_srafs and key is not None:
            if new_srafs:
                plan_polys[key] = new_srafs
                plan_assists.add(key)
            else:
                plan_polys.pop(key, None)
                plan_assists.discard(key)
        if new_mask is not None:
            plan_mask = new_mask
        elif new_deltas is not None:
            plan_mask = eng.fl.build(list(new_deltas))
        else:
            return False
        plan_assist_polys = [p for k in sorted(plan_assists) for p in plan_polys.get(k, [])]
        grid = eng.pm.grid_for(plan_mask + plan_assist_polys)
        if grid.nx * grid.ny > MAX_GRID_PIXELS:
            QMessageBox.warning(self, tr("action.opc"),
                                tr("msg.opc_too_large").format(nx=grid.nx, ny=grid.ny, limit=MAX_GRID_PIXELS))
            return False

        before_grid = (eng.grid.nx, eng.grid.ny)
        if apply_srafs and key is not None:
            if new_srafs:
                self.polygons[key] = new_srafs
                self.visible.add(key)
                self.simulated.discard(key)
                self.assists.add(key)
            else:
                self.polygons.pop(key, None)
                self.visible.discard(key)
                self.simulated.discard(key)
                self.assists.discard(key)
        eng.set_fixed_mask(new_mask)
        if new_deltas is not None:
            eng.deltas[:] = new_deltas
        eng.set_assists(self._assists())
        if (eng.grid.nx, eng.grid.ny) != before_grid:
            self.canvas.fit()
        self.canvas.selected = None
        self.canvas.selectionChanged.emit(None)
        self._sync_layers()
        self._sync_window()
        self.canvas.render_now()
        self.commit(step_label("hist.opc", stage=stage))
        frame = self.canvas.frame
        rms = float(np.sqrt(np.mean(frame.epe ** 2))) if frame is not None and len(frame.epe) else 0.0
        iters = max((int(entry.get("iter", 0)) for entry in result.log), default=0)
        self.statusBar().showMessage(tr("msg.opc_applied").format(stage=stage, n=iters, rms=rms), 6000)
        return True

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
        if "layers" in self.panels:
            self.tabs.setCurrentWidget(self.layers)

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
        self._update_status()
        if "inspector" in self.panels:
            self.inspector.set_context(self.canvas.engine, frame, self.canvas.selected)

    def _on_selection(self, _index: int | None) -> None:
        self._update_status()
        if "inspector" in self.panels:
            self.inspector.set_context(self.canvas.engine, self.canvas.frame, self.canvas.selected)

    def _update_status(self) -> None:
        """Every read-out in the status bar, from the engine and the frame on screen.

        One place, so a language switch reaches all of them: the frame time used to be written only when a frame
        arrived, and stayed in the old language until the next render."""
        eng, frame = self.canvas.engine, self.canvas.frame
        if eng is None:
            return
        self.lbl_grid.setText(tr("status.grid").format(nx=eng.grid.nx, ny=eng.grid.ny, pixel=eng.grid.pixel))
        if frame is None:
            return
        self.lbl_frame.setText(tr("status.frame").format(ms=frame.seconds * 1e3))
        rms = float(np.sqrt(np.mean(frame.epe ** 2))) if len(frame.epe) else 0.0
        mx = float(np.abs(frame.epe).max()) if len(frame.epe) else 0.0
        self.lbl_epe.setText(tr("status.epe").format(rms=rms, max=mx))
        i = self.canvas.selected
        if i is None:
            self.lbl_selected.setText(tr("status.none"))
        else:
            self.lbl_selected.setText(tr("status.selected").format(i=i, delta=eng.deltas[i], epe=frame.epe[i]))
