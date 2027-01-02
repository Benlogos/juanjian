# 2027-01-02 CI 测试模块交接（下个 session 先读）

- 时段：2027-01-02 10:05–15:05；复盘：`docs/2027-01-02-ci-test-runtime-retrospective.md`（先看它）
- 仓库：`O:\mineru`（`Benlogos/juanjian`，Public，Apache-2.0）；HEAD `45833fd`（本 session 全在 `master`，**未打 tag / 未改 `version.py`**）
- CI 最新绿：run `53262787047`（`45833fd`，static ✅ / test ✅）
- 前一手交：`docs/2027-01-02-session-handoff-batch26.md`（Batch 25/26 覆盖率批次）

## 1. CI 现状（2027-01-02 末，run `53262787047`）

`test` job 总 **4m46s**（改前 run `53225584044` 是 18m37s）：

| 步骤 | 耗时 | 备注 |
|---|---|---|
| checkout + setup-python（pip cache 命中） | ~14s | `cache: pip`（`requirements-env.lock.txt` + `requirements-dev.txt`） |
| 装锁定运行时依赖（121 包 hashed lock） | **1m21s** | 无缓存时 2m22s |
| 装 dev tools（coverage） | 8s | |
| **全量单测 `--coverage --jobs 4`** | **70s** | 90 模块一文件一进程；改前 15m45s |
| coverage report + gate（36 模块阈值） | 4s | |
| Qt smoke | 4s | 37 passed |
| **Qt widget leak probe `--jobs 4 --threshold 200`** | **101s** | 与单测重复跑一遍全部模块 → 现在是第二大耗时 |
| release check | 1s | |

`static` job 29s（Ruff / Mypy / **Except audit**（`except_audit --check`）/ 敏感门禁 等）。

本地：单进程全量 74s（854 tests）；`--jobs 4` ~35–45s；带 coverage ~50–60s。

## 2. 已落地机制（改之前先看，别重复造）

| 机制 | 文件 | 说明 |
|---|---|---|
| 并行单测 | `tools/test_runner.py`：`--jobs N` / `--timeout S`（默认 900，rc=124）/ `--coverage` | 一文件一进程（`ThreadPoolExecutor` + `subprocess.run`）；coverage 用 `--parallel-mode` 分片 → `coverage combine`；输出写**临时文件**（超时不丢），超时自动 `-v` 重跑定位；`-j` 不传则走老的单进程 `discover` |
| CI 接线 | `.github/workflows/ci.yml` | test job：`python tools/test_runner.py --coverage --jobs 4`；`setup-python` `cache: pip`；`Qt widget leak probe ... --threshold 200`；static job：`python tools/except_audit.py --check` |
| theme 幂等短路 | `ui_qt/theme.py` `ThemeManager.apply` | `if app.styleSheet() != qss: setStyleSheet(qss)`（重复设同一 QSS 与首次同贵） |
| widget 泄漏探针 | `tools/qt_leak_probe.py` | 一模块一子进程，跑完报 `len(allWidgets())`；`--module/--jobs/--threshold/--json/--top`；CI 阈值 **200/模块**（当前最大 158、总 628） |
| 测试清理 helper | `tests/qt_cleanup.py` | `snapshot_widgets()`（shiboken6 C++ 指针）+ `cleanup_new_widgets(before)`：**只删新增顶层窗口** + `sendPostedEvents(None, DeferredDelete)`，**不 `processEvents`**。已接入 9 个测试文件（quickfind 基类 / phase4b / phase4 / ocr_review / main_window / review2（两类）/ entity_review / 2 个特征测试） |
| except 审计 | `tools/except_audit.py` + `tools/except_baseline.json` + `tests/test_except_audit.py` | AST 分类 `annotated_log / annotated_comment / unannotated_{pass,exit,other}`；`--check` 棘轮（total 248 / unannotated 0）；`--write-baseline` 只降；`--list --file --category` |
| 统一日志 | `log_files.py`（根模块）+ `tests/test_log_files.py` | `log_path(name)`（gui/boot/oplog/shutdown）、`append_log(..., max_bytes=512KiB, backups=3)` 写前轮转、`tools_log_dir()`、`prune_old_logs(keep=30)`；4 个写入方已接入；`mineru_core.clear_logs` 扩到 `.log.N` 与 `tools/` |
| 覆盖率门禁 | `tools/coverage_thresholds.json` | overall **92** + **36 模块**（`--tighten` 只升不降） |

## 3. 继续优化 CI 测试模块的待办（按收益排）

1. **leak probe 去重（最大单点）**：现在 test job 里 `qt_leak_probe` 再跑一遍全部 90 模块 = **101s**（比单测 70s 还久）。
   候选做法：
   - 在 `test_runner --jobs` 的每个子进程里顺便在跑完后量一次 `len(allWidgets())`（写进结果），主进程汇总 → CI 不再单独起探针步；本地 `qt_leak_probe` 保留做离线排查；
   - 或 CI 探针只跑「已知重灾区」模块（quickfind / phase4* / ocr_review / entity_review / main_window* …）+ 阈值仍 200；
   - 阈值 200 可再收紧（当前最大 158 → 可试 150）、或改成"top 文件白名单"。
