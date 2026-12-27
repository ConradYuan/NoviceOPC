# 更新日志

本项目的所有重要变更都记录在这里，格式参照 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。0.x 阶段的次版本号更新可能包含不兼容改动。

## [Unreleased]

### 修复

- **各模式收敛阈值与提前停止**：`model` 沿用 `model.tol`（默认 1.0 nm 最大 EPE，另有 4 轮 rms 不改善即停的 stall 与
  `max_iter`），只有返回掩模的最大 EPE 严格小于它才记 `tol`；新增 `process/ilt.py::IltOptions(InverseOptions)` 的
  `inverse.tol`（默认 2.0 nm **返回掩模印出 EPE rms**），至少跑过 `min(iterations, max(4, iterations // 4))` 轮后每隔 4 轮
  用单阈值候选快速探测，探测达标才做完整 5 阈值选优与清理，并在最终掩模 rms 严格小于阈值时提前停止，否则跑满
  `iterations`（`tol=0` 关闭）；`rule` 单次修正无迭代。日志末条记录 `stop` 原因（`tol` / `stall` / `max_iter` /
  `cancelled` / `other`）；GUI 对话框新增「收敛阈值（逆向印出 EPE rms）」并写清判定口径，`opc.json` 的 `inverse` 节新增
  `tol`（缺省 2.0）。实测 90 nm 孤立线默认在第 13/20 轮停止（`tol`），返回 EPE rms 5.61 → 1.84 nm（< 2.0，约 25 s）；
  `dense_lines` 返回 rms 3.46 nm 未达 2.0，跑满 20 轮记 `max_iter`。

- **自动 OPC 的逆向（ILT）默认与结果修复**：旧默认（vendor `InverseOptions`）为 pixel 8 nm、60 轮、步长 0.5 rad 不衰减、
  `min_feature` 40 nm、`simplify` 4 nm，并且在全部轮廓的并集上做开闭运算——90 nm 孤立线跑完会把末端辅助块与主图形焊成一个
  160×1072 nm 的偏斜大块，二值掩模 EPE 比连续迭代差一截。新增 `process/ilt.py`（不改 vendor 内核）：ILT 预设改为
  **12 nm 网格 / 20 轮 / 初始步长 0.25 指数衰减 / 最小特征 12 nm / 简化 2 nm**；记录每轮连续 EPE 并取最优迭代；在 0.38–0.50
  阈值候选里按**实际印出 EPE** 选最优二值掩模；按连通域逐个开运算、主图形与辅助图形分开清理，丢弃过小/会印出的辅助图形，
  并复检 `sraf` 条。`inverse` 阶段在 `opc` 与 GUI 都经 `process.correct_opc()` 走新驱动（`rule` / `model` 仍走内核）。
  GUI 对话框新增「逆向网格像素 / 初始步长 / 最小特征尺寸」与说明；自动 OPC 的 `inverse` 结果即使未勾选 `sraf` 阶段也会
  把 ILT 辅助图形写入辅助层（并替换旧辅助层），保证画布上的掩模就是量 EPE 的那一个。`opc --print-defaults` 与 `opc.json`
  的 `inverse` 缺省值同步改为 ILT 预设；显式写了旧值的旧配置仍按旧值运行，需新默认请重新生成模板。跑满 20 轮时 90 nm 孤立线
  EPE rms 5.61 → 1.35 nm、max 13.94 → 3.32 nm（约 22 s），主图形 101×1009 nm + 4 个非印制辅助图形。

### 新增

- **GUI 统一主题（`gui/theme.py`）**：一份浅色 QSS + 同色 `QPalette` + 10 pt CJK 字体候选表，`theme.apply(app)` 在启动时
  一次装好，基样式改用 Fusion（原生 Windows 样式忽略大部分 `padding` / `border-radius`）。颜色、字号、圆角都是一个
  模块里的 token（底 `#f4f6f8`、面白、主色 `#2563eb`、边 `#e3e6eb`、成功 / 危险 / 警示各一），改一处全窗口跟着变。
  `theme.set_role(widget, "primary")` 设 `role` 属性后 `unpolish/polish`，控件不再各自 `setStyleSheet`；`""` 表示退回
  无色（步骤栏判定在「通过 / 未通过 / 无话可说」之间切换就靠这一条）。样式表覆盖菜单、工具栏、页签（选中态是
  2 px 主色下划线）、dock 标题、按钮三态（`primary` / `ghost` / `danger`，含 disabled）、输入框聚焦蓝边、滚动条、
  进度条、滑杆、状态栏，以及 `lessonCard` / `cardWall` / `stepRail` / `pageHeader` 四个结构化 objectName。

- **GUI 进入课程库：卡片墙 + 步骤栏 + 进度**：`noviceopc gui` 现在先打开 `LibraryWindow` 的书架（`gui/library.py`）——
  每张卡片一门课，标难度 / 分钟 / 步数 / 已完成，点开即进 `LessonPage`（`gui/lessonview.py`：左 `MainWindow` 只建这门课
  声明的面板，右 `StepRail` 步骤栏），`自由实验` 按钮把完整编辑器原样放回（`FreePage`），三者装在一个 `QStackedWidget`
  里，`← 课程库` 回去时先 `editor.close()` 停掉 worker 线程。
