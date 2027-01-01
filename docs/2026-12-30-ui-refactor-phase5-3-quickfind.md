# 卷见 UI 重构 Phase 5（三）：卷宗速查迁 Qt（Phase 5 收尾）

- 日期：2026-12-30
- 前置：Phase 5（一）主体复核台、Phase 5（二）OCR 校阅台已迁 Qt（`docs/2026-12-30-ui-refactor-phase5-1-entity-review.md`、`docs/2026-12-30-ui-refactor-phase5-2-ocr-review.md`）
- 策略：按计划逐窗迁移——本批把 **卷宗速查** 独立迁到 Qt（Phase 5 三个工具窗全部完成）；旧 Tk `quickfind_ui.py` 保留，主窗默认拉起新 Qt 版，设 `JUANJIAN_TOOL_UI=tk` 可回退旧 Tk 版（至少保留一个发布周期）
- 版本仍 `v0.10.0`（未升版本、未重新打包、未 push）

## 1. 本批交付

| 项 | 实现 | 说明 |
|---|---|---|
| Qt 卷宗速查主窗 | `ui_qt/quickfind.py`（`QuickFindWindow`） | 独立 `QMainWindow`（原生标题栏，1360×860，最小 1040×660）；顶栏（品牌 + 当前卷宗下拉 + 打开文件夹/打开 PDF/刷新 + 索引信息）+ 空态页 / 三栏主区（`QStackedWidget` 切换）+ 状态栏；复用 `ui_qt/theme` 与 `widgets`（AppButton/Card/CheckBox/Input/ModalDialog） |
| 独立进程入口 | `quickfind_qt.py` | 命令行参数与旧 `quickfind_ui.py` 完全一致：`--dir <案卷目录> --pdf <PDF 可多次> --state <状态文件>`；默认状态文件仍为仓库根 `home/quickfind_state.json`（与旧脚本目录 home 等价）；`build_parser/run_app/main`，走 `ui_qt.app.create_application` |
| 状态文件（DPAPI） | `secure_store.read_json/write_json` | 键与旧版完全一致：`recent_roots`（最多 5）、`geometry`（WxH 串，兼容旧 Tk `WxH+X+Y` 解析）、`compare_geometry`、`compare_split`、`compare_zoom`、`compare_follow`、`compare_topmost`；读写与旧 Tk 互认 |
| 空态 / 打开库 / 最近卷宗 | 空态卡片 + 最近列表 | 「把 PDF 或整个案卷文件夹拖到这里」卡片（打开文件夹/打开 PDF）；最近打开的卷宗（已索引/未索引、点击秒开走已有索引）；空态不建库、不解析 |
| 拖放 / 入库队列 | 原生 `dragEnterEvent/dropEvent` + `queue.Queue` + QTimer 100ms | 拖入回调只 `put` 队列不碰控件；worker 线程跑 `qf.ingest_pdf`（`parse_fn` 注入、进度回调、单卷失败不拖垮队列）；任务入队即绑定库快照（root / index_path）；`_lib_gen` 代际 + `_cancel_all_jobs(timeout=5)`：切库/关窗先取消旧任务并等 worker 退出，旧库任务不会写进新库；进度卡（当前/总数、取消当前解析、每卷进度条与 `fmt_progress` 文案、失败卡片与「清除失败项」、全部成功自动收起）；第二次入库同 PDF 跳过（已入库） |
| 检索与过滤 | 左栏（检索框/卷/类型/排序/命中列表/分页） | 引擎沿用 `qf.search`（doc_ids / kinds / sort / page_min / page_max）；`extract_page_range` 页码范围语法（`p:2`、`p:3-5`、`页：5-3` 等）；命中/未命中/空查询/未建索引状态文案与旧版同口径；`meta_label` 显示命中数/模式/耗时/页码限定/近似写法；分页每页 20 条（`_result_page` / `_result_page_start` / `_result_widgets`），翻页保留选中上下文 |
| 结果条目 | `ResultItem`（整行可点）+ 高亮片段 | 片段用 `snippet_segments`（命中词 `ACCENT_SOFT` 底 + `ACCENT` 字加粗，普通片段 `TEXT_SECONDARY`）；**普通片段与高亮词都 `WA_TransparentForMouseEvents`**，点整行任意位置都落到 `ResultItem` 上（修掉旧 Tk「只给高亮词绑点击」同源问题）；卷名/P 页码/类型 chip；选中行左侧强调条 + `ROW_SELECTED` 底；`ResultItem` 支持 ↑↓←→ 键（上下选结果、左右翻原页）；`_move_selection` / `find_next`（F3/Shift+F3 循环） |
| 摘录阅读区 | `ReadingTextEdit`（只读 `QTextEdit`） | `render_reading`：命中块淡黄底（`HIT_BG`）、标签行琥珀粗体、查询词 `ACCENT_SOFT` 底 + `ACCENT` 字加粗（最多 40 处），滚到第一处命中；可拖选复制、自定义右键菜单（复制选中/复制这句话/复制引用；编辑模式：保存到校正稿（Ctrl+S）/取消校正（Esc））；`reading_matches` 暴露高亮词列表 |
| 原页显示 | `PageView`（`QScrollArea` + `QLabel`） | 复用 `qf.PageImageCache` / `PageImageCache.render`（缓存路径、缩放档位 `SCALE_BUCKETS=(1.4,2.0,2.8)` 不变）；「正在载入原页，请稍候…」即时提示（`show_loading`，状态栏同步，载入完恢复原状态）；PIL 等比适应 + 琥珀框（`BOX_COLOR=(245,158,11)`，块级 0–1 bbox）；`locate_hit` 命中框/整表框/模糊对齐与「对不上不画框」的 caption 文案沿用旧版；`show_placeholder/show_empty` 占位；`fit_size/image_size` 供测试与缩放判断 |
| 翻页 / 清晰度 / 复制 / 打开 | `flip_page` / `zoom_in/out/fit` / 复制 / `open_pdf_reader` | 翻页夹取 1..pages；清晰度档位 ×1.4/×2.0/×2.8（状态「原页清晰度档位：×N」）；复制选区（`copy_selection`，含对比窗左栏）/ 这句话 / 引用（`citation_text`）；带框截图 `make_hit_crop` + `copy_image_to_clipboard`（Qt 剪贴板，缓存 `QClipboard` 包装防 GC 清空剪贴板）；`_open_pdf_at_page`（`#page=N`，不支持回退只开文档） |
| 预览直接改校正稿 | `begin_edit_reading` / `save_reading_edits` / `cancel_edit_reading` | 编辑框可改（边框变 `ACCENT`、按钮变「保存到校正稿」+「取消校正」）；保存按 `\n\n` 块对齐 → 校验 `md_sha256`、块 kind 只允许 para/qa（表格行拒绝并提示）、索引块文本一致 → `qf.apply_preview_edits` → 原稿不改、写 `校阅/<名>/导出/OCR校正稿.md`（已有校正稿未刷新时拒绝覆盖）→ `qf.index_document(force=True, source="corrected")` 重建本卷索引 → 重跑搜索；无改动/块分隔被改/原 PDF 不在/索引过期等均有提示；切换命中/搜索/关窗前 `_confirm_leave_edit`（`ModalDialog.confirm`） |
| 近似错字（v1.2） | `_near_probe` / `_attach_near_banner` / `_suggest_near` / `_adopt_near` | 部分匹配时结果区顶部横幅「部分匹配 · 稿里可能是「…」+ 按此重搜」；0 命中时列出近似写法与命中条目，点击/按钮重搜；`near_suggest` 属性保留 |
| 独立对比窗（Ctrl+P） | `CompareWindow(QMainWindow)` + `PageView` | 左原文（`CompareTextEdit` 只读富文本 + 选区复制 + 右键菜单）+ 右原页（标题/页码、适应/−/百分比/＋、`PageView`、caption、上一页/下一页）；**默认左 45% / 右 55%**（`DEFAULT_COMPARE_SPLIT=0.45`，`QSplitter` 可拖、夹取 0.28–0.72、`compare_split` 持久化）；**整体缩放** `ZOOM_BUCKETS=(0.75,1.0,1.25,1.5,1.75,2.0,2.5,3.0)` 左文字号 + 右原页同步、Ctrl+滚轮（左栏/原页任意位置）、Ctrl+=/−/0、缩放保持视口中心、`compare_zoom` 持久化；**跟随主窗**（`compare_follow`）/ **置顶**（`compare_topmost`，`WindowStaysOnTopHint`）持久化；放大后原页滚动条 + Shift+滚轮横滚 + 拖拽平移（`PageView` 鼠标事件过滤）；单实例（再按 Ctrl+P 聚焦并同步当前命中）；Esc 关闭；关闭不影响主窗并保存 `compare_geometry` |
| 主题即时重绘 | `_refresh_theme` / `PageView.refresh_theme` | QTextEdit 字符格式不跟随 QSS：主题切换后重刷阅读框底色/边框、按新 token 重排命中高亮与结果条目；`PageView` 重刷底色/占位色并按新主题重绘原页；对比窗左栏同步重排 |
| 热键 | `QShortcut`（WindowShortcut） | Ctrl+P 对比窗、Ctrl+O 打开文件夹、Ctrl+Shift+C 复制引用、F5 刷新、F3/Shift+F3 下一个/上一个、Ctrl+S 保存校正稿（编辑模式）、Esc 取消校正（编辑模式）；输入框 ↓ 进结果列表；窗口级 ↑↓ 选结果、←→ 翻原页 |
| 主窗拉起切换 | `MainWindow._launch_quickfind` + `_tool_script` | 侧栏「卷宗速查」与命令面板「卷宗速查」共用入口：默认拉起 `quickfind_qt.py`（无参数）；`JUANJIAN_TOOL_UI=tk` 回退 `quickfind_ui.py` |

