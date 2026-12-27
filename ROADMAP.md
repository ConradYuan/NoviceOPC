# 路线图

> 状态：**0.2.0**（2026-12-15）。主线是「输入 → 修正 → 验证 → 输出」的闭环：拖边实时预览、五个案例、
> 十个工艺节点、七个页签的界面（向导 / 参数 / 案例 / 图层 / 工艺窗口 / 实验记录 / 术语）与画布下方的联动检查器、
> SRAF、命令行 `opc` / `simulate` / `pw` / `selftest` / `demo` / `nodes` / `bench` / `lesson`，302 个测试（含 ruff、mypy 门禁）。
> 这份路线图保留已完成项的记录；0.3 的候选列在文末。0.3 之后 GUI 的第一屏从自由实验变成了课程库（卡片墙 + 步骤栏，
> 见文末「课程卡片墙」一条），`--free` 仍回到原来的单窗口。

排序依据三条：能不能立刻扩大用户面 → 能不能让「讲得清的物理」更站得住 → 工程上能不能复用已有内核。
凡是需要重写数值内核的（矢量成像、ILT 实用化）都排到 0.3 之后，不进 0.2。

---

## M5 — 闭环：输入 → 修正 → 输出（0.2.0 的主线，已完成 2026-12-11）

**为什么**：原来只有 GUI 能真正用起来。`simulate`、`opc` 两个子命令是空壳，想批处理一片版图只能自己写 Python 调库。
对「教学 + 轻量工程验证」这个定位来说，这是最大的缺口：没法在 CI 里跑、没法给别人一个「给我 GDS，还你结果」的命令。

**范围**

1. ~~把 GDS 读写从 `gui/mainwindow.py` 提到 `process/layout_io.py`~~ **已完成（2026-12-11）**：`read_polygons` /
   `write_polygons` / `layers_of` / `busiest_layer`，GUI 的打开与保存改走它。
2. ~~`noviceopc simulate`~~ **已完成（2026-12-11）**：版图（GDS 或 `--case`）→ 印制轮廓 GDS + JSON 报告
   （阈值、网格、EPE rms/max/mean、印出面积），`--quality draft|standard|high`，`--target` 把 EPE 量在另一份版图上
   （检查修正后掩模的正确做法）。空中像 PNG 未做，留给第 4 项。
   实测：dense_lines @ node_90，修正后掩模 vs 原图，high 档 EPE rms **1.40 nm**（`opc` 自己报的是 0.58 nm，
   量在不同网格上，量级一致）。
3. ~~`noviceopc opc`~~ **已完成（2026-12-11）**：`--stage rule|model|inverse`、`--sraf`、`--bias SPACE:NM`、
   显式 `--layer L[:D]`、`--report` JSON。
4. ~~GUI 加「导出视图…」~~ **已完成（2026-12-11）**：`QWidget.grab()` 存 PNG，工具栏和「文件」菜单都有入口，
   导出的是画布当前画面（空中像、目标、轮廓、缩放），不引入新依赖。离线图成了 README 配图的来源。

两个命令共用 `cli/common.py` 的输入解析（input / case / node / layer / tone），所以「多层必须 `--layer`、文件必须
`--node`」只有一份实现。

**验收**

- ~~`noviceopc opc in.gds --node node_45 --out fixed.gds` 在无显示环境下跑通，退出码 0 且 EPE rms 下降。~~
- ~~`simulate` / `opc` 在 `--help` 里能自解释，README 删掉「还在计划里」那句。~~
- CI 加一条端到端用例：案例 → 导出 GDS → 再读回来 → `simulate`，三条命令串起来结果一致。（测试里已有等价的分段用例，
  串成一条 shell 流程还未做）
- `import noviceopc` 仍然不加载 Qt（现有测试守着）。

**风险**：多图层 GDS 的取舍规则（现在 GUI 取「图形最多的一层」，CLI 要显式 `--layer`，别让默认值猜错）。

---

## M6 — 工艺窗口：让「阈值」和「能不能做」变成看得见的曲线（已完成 2026-12-11）

**为什么**：OPC 的说服力不在单点 EPE，而在「这个修正对剂量和离焦有多稳」。这也是教学向导原来讲不下去的地方——
第 4 步抬高阈值之后，没有人能回答「抬高多少还印得出来」。

