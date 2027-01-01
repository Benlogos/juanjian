# P2 第一批：拆 `desensitize_core.extract_entities`（工程债偿债 Batch 5）

- 日期：2026-12-31
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ①（先写特征测试锁行为，再抽子函数）
- 一句话：426 行的 `extract_entities` 拆成 1 个实体表类（`_EntityBag`）+ 5 个通道函数 + 模块级 `_ADDR_STOP`/`_cut_addr`；公共入口缩到 **37 行**、全部子单元 ≤91 行；**行为逐字等价**（18 条特征快照 + 数十个本地 md / 数千实体改前改后完全一致）。

## 1. 拆法（行为等价）

| 新单元 | 行数 | 原 `extract_entities` 里对应的段 |
|---|---:|---|
| `_ADDR_STOP` + `_cut_addr(addr)`（模块级） | 91 | 原函数内的地址清洗闭包（含全部 OCR/表格注释） |
| `_EntityBag`（`add()` 放行门 + found/order） | 86 | 原函数里的 `add()` 闭包 + `found`/`order` |
| `_extract_anchor_channels(text, marks, bag)` | 83 | 1) 冒号角色锚点 / 1.2 表格姓名字段 / 1.3 表格列（HTML+md）/ 1.5 无冒号锚点 / 1.55 后置称谓 / 1.56 水印横幅 |
| `_extract_org_channels(text, marks, bag)` | 29 | 1.6 裁判机构+机关（受开关控制）/ 1.7 普通单位 / 1.75 个体户 |
| `_extract_addr_channels(text, marks, bag)` | 41 | 2) 地址锚点（`_ADDR_RE`/`_ADDR_WEAK_RE`，含 `_flatten` 坐标映射）+ 2.5 判决落款 |
| `_extract_dict_channels(text, marks, bag, extra_terms, model_candidates)` | 43 | 3) 自定义词典 / 4) 并列传递 / 5) 模型候选 |
| `_add_partner_tail_aliases(text, order)` | 12 | 合伙制机构全称后缀别名 |
| `extract_entities(...)` | **37** | 只做：manual 归一化 → 建 `_EntityBag` → 依次调 5 个通道 → 合伙后缀 → 按首次出现排序返回 |

- 原逻辑与注释逐字保留（仅把 `add(...)`→`bag.add(...)`、`mask_*/found/order`→`bag.*`、删 4 格缩进）。
- 通道执行顺序与原实现完全一致（`add()` 的别名合并/去重依赖已收实体，顺序即语义）。
- `_EntityBag`、`_cut_addr` 都可独立单测（后续 P3 若动 `except`/边界可针对性补）。

## 2. 特征测试（先写，后拆）

新增 `tests/test_extract_entities_characterization.py`（2 项 / 18 条子用例快照）：
- 锁定「文本 → 实体快照（raw / kind / role / source / page / fixed / aliases + 顺序）」；
- 覆盖全部通道：冒号锚点（人/单位）、表格姓名字段、md 表列、HTML 表列、无冒号锚点、后置称谓、水印横幅、裁判机构、机关、普通单位、个体户、地址锚点、词典（as/keep/hide）、并列传递、模型候选、合伙后缀、跨页页码；
- **在未改动的实现上先跑通，再拆**；拆完一字不改继续通过（改抽取行为须同步更新快照并在报告说明）。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 特征测试（拆前 / 拆后） | 2 tests / 18 subtests **OK** |
| 本地真实评测集快照（`eval/identity_real` 全部数十个 md × 2 模式：默认 / `mask_judicial+mask_gov`） | 改前/改后 **逐条完全一致**（数千个实体；`json` 对比 `True`）；耗时 3.31s → **3.25s**（无回退） |
| 全量 `tools/test_runner.py` | **501 tests OK**（原 499 + 新增 2），ResourceWarning 0 |
| `tools/static_checks.py` | 131 个 `.py` / 0 |
| `ruff check .`（E/W/B/F） | All checks passed |
| `tools/debt_report.py` | ≥200 行函数 **7 → 6**；≥100 行 **28 → 27**；`extract_entities` **426 → 37 行** |
| CI | push 后由 GitHub Actions 验证 |

## 4. 后续

- P2 继续：`redact_scan.scan_plan`（254 行）→ `desensitize_core.build_report`（221 行）→ `desensitize`（207 行）→ `ui_qt/theme.build_qss`（231 行）→ `ui_qt/quickfind._build_main`（211 行）→ `ui_qt/dialogs.__init__`（210 行）→ `mineru_core.parse_file`（186 行）……
- 每拆一个同样「先补特征测试→等价性对照（特征快照 + 真实集快照）→全量回归」。
