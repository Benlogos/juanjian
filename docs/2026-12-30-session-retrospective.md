# 2026-12-30 工作复盘与接手说明

- 范围：2026-12-30 全天（00:27 ~ 11:30）的 bug 修复、代码自查、UI 重做选型与原型、真实卷宗测试反馈迭代。
- 隐私：本文只记工程过程、文件与聚合结果，不含任何真实卷宗、当事人姓名、案号或本机敏感路径。
- 仓库：`<仓库目录>`（master）；workspace：`<工作区目录>`。
- **当前状态一句话**：`657ffcc`（今日第一批修复 + 自查）之后，**19 个文件的第二批修复已收口提交为 `e915546`**（见 §2.3、§5）；版本号仍 `v0.10.0`，未打包、未 push；UI 重做已选定 B 方案（PySide6），原型与计划在 `ui_prototypes/`，尚未开始实现。
- **收口验证（提交 `e915546` 时）**：`static_checks` 88 通过 / 0 问题；今日相关 7 个测试套 131 项中 130 通过，唯一失败 `test_fsutil_locks.test_second_acquire_in_same_session_is_rejected` 系本机运行中的卷见实例占用单实例 mutex（非回归）；全量回归需关闭卷见后补跑。

---

## 1. 当前基线（开工前/收尾时）

| 项 | 值 |
|---|---|
| 分支 / HEAD | `master` / `657ffcc fix(ui): 修复关窗托盘、弹窗置顶、启动闪窗、关于页黑带及自查问题` |
| 版本号 | `v0.10.0`（`version.py`，未改） |
| 工作区 | 19 个 modified 文件（全部为今日后续修复，未提交；详见 §5） |
| 今日已提交 | `657ffcc`（8 files：`mineru_gui.py`、`ui_theme.py`、`workbench_ui.py` + 5 个测试文件） |
| workspace 新增文档 | `ui_prototypes/prototype-b-desktop.html`、`prototype-c-dashboard.html`、`B方案界面重构计划.md` |
| 早期基线门禁（commit 后） | tests 417 OK、static_checks 88/0、ui_smoke 19/19、selfcheck 44/44、release_check 通过 |
| 收尾关键回归（未提交改动后） | 130 tests OK（quickfind/entity review/OCR/workbench/fsutil 关键套件）、static_checks 88/0 |
| 全量回归注意 | 当前有用户运行中的卷见实例占用单实例 mutex，全量测试会仅 `SingleInstanceTests` 失败，`ui_smoke` 的“真实 home 未被写入”也可能因运行中实例写 home 而失败；**关闭卷见后再跑全量** |

---

## 2. 今天做了什么

### 2.1 第一批：窗口体验修复 + 自查（已提交 `657ffcc`）

**用户反馈的 4 个问题**（都已修）：

1. **关不掉 / 最小化失效 / 运行一会儿卡死**
   - 根因：`ui_theme.TitledToplevel`（`overrideredirect` 自绘标题栏弹窗）在 Windows 下不会自动置顶，实际被压在父窗后面；但调用方 `grab_set()` 仍生效，主窗所有点击被隐形模态拦截。
   - 修复：`TitledToplevel` 在 `<Map>` 和 `grab_set()` 前 `lift()`；所有自绘弹窗/浮层受益。
   - 关闭行为改为：默认点 X **隐藏到系统托盘**（引擎/解析继续）；菜单/命令面板可设 **「直接退出程序」**（持久化 `home/gui.json` 的 `close_action`）；解析/脱敏/工具窗/DeTars 运行中退出先确认（托盘隐藏状态确认框也已验证可见）。
   - 旧三选一 `ask_close_mode()` 不再走关闭路径（函数保留给兼容/测试）。
2. **启动时闪几个小窗口**
   - 根因：根窗口在布局/尺寸完成前被 `update_idletasks()` 显示。
   - 修复：`main()` 先 `root.withdraw()`，布局/几何完成后 `-alpha 0.0` → `deiconify` → `update()` 画出首帧 → `-alpha 1.0`；录屏确认只有一次完整窗口。
3. **「关于卷见」滚动后整条黑色色块**
   - 根因：Tk `Text` 标签 `spacing1/spacing3` 滚动重绘缺陷。
   - 修复：去掉关于页 Text/标签的 spacing，改显式空行排版；滚轮上下验证无黑带。
