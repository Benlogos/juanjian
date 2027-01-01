# P2 第七批：拆 `desensitize_core.desensitize`（工程债偿债 Batch 10）

- 日期：2026-12-31
- 前置：`docs/2026-12-31-engineering-debt-roadmap.md` P2 ①（先写特征测试锁行为，再抽子函数）；上一批 `docs/2026-12-31-p2-rule-editor-dialog-split.md`
- 一句话：207 行的 `desensitize`（主入口：实体 → 代号 → 区间消歧 → 替换/标注 → 疑似 → 残留自检）拆成 **48 行入口** + **`_Desensitizer`**（9 个阶段方法，9–35 行）；**Result 逐字等价**（12 场景快照；原实现与拆分后全等）；**≥200 行函数 1 → 0（里程碑）**；508 tests OK。

## 1. 拆法（行为等价）

| 新单元 | 行数 | 原 `desensitize` 里对应的段 |
|---|---:|---|
| `desensitize(...)` | 48 | 文档字符串不变；规范化 `opts`、默认 `extract/assign/resolve` 回调、算 `mode`、手工清单归一（新接口 `manual` 优先，否则 `extra_terms` + `keep` 拼）、`_norm_manual`、`manual` 模式剔除 `keep` 项、算 `keep` 列表 → 委托 `_Desensitizer(...).run()` |
| `_Desensitizer.__init__` | 22 | 持 `text/opts/manual/keep/mode/回调` + `mask_judicial/mask_gov/model_candidates` → `Result()` + `source` / `level` / `disabled`（redact 模式下列出被 `enable` 关掉的 hard/soft 规则）+ `marks` |
| `_Desensitizer.run` | 29 | 实体 → 替换 pairs → 安全文件名 → `page_index` → 区间收集 → `mark` 提前返回 → 拼脱敏稿 → 疑似（非 manual 模式）→ `verify_residual` → 返回 `res` |
| `_Desensitizer.extract_entities` | 35 | `manual` 模式只走 `_entities_from_manual` + `assign_fn`；否则 `extract_fn(...)` → `assign_fn` → `collect_def_aliases` → `_prune_risky_alias`；地址核心别名并入；`res.entities`；`res.kept`（只列文中确实出现的保留条目） |
| `_Desensitizer.replacement_pairs` | 18 | 原文 + 别名 → 代号：空串剔除、续字表 `cont`（后缀续字让给更长写法）、按长度降序 |
| `_Desensitizer.apply_safe_source` | 20 | `res.source` 存在时按 pairs 替换成代号得 `res.safe_source`（`cont` 用负向前瞻 `(?![...])`） |
| `_Desensitizer.record` | 9 | 原 `record` 闭包：`res.hits` 追加（页码 `_page_at(marks, pos)`）、`res.stats` 计数、有 raw 则 `res.originals` 追加 |
| `_Desensitizer.collect_spans` | 9 | `with_rules = mode not in ("entity", "manual")`；`_number_spans(resolve_fn(_collect_spans(text, ents, opts, with_rules=..., keep=...)))` |
| `_Desensitizer.finish_mark` | 14 | `mark` 模式：`mode="mark"`、逐 span `record` + `spans` 追加（code 空）、`MARK_HEADER + render_marks`、`suspects`（剔除点名保留）；不跑残留自检直接返回 |
| `_Desensitizer.render_text` | 32 | `mode` 归一（entity / manual / redact）+ 一次性拼脱敏稿（`repl` 原样写入、`record` 记代号、`spans` 追加、`cur` 推进） |

- 原逻辑、注释、求值顺序逐字保留（`record` 闭包改方法、`marks` 挂实例；原顶部 `page_index` 在区间收集前算，改为 `run` 里同位置赋值）。
- 模块未导入 typing / 无 `from __future__ import annotations`，新方法不加类型注解（与模块风格一致）。
- `desensitize_core.py` 4,596 → 4,638 行（+42，来自方法签名/空行）。

## 2. 特征测试（先写，后拆）

新增 `tests/test_desens_orchestration_characterization.py`（1 项）+ 夹具 `tests/fixtures/desensitize_snapshot.json`（46,075 B）。合成语料 `TEXT_MAIN`（张某某 / 广州例一科技有限公司 / 李某某 / 广州例甲律师事务所 / 广州市天河区人民法院 / 广州市市场监督管理局 / 银行卡 / 邮箱 / 车牌 / 邮编 / 案号），12 场景：

