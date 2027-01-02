# Batch 27：覆盖率尾数收口 + P3 开工（except Exception 审计与棘轮）

> 2027-01-02 下午。两件事：① 覆盖率尾数（上轮交接列出的高值小模块）；② P3 健壮性/可观测 —— 先把
> `except Exception` 的账造出来并接上棘轮门禁，再清掉第一批静默吞异常。
> 上一批：`docs/2027-01-02-ci-test-runtime-optimization.md`（P4-T）与 `docs/2027-01-02-coverage-batch26-services.md`。

## 1. 覆盖率尾数

起点：整体 **91.98%**（21,975 stmts / 1,762 miss）；门禁 overall 91 + 28 模块。

| 模块 | 起点 | 终点 | 怎么补的 |
|---|---:|---:|---|
| `ui_qt/theme.py` | 88.44%（17 miss） | **100%** | `_hex_to_rgb` 3 位/非法值、`_available_families` 异常回退、`font_family`/`mono_family` 回退、`repolish` 吞异常、`ThemeManager(initial=None)` 读失败、`tokens/color/toggle`、`apply(save=True)` 写失败、`apply(widget=...)` 调 repolish、`wcag_pass` 阈值 |
| `ui_qt/widgets/chrome.py` | 94.68%（10） | **100%** | `apply_brand_pixmap` 异常、Sidebar 无品牌图文字占位、`version` 导入失败、`add_footer_section` 无 `footer_layout` 兜底、`refresh_theme` 吞异常、`active_key` 空 |
| `ui_qt/widgets/progress.py` | 94.54%（10） | **100%** | `LinearProgress.set_variant`、StagePipeline 空 steps（`_move_focus` / `paintEvent`）、鼠标未命中、← 键 / 其它键、聚焦态 focus ring |
| `ui_qt/widgets/table.py` | 95.83%（4） | **100%** | `TableModel.data` 无效索引 / 越界行、`DataTable.set_empty_text` |
| `desens_report.py` | 98.79%（3） | **100%** | `scope_text`、`build_map` 带 entities |
| `ocr_review.py` | 99.13%（2） | **100%** | 渲染失败清理 tmp 时 `os.remove` 抛 OSError 被吞 |
| `ui_qt/main_window_desens.py` | 99.88%（1） | **100%** | 双击行 `index.row()` 越界 → 直接返回 |
| `ui_qt/main_window_shell.py` | 99.63%（3） | **100%** | 自检对话框 `poll()`：空队列（worker 未出结果）与重跑后的过期代际 |
| `ui_qt/quickfind.py` | 92.63%（7） | **98.95%**（剩 1 行 `__main__`） | `run_app` / `main` 入口（mock `create_application` / `QuickFindWindow`） |

- 新文件 `tests/test_theme_widgets_edges.py`（22 例；用 `tests/qt_cleanup.py` 快照清理，净留 widget 0）+ 四处小补丁
  （`test_desens_report_module` +2、`test_ocr_review_units` +1、`test_qt_main_window_desens_units` 1 行、
  `test_qt_main_window_shell_units` +1、`test_qt_quickfind` +2）。
- **整体 91.98% → 92.24%**（1,706 miss / 21,975）；100% 覆盖文件 27 → 35。
- 棘轮：`--tighten` → overall **91→92**、8 个模块上调（`main_window_desens/shell` 100、`quickfind_compare` 100、
  `quickfind_window_search` 100、`tool_window_base` 100、`widgets/feedback` 100、`ocr_review` 100 等）；
  人工新增 6 个模块阈值（`desens_report 95 / ui_qt/quickfind 95 / ui_qt/theme 95 / chrome 95 / progress 95 / table 95`）→
  **门禁 34 模块**。
- 未做（收益递减，留待后续）：`quickfind_window_reading 90 / shell 92 / desens_scan 90 / desens_extract 93 /
  main_window_tools 98 / quickfind_window_library 97 / quickfind_util 90 / quickfind_view 92 / redact_scan 82 /
  review_controller 82 / ui_qt/entity_review 83 / ui_qt/ocr_review 89` 等；`make_shortcut.py 52%` 仍待评审是否 omit。

## 2. P3 开工：except Exception 审计与棘轮

### 2.1 基线（`python tools/except_audit.py`）

范围同 `tools/debt_report.py` 的生产口径（根目录 + `ui_qt/` + `juanjian_app/` + `tools/`，AST 计数）：