**做成了什么**

- `preview/window.py`（无 Qt）：CD 测量（沿 x 的亚像素交叉 + 多行中值）、剂量 × 离焦扫描、Bossung、窗口（DOF / EL /
  面积 / 最佳焦面）、MEEF。每个离焦只做一次成像，剂量只改阈值，所以 35 点扫描约 2-4 s（standard 档）。
- `noviceopc pw`：表格 + JSON（逐点 CD、窗口各行、MEEF、阈值、probe），`--dose` `--defocus` `--probe` `--tol`
  `--quality` `--no-mef`。负数列要写成 `--defocus=-60,0,60`（argparse 的规矩）。
- GUI 第六个页签「工艺窗口」：离焦范围/步数、剂量/步数、容差、质量档，扫描跑在后台线程，Bossung 曲线（每条一个剂量）
  + 容差带 + 指标表。
- 三个关键判据（都写进测试）：-dose 越大线越细；离焦对称 `CD(+z) = CD(−z)`；MEEF > 1。另有 NILS ≥ 1 的过滤——
  离焦到对比度塌掉时，宁可报「测不到」也不报一个桥连出来的假 CD。

**实测（standard 档，默认网格）**

| 案例 | 绘制 CD | 名义印制 CD | DOF | EL | MEEF |
| --- | --- | --- | --- | --- | --- |
| dense_lines | 90 nm | 96.41 nm | 150 nm | ≥23.3 % | 2.45 |
| isolated_line | 90 nm | 91.60 nm | 100 nm | ≥24 % | 1.61 |
| contact | 150 nm | 152.18 nm | 50 nm | ≥24 % | 2.03 |

EL 带「≥」是因为默认剂量网格（±12%）还不够宽，真实窗口更大——这是数字本身说的，不是猜的。

**还没做的**：Bossung 图的 PNG 导出（GUI 的「导出视图 PNG」能截到它）、过程窗口里的像差/掩模误差分量、把扫描结果
存回工程文件。

**风险**：剂量只等价于阈值缩放，不含光源剂量噪声与光刻胶化学放大；MEEF 用整体 offset 测，邻近很近的图形会把邻近
效应算进斜率。这两条都写进了 README 的「已知局限」。

---

## M6.5 — 界面：从「功能目录」到「联动工作台」（已完成 2026-12-13）

**为什么**：界面原来是围绕功能组织的（六个页签各管一件事），而这个产品卖的是一条因果链——画出的形 → 空中像 →
阈值 → 印出的形 → EPE → 稳不稳。用户脑子里的模型是后者，界面呈现的是前者；而且加一个功能就要改
`mainwindow.py` 里好几处硬编码元组，拓展性差。

**做成了什么**

- **面板注册表**（`gui/panels/__init__.py`）：`PanelSpec(key, title, factory, area, wire)` + `PANELS`。窗口遍历注册表
  建面板、翻译、加锁，**加一个视图只改一处**；`wire` 就在面板旁边回答「这个面板到底接了什么」。侧栏页签与画布下方的
  停靠区由 `area` 决定，「视图」菜单里每个停靠区都能隐藏/唤回。
- **联动检查器**（`gui/panels/inspect.py` + `preview/profile.py`，无 Qt）：选中一条边 → 沿法线的强度剖面，标出阈值线、
  目标边、掩模边、印出的边和 EPE；下面一句话说清原因（目标边处强度高于/低于阈值 → 轮廓偏向内/外）和对策（往哪边推）。
  剖面交点与引擎 EPE **逐碎片一致**（测试守着）。未选中时显示全部碎片的 EPE 分布 + 「选最差碎片」；术语变成可点的内联
  按钮，点一下跳到术语表对应行。
- **实验记录**（`gui/history.py` + `gui/panels/history.py`）：每完成一次修正（拖边/微调/自动/重置）记一步，带 EPE
  rms/max；撤销/重做（Ctrl+Z / Ctrl+Shift+Z）、回到任意一步、**把某一步的掩模用虚线叠在画布上做前后对比**、收敛曲线。
  换版图/换案例/换节点时历史自动重置。
