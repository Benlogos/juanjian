# 2027-01-02 上午交接（下个 session 先读）

- 时段：2027-01-01 19:39 – 2027-01-02 ~01:40（本次续作）；上一 session 交接 `docs/2027-01-01-session-handoff.md`（Batch 13–19）
- 仓库：`O:\mineru`（GitHub `Benlogos/juanjian`，Public，Apache-2.0）；`version.py` = v0.12.0（**本时段未动**）
- 本时段复盘：`docs/2027-01-02-session-retrospective.md`（交付表 / 数字轨迹 / 可复用做法 / 踩坑 / 不足）；过程明细 `docs/2027-01-01-session-handoff-late.md`
- 一句话现状：**P2 ② 十一刀收官（全仓最大文件 1,957，≤2,000 长期目标达成）+ 覆盖率三轮攻坚（80.92% → 89.78%，棘轮 overall 89 + 17 模块）**；**721 tests / static 181 py / ruff 0 / ≥200 行函数 0 / `except Exception` 441**；代码 tip `ea119ac`，文档 tip `6f789ee`。

## 1. 本时段提交（全部在 `master`，未打 tag）

| 批次 | 提交 | 内容 | 全量测试 | 覆盖率 | CI |
|---|---|---|---:|---:|---|
| Batch 20 第十刀 | `7b7942b` + `c640f6c`(docs) | `ui_qt/quickfind.py` 2,477→**184**（117 方法 → 四混入类 29/30/23/34）；本体 `__init__`+CLI+重导出；契约 `test_qt_quickfind_window_modules.py` | 557 | 80.92% | `53135055824` ✅ |
| Batch 21 第十一刀 | `604ade4`（docs `aa72ff9`） | `desens_extract.py` 2,462→**859** + `desens_scan.py` 1,662（85 名）；重写 `test_desens_extract_module.py` + 新 `test_desens_scan_module.py` | 561 | 80.95% | `53140262171` ✅ |
| Batch 22 覆盖率一批 | `31c8db0` + `1804491`（白名单）（docs `aa72ff9`） | 4 新单测 / 67 tests；mineru_core 36→92 / detars_cli 33→95 / detars_bridge 52→95 / ocr_review 55→99；棘轮 80→84 + 4 模块；顺修 `ProgressTail._stop`、两处 `io.open` | 628 | 84.80% | `53142132143` ✅（`53141908691` static 红→白名单） |
| Batch 23 覆盖率二批 | `1177fc6` + `6d1886b`（白名单）（docs `1945c59`） | 3 新单测 / 40 tests；redact_pdf 72→96 / desens_scan 83→90 / desens_extract 78→93 / quickfind_window_reading 73→90；棘轮 84→86 + 4 模块 | 668 | 86.26% | `53147459902` ✅（`53147201602` static 红→白名单） |
| Batch 24 覆盖率三批 | `4ead0ea` + `3b2813f` + `ea119ac`（修测）（docs `6f789ee`） | 5 新单测 / 53 tests；main_window_tools 66→98 / shell 75→99 / desens 77→99 / quickfind_window_search 82→100 / quickfind_window_library 85→97；棘轮 86→89 + 5 模块（共 17） | **721** | **89.78%** | `53167300834` ✅（`53153027386` 取消；`53164782456` 1 CI 错；`53174441996` docs 首次 40m 超时→已 rerun） |

> 报告：`docs/2027-01-01-p2-large-file-split-quickfind-window.md`、`…-desens-extract-scan.md`、`docs/2027-01-01-coverage-low-modules.md`、`…-coverage-batch23.md`、`…-coverage-batch24.md`。

## 2. 当前结构速查