- **`StepRail`：一步步跟着走**：示范步（`observe` / `show:` / `case:` / `node:`）开步即跑，动手步（`threshold:` /
  `drag:` / `auto:`）等学习者动手，只提供「演示这一步」；检查不重写——`WindowState` 把活窗口适配成 runner 用的同一个
  `State` 协议，`evaluate()` 还是那一份实现（`threshold:raised` 以开步那一刻为锚，`case:` / `node:` 之后重取基线）。
  `QTimer`（80 ms）轮询「窗口还忙吗 / 渲染落地了吗」，超时（25 s）亮 `hint`；可「检查」（学习者可能已手动做完）或
  「跳过」——**跳过只让这一步不再拦人，不打课程的勾**。
- **课程进度持久化**：`lessons/progress.py`（无 Qt）把「哪些课已完成」与「哪门课停在第几步」写进
  `~/.noviceopc/progress.json`（`NOVICEOPC_PROGRESS` 可改路径），原子写、文件缺失 / 坏 JSON / 只读主目录一律静默降级；
  再开这门课从书签那一步接着走，最后一课完成时清掉书签。
- **`noviceopc gui` 的新参数**：`--lesson KEY` 直接进某门课、`--free` 回到原来的单窗口自由实验模式；`--panels` 必须与
  `--free` / `--case` 同用（否则 `ap.error` 退 2），`--lesson` 与 `--free` / `--case` 互斥。未知课程 key 退 2。
- **`MainWindow` 接住全部课程动作**：`do_step(kind)` 分派 `observe` / `params` / `show:<panel>` / `case:<key>` /
  `node:<key>` / `threshold:±V|V` / `drag:<worst|V>:NM` / `auto[:N]` / `reset` / `select:worst`；新增公共动作
  `show_panel()`、`threshold()`、`base_threshold()`、`nudge_threshold()`、`drag_worst()`、`auto_steps()`，课程与向导共用。
  `MainWindow(..., node=KEY)` 可以在 `_on_prepared` 里直接把工艺节点钉上；`PreviewCanvas.rendering` 让步骤栏知道
  「还有一次渲染没落地」。
- **学习库：课程即数据 + 无头跑课 + `lesson` 子命令**：新增 `src/noviceopc/lessons/`（无 Qt）。`model.py` 定义
  `Library` / `Lesson` / `Step`——一门课声明它用哪个案例与工艺节点、几分钟、需要哪些面板，每一步声明 `action`
  （要做什么）与 `check`（怎样算完成），正文与提示都是中英双语数据；`checks.py` 解析并在导入时校验 check 语法
  （`always`、`case:KEY`、`node:KEY`、`threshold:raised|lowered|>=V`、`moved[>=V]`、`epe.rms<=V`、`epe.max>=V`、
  `epe.better`、`epe.saturated`），求值返回带说明的 `Verdict`；`runner.py` 的 `LessonRun` 用真实引擎无头走课
  （锚定阈值、渲染、载案例、换节点、改阈值、把最差碎片沿 EPE 方向推 N nm、跑 EPE 反馈），逐步记录
  `StepResult`（`ok` / `detail` / `numbers`）。`catalog.py` 内置两架书架四门课（`aerial_image`、`threshold_cd`、
  `line_end_opc`、`dense_opc`）。`noviceopc lesson` 列出书架 / 跑一门课 / `--all`、`--quality`、`--lang`、`--brief`、
  `--report PATH`（JSON：`version` / `quality` / `passed` / 每步 action、check、numbers），退出码 0 全过、2 输入有误、
  3 跑完但有检查没过（与 `opc` 的「跑完了但不是成功」同义）。
- **GUI 只加载这一步要用的面板**：`MainWindow(case_key, lang, panels)` 与 `noviceopc gui --panels params,inspector`
  只构建点名的面板，其余页签与 dock 不创建（不是隐藏）；`panel_keys()` 按 `PANELS` 注册顺序返回、未知键抛
  `ValueError`（CLI 里转成 `ap.error`），`panel(key)` 取面板、缺失时抛 `AttributeError` 并列出已有面板。九处类型化属性
  改为经 `panel()` 取，所有联动加了「这个面板加载了吗」的守卫（参数同步、重算后的窗口/图层刷新、选中 → 检查器、
  记录列表、`do_step` 的 `params` / `threshold:` 分支、术语跳转、打开 GDS 切图层）。`gui/panels/__init__.py` 新增
  `DEFAULT_PANELS`（注册顺序即页签顺序）。
- **EPE 反馈抽成一份实现**：新增 `preview/feedback.py`（`GAIN = 0.6`、`MAX_BIAS = 80.0`、`feedback_step()`），GUI 的
  「自动修正一步」与课程 runner 都调它；`gui/canvas.py` 的 `MAX_BIAS` 改为从 `preview` 导入。
- **GUI 自动 OPC**：工具栏新增「自动 OPC…」对话框（`gui/opc_dialog.py`），可选 `rule` / `model` / `inverse` 阶段、
  是否带 `sraf` 阶段、模型迭代上限、`tol`、逆向迭代数与 MRC（最小线宽/间距、最大位移、掩模网格），并可「载入
  opc.json… / 保存配置…」（与 `opc --config` 同一 `process/opc_config` 格式）。对话框用后台线程调
  `kernel.opc.engine.correct()`，`OPCOptions.progress` 经 Qt 信号刷新进度条与「第 n 轮 rms/max」，停止按钮在下一轮
  迭代生效。结果作为实验记录的一步：可反解为碎片位移的（model、纯 bias 的 rule）写回 `deltas`，其余（serif /
  hammerhead / inverse 轮廓）存为 `PreviewEngine.fixed_mask` 固定修正掩模（`preview/fit.py::recover_deltas` 反解并用
  对称差校验，画布锁定碎片拖动并显示提示）；`sraf` 阶段结果写入辅助层。实验记录 `Snapshot` 增加 `mask` 与 `assists`
  状态，撤销 / 重做 / 对比能一并还原固定掩模和辅助层；手动放 / 清辅助层时同步刷新当前步的辅助层快照。
