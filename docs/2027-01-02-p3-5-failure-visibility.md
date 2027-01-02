# P3-5 关键路径失败可见（Batch 38，2027-01-02）：P3 健壮性/可观测收口

- 日期：2027-01-02 傍晚
- 前置：`docs/2027-01-02-coverage-tail-and-p3-except-audit.md`（P3-1～P3-4 已做）、`docs/2027-01-02-ci-test-runtime-handoff.md`（待办「P3-5 关键路径失败可见」）
- 一句话：P3-5 落地——盘点全部 **248** 条 `except Exception`（未注记 0）里的用户可见关键路径，把 **9 处「失败被吞、用户以为成功/没发生过」** 接上可见出口（状态栏 / 对话框 / 命令面板 / `gui_errors.log` / `oplog_errors.log`）；新增 1 个测试文件 + 4 处测试补断言（**+5 tests → 1,036**），全量 `--jobs 4` **39.5s** 全绿、覆盖率 **97.10%**（44 模块门禁全过）、`except Exception` 总数仍 **248**（`annotated_log` 17→26）。**P3（① 异常分类收窄 ≤250 ✅、② 统一日志轮转 ✅、③ 关键路径失败可见 ✅）三项验收全部达成。**

## 1. 关键路径可见性矩阵

口径：**用户发起/期待结果的操作失败时，必须能在「状态栏 / 对话框 / 命令面板 / 日志文件」至少一处看到**；纯界面修饰、UI 即将销毁的控件清理、每 100ms 轮询里的防御性兜底保持静默但须有 `# 兜底：…` 注记。

### 1.1 本轮补齐（之前静默，现在可见）

| # | 关键路径 | 之前的静默点 | 现在怎么可见 | 测试 |
|---|---|---|---|---|
| 1 | 解析完成写操作记录 | `main_window_tools._drain_parse` 包 `oplog.record` 的 `except Exception: pass` | `oplog.note_error("操作记录写入失败（解析）：…")` → `LAST_ERROR` + `oplog_errors.log` | 覆盖率走通该分支（`main_window_tools` 100%） |
| 2 | 脱敏完成写操作记录 | `main_window_desens._drain_desens` 的 `oplog.record` 兜底 | `oplog.note_error("…（脱敏）…")` | 同上（`main_window_desens` 99%+） |
| 3 | OCR 校阅 / 主体复核 / 卷宗速查 写操作记录 | `ocr_review._record_oplog`、`entity_review._record_oplog`、`quickfind_util._record_oplog` 的 `pass` | 三处均 `oplog.note_error("…（OCR校阅/主体复核/kind）…")` | `test_qt_entity_review_units::test_record_oplog…`（强制 `record` 抛错）、`test_qt_ocr_review_units::test_record_oplog…`、`test_qt_quickfind_tail_units` |
| 4 | 打开「操作记录」页读取记录 | `HistoryView.reload` 捕获异常 → `records=[]` → 显示「共 0 条」像"没有记录"；`activity_log._read_all` 的 `(OSError, ValueError)` 静默返回 `[]` | `_read_all` 失败记 `_note_error("读取操作记录失败：…")`；`reload` 捕获异常后计数标签显示 **「读取失败」**、详情区写明原因并指路 `oplog_errors.log`（不再回退「共 0 条」/空态文案） | 新增 `test_qt_phase4::test_history_view_load_failure_is_visible`；`test_p3_visibility_units::test_read_failure_is_noted_and_returns_empty` |
| 5 | 主窗保存/恢复工作现场、保存窗口尺寸 | `MainWindow._save_state`（`except Exception: pass`）、`_restore_state`/`_save_window_size`（窄捕获后 `pass`） | 均写 `gui_errors.log`（带时间戳）：`[工作现场] 保存失败` / `[工作现场] 恢复失败，按空现场启动` / `[窗口尺寸] 保存失败` | 扩展 `test_qt_main_window_shell_units::test_save_state_and_window_size_failures_logged` |
| 6 | 速查窗保存/读取界面状态 | `QuickFindWindowShellMixin._save_state` / `_load_state` 失败静默 | 均写 `gui_errors.log`：`[速查状态] 保存失败` / `[速查状态] 读取失败，使用默认布局` | 扩展 `test_qt_quickfind_tail_units::test_shell_state_load_save_and_schedule_edges` |
| 7 | 读取手工清单 `user_keep.txt`（逐条点名保留/替换/隐去） | `manual_rules.load_rules` 异常 → 静默 `[]`（清单失效会让脱敏漏项却毫无提示）；文件不存在仍静默（正常） | 异常写 `gui_errors.log`：`[手工清单] 读取失败，按空清单继续`；文件不存在不写日志 | 扩展 `test_app_services_edges::test_load_save_convert_failures`（异常必留痕 / 缺席不误报） |
| 8 | 命令面板 Ctrl+K 正文检索 | `palette_search.search_worker` 异常 → `hits=[]`，面板像"没有命中"；`search_worker` 与消费端 `drain_search` 无区分 | `search_worker` 写 `gui_errors.log` 并回传一条 `{"error": "类型: 消息"}` 伪命中；`main_window_shell.drain_search` 把它渲染成命令面板里的显式条目 **「正文检索失败：…」**（无回调，不误导可打开） | 扩展 `test_app_services_edges::test_search_text_limit_and_worker_error`、`test_qt_main_window_shell_units::test_bind_palette_search_and_show_palette` |
| 9 | 速查校正稿保存后刷新命中列表 | `quickfind_window_reading.save_reading_edits` 保存+重建索引成功后 `run_search` 异常被 `pass`，状态栏仍只显示「已保存…」 | 状态栏明确写「已保存到校正稿并重建索引；刷新结果列表失败：…」+ `gui_errors.log` | 扩展 `test_qt_quickfind_tail_units::test_reading_save_edit_corrected_path_and_write_index_errors` |

