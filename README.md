# NoviceOPC

光刻 OPC（Optical Proximity Correction，光学邻近效应修正）的交互式仿真器。输入光源参数、掩模参数和版图图形，输出衍射后的空中像与光刻胶印制轮廓；界面上可以直接用鼠标拖动边缘、实时看到修正效果。

它想解决两件事：

- **看得见的修正**。真实 OPC 软件把修正藏在迭代里。这里每拖动一段边缘，空中像、印制轮廓和每段碎片（fragment）的 EPE 读数都会实时更新——只重新光栅化掩模变化的那一小块，所以单帧可以做到几十毫秒。
- **讲得清的物理**。打开就是一间**课程库**：四门课排在书架上，点一张卡片只加载这门课要用的组件，右边一条步骤栏带你一步步走完；「自由实验」按钮退回完整编辑器。内置六步教学向导、五个典型案例、一份中英术语表，把「为什么线端会回缩」「阈值是怎么定出来的」讲明白。

物理内核来自 [LithoMask](https://github.com/AtharvSagare/LithoMask)（MIT 许可，固定在 v1.0.0），本项目在其之上重写了产品层：拖边预览、增量光栅化、工艺节点预设、教学向导和界面。

## 截图

**修正前后**（T 型结案例，自动修正 2 步）：橙色是掩模，青色是印制轮廓，虚线是目标，边上的彩色短线是碎片手柄（颜色随 EPE 从绿变红）。

![修正前的 T 型结与自动修正 2 步后的对比](https://raw.githubusercontent.com/ConradYuan/NoviceOPC/main/docs/images/before-after.png)

**工艺窗口**（密集线案例）：右上是 Bossung 曲线，下面是每个焦面上 CD 仍合格的剂量范围；画布下方是联动检查器，解释当前选中的那条边为什么偏。

![工艺窗口页签：Bossung 曲线、工艺窗口与联动检查器](https://raw.githubusercontent.com/ConradYuan/NoviceOPC/main/docs/images/process-window.png)

## 快速开始

### 1. 克隆并准备环境

```bash
git clone https://github.com/ConradYuan/NoviceOPC.git
cd NoviceOPC
```

要求：**Python ≥ 3.11**（3.10 已停止支持，开发机上是 3.13），Windows / Linux / macOS 都可以。运行依赖是 numpy、scipy、gdstk、shapely、contourpy 和 PySide6-Essentials，这些包在主流平台都有预编译 wheel，正常情况下不需要本地编译。

建议装在独立的环境里，两种方式任选：

```bash
# conda
conda create -n noviceopc python=3.13
conda activate noviceopc
```

```bash
# 或者 venv
python -m venv .venv
.venv\Scripts\activate            # Windows
source .venv/bin/activate         # Linux / macOS
```

然后装依赖：

```bash
pip install -e .                  # 只要运行
pip install -e ".[dev]"           # 还要跑测试 / 改代码（多装 pytest、ruff、mypy）
```

国内网络慢的话加镜像：`pip install -e . -i https://mirrors.aliyun.com/pypi/simple/`。

### 2. 运行

依赖装好之后有两种跑法，任选其一：

```bash
python run.py gui                 # 不用安装本项目：run.py 只依赖标准库，自己去找带依赖的解释器
noviceopc gui                     # 装过之后：命令行入口
noviceopc-gui                     # 装过之后：图形入口（Windows 上生成 .exe，可以直接双击）
```

`run.py` 的探测顺序是 `NOVICEOPC_PYTHON` → 当前解释器 → conda 的 `noviceopc` 环境 → PATH 上的 `python3` / `python` / `py`，第一个能 `import numpy, scipy, shapely, contourpy, gdstk, PySide6` 的胜出，然后带着本仓库的 `src` 跑 `python -m noviceopc`。想固定解释器，设环境变量 `NOVICEOPC_PYTHON`。PATH 上的裸 `python` 常常是缺 shapely 的 conda base，这就是要探测的原因。

命令行子命令同理：`python run.py nodes`、`python run.py demo`、`python run.py selftest`、`python run.py bench`。

确认装好了：

```bash
python -m noviceopc selftest      # 物理自检，应该全部通过
python -m pytest -q               # 测试套件（含 ruff 与 mypy 门禁）
```

Linux 上还需要系统里有 Qt 运行库（Windows / macOS 的 PySide6 wheel 自带 Qt）。Debian/Ubuntu 上：

```bash
sudo apt-get install libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3
```

### 3. 从 PyPI 安装

发布之后就不需要克隆仓库了：

```bash
pip install noviceopc
noviceopc gui                     # 或 noviceopc-gui
```

## 三种使用方式

### 1. 图形界面

```bash
noviceopc gui                     # 打开课程库（默认）
noviceopc gui --lesson line_end_opc   # 直接进某一门课
noviceopc gui --free              # 跳过课程库，直接进完整编辑器
noviceopc gui --free --case dense_lines --lang zh --panels params,inspector
```

默认进的是**课程卡片墙**：每张卡片一门课，标着难度、分钟数、步数与「已完成 / 未开始」；点开即进课程页（左编辑区 + 右步骤栏），右上角 `← 课程库` 回来，语言下拉随时切中英。进度存在 `~/.noviceopc/progress.json`（`NOVICEOPC_PROGRESS` 可改），下次打开接着上一步。`--free`（或 `--case` / `--panels`）回到改动前的单窗口自由实验模式，功能一个不少。

`--panels` 只构建点名的面板（见下文「学习库」），默认全部加载。

| 操作 | 方式 |
| --- | --- |
| 移动边缘 | 左键拖动高亮的碎片；或选中后用方向键微调 1 nm（按住 Shift 5 nm） |
| 缩放 / 平移 | 滚轮 / 中键或右键拖动 |
| 画矩形 | 工具栏切到「画矩形」，在画布上拖一个框，图形就落在当前仿真的一层上 |
| 自动修正一步 | 工具栏「自动修正一步」，或向导第 5 步 |
| 自动 OPC | 工具栏「自动 OPC…」：选 `rule` / `model` / `inverse`（ILT）阶段，调模型迭代上限、模型收敛阈值（max EPE）、逆向网格像素 / 迭代数 / 收敛阈值（EPE rms）/ 初始步长 / 最小特征尺寸与 MRC（最小线宽/间距、最大位移、掩模网格），或「载入 opc.json…」直接读 `opc --print-defaults` 同款的完整配置；后台线程经 `process.correct_opc()` 运行（`rule` / `model` 走内核，`inverse` 走 `process/ilt.py` 的 ILT 驱动），达到收敛阈值会提前停止迭代，进度与「停止」都在对话框里，结果作为实验记录的一步（可撤销、可对比） |
| 换工艺节点 | 「参数」页第一行下拉，500 nm g 线到 22 nm EUV 共 10 套 |
| 调光源形状 | 「参数」页的「光源形状」下拉支持 10 种照明，下面的参数行随形状切换；旁边的预览实时画出瞳孔里的光源分布。自由像素模式下可用「笔刷强度（0–1）」在预览上涂灰度（左键写入、右键擦除），网格 N×N 可调，还能用「导入光源… / 导出光源…」读写 `.src` 等光源文件 |
| 导入 / 导出 | 「打开 GDS…」读版图，「保存掩模为 GDS…」把当前修正后的掩模写出去，「导出视图为 PNG…」把画布上此刻的画面存成图片（空中像、目标与轮廓、当前的缩放都在里面，不需要另装绘图库） |

右侧八个页签，画布下方是**联动检查器**：

- **向导**：六步，每步带一个按钮直接执行那一步（载入案例、抬高阈值、选中 EPE 最差的碎片、自动修正…）。
- **参数**：波长、NA、光源形状与参数、浸没折射率、离焦、光刻胶阈值；下面三行是算出来的量（最小可分辨线距、像素、仿真边距）。改了光学参数会按新的光学重新锚定阈值。光源形状共 10 种——常规（圆形）、环形、偶极（x/y 向）、四极（45°）、十字四极（0/90°）、五极（四极 + 中心极）、多极（N 极任意旋转，可加中心极）、高斯、椭圆 / 椭圆环、自由像素——表单只显示当前形状真正读取的参数（内/外相干因子 σ、扇区张角、旋转角、极数、中心极半径、轴比）。光源预览以 σ 为单位画出瞳孔面上的强度分布：圆心是光轴，虚线圆是瞳孔边界 σ = 1。在「自由像素」下，左键按「笔刷强度（0–1）」把灰度写入像素格、右键擦除，网格 N×N（3–129）可调（改网格时双线性重采样），文件一行的「导入光源… / 导出光源…」支持 `.src`（默认）、`.csv`、`.txt`、`.json`。预览实时跟随，松开并停止涂画约 0.5 秒后才重新计算成像（连续涂画/连点只合并成一次重算）。
- **案例**：五个教学版图（孤立线、密集线、线端、T 型结、接触孔）。
- **图层**：版图里的每一层一行，三列独立的勾——「显示」决定画不画；「目标」表示这是应印出来的图形（会被切成碎片、可以拖边、EPE 对着它量）；「辅助」表示这是辅助图形（SRAF，只进掩模改变空中像，不碎片化、不量 EPE）。同一层只能在「目标」和「辅助」里二选一，且至少要留一层目标；导入 GDS 后默认全部显示、图形最多的一层作为目标。隐藏一层只是不画它，它仍然参与仿真。表格下面是「结果层」：目标图形 / 修正后掩模 / 印制轮廓，三个独立的勾——它们是同一份计算的三个产物，开关只影响显示、不改结果。
- **辅助图形（SRAF）**：独立页签，一张 **SRAF 规则表**，每条规则同时生效（按表格顺序放置），可添加 / 删除多条。每行字段：`type`（bar 长条 / corner 方形角部 / dot 圆点 / line_end 线端横条）、`space`（SRAF 到主图形间距，nm）、`width`（该边的目标 CD 上限：只有目标 CD ≤ width 的边才在这一边放 SRAF，0 = 不限，nm）、`SRAF width`（辅助宽 / 角部边长 / 圆点直径）、`length`（辅助长度，0 = 沿用目标边长）、`extension`（外伸：bar / line_end 两端各加，corner 两侧各加，可为负）。所有规则生成后合在一起检查：候选避让目标与已放辅助图形，结果落在目标层 `datatype + 1`（或已有辅助层）并自动勾成辅助层，再做可印性检查（会印出来的图形逐轮收窄 4 nm，低于 24 nm 丢弃）。已有碎片位移与实验记录不受影响。**重新放置会整体替换上一次的辅助层**——没有任何边符合规则（例如 `width` 小于所有边的目标 CD）时会清空辅助层，而不是留着旧条；「清除辅助图形」按钮可一键移除全部辅助层并只对目标重新成像。
- **工艺窗口**：剂量 × 离焦扫描，给出焦深 DOF、曝光裕度 EL、窗口面积、MEEF 和最佳焦面。图上分两幅：上面是
  Bossung 曲线（每色的曲线 = 一个剂量，淡蓝横带是 CD 容差、带上有标注，曲线断开表示那里没有可测的印制图形——桥连或对比度太低）；
  下面是**窗口本身**，横轴仍是离焦、纵轴是相对剂量，绿色阴影就是每个焦面上 CD 还合格的剂量范围（和上面那条淡蓝容差带不是一回事：一个是 CD 的允许范围，一个是让 CD 留在范围内的剂量），虚线是名义剂量 1.0，
  DOF/EL 直接标在图上。鼠标悬停读出剂量/离焦/CD，点击一个扫描点就把画布切到那个离焦。扫描跑在后台线程，不卡界面。
- **实验记录**：每完成一次修正（拖边、微调、自动修正、重置、自动 OPC）记一步，带 EPE 均方根与最大值；支持撤销 / 重做（`Ctrl+Z` / `Ctrl+Shift+Z`）、回到任意一步、把某一步的掩模用粉色点划线叠在画布上做前后对比，以及 EPE 随步骤下降的收敛曲线。

**自动 OPC 的结果怎么落到画布上**：`correct_opc()` 返回修正后的掩模多边形。能写成「每条碎片各移多少」的结果（`model`
阶段、只有 bias 的 `rule` 阶段）会反解成碎片位移写回 `deltas`，碎片仍可继续拖动；带角部 serif、hammerhead 或 `inverse`
轮廓的结果无法用碎片平移表示，就作为**固定修正掩模**保存（画布显示「固定修正掩模（碎片已锁定）」，拖动与「自动修正一步」
会提示先撤销或重置）。`inverse`（ILT）驱动会同时给出主图形和它验证过的非印制辅助图形：**即使不勾选 `sraf` 阶段，这些
辅助图形也会写进辅助层**（目标层 `datatype + 1` 或已有辅助层，并替换原有辅助层），否则画出来的掩模就不是量 EPE 的那一个。
配置里若包含 `sraf` 阶段，内核放的辅助条同样写进辅助层；撤销 / 重做会连同辅助层一起还原。`model` / `rule` 不读取已有
辅助层（对话框会提示），要一起优化需勾选 `sraf` 阶段或先清除辅助层。自动 OPC 的完整参数可以「保存配置…」成 `opc.json`，
之后 `noviceopc opc --config opc.json` 用同一份配置批处理。

**各模式的收敛阈值与提前停止**（停止条件都以**返回掩模实际报告的 EPE** 为准，不会出现 `stop: "tol"` 但报告 EPE 仍超阈值）：
- `model`：`model.tol`（默认 **1.0 nm**）是返回掩模的**最大 |EPE|** 阈值；只有返回掩模的最大 EPE 严格小于它才记 `tol`，
  否则按内核实际停止原因记 `stall`（4 轮 EPE rms 不再改善）/ `max_iter`（极端情况下 `other`）。
- `inverse`（ILT）：`inverse.tol`（默认 **2.0 nm**）是返回掩模的**印出 EPE rms**（`epe_after.rms`）阈值。至少跑过
  `min(iterations, max(4, iterations // 4))` 轮（默认 20 轮时 5 轮）后，每隔 4 轮用单个候选阈值做一次快速探测；只有探测
  低于阈值时才做完整的 5 阈值选优与清理，并在**最终清理后的掩模** rms 仍严格小于阈值时提前停止；否则继续迭代，跑满
  `iterations`（`max_iter`）。`tol = 0` 关闭提前停止。日志末条记 `stop`（`tol` / `max_iter` / `cancelled`）。
- `rule`：单次规则修正，不迭代，没有收敛阈值。
- 默认实测：90 nm 孤立线在第 13/20 轮停止（`tol`），返回掩模 EPE rms 5.61 → **1.84 nm**（< 2.0）/ max 13.94 → 3.76 nm，
  约 25 s；把阈值降到 1.0 nm 会跑满 20 轮并得到 1.35 / 3.32 nm。`dense_lines` 返回掩模 rms 3.46 nm 高于 2.0，因此跑满
  20 轮并记 `max_iter`（约 35 s；阈值调到 3.5 以上才会提前停）。90×300 nm 矩形最终 1.56 nm < 2.0，记 `tol`；`contact`
  最终 3.14 nm，跑满 20 轮记 `max_iter`（约 8 s）。

**逆向（ILT）默认与流程**：`inverse` 阶段由 `process/ilt.py` 驱动（vendor 的前向与伴随梯度在 `kernel/opc/inverse.py`，内核
源码不改）：默认 **12 nm 网格、20 轮迭代、收敛阈值 2.0 nm（返回掩模印出 EPE rms）、初始步长 0.25 rad 按指数衰减、
最小特征 12 nm、简化 2 nm**；每轮记录连续掩模的连续 EPE，取最优迭代，再在 0.38–0.50 的阈值候选里按**实际印出 EPE**
选最优二值掩模；二值化按连通域逐个清理（主图形与辅助图形分开开运算，不会被形态学闭运算焊在一起），丢弃过小或会印出来
的辅助图形，并把规则放的 `sraf` 条重新检查一遍。像素更小更精细但明显更慢。旧版 `opc.json` 里如果显式保存了旧的
`inverse` 值（pixel 8 / step 0.5 / min_feature 40 / simplify 4），仍按文件里的值运行，想要新默认请用
`opc --print-defaults` 重新生成。`inverse` 仍只支持恒定阈值光刻胶与名义工艺角。- **术语**：中英对照。

画布下方的**联动检查器**回答「为什么」：点画布上的一条边（或按「选最差碎片」），画出沿这条边法线的强度剖面——阈值线、目标边、掩模边、印出的边以及它们之间的 EPE，再用一句话给出原因和对策（例如目标边处强度高于阈值 → 轮廓偏向内侧 → 往哪边推）；没选中时显示全部碎片的 EPE 分布。说明文字里的术语是可以点的链接，点了跳到术语表对应行。

### 2. 命令行

```bash
noviceopc nodes                    # 列出 10 套工艺节点预设
noviceopc nodes node_45            # 某一套的详情和锚定阈值
noviceopc demo                     # 无头跑全部教学案例，并各做一次模型 OPC
noviceopc demo dense_lines --no-opc
noviceopc selftest                 # 物理自检（解析解对拍等）
noviceopc bench --tiers draft,standard --repeats 20   # 拖边单帧耗时
noviceopc gui --case contact --lang en

noviceopc opc layout.gds --node node_45 --out fixed.gds              # 批处理 OPC
noviceopc opc layout.gds --node node_45 --layer 1:0 --stage rule --bias 90:0 --bias 200:8
noviceopc opc layout.gds --node node_45 --layer 1:0 --sraf --sraf-layer 5:2 --sraf-width 36
noviceopc opc --case dense_lines --report report.json                # 教学案例，顺带存一份 JSON 报告
noviceopc opc --print-defaults > opc.json                            # 导出完整默认 OPC 参数（--config 模板）
noviceopc opc --case dense_lines --config opc.json --report report.json   # 全量参数走配置文件

noviceopc simulate layout.gds --node node_45 --out-print printed.gds # 按画出来的样子印（不做 OPC）
noviceopc simulate --case line_end --quality draft --report report.json
noviceopc simulate fixed.gds --node node_45 --target drawn.gds       # 检查修正后的掩模离目标有多远
noviceopc simulate fixed.gds --node node_45 --assist-layer 5:2 --target drawn.gds   # 辅助条进掩模、不算目标

noviceopc pw --case dense_lines                                      # 工艺窗口（Bossung + DOF/EL + MEEF）
noviceopc pw layout.gds --node node_45 --layer 1:0 --probe 0,-300 --defocus=-60,0,60
noviceopc pw fixed.gds --node node_45 --layer 1:0 --assist-layer 5:2   # 扫描时把辅助条一起成像

noviceopc simulate --case isolated_line --node node_45 --source annular:sigma_in=0.6,sigma_out=0.9
noviceopc pw --case dense_lines --source multipole:sigma_in=0.5,sigma_out=0.9,poles=6,opening=25,rotate=15
noviceopc opc --case dense_lines --source pentapole:sigma_in=0.6,sigma_out=0.9,center=0.3
noviceopc pw --case isolated_line --source-file quasar.src    # 读入光源图文件（.src / .csv / .txt / .json）
```

`opc` 和 `simulate` 是会把结果写到磁盘的两个子命令。`opc` 写修正后的掩模，`simulate` 写**印制轮廓**——后者不做任何
修正，所以把同一条命令在修正前后各跑一次，就能看到修正究竟买到了什么。`simulate --target` 把 EPE 量在另一份版图上
而不是印出来的图形上，这才是检查一片修正过的掩模的正确做法：拿它去印，再问它离原来的图有多远。量的时候默认沿用输入
版图的层名；目标文件里没有这些层（或者输入是教学案例、本来就没有层名）时，用 `--target-layer L[:D]` 指定。

两者都支持 GDSII / OASIS（看后缀），`--report` 另存一份 JSON：阈值、网格、EPE 的 rms / max / mean、迭代日志
（`opc`）、MRC（`opc`）、印出面积和 EPE 量的是谁（`simulate`）；`process.margin_nm` 都是实际仿真用的边距。

**`opc` 的 verdict**：修正后如果每个目标边的 EPE 都饱和（`rms` 达到搜索窗 `±150 nm`），`opc` 会直接模拟最终掩模的
印制轮廓，而不是把饱和值当成绩效：报告 `opc` 里写 `prints: false`（没印出东西），或 `prints: true` 且
`epe_saturated: true`（全桥连、边都没分辨出来），摘要给出 `verdict`，stderr 明确警告，并以**退出码 3** 结束——掩模与
报告仍写出供检查。正常修正退出码为 0；`3` 表示「跑完了，但这不是一次成功的修正」。

**OPC 配置（`--config` / `--print-defaults`）**：`opc` 的完整引擎参数可以写进一个 JSON 文件交给 `--config PATH`：顶层可写
`version`（须为 1）、`stages`（如 `["sraf","model"]`）以及 `fragments`、`mrc`、`rule`、`model`、`inverse`、`sraf` 六节，
字段名与 `kernel.opc.common.OPCOptions` 一一对应（`fragments`：`max_len / min_len / corner_len / lineend_max`；
`mrc`：`grid / max_bias / max_step / min_step / max_jog / min_width / min_space`；`rule`：`bias_table / serif / notch /
hammer_ext / hammer_wing / hammer_len / contact_bias / contact_max / max_space`；`model`：`max_iter / gain / tol / search /
init_from_rule`；`inverse`：`pixel / iterations / step / steepness / gamma_binary / tv / min_feature / manhattan / simplify /
init / tol`；`sraf`：`width / distance / pitch / max_bars / min_space / clearance / inset / min_edge / min_width / check_print /
layer_datatype`）。缺省的节或字段沿用默认值（除 `inverse` 外是内核默认值；`inverse` 缺省用 ILT 预设：12 nm 网格、20 轮、
收敛阈值 2.0 nm（返回掩模印出 EPE rms）、步长 0.25、最小特征 12 nm、简化 2 nm，旧配置里显式写的值仍照旧生效）；未知键、类型错误、越界值都会以
退出码 2 报出具体键名——其中
`model.init_from_rule: true` 会被明确拒绝（vendor 内核声明了这个字段但没有任何阶段读取它）。`--print-defaults` 打印一份
完整默认配置当模板。显式命令行 flag（`--stage`、`--bias`、`--max-iter`、`--sraf`、`--sraf-width/-distance/-max-bars、
--sraf-layer`）覆盖配置文件里的对应项，其余配置原样保留。`--report` 的 `opc.options` 回声本次实际生效的全部参数，
`input.config` 记下配置路径；`opc.sraf.enabled` 看的是 `stages` 里有没有 `sraf`（配置文件开了就不必再传 `--sraf`）。

两处故意不猜，三个命令一致：版图有多层时必须显式给 `--layer L[:D]`，版图文件必须显式给 `--node`——版图本身不带
扫描机，猜错这两样会安静地做在错的东西上。`--stage rule|model|inverse`、`--sraf`、`--bias SPACE:NM` 属于 `opc`；
`--quality draft|standard|high` 属于 `simulate` 与 `pw`（`simulate` 默认 `high`，一次性出图不必省那点时间；
`pw` 默认 `standard`，扫描更快）。

**光源覆盖（`--source`）**：`opc`、`simulate`、`pw` 都接受 `--source KIND[:key=value,...]` 覆盖节点或案例自带的照明。`KIND` 可取 `conventional`、`annular`、`dipole`、`quasar`、`cquad`、`pentapole`、`multipole`、`gaussian`、`elliptical`、`pixel`；参数名是 `sigma`（常规半径 / 高斯宽度）、`sigma_in`、`sigma_out`、`opening`（扇区张角，度）、`orientation`（`x` / `y`）、`rotate`（旋转角，度）、`poles`（2–16）、`center`（中心极半径）、`aspect`（椭圆短长轴比 0.05–1）；只写形状名时使用该形状的默认值（例如 `--source quasar` 等价于 σ 0.5–0.8、张角 30°、旋转 45°）。拼错、越界或给形状不读取的参数会以退出码 2 报错，而不是悄悄忽略。`pixel` 的自由涂画目前只在 GUI 里。

**光源文件（`.src` 等）**：GUI 的「导入光源… / 导出光源…」和命令行 `--source-file PATH`（与 `--source` 互斥）读写同一套格式。`.src` 是纯文本 `N×N` 强度矩阵：`#` 开头是元数据（`grid`、`orientation` 等），数据第 0 行是 `+σ_y`（上）、第 0 列是 `-σ_x`（左），网格覆盖 σ 平面 `[-1, 1]²`，`np.loadtxt(path, comments="#")` 就能直接读。CSV 写纯逗号矩阵；`.json` 存同样的行列和元数据。导出解析光源（环形、四极等）时按 41×41 采样成像素图；导入一律成为可继续涂画、改网格的自由像素光源。读取兼容：无表头矩阵、`N N` 维数表头、带坐标边框的 CSV、`orientation: bottom_first`；大于 1 的数值（例如 0–255 的测量图）按最大值归一化，负值截为 0，瞳孔圆外的格子清零。格式细节见 `noviceopc.process.source_io`。

**辅助图形（SRAF）**：`--sraf` 先按规则放辅助条（平行于自由空间足够的边、最多 `--sraf-max-bars` 根、首根距边
`--sraf-distance`、宽 `--sraf-width`），再让主阶段在「掩模 + 条」上修正；放好后还会和主掩模一起成像，印出来的条
会被逐轮收窄、低于 24 nm 的丢掉。**条默认落在目标自己那一层**，写完就和主图形分不开，所以要么用 `--sraf-layer L:D`
把它们挪到独立层，要么接受「反正是同一张掩模」。`--report` 的 `opc.sraf` 会写出实际用的全部参数（包括没改的默认值）
和**每一根条的 bbox / 宽 / 长 / 层**，够拿来复盘 MRC。

**读回辅助层**：`simulate` 和 `pw` 都接受 `--assist-layer L[:D]`（可重复）。辅助层会先从版图里挑出去，剩下的才是候选
目标——所以「一个文件两层，一层主图形一层条」时给 `--assist-layer` 就够了；剩两层以上仍然要 `--layer`，不猜。同一个
层不能既是 `--layer` 又是 `--assist-layer`，会被直接拒。辅助层进掩模、参与成像，但**不算目标**：`simulate` 的 EPE 和
`pw` 的 drawn CD 都不含它们。

**GUI**：图层面板的「目标 / 辅助」两列（辅助层只进掩模，不碎片化、不量 EPE，工艺窗口扫描时也在掩模里）；独立的
「辅助图形」页签是一张 SRAF 规则表，可一次写多条规则（`type` / `space` / `width` / `SRAF width` / `length` /
`extension`），所有规则同时放置并合并——结果落在「目标层的 datatype + 1」并自动勾成辅助层，**已有的碎片位移和
实验记录不受影响**（放辅助图形只换掩模，不动目标）。多规则引擎在 `process/sraf.py`（内核源码未改），对合并后的
全部辅助图形做避让与可印性收缩检查；`width` 按边判断该边的目标 CD（目标沿该边法向的局部宽度，并受相邻边约束，
所以线端取线宽而不是线长、合并/ T 形目标按所在臂宽），只有 CD ≤ `width` 的边才会生成辅助图形。CLI 的 `--sraf`
仍使用内核的长条规则。

轮廓写进 GDS 时按 GDSII 惯例处理：超过 199 个顶点的边界会被自动拆成几块，所以文件里的多边形数可能多于报告里的
轮廓数——几何是一样的，`simulate` 也会在 stderr 提示一句。

`pw` 量的是**一个特征**的 CD：用 `--probe X,Y` 指定一个落在该特征里的点（默认取版图包围盒中心，所以线端案例那种
中心落在间隙里的版图需要自己给）。剂量按「抬高曝光 = 降低阈值」处理（阈值除以相对剂量），离焦走真正的成像相位；
容差默认 ±10%，以名义（剂量 1.0、焦面 0）的印制 CD 为基准。EL/DOF 前面带「≥」表示扫的网格不够宽、真实窗口更大。

### 3. 作为库

`import noviceopc` 不会加载 Qt，也不加载数值栈，进程内不引入 GUI 依赖。

```python
from noviceopc.process import Optics, Recipe, node_by_key
from noviceopc.preview import engine_for
from noviceopc.kernel.geometry import rectangle
from noviceopc.kernel.opc.common import OPCOptions
from noviceopc.kernel.opc.engine import correct

# 用 45 nm 浸没节点的扫描机，打印一条 45 nm 的孤立线
node = node_by_key("node_45")
recipe = node.recipe_for()
target = [rectangle(-22.5, -300.0, 22.5, 300.0)]

engine = engine_for(target, recipe)          # 阈值已按孤立线锚定
frame = engine.render()
print(frame.aerial.shape, frame.epe[:4])     # 空中像 / 每段碎片的 EPE（nm）

# 手动拖一段边缘
engine.set_delta(0, 6.0)
frame = engine.render()

# 或者交给模型 OPC 引擎
result = correct(target, recipe.process_model(), OPCOptions())
print(result.epe_before["rms"], "->", result.epe_after["rms"])
```

`Recipe` 是工艺的唯一描述：光学（`Optics`）、像素、边距、掩模明暗场、锚定特征尺寸。`Case` 是教学版图加它对应的 `Recipe`，`Node` 是某一代扫描机的 `Recipe` 模板——掩模明暗场和锚定图形属于版图而不属于节点，所以节点要配合案例才成为完整的 `Recipe`。

版图读写（GDSII / OASIS）在 `noviceopc.process.layout_io`：`read_polygons(path)` 把层次展平成 nm 的 `Polygon` 列表（保留层号），`write_polygons(path, polys)` 反过来写成一个单胞。GUI 和 `noviceopc opc` 用的是同一套代码。

## 学习库

课程是**数据**，不是代码。`noviceopc.lessons` 分三层：`Library`（书架）→ `Lesson`（一门课：哪个案例、哪个工艺节点、几分钟、要哪些面板）→ `Step`（一步：讲什么、替学习者做什么 `action`、怎样算做完 `check`）。同一份目录喂给三个调用方——`noviceopc lesson`、测试、以及 GUI 的课程卡片墙，所以课里写的数字和跑出来的数字不会各说各话、也不会一门课有两个版本。

```bash
noviceopc lesson                        # 列书架、课程与它需要的面板
noviceopc lesson line_end_opc           # 无头走完一门课，逐步打印检查结果
noviceopc lesson dense_opc --lang zh --brief
noviceopc lesson --all --quality draft --report lesson.json
```

无头跑课会真的建引擎（锚定阈值、渲染）、载案例、换节点、改阈值、拖碎片、跑自动修正，每一步之后求值 `check`。退出码与 `opc` 同义：`0` 全部通过，`2` 输入有误（未知课程、同时给课程名和 `--all`），`3` 跑完了但有检查没过。`--report` 另存一份 JSON（`version` / `quality` / `passed` / 每步的 `action`、`check`、`ok`、`detail` 与 `numbers`）。

### 课程模型

| 字段 | 含义 |
| --- | --- |
| `Lesson.case`、`Lesson.node` | 在哪个教学案例上做；`node` 是开课时载入的工艺节点（`None` = 案例自带） |
| `Lesson.panels`、`Step.panels` | 这一课 / 这一步要用到的界面组件（`params`、`inspector`、`window`、`history`、`sraf`…） |
| `Step.action` | 这一步替学习者做的一件事：`observe`（只是让他看）、`show:<panel>`（切到某个页签）、`case:<key>`、`node:<key>`、`threshold:+0.03`（相对）/ `threshold:0.24`（绝对）、`auto:2`（自动修正两步）、`drag:worst:8`（把最差碎片沿 EPE 方向推 8 nm）、`reset` |
| `Step.check` | 怎样算做完：`always`、`case:KEY`、`node:KEY`、`threshold:raised` / `threshold:lowered` / `threshold>=V`、`moved` / `moved>=V`、`epe.rms<=V`、`epe.max>=V`、`epe.better`（比这一步开始时低 0.5 nm 以上）、`epe.saturated`（每个目标边都顶在搜索窗上） |
| `Step.hint` | 学习者自己动手却卡住时的那一句话 |

课里引用的数字（5.3 nm、2.6 nm…）就是 `noviceopc lesson` 在 `--quality standard` 下报出来的数；`check` 写得比它们松一点，换台机器、换个 BLAS 也不会把一门课卡在最后一步。`check` 的语法在导入时就校验，写错的检查名或动作名会在测试里立刻报错，而不是变成一步永远做不完的课。

内置两架书架、四门课：**基础**（`aerial_image`：从掩模到空中像，换 KrF / EUV 看 λ/NA；`threshold_cd`：阈值就是线宽）与**修正**（`line_end_opc`：线端回缩与碎片位移；`dense_opc`：把一排线修平，110 个碎片）。新增一门课只需要在 `lessons/catalog.py` 里加一个 `Lesson`，不用碰界面。

### 只加载这一步要用的组件

一门课只声明它用得到的组件，窗口就只建这些，其余页签与 dock 根本不存在（不是隐藏）：

```bash
noviceopc gui --panels params,inspector     # 参数页 + 联动检查器
noviceopc gui --panels inspector            # 连页签区都不建
noviceopc gui --case dense_lines --panels params,window
```

`MainWindow(case, lang, panels)` 内部所有联动（参数 → 重算、选中 → 检查器、记录 → 列表、载入 GDS → 切图层）都先问「这个面板加载了吗」。未知的面板键直接报错并列出可用键——拼错的键在课程里会表现成一个空页签，看起来像课程的 bug。`DEFAULT_PANELS` 是注册顺序，也是页签顺序：`--panels` 不管怎么写都按注册顺序建，不会打乱页签下标。

**EPE 反馈只有一份实现**：`preview/feedback.py` 的 `feedback_step()`（增益 0.6、夹在 ±80 nm）同时供 GUI 的「自动修正一步」和课程 runner 使用，改增益不会再出现两处常量各自漂移。

### 卡片墙与步骤栏

打开软件先看到 `LibraryWindow` 的书架：`gui/library.py` 的 `CardWall` 按 `LIBRARY` 逐架画卡片，一张卡就是一门课（难度、分钟数、步数、完成状态）；点卡片 → `open_lesson(key)` 建一个 `LessonPage`，点「自由实验」→ `FreePage` 把完整编辑器原样放回来。两者都装进一个 `QStackedWidget`，`← 课程库` 回去时 `page.editor.close()` 停掉 worker 线程再销毁页面，不留后台任务。

课程页左边是 `MainWindow(lesson.case, lang, lesson.all_panels, node=lesson.node)`——只建这门课声明的面板，右边是 `StepRail`：

- **示范步**（`observe` / `show:` / `case:` / `node:`）开步就跑，步骤栏自己盯着窗口；**动手步**（`threshold:` / `drag:` / `auto:`）不替学习者做，只留一个「演示这一步」按钮，因为那一步要学的正是「自己动手会怎样」。
- 检查不在 GUI 里重写：`WindowState` 把活窗口适配成 runner 用的同一个 `State` 协议，`evaluate()` 还是那一份实现。「抬高阈值」这类相对量以**开步那一刻**为锚，`case:` / `node:` 换过案例之后基线重新取，所以第 2 步的「raised」不会拿上一门课的阈值来比。
- 步骤栏用 `QTimer`（80 ms）轮询「窗口还在忙吗 / 渲染完了吗」，不靠猜时间；超时（25 s）就把这句 `hint` 亮出来，学习者可以「检查」（他可能已经手动做完了）或「跳过」。
- **跳过不记完成**：`skip()` 只让这一步不再拦人，课程的勾仍然要真走完最后一步才打上——不然点四次跳过就能「学完」一门课。
- 每完成一步写一次进度（`lessons/progress.py`，无 Qt）：`~/.noviceopc/progress.json` 里记着「哪些课已完成」和「哪门课停在第几步」，`NOVICEOPC_PROGRESS` 可改路径；文件缺失、坏 JSON、只读主目录都不报错——丢一个勾不值得弹一个对话框。下一门课打开时从书签那一步接着走。

### 界面与主题

外观只有一处真源：`gui/theme.py`。它是一张浅色主题的 QSS（底 `#f4f6f8`、面白、主色 `#2563eb`、边 `#e3e6eb`、正文 `#1f2328`），加上一份同色 `QPalette`、一个 10 pt 的 CJK 字体候选表（雅黑 → 苹方 → Noto Sans CJK → …）和一个 `apply(app)`：

```python
from noviceopc.gui import theme

theme.apply(app)          # Fusion 基样式 + 调色板 + 字体 + 样式表，启动时调一次
```

三条约定：

- **基样式选 Fusion，不跟系统原生样式**。Windows 原生样式会忽略大部分 `padding` / `border-radius`，同一张 QSS 在三个平台上会长成三个样子；Fusion + 这张表是同一个窗口。
- **调色板必须和 QSS 同色**。画布（`gui/canvas.py`）是自绘的，它读 `palette().color(Base/Window/WindowText)`，调色板一偏，画布就和周围的卡片脱节。
- **控件用 `role` 属性或 objectName 表态，不写内联 `setStyleSheet`**。`theme.set_role(widget, "primary")` 设属性再 `unpolish/polish`（属性选择器不会自己重新求值），传 `""` 表示退回无色——步骤栏的判定文字就靠这一条在「通过 / 未通过 / 无话可说」之间切换。可用的 role：`primary` / `ghost` / `danger` / `secondary` / `muted` / `title` / `subtitle` / `wallTitle` / `shelfTitle` / `hint` / `ok` / `bad` / `done` / `todo`；objectName：`lessonCard` / `cardWall` / `stepRail` / `pageHeader`。

课程页的工具栏只占半个窗口（右边是步骤栏），所以「质量 / 语言」这对下拉框不在工具栏里，而是由 `MainWindow.move_settings_to(header)` 交给页面头部；工具栏上的三个文件动作显示短标签（打开 / 保存 / 导出），完整说法留在菜单与 tooltip 里——否则窄窗口会把它们塞进 `»` 溢出菜单，学习者就找不到质量档了。

### 现状与下一步

已完成：课程数据模型与校验、`check` 的语法与求值、无头 `LessonRun`、`noviceopc lesson` 子命令与 JSON 报告、面板子集加载、`Step.action` 全部接到 `MainWindow.do_step`（含 `node:`、`drag:worst:N`、`show:<panel>`）、课程卡片墙 + 课程页 + 步骤栏、进度持久化，`noviceopc gui` 默认进课程库、`--free` / `--case` / `--panels` 保留原单窗口模式，以及统一主题（配色、字号、控件 role）。

没做：步骤里嵌图（现在只有文字与 hint）、课内小测（先答对再放行）、把课程进度导出成报告，见 [`ROADMAP.md`](ROADMAP.md)。卡片墙按可用宽度在 3 / 2 / 1 列之间重排（单卡最窄 300 px），窗口再窄也不会把卡片挤成一列字。

## 物理模型

- **成像**：标量 Abbe 部分相干成像。Hopkins 交叉传递系数（TCC）做 SOCS 核分解，预览时按质量档位只保留能量占比前几的核。
- **照明**：光源是瞳孔面（σ 单位）上的强度分布，定义在 `noviceopc.process.source`：在 vendor 内核的 `Source` 之上做了子类扩展（常规、环形、偶极、四极、十字四极、五极、N 极多极、高斯、椭圆 / 椭圆环、自由像素共 10 种），**没有改动内核源码**；内核只回调 `source(sx, sy)`、读 `sigma_max` 并用 `repr` 做缓存键，所以新形状直接进入同一个 SOCS 分解。自由像素可调 3–129 的 `N×N` 网格（覆盖 σ ≤ 1 的瞳孔圆内），每格强度 0–1；`process/source_io.py` 负责它的 `.src` / `.csv` / `.txt` / `.json` 读写。
- **清场归一化**：对 vendor 内核做了唯一一处改动——`Imager.image_from_transmission()` 除以 `clear_field_response()`。实空间核被裁剪到小于核域的网格时清场响应会掉到 0.98（193 nm / NA 1.35），除以它恢复 TCC(0,0)=1，且不增加 FFT。
- **光刻胶**：恒定阈值（CTR）。阈值由「孤立线按画出来的尺寸印出来」锚定，锚定场按核域定尺寸——vendor 的 `ProcessModel.anchored` 固定用 2 µm 方阵，比 i 线 / g 线的核域（8λ/NA，5–10 µm）还窄，核会折回到锚定图形上，250 nm KrF 线因此得到 0.2578 而不是 0.2724。锚定在**名义焦面**做，离焦只改成像相位、不改变阈值，所以工艺窗口每个离焦点和画布用同一个阈值。
- **修正**：边缘碎片化 + EPE 反馈；`FragmentedLayout.build(deltas)` 就是拖边预览的钩子。反馈本身只有一份实现（`preview/feedback.py`：增益 0.6、夹在 ±80 nm），GUI 的「自动修正一步」与课程 runner 都调它。内核里还预留了 MRC、SRAF、ILT 的接口；ILT 的可用驱动在 `process/ilt.py`（不改 vendor 内核），带 ILT 预设、最优迭代与按实际印出 EPE 选阈值。

### 已知局限

- **离焦相位的符号靠菲涅耳传播定，没有和商用工具对拍**。本仓库的约定是 **`z > 0` = 像面沿光的传播方向再前进 z**
  （即把理想像场用 `exp(−iπλzf²/n)` 再传播 z）；内核注释里的 `TODO-VERIFY vs a commercial tool` 指的是这一步未做，
  不是物理方向未定。`selftest` 的实测：6 % attPSM 的透过率是**实数**（−0.245），和所有 0/180° 相位掩模（二值、
  交替 PSM）一样严格满足 `I(+z) ≡ I(−z)`（到 1e-15）——**attPSM 定不出符号**；改用 90° 相位探针（复数透过率）才把
  ±z 变成可观测，此时内核的 `I(+z)` 与独立菲涅耳传播一致到 2e-4、与反方向差 4e-2。要和商用工具对接，需要整体翻转
  `defocus_nm` 的符号约定。
- **两种截断，两个数，别混着引用**（都由 `noviceopc selftest` 实测）：
  1. **特征值截断**（三个质量档位真正做的事，SOCS 只留能量占比 `energy` 的核）：`draft` 相对强度误差 ≤ **1.6 %**、
     `standard` ≤ **0.6 %**、`high` ≤ **0.2 %**（常规照明 + 1:1 光栅，最差格；环形 0.6–0.8 分别为 0.88 / 0.61 / 0.19 %；
     相干光源是秩一，**任何档位都不丢东西**）。
  2. **实空间核支撑**（视场不够一个核域时核被零填充 / 周期折叠）：相干阶跃边、场取核域 4 倍时约 **5.6 %**
     （核按 J₁(x)/x 缓慢衰减）。这一条不是档位造成的，换 `high` 也消不掉。
- 标量模型：**没有**偏振、矢量成像、EUV 掩模三维效应。4× 缩倍（掩模尺寸 = 版图尺寸）也尚未实现。
- 工艺窗口里的剂量只是阈值缩放（`threshold / dose`），不含真实的光源剂量波动与光刻胶化学放大噪声；MEEF 用
  「把版图整体 offset ±5%」的方式测，对孤立特征准确，对靠得很近的图形会把邻近效应一起算进斜率。
- 预览场是周期边界，所以两轴场宽都要不小于一个核域：`margin_for` 按整体包围盒的**较短边**补足（`layout_extent`），
  节点预设的 `margin` 是默认下限——`opc` / `demo` / `simulate` / `pw` / GUI 都走 `Recipe.model_for(layout)` 这同一个入口。
  `tests/test_presets.py` 对 10 个节点 × 5 个案例断言 `model_for` 的网格两轴都 ≥ 核域；`selftest` 的边距表只在
  **193 nm / NA 1.35 这一个例子**上扫边距：该例的 480 nm 预设边距（短边场 = 1.36 个核域）是精确的（3.5e-15）；
  规则的下限（短边补到一个核域，本例 272 nm）留 **0.22 %**；边距取 0 时折叠误差达 **56 %**。核域更大的老节点
  （如 `node_500` 的 9966 nm）由 `margin_for` 把 480 nm 抬到实际所需（隔离线约 4938 nm），并不是 480 nm 就够。

## 项目结构

```
src/noviceopc/
  kernel/      vendor 的 LithoMask 内核（optics / resist / geometry / layout / opc），不做 lint 和类型检查
  process/     工艺层：Recipe / Optics / Case / Node、节点与案例预设、光源模型与光源文件读写（source.py / source_io.py）、锚定阈值、版图读写。无 Qt
  preview/     拖边预览：碎片↔屏幕映射、ROI 增量光栅化、三档质量、引擎工厂、EPE 反馈、把 OPC 结果反解成碎片位移（fit.py）。无 Qt
  lessons/     课程库：Library / Lesson / Step 的数据模型、check 语法与求值、无头 runner、内置目录、进度文件。无 Qt
  cli/         每个子命令一个模块，惰性分发
  gui/         Qt 前端：canvas（画布）、session（后台线程）、opc_dialog（自动 OPC 对话框）、panels/（八个页签与检查器，
               由面板注册表声明）、history（实验记录）、mainwindow（装配）、library + lessonview（课程卡片墙与步骤栏）、
               widgets（状态栏那个会省略的标签）
docs/images/              README 配图
run.py                    免安装启动器（探测解释器，跨平台）
tests/                    pytest + ruff + mypy 门禁
```

依赖方向是单向的：`kernel` ← `process` ← `preview` ← {`cli`, `gui`}。`process` 和 `preview` 都不导入 Qt，所以 `noviceopc demo`、`noviceopc nodes` 和测试都能无头跑同一批数据。

## 开发

```bash
pip install -e ".[dev]"
python -m noviceopc selftest          # 物理自检
python -m pytest -q                   # 含 ruff 与 mypy 门禁（tests/test_static.py）
python -m noviceopc bench             # 拖边单帧耗时
python -m noviceopc pw --case dense_lines   # 工艺窗口
```

拖边预览的预算是单帧 100 ms。在开发机上（5 线 / pitch 180 / 宽 90 / 长 1000 / pixel 8 / margin 480，193 nm NA 1.35 环形照明）实测 p95：draft 34 ms、standard 66 ms、high 1480 ms。`high` 档用 `padded` 边界，帧耗时约为 standard 的 20 倍，只在松手后和导出时用。三档只在 `energy / supersample / boundary` 上区分，不动 `pixel`——换像素会让核缓存失效并触发整场重光栅化。

改代码时注意 PySide6 6.12 的 stub 只认**作用域枚举**（`Qt.MouseButton.LeftButton`、`Qt.PenStyle.DashLine`、`QDockWidget.DockWidgetFeature.*` …），不认旧式无作用域名。

## 更新记录

各版本变更见 [`CHANGELOG.md`](CHANGELOG.md)。

## 许可

NoviceOPC 采用 **MIT + No Capture License（MITNC-1.1）**，原文见 [`LICENSE`](LICENSE)，上游是 [`the-shop/mitnc`](https://github.com/the-shop/mitnc)（v1.1）——除版权行改成 `NoviceOPC contributors` 外一字未改。

- **对普通使用者**：与 MIT 相同。随便用、改、合并、发布、再分发、卖钱，商业用途也完全自由（`NC` 指 **No Capture**，不是 Creative Commons 的 NonCommercial），只要保留版权声明与完整许可文本。
- **被排除的只有一种对象**（`Excluded Party`）：一边拿公开作品训练通用大模型、一边「公开模型封掉公开研究、内部模型照旧不做限制」，或者把前沿模型只发给小圈子（邀请制 / 政府指定 / 独家伙伴）、对公众不给等价能力的那类机构；点名到其关联实体、代表其行事的员工与承包商、以及替它跑的爬虫与训练/评测流水线。触发方改掉行为、连续 30 天可公开核验后，授权自动恢复。第三方开发者把代码丢进任何 AI 服务自用不受影响（服务方只能做当次会话的临时推理，不得留存/训练/评测/蒸馏）。
- **代价说清楚**：因为针对特定行为设限，它**不是** OSI 意义上的开源许可，是 source-available；GitHub 会把它显示成 `Other`，打包元数据写作 `LicenseRef-MITNC-1.1`，也因此与 GPL/AGPL 项目、只收 OSI 许可的发行版仓库（Debian main、Fedora、CRAN 等）不兼容。

这条许可只覆盖本仓库贡献者自己写的文件，**不改变任何第三方组件的许可**：随源码内置的 LithoMask 内核（`src/noviceopc/kernel/`）仍是其原作者的原版 MIT，原文在 `src/noviceopc/kernel/LICENSE-LITHOMASK`。其余第三方见 [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md)：PySide6（LGPL-3.0）、NumPy / SciPy / Shapely / contourpy（BSD-3）、gdstk（BSL-1.0）。