4. **自查补充修复**
   - 菜单「外观主题 / 关闭窗口时」局部 `StringVar` 被回收导致单选勾选丢失 → 挂到菜单对象 `_var`。
   - 命令面板重开后旧搜索线程结果串新面板 → 每次打开用独立 `queue.Queue()`。
   - 运行自检子进程缺 `CREATE_NO_WINDOW` 导致 pythonw 下闪黑框 → 补 `creationflags` + 隐藏 `STARTUPINFO`（新旧两处）。
   - 单实例提示补“可能隐藏在托盘，双击托盘图标打开”。
   - 测试稳定性：`QuickFindUiBase.tearDown` 释放引用并在主线程 `gc.collect()`，消除后台线程回收旧 Tk 变量导致的 `Variable.__del__ RuntimeError` / `Tcl_AsyncDelete` 崩测试进程。
   - 同步更新/新增测试：关闭协议、弹窗置顶、关于页无 spacing、菜单变量存活、搜索队列隔离、自检子进程隐藏标志等。`657ffcc` 提交时 **417 tests OK、异常噪音 0**。

### 2.2 UI 重做：原型、选型与计划（未改主程序代码）

- 产出两套可交互 HTML 高保真原型（工作区 `ui_prototypes/`）：
  - `prototype-b-desktop.html`：**克制桌面版（PySide6 路线）**，高密度、原生窗口感、右侧检查器、浅/深双主题；
  - `prototype-c-dashboard.html`：现代 Dashboard 版（WebView2 路线，仅作对比）。
  - 两者均含：今日书案 / 文档解析 / 信息脱敏视图切换、`Ctrl+K` 命令面板、明暗主题、合成演示数据。
- 结论：**选定 B 方案 PySide6/Qt Widgets**，定位“不显得 low”，不做花哨前端。
- 计划文档：`ui_prototypes/B方案界面重构计划.md`（新 session 可直接用）：
  - 设计规范/token、组件清单、目标分层（Qt-free controller + `ui_qt/`）；
  - Phase 0 依赖验证 → Phase 1 无头 controller 抽取（旧 Tk 壳调同一层、测试全绿）→ Phase 2 Qt 主题/组件 → Phase 3 三视图 → Phase 4 其余视图/弹层 → Phase 5 工具窗分批迁移 → Phase 6 切默认/退役 Tk；
  - 迁移期**不在同一进程混用 Tk 与 Qt**；三个独立工具窗先保留 Tk 子进程；
  - 命名策略（§4.5）：`mineru_gui.py` 不做一次性机械改名，随 phase 6 自然退役；仓库目录 `<仓库目录>` 不改名。
- 字体版权核查：UI 只用系统字体 `Microsoft YaHei UI`（主界面）+ `Consolas`（日志/等宽）；仓库/home/发布目录无字体文件分发；调用系统字体不构成侵权，**不改字体**。图标后续计划矢量重做。

### 2.3 第二批：真实测试反馈修复（**未提交**，19 files）

按用户真实测试顺序汇总：

1. **解析日志档位显示英文**：`core.tier_label()` → 日志统一中文「基础（快）/ 精细（慢）」（`mineru_core.parse_file` 与 `App.on_parse` 两处）。
2. **右侧抽屉交互**：头部「Esc 关闭」改成真按钮「关闭（Esc）」；保留 Esc / 保存 / 取消；新增点击抽屉外部关闭（利用局部 grab 把外部点击重定向到 frame 的越界坐标，不误触底层按钮）。输出目录、隐私、规则编辑等所有抽屉统一生效。
3. **OCR 校阅台表格**：
   - 不再把首行猜成表头：所有表格统一「列1/列2…」列标题，**首行也作为可编辑数据行**（提讯提押证这类表单行可直接修改）。
   - 伪表格降级：`ocr_reader.is_pseudo_table()` 仅当「有效列 ≤1」或「没有任何一行同时有 2 个以上非空单元格」时判为带框文书/单列文本；`_build_pseudo_table` 按正文段落显示，导出时 `table_flat_text` 整块压平成纯文本（不留 `<table>/<td>`），保留原 cell id 与旧校阅记录兼容。
   - 格式/系统信息只读提示：`classify_meta()` 识别 `![Image block](...)`、`seal`、模型图像说明/拒识英文；界面显示只读提示卡，不进 `editors`、待校阅、质量线索、随机抽查、接受页和统计计数；旧决定忽略；导出原样保留。
   - 偶发 `PermissionError WinError 5`（`OCR校阅记录.json` 临时文件替换被占用）：`fsutil.replace_with_retry()` 对 PermissionError / WinError 5/32/33 / EACCES/EBUSY 做 8 次退避重试（约 1s），`atomic_write_text` 及 `secure_store` 全部敏感写入受益；OCR 导出、视图状态、书签也改用带重试原子写。
