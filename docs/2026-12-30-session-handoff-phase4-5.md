# 2026-12-30 续作 Session 交接（Phase 4 全部 + Phase 5 一：主体复核台 Qt）

- 日期：2026-12-30（本 session 约 15:15 ~ 16:45）
- 仓库：`<仓库目录>`（`master`）；工作区：`<工作区目录>`
- 版本：仍 **`v0.10.0`**（未升版本、未重新打包、**未 push**；提交只在本地 master）
- 当前 HEAD：**`640af5c`**（Phase 5 一报告）；代码最后提交 **`cf57a16`**（主体复核台迁 Qt）
- 开工必读：本文件；分阶段报告在 `docs/2026-12-30-ui-refactor-phase{4-*,4b-*,5-1-*}.md`；总计划在
  `<工作区目录>\ui_prototypes\B方案界面重构计划.md`（workspace）
- **一句话状态**：Phase 4（上/下）已全部完成；Phase 5 三个工具窗中 **主体复核台已迁 Qt 并切为默认入口**；
  还剩 **OCR 校阅台**、**卷宗速查** 两个窗口未迁（主窗目前仍拉起旧 Tk 子进程，功能完整）；全部门禁全绿（524 tests OK）。

---

## 1. 本 session 提交清单（`cacbd5a..HEAD`）

| 提交 | 内容 |
|---|---|
| `ce56bf0` | Phase 4（上）代码+测试：脱敏富文本预览/PreviewDialog/规则编辑窗/操作记录页/输出目录与隐私缓存/快捷键/关于/顶栏菜单/完整命令面板/OCR·主体复核子进程拉起/PDF 打码入口；新增 6 个 `ui_qt` 模块与 `tests/test_qt_phase4.py`（20 项） |
| `6d87d78` | Phase 4（上）报告 `docs/2026-12-30-ui-refactor-phase4-views-and-dialogs.md` + `AGENTS.md` |
| `932cd65` | Phase 4（下）代码+测试：手工清单/逐条点名、DeTars 模型辅助、命令面板正文搜索、工作现场恢复、窗口尺寸、引擎启停、敏感运行期文件 gitignore；新增 `juanjian_app/{manual_rules,detars_service,palette_search}.py` 与 `tests/test_qt_phase4b.py`（15 项） |
| `29fefb2` | Phase 4（下）报告 `docs/2026-12-30-ui-refactor-phase4b-manual-search-state.md` + `AGENTS.md` |
| `cf57a16` | Phase 5（一）代码+测试：主体复核台迁 Qt——新增 `ui_qt/entity_review.py`、`entity_review_qt.py`、`tests/test_qt_entity_review.py`（12 项）；`ui_qt/widgets/table.py` 多选；主窗默认拉起 Qt 版 + `JUANJIAN_TOOL_UI=tk` 回退；`tests/test_qt_phase4.py` 同步 |
| `640af5c` | Phase 5（一）报告 `docs/2026-12-30-ui-refactor-phase5-1-entity-review.md` + `AGENTS.md` |

> 本 session 起点是 `cacbd5a`（上一个 session 的交接文档，覆盖真实测试修复 + Phase 0~3）。

---

## 2. 本次 session 复盘（做了什么 / 怎么做的 / 经验）

### 2.1 Phase 4（上）——Qt 补齐其余视图与弹层
- **脱敏预览**：新增 `ui_qt/preview.py`（`preview_summary` / `alias_rows` / `preview_markers` / `apply_preview_formats` / `locate_in_edit` / `PreviewDialog`）：
  代号 `【…】`、标注 `**…**` 高亮；`leaks`/`residual_hard` 原文标红加波浪线；点名保留标黄；
  自检徽标分色（未通过格式：`残留自检未通过：残留 N 项 / 启用规则漏换 M 处`，无感叹号/⚠️）；
  右侧对照表/疑似未脱敏列表点击定位；Ctrl+Enter / Esc 关闭。
- **规则抽屉**：`RuleEditorDialog`（六模式、15 条规则按档位默认/灰显、机构脱敏、自定义词）；
  `juanjian_app/desens_service.py` 增 `LEVELS / LEVEL_LABELS / LEVEL_HINTS / rule_state / default_rule_enables`（与旧 Tk `_sync_rules` 同语义）；
  主窗选项变化自动重算预览（空闲重算；计算中置 pending；旧请求按代际丢弃）；切换主题重绘内嵌预览（**坑**：QTextEdit 字符格式不会跟随 QSS，需按新 token 重排）。
