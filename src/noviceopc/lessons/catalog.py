"""The bundled course: two shelves and four lessons over the five teaching cases.

The text is data, in both languages, exactly like the case and node presets -- the CLI prints it, the GUI will draw it,
and neither owns it. Numbers quoted in a body are the ones `noviceopc lesson` reports at `--quality standard`; the
checks are deliberately looser than those numbers so a slightly different Qt or BLAS build cannot fail a learner.
"""
from __future__ import annotations

from .model import Lesson, Library, Step

AERIAL_IMAGE = Lesson(
    key="aerial_image",
    title={"zh": "从掩模到空中像", "en": "From mask to aerial image"},
    summary={"zh": "一条 90 nm 孤立线：衍射怎样把矩形变成渐变的强度图，λ/NA 又怎样决定它还印不印得出来。",
             "en": "A single 90 nm line: how diffraction turns a rectangle into a graded intensity image, and how "
                   "lambda/NA decides whether it prints at all."},
    case="isolated_line",
    level="intro",
    minutes=6,
    panels=("params", "inspector"),
    steps=(
        Step("look",
             {"zh": "先看一张空中像", "en": "Look at an aerial image"},
             {"zh": "画布上的彩色底图就是空中像：背景亮、线条暗，边缘不是一刀切，而是渐变的。青色是印制轮廓，"
                   "灰色虚线才是你画的目标——两者之间的差就是光学邻近效应。",
              "en": "The coloured field on the canvas is the aerial image: bright background, dark line, and edges "
                    "that are graded rather than cut. Cyan is what prints, the grey dashed line is what you drew; the "
                    "gap between them is the optical proximity effect."},
             action="observe", check="always"),
        Step("krf",
             {"zh": "换一台 KrF 扫描机", "en": "Print it on a KrF scanner"},
             {"zh": "在「参数」页把扫描机换成 250 nm KrF（248 nm / NA 0.70）。同一条 90 nm 的线印不出来了："
                   "每个目标边的 EPE 都顶在搜索窗 ±150 nm 上。这就是 λ/NA 决定分辨率的直观版本——不是线太小，"
                   "是这台机器的最小线距（约 210 nm）比它大。",
              "en": "Switch the scanner on the Parameters tab to 250 nm KrF (248 nm / NA 0.70). The same 90 nm line "
                    "no longer prints: every target edge sits on the +/-150 nm search window. That is resolution set "
                    "by lambda/NA -- the line is not too small, the node's smallest pitch (about 210 nm) is larger."},
             action="node:node_250", check="epe.saturated",
             hint={"zh": "参数页第一行是扫描机下拉，选 250 nm（KrF）。",
                   "en": "The first row of the Parameters tab is the scanner; pick 250 nm (KrF)."}),
        Step("euv",
             {"zh": "波长缩短 14 倍", "en": "Shrink the wavelength 14-fold"},
             {"zh": "换成 22 nm EUV（13.5 nm / NA 0.33）：同一条线几乎按画出来的样子印出来，EPE rms 从 5.6 nm "
                   "掉到 1 nm 以下。邻近效应不是「先进节点」的专利，它只是 λ/NA 相对图形尺寸的比值。",
              "en": "Now 22 nm EUV (13.5 nm / NA 0.33): the same line prints almost exactly as drawn, EPE rms falling "
                    "from 5.6 nm to below 1 nm. Proximity effects are not a property of advanced nodes; they are the "
                    "ratio of lambda/NA to the feature size."},
             action="node:node_22", check="epe.rms<=2"),
        Step("back",
             {"zh": "回到 193 nm 浸没", "en": "Back to 193 nm immersion"},
             {"zh": "载回案例自带的 193 nm 浸没配方（NA 1.35）。接下来的课都在这个工艺上做。",
              "en": "Reload the case's own 193 nm immersion recipe (NA 1.35). The rest of the library stays on this "
                    "process."},
             action="case:isolated_line", check="case:isolated_line"),
    ),
)