4. **主体复核台：前缀误识别**：
   - 新增「裁剪前缀 / 只留主体…」按钮 + 右键菜单：弹窗分别给 A/B 填「保留写法」（自动建议 + 可改），可勾选同时合并为同一主体（主写法用 A 的保留写法）。
   - 持久化 `CaseRegistry.data["subject_trims"]`（`kind/raw/keep/removed_prefix/removed_suffix`）；`CaseEngine.render()` 在 extract hook 前把 raw/alias 映射为保留段，**只替换真正主体，前缀原样保留**（合并/自定义/导出/预览都生效）。
   - 候选详情显示已裁剪规则、操作记录记录裁剪；保留写法必须是原写法的连续片段（≥2 字）；填回原写法可取消裁剪。
5. **速查（QuickFind）**：
   - 对比窗改用 `tk.PanedWindow` 可拖分隔条，默认 **左 45% / 右 55%（原页稍大）**；比例 0.28–0.72，持久化 `quickfind_state.json` 的 `compare_split`。
   - 主窗/对比窗原页加载前在画布中央显示「正在载入原页，请稍候…」（主窗同时显示状态栏 + watch 光标）；**踩坑修复**：不能在加载期临时改原页下方 caption 文字（高度变化→Canvas Configure→`_redraw_page`→再改 caption 形成死循环）；现在 caption 固定 `height=2` 且加载期不改它，并补了映射窗口回归测试。
   - `CompareWindow` 关闭/随主窗关闭时取消 `_split_job/_resize_job`，`set_split_ratio()` 先 cancel 旧任务，消除 Tcl `invalid command name` 噪音。
   - 修复左侧结果行「偶尔点不中」：`_build_result_item` 之前只给蓝底命中词标签绑 `<Button-1>`，旁边普通片段 Label 没绑；现所有 `snippet_labels` 一起绑定，整行任意文字可点。
6. **脱敏页文案与隐私清理**：
   - 两条重名规则改为「执业证号（带标注）」「执业证号（水印）」；
   - 删除「一张表管两件事…」整段与「法院/检察院/仲裁委/市监局/知产局等默认保留，勾上才脱敏」小字；
   - 模型耗时预估改为「耗时因设备与文稿长度而异，可挂着跑，随时能终止」；
   - 裁剪前缀弹窗/按钮示例改用「某某入住」「某时到达」等笼统说法；
   - **隐私清理**：把误带入本轮测试/临时脚本的真实姓名、地名、文档哈希全部替换为合成数据（`tests/test_entity_review.py`、`tests/test_ocr_review.py` 等），并复查仓库/工作区无残留。

---

## 3. 关键文件与状态（未提交改动）

```
case_adapter.py               # CaseEngine 前缀裁剪映射（_subject_trims / _apply_subject_trims）
desensitize_core.py           # 两个执业证号规则名区分
entity_resolution.py          # CaseRegistry.subject_trims 读写
entity_review_ui.py           # 裁剪前缀按钮/弹窗/详情/操作记录 + 通用示例文案
fsutil.py                     # replace_with_retry + atomic_write_text 重试
mineru_core.py                # tier_label + parse_file 日志中文档位
mineru_gui.py                 # on_parse 档位中文、脱敏页去重名/删提示/简化预估
ocr_reader.py                 # is_pseudo_table/table_flat_text/classify_meta/导出与统计
ocr_review_ui.py              # 去固定表头、伪表格正文视图、元信息只读提示、绘图/重试写入
quickfind_ui.py               # 对比窗分栏比例、加载提示、caption 死循环修复、整行点击
review_controller.py          # subject_trim/set_subject_trims/guess_subject_keep
workbench_ui.py               # 抽屉关闭按钮/外部点击、about 等（已包含 657ffcc 的部分）
tests/test_engine_lifecycle.py
tests/test_entity_review.py
tests/test_entity_review_ui.py
tests/test_fsutil_locks.py
tests/test_ocr_review.py
tests/test_quickfind_ui.py
tests/test_workbench_ui.py
```

**新增/修改的持久化字段（向后兼容）**：
- `gui.json`：`close_action`（`tray`/`exit`）；
- `quickfind_state.json`：`compare_split`（float，默认 0.45）；
- 案件映射 `案件级实体映射.json`：新增 `subject_trims: [{kind, raw, keep, removed_prefix?, removed_suffix?}]`；
- OCR 校阅记录：格式/结构不变，旧 `OCR校阅记录.json` 继续可读；旧决定在新规则下仍兼容。

