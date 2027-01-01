# P2 ② 第七刀：输出层拆出 `desens_output.py`，`desensitize_core.py` 收成兼容门面（工程债偿债 Batch 17）

- 日期：2027-01-01
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ②；上一刀 `docs/2027-01-01-p2-large-file-split-desens-replace.md`
- 一句话：把 `desensitize_core.py` 最后的实现——**输出层**（`_same_text_file` / `_write_group_atomic` / `run_file`）搬到 `desens_output.py`（155 行 / 3 个名字）；core 顶部显式重导出（同一对象）；`desensitize_core.py` **276 → 148 行**，只剩**重导出门面 + `__main__` 自测**；core 不再 import `os` / `fsutil`。

## 1. 拆法（行为等价）

| 项 | 内容 |
|---|---|
| 新模块 | `desens_output.py`（155 行 / 3 名字：`_same_text_file` / `_write_group_atomic` / `run_file`；逐字搬运） |
| 依赖（单向） | stdlib `os` + `fsutil` + `desens_rules.output_tag` + `desens_report`（`build_map` / `build_report` / `scope_gaps`）+ `desens_replace.desensitize`；不 import core |
| 重导出 | core 顶部 `from desens_output import (... 3 名字 as ...)`；`core.X is desens_output.X` |
| core 现余（148 行） | docstring（补充「本模块是兼容门面」说明）+ 7 个 `desens_*` 重导出块 + `if __name__ == "__main__"` 自测块；**无顶层 `def` / `class`** |

- 搬出内容**逐字未改**（注释 / docstring / 顺序）。
- core 不再 import `os` / `fsutil`（随输出层走）；`python desensitize_core.py <file.md>` 自测入口仍可用（`run_file` 经重导出）。
- 拆分完的整体结构（7 刀，全部单向依赖 + core 顶部显式重导出同一对象）：

```
desensitize_core.py (148, facade)
 ├── desens_rules.py    546  规则表/校验/词表常量/表格列扫描
 ├── desens_report.py   417  说明/映射表生成 + 阻断·范围口径
 ├── desens_vocab.py    228  共享词表 / 姓名判定（17 名字）
 ├── desens_verify.py   398  验证 / 自检（verify_residual + find_suspects）
 ├── desens_extract.py 2462  抽取层（Entity + scan/通道 + extract_entities 等 103 名字）
 │     依赖 → desens_rules / desens_vocab / desens_verify
 ├── desens_replace.py  548  替换层（Result / _Desensitizer / desensitize / spans）
 │     依赖 → desens_rules / desens_report / desens_verify / desens_extract
 └── desens_output.py   155  输出层（run_file / _write_group_atomic / _same_text_file）
       依赖 → desens_rules / desens_report / desens_replace
```

## 2. 契约测试

- 新增 `tests/test_desens_output_module.py`（4 项）：
  1. 3 个名字 `core.X is desens_output.X`；
  2. import 白名单 `["os", "fsutil", "desens_rules", "desens_report", "desens_replace"]`；
  3. `desensitize_core` **无顶层 def / class**（兼容门面守门）；
  4. `run_file` 冒烟：临时 md → 脱敏稿 + 说明落盘、原文姓名不在脱敏稿里。
- `tests/test_desens_group_commit.py`：fsutil 打桩目标 `core.fsutil.replace_with_retry` → `fsutil.replace_with_retry`（core 不再 import fsutil；patch 的是同一个 `fsutil` 模块对象）。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 相关子集（output / group_commit / replace / extract / verify / vocab / rules / report 模块 + report_gate + fastpaths + orchestration 快照 + extract_entities 快照） | 47 tests **OK** |
| 全量 `tools/test_runner.py --coverage` | **546 tests OK**，ResourceWarning 0（441.9s） |
| 覆盖率 | 整体 **80.77%** ≥ 80、4 模块达标（`coverage_gate.py` 通过）；`desens_output.py` 90%、`desensitize_core.py` 42%（纯门面，19 stmts 重导出）、`desens_replace.py` 96%、`desens_extract.py` 81%、`desens_verify.py` 88%、`desens_vocab.py` 82%、`desens_rules.py` 75%、`desens_report.py` 99% |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/static_checks.py` | **151 个 `.py` / 0** |
| `tools/debt_report.py` | 生产 **89 文件 38,163 行**；tests 62 文件 16,751 行（546 测试函数）；最大文件：`ui_qt/quickfind.py` 3,544 → `ui_qt/main_window.py` 3,243 → `desens_extract.py` 2,462 → `quickfind.py` 1,957；`desensitize_core.py` **148**（已跌出 Top 10）；≥200 行函数 0、≥100 行 21；`except Exception` 441 不变 |
| CI（master run `53110572601`，`fc23ae9`） | success（static + test）：546 tests（877.1s）、`coverage_gate` 整体 **80.72%** ≥ 80（4 模块达标）、隐私门禁 265 文件 0 项 |

## 4. 现状与下一步

- **`desensitize_core.py` 的拆分收口**：4,638（第三刀前）→ 3,731 → 3,481 → 3,176 → 788 → 276 → **148** 行；7 个子模块、全部单向依赖、core 重导出同一对象、既有 `core.*` 调用方零改动。
- 最大文件前三现在是 UI：`ui_qt/quickfind.py` 3,544、`ui_qt/main_window.py` 3,243（仍超 3 个月 ≤3,000 目标）；`desens_extract.py` 2,462（高于 ≤2,000 的长期目标，可再拆 scan 层 / 抽取通道）。
- 下一步候选：Batch 18 = `ui_qt/quickfind.py` 或 `ui_qt/main_window.py`（需先定切法与特征快照）；`desens_extract.py` 二次拆分；coverage 低分模块（mineru_core 36% / detars_cli 33% / detars_bridge 52% / ocr_review 55%）；P3 `except Exception` 分类。
