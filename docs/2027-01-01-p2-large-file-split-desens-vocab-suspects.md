# P2 ② 第四刀：共享词表 / 姓名判定拆出 `desens_vocab.py`，`find_suspects` 并入 `desens_verify.py`（工程债偿债 Batch 14）

- 日期：2027-01-01
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ②；上一刀 `docs/2027-01-01-p2-large-file-split-desens-verify.md`
- 一句话：把 `desensitize_core.py` 的**共享词表 / 姓名判定**整体搬到新模块 `desens_vocab.py`（228 行，17 个名字），`find_suspects`（114 行）补进 `desens_verify.py` 完成自检层收尾；core 顶部显式重导出全部名字（同一对象）；`desensitize_core.py` **3,481 → 3,176 行**（-305）；依赖方向 `core → desens_verify → desens_vocab → desens_rules`（另有 `core → desens_vocab`）。

## 1. 拆法（行为等价）

| 新模块 | 搬出内容 | 说明 |
|---|---|---|
| `desens_vocab.py`（228 行） | `SURNAMES2` / `_NOT_NAME` / `_SUS_CTX` / `_SURNAMES2_BY_FIRST` / `_ADMIN_LOOK` / `_ROLE_NC` / `_RE_ROLE_NC` / `_JUNK_LABELS` / `_is_junk_name` / `_ROLE_SET` / `_RE_PLACE` / `ORG_JUDICIAL` / `ORG_GOV` / `KEEP_BANKS` / `_HEAD_BAN` / `_NAME_TAIL_BAN` / `_pick_name` | 词表 / 模式 / 姓名判定，core 抽取通道与 `desens_verify.find_suspects` 共用；只 `import re` + `from desens_rules import ROLE_WORDS, SURNAMES, _ROLE_TAIL` |
| `desens_verify.py`（277 → 398 行） | `find_suspects(text, entities)`（原 core 3213–3326，114 行） | 自检层收尾（`verify_residual` 验残留 + `find_suspects` 报疑似）；新增 import `SURNAMES` / `check_idcard`（desens_rules）+ `desens_vocab` 12 个名字 |

- **重导出**：core 顶部新增 `from desens_vocab import (... 17 名字 as ...)`，`from desens_verify import (... find_suspects as find_suspects ...)`；`core.X is desens_vocab.X` / `core.find_suspects is desens_verify.find_suspects`。`review_recall.py` 等经 `core.X` 的访问不变；`tests/` 无对这批名字的 `patch.object`。
- **单向依赖**：`desens_vocab` 不 import core；`desens_verify` 不 import core；`desens_rules` 仍只 stdlib。三层方向 `core → desens_verify → desens_vocab → desens_rules`。
- 搬出内容**逐字未改**（注释 / docstring / 顺序）；`_pick_name` 原块、`find_suspects` 原块原样。
- **顺带修**一处历史粘连：原 `e.aliases -= drop#: 姓名末字不可能是这些虚词…`（注释黏在代码行尾、且注释属于 `_NAME_TAIL_BAN`）→ 代码行恢复为 `e.aliases -= drop`，注释两行随 `_NAME_TAIL_BAN` 搬进 `desens_vocab.py`；行为零变化。
- **未一起拆**：抽取层（`scan_*` / `_extract_*` 通道 / `_EntityBag` / `extract_entities` / `assign_codes` / `collect_def_aliases`）、替换层（`_Desensitizer` / `Result` / `_push_*_spans` / `_collect_spans` 等）留待下一刀。

## 2. 契约测试

- 新增 `tests/test_desens_vocab_module.py`（3 项）：17 名字 `core.X is desens_vocab.X`；`desens_vocab` 的 import 仅 `["re", "desens_rules"]`；`SURNAMES2` / `_ROLE_SET` / `_is_junk_name` / `_pick_name` / `_RE_ROLE_NC` / `_ADMIN_LOOK` / `_HEAD_BAN` 冒烟。
- 更新 `tests/test_desens_verify_module.py`：`_NAMES` 增 `find_suspects`；import 期望列表增 `desens_vocab`。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 相关子集（vocab / verify / rules / report 模块 + report_gate + fastpaths + orchestration 快照 + group_commit + extract_entities 快照 + identity_candidates） | 47 tests **OK** |
| 全量 `tools/test_runner.py --coverage` | **536 tests OK**，ResourceWarning 0（471.4s） |
| 覆盖率（同口径） | 整体 **80.74%** ≥ 80、4 模块达标（`coverage_gate.py` 通过）；`desensitize_core.py` 83%、`desens_verify.py` 88%、`desens_vocab.py` 82%、`desens_rules.py` 75%、`desens_report.py` 99% |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/static_checks.py` | **145 个 `.py` / 0** |
| `tools/debt_report.py` | 生产 **86 文件 38,026 行**（+1 文件 / +45 行净）；tests 59 文件 16,562 行（536 测试函数）；最大文件：`ui_qt/quickfind.py` 3,544 → `ui_qt/main_window.py` 3,243 → `desensitize_core.py` **3,176**；≥200 行函数 0、≥100 行 21；`except Exception` 441 不变 |
| CI（master run `53104598855`，`b0b2bbf`） | success（static + test）：536 tests（791.1s）、`coverage_gate` 整体 **80.72%** ≥ 80（4 模块达标）、隐私门禁 256 文件 0 项 |

## 4. 后续（P2 ② 继续）

- 下一刀候选：**抽取层**（`scan_*` / `_extract_*` 通道 / `_EntityBag` / `extract_entities` / `assign_codes` / `collect_def_aliases`）或**替换层**（`Result` / `_Desensitizer` / spans / `render_marks`）；之后 `ui_qt/quickfind.py`（3,544）、`ui_qt/main_window.py`（3,243）、`quickfind.py`（1,957）。
- 路线图目标：最大文件 ≤3,000 行（3 个月）/ ≤2,000 行（6–12 个月）。
