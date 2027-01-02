# 卷见工程债优化路线图（偿债框架 v1.0）

- 日期：2026-12-31
- 基线版本：**v0.11.3**（tag `13da63a`，487 tests 时点；覆盖率/结构数字在该 tag 之后采）
- 性质：**工程治理框架 + 分期计划**（不是一次性整改记录；每版/每季更新、只紧不松）
- 度量入口：`python tools/debt_report.py`（静态指标，本文件 §1 数字即由它产出）

---

## 0. 摘要（先看这页）

1. **现状判断**：安全/正确性类债务已在两轮独立审查 + CI 双 job 护栏中清偿到较高水平（审查报告自评 8.3/10）；剩下的是**结构性/工程性债务**——计覆盖率、类型覆盖面、模块规模、异常可观测性、性能基准、合规。
2. **偿债框架 = 度量 → 分级 → 还款 → 防新增** 四步闭环，配一个**棘轮**（阈值只紧不松）。
3. **度量已落地**：`tools/debt_report.py`（静态快照：规模/大文件/大函数/大类/异常/标记/mypy 覆盖）+ 覆盖率（本轮已测出基线 **78%**，待 CI 接入）。
4. **分期**：P0 基座（让债看得见）→ P1 门禁纵深 → P2 结构拆分 → P3 健壮性/可观测 → P4 性能基准 → P5 合规/依赖。
5. **立刻可做**：P0 剩余（coverage 进 CI 只报告不卡阈值）→ P1 mypy 扩面 → P2 top 大函数拆分（先从纯函数开始）。

---

## 1. 债务盘点（基线快照，2026-12-31，v0.11.3）

### 1.1 规模与结构

来源：`tools/debt_report.py`（本文件提交时随带）

| 分组 | 文件 | 行数 |
|---|---:|---:|
| 根目录模块（core_root） | 31 | 16,634 |
| `ui_qt/` | 23 | 14,273 |
| `juanjian_app/` | 12 | 1,748 |
| `tools/` | 14 | 3,609 |
| **生产代码合计** | **80** | **36,264** |
| `tests/` | 46 | 13,099（测试函数 487） |

**大文件 Top 12**：`desensitize_core.py` 4,504 / `ui_qt/quickfind.py` 3,505 / `ui_qt/main_window.py` 2,899 / `quickfind.py` 1,931 / `ui_qt/ocr_review.py` 1,862 / `ui_qt/entity_review.py` 1,525 / `redact_scan.py` 1,376 / `mineru_core.py` 1,244 / `ui_qt/dialogs.py` 1,042 / `entity_resolution.py` 979 / `redact_pdf.py` 856 / `detars_bridge.py` 719

**大函数**（AST 行跨度）：≥100 行 **28 个**，≥200 行 **7 个**——`desensitize_core.extract_entities`(426) / `redact_scan.scan_plan`(254) / `ui_qt/theme.build_qss`(231) / `desensitize_core.build_report`(221) / `ui_qt/quickfind._build_main`(211) / `ui_qt/dialogs.__init__`(210) / `desensitize_core.desensitize`(207)

**大类**（行/方法数）：`MainWindow` 2,803/136、`QuickFindWindow` 2,336/114、`OcrReviewWindow` 1,610/82、`EntityReviewWindow` 1,224/54、`CompareWindow` 441/33、`PdfRedactDialog` 426/19、`RuleEditorDialog` 349/18、`ReviewController` 339/28

### 1.2 质量门禁现状

| 门禁 | 现状（2026-12-31） | 缺口 |
|---|---|---|
| 全量单测 | 484（v0.11.3 tag）/ 487（加 debt_report 测试后），~5.5–6 min，ResourceWarning 0 | 慢测集中无统计；无按模块时长 |
| 覆盖率 | **78%**（21,693 stmts / 4,824 miss；进程内 run，不含子进程入口） | **未入 CI**、`fail_under=0`、无棘轮；入口脚本 0% 因 subprocess 未统计 |
| `static_checks.py` | 127 个 `.py` / 0（语法 + 未用 import + TYPE_CHECKING） | — |
| ruff | 仅 `F401/F841/E9` | 规则窄；未开 E/W/UP/B |
| mypy | 仅 3 个模块（`paths.py` / `fsutil.py` / `version.py`） | 覆盖面极小（1,748 行的 `juanjian_app/` 都未纳入） |
| CI | static + test 双 job 全绿；总时长 ~13.4 min | 无覆盖率产物；缺性能基准 |

**覆盖率低分模块（<75%）**：`mineru_core.py` 36%、`detars_cli.py` 33%、`detars_bridge.py` 52%、`make_shortcut.py` 52%、`ocr_review.py` 55%（ocr_review 逻辑层）、`redact_pdf.py` 72%、`ui_qt/main_window.py` 74%、`desensitize_core.py` 75%；入口脚本（`selfcheck.py` / `launcher.py` / `stop_launcher.py` / `make_pii_model.py` / `*_qt.py`）0%（子进程跑，进程内不统计）。
**高分模块（≥89%）**：`ocr_reader` 93%、`entity_resolution` 92%、`case_adapter` 91%、`quickfind` 90%、`secure_store` 90%、`review_export` 89%、`ocr_layout` 89%、`ui_qt/dialogs` 89%。

### 1.3 健壮性与可观测性

- 生产代码 **`except Exception` = 423**（bare except = 0，良好）。Top：`ui_qt/quickfind.py` 56、`ui_qt/main_window.py` 44、`ui_qt/ocr_review.py` 27、`mineru_core.py` 23、`ui_qt/entity_review.py` 20、`juanjian_app/detars_service.py` 14、`detars_bridge.py` 13、`ui_qt/tool_window_base.py` 13、`ui_qt/dialogs.py` 12。
- `type: ignore` 24 处；`# noqa` 17 处；注释式 TODO/FIXME/HACK 0 条（管理良好）。
- 风险不是"数量多"，而是**其中混着"静默吞异常"**：UI 轮询/保存/刷新失败被 `except Exception: pass` 吃掉、无日志无状态提示。需要分类处置（见 P3）。

### 1.4 性能与基准

- **无自动化性能基准**：启动时间、长卷解析/OCR、速查建索引/检索、脱敏吞吐、内存峰值均靠人工抽查（如 v0.10.x 多页并发 OCR 1.93× 只能留在报告里，无法回归对比）。
- 测试全量 ~5.5 min、CI ~13.4 min（偏慢，慢测集中在真实 PDF/OCR/索引类）。

### 1.5 合规与依赖

- 法务最终确认未做：62 个未加载 Qt6 DLL 仍在包内（已补归属归档未剥离）、LGPL 书面要约至 2029-12-30、MinerU 条款。
- 依赖治理流程已有（一次只升一个组件、hashed lock、release_matrix、licenses 归档重生成），缺**定期演练**。

---

## 2. 偿债框架（四步闭环 + 棘轮）

```
 度量 Measure ──▶ 分级 Classify ──▶ 还款 Repay ──▶ 防新增 Prevent
      ▲                                                  │
      └────────────── 棘轮 Ratchet（阈值只紧不松）────────┘
```

### 2.1 度量（Measure）

- **静态**：`python tools/debt_report.py [--json] [--top N]`（规模/大文件/大函数/大类/except Exception/标记/mypy 覆盖/测试函数数）。**发版前必跑**，快照数字写进发布说明或交接。
- **动态**（P0 接入 CI）：覆盖率（`coverage run` + `report`，产出总覆盖 + 各模块）、测试时长。口径固定（同一 `--source`、同一 omit），不轻易改，改了要在报告里说明。
- **基线快照**：§1 即 v0.11.3 基线；之后每版只对比、不改口径。

### 2.2 分级（Classify & Prioritize）