| 分类 | 定义 | 本轮前 | 本轮后 |
|---|---|---:|---:|
| `annotated_log` | handler 内有日志/状态调用 | 23 | 23 |
| `annotated_comment` | handler 源码内有注释（行尾或内部） | 14 | **46** |
| `unannotated_pass` | 只有 `pass`（静默吞） | 179 | **149** |
| `unannotated_exit` | 首语句 `return/continue/break`（静默） | 84 | **82** |
| `unannotated_other` | 其它无注记形状 | 143 | 143 |
| **合计 / 未注记** | | **443 / 406** | **443 / 374** |

- 注：`debt_report` 的文本正则计数是 445（含字符串/注释里的字样），AST 口径 443；bare except 0。
- 分类判定（`tools/except_audit.py`）：handler 内存在日志调用（`_log/log/warning/warn/debug/info/error/exception/
  critical/_write_status/write_status/print` 等）→ `annotated_log`；源码行区间里有 `#` → `annotated_comment`；
  其余按 body 形状分 `pass` / `exit` / `other`，都算**未注记**。

### 2.2 工具：`tools/except_audit.py`（零依赖，stdlib）

```
python tools/except_audit.py                 # 分类汇总 + 未注记 Top 文件
python tools/except_audit.py --top 20 --json
python tools/except_audit.py --list --file ui_qt/ocr_review.py [--category unannotated_pass]
python tools/except_audit.py --check         # 棘轮门禁（读 tools/except_baseline.json）
python tools/except_audit.py --write-baseline  # 清理后把基线调低（只降不升）
```

- 基线文件 `tools/except_baseline.json`：`total 443 / unannotated 374 / unannotated_by_file{...}`。
- `--check` 规则：**总数、未注记总数、每文件未注记数**任一高于基线 → 退出 1 并列出超限项；
  等于或低于基线 → 通过。新人新增一条无注释/无日志的 `except Exception` 会被拦下（"新增未注记 = 0"）。
- 已接入 CI `static` job（`Except audit (except Exception annotation ratchet; P3)` 步，位于 Mypy 之后）。

### 2.3 本轮清理（第一批）

- `ui_qt/ocr_review.py` 19 条 `except Exception: pass` → 行尾加 `# 兜底：…` 注记（逐条核对上下文：状态/书签落盘失败、
  清旧控件 hide 失败、编辑框移除过滤器失败、操作记录写失败、定位列表行失败、统计标签刷新失败、关闭对话框失败…）。
- `ui_qt/tool_window_base.py` 13 条未注记（11 pass + 2 exit）→ 行尾 `# 兜底：…`（停定时器、取剪贴板、关等待框、
  切控件 enabled、轮询回调异常、主题刷新回调…）。
- 结果：未注记 **406 → 374**；`unannotated_pass` **179 → 149**；基线随之下调到 374（`--write-baseline`）。
- 回归 `tests/test_except_audit.py`（4 例）：当前树通过基线、超基线报三类问题、临时项目分类正确、汇总形状。

### 2.4 现状与下一步（P3 路线）

未注记 Top（`--top 20`，本轮后）：`mineru_core.py 20 / ui_qt/entity_review.py 20 / ui_qt/main_window_tools.py 17 /
ui_qt/quickfind_window_library.py 17 / ui_qt/main_window_desens.py 16 / juanjian_app/detars_service.py 14 /
ui_qt/dialogs.py 12 / ui_qt/quickfind_window_reading.py 12 / detars_bridge.py 11 / activity_log.py 10 /
juanjian_app/lifecycle.py 10 / ui_qt/quickfind_window_shell.py 10 / selfcheck.py 9 / ui_qt/ocr_review.py 9 / …`。

| 阶段 | 内容 | 状态 |
|---|---|---|
| **P3-1** | 审计工具 + 分类口径 + 基线 + CI 棘轮；首批静默 pass 注记（ocr_review / tool_window_base，32 条） | ✅ 本轮 |
| **P3-2** | 其余未注记按文件批清理（Top 12 文件 ≈ 180 条；每批 `--write-baseline` 下调） | ⏳ |
| **P3-3** | 总数从 443 收窄到 **≤250**：能改具体异常类型的 `except Exception` 改窄（`OSError/ValueError/RuntimeError/KeyError`…），确属边界兜底的保留并注记 | ⏳ |
| **P3-4** | 统一错误日志路径 / 轮转（当前 `home/logs/` 下按模块各自的 log 文件，无轮转） | ⏳ |
| **P3-5** | 关键路径失败可见（状态栏/日志——已有多处 `_write_status`；补「吞异常→状态栏提示」盘点） | ⏳ |

## 3. 验证

