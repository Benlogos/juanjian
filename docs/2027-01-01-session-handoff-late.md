# 2027-01-01 晚交接（Batch 20–24 过程版）

> ⚠️ 最新交接见 **`docs/2027-01-02-session-handoff.md`**（含复盘 `docs/2027-01-02-session-retrospective.md`）；本文为 Batch 20–24 推进过程记录，口径以新交接为准。

- 时段：2027-01-01 19:39 – 22:5x；上一 session 交接 `docs/2027-01-01-session-handoff.md`（Batch 13–19）；**本文覆盖其待办口径**
- 仓库：`O:\mineru`（GitHub `Benlogos/juanjian`，Public，Apache-2.0）；`version.py` = v0.12.0（本 session 未动）
- 一句话现状：**P2 ② 拆到「大文件全员 ≤2,000」+ 覆盖率三轮攻坚**——`ui_qt/quickfind.py` 2,477 → **184**（Batch 20）；`desens_extract.py` 2,462 → **859** + `desens_scan.py` 1,662（Batch 21）；覆盖率 Batch 22/23：mineru_core 36→92 / detars_cli 33→95 / detars_bridge 52→95 / ocr_review 55→99 / redact_pdf 72→96 / desens_scan 83→90 / desens_extract 78→93 / quickfind_window_reading 73→90；Batch 24：`main_window_tools` 66→**98** / `main_window_shell` 75→**99** / `main_window_desens` 77→**99** / `quickfind_window_search` 82→**100** / `quickfind_window_library` 85→**97**；**整体 80.92 → 89.78%**，棘轮 **overall 89 + 17 模块阈值**；**721 tests / static 181 py / ruff 0 / ≥200 行函数 0 / `except Exception` 441 / 最大文件 1,957**。

## 1. 本 session 提交（按序）

| 批次 | 提交 | 一句话 | 关键行数 | 全量测试 | 覆盖率 | 报告 |
|---|---|---|---|---:|---:|---|
| Batch 20 · 第十刀 | `7b7942b` + `c640f6c`(docs) | `ui_qt/quickfind.py` → 四混入类 `quickfind_window_{shell,library,search,reading}.py`（29/30/23/34 方法）；本体留 `__init__` + CLI 3 函数 + 重导出；契约 `tests/test_qt_quickfind_window_modules.py` | 2,477 → **184** | 557 | 80.92% | `docs/2027-01-01-p2-large-file-split-quickfind-window.md`（CI `53135055824` ✅） |
| Batch 21 · 第十一刀 | `604ade4` | `desens_extract.py` 拆出扫描/清洗层 `desens_scan.py`（85 名 / 1,662 行）；编排层 18 名 + 重导出 85 名；重写 `test_desens_extract_module.py` + 新增 `test_desens_scan_module.py` | 2,462 → **859** | 561 | 80.95% | `docs/2027-01-01-p2-large-file-split-desens-extract-scan.md`（CI `53140262171` ✅） |
| Batch 22 · 覆盖率 | `31c8db0` + `1804491`（门禁白名单） | 4 个新单测 / 67 tests（`test_mineru_core_units` 27 / `test_detars_cli_units` 13 / `test_detars_bridge_units` 19 / `test_ocr_review_units` 8）；棘轮 overall 80→84 + 4 模块阈值；顺修 `ProgressTail._stop` 遮 `Thread._stop()`、两处 `io.open` 未关 | — | **628** | **84.80%** | `docs/2027-01-01-coverage-low-modules.md`（CI `53142132143` ✅；`53141908691` static 红→白名单修） |
| Batch 23 · 覆盖率第二批 | `1177fc6` + `6d1886b`（白名单） | 3 个新单测 / 40 tests（`test_redact_pdf_units` 17 / `test_desens_scan_extract_edges` 14 / `test_qt_quickfind_reading_units` 9）；棘轮 overall 84→86 + 4 新模块阈值（门禁 8→12） | — | **668** | **86.26%** | `docs/2027-01-01-coverage-batch23.md`（CI `53147459902` ✅） |
| Batch 24 · 覆盖率第三批 | `4ead0ea` + `3b2813f`（窗口回收+日期掩码）+ `ea119ac`（UTF-8） | 5 个新单测 / 53 tests（`test_qt_main_window_tools_units` 19 / `shell` 7 / `desens` 12 / `test_qt_quickfind_search_units` 5 / `library` 10）；棘轮 overall 86→89 + 5 新模块阈值（门禁 12→17） | — | **721** | **89.78%** | `docs/2027-01-01-coverage-batch24.md`（`53153027386` 取消 / `53164782456` 1 CI 错 → 修；最终 `53167300834`） |

## 2. 当前结构速查

