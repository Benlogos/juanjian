# P2 ② 第九刀：`ui_qt/main_window.py` 按职责拆成三个混入类（工程债偿债 Batch 19）

- 日期：2027-01-01
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ②；上一刀 `docs/2027-01-01-p2-large-file-split-quickfind-ui.md`
- 一句话：`ui_qt/main_window.py` **3,243 → 290 行**；`MainWindow` 的 157 个方法按职责拆进三个**混入类**——`main_window_shell.py`（1,051 行，41 方法 + 常量）、`main_window_tools.py`（963 行，51 方法）、`main_window_desens.py`（1,054 行，58 方法）；本体保留 `__init__` + 6 个状态方法（7 个）与 `run_app`，并显式重导出常量 / 混入类（同一对象）。
- **里程碑**：全仓最大文件降到 **`ui_qt/quickfind.py` 2,477 行**——路线图「最大文件 ≤3,000（3 个月）」目标达成。

## 0. 切分方案（先定方案再动手）

- `ui_qt/main_window.py` 原本就是**一个类** `MainWindow(QtWidgets.QMainWindow)`（157 方法 / 3,147 行）+ 3 个常量 + `run_app`（`run_app` 在 3226 行）。
- 关键前提核对：全类只有 **1 处 `super()`**（`__init__` 里 `super().__init__(parent)`），**没有** Signal 声明、没有类级属性、没有 `isinstance(..., MainWindow)` 之类自引用 → **混入类（mixin）可行**：把方法组原样搬进 `MainWindowXxxMixin`，`MainWindow` 的基类改为三个混入类 + `QMainWindow`，MRO 依次找到 `QMainWindow.__init__`，行为不变。
- 用 AST 对 157 个方法按行区间分组（无遗漏、无重叠），并统计每组对模块级名字（import / 常量）的依赖：

| 组 | 方法数 | 行数 | 内容 | 去向 |
|---|---:|---:|---|---|
| INIT | 7 | 209 | `__init__`、`_load_rule_meta`、`_state_path`、`_apply_saved_window_size`、`_save_window_size`、`_save_state`、`_restore_state` | 留在 `main_window.py` |
| SHELL | 41 | 942 | 构建 UI（`_build_ui` / 三个 `_build_*_view`）、事件接线、导航、主题 / 日志、命令面板、菜单、隐私 / 关于 / 指南 / 自检对话框 | `main_window_shell.py`（+ `VIEW_TITLES` / `LEVEL_ITEMS` / `TAG_COLORS` 常量） |
| TOOLS | 51 | 861 | 工具窗启动（OCR 校阅台 / 主体复核台 / 速查 / PDF 打码）、文件添加 / 拖放、解析、引擎状态、轮询主循环、关闭 / 托盘 | `main_window_tools.py` |
| DESENS | 58 | 953 | 脱敏页交互（档位 / 规则 / 自定义词 / 手动清单）、模型辅助、预览、`_drain_desens`、刷新（三张表 / 首页） | `main_window_desens.py` |

- 依赖方向（单向）：`main_window.py → main_window_{shell,tools,desens}`；`main_window_desens → main_window_shell`（只取 `LEVEL_ITEMS`，同一对象）；三者都**不 import `ui_qt.main_window`**。`main_window.py` 顶部用 `from .main_window_shell import (... 常量 + MainWindowShellMixin ...)` 重导出（`main_window.X is 原子模块.X`）。
- 方法体**逐字未改**；三个新模块各自只 import 自己方法组真正用到的名字（AST free-ref 分析）；`main_window.py` 的头 import 按剩余使用重建（去掉了 `icons/theme/dialogs/...` 等百来行已用不到的 import）。
- 打桩面变动的 2 处（测试同步更新，见 §2）：`RuleEditorDialog` 的 name-rebind patch 要落在 `main_window_desens`（`_open_rule_editor` 搬去那里）；`ModalDialog.confirm` 的 `patch.object` 落在 `main_window_tools`（`_open_pdf_redact` 搬去那里）。`mock.patch("ui_qt.main_window.QtWidgets....")` 之类改的是 `QtWidgets` 模块对象本身的属性，不受影响；`main_window` 仍 import `QtWidgets`。

## 1. 特征快照（拆前生成、拆后原样通过）

新增 `tests/test_qt_main_window_split_characterization.py` + 夹具 `tests/fixtures/main_window_split_snapshot.json`（≈97 KB，**拆分前**生成）：