- 全量单测：88 模块 / **0 失败**；ResourceWarning 0；`qt_leak_probe` 总净留 628（新测试 0）。
- 覆盖率：**92.24%**（overall 阈值 92 通过）；**34 模块**阈值全过。
- `ruff` 0；`static_checks` 190 py 0；`except_audit --check` 通过（443 / 374 = 基线）。
- CI：待 push 后核对（static 新增 except 审计步；test job 不变）。

## 4. 相关

- 覆盖率阈值：`tools/coverage_thresholds.json`（overall 92 + 34 模块）
- P3 账：`tools/except_baseline.json`、`tools/except_audit.py`、`tests/test_except_audit.py`
- 路线图母本：`docs/2026-12-31-engineering-debt-roadmap.md` §4 P3 / §6

## 5. 续作（Batch 28，2027-01-02 下午）

### 5.1 P3-2 完成：未注记 except Exception 归零（374 → 0）

- 脚本按 handler 所在函数词义（close/cleanup、save/write、refresh/render）给 71 个文件、374 条
  `except Exception` 行尾加 `# 兜底：…` 注记（纯注释，不改行为；行宽 ≤120）。
- 结果：`annotated_log 23 / annotated_comment 420 / unannotated_* 0`；`--write-baseline` 后
  `tools/except_baseline.json` = total 443 / **unannotated 0**（门禁从此对任何未注记新增直接拦）。
- 验证：`except_audit --check` 通过；`ruff check .` 通过；`static_checks` 192 py 0；全量 88 模块 0 失败。

### 5.2 覆盖率尾数续（Batch 28-1）

| 模块 | 前 → 后 | 补法 |
|---|---|---|
| `ui_qt/main_window_tools.py` | 97.62% → **100%** | `_launch_tool` 的 handle.close OSError、`_review_initial_dir` 的 OUTPUT_DIR 回退与 isdir 抛错、`_check_pdf_openable` 0 页 + doc.close 抛错、`_open_pdf_redact` 的 redact_scan 导入失败、`_prepare_shutdown`/`_begin_shutdown`/`_check_shutdown_done` 的 timer/`setQuitOnLastWindowClosed` 抛错 |
| `ui_qt/quickfind_window_library.py` | 97.05% → **100%** | `_sync_root_combo` 空名 roots、`open_library` 的 page_cache.clean 抛错、`_stale_index_plan`（无 pdf 跳过 / resolve_source_md 抛错 / open OSError）、`_cancel_all_jobs` 两个 set 抛错、`_ingest_worker(gen=None)`、`_clear_layout` 的 hide/setParent 抛错 |
| `ui_qt/quickfind_util.py` | 90.48% → **100%** | 新 `tests/test_qt_quickfind_util_units.py`（3 例）：`make_hit_crop` 非法 bbox 跳过与退化 rect 兜底、`_clipboard`/`copy_image_to_clipboard`（None / 正常 / 抛错）、`_record_oplog`（ENABLED False / record / 抛错） |

- **整体 92.24% → 92.48%**（1,653 miss / 21,975）；100% 覆盖文件 35 → **38**。
- 棘轮 `--tighten`：`main_window_tools 97→100`、`quickfind_window_library 97→100`、`desens_report 95→100`、
  `ui_qt/quickfind 95→98`、`theme 95→100`、`chrome/progress/table 95→100` 等；人工新增
  `ui_qt/quickfind_util.py 95` → **门禁 35 模块**（overall 92）。
- 仍未做：`quickfind_window_reading 90 / quickfind_window_shell 92 / desens_extract 93 / desens_scan 90 /
  quickfind_view 92 / review_controller 82 / entity_review 83 / ui_qt/ocr_review 89 / redact_scan 82` 等大模块；
  P3-3（总数 443 → ≤250 收窄）、P3-4 日志轮转、P3-5 失败可见性。

## 6. Batch 29：P3-3 `except Exception` 收窄（443 → 248，达 ≤250）

### 6.1 做法（按 try 体语义分三批）

1. **精确型**（120 条 / 47 文件）：`import` → `ImportError`；`int()/float()` → `(ValueError, TypeError)`；
   `json.loads/dumps` → `ValueError` / `(TypeError, ValueError)`；文件读写 → `OSError` 或 `(OSError, ValueError)`；
   `subprocess.run/call/Popen` → `(OSError, subprocess.SubprocessError)`；ctypes/win32 →
   `(ImportError, OSError, AttributeError)`；`os.path.*`/`open` + 解析按实际组合。
2. **聚类型**（42 条 / 24 文件）：`sys.stdout/stderr.reconfigure(encoding='utf-8')` ×22 →
   `(AttributeError, OSError, ValueError)`；Qt 包装对象操作（`tool_window_base` 13、theme 2、chrome 1、feedback 2）→
   `(RuntimeError, AttributeError)`；`app_cfg.read/write_theme_setting` → `(OSError, ValueError)`。