## 2. 踩坑与处理（Qt 迁移特有）

1. **`QClipboard` 临时包装被 GC 后 Windows 剪贴板被清空**：`QApplication.clipboard()` 每次返回新包装；不持有引用时 `setText` 后内容会被清掉（自动化/沙箱里也观察到系统剪贴板被外部占用时 `setText` 静默失败）。模块级 `_clipboard()` 把包装缓存到 `app._jj_clipboard`；测试用内存剪贴板替身验证「写入内容 + 状态提示」契约。
2. **旧 Tk 的 `MATCH_BG/MATCH_FG` 在 Qt 主题里没有对应 token**：统一改用 `ACCENT_SOFT` 底 + `ACCENT` 字（浅/深色对比度已在 `test_qt_ui` 守卫）。
3. **`PageView` 构造期 `setStyleSheet` 会触发 `eventFilter`**：`_label` 等属性须在安装事件过滤前初始化并加 `getattr` 守卫。
4. **窗口隐藏时布局未激活**：对比窗测试里 `open_compare` 若 patch 掉 `show()`，`QScrollArea` 视口尺寸/滚动条范围不会计算；缩放/滚动断言前用 `WA_DontShowOnScreen` + `show()` 离屏映射，或给 `PageView.set_forced_size(w,h)`（与旧 Tk 测试 `_canvas_user_set` 同口径）。
5. **Qt 滚轮事件发给 viewport 才进 `wheelEvent`**：`QAbstractScrollArea` 子类（`CompareTextEdit`、`PageView`）的 `wheelEvent` 由 `viewportEvent` 转发，测试与真实事件都应发给 `widget.viewport()`。
6. **主题切换下 `QTextEdit`/自绘区不跟随 QSS**：新增 `ReadingTextEdit._theme_callback` 与 `PageView.refresh_theme()`，主窗/对比窗 `_refresh_theme` 防重入（`_theme_refreshing`）。
7. **`page_view` 命名冲突**：窗口原页控件占 `self.page_view`（`PageView`），取原页图的方法命名为 `page_view_data()`（与旧 Tk `QuickFindApp.page_view` 同返回值）。
8. **`ClickableFrame.mousePressEvent` 不调 `super()`**：避免无显示/合成事件下依赖真实 `QMouseEvent`（同时消除 PySide6 弃用告警）。

