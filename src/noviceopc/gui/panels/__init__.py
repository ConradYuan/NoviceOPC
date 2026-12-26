"""The dock panels, as data: what to build, where it goes and what it is wired to.

Adding a panel is one entry in :data:`PANELS`. The window builds whatever is listed here, retranslates it, locks it
while an engine is being prepared and offers it in the View menu -- it never names a panel in a hardcoded tuple, so a
new view does not mean touching the window's construction code.

`wire` is where a panel's signals meet the window's actions. Keeping it next to the panel means the answer to "what
does this panel actually do" is one function long, and the window keeps owning the engine and the layout.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtWidgets import QWidget

from .cases import CasesPanel
from .glossary import GlossaryPanel
from .guide import GuidePanel
from .history import HistoryPanel
from .inspect import InspectorPanel
from .layers import LayersPanel
from .params import ParamsPanel
from .sraf import SrafPanel
from .window import WindowPanel

SIDE = "right"        # a tab of the dock beside the canvas
BOTTOM = "bottom"     # the dock under the canvas, for views that want width rather than height


@dataclass(frozen=True)
class PanelSpec:
    """One dock panel: how to build it, where it docks, and how it talks to the window."""

    key: str
    title: str                                         # i18n key of the tab / dock title
    factory: Callable[[], QWidget]
    area: str = SIDE
    wire: Callable[[Any, Any], None] | None = None

    def lock(self, panel: QWidget, on: bool) -> None:
        """Enable or disable the panel while an engine is being prepared, for panels that can be locked."""
        setter = getattr(panel, "set_interactive", None)
        if setter is not None:
            setter(on)


def _wire_guide(window: Any, panel: GuidePanel) -> None:
    panel.actionRequested.connect(window.do_step)


def _wire_params(window: Any, panel: ParamsPanel) -> None:
    panel.opticsEdited.connect(window.on_optics_edited)
    panel.thresholdEdited.connect(window.on_threshold_edited)
    panel.nodeChosen.connect(window.on_node_chosen)
    panel.reanchorRequested.connect(window.reanchor)
    panel.notice.connect(lambda text: window.statusBar().showMessage(text, 6000))


def _wire_cases(window: Any, panel: CasesPanel) -> None:
    panel.loadRequested.connect(window.load_case)


def _wire_layers(window: Any, panel: LayersPanel) -> None:
    panel.visibilityChanged.connect(window.on_visibility)
    panel.simulationChanged.connect(window.on_simulation)
    panel.resultLayersChanged.connect(window.canvas.set_result_layers)


def _wire_sraf(window: Any, panel: SrafPanel) -> None:
    panel.placeAssistsRequested.connect(window.place_assists)
    panel.clearAssistsRequested.connect(window.clear_assists)


def _wire_window(window: Any, panel: WindowPanel) -> None:
    panel.pointPicked.connect(window.apply_defocus)


def _wire_inspector(window: Any, panel: InspectorPanel) -> None:
    panel.termRequested.connect(window.show_term)
    panel.worstRequested.connect(window.select_worst)


def _wire_history(window: Any, panel: HistoryPanel) -> None:
    panel.undoRequested.connect(window.undo)
    panel.redoRequested.connect(window.redo)
    panel.restoreRequested.connect(window.restore_step)
    panel.ghostRequested.connect(window.set_ghost)


PANELS: tuple[PanelSpec, ...] = (
    PanelSpec("guide", "tab.guide", GuidePanel, wire=_wire_guide),
    PanelSpec("params", "tab.params", ParamsPanel, wire=_wire_params),
    PanelSpec("cases", "tab.cases", CasesPanel, wire=_wire_cases),
    PanelSpec("layers", "tab.layers", LayersPanel, wire=_wire_layers),
    PanelSpec("sraf", "tab.sraf", SrafPanel, wire=_wire_sraf),
    PanelSpec("window", "tab.window", WindowPanel, wire=_wire_window),
    PanelSpec("history", "tab.history", HistoryPanel, wire=_wire_history),
    PanelSpec("glossary", "tab.glossary", GlossaryPanel),
    PanelSpec("inspector", "dock.inspector", InspectorPanel, area=BOTTOM, wire=_wire_inspector),
)

# Every registered panel, in registry order: what the window builds when nobody asks for a subset (a lesson asks).
DEFAULT_PANELS: tuple[str, ...] = tuple(spec.key for spec in PANELS)
