# P2 ② 第三刀：验证 / 自检层拆出 `desens_verify.py`（工程债偿债 Batch 13）

- 日期：2027-01-01
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ②；上一刀 `docs/2026-12-31-p2-large-file-split-desens-rules.md`
- 一句话：把 `desensitize_core.py` 的**验证 / 自检层**整体搬到新模块 `desens_verify.py`（277 行）：`_HIDE_FILL` / `_MANUAL_ACTIONS` / `_norm_manual` / `_manual_keep` / `_kept_by_user` / `_tolerant_re` / `_NUMISH` / `_still_present` / `verify_residual`；**单向依赖**（只 `import re`、`from functools import lru_cache`、`from desens_rules import RULES`），core 顶部显式重导出 9 个名字（同一对象）；`desensitize_core.py` **3,730 → 3,481 行**（-249）；`lru_cache` 随 `_tolerant_re` 搬走（core 不再 import）。

## 1. 拆法（行为等价）

| 搬出内容 | 说明 |
|---|---|
| `_HIDE_FILL` / `_MANUAL_ACTIONS` | 隐去遮蔽符、手工动作枚举（原在 `_norm_manual` 小节） |
| `_norm_manual` / `_manual_keep` | 手工清单归一化与「保留」项提取（desensitize / `_entities_from_manual` / `verify_residual` 共用） |
| `_kept_by_user` | 「点名保留」判定（全称 / 前缀 / 简称联动）；`_EntityBag` / `_Desensitizer` / `verify_residual` 共用 |
| `_tolerant_re`（含 `@lru_cache(maxsize=4096)`） | 「字间允许一个换行/空白」正则（core 的多处抽取 / 替换与自检共用；重导出后同一对象，缓存共享，`tests/test_desens_fastpaths.py` 的 `D._tolerant_re.cache_clear()` 照常） |
| `_NUMISH` / `_still_present` | 纯数字边界比对与「原值仍在文中」判定 |
| `verify_residual(res, opts)` | **验收环节**：原值比对 + 全量重扫分堆（`residual_hard` / `residual_off`） |

- **单向依赖**：`desens_verify` 只 import stdlib（`re` / `functools.lru_cache`）+ `desens_rules.RULES`，不 import core；`desensitize_core → desens_verify → desens_rules`。
- **重导出**：core 顶部 `from desens_verify import (... as ...)` 9 个名字，`core.X is desens_verify.X`；core 内部对 `_norm_manual` / `_manual_keep` / `_kept_by_user` / `_tolerant_re` / `verify_residual` 的既有调用不改（走重导出名）。
- 搬出的函数 / 常量**逐字未改**（含注释与 docstring）；`desensitize_core.py` 删去 `from functools import lru_cache`（已无用处）。
- **未一起拆**：`find_suspects`（114 行）依赖抽取层的共享常量 / 函数（`_NOT_NAME` / `_ROLE_SET` / `_RE_ROLE_NC` / `ORG_JUDICIAL` / `ORG_GOV` / `KEEP_BANKS` / `_HEAD_BAN` / `_SUS_CTX` / `_RE_PLACE` / `_ADMIN_LOOK` / `_SURNAMES2_BY_FIRST` / `_pick_name` / `SURNAMES2` 等），要先拆「共享词表 / 函数」才能单向，留待下一刀。

## 2. 测试改动

- 新增 `tests/test_desens_verify_module.py`（3 项）：
  1. `test_core_reexports_verify_layer_objects`：9 个名字 `core.X is desens_verify.X`；
  2. `test_verify_module_imports_only_stdlib_and_rules`：AST 检查 import 仅 `re` / `functools` / `desens_rules`；
  3. `test_verify_layer_helpers_smoke`：`_HIDE_FILL`、`_norm_manual`、`_manual_keep`、`_kept_by_user`、`_tolerant_re`（跨行/空格）、`_still_present`（数字边界）冒烟。
- `tests/test_report_gate.py` 一处打桩目标随迁移：`patch.object(core, "RULES", ...)` → `patch.object(desens_verify, "RULES", ...)`（`verify_residual` 现在读自己模块的 `RULES`；`core.RULES` 仍是同一对象的重导出，`ui_qt/dialogs.py` 等经 `desensitize_core.RULES` 的动态访问不受影响）。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 相关子集（verify/rules/report 模块 + fastpaths + orchestration 快照 + group_commit） | 32 tests **OK** |
| 全量 `tools/test_runner.py` | **533 tests OK**，ResourceWarning 0（434.9s） |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/static_checks.py` | **144 个 `.py` / 0** |
| `tools/debt_report.py` | 生产 **85 文件 37,981 行**（+1 文件 / +50 行 净）；tests 58 文件 16,500 行（533 测试函数）；最大文件：`ui_qt/quickfind.py` 3,544 → `desensitize_core.py` **3,481** → `ui_qt/main_window.py` 3,243；≥200 行函数 0、≥100 行 21 不变；`except Exception` 441 不变 |
| CI（master run `53100651158`，`d30a9aa`） | success（static + test）：static 144 py / 0；隐私门禁 253 文件 / 0；CI 侧 533 tests（681.2s）；`coverage_gate` 通过：整体 **80.68%** ≥ 80、4 模块达标 |

## 4. 后续（P2 ② 继续）

- 下一刀候选：`desensitize_core.py` 余下 3,481 行 —— **共享词表 / 函数 + `find_suspects`**（自检层收尾）或 **抽取层**（`scan_*` / `_extract_*` 通道 / `_EntityBag` / `extract_entities` / `assign_codes` / `collect_def_aliases`）或 `_Desensitizer` 替换层；`ui_qt/quickfind.py`（3,544，现最大）、`ui_qt/main_window.py`（3,243）、`quickfind.py`（1,957）。
- 路线图目标：最大文件 ≤3,000 行（3 个月）/ ≤2,000 行（6–12 个月）。
