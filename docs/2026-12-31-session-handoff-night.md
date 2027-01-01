# 2026-12-31 晚间交接（v0.11.2/v0.11.3 发布 + 旧 Tk 退场 + 工程债 P0/P1 全清 + P2 首拆）

> 给新 session 接手。**先读本文，再读 `docs/2026-12-31-engineering-debt-roadmap.md`**（偿债框架 + 基线 + 看板）。
> 一句话现状：仓库 `<仓库目录>`，`master == origin == 409f22f`；`version.py` = **v0.11.3**（tag `v0.11.3` = `13da63a`）；**v0.11.3 之后已有 7 个提交未发版**（碑帖图标 + P0/P1×3/P2 全部）。

---

## 1. 本轮已交付（均 CI 绿；详细见 `docs/2026-12-31-session-retrospective.md`）

| 主题 | 提交 | 报告 |
|---|---|---|
| v0.11.2 发布（tag `2358806`；Release 已建；离线包 2,753,407,229 B / sha256 `4c5787e1…cfac15`；发布目录 `<发布目录>\JuanJian-v0.11.2`） | `2358806` | `docs/2026-12-31-v0.11.2-release-notes.md` |
| 旧 Tk 退役第二阶段（删旧 Tk 源码 10 + 纯 Tk 测试 11（180 用例）；selfcheck 48 / static 125） | `6c3a833` | `docs/2026-12-31-tk-retirement-phase2.md` |
| 下午交接（含 12:xx 追加） | `902becf`、`415f9d1` | `docs/2026-12-31-session-handoff-pm.md` |
| v0.11.3 发布（tag `13da63a`；离线包 2,753,434,027 B / sha256 `c7014ea9…a6735c6`；发布目录 `<发布目录>\JuanJian-v0.11.3`，687 跟踪文件） | `13da63a` | `docs/2026-12-31-v0.11.3-release-notes.md` |
| 工程债框架：路线图（度量→分级→还款→防新增+棘轮；P0–P5；看板）+ 债务仪表 `tools/debt_report.py` | `cddff72`、`38c97a2` | `docs/2026-12-31-engineering-debt-roadmap.md` |
| P0：coverage 入 CI（`test_runner.py --coverage` → `coverage report`；omit shiboken 虚拟源） | `976905a` | `docs/2026-12-31-p0-coverage-ci.md` |
| P1①：mypy 3→15 模块 + `juanjian_app.*` 严格 | `5bd29f7` | `docs/2026-12-31-p1-mypy-juanjian-app.md` |
| P1②③：coverage 棘轮 `tools/coverage_gate.py` + `coverage_thresholds.json`；omit 7 入口脚本（口径 79.65%）；ci.yml YAML 修复 | `728c5c9`、`a1bd288` | `docs/2026-12-31-p1-coverage-ratchet.md` |
| P1④：ruff `select=["E","W","B","F"]` + tests E402 ignore；清 147 条 | `4856111` | `docs/2026-12-31-p1-ruff-rules.md` |
| P2 首拆：`extract_entities` 426→37 行（`_EntityBag` + `_cut_addr` + 5 通道函数 ≤91 行）；18 条特征快照 + 真实集数十 md/数千实体 before==after | `409f22f` | `docs/2026-12-31-p2-extract-entities-split.md` |

> 并行会话的 2 个提交：`85a3487`（Lucide 图标，已在 v0.11.2 里）、`7d633ce`（碑帖「巻」+ 淡墨「見」图标，**在 v0.11.3 之后、未发布**）。

## 2. 当前验证基线（`409f22f`，2026-12-31 傍晚）

| 项 | 结果 |
|---|---|
| `tools/test_runner.py` | **501 tests OK**，ResourceWarning 0（~5.5–6 min） |
| `tools/static_checks.py` | **131 个 `.py` / 0** |
| `ruff check .` | All checks passed（E/W/B/F） |
| `mypy` | **15 模块 0 错**（`juanjian_app.*` 严格） |
| `tools/coverage_gate.py --show` | 通过：TOTAL **79.65%** ≥ 79（secure_store 90.45≥90；review_export 88.55≥88；entity_resolution 92.15≥92；quickfind 89.96≥89） |
| `tools/qt_smoke.py` / `selfcheck.py` | 37/37 / 48/48 |
| `tools/release_check.py --profile repo` / matrix / locks | 通过 / 一致 / 通过 |
| `tools/debt_report.py` | 生产 81 文件 36,543 行；tests 49 文件 13,529 行；≥200 行函数 **6**、≥100 行 **27**；`except Exception` 423；最大文件 `desensitize_core.py` 4,540 |
| CI | `52929834192`（409f22f）success 11m9s |

