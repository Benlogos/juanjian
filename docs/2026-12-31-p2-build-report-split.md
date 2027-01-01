# P2 第四批：拆 `desensitize_core.build_report`（工程债偿债 Batch 7）

- 日期：2026-12-31
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ①（先写特征测试锁行为，再抽子函数）；上一批 `docs/2026-12-31-p2-theme-build-qss-split.md`
- 一句话：221 行的 `build_report`（脱敏说明 / 标注说明全文生成）拆成 **`_ReportBuilder`**（11 个方法，最大 42 行）+ **30 行**入口；**输出逐字等价**（10 个场景的说明全文快照，冻结时间 2026-12-31 18:00；原实现与拆分后全等）；505 tests OK。

## 1. 拆法（行为等价）

| 新单元 | 行数 | 原 `build_report` 里对应的段 |
|---|---:|---|
| `_ReportBuilder.__init__` | 10 | 持有 `res` / `mark_mode` / `manual_mode` / `core_blocked` / `gaps` / `core_blockers`、行列表 `L`、章节计数 `_n` |
| `_ReportBuilder.sec(title)` | 9 | 原 `sec()` 闭包：章节号自动累加（`一二三…`，>10 用数字） |
| `_ReportBuilder.add_header()` | 23 | 标题（`# 脱敏说明` / `# 标注说明`）+ 源文件（`safe_source`）+ 生成时间 + `_add_banner()` + 非标注模式的「性质说明」段 |
| `_ReportBuilder._add_banner()` | 30 | 顶部横幅：标注模式提示 / `core_blocked` 未通过自检 / `gaps` 仅限当前范围 / 全绿可对外提供，四个分支 + 尾空行 |
| `_ReportBuilder.add_stats()` | 20 | 「统计」节：自定义模式说明（`manual_mode`）+ `| 类型 | 处数 |` 表（按处数降序）+ 合计 |
| `_ReportBuilder.add_self_check()` | 12 | 标注模式 → 「标注方式」节 3 条；否则调 `_add_residual_check()`；末尾空行（与原 `if/else` 后统一 `L.append("")` 一致） |
| `_ReportBuilder._add_residual_check()` | 42 | 「残留自检」节：未执行自检 / 通过（`originals` 去重计数 + `residual_off` 汇总）/ 泄漏（按类型计数 + 泄漏率）/ 启用规则残留（按类型计数）三路分支 + 尾注 |
| `_ReportBuilder.add_kept()` | 15 | 「点名保留」节（有 `res.kept` 才出）：含原文警示 + 列表 |
| `_ReportBuilder.add_code_table()` | 22 | 「代号对照」节（标注模式跳过）：`_code_table(entities)` 表格 + `fixed` 条目提示 |
| `_ReportBuilder.add_page_details()` | 21 | 「逐页明细」节：按页/类型分组（按处数降序）、`>6` 个代号省略号、标注模式只报数量不列原文 |
| `_ReportBuilder.add_suspects()` | 21 | 「疑似未脱敏」/「疑似未标注」节（有 `res.suspects` 才出）：警示 + 表格 |
| `build_report(res, map_rows=None)` | **30** | 签名/文档不变；只做：`mode` 判定 → `report_blockers` 拆 `core_blockers`/`core_blocked` → `scope_gaps` → 建 `_ReportBuilder` → 按原顺序调 7 个节方法 → `"\n".join(builder.L)` |

- 原逻辑、注释、文案、空行逐字保留（换行拼接位置不变，快照逐字校验）；`map_rows` 参数原实现未使用、保持未使用（特征测试显式锁定「传了不改变输出」）。
- 小节顺序与方法调用顺序一致：header → 统计 → 自检/标注方式 → 点名保留 → 代号对照 → 逐页明细 → 疑似；`core_blocked` 优先于 `gaps` 的横幅判定顺序不变。

## 2. 特征测试（先写，后拆）

新增 `tests/test_build_report_characterization.py`（2 项）+ 快照夹具 `tests/fixtures/build_report_snapshot.json`（14,588 B）：

