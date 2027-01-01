# P2 ② 第八刀：`ui_qt/quickfind.py` 拆成 4 个模块（工程债偿债 Batch 18）

- 日期：2027-01-01
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ②；上一刀 `docs/2027-01-01-p2-large-file-split-desens-output.md`
- 一句话：`ui_qt/quickfind.py` **3,544 → 2,477 行**；按职责拆出 `quickfind_util.py`（277 行 / **35** 名字：19 常量 + 16 纯函数）、`quickfind_view.py`（422 行 / 6 名字：4 小组件 + `PageView` + `render_reading`）、`quickfind_compare.py`（472 行 / 1 名字：`CompareWindow`）；本体只留 `QuickFindWindow` + CLI 入口（`build_parser` / `run_app` / `main`）+ 顶部显式重导出 42 个旧名字（同一对象）。

## 0. 切分方案（先定方案再动手）

依赖分析（AST，按顶层名字算引用）：

| 组 | 原行范围 | 行数 | 对模块级名字的依赖 | 结论 |
|---|---|---:|---|---|
| 常量（`KIND_LABELS` … `BOX_COLOR` / `_REPO_ROOT`） | 41–65 | 25 | — | 归 util |
| 纯函数小工具（`snippet_segments` / `fmt_progress` / 几何 / 颜色 / 图像 / 剪贴板 / oplog / 打开 PDF） | 68–290 | 16 个函数 | **无** | 独立 `quickfind_util.py` |
| 通用小组件 + `PageView` + `render_reading` | 293–690 | 6 个名字 | `BOX_COLOR` / `KIND_LABELS` / `_hex_rgb` / `_pil_to_qimage`（都在 util） | 独立 `quickfind_view.py` |
| `CompareWindow` | 693–1137 | 1 个类 | 常量 + 3 个 util 函数 + `CompareTextEdit`/`PageView`/`render_reading` + `AppButton`/`CheckBox`/`theme` | 独立 `quickfind_compare.py` |
| `QuickFindWindow` + CLI | 1140–3544 | 2,375 + 24 | util + view + `CompareWindow` | 留 `quickfind.py` |

依赖方向（单向、无环）：`quickfind.py → quickfind_compare → quickfind_view → quickfind_util`（+ 各层直接引 util / 核心引擎 `quickfind`）。`quickfind_util` 不碰 Qt 窗口类（只用 `QtGui/QtWidgets` 做图像/剪贴板）；`quickfind_view/compare/util` 都**不 import `ui_qt.quickfind`**。

## 1. 特征快照（拆前生成、拆后原样通过）

新增 `tests/test_qt_quickfind_split_characterization.py` + 夹具 `tests/fixtures/quickfind_split_snapshot.json`（≈15 KB，**拆分前**在原始实现上生成）：

- `helpers`：`_units_width` / `_take_head_units` / `_take_tail_units` / `snippet_segments`（7 例：命中、无命中、空白、重复词、英文大小写、长文、空串）/ `fmt_progress`（9 例）/ `citation_text`（3 例）/ `_parse_geometry` / `_format_geometry` / `_hex_rgb` / `make_hit_crop`（3 例，opaque 像素 sha256）/ `_pil_to_qimage`（尺寸 + 格式 + 像素）；
- `widgets`：`ClickableFrame` / `ResultItem` / `ReadingTextEdit` / `CompareTextEdit` 的控件属性状态；`PageView` 五态（init / placeholder / loading / empty / image，`set_forced_size(360,240)` 固定视口）；
- `compare_window`：`CompareWindow(win)` 的窗口标题 / 最小尺寸 / 尺寸 + `centralWidget` 控件树（与 `test_qt_quickfind_build_characterization.py` 同口径的序列化器：类名 / objectName / 动态属性 / 文案 / 对齐 / 尺寸 / 显隐 / 布局边距·间距·排列·spacer / QSplitter 子件）。

拆后同一测试**逐字相等通过**（夹具未改任何字节）；另有既有的 `quickfind_build_main_snapshot.json`（`_build_main` 控件树）继续看护主窗结构。

## 2. 拆分产物