- **`opc --config` 全量参数配置**：`noviceopc.process.opc_config`（无 Qt）把整个 `OPCOptions` 做成 JSON 配方——顶层
  `version`（1）、`stages` 与 `fragments`、`mrc`、`rule`、`model`、`inverse`、`sraf` 六节，字段名与内核 dataclass 一致；
  缺省沿用默认值，未知键/类型错误/越界值报出具体字段并以退出码 2 拒绝；`model.init_from_rule: true` 明确拒绝（内核声明
  但无阶段读取）。`opc --print-defaults` 输出默认配方当模板；`opc --config PATH` 读入后由显式 flag（`--stage`、`--bias`、
  `--max-iter`、`--sraf*`、`--sraf-layer`）覆盖同名字段；报告新增 `opc.options`（实际生效全部参数）、`opc.sraf.settings`
  补 `layer_datatype`/`pitch`/`clearance` 等全部字段、`input.config` 记录路径；`opc.sraf.enabled` 改看 `stages` 是否含
  `sraf`（配置开启即可，无需再传 `--sraf`）。
- **光源调节开放与可视化**：「参数」页签支持 10 种照明——常规（圆形）、环形、偶极（x/y）、四极（45°）、
  十字四极（0/90°）、五极（四极 + 中心极）、多极（N 极，任意旋转，可加中心极）、高斯、椭圆 / 椭圆环、自由像素；
  表单按 `process.source.KIND_FIELDS` 只显示当前形状读取的参数（σ、σ_in/σ_out、扇区张角、旋转角、极数、中心极半径、
  轴比），并实时画出瞳孔面（σ 单位）上的光源强度分布（虚线圆 = 瞳孔边界 σ = 1）。自由像素可在预览上用左键点亮、
  右键擦除，预览实时更新；成像内核重算做了防抖——停止绘制约 0.5 秒后才重算一次，连续涂画或快速连点合并为一次。
  扩展光源是 vendor `Source` 的子类，内核源码未改；`node_matching` 等值判断按形状
  签名比较，编辑后仍认得出节点预设。
- **SRAF 独立页签：多规则同时生效**：从「图层」页签移到独立的「辅助图形（SRAF）」页签，改成一张可增删的规则表
  （`process.sraf.SrafRule`），每条规则字段为 `type`（bar / corner / dot / line_end）、`space`（距主图形）、
  `width`（目标宽度上限，0=不限）、`SRAF width`、`length`、`extension`（外伸）。所有规则同时放置并合并：
  `space` 同时作为候选到目标的净距、辅助之间保留 2 nm 间距；全部结果一起做可印性收缩检查（4 nm/轮，低于 24 nm 丢弃）。
  多规则引擎 `place_rules` 在 `process/sraf.py`（内核未改），旧的 `place_assists` 长条接口保留；面板发
  `placeAssistsRequested(rules)`，窗口在后台线程放置、落层、回滚与提示。
- **自由像素可调 + 光源文件读写**：像素网格 `N×N` 可在 3–129 之间调整（双线性重采样、瞳孔圆外清零），左键按
  「笔刷强度（0–1）」写入可调灰度、右键擦除；「导入光源… / 导出光源…」与 `noviceopc.process.source_io` 的
  `read_source_map` / `write_source_map` 支持 `.src`（默认，`#` 元数据 + 纯文本矩阵，可直接 `np.loadtxt`）、
  `.csv`、`.txt`、`.json`，导入兼容 `N N` 维数表头、带坐标边框的 CSV、`bottom_first` 方向与 >1 归一化，
  导出的解析光源按 41×41 采样为像素图。`opc` / `simulate` / `pw` 新增 `--source-file PATH`（与 `--source` 互斥）。
- **`--source SPEC` 命令行覆盖**：`opc` / `simulate` / `pw` 支持 `--source KIND[:key=value,...]`（例如
  `quasar:sigma_in=0.6,sigma_out=0.9,opening=30,rotate=45`、`multipole:poles=6`、`gaussian:sigma=0.2`），
  非法形状、越界值与形状不读取的参数以退出码 2 拒绝；报告里的 `process.source` 写扩展形状描述。

### 改动

- **写进度文件时不再重建隐藏的书架**：`save_progress()` 原来顺手 `wall.refresh()`，一节课 4–5 步就重建 4–5 轮（每轮约
  30 个控件），而书架根本看不见；回到书架时 `show_wall()` 本来就会重建，所以删掉那一次。
- **进度文件不再把 `true` 当步数**：JSON 的 `true` 在 Python 里是 `int` 1，`Progress.from_dict` 会把它读成「停在第 1
  步」。排除 `bool` 后按未知值跳过。