- 冻结 `desensitize_core.datetime`（`2026-12-31 18:00`），对 10 个代表性 `Result` 生成说明全文并逐字比对：

| 场景 | 锁定的分支 |
|---|---|
| `a_clean_redact` | 全绿口径（自检通过、可对外提供）+ 代号对照（人员/单位/地址/词条、无角色 `—`、`fixed` 条目提示）+ `originals` 去重计数 + 逐页明细 `>6` 代号省略号 |
| `b_manual_scope_clean` | 自定义模式统计说明 + `gaps` 横幅（仅限当前范围）+ 自检通过 |
| `c_hard_level_disabled_scope` | 轻度档 + 手动关闭规则两条范围缺口用「；」连接 |
| `d_entity_scope` | 仅主体模式缺口 |
| `e_mark_mode` | `# 标注说明`、标注横幅、标注方式 3 条、`kept` 节仍输出、无代号对照、逐页只报数量、疑似未标注 |
| `f_unchecked` | 未执行自检（横幅阻断 + 小节「未执行自检。」） |
| `g_leaks_and_residual_hard` | 泄漏（类型计数 + 泄漏率 `12.34%`）与启用规则残留两行同出，含隐藏空行 |
| `h_residual_off_only` | 通过 + `residual_off` 汇总（按数量降序） |
| `i_kept_and_suspects` | 点名保留 + 疑似未脱敏两节，阻断文案「点名保留 2 项、疑似未脱敏 2 项」 |
| `j_manual_with_leaks` | 自定义模式 + 泄漏：`core_blocked` 优先于 `gaps`，统计自定义说明保留 |

- 另 1 项：`build_report(res, map_rows=[...])` 输出与不传完全相同（锁未用参数行为）。
- 快照由未改动原实现生成，拆前先跑通；拆后一字不改继续通过。快照放 `tests/fixtures/` 而非内嵌：报告正文含 >120 字长段，内嵌会触发 ruff E501。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 特征测试（拆前 / 拆后） | 2 tests **OK**（原实现、拆分后各一次） |
| 原实现备份副本 vs 拆分后 直接对照（10 场景说明全文） | `new == orig == snap` 全 **True**（JSON 逐字相等） |
| 现有口径测试 `tests/test_report_gate.py` | 与特征测试合并 16 tests **OK** |
| 全量 `tools/test_runner.py --coverage` | **505 tests OK**（原 503 + 新增 2），ResourceWarning 0（362.1s ≈ 6m） |
| `tools/static_checks.py` | **134 个 `.py` / 0** |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/coverage_gate.py --show` | 通过：TOTAL **80.48%** ≥ 80（+0.03pt）；四模块不变；`desensitize_core.py` 83% |
| `--tighten` | 无需变更（`floor(80.48)=80` 与现阈值一致） |
| `tools/debt_report.py` | `build_report` 221 → **30 行**；≥200 行函数 **4 → 3**；≥100 行 **25 → 24**；生产 81 文件 36,675 → 36,724 行；tests 51 → 52 文件 14,746 → 14,950 行（测试函数 505）；`except Exception` 423 不变 |
| `tools/qt_smoke.py` / `selfcheck.py` | 37/37 / 48/48 |
| CI | run `52952811296`（`41abe4e`）**success**（static + test 双绿）；CI 侧 505 tests、TOTAL **80.50% ≥ 80%**、4 模块达标 |

## 4. 后续

- P2 继续（每个都「先写特征测试 → before/after 对照 → 全量回归」）：`ui_qt/quickfind._build_main`(211) → `ui_qt/dialogs.__init__`(210) → `desensitize_core.desensitize`(207) → `mineru_core.parse_file`(186)。
- 之后 P2 ② 大文件拆模块（`desensitize_core.py` 4.6k、`ui_qt/quickfind.py` 3.5k、`main_window.py` 2.9k…）。
- 下个版本建议 v0.12.0（版本号待维护者确认）。