配套机制：

- `activity_log.note_error(message)` 新增为**公共上报口**（原 `_note_error` 只内部用）：更新 `last_error()` + `log_files.append_log("oplog", …)`（轮转），不抛异常。五处 UI 旁路写入统一走它，不再各自 `pass`。
- `tools/except_audit.py` 的「有日志」判定 `LOG_ATTRS` 增补 `note_error` / `append_log`——以后用这两个口子留痕的 handler 会被直接归为 `annotated_log`，不会误判；`--check` 口径不变（248 / 0）。
- 手工清单读取失败写 `gui_errors.log` 时 `juanjian_app/manual_rules.py` 导入 `log_files`（根模块，只依赖 `paths`，无环）；`ui_qt/main_window.py`、`quickfind_window_shell.py`、`quickfind_window_reading.py` 同理；`tests/test_qt_quickfind_window_modules.py` 的混入 import 白名单同步加 `log_files`（契约测试照旧）。

### 1.2 已可见、本轮只核对不改（10 类）

| 关键路径 | 现有出口 |
|---|---|
| 解析/脱敏/打码/模型候选/主体复核 worker 失败 | 队列事件 → 状态栏/日志面板（`解析异常`/`脱敏失败`/`扫描失败`…） |
| 预览/导出/复核打开文件 worker 异常 | `events.put(("error", …))` → 弹窗/状态栏 |
| OCR 保存失败关窗 | `ModalDialog.confirm("保存失败，仍要关闭吗？")` |
| 隐私开关 / 输出目录 / user_keep 加密切换失败 | 对话框内红字提示 + 开关回滚 |
| 操作记录导出 / 删除 / 清空失败 | `statusMessage` / 对话框确认 + 失败文案 |
| 历史页导出失败 | `statusMessage.emit("导出失败：…")` |
| 原页渲染失败（速查/对比窗） | 页图占位 + caption「原页渲染失败…」、复制截图状态栏提示 |
| 工具窗启动失败 | 日志面板 `启动%s失败` + 状态栏（`_launch_tool` 返回 None） |
| 关闭告警（工具窗未响应/停引擎出错） | `shutdown.log` + 关闭流程提示 |
| 规则编辑器 / 预览应用失败、PDF 打码失败 | 弹窗/状态标签可见 |

### 1.3 保持静默但注记的非关键兜底（抽例）