- **工艺窗口图 ↔ 画布**：悬停读出剂量/离焦/CD，点击一个扫描点就把画布切到那个离焦（剂量不套用——阈值重新锚定会立刻
  把它覆盖掉，这条写进了注释）。

**验收**：`pytest -q` 110 passed（+12），ruff / mypy 干净；`test_a_new_panel_only_needs_a_registry_entry` 证明新增视图
不需要碰窗口代码。

**还没做的**：工作区存盘（把历史和视图布局存回工程文件）、视图之间的双向联动（点 Bossung 曲线高亮画布上对应的边）。

---

## M6.6 — SRAF 从「内核有个开关」变成「外面能用」（已完成 2026-12-13）

**为什么**：内核一直有规则式辅助图形 + 可打印性检查，但只有 `opc --sraf` 一个布尔开关，条默认落在目标自己那一层、
写完就分不开；GUI 里根本没有「辅助」这个概念，把带条的 GDS 打开会被当成主图形去修正、去量 EPE。

**做成了什么**

- **CLI**：`--sraf-layer L[:D]`（条落到独立层/数据类型；内核只能改数据类型，层号由我们在写盘前重新打标）、
  `--sraf-width`、`--sraf-distance`、`--sraf-max-bars`。没给 `--sraf` 时这些参数会在 stderr 说一句被忽略。
- **报告**：`opc.sraf` 现在写出 `enabled`、实际使用的全部参数（含没改的默认值，如 `pitch 140 / min_space 420 /
  inset 30 / min_edge 120 / min_width 24 / check_print true`）和**每一根条的 bbox / 宽 / 长 / 层**——原来只有个数。
- **GUI**：图层面板从「显示 / 模拟」两列变成「显示 / 目标 / 辅助」三列，目标与辅助**互斥**，且不允许零目标层（辅助
  单独仿真没有意义）。`PreviewEngine.assists` 只进掩模与网格包围盒，不碎片化、不量 EPE；`scan`/`mef` 把条一起成像，
  所以工艺窗口与画布说的是同一件事。画布左下角提示掩模里含几根辅助图形。
- **GUI 就地放条**：图层页签底部「辅助图形（SRAF）」一组（条宽 / 距边 / 每边根数 + 按钮），走 `process/place_assists`
  在后台线程放条，落在「目标层的 datatype + 1」并自动勾成辅助层。放条只换掩模：`PreviewEngine.set_assists` 不动 target，
  所以**碎片位移与实验记录都保留**（之前勾辅助层会重新碎片化、把修正清空，这次一并修掉）。
- **读回辅助层**：`simulate` / `pw` 加 `--assist-layer L[:D]`（可重复）。`cli/common.py::read_layout` 先把辅助层挑出去，
  剩下的才当候选目标（剩一层就不必再给 `--layer`）；同一层既当目标又当辅助直接报错。
- **实测**：dense_lines 加 6 根条（`--sraf-layer 5:2`），EPE rms 5.21 → 1.47 nm，输出文件分层 (1,0)+(5,2)。

**验收**：`pytest -q` 120 passed（+9）；`test_sraf_bars_can_be_moved_to_their_own_layer_and_are_reported_one_by_one`、
`test_assists_join_the_mask_but_not_the_fragments`、`test_assist_bars_are_in_the_mask_but_are_not_the_target`、
`test_a_second_layer_can_be_an_assist_instead_of_a_target` 各守一层语义。

**还没做的**：条的最小间距按 MRC 规则反查（`clearance` 还是常数）、放条时按「印出来就收窄」的反馈调参（现在只用内核
默认的 4 nm/轮、8 轮）、GUI 里手动增删单根条（只能整层重放）。

---

## M7 — 把已知局限从「标注」变成「量化」

**为什么**：README 现在诚实列了四条局限，但都是文字。对外讲物理时，「约 5.6%」这种数字应该由 `selftest`
自己测出来，而不是抄一句注释。

**范围**

1. ~~**SOCS 核截断误差报表**~~ **已完成（2026-12-14）**：`selftest` 新增
   `check_kernel_truncation`，对 4 种光源 × 2 种图形 × 3 档打表（对照 Abbe 直和）。实测 `draft` ≤ 1.6 %、
   `standard` ≤ 0.6 %、`high` ≤ 0.2 %，相干光源为秩一、任何档位误差都是机器精度。
   **顺带纠正了文档**：原来那句「相干照明约 5.6%」量的其实不是档位截断，而是**实空间核支撑**（场不够一个核域），
   两件事已在 README 分开写。