| 场景 | 锁定的分支 |
|---|---|
| `default_soft_redact` | 标准档 + `source → safe_source` 文件名脱敏 |
| `level_hard` | 轻度档：只脱硬指标（案号/车牌不脱 → `residual_off`） |
| `level_keep` | 最严档：邮编也脱 |
| `entity_mode` | 仅主体：不扫号码规则（`with_rules=False` + `mode="entity"`） |
| `mark_mode` | 仅标注：`MARK_HEADER + render_marks`、无代号、suspects 保留、不跑自检（`checked=False`） |
| `manual_mode` | 纯自定义：只按点名替换、`keep` 项被剔除、不跑疑似 |
| `manual_redact_mixed_actions` | 脱敏 + 手工清单混合 `mask` / `keep` / `as`（`repl` 原样写入、记录仍记代号） |
| `old_api_extra_terms_keep` | 老接口 `extra_terms` + `keep` 拼成 manual；`res.kept` 只列文中出现的 |
| `mask_judicial_and_gov` | 裁判机构 + 国家机关开关 |
| `disable_phone_rule` | `enable.phone=False` → `res.disabled=["phone"]` + `residual_off` |
| `hooks_extract_assign_resolve` | 三个原生扩展点（extract/assign/resolve）调用参数与轨迹 |
| `empty_text_none_opts` | 空文本 + `opts=None` 默认路径 |

- 快照内容：`text` / `mode` / `level` / `stats` / `hits` / `spans` / `originals` / `leaks` / `residual_hard` / `residual_off` / `suspects` / `kept` / `checked` / `leak_rate` / `disabled` / `source` / `safe_source` / `entities`（raw/kind/role/page/alias/aliases/fixed）；钩子场景另记 `extra` 调用轨迹。
- 快照由未改动原实现生成，拆前先跑通；拆后一字不改继续通过。若有意改脱敏行为，须同步更新快照并在报告里说明。

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 特征测试（拆前 / 拆后） | 1 test **OK**（原实现、拆分后各一次） |
| 原实现备份副本 vs 拆分后 直接对照（12 场景） | `orig == new == snap` 全 **True** |
| 相关既有测试 `test_core_hooks` / `test_report_gate` / `test_desens_fastpaths` / `test_desens_group_commit` / `test_extract_entities_characterization` | 30 tests **OK** |
| 全量 `tools/test_runner.py --coverage` | **508 tests OK**（原 507 + 新增 1），ResourceWarning 0（410.8s ≈ 6.8m） |
| `tools/static_checks.py` | **138 个 `.py` / 0** |
| `ruff check .`（0.17.8，E/W/B/F） | All checks passed |
| `tools/coverage_gate.py --show` | 通过：TOTAL **80.67%** ≥ 80（+0.14pt）；四模块不变（92.15/89.96/88.55/90.45）；`desensitize_core.py` 84% |
| `--tighten` | 无需变更（`floor(80.67)=80` 与现阈值一致） |
| `tools/debt_report.py` | `desensitize` **207 → 48 行**（`_Desensitizer` 9 方法 9–35 行：`__init__` 22 / `run` 29 / `extract_entities` 35 / `replacement_pairs` 18 / `apply_safe_source` 20 / `record` 9 / `collect_spans` 9 / `finish_mark` 14 / `render_text` 32）；**≥200 行函数 1 → 0**；≥100 行 **22 → 21**；生产 82 文件 37,127 → 37,169 行；tests 54 → 55 文件 15,451 → 15,598 行（测试函数 508）；`except Exception` 423 不变 |
| `tools/qt_smoke.py` / `selfcheck.py` | 37/37 / 48/48 |
| CI | run `52977191066`（`42917a9`，含 `d19a8d9` + `b97cd1d`）**success**（static + test 双绿）；CI 侧 508 tests、TOTAL **80.66% ≥ 80%**、4 模块达标；敏感内容门禁 `check_sensitive_content --history` 通过（0 项） |

> 过程备注：首次 CI 的 **static** 挂在新加的「敏感内容门禁」上（test job 通过）——本批合成语料里的 `test@example.com` 与 `（2024）粤01民初123号` 虽为故意假号/示例案号，但还没进 `tools/check_sensitive_content.py` 的白名单（`_ALLOW_EMAIL` / `_ALLOW_CASENO`），历史扫描把它们当疑似 PII 拦下；并行会话在 `42917a9` 把这两组合成样例补进白名单后，门禁 235 文件 0 项、CI 双绿。**以后新增合成样例（邮箱/案号/手机/证件/银行卡）要同步维护该白名单。**

## 4. 后续

- **P2 ① 大函数里程碑**：≥200 行函数清零（7 → 0，共 7 批：`extract_entities` → `scan_plan` → `build_qss` → `build_report` → `_build_main` → `RuleEditorDialog.__init__` → `desensitize`）。≥100 行还有 21 个，按顺序接续：`mineru_core.parse_file`(186) → `tools/qt_gallery._build`(180，工具脚本) → `detars_cli.main`(167) → `review_export.export_case`(158) → `ui_qt/entity_review._build_ui`(156) → `quickfind.locate_hit`(150) …
- P2 ② 大文件拆模块（`desensitize_core.py` 4.6k、`ui_qt/quickfind.py` 3.5k、`main_window.py` 2.9k…）。
- 下个版本号待维护者确认（原建议 v0.12.0）。