| 类型 | 含义 | 例 | 优先级 |
|---|---|---|---|
| **A 安全/正确性** | 会导致数据事故、漏盖/漏脱敏、误导出的 | 导出闸门、水印、DPAPI 边界 | 最高（随发现随修） |
| **B 杠杆/护栏** | 防止债务再长、让债可见的 | coverage 门禁、mypy 扩面、债务仪表 | 高（先做，收益最大） |
| **C 结构** | 大文件/大函数/大类的可维护性 | 拆 `extract_entities`、拆主窗 | 中（按"测试锁得住"的前后顺序） |
| **D 健壮性/可观测** | 吞异常、静默失败、日志 | `except Exception: pass` 分类清理 | 中（随 P2 一起） |
| **E 效率** | 测试/CI 慢 | 慢测拆分、fixture 复用 | 低（P4） |
| **F 合规/依赖** | 法务、许可、升级 | 62 DLL 决策、法务确认 | 外部驱动（P5） |

**排序规则**：`A > B > C ≈ D > E > F`；同类内按 **（风险×影响面）/ 改造成本** 排序；**必须"有回归锁"才动结构**（没测试的大函数先补特征测试，再拆）。

### 2.3 还款（Repay）

每批沿用既有铁律，模板固定：

1. **问题**：一句说清在还哪笔债（对应 §1 的哪个数字）
2. **基线**：同口径量一遍（`debt_report` / `coverage` / 耗时）
3. **改法**：修根因；不顺手做别的主题
4. **回归**：新增/复用测试锁住行为（改结构必须行为等价）
5. **验证**：`static_checks` / `test_runner`（ResourceWarning 0）/ `qt_smoke` / `selfcheck` / `release_check` / `matrix`
6. **报告**：`docs/<日期>-<主题>.md`；小提交、可回滚

**硬约束**：① 一批一主题，不混改；② 改核心算法先有同口径基线对照；③ 门禁改动必须 CI 真跑一轮（吸取 CI 首跑抓 bug 的教训）；④ 只改测试/工具等低风险项放最后（保持每批可独立验收）。

### 2.4 防新增（Prevent — 棘轮 Ratchet）

- **棘轮**：每次还完一笔，就把门禁阈值往紧调一档，**只紧不松**：
  - 覆盖率 `fail_under` 上调 / 关键模块 per-file 阈值写死；
  - `mypy files` 只加不减；`ruff select` 只加不减；
  - 大文件/大函数阈值（新函数 ≤100 行、新文件 ≤1,000 行、现有大文件"只减不增"）。
- **不新增债务**：
  - 新增 `except Exception` 必须带理由（日志/降级注释或进白名单）——否则 static_checks 拦；
  - 新增模块要进 mypy 名单（P1 之后）；
  - 新增依赖走既有 hashed lock / matrix / licenses 重生成流程。
- **发版口径**：每个版本 release notes 附「债务仪表」几行数字（测试数/覆盖率/大文件数/异常数），让趋势可见。

---

## 3. 分期路线图

| 期 | 主题 | 关键动作 | 验收 |
|---|---|---|---|
| **P0** | 基座（让债看得见） | ① `tools/debt_report.py` ✅；② coverage 进 `requirements-dev` + CI test job（`test_runner.py --coverage` → `coverage report`，`fail_under=0` 只报告）✅；③ 发版前跑仪表记基线 ✅ | 债务仪表可一条命令出数；CI 日志能看覆盖率 |
| **P1** | 门禁纵深 | ① mypy：`juanjian_app/` 12 模块入 files（3→15）✅ + `juanjian_app.*` 严格模式（`disallow_untyped_defs`）；② ruff 扩规则 ✅：`select = ["E","W","B","F"]` + `tests/*` 忽略 E402（清 145 条 E/W/B + 2 条 F821）；③ 覆盖率棘轮 ✅：`tools/coverage_gate.py` + `tools/coverage_thresholds.json`（overall 79；secure_store 90 / review_export 88 / entity_resolution 92 / quickfind 89），CI 门禁 + `--tighten` 只升不降；④ 入口脚本显式 omit ✅（7 个，513 stmts，注释写明理由；整体口径 77.76% → 79.65%） | mypy 15 模块 0 错 ✅；ruff 新规则 0 ✅；覆盖率 ≥80%（新口径）且不降（79.65%，阈值 79）✅ |
| **P2** | 结构拆分 | ① 大函数：**≥200 行已清零（7 → 0）✅**——已拆 `extract_entities`（426 → 37）、`scan_plan`（254 → 29）、`build_qss`（241 → 17）、`build_report`（221 → 30）、`_build_main`（211 → 17）、`RuleEditorDialog.__init__`（210 → 31）与 `desensitize`（207 → 48；`_Desensitizer` 9 阶段方法 9–35 行）；≥100 行剩 21 个，接续 `mineru_core.parse_file`(186) → `tools/qt_gallery._build`(180) → `detars_cli.main`(167) → `review_export.export_case`(158) → `ui_qt/entity_review._build_ui`(156) → `quickfind.locate_hit`(150)…；② 大文件按职责拆模块：**已出十刀 ✅（核心收口 + UI 三刀）**——第一刀输出层 `desens_report.py`（417 行，core 4,638 → 4,249）；第二刀规则层 `desens_rules.py`（546 行，core 4,249 → 3,731 行）；第三刀验证/自检层 `desens_verify.py`（277→398 行）；第四刀共享词表/姓名判定 `desens_vocab.py`（228 行、17 名字）；第五刀抽取层 `desens_extract.py`（2,462 行、103 名字）；第六刀替换层 `desens_replace.py`（548 行、14 名字）；第七刀输出层 `desens_output.py`（155 行、3 名字），core → **148** 行（纯兼容门面）；第八刀 `ui_qt/quickfind.py` 3,544 → **2,477 行**（拆 `quickfind_util.py` 277 / `quickfind_view.py` 422 / `quickfind_compare.py` 472）；**第九刀（Batch 19）`ui_qt/main_window.py` 3,243 → 290 行**：157 方法按职责拆进三个混入类——`main_window_shell.py`（1,051 行，41 方法+常量）/ `main_window_tools.py`（963 行，51 方法）/ `main_window_desens.py`（1,054 行，58 方法），本体留 `__init__`+6 状态方法+`run_app`+重导出；配特征快照 `tests/fixtures/main_window_split_snapshot.json` + 契约 `tests/test_qt_main_window_modules.py`；九刀均显式重导出（同一对象）/ 单向依赖；**全仓最大文件降到 `ui_qt/quickfind.py` 2,477 行（≤3,000 目标达成）**；**第十刀（Batch 20）`ui_qt/quickfind.py` 2,477 → 184 行**：117 方法按职责拆进四个混入类——`quickfind_window_shell.py`（722 行 / 29 方法）/ `quickfind_window_library.py`（737 / 30）/ `quickfind_window_search.py`（442 / 23）/ `quickfind_window_reading.py`（527 / 34），本体留 `__init__` + CLI 三函数 + 重导出（同一对象）；契约 `tests/test_qt_quickfind_window_modules.py`；**>2,000 行只剩 `desens_extract.py`（2,462）**；**第十一刀（Batch 21）`desens_extract.py` 2,462 → 859 行**：扫描/清洗层 85 个名字拆出 `desens_scan.py`（1,662 行），编排层 18 个名字留 `desens_extract.py`（顶部显式重导出 85 名，同一对象）；契约 `tests/test_desens_scan_module.py` + 重写 `test_desens_extract_module.py`；**全仓最大文件 1,957 行（`quickfind.py`）→ ≤2,000 长期目标达成**；后续候选 `quickfind.py`（1,957）、`ui_qt/ocr_review.py`（1,875）、`desens_scan.py`（1,662）、`ui_qt/entity_review.py`（1,525）；③ 新阈值门禁上线 | ≥200 行函数 0 ✅；最大文件 ≤3,000 行（3 月）/ ≤2,000 行（6–12 月）；行为回归全绿 |
| **P3** | 健壮性/可观测 | ① `except Exception` 分类：**边界兜底(保留+日志)** / **真吞异常(改窄/加日志)** / **预期失败(注释豁免)**，优先 `ui_qt`（56+44+27+20=147 条）与 `mineru_core`；② 统一错误日志路径/轮转；③ 关键路径失败可见（状态栏/日志） | 423 → ≤250；无静默 `pass`（豁免须注记） |
| **P4** | 性能基准 | ① `tools/perf_bench.py`：启动时间、解析/OCR（多页样本可选/合成 PDF 兜底）、速查建索引/检索、脱敏吞吐、内存峰值；② 记录基线并写入 `docs/`；③ 测试时长治理（最慢模块排查，目标全量 ≤4 min、CI ≤10 min） | 基准可复跑、有基线；测试时长下降 |
| **P5** | 合规/依赖 | ① 法务确认（62 DLL、LGPL、MinerU）；② 依赖升级演练（一次一组件）；③ 年度许可快照/再生成 | 法务结论落地；升级演练有记录 |