## 3. 关键口径 / 铁律（别改回去）

1. **旧 Tk 已彻底删除**；`main.py` 唯一 Qt 入口；`ui_qt/`/`juanjian_app/` 不得 import tkinter（`test_qt_ui` 把守）。
2. **coverage**：口径在 `pyproject [tool.coverage.run].omit`（`tests/tools/eval/env/pii-env/main.py` + **7 个入口脚本** selfcheck/launcher/stop_launcher/make_pii_model/`*_qt.py` + 3 条 shiboken 虚拟源 `*/pyscript`、`*/signature_bootstrap.py`、`*/shibokensupport/*`，**别删**）；`fail_under=0`，门槛靠 `tools/coverage_gate.py`（阈值在 `tools/coverage_thresholds.json`）。**改 omit 要重跑收集**（只在收集期生效）；`coverage json` 默认写文件（用 `-o tmp`）。
3. **ruff**：`select = ["E","W","B","F"]` + `[tool.ruff.lint.per-file-ignores] "tests/*"=["E402"]`；`requirements-dev.txt` 只有范围（CI 装 0.17.8）；dev 工具（ruff/mypy/coverage）**不在 `env/`**，本地用 `pip install --target F:/tmp/...` 隔离或直接看 CI。
4. **mypy**：`[tool.mypy].files` 15 个（3 小模块 + juanjian_app 12），`juanjian_app.*` override `disallow_untyped_defs`；棘轮测试 `test_b2_guardrails.test_mypy_covers_service_layer_files`。
5. **CI 环境坑**：Windows runner **cp1252 stdout**（打中文前先 `reconfigure(encoding="utf-8")`）；**ci.yml step `name` 不能带未加引号的 `: `**（YAML 挂，workflow 0s 失败；已有 YAML 解析测试）；屏幕约 1024×768。
6. **实验/拆函数做法**：先写**特征测试**（`tests/test_extract_entities_characterization.py` 18 条快照）→ 再拆；并用本地 `eval/identity_real`（数十个 md，gitignored）做 before/after 实体快照对照（本轮数千实体完全一致）。
7. **发布流程**：从上一版发布目录 robocopy → `home/config.yaml` base_dir 改新目录 → `git -c core.autocrlf=false archive --format=zip HEAD` 覆盖 → **`git diff --name-only --diff-filter=D 旧tag..HEAD` 清掉已删文件**（v0.11.3 删 21 个旧 Tk 文件）→ 逐文件 git blob 比对（`-c core.quotepath=false`）→ 便携验证 → 净化 stage（排除 `home` 除 `models`、`__pycache__/*.pyc`）→ `E:\7-Zip\7z.exe a -t7z -mx=5 -mmt=on` 在 stage 目录用 `.` → `7z t` + sha256 + manifest。tag 是 annotated（`git tag -l` 显示的是 tag 对象 hash：v0.11.2 tag 对象 `50652d3`→commit `2358806`；v0.11.3 对象 `7c78bb3`→commit `13da63a`）。
8. **并行会话会直接往 master 提交**（本轮 2 次图标提交）：commit/push 前看 `git status`/`git log -1`，不 reset/不覆盖。GitHub 偶发断网/卡 push → TaskStop 后重试即可。
9. **Git Bash 坑**：中文/引号 heredoc 易 `unexpected EOF` → 脚本与 commit 信息用 Write 写临时文件；`git ls-tree/ls-files` 中文路径要 `-c core.quotepath=false`。
10. 安全边界/口径不变：导出可外发仅 `verified`；真实卷宗/标注不进仓库/测试/文档/提交；临时文件 `F:/tmp/workbuddy/<任务>` 用完清。

## 4. 待办（按优先级）