- **操作记录页**：`ui_qt/history_view.py`（类型/案件/日期筛选、详情、导出明文提醒、删除选中、清空，解析/脱敏后自动刷新）。
- **设置/帮助弹窗**（`ui_qt/dialogs.py`）：输出目录（跟随原文件/固定目录）、隐私与缓存（DPAPI 开关、页面缓存统计与清理、历史明文加密）、快捷键帮助（F1/Ctrl+/，`ui_qt/shortcuts.py`）、关于完整版。
- **顶栏菜单**（`TopBar.menu_btn`）：关闭窗口时（托盘/退出，写入 `gui.json` 单选正确）、添加文件、编辑规则、输出目录、隐私、快捷键、自检、关于、退出。
- **快捷键/导航历史/命令面板**：Ctrl+K / F1 / Ctrl+/ / Ctrl+O / F5 / Alt+←→；视图前进后退（截断语义）；命令面板扩到 25 项。
- **工具入口**：OCR 校阅台两步选文件流程 + PDF 可读性校验；主体复核台多选同案 md（`复核/` 映射路径与旧 `案件级实体映射.json` 兼容）；脱敏页「主体复核」直接用选中 md 拉起。
- **PDF 打码**：`ui_qt/pdf_redact_dialog.py` —— 先列候选（`redact_pdf.candidates` / 无文字层走 `redact_scan.scan_candidates`）→ 逐条设「保留不动（不打码）」→ 确认渲染（`redact_pdf.redact_pdf` / `redact_scan.redact_scan`）→ 展示命中/遮挡块/斜排水印擦除数与「自检通过 / 自检未通过——…」；未解析扫描件先引导去解析；线程只投队列，QTimer 轮询。
- **今日书案流水线**：解析/校阅/脱敏/复核/打码阶段随状态推进，`_last_redact` 写回。

### 2.2 Phase 4（下）——逐条点名 / 模型辅助 / 命令面板正文搜索 / 工作现场
- **手工清单**：`juanjian_app/manual_rules.py`（`user_keep.txt` 与旧 Tk 完全兼容：裸词=keep、`对象 | mask/keep/as/hide | 替换词`；`parse_line/load_rules/dump_rules/save_rules/upsert_rule/normalize_items/rule_for/action_label/extract_entity_rows`；原子写）。
- **逐条点名**：`RuleEditorDialog` 改滚动内容 + 固定底栏（**坑**：新增段落后小屏会挤出底部按钮），增手工清单管理（对象/处理方式/替换词）与模型辅助开关；`PreviewDialog` 疑似条/对照行右键菜单（定位/保留/自动脱敏/自定义代号…/隐去/恢复自动）；主窗「逐条点名…」按钮；`MainWindow._set_manual_rule` 写清单、移出同名自定义词、立即重算预览并保存。
- **模型辅助**：`juanjian_app/detars_service.py`（状态/候选/命令组装/事件解析/子进程 `detars_cli.py` 读线程 + `CREATE_NO_WINDOW` + `--resume`）；主窗脱敏右栏模型辅助区（开关/状态/进度/生成·继续·重生成·终止）；成功后自动勾选并把 `auto_only`（仅 person/addr）作为 `model_candidates`；`_desens_opts` 现传 `d_keep` + `model_candidates`；`lifecycle.cleanup_for_close` 已有终止 `_model_proc` 逻辑。
- **命令面板**：`juanjian_app/palette_search.py`（`recent_files / search_candidates / snippet / load_search_text / search_text / search_worker`）；`CommandPalette` 增 `queryChanged` + `set_extra_items`；主窗 `_bind_palette_search`：90ms 防抖 + 后台线程 + 每次打开新队列 + 代际校验；空查询展示命令+最近文件+视图历史+返回/前进；命中打开文件（`core.open_path`）；命令补引擎启停/重启、打开日志目录、清空日志、浅/深色主题显式项。
- **工作现场**：`workbench_state.json`（`paths.home_dir()`，`secure_store` DPAPI）沿用旧 Tk 格式；启动恢复 `files/d_files/last_redact/last_tool/view`，不存在文件自动丢弃；`_refresh_views`/工具窗关闭/退出保存（签名去重）；`gui.json` 恢复/保存 `win_w/win_h`；`persist_state=False` 测试隔离；首页引擎卡增「启动/停止/重启」按钮（后台线程 + `busy` 防重入）。
- `.gitignore` 增 `/user_keep.txt`、`*.detars.json(.progress)`（含真实姓名/原文的敏感运行期文件不入库）。

