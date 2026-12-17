"""The process layer: optics, sampling, mask tone and the anchored resist that turn a layout into a print.

No Qt here. ``from noviceopc.process import ...`` is the headless entry point for library users; the GUI and the CLI
both build their models through it."""
from __future__ import annotations

from .anchor import anchor_threshold, anchored_model, resist_threshold
from .layout_io import busiest_layer, layers_of, read_polygons, write_polygons
from .presets import CASES, NODES, case_by_key, node_by_key, node_matching
from .recipe import Case, Node, Optics, Recipe, Text, layout_extent, prewarm
from .sraf import assist_key, place_assists

__all__ = ["CASES", "NODES", "Case", "Node", "Optics", "Recipe", "Text", "anchor_threshold", "anchored_model",
           "assist_key", "busiest_layer", "case_by_key", "layers_of", "layout_extent", "node_by_key", "node_matching",
           "place_assists", "prewarm", "read_polygons", "resist_threshold", "write_polygons"]