1. **P2 继续拆大函数**（每个先补特征测试 → before/after 对照 → 全量回归）：
   `redact_scan.scan_plan`(254) → `ui_qt/theme.build_qss`(231，QSS 模板注意测试断言子串) → `desensitize_core.build_report`(221) → `ui_qt/quickfind._build_main`(211) → `ui_qt/dialogs.__init__`(210) → `desensitize_core.desensitize`(207) → `mineru_core.parse_file`(186)。
   之后 P2② 大文件拆模块（`ui_qt/quickfind.py` 3.5k、`main_window.py` 2.9k、`ocr_review.py` 1.86k、`quickfind.py` 1.9k、`entity_review.py` 1.5k、`desensitize_core.py` 4.5k）。
2. **下个版本发版（建议 v0.12.0）**：收 `v0.11.3` 之后 7 个提交（碑帖图标 + P0/P1×3/P2）；流程同 v0.11.3（见 §3.7）；旧发布包保留回滚。**维护者可能要先确认版本号（v0.11.4 vs v0.12.0）**。
3. **coverage 提升 + `--tighten`**：低分模块 `mineru_core` 36% / `detars_cli` 33% / `detars_bridge` 52% / `ocr_review` 55% / `redact_pdf` 72% / `ui_qt/main_window` 74% / `desensitize_core` 75%；有提升就 `python tools/coverage_gate.py --tighten` 上调阈值（只升不降）；3 个月目标 ≥82%。
4. **P3 健壮性/可观测**：`except Exception` 423 条分类（边界兜底 / 真吞异常 / 预期失败），先导 `ui_qt` 前 ~150 条（quickfind 56、main_window 44、ocr_review 27…）。
5. **P4 性能基准**：`perf_bench`（启动/解析/OCR/速查/脱敏/内存）+ 测试时长治理（当前 ~5.5min）；**P5**：法务确认（62 未加载 Qt DLL / LGPL / MinerU 条款）、依赖升级演练。
6. **清理**：`<发布目录>` 下 `_stage_v0.11.1/2/3` 与 `_verify_v0.11.1/2/3` 六个目录（每个 ~3.7GB，共 ~22GB）仍在——安全删除门禁拦批量删，需手动清。

## 5. 阅读顺序

1. 本文
2. `docs/2026-12-31-engineering-debt-roadmap.md`（**最新基线、看板、路线图**）
3. `docs/2026-12-31-session-retrospective.md`（本轮复盘：交付/数字/做法/踩坑）
4. 最新批次报告：`p2-extract-entities-split.md` → `p1-ruff-rules.md` → `p1-coverage-ratchet.md` → `p1-mypy-juanjian-app.md` → `p0-coverage-ci.md`
5. 发布与历史：`v0.11.3-release-notes.md`、`v0.11.2-release-notes.md`、`tk-retirement-phase2.md`、`session-handoff-pm.md`；背景可看上午版 `session-handoff.md` 与 `code-review-2-special-report.md`

## 6. 常用命令（仓库根 `<仓库目录>`）

```powershell
.\env\Scripts\python.exe tools\static_checks.py            # 131 py / 0
.\env\Scripts\python.exe tools\test_runner.py              # 501 OK，ResourceWarning 0（~5.5–6 min）
.\env\Scripts\python.exe tools\test_runner.py --coverage   # + .coverage（需先装 coverage）
.\env\Scripts\python.exe tools\coverage_gate.py --show     # 覆盖率棘轮门禁（CI 同口径）
.\env\Scripts\python.exe tools\coverage_gate.py --tighten  # 覆盖率提升后上调阈值（只升不降）
.\env\Scripts\python.exe tools\debt_report.py [--json]     # 债务仪表（静态快照）
.\env\Scripts\python.exe tools\qt_smoke.py                 # 37/37
.\env\Scripts\python.exe selfcheck.py                      # 48/48
.\env\Scripts\python.exe tools\release_check.py --profile repo
.\env\Scripts\python.exe tools\make_release_matrix.py --check
.\env\Scripts\python.exe tools\make_hashed_locks.py --check
```

- dev 工具（ruff/mypy/coverage）不在 `env/`：本地把它们 `pip install --target F:/tmp/<任务>/site` 后 `PYTHONPATH=<site>` 跑（或只看 CI 的 static/test job 输出）。
- 发布路径：仓库 `<仓库目录>`；发布 `<发布目录>`；7z `E:\7-Zip\7z.exe`；临时目录 `<临时目录>\<任务>`（用完清）。
