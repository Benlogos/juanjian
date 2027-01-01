# P2 ② 第五刀：抽取层拆出 `desens_extract.py`（工程债偿债 Batch 15）

- 日期：2027-01-01
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ②；上一刀 `docs/2027-01-01-p2-large-file-split-desens-vocab-suspects.md`
- 一句话：把 `desensitize_core.py` 的**抽取层**整段（原第 70–2503 行，2,434 行 / 103 个顶层名字：`Entity` + 各 `scan_*` / `_extract_*` 通道 / `_EntityBag` / `extract_entities` / `assign_codes` / `collect_def_aliases` / `_entities_from_manual` 及其常量与辅助函数）逐字搬到新模块 `desens_extract.py`（2,462 行）；core 顶部显式重导出全部 103 个名字（同一对象）；`desensitize_core.py` **3,176 → 788 行**（-2,388，剩替换层 + `desensitize` + 输出层 + 重导出）。

## 1. 拆法（行为等价）

| 项 | 内容 |
|---|---|
| 新模块 | `desens_extract.py`（2,462 行 / 103 顶层名字） |
| 搬出内容 | 实体模型 `Entity`；扫描 / 抽取通道（`scan_civil_orgs` / `scan_biz_orgs` / `scan_orgs` / `scan_suffix_names` / `scan_wm_banner` / `scan_names_nc` / `_coord_names` / `_cut_addr` / `_extract_anchor_channels` / `_extract_org_channels` / `_extract_addr_channels` / `_extract_dict_channels` / `_add_partner_tail_aliases`）；`_EntityBag` / `extract_entities` / `assign_codes` / `collect_def_aliases` / `_entities_from_manual` / `page_index` / `_page_at`；相关常量、正则与辅助（`_FlatIndex` / `_flatten` / `_skip_paren` / `_snap_place` / `_strip_org` / `_prune_risky_alias` / `_alias_ok` / `ORG_CIVIL` / `_ADDR_RE` / `_ADDR_STOP` / …） |
| 依赖（单向） | `desens_extract` → stdlib `re` / `bisect` + `desens_rules`（`CN_NUM` / `ROLE_WORDS` / `SURNAMES` / `_ANCHOR_RE` / `_ROLE_TAIL` / `_TABLE_HEAD` / `_TABLE_NAME_RE` / `scan_md_tables` / `scan_table_cols`）+ `desens_vocab`（10 名字）+ `desens_verify`（`_kept_by_user` / `_norm_manual` / `_tolerant_re`）；不 import core |
| 重导出 | core 顶部 `from desens_extract import (... 103 名字 as ...)`（45 行）；`core.X is desens_extract.X`；core 内替换层对 `Entity` / `extract_entities` / `collect_def_aliases` / `page_index` / `_flatten` … 的既有调用走重导出名不变 |
| core 现余 | `Result` / `_is_stretched` / `_rule_prio` / `_push_entity_spans` / `_push_rule_spans` / `_collect_spans` / `_resolve_spans` / `_number_spans` / `collect_mark_spans` / `render_marks` / `_Desensitizer` / `desensitize` / `_same_text_file` / `_write_group_atomic` / `run_file` + 顶部重导出（**788 行**） |

- 搬出内容**逐字未改**（注释 / docstring / 顺序）；新增的只有头部 docstring 与 import。
- `bisect` 随抽取层走（core 不再 import）；`re` 仍留 core（替换层用）。
- 边界核对：区域对「边界之后定义的名字」引用数 **0**（切前用 AST free-ref 审计）；抽取层 103 名字与原 core 同一对象。

## 2. 契约测试

- 新增 `tests/test_desens_extract_module.py`（3 项）：
  1. `test_core_reexports_extract_layer_objects`：`desens_extract` 非 `__` 名字 ≥100 个，全部 `core.X is desens_extract.X`；
  2. `test_extract_module_imports_only_allowed`：import 仅 `["bisect", "re", "desens_rules", "desens_vocab", "desens_verify"]`；
  3. `test_extract_layer_helpers_smoke`：`extract_entities("原告：张三，男，汉族。被告：李四，男。")` → `[("张三","person"),("李四","person")]`；`Entity` 类在。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 相关子集（vocab / verify / rules / report 模块 + report_gate + fastpaths + orchestration 快照 + group_commit + extract_entities 快照 + identity_candidates） | 47 tests **OK** |
| 新增 `test_desens_extract_module` | 3 tests **OK** |
| 全量 `tools/test_runner.py --coverage` | **539 tests OK**，ResourceWarning 0（469.3s） |
| 覆盖率 | 整体 **80.75%** ≥ 80、4 模块达标（`coverage_gate.py` 通过）；`desensitize_core.py` 91%、`desens_extract.py` 81%、`desens_verify.py` 88%、`desens_vocab.py` 82%、`desens_rules.py` 75%、`desens_report.py` 99% |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/static_checks.py` | **147 个 `.py` / 0** |
| `tools/debt_report.py` | 生产 **87 文件 38,100 行**；tests 60 文件 16,616 行（539 测试函数）；最大文件：`ui_qt/quickfind.py` 3,544 → `ui_qt/main_window.py` 3,243 → **`desens_extract.py` 2,462** → `quickfind.py` 1,957；`desensitize_core.py` 788；≥200 行函数 0、≥100 行 21；`except Exception` 441 不变 |
| CI（master run `53105673635`，`1980b93`） | success（static + test）：539 tests（507.6s）、`coverage_gate` 整体 **80.72%** ≥ 80（4 模块达标）、隐私门禁 259 文件 0 项 |

## 4. 后续（P2 ② 继续）

- 下一刀候选：**替换层**（`Result` / `_Desensitizer` / `_push_*_spans` / `_collect_spans` / `_resolve_spans` / `_number_spans` / `collect_mark_spans` / `render_marks` / `desensitize`）+ 输出层（`_same_text_file` / `_write_group_atomic` / `run_file`）——core 788 行，可以再拆两刀后收尾（保留 re-export 门面或把 `desensitize_core` 变成薄 facade）；或先去 `ui_qt/quickfind.py`（3,544，最大）、`ui_qt/main_window.py`（3,243）。
- 路线图目标：最大文件 ≤3,000 行（3 个月）/ ≤2,000 行（6–12 个月）——现在超过 3,000 的只剩 `ui_qt/quickfind.py` 3,544 与 `ui_qt/main_window.py` 3,243；`desens_extract.py` 2,462 也高于 2,000 的长期目标。