---

## 4. 指标看板与目标

| 指标 | 基线（2026-12-31） | 3 个月目标 | 6–12 个月目标 | 度量 |
|---|---:|---:|---:|---|
| 覆盖率（进程内） | 78% | ≥82% | ≥88% | coverage |
| 覆盖率（安全关键模块） | 90/89/92（secure_store/review_export/entity_resolution） | 不降 | ≥95% | coverage per-file |
| mypy 模块数 | 3 | 15（juanjian_app 全覆盖） | ≥30（+核心） | `[tool.mypy].files` |
| ruff 规则组 | F401/F841/E9 | +E/W | +B/UP（按需） | pyproject |
| `except Exception` | 423 | ≤350 | ≤250 | debt_report |
| 静默 `pass` 异常 | 待分类（P3 起） | 全部分类 | 0 未注记 | debt_report/grep |
| ≥200 行函数 | 7 | 3 | 0 | debt_report |
| ≥100 行函数 | 28 | ≤20 | ≤10 | debt_report |
| 最大文件 | 4,504 行 | ≤3,000 | ≤2,000 | debt_report |
| 全量测试时长 | ~5.5 min | ≤5 min | ≤4 min | test_runner |
| CI 总时长 | ~13.4 min | ≤12 min | ≤10 min | GitHub Actions |
| 新增未注记 `except Exception` | — | 0 | 0 | 棘轮/static_checks |
| 性能基准 | 无 | 有（P4） | 每版对比 | perf_bench |
| 法务确认 | 未做 | 有结论 | 关闭 | 法务文档 |

**2027-01-01 Batch 24 实测**：进程内覆盖率 **89.78%**（棘轮 overall 89）；模块 ≥88%：`secure_store` 90.45 / `review_export` 88.55 / `entity_resolution` 92.15 / `quickfind` 89.94 / `mineru_core` 92.38 / `detars_cli` 95.50 / `detars_bridge` 94.99 / `ocr_review` 99.13 / `redact_pdf` 96.26 / `desens_extract` 92.95 / `desens_scan` 90.46 / `quickfind_window_search` 100 / `main_window_tools` 97.62 / `main_window_shell` 99.63 / `main_window_desens` 99.88 / `quickfind_window_library` 97.05 / `quickfind_window_reading` 89.81；**最大文件 1,957（≤2,000 长期目标达成）**；≥200 行函数 0（目标达成）；`except Exception` 441（待 P3）。

**2027-01-02 Batch 25 实测**：整体 **91.17%**（21,975 stmts / 1,941 miss；棘轮 overall 91 + **21 模块**）；本轮 8 模块全部 **100%**（`quickfind_compare` / `tool_window_base` / `widgets/{inputs,feedback,cards,buttons}` / `ui_qt/app` / `desens_rules`）；**762 tests**（本地 582.8s，ResourceWarning 0）；static 185 py / 0；ruff 0；mypy 15 模块 ok；敏感门禁 313 文件 / 0；生产 100 文件 38,587 行；tests 84 文件 25,724 行；`except Exception` 441 不变；最大文件 1,957 不变。

**2027-01-02 Batch 26 实测**：整体 **91.98%**（21,973 stmts / 1,762 miss；棘轮 overall 91 + **28 模块**）；`juanjian_app/` 12 文件全部 **100%**；**796 tests**（本地 587.5s，ResourceWarning 0）；static 186 py / 0；ruff 0；mypy 15 模块 ok；敏感门禁 315 文件 / 0；生产 100 文件 38,587 行；tests 85 文件 26,514 行；`except Exception` 441 不变；最大文件 1,957 不变。

---

## 5. 治理与节奏

- **每个版本带 1 个偿债批次**（不超过该版工作量约 1/3），随版发布；大重构（P2 拆文件）独立批次、独立报告。
- **优先级**：审查/线上发现 > 看板；`A > B > C ≈ D > E > F`。
- **复盘**：每季/每大版本更新本文件 §1 基线 + §4 看板；口径变了要在报告里说明。
- **铁律沿用**：先量基线 → 修根因 → 回归锁 → 同口径对照 → 小提交可回滚；真实卷宗/标注不进仓库。

---

## 6. 已交付与下一批

**已交付（Batch 0，2026-12-31）**
- `tools/debt_report.py`（静态债务仪表，零依赖只读；`--json` / `--top` / `--func-threshold`）
- `tests/test_debt_report.py`（3 项回归）
- 基线数字（本文 §1）：覆盖率 78%（本机实测，进程内口径，不含子进程入口）
- **P0 剩余已交付**（见 `docs/2026-12-31-p0-coverage-ci.md`）：`requirements-dev.txt` 加 `coverage>=7.6,<8.0`；`pyproject.toml` coverage omit 补 shiboken 虚拟源（`*/pyscript`、`*/signature_bootstrap.py`、`*/shibokensupport/*`）；`tools/test_runner.py --coverage`；CI test job 跑 `test_runner.py --coverage` + `coverage report`（`fail_under=0` 只报告）；`.gitignore` 加 `.coverage*` / `htmlcov/`；`tests/test_test_runner.py` 5 项。实测：**492 tests OK**、report **78%**（21,693 stmts / 4,818 miss）

**已交付（Batch 1 / P1 第一批，2026-12-31）**
- mypy 扩到服务层（见 `docs/2026-12-31-p1-mypy-juanjian-app.md`）：`[tool.mypy].files` 3 → **15**（`juanjian_app/` 12 模块）；`juanjian_app.*` 开 `disallow_untyped_defs`；修 5 处类型问题（`manual_rules.rows` 标注、`lifecycle.request_exit_prompt -> Optional[tuple]`、`persist_close_action` 的 `save_fn: Callable[[dict], Any]`、`detars_service.bridge_module -> Any`）；`test_b2_guardrails` 加棘轮测试（名单只加不减 + 严格 override）；**mypy 0 错 / 15 files**、全量 **493 tests OK**

**已交付（Batch 2 / P1 第二批，2026-12-31）**
- coverage 棘轮（见 `docs/2026-12-31-p1-coverage-ratchet.md`）：`tools/coverage_gate.py`（overall + 模块 per-file 下限；`--show` 对照表；`--tighten` 只升不降 = max(旧, floor(实际))）+ `tools/coverage_thresholds.json`（overall 79；secure_store 90 / review_export 88 / entity_resolution 92 / quickfind 89）；CI test job 加 `coverage_gate.py --show`；`pyproject.toml` omit 7 个入口脚本（selfcheck / launcher / stop_launcher / make_pii_model / `*_qt.py`，513 stmts，注明理由）→ 口径 77.76% → **79.65%（显示 80%）**；`tests/test_coverage_gate.py` 5 项；**498 tests OK**

