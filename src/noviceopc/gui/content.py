"""What the teaching side of the window shows: the six guide steps and the glossary. Plain data, no Qt, so the CLI can
describe the same cases headless."""
from __future__ import annotations

from dataclasses import dataclass

Text = dict[str, str]


@dataclass(frozen=True)
class Step:
    title: Text
    body: Text
    action: Text                 # label of the button that performs the step
    kind: str                    # what the button does, interpreted by the main window


STEPS: list[Step] = [
    Step({"zh": "1. 成像系统决定分辨率",
          "en": "1. The imaging system sets the resolution"},
         {"zh": "光刻机能印多细的线，取决于三个数：波长 λ、数值孔径 NA、光源形状（相干因子 σ）。"
                "最细的密集线距是 λ / (NA · (1 + σ_max))。在右侧「参数」页把它们改一改，看空中像怎么变。",
          "en": "How fine a line a scanner can print depends on three numbers: wavelength λ, numerical aperture NA and "
                "the source shape (coherence factor σ). The tightest dense pitch is λ / (NA · (1 + σ_max)). Change "
                "them on the Parameters tab and watch the aerial image."},
         {"zh": "打开参数页", "en": "Open the Parameters tab"}, "params"),
    Step({"zh": "2. 从版图到空中像",
          "en": "2. From layout to aerial image"},
         {"zh": "掩模上的图形经过衍射，在晶圆上形成一张强度图——空中像。背景越亮、线条越暗（明场掩模）。"
                "它不是二值的：边缘是渐变的，这正是光学邻近效应（OPE）的来源。",
          "en": "The mask pattern diffracts into an intensity image on the wafer -- the aerial image. It is not "
                "binary: edges are graded, and that is where optical proximity effects come from."},
         {"zh": "载入孤立线案例", "en": "Load the isolated-line case"}, "case:isolated_line"),
    Step({"zh": "3. 阈值把强度图变成图形",
          "en": "3. The threshold turns intensity into shapes"},
         {"zh": "光刻胶在强度超过阈值的地方被曝光。阈值抬高，线条变细；降低，线条变粗。真实的工艺窗口就是"
                "在阈值和离焦的变化下仍然印得对。",
          "en": "The resist is exposed where the intensity exceeds a threshold. Raise it and the lines get thinner; "
                "lower it and they get fatter. A real process window is the range over which the print stays correct."},
         {"zh": "把阈值抬高 0.05", "en": "Raise the threshold by 0.05"}, "threshold:+0.05"),
    Step({"zh": "4. 碎片与边缘放置误差 EPE",
          "en": "4. Fragments and edge placement error"},
         {"zh": "目标边被切成一段段「碎片」，每一段可以在法线方向上移动。EPE 是印制轮廓到目标边的距离："
                "正值表示印大了，负值表示印小了。选中 EPE 最大的一段，看看它在哪里。",
          "en": "Each target edge is cut into fragments that can move along their normal. EPE is the distance from the "
                "printed contour to the target edge: positive means the feature printed too large, negative too small. "
                "Select the worst fragment and see where it is."},
         {"zh": "选中 EPE 最差的碎片", "en": "Select the worst fragment"}, "select:worst"),
    Step({"zh": "5. 拖边修正",
          "en": "5. Correct by dragging edges"},
         {"zh": "用鼠标左键拖动高亮的边缘，或者用方向键微调。空中像和 EPE 读数会实时更新——掩模只改动了一小块，"
                "所以每一帧只重新光栅化那一块。也可以让程序按 EPE 反馈自动走一步。",
          "en": "Left-drag the highlighted edge, or nudge it with the arrow keys. The aerial image and the EPE readout "
                "update live: only the changed part of the mask is re-rasterised. You can also let the program take "
                "one EPE-feedback step."},
         {"zh": "自动修正一步", "en": "Auto-correct one step"}, "auto"),
    Step({"zh": "6. 收敛、规则与下一步",
          "en": "6. Convergence, rules and what comes next"},
         {"zh": "反复修正直到 EPE 收敛，就得到一张 OPC 掩模。真实流程还要检查掩模规则（MRC：最小线宽、最小间距、"
                "最大 jog），并可能加入辅助图形 SRAF 或逆光刻 ILT——这两个接口已经在内核里预留。载入密集线案例，"
                "试试把整排线修平。",
          "en": "Iterate until the EPE converges and you have an OPC mask. A real flow also checks mask rules (MRC: "
                "minimum width, minimum space, maximum jog) and may add sub-resolution assist features (SRAF) or use "
                "inverse lithography (ILT) -- both interfaces are already reserved in the kernel. Load the dense-line "
                "case and try to flatten the row."},
         {"zh": "载入密集线案例", "en": "Load the dense-line case"}, "case:dense_lines"),
]