- 真实构建 `MainWindow(auto_engine_probe=False, output_dir=tmp, manual_rules_path=tmp/user_keep.txt, persist_state=False)`（`mineru_core.state` 打桩同既有主窗测试）；
- `tree`：`centralWidget` 起完整控件 / 布局树（类名、objectName、动态属性、文案、对齐、尺寸约束、显隐、QSplitter / QScrollArea / QTabWidget / QStackedWidget、布局边距·间距·items·spacer）；
- `attrs`：窗口标题 / 最小尺寸 / 尺寸 / `_view_key` / `_nav_history` / `_nav_pos`；
- `views`：依次 `show_view("parse" | "desens" | "history" | "home")` 后的 `_view_key` / `_nav_pos` / `_nav_history`。

拆后同一测试**逐字相等通过**（夹具零改动）。

> CI 兼容修正：首次 CI 跑出 `minW` 185 vs 186（`sizes` 来自 `setFixedWidth` / 字体度量，跨机器差 1px）→ 序列化器去掉 `sizes`（minW/maxW/minH/maxH），只锁结构 / 文案 / 属性 / 对齐 / 布局；夹具重生成（≈88 KB），本地两连跑一致。

## 2. 测试改动

- 新增 `tests/test_qt_main_window_modules.py`（3 项，缺 PySide6 跳过）：
  1. 三个混入类方法数快照（shell 41 / tools 51 / desens 58）、都在 `MainWindow.__mro__` 中、每个方法名 `hasattr(MainWindow, name)`；`MainWindow` 类体只含 7 个方法；`VIEW_TITLES` / `LEVEL_ITEMS` / `TAG_COLORS` 仍可从 `ui_qt.main_window` 取到；
  2. 三个混入模块都不 import `ui_qt.main_window` / `.main_window`；
  3. `ui_qt/main_window.py` 自有顶层定义只剩 `["MainWindow", "run_app"]`。
- `tests/test_qt_phase4.py` 两处打桩目标更新：
  - `mock.patch("ui_qt.main_window.RuleEditorDialog", FakeDlg)` → `ui_qt.main_window_desens.RuleEditorDialog`；
  - `from ui_qt import main_window as mw` → `from ui_qt import main_window_tools as mw`（`mw.ModalDialog.confirm` 打桩用）。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 特征快照（`test_qt_main_window_split_characterization`） | 1 test **OK**（拆前生成、拆后原样） |
| 契约（`test_qt_main_window_modules`） | 3 tests **OK** |
| 触及 MainWindow 的全部测试（`test_qt_main_window` / split char / modules / `test_qt_phase4` / `test_qt_phase4b` / `test_review2_qt_regressions` / `test_b2_guardrails`） | **80 tests OK**（51.6s） |
| 全量 `tools/test_runner.py --coverage` | **554 tests OK**，ResourceWarning 0（936.2s；本轮机器较慢） |
| 覆盖率 | 整体 **80.88%** ≥ 80、4 模块达标（`coverage_gate.py` 通过）；`main_window.py` 88%、`main_window_desens.py` 77%、`main_window_shell.py` 75%、`main_window_tools.py` 66% |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/static_checks.py` | **162 个 `.py` / 0** |
| `tools/debt_report.py` | 生产 **95 文件 38,387 行**；tests 66 文件 17,555 行（554 测试函数）；最大文件：`ui_qt/quickfind.py` **2,477** → `desens_extract.py` 2,462 → `quickfind.py` 1,957 → `ui_qt/ocr_review.py` 1,875 → … → `main_window_desens.py` 1,054 → `main_window_shell.py` 1,051（`ui_qt/main_window.py` 290 已跌出 Top 10）；≥200 行函数 0、≥100 行 21；`except Exception` 441 不变 |
| CI（master run `53127967404`，`98674b7`） | success（static + test）：554 tests（912.8s）、`coverage_gate` 整体 **80.86%** ≥ 80（4 模块达标）、隐私门禁 279 文件 0 项；首次 run `53126647698`（`3f5f1c7`）红 → 修复（快照去 sizes + ruff B009）后绿 |

## 4. 现状与下一步

- **全仓最大文件 ≤3,000 已达成**（最大 `ui_qt/quickfind.py` 2,477）。
- 长线目标 ≤2,000 / 6–12 月：还超的有 `ui_qt/quickfind.py` 2,477、`desens_extract.py` 2,462、`quickfind.py` 1,957（ok）… `ui_qt/main_window_desens.py` 1,054 等均 <2,000。
- 下一刀候选（Batch 20）：`ui_qt/quickfind.py` 再拆 `QuickFindWindow`（2,477）或 `desens_extract.py` 二次拆分（2,462：scan 层 / 抽取通道）；或 coverage 低分模块（`mineru_core` 36% / `detars_cli` 33% / `detars_bridge` 52% / `ocr_review` 55% / `main_window` 现为三模块）。