THRESHOLD_CD = Lesson(
    key="threshold_cd",
    title={"zh": "阈值就是线宽", "en": "The threshold is the line width"},
    summary={"zh": "5 条线的密集图形：同一张空中像，阈值动 0.03 线宽就变，EPE 就换方向——所以阈值是锚定出来的。",
             "en": "Five dense lines: on one and the same aerial image a 0.03 threshold change moves the width and "
                   "flips the EPE -- which is why the threshold is anchored, not guessed."},
    case="dense_lines",
    level="core",
    minutes=8,
    panels=("params", "inspector", "window"),
    steps=(
        Step("look",
             {"zh": "一整排线，印得不一样宽", "en": "A row of lines that do not print evenly"},
             {"zh": "5 条线、pitch 180 nm。相邻线条的衍射互相干涉，中间的线和边上的线印得不一样宽：EPE rms "
                   "5.3 nm，最差的一条边 10.9 nm。",
              "en": "Five lines at 180 nm pitch. Neighbouring diffraction orders interfere, so the middle and the "
                    "edge lines print at different widths: EPE rms 5.3 nm, worst edge 10.9 nm."},
             action="observe", check="always"),
        Step("raise",
             {"zh": "把阈值抬高 0.03", "en": "Raise the threshold by 0.03"},
             {"zh": "阈值抬高，光刻胶要在更亮的地方才算曝光，线就变细：EPE rms 从 5.3 变成 6.4 nm——变差，"
                   "而且方向一致（两条边同时往里缩）。阈值不是一个「对比度旋钮」，它直接定义 CD。",
              "en": "A higher threshold means the resist needs more light, so the lines come out thinner: EPE rms "
                    "goes from 5.3 to 6.4 nm. It gets worse, and in one direction -- both edges shrink. The threshold "
                    "is not a contrast knob; it defines the CD."},
             action="threshold:+0.03", check="threshold:raised"),
        Step("lower",
             {"zh": "再往回调 0.06", "en": "Come back down by 0.06"},
             {"zh": "净效果是 −0.03：线变粗，EPE 又换了个方向变差。所以存在一个「印对」的阈值，它是被孤立线"
                   "锚定出来的（按画出来的尺寸印），不是手调的。",
              "en": "The net effect is -0.03: the lines fatten and the EPE fails the other way. So there is one "
                    "threshold that prints right, and it is anchored on an isolated line printing at its drawn size "
                    "-- not hand-tuned."},
             action="threshold:-0.06", check="threshold:lowered"),
        Step("window",
             {"zh": "换个维度看「还印得对不对」", "en": "Ask the same question in another dimension"},
             {"zh": "「工艺窗口」页签扫的是剂量 × 离焦：Bossung 曲线、DOF、EL、MEEF 都在那里。阈值决定名义线宽，"
                   "工艺窗口决定这个线宽在多宽的剂量和焦面范围内还守得住。",
              "en": "The Process window tab scans dose against defocus: Bossung curves, DOF, EL and MEEF live there. "
                    "The threshold fixes the nominal width; the process window says over how much dose and focus that "
                    "width survives."},
             action="show:window", check="always"),
    ),
)

LINE_END_OPC = Lesson(
    key="line_end_opc",
    title={"zh": "线端回缩与碎片位移", "en": "Line-end pull-back and fragment shifts"},
    summary={"zh": "两个相对的线端：先手动推一条边，再让 EPE 反馈自动走两步，看 rms 怎么下来。",
             "en": "Two facing line ends: drag one edge by hand, then let the EPE feedback take two steps, and watch "
                   "the rms come down."},
    case="line_end",
    level="core",
    minutes=10,
    panels=("inspector", "history"),
    steps=(
        Step("look",
             {"zh": "线端会回缩", "en": "Line ends pull back"},
             {"zh": "两条线的端头相对，间隙 120 nm。空中像在两端的强度不够，线端就往回缩（pull-back）：EPE rms "
                   "7.1 nm，最差的一条边 −14.4 nm（印小了）。",
              "en": "Two line ends face each other across a 120 nm gap. There is not enough light at the ends, so "
                    "they pull back: EPE rms 7.1 nm, worst edge -14.4 nm (printed too small)."},
             action="observe", check="always"),
        Step("worst",
             {"zh": "选中 EPE 最差的那条边", "en": "Select the worst edge"},
             {"zh": "按「选最差碎片」（或直接在画布上点它）。下方的联动检查器会画出沿这条边法线的强度剖面："
                   "阈值线、目标边、掩模边、印出的边，以及它们之间的 EPE。",
              "en": "Press 'select the worst fragment' (or click the edge on the canvas). The inspector below the "
                    "canvas draws the intensity cut along that edge's normal: threshold, target edge, mask edge, "
                    "printed edge, and the EPE between them."},
             action="show:inspector", check="always", panels=("inspector",)),
        Step("drag",
             {"zh": "手动推 8 nm", "en": "Push it 8 nm by hand"},
             {"zh": "把这条边往外推 8 nm：EPE rms 7.1 → 6.7 nm。一步的效果有限，但它说明碎片位移是我们唯一能动"
                   "的自由度——每段边可以沿自己的法线独立移动。",
              "en": "Push that edge out by 8 nm: EPE rms 7.1 -> 6.7 nm. One step buys little, but it shows the only "
                    "degree of freedom there is: every fragment moves along its own normal."},
             action="drag:worst:8", check="moved>=8"),
        Step("auto",
             {"zh": "交给 EPE 反馈走两步", "en": "Let the EPE feedback take two steps"},
             {"zh": "自动修正按 EPE 反馈同时挪所有碎片（每步 0.6 × EPE，夹在 ±80 nm 内）：两轮之后 EPE rms "
                   "2.6 nm。这就是 model-based OPC 的最小版本，真实工具多的是迭代次数和 MRC。",
              "en": "The auto step moves every fragment against its EPE (0.6 x EPE per iteration, clipped to "
                    "+/-80 nm): after two rounds EPE rms is 2.6 nm. This is model-based OPC in miniature; a real tool "
                    "adds iterations and mask rules."},
             action="auto:2", check="epe.rms<=3.5"),
    ),
)