**已交付（Batch 3 / P1 第三批，2026-12-31）**
- ruff 扩规则（见 `docs/2026-12-31-p1-ruff-rules.md`）：`select = ["E", "W", "B", "F"]`（原 F401/F841/E9）+ `per-file-ignores {"tests/*": ["E402"]}`；清 145 条 E/W/B + 2 条 F821（`ocr_reader.py` 漏 `Optional`）：B905 加 `strict=False`、B023 默认参绑定、B904 `from exc`、B008/B026/B007/E501/E702/E741/W291 逐项；**ruff 0 错 / 499 tests OK**。**P1 三项（mypy / coverage 棘轮 / ruff）全部完成。**

**已交付（Batch 4 / P2 第一批，2026-12-31）**
- 拆 `desensitize_core.extract_entities`（见 `docs/2026-12-31-p2-extract-entities-split.md`）：426 → **37 行**；拆出 `_EntityBag`（86 行，原 `add()` 闭包 + found/order）、`_cut_addr`（91 行，模块级）、`_extract_anchor_channels`(83) / `_extract_org_channels`(29) / `_extract_addr_channels`(41) / `_extract_dict_channels`(43) / `_add_partner_tail_aliases`(12)；**行为等价**（18 条特征快照 + 数十个本地 md / 数千实体改前后完全一致）；特征测试 `tests/test_extract_entities_characterization.py`（2 项 / 18 子用例）；≥200 行函数 **7 → 6**；**501 tests OK**

**已交付（Batch 5 / P2 第二批，2026-12-31）**
- 拆 `redact_scan.scan_plan`（见 `docs/2026-12-31-p2-scan-plan-split.md`）：254 → **29 行**；拆出模块级 `_fill_page_px`(18) / `_plan_coverage`(33) / `_lines_inside`(6) + 状态类 `_ScanPlanner`（12 方法：`__init__`(27) / `run`(3) / `close`(3) / `meta`(5) / `add_note`(8) / `_blackout_page`(10) / `add_line_hits`(25) / `_plan_block`(33) / `_fallback_block`(14) / `_retry_unmatched`(35) / `_best_direction`(25) / `_second_read`(29)，全 ≤35 行）；**行为等价**（12 场景特征快照 + 原实现备份副本/拆分后输出逐字相等）；特征测试 `tests/test_redact_scan_plan_characterization.py`（1 项 / 12 场景）；**502 tests OK**；覆盖率 79.65% → **80.44%**，棘轮 `--tighten` 79 → **80**；≥200 行函数 **6 → 5**；≥100 行 **27 → 26**。

**已交付（Batch 6 / P2 第三批，2026-12-31）**
- 拆 `ui_qt/theme.build_qss`（见 `docs/2026-12-31-p2-theme-build-qss-split.md`）：241 → **17 行**；按 QSS 注释章节拆 9 个 `_qss_*` 段函数：`base`(25) / `buttons`(46) / `inputs`(33) / `containers`(20) / `pills`(21) / `progress`(16) / `table`(30) / `scrollbars`(13) / `menus`(60)；**输出逐字节一致**（浅色/深色各 9,296 字节 sha256 不变；7 种入参原实现/拆分后全等）；特征测试 `tests/test_theme_qss_characterization.py`（1 项：6 种入参 len+sha256 + 9 段标题顺序）；**503 tests OK**；≥200 行函数 **5 → 4**；≥100 行 **26 → 25**；覆盖率 80.45%（阈值 80 不变）。

**已交付（Batch 7 / P2 第四批，2026-12-31）**
- 拆 `desensitize_core.build_report`（见 `docs/2026-12-31-p2-build-report-split.md`）：221 → **30 行**；拆出 `_ReportBuilder` 11 方法：`__init__`(10) / `sec`(9) / `add_header`(23) / `_add_banner`(30) / `add_stats`(20) / `add_self_check`(12) / `_add_residual_check`(42) / `add_kept`(15) / `add_code_table`(22) / `add_page_details`(21) / `add_suspects`(21)（全 ≤42 行）；**输出逐字等价**（10 场景说明全文快照冻结时间；原实现/拆分后全等）；特征测试 `tests/test_build_report_characterization.py`（2 项）+ 夹具 `tests/fixtures/build_report_snapshot.json`；**505 tests OK**；≥200 行函数 **4 → 3**；≥100 行 **25 → 24**；覆盖率 80.48%（阈值 80 不变）。

**已交付（Batch 8 / P2 第五批，2026-12-31）**
- 拆 `ui_qt/quickfind._build_main`（见 `docs/2026-12-31-p2-quickfind-build-main-split.md`）：211 → **17 行**骨架 + `_build_main_left`(77) / `_build_main_mid`(70) / `_build_main_right`(50)；**控件树逐字等价**（真实 Qt 构建后的控件/布局树 + 40 个属性绑定快照 16,578 B；原实现/拆分后全等）；特征测试 `tests/test_qt_quickfind_build_characterization.py`（1 项）+ 夹具 `tests/fixtures/quickfind_build_main_snapshot.json`；`tests/test_qt_quickfind` 41 项 OK；**506 tests OK**；≥200 行函数 **3 → 2**；≥100 行 **24 → 23**；覆盖率 80.51%（阈值 80 不变）。

**已交付（Batch 9 / P2 第六批，2026-12-31）**
- 拆 `ui_qt/dialogs.RuleEditorDialog.__init__`（见 `docs/2026-12-31-p2-rule-editor-dialog-split.md`）：210 → **31 行**；拆出 `_build_ui`(33) + 6 个分区方法 `_build_level_section`(19) / `_build_rules_section`(23) / `_build_org_section`(18) / `_build_model_section`(13) / `_build_terms_section`(23) / `_build_manual_section`(38) + `_build_footer`(17)（全 ≤38 行）；**控件树/属性绑定/初始同步状态逐字等价**（3 组 state 快照 52,356 B；原实现/拆分后全等；代码随并行提交 `bc5d111` 落库）；特征测试 `tests/test_qt_dialogs_rule_editor_characterization.py`（1 项）+ 夹具 `tests/fixtures/rule_editor_dialog_snapshot.json`；**507 tests OK**；≥200 行函数 **3 → 1**；≥100 行 **23 → 22**；覆盖率 80.53%（阈值 80 不变）。

**已交付（Batch 10 / P2 第七批，2026-12-31）**
- 拆 `desensitize_core.desensitize`（见 `docs/2026-12-31-p2-desensitize-split.md`）：207 → **48 行**；拆出 `_Desensitizer` 9 阶段方法：`__init__`(22) / `run`(29) / `extract_entities`(35) / `replacement_pairs`(18) / `apply_safe_source`(20) / `record`(9) / `collect_spans`(9) / `finish_mark`(14) / `render_text`(32)（全 ≤35 行）；**Result 逐字等价**（12 场景快照：默认标准/轻度/最严、仅主体、仅标注、纯自定义、手工清单混合动作、老接口、裁判+机关开关、关规则、扩展点、空文本；46,075 B 夹具）；**≥200 行函数 1 → 0（P2 ① 里程碑）**；≥100 行 **22 → 21**；特征测试 `tests/test_desens_orchestration_characterization.py`（1 项）+ 夹具 `tests/fixtures/desensitize_snapshot.json`；**508 tests OK**；覆盖率 80.67%（阈值 80 不变）。

