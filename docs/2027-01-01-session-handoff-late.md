# 2027-01-01 晚交接（下个 session 先读）—— Batch 20–23

- 时段：2027-01-01 19:39 – 22:0x；上一 session 交接 `docs/2027-01-01-session-handoff.md`（Batch 13–19）；**本文覆盖其待办口径**
- 仓库：`O:\mineru`（GitHub `Benlogos/juanjian`，Public，Apache-2.0）；`version.py` = v0.12.0（本 session 未动）
- 一句话现状：**P2 ② 拆到「大文件全员 ≤2,000」+ 覆盖率两轮攻坚**——`ui_qt/quickfind.py` 2,477 → **184**（Batch 20）；`desens_extract.py` 2,462 → **859** + `desens_scan.py` 1,662（Batch 21）；覆盖率 Batch 22：`mineru_core` 36→92 / `detars_cli` 33→95 / `detars_bridge` 52→95 / `ocr_review` 55→99；Batch 23：`redact_pdf` 72→**96** / `desens_scan` 83→**90** / `desens_extract` 78→**93** / `quickfind_window_reading` 73→**90**；**整体 80.92 → 86.26%**，棘轮 **overall 86 + 12 模块阈值**；**668 tests / static 176 py / ruff 0 / ≥200 行函数 0 / `except Exception` 441 / 最大文件 1,957**。

## 1. 本 session 提交（按序）

| 批次 | 提交 | 一句话 | 关键行数 | 全量测试 | 覆盖率 | 报告 |
|---|---|---|---|---:|---:|---|
| Batch 20 · 第十刀 | `7b7942b` + `c640f6c`(docs) | `ui_qt/quickfind.py` → 四混入类 `quickfind_window_{shell,library,search,reading}.py`（29/30/23/34 方法）；本体留 `__init__` + CLI 3 函数 + 重导出；契约 `tests/test_qt_quickfind_window_modules.py` | 2,477 → **184** | 557 | 80.92% | `docs/2027-01-01-p2-large-file-split-quickfind-window.md`（CI `53135055824` ✅） |
| Batch 21 · 第十一刀 | `604ade4` | `desens_extract.py` 拆出扫描/清洗层 `desens_scan.py`（85 名 / 1,662 行）；编排层 18 名 + 重导出 85 名；重写 `test_desens_extract_module.py` + 新增 `test_desens_scan_module.py` | 2,462 → **859** | 561 | 80.95% | `docs/2027-01-01-p2-large-file-split-desens-extract-scan.md`（CI `53140262171` ✅） |
| Batch 22 · 覆盖率 | `31c8db0` + `1804491`（门禁白名单） | 4 个新单测 / 67 tests（`test_mineru_core_units` 27 / `test_detars_cli_units` 13 / `test_detars_bridge_units` 19 / `test_ocr_review_units` 8）；棘轮 overall 80→84 + 4 模块阈值；顺修 `ProgressTail._stop` 遮 `Thread._stop()`、两处 `io.open` 未关 | — | **628** | **84.80%** | `docs/2027-01-01-coverage-low-modules.md`（CI `53142132143` ✅；`53141908691` static 红→白名单修） |
| Batch 23 · 覆盖率第二批 | `1177fc6` | 3 个新单测 / 40 tests（`test_redact_pdf_units` 17 / `test_desens_scan_extract_edges` 14 / `test_qt_quickfind_reading_units` 9）；棘轮 overall 84→86 + 4 新模块阈值（门禁 8→12） | — | **668** | **86.26%** | `docs/2027-01-01-coverage-batch23.md`（CI `53147201602`） |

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
- 覆盖率（本地 `--coverage`，668 tests）：整体 **86.26%**；门禁 12 项：overall 86、`secure_store` 90.45 / `review_export` 88.55 / `entity_resolution` 92.15 / `quickfind` 89.94 / `mineru_core` 92.38 / `detars_cli` 95.50 / `detars_bridge` 94.99 / `ocr_review` 99.13 / `redact_pdf` 96.26 / `desens_extract` 92.95 / `desens_scan` 90.46 / `ui_qt/quickfind_window_reading` 89.81。

## 3. 待办（按优先级）

1. **Batch 24 剩余低覆盖模块**：`ui_qt/main_window_tools.py` **66%** / `ui_qt/main_window_shell.py` **75%** / `ui_qt/main_window_desens.py` **77%** / `ui_qt/quickfind_window_search.py` **82%** / `ui_qt/quickfind_window_library.py` **85%**。做法：仿 Batch 23 `tests/test_qt_quickfind_reading_units.py`——在真实 `QuickFindWindow` / `MainWindow` 上 patch 对话框与引擎，直接调方法覆盖守卫/降级/出错分支；提升后 `coverage_gate.py --tighten`。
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
- 其余口径（隐私、Qt 快照别锁尺寸、混入前提、CI cp1252、临时文件 F 盘）见 `docs/2027-01-01-session-handoff.md §4` 与 `docs/2026-12-31-session-handoff-late.md`。