```
desens 家族（core 门面 148）
  desens_rules 546 / desens_report 417 / desens_vocab 228 / desens_verify 398
  desens_output 155 / desens_replace 548
  desens_extract.py  859   编排：页码 / _EntityBag / 四通道 / extract_entities / assign_codes / collect_def_aliases（18 自有名 + 重导出 scan 85 名）
  desens_scan.py    1662   扫描/清洗：Entity + 姓名/机构/地址扫描与清洗（85 名；只依赖 rules/vocab）

quickfind 家族（ui_qt/quickfind.py 184 = __init__ + CLI + 重导出）
  quickfind_window_shell 722 (29) / library 737 (30) / search 442 (23) / reading 527 (34)
  quickfind_util 278 / quickfind_view 422 / quickfind_compare 472

主窗（ui_qt/main_window.py 290）
  main_window_shell 1051 (41) / tools 963 (51) / desens 1054 (58)
```

- 文件 Top 10（`tools/debt_report.py`）：`quickfind.py` 1,957 → `ui_qt/ocr_review.py` 1,875 → `desens_scan.py` 1,662 → `ui_qt/entity_review.py` 1,525 → `redact_scan.py` 1,450 → `mineru_core.py` 1,245 → `ui_qt/dialogs.py` 1,102 → `main_window_desens.py` 1,054 → `main_window_shell.py` 1,051 → `entity_resolution.py` 979。
- 覆盖率门禁 17 项全达标：overall 89；`secure_store` 90.45 / `review_export` 88.55 / `entity_resolution` 92.15 / `quickfind` 89.94 / `mineru_core` 92.38 / `detars_cli` 95.50 / `detars_bridge` 94.99 / `ocr_review` 99.13 / `redact_pdf` 96.26 / `desens_extract` 92.95 / `desens_scan` 90.46 / `quickfind_window_search` 100 / `quickfind_window_library` 97.05 / `quickfind_window_reading` 89.81 / `main_window_tools` 97.62 / `main_window_shell` 99.63 / `main_window_desens` 99.88（阈值见 `tools/coverage_thresholds.json`）。

## 3. 待办（按优先级）

1. **先看 CI 收尾**：docs-only commit `6f789ee` 的 run `53174441996` 首次 test job 跑满 40 分钟被自动取消（`.github/workflows/ci.yml` test job `timeout-minutes: 40`；static 已绿），已在收尾时触发 rerun——`gh run view 53174441996` 看结果。**本时段 CI 出现间歇性 test job 超时/慢**：`53167300834` 同一提交首次 38m 取消、重跑 19m 绿；`53174441996` 首次 40m 超时。代码提交 `ea119ac` 的 `53167300834` 已 ✅。若再次复现：本地用 `PYTHONFAULTHANDLER=1 PYTHONUNBUFFERED=1 python -m unittest discover -s tests -v > log` + 30s `faulthandler.dump_traceback_later` 定位；可考虑给 `tools/test_runner.py` 加 `--stream` / `--timeout`（现在 stdout 全缓冲，CI 跑着时看不到进度），或拆 test job / 调 `timeout-minutes`。
2. **Batch 25 剩余低覆盖**（方法同 Batch 24：离屏真实控件 + 打桩，或纯函数单测；提升后 `--tighten`，小文件阈值人工留余量）：
   - `ui_qt/quickfind_compare.py` 84%（59 miss）/ `ui_qt/tool_window_base.py` 77%（45）
   - `ui_qt/widgets/{inputs 60, feedback 74, cards 69, buttons 70}` / `ui_qt/app.py` 65%
   - `desens_rules.py` 75%（40）/ `desens_scan` 90 / `desens_extract` 93 / `quickfind_window_reading` 90 / `quickfind_window_shell` 91（尾数）
   - `juanjian_app/` 服务层：`selfcheck_service` 68 / `tool_windows` 69 / `single_instance` 76 / `detars_service` 78
   - `make_shortcut.py` 52%（入口脚本，可评审是否 omit）；`desensitize_core.py` 42% 是纯门面不必追