## 3. 新增 / 修改文件

- 新增：`ui_qt/quickfind.py`（`QuickFindWindow` + `CompareWindow` + `PageView` + `ReadingTextEdit`/`CompareTextEdit` + `ClickableFrame`/`ResultItem` + 纯函数 `snippet_segments`/`fmt_progress`/`citation_text`/`make_hit_crop`/`copy_image_to_clipboard`/`render_reading`/`_default_state_path` + `build_parser/run_app/main`）、`quickfind_qt.py`（独立入口）、`tests/test_qt_quickfind.py`（29 项 Qt 测试）
- 修改：`ui_qt/main_window.py`（`_launch_quickfind` 走 `_tool_script("quickfind_qt.py", "quickfind_ui.py")`，侧栏与命令面板两处入口统一）、`tests/test_qt_phase4.py`（新增 `test_quickfind_launch_qt_and_tk_fallback`：默认 Qt + 命令面板 + `JUANJIAN_TOOL_UI=tk` 回退）
- 旧 `quickfind_ui.py` 与 `tests/test_quickfind*.py` 未改，继续作为回退与对照；核心 `quickfind.py` / `ocr_layout.py` 未改

## 4. 测试覆盖（`tests/test_qt_quickfind.py`，29 项 + 主窗 1 项）

