"""Interactive drag-edge preview: fragment mapping, incremental rasterisation, quality tiers.

No Qt here -- the GUI layer draws what :class:`PreviewEngine` returns."""
from __future__ import annotations

from .engine import Frame, PreviewEngine
from .mapping import ViewTransform, drag_delta, fragment_segments, hit_test
from .quality import DRAFT, HIGH, STANDARD, TIERS, Quality
from .raster import rasterize_block

__all__ = ["DRAFT", "HIGH", "STANDARD", "TIERS", "Frame", "PreviewEngine", "Quality", "ViewTransform",
           "drag_delta", "fragment_segments", "hit_test", "rasterize_block"]