3. **P3 健壮性**：`except Exception` 441 分类（先 `ui_qt` 前 ~150 条）——一直未动。
4. **P4 性能**：`tools/perf_bench.py`（启动 / 解析 / 检索 / 脱敏吞吐 / 内存）+ 测试时长治理（本地全量带 coverage ~530s，CI 正常 ~995s，CI 总时长 17–20min，贴近 40min 超时有风险）。
5. **P5 合规/依赖**：法务确认（62 未加载 Qt DLL / LGPL 要约至 2029-12-30 / MinerU 条款）+ 依赖升级演练（一次一组件 + hashed lock + licenses 重生成）。
6. **真实卷宗走查**未跑（目前全是合成数据 + 自动测试）。
7. **未发版**：本时段全部改动在 `master`，未打 tag、`version.py` 仍 v0.12.0；`O:\release\` 离线包仍是 v0.12.0 基线 `7a4a7ed`（**不含 `desens_scan.py` 等新文件**）。要发布：另起版本号（v0.12.1 / v0.13.0）→ `version.py` + `make_release_matrix.py` → 全量验证 → release notes + 交接 → tag + GitHub Release → 重打离线包并校验（参考 `docs/2027-01-01-v0.12.0-offline-package-rebuild-2.md`；离线包 >2GB 传不上 Release 附件，放 `O:\release\` + `.sha256` + manifest）。
8. 杂项：仓库根 `user_keep.txt`（明文、gitignored）仍在；`docs/2026-12-31-v0.12.0-release-notes.md` 等旧文档里的 518/423/2,920 是清史前历史数，现状以 `tools/debt_report.py` 为准。

## 4. 关键口径 / 踩坑（别改回去）

- **拆分/混入**：混入类排在 `ToolWindowBase`（或 `QMainWindow`）之前，方法体内零参 `super()` 可沿实例 MRO 解析（quickfind 有 6 个）；前提无 Signal / 无类级属性；`@staticmethod` 随方法搬走；跨模块字符串注解在 `from __future__ import annotations` 下独立模块要能解析（ruff F821）；`AnnAssign` 顶层常量取名字别漏。
- **契约测试模板**：`tests/test_qt_quickfind_window_modules.py`、`test_qt_main_window_modules.py`、`test_desens_scan_module.py`、`test_coverage_gate.py`。
- **覆盖率测试**：
  - `coverage_thresholds.json` 的 `modules` key 要写 coverage 归一化路径（`ui_qt/xxx.py` 正斜杠）否则判「缺失」；`--tighten` 会按 floor(实际) 上调所有已列模块，小文件（≤250 stmts）余量 <0.5pt → 人工回调并在报告写理由（`ocr_review` 已连续两次回调 98）。
  - 子集快速量增量：`cp .coverage <tmp>; COVERAGE_FILE=<tmp> python -m coverage run --append -m unittest ...; COVERAGE_FILE=<tmp> python -m coverage report --include=...`（覆盖率工具装在 `F:/tmp/workbuddy/<task>/site`，`PYTHONPATH` 指它）。
  - 假 pdfium / 假 PIL / 假 psutil / 假 detars_pii 套路见各测试文件（`test_redact_pdf_units.py`、`test_mineru_core_units.py`、`test_detars_*_units.py`）。
- **Qt 灰盒测试必须回收窗口**：`w.shutdown_now(); w.deleteLater(); QCoreApplication.sendPostedEvents(w, QEvent.DeferredDelete)`（定向！不要 `None` 全局 flush → 会删别处待删对象，偶发 0xC0000005）；之后 `app.processEvents()`。校验 `QApplication.instance().topLevelWidgets()==[]`。手动置过 `win._shutdown_done=True` 的测试要复位 False，否则 tearDown `shutdown_now` 提前返回、定时器泄漏。`QDialog.exec` 阻塞要子类覆盖；`threading.Thread` 用同步替身；`StatusDot` 字段 `_state`；托盘 `QSystemTrayIcon` 用假类（`isSystemTrayAvailable`/`Trigger`/`DoubleClick`/`activated.connect`）。
- **特征快照掩码**：日期（`_mask_dates`，`\d{4}年\d{1,2}月\d{1,2}日`）、字体度量尺寸（别锁 min/max 宽高）都不进夹具/对比。
- **测试写中文文件**：一律 `encoding="utf-8"`（CI cp1252）。
- **敏感门禁**：`tools/check_sensitive_content.py --history` 只扫 git 跟踪文件；新测试带合成 PII（邮箱/手机/案号/证件/卡号）被拦 → `_ALLOW_EMAIL/_ALLOW_PHONE/_ALLOW_CASENO/_ALLOW_CARD/_ALLOW_ID/_ALLOW_BIZNO` 加白名单（历史中旧提交也一并放行）；建议 `git add` 后再跑 `--history` 自查。真名/真实案件连注释/夹具/文档都不许出现。
- **CI**：Windows runner、英文 locale / cp1252 stdout、ResourceWarning 零门禁、`ci.yml` step name 别带未加引号的「: 」；static 步含 `release_matrix` / `static_checks`（181 py）/ `check_sensitive_content --history`（305 files）/ ruff / mypy / release_check；test job `timeout-minutes: 40`，正常 17–20min；`gh run list` 看结果、`gh run watch <id> --exit-status` 等（约 19–20min；本地提交后 push 偶发挂起，用 `timeout 90 git push` 重试）。
- **环境**：便携 Python = `O:\mineru\env\Scripts\python.exe`（没有 `env\python.exe`）；dev 工具隔离装 `F:/tmp/workbuddy/<task>/site`：`env\Scripts\python.exe -m pip install --quiet --target F:/tmp/workbuddy/<task>/site -i https://pypi.tuna.tsinghua.edu.cn/simple ruff==0.17.8 coverage==7.18.1`，再 `PYTHONPATH=<site>` 跑；临时文件 `F:/tmp/workbuddy/<task>/` 用完清；Git Bash heredoc 多行脚本引号易坏 → 用 `Write` 写脚本再跑。