# (term, meaning)
GLOSSARY: list[tuple[Text, Text]] = [
    ({"zh": "空中像 aerial image", "en": "Aerial image"},
     {"zh": "掩模衍射后在晶圆平面上的光强分布，尚未经过光刻胶。",
      "en": "The intensity distribution in the wafer plane after the mask diffracts, before the resist."}),
    ({"zh": "数值孔径 NA", "en": "Numerical aperture"},
     {"zh": "透镜收集衍射光的能力，NA 越大分辨率越高、景深越浅。",
      "en": "How much of the diffracted light the lens collects; larger NA means better resolution and less depth "
            "of focus."}),
    ({"zh": "相干因子 σ", "en": "Coherence factor σ"},
     {"zh": "光源在瞳孔中的归一化半径。σ 接近 0 是相干照明（对比度高），接近 1 是接近非相干。",
      "en": "The source radius normalised to the pupil. σ near 0 is coherent (high contrast), σ near 1 nearly "
            "incoherent."}),
    ({"zh": "光刻胶阈值", "en": "Resist threshold"},
     {"zh": "把空中像变成印制图形的强度门限。恒定阈值模型（CTR）里它是一个数。",
      "en": "The intensity level that turns the aerial image into a printed shape; a single number in the "
            "constant-threshold model."}),
    ({"zh": "边缘放置误差 EPE", "en": "Edge placement error"},
     {"zh": "印制轮廓到目标边的带符号距离，正值=印大了，负值=印小了。",
      "en": "Signed distance from the printed contour to the target edge; positive = printed too large, negative = "
            "too small."}),
    ({"zh": "碎片 fragment", "en": "Fragment"},
     {"zh": "目标边被切开后的一段，可以沿法线独立移动，是 OPC 修正的最小单位。",
      "en": "A piece of a target edge that can move along its normal independently; the unit of OPC correction."}),
    ({"zh": "锤头 hammerhead", "en": "Hammerhead"},
     {"zh": "线端向外加宽加长的修正图形，用来补偿线端回缩。",
      "en": "A widened, extended serif at a line end that compensates line-end pull-back."}),
    ({"zh": "辅助图形 SRAF", "en": "Sub-resolution assist feature"},
     {"zh": "印不出来、只用来改善主图形空中像的细条。",
      "en": "Bars too small to print that only improve the aerial image of the main features."}),
    ({"zh": "逆光刻 ILT", "en": "Inverse lithography technology"},
     {"zh": "把掩模当作优化变量，直接求「印出来正好是目标」的掩模。",
      "en": "Treating the mask as the optimisation variable and solving directly for the mask that prints the "
            "target."}),
    ({"zh": "掩模规则 MRC", "en": "Mask rule check"},
     {"zh": "掩模制造的限制：最小线宽、最小间距、相邻碎片的最大 jog 长度。",
      "en": "Mask-making limits: minimum width, minimum space, and the largest jog between neighbouring fragments."}),
    ({"zh": "工艺窗口", "en": "Process window"},
     {"zh": "阈值与离焦的变化范围内，图形仍然印得对的范围。",
      "en": "The range of threshold and defocus over which the features still print correctly."}),
]

# One stable key per GLOSSARY entry, in the same order, so a view can point at a term without depending on its text.
TERM_KEYS = ("aerial", "na", "sigma", "threshold", "epe", "fragment", "hammerhead", "sraf", "ilt", "mrc", "window")


def term_index(key: str) -> int | None:
    """Row of a term in GLOSSARY, or None when the key is unknown."""
    return TERM_KEYS.index(key) if key in TERM_KEYS else None