- 主题重绘/图标刷新（`_apply_theme_icons`、各 `refresh_theme`）、旧对话框即将销毁的 `close()`、`hide()`/`removeEventFilter` 清理、滚动条/布局数值防御；
- 每 100ms 轮询里的外层兜底（`_poll` 包 `poll_windows`）、`QTimer.start` 参数清理、`single_instance` 同名互斥体 `CloseHandle` 失败；
- 后台线程收尾（`reader` 的 `proc.wait` 失败置 -1、`on_closed` 回调失败仍算子进程结束）；
- 解析/脱敏/扫描等模块的 `Detars`、`ctypes`、`pypdfium2` 等第三方奇葩异常边界（已在 P3-3 收窄到具体类型或保留 `Exception` 注明理由）。
- 这些均带 `# 兜底：…` 注记（`except_audit` 未注记 0）；判断标准：**失败后果只是"这次界面刷新慢了/少了点润色"或"对象本来就不可用了"，不会让用户误信操作成功或数据已保存。**

## 2. 改动文件

| 文件 | 改动 |
|---|---|
| `activity_log.py` | 新增公共 `note_error()`；`_read_all` 读取异常记 `_note_error("读取操作记录失败：…")` |
| `ui_qt/history_view.py` | `reload()` 记录加载异常 → 计数标签「读取失败」+ 详情说明（含 `oplog_errors.log` 指路） |
| `ui_qt/entity_review.py`、`ui_qt/ocr_review.py`、`ui_qt/quickfind_util.py`、`ui_qt/main_window_tools.py`、`ui_qt/main_window_desens.py` | 5 处 `oplog.record` 外层兜底由 `pass` 改为 `oplog.note_error(...)` |
| `ui_qt/main_window.py` | `import log_files`；`_save_state` / `_restore_state` / `_save_window_size` 失败写 `gui_errors.log` |
| `ui_qt/quickfind_window_shell.py` | `import log_files`；`_save_state` / `_load_state` 失败写 `gui_errors.log` |
| `ui_qt/quickfind_window_reading.py` | `import log_files`；保存校正稿后 `run_search` 失败 → 状态栏显式说明 + gui 日志 |
| `juanjian_app/manual_rules.py` | `import log_files`；`load_rules` 异常写 `gui_errors.log`（缺席仍静默） |
| `juanjian_app/palette_search.py` | `search_worker` 异常 → gui 日志 + `{"error": …}` 伪命中 |
| `ui_qt/main_window_shell.py` | `drain_search` 把 `error` 项渲染成「正文检索失败：…」附加项 |
| `tools/except_audit.py` | `LOG_ATTRS` 增补 `note_error` / `append_log` |
| `tools/check_sensitive_content.py` | `_ALLOW_CARD` 补 2 个合成占位（Batch 31–37 单测里的 17/19 位数字串 `12345678901234567` / `6234567890123456789`，本轮 `--history` 门禁告警后按口径放行） |
| `tests/test_p3_visibility_units.py`（新，2）、`tests/test_except_audit.py`（+1）、`tests/test_qt_phase4.py`（+1）、`tests/test_qt_main_window_shell_units.py`（+1）、`tests/test_qt_quickfind_window_modules.py`（白名单 +log_files）、`tests/test_qt_quickfind_tail_units.py`、`tests/test_app_services_edges.py` | 新增/更新断言 |

## 3. 验证（用上新 CI 优化后的工具链）

| 项 | 命令 | 结果 |
|---|---|---|
| 并行全量 | `python tools/test_runner.py --jobs 4` | **101 模块 / 0 失败 / 0 超时 / 墙钟 39.5s**（一次 43.2s）；widget 泄漏 max 159 / 合计 645 |
| 覆盖率 + 泄漏门禁 | `python tools/test_runner.py --coverage --jobs 4 --leak-threshold 200` | **55.0s** 通过；合并 92 文件；widget max 158 / 合计 633 ≤ 200；`coverage_gate --show`：**整体 97.10% ≥ 97%，44 模块全达标** |
| 改动模块覆盖 | `coverage report --include=…` | `quickfind_window_shell` / `quickfind_window_reading` / `palette_search` / `manual_rules` / `except_audit` 等 100%；`main_window.py` 91%、`history_view.py` 90%、`activity_log.py` 88%（剩余均为本轮未动旧行） |
| 异常审计 | `python tools/except_audit.py --check` | 通过：`except Exception` **248**（基线 248）；未注记 **0**；分类 `annotated_log 26 / annotated_comment 222`（原 17 / 231） |
| 静态 | `tools/static_checks.py` / `ruff check .` / `mypy`（15 模块） | 206 py / 0；ruff 0；mypy 0 |
| 规模 | `tools/debt_report.py` | 生产 103 文件 39,427 行；测试 **102 文件 / 31,879 行 / 1,036 测试函数**；`except Exception` 263（文本口径，AST 248）；≥200 行函数 0 |
| CI（run `53287161940`，提交 `c9decdd`） | push 后 | **success**：static 41s（static_checks 206 py / 0、except_audit 248 / 0、敏感门禁 0 项）、test **2m48s**（`--jobs 4` 墙钟 67.5s、widget max 158 / 632 ≤ 200、`coverage_gate` 整体 97.09% ≥ 97%、44 模块全达标）；顺带把并行会话 58a40ef 的 static 红（两个合成卡号串未进白名单）一并修绿 |

