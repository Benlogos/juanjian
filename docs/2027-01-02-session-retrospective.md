# 2027-01-01 晚 – 2027-01-02 凌晨 session 复盘：P2 ② 收官（Batch 20–21）+ 覆盖率三轮（Batch 22–24）

- 时段：2027-01-01 19:39 – 2027-01-02 01:40（约 6 小时）
- 起点：读 `docs/2027-01-01-session-handoff.md`（上一 session Batch 13–19 交接），从待办 1「Batch 20（可选）」开始；用户中途定调：先拆 Batch 21 → 再提 coverage 低分模块 → 继续 Batch 24。
- 结果一句话：**5 个批次**——P2 ② 最后两刀把 `ui_qt/quickfind.py` 拆成四个混入类（2,477 → **184**）、把 `desens_extract.py` 二次拆出 `desens_scan.py`（2,462 → **859** + 1,662），使**全仓最大文件 1,957 行（≤2,000 长期目标达成）**；覆盖率三轮 **80.92% → 89.78%**（棘轮 overall 80 → **89**，门禁模块 4 → **17**）；测试 557 → **721**；顺带修 `ProgressTail._stop` 遮 `Thread._stop()`、两处 `io.open` 未关句柄，以及三个纯测试层问题（Qt 窗口泄漏 / 快照日期 / cp1252 编码）。

## 1. 交付清单（按时间）

| 批次 | 提交 | 一句话 | 关键数字 | 测试 | 覆盖率 | CI（结果） | 报告 |
|---|---|---|---|---|---:|---:|---|---|
| Batch 20 · 第十刀 | `7b7942b` + `c640f6c`(docs) | `ui_qt/quickfind.py` 117 方法 → 四混入类 `quickfind_window_{shell,library,search,reading}.py`（29/30/23/34 方法）；本体 `__init__`+CLI+重导出 | 2,477→**184** | 557 | 80.92% | `53135055824` ✅ | `2027-01-01-p2-large-file-split-quickfind-window.md` |
| Batch 21 · 第十一刀 | `604ade4`（docs `aa72ff9`） | `desens_extract.py` 拆扫描/清洗层 `desens_scan.py`（85 名 / 1,662 行）；编排层留 18 名 + 重导出 85 名 | 2,462→**859** | 561 | 80.95% | `53140262171` ✅ | `…-desens-extract-scan.md` |
| Batch 22 · 覆盖率一批 | `31c8db0` + `1804491`(白名单)（docs `aa72ff9`） | 4 新单测 / 67 tests：mineru_core 36→**92** / detars_cli 33→**95** / detars_bridge 52→**95** / ocr_review 55→**99**；顺修 `ProgressTail._stop`、`io.open` 未关 | 整体 80.95→**84.80%** | 628 | 84.80% | `53142132143` ✅（`53141908691` static 红→补白名单） | `2027-01-01-coverage-low-modules.md` |
| Batch 23 · 覆盖率二批 | `1177fc6` + `6d1886b`(白名单)（docs `1945c59`） | 3 新单测 / 40 tests：redact_pdf 72→**96** / desens_scan 83→**90** / desens_extract 78→**93** / quickfind_window_reading 73→**90** | 整体 84.80→**86.26%** | 668 | 86.26% | `53147459902` ✅（`53147201602` static 红→补案号白名单） | `2027-01-01-coverage-batch23.md` |
| Batch 24 · 覆盖率三批 | `4ead0ea` + `3b2813f`(修复) + `ea119ac`(修复)（docs `6f789ee`） | 5 新单测 / 53 tests：main_window_tools 66→**98** / shell 75→**99** / desens 77→**99** / quickfind_window_search 82→**100** / quickfind_window_library 85→**97** | 整体 86.26→**89.78%** | 721 | 89.78%（CI 89.79） | `53167300834` ✅（`53153027386` 取消；`53164782456` 1 CI 错→修；`53174441996` docs 超时重跑） | `2027-01-01-coverage-batch24.md` |

> 每批都含：方案/依赖分析 → 逐字搬运（`ast.dump` 全量比对）或灰盒测试 → 契约/子集 → 全量 `--coverage` → ruff / static / sensitive → debt_report → 报告 → 路线图 §3/§4/§6 + AGENTS 索引 + 交接 + 记忆 → commit / push / CI watch → 补 CI 数字的 docs 提交。

## 2. 数字轨迹

| 时点 | tests | coverage | 棘轮 overall / 模块数 | 最大文件 | 备注 |
|---|---:|---:|---|---|---|
| 本 session 开始（实测，上一份文档数） | 557 | 80.92% | 80 / 4 | `ui_qt/quickfind.py` 2,477 | |
| Batch 20 后 | 557 | 80.92% | 80 / 4 | 2,477 | ui quickfind → 184 |
| Batch 21 后 | 561 | 80.95% | 80 / 4 | **1,957**（`quickfind.py`） | **≤2,000 达成** |
| Batch 22 后 | 628 | 84.80% | 84 / 8 | 1,957 | +4 模块阈值 |
| Batch 23 后 | 668 | 86.26% | 86 / 12 | 1,957 | +4 模块阈值 |
| Batch 24 后 | **721** | **89.78%** | **89 / 17** | 1,957 | +5 模块阈值；static 181 py |