### 2.3 Phase 5（一）——主体复核台迁 Qt（新范例）
- 新增 `ui_qt/entity_review.py`（`EntityReviewWindow` 独立 `QMainWindow` + `BusyDialog` + `PreviewResultDialog` + `TrimSubjectDialog` + `build_parser/build_controller/run_app`）与根入口 `entity_review_qt.py`；参数与旧 Tk 完全一致。
- 业务全走 `ReviewController / export_case / activity_log / TrialRecorder`；线程投 `queue.Queue` + QTimer 100ms；候选表多选 + 右键菜单 + 搜索/状态筛选；富文本详情（出现证据红色 `occ:` 链接 → 弹出改派菜单；证件证据；裁剪记录）；合并 A/B、自定义确认名、拆分/保留冲突、证件核对同一主体、出现级改派/独立新主体/归入/恢复、批量保留、裁剪前缀（实时预览/校验/可选合并）、打开卷宗/载入映射/保存敏感确认/恢复备份（`QInputDialog.getItem`）、预览窗、导出与 `ExportBlockedError` 阻断转「待复核强制导出」、操作记录与 `TrialRecorder.finalize`、未保存关闭确认。
- 主窗 `_launch_entity_review` 默认拉起 `entity_review_qt.py`；新增静态 `_tool_script(qt_script, tk_script)`：设 `JUANJIAN_TOOL_UI=tk` 回退旧 `entity_review_ui.py`（至少保留一个发布周期）。
- `ui_qt/widgets/table.py`：`DataTable.set_multi_select / selected_rows`（默认仍单选）。
- 旧 `entity_review_ui.py` 与 `tests/test_entity_review_ui.py` 未改动，保留回退与对照。

### 2.4 本 session 踩过/确认的坑（务必避免重踩）
1. **旧实例占单实例 Mutex**：开工时本机有两个旧 Tk 卷见实例，`SingleInstanceTests` 与 `ui_smoke` 的 home 断言假失败；旧实例关掉后全绿（524 tests OK、19/19）。验证前先确认没有旧卷见/速查实例运行。
2. **工作现场恢复会影响后续测试**：同 home 新建第二个窗会恢复上一窗的 `d_files` 等；测试需 `persist_state=False` 或各自隔离 home（`tests/test_qt_main_window.py`/各 Qt 测试的 `_make_window` 已传隔离 `manual_rules_path`）。
3. **模型辅助测试不要误触真实子进程**：`detars_service.start_generation(bridge_obj=None)` 会走真实 `detars_bridge` 并 `Popen(detars_cli)`；测试用 fake bridge 对象或显式 `bridge_obj=object()` 触发失败路径，并 mock `Popen`。
4. **Qt 富文本字符格式不跟随主题**：`apply_preview_formats` / `PreviewDialog` 需在主题切换（PaletteChange/StyleChange）后按新 token 重排（`_repaint_preview_for_theme` / `changeEvent`）。
5. **规则窗内容变长要滚动**：`RuleEditorDialog` 用 `QScrollArea` + 固定底栏；不要往固定高度弹窗里硬塞。
6. **可测试性模式**：右键菜单拆成 `build_*_menu()` 纯构建，处理器里才 `menu.exec()`；测试直接 `build_*` 后 `action.trigger()`，不阻塞事件循环。
7. **后台线程只投队列**，主线程 QTimer 轮询；`BusyDialog` 是 `WindowModal` 非阻塞 `QDialog`，`closeEvent` 停 timer；`_set_busy(False)` 关窗置空。
8. **测试里的模块常量**：`mineru_core._OUT_FILE` 在 import 时求值；测试要 patch `core._OUT_FILE` 并把 `core.MINERU_HOME` 指向临时 home（Phase 4/4B 测试已这样做）。
9. **`DataTable` 列宽**：默认等宽拉伸；需要按列控制时在窗口里对 `horizontalHeader()` 设 `ResizeToContents / Interactive + setColumnWidth / Stretch`（主体复核台已示范，避免理由列被截断）。
10. **统计行/长标签**：`wordWrap(False)` + 右对齐，避免右栏标签被压成竖排。
11. **真实卷宗数据边界**：真实已解析卷宗 md 仅用于临时走查（temp home、只打印聚合指标、截图用完删），不进仓库/测试/文档；测试全部用合成 demo 数据。
12. **`test_no_tkinter_import_in_qt_or_services`**：`ui_qt/` 与 `juanjian_app/` 不得 import `tkinter`、`mineru_gui`、`workbench_ui`、`ui_theme`、`ui_kit`；迁工具窗时**不要 import 旧 Tk 窗口文件**（包括复用纯函数；需要就复制到 Qt-free 模块）。
13. **提交信息**：Git Bash 中文/引号/heredoc 易坏，统一 Write 写临时文件再 `git commit -F`；临时文件放 `F:/tmp/workbuddy/<任务>` 并清空（本 session 已清理）。
14. **旧 Tk 工具仍可用**：`--ui tk` 或 `JUANJIAN_UI=tk` 回退整套旧主窗；`JUANJIAN_TOOL_UI=tk` 只回退工具窗（目前仅主体复核台接了开关；OCR/速查下一批接）。

