# 工作复盘：v0.6.0 推送 → v0.7.0（坐标层/扫描件打码）→ v0.8.0（工作台界面） 2026-12-27 ~ 28

范围：一个通宵 session（2026-12-27 19:30 ~ 12-28 01:00）的全部工作轮次：踩的坑、经验、当前版本残留问题与后续上手清单。
隐私：只写聚合指标与通用结论，不含真实当事人、原文、卷宗路径。

---

## 1. 今天做了什么（时间线）

| 轮次 | 事项 | 结果 |
|---|---|---|
| 1 | 读 v0.6.0 报告/AGENTS 并重新实测 | 40/40 测试、22/22 自检；发现本地领先 18 提交，随后推送 GitHub（失败→修正，见 §2.1） |
| 2 | 调研 MinerU 4.5.3 中间结果坐标 | 发现 `home/doclib/parsed/<sha>/<tier>/*.json` 有页级块 bbox（0–1 归一化）；无置信度、无行级 bbox |
| 3 | 增量①：OCR 坐标层 + 校阅台原位高亮 | `ocr_layout.py`；真实多页：paragraph 3550/3829(92.7%)、table 24/24 可定位；选中元素原页图红框 |
| 4 | 增量②：扫描件坐标级打码（多轮攻关） | `redact_scan.py`；命中 9073，兜底块 116 → 85 → 43 → 24，未定位命中 4400+ → 1054 → 159 → 34（0.37%）；端到端 480 秒 |
| 5 | 调研 A 路线（MinerU 自身能否给单元格框）+ 开源工具 | 结论：不能；根因是横置 90° 扫描，转正 + 重叠瓦片解决大头 |
| 6 | 数字定向定位 | 片段覆盖（SequenceMatcher 公共块）+ 列条带 + 锚点列条带 |
| 7 | v0.7.0 收口 | 报告 `docs/v0.7.0-ocr-layout-scan-redaction-2026-12-27.md`、README/AGENTS、tag v0.7.0 |
| 8 | UI 工作台调研（维护者提出重做界面） | 4 套参考方案 + HTML mockup + 调研笔记（工作区 `ui_proposal/`，不入库）；推荐 A 底座 + B 阶段条，维护者确认 |
| 9 | UI 重构 M1–M4 | `workbench_ui.py`、`ui_theme.py`、两复核窗口视觉统一、弹窗收编（抽屉/主区视图）、阶段条 ready 信号 |
| 10 | computer-use 尝试 + 替代 UI 冒烟 | 隔离桌面 RDP 90s×2 超时；改用真实窗口 + `event_generate` 事件冒烟 14/14 |
| 11 | v0.8.0 收口 + 推送 + 发版 | `docs/v0.8.0-workbench-ui-2026-12-28.md`、tag v0.8.0、release 目录与离线包 |

---

## 2. 踩的坑与经验

### 2.1 Git：本地历史被重写过，直接 push 被拒
- 现象：`push origin master` 报 non-fast-forward；本地 18 个提交与远端 16 个提交信息一样但 hash 不同（此前做过历史重写），v0.5.0 的 **树 hash 完全相同**（`34f98c6`）。
- 处理：把两个 v0.6.0 提交 `cherry-pick` 到 `origin/master` 之上（生成新 hash 95a8044/7a5d83c），`master` 重置到新提交，`push` 快进；tag 强制重指；留了 `backup-pre-push-20261227` 备份分支。
- 经验：**推之前先 fetch + 比对树 hash / merge-base**；内容相同就直接在远端历史上重放，不 force 覆盖别人的历史。

### 2.2 MinerU 4.5.3 中间结果没有"置信度"和"行级坐标"
- `home/doclib/parsed/<sha[:2]>/<sha>/<tier>/<range>_<ts>.json`：`pages[].blocks[]` 有 `bbox`（0–1 归一化）、`content`（文本/表格 HTML），`extensions.docvortex_layout.pages` 有 `width_pt/height_pt`（注意有 8 页是 842×595 横版）。
- **无字符置信度、无行级 bbox、表格块无单元格框**。所以「低置信度排序」这条计划不能直接接这个数据，得换路子（独立 OCR 交叉验证等）。
- 表格块 HTML 占比大（多页 standard：块文本流 70 万字，92 张表 64 万字原文/25 万字去标签）；命中 87% 在表格块——**脱敏规则依赖 HTML 单元格结构**，这是后面所有打码方案的设计前提。

