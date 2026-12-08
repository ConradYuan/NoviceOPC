"""The process layer: optics, sampling, mask tone and the anchored resist that turn a layout into a print.

No Qt here. ``from noviceopc.process import ...`` is the headless entry point for library users; the GUI and the CLI
both build their models through it."""
from __future__ import annotations

from .anchor import anchor_threshold, anchored_model, resist_threshold
from .presets import CASES, NODES, case_by_key, node_by_key, node_matching
from .recipe import Case, Node, Optics, Recipe, Text, prewarm

__all__ = ["CASES", "NODES", "Case", "Node", "Optics", "Recipe", "Text", "anchor_threshold", "anchored_model",
           "case_by_key", "node_by_key", "node_matching", "prewarm", "resist_threshold"]