### 2.5 真实数据走查（Phase 4 上期间）
- 本机已解析真实卷宗 md（约 0.8MB，多页卷宗产物）在 Qt 主窗真实脱敏预览：
  标准档 21.4s / 9,654 处替换 / 212 实体 / 15 疑似 / 自检如实显示「残留 5 项 / 启用规则漏换 1 处」；
  切「仅标注」自动重算 12.6s / 5,414 处标注；只输出聚合指标，未保存/打印正文。
- **未做**：真实 MinerU 重跑全卷 OCR（避免覆盖既有产物）、真实 PDF 写打码件、真实 DeTars 候选生成（本批测试用 fake bridge/popen）、真实 `python main.py` 全流程人工走查。建议维护者亲自跑一遍。

### 2.6 验证基线（当前 HEAD，开工先复跑）
```powershell
cd <仓库目录>
git status --short
git log --oneline -8
.\env\Scripts\python.exe -m unittest tests.test_qt_ui tests.test_qt_main_window tests.test_qt_phase4 tests.test_qt_phase4b tests.test_qt_entity_review   # 64 tests
.\env\Scripts\python.exe -m unittest discover -s tests        # 524 tests OK
.\env\Scripts\python.exe tools\static_checks.py               # 130 .py, 0 问题
.\env\Scripts\python.exe selfcheck.py                         # 44/44
.\env\Scripts\python.exe tools\release_check.py               # repo 通过
.\env\Scripts\python.exe tools\make_release_matrix.py --check # 一致
.\env\Scripts\python.exe tools\make_hashed_locks.py --check   # 121+23 包均有 hash
.\env\Scripts\python.exe tools\ui_smoke.py --no-shots         # 19/19（旧 Tk 工作台）
```
- 测试数构成：旧测试 477 + Phase 4 上 20 + Phase 4 下 15 + Phase 5 一 12 = **524**。
- 注意：全量约 2 分 10 秒；旧 Tk UI 测试（OCR/速查/主体 Tk 版）仍在全量里，必须保持全绿（旧 Tk 工具未退役）。
- Qt 测试缺 PySide6 会自动 skip；`ui_smoke` 依赖 Tk/显示环境。

---

## 3. Phase 5 剩余工作交接（下一 session 主战场）

> 总原则（计划 §Phase 5）：三个工具窗都是独立进程；每个窗口复用 `ui_qt/theme.py` 与 `ui_qt/widgets/`，保留独立入口、命令行参数、产物/记录/DPAPI 路径完全沿用；迁移一个就切换主窗拉起目标，未迁移继续 Tk。**不要同一进程混用 Tk 与 Qt**；旧 Tk 文件不要删改（保留回退与测试）。
> 可照抄的范例：`ui_qt/entity_review.py` + `entity_review_qt.py` + `tests/test_qt_entity_review.py`（后台线程+队列+QTimer、BusyDialog、独立 QMainWindow、纯构建菜单、关闭确认、CLI build_parser/build_controller）。

### 3.1 建议顺序
1. **先迁 OCR 校阅台**（`ocr_review_ui.py`，约 1344 行）——与主流程（解析→校阅→脱敏）最贴近、律师日常高频；原页图/表格编辑是难点但范围清晰。
2. **最后迁卷宗速查**（`quickfind_ui.py`，约 3018 行，含 `CompareWindow`）——最大、状态最多，放最后。

### 3.2 OCR 校阅台（下一步首选）

**入口与 CLI（必须逐字沿用）**
```
ocr_review_ui.py --md <Markdown稿> --pdf <原PDF> --store <OCR校阅记录.json> \
  --outdir <导出目录> --cache-dir <页面缓存目录> [--layout <MinerU解析JSON>]
```
- 主窗 `_launch_ocr_review` 已拼好：
  `--store 校阅/<稿名>/OCR校阅记录.json`、`--outdir 校阅/<稿名>/导出`、`--cache-dir 校阅/<稿名>/页面缓存`；
- 旧 `main()` 构造：`ReadableDocument(md_text)` → `ReadableReviewController(document, args.store)` →
  `PdfPageRenderer(args.pdf, args.cache_dir)`；`layout = LayoutDocument.from_json(args.layout)` 或 `LayoutDocument.load_for_pdf(args.pdf)`，异常则 `None`（坐标层仅定位提示，缺失不影响校阅）。