---

## 4. 踩坑与经验（下次直接避）

1. **真实案卷信息绝不能进测试/文案/临时脚本**
   - 今天在裁剪示例与测试里一度用了真实姓名/地名/文档哈希，后已全部替换；以后示例统一用「某某 / 某地 / 合成公司」。
2. **Tk 窗口里不要在加载期改动会影响布局高度的 label**
   - `page_caption` 从短提示切回长说明会改变高度→Canvas 尺寸变化→触发 `<Configure>` 重绘→死循环；加载提示只画在 Canvas/状态栏，说明 label 固定高度。
3. **Tk `after` 任务必须在销毁前 cancel**
   - 包括 `CompareWindow` 的 `_split_job/_resize_job`，`set_split_ratio()` 也先取消旧 job；否则 Python 回调已删除导致 `invalid command name "..._apply_split_ratio"`。
4. **Tk 点击事件要覆盖整行所有子 Label**
   - 多段 Label 拼摘要时，非高亮段也要加入绑定列表，否则“点文字没反应、点蓝底词才有反应”像偶发卡顿。
5. **Windows 原子替换偶发 WinError 5** 是瞬时占用（杀软/索引器/读句柄），`fsutil.replace_with_retry` 重试可消除；持续失败仍要报错并清 tmp。
6. **Tk 测试与运行中实例冲突**：本机有运行中的卷见实例会占单实例 mutex、并可能写真实 `home`，导致 `SingleInstanceTests` 与 `ui_smoke` 的 home 快照断言失败；跑全量前先关闭卷见（或只用隔离测试套件验证）。
7. **旧功能回归要跑老测试**：改动已让相关测试保持通过；目前未提交批的最终全量回归待关闭运行中实例后补跑。
8. UI 重构方向：不做 WebView/前端、不改 `mineru_gui.py`/仓库目录名；先抽 controller 再换 PySide6 展示层（详见 `B方案界面重构计划.md`）。

---

## 5. 验证命令与当前结果

```powershell
cd <仓库目录>
# 关闭本机正在运行的卷见后再跑全量：
.\env\Scripts\python.exe -m unittest discover -s tests
.\env\Scripts\python.exe tools\static_checks.py
.\env\Scripts\python.exe selfcheck.py
.\env\Scripts\python.exe tools\release_check.py
.\env\Scripts\python.exe tools\ui_smoke.py --no-shots   # 需无运行中实例写 home
```

- `657ffcc` 当时：**417 tests OK**、static 88/0、ui_smoke 19/19、selfcheck 44/44、release_check 通过。
- 今日收尾（未提交批）：`static_checks` 88/0；关键套件 **130 tests OK**（quickfind UI/v12/b1、entity_review/UI、ocr_review、workbench、fsutil 等）；速查相关 29 tests OK。
- 未能收尾时跑全量的原因：用户有一个 09:10 启动的卷见实例在运行，占单实例 mutex 并会写 `home`；已确认不是代码回归。

---

## 6. 遗留 / 下一步

1. **先请用户继续用一轮真实卷宗**；确认今天未提交修复没问题后，把这 19 个文件作为一批提交（建议提交信息主题：`fix: 真实卷宗测试反馈修复（OCR 表格/元信息、主体前缀裁剪、速查分栏与点击、文案清理）`），并关闭运行中的卷见后补跑全量 tests + ui_smoke + selfcheck + release_check。
2. **版本号/打包/推送**：仍未升版本、未打包、未 push；按用户节奏等“攒一波”再更新。
3. **已知边界 / 待观察**：
   - OCR 伪表格判定保守（有效列≤1 或无同行双非空）；若遇到「两列都非空」的带框文书仍被当表格，需拿合成样例再扩规则；
   - 速查原页加载仍是主线程同步渲染，提示已即时出现；若大 PDF 仍觉得卡，下一步把渲染/定位放后台线程 + 代际；
   - 主体裁剪规则按「写法 raw」全局生效（同一 raw 的所有出现）；需只改某一次出现用现有「出现级改派」；
   - 速查主窗右原页栏宽度保持原样（304px）；
   - 图标仍是系统字体栅格生成的 `juanjian.ico`，后续计划矢量重做（无字体侵权风险）。
4. **新 session 首件事**：
   - 读本文件 + `ui_prototypes/B方案界面重构计划.md`；
   - `git status` / `git diff --stat` 查看是否有用户新改动；
   - 如做 UI 重做：按计划 Phase 0 开始（PySide6 依赖/许可/打包验证）；如继续修 bug：先跑全量门禁再动手。
