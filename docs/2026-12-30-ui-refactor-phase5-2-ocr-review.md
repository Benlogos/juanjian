# 卷见 UI 重构 Phase 5（二）：OCR 图文校阅台迁 Qt

- 日期：2026-12-30
- 前置：Phase 5（一）主体复核台已迁 Qt（`docs/2026-12-30-ui-refactor-phase5-1-entity-review.md`）
- 策略：按计划逐窗迁移——本批把 **OCR 校阅台** 独立迁到 Qt；旧 Tk `ocr_review_ui.py` 保留，主窗默认拉起新 Qt 版，设 `JUANJIAN_TOOL_UI=tk` 可回退旧 Tk 版（至少保留一个发布周期）
- 版本仍 `v0.10.0`（未升版本、未重新打包、未 push）

## 1. 本批交付

| 项 | 实现 | 说明 |
|---|---|---|
| Qt OCR 校阅台 | `ui_qt/ocr_review.py`（`OcrReviewWindow`） | 独立 `QMainWindow`（原生标题栏，1380×880，最小 1100×680）；顶栏工具条 + 统计行 + 收藏页签条 + 三栏 `QSplitter`（左待校阅列表 / 中原页图 / 右连续阅读区）+ 状态栏；复用 `ui_qt/theme` 与 `widgets`（AppButton/Card/DataTable/Input/ModalDialog） |
| 独立进程入口 | `ocr_review_qt.py` | 命令行参数与旧 `ocr_review_ui.py` 完全一致：`--md --pdf --store --outdir --cache-dir [--layout]`；`build_parser/build_controller/run_app` 与旧 `main()` 同口径构造 `ReadableDocument → ReadableReviewController → PdfPageRenderer → LayoutDocument.from_json/load_for_pdf`（坐标层异常降级 `None`）；走 `ui_qt.app.create_application` |
| 左侧列表 | `DataTable`（状态/页/内容） | 高置信异常 + 校阅记录 + 质量线索并入（去重、保留已决策状态）；状态色（待校阅 warn / 已接受 accent / 已修正 success / 无法辨认 danger）；排序口径同旧版（待处理在前 → 页 → 元素 id）；质量线索标记 `【双读不一致】/【低置信】/【OCR未对上】` 前缀；选中行 → 跳页并定位元素 |
| 中间原页图 | `QScrollArea` + `QLabel`（PIL 缩放 + bbox 高亮） | 继续复用 `PdfPageRenderer.render`（页面缓存/原子写不变）；缩放 0.4–2.0 默认 0.8（步进 0.2，`max(420, 视口宽×zoom)` 宽）；`LayoutDocument.align` 的 `matches` 按当前页画红框（`bbox_to_pixels(pad=3)`，表格单元格映射到表格块）；无坐标层照常校阅、不画框 |
| 右侧连续阅读区 | `QScrollArea` 内 `QVBoxLayout` 动态重建 | 段落 = 只读 id/状态标签 + `QPlainTextEdit`（高度按字数估算，固定高度内滚动）；元信息（图像块/印章/图像说明）= 只读提示卡（整卡可点定位原页，不可编辑）；普通表格 = `OcrTableWidget`（`列N` 表头，**不猜首行**，首行也是可编辑数据行，列宽 130、横向滚动条、Shift+滚轮一格一列）；伪表格（带框文书/单列）按正文段落编辑、导出压平为纯文本 |
| 表格单元格内联编辑 | 浮动 `QLineEdit` + 事件过滤（状态机） | 双击单元格（或 `on_cell_edit`）：可见时在单元格上浮编辑框，Enter/失焦提交、Esc 取消、Tab/Shift+Tab 提交并移到右/左一格（越界提示「已是本行最后一列/第一列」）；不可见/无几何时退回 `QInputDialog`（同旧 `simpledialog`）；元信息单元格不可编辑（状态提示「格式提示，无需校阅修改」）；未改动单元格按 `decide` 口径记 `accepted` |
| 自动提交状态机 | `_commit_all_editors(exclude)` / `_has_unsaved_edits` | 翻页 / 接受本页 / 接受当前项（Ctrl+Enter）/ 无法辨认 / 导出 / 关窗前统一提交正文框与表格内联编辑框；改回原样自动 `clear` 旧「已修正」；标「无法辨认」时当前项编辑框内容丢弃、其他元素先提交；旧测试 6 项契约逐项移植 |
| 接受 / 无法辨认 / 撤销 | `accept_page` / `_accept_element` / `mark_illegible` / `clear_current` / `_hotkey_accept_current` | 「接受」不覆盖已修正/已无法辨认项；处理完自动跳下一项待校阅（按页序往后、到底绕回）；状态栏文案沿用旧版（「已跳到下一项待校阅」/「高置信异常已全部处理」） |
| 随机抽查 / 报告 | `on_sample` / `_note_sample` / `_spot_check_summary` | 抽查 N 项（默认 8，随机样本可重复点选）；再点退出回异常列表；修正/接受/无法辨认结论进入 `controller.spot_check` → `OCR校阅报告.json` 的 `spot_check`（错误率 = 修正 ÷ 已核查，无法辨认单列）；统计行与导出窗共用同一口径 |
| 质量线索（本页） | `run_quality_check`（同步）/ `run_quality_check_async`（后台线程 + 队列 + QTimer 100ms） | 复用 `ocr_reader.quality_hints_for_page` / `summarize_quality_hints`；`_ocr_page_lines_for_quality`（PP-OCRv6 行级独立识别）原样复制进 Qt 模块（不 import 旧 Tk 文件）；线索并入待校阅列表（高/低优先级、去重）；按钮期间禁用、完成后恢复；失败只提示不影响主流程 |
| 收藏页签 | `校阅收藏页签.json`（`source_sha256` 校验） | 收藏/取消当前页、点页签跳页、× 移除；按钮文案 `☆ 收藏本页` / `★ 已收藏`；空态提示；排序去重；哈希不符不采用 |
| 视图状态 | `校阅视图状态.json`（`source_sha256` 校验） | 页（在文档页内）/缩放（0.4–2.0）持久化；启动恢复上次位置并提示「已恢复上次位置：第 N 页 · 缩放 X.X」；越界/损坏/哈希不符回默认 |
| 导出 | 两次确认 → `controller.export(outdir)` → 导出完成窗 | 有 `pending_anomalies`：第一次「先回去处理 / 继续导出」（先回去 → 取消导出并跳到首项），继续则第二次「仍然导出 / 取消导出」；确认后写 `OCR校正稿.md`（原子写）/`OCR校阅报告.json`/`OCR校阅记录.json`，`spot_check` 进报告；`ExportResultDialog` 展示统计/抽查结论、校正稿路径、「打开所在目录」；导出与关窗写 `activity_log`（OCR校阅） |
| 热键 | `QShortcut`（WindowShortcut） | `Ctrl+S` 保存本页、`Alt+←/→` 翻页、`Ctrl+Return`/`Ctrl+Enter` 接受当前项（编辑框内可用）；`self._shortcuts` 字典便于测试断言 |
| 主窗拉起切换 | `MainWindow._launch_ocr_review` + `_tool_script` | 默认拉起 `ocr_review_qt.py`（`--md/--pdf/--store/--outdir/--cache-dir` 参数与旧版逐字一致）；`JUANJIAN_TOOL_UI=tk` 回退 `ocr_review_ui.py` |