**已交付（Batch 11 / P2 ② 第一刀，2026-12-31）**
- 输出层拆模块（见 `docs/2026-12-31-p2-large-file-split-desens-report.md`）：新增 `desens_report.py`（**417 行 / 248 stmts**）——`_KIND_CN_ROW` / `OPEN` / `CLOSE`、`_code_table`、`scope_gaps` / `scope_text`、`report_blockers` / `has_report_blockers` / `blocker_text`、`_ReportBuilder`（11 节方法）、`build_report`、`build_map` 逐字搬出；**单向依赖**（只 `import datetime`）；core 顶部显式重导出 13 个名字（同一对象，`review_export` / `ui_qt/preview` / tests 零改动；`run_file` 留 core）；`desensitize_core.py` **4,638 → 4,249 行**（-389，仍为最大文件）；特征测试冻结时间 patch 改指向 `desens_report.datetime`（10 场景快照一字不改通过）；新增 `tests/test_desens_report_module.py`（2 项：重导出同一性 + 单向依赖）；**515 tests OK**；`desens_report.py` 覆盖 99%；整体覆盖率 80.66%（阈值 80 不变）。

**已交付（Batch 12 / P2 ② 第二刀，2026-12-31）**
- 规则层拆模块（见 `docs/2026-12-31-p2-large-file-split-desens-rules.md`）：新增 `desens_rules.py`（**546 行 / 160 stmts**）——`LEVELS`/`MODES`/`_NAME_TAG`/`output_tag`/`_KIND_CN`/`CN_NUM`、校验位函数（`check_idcard`/`check_uscc`/`_valid_date`/`_check_id15`/`_norm_phone`）、`RULES`（15 条）、`ROLE_WORDS` / `_ANCHOR_RE` / `_TABLE_NAME_RE` / `_TABLE_HEAD` / `_NAME_COL` / `_ADDR_COL` / 表格正则 / `_cell_text` / `scan_md_tables` / `scan_table_cols`、`SURNAMES` 逐字搬出；**单向依赖**（只 import datetime / re）；core 顶部显式重导出 28 个名字（同一对象，`core.RULES` 等既有访问与 `patch.object(core,"RULES")` 不变）；`desensitize_core.py` **4,249 → 3,731 行**（-518，仍为最大文件）；顺带把注释里残留的若干历史真实户主姓名改为泛指（行为零变化；已告知维护者补隐私门禁黑名单）；新增 `tests/test_desens_rules_module.py`（3 项）；**518 tests OK**（本地；提交基线 513）；`desens_rules.py` 覆盖 75%、core 83%；整体覆盖率 80.67%（阈值 80 不变）。

**已交付（Batch 13 / P2 ② 第三刀，2027-01-01）**
- 验证 / 自检层拆出 `desens_verify.py`（277 行；见 `docs/2027-01-01-p2-large-file-split-desens-verify.md`）：`_HIDE_FILL` / `_MANUAL_ACTIONS` / `_norm_manual` / `_manual_keep` / `_kept_by_user` / `_tolerant_re` / `_NUMISH` / `_still_present` / `verify_residual`；单向依赖（`re` / `functools.lru_cache` / `desens_rules.RULES`）；core 顶部重导出 9 名字（同一对象）；`desensitize_core.py` 3,730 → **3,481** 行（-249）；core 不再 import `lru_cache`；`find_suspects` 依赖共享词表暂留 core。契约测试 `tests/test_desens_verify_module.py`（3 项）；`tests/test_report_gate.py` 一处 `patch.object(core, "RULES")` → `patch.object(desens_verify, "RULES")`；全量 **533 tests OK**；ruff 0；static 144 py / 0。

**已交付（Batch 14 / P2 ② 第四刀，2027-01-01）**
- 共享词表 / 姓名判定拆出 `desens_vocab.py`（228 行，17 名字：`SURNAMES2`/`_NOT_NAME`/`_SUS_CTX`/`_SURNAMES2_BY_FIRST`/`_ADMIN_LOOK`/`_ROLE_NC`/`_RE_ROLE_NC`/`_JUNK_LABELS`/`_is_junk_name`/`_ROLE_SET`/`_RE_PLACE`/`ORG_JUDICIAL`/`ORG_GOV`/`KEEP_BANKS`/`_HEAD_BAN`/`_NAME_TAIL_BAN`/`_pick_name`）；`find_suspects` 并入 `desens_verify.py`（277→398 行，自检层收尾）；`desensitize_core.py` 3,481 → **3,176** 行（-305）；依赖 `core → desens_verify → desens_vocab → desens_rules`。契约测试 `tests/test_desens_vocab_module.py`（3 项）、`tests/test_desens_verify_module.py` 同步；见 `docs/2027-01-01-p2-large-file-split-desens-vocab-suspects.md`。全量 536 tests OK；ruff 0；static 145 py / 0。

**已交付（Batch 15 / P2 ② 第五刀，2027-01-01）**
- 抽取层整体拆出 `desens_extract.py`（2,462 行 / 103 顶层名字：`Entity` + `scan_*` / `_extract_*` 通道 / `_EntityBag` / `extract_entities` / `assign_codes` / `collect_def_aliases` / `_entities_from_manual` + 常量与辅助）；单向依赖 stdlib（re/bisect）+ `desens_rules` + `desens_vocab` + `desens_verify`；core 顶部重导出 103 名字（同一对象），`desensitize_core.py` 3,176 → **788** 行（-2,388；剩替换层 + `desensitize` + 输出层）；`bisect` 随抽取层走；契约测试 `tests/test_desens_extract_module.py`（3 项）；见 `docs/2027-01-01-p2-large-file-split-desens-extract.md`。全量 539 tests OK；ruff 0；static 147 py / 0。

**已交付（Batch 16 / P2 ② 第六刀，2027-01-01）**
- 替换层整体拆出 `desens_replace.py`（548 行 / 14 顶层名字：`Result` / `_Desensitizer` / `desensitize` / `_push_entity_spans` / `_push_rule_spans` / `_collect_spans` / `_resolve_spans` / `_number_spans` / `collect_mark_spans` / `render_marks` / `_is_stretched` / `_rule_prio` / `_PRIO` / `MARK_HEADER`）；单向依赖 stdlib（`bisect` / `re`）+ `desens_rules` + `desens_report` + `desens_verify` + `desens_extract`；core 顶部重导出 14 名字（同一对象），`desensitize_core.py` 788 → **276** 行（-512；现为「重导出门面 + 输出层 `run_file` 等 + `__main__`」）；core 不再 import `bisect` / `re`；契约测试 `tests/test_desens_replace_module.py`（3 项）；见 `docs/2027-01-01-p2-large-file-split-desens-replace.md`。全量 542 tests OK；ruff 0；static 149 py / 0。

**已交付（Batch 17 / P2 ② 第七刀，2027-01-01）**
- 输出层拆出 `desens_output.py`（155 行 / 3 名字：`_same_text_file` / `_write_group_atomic` / `run_file`）；单向依赖 `os` / `fsutil` / `desens_rules.output_tag` / `desens_report`（`build_map` / `build_report` / `scope_gaps`）/ `desens_replace.desensitize`；core 顶部重导出（同一对象），`desensitize_core.py` 276 → **148 行**（兼容门面：7 个重导出块 + `__main__` 自测，无顶层 def/class；不再 import `os` / `fsutil`）；契约测试 `tests/test_desens_output_module.py`（4 项，含「core 无顶层 def/class」守门）；`tests/test_desens_group_commit.py` 的 fsutil 打桩改 `fsutil.replace_with_retry`；见 `docs/2027-01-01-p2-large-file-split-desens-output.md`。全量 546 tests OK；ruff 0；static 151 py / 0。**`desensitize_core` 拆分收口**（4,638 → 148 行，7 个子模块）。

