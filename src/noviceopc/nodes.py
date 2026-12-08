"""Process-node presets: the scanner recipe a node was patterned with.

A node is optics and sampling only -- wavelength, NA, immersion index, illumination, pixel, margin. The layout stays
whatever the user has drawn, which is the point: the same polygons printed at 500 nm and at 22 nm show what a node can
and cannot resolve. The resist threshold is re-anchored on the node's own feature size, because anchoring on a 90 nm
line makes no sense at 436 nm.

No Qt here, so ``noviceopc`` and the library API can use the presets headless."""
from __future__ import annotations

from dataclasses import dataclass

from .anchor import anchored_model
from .kernel.opc.common import ProcessModel
from .kernel.optics import Imager, Source

Text = dict[str, str]          # {'zh': ..., 'en': ...}


@dataclass(frozen=True)
class Node:
    key: str
    title: Text
    summary: Text
    wavelength: float
    na: float
    source: Source
    anchor_cd: float            # the node's own feature size; the threshold is anchored on it
    n_image: float = 1.0        # immersion index; only the defocus phase depends on it
    defocus_nm: float = 0.0
    pixel: float = 8.0
    margin: float = 480.0

    @property
    def kernel_nm(self) -> float:
        """Side of the SOCS kernel domain the imager uses by default (8 lambda / NA)."""
        return 8.0 * self.wavelength / self.na

    @property
    def cutoff_pitch(self) -> float:
        """Smallest resolvable dense line/space pitch, lambda / (NA (1 + sigma_out))."""
        return self.wavelength / (self.na * (1.0 + self.source.sigma_max))

    def imager(self) -> Imager:
        return Imager(self.wavelength, self.na, self.source, self.defocus_nm, n_image=self.n_image)

    def margin_for(self, extent: float) -> float:
        """Simulation margin for a layout whose bounding box is `extent` nm wide.

        The preview wraps its field periodically, so the field has to be at least one kernel domain wide or the kernel
        folds back onto the layout. Old nodes have micrometre-sized kernels, hence the large margins."""
        return max(self.margin, 0.5 * (self.kernel_nm - extent))

    def process_model(self, tone: str = "clear_field", shape: str = "line") -> ProcessModel:
        """Constant-threshold model whose threshold prints an isolated `anchor_cd` line (or hole) at its drawn size."""
        return anchored_model(self.imager(), self.anchor_cd, tone, shape, self.pixel, self.margin)