## 2. 本批修掉的两个问题（旧 Tk 版同源 / Qt 布局特性）

1. **启动时阅读区空白（旧 Tk 版遗留，已用合成样本复现）**：`refresh_items` 选中首项后调 `goto_element`，而 `goto_element` 只在目标元素不在当前页时才 `goto_page → _build_reader`；若首个待校阅异常恰在第 1 页，右侧连续阅读区不会建出来（旧 Tk 版同样 `editors == {}`）。Qt 版用 `_reader_page` 记录已建页，`goto_element` 发现阅读区不是当前页就先提交编辑再 `_build_reader(current_page)`；`_build_reader` 同时刷新页标题。回归测试 `test_initial_reader_built_when_first_anomaly_on_first_page`。
2. **阅读区内容超高时无滚动条且内容被压缩（Qt `QScrollArea` 特性）**：`widgetResizable(True)` 只在滚动区自身/内部 widget 收到 `Resize` 时重算滚动范围，重建内容只发 `LayoutRequest` → 内部 widget 高度停留在旧视口高度，内容被布局压缩、也无滚动条。新增 `_sync_reader_size()`：重建后先 `layout.activate()` 再把内部 widget resize 回视口大小，触发 `updateScrollBars` 按最小高度撑开。回归测试 `test_reader_scrolls_when_content_taller_than_viewport`（长页有滚动条、表格不被压缩、短页滚动条收回）。

## 3. 新增 / 修改文件

- 新增：`ui_qt/ocr_review.py`（`OcrReviewWindow` + `OcrTextEdit`/`ClickableCard`/`ClickableLabel`/`OcrTableWidget`/`ExportResultDialog` + `_ocr_page_lines_for_quality`/`_pil_to_qimage` + `build_parser/build_controller/run_app/main`）、`ocr_review_qt.py`（独立入口）、`tests/test_qt_ocr_review.py`（32 项 Qt 测试）
- 修改：`ui_qt/main_window.py`（`_launch_ocr_review` 走 `_tool_script("ocr_review_qt.py", "ocr_review_ui.py")`）、`tests/test_qt_phase4.py`（脚本名断言 `ocr_review_qt.py` + `JUANJIAN_TOOL_UI=tk` 回退旧 Tk 用例）
- 旧 `ocr_review_ui.py` 与 `tests/test_ocr_review.py` / `test_ocr_editor_commit.py` / `test_ocr_layout.py` 未改，继续作为回退与对照；核心 `ocr_reader.py` / `ocr_review.py` / `ocr_layout.py` 未改

## 4. 测试覆盖（`tests/test_qt_ocr_review.py`，32 项）