- **界面观感统一到一张样式表**：十几处内联 `setStyleSheet` 全部删掉——卡片墙的 `CARD_QSS`、步骤栏的 `OK_COLOR` /
  `BAD_COLOR`、五个面板里的零散 `lbl_*.setStyleSheet(...)`——改成 objectName（`lessonCard` / `cardWall` / `stepRail` /
  `pageHeader`）与 `theme.set_role(...)`。字号 9 pt → 10 pt，卡片最小高度 150 → 132 px（内容本来只要 132，多出来的是
  一条空带），`QLabel` 的「已走完 / 未开始」从小字加符号变成软底药丸，步骤栏的步骤表按行数自适应高度（4–6 步不再
  被截掉半行，也不会因为取整长出一条 1 px 滚动条）。
- **质量 / 语言挪到页面头部**：课程页的左半是画布与面板、右边是步骤栏，工具栏只剩半个窗口——12 个文字按钮 + 两个
  下拉框在 1280 px 下必然溢出，而 Qt 把溢出的控件收进 `»` 菜单，恰好就是「质量」「语言」。现在
  `MainWindow.move_settings_to(header)` 把这一对下拉框交给页面头部（`LessonPage` / `FreePage` 共用），工具栏上的
  「打开 GDS / 保存掩模为 GDS / 导出视图为 PNG」显示短标签（`iconText`：打开 / 保存 / 导出），完整说法留在菜单与
  tooltip 里；工具栏从 1216 px 收窄到 755 px，880 px 宽也放得下。
- **课程页不再叠三条横栏**：`LessonPage` 隐藏了内嵌窗口的菜单栏（`文件 / 编辑 / 视图 / 帮助` 里的动作在工具栏与
  快捷键上都还在），页头 + 工具栏两层就够；`自由实验` 保留菜单，那里是完整编辑器。
- **步骤栏的排版**：正文从「垂直居中撑满」改为顶端对齐，步骤正文 / 判定 / 「演示这一步」「检查」按钮成为一组，
  空白留在导航按钮之上，「上一步 / 下一步」像页脚一样贴在底部。
- **语言下拉框显示「中文 / English」**：以前显示的是内部代码 `zh` / `en`（新增 `i18n.LANGUAGE_LABELS`，`itemData`
  仍是代码，CLI 与进度文件不受影响）。
