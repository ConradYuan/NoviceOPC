"""Preview quality tiers: what is traded away while an edge is being dragged.

The pixel size is deliberately NOT a tier parameter: changing it would invalidate the kernel cache and force a full
re-rasterisation, so it is fixed for the whole session.

  * draft / standard -- used while dragging (standard is the default; it keeps p95 under 100 ms on the 5-line benchmark)
  * high -- used once the drag is released and for export; the padded boundary roughly triples the frame time
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Quality:
    name: str
    energy: float          # SOCS truncation: fraction of the eigenvalue sum that is kept
    supersample: int       # rasterisation sub-samples per pixel per axis
    boundary: str          # 'periodic' (fast, the field wraps) or 'padded' (correct surround)


DRAFT = Quality("draft", 0.90, 2, "periodic")
STANDARD = Quality("standard", 0.95, 4, "periodic")
HIGH = Quality("high", 0.99, 8, "padded")

TIERS = {q.name: q for q in (DRAFT, STANDARD, HIGH)}