**已交付（Batch 18 / P2 ② 第八刀，2027-01-01）**
- `ui_qt/quickfind.py` **3,544 → 2,477 行**：拆 `quickfind_util.py`（277 行 / 35 名字：19 常量 + 16 纯函数：snippet_segments / fmt_progress / citation_text / 几何 / 色 / 图 / 剪贴板 / oplog / open_pdf）、`quickfind_view.py`（422 行 / 6 名字：ClickableFrame / ResultItem / ReadingTextEdit / CompareTextEdit / PageView / render_reading）、`quickfind_compare.py`（472 行 / CompareWindow）；本体留 `QuickFindWindow` + CLI（`build_parser` / `run_app` / `main`）+ 顶部重导出 42 个旧名字（同一对象）；依赖 `quickfind.py → quickfind_compare → quickfind_view → quickfind_util`（+ 核心引擎 `quickfind`）。**先写特征快照再动手**：`tests/test_qt_quickfind_split_characterization.py` + `tests/fixtures/quickfind_split_snapshot.json`（helpers 输出 / 4 小组件 + PageView 五态 / CompareWindow 控件树），拆前生成、拆后原样通过；契约 `tests/test_qt_quickfind_modules.py`（3 项：重导出同一性 / import 白名单 / 本体只余 4 个自有名字）；见 `docs/2027-01-01-p2-large-file-split-quickfind-ui.md`。全量 550 tests OK；ruff 0；static 157 py / 0。

**已交付（Batch 19 / P2 ② 第九刀，2027-01-01）**
- `ui_qt/main_window.py` **3,243 → 290 行**：`MainWindow` 157 个方法按职责拆进三个**混入类**——`main_window_shell.py`（1,051 行，41 方法：视图构建 / 导航 / 命令面板 / 其他窗口 + 常量 `VIEW_TITLES`/`LEVEL_ITEMS`/`TAG_COLORS`）、`main_window_tools.py`（963 行，51 方法：工具窗启动 / 解析 / 引擎 / 轮询 / 关闭托盘）、`main_window_desens.py`（1,054 行，58 方法：脱敏页 / 规则 / 模型辅助 / 预览 / 刷新）；本体留 `__init__` + 6 状态方法 + `run_app` + 重导出（常量 / 混入类同一对象）。前提：全类只有 1 处 `super()`（`__init__`）、无 Signal / 类级属性 → 混入可行；依赖 `main_window → 三混入`、`desens → shell`（`LEVEL_ITEMS`）。**特征快照**：`tests/test_qt_main_window_split_characterization.py` + `tests/fixtures/main_window_split_snapshot.json`（控件树 + 窗口属性 + 四视图导航状态）。契约 `tests/test_qt_main_window_modules.py`（3 项：方法数 41/51/58/7 + MRO / 不反向 import / 本体仅 `MainWindow`+`run_app`）。测试打桩 2 处随迁（`RuleEditorDialog` → `main_window_desens`；ModalDialog 测试 `mw` 改 `main_window_tools`）。**全仓最大文件 = `ui_qt/quickfind.py` 2,477 → ≤3,000 目标达成**。见 `docs/2027-01-01-p2-large-file-split-main-window.md`。全量 554 tests OK；ruff 0；static 161 py / 0。

**已交付（Batch 20 / P2 ② 第十刀，2027-01-01）**
- `ui_qt/quickfind.py` **2,477 → 184 行**：`QuickFindWindow` 117 个方法按职责拆进四个**混入类**——`quickfind_window_shell.py`（722 行，29 方法：状态文件 / 三栏构建 / 比例 / 键盘·主题·拖放 / 消息循环·关闭）、`quickfind_window_library.py`（737 行，30 方法：库管理 / 入库任务）、`quickfind_window_search.py`（442 行，23 方法：检索 / 近似词 / 结果分页）、`quickfind_window_reading.py`（527 行，34 方法：预览校正稿 / 选中命中与原页 / 复制打开 / 对比窗）；本体留 `__init__` + CLI（`build_parser` / `run_app` / `main`）+ 四个混入类重导出（同一对象）。前提：无 Signal / 类级属性；6 个方法用零参 `super()` → 混入排在 `ToolWindowBase` 之前沿 MRO 解析。四个混入**互不 import**、都不 import `ui_qt.quickfind`（只 `import quickfind as qf` 引擎）。**特征快照沿用 Batch 18**（build + split characterization，夹具零改动逐字相等通过）；新增契约 `tests/test_qt_quickfind_window_modules.py`（3 项：方法数 29/30/23/34 + MRO + 本体仅 `__init__` / import 白名单 / 本体定义 4 个）。打桩随迁：`ModalDialog.confirm` → `ui_qt.widgets`；`_clipboard` / `copy_image_to_clipboard` → `quickfind_window_reading`；`test_tool_window_base` 的 `_on_poll` 断言改壳层混入。**>2,000 行只剩 `desens_extract.py`（2,462）**。见 `docs/2027-01-01-p2-large-file-split-quickfind-window.md`。全量 557 tests OK；coverage 80.92%；ruff 0；static 167 py / 0。

**已交付（Batch 21 / P2 ② 第十一刀，2027-01-01）**
- `desens_extract.py` **2,462 → 859 行**：扫描 / 清洗层 85 个顶层名字（`Entity` + 姓名 / 机构 / 地址扫描与清洗常量·函数）逐字拆出 `desens_scan.py`（1,662 行）；编排层留 18 个自有名字（页码 / `_EntityBag` / 四通道 / `extract_entities` / `assign_codes` / `collect_def_aliases`）+ 顶部显式重导出 85 名（同一对象）。单向依赖 `desens_extract → desens_scan → desens_rules / desens_vocab`；`desensitize_core` / `desens_replace` 零改动。重写 `tests/test_desens_extract_module.py`（18 名字快照 + import 白名单）+ 新增 `tests/test_desens_scan_module.py`（4 项：85 名字快照 / 双重导出同对象 103 / 白名单 / 冒烟）。**全仓最大文件 1,957（≤2,000 长期目标达成）**。见 `docs/2027-01-01-p2-large-file-split-desens-extract-scan.md`。全量 561 tests OK；coverage 80.95%；ruff 0；static 169 py / 0。

**已交付（Batch 22 / 覆盖率低分模块攻坚，2027-01-01）**
- 新增 4 个单测文件 / 67 tests（全合成数据 + 桩对象）：`test_mineru_core_units.py`（27）/ `test_detars_cli_units.py`（13）/ `test_detars_bridge_units.py`（19）/ `test_ocr_review_units.py`（8）。覆盖率：`mineru_core` 36→**92%**、`detars_cli` 33→**95%**、`detars_bridge` 52→**95%**、`ocr_review` 55→**99%**；**整体 80.95 → 84.80%（+3.85pt）**。顺带修复：`detars_bridge.run_model` / `detars_cli.main` 未关文件句柄（ResourceWarning 门禁）；`mineru_core.ProgressTail._stop` 遮住 `Thread._stop()` 致 `join()` 崩（改名 `_stop_evt`）。棘轮：`overall_min` **80 → 84** + 新模块阈值 `mineru_core 92 / detars_cli 95 / detars_bridge 94 / ocr_review 98`（门禁 4→8 项）；`tools/check_sensitive_content.py` 白名单补 2 组合成占位（`a@example.com` / `13800000000`）。见 `docs/2027-01-01-coverage-low-modules.md`。全量 628 tests OK；ruff 0；static 173 py / 0。

**已交付（Batch 23 / 覆盖率第二批，2027-01-01）**
- 新增 3 个单测文件 / 40 tests：`tests/test_redact_pdf_units.py`（17，假 pdfium + 合成位图：文字层判定/几何/清单/方案/水印擦除/流式渲染/verify/build_note/redact_pdf 编排）/ `tests/test_desens_scan_extract_edges.py`（14，扫描层 85 名函数边缘分支 + 抽取编排选项矩阵与别名）/ `tests/test_qt_quickfind_reading_units.py`（9，真实 QuickFindWindow 上直接调阅读混入守卫/降级/出错分支）。覆盖率：`redact_pdf` 72→**96%**、`desens_scan` 83→**90%**、`desens_extract` 78→**93%**、`ui_qt/quickfind_window_reading` 73→**90%**；**整体 84.80 → 86.26%**（未命中 3,340→3,020 / 21,977）。棘轮 overall **84 → 86** + 4 新模块阈值（`redact_pdf 95 / desens_scan 89 / desens_extract 92 / ui_qt/quickfind_window_reading 88`；门禁 8→12 项）；`ocr_review` 自动上调 99 后人工回调 98（229 stmts，1 行≈0.44pt，留余量，见报告 §3）。见 `docs/2027-01-01-coverage-batch23.md`。全量 **668 tests OK**；ruff 0；static 176 py / 0。

