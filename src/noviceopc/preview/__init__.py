"""Interactive drag-edge preview: fragment mapping, incremental rasterisation, quality tiers.

No Qt here -- the GUI layer draws what :class:`PreviewEngine` returns."""
from __future__ import annotations

from .engine import Frame, PreviewEngine
from .factory import engine_for, layout_extent
from .mapping import ViewTransform, drag_delta, fragment_layers, fragment_segments, hit_test
from .quality import DRAFT, HIGH, STANDARD, TIERS, Quality
from .raster import rasterize_block

__all__ = ["DRAFT", "HIGH", "STANDARD", "TIERS", "Frame", "PreviewEngine", "Quality", "ViewTransform",
           "drag_delta", "engine_for", "fragment_layers", "fragment_segments", "hit_test", "layout_extent",
           "rasterize_block"]
