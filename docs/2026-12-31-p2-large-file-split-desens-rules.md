# P2 ② 第二刀：规则层拆出 `desens_rules.py`（工程债偿债 Batch 12）

- 日期：2026-12-31
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ②；上一刀 `docs/2026-12-31-p2-large-file-split-desens-report.md`
- 一句话：把 `desensitize_core.py` 的**规则层**整体搬到新模块 `desens_rules.py`（546 行）：`LEVELS/MODES/_NAME_TAG/output_tag/_KIND_CN/CN_NUM`、校验位函数（`check_idcard`/`check_uscc`/`_valid_date`/`_check_id15`/`_norm_phone`）、`RULES`（15 条规则）、`ROLE_WORDS` / 锚点与表格词表常量 / 表格正则 / `scan_md_tables` / `scan_table_cols`、`SURNAMES`；**单向依赖**（只 `import datetime`、`import re`），core 顶部显式重导出 28 个名字（同一对象）；`desensitize_core.py` **4,249 → 3,731 行**（-518）；518 tests OK。

## 1. 拆法（行为等价）

| 搬出内容 | 说明 |
|---|---|
| `LEVELS` / `MODES` / `_NAME_TAG` / `output_tag` / `_KIND_CN` / `CN_NUM` | 档位/模式常量、输出文件名标记、统计口径类别名 |
| `check_idcard` / `check_uscc` / `_valid_date` / `_check_id15` / `_norm_phone` | 校验位与号码归一化（`RULES[*]["validate"]` 的校验函数） |
| `RULES`（15 条：idcard / idcard15 / uscc / bankcard / phone / tel / telnodash / email / caseno / bizno / license / wmlicense / longnum / plate / postcode） | 规则表（含注释与 `validate` 引用） |
| `ROLE_WORDS` / `_ROLE_TAIL` / `_ANCHOR_RE` / `_TABLE_NAME_RE` / `_TABLE_HEAD` / `_NAME_COL` / `_ADDR_COL` | 角色词与锚点/表格词表常量 |
| `_RE_TABLE` / `_RE_TR` / `_RE_TD` / `_RE_TAG` / `_cell_text` / `_RE_MDROW` | HTML 表 / markdown 管道表的解析原语 |
| `scan_md_tables` / `scan_table_cols` | markdown 表头列取值 / HTML 表头列取值（`SURNAMES` 兜底识别） |
| `SURNAMES`（含注释） | 姓氏表（表格卡号兜底与 core 的姓名扫描共用；随词表一起搬来，core 经重导出取同一对象） |

- **单向依赖**：`desens_rules` 只 `import datetime` / `import re`，不 import core；`desensitize_core → desens_rules`。
- **重导出**：core 顶部 `from desens_rules import (... as ...)` 28 个名字，`core.X is desens_rules.X`；`core.RULES`（测试 `patch.object(core, "RULES", ...)` 仍有效，core 内读取的 `RULES` 即该重导出名）、`core.LEVELS`、`core.output_tag`、`core.scan_md_tables`、`core.SURNAMES` 等既有访问不变。core 不再直接 `import datetime`（已全部随 `_valid_date` 搬走）。
- 搬出的常量 / 函数逐字未改（含注释与文案）。
- **顺带清理（隐私）**：原注释里残留若干历史真实户主姓名（「实测…户名」示例，重建后的隐私门禁黑名单未覆盖，门禁本地/CI 均 0 项），随本刀改为泛指（如「某户名」「一批户名」「三十多个户名」），**行为零变化**；已在交付说明里知会维护者补门禁黑名单。

## 2. 契约测试

新增 `tests/test_desens_rules_module.py`（3 项）：
1. `test_core_reexports_rules_layer_objects`：28 个名字 `core.X is desens_rules.X`；
2. `test_rules_module_imports_only_stdlib`：AST 检查 import 只有 `datetime`、`re`；
3. `test_rules_table_and_helpers_smoke`：`RULES` 15 条 id 及顺序、`output_tag` 四档标记、`check_idcard` 校验、`scan_md_tables` 表头列取值。

行为等价另由既有 `tests/test_desens_orchestration_characterization.py`（12 场景 Result 快照，含 `RULES` 输出/关规则/档位）、`test_extract_entities_characterization.py`、`test_report_gate.py`、`test_desens_orchestration_characterization` 等全量回归看护。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 新增 `test_desens_rules_module` | 3 tests **OK** |
| 行为相关既有测试（编排快照 / extract_entities 快照 / report_gate / desens_report_module / core_hooks） | 24 tests **OK** |
| 全量 `tools/test_runner.py --coverage` | **518 tests OK**（本地工作区，含并行会话未提交用例；本次提交 `e1cde03` 基线为 **513 tests** = 原 510 + 本批 3），ResourceWarning 0（371.6s ≈ 6.2m） |
| `tools/static_checks.py` | **142 个 `.py` / 0** |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/coverage_gate.py --show` | 通过：TOTAL **80.67%** ≥ 80；四模块达标；`desens_rules.py` 75%（160 stmts / 40 miss，多为校验/扫描分支）、`desens_report.py` 99%、`desensitize_core.py` 83% |
| `tools/debt_report.py` | `desensitize_core.py` **4,249 → 3,731 行**（-518，仍为最大文件）；新增 `desens_rules.py` 546 行；生产 83 → 84 文件 37,266 → 37,294 行；tests 57 文件 15,821 行（518 测试函数）；≥200 行函数 0、≥100 行 21 不变；`except Exception` 423 不变 |
| `tools/qt_smoke.py` / `selfcheck.py` | 37/37 / 48/48 |
| CI | run `52989152619`（`7307029`，含 `e1cde03`）**success**（static + test 双绿）；CI 侧 **513 tests**、TOTAL **80.67% ≥ 80%**、4 模块达标；敏感内容门禁 `--history` 241 文件 0 项 |

## 4. 后续（P2 ② 继续）

- `desensitize_core.py` 余下 3,731 行：抽取层（`scan_*` / `_extract_*` 通道 / `_EntityBag` / `extract_entities` / `assign_codes`，与前面高度耦合的常量经重导出可取）与自检层（`verify_residual` / `find_suspects`）、`_Desensitizer` 替换层；每刀沿用「特征快照 → 搬 → 单向依赖 + 重导出 → 全量回归」。
- `ui_qt/quickfind.py`（3,544）等并行会话收口后再拆；`ui_qt/main_window.py`（2,920）次之。
- 路线图目标：最大文件 ≤3,000 行（3 个月）/ ≤2,000 行（6–12 个月）。