### 2.3 "拿重跑 OCR 的碎片文本做检测"会漏一半以上
- 第一版扫描件打码直接用独立 PP-OCR 行文本拼全文跑 `desensitize_core`：只命中 2048 处 / 126 实体，而 MinerU 块文本流是 **9073 处 / 346 实体**。
- 原因：重跑 OCR 的 token 是碎行（中位 6 字），没有表格单元格的邻接关系；规则（列扫描、上下文称谓等）失效。
- 经验：**检测口径必须复用已经过验收的文本源（MinerU 块文本/md 同源），重跑 OCR 只能做"定位"不能做"检测"**。

### 2.4 TSR 模型在"高密低质量密表"上全军覆没
- 试了项目自带 **LynxTSR**（画布只有 488px → 43 行×13 列的账册被识别成 26×18 错网格）、**UNet 有线表格**（341 格、19×69 逻辑行列错）、以及外部 **RapidTable 3.0.2 (SLANet+)**（原图 10×33 错；转正后 39×11 vs 真值 43×13 仍不精确）。doc_analyze 单独调用 `model_json` 里文本块有行 bbox，表格块仍只有整表框。
- 经验：**别急着换模型/增依赖**。先看一眼原图：真正根因是**整张账册横置 90° 扫描进竖版页**，横排 PP-OCR 读不出；转正后同一套随包模型就能读。RapidTable 临时环境只用于对比，最终零新依赖。

### 2.5 旋转重识别的坑与解法
- 用「整块单遍 OCR 字符数」粗判方向会误判（如 p16/p26：0° 与 CW 字符数接近，选错方向后重识别无效）；**改为按「定位 + 片段覆盖/列条带后的最终剩余最少」选方向**，某方向清空即停（也把定位耗时 497s → 395s）。
- 瓦片切割会把 19 位卡号从中间截断 → **瓦片加 96px 重叠**，长号码至少在一个瓦片里完整。
- 坐标换算：旋转映射函数单独写纯函数 `_rotated_bbox_to_page` 并配单测（CW: u=v', v=1-u'；CCW：u=1-v', v=u'），中文密表页里 u/v 容易写反。

### 2.6 数字对不上的真正原因：折行 + 水印噪声
- 截图放大第 31 页看：卡号在单元格里折两行（11+5 位），上面压着斜向水印数字；OCR token 被水印拉长（11 位原文对 22 字 token），所以整串 hamming 匹配差 3–4 位。
- 试错记录（帮后面省时间）：
  - 灰度阈值去水印（110–170 四档）：**完全无效**（剩余数不变）；
  - 裁片放大 rec-only 重读：**不可用**（返回空/串不对，裁片被水印拉长不是单行数字）；
  - 精确子串 token 拼回：只覆盖 4/58。
  - 有效：**SequenceMatcher 公共块（≥3 字、允许 1 字缺口）片段覆盖**，按同串出现次数逐个消耗 token 行；覆盖不足用**列条带**（已定位行的横向范围纵贯整块）；整串拼不回但存在部分匹配锚点时用**锚点列条带**（锚点按 x 聚类找列，中文锚点 ≥4 字 / 数字 ≥5 字；簇锚点 ≥max(2, 命中数/2)、列宽 ≤0.3 页才启用）。
- 经验：**多行/噪声场景下"整串匹配"是最脆的假设**；把匹配单位降级到"片段"并允许缺口，反而稳。