DENSE_OPC = Lesson(
    key="dense_opc",
    title={"zh": "把一排线修平", "en": "Flattening a row of lines"},
    summary={"zh": "110 个碎片同时修：两轮自动修正把 EPE rms 从 5.3 nm 压到 1 nm 量级，再往前是 MRC 与辅助图形。",
             "en": "110 fragments corrected at once: two rounds of auto steps take the EPE rms from 5.3 nm to about "
                   "1 nm, and beyond that sit mask rules and assist features."},
    case="dense_lines",
    level="advanced",
    minutes=14,
    panels=("inspector", "history"),
    steps=(
        Step("look",
             {"zh": "110 个碎片，每个都要单独修", "en": "110 fragments, each with its own error"},
             {"zh": "同一排 5 条线，但在 OPC 眼里它不是 5 个矩形，而是 110 段可以各自移动的边。EPE rms 5.3 nm。",
              "en": "Five lines to the eye, 110 independently movable edges to OPC. EPE rms 5.3 nm."},
             action="observe", check="always"),
        Step("auto1",
             {"zh": "第一轮自动修正", "en": "First auto round"},
             {"zh": "两轮 EPE 反馈：rms 5.3 → 1.5 nm。收敛很快，因为每个碎片只关心自己边上的那一个数。",
              "en": "Two feedback iterations: rms 5.3 -> 1.5 nm. It converges quickly because each fragment only "
                    "cares about the number at its own edge."},
             action="auto:2", check="epe.rms<=2.5"),
        Step("auto2",
             {"zh": "再走两轮", "en": "Two more rounds"},
             {"zh": "rms 再降到 1.1 nm 左右，然后基本不动了：剩下的误差来自阈值模型（恒定阈值）和线性反馈的增益，"
                   "再迭代也买不回来。真实流程在这里换 model / inverse 阶段。",
              "en": "It settles around 1.1 nm: what is left comes from the constant-threshold resist model and the "
                    "linear feedback gain, and more iterations will not buy it back. A real flow switches to the "
                    "model or inverse stage here."},
             action="auto:2", check="epe.rms<=1.6"),
        Step("history",
             {"zh": "每一步都可以回看", "en": "Every step is kept"},
             {"zh": "「实验记录」页签里每一步都有 EPE 均方根与最大值，可以回到任意一步，也可以把某一步的掩模用粉色"
                   "点划线叠在画布上做前后对比。EPE 随步骤的曲线应该单调下降。",
              "en": "The History tab keeps the EPE rms and maximum of every step: you can jump back to any of them, "
                    "or overlay one step's mask on the canvas in pink dash-dot to compare. The EPE curve should fall "
                    "monotonically."},
             action="show:history", check="always"),
        Step("sraf",
             {"zh": "再往前：MRC 与辅助图形", "en": "Further: mask rules and assist features"},
             {"zh": "自动修正只动主图形。真实流程还要过掩模规则（MRC：最小线宽、最小间距、最大 jog），并可能加"
                   "辅助图形（SRAF）或逆光刻（ILT）——「辅助图形」页签可以直接放条，再看 EPE 降一档。",
              "en": "Auto correction only moves the main features. A real flow then checks mask rules (MRC: minimum "
                    "width, minimum space, maximum jog) and may add sub-resolution assist features or go inverse "
                    "lithography -- the SRAF tab places bars so you can watch the EPE drop again."},
             action="show:sraf", check="always", panels=("sraf",)),
    ),
)

LIBRARY: tuple[Library, ...] = (
    Library("basics",
            {"zh": "基础：光怎么来，图形怎么出", "en": "Basics: how light and shapes become a print"},
            {"zh": "两台扫描机、一张空中像、一个阈值。先把物理看清楚，再谈修正。",
             "en": "Two scanners, one aerial image, one threshold. See the physics before correcting it."},
            (AERIAL_IMAGE, THRESHOLD_CD)),
    Library("opc",
            {"zh": "修正：把偏差买回来", "en": "Correction: buying the error back"},
            {"zh": "碎片、EPE 反馈、实验记录。从一条线端到一整排线。",
             "en": "Fragments, EPE feedback, the history of steps. From one line end to a whole row."},
            (LINE_END_OPC, DENSE_OPC)),
)

LESSONS: tuple[Lesson, ...] = tuple(lesson for shelf in LIBRARY for lesson in shelf.lessons)
_BY_KEY: dict[str, Lesson] = {lesson.key: lesson for lesson in LESSONS}


def lesson_by_key(key: str) -> Lesson:
    if key not in _BY_KEY:
        raise KeyError(f"unknown lesson {key!r}; have {', '.join(_BY_KEY)}")
    return _BY_KEY[key]


def library_of(key: str) -> Library:
    """The shelf a lesson sits on, for a view that wants to show the card in its group."""
    for shelf in LIBRARY:
        if any(lesson.key == key for lesson in shelf.lessons):
            return shelf
    raise KeyError(f"unknown lesson {key!r}")
