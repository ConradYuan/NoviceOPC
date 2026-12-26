"""Interactive drag-edge preview: fragment mapping, incremental rasterisation, quality tiers.

No Qt here -- the GUI layer draws what :class:`PreviewEngine` returns."""
from __future__ import annotations

from ..process import layout_extent
from .engine import Frame, PreviewEngine
from .factory import engine_for
from .feedback import GAIN, MAX_BIAS, feedback_step
from .fit import recover_deltas
from .mapping import ViewTransform, drag_delta, fragment_layers, fragment_segments, hit_test
from .profile import Profile, cut_width, edge_profile
from .quality import DRAFT, HIGH, STANDARD, TIERS, Quality
from .raster import rasterize_block
from .window import (
                     DEFAULT_DEFOCUS,
                     DEFAULT_DOSES,
                     FocusRow,
                     Point,
                     Probe,
                     Scan,
                     Spec,
                     Window,
                     cd_along,
                     default_probe,
                     drawn_cd,
                     mef,
                     scan,
)

__all__ = ["DEFAULT_DEFOCUS", "DEFAULT_DOSES", "DRAFT", "GAIN", "HIGH", "MAX_BIAS", "STANDARD", "TIERS", "FocusRow",
           "Frame", "Point", "PreviewEngine", "Probe", "Profile", "Quality", "Scan", "Spec", "ViewTransform",
           "Window", "cd_along", "cut_width", "default_probe", "drag_delta", "drawn_cd", "edge_profile", "engine_for",
           "feedback_step", "fragment_layers", "fragment_segments", "hit_test", "layout_extent", "mef",
           "rasterize_block", "recover_deltas", "scan"]