- 新建议：`ui_qt/ocr_review.py`（`OcrReviewWindow(QMainWindow)` + `Busy/其它对话框` + `build_parser/build_controller/run_app`）+ 根入口 `ocr_review_qt.py`；主窗 `_launch_ocr_review` 用 `_tool_script("ocr_review_qt.py", "ocr_review_ui.py")`。

**核心模块（不要重写）**
- `ocr_reader.py`：`ReadableDocument`（页面/元素解析，元素类型 paragraph / table / cell / meta / pseudo 表）、`ReadableReviewController`（`decisions` 读写 DPAPI/明文兼容 `secure_store`、`decide/clear/review_items/stats/export`、`anomaly_items`、`spot_check` 属性）；`is_pseudo_table` / `table_flat_text` / `classify_meta` / `parse_tables` / `quality_hints_for_page` / `summarize_quality_hints`。
- `ocr_review.py`：旧版 `OcrReviewController`/`PdfPageRenderer`（原页图渲染/页面缓存，旧 Tk 用）；Qt 版继续复用 `PdfPageRenderer`（不重写渲染）。
- `ocr_layout.py`：`LayoutDocument`（`from_json` / `load_for_pdf(pdf)` / `align(document)` → `matches` / bbox→像素换算；旧 app 的 `self.matches = layout.align(controller.document)`，`_bbox_for(element_id)` 画定位框）。
- 导出产物：`outdir/OCR校正稿.md`（原子写）、`OCR校阅报告.json`、`OCR校阅记录.json`（`controller.export(outdir)` 已全部实现；导出前要 `self.controller.spot_check = self._spot_check_summary()`；`controller.export` 返回 `{"main", "report", ...}`）。
- 附属状态文件（在 `store` 所在目录，注意 `source_sha256` 校验）：
  - `校阅视图状态.json`：`page`（在文档页内）、`zoom`（0.4–2.0，默认 0.8）；
  - `校阅收藏页签.json`：`pages`（收藏页码列表，排序去重）。
- 操作记录：旧 `_record_oplog` 写 `activity_log.record("OCR校阅", ...)`（看旧方法，含本次改动与导出标记）；关闭/导出时按旧口径写。

**旧 Tk 界面能力清单（逐项对齐）**
- 顶部工具条：导出校正稿、保存本页修正、接受本页、当前项无法辨认、撤销当前项、随机抽查（在「随机抽查」与「异常列表」间切换）、质量线索（本页，后台异步）、统计/进度文案、缩放/翻页/书签页签（旧 `_build` 完整清单见 `ocr_review_ui.py:94-170`）。
- 三栏：左待校阅异常列表 / 随机抽查列表（点击跳页并定位）；中间原页图（`PdfPageRenderer` + 画布显示、缩放、滚动、选中元素 bbox 高亮定位框）；右侧连续阅读区（按页/元素渲染：段落、元信息只读提示卡、表格编辑器、伪表格按正文段落展示）；底部状态栏。
- 编辑与状态机（**坑最多**，有 `tests/test_ocr_editor_commit.py` 6 项守着）：
  - 表格单元格内联编辑：Enter 提交并下移、Esc 取消、Tab/Shift+Tab 相邻单元格；宽表横向滚动条 + Shift+滚轮；
  - 「翻页/接受页/接受当前项（Ctrl+Enter）/无法辨认/撤销/导出/关窗」前必须先 commit 正在编辑的单元格，未提交改动不能丢；
  - `保存本页修正`、`接受本页`、`接受当前项`（Ctrl+Enter 或热键，见 `_bind_hotkeys`）、`当前项无法辨认`、`撤销当前项`；
  - 导出：有 `pending_anomalies` 时两次确认（第一次「先回去处理」→跳到首项并取消导出；继续则第二次确认），确认后 `controller.export(outdir)` → 导出完成窗（展示统计/抽查报告、校正稿路径、打开所在目录）；
  - 抽查结论写入 `controller.spot_check` 并进报告；导出后自动记录 oplog；
  - `Ctrl+S` 保存、`Alt+←/→` 翻页等热键（以旧 `_bind_hotkeys` 为准）。
