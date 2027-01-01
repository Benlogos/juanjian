# P2 ② 第十刀：`ui_qt/quickfind.py` 按职责拆成四个混入类（工程债偿债 Batch 20）

- 日期：2027-01-01
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ②；上一刀 `docs/2027-01-01-p2-large-file-split-main-window.md`
- 一句话：`ui_qt/quickfind.py` **2,477 → 184 行**；`QuickFindWindow` 的 117 个方法按职责拆进四个**混入类**——`quickfind_window_shell.py`（722 行，29 方法）、`quickfind_window_library.py`（737 行，30 方法）、`quickfind_window_search.py`（442 行，23 方法）、`quickfind_window_reading.py`（527 行，34 方法）；本体只留 `__init__` 与 CLI 三函数（`build_parser` / `run_app` / `main`），并显式重导出四个混入类（同一对象）。
- **里程碑**：**全仓 >2,000 行的文件只剩 1 个**（`desens_extract.py` 2,462）；最大 UI 文件 `ui_qt/quickfind.py` 2,477 → 184。

## 0. 切分方案（先定方案再动手）

- `ui_qt/quickfind.py` 原本是**一个类** `QuickFindWindow(ToolWindowBase)`（117 方法）+ 顶层 CLI 3 函数 + 顶部重导出块（`quickfind_util` / `quickfind_view` / `quickfind_compare`）。
- 关键前提核对：
  - 全类除 `__init__` 的 `super().__init__(parent)` 外，另有 6 个方法用**零参 `super()`**（`showEvent` / `resizeEvent` / `eventFilter` / `keyPressEvent` / `dragEnterEvent` / `close`）→ 混入类排在 `ToolWindowBase` 之前时，零参 `super()` 沿实例 MRO 解析到 `ToolWindowBase` / Qt 基类，行为不变；
  - 无 `Signal`、无类级属性（类体只有 docstring + 两个 `@staticmethod`：`_clamp_main_split` / `page_caption_text`，随方法搬走）；
  - 所有方法只经 `self.*` 访问实例状态 → **混入可行**。
- 用 `symtable` 对 117 个方法按原文件分区（`# ---` 段注释）分组并求每组 free globals：

| 组 | 方法数 | 内容 | 去向 |
|---|---:|---|---|
| SHELL | 29 | 状态文件（`_load_state` / `_save_state` / `_schedule_save_state`）、构建（`_build` / `_build_topbar` / `_build_statusbar` / `_build_empty` / `_refresh_recent` / `_show_empty` / `_build_main` / `_build_main_left` / `_build_main_mid` / `_build_main_right`）、三栏比例（`_clamp_main_split` / `_apply_main_split` / `_on_main_splitter_moved` / `set_main_split`）、键盘·主题·拖放（`showEvent` / `resizeEvent` / `_style_reading` / `_refresh_theme` / `_bind_keys` / `eventFilter` / `keyPressEvent` / `dragEnterEvent` / `dropEvent`）、消息循环与关闭（`_on_poll` / `closeEvent` / `close`） | `quickfind_window_shell.py`（`QuickFindWindowShellMixin`） |
| LIBRARY | 30 | 库管理（`open_library` / `_reload_docs` / `on_refresh` / `_stale_index_plan` / `_rebuild_stale_indexes` / `_open_pdfs` / `_on_drop_files` / `_sync_root_combo` / `_close_con` …）、入库任务（`enqueue_ingest` / `_ingest_worker` / `_drain_queue` / `_refresh_jobs_ui` / `_cancel_all_jobs` / `_cancel_current` / `wait_jobs` …） | `quickfind_window_library.py`（`QuickFindWindowLibraryMixin`） |
| SEARCH | 23 | 检索（`run_search` / `_near_probe` / `_attach_near_banner` / `_render_near_suggestions` / `_adopt_near` / `find_next`）、结果分页与选择（`_render_result_page` / `_update_pager` / `_turn_page` / `_build_result_item` / `_paint_result_item` / `_move_selection` / `_on_result_click` / `_on_result_key` …） | `quickfind_window_search.py`（`QuickFindWindowSearchMixin`） |
| READING | 34 | 预览里直接校正稿（`begin_edit_reading` / `save_reading_edits` / `_confirm_leave_edit` / `toggle_edit_reading` …）、选中命中与原页（`select_hit` / `_show_page` / `page_image` / `boxes_for` / `flip_page` / `zoom_*` …）、复制/打开（`copy_selection` / `copy_hit_image` / `open_pdf_reader` …）、对比窗（`compare_alive` / `open_compare`） | `quickfind_window_reading.py`（`QuickFindWindowReadingMixin`） |
| INIT | 1 | `__init__` | 留在 `ui_qt/quickfind.py` |

