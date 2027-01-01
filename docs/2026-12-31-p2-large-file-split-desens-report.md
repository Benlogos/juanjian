# P2 ② 第一刀：输出层拆出 `desens_report.py`（工程债偿债 Batch 11）

- 日期：2026-12-31
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ②（大文件按职责拆模块）；P2 ① 大函数 ≥200 行已清零（Batch 10）
- 一句话：把 `desensitize_core.py`（4,638 行）里职责独立的**输出层**整体搬到新模块 `desens_report.py`（417 行）：代号括号/类别短名、阻断与范围口径、`_ReportBuilder` + `build_report` + `build_map`；**单向依赖**（只 `import datetime`），core 顶部显式重导出保持 `core.build_report` 等既有 API 零改动；`desensitize_core.py` **4,638 → 4,249 行**（-389，仍是最大文件）；515 tests OK。

## 1. 拆法（行为等价）

| 搬出内容 | 约行数 | 说明 |
|---|---:|---|
| `_KIND_CN_ROW`、`OPEN` / `CLOSE`（含注释） | 12 | 输出层共用的类别短名（表格列）与代号括号；core 内部 `_Desensitizer.apply_safe_source / render_text` 也用 `OPEN/CLOSE`，经顶部重导出取**同一对象** |
| `_code_table` | 14 | 代号对照数据源（跳过 fixed/无 alias 的实体） |
| `_BLOCKER_LABELS` + `blocker_text` | 8 + 8 | 阻断项文案 |
| `scope_gaps` / `scope_text` | 24 + 3 | 范围缺口口径（模式/档位/关规则） |
| `report_blockers` / `has_report_blockers` | 29 + 2 | 阻断项统计（`scope` 单列） |
| `_ReportBuilder` | 238 | 说明 / 标注说明全文（11 个节方法，Batch 7 产物） |
| `build_report` / `build_map` | 30 + 18 | 说明与映射表入口 |
| 模块 docstring / import / 分节注释 | 余量 | 合计 **417 行 / 248 stmts** |

- **留 core**：`_same_text_file` / `_write_group_atomic` / `run_file`（依赖 `desensitize`、`output_tag`，留在 core 调用重导出的 `build_report / build_map / scope_gaps`）。
- **依赖方向**：`desensitize_core → desens_report` 单向。`desens_report` 只 `import datetime`，只吃 `Result` 的属性，不 import core（杜绝循环导入）。
- **重导出**：core 顶部显式 `from desens_report import (... as ...)` 13 个名字（`CLOSE/OPEN/_BLOCKER_LABELS/_KIND_CN_ROW/_ReportBuilder/_code_table/blocker_text/build_map/build_report/has_report_blockers/report_blockers/scope_gaps/scope_text`），`core.X is desens_report.X`；`review_export.py`、`ui_qt/preview.py`、`tests/test_report_gate.py` 等调用方零改动。
- 搬出的常量 / 函数 / 类**逐字未改**（含注释与文案）。
- 唯一一处非搬迁改动：说明/映射表里的「生成时间」原为 `datetime.datetime.now()`，实现改到 desens_report 后，`tests/test_build_report_characterization.py` 的冻结时间 patch 目标由 `core.datetime` 改为 `desens_report.datetime`（调用仍走 `core.build_report`，10 场景全文快照一字不改通过）。**无生产逻辑变化**。

## 2. 特征 / 契约测试

- 既有 `tests/test_build_report_characterization.py`（Batch 7 的 10 场景说明全文快照）原样通过 → 说明/映射表行为逐字等价；`tests/test_report_gate.py`、`tests/test_desens_orchestration_characterization.py` 全过。
- 新增 `tests/test_desens_report_module.py`（2 项）：
  1. `test_core_reexports_report_layer_objects`：13 个名字 `core.X is desens_report.X`；
  2. `test_report_module_imports_only_stdlib_datetime`：AST 检查 `desens_report.py` 的 import 只有 `datetime`（不反向依赖 core），锁住模块依赖方向。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 报告层 + 编排层相关测试（`test_build_report_characterization` / `test_report_gate` / `test_desens_orchestration_characterization`） | 17 tests **OK** |
| 新增 `test_desens_report_module` | 2 tests **OK** |
| 全量 `tools/test_runner.py --coverage` | **515 tests OK**（本地工作区，含并行会话未提交的 quickfind 改动新增用例；本次提交（`1d86c9b`）基线为 **510 tests** = 原 508 + 本批 2，CI 实测 510），ResourceWarning 0（381.0s ≈ 6.3m） |
| `tools/static_checks.py` | **140 个 `.py` / 0** |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/coverage_gate.py --show` | 通过：TOTAL **80.66%** ≥ 80；四模块达标（quickfind 89.94 / entity_resolution 92.15 / review_export 88.55 / secure_store 90.45）；`desens_report.py` **99%**（248 stmts / 3 miss）；`desensitize_core.py` 82% |
| `tools/check_sensitive_content.py --history` | 通过（0 项；新模块已纳入扫描） |
| `tools/debt_report.py` | `desensitize_core.py` **4,638 → 4,249 行**（-389，仍为最大文件）；新增 `desens_report.py` 417 行；生产 82 → 83 文件 37,238 → 37,266 行；tests 56 文件 15,754 行（515 测试函数）；≥200 行函数 0、≥100 行 21 不变；`except Exception` 423 不变 |
| `tools/qt_smoke.py` / `selfcheck.py` | 37/37 / 48/48 |
| CI | run `52984670028`（`1d86c9b`，含 `2b9e19f`）**success**（static + test 双绿）；CI 侧 510 tests、TOTAL **80.66% ≥ 80%**、4 模块达标；敏感内容门禁 `--history` 238 文件 0 项 |

## 4. 后续（P2 ② 路线）

- **下一刀候选**（按职责内聚度与并行冲突风险选，均沿用「先特征测试 / 快照 → 搬 → 重导出 / 调用方零改动 → 全量回归」）：
  - `desensitize_core.py` 余下 4,249 行：抽取阶段（`scan_*` / `_extract_*` 通道 / `extract_entities` / `assign_codes`，大块且与输出层无耦合）、规则表与校验（`RULES` / `check_*`）。
  - `ui_qt/quickfind.py` 3,544 行（compare / edit / ingest 子模块）——**并行会话正在改该文件，需等其收口后再拆**。
  - `ui_qt/main_window.py` 2,920 行（views / desens / preview 拆分）、`quickfind.py` 1,957、`ui_qt/ocr_review.py` 1,875（并行会话在改）。
- 目标（路线图 §4）：最大文件 ≤3,000 行（3 个月）/ ≤2,000 行（6–12 个月）。