## 5. 常用命令（仓库根）

```powershell
.\env\Scripts\python.exe tools\debt_report.py                 # 债务仪表（现状优先）
.\env\Scripts\python.exe tools\test_runner.py tests.test_xxx   # 子集（unittest 模块名）
.\env\Scripts\python.exe tools\test_runner.py --coverage       # 全量 + coverage（本地 ~9min）
.\env\Scripts\python.exe tools\coverage_gate.py --show         # 棘轮门禁（17 模块）
.\env\Scripts\python.exe tools\coverage_gate.py --tighten      # 只升不降（注意人工回调小文件）
.\env\Scripts\python.exe -m coverage report --include="ui_qt/xxx.py"   # 单模块
.\env\Scripts\python.exe tools\static_checks.py
.\env\Scripts\python.exe tools\check_sensitive_content.py --history
.\env\Scripts\python.exe tools\qt_smoke.py                     # 37/37
.\env\Scripts\python.exe selfcheck.py                          # 48/48
gh run list --limit 3 ; gh run view <run_id> --json jobs --jq '.jobs[]|{name,status,conclusion}'
```

## 6. 相关文档索引

- 复盘：`docs/2027-01-02-session-retrospective.md`（本时段）；上一时段 `docs/2027-01-01-session-retrospective.md`
- 交接：本文（最新）；过程版 `docs/2027-01-01-session-handoff-late.md`；上时段 `docs/2027-01-01-session-handoff.md`
- 路线图：`docs/2026-12-31-engineering-debt-roadmap.md`（§3 P2 十一刀、§4 看板实测、§6 交付到 Batch 24 + 下一批 Batch 25 候选）
- 拆分报告：`docs/2027-01-01-p2-large-file-split-quickfind-window.md`（Batch 20）、`…-desens-extract-scan.md`（Batch 21）
- 覆盖率报告：`docs/2027-01-01-coverage-low-modules.md`（Batch 22）、`…-coverage-batch23.md`、`…-coverage-batch24.md`
- 发布/离线包：`docs/2026-12-31-v0.12.0-release-notes.md`、`docs/2027-01-01-v0.12.0-offline-package-rebuild-2.md`
- 特征快照夹具：`tests/fixtures/quickfind_split_snapshot.json`、`main_window_split_snapshot.json`、`quickfind_build_main_snapshot.json`