```
desens 家族（core 门面 148 行）
  desens_rules 546 / desens_report 417 / desens_vocab 228 / desens_verify 398
  desens_output 155 / desens_replace 548
  desens_extract.py  859   抽取编排：页码 / _EntityBag / 四通道 / extract_entities / assign_codes / collect_def_aliases（18 自有名 + 重导出 scan 85 名）
  desens_scan.py    1662   扫描/清洗：Entity + 姓名·机构·地址扫描与清洗（85 名；不 import desens_verify / desens_extract）

quickfind 家族（ui_qt/quickfind.py 184）
  quickfind_window_shell 722 (29) / library 737 (30) / search 442 (23) / reading 527 (34)
  quickfind_util 278 / quickfind_view 422 / quickfind_compare 472
```

- 文件 Top 10（`debt_report.py` 实测）：`quickfind.py` 1,957 → `ui_qt/ocr_review.py` 1,875 → `desens_scan.py` 1,662 → `ui_qt/entity_review.py` 1,525 → `redact_scan.py` 1,450 → `mineru_core.py` 1,245 → `ui_qt/dialogs.py` 1,102 → `main_window_desens.py` 1,054 → `main_window_shell.py` 1,051 → `entity_resolution.py` 979。
- 覆盖率（本地 `--coverage`，721 tests）：整体 **89.78%**；门禁 17 项：overall 89、`secure_store` 90.45 / `review_export` 88.55 / `entity_resolution` 92.15 / `quickfind` 89.94 / `mineru_core` 92.38 / `detars_cli` 95.50 / `detars_bridge` 94.99 / `ocr_review` 99.13 / `redact_pdf` 96.26 / `desens_extract` 92.95 / `desens_scan` 90.46 / `ui_qt/quickfind_window_reading` 89.81 / `ui_qt/quickfind_window_search` 100 / `ui_qt/quickfind_window_library` 97.05 / `ui_qt/main_window_tools` 97.62 / `ui_qt/main_window_shell` 99.63 / `ui_qt/main_window_desens` 99.88。

## 3. 待办（按优先级）