- 关键业务规则（旧测试契约，务必移植同口径测试）：
  - 表头不猜首行（统一「列N」；首行也是可编辑数据行）；单列/每行单格伪表格按正文段落显示、导出压平成纯文本；`![Image block]` / `seal` / 英文图像说明等元信息只读提示卡，不进待校阅/抽查/接受页/统计，导出原样保留；元信息单元格不可编辑；旧校阅记录兼容。
  - 质量线索（`ocr_reader.quality_hints_for_page`）后台线程计算，当前页 apply；线索作为低/高优先级条目并入待校阅列表（去重、保留已决策状态）。
  - 书签页签：当前页收藏/取消、点页签跳页、移除书签，持久化 `校阅收藏页签.json`。
  - 视图状态：页/缩放持久化；恢复时若首页无保存页则选第一项。
- **旧测试作为行为契约**：
  - `tests/test_ocr_review.py`（19 项，Tk UI + FakeRenderer）、`tests/test_ocr_editor_commit.py`（6 项，编辑提交/翻页/关窗/导出前 commit）、`tests/test_ocr_layout.py`（6 项，坐标层，其中 UI 高亮用例）。
  - 写新测试 `tests/test_qt_ocr_review.py`：用合成 `ReadableDocument`/FakeRenderer/FakeLayout 或临时缓存图，覆盖上面 19+6 的核心行为；不要依赖真实卷宗 PDF。
  - 注意旧测试可能用 `tk.Tk()`；Qt 测试类参考 `tests/test_qt_entity_review.py` 的 setUp/tearDown、temp `MINERU_HOME`、`activity_log.ENABLED` 恢复等。

**实现建议顺序**：CLI/controller/renderer 构建 & 窗口骨架 → 左列表 + 阅读区只读渲染（段落/元信息/表格/伪表格）→ 原页图显示/缩放/bbox 高亮 → 编辑与提交状态机（先写状态机类，有单测）→ 接受/无法辨认/撤销/保存页/翻页/跳异常 → 导出（两次确认/结果窗/oplog）→ 书签/质量线索/随机抽查/视图状态 → 热键 → 主窗切换 + 回退测试 → 截图走查。

### 3.3 卷宗速查（最大，放最后）

**入口与 CLI**
```
quickfind_ui.py --dir <案卷目录> --pdf <PDF 可多次> --state <状态文件，默认 home/quickfind_state.json>
```
- 旧 `_default_state_path()` = `os.path.join(dirname(quickfind_ui.py), "home", "quickfind_state.json")`；主窗目前传空参数拉起；新 Qt 入口建议同参数，状态路径沿用同一文件（注意 `paths.home_dir()` 与旧脚本目录 home 的等价性：便携处于根目录 `home/`，开发机是 `<仓库目录>\home`；若支持 `MINERU_HOME` 隔离需确认旧/新一致）。
- 状态 JSON（DPAPI `secure_store.write_json/read_json`，含真实案卷目录）：`recent_roots`（最多 5）、`geometry`、`compare_geometry`、`compare_split`、`compare_zoom`、`compare_follow`、`compare_topmost`；常量 `MIN/MAX_SPLIT_RATIO`、`MIN/MAX_ZOOM`、`DEFAULT_GEOMETRY` 等从旧文件读取（保持范围一致）。
- 新建议：`ui_qt/quickfind.py` + 根入口 `quickfind_qt.py`；主窗 `_on_nav("quickfind")` 与命令面板两处 `_launch_tool("quickfind_ui.py", ...)` 改用 `_tool_script("quickfind_qt.py", "quickfind_ui.py")`，回退 `JUANJIAN_TOOL_UI=tk`。

**核心模块（全部沿用 `quickfind.py`，不重写）**
- 库/索引：`library_paths(root_dir, cache_root)`、`scan_pdfs`、`open_index`/`ensure_schema`/`init_index`、`index_document`/`ingest_pdf`/`remove_doc`、`doc_status`、`index_info`、`list_docs`。
- 校正稿：`corrected_md_path`、`apply_preview_edits`（按块非空行对齐，保留空行/Markdown 标记；表格行/偏移不符/重叠拒绝；`md_sha256` 防外部改动）、`resolve_source_md`。
- 搜索：`search`（FTS5，过滤/排序）、`Hit`、`SearchResult`、`extract_page_range`、`near_hits`、`get_chunk`、`expand_context`；`snippet_segments`（旧 UI 纯函数，Qt 需复制到 `ui_qt/quickfind.py` 或 Qt-free 模块，**不要 import quickfind_ui**）。
- 定位/缓存/裁剪：`locate_hit`（命中→bbox）、`PageImageCache`、`make_hit_crop`（PIL 带框截图）、`human_size` 等；`PdfPageRenderer` 可复用 `ocr_review.PdfPageRenderer` 或 `quickfind.PageImageCache`（按旧 `quickfind_ui` 用法）。
- 旧 UI 结构：`QuickFindApp`（三栏 + 顶部 + 状态栏 + 空态 + 任务队列）、`CompareWindow`（独立对比窗，左文右原页）、纯函数 `snippet_segments/fmt_progress/citation_text/_paint_page/...`。
- 测试与注入：`tests/test_quickfind.py` 44、`test_quickfind_b1.py` 6、`test_quickfind_v12.py` 6、`test_quickfind_ui.py` 20（`QuickFindUiBase` 用 `tk.Tk()` 隐藏窗 + 注入 `parse_fn` + 合成 DOC_A/B/C + 临时 state/DB；**先读该文件 setUp/tearDown 与 fake_parser 模式**）。新写 `tests/test_qt_quickfind.py` 用同样合成文档 + 注入 parse_fn、FakeRenderer/QImage，覆盖核心流程。