- **向导的「打开参数页」按钮不再拉满整栏**：按钮贴着文字宽度，右侧留白。
- **许可改为 MIT + No Capture License（MITNC-1.1）**：直接采用上游现成的 [`the-shop/mitnc`](https://github.com/the-shop/mitnc)
  v1.1 原文（只按作者说明替换版权行），不再自己写条款。对普通使用者与 MIT 相同（含商业使用、再分发、销售），被排除的只有
  「一边用公开作品训练通用模型、一边封掉公开研究或把前沿模型只给圈内人」的那类机构及其代理（含爬虫与训练/评测流水线，
  改掉行为后 30 天恢复授权）；保留全部文本与数据挖掘权（EU 2019/790 Art. 4(3)）。因为按行为设限，它是 source-available
  而非 OSI 开源，`pyproject.toml` 的 `license` 相应改为 `LicenseRef-MITNC-1.1`，README / `THIRD_PARTY_LICENSES.md`
  写清它与第三方组件的边界：内置的 LithoMask 内核（`src/noviceopc/kernel/`）仍是原作者的纯 MIT。
- **GUI 的第一屏从自由实验变成课程库**：`noviceopc gui` 不再直接开那扇八页签的窗口，而是先给书架。原来的单窗口一行参数
  未变，前面加 `--free` 即可（`--case` / `--panels` 也隐含 `--free`）；`run.py gui` 同理透传。
- **`MainWindow.do_step` 从「向导专用」变成「课程动作的唯一入口」**：`observe` / `params` / `show:<panel>` / `case:` /
  `node:` / `threshold:±V|V` / `drag:<worst|V>:NM` / `auto[:N]` / `reset` / `select:worst`，向导与步骤栏共用一份。
- **自动修正改用共享的 EPE 反馈**：`MainWindow.auto_step()` 改调 `preview.feedback_step()`（行为不变：0.6 × EPE、
  夹在 ±80 nm），删掉 `mainwindow.py` 里重复的 `AUTO_GAIN` 常量，增益只在一处维护。
- **停止支持 Python 3.10**：3.10 上的 CI / CLI 问题不再处理。`requires-python` 升为 `>=3.11`、移除 3.10 classifier，
  ruff 与 mypy 目标版本升到 3.11，CI 矩阵为 **Python 3.11 / 3.13** × Ubuntu / Windows；macOS 任务因托管 runner 长期排队无法跑完，已从 CI 移除（本地仍支持 macOS）。README 重写为简洁的功能与用法说明。

### 修复

- **check 语法允许把运算符挂在不需要数的名字上**：`always>=3`、`case<=1` 以前能通过 `split()`，`evaluate()` 接着把运算符
  悄悄丢掉、按 `always` 求值——于是一个「永远不会失败」的步骤会自己打勾，而「导入时就报错」的承诺也没兑现。现在只有
  `threshold` / `moved` / `epe.rms` / `epe.max` 接受 `<` `<=` `>` `>=`，其余在 `split()` 里就抛 `ValueError`；
  `epe.rms<=1.2.3` 这种「匹配正则但不是数」的也在 `split()` 阶段报错，不再拖到求值。
- **`auto:N` 多渲染一帧（`LessonRun._auto`）**：先把没改动的引擎重渲一次再算第一步修正，`auto:2` 因此渲染 3 次（每次
  30–60 ms）。改成「用上一动作留下的帧算修正，再渲染」，`auto:2` 正好 2 次，逐步的数字不变。
- **`threshold:0.31` 在 GUI 里被当成「+0.31」**：`do_step("threshold:V")` 原来只走 `nudge_threshold(delta)`，绝对值和
  runner 的语义不一致。新增 `apply_threshold(arg)`：`+0.03` 是移动、`0.31` 是设定，与无头 runner 同一份语法；表单留
  三位小数的读数、引擎留精确值（与 `reanchor` 同一种分工）。改阈值不动掩模，因此不记实验记录。
- **课程钉住的工艺节点在换案例后丢失**：runner 每次都按 `lesson.node` 重建，GUI 只在第一次 `_on_prepared` 里用掉一次
  `_pending_node`，之后 `case:` 换案例就回到案例自带的配方。现在保留 `_lesson_node`，每次案例落地后重新应用，两条
  路径对同一个字符串给出同一个结果。
- **跳到最后一课再通过就打勾**：步骤栏允许直接点任意一步，而 `Progress.mark(step=总步数)` 会记成完成——与「跳过不打勾」
  自相矛盾。现在只有每一步都通过才打勾（`StepRail.all_passed`），否则只记书签（`min(step, total - 1)`）；「这门课
  走完了」也只在真走完时出现。
- **语言开关只到一个控件**：在书架换语言，已打开课程页的工具栏 / 面板仍是中文（`set_language_now()` 没走到
  `page.editor.retranslate()`）；在课程页换语言，书架那个下拉框又停在旧值。现在语言切换只有一处
  （`LibraryWindow.set_language_now`），两个下拉框用 `blockSignals` 同步，页面的 `retranslate()` 负责自己的编辑器。
- **下拉框没有箭头**：主题里 `QComboBox::down-arrow { width: 0; height: 0; }` 把 Fusion 画的箭头压成 0×0，「标准」
  「中文」看起来像纯文本框。删掉这条规则（`drop-down` 的 20 px 与 `padding-right` 保留）。
- **课程页里状态栏提示被切断**：阅读器只占半个窗口时，`左键拖动边缘 · …（Shift 5 nm）` 比给它的宽度长，`QLabel` 会在
  窗口边缘切在半个字上。新增 `gui/widgets.py::ElidedLabel`：按可用宽度画成「…」结尾，完整句子留在 tooltip，宽度
  下限 160 px。（尺寸策略用 `Ignored` 时状态栏会直接给它 0；`minimumSizeHint` 也不能读已经省略过的文本，否则一旦被
  压成空就再也长不回来。）
- **步骤栏的两个动作按钮拉满整栏**：「演示这一步」「检查」各占一整行、右侧一条整空白，最该点的按钮反而像进度条。
  改为一排靠左，与「向导」页的「打开参数页」同一种做法。
- **「完成：narrative step」**：`always` 这类叙述步的说明是检查器里的英文内部用语，中文界面下整句读不通。步骤的
  check 是 `always` 时只显示「完成」/「Done」（新增 `rail.pass_plain`）。
- **状态栏的帧时间不跟着语言走**：`帧 30 ms` 只在渲染落地那一下写，切到英文后不等新的一帧就一直停在中文（同一行
  的网格、EPE 已经换了）。状态栏的全部读数现在都由 `_update_status()` 从「引擎 + 画布上这一帧」重新写，`_on_frame`
  只调它，切语言时也就一并刷新。
- **英文界面下工具栏溢出成「»」**：课程页把编辑器挤到 1100 px 左右时，`Reset corrections` / `Auto-correct one step` /
  `Fit to window` 把「自动 OPC」推进了溢出菜单。工具栏改用短名（新增 `action.reset_short` / `action.auto_short` /
  `action.fit_short`：重置 / 自动一步 / 适应，英文 Reset / Auto step / Fit），全称留在 tooltip 与菜单里——沿用文件三项
  早就有的 `setIconText` 做法。
- **英文界面下 dock 标题一直是「面板」**：`retranslate()` 只翻菜单、页签与面板内容，标题是 `_build_dock()` 在建窗口
  那一刻用当时的语言钉死的。现在每个 dock 的标题都由 `retranslate()` 设置（side 用 `dock.side`，其余用面板标题），
  `_build_dock()` 不再自己设。
- **「实验记录」四个按钮在英文下被裁掉尾字**：`Compare with this step` 一行放不下，末尾切在「›mpare with this ste」。
  四个按钮改成 2×2 网格（撤销 / 重做一行，回到这一步 / 对比一行），两列不再互相挤。
- **实验记录的「操作」列不随语言切换**：`Snapshot.label` 存的是建快照那一刻的成品句子，于是英文界面里第一行永远
  写着「线端」。改成 `StepLabel`——i18n 键 + 参数（`hist.drag` 的 `i`、`hist.opc` 的 `stage`），或按语言各写一份的
  文本（案例标题属于书架，不属于翻译表）；`HistoryPanel.retranslate()` 用 `label.render()` 重画整列。切语言后
  「深色」那类历史行也跟着换，不再靠重建历史。
- **窗口一窄卡片就被挤**：卡片墙原来固定「最多三列」，1100 px 以下每张卡片只剩一百多像素宽，摘要折成一列字。
  现在列数由可用宽度算（`CARD_MIN_WIDTH = 300`，最多三列，不超过卡片数），`resizeEvent` 与重建各跑一次 `_place()`；
  1280 px 三列、约 990 px 两列、再窄一列，腾空的列连 stretch 一起收回（否则空白列会继续占三分之一宽度）。
- **检查器里的术语链接是纯蓝 + 洋红**：富文本锚点读的是 `QPalette` 的 `Link` / `LinkVisited`，不是 QSS，而主题只设了
  `Highlight`——于是「EPE? · 阈值? · 碎片?」用的是调色板默认的 `#0000ff`，点过一次变成 `#ff00ff`，在 10 pt 下和主色
  按钮摆在一起既晃眼又发虚。`theme.palette()` 现在补上 `Link = #2563eb`、`LinkVisited = #1746a2`（与主色同族），
  禁用态链接走灰。
- **`✔` / `⤼` 在微软雅黑下是豆腐块**：「已走完」前的对勾与步骤栏里「已跳过」的箭头这两个字形雅黑没有
  （`QFontMetrics.inFont` 也靠不住，对 `✔` 报了 True，实际渲染成 `□`）。卡片的完成状态改为无符号药丸，步骤栏改用
  `●`（已通过）/ `○`（待做）/ `–`（已跳过）——这三个字形雅黑确实有。
- **规则不匹配时旧 SRAF 还留在版图上**：放置是「替换辅助层」语义，但新规则一个都不匹配（例如 `width` 小于所有边的目标
  CD）时原来只提示「没有位置」并保留上一次的辅助图形。现在空结果会清空该辅助层并只对目标重新成像、保留碎片位移与实验
  记录（网格超限仍回滚）。
- **SRAF 清除按钮**：「辅助图形」页签新增「清除辅助图形」，一键移除全部辅助层并重新成像（只动掩模，目标碎片位移与
  实验记录保留）；没有辅助层时在状态栏说明。
- **SRAF 规则表里输入的数值没有生效**：`length` 等数字框关闭了键盘跟踪，输入后不按回车直接点「放置辅助图形」时
  `value()` 还是旧值（点击按钮不触发失焦），放置用的是旧参数。`SrafPanel.rules()` 与切换类型时先
  `interpretText()` 提交编辑框里的文本，输入完直接点放置即可生效。
- **SRAF `width` 改为按边判断目标 CD**：此前用整块多边形的包围盒短边；现在逐边测量局部目标 CD（沿边法向的弦长，
  并受相邻边约束），只有该边 CD ≤ `width` 才在这一边放 SRAF；线端（短边）因此取线宽而不是线长，合并 / T 形目标
  按所在臂宽判断，而不是整块包围盒。
- **`opc` 对「什么都没印出来」给出 verdict**：修正后若每个目标边的 EPE 都饱和在搜索窗上，不再当作成功——模拟最终
  掩模的印制轮廓并在报告 `opc` 中写 `prints: false`（或 `epe_saturated: true`），摘要给 verdict，stderr 警告并以
  **退出码 3** 结束（掩模与报告仍写出供检查）。`node_500 + isolated_line` 现在明确报「nothing prints」，不再打印
  `model, 5 iteration(s), EPE 150 → 150` 后静默退出。
- **`simulate` 报告的 `margin_nm` 改为实际仿真的 `engine.pm.margin`**（与同报告里的 `grid` / `pixel_nm` 自洽）；
  `opc` 报告的 `margin_nm` 也已经是实际 `model.margin`（原来的固定 `recipe.margin = 480 nm` 与网格矛盾）。
- **`opc` / `demo` 的仿真场改用与 `simulate` / `pw` / GUI 相同的边距规则**：新增 `Recipe.process_model(extent)` 与
  `Recipe.model_for(layout)` 统一入口（`opc` / `demo` / `simulate` / `pw` / 预览 / GUI 都用它），`layout_extent` 改为整体
  包围盒的短边，保证周期场两轴都 ≥ 一个核域。此前 `process_model()` 固定用节点 `margin` 480 nm：`node_500 + isolated_line`
  的 `opc` 网格只有 22×41（1056×1968 nm，远小于 9966 nm 核域）、5 轮 EPE 全程饱和 ±150 nm 仍输出掩模；修复后为
  208×227、与 `simulate` 同一张场，报告 `margin_nm` 写实际边距 4938 nm。
- **离焦不再改变锚定阈值**：`Recipe.threshold()` 改为在名义焦面锚定（缓存键去掉 `defocus_nm`），`scan()`、`pw` 与画布在任意离焦共用同一个 CTR 阈值。原来在工艺窗口点击非零离焦的点会触发 600 ms 后的重锚定，把阈值从 0.3837 改成 0.5197：同一点 Bossung 有读数（99.2 nm）而画布已经桥连不可测。只改离焦也不再排程重锚定；手动重锚定后引擎保留精确阈值而不是显示用的三位小数。

- **画布上的读数在亮场上读不出来**：选中碎片的「偏移 / EPE」标注、对比基准与辅助图形提示原来直接用彩色字画在空中像上，
  明场（背景接近白色）时几乎不可读，贴着画布边缘还会被裁掉。现在统一画在半透明深色圆角底上并夹在画布内
  （`PreviewCanvas._label_box` / `_paint_label`）。
- **英文界面下质量下拉框被截断**：`QComboBox` 默认按首次显示的条目定宽，工具栏与「工艺窗口」页的质量框按 `draft` 定宽，
  翻译后 `Standard` 被截成 `Stanc`。两处改为按最宽条目自适应（`AdjustToContents`）。
- **「工艺窗口」页扫描前留着一块空框**：指标表（最大 172 px）在没有扫描结果时也显示，占掉一屏却没有任何信息。
  现在只在有结果时出现，并随语言切换刷新。
- **「参数」页表单被拉满整栏**：数值框宽约 700 px，数值离标签很远，瞳孔面预览悬在一大片空白里。表单改为最大 520 px、
  靠左上对齐，窄窗口下仍按可用宽度收缩。
- **检查器剖面图上的说明被曲线盖住**：「阴影 = 印出来的线条」与阈值标注原来先于场曲线绘制，曲线经过时会画在文字上。
  现在标注改在曲线之后绘制并带底色。
- **「向导」页的正文框空了一大半**：每步只有三句话，却用占满页签的文本框显示。改为按内容换行的标签，按钮紧跟正文，
  其余留白。
- **SRAF 规则表的数值被截断**：列宽原先是写死的 54–92 px，小于 10 pt 下数值框所需的 71–104 px，`150.0`、`SRAF width`、
  `line_end` 都显示不全。现在 `_fit_columns()` 按表头文字与各单元格控件的 `sizeHint()` 计算列宽，并在增删行、切换语言时重算。
- **「工艺窗口」指标有滚动条**：八项指标改为两列四行，并把指标框的额外内边距压掉（`QTextBrowser#winMetrics`），
  焦深、曝光裕度、窗口面积和最佳焦面不再被滚动条遮住。
- **README 截图与说明更新**：重新截取当前浅色界面（课程库、课程页、T 型结修正前后、工艺窗口、SRAF 规则表、自由像素光源、
  自动 OPC 对话框），README 的截图一节补充对应说明。

## [0.2.0] - 2026-12-15

0.2 的主线是把 NoviceOPC 从「只能开界面拖一拖」补成**输入 → 修正 → 验证 → 输出**的完整闭环，
并把界面从六个互不说话的页签改成围绕「因果链」的联动工作台。物理模型本身没有变，变的是围绕它的一切。

### 新增

**命令行**

- `noviceopc opc`：对 GDS/OASIS 版图（或 `--case` 教学案例）做 OPC，写出修正后的掩模与 JSON 报告。
  支持 `--stage rule|model|inverse`、`--bias SPACE:NM`（可重复）、`--max-iter`、`--report`；
  输入规则与 GUI 一致（多层必须显式 `--layer L[:D]`，版图文件必须显式 `--node`）。
- `noviceopc simulate`：把版图按指定工艺节点成像，输出印制轮廓 GDS 与 JSON 报告（阈值、网格、EPE 的
  rms / max / mean、印出面积）。`--target` 可以把 EPE 量在另一份版图上（检查修正后掩模）；`--quality draft|standard|high`。
- `noviceopc pw`：剂量 × 离焦扫描，报告 Bossung 逐点 CD、工艺窗口（DOF / EL / 窗口面积 / 最佳焦面）、MEEF，
  输出表格与 JSON；`--probe`、`--dose`、`--defocus`、`--tol`、`--quality`、`--no-mef`。
- **SRAF（辅助图形）**：`opc --sraf` 先按规则放辅助条（平行于自由空间足够的边），再让主阶段在「掩模 + 条」上修正，
  放好后与主掩模一起做可打印性检查。新增 `--sraf-layer L[:D]`（条落到独立层/数据类型，不再和主图形混在一起）、
  `--sraf-width`、`--sraf-distance`、`--sraf-max-bars`。报告的 `opc.sraf` 写出实际使用的全部参数（含未改的默认值）
  和**每一根条的 bbox / 宽 / 长 / 层**，可用于复盘 MRC。`simulate` 与 `pw` 新增 `--assist-layer L[:D]`（可重复），
  辅助层进掩模、参与成像，但不当作目标（不影响 EPE 与 drawn CD）。
- 报告格式新增：`opc.sraf.{enabled,settings,placed,bars}`，`simulate` / `pw` 的 `input.{assists,assist_layers}`。

**图形界面**

- **工艺窗口页签**：扫描剂量 × 离焦，上半幅画 Bossung 曲线（每色一个剂量，淡蓝带是 CD 容差），
  下半幅直接画工艺窗口（每个焦面上 CD 合格的剂量区间，绿色阴影）；悬停读出剂量/离焦/CD，点击曲线上的点把画布切到那个离焦。
  扫描在后台线程跑，不卡界面。
- **联动检查器**（画布下方停靠区）：点画布上的一条边，画出沿该边法线的强度剖面——阈值线、目标边、掩模边、印出的边
  以及它们之间的 EPE，并用一句话给出原因与对策；未选中时显示全部碎片的 EPE 分布与「选最差碎片」。
  术语是可以点的内联链接，跳到术语表对应行。剖面交点与引擎 EPE 逐碎片一致。
- **实验记录页签**：每次完成修正（拖边、微调、自动修正、重置）记一步，撤销/重做（`Ctrl+Z` / `Ctrl+Shift+Z`）、
  回到任意一步、把某一步的掩模用虚线叠在画布上做前后对比、EPE 收敛曲线。
- **面板注册表**：`PanelSpec` + `PANELS` 声明面板的标题、工厂、停靠区和接线；主窗口只遍历注册表建面板，
  新增一个视图只需注册一条，不再改主窗口的硬编码元组。
- **图层页签的「目标 / 辅助」两列**：目标层是要印出来的图形（被碎片化、可拖边、量 EPE），辅助层是 SRAF
  （只进掩模改变空中像，不碎片化、不量 EPE），同一层只能二选一，且不允许零目标层。
  新增「辅助图形（SRAF）」一组：可就地按规则放条（条宽 / 距边 / 每边根数），落在目标层的 `datatype + 1` 并自动勾成辅助层，
  已有碎片位移与实验记录不受影响。
- **结果层开关**：目标图形 / 修正后掩模 / 印制轮廓可以分别显示或隐藏；开关只影响视图，不改计算结果。
- 工具栏「导出视图为 PNG…」：把画布此刻的画面存成图片，不引入绘图依赖。
- 界面语言中英切换覆盖全部新增文案。

**物理自检（`noviceopc selftest`）**

- **质量档位截断误差表**：4 种光源形状 × 2 种图形 × 3 档位，对照 Abbe 直和给出相对强度误差。实测
  `draft` ≤ 1.6 %、`standard` ≤ 0.6 %、`high` ≤ 0.2 %；相干光源秩一，任何档位都不丢东西。
- **边距充分性表**：用 padded 大场做参考量周期折叠误差随边距的变化（193 nm / NA 1.35 例子）。480 nm 预设边距（短边场 1.36 个核域）精确到
  3.5e-15；`margin_for` 下限（短边补到一个核域）留 0.22 %；边距为 0 时 56 %。
- **离焦符号检查**：证明 6 % attPSM 与所有 0/180° 相位掩模（实数透过率）严格满足 `I(+z) ≡ I(−z)`（到 1e-15），
  用 90° 相位探针（复数透过率）配独立菲涅耳角谱传播锚定符号：`z > 0` = 像面沿光的传播方向再前进 z。

### 改动

- 「拼图式」的六个固定页签改为注册表驱动，新增「实验记录」页签与画布下方的检查器停靠区；「视图」菜单里每个停靠区都能隐藏/唤回。
- 图层面板由「显示 / 模拟」两列改为「显示 / 目标 / 辅助」三列。
- 工艺窗口面板修改了窗口阴影与容差带的含义说明：上面是 CD 的允许范围，下面是让 CD 留在范围内的剂量范围。
- `selftest` 的输出新增多行表格形式（一行结果下缩进打印数据表）。
- README 补两张配图（修正前后对比、工艺窗口）、SRAF 用法与量化后的「已知局限」；本文件开始记录变更。

### 修复

- 主窗口较矮时画布下方的检查器停靠区会消失：面板不再声明过大的最小尺寸，窗口改为在约 700 px 处卡住而不是牺牲面板。
- 检查器左栏文字被布局压扁、溢出遮挡图表：改为单个可滚动的文本视图，图表补 y 轴与标签底色、避免标注互相重叠。
- 放置辅助条时若仿真网格超出预算，现在会把多边形列表与图层分类完整回滚，状态栏如实说明未放置（原来内存与引擎不一致且报成功）。
- 勾选辅助层不再重新碎片化并清空已做的修正（改走只替换辅助条的轻量路径）。
- 实验记录裁剪到上限时，对比基准的绝对索引会随之前移（基准步骤本身被丢弃时清除对比），不再漂移到别的步骤。
- 强度剖面半宽原来固定 ±90 nm，小于引擎 ±150 nm 的 EPE 搜索窗；现在跟随引擎窗口展宽，饱和值给出明确说明。
- 工艺窗口图表的裁剪、无效点过滤与查找边界；拖拽边缘极端位置时的剖面与 EPE 一致性。
- 类型检查在 numpy 2.2 的 stub 下报出的两处形状推断错误（CI 曾失败）。

### 测试与构建

- 测试从 62 条增加到 **147 条**：覆盖 `opc` / `simulate` / `pw` 的命令行行为与报告、SRAF 的层语义与报告几何、
  GUI 面板注册表、联动检查器、实验记录（含裁剪漂移）、Bossung 与画布联动、工艺窗口辅助层、
  以及 `selftest` 三张表的回归断言。
- CI 矩阵扩展为 **Ubuntu / Windows / macOS** × Python 3.10 / 3.13；macOS 跑在 `macos-15-intel`（x86_64）镜像上
  （`macos-latest` 是 arm64，托管容量紧张时任务会拿不到 runner），Qt 用 PySide6 wheel 自带的。
- 包元数据补上 `[project.urls]`（Homepage / Repository / Issues / Changelog），版本号升至 0.2.0。

## [0.1.0] - 2026-12-08

首个 Alpha：交互式拖边预览与教学主线。

- 标量 Abbe 部分相干成像（SOCS 核分解、三档质量），恒定阈值光刻胶，拖边预览（ROI 增量光栅化）。
- PySide6 界面：拖动碎片、缩放/平移、画矩形、自动修正一步、六步教学向导、五个教学案例、
  十个工艺节点预设、图层页签（显示 / 仿真）、GDS 导入与掩模导出、中英切换。
- 无头命令：`demo`、`nodes`、`bench`、`selftest`，以及免安装启动器 `run.py`。
- 测试 62 条（含 ruff 与 mypy 门禁）。