### 3.1 并行会话 CI 优化在本轮的实际帮助（实测）

| 动作 | 优化前（本 session 上午） | 优化后（本轮实测） | 倍率 |
|---|---|---|---|
| 单进程全量 + coverage（`--coverage`） | **582.8s**（762 tests） | — | — |
| `--jobs 4` 全量（无覆盖率） | — | **39.5–43.2s**（101 模块 / 1,036 tests） | — |
| `--coverage --jobs 4 --leak-threshold 200` | — | **54.9–56.3s** | 较单进程+coverage **≈10.5×** |
| Qt widget 泄漏检查 | 单独跑一遍全模块（CI 101s） | 合并在同一趟单测子进程里（本轮 0 额外时间，阈值 200 门禁随单测一起过） | — |
| 单次 P3 改动迭代（改→全量→覆盖率） | 每次 10 分钟，一个 session 只能跑 3–4 轮 | 每次 **<1 分钟**，本轮跑了 **5 轮**全量（含覆盖率） | — |

- 本地关键命令：`tools/test_runner.py --coverage --jobs 4 --leak-threshold 200`（coverage 装在隔离目录时加 `PYTHONPATH=…/site`）；`tools/coverage_gate.py --show`。
- 小提示：`F:/tmp/workbuddy/p3/site`（并行会话隔离装的 coverage）仍可用；`python -m ruff` 在该 site 下找不到 CLI，用 `F:/tmp/workbuddy/p3/ruffsite/bin/ruff.exe check .` 即可。`tools/except_audit.py`、`tools/coverage_gate.py` 的 `sys.executable` 子进程调用不受隔离 `PYTHONPATH` 影响（本机需带 `PYTHONPATH` 才能 `import coverage`）。

## 4. P3 收口对照（路线图 §3 P3 验收）

| P3 项 | 验收 | 状态 |
|---|---|---|
| ① `except Exception` 分类 | 423 → ≤250；无静默 `pass`（豁免须注记） | ✅ **248**（-175 / -41%）；未注记 0；`annotated_log 26 / annotated_comment 222`；CI `except_audit --check` 棘轮 |
| ② 统一错误日志路径/轮转 | 统一路径 + 轮转 | ✅ `log_files.py`（gui/boot/oplog/shutdown + 工具日志保留 30 份）；4 写入方已接入（P3-4） |
| ③ 关键路径失败可见 | 状态栏/日志 | ✅ 本报告 §1：9 处补齐 + 10 类既有可见核对 + 静默非关键兜底注记清单 |

## 5. 后续（Batch 39 候选）

1. **覆盖率尾数（低收益，可选）**：`quickfind_window_reading 90 / shell 90+` 已提；当前整体 97.10% / 44 门禁，剩 `review_export 88`、`secure_store 90` 等旧阈值；`make_shortcut.py 52%` 评审 omit。
2. **P4 性能**：`tools/perf_bench.py`（启动 / 解析 / 检索 / 脱敏吞吐 / 内存）+ 基线记录——P4-T 测试时长已由 CI 优化完成（CI 单测 ~70s → test job ~4–5min）。
3. **P5 合规/依赖**：法务确认（62 未加载 Qt DLL / LGPL 要约至 2029-12-30 / MinerU 条款）+ 依赖升级演练。
4. **真实卷宗走查**未跑；**未发版**（`master` 自 v0.12.0 起累计多批未发，`O:\release\` 离线包仍是 v0.12.0 基线 `7a4a7ed`）。
