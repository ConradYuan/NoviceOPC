"""The preset library: five teaching cases and ten process nodes.

No Qt here, so ``noviceopc demo`` and ``noviceopc nodes`` run the same data headless as the GUI shows."""
from __future__ import annotations

from ..kernel.geometry import Polygon, rectangle
from ..kernel.optics import Imager, Source
from .recipe import Case, Node, Optics, Recipe


def _lines(n: int, pitch: float, width: float, length: float) -> list[Polygon]:
    x0 = -0.5 * (n - 1) * pitch - width / 2
    return [rectangle(x0 + i * pitch, -length / 2, x0 + i * pitch + width, length / 2) for i in range(n)]


def _line_end_gap(width: float, length: float, gap: float) -> list[Polygon]:
    return [rectangle(-width / 2, -length - gap / 2, width / 2, -gap / 2),
            rectangle(-width / 2, gap / 2, width / 2, length + gap / 2)]


def _t_junction(width: float, arm: float, stem: float) -> list[Polygon]:
    return [rectangle(-arm, -width / 2, arm, width / 2),
            rectangle(-width / 2, -stem, width / 2, -width / 2)]


CASES: list[Case] = [
    Case("isolated_line",
         {"zh": "孤立线", "en": "Isolated line"},
         {"zh": "一条 90 nm 的孤立线。离最近的邻居很远，所以边缘只受光学衍射影响——先在这里理解空中像和阈值。",
          "en": "A single 90 nm line far from any neighbour: its edges only see diffraction. Start here to understand "
                "the aerial image and the threshold."},
         lambda: [rectangle(-45.0, -500.0, 45.0, 500.0)],
         Recipe(Optics(193.0, 1.35, Source.conventional(0.5)))),
    Case("dense_lines",
         {"zh": "密集线", "en": "Dense lines"},
         {"zh": "5 条线、pitch 180 nm。相邻线条的衍射互相干涉，线宽会随位置变化——这是 OPC 最典型的场景。",
          "en": "Five lines at 180 nm pitch. Neighbouring diffraction orders interfere, so the printed width depends "
                "on position -- the classic OPC situation."},
         lambda: _lines(5, 180.0, 90.0, 1000.0),
         Recipe(Optics(193.0, 1.35, Source.annular(0.6, 0.8)))),
    Case("line_end",
         {"zh": "线端", "en": "Line ends"},
         {"zh": "两条线的端头相对，间隙 120 nm。线端回缩（pull-back）是 OPC 里最常见、也最需要 hammerhead 的问题。",
          "en": "Two line ends facing each other across a 120 nm gap. Line-end pull-back is the classic OPC problem "
                "that a hammerhead serif fixes."},
         lambda: _line_end_gap(90.0, 500.0, 120.0),
         Recipe(Optics(193.0, 1.35, Source.conventional(0.6)))),
    Case("t_junction",
         {"zh": "T 型结", "en": "T-junction"},
         {"zh": "一条横线加一条竖线。内角处的光强被两侧抬高，角会往外圆化——拖动内角碎片看 EPE 怎么变。",
          "en": "A horizontal line with a vertical stem. The inner corner receives light from two sides and rounds "
                "outwards -- drag the corner fragments and watch the EPE."},
         lambda: _t_junction(90.0, 450.0, 450.0),
         Recipe(Optics(193.0, 1.35, Source.annular(0.5, 0.8)))),
    Case("contact",
         {"zh": "接触孔", "en": "Contact hole"},
         {"zh": "150 nm 的方形接触孔（暗场掩模）。孔越小，空中像的对比度越低，阈值稍有偏差 CD 就变化很大。",
          "en": "A 150 nm square contact hole on a dark-field mask. The smaller the hole, the lower the image contrast "
                "and the more the CD moves for a small threshold error."},
         lambda: [rectangle(-75.0, -75.0, 75.0, 75.0)],
         Recipe(Optics(193.0, 1.35, Source.quasar(0.5, 0.8)), tone="dark_field", anchor_cd=150.0,
                anchor_shape="hole")),
]


def _node(key, title, summary, wavelength, na, source, anchor_cd, n_image=1.0, pixel=8.0, margin=480.0) -> Node:
    return Node(key, {"zh": title[0], "en": title[1]}, {"zh": summary[0], "en": summary[1]},
                Optics(wavelength, na, source, n_image), anchor_cd, pixel, margin)