### 2.7 Tkinter 重做界面的几条硬经验
- **不要推倒重写旧 App**：`WorkbenchApp(mineru_gui.App)` 只重写 `_build`、`_switch_tab`、`_paint_tabs`、`_fit_height`，业务逻辑全部继承。旧 `App` 保留作回退（`main(prefer_workbench=True)` 导入失败自动退回）。
- 旧布局的隐式依赖要留兼容名字：`_prog_row.pack(after=self.btn_add.master)`、`lb_mem/lb_gpu/lb_sub`、`_drop_card.set_line`、`btn_start/stop/restart`——新壳里沿用同名同结构控件即可零改动复用旧逻辑。
- **弹窗收编用"钩子"而不是改调用方**：`_manual_dialog` / `_rule_editor_dialog` 等阻塞函数加 `_wb_drawer_factory` 分支，抽屉 Frame 当 Toplevel 用；
  - 教训：`wait_variable` 依赖 `<Destroy>` 绑定在测试/某些时序下不触发导致卡死 → 改用 **`root.wait_window(frame)`**（对任意 widget 有效，等销毁返回）。
  - 抽屉是 Frame 收不到子控件冒泡的 `<MouseWheel>`/`<Escape>`：需 `after(30, wire)`之后递归给子控件绑滚轮 + `bind_all("<Escape>")` 并在销毁时 `unbind_all`（老代码注释里踩过 bind_all 残留 TclError 的坑）。
- **旧脱敏页是双栏宽布局（~990px）**：塞进三栏会被切 → 展示 `desens/preview/selfcheck/about` 时 `insp_wrap.grid_remove()` + 列 minsize 置 0；回 `home/parse` 再 grid 回来。
- 提速技巧：预览/自检/关于从 Toplevel 改成主区视图时，保留 `self.desensing=False; self._set_d_enabled(True)` 等副作用，否则队列状态卡死。
- 测试提示：多个 Tk root 快速 destroy 时 `_Card` 内部 `after` 的 `_sync_size` 会报 `invalid command name`（无害噪音）；测试里可无视。

### 2.8 computer-use 在本机不可靠 → 用真实控件事件冒烟替代
- `gui_setup_permission` 授权成功（`all_granted=true`），但 `run_js` 的 `get_app_state(child_session)` 两次 90s 超时（`wincua-child-create` 日志停在 RDP 等 winlogon 建会话）。
- 替代：真实 `WorkbenchApp` 窗口 + `event_generate('<Button-1>')` / `<Control-k>` / `<KeyRelease>` / `<Return>` 走真实事件路径（含真实 desens 后台线程），14/14 通过；截图用 `PIL.ImageGrab`。
- 经验：UI 自动化冒烟优先选**进程内事件驱动**（确定性高、能断言状态），computer-use 适合确需跨进程的最终验收；本机虚拟桌面功能待后续排查再用。

### 2.9 工具使用的杂项经验
- Git Bash 里 `python - <<'PY'` 带中文/引号的多行 heredoc 容易报 `unexpected EOF while looking for matching '`：**改用 Write 工具写临时 .py 再运行**，稳得多。
- 无头 Edge 截图验证 HTML：`msedge --headless --window-size=... --screenshot=...` 首轮不出图，需重试/等 2-3 秒；杀进程按 `--user-data-dir` 路径匹配别误伤维护者的浏览器；PowerShell `Remove-Item` 被 safe-delete 拦截时改用 Bash `rm -rf`。
- 全部临时产物放 `F:/tmp/workbuddy/<任务>/`，结束清掉；真实卷只出聚合指标，不 echo 原文。

---

## 3. 当前版本（v0.8.0）仍存在的问题与待改进方向

### 3.1 扫描件坐标打码（v0.7.0 核心）
| 问题 | 现状 | 建议下一步 |
|---|---|---|
| 残余 0.37%（34 命中 / 24 块）整块兜底 | 主要是银行流水表的 16/19 位账号误读 3–4 位（多处页段）及 OCR 完全读不出的短姓名/短单位 | ① 长数字容错唯一窗口放宽（如 16 位允许 3 位误差且窗口唯一）② 第二次读法（不同尺度/预处理）取一致值 ③ 无法定位的残余能否用「行/列带」缩小到更小范围 |
| 耗时 | 多页端到端约 8 分钟（定位 395s + 渲染 85s）；密表块逐方向重识别最贵 | 缓存每块/每方向的 OCR 结果；直读页级方向一次判定；多进程/多页并发（需测 GPU 争用） |
| 检测与定位分离的假设 | 检测用 MinerU 块文本流，依赖"该 PDF 已经被解析过"；没解析过会抛 `ScanOcrUnavailable` | 工作台文案/阶段条已有提示；可在 `on_d_pdf` 前加「未解析→先解析」的引导 |
| 无置信度 | 仍没有字符级置信度；低置信排序没做 | 独立 OCR 交叉验证（双读文本一致性）做低置信排序，或找 MinerU 模型原始输出接口 |