最终结构亮点：`desensitize_core.py` 148（纯门面）/ `ui_qt/main_window.py` 290 / `ui_qt/quickfind.py` 184 / `desens_scan.py` 1,662 / `desens_extract.py` 859 / `ui_qt/quickfind_window_{shell,library,search,reading}.py` 722/737/442/527 / `main_window_{shell,tools,desens}.py` 1,051/963/1,054。**工程债基线**：100 生产文件 38,586 行；tests 80 文件（721 测试函数）；`except Exception` 441（bare 0）；≥200 行函数 0、≥100 行 21。

## 3. 做对了什么（可复用）

1. **先 AST / `symtable` 定方案，再动手**：Batch 20/21 都是先按段分区求每组 free globals；`desens_scan` 内部两段互相引用（`scan_civil_orgs → _org_left → _skip_paren`、`_strip_org → _ORG_SUFFIX`）→ 判定无干净割点不硬切，只收口到 ≤2,000。
2. **逐字搬运 + 显式重导出 + 契约三件套**：脚本按行区间切片（首末行断言、`ast.dump` 全量比对）；父模块 `from .子模块 import (X as X, ...)` 保同一对象；契约锁「重导出同一性 / import 白名单 / 父模块自有定义 / 方法数快照 + MRO」。`quickfind` 第四刀沿用 Batch 18 两套特征快照（夹具零改动）。
3. **混入类可行性核对**：除 `__init__` 的 `super().__init__` 外，6 个方法体内**零参 `super()`**（showEvent/resizeEvent/eventFilter/keyPressEvent/dragEnterEvent/close）也可以——只要混入排在 `ToolWindowBase` 之前沿实例 MRO 解析；前提无 Signal / 无类级属性。
4. **覆盖率推进顺序**：先纯 Python（mineru_core / detars_cli / detars_bridge / ocr_review）→ 假 pdfium + 合成位图（redact_pdf）→ 真 numpy + 假 pdfium 的组合，再到 **Qt 混入灰盒**（离屏真实 `MainWindow` / `QuickFindWindow` 上直接调混入方法 + 打桩对话框/线程/索引）；每模块先子集量增量（拷贝 `.coverage` 后 `coverage run --append` + `coverage report --include=...`）再全量确认，最后 `coverage_gate.py --tighten` + 人工评审加模块阈值（key 必须带 `ui_qt/` 前缀正斜杠）。
5. **测试暴露的生产小 bug 当批顺修**：`ProgressTail._stop` 遮 `Thread._stop()`（join() 抛 TypeError）→ `_stop_evt`；`detars_bridge.run_model` / `detars_cli.main` `io.open(...).read()` 未关句柄（ResourceWarning 零门禁）→ `with`。
6. **每批收尾固定清单**：子集 → 全量 `--coverage` → ruff / static / `check_sensitive_content.py --history` → debt_report → 报告 → 路线图/AGENTS/交接/记忆 → commit / push → CI watch → 补数字 docs 提交。

## 4. 踩坑 / 教训