2. ~~**离焦符号**~~ **已完成（2026-12-15）**，但**结论和原计划不同**：6 % attPSM 的透过率 −0.245 是**实数**，
   和所有 0/180° 相位掩模一样 `I(−z) = I(+z; t*) ≡ I(+z)`（实测 1e-15）——**attPSM 定不出符号**。
   改用 90° 相位探针（复数透过率，唯一能打破对称的掩模类型）配独立菲涅耳角谱传播做参考：
   内核 `I(+z)` 与 `exp(−iπλzf²/n)` 传播一致到 2e-4、与反方向差 4e-2 ⇒ 约定 `z > 0` = 沿光传播方向前进 z。
   未和商用工具对拍，README 写清「要对接就整体翻符号」。
3. ~~**边界与周期性的自检**~~ **已完成（2026-12-14；2026-12-17 按短边口径更新）**：`check_margin_adequacy` 用「padded 大场」
   做参考，量周期折叠误差随边距的曲线（该表是 193 nm / NA 1.35 例子，不是所有节点：老节点由 `margin_for` 按版图
   短边把 480 nm 抬高，`tests/test_presets.py` 的 NODES×CASES 测试覆盖）。实测：480 nm 预设边距（短边场 = 1.36 核域）
   **精确（3.5e-15）**；`margin_for` 的下限（短边补到一个核域，272 nm）留 **0.22 %**；边距 0 时 **56 %**。

**验收**：`noviceopc selftest` 输出带数字的表格而不是「通过 / 失败」；README 局限段落按实测结论改写。

**明确的非目标**：矢量成像 / 偏振、EUV 掩模三维、4× 缩倍。这三项要另起内核分支，不塞进 0.2。

---

## M8 — 发布（已完成 2026-12-15）

- ~~`[project.urls]` 补上~~：Homepage / Repository / Issues / Changelog 四个 URL 写进 `pyproject.toml`。
- ~~CHANGELOG、0.2.0 tag~~：新增 `CHANGELOG.md`（0.2.0 与 0.1.0 两段）；版本号升至 `0.2.0`（`pyproject.toml` 与
  `noviceopc.__version__`）；本地 annotated tag `v0.2.0`。
- ~~README 加两张图~~：`docs/images/before-after.png`（T 型结自动修正 2 步前后对比，含标题与图例）、
  `docs/images/process-window.png`（工艺窗口页签整窗截图，含 Bossung / 窗口图 / 检查器）。均为真实界面截图。
  README 同时更新了「七个页签 + 检查器」、图层「目标 / 辅助」、实验记录等与新界面一致的描述。
- ~~CI 矩阵加 macOS~~：`ubuntu-latest / windows-latest / macos-15-intel` × Python 3.10 / 3.13；macOS 不需要 Linux 那套 Qt
  系统库（PySide6 wheel 自带）。**起初用 `macos-latest`（arm64），一次文档提交的 macOS 3.10 任务被 GitHub 以
  「not acquired by Runner of type hosted / arm64 capacity constraints」取消**（同次其余 6 个任务与上一提交的 macOS 两面都通过），
  所以改钉 x86_64 的 `macos-15-intel`（支持到 2027-08）。
- **发布动作**：`main` 与 tag `v0.2.0` 已推送（`cf2f7ec`）。**还没做的是 PyPI 首发**：拿到 token 后
  `python -m build && twine upload dist/*`，再确认 `pip install noviceopc` 后 `noviceopc gui` 能起
  （Windows 上 `noviceopc-gui.exe` 双击）。

---

## 建议的执行顺序