2. **覆盖率尾数大模块**（上轮列过，尚未动）：
   - `quickfind_window_reading 90%（43 miss）/ quickfind_window_shell 92%（50）/ desens_extract 93%（28）/ desens_scan 90%（67）`
   - `quickfind_view 92%（26）/ quickfind_util 已 100 / review_controller 82%（43）/ entity_resolution 92%（52）`
   - `ui_qt/entity_review 83%（197）/ ui_qt/ocr_review 89%（163）/ ui_qt/pdf_redact_dialog 81%（68）/ ui_qt/preview 87%（67）/ ui_qt/dialogs 89%（84）/ ui_qt/history_view 88%（30）`
   - `redact_scan 82%（179）/ mineru_core 92%（59）/ redact_pdf 96% / desens_verify 89% / ocr_layout 89% / ocr_reader 93%`
   - `make_shortcut.py 52%` 评审是否进 `pyproject [tool.coverage.run].omit`。
   读法：`PYTHONPATH=<隔离装的 coverage> python -m coverage report`（先跑 `test_runner --coverage --jobs 4`）。
3. **CI 其它可省项**：装依赖 1m21s（pip cache 已中）；`--jobs 4` 可试 5–6（runner 4 vCPU，收益有限）；`coverage report` 已 informational（可留）。
4. **P3 收尾**：P3-3 续（剩余 248 条 `except Exception`，UI 回调里包自有/第三方方法）；**P3-5** 关键路径失败可见（状态栏/日志）；P3-2/P3-3/P3-4 已完成。
5. **P4 `tools/perf_bench.py`**（启动/解析/检索/脱敏吞吐/内存）；**P5 合规/依赖演练**；**未发版**（要发的话另起版本号 → `version.py` + `make_release_matrix` 等，见旧交接）。

## 4. 关键口径 / 坑（别踩回去）

- **临时文件**：`F:/tmp/workbuddy/<任务>`，结束清空；别放 C 盘。
- **CI Windows runner**：cp1252 stdout —— 新工具 `print(中文)` 前必须 `sys.stdout.reconfigure(encoding="utf-8")`（`test_runner` / `qt_leak_probe` 已加）；`ci.yml` step name 禁止未加引号的「: 」（YAML 0s failure）。
- **测试里不能用真实 `os.startfile` / 模态弹窗**：无桌面 CI 会卡死（`test_qt_main_window_desens_units` 已统一 mock `mineru_core.open_path`；全量 spy 验证 = 0）。
- **`qt_cleanup` 的删法**：只删新增**顶层窗口** + `sendPostedEvents(None, DeferredDelete)`；不要 `processEvents()`、不要删子控件（会 0xC0000409）。
- **收窄 `except Exception` 的测试影响**：测试爱用 `RuntimeError("x")` 当任意异常；收窄后要么测试改 `OSError`/被捕获类型，要么元组补 `RuntimeError`。`page_image`（pypdfium2 `PdfiumError`）保留 `except Exception`。
- **`test_qt_phase4b` 引擎状态竞态**：`core.state` mock 恒 `running=False` 会把「运行中」盖成「已停止」；用例里要 `running=True, gpu_ready=True`。
- **`test_runner.py` 的 `parse_args` 返回 4 元组**（extra, coverage, jobs, timeout）；`tests/test_test_runner.py` 已按此断言。
- **`ui_qt/app.py`、`ui_qt/main_window_tools.py` 顶层不再 `import paths`**（走 `log_files`）；测试 patch 日志目录用 `mock.patch("paths.log_dir", ...)`。
- **`except_audit` 口径**：AST 计数 248；`debt_report` 文本正则是 263（口径差 15，正常）。
- **并行会话**：本仓库偶有另一个 session 同时 push（如 `4e969ef`）；push 前先 `git fetch`/`pull --rebase`，冲突就重试。

## 5. 常用命令

```bash
# 本地全量（并行，最快）
O:/mineru/env/Scripts/python.exe tools/test_runner.py --jobs 4
# 带覆盖率（coverage 装在隔离目录时用 PYTHONPATH）
PYTHONPATH=F:/tmp/workbuddy/p3/site O:/mineru/env/Scripts/python.exe tools/test_runner.py --coverage --jobs 4
PYTHONPATH=F:/tmp/workbuddy/p3/site O:/mineru/env/Scripts/python.exe tools/coverage_gate.py --show

# 单进程全量（对照）
O:/mineru/env/Scripts/python.exe tools/test_runner.py
# widget 泄漏排行 / 门禁
O:/mineru/env/Scripts/python.exe tools/qt_leak_probe.py --jobs 4 --top 15
O:/mineru/env/Scripts/python.exe tools/qt_leak_probe.py --jobs 4 --threshold 200
# except 审计
O:/mineru/env/Scripts/python.exe tools/except_audit.py
O:/mineru/env/Scripts/python.exe tools/except_audit.py --check
O:/mineru/env/Scripts/python.exe tools/except_audit.py --list --file ui_qt/ocr_review.py --category unannotated_pass

# 静态
F:/tmp/workbuddy/p3/ruffsite/bin/ruff.exe check .        # ruff 不在 env，隔离装的；可重装：pip install --target <dir> ruff
O:/mineru/env/Scripts/python.exe tools/static_checks.py
# CI
gh run list --limit 3
gh run view <id> --json jobs
```

## 6. 文档索引

- 复盘：`docs/2027-01-02-ci-test-runtime-retrospective.md`
- 测试时长报告（含数据/根因/路线图 T0–T5）：`docs/2027-01-02-ci-test-runtime-optimization.md`
- Batch 27–30 报告：`docs/2027-01-02-coverage-tail-and-p3-except-audit.md`
- 路线图：`docs/2026-12-31-engineering-debt-roadmap.md` §6（Batch 30 已交付，下一批 Batch 31）
- 前作：`docs/2027-01-02-session-handoff-batch26.md` / `docs/2027-01-02-session-handoff.md`