1. **敏感门禁 `--history` 只扫 git 跟踪文件**：新测试提交前跑 `--history` 看不到未跟踪文件 → 提交后 CI static 红（Batch 22 的 `a@example.com` / `13800000000`、Batch 23 的 `（2024）示例刑初1号`）。处理：`_ALLOW_EMAIL/_ALLOW_PHONE/_ALLOW_CASENO` 加合成值白名单（历史里旧提交一并放行，比重写历史省事）；更稳：复用已白名单样例，或 `git add` 后再跑 `--history` 自查。
2. **Qt 测试窗口泄漏（本 session 最贵一课）**：teardown `deleteLater()` 后只 `processEvents()` **不处理** `DeferredDelete`（调用栈不在事件循环层级）→ 38 个新测试残留 43 个 `MainWindow` / 224 顶层窗口 / 13,245 控件 → 后续 `theme.apply`（`setStyleSheet` 重刷所有活控件）每测几十秒，全量 8min→14min+、CI 34min 未完成。修复：每窗口 `sendPostedEvents(w, DeferredDelete)` **定向**；**禁用 `None` 全局 flush**（会把别处排队待删对象删掉 → 本地偶发 native `0xC0000005`，535 tests 处崩）；校验 `QApplication.instance().topLevelWidgets() == []`。另：测试里手动置过 `win._shutdown_done=True` 的窗口 tearDown 要复位 `False`，否则 `shutdown_now()` 提前返回停不了定时器。
3. **日期脆性快照**：`test_qt_main_window_split_characterization` 夹具含首页「2027年01月01日」文案；本地已过零点 GMT+8 1/2 00:13（UTC 仍 1/1）→ 红。已加 `_mask_dates`（`\d{4}年\d{1,2}月\d{1,2}日` → `YYYY年MM月DD日`）双端掩码，夹具不改。以后特征快照里凡日期/时间/路径都要掩码。
4. **CI cp1252**：测试助手 `_file` 写中文漏 `encoding="utf-8"` → CI 英文 locale `UnicodeEncodeError`；新测试写读文本一律显式 UTF-8。
5. **CI 日志排障盲区**：`test_runner` 用 `subprocess.run(stdout=PIPE)` 收完才输出，跑着时 `gh run view --log` 拿不到日志；卡住时只能本地复现：`PYTHONFAULTHANDLER=1 PYTHONUNBUFFERED=1 python -m unittest discover -s tests -v > log`（或 `faulthandler.dump_traceback_later`）才定位到 `theme.apply`。建议后续给 `test_runner` 加 `--stream`/`--timeout`。
6. **CI 超时与偶发卡顿**：`.github/workflows/ci.yml` test job `timeout-minutes: 40`。Batch 24 期间出现 **test job 偶发超时/卡顿**：同一提交 `53167300834` 首次 38m 取消、重跑 19m 绿；docs-only `53174441996` 首次 40m 被自动取消（static 绿），已触发重跑待确认。需下个 session 开头确认；若复现按 §4.5 定位（或调大 timeout / 把测试拆 job）。
7. **异步/模态测试技巧**：`QDialog.exec()` 阻塞 → 子类覆盖 `exec` 跑 `processEvents()` 循环等结果（带上限）；`threading.Thread` 用 `_Sync` 同步替身避免竞态；`QSystemTrayIcon` 假类替换（`isSystemTrayAvailable` 静态方法、`Trigger/DoubleClick`、`activated.connect`）；`StatusDot` 状态字段是 `_state`。
8. **`git push` 偶发挂起**：一次卡 4 分钟；`timeout 90 git push` 保护后重试 3 秒成功。
9. **Bash heredoc**：多次嵌中文/引号 `unexpected EOF`；统一 `Write` 脚本文件再跑（老铁律）。

## 5. 不足 / 留给下一步

- **Batch 24 docs-only CI**：`6f789ee` 的 run `53174441996` 首次 40m 超时（static 成功），已 rerun；下个 session 先确认结论。代码提交 `ea119ac` 的 CI `53167300834` 已 ✅。
- **CI test job 偶发慢/挂**未查清根因（见 §4.6），是下一优先级。
- **剩余低覆盖**：`ui_qt/quickfind_compare.py` 84%、`ui_qt/tool_window_base.py` 77%、`ui_qt/widgets/{inputs 60, feedback 74, cards 69, buttons 70}`、`ui_qt/app.py` 65%、`desens_rules.py` 75%、`juanjian_app/` 服务层（selfcheck_service 68 / tool_windows 69 / single_instance 76 / detars_service 78）、`quickfind_window_reading` 90 / `quickfind_window_shell` 91、`make_shortcut.py` 52%（入口脚本，可评审 omit）。
- **未发版**：Batch 20–24 改动全在 `master`、未打 tag、`version.py` 仍 v0.12.0；`O:\release\` 离线包仍是 v0.12.0 基线 `7a4a7ed`（不含本 session 改动，且无 `desens_scan.py` 等新文件）。要发布需另起版本（v0.12.1 或 v0.13.0）：`version.py` + `make_release_matrix.py` → 全量验证 → release notes + 交接 → tag + GitHub Release → 重打离线包。
- **P3/P4/P5 未动**：`except Exception` 441 分类；`tools/perf_bench.py` + 测试时长治理（全量带 coverage 本地 ~530s、CI ~985s）；法务确认 / 依赖升级演练；真实卷宗走查未跑；仓库根 `user_keep.txt` 仍在。
- `test_runner.py` 无 streaming/超时保护，排障不便；可加 `--stream`、`--timeout`。

## 6. 关键数字（最终）

- 生产 100 文件 38,586 行；测试 80 文件 24,539 行 / **721 tests**；static **181 py / 0**；ruff 0；labels：大函数 ≥200 行 0、≥100 行 21；`except Exception` **441**（bare 0）。
- 覆盖率 **89.78%**（CI 89.79%）；棘轮 overall **89** + **17** 模块阈值（secure_store 90 / review_export 88 / entity_resolution 92 / quickfind 89 / mineru_core 92 / detars_cli 95 / detars_bridge 94 / ocr_review 98 / redact_pdf 96 / desens_extract 92 / desens_scan 90 / quickfind_window_reading 89 / quickfind_window_search 98 / quickfind_window_library 95 / main_window_tools 97 / main_window_shell 98 / main_window_desens 98）。
- 最大文件 **1,957**（`quickfind.py`）→ UI `ocr_review` 1,875 → `desens_scan` 1,662 → `entity_review` 1,525 → `redact_scan` 1,450 → `mineru_core` 1,245 → `dialogs` 1,102 → `main_window_desens` 1,054 → `main_window_shell` 1,051。