NODES: list[Node] = [
    Node("node_500",
         {"zh": "500 nm（g 线）", "en": "500 nm (g-line)"},
         {"zh": "436 nm 汞灯 g 线，NA 0.35，常规照明 σ 0.6。步进机时代的节点，最小密集线距约 780 nm——"
                "拿 90 nm 的版图过来会什么都印不出来，这本身就是结论。",
          "en": "436 nm mercury g-line, NA 0.35, conventional sigma 0.6. A stepper-era node whose smallest dense "
                "pitch is about 780 nm -- a 90 nm layout prints nothing at all, which is itself the lesson."},
         436.0, 0.35, Source.conventional(0.6), anchor_cd=500.0, pixel=48.0),
    Node("node_350",
         {"zh": "350 nm（i 线）", "en": "350 nm (i-line)"},
         {"zh": "365 nm i 线，NA 0.55，常规照明 σ 0.6。最小密集线距约 415 nm。",
          "en": "365 nm i-line, NA 0.55, conventional sigma 0.6. Smallest dense pitch about 415 nm."},
         365.0, 0.55, Source.conventional(0.6), anchor_cd=350.0, pixel=32.0),
    Node("node_250",
         {"zh": "250 nm（KrF）", "en": "250 nm (KrF)"},
         {"zh": "248 nm KrF 准分子激光，NA 0.70，常规照明 σ 0.7。最小密集线距约 210 nm。",
          "en": "248 nm KrF excimer, NA 0.70, conventional sigma 0.7. Smallest dense pitch about 210 nm."},
         248.0, 0.70, Source.conventional(0.7), anchor_cd=250.0, pixel=16.0),
    Node("node_180",
         {"zh": "180 nm（KrF）", "en": "180 nm (KrF)"},
         {"zh": "248 nm KrF，NA 0.80，环形照明 σ 0.5–0.8。离轴照明开始普及，最小密集线距约 170 nm。",
          "en": "248 nm KrF, NA 0.80, annular sigma 0.5-0.8. Off-axis illumination arrives; smallest dense pitch about "
                "170 nm."},
         248.0, 0.80, Source.annular(0.5, 0.8), anchor_cd=180.0, pixel=16.0),
    Node("node_130",
         {"zh": "130 nm（ArF 干法）", "en": "130 nm (ArF dry)"},
         {"zh": "193 nm ArF，NA 0.85，环形照明 σ 0.55–0.85。最小密集线距约 125 nm。",
          "en": "193 nm ArF, NA 0.85, annular sigma 0.55-0.85. Smallest dense pitch about 125 nm."},
         193.0, 0.85, Source.annular(0.55, 0.85), anchor_cd=130.0),
    Node("node_90",
         {"zh": "90 nm（ArF 干法）", "en": "90 nm (ArF dry)"},
         {"zh": "193 nm ArF，NA 0.93，环形照明 σ 0.6–0.9。干法光刻的极限，最小密集线距约 110 nm。",
          "en": "193 nm ArF, NA 0.93, annular sigma 0.6-0.9. The limit of dry lithography; smallest dense pitch about "
                "110 nm."},
         193.0, 0.93, Source.annular(0.6, 0.9), anchor_cd=90.0),
    Node("node_65",
         {"zh": "65 nm（ArF 浸没）", "en": "65 nm (ArF immersion)"},
         {"zh": "193 nm ArF 浸没（n 1.44），NA 1.20，环形照明 σ 0.6–0.9。浸没把 NA 推过 1，最小密集线距约 85 nm。",
          "en": "193 nm ArF immersion (n 1.44), NA 1.20, annular sigma 0.6-0.9. Immersion pushes NA past 1; smallest "
                "dense pitch about 85 nm."},
         193.0, 1.20, Source.annular(0.6, 0.9), anchor_cd=65.0, n_image=1.44),
    Node("node_45",
         {"zh": "45 nm（ArF 浸没）", "en": "45 nm (ArF immersion)"},
         {"zh": "193 nm ArF 浸没（n 1.44），NA 1.35，四极照明 σ 0.6–0.9。最小密集线距约 75 nm。",
          "en": "193 nm ArF immersion (n 1.44), NA 1.35, quasar sigma 0.6-0.9. Smallest dense pitch about 75 nm."},
         193.0, 1.35, Source.quasar(0.6, 0.9), anchor_cd=45.0, n_image=1.44),
    Node("node_28",
         {"zh": "28 nm（ArF 浸没 + 双重图形）", "en": "28 nm (ArF immersion + double patterning)"},
         {"zh": "193 nm ArF 浸没（n 1.44），NA 1.35，四极照明 σ 0.6–0.9。单次曝光的密集线距停在约 75 nm，28 nm 的密集"
                "图形要靠双重图形技术——这里只能看孤立线。",
          "en": "193 nm ArF immersion (n 1.44), NA 1.35, quasar sigma 0.6-0.9. A single exposure stops at about 75 nm "
                "dense pitch, so 28 nm dense features need double patterning -- only isolated lines print here."},
         193.0, 1.35, Source.quasar(0.6, 0.9), anchor_cd=28.0, n_image=1.44),
    Node("node_22",
         {"zh": "22 nm（EUV）", "en": "22 nm (EUV)"},
         {"zh": "13.5 nm EUV，NA 0.33，常规照明 σ 0.8。波长一下缩短 14 倍，最小密集线距约 23 nm；注意标量模型没有"
                "EUV 掩模的三维效应。",
          "en": "13.5 nm EUV, NA 0.33, conventional sigma 0.8. The wavelength drops 14-fold and the smallest dense "
                "pitch falls to about 23 nm; note that a scalar model has none of the EUV mask 3-D effects."},
         13.5, 0.33, Source.conventional(0.8), anchor_cd=22.0, pixel=4.0, margin=200.0),
]

_BY_KEY: dict[str, Node] = {n.key: n for n in NODES}
_MODEL_CACHE: dict[tuple, ProcessModel] = {}


def node_by_key(key: str) -> Node:
    if key not in _BY_KEY:
        raise KeyError(f"unknown node {key!r}; have {', '.join(_BY_KEY)}")
    return _BY_KEY[key]


def cached_process_model(node: Node, tone: str = "clear_field", shape: str = "line") -> ProcessModel:
    """`Node.process_model` with a cache: the anchor simulation costs up to a few seconds and never changes."""
    key = (node.wavelength, node.na, repr(node.source), node.defocus_nm, node.n_image, node.anchor_cd, node.pixel,
           node.margin, tone, shape)
    if key not in _MODEL_CACHE:
        _MODEL_CACHE[key] = node.process_model(tone, shape)
    return _MODEL_CACHE[key]


def node_matching(imager: Imager) -> Node | None:
    """The preset an imager was built from, or None when the user has moved off it."""
    for n in NODES:
        if (n.wavelength == imager.wavelength and n.na == imager.na and n.n_image == imager.n_image
                and n.defocus_nm == imager.defocus_nm and repr(n.source) == repr(imager.source)):
            return n
    return None