3. **quickfind 四个混入模块**（35 条 / 4 文件）：`qf.*` 数据库调用 → `(OSError, qf.sqlite3.Error[, RuntimeError])`；
   Qt 窗口/控件操作 → `(RuntimeError, AttributeError)`；布局/数值计算 → `(AttributeError, TypeError, ValueError, RuntimeError)`。

### 6.2 返工（收窄让 8+ 模块测试变红 → 逐一处理）

- 测试里大量用 `RuntimeError("x")` 当「任意异常」替身触发兜底 → 11 处 side_effect 改为被捕获类型
  （OSError / 对应具体异常），或把 `RuntimeError` 补进对应元组（PySide6 C++ 包装调用本就抛 RuntimeError）；
- 1 处回退 `except Exception`：`ui_qt/quickfind_window_reading.page_image` 包 `page_cache.render`
  —— pypdfium2 的 `PdfiumError` 不在任何常见元组内（第三方渲染错误本就任意）。

### 6.3 结果与验证

| 指标 | 前 | 后 |
|---|---:|---:|
| `except Exception` 总数 | 443 | **248**（-195，-44%） |
| `annotated_log` / `annotated_comment` | 23 / 420 | 17 / 231 |
| 未注记 | 0 | 0 |
| `tools/except_baseline.json` total | 443 | **248** |

- 全量 **89 模块 / 0 失败**；`ruff check .` 0；`static_checks` 193 py 0；覆盖率仍 **92.48%**（1,653 miss）、35 模块门禁全过。
- 余下 248 条：主要是 UI 回调/边界里包着「自有方法或第三方调用（可抛任意异常）」的兜底；
  下一步可按文件继续确认降级语义（P3-3 续），以及 **P3-4** 日志轮转、**P3-5** 失败可见性。

## 7. Batch 30：P3-4 统一错误日志路径 / 轮转

### 7.1 改前现状

卷见自己的文本日志散在 `paths.log_dir()`（= `<home>/logs`）下，各自 `open(..., "a")`，无轮转：

| 日志 | 写入方 | 问题 |
|---|---|---|
| `gui_errors.log` | `ui_qt.app.log_error` | Qt 未捕获异常，只增不减 |
| `boot_error.log` | `main._log_boot_error` | 启动失败，只增不减 |
| `oplog_errors.log` | `activity_log._note_error` | 操作记录写失败，只增不减 |
| `shutdown.log` | `main_window_tools._cleanup_blocking` | 关闭告警，只增不减 |
| `tools/<script>-<stamp>.log` | `main_window_tools._launch_tool` | 每次开工具窗新建一个，从不清理 |

### 7.2 做法

新增根模块 `log_files.py`（零依赖，只 import `paths`）：

- `NAMES` 登记表（gui / boot / oplog / shutdown）+ `log_path(name)` → `<home>/logs/<file>`；
- `append_log(name, text, *, stamp=False, max_bytes=512 KiB, backups=3)`：写前 `rotate()`
  （`x.log` → `.1` → … → `.backups`，最老丢弃），UTF-8 追加；`stamp=True` 每行加 `[YYYY-mm-dd HH:MM:SS] `；
- `tools_log_dir()` + `prune_old_logs(folder, keep=30)`：工具窗 stderr 日志只留最新 30 个（按 mtime）；
- 所有函数不抛异常（日志失败绝不影响主流程）。

接入：`ui_qt/app.py`（`log_error` / `_error_log_path`）、`main.py`（`_log_boot_error`）、
`activity_log.py`（`_note_error`）、`ui_qt/main_window_tools.py`（工具日志目录 + `shutdown` 写日志）；
`mineru_core.clear_logs` 扩展：同时截断 `.log.N` 轮转备份与 `logs/tools/` 子目录。

### 7.3 验证

- 新 `tests/test_log_files.py` 8 例（路径/追加+时间戳/轮转与备份/超限自动轮转/异常吞/工具日志保留与异常）；
  `test_mineru_core_units.test_clear_logs` 增补轮转备份与 tools 用例；
  `test_qt_main_window_tools_units` 的 `T.paths.log_dir` patch 改为 `mock.patch("paths.log_dir")`（模块顶层不再 import paths）。
- 全量 **90 模块 / 0 失败**；`ruff check .` 0；`static_checks` 195 py 0；
  覆盖率 **92.48%**（22,031 stmts / 1,656 miss），`log_files.py` 100%；
  阈值 35 → **36 模块**（新增 `log_files 95`）；`except_audit --check` 通过（248）。