NODES: list[Node] = [
    _node("node_500",
          ("500 nm（g 线）", "500 nm (g-line)"),
          ("436 nm 汞灯 g 线，NA 0.35，常规照明 σ 0.6。步进机时代的节点，最小密集线距约 780 nm——"
           "拿 90 nm 的版图过来会什么都印不出来，这本身就是结论。",
           "436 nm mercury g-line, NA 0.35, conventional sigma 0.6. A stepper-era node whose smallest dense "
           "pitch is about 780 nm -- a 90 nm layout prints nothing at all, which is itself the lesson."),
          436.0, 0.35, Source.conventional(0.6), 500.0, pixel=48.0),
    _node("node_350",
          ("350 nm（i 线）", "350 nm (i-line)"),
          ("365 nm i 线，NA 0.55，常规照明 σ 0.6。最小密集线距约 415 nm。",
           "365 nm i-line, NA 0.55, conventional sigma 0.6. Smallest dense pitch about 415 nm."),
          365.0, 0.55, Source.conventional(0.6), 350.0, pixel=32.0),
    _node("node_250",
          ("250 nm（KrF）", "250 nm (KrF)"),
          ("248 nm KrF 准分子激光，NA 0.70，常规照明 σ 0.7。最小密集线距约 210 nm。",
           "248 nm KrF excimer, NA 0.70, conventional sigma 0.7. Smallest dense pitch about 210 nm."),
          248.0, 0.70, Source.conventional(0.7), 250.0, pixel=16.0),
    _node("node_180",
          ("180 nm（KrF）", "180 nm (KrF)"),
          ("248 nm KrF，NA 0.80，环形照明 σ 0.5–0.8。离轴照明开始普及，最小密集线距约 170 nm。",
           "248 nm KrF, NA 0.80, annular sigma 0.5-0.8. Off-axis illumination arrives; smallest dense pitch about "
           "170 nm."),
          248.0, 0.80, Source.annular(0.5, 0.8), 180.0, pixel=16.0),
    _node("node_130",
          ("130 nm（ArF 干法）", "130 nm (ArF dry)"),
          ("193 nm ArF，NA 0.85，环形照明 σ 0.55–0.85。最小密集线距约 125 nm。",
           "193 nm ArF, NA 0.85, annular sigma 0.55-0.85. Smallest dense pitch about 125 nm."),
          193.0, 0.85, Source.annular(0.55, 0.85), 130.0),
    _node("node_90",
          ("90 nm（ArF 干法）", "90 nm (ArF dry)"),
          ("193 nm ArF，NA 0.93，环形照明 σ 0.6–0.9。干法光刻的极限，最小密集线距约 110 nm。",
           "193 nm ArF, NA 0.93, annular sigma 0.6-0.9. The limit of dry lithography; smallest dense pitch about "
           "110 nm."),
          193.0, 0.93, Source.annular(0.6, 0.9), 90.0),
    _node("node_65",
          ("65 nm（ArF 浸没）", "65 nm (ArF immersion)"),
          ("193 nm ArF 浸没（n 1.44），NA 1.20，环形照明 σ 0.6–0.9。浸没把 NA 推过 1，最小密集线距约 85 nm。",
           "193 nm ArF immersion (n 1.44), NA 1.20, annular sigma 0.6-0.9. Immersion pushes NA past 1; smallest "
           "dense pitch about 85 nm."),
          193.0, 1.20, Source.annular(0.6, 0.9), 65.0, n_image=1.44),
    _node("node_45",
          ("45 nm（ArF 浸没）", "45 nm (ArF immersion)"),
          ("193 nm ArF 浸没（n 1.44），NA 1.35，四极照明 σ 0.6–0.9。最小密集线距约 75 nm。",
           "193 nm ArF immersion (n 1.44), NA 1.35, quasar sigma 0.6-0.9. Smallest dense pitch about 75 nm."),
          193.0, 1.35, Source.quasar(0.6, 0.9), 45.0, n_image=1.44),
    _node("node_28",
          ("28 nm（ArF 浸没 + 双重图形）", "28 nm (ArF immersion + double patterning)"),
          ("193 nm ArF 浸没（n 1.44），NA 1.35，四极照明 σ 0.6–0.9。单次曝光的密集线距停在约 75 nm，28 nm 的密集"
           "图形要靠双重图形技术——这里只能看孤立线。",
           "193 nm ArF immersion (n 1.44), NA 1.35, quasar sigma 0.6-0.9. A single exposure stops at about 75 nm "
           "dense pitch, so 28 nm dense features need double patterning -- only isolated lines print here."),
          193.0, 1.35, Source.quasar(0.6, 0.9), 28.0, n_image=1.44),
    _node("node_22",
          ("22 nm（EUV）", "22 nm (EUV)"),
          ("13.5 nm EUV，NA 0.33，常规照明 σ 0.8。波长一下缩短 14 倍，最小密集线距约 23 nm；注意标量模型没有"
           "EUV 掩模的三维效应。",
           "13.5 nm EUV, NA 0.33, conventional sigma 0.8. The wavelength drops 14-fold and the smallest dense "
           "pitch falls to about 23 nm; note that a scalar model has none of the EUV mask 3-D effects."),
          13.5, 0.33, Source.conventional(0.8), 22.0, pixel=4.0, margin=200.0),
]

_BY_CASE: dict[str, Case] = {c.key: c for c in CASES}
_BY_NODE: dict[str, Node] = {n.key: n for n in NODES}


def case_by_key(key: str) -> Case:
    if key not in _BY_CASE:
        raise KeyError(f"unknown case {key!r}; have {', '.join(_BY_CASE)}")
    return _BY_CASE[key]


def node_by_key(key: str) -> Node:
    if key not in _BY_NODE:
        raise KeyError(f"unknown node {key!r}; have {', '.join(_BY_NODE)}")
    return _BY_NODE[key]


def node_matching(imager: Imager) -> Node | None:
    """The preset an imager was built from, or None when the user has moved off it."""
    optics = Optics.of(imager)
    return next((n for n in NODES if n.optics == optics), None)