- 依赖方向（单向）：`quickfind.py → 四混入`；**四个混入之间零互相 import**（跨组调用全部走 `self.*`）；都不 import `ui_qt.quickfind`（只 `import quickfind as qf` 核心引擎）。
- 方法体**逐字未改**：切块脚本按 AST 行区间（含 `@staticmethod` 装饰器行与块内注释）搬运，首末行断言 + 搬后 `ast.dump` 全量比对 116 个方法 + `__init__` + CLI 3 函数全等。
- 导入按每组「`symtable` global 引用 + 注解名」重建，import 白名单由契约锁定：
  - shell（10）：`.` / `.quickfind_util` / `.quickfind_view` / `.widgets` / `PySide6` / `__future__` / `os` / `quickfind` / `secure_store` / `typing`
  - library（12）：`.` / `.quickfind_util` / `.widgets` / `PySide6` / `__future__` / `os` / `page_cache` / `queue` / `quickfind` / `threading` / `time` / `typing`
  - search（8）：`.` / `.quickfind_util` / `.quickfind_view` / `.widgets` / `PySide6` / `__future__` / `quickfind` / `typing`
  - reading（13）：`.` / `.quickfind_compare` / `.quickfind_util` / `.quickfind_view` / `.widgets` / `PIL` / `PySide6` / `__future__` / `fsutil` / `ocr_layout` / `os` / `quickfind` / `typing`
- 打桩面（测试同步更新）：
  - `tests/test_qt_quickfind.py`：6 处 `ui_qt.quickfind.ModalDialog.confirm` → `ui_qt.widgets.ModalDialog.confirm`（`mock.patch` 改的是类对象属性，`ModalDialog` 仍是 `widgets` 里同一个类）；`ui_qt.quickfind._clipboard` → `ui_qt.quickfind_window_reading._clipboard`（`_clipboard_instance` 搬到 reading）；`ui_qt.quickfind.copy_image_to_clipboard` → `ui_qt.quickfind_window_reading.copy_image_to_clipboard`（`copy_hit_image` 搬到 reading）。
  - `ui_qt.quickfind.os.startfile`：**不用改**（patch 的是 `os` 模块属性；`quickfind.py` 的 `__init__` 仍 `import os`，`ui_qt.quickfind.os` 可解析）。
  - `tests/test_tool_window_base.py`：`_on_poll` 断言从 `QuickFindWindow.__dict__` 改为 `QuickFindWindowShellMixin.__dict__` + `QuickFindWindow._on_poll is QuickFindWindowShellMixin._on_poll`。

## 1. 特征快照（拆前已存在、拆后原样通过）

沿用 Batch 18 的两份行为快照测试，**夹具零改动**、拆后逐字相等通过：

- `tests/test_qt_quickfind_build_characterization.py`：真实构建 `QuickFindWindow`，锁 `_build_main` 三栏控件树 + 40 个属性绑定 + QSplitter 三栏顺序（`tests/fixtures/quickfind_build_main_snapshot.json`）。
- `tests/test_qt_quickfind_split_characterization.py`：helpers 输出 / 4 个小组件 + `PageView` 五态 / `CompareWindow` 控件树（`tests/fixtures/quickfind_split_snapshot.json`）。