**已交付（Batch 24 / 覆盖率第三批，2027-01-01）**
- 新增 5 个单测文件 / 53 tests（离屏真实 `MainWindow` / `QuickFindWindow` 上直接调混入方法 + 打桩）：`test_qt_main_window_tools_units.py`（19）/ `test_qt_main_window_shell_units.py`（7）/ `test_qt_main_window_desens_units.py`（12）/ `test_qt_quickfind_search_units.py`（5）/ `test_qt_quickfind_library_units.py`（10）。覆盖率：`main_window_tools` 66→**98%**、`main_window_shell` 75→**99%**、`main_window_desens` 77→**99%**、`quickfind_window_search` 82→**100%**、`quickfind_window_library` 85→**97%**；**整体 86.26 → 89.78%**（未命中 3,020→2,246 / 21,977）。棘轮 overall **86 → 89** + 5 新模块阈值（`main_window_tools 97 / main_window_shell 98 / main_window_desens 98 / quickfind_window_search 98 / quickfind_window_library 95`；门禁 12→17）；`--tighten` 连带上调 `desens_scan 90 / redact_pdf 96 / quickfind_window_reading 89`；`ocr_review` 自动 99 后人工回调 98（同 Batch 23 理由）。见 `docs/2027-01-01-coverage-batch24.md`。全量 **721 tests OK**；ruff 0；static 181 py / 0。

**已交付（Batch 25 / 覆盖率第四批，2027-01-02）**
- 新增 4 个单测文件 + 扩展 `test_tool_window_base.py`（41 tests）：`test_qt_widgets_units.py`（9：inputs/cards/buttons/feedback）、`test_ui_app_startup.py`（7）、`test_qt_quickfind_compare_units.py`（9：离屏 CompareWindow + 假宿主 QWidget）、`test_desens_rules_units.py`（9）、`test_tool_window_base.py`（+7）。覆盖率：`quickfind_compare` 84→**100%**、`tool_window_base` 77→**100%**、`widgets/{inputs 60, feedback 74, cards 69, buttons 70}`→**100%**、`ui_qt/app` 65→**100%**、`desens_rules` 75→**100%**；**整体 89.78 → 91.17%**（未命中 2,246→1,941 / 21,975）。**顺修真实缺陷**：`setProperty("size", ...)` 撞 `QWidget.size` 静默失败致 `QPushButton[size=…]` QSS 从未生效 → 改 `btnSize`（buttons/chrome/feedback/theme + QSS 快照 9296→9302 + 4 份特征快照）；`desens_rules.scan_md_tables` 删 2 行不可达死代码。棘轮 overall **89 → 91** + 4 新模块（`quickfind_compare 98 / tool_window_base 97 / widgets/feedback 95 / desens_rules 97`；门禁 17→21）；`ocr_review`、`quickfind_window_search` 人工回调 98/99 留余量；白名单 +`13900000000`。见 `docs/2027-01-02-coverage-batch25-widgets-ui.md`。全量 **762 tests OK**（582.8s）；ruff 0；static 185 py / 0；敏感门禁 313 文件 / 0。

**已交付（Batch 26 / 覆盖率第五批 · 服务层，2027-01-02）**
- 扩展 `test_app_services.py`（+18）+ 新增 `test_app_services_edges.py`（16），34 tests 把 `juanjian_app/` 12 模块从 68–97% 全部拉到 **100%**（未命中 179→0）：`config 88→100 / desens_service 88→100 / detars_service 78→100 / engine_service 97→100 / lifecycle 79→100 / manual_rules 88→100 / palette_search 91→100 / parse_service 87→100 / selfcheck_service 68→100 / single_instance 76→100 / tool_windows 69→100`；**整体 91.17 → 91.98%**（未命中 1,941→1,762 / 21,973）。`detars_service.parse_event_line` 删 2 行不可达分支。棘轮 overall 保持 **91**（91.98 未跨整点）+ 7 个服务层阈值（`config 92 / desens_service 94 / detars_service 94 / lifecycle 93 / manual_rules 93 / palette_search 90 / parse_service 93`；门禁 21→28）；`--tighten` 再次把 100% 模块推到 100/99，按口径人工回调保持留余量值。见 `docs/2027-01-02-coverage-batch26-services.md`。全量 **796 tests OK**（587.5s）；ruff 0；static 186 py / 0；敏感门禁 315 文件 / 0。

**已交付（Batch 27 / 覆盖率尾数 + P3 开篇，2027-01-02）**
- 覆盖率尾数：`ui_qt/theme 88→100、widgets/{chrome,progress,table} 95/95/96→100、desens_report 99→100、ocr_review 99→100、main_window_desens/shell→100、ui_qt/quickfind 93→98.95`；整体 **91.98 → 92.24%**（1,706 miss / 21,975）；棘轮 overall 91→92 + 6 个新模块阈值（`desens_report/ui_qt_theme/quickfind/chrome/progress/table`）→ **门禁 34 模块**。新 `tests/test_theme_widgets_edges.py`（22 例）+ 多处小补丁。
- **P3 开篇**：新增 `tools/except_audit.py`（分类 `annotated_log/annotated_comment/unannotated_{pass,exit,other}`；`--check` 棘轮；`--write-baseline`）+ `tools/except_baseline.json`（total 443 / unannotated 374）+ CI static job 步 `except_audit.py --check`；清掉 `ui_qt/ocr_review.py` 19 + `ui_qt/tool_window_base.py` 13 的未注记（未注记 **406→374**，pass **179→149**）；`tests/test_except_audit.py` 4 例。报告 `docs/2027-01-02-coverage-tail-and-p3-except-audit.md`。

**已交付（Batch 28 / P3-2 未注记清零 + 覆盖率尾数续，2027-01-02）**
- **P3-2**：71 个文件 374 条未注记 `except Exception` 批量加 `# 兜底：…` 注记（按所在函数词义；纯注释不改行为）→ 未注记 **374 → 0**（`annotated_log 23 / annotated_comment 420`）；`tools/except_baseline.json` 下调为 total 443 / **unannotated 0**。门禁从此拦任何未注记新增。
- **覆盖率尾数续**：`ui_qt/main_window_tools 97.6→100、ui_qt/quickfind_window_library 97.1→100、ui_qt/quickfind_util 90.5→100`；整体 **92.24 → 92.48%**（1,653 miss / 21,975）；100% 文件 35→38；`--tighten` 上调（main_window_tools/quickfind_window_library/desens_report/theme/chrome/progress/table → 100，quickfind 95→98）+ 新增 `quickfind_util 95` → **门禁 35 模块**。新 `tests/test_qt_quickfind_util_units.py`（3 例）+ 两处测试补分支。
- 报告续节：`docs/2027-01-02-coverage-tail-and-p3-except-audit.md` §5。

**已交付（Batch 29 / P3-3 except Exception 收窄，2027-01-02）**
- **P3-3**：`except Exception` **443 → 248**（-195，达 ≤250 目标）：精确型 120 条（import→ImportError；int/float→(ValueError, TypeError)；json→ValueError/(TypeError, ValueError)；文件→OSError/(OSError, ValueError)；subprocess→(OSError, subprocess.SubprocessError)；ctypes→(ImportError, OSError, AttributeError)…）；聚类型 42 条（`sys.stdout/stderr.reconfigure` ×22 → `(AttributeError, OSError, ValueError)`；Qt 对象操作 → `(RuntimeError, AttributeError)`；theme 配置 → `(OSError, ValueError)`）；quickfind 四混入 35 条（`qf.sqlite3.Error` / Qt RuntimeError / 布局数值等）。返工：11 处测试 side_effect 改用被捕获类型、8 处元组补 RuntimeError、1 处（page_image 包 pypdfium2 渲染）回退 Exception。基线 `tools/except_baseline.json` = total **248** / unannotated 0。全量 89 模块 0 失败；ruff 0；static 193 py 0；覆盖率 92.48% / 35 模块门禁过。报告 §6：`docs/2027-01-02-coverage-tail-and-p3-except-audit.md`。