- 核心解析：单元格修订保留 HTML 与原始源稿（1 项）
- 表格：`列N` 表头/首行可编辑并导出、4 列表头、宽表横向滚动条 + Shift+滚轮 + 方向映射（3 项）
- 伪表格 / 元信息：伪表格按正文显示并压平导出、元信息只读且导出原样、元信息单元格不可编辑（3 项）
- 内联编辑状态机：Enter/FocusOut/Esc/统一提交、Tab/Shift+Tab 相邻格与越界、不可见回退输入框（3 项）
- 热键 / 接受 / 无法辨认：Ctrl+Enter 接受与统计、接受后跳下一项 + 无法辨认 + 撤销、接受本页保留修正、接受当前项保留修正、无法辨认丢弃当前项编辑框并提交其他（5 项）
- 自动提交：翻页往返保留文本 + 改回原样撤销修正、关窗落盘重开仍在、关窗提交失败确认、导出前提交未保存编辑（4 项）
- 导出：待校阅异常两次确认/取消跳首项/强制继续导出、导出完成窗与打开目录（2 项）
- 随机抽查：模式切换、抽查结论进报告（无抽查不写 `spot_check`）（2 项）
- 质量线索：同步/异步并入列表与状态栏、标记文案与失败提示（2 项）
- 收藏页签 / 视图状态：收藏跳转持久化与哈希校验、页/缩放恢复与越界忽略（2 项）
- 跳页校验、坐标层高亮与降级、阅读区滚动回归、启动阅读区构建回归、CLI 构造与入口脚本（5 项）

## 5. 验证快照

| 门禁 | 结果 |
|---|---|
| `tests.test_qt_ocr_review`（新增 32 项） | 32/32 通过 |
| Qt 测试集合（`test_qt_ui/main_window/phase4/phase4b/entity_review/ocr_review`） | 96/96 通过 |
| `unittest discover -s tests`（全量） | **556 tests OK（0 失败）** |
| `tools/static_checks.py` | 133 个 `.py`，0 问题 |
| `selfcheck.py` | 44 项通过，0 失败 |
| `tools/release_check.py`（repo） | 通过（0 问题） |
| `tools/make_release_matrix.py --check` / `tools/make_hashed_locks.py --check` | 一致 / 121+23 包均有 hash |
| `tools/ui_smoke.py --no-shots`（旧 Tk 工作台） | 19/19 通过 |

- 测试数构成：旧测试 477 + Phase 4 上 20 + Phase 4 下 15 + Phase 5 一 12 + Phase 5 二 32 = **556**。
- 视觉走查（全合成数据：提讯提押证表单 + 伪表格拘留证 + 图像块元信息 + 宽表 + 两页合成原页图 + 合成坐标层）：浅色主窗（左侧异常列表/原页红框定位/右侧段落-表格-伪表格-元信息卡片-滚动条）、随机抽查模式、导出完成窗、深色主题人工检查通过；未触碰真实卷宗，截图临时目录已清理。

## 6. 尚未做 / 下一步

1. **卷宗速查**（`quickfind_ui.py`，约 3000 行，含 `CompareWindow`）迁 Qt：Phase 5 最后一窗（入口参数 `--dir/--pdf.../--state`、FTS5 入库队列/取消/代际、结果片段整条可点、原页定位/缩放、独立对比窗分栏/缩放/跟随/置顶/持久化、校正稿原地编辑、带框截图、状态文件 `quickfind_state.json`）；要点见 `docs/2026-12-30-session-handoff-phase4-5.md` §3.3。
2. **旧 Tk 回退**：`--ui tk`/`JUANJIAN_UI=tk` 整套旧主窗；`JUANJIAN_TOOL_UI=tk` 逐工具回退（主体复核台、OCR 校阅台已接；速查迁完后接）。
3. **真实任务走查**：真实 MinerU 全卷 OCR、真实 PDF 打码、真实 DeTars 候选、真实 OCR 校阅台（真实多页卷宗产物）人工全流程走查；`tools/ui_smoke.py` 目前只覆盖旧 Tk 工作台，Phase 5 后建议补 Qt 主窗/工具窗冒烟或手动清单。
4. **Phase 6 发版收口**（等维护者指令）：Qt/PySide6 第三方组件归属归档、离线包重建、`release_check --profile package`、版本号/发布说明/push。

## 7. 验证命令

```powershell
cd <仓库目录>
git status --short
git log --oneline -4
.\env\Scripts\python.exe -m unittest tests.test_qt_ocr_review
.\env\Scripts\python.exe -m unittest discover -s tests
.\env\Scripts\python.exe tools\static_checks.py
.\env\Scripts\python.exe selfcheck.py
.\env\Scripts\python.exe tools\release_check.py
.\env\Scripts\python.exe tools\ui_smoke.py --no-shots
# 手工体验：主窗拉起 Qt OCR 校阅台 / 旧 Tk 回退
python main.py            # 侧栏「OCR 校阅台」→ 选 Markdown 稿 + 原 PDF
$env:JUANJIAN_TOOL_UI="tk"; python main.py   # 回退旧 Tk 版
```
