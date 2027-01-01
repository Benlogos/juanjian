# 2027-01-01 晚 Batch 20 交接（下个 session 先读）

- 时段：2027-01-01 19:39 起 —— 上一 session 交接见 `docs/2027-01-01-session-handoff.md`（其 §3 待办 1「Batch 20」已做）
- 仓库：`O:\mineru`（GitHub `Benlogos/juanjian`，Public，Apache-2.0）；`version.py` = v0.12.0（本 session 未动）
- 一句话现状：**P2 ② 第十刀完成**——`ui_qt/quickfind.py` **2,477 → 184 行**（`QuickFindWindow` 117 方法拆进四个混入类：壳层 / 库管理入库 / 检索 / 阅读原页）；**全仓最大文件 = `desens_extract.py` 2,462（>2,000 行只剩它一个）**；**557 tests / coverage 80.92% / static 167 py / ruff 0 / ≥200 行函数 0 / `except Exception` 441**。
- 本 session 提交：`7b7942b`（代码 + 测试）→ 本 docs 提交；CI run `53135055824` **success**（static 41s / test 13m52s；557 tests 730.3s；整体覆盖率 80.89%）；读本文先看 §1 表。

## 1. 本 session 做了什么（1 刀）

| 批次 | 提交 | 一句话 | 关键行数 | 全量测试 | 报告 |
|---|---|---|---:|---:|---|
| Batch 20 · 第十刀 | `7b7942b` | `ui_qt/quickfind.py` → 四混入类 `quickfind_window_{shell,library,search,reading}.py`（29 / 30 / 23 / 34 方法）；本体留 `__init__` + CLI 3 函数 + 重导出；新增契约 `tests/test_qt_quickfind_window_modules.py`（3 项） | 2,477 → **184** | 557 | `docs/2027-01-01-p2-large-file-split-quickfind-window.md` |

- 特征快照沿用 Batch 18 的 build / split 两套，**夹具零改动**、拆后逐字相等通过（本刀没新增夹具）。
- 打桩面随迁（3 处测试文件）：
  - `tests/test_qt_quickfind.py`：`ui_qt.quickfind.ModalDialog.confirm` → `ui_qt.widgets.ModalDialog.confirm`（6 处；改的是类对象属性，指到类定义模块以后不再漂）；`ui_qt.quickfind._clipboard` / `copy_image_to_clipboard` → `ui_qt.quickfind_window_reading.*`（2+2 处）。
  - `tests/test_tool_window_base.py`：`_on_poll` 断言改 `QuickFindWindowShellMixin.__dict__` + `QuickFindWindow._on_poll is QuickFindWindowShellMixin._on_poll`。
  - `ui_qt.quickfind.os.startfile` **不用改**（patch 的是 `os` 模块属性；`quickfind.py` 仍 `import os`）。

## 2. 当前结构速查（quickfind 家族）

```
ui_qt/quickfind.py            184  QuickFindWindow(四个混入 + ToolWindowBase) 本体 __init__ + CLI(build_parser/run_app/main) + 42 重导出 + 4 混入重导出
  ├─ quickfind_window_shell.py    722  29 方法：状态文件 / 三栏构建 / 比例 / 键盘·主题·拖放 / 消息循环·关闭
  ├─ quickfind_window_library.py  737  30 方法：库管理（打开 / 刷新 / 重建索引 / 拖放）/ 入库任务与队列
  ├─ quickfind_window_search.py   442  23 方法：检索 / 近似词 / 结果分页 / 键盘移动
  ├─ quickfind_window_reading.py  527  34 方法：预览校正稿 / 选中命中与原页 / 复制打开 / 对比窗
  ├─ quickfind_util.py            278  常量 + 纯函数（Batch 18）
  ├─ quickfind_view.py            422  小组件 / PageView / render_reading（Batch 18）
  └─ quickfind_compare.py         472  CompareWindow（Batch 18）
```

