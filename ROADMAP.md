# 路线图

> 状态：0.1.0 Alpha。当前已有的是「交互式预演 + 教学」这条主线：拖边实时预览、五个案例、六步向导、十个工艺节点、
> 图层页签、GDS 导入与掩模导出，外加无头的 `demo` / `nodes` / `bench` / `selftest` 和 62 个测试（含 ruff、mypy 门禁）。
> 这份路线图只列**下一步做什么**，以及每一项为什么值得做、做完怎么验收。

排序依据三条：能不能立刻扩大用户面 → 能不能让「讲得清的物理」更站得住 → 工程上能不能复用已有内核。
凡是需要重写数值内核的（矢量成像、ILT 实用化）都排到 0.3 之后，不进 0.2。

---

## M5 — 闭环：输入 → 修正 → 输出（0.2.0 的主线）

**为什么**：现在只有 GUI 能真正用起来。README 里写着的 `simulate`、`opc` 两个子命令是空壳，调用返回
"not implemented yet"；想拿它批处理一片版图，只能自己写 Python 调库。对「教学 + 轻量工程验证」这个定位来说，
这是最大的缺口：没法在 CI 里跑、没法给别人一个「给我 GDS，还你修正后的 GDS」的命令。

**范围**

1. 把 GDS 读写从 `gui/mainwindow.py` 提到 `process/layout_io.py`（gdstk 已在依赖里，kernel 也有 `Library` 封装），
   GUI 和 CLI 共用同一套「读进多边形 / 写出库」的代码。
2. `noviceopc simulate`：版图（GDS 或 `--case`）→ 空中像 + 印制轮廓 → 输出
   - `--out-mask mask.gds`（印制轮廓写成版图）
   - `--out-image aerial.png`（可选，走 `plots` 附加依赖）
   - `--report json|csv`（每段碎片 EPE、rms / max、阈值、网格）
3. `noviceopc opc`：`--stages rule|model|inverse` + `--sraf`，复用 `kernel.opc.engine.correct`，
   输出修正后 GDS + before/after EPE + 迭代日志 + MRC 结果；`--progress` 打到 stderr，不污染管道。
4. GUI 加「导出视图…」：当前画布导出 PNG（缩放、轮廓、EPE 标注都在图上），比截屏可靠。

**验收**

- `noviceopc opc in.gds --node node_45 --out fixed.gds` 在无显示环境下跑通，退出码 0 且 EPE rms 下降。
- CI 加一条端到端用例：案例 → 导出 GDS → 再读回来 → `simulate`，三条命令串起来结果一致。
- `simulate` / `opc` 在 `--help` 里能自解释，README 删掉「还在计划里」那句。
- `import noviceopc` 仍然不加载 Qt（现有测试守着）。

**风险**：多图层 GDS 的取舍规则（现在 GUI 取「图形最多的一层」，CLI 要显式 `--layer`，别让默认值猜错）。

---

## M6 — 工艺窗口：让「阈值」和「能不能做」变成看得见的曲线

**为什么**：OPC 的说服力不在单点 EPE，而在「这个修正对剂量和离焦有多稳」。这也是教学向导目前讲不下去的地方——
第 4 步抬高阈值之后，没有人能回答「抬高多少还印得出来」。

**范围**

- 剂量（阈值缩放）× 离焦 的二维扫描，输出 CD 随离焦变化的 Bossung 曲线。
- 由 Bossung 曲线算工艺窗口：CD 允许 ±10% 时，最大离焦范围与曝光量裕度（EL），窗口面积。
- MEEF：目标 CD 摄动 ±5% 时印制 CD 的斜率（孤立线与密集线各一条）。
- GUI 新页签「工艺窗口」（曲线 + 窗口矩形），CLI `noviceopc pw --node ... --cd ...`，两者调同一函数。
- 复用 `Recipe.threshold()` 的缓存键；剂量变化等价于阈值乘系数，不重跑锚定，保证一次扫描在秒级。

**验收**

- 45 nm 孤立线在 `node_45` 上的 Bossung 曲线可复现，写入测试（数值快照，容差 1 nm）。
- `selftest` 增加两条不变量：离焦对称性 `CD(+z) ≈ CD(−z)`（实掩模）、剂量单调性（剂量↑ → CD↑）。
- README 增加「工艺窗口」一节，附一张 `pw` 命令生成的曲线。

**风险**：全 SOCS 能量下的扫描耗时（每点一次成像）。先用 `standard` 档 + 缓存，必要时把扫描放到后台线程，不要卡 UI。

---

## M7 — 把已知局限从「标注」变成「量化」

**为什么**：README 现在诚实列了四条局限，但都是文字。对外讲物理时，「约 5.6%」这种数字应该由 `selftest`
自己测出来，而不是抄一句注释。

**范围**

1. **SOCS 核截断误差报表**：对每种光源形状，用满能量解做基准，量化 draft / standard / high 三档的强度误差上界，
   打印成表。现有那句「相干照明约 5.6%」由此得到可复现的来源。
2. **离焦符号**：引入 6% attPSM（衰减 + 180°）作为可选掩模类型，`I(+z) ≠ I(−z)` 才对实掩模之外的掩模成立，
   用 attPSM 的 ±z 差异定出符号；定不出来就把 `TODO-VERIFY` 从内核注释升级成 README 里的一句话结论。
3. **边界与周期性的自检**：用小版图 + 大 margin 与周期边界的差异，量化 `margin` 不足时的折叠误差，
   反向验证节点预设里的 margin 取值是否够。

**验收**：`noviceopc selftest` 输出带数字的表格而不是「通过 / 失败」；README 局限段落按实测结论改写。

**明确的非目标**：矢量成像 / 偏振、EUV 掩模三维、4× 缩倍。这三项要另起内核分支，不塞进 0.2。

---

## M8 — 发布

- `[project.urls]` 补上（现在故意留空，等有 remote；remote 已经有了）、CHANGELOG、0.2.0 tag。
- PyPI 首发：`pip install noviceopc` 之后 `noviceopc gui` 能起（Windows 上 `noviceopc-gui.exe` 双击）。
- README 加两张图（拖动前后的对比、工艺窗口曲线）——没有图的仿真器很难被点开。
- CI 矩阵加 macOS（Qt 依赖与 Linux 不同，先在本地验证再进矩阵）。

---

## 建议的执行顺序

1. **M5 的 `opc` 子命令**（半天到一天）：纯复用 `correct`，收益最大、风险最低，直接让 README 少一句「未实现」。
2. **M5 的 `simulate` + `layout_io` 抽取**：顺手把 GUI 里的 GDS 代码挪到 process 层，两边共用。
3. **M6 工艺窗口**：新功能里教学价值最高的一个。
4. **M7 误差报表**：成本低（只写测试与报告），但把「可信」这件事落到实处。
5. **M8**：等功能面稳定再发 0.2.0，不要为发布赶工。
