"""The process layer: optics, sampling, mask tone and the anchored resist that turn a layout into a print.

No Qt here. ``from noviceopc.process import ...`` is the headless entry point for library users; the GUI and the CLI
both build their models through it."""
from __future__ import annotations

from .anchor import anchor_threshold, anchored_model, resist_threshold
from .layout_io import busiest_layer, layers_of, read_polygons, write_polygons
from .presets import CASES, NODES, case_by_key, node_by_key, node_matching
from .recipe import Case, Node, Optics, Recipe, Text, layout_extent, prewarm
from .source import Source
from .source_io import read_source_map, write_source_map
from .sraf import SrafRule, assist_key, place_assists, place_rules

__all__ = ["CASES", "NODES", "Case", "Node", "Optics", "Recipe", "Source", "SrafRule", "Text", "anchor_threshold",
           "anchored_model", "assist_key", "busiest_layer", "case_by_key", "layers_of", "layout_extent",
           "node_by_key", "node_matching", "place_assists", "place_rules", "prewarm", "read_polygons",
           "read_source_map", "resist_threshold", "write_polygons", "write_source_map"]