1. ~~**M5 的 `opc` 子命令**~~（2026-12-11 完成）。
2. ~~**M5 的 `simulate`**~~（2026-12-11 完成）。
3. ~~**GUI「导出视图 PNG」**~~（2026-12-11 完成）：`QWidget.grab()`，不引入新依赖。**M5 结项。**
4. ~~**M6 工艺窗口**~~（2026-12-11 完成）。
5. ~~**M6.5 界面：面板注册表 + 联动检查器 + 实验记录**~~（2026-12-13 完成）。
5.5 ~~**M6.6 SRAF 打穿到 CLI / 报告 / GUI**~~（2026-12-13 完成）。
6. ~~**M7 误差报表**~~（2026-12-15 完成）：三张实测表 + 离焦符号锚定。
7. ~~**M8 发布**~~（2026-12-15 完成）：元数据、CHANGELOG、0.2.0、配图、macOS CI。**0.2 结项**，剩下只是推送与 PyPI 上传。

## 0.3 的候选（不排期）

- SRAF 独立页签与多规则表（**已完成 2026-12-18，未发版**）：「辅助图形」页签可同时写多条规则（`type` / `space` /
  `width` / `SRAF width` / `length` / `extension`），支持 bar / corner / dot / line_end 四种类型并全部同时放置；
  多规则引擎在 `process/sraf.py`（内核未改），带避让（辅助间 2 nm）与可印性收缩检查。`width` 按边比较局部目标 CD
  （线端取线宽、合并目标按臂宽）；数字框输入在读取规则前先 `interpretText()`，不按回车直接放置也生效。放置整体替换
  辅助层（无边符合规则即清空），页签另有「清除辅助图形」按钮一键移除全部辅助层。
- 光源形状扩展与瞳孔预览（**已完成 2026-12-18，未发版**）：「参数」页签支持 10 种照明（常规 / 环形 / 偶极 / 四极 /
  十字四极 / 五极 / 多极 / 高斯 / 椭圆 / 自由像素），表单按形状显示参数，实时预览瞳孔面强度分布；自由像素可调灰度
  笔刷与 N×N 网格，支持 `.src` / `.csv` / `.txt` / `.json` 光源图读写；`opc` / `simulate` / `pw` 新增
  `--source KIND[:key=value,...]` 与 `--source-file PATH`。
- OPC 配置与参数开放（**已完成 2026-12-21，未发版**）：`process/opc_config.py` 把整个 `OPCOptions`（`stages` /
  `fragments` / `mrc` / `rule` / `model` / `inverse` / `sraf`）做成 JSON；`opc --config PATH` 读入、`--print-defaults`
  出模板、显式 flag 覆盖同名字段、报告 `opc.options` 回显全量生效值；`model.init_from_rule: true` 被明确拒绝（vendor
  内核声明但无阶段读取）。MRC 循环约束、verify / PV band 仍是后续候选。
- GUI 自动 OPC（**已完成 2026-12-21，未发版**）：工具栏「自动 OPC…」对话框可选 `rule` / `model` / `inverse` 阶段、
  迭代上限、`tol`、MRC 等，可载入 / 保存与 `opc --config` 同格式的 `opc.json`；后台线程调用
  `kernel.opc.engine.correct()`，`OPCOptions.progress` 驱动进度并支持停止。结果能反解为碎片位移时写回 `deltas`
  （`preview/fit.py::recover_deltas`，对称差校验），否则作为固定修正掩模（画布锁定碎片）；`sraf` 阶段写辅助层；
  实验记录快照扩展记录掩模与辅助层，撤销 / 重做 / 对比可还原。
- 停止支持 Python 3.10（**已完成 2026-12-21**）：3.10 的 CI / CLI 反复出问题，最低版本提高到 3.11；ruff / mypy
  目标升到 3.11，CI 矩阵改为 Python 3.11 / 3.13。
- 课程模型 + 无头 runner + `lesson` 子命令 + 面板子集加载（**已完成 2026-12-26，未发版**）：`lessons/` 把课做成数据
  （`Library` → `Lesson` → `Step`，每步带 `panels` / `action` / `check` / `hint`），`checks.py` 校验并求值 check 语法，
  `runner.py` 的 `LessonRun` 无头建引擎、载案例/节点、改阈值、拖最差碎片、跑 EPE 反馈并逐步判定；内置两架书架四门课
  （`aerial_image`、`threshold_cd`、`line_end_opc`、`dense_opc`）。`noviceopc lesson [KEY|--all] [--quality] [--lang]
  [--brief] [--report PATH]` 列课 / 跑课 / 出 JSON 报告，退出码 0 / 2 / 3 与 `opc` 同义。EPE 反馈抽到
  `preview/feedback.py`（GUI 自动修正与 runner 共用一份增益与夹取）。`MainWindow(case, lang, panels)` 与
  `noviceopc gui --panels a,b` 只构建点名的面板，未知键以 `ValueError` / `ap.error` 拒绝。