**旧 UI 能力清单 / 已知坑（逐项对齐）**
- 空态 → 打开文件夹/打开 PDF/拖入文件（投队列，回调里不做重活）→ 入库任务队列（进度/取消/失败卡片/清空失败/第二次入库跳过已入库/切库隔离 `_lib_gen` 代际）→ 文档列表过滤/排序/空结果 → 结果分页并保留选中上下文。
- 结果显示：片段高亮，**整条片段任意位置可点**（旧坑：只给高亮词绑点击 → 点旁边没反应）；键盘上下选择、复制、引用；`Ctrl+P` 打开/关闭对比窗；`open_pdf` 用 `os.startfile` 失败时回退。
- 页面显示：点结果先画「正在载入原页，请稍候…」提示再重绘（旧坑：加载提示不要改 caption 文字导致 `<Configure>` 死循环）；`locate_hit` 画命中框；缩放/翻页/滚动；页面缓存由 `PageImageCache`/renderer 管理。
- 对比窗（独立窗口）：默认左文右原页（右原页稍大，旧默认 split≈0.45/0.55，范围常量见旧文件）；可拖分栏并持久化 `compare_split`；缩放 75%–300%（`1.0=适应窗口`）左右字号/原页同步、Ctrl+滚轮/按钮、缩放保持视口中心、持久化 `compare_zoom`；跟随翻页 `compare_follow`、置顶 `compare_topmost` 持久化；放大后横竖滚动条 + 拖拽平移；`follow` 同步。
  - 旧 Tk 坑（Qt 上天然少很多，但行为别丢）：PanedWindow sashcursor 被子窗继承 → 画布指针应为箭头；Windows 滚轮按指针路由；Toplevel 打开 `focus_force`/置前；`after` 的 split/resize job 要 cancel 防止 `invalid command name`。
- 预览里直接改校正稿（v0.12 功能，`tests/test_quickfind_ui.py` 有 4 项）：阅读区「编辑校正稿」→ 原地删改 → 保存到 `OCR校正稿.md`（已有则原地更新，无则 `corrected_md_path`）→ `index_document(force=True)` 重建本卷索引并重跑搜索；Ctrl+S 保存、Esc/取消放弃；切换/搜索/关窗未保存先确认；保存前校验 `md_sha256`；表格行/偏移不符拒绝。Qt 里用 `QPlainTextEdit`/`QTextEdit` 编辑即可，保存逻辑仍调 `qf.apply_preview_edits` + `index_document`。
- 带框截图复制（B3-3）：`make_hit_crop` + 剪贴板（Qt `QApplication.clipboard().setImage`，PIL→QImage 转换）；引用文本复制 `citation_text`。
- 测试契约里还有：`fmt_progress`、`citation_text`、`snippet_segments`（HelperTests）；状态持久化最近根目录（DPAPI）；切换库确认；任务失败卡片；结果分页保留上下文；对比窗默认右原页更大/可调 split；选中命中不重复加载页；等。

**实现建议顺序**：窗口骨架 + 状态加载 → 空态/打开库/入库队列（线程+队列+代际）→ 搜索/过滤/排序/分页/结果渲染（整条可点、键盘/复制/引用）→ 选命中 → 原页加载（loading 提示/框选/缩放/翻页/缓存）→ 对比窗（分栏/缩放/跟随/置顶/持久化）→ 编辑校正稿 → 带框截图/拖放/持久化/热键 → 主窗切换 + 回退测试 → 截图走查。

---

## 4. 其它待办 / 待维护者拍板

