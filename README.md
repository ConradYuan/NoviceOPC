# NoviceOPC

光刻 OPC（Optical Proximity Correction，光学邻近效应修正）的交互式仿真与教学工具。输入光源、工艺节点与版图，实时计算空中像与光刻胶印制轮廓，并支持拖动碎片边缘、查看 EPE 变化、运行规则 / 模型 / 逆向（ILT）OPC。

物理内核来自 [LithoMask](https://github.com/AtharvSagare/LithoMask)（MIT，固定在 v1.0.0）；增量光栅化、节点预设、OPC 驱动、课程库、图形界面与命令行均为本项目实现。

## 主要特性

- **实时拖边预览**：拖动任意碎片边缘，空中像、印制轮廓与 EPE 同步更新。仅重光栅化掩模变化的 ROI，单帧 p95 为 draft 34 ms / standard 66 ms（预算 100 ms）。
- **完整 OPC 流程**：规则修正（`rule`）、EPE 反馈模型 OPC（`model`）、梯度逆向 ILT（`inverse`），支持收敛阈值提前停止、MRC 约束与 JSON 全量配置批处理。
- **多规则 SRAF**：`bar` / `corner` / `dot` / `line_end` 规则同时生效，按边局部目标 CD 过滤，带避让与可印性收缩检查。
- **10 种照明 + 自由像素光源**：常规、环形、偶极、四极、十字四极、五极、多极、高斯、椭圆 / 椭圆环、自由像素（3–129 网格，可涂画）；支持 `.src` / `.csv` / `.txt` / `.json` 光源文件读写。
- **工艺窗口**：剂量 × 离焦扫描，输出 Bossung 曲线、DOF / EL、MEEF 与最佳焦面。
- **教学课程库**：数据驱动的课程定义，4 门课程、5 个典型版图案例、六步向导与中英术语表，课程可无头运行与校验。
- **GDSII / OASIS 读写**、图层管理与掩模导出。

## 截图

**课程库**（默认入口）：两架书架、四门课程，卡片标注难度、时长、步数与完成状态。

![学习库：课程卡片墙](https://raw.githubusercontent.com/ConradYuan/NoviceOPC/main/docs/images/library.png)

**课程页**：左侧编辑器只加载本课声明的面板，右侧步骤栏逐步引导；画布下方的联动检查器给出所选边的强度剖面与调整建议。

![课程页：线端回缩与碎片位移课](https://raw.githubusercontent.com/ConradYuan/NoviceOPC/main/docs/images/lesson.png)

**修正前后**（T 型结案例，自动修正 2 步）。橙色为掩模，青色为印制轮廓，虚线为目标，边上的彩色短线为碎片手柄（颜色随 EPE 由绿变红）。

![修正前的 T 型结与自动修正 2 步后的对比](https://raw.githubusercontent.com/ConradYuan/NoviceOPC/main/docs/images/before-after.png)

**工艺窗口**（密集线案例）：Bossung 曲线、各焦面的剂量窗口与汇总指标，画布下方联动显示所选边的检查器。

![工艺窗口页签：Bossung 曲线、工艺窗口与联动检查器](https://raw.githubusercontent.com/ConradYuan/NoviceOPC/main/docs/images/process-window.png)

**辅助图形（SRAF）**：T 型结上同时应用 `bar`、`corner`、`line_end` 三条规则，橙色轮廓为放置的 10 根辅助图形。

![辅助图形规则表与放置结果](https://raw.githubusercontent.com/ConradYuan/NoviceOPC/main/docs/images/sraf.png)

**自由像素光源**：参数页光源预览（σ 单位，虚线圈为瞳孔边界），21×21 网格，支持涂画灰度与 `.src` 等文件导入导出。

![参数页：自由像素光源与预览](https://raw.githubusercontent.com/ConradYuan/NoviceOPC/main/docs/images/source.png)

**自动 OPC 对话框**：`rule` / `model` / `inverse`（ILT）三阶段，含收敛阈值、MRC 约束与 `opc.json` 导入导出；图示为 ILT 默认参数。

![自动 OPC 对话框（ILT 阶段）](https://raw.githubusercontent.com/ConradYuan/NoviceOPC/main/docs/images/auto-opc.png)

## 安装

要求 **Python ≥ 3.11**。支持 Windows / Linux / macOS，CI 覆盖 Windows 与 Linux。依赖均为预编译 wheel：numpy、scipy、gdstk、shapely、contourpy、PySide6-Essentials。

```bash
git clone https://github.com/ConradYuan/NoviceOPC.git
cd NoviceOPC

pip install -e .                  # 运行
pip install -e ".[dev]"           # 开发：额外安装 pytest、ruff、mypy
```

也可以使用 conda 或 venv 创建独立环境后再安装；国内网络可加 `-i https://mirrors.aliyun.com/pypi/simple/`。发布后可直接 `pip install noviceopc`。

Linux 上需要 Qt 运行库（Windows / macOS 的 PySide6 wheel 已自带）：

```bash
sudo apt-get install libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3
```

运行方式：

```bash
python run.py gui                 # 免安装启动器，自动探测带依赖的解释器（可用 NOVICEOPC_PYTHON 指定）
noviceopc gui                     # 安装后的命令行入口
noviceopc-gui                     # 安装后的图形入口
```

验证安装：

```bash
python -m noviceopc selftest      # 物理自检
python -m pytest -q               # 测试套件（含 ruff 与 mypy 门禁）
```

## 图形界面

```bash
noviceopc gui                                        # 课程库（默认）
noviceopc gui --lesson line_end_opc                  # 直接进入某门课程
noviceopc gui --free --case dense_lines --lang zh    # 跳过课程库，进入完整编辑器
noviceopc gui --panels params,inspector              # 只加载指定面板
```

启动后进入课程卡片墙，显示每门课的难度、时长、步数与完成进度；进度保存在 `~/.noviceopc/progress.json`（`NOVICEOPC_PROGRESS` 可覆盖）。`--free`、`--case`、`--panels` 直接进入完整编辑器。

### 画布操作

| 操作 | 方式 |
| --- | --- |
| 移动边缘 | 左键拖动高亮碎片；或选中后用方向键微调 1 nm（Shift 为 5 nm） |
| 缩放 / 平移 | 滚轮 / 中键或右键拖动 |
| 画矩形 | 工具栏切换「画矩形」后在画布拖框，图形落在当前仿真层 |
| 自动修正一步 | 工具栏按钮或向导第 5 步 |
| 自动 OPC | 工具栏「自动 OPC…」，选择阶段与参数，支持保存 / 载入 `opc.json` |
| 换工艺节点 | 「参数」页下拉，内置 500 nm g 线到 22 nm EUV 共 10 套预设 |
| 导入 / 导出 | GDS 打开与掩模导出、画布导出 PNG |

### 侧栏面板

- **向导**：六步流程，每步附一个可执行按钮（载入案例、抬高阈值、选中 EPE 最差碎片、自动修正等）。
- **参数**：波长、NA、光源形状与参数、浸没折射率、离焦、光刻胶阈值。光源形状支持 10 种，表单只显示当前形状使用的字段；预览按 σ 单位绘制瞳孔面强度分布（虚线圈为 σ = 1）。自由像素模式下左键按笔刷强度（0–1）写入、右键擦除，网格 N×N（3–129）可调，支持导入 / 导出光源文件；连续涂画在停止约 0.5 s 后合并为一次重算。修改光学参数后按新光学参数重新锚定阈值。
- **案例**：5 个教学版图（孤立线、密集线、线端、T 型结、接触孔）。
- **图层**：每层独立设置「显示 / 目标 / 辅助」。目标层参与碎片化与 EPE 度量；辅助层（SRAF）只进入掩模，不碎片化、不量 EPE。目标与辅助二选一，至少保留一层目标。
- **辅助图形（SRAF）**：多规则表，可增删行。每行包含 `type`（bar / corner / dot / line_end）、`space`、`width`（该边目标 CD 上限，0 为不限）、`SRAF width`、`length`（0 沿用目标边长）、`extension`。所有规则同时生效，结果落在目标层 `datatype + 1` 并自动设为辅助层；放置为空时清空旧辅助层，「清除辅助图形」一键移除。放置 SRAF 不改变已有碎片位移与实验记录。
- **工艺窗口**：剂量 × 离焦扫描，给出 DOF、EL、窗口面积、MEEF 与最佳焦面。上图为 Bossung 曲线，下图为各焦面 CD 合格的剂量范围；悬停读数，点击扫描点切换画布离焦。扫描在后台线程执行。
- **实验记录**：每次修正（拖边、微调、自动修正、重置、自动 OPC）记一步，带 EPE rms / max；支持撤销 / 重做、回到任意一步、叠加某步掩模做对比，以及 EPE 收敛曲线。
- **术语**：中英对照术语表，检查器说明中的术语可直接跳转。

画布下方的**联动检查器**对选中的边绘制法向强度剖面（阈值线、目标边、掩模边、印出边及 EPE），并给出原因与调整建议；未选中时显示全部碎片的 EPE 分布。

### 自动 OPC 与收敛阈值

「自动 OPC…」在后台运行 `process.correct_opc()`，结果写入实验记录（可撤销、可对比）：

- **`rule`**：单次规则修正，不迭代。
- **`model`**：EPE 反馈模型 OPC，`model.tol`（默认 1.0 nm）为返回掩模的**最大 |EPE|** 阈值。只有返回掩模的最大 EPE 严格小于阈值才记 `tol`，否则按实际停止原因记 `stall` 或 `max_iter`。
- **`inverse`（ILT）**：由 `process/ilt.py` 驱动。`inverse.tol`（默认 2.0 nm）为返回掩模的**印出 EPE rms** 阈值；至少运行 `min(iterations, max(4, iterations // 4))` 轮后，每 4 轮用单阈值做快速探测，达标才执行完整 5 阈值选优与清理，并在最终清理后的掩模 rms 仍严格小于阈值时提前停止，否则跑满 `iterations`。`tol = 0` 关闭提前停止。日志末条记录 `stop` 原因（`tol` / `max_iter` / `cancelled`）。

ILT 默认参数：12 nm 网格、20 轮、初始步长 0.25 rad（指数衰减）、最小特征 12 nm、简化 2 nm，仅支持恒阈值光刻胶与名义工艺角。默认实测：90 nm 孤立线第 13/20 轮以 `tol` 停止，EPE rms 5.61 → 1.84 nm（约 25 s）；`dense_lines` 返回 3.46 nm 未达阈值，跑满 20 轮记 `max_iter`。

`rule` / `model` 的结果若可表示为碎片位移（如纯 bias）会反解回可继续拖动的碎片；带角部 serif、hammerhead 或 `inverse` 轮廓的结果作为固定修正掩模保存。`inverse` 生成的非印制辅助图形始终写入辅助层（替换旧层），保证画布上的掩模与度量 EPE 的掩模一致。配置可保存为 `opc.json` 供 `noviceopc opc --config` 复用。

## 命令行

| 子命令 | 用途 |
| --- | --- |
| `gui` | 图形界面 |
| `opc` | 批处理 OPC，输出修正掩模与 JSON 报告 |
| `simulate` | 不做 OPC，输出印制轮廓；配合 `--target` 度量修正掩模的 EPE |
| `pw` | 工艺窗口扫描（Bossung、DOF/EL、MEEF） |
| `lesson` | 无头运行课程并校验每一步 |
| `nodes` / `demo` | 查看节点预设 / 运行全部教学案例 |
| `selftest` / `bench` | 物理自检 / 拖边单帧耗时基准 |

常用示例：

```bash
# 批处理 OPC
noviceopc opc layout.gds --node node_45 --out fixed.gds
noviceopc opc layout.gds --node node_45 --layer 1:0 --stage rule --bias 90:0 --bias 200:8
noviceopc opc --print-defaults > opc.json                             # 导出完整默认配置
noviceopc opc --case dense_lines --config opc.json --report report.json

# 成像与验证
noviceopc simulate fixed.gds --node node_45 --target drawn.gds
noviceopc simulate fixed.gds --node node_45 --assist-layer 5:2 --target drawn.gds
noviceopc pw --case dense_lines
noviceopc pw layout.gds --node node_45 --layer 1:0 --probe 0,-300 --defocus=-60,0,60

# 覆盖照明与读入光源文件
noviceopc pw --case dense_lines --source multipole:sigma_in=0.5,sigma_out=0.9,poles=6,opening=25,rotate=15
noviceopc pw --case isolated_line --source-file quasar.src
```

要点：

- **`--node` 与 `--layer` 不猜**：版图不带扫描机，多层版图需显式指定 `--layer L[:D]`；`--quality draft|standard|high` 用于 `simulate`（默认 `high`）与 `pw`（默认 `standard`）。
- **辅助层**：`simulate` / `pw` 通过 `--assist-layer L[:D]`（可重复）声明辅助层；辅助层先从版图中剔除再判定目标层数，进入成像但不计入 EPE 与 drawn CD。`opc --sraf` 默认把 SRAF 留在目标层，建议配合 `--sraf-layer L:D` 或改用 GUI 多规则页签。
- **`opc` 的 verdict**：若所有目标边 EPE 饱和（顶在 ±150 nm 搜索窗），`opc` 会直接模拟最终掩模并报告 `prints` 与 `epe_saturated`，摘要给出 `verdict`，退出码为 3（掩模与报告仍写出）；正常完成退出码为 0，输入错误为 2。
- **全量配置**：`--config PATH` 接受 `version`（须为 1）、`stages` 及 `fragments` / `mrc` / `rule` / `model` / `inverse` / `sraf` 六节，键名与 `OPCOptions` 一致；缺省字段取默认值，未知键、类型错误与越界值报具体键名并退出码 2。显式命令行 flag 覆盖配置对应项，报告 `opc.options` 回显实际生效参数。
- **光源覆盖**：`--source KIND[:key=value,...]`，`KIND` 为 `conventional` / `annular` / `dipole` / `quasar` / `cquad` / `pentapole` / `multipole` / `gaussian` / `elliptical` / `pixel`；参数名包括 `sigma`、`sigma_in`、`sigma_out`、`opening`、`orientation`、`rotate`、`poles`、`center`、`aspect`。`--source-file PATH` 与 `--source` 互斥。
- **光源文件**：`.src` 为 `N×N` 强度矩阵，`#` 开头为元数据，第 0 行对应 `+σ_y`、第 0 列对应 `-σ_x`，网格覆盖 `[-1, 1]²`；`.csv` / `.txt` 为纯矩阵或带表头矩阵，`.json` 存矩阵与元数据。大于 1 的数值按最大值归一化，负值截零，瞳孔圆外清零。导出解析光源时按 41×41 采样。
- **报告**：`--report` 输出 JSON，包含阈值、网格、EPE rms / max / mean、迭代日志、MRC、印出面积及实际生效参数。
- **GDS 输出**：超过 199 个顶点的边界按 GDSII 惯例拆分为多个多边形，几何不变。

## 课程库

课程以数据定义：`Library` → `Lesson`（案例、节点、面板、时长）→ `Step`（说明、动作 `action`、完成条件 `check`、提示 `hint`）。同一份目录供 `noviceopc lesson`、测试与 GUI 卡片墙使用。内置两架书架、四门课程：**基础**（`aerial_image`、`threshold_cd`）与**修正**（`line_end_opc`、`dense_opc`）。

```bash
noviceopc lesson                              # 列出书架、课程与所需面板
noviceopc lesson line_end_opc                 # 无头运行一门课程
noviceopc lesson --all --quality draft --report lesson.json
```

`action` 支持 `observe`、`show:<panel>`、`case:<key>`、`node:<key>`、`threshold:+0.03` / `threshold:0.24`、`auto:2`、`drag:worst:8`、`reset`；`check` 支持 `always`、`case:KEY`、`node:KEY`、`threshold:raised|lowered|>=V`、`moved` / `moved>=V`、`epe.rms<=V`、`epe.max>=V`、`epe.better`、`epe.saturated`。语法在导入时校验。新增课程只需在 `lessons/catalog.py` 添加 `Lesson`。退出码与 `opc` 一致（0 通过、2 输入错误、3 有检查未过）。

## 作为库

`import noviceopc` 不加载 Qt 与数值栈。

```python
from noviceopc.process import node_by_key
from noviceopc.preview import engine_for
from noviceopc.kernel.geometry import rectangle
from noviceopc.kernel.opc.common import OPCOptions
from noviceopc.kernel.opc.engine import correct

node = node_by_key("node_45")
recipe = node.recipe_for()
target = [rectangle(-22.5, -300.0, 22.5, 300.0)]

engine = engine_for(target, recipe)
frame = engine.render()
print(frame.aerial.shape, frame.epe[:4])

engine.set_delta(0, 6.0)              # 拖动一段碎片
frame = engine.render()

result = correct(target, recipe.process_model(), OPCOptions())
print(result.epe_before["rms"], "->", result.epe_after["rms"])
```

`Recipe` 描述光学、像素、边距、明暗场与锚定特征尺寸；`Case` 为教学版图及其 `Recipe`；`Node` 为节点预设模板。版图读写位于 `process.layout_io`（`read_polygons` / `write_polygons`，支持 GDSII / OASIS）。

## 物理模型与精度

- **成像**：标量 Abbe 部分相干成像，Hopkins TCC 经 SOCS 核分解，预览按质量档位保留能量占比靠前的核。
- **光刻胶**：恒阈值（CTR）。阈值由孤立线在名义焦面按画出尺寸锚定；离焦只改变成像相位，不改变阈值。
- **照明**：`process/source.py` 在 vendor `Source` 上子类扩展 10 种照明，未修改内核源码；自由像素支持 3–129 网格。
- **清场归一化**：对 vendor 内核的唯一改动——`image_from_transmission()` 除以 `clear_field_response()`，在实空间核被裁剪时恢复 TCC(0,0)=1。
- **离焦符号**：`z > 0` 表示像面沿传播方向前进 z（90° 相位探针 + 菲涅耳传播验证，未与商用工具对拍）。
- **精度实测**（`selftest`）：SOCS 特征值截断误差 draft ≤ 1.6%、standard ≤ 0.6%、high ≤ 0.2%；相干阶跃边在实空间核支撑不足时约 5.6%，与档位无关。
- **边距**：预览场为周期边界，两轴场宽均需不小于一个核域；`Recipe.model_for(layout)` 按整体包围盒短边补足，是 CLI、demo 与 GUI 的统一入口。

已知局限：

- 标量模型，无偏振 / 矢量成像与 EUV 掩模三维效应；未实现 4× 缩倍。
- 剂量仅按阈值缩放（`threshold / dose`），不含光源剂量波动与光刻胶化学放大噪声。
- MEEF 通过整体 offset ±5% 测量，对相邻特征会混入邻近效应。
- ILT 仅支持恒阈值与名义工艺角，MRC 为事后统计。
- 离焦符号约定未与商用工具对拍。

## 项目结构

```
src/noviceopc/
  kernel/      vendor LithoMask 内核（不改动，不参与 lint / 类型检查）
  process/     工艺层：Recipe / Optics / Case / Node、节点与案例预设、光源模型与文件读写、
               阈值锚定、版图读写、SRAF 多规则、OPC 配置、ILT 驱动。无 Qt
  preview/     拖边预览：碎片映射、ROI 增量光栅化、三档质量、引擎工厂、EPE 反馈、OPC 结果反解。无 Qt
  lessons/     课程库：数据模型、check 求值与无头 runner、内置目录、进度文件。无 Qt
  cli/         子命令模块，惰性分发
  gui/         Qt 前端：画布、后台会话、自动 OPC 对话框、面板（注册表驱动）、实验记录、课程卡片墙
docs/images/   README 配图
run.py         免安装启动器（跨平台）
tests/         pytest + ruff + mypy 门禁
```

依赖方向单向：`kernel` ← `process` ← `preview` ← {`cli`, `gui`}。`process`、`preview`、`lessons` 不导入 Qt，因此无头命令与测试可以复用同一批数据。

## 开发

```bash
pip install -e ".[dev]"
python -m noviceopc selftest
python -m pytest -q                   # 含 ruff 与 mypy 门禁（tests/test_static.py）
python -m noviceopc bench             # 拖边单帧耗时
```

拖边预览预算为单帧 100 ms。在当前开发机上（5 线 / pitch 180 / 宽 90 / 长 1000 / pixel 8 / margin 480，193 nm NA 1.35 环形照明）实测 p95：draft 34 ms、standard 66 ms、high 1480 ms。`high` 档使用 `padded` 边界，仅用于松手后与导出。三档只调整 `energy / supersample / boundary`，不改变 `pixel`。

界面样式集中在 `gui/theme.py`（浅色主题 QSS、同色 `QPalette`、CJK 字体候选表与 `theme.apply(app)`）；控件通过 `role` 属性或 `objectName` 表达样式，不写内联 `setStyleSheet`。PySide6 6.12 的 stub 只接受作用域枚举（`Qt.MouseButton.LeftButton`、`Qt.PenStyle.DashLine` 等）。

## 更新记录

各版本变更见 [`CHANGELOG.md`](CHANGELOG.md)。

## 许可

NoviceOPC 采用 **MIT + No Capture License（MITNC-1.1）**，原文见 [`LICENSE`](LICENSE)（上游 [the-shop/mitnc](https://github.com/the-shop/mitnc) v1.1，仅修改版权行）。

- 对普通使用者的授权与 MIT 相同：可使用、修改、合并、发布、再分发与商业使用，需保留版权声明与完整许可文本。
- 排除对象（Excluded Party）仅限：以公开作品训练通用大模型且对公众不开放等价能力、或把前沿模型限定在小范围发放的机构及其关联实体、代表其行事的员工与承包商、以及为其运行的爬虫与训练/评测流水线。第三方将代码用于 AI 服务自用不受影响。
- 因上述限制，该许可不属于 OSI 定义的开源许可，而是 source-available；元数据标记为 `LicenseRef-MITNC-1.1`，与 GPL / AGPL 项目及只接受 OSI 许可的发行仓库不兼容。

该许可仅覆盖本仓库贡献者编写的文件，不改变第三方组件许可：内置的 LithoMask 内核（`src/noviceopc/kernel/`）保持原版 MIT（见 `src/noviceopc/kernel/LICENSE-LITHOMASK`）；其余见 [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md)。
