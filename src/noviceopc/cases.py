"""Teaching case library: ready-made layouts with a process model, shared by the GUI and ``noviceopc demo``.

No Qt here. Every case anchors its resist threshold on an isolated line (or hole) of the feature size, so the printed
size of that reference feature equals the drawn size and the EPE of everything else is a fair 'how far off is it'."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from .kernel.geometry import Polygon, rectangle
from .kernel.opc.common import ProcessModel
from .kernel.optics import Imager, Source
from .kernel.resist import ConstantThreshold
from .preview import STANDARD, PreviewEngine
from .preview.quality import Quality

Text = dict[str, str]          # {'zh': ..., 'en': ...}


def _lines(n: int, pitch: float, width: float, length: float) -> list[Polygon]:
    x0 = -0.5 * (n - 1) * pitch - width / 2
    return [rectangle(x0 + i * pitch, -length / 2, x0 + i * pitch + width, length / 2) for i in range(n)]


def _line_end_gap(width: float, length: float, gap: float) -> list[Polygon]:
    return [rectangle(-width / 2, -length - gap / 2, width / 2, -gap / 2),
            rectangle(-width / 2, gap / 2, width / 2, length + gap / 2)]


def _t_junction(width: float, arm: float, stem: float) -> list[Polygon]:
    return [rectangle(-arm, -width / 2, arm, width / 2),
            rectangle(-width / 2, -stem, width / 2, -width / 2)]


@dataclass(frozen=True)
class Case:
    key: str
    title: Text
    summary: Text
    target: Callable[[], list[Polygon]]
    source: Source
    tone: str = "clear_field"
    na: float = 1.35
    wavelength: float = 193.0
    defocus_nm: float = 0.0
    anchor_cd: float = 90.0
    anchor_shape: str = "line"            # 'line' | 'hole'
    pixel: float = 8.0
    margin: float = 480.0

    def imager(self) -> Imager:
        return Imager(self.wavelength, self.na, self.source, self.defocus_nm)

    def process_model(self) -> ProcessModel:
        """Process model whose threshold makes the isolated anchor feature print at its drawn size."""
        return ProcessModel.anchored(self.imager(), self.anchor_cd, self.tone, self.anchor_shape, self.pixel,
                                     self.margin)

    def engine(self, quality: Quality = STANDARD) -> PreviewEngine:
        pm = self.process_model()
        return PreviewEngine(self.target(), pm.imager, pm.resist, self.tone, self.pixel, self.margin, quality=quality)


CASES: list[Case] = [
    Case("isolated_line",
         {"zh": "孤立线", "en": "Isolated line"},
         {"zh": "一条 90 nm 的孤立线。离最近的邻居很远，所以边缘只受光学衍射影响——先在这里理解空中像和阈值。",
          "en": "A single 90 nm line far from any neighbour: its edges only see diffraction. Start here to understand "
                "the aerial image and the threshold."},
         lambda: [rectangle(-45.0, -500.0, 45.0, 500.0)],
         Source.conventional(0.5)),
    Case("dense_lines",
         {"zh": "密集线", "en": "Dense lines"},
         {"zh": "5 条线、pitch 180 nm。相邻线条的衍射互相干涉，线宽会随位置变化——这是 OPC 最典型的场景。",
          "en": "Five lines at 180 nm pitch. Neighbouring diffraction orders interfere, so the printed width depends "
                "on position -- the classic OPC situation."},
         lambda: _lines(5, 180.0, 90.0, 1000.0),
         Source.annular(0.6, 0.8)),
    Case("line_end",
         {"zh": "线端", "en": "Line ends"},
         {"zh": "两条线的端头相对，间隙 120 nm。线端回缩（pull-back）是 OPC 里最常见、也最需要 hammerhead 的问题。",
          "en": "Two line ends facing each other across a 120 nm gap. Line-end pull-back is the classic OPC problem "
                "that a hammerhead serif fixes."},
         lambda: _line_end_gap(90.0, 500.0, 120.0),
         Source.conventional(0.6)),
    Case("t_junction",
         {"zh": "T 型结", "en": "T-junction"},
         {"zh": "一条横线加一条竖线。内角处的光强被两侧抬高，角会往外圆化——拖动内角碎片看 EPE 怎么变。",
          "en": "A horizontal line with a vertical stem. The inner corner receives light from two sides and rounds "
                "outwards -- drag the corner fragments and watch the EPE."},
         lambda: _t_junction(90.0, 450.0, 450.0),
         Source.annular(0.5, 0.8)),
    Case("contact",
         {"zh": "接触孔", "en": "Contact hole"},
         {"zh": "150 nm 的方形接触孔（暗场掩模）。孔越小，空中像的对比度越低，阈值稍有偏差 CD 就变化很大。",
          "en": "A 150 nm square contact hole on a dark-field mask. The smaller the hole, the lower the image contrast "
                "and the more the CD moves for a small threshold error."},
         lambda: [rectangle(-75.0, -75.0, 75.0, 75.0)],
         Source.quasar(0.5, 0.8),
         tone="dark_field", anchor_cd=150.0, anchor_shape="hole"),
]

_BY_KEY: dict[str, Case] = {c.key: c for c in CASES}
_ANCHOR_CACHE: dict[tuple, ProcessModel] = {}


def case_by_key(key: str) -> Case:
    if key not in _BY_KEY:
        raise KeyError(f"unknown case {key!r}; have {', '.join(_BY_KEY)}")
    return _BY_KEY[key]


def _anchor_key(case: Case) -> tuple:
    return (case.wavelength, case.na, repr(case.source), case.defocus_nm, case.tone, case.anchor_cd, case.anchor_shape,
            case.pixel, case.margin)


def is_anchored(case: Case) -> bool:
    """Whether :func:`cached_process_model` already has this case's anchor simulation."""
    return _anchor_key(case) in _ANCHOR_CACHE


def cached_process_model(case: Case) -> ProcessModel:
    """`Case.process_model` with a cache: the anchor simulation costs about a second and the result never changes."""
    key = _anchor_key(case)
    if key not in _ANCHOR_CACHE:
        _ANCHOR_CACHE[key] = case.process_model()
    return _ANCHOR_CACHE[key]


def prewarm(cases: Iterable[Case] | None = None, stop: Callable[[], bool] | None = None) -> None:
    """Run the anchor simulation of every case that is not cached yet.

    Qt-free, so the GUI can call it on a worker thread; that is what makes switching to a case the user has not opened
    yet as fast as switching back to one they have. `stop` is polled between cases so a closing window is not kept
    waiting for the whole list."""
    for c in (CASES if cases is None else cases):
        if stop is not None and stop():
            return
        if not is_anchored(c):
            cached_process_model(c)


def engine_for(case: Case, quality: Quality = STANDARD) -> PreviewEngine:
    pm = cached_process_model(case)
    return PreviewEngine(case.target(), pm.imager, pm.resist, case.tone, case.pixel, case.margin, quality=quality)


def anchored_threshold(pm: ProcessModel) -> float:
    """The threshold of a model built by :meth:`Case.process_model`, which is always a constant-threshold resist."""
    if not isinstance(pm.resist, ConstantThreshold):
        raise TypeError(f"expected a constant-threshold resist, got {type(pm.resist).__name__}")
    return pm.resist.threshold
