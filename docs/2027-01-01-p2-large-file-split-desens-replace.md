# P2 ② 第六刀：替换层拆出 `desens_replace.py`（工程债偿债 Batch 16）

- 日期：2027-01-01
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ②；上一刀 `docs/2027-01-01-p2-large-file-split-desens-extract.md`
- 一句话：把 `desensitize_core.py` 的**替换层**整体搬到新模块 `desens_replace.py`（548 行 / 14 个顶层名字：`Result` / `_Desensitizer` / `desensitize` / span 收集与编号 / `collect_mark_spans` / `render_marks` 等）；core 顶部显式重导出 14 个名字（同一对象）；`desensitize_core.py` **788 → 276 行**（-512；现在只剩重导出门面 + 输出层 `run_file` 等 + `__main__` 自测块）。

## 1. 拆法（行为等价）

| 项 | 内容 |
|---|---|
| 新模块 | `desens_replace.py`（548 行 / 14 顶层名字） |
| 搬出内容 | `Result` / `_is_stretched` / `_PRIO` / `_rule_prio` / `_push_entity_spans` / `_push_rule_spans` / `_collect_spans` / `_resolve_spans` / `_number_spans` / `collect_mark_spans` / `render_marks` / `MARK_HEADER` / `_Desensitizer` / `desensitize`（原第 118–634 行，逐字搬运） |
| 依赖（单向） | stdlib `bisect` / `re` + `desens_rules`（`RULES` / `_KIND_CN`）+ `desens_report`（`CLOSE` / `OPEN`）+ `desens_verify`（`_kept_by_user` / `_manual_keep` / `_norm_manual` / `_tolerant_re` / `find_suspects` / `verify_residual`）+ `desens_extract`（`_addr_core_aliases` / `_entities_from_manual` / `_page_at` / `_prune_risky_alias` / `assign_codes` / `collect_def_aliases` / `extract_entities` / `page_index`）；不 import core |
| 重导出 | core 顶部 `from desens_replace import (... 14 名字 as ...)`；`core.X is desens_replace.X` |
| core 现余（276 行） | docstring + import/重导出块 + **输出层**（`_same_text_file` / `_write_group_atomic` / `run_file`）+ `if __name__ == "__main__"` 自测块 |

- 搬出内容**逐字未改**（注释 / docstring / 顺序）。
- core 不再 import `bisect` / `re`（随替换层走，已无用处；脚本检测后删除）；`os` 仍用于 `run_file`。
- 边界核对：替换区对所有外部名字的引用都可以从 5 个 `desens_*` 模块（+stdlib）导入，对「边界之后定义的名字」引用 0。

## 2. 契约测试

- 新增 `tests/test_desens_replace_module.py`（3 项）：14 名字 `core.X is desens_replace.X`；import 白名单 `["bisect", "re", "desens_rules", "desens_report", "desens_verify", "desens_extract"]`；`desensitize` / `collect_mark_spans` 冒烟。
- 修正 `tests/test_desens_extract_module.py` 的重导出断言：按 AST 取 `desens_extract` **自己定义**的 103 个名字（不再用 `dir()`——它含 import 进来的 `bisect` / `re` 等，core 已不再重导出这些 stdlib 名）。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 相关子集（vocab / verify / extract / rules / report 模块 + report_gate + fastpaths + orchestration 快照 + group_commit + extract_entities 快照） | 40 tests **OK** |
| 新增 `test_desens_replace_module` | 3 tests **OK** |
| 全量 `tools/test_runner.py --coverage` | **542 tests OK**，ResourceWarning 0（442.7s） |
| 覆盖率 | 整体 **80.77%** ≥ 80、4 模块达标（`coverage_gate.py` 通过）；`desensitize_core.py` 80%、`desens_replace.py` 96%、`desens_extract.py` 81%、`desens_verify.py` 88%、`desens_vocab.py` 82%、`desens_rules.py` 75%、`desens_report.py` 99% |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/static_checks.py` | **149 个 `.py` / 0** |
| `tools/debt_report.py` | 生产 **88 文件 38,136 行**；tests 61 文件 16,683 行（542 测试函数）；最大文件：`ui_qt/quickfind.py` 3,544 → `ui_qt/main_window.py` 3,243 → `desens_extract.py` 2,462 → `quickfind.py` 1,957；`desensitize_core.py` **276**；≥200 行函数 0、≥100 行 21；`except Exception` 441 不变 |
| CI（master run `53107785730`，`832c539`） | success（static + test）：542 tests（859.5s）、`coverage_gate` 整体 **80.74%** ≥ 80（4 模块达标）、隐私门禁 262 文件 0 项 |

## 4. 后续（P2 ② 收尾）

- 可选最后一切（Batch 17）：把输出层（`_same_text_file` / `_write_group_atomic` / `run_file`，~135 行）拆到 `desens_output.py`，`desensitize_core.py` 变成约 130 行的纯重导出 facade（`__main__` 自测留 core）。
- 或就此转去大文件前三：`ui_qt/quickfind.py`（3,544）、`ui_qt/main_window.py`（3,243）、`desens_extract.py`（2,462，若还要压到 ≤2,000 可再拆 scan 层/抽取通道）。
- 路线图目标：最大文件 ≤3,000 行（3 个月）/ ≤2,000 行（6–12 个月）——超 3,000 的只剩 `ui_qt/quickfind.py` 与 `ui_qt/main_window.py`。