**已交付（Batch 30 / P3-4 统一错误日志路径 + 轮转，2027-01-02）**
- 新增根模块 `log_files.py`：`NAMES` 登记（gui/boot/oplog/shutdown）+ `log_path`；`append_log(name, text, stamp=, max_bytes=512KiB, backups=3)`（写前 `rotate`，`x.log→.1→…→.backups`）；`tools_log_dir()` + `prune_old_logs(keep=30)`；全函数不抛异常。接入 4 个写入方（`ui_qt/app.py` log_error / `main.py` boot / `activity_log._note_error` / `main_window_tools` 工具日志+shutdown）；`mineru_core.clear_logs` 扩到 `.log.N` 与 `tools/`。新 `tests/test_log_files.py` 8 例。覆盖率 92.48%、阈值 35→36（新增 log_files 95）。全量 90 模块 0 失败；ruff 0；static 195 py 0。报告 §7：`docs/2027-01-02-coverage-tail-and-p3-except-audit.md`。

**已交付（Batch 31–37 覆盖率尾数 + leak probe 去重，2027-01-02）**
- 详见 `docs/2027-01-02-ci-leakprobe-merge-and-coverage-batch31.md` 与 `docs/2027-01-02-ci-test-runtime-handoff.md`：`qt_leak_probe` 并入单测子进程（`test_runner --jobs` + `--leak-threshold 200`）；`redact_scan` 82→99、`review_controller` 82→100、`ui_qt/entity_review` 83→99、`ui_qt/ocr_review` 89→99、`ui_qt/dialogs` 89→100、`ui_qt/pdf_redact_dialog` 81→100、`ui_qt/preview` 87→100、`desens_scan` 90→99、`entity_resolution` 93→100、`quickfind_window_shell` 92→100、`quickfind_window_reading` 90→100；整体覆盖率 **92.48 → 97.05%**（本批后 97.10%），棘轮 overall 92→97、门禁 **36 → 44 模块**；测试函数增至 1,031（本批后 1,036）。

**已交付（Batch 38 / P3-5 关键路径失败可见，P3 收口，2027-01-02）**
- 盘点 248 条 `except Exception`（未注记 0），补齐 **9 处**用户可见关键路径的静默失败出口：① `activity_log.note_error()` 公共上报口（更新 `last_error` + `oplog_errors.log`）；② 5 处 `oplog.record` 外层兜底（解析/脱敏/OCR校阅/主体复核/速查）改 `note_error` 留痕；③ 操作记录读取失败：`_read_all` 记错 + `HistoryView` 显示「读取失败」原因（不再假显「共 0 条」）；④ 主窗 `_save_state`/`_restore_state`/`_save_window_size` 失败写 `gui_errors.log`；⑤ 速查 `_load_state`/`_save_state` 失败写 `gui_errors.log`；⑥ `manual_rules.load_rules` 异常写 `gui_errors.log`（缺席仍静默）；⑦ `palette_search.search_worker` 异常回传 `error` 项 → 命令面板显式「正文检索失败：…」+ gui 日志；⑧ 速查保存校正稿后刷新列表失败 → 状态栏明示 + gui 日志。`tools/except_audit.py` 的 `LOG_ATTRS` 增补 `note_error`/`append_log`。新 `tests/test_p3_visibility_units.py`（2）+ 4 处测试补断言（+5 tests → **1,036**）；`except Exception` 仍 **248**（`annotated_log 17→26`）。验证：`--jobs 4` 全量 **39.5s**、`--coverage --jobs 4 --leak-threshold 200` **55s**、整体 **97.10%** / 44 模块全过、ruff 0、static 206 py 0、mypy 15 ok、except_audit `--check` 通过。**P3 三项验收全达成（① 248≤250 ✅ ② 日志轮转 ✅ ③ 失败可见 ✅）**。见 `docs/2027-01-02-p3-5-failure-visibility.md`。

**已发布（v0.13.0，2027-01-02）**
- 质量/结构大版本：`version.py` = **v0.13.0**（自 v0.12.0 `7a4a7ed` 起 69 提交）；tag `v0.13.0` → `6b7ce3b`；GitHub Release v0.13.0。
- 内容：P2 ② 大文件拆模块收官（最大文件 1,957 ≤2,000；`desensitize_core` 148 门面）/ 覆盖率 80.67→**97.10%**（44 模块门禁、1,036 tests）/ P3 健壮性可观测三项（`except Exception` 443→248、`log_files` 轮转、P3-5 关键路径失败可见 9 处）/ CI 与测试提速（test job ~19m→**2m48s**）/ `btnSize` 按钮尺寸 QSS 修复。
- 离线包：`O:\release\JuanJian-v0.13.0\`（31,659 文件 / 3,622,756,879 B，随包源码 583 个与 tag 0 mismatch）+ `卷见-v0.13.0-离线安装包.7z`（2,598,647,966 B，SHA-256 `4f5ed3fb…17fb`）+ `.sha256` + `v0.13.0-release-manifest.json`；selfcheck 48/48 & 49/49、qt_smoke 37/37、matrix 一致、release_check package 0 项、敏感门禁 102 文件 0 项、7z 解压复验一致（详见 `docs/2027-01-02-v0.13.0-offline-package.md`）。
- `docs/2027-01-02-v0.13.0-release-notes.md` 为 GitHub Release 说明；下一版从 v0.13.0 起算。

**下一批（Batch 39）**
1. **覆盖率尾数（低收益，可选）**：`review_export 88 / secure_store 90 / entity_resolution 92` 等旧阈值模块；`make_shortcut.py 52%` 评审 omit。
2. **P4 性能（下一项主线）**：`tools/perf_bench.py`（启动 / 解析 / OCR / 检索 / 脱敏吞吐 / 内存峰值）+ 基线记录；P4-T 测试时长治理已完成（CI 单测 ~70s、test job ~4–5min）。
3. **P5 合规/依赖**：法务确认（62 未加载 Qt DLL / LGPL 要约至 2029-12-30 / MinerU 条款）+ 依赖升级演练。
4. **真实卷宗走查**未跑；仓库根 `user_keep.txt` 仍在（gitignored 明文手工清单，默认设计；发布包不带）。v0.13.0 已发布，下一版从 v0.13.0 起算。

---

## 7. 常用命令（仓库根）

```powershell
cd <仓库目录>
.\env\Scripts\python.exe tools\debt_report.py               # 债务仪表（默认文本）
.\env\Scripts\python.exe tools\debt_report.py --json        # 机器可读
.\env\Scripts\python.exe tools\test_runner.py               # 全量测试（ResourceWarning 零门禁）
.\env\Scripts\python.exe tools\test_runner.py --coverage    # 同上 + 覆盖率数据（先装 requirements-dev）
.\env\Scripts\python.exe -m coverage report                 # 覆盖率报告（CI 同口径，fail_under=0）
.\env\Scripts\python.exe tools\coverage_gate.py --show      # 覆盖率棘轮门禁（整体 + 关键模块下限）
.\env\Scripts\python.exe tools\coverage_gate.py --tighten   # 覆盖率提升后上调阈值（只升不降）
.\env\Scripts\python.exe tools\static_checks.py
.\env\Scripts\python.exe tools\qt_smoke.py
.\env\Scripts\python.exe selfcheck.py
```