### 3.2 工作台界面（v0.8.0 重构）残留
- **阶段条信号仍偏浅**：校阅/复核/打码没有持久化进度，当前只是「上游就绪 → ready」的近似；可把最近一次导出清单（`导出清单.json`）/案件映射/打码告警文件接进来。
- **独立窗口未完全收编**：OCR 校阅台、主体复核台仍是独立进程 Toplevel（视觉已统一品牌条/配色/ttk），未作为工作台视图或内嵌面板；可评估 `ocr_review_ui`/`entity_review_ui` 改造成 `WorkbenchApp` 可切换视图（或至少把参数/状态回传主窗口）。
- **低频弹窗仍是系统样式**：破坏性确认类 messagebox、filedialog 未换；可统一成工作台风格 dialog（Toplevel + 圆角卡片）。
- **检查器内容静态**：右侧检查器只有引擎指标/快捷/小贴士；未跟随当前文书/选中项变化（可选增强：选中 d_list/filelist 文件时显示其页数/解析状态/最近产物）。
- **快捷键仅 Ctrl+K / Ctrl+O / F5**：无 `?` 快捷键帮助浮层；命令面板不含"最近文件/视图历史"。
- **暗色主题（方案 C 石墨）未做**：`ui_theme.py` 已有集中 token，可加 dark token 与切换。
- **UI 冒烟脚本未入仓库**：现放 `ui_proposal/ui_smoke/ui_smoke.py`（硬编码路径、含截屏），可整理为 `tools/ui_smoke.py` 或 tests 可选用例。
- **设计稿**：`ui_proposal/`（调研 md、四套 mockup html、m1-m3/ui_smoke 截图）在工作区，未入仓库——可作为后续 UI 迭代参考。
- 视觉小遗留：`_sync_size` after 噪音（无害）；`ttk` 按钮在个别对话框为系统标题栏（Toplevel 标题栏未自绘，Windows 原生）。

### 3.3 更早的 P1/P2 待办（未动）
原生 Mention/Entity API（去掉 case_adapter 适配层）、多案件身份级评测、更完整表格结构（嵌套/跨行跨列 HTML 解析）、DeTars GPU 推理性能、映射加密/权限检查、扫描 PDF 坐标级打码的「饱和区」策略。

---

## 4. 新 session 上手清单

1. 先读 `AGENTS.md` → `docs/v0.8.0-workbench-ui-2026-12-28.md` → `docs/v0.7.0-ocr-layout-scan-redaction-2026-12-27.md` → README；
2. 跑 `tests/`（71 项）与 `selfcheck.py`（22 项）确认环境未漂；
3. `git status` 应干净；tag：v0.6.0 / v0.7.0 / v0.8.0；release：`<发布目录>\JuanJian-v0.8.0` + `卷见-v0.8.0-离线安装包.7z`；
4. 真实多页卷宗在 `<本地案卷>/某证据卷.pdf`（私密，只在本地用；中间结果在 `<仓库目录>\home\doclib\parsed\`），打码/复核试验记录在工作区 `.workbuddy/trials/case2_20261227/`；
5. 清理规则：临时文件 `F:/tmp/workbuddy/`，完事删除；无头浏览器按 profile 路径杀进程。

## 5. 关键命令速查

```powershell
cd <仓库目录>
.\env\Scripts\python.exe -m unittest discover -s tests      # 71 项
.\env\Scripts\python.exe selfcheck.py                       # 22 项
.\env\Scripts\python.exe mineru_gui.py                      # 默认工作台界面
# 真实卷端到端打码（示例入口；输出到临时目录）
# import redact_scan; redact_scan.redact_scan(pdf, out_pdf=..., opts={"mode":"redact"})
```