- 课程卡片墙 + 步骤栏 + 进度持久化（**已完成 2026-12-26，未发版**）：`gui/library.py` 的书架把 `LIBRARY` 画成卡片墙
  （难度 / 分钟 / 步数 / 已完成），点卡片开 `LessonPage`（左 `MainWindow(lesson.case, lang, lesson.all_panels,
  node=lesson.node)`，右 `StepRail`），「自由实验」按钮把完整编辑器原样放回；三者装在一个 `QStackedWidget` 里，
  `← 课程库` 时先 `editor.close()` 停 worker 再销毁页面。`MainWindow.do_step` 现在认全部课程动作
  （`observe` / `show:<panel>` / `case:` / `node:` / `threshold:±V|V` / `drag:worst:N` / `auto[:N]` / `reset` /
  `select:worst`），`drag_worst` 与 `auto_steps` 是新抽出的公共动作，课程与向导共用。步骤栏用 `QTimer` 轮询
  「窗口还忙吗 / 渲染落地了吗」再把 `check` 交给 runner 用的同一个 `evaluate()`（`WindowState` 适配活窗口），
  示范步开步即跑、动手步只给「演示这一步」，超时亮 `hint`，可「检查」或「跳过」——**跳过不算完成**。
  进度写 `~/.noviceopc/progress.json`（`NOVICEOPC_PROGRESS` 可改；文件坏 / 只读都静默降级），记完成与书签。
  `noviceopc gui` 默认进课程库，新增 `--lesson KEY` / `--free`，`--panels` 必须与 `--free` / `--case` 同用。
  **未做**：步骤内嵌图、课内小测、进度导出报告。
- 统一主题：一张 QSS + 同色调色板 + Fusion 基样式（**已完成 2026-12-26，未发版**）：`gui/theme.py` 收拢全部颜色 / 字号 /
  圆角，`theme.apply(app)` 一次装好，控件用 `role` 属性（`primary` / `ghost` / `secondary` / `title` / `ok` / `bad` / …）
  与 objectName（`lessonCard` / `cardWall` / `stepRail` / `pageHeader`）表态，内联 `setStyleSheet` 全部删除。课程页把
  「质量 / 语言」挪进页头、隐藏内嵌菜单栏，工具栏改用短标签，1280 px 下不再溢出。卡片墙按可用宽度在 3 / 2 / 1 列之间重排
  （单卡最窄 300 px），窗口宽度一变就重新排；实验记录的「操作」列存的是键与参数（不是成品句子），切语言时整列重译。
  **未做**：深色主题（token 已经集中，但 QSS 仍是一张浅色表）。
- 工作区存盘：把实验记录、当前选择与视图布局存回工程文件。
- ILT 默认与结果修复（**已完成 2026-12-27，未发版**）：`process/ilt.py` 以 12 nm/20 轮/指数步长衰减/最优迭代/实际印出 EPE 选阈值/连通域清理/剔除会印出的辅助图形驱动 `inverse`，CLI 与 GUI 经 `correct_opc()` 接入；`opc --print-defaults` 与对话框同步新默认；inverse 辅助图形在 GUI 写入辅助层。各模式收敛阈值：model 1.0 nm（返回掩模 max EPE，+4 轮 stall）、inverse 2.0 nm（返回掩模印出 EPE rms，`inverse.tol`，0=关闭；探测+最终验证后才记 `tol`）、rule 单次；日志末条记 `stop`。

- Bossung 曲线 ↔ 画布高亮联动；并排双画布的前后对比。
- SRAF 的条间距按 MRC 规则反查（`clearance` 仍是常数）；单根辅助条的手动增删。
- 4× 缩倍、矢量 / 偏振成像、EUV 掩模三维效应（需要动内核，单独开分支）。
- 与商用工具对拍离焦符号（若对接，需要整体翻转 `defocus_nm`）。