## 2. 契约测试

新增 `tests/test_qt_quickfind_window_modules.py`（3 项，缺 PySide6 跳过）：

1. 四个混入类方法数（shell 29 / library 30 / search 23 / reading 34）、都在 `QuickFindWindow.__mro__` 中、每个方法 `hasattr(QuickFindWindow, name)`、混入类与 `ui_qt.quickfind.<Mixin>` 同一对象；`QuickFindWindow` 类体只含 `__init__`；`29+30+23+34+1 = 117`。
2. 四个混入模块 import 白名单固定，且不 import `ui_qt.quickfind` / `.quickfind`。
3. `ui_qt/quickfind.py` 自有顶层定义只剩 `["QuickFindWindow", "build_parser", "main", "run_app"]`。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 逐字搬运（`ast.dump` 全量比对） | 116 方法 + `__init__` + CLI 3 函数**全等** |
| 特征快照（build + split characterization） | 2 tests **OK**（夹具零改动） |
| 契约（`test_qt_quickfind_window_modules` + `test_qt_quickfind_modules`） | 6 tests **OK** |
| 触及 `QuickFindWindow` 的子集（`test_qt_quickfind` / 两特征 / 两 modules / `test_qt_polish_widgets` / `test_tool_window_base` / `test_qt_phase4` / `test_qt_phase4b` / `test_review2_qt_regressions`） | **118 tests OK**（140.3s） |
| `tools/qt_smoke.py` | **37/37**（quickfind 9/9） |
| 全量 `tools/test_runner.py --coverage` | **557 tests OK**，ResourceWarning 0（462.1s） |
| 覆盖率 | 整体 **80.92%** ≥ 80、`coverage_gate.py` 通过（4 模块达标）；`ui_qt/quickfind.py` 93%（仅剩 CLI 入口 7 行未覆盖）、`quickfind_window_shell` 90% / `library` 84% / `search` 82% / `reading` 73% |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/static_checks.py` | **167 个 `.py` / 0** |
| `tools/check_sensitive_content.py` | 281 文件 / 0 项 |
| `tools/debt_report.py` | 生产 **99 文件 38,522 行**；tests 67 文件 17,667 行（**557 测试函数**）；Top：`desens_extract.py` **2,462** → `quickfind.py` 1,957 → `ui_qt/ocr_review.py` 1,875 → `ui_qt/entity_review.py` 1,525 → `redact_scan.py` 1,450 → `mineru_core.py` 1,244 → `ui_qt/dialogs.py` 1,102 → `main_window_desens.py` 1,054 → `main_window_shell.py` 1,051 → `entity_resolution.py` 979；`ui_qt/quickfind.py` 184 已跌出；≥200 行函数 0、≥100 行 21；`except Exception` 441 不变 |
| CI（master run `53135055824`，`7b7942b`） | **success**（static 41s / test 13m52s）：557 tests（730.3s，ResourceWarning 0）、`coverage_gate` 整体 **80.89%** ≥ 80（4 模块达标）、static 167 py / 0、ruff 0、敏感门禁 286 文件 / 0 项、release_check(repo) 0 项 |

## 4. 现状与下一步

- **≤2,000 长期目标**：全仓只剩 `desens_extract.py`（2,462）一个超标；`ui_qt/quickfind.py` 2,477 → **184**。
- 下一刀候选（Batch 21）：`desens_extract.py` 二次拆（scan 层 / 抽取通道）；或 coverage 低分模块（`mineru_core` 36% / `detars_cli` 33% / `detars_bridge` 52% / `ocr_review` 55%；新拆 `quickfind_window_reading` 73%、`search` 82%、`library` 84%）；`--tighten` 仍为 floor(80.92)=80。
- 其余待办不变：P3 `except Exception` 441 分类、P4 `perf_bench`、P5 法务/依赖演练、真实卷宗走查、未发版提醒（`O:\release\` 离线包仍是 v0.12.0 基线）。