1. **Batch 25 剩余低覆盖**：`ui_qt/quickfind_compare.py` 84% / `ui_qt/tool_window_base.py` 77% / `ui_qt/widgets/{inputs 60, feedback 74, cards 69, buttons 70}` / `ui_qt/app.py` 65% / `desens_rules.py` 75% / `juanjian_app/` 服务层（selfcheck_service 68 / tool_windows 69 / single_instance 76 / detars_service 78）/ 速查混入尾数（reading 90 / shell 91）；做法同 Batch 24：离屏真实控件 + 打桩，或纯函数单测；提升后 `--tighten`。
2. **P3 健壮性**：`except Exception` 441 分类（先 `ui_qt` 前 ~150 条）。
3. **P4 性能**：`tools/perf_bench.py`（启动/解析/检索/脱敏吞吐/内存）+ 测试时长（全量 ~8 min）。
4. **P5 合规/依赖**：法务确认（62 未加载 Qt DLL / LGPL 要约 / MinerU 条款）+ 依赖升级演练。
5. **真实卷宗走查**未跑（全合成数据 + 自动测试）。
6. **未发版**：本轮 3 个代码提交 + 多组 docs 全在 `master`，未打 tag、未改 `version.py`；`O:\release\` 离线包仍是 v0.12.0 基线 `7a4a7ed`。
7. 杂项：仓库根 `user_keep.txt`（gitignored 明文）仍在。

## 4. 本 session 踩坑 / 口径补充

- **敏感门禁 `check_sensitive_content.py --history`**：会扫新增测试文件里的**合成占位**（邮箱 / 手机号等）。本地只跑不带 `--history` 会漏看 → CI `static` 直接红。处理：往 `_ALLOW_EMAIL` / `_ALLOW_PHONE` 加合成值（本 session 补了 `a@example.com` / `13800000000`），或复用已在白名单的值（`test@example.com` / `13800138000`）。**已推提交的旧内容也在历史里**，加白名单比改写历史省事。
- **ResourceWarning 零门禁**：生产代码里 `io.open(...).read()` 不关闭也会被拦（`detars_bridge.run_model` / `detars_cli.main` 写测试时才暴露）→ `with` 块。
- **`threading.Thread` 子类别用 `self._stop = Event()`**：遮住内部 `Thread._stop()`，任何 `join()` 抛 `TypeError: 'Event' object is not callable`（`ProgressTail` 已改 `_stop_evt`）。
- **拆不动就别硬切**：`desens_scan` 的 0–43 与 44–84 段互相引用对方常量/函数（`scan_civil_orgs→_org_left→_skip_paren`、`_strip_org→_ORG_SUFFIX`）→ 无干净割点，先收口 ≤2,000，余额给覆盖率。
- **覆盖率单测桩**：`patch.dict(sys.modules, {"detars_pii": fake})` 注入假 Detector 跑 `run_model` / `detars_cli.main`；假 `pypdfium2` 测 `PdfPageRenderer`；假 psutil 类要带 `NoSuchProcess / AccessDenied / TimeoutExpired / CONN_LISTEN`；子集快速量覆盖率：`COVERAGE_FILE=F:/tmp/.../sub.cov python -m coverage run -m unittest ... && python -m coverage report --include="..."`。
- **假 pdfium 测 redact_pdf**（Batch 23）：`patch.object(R, "pdfium", SimpleNamespace(PdfDocument=...))`；假 `PdfDocument` 同时要能当类（`__new__(cls, path)` 返回源文档/分页 part）和 `PdfDocument.new()`；假 PIL 位图只需 `to_pil/convert/close/save` + 给 `_drawer` 打桩成记录 rectangle；`_erase_watermark_layer` 直接用真 numpy + PIL 小图造灰块/彩色 stubborn/深色正文。
- **Qt 混入直调测试**（Batch 23 `test_qt_quickfind_reading_units.py`）：用 `QuickFindWindow(state_path=tmp)` 真建窗（`MINERU_HOME` 指临时目录 + `activity_log.ENABLED=False`）然后直接调混入方法 + `patch.object(win, ...)`；teardown `win._allow_close=True; win.close()`。`select_hit` 跨页要 ≥ `RESULT_PAGE_SIZE` 条 hits 才会触到 `_render_result_page`。
- **覆盖率阈值 key**：`coverage_thresholds.json` 的 `modules` 键要跟 coverage 归一化路径一致——`ui_qt/...` 带目录前缀且正斜杠（`ui_qt/quickfind_window_reading.py`）；写短名会被判「缺失」。`--tighten` 会把所有已列模块抬到 floor(实际)，小文件（几百 stmts）余量可能 <0.5pt → 人工回调并写进报告理由。
- **Qt 混入灰盒测试坑（Batch 24）**：① `StatusDot` 状态字段是 `_state`（没有 `.state`）；② `_open_selfcheck_dialog` 的 `dlg.exec()` 阻塞 → patch `QtWidgets.QDialog` 为子类覆盖 `exec`（循环 `processEvents()` 等文本出现）；③ 系统托盘用假类替换 `T.QtWidgets.QSystemTrayIcon`（要 `isSystemTrayAvailable` 静态方法、`Trigger/DoubleClick`、`activated.connect`）；④ `select_hit` 会按 `_result_widgets` 渲染整页，测点击/键盘时要么 patch `select_hit`，要么给完整结果 dict；⑤ 测「缺控件属性早退」分支用 `del win.attr` + `try/finally` 恢复；⑥ `_begin_shutdown` 测时也要 patch `threading.Thread` 为同步，并把 `app.setQuitOnLastWindowClosed(True)` 恢复；⑦ `test_runner` 里 `mock.patch.object(win, "方法")` 对 PySide/Qt 窗口实例可行（实例有 `__dict__`），直接 `setattr(win, name, lambda ...)` 也可。
- **Qt 测试窗口回收（Batch 24 血的教训）**：`deleteLater()` 后只调 `QApplication.processEvents()` **不会**处理 `DeferredDelete`（调用栈不在事件循环层级）；隐藏但活着的窗口+整棵控件树会残留 —— 后续 `theme.apply`（`setStyleSheet` 重刷全部 alive 控件）从毫秒变几十秒，38 个测试就能漏 43 个 MainWindow / 224 顶层窗口 / 13k 控件，全量 8min→14min+，CI 跑 34 分钟像卡死。修复：teardown 里 `w.shutdown_now(); w.deleteLater(); QCoreApplication.sendPostedEvents(w, QEvent.DeferredDelete)`（**按窗口定向**）。**别用 `sendPostedEvents(None, DeferredDelete)` 全局 flush** → 会把别处排队待删对象一并删掉，偶发 native crash（0xC0000005）。校验：跑完 `QApplication.instance().topLevelWidgets() == []`。另：`MainWindow` 测试里手动置过 `win._shutdown_done = True` 的窗口，tearDown 的 `shutdown_now()` 会提前返回停不了定时器 → 测完要复位 `_shutdown_done = False`。
- **日期快照**：`test_qt_main_window_split_characterization` 的快照含首页「YYYY年MM月DD日」文案 → 过了零点（本地 GMT+8 到 2027-01-02 00:13、UTC 还是 01-01）必红。已在测试里对 `got` 与 `_expected()` 同时做 `_mask_dates`（`\d{4}年\d{1,2}月\d{1,2}日` → `YYYY年MM月DD日`），夹具不用改。
- 其余口径（隐私、Qt 快照别锁尺寸、混入前提、CI cp1252、临时文件 F 盘）见 `docs/2027-01-01-session-handoff.md §4` 与 `docs/2026-12-31-session-handoff-late.md`。