- **待拍板**：
  1. 下一 session 顺序确认：先 OCR 校阅台再卷宗速查（本交接默认建议）。
  2. 旧 Tk 回退保留周期（`--ui tk` / `JUANJIAN_UI=tk` 整套旧主窗；`JUANJIAN_TOOL_UI=tk` 逐工具回退）——建议至少到 Phase 6 发版后一个周期。
  3. 何时升版本、打离线包、push（**严格等维护者指令**；当前 `v0.10.0` 未动）。
- **Phase 6 发版收口（等指令）**：Qt / PySide6 第三方组件归属归档（Qt 内含组件逐项）、离线包重建（含 PySide6，约 +48MB 7z 估算）、`tools/release_check.py --profile package`、重新生成矩阵/自检、release notes、push。
- **小遗留**：旧 Tk「机构候选…」逐条选择面板尚未搬进 Qt 模型辅助区（目前只显示 auto/review 数量并自动启用 auto 人名/地址；DeTars 真实候选生成也未在真模型上实跑，仅 fake 服务/子进程事件测试覆盖）；真实 MinerU 全卷 OCR、真实 PDF 写打码件、真实 `python main.py` 人工全流程走查未做；`tools/ui_smoke.py` 目前只覆盖旧 Tk 工作台，Phase 5 后建议补 Qt 主窗/工具窗冒烟或手动清单。
- **私密/兼容边界（不可破）**：导出可外发仅 `verified` 成立；打码自检未通过文案保持红字、无「！」「⚠️」（`自检未通过——…如未人工核对请勿外发`）；敏感产物走 `secure_store` DPAPI；真实卷宗/真实姓名/真实案件数据不进仓库、测试、文档、提交；临时文件放 `<临时目录>\<任务>` 并清空；旧 Tk 数据/记录/路径格式全部沿用。

---

## 5. 下个 session 开工清单

1. 读：本文件 → `docs/2026-12-30-ui-refactor-phase5-1-entity-review.md` → Phase 4 两份报告 → 总计划（workspace `ui_prototypes/B方案界面重构计划.md`）。
2. 核对：`cd <仓库目录>`；`git status --short`；`git log --oneline -8`；确认无旧卷见/速查实例运行。
3. 复跑第 2.6 节门禁（期望 524 tests OK、static 130/0、selfcheck 44/44、release_check 通过、matrix/locks 一致、ui_smoke 19/19）。
4. 开工 OCR 校阅台：先读 `ocr_review_ui.py` 全文、`ocr_reader.py`/`ocr_review.py`/`ocr_layout.py` 接口、`tests/test_ocr_review.py`/`test_ocr_editor_commit.py`/`test_ocr_layout.py`；照 `ui_qt/entity_review.py` 模式建 `ui_qt/ocr_review.py` + `ocr_review_qt.py` + `tests/test_qt_ocr_review.py`；完成一窗提交一次（中文提交信息用临时文件 `git commit -F`），跑全量门禁 + 截图走查 + 写报告 + 更新 `AGENTS.md`/记忆；再切主窗拉起并保留 `JUANJIAN_TOOL_UI=tk` 回退。
5. 做卷宗速查时同理；两窗都迁完后进 Phase 6 收口（等维护者指令）。

---

## 6. 关键文件速查

| 内容 | 位置 |
|---|---|
| Qt 主窗/视图/弹层 | `ui_qt/main_window.py`、`preview.py`、`history_view.py`、`dialogs.py`、`pdf_redact_dialog.py`、`shortcuts.py`、`dialogs.py`、`widgets/` |
| Phase 5 范例（主体复核台 Qt） | `ui_qt/entity_review.py`、`entity_review_qt.py`、`tests/test_qt_entity_review.py` |
| 无头服务层 | `juanjian_app/{config,engine_service,parse_service,desens_service,selfcheck_service,tool_windows,lifecycle,single_instance,manual_rules,detars_service,palette_search}.py` |
| 旧 Tk 工具窗（待迁/回退） | `ocr_review_ui.py`、`quickfind_ui.py`、`entity_review_ui.py`（已迁 Qt，保留回退） |
| 工具窗核心（不改） | `ocr_reader.py`、`ocr_review.py`、`ocr_layout.py`；`quickfind.py`；`review_controller.py`、`review_export.py`、`review_recorder.py`、`case_adapter.py`、`entity_resolution.py` |
| 依赖/许可/发版 | `requirements-env.lock.txt`（121 包）、`release_matrix.json`、`THIRD_PARTY_NOTICES.md`、`licenses/`、`docs/dependency-policy.md` |
| 报告 | `docs/2026-12-30-ui-refactor-phase4-views-and-dialogs.md`、`docs/2026-12-30-ui-refactor-phase4b-manual-search-state.md`、`docs/2026-12-30-ui-refactor-phase5-1-entity-review.md` |