| 文件 | 行数 | 顶层名字 | 说明 |
|---|---:|---|---|
| `ui_qt/quickfind_util.py` | 277 | **35**（19 常量 + 16 函数） | 常量块（含 `KIND_FILTERS` / `SORT_OPTS` 两个注解赋值）+ 纯函数小工具；import：`os` / `re` / `typing` / `PIL.Image`（+ 函数内 `ImageDraw`）/ `PySide6.QtGui,QtWidgets` / `activity_log` / `paths` / `quickfind`（核心引擎） / `.tool_window_base.get_clipboard` |
| `ui_qt/quickfind_view.py` | 422 | **6** | `ClickableFrame` / `ResultItem` / `ReadingTextEdit` / `CompareTextEdit` / `PageView` / `render_reading`；import：`PIL` / `PySide6` / `quickfind` / `.theme` / `.quickfind_util` |
| `ui_qt/quickfind_compare.py` | 472 | **1** | `CompareWindow`（`__init__(self, app: Any)`——原注解 `"QuickFindWindow"` 在独立模块里会 F821，改 `Any`，行为不变）；import：`PySide6` / `.theme` / `.quickfind_util` / `.quickfind_view` / `.widgets` |
| `ui_qt/quickfind.py` | **2,477** | 4（`QuickFindWindow`、`build_parser`、`run_app`、`main`） | 主窗 + CLI；顶部重导出 `quickfind_util` 35 + `quickfind_view` 6 + `quickfind_compare` 1 = **42 个旧名字**（`quickfind.X is 原子模块.X`） |

- 搬运内容**逐字未改**（注释 / docstring / 顺序）；`quickfind.py` 头部 docstring 补「模块结构」段。
- import 清理：`quickfind.py` 不再用 `re` / `paths` / `oplog` / `ImageDraw` / `get_clipboard` / `CheckBox`（都随对应块搬走或不再被主窗用）。
- 打桩面核对：`mock.patch("ui_qt.quickfind._clipboard" / "copy_image_to_clipboard" / "ModalDialog.confirm" / "os.startfile" …)` 均仍有效（前两者由主窗模块全局名调用；`os.startfile` patch 的是 `os` 模块属性，util 里同一个 `os`；`ModalDialog` 留在主窗）。`from ui_qt.quickfind import CompareWindow / PageView / ClickableFrame …` 靠重导出不变。

## 3. 契约测试

新增 `tests/test_qt_quickfind_modules.py`（3 项，缺 PySide6 时跳过）：
1. 三个原子模块里**自己定义**的全部顶层名字都能在 `ui_qt.quickfind` 找到且同一对象（util ≥30 / view 6 / compare 1）；
2. 三个原子模块的 import 白名单固定（不出现 `ui_qt.quickfind`，无循环）；
3. `ui_qt/quickfind.py` 自有顶层名字恰为 `["QuickFindWindow", "build_parser", "main", "run_app"]`（保证没有实现回流）。

## 4. 验证快照

| 项 | 结果 |
|---|---|
| 特征快照（`test_qt_quickfind_split_characterization`） | 1 test **OK**（拆前生成、拆后原样） |
| quickfind UI 子集（split char + modules + build char + polish widgets + `test_qt_quickfind`） | **55 tests OK**（18.7s） |
| 全量 `tools/test_runner.py --coverage` | **550 tests OK**，ResourceWarning 0（460.1s） |
| 覆盖率 | 整体 **80.84%** ≥ 80、4 模块达标（`coverage_gate.py` 通过）；`quickfind_view.py` 92%、`quickfind_util.py` 90%、`quickfind_compare.py` 84%、`ui_qt/quickfind.py` 83% |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/static_checks.py` | **157 个 `.py` / 0** |
| `tools/debt_report.py` | 生产 **92 文件 38,268 行**；tests 64 文件 17,219 行（550 测试函数）；最大文件：**`ui_qt/main_window.py` 3,243** → `ui_qt/quickfind.py` **2,477** → `desens_extract.py` 2,462 → `quickfind.py` 1,957 → `ui_qt/ocr_review.py` 1,875（`quickfind.py` 不再是最大文件）；≥200 行函数 0、≥100 行 21；`except Exception` 441 不变 |
| CI（master run `53115415316`，`5fb554b`） | success（static + test）：550 tests（773.5s）、`coverage_gate` 整体 **80.81%** ≥ 80（4 模块达标）、隐私门禁 272 文件 0 项 |

## 5. 现状与下一步

- 现最大文件是 `ui_qt/main_window.py` **3,243**（仍超 3 个月 ≤3,000 目标），其次 `ui_qt/quickfind.py` 2,477、`desens_extract.py` 2,462。
- 下一刀候选（Batch 19）：`ui_qt/main_window.py`（3,243；先照本次做法定切分方案 + 特征快照）或 `desens_extract.py`（2,462）二次拆分（scan 层 / 抽取通道）；或 coverage 低分模块（mineru_core 36% / detars_cli 33% / detars_bridge 52% / ocr_review 55%）。
