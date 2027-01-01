# P1 第二批：覆盖率棘轮（工程债偿债 Batch 3）

- 日期：2026-12-31
- 前置：`docs/2026-12-31-p0-coverage-ci.md`（coverage 进 CI 只报告）、`docs/2026-12-31-engineering-debt-roadmap.md` P1 ③④
- 一句话：把 CI 里的覆盖率从「只报告」升级为**只升不降的棘轮门禁**——整体下限 + 4 个安全关键模块 per-file 下限；同时把 7 个子进程入口脚本显式 omit（0% 假象），正式口径整体 **79.65%（显示 80%）**。

## 1. 基线（coverage json 实测，改动前）

- 总：21,693 stmts / 4,824 miss / **77.76%**（显示 78%）
- 安全关键模块：`secure_store.py` 90.45%、`review_export.py` 88.55%、`entity_resolution.py` 92.15%、`quickfind.py` 89.96%
- 低分模块（后续 P2/P3 关注）：`mineru_core` 36%、`detars_cli` 33%、`detars_bridge` 52%、`ocr_review` 55%、`redact_pdf` 72%、`ui_qt/main_window` 74%、`desensitize_core` 75%
- 入口脚本 0%（513 stmts 全 miss）：`selfcheck.py` 250、`make_pii_model.py` 130、`launcher.py` 66、`stop_launcher.py` 52、`ocr_review_qt.py` / `entity_review_qt.py` / `quickfind_qt.py` 各 5 —— 它们是**子进程/安装器入口**，进程内 coverage 统计不到（不是没测：`*_qt.py` 由 qt_smoke 子进程实跑、selfcheck 由安装器/自检步骤实跑）；不排除会以 0% 假象拉低整体 2pt。

## 2. 改动

| 文件 | 改法 | 为什么 |
|---|---|---|
| `tools/coverage_gate.py`（新） | 读当前 `.coverage`（`coverage json -o <tmp>`）→ 校验 `overall_min` + `modules` 每文件下限；`--show` 打实际 vs 阈值对照表（缺失模块记 FAIL）；`--tighten` 棘轮只升不降（新阈值 = `max(旧, floor(实际))`） | 门禁要能挡住覆盖率回退；棘轮只紧不松；缺失模块（改名/漏跑）也要判失败 |
| `tools/coverage_thresholds.json`（新） | `overall_min: 79`；`modules`: `secure_store.py` 90 / `review_export.py` 88 / `entity_resolution.py` 92 / `quickfind.py` 89 | 初始阈值 = floor(当前实际)，给环境差异留 <1pt 余量（CI 实测这几个模块与本地一致） |
| `pyproject.toml` omit | 加 7 个入口脚本（selfcheck / launcher / stop_launcher / make_pii_model / `*_qt.py`）；注释写明理由 | 子进程入口计入 0% 是口径假象；剔除后整体 77.76% → **79.65%** |
| `.github/workflows/ci.yml` test job | `coverage report` 之后加一步：`python tools/coverage_gate.py --show` | CI 从「只报告」变「只升不降」门禁 |
| `.gitignore` | 加 `coverage.json` | `coverage json` 默认输出文件 |
| `tests/test_coverage_gate.py`（新 5 项） | 阈值文件形状 / evaluate（通过、整体跌、模块跌、缺失模块、反斜杠路径）/ tighten 只升不降 + floor / save 保留 note / CI 接线 | 锁住门禁语义与棘轮行为 |
| 文档 | 本报告；路线图 P1 ③④ 标 ✅ + 下一批更新；AGENTS 索引 | |

## 3. 验证快照

| 项 | 结果 |
|---|---|
| 端到端（隔离 coverage 7.18.1）：`tools/test_runner.py --coverage` | **498 tests OK**，ResourceWarning 0 |
| 同上 `tools/coverage_gate.py --show` | **rc=0**：TOTAL 79.65% ≥ 79%；entity_resolution 92.15 ≥ 92；quickfind 89.96 ≥ 89；review_export 88.55 ≥ 88；secure_store 90.45 ≥ 90 |
| `coverage report`（新 omit 口径） | `TOTAL 21180 4311 80%`（精确 79.65%）；7 files skipped（完全覆盖） |
| `tools/static_checks.py` | 130 个 `.py` / 0 |
| `tests.test_coverage_gate` + `tests.test_test_runner` + `tests.test_b2_guardrails` | 21 OK |
| CI | push 后由 GitHub Actions 验证（首次带 `coverage_gate` 的 test job） |

## 4. 棘轮使用约定

- 每版（或每次覆盖率提升后）：`python tools/test_runner.py --coverage` → `python tools/coverage_gate.py --tighten` → 提交 `coverage_thresholds.json` 的变更。`--tighten` **只升不降**（新 = max(旧, floor(实际))）；降低阈值必须在报告里写明理由。
- 目标（路线图 §4）：每版整体 +2pt；3 个月 ≥82%（旧口径）；安全关键模块向 ≥95% 走。
- 入口脚本 513 stmts 是「统计不到」不是「已覆盖」：要真正降债需把 selfcheck / make_pii_model 拆成可导入函数再单测（P2 再议）。

## 5. 下一步

- P1 剩：ruff 扩规则（先统计 E/W/B 现有数量，再分批清）→ 然后 P2 第一个拆分：`desensitize_core.extract_entities`（426 行）。