- 依赖：`quickfind.py → 四混入`；四个混入**互不 import**（跨组走 `self.*`）、都不 import `ui_qt.quickfind`（只 `import quickfind as qf` 引擎）。六个用零参 `super()` 的方法（`showEvent` / `resizeEvent` / `eventFilter` / `keyPressEvent` / `dragEnterEvent` / `close`）沿 `QuickFindWindow.__mro__` 落到 `ToolWindowBase` / Qt 基类。
- 文件 Top 10（`debt_report.py` 实测）：`desens_extract.py` **2,462** → `quickfind.py` 1,957 → `ui_qt/ocr_review.py` 1,875 → `ui_qt/entity_review.py` 1,525 → `redact_scan.py` 1,450 → `mineru_core.py` 1,244 → `ui_qt/dialogs.py` 1,102 → `main_window_desens.py` 1,054 → `main_window_shell.py` 1,051 → `entity_resolution.py` 979。

## 3. 待办（按优先级）

1. **Batch 21（可选）**：`desens_extract.py` 2,462 二次拆（scan 层 / 抽取通道，拆完 ≤2,000 长期目标全员达成）；或 **coverage 低分**：`mineru_core` 36% / `detars_cli` 33% / `detars_bridge` 52% / `ocr_review` 55% / `redact_pdf` 72% / 新拆 `quickfind_window_reading` 73% / `search` 82% / `library` 84%；有提升跑 `python tools/coverage_gate.py --tighten`（当前 overall floor 80，实际 80.92%）。
2. **P3 健壮性**：`except Exception` 441 分类（先 `ui_qt` 前 ~150 条；`quickfind_window_library` 18 条）。
3. **P4 性能**：`tools/perf_bench.py`；全量 557 tests 462s（coverage 模式）。
4. **P5 合规/依赖**：法务确认（62 未加载 Qt DLL、LGPL 要约、MinerU 条款）+ 依赖升级演练。
5. **未发版**：本轮改动全在 `master` 未打 tag、未改 `version.py`；`O:\release\` 离线包仍是 v0.12.0 基线 `7a4a7ed`。
6. **杂项**：`user_keep.txt` 仍在仓库根（gitignored 明文）；真实卷宗走查未跑。

## 4. 本刀踩坑 / 口径补充

- **混入类前提不只 `__init__` 的 super()**：方法体内的**零参 `super()`**（`showEvent` / `resizeEvent` / `eventFilter` / `keyPressEvent` / `dragEnterEvent` / `close`）放混入类同样可行——只要混入排在真实基类（`ToolWindowBase`）之前，`super()` 沿**实例 MRO** 解析。条件仍是：无 Signal、无类级属性、方法只走 `self.*`；`@staticmethod` 随方法搬走。
- **打桩面速判**：`mock.patch("模块.类.方法")` 改的是**类对象属性** → 指到类定义模块（`ui_qt.widgets.ModalDialog.confirm`）最稳，不随拆分漂；`mock.patch("模块.名字")` 是 **name-rebind** → 必须改到函数所在模块（`_clipboard` / `copy_image_to_clipboard` → `quickfind_window_reading`）；`mock.patch("ui_qt.quickfind.os.startfile")` 改的是共享 `os` 模块属性 → 只要 `quickfind.py` 还 `import os` 就不用改。
- **类 `__dict__` 断言**（`_on_poll in QuickFindWindow.__dict__`）会被混入拆走 → 改断言混入类 `__dict__` + `QuickFindWindow._on_poll is 混入类._on_poll`。
- **切块脚本细节**：方法块之间 `"\n\n"` join、`class` 前两个空行（E302）；切片起点要含 `decorator_list` 的最早行（`@staticmethod`）；改完先 `ruff` + `ast.dump` 全量比对原文件。
- **新 `quickfind.py` 的必留 import**：`__init__` 注解用到 `QtGui.QShortcut` / `QtWidgets.QWidget` / `Tuple`（字符串注解，ruff 查 F821）→ 保留 `with PySide6 import QtGui, QtWidgets` 与 typing 6 名。
- 其余环境/隐私/CI 口径见 `docs/2027-01-01-session-handoff.md §4–§5`（未变）。