- 主流程：空态→打开库入库→搜索→摘录/高亮/原页占位；过滤/排序/未命中/空查询；键盘选择与复制（选区/这句话/引用）；对比窗跟随/固定/置顶/单实例/关闭与状态；对比窗默认比例与上下限；载入原页即时提示；整行可点（含普通片段透明事件）；入库失败卡与清除；二次入库跳过与跨目录切库；拖放只入队；PDF 阅读器 `#page` 与回退；状态持久化与最近库秒开；分页与选中上下文；热键注册；CLI 与入口脚本；构造参数 `root_dir` 自动开库
- 坐标层/原页：琥珀框/翻页/清晰度档位/整表框；窗口映射后不循环重绘；对比窗原页与跟随同步；对比窗缩放（左文字号/右原页同步、Ctrl+滚轮、普通滚轮滚原页、上下限、适应还原、持久化恢复）
- 校正稿：保存→写 `OCR校正稿.md`→重建索引（原稿不变）；取消不写；编辑模式切换/关窗确认
- 带框截图：成功/失败状态；纯函数（`snippet_segments`/`fmt_progress`/`citation_text`/`make_hit_crop`）
- v1.2：页码范围语法、近似错字提示与采用、F3 循环
- 切库隔离：旧 worker 取消、任务绑定库快照、旧库任务不写新库
- 主窗入口：`test_qt_phase4.test_quickfind_launch_qt_and_tk_fallback`

## 5. 验证快照

| 门禁 | 结果 |
|---|---|
| `tests.test_qt_quickfind`（新增 29 项） | 29/29 通过 |
| `unittest discover -s tests`（全量） | **586 tests OK（0 失败）** |
| `tools/static_checks.py` | 136 个 `.py`，0 问题 |
| `selfcheck.py` | 44 项通过，0 失败 |
| `tools/release_check.py`（repo） | 通过（0 问题） |
| `tools/make_release_matrix.py --check` / `tools/make_hashed_locks.py --check` | 一致 / 121+23 包均有 hash |
| `tools/ui_smoke.py --no-shots`（旧 Tk 工作台） | 19/19 通过 |

- 测试数构成：旧测试 477 + Phase 4 上 20 + Phase 4 下 15 + Phase 5 一 12 + Phase 5 二 32 + Phase 5 三 29 + 主窗速查入口 1 = **586**。
- 视觉走查（全合成数据：两份合成 PDF/合成 3 页原页图 + 合成坐标层）：空态、主窗搜索（浅/深色）、表格行命中整表琥珀框、对比窗默认与 150% 缩放、校正模式人工检查通过；修掉深色主题阅读框/原页区不跟随主题与右栏页标题重叠两处显示问题；未触碰真实卷宗，截图临时目录已清理。

## 6. Phase 5 完成状态 / 下一步（Phase 6）

1. **Phase 5 三工具窗全部迁 Qt**：主体复核台（`entity_review_qt.py`）、OCR 校阅台（`ocr_review_qt.py`）、卷宗速查（`quickfind_qt.py`）；主窗默认均拉起 Qt 版，`JUANJIAN_TOOL_UI=tk` 逐工具回退旧 Tk 版，`--ui tk`/`JUANJIAN_UI=tk` 整套旧主窗回退仍保留（至少保留一个发布周期）。
2. **真实任务走查**（建议维护者亲自跑 `python main.py`）：真实 MinerU 全卷 OCR、真实 PDF 打码、真实 DeTars 候选、三个工具窗真实卷宗走查（OCR 校阅台真实多页产物、卷宗速查真实案卷入库/检索/对比窗/改校正稿）。
3. **Phase 6 发版收口**（严格等维护者指令）：Qt/PySide6 第三方组件归属归档（Qt 内含组件逐项）、离线包重建（含 PySide6）、`tools/release_check.py --profile package`、版本号/发布说明/push、`tools/ui_smoke.py` 补 Qt 主窗/工具窗冒烟或手动清单。

## 7. 验证命令

```powershell
cd <仓库目录>
git status --short
git log --oneline -4
.\env\Scripts\python.exe -m unittest tests.test_qt_quickfind
.\env\Scripts\python.exe -m unittest discover -s tests
.\env\Scripts\python.exe tools\static_checks.py
.\env\Scripts\python.exe selfcheck.py
.\env\Scripts\python.exe tools\release_check.py
.\env\Scripts\python.exe tools\ui_smoke.py --no-shots
# 手工体验：主窗拉起 Qt 卷宗速查 / 旧 Tk 回退
python main.py            # 侧栏「卷宗速查」或命令面板
$env:JUANJIAN_TOOL_UI="tk"; python main.py   # 回退旧 Tk 版
```
